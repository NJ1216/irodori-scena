from __future__ import annotations

from typing import Any, Literal

from server.registry import deps
from server.modules.anthropic_messages import is_anthropic_base_url


SamplingPolicy = Literal["creative", "deterministic"]

# Repetition penalties a feature sends by default (not card settings; the temperature stays the feature's).
# draft-dialogue: presence/frequency 0.3 cut runaway 「……。」 repetition from 4 to 1 of 15 replayed calls on Gemma 4
# 26B-A4B through llama.cpp b10647 while keeping the per-line direction fields (docs/notes/inference-findings.md).
FEATURE_REPETITION_PENALTIES: dict[str, dict[str, float]] = {
    "draft-dialogue": {"presence_penalty": 0.3, "frequency_penalty": 0.3},
}
# Logical providers whose runtime takes presence_penalty and frequency_penalty under these names: SCENA's own runtime
# (llama.cpp server on Windows, oMLX 0.6.4 and 0.8.5 on macOS) and Ollama (native options and its OpenAI-compatible API).
# A generic OpenAI-compatible server is unknown and an official cloud API is not the measured model: neither gets them.
PENALTY_PROVIDERS = frozenset({"scena-local", "ollama"})


def resolve_sampling_settings(request: Any, temperature: float, policy: SamplingPolicy = "creative",
                              feature: str | None = None) -> dict[str, Any]:
    """Resolve effective values while the request still identifies its logical card."""
    provider = request.provider
    base_url = request.base_url
    if policy == "creative" and (not request.base_url or not request.model):
        selected = deps.resolve_default_llm()
        provider = selected["provider"]
        base_url = str(selected.get("baseUrl") or "")
        settings = selected.get("settings") or {}
    else:
        settings = deps.resolve_llm_settings(provider, request.base_url, request.model) if policy == "creative" else {}
    if provider == "openai" and is_anthropic_base_url(base_url):
        # Current Claude models and API version 2026-10-21 reject every sampling parameter.
        return {}
    resolved: dict[str, Any] = {"temperature": settings.get("temperature") if settings.get("temperature") is not None else temperature}
    if settings.get("topP") is not None:
        resolved["top_p"] = settings["topP"]
    if provider != "openai":
        for setting, field in (("topK", "top_k"), ("minP", "min_p"),
                               ("repetitionPenalty", "repeat_penalty")):
            if settings.get(setting) is not None:
                resolved[field] = settings[setting]
    if provider in PENALTY_PROVIDERS:
        resolved.update(FEATURE_REPETITION_PENALTIES.get(feature or "", {}))
    return resolved


def apply_sampling_settings(payload: dict[str, Any], sampling: dict[str, Any]) -> None:
    payload.update(sampling)


deps.register(__name__, ["apply_sampling_settings", "resolve_sampling_settings"])
