"""Request options for the official OpenAI and Anthropic endpoints.

Both stay behind the shared OpenAI-shaped boundary. OpenAI's current chat models
take max_completion_tokens and reject some sampling values per model; a 400 that
names one such parameter is answered once by dropping it before any text is
generated. Anthropic defaults to low effort, matching the Gemini thinking policy.
"""
from __future__ import annotations

import hashlib
import json
import threading
from typing import Any
from urllib.parse import urlsplit

from server.registry import deps
from server.modules.anthropic_messages import effort_supported, is_anthropic_base_url

# Parameters SCENA may omit without changing what is asked; others are never dropped.
DROPPABLE_PARAMETERS = {"temperature", "top_p", "reasoning_effort", "seed", "presence_penalty",
                        "frequency_penalty", "stream_options", "prompt_cache_key", "chat_template_kwargs"}
# Thinking-off controls whose rejection is recognised by the name in the error message when the server gives no code.
REASONING_CONTROLS = ("reasoning_effort", "chat_template_kwargs")
NON_CHAT_OPENAI_MODELS = ("embedding", "tts", "whisper", "dall-e", "moderation", "transcribe",
                          "gpt-image", "realtime", "davinci", "babbage", "sora")
# (parameter, rejected JSON value or None when the parameter itself is unsupported)
_REJECTED: dict[tuple[str, str], set[tuple[str, str | None]]] = {}
_LOCK = threading.Lock()


def is_openai_base_url(base_url: str) -> bool:
    try:
        url = urlsplit(str(base_url or "").strip())
    except (TypeError, ValueError):
        return False
    path = url.path.rstrip("/").removesuffix("/chat/completions").removesuffix("/models")
    return (url.scheme == "https" and url.hostname == "api.openai.com" and url.port in {None, 443}
            and not url.username and not url.password and path == "/v1")


def _key(request: Any) -> tuple[str, str]:
    return (str(getattr(request, "base_url", "")).rstrip("/"), str(getattr(request, "model", "")))


def _apply_rejected(request: Any, payload: dict[str, Any]) -> None:
    with _LOCK:
        rejected = set(_REJECTED.get(_key(request), set()))
    for parameter, value in rejected:
        if parameter not in payload or (value is not None and _value(payload[parameter]) != value):
            continue
        if parameter == "max_tokens":
            payload["max_completion_tokens"] = payload.pop("max_tokens")
        else:
            payload.pop(parameter)


def _value(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _prompt_cache_key(payload: dict[str, Any]) -> str | None:
    """Route calls that share fixed instructions together so OpenAI reuses their cached prefix."""
    system = next((message.get("content") for message in payload.get("messages") or []
                   if isinstance(message, dict) and message.get("role") in {"system", "developer"}), None)
    if not isinstance(system, str) or not system:
        return None
    return "scena-" + hashlib.sha256(system.encode("utf-8")).hexdigest()[:24]


def prepare_official_payload(request: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """Return a copy adapted to the official endpoint; other endpoints only drop known rejections."""
    if getattr(request, "provider", None) != "openai":
        return payload
    payload = dict(payload)
    base_url = str(getattr(request, "base_url", ""))
    if is_openai_base_url(base_url):
        if "max_tokens" in payload:
            payload["max_completion_tokens"] = payload.pop("max_tokens")
        if key := _prompt_cache_key(payload):
            payload.setdefault("prompt_cache_key", key)
    elif is_anthropic_base_url(base_url) and "reasoning_effort" not in payload:
        settings = deps.resolve_llm_settings(request.provider, base_url, request.model)
        if not settings.get("thinking") and effort_supported(str(request.model)):
            payload["reasoning_effort"] = "low"
    _apply_rejected(request, payload)
    return payload


def adapt_rejected_parameter(request: Any, payload: dict[str, Any], status: int, detail: str) -> bool:
    """Drop or rename the single parameter an OpenAI-style 400 names; remember it for the model."""
    if getattr(request, "provider", None) != "openai" or status not in {400, 422}:
        return False
    try:
        error = json.loads(detail).get("error")
    except (ValueError, AttributeError):
        return False
    if isinstance(error, str):
        error = {"message": error}
    if not isinstance(error, dict):
        return False
    if error.get("code") not in {"unsupported_parameter", "unsupported_value"}:
        return _drop_named_reasoning_control(request, payload, str(error.get("message") or ""))
    parameter = str(error.get("param") or "")
    if parameter not in payload or (parameter != "max_tokens" and parameter not in DROPPABLE_PARAMETERS):
        return False
    value = _value(payload[parameter]) if error["code"] == "unsupported_value" else None
    if parameter == "max_tokens":
        payload["max_completion_tokens"] = payload.pop("max_tokens")
    else:
        payload.pop(parameter)
    with _LOCK:
        _REJECTED.setdefault(_key(request), set()).add((parameter, value))
    return True


def _drop_named_reasoning_control(request: Any, payload: dict[str, Any], message: str) -> bool:
    """llama.cpp, vLLM and proxies reject an unknown field with a plain message and no code: match the field name."""
    parameter = next((name for name in REASONING_CONTROLS if name in payload and name in message), None)
    if parameter is None:
        return False
    value = _value(payload.pop(parameter))
    with _LOCK:
        _REJECTED.setdefault(_key(request), set()).add((parameter, value))
    return True


def chat_completions_endpoint(base_url: str) -> str:
    """The OpenAI-compatible chat route for a configured base URL (a full route is kept as written)."""
    base = base_url.rstrip("/")
    return base if base.endswith("/chat/completions") else f"{base}/chat/completions"


def chat_model_ids(base_url: str, ids: list[str]) -> list[str]:
    if not is_openai_base_url(base_url):
        return ids
    return [item for item in ids if not any(marker in item.lower() for marker in NON_CHAT_OPENAI_MODELS)]


deps.register(__name__, ["adapt_rejected_parameter", "chat_completions_endpoint", "chat_model_ids", "is_openai_base_url",
                         "prepare_official_payload"])
