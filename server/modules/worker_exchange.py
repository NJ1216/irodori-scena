"""Deadline-bound, single-owner pipe reads; no reader survives an exchange."""
from __future__ import annotations

import codecs
import json
import os
import selectors
import time
from collections import deque

from fastapi import HTTPException
from server.modules import error_log
from server.registry import deps


# The engine rejects an over-long caption instead of truncating it (worker code "caption_too_long").
CAPTION_TOO_LONG_DETAILS = {
    "voice": {"code": "voice_caption_too_long", "message": "声の指定が長すぎます。補足メモなどを短くしてから、もう一度お試しください。"},
    "style": {"code": "style_caption_too_long", "message": "ト書きが長すぎます。短くしてから、もう一度お試しください。"},
}

# PyTorch's CUDA allocation failures; the author sees the reason instead of a generic internal error.
OUT_OF_MEMORY_MARKERS = ("CUDA out of memory", "OutOfMemoryError", "CUBLAS_STATUS_ALLOC_FAILED", "cudaErrorMemoryAllocation")
OUT_OF_MEMORY_DETAIL = {
    "code": "tts_out_of_memory",
    "message": "グラボのメモリが足りません。AIなどグラボを使うほかのアプリを閉じるか、より軽い音声モデルに切り替えてから、もう一度お試しください。",
}


def _engine_failure(text: str) -> HTTPException:
    if any(marker in text for marker in OUT_OF_MEMORY_MARKERS):
        return HTTPException(status_code=500, detail=OUT_OF_MEMORY_DETAIL)
    return HTTPException(status_code=500, detail=text[-1800:])


def keeps_worker(error: Exception) -> bool:
    """A caption_too_long rejection is the engine's answer to a bad request; its worker stays up for the retry."""
    return isinstance(error, HTTPException) and error.status_code == 422 and error.detail in CAPTION_TOO_LONG_DETAILS.values()


class _PipeLines:
    def __init__(self, stream):
        self.fd = stream.fileno()
        self.selector = None
        self.windows = None
        if os.name == "nt":
            from server.windows_pipe import WindowsPipe
            self.windows = WindowsPipe(self.fd)
        else:
            self.selector = selectors.DefaultSelector()
            self.selector.register(self.fd, selectors.EVENT_READ)
        self.decoder = codecs.getincrementaldecoder("utf-8")()
        self.buffer = ""
        self.lines = deque()
        self.eof = False

    def read(self, timeout: float) -> str | None:
        if self.lines:
            return self.lines.popleft()
        if self.eof:
            return ""
        if self.windows is not None:
            chunk = self.windows.read(timeout)
            if chunk is None:
                return None
        else:
            if not self.selector.select(timeout):
                return None
            chunk = os.read(self.fd, 65536)
        self.buffer += self.decoder.decode(chunk, final=not chunk)
        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            self.lines.append(line + "\n")
        if not chunk:
            self.eof = True
            if self.buffer:
                self.lines.append(self.buffer)
                self.buffer = ""
        return self.lines.popleft() if self.lines else "" if self.eof else None

    def close(self):
        if self.selector is not None:
            self.selector.close()


def _check_wait(deadline, operation, should_cancel):
    if should_cancel and should_cancel():
        raise deps.GenerationCancelled("エクスポートをキャンセルしました。")
    if time.monotonic() >= deadline:
        raise HTTPException(status_code=504, detail=f"Irodori-TTS {operation} timed out.")


def _recorded(error: HTTPException, operation: str, diagnostics) -> HTTPException:
    """The worker's own output (its traceback) is the only record of why it failed; keep it in the error log."""
    error_log.record_error(f"tts {operation}", error, engine_output="".join(diagnostics))
    return error


def _read_response(reader, deadline, operation, should_cancel):
    diagnostics = deque(maxlen=80)
    while True:
        _check_wait(deadline, operation, should_cancel)
        line = reader.read(min(0.1, max(0, deadline - time.monotonic())))
        # An arrival at the deadline must not turn a timeout into success.
        _check_wait(deadline, operation, should_cancel)
        if line is None:
            continue
        if not line:
            raise _recorded(_engine_failure("".join(diagnostics).strip() or "Irodori-TTS worker stopped unexpectedly."), operation, diagnostics)
        if not line.startswith(deps.WORKER_RESULT_PREFIX):
            diagnostics.append(line)
            continue
        try:
            response = json.loads(line.removeprefix(deps.WORKER_RESULT_PREFIX))
            if not isinstance(response, dict):
                raise ValueError("response must be an object")
        except ValueError as error:
            raise _recorded(HTTPException(status_code=500, detail="Irodori-TTS worker returned invalid data."), operation, diagnostics) from error
        if not response.get("ok"):
            if response.get("code") == "caption_too_long" and response.get("caption") in CAPTION_TOO_LONG_DETAILS:
                raise HTTPException(status_code=422, detail=CAPTION_TOO_LONG_DETAILS[response["caption"]])
            raise _recorded(_engine_failure(str(response.get("error") or f"Irodori-TTS {operation} failed.")), operation, diagnostics)
        return response


def _exchange(worker, request, should_cancel=None):
    if worker.stdin is None or worker.stdout is None:
        raise HTTPException(status_code=500, detail="Irodori-TTS worker streams are unavailable.")
    operation = "preparation" if request["operation"] == "prepare" else "generation"
    deadline = time.monotonic() + 600
    reader = _PipeLines(worker.stdout)
    try:
        worker.stdin.write(json.dumps(request, ensure_ascii=False) + "\n")
        worker.stdin.flush()
        return _read_response(reader, deadline, operation, should_cancel)
    except (OSError, UnicodeError) as error:
        failure = HTTPException(status_code=500, detail="Irodori-TTS worker stopped unexpectedly.")
        failure.__cause__ = error
        raise _recorded(failure, operation, ()) from error
    finally:
        reader.close()


def generation_response(worker, request, should_cancel):
    return _exchange(worker, request, should_cancel)


def preparation_response(worker, request):
    try:
        return _exchange(worker, request)
    except HTTPException as error:
        if error.status_code >= 500 and not error_log.is_recorded(error):
            error_log.record_error("tts preparation", error)
        # The preparation status shows plain text, so the out-of-memory reason travels as its message.
        raise RuntimeError(error.detail["message"] if error.detail is OUT_OF_MEMORY_DETAIL else error.detail) from error
