"""Shared setup of one OpenAI-compatible chat call: request resolution, token budget, sampling and payload."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from server.app_deps import Path
from server.registry import deps
from server.modules.anthropic_messages import is_anthropic_base_url, thinking_always_on
from server.modules.llm_gemini_options import gemini_thinking_model, google_gemini_endpoint
from server.modules.llm_official_endpoints import is_openai_base_url

# Calls made once for one request, with no second call of the same job that could read a cached prefix. Sending cache
# markers on them only pays the cache-write premium (see decisions/External LLM provider and transport contract.md).
UNCACHED_FEATURES = frozenset({"theme-suggestion", "character-profile", "image-prompt", "instruction", "line-assistant"})

# Claude models with thinking on spend part of max_tokens on thinking: ask for a modest effort and leave room for it.
ANTHROPIC_THINKING_EFFORT = "medium"
ANTHROPIC_THINKING_HEADROOM = 8192
# Without these a reasoning model on llama.cpp/vLLM/LM Studio can spend the whole output budget thinking.
GENERIC_NO_THINKING = {"reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False}}


@dataclass(frozen=True)
class PreparedCall:
    """The configured (logical) request that identifies the call, the resolved request that is sent, and its limits."""

    logical: Any
    request: Any
    max_tokens: int
    sampling: dict[str, Any]


def prepare_call(request: Any, *, system: str, user: dict[str, Any], max_tokens: int, temperature: float,
                 sampling_policy: str, feature: str, prompt_cache: bool = True) -> PreparedCall:
    """Resolve, budget and validate one call; every transport starts here.

    prompt_cache=False is a per-call opt-out of the cache breakpoints; a feature in UNCACHED_FEATURES opts out too."""
    logical = deps.resolve_logical_llm_request(request)
    max_tokens = deps.prepare_draft_llm_call(logical, system=system, user=user, max_tokens=max_tokens, feature=feature)
    deps.validate_external_call_context(system=system, user=user, max_tokens=max_tokens)
    sampling = deps.resolve_sampling_settings(logical, temperature, sampling_policy, feature)
    resolved = deps.resolve_local_llm_request(logical)
    deps.DRAFT_LLM_THREAD_CONTEXT.response_headers = {}
    deps.DRAFT_LLM_THREAD_CONTEXT.prompt_cache = prompt_cache and feature not in UNCACHED_FEATURES
    return PreparedCall(logical, resolved, max_tokens, sampling)


def chat_payload(request: Any, *, system: str, user: dict[str, Any], max_tokens: int, stream: bool,
                 response_format: dict[str, Any] | None = None) -> dict[str, Any]:
    """The chat-completions body shared by every OpenAI-compatible call; key order is part of prompt caching."""
    payload: dict[str, Any] = {
        "model": request.model,
        "max_tokens": max_tokens,
        "stream": stream,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": deps.canonical_prompt_json(user)},
        ],
    }
    if response_format is not None:
        payload["response_format"] = response_format
    return payload


def completion_options(request: Any) -> dict[str, Any]:
    """Provider options unrelated to the text protocol itself."""
    options: dict[str, Any] = {}
    if request.provider == "ollama":
        options["reasoning_effort"] = "none"
    elif request.provider == "scena-local":
        settings = deps.resolve_llm_settings(request.provider, request.base_url, request.model)
        if not settings.get("thinking"):
            options["reasoning_effort"] = "none"
    elif (thinking := anthropic_thinking(request)) is not None:
        # "none" is the thinking-off marker the Messages translation turns into the lowest setting of the model.
        options["reasoning_effort"] = ANTHROPIC_THINKING_EFFORT if thinking else "none"
    elif _generic_openai_compatible(request):
        settings = deps.resolve_llm_settings(request.provider, request.base_url, request.model)
        if not settings.get("thinking"):
            options.update(GENERIC_NO_THINKING)
    return options


def generic_no_thinking_options(request: Any, thinking: bool) -> dict[str, Any]:
    """The same no-thinking controls for a caller that already holds the card's thinking setting (connection test)."""
    return {} if thinking or not _generic_openai_compatible(request) else {**GENERIC_NO_THINKING}


def _generic_openai_compatible(request: Any) -> bool:
    """An OpenAI-compatible endpoint that is none of the official ones, which have their own thinking controls."""
    base_url = str(request.base_url)
    return (request.provider == "openai" and not is_openai_base_url(base_url) and not is_anthropic_base_url(base_url)
            and not google_gemini_endpoint(request) and not gemini_thinking_model(request.provider, str(request.model)))


def anthropic_thinking(request: Any) -> bool | None:
    """Whether the card of an official Anthropic endpoint enables thinking; None for any other endpoint."""
    if getattr(request, "provider", None) != "openai" or not is_anthropic_base_url(str(request.base_url)):
        return None
    return bool(deps.resolve_llm_settings(request.provider, request.base_url, request.model).get("thinking"))


def _with_thinking_headroom(logical: Any, planned: int) -> int:
    """Planned output plus room for thinking, never above the model's output limit (a larger value is a 400 every time).

    The planned output itself is not cut: when it already reaches the limit the request keeps that limit, so thinking and
    the answer share it. An unknown limit leaves the headroom uncapped."""
    wanted = planned + ANTHROPIC_THINKING_HEADROOM
    limit = deps.resolve_llm_capabilities(logical.provider, logical.base_url, logical.model).get("outputTokenLimit")
    return max(planned, min(wanted, limit)) if isinstance(limit, int) and not isinstance(limit, bool) and limit > 0 else wanted


def apply_call_options(payload: dict[str, Any], call: PreparedCall, benchmark_seed: int | None) -> None:
    """Sampling, seed, provider options and the pinned Ollama context, in the order the cached payload expects.

    Every direct OpenAI-compatible call (plain, streamed and structured) sets these from the logical card.
    """
    deps.apply_sampling_settings(payload, call.sampling)
    if benchmark_seed is not None:
        payload["seed"] = benchmark_seed
    payload.update(completion_options(call.logical))
    thinks = anthropic_thinking(call.logical)
    if thinks is not None and (thinks or thinking_always_on(str(call.logical.model))):
        payload["max_tokens"] = _with_thinking_headroom(call.logical, int(payload.get("max_tokens") or 0))
    deps.apply_ollama_context(payload, call.logical)


def begin_call(call: PreparedCall, *, system: str, user: dict[str, Any], feature: str,
               benchmark_seed: int | None, debug_response_path: Path | None) -> dict[str, Any]:
    """Open the observation and write the debug request of one direct HTTP call."""
    observation = deps.begin_llm_observation(
        call.logical, feature=feature, system=system, user=user, max_tokens=call.max_tokens,
    )
    observation["benchmarkSeed"] = benchmark_seed
    if debug_response_path is not None:
        deps.write_draft_debug_request(
            debug_response_path, request=call.logical, system=system, user=user,
            max_tokens=call.max_tokens, sampling=call.sampling,
        )
    return observation
