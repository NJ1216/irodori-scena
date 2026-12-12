"""Learn how many tokens one prompt character costs per model, from the prompt tokens the runtime reports.

The fit estimate used to be characters x 1.15 for every model; the recorded Gemma prompts were 0.39-0.63 tokens per
character, so local calls were refused or given a context 2.1-2.5 times too large. See
decisions/Local LLM context sizing per job and machine.md.
"""
from __future__ import annotations

import json
import re
import threading
from typing import Any

from server.registry import deps
from server.modules.ollama_context import is_ollama_cloud_model

DEFAULT_TOKENS_PER_CHARACTER = 1.15  # the old formula; cloud and unknown models keep it
FAMILY_TOKENS_PER_CHARACTER = (("gemma", 0.70),)  # recorded Gemma 4 maximum 0.625, plus about 12%
LEARNED_MARGIN = 1.05
LEARNED_RANGE = (0.35, 1.15)
SAMPLE_RANGE = (0.25, 3.0)  # recorded minimum 0.389; a runtime counting only uncached tokens would fall below
MIN_SAMPLES = 3
HISTORY = 20
MIN_SAMPLE_CHARACTERS = 1000
LOCAL_PROVIDERS = frozenset({"ollama", "scena-local", "lmstudio"})
_LOCK = threading.Lock()
_CACHE: dict[str, Any] = {"stamp": None, "payload": {}}


def ratio_key(model: Any) -> str:
    """The model id's last path part, case-folded (a Windows GGUF card's model id is its file path)."""
    return re.split(r"[\\/]", str(model).strip())[-1].casefold()


def prompt_characters(system: str, user: dict[str, Any]) -> int:
    return len(system) + len(json.dumps(user, ensure_ascii=False, separators=(",", ":")))


def _load() -> dict[str, Any]:
    path = deps.LLM_TOKEN_RATIOS_FILE
    try:
        stamp = (str(path), path.stat().st_mtime_ns)
    except OSError:
        return {}
    if _CACHE["stamp"] == stamp:
        return _CACHE["payload"]
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        payload = {}
    payload = payload if isinstance(payload, dict) else {}
    _CACHE.update(stamp=stamp, payload=payload)
    return payload


def _valid(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and SAMPLE_RANGE[0] <= value <= SAMPLE_RANGE[1]


def learned_tokens_per_character(model: Any) -> float | None:
    """Largest of the last twenty samples x 1.05, once three are recorded."""
    with _LOCK:
        record = _load().get(ratio_key(model))
    history = record.get("history", []) if isinstance(record, dict) else []
    values = [float(item) for item in history[-HISTORY:] if _valid(item)]
    if len(values) < MIN_SAMPLES:
        return None
    return round(min(LEARNED_RANGE[1], max(LEARNED_RANGE[0], max(values) * LEARNED_MARGIN)), 4)


def default_tokens_per_character(model: Any) -> float:
    key = ratio_key(model)
    return next((value for family, value in FAMILY_TOKENS_PER_CHARACTER if family in key), DEFAULT_TOKENS_PER_CHARACTER)


def runs_locally(provider: Any, model: Any) -> bool:
    """A local provider's model, not one Ollama routes to its cloud service."""
    return provider in LOCAL_PROVIDERS and not (provider == "ollama" and is_ollama_cloud_model(str(model)))


def tokens_per_character(provider: Any, model: Any) -> float:
    """Ratio for a local model (learned, else its family's default); cloud models keep the old 1.15."""
    if not runs_locally(provider, model):
        return DEFAULT_TOKENS_PER_CHARACTER
    return learned_tokens_per_character(model) or default_tokens_per_character(model)


def record_token_sample(model: Any, characters: int, prompt_tokens: Any) -> bool:
    """Remember one reported prompt; short prompts and implausible ratios are ignored."""
    if not isinstance(prompt_tokens, int) or isinstance(prompt_tokens, bool) or characters < MIN_SAMPLE_CHARACTERS:
        return False
    ratio = prompt_tokens / characters
    if not _valid(ratio) or not ratio_key(model):
        return False
    path = deps.LLM_TOKEN_RATIOS_FILE
    with _LOCK:
        _CACHE["stamp"] = None
        payload = dict(_load())
        record = payload.get(ratio_key(model)) if isinstance(payload.get(ratio_key(model)), dict) else {}
        history = [item for item in record.get("history", []) if _valid(item)][-(HISTORY - 1):]
        payload[ratio_key(model)] = {"schemaVersion": 1, "history": [*history, round(ratio, 4)], "updatedAt": deps.now_ms()}
        path.parent.mkdir(parents=True, exist_ok=True)
        deps.atomic_write(path, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        _CACHE["stamp"] = None
    return True


deps.register(__name__, ["prompt_characters", "record_token_sample", "tokens_per_character"])
