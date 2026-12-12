"""Usage-ledger recording shared by every LLM transport (OpenAI-compatible, Ollama native, LM Studio native)."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator

from server.modules.llm_token_ratio import prompt_characters, record_token_sample
from server.registry import deps


@dataclass
class UsageLedger:
    """What one LLM call reports to the ledger; a call that raises before filling it records empty output."""

    output_text: str = ""
    usage: Any = None  # explicit usage; wins over the thread context
    total: int | None = None  # the transport's token total, used when the provider sent no breakdown


def provider_usage_or(total: int | None) -> Any:
    """The provider's usage breakdown of the current thread's call, else the transport's token total."""
    metrics = getattr(deps.DRAFT_LLM_THREAD_CONTEXT, "provider_usage", None)
    return metrics if isinstance(metrics, dict) and metrics else total


def record_llm_usage(job_id: str | None, usage: Any, *, system: str, user: dict[str, Any], output_text: str,
                     provider: str, model: str, failed: bool = False) -> None:
    deps.record_draft_llm_usage(job_id, usage, input_estimate=deps.estimate_llm_input_tokens(system, user),
                                output_text=output_text, provider=provider, model=model, failed=failed)
    if isinstance(usage, dict):
        try:  # learning the model's tokens per character must never fail the call it measured
            record_token_sample(model, prompt_characters(system, user), usage.get("promptTokens"))
        except OSError:
            pass


@contextmanager
def llm_usage_scope(job_id: str | None, *, system: str, user: dict[str, Any], provider: str, model: str,
                    from_thread_context: bool = False, track_failure: bool = True) -> Iterator[UsageLedger]:
    """Record one call in the usage ledger when the block ends, whether it returned or raised.

    The block fills the yielded ledger as the response arrives. from_thread_context reads the provider's usage
    breakdown from the thread context when the ledger carries none; track_failure marks an exiting exception."""
    ledger = UsageLedger()
    failed = False
    try:
        yield ledger
    except BaseException:
        failed = track_failure
        raise
    finally:
        usage = ledger.usage
        if usage is None:
            usage = provider_usage_or(ledger.total) if from_thread_context else ledger.total
        record_llm_usage(job_id, usage, system=system, user=user, output_text=ledger.output_text,
                         provider=provider, model=model, failed=failed)
