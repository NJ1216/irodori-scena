"""Cancel an inline LLM request (theme or instruction suggestion) while it runs.

The client sends a cancel key with the request and posts the cancel route when the
user presses 中止. The running request registers its LLM connection under that key,
so cancellation closes the socket exactly like an AI draft job does, and every later
attempt stops before it sends anything.
"""
from __future__ import annotations

import re
import threading
import time
from contextlib import contextmanager
from typing import Iterator

from server.app_deps import HTTPException
from server.registry import deps

CANCEL_KEY_HEADER = "X-SCENA-Cancel-Key"
CANCELLED_MESSAGE = "AIの処理を中止しました。"
_KEY = re.compile(r"^inline_[A-Za-z0-9_-]{8,64}$")
# A cancel may arrive before its request starts; remember it this long.
_EARLY_CANCEL_SECONDS = 60.0
_LOCK = threading.Lock()
_CANCELLED: dict[str, float] = {}


def _valid_key(key: str) -> str:
    if not _KEY.fullmatch(key):
        raise HTTPException(status_code=422, detail="中止の指定が正しくありません。")
    return key


def inline_cancel_requested(key: str) -> bool:
    with _LOCK:
        return key in _CANCELLED


def _prune_expired(now: float) -> None:
    """Drop early cancels whose request never came. Call with _LOCK held."""
    for stale in [item for item, at in _CANCELLED.items() if now - at > _EARLY_CANCEL_SECONDS]:
        del _CANCELLED[stale]


def request_inline_cancel(key: str) -> None:
    key = _valid_key(key)
    now = time.monotonic()
    with _LOCK:
        _prune_expired(now)
        _CANCELLED[key] = now
    deps.close_draft_llm_response(key)


@contextmanager
def inline_llm_cancellation(key: str | None) -> Iterator[None]:
    """Run one inline request so that its cancel key can stop the LLM call.

    A cancelled run answers 409 whatever error the closed connection produced.
    """
    if not key:
        yield
        return
    key = _valid_key(key)
    with _LOCK:
        _prune_expired(time.monotonic())
    context = deps.DRAFT_LLM_THREAD_CONTEXT
    previous = (getattr(context, "cancel_key", None), getattr(context, "inline_should_cancel", None))
    context.cancel_key = key
    context.inline_should_cancel = lambda: inline_cancel_requested(key)
    try:
        if inline_cancel_requested(key):
            raise HTTPException(status_code=409, detail=CANCELLED_MESSAGE)
        yield
    except HTTPException as error:
        if error.status_code != 409 and inline_cancel_requested(key):
            raise HTTPException(status_code=409, detail=CANCELLED_MESSAGE) from error
        raise
    except Exception as error:
        if inline_cancel_requested(key):
            raise HTTPException(status_code=409, detail=CANCELLED_MESSAGE) from error
        raise
    finally:
        context.cancel_key, context.inline_should_cancel = previous
        with _LOCK:
            _CANCELLED.pop(key, None)


@deps.app.post("/api/llm/inline/{key}/cancel")
def cancel_inline_llm_request(key: str) -> dict[str, bool]:
    request_inline_cancel(key)
    return {"ok": True}


deps.register(__name__, [
    "CANCEL_KEY_HEADER", "cancel_inline_llm_request", "inline_cancel_requested",
    "inline_llm_cancellation", "request_inline_cancel",
])
