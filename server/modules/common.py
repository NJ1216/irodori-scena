from __future__ import annotations

import _socket
import os
import socket

from server.app_deps import http, time, Path, Any, Callable, urlsplit, uuid4
from server.registry import deps
from server.modules.file_hash import file_sha256
from server.modules.anthropic_messages import MessagesResponse, outgoing_request

# Bound a silent connection, not the total duration of a long script.
LLM_SOCKET_TIMEOUT_SECONDS = 600
# Winsock's shutdown() does not wake a thread already blocked in select()/recv()
# on that socket; only closesocket() cancels it. POSIX wakes the reader on
# shutdown, and closing a descriptor another thread still polls risks it being
# reused, so the handle is released early only on Windows. Windows has a tiny
# form of that risk too: a reader that has read the handle value but not yet
# entered select() could meet a new socket given the same value. It is accepted
# because the window is a few instructions long, the reader sees the closed
# value on every later call (the close marks the socket closed first), and the
# alternative is a reader that stays blocked until the server lets go.
RELEASE_SOCKET_HANDLE_ON_CANCEL = os.name == "nt"


class GenerationCancelled(RuntimeError):
    """Raised when a cancellable local inference job is stopped by the user."""


def _cancellation_key() -> str | None:
    """An inline request's cancel key, else the running job's id."""
    context = deps.DRAFT_LLM_THREAD_CONTEXT
    return getattr(context, "cancel_key", None) or getattr(context, "job_id", None)


def register_draft_llm_response(response: Any) -> None:
    """Expose this thread's in-flight LLM connection to cancellation."""
    job_id = _cancellation_key()
    if not job_id:
        return
    with deps.DRAFT_LLM_RESPONSES_LOCK:
        deps.DRAFT_LLM_RESPONSES[job_id] = response


def unregister_draft_llm_response(response: Any) -> None:
    job_id = _cancellation_key()
    if not job_id:
        return
    with deps.DRAFT_LLM_RESPONSES_LOCK:
        if deps.DRAFT_LLM_RESPONSES.get(job_id) is response:
            deps.DRAFT_LLM_RESPONSES.pop(job_id, None)


def close_draft_llm_response(job_id: str) -> None:
    """Close the socket even while connect() or getresponse() is blocking."""
    with deps.DRAFT_LLM_RESPONSES_LOCK:
        response = deps.DRAFT_LLM_RESPONSES.get(job_id)
    # Buffered HTTPResponse.close can wait on the reader's lock. Interrupt recv
    # first, including HTTP/1.0 responses whose connection.sock was detached.
    stream_socket = getattr(response, "sock", None) or getattr(response, "_scena_socket", None)
    if stream_socket is not None:
        try:
            stream_socket.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        if RELEASE_SOCKET_HANDLE_ON_CANCEL:
            _release_socket_handle(stream_socket)
    close = getattr(response, "close", None)
    if callable(close):
        try:
            close()
        except OSError:
            pass


def _release_socket_handle(stream_socket: Any) -> None:
    """Close the OS handle now, even while the response's file object still references it.

    socket.close() defers the real close until every makefile() reader is closed,
    so the base class close is called directly; it also marks the socket closed,
    which keeps the reader's later close from touching a reused handle.
    """
    if not isinstance(stream_socket, socket.socket):
        return
    try:
        _socket.socket.close(stream_socket)
    except OSError:
        pass


def _cancel_requested(should_cancel: Callable[[], bool] | None) -> bool:
    """The caller's cancel check, or the inline request's cancel key on this thread."""
    inline = getattr(deps.DRAFT_LLM_THREAD_CONTEXT, "inline_should_cancel", None)
    return bool((should_cancel and should_cancel()) or (inline and inline()))


def _raise_if_draft_cancelled(should_cancel: Callable[[], bool] | None) -> None:
    if _cancel_requested(should_cancel):
        raise GenerationCancelled("台本生成をキャンセルしました。")


def openai_http_post(
    endpoint: str, *, body: bytes, headers: dict[str, str], should_cancel: Callable[[], bool] | None = None
) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
    """Open an OpenAI-compatible response with a cancellable connection.

    The connection is registered before ``request()`` starts, so cancellation
    also interrupts DNS/TCP/TLS setup and the wait for response headers.
    """
    _raise_if_draft_cancelled(should_cancel)
    # prepare_call sets this for the call; a request that never went through it keeps the cache markers.
    endpoint, body, headers, anthropic_stream = outgoing_request(
        endpoint, body, headers, cache=getattr(deps.DRAFT_LLM_THREAD_CONTEXT, "prompt_cache", True))
    parsed = urlsplit(endpoint)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise RuntimeError("LLM endpoint must be an HTTP or HTTPS URL.")
    path = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
    connection_type = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    connection = connection_type(parsed.hostname, parsed.port, timeout=LLM_SOCKET_TIMEOUT_SECONDS)
    register_draft_llm_response(connection)
    try:
        connection.request("POST", path, body=body, headers=headers)
        connection._scena_socket = getattr(connection, "sock", None)
        response = connection.getresponse()
        _raise_if_draft_cancelled(should_cancel)
        if anthropic_stream is not None:
            response = MessagesResponse(response, stream=anthropic_stream)
        return (connection, response)
    except Exception as error:
        unregister_draft_llm_response(connection)
        try:
            connection.close()
        except OSError:
            pass
        if _cancel_requested(should_cancel):
            raise GenerationCancelled("台本生成をキャンセルしました。") from error
        raise


def close_openai_http_post(connection: http.client.HTTPConnection) -> None:
    unregister_draft_llm_response(connection)
    close = getattr(connection, "close", None)
    if callable(close):
        try:
            close()
        except OSError:
            pass


def now_ms() -> int:
    return int(time.time() * 1000)


def new_id(prefix: str, length: int = 12) -> str:
    return f"{prefix}_{uuid4().hex[:length]}"


def audio_digest(path: Path) -> str:
    """Return a stable SHA-256 identity for a local reference WAV."""
    return file_sha256(path)


deps.register(
    __name__,
    [
        "GenerationCancelled",
        "_cancel_requested",
        "_raise_if_draft_cancelled",
        "audio_digest",
        "close_draft_llm_response",
        "close_openai_http_post",
        "new_id",
        "now_ms",
        "openai_http_post",
        "register_draft_llm_response",
        "unregister_draft_llm_response",
    ],
)
