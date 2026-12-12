"""Resumable HTTP download into a partial file; progress bookkeeping stays with the caller."""
from __future__ import annotations

import threading
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

CHUNK_BYTES = 1024 * 1024


def resumable_download(
    url: str,
    partial: Path,
    *,
    cancel: threading.Event,
    on_open: Callable[[Any, int], None],
    on_chunk: Callable[[int], None],
) -> None:
    """Append to `partial` with an HTTP Range request, or restart when the server ignores it.

    `on_open(response, offset)` runs once the response is open with the offset the
    download really continues from (0 after a server that answered 200 instead of
    206). `on_chunk(size)` runs after every block is written. Cancellation raises
    InterruptedError and keeps the partial file for a later resume.
    """
    offset = partial.stat().st_size if partial.is_file() else 0
    headers = {"Range": f"bytes={offset}-"} if offset else {}
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as response:
        if offset and getattr(response, "status", 200) != 206:
            offset = 0
        on_open(response, offset)
        with partial.open("ab" if offset else "wb") as output:
            while chunk := response.read(CHUNK_BYTES):
                if cancel.is_set():
                    raise InterruptedError
                output.write(chunk)
                on_chunk(len(chunk))
