"""Capability profiles of cloud providers whose context window is unknown or taken from a model card."""
from __future__ import annotations

import math
from dataclasses import dataclass

from server.app_deps import Any, sys
from server.registry import deps
from server.modules.value_checks import is_int


@dataclass(frozen=True)
class ProfileInputs:
    """What every provider branch of a draft capability profile starts from."""

    provider: str
    prompt_estimate: int
    target_characters: int
    adaptive_long_form: bool
    memory_gib: float | None
    hardware_name: str | None


def _planned_from_output_limit(inputs: ProfileInputs, provider_limit: int | None) -> dict[str, Any]:
    """Long-form plan for a provider whose context is unknown: only its output limit and the request size count."""
    output = min(provider_limit or sys.maxsize, deps.draft_output_tokens_for_characters(inputs.target_characters))
    maximum = deps.max_draft_chunk_characters(output, max_characters=inputs.target_characters)
    return {
        "provider": inputs.provider,
        "effectiveContext": None,
        "contextCeiling": None,
        "contextApplied": False,
        "promptTokenEstimate": inputs.prompt_estimate,
        "outputTokenLimit": output,
        "providerOutputTokenLimit": provider_limit,
        "maxChunkCharacters": maximum,
        "predictedCalls": max(1, math.ceil(inputs.target_characters / maximum)),
        "estimatedResentTokens": None,
        "fallbackReason": "Context上限不明のためprovider出力上限と要求量から計画",
        "detectedMemoryGiB": inputs.memory_gib,
        "hardwareName": inputs.hardware_name,
        "adaptiveLongForm": True,
    }


def _fixed_default_profile(inputs: ProfileInputs) -> dict[str, Any]:
    """A provider that is sent no context setting: plan against a fixed 8K window."""
    return {
        "provider": inputs.provider,
        "effectiveContext": 8192,
        "contextCeiling": 8192,
        "contextApplied": False,
        "outputTokenLimit": 8192,
        "maxChunkCharacters": 2500,
        "promptTokenEstimate": inputs.prompt_estimate,
        "fallbackReason": "一般OpenAI互換にはContext指定を送信しない",
        "detectedMemoryGiB": inputs.memory_gib,
        "hardwareName": inputs.hardware_name,
        "predictedCalls": None,
        "estimatedResentTokens": None,
    }


def openai_profile(logical: Any, inputs: ProfileInputs) -> dict[str, Any]:
    capabilities = deps.resolve_llm_capabilities(logical.provider, logical.base_url, logical.model)
    provider_output = capabilities.get("outputTokenLimit")
    provider_output = provider_output if is_int(provider_output, 1) else None
    setting = deps.resolve_llm_settings(logical.provider, logical.base_url, logical.model).get("contextLimit")
    if not is_int(setting):
        discovered = capabilities.get("inputTokenLimit")
        setting = discovered if is_int(discovered) else None
    if not is_int(setting):
        if inputs.adaptive_long_form:
            return _planned_from_output_limit(inputs, provider_output)
        return _fixed_default_profile(inputs)
    planned = deps.select_draft_job_context(
        ceiling=setting,
        prompt_tokens=inputs.prompt_estimate,
        target_characters=inputs.target_characters,
        minimize_calls=True,
        dynamic_output=inputs.adaptive_long_form,
        provider_output_ceiling=provider_output,
    )
    return {
        "provider": logical.provider,
        "cardContextLimit": setting,
        "contextCeiling": setting,
        "contextApplied": False,
        "promptTokenEstimate": inputs.prompt_estimate,
        "fallbackReason": "モデルカードのContext上限を内部適合判定へ適用（APIへは未送信）",
        "detectedMemoryGiB": inputs.memory_gib,
        "hardwareName": inputs.hardware_name,
        "adaptiveLongForm": inputs.adaptive_long_form,
        "providerOutputTokenLimit": provider_output,
        **planned,
    }


def other_cloud_profile(logical: Any, inputs: ProfileInputs) -> dict[str, Any]:
    if not inputs.adaptive_long_form:
        return _fixed_default_profile(inputs)
    capabilities = deps.resolve_llm_capabilities(logical.provider, logical.base_url, logical.model)
    limit = capabilities.get("outputTokenLimit")
    return _planned_from_output_limit(inputs, limit if isinstance(limit, int) and limit > 0 else None)
