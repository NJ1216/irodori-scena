from __future__ import annotations

import os
from typing import Any, Callable, Literal

from server.app_deps import Path
from server.registry import deps
from server.modules.anthropic_messages import is_anthropic_base_url
from server.modules.dialogue_text_hygiene import clean_llm_response
from server.modules.llm_call_setup import apply_call_options, begin_call, chat_payload, prepare_call
from server.modules.llm_degeneration import StreamDegenerationStop
from server.modules.llm_official_endpoints import chat_completions_endpoint
from server.modules.llm_usage_ledger import llm_usage_scope
from server.modules.llm_retry_budget import reserve_retry

LOOP_CHECK_EVERY = 256  # received characters between loop checks of a streamed record call (as StreamPublisher)


def complete_text(
    request: Any, *, contract: Any, system: str, user: dict[str, Any], max_tokens: int,
    temperature: float = 0.7, debug_response_path: Path | None = None,
    should_cancel: Callable[[], bool] | None = None, job_id: str | None = None,
    sampling_policy: Literal["creative", "deterministic"] = "creative", feature: str | None = None,
    benchmark_seed: int | None = None,
) -> str:
    return deps.openai_text_completion(
        request, system=system, user=user, max_tokens=max_tokens, temperature=temperature,
        debug_response_path=debug_response_path, should_cancel=should_cancel, job_id=job_id,
        sampling_policy=sampling_policy, feature=feature or contract.name,
        benchmark_seed=benchmark_seed,
    )


def complete_stream_text(
    request: Any, *, contract: Any, system: str, user: dict[str, Any], max_tokens: int,
    temperature: float = 0.7, debug_response_path: Path | None = None,
    on_progress: Callable[[str], None] | None = None,
    loop_detector: Callable[[str], str | None] | None = None,
    should_cancel: Callable[[], bool] | None = None, job_id: str | None = None,
    sampling_policy: Literal["creative", "deterministic"] = "creative", feature: str | None = None,
    benchmark_seed: int | None = None,
) -> str:
    return deps.openai_stream_text_completion(
        request, system=system, user=user, max_tokens=max_tokens, temperature=temperature,
        debug_response_path=debug_response_path, on_progress=on_progress, loop_detector=loop_detector,
        should_cancel=should_cancel, job_id=job_id, sampling_policy=sampling_policy,
        feature=feature or contract.name, benchmark_seed=benchmark_seed,
    )


def strict_transport(request: Any) -> bool:
    """Whether the schema is sent in a strict mode (every property required): everything but Ollama's native format."""
    return request.provider != "ollama"


def optional_fields_transport(request: Any) -> bool:
    """Whether the strict schema may leave fields optional: Anthropic's structured outputs accept optional properties
    (within its per-schema limit), OpenAI's strict mode and the other OpenAI-compatible servers get every key required."""
    return request.provider != "ollama" and is_anthropic_base_url(str(request.base_url))


def _schema_enabled(request: Any, stream: bool) -> bool:
    if os.getenv("SCENA_DISABLE_STRUCTURED_OUTPUT", "").strip() == "1":
        return False
    if deps.ollama_structured_enabled(request):
        return True
    capabilities = deps.resolve_llm_capabilities(request.provider, request.base_url, request.model)
    structured = capabilities.get("structuredOutput") if isinstance(capabilities, dict) else None
    mode = structured.get("streaming" if stream else "nonStreaming") if isinstance(structured, dict) else None
    return isinstance(mode, dict) and mode.get("state") in {"constrained", "schema_validated"}


def _openai_schema_content(request: Any, contract: Any, *, system: str, user: dict[str, Any],
                           max_tokens: int, temperature: float, sampling_policy: str, should_cancel,
                           benchmark_seed: int | None = None, debug_response_path=None) -> tuple[str, Any]:
    # The same preparation as the streamed call: card sampling, thinking off, seed and prompt metrics.
    call = prepare_call(request, system=system, user=user, max_tokens=max_tokens, temperature=temperature,
                        sampling_policy=sampling_policy, feature=contract.name, prompt_cache=contract.prompt_cache)
    observation = begin_call(call, system=system, user=user, feature=contract.name,
                             benchmark_seed=benchmark_seed, debug_response_path=None)
    payload = chat_payload(call.request, system=system, user=user, max_tokens=call.max_tokens, stream=False,
                           response_format=deps.contract_response_format(contract, optional_fields_transport(request)))
    if call.logical.provider == "lmstudio":
        payload["store"] = False
    apply_call_options(payload, call, benchmark_seed)
    response = {}
    with llm_usage_scope(getattr(deps.DRAFT_LLM_THREAD_CONTEXT, "job_id", None), system=system, user=user,
                         provider=call.logical.provider, model=call.logical.model) as ledger:
        response = deps.openai_nonstream_payload(call.request, chat_completions_endpoint(call.request.base_url),
                                                 payload, should_cancel)
        ledger.usage = deps.extract_usage_metrics(response) or None
        ledger.output_text = str(((response.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
    deps.finish_llm_observation(observation, response_path=debug_response_path, provider_tokens=None,
                                provider_usage=ledger.usage if isinstance(ledger.usage, dict) else None)
    message = response.get("choices", [{}])[0].get("message", {})
    return str(message.get("content") or ""), response


def _structured_content(request: Any, contract: Any, *, system: str, user: dict[str, Any],
                        max_tokens: int, temperature: float, sampling_policy: str, should_cancel,
                        benchmark_seed: int | None = None, debug_response_path=None) -> tuple[str, Any]:
    if request.provider != "ollama":
        return _openai_schema_content(request, contract, system=system, user=user, max_tokens=max_tokens,
                                      temperature=temperature, sampling_policy=sampling_policy,
                                      should_cancel=should_cancel, benchmark_seed=benchmark_seed,
                                      debug_response_path=debug_response_path)
    sampling = deps.resolve_sampling_settings(request, temperature, sampling_policy, contract.name)
    deps.DRAFT_LLM_THREAD_CONTEXT.provider_usage = None
    with llm_usage_scope(getattr(deps.DRAFT_LLM_THREAD_CONTEXT, "job_id", None), system=system, user=user,
                         provider=request.provider, model=request.model, from_thread_context=True) as ledger:
        ledger.output_text, _ = deps.ollama_native_completion(
            request, system=system, user=user, max_tokens=max_tokens, sampling=sampling, stream=False,
            should_cancel=should_cancel, format_schema=contract.transport_schema(False),
            benchmark_seed=benchmark_seed, debug_response_path=debug_response_path, feature=contract.name,
        )
    content = ledger.output_text
    usage = getattr(deps.DRAFT_LLM_THREAD_CONTEXT, "provider_usage", None)
    finish = getattr(deps.DRAFT_LLM_THREAD_CONTEXT, "finish_reason", None)
    usage = usage if isinstance(usage, dict) else {}
    return content, {"choices": [{"message": {"content": content}, "finish_reason": finish}],
                     "usage": {"prompt_tokens": usage.get("promptTokens"),
                               "completion_tokens": usage.get("completionTokens"),
                               "total_tokens": usage.get("totalTokens")}}


def _unsupported_schema(error: BaseException) -> bool:
    if isinstance(error, deps.TransportFailure):
        return error.category == "unsupported_parameter" and not error.partial_body
    message = str(error).casefold()
    return any(value in message for value in ("unsupported", "unknown parameter", "response_format"))


def complete_records(
    request: Any, *, contract: Any, system: str, user: dict[str, Any], max_tokens: int,
    temperature: float = 0.7, stream: bool = False,
    on_records: Callable[[list[dict[str, Any]]], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    debug_response_path: Path | None = None,
    sampling_policy: Literal["creative", "deterministic"] = "creative",
    loop_detector: Callable[[str], str | None] | None = None,
    job_id: str | None = None,
    on_progress: Callable[[str], None] | None = None,
    benchmark_seed: int | None = None,
) -> Any:
    schema_mode = not contract.text_only and _schema_enabled(request, stream)
    mode = "schema" if schema_mode else "legacy"
    legacy_system = system
    if schema_mode and contract.schema_system is not None:
        system = contract.schema_system(system, strict_transport(request))  # the legacy fallbacks below keep the original text
    if schema_mode and stream:
        try:
            return _stream_records(
                request, contract, system=system, user=user, max_tokens=max_tokens, temperature=temperature,
                on_records=on_records, should_cancel=should_cancel, debug_response_path=debug_response_path,
                sampling_policy=sampling_policy, loop_detector=loop_detector, job_id=job_id,
                benchmark_seed=benchmark_seed, on_progress=on_progress,
            )
        except Exception as error:
            if not _unsupported_schema(error):
                raise
            reserve_retry(error)
            deps.set_structured_output_state(
                request.provider, request.base_url, request.model, stream=True,
                state="unsupported", reason_code="unsupported_parameter",
            )
            return _legacy_records(
                request, contract, system=legacy_system, user=user, max_tokens=max_tokens,
                temperature=temperature, should_cancel=should_cancel, on_records=on_records,
                debug_response_path=debug_response_path, sampling_policy=sampling_policy,
                stream=True, loop_detector=loop_detector, job_id=job_id, on_progress=on_progress,
                benchmark_seed=benchmark_seed,
            )
    if schema_mode and not stream:
        if debug_response_path is not None:
            deps.write_draft_debug_request(
                debug_response_path, request=request, system=system,
                user={**user, "outputSchema": contract.transport_schema(
                    strict_transport(request), optional_fields_transport(request))}, max_tokens=max_tokens,
                sampling=deps.resolve_sampling_settings(request, temperature, sampling_policy, contract.name),
            )
        try:
            content, payload = _structured_content(
                request, contract, system=system, user=user, max_tokens=max_tokens,
                temperature=temperature, sampling_policy=sampling_policy, should_cancel=should_cancel,
                benchmark_seed=benchmark_seed, debug_response_path=debug_response_path,
            )
        except Exception as error:
            if not _unsupported_schema(error):
                raise
            reserve_retry(error)
            deps.set_structured_output_state(
                request.provider, request.base_url, request.model, stream=stream,
                state="unsupported", reason_code="unsupported_parameter",
            )
            schema_mode = False
            mode = "legacy"
        if not schema_mode:
            return _legacy_records(request, contract, system=legacy_system, user=user, max_tokens=max_tokens,
                                   temperature=temperature, should_cancel=should_cancel, on_records=on_records,
                                   debug_response_path=debug_response_path, sampling_policy=sampling_policy,
                                   benchmark_seed=benchmark_seed)
        content = clean_llm_response(content)
        choice = payload.get("choices", [{}])[0]
        message = choice.get("message", {}) if isinstance(choice, dict) else {}
        headers = payload.get("_transport_headers", {})
        warning = str(headers.get("warning", "")) if isinstance(headers, dict) else ""
        unenforced = "response_format" in warning.casefold() and "not enforced" in warning.casefold()
        if unenforced:
            deps.set_structured_output_state(
                request.provider, request.base_url, request.model, stream=False,
                state="unsupported", reason_code="response_format_unenforced",
            )
        transport = deps.LlmTransportResult(
            content=content, usage=deps.extract_usage_metrics(payload),
            finish_reason=choice.get("finish_reason") if isinstance(choice, dict) else None,
            refusal=message.get("refusal") if isinstance(message, dict) else None,
            response_headers=headers if isinstance(headers, dict) else {},
            partial=choice.get("finish_reason") in {"length", "missing_terminal_event"} if isinstance(choice, dict) else False,
            warnings=("response_format_unenforced",) if unenforced else (),
        )
        if transport.refusal:
            raw_records, truncated = [], transport.partial
        else:
            raw_records, truncated = deps.extract_contract_records(content, contract)
        if debug_response_path is not None:
            deps.write_draft_debug_response(debug_response_path, content)
        records, manifest = deps.merge_record_fields(raw_records, contract)
        if unenforced and not records and contract.legacy_parser:
            legacy = contract.legacy_parser(content)
            records = legacy if isinstance(legacy, list) else []
        if on_records and records:
            on_records(records)
        return deps.LlmContractResult(tuple(records), mode, content, tuple(manifest),
                                      deps.LlmTransportResult(**{**transport.__dict__, "partial": transport.partial or truncated}))
    return _legacy_records(request, contract, system=system, user=user, max_tokens=max_tokens,
                           temperature=temperature, should_cancel=should_cancel, on_records=on_records,
                           debug_response_path=debug_response_path, sampling_policy=sampling_policy,
                           stream=stream, loop_detector=loop_detector, job_id=job_id, on_progress=on_progress,
                           benchmark_seed=benchmark_seed)


def _legacy_records(request: Any, contract: Any, *, system: str, user: dict[str, Any], max_tokens: int,
                    temperature: float, should_cancel, on_records, debug_response_path: Path | None,
                    sampling_policy: str, stream: bool = False, loop_detector=None, job_id=None,
                    on_progress=None, benchmark_seed: int | None = None) -> Any:
    legacy_system = system + (("\n\n" + contract.legacy_suffix) if contract.legacy_suffix else "")
    complete = complete_stream_text if stream else complete_text
    options = {"on_progress": _with_stream_stop(on_progress, contract.stream_stop), "loop_detector": loop_detector} if stream else {}
    stopped = False  # the contract's degeneration stop ended the text stream; the text before the degenerate part is kept
    try:
        content = complete(request, contract=contract, system=legacy_system, user=user,
                           max_tokens=max_tokens, temperature=temperature, should_cancel=should_cancel,
                           debug_response_path=debug_response_path, sampling_policy=sampling_policy,
                           job_id=job_id, benchmark_seed=benchmark_seed, **options)
    except StreamDegenerationStop as stop:
        content, stopped = stop.content, True
    parsed = contract.legacy_parser(content) if contract.legacy_parser else []
    records = parsed if isinstance(parsed, list) else []
    manifest = tuple(
        {"status": "accepted", "owner": record.get(contract.owner_key), "field": key}
        for record in records for key in record if key != contract.owner_key
    )
    if on_records and records:
        on_records(records)
    operator_disabled = os.getenv("SCENA_DISABLE_STRUCTURED_OUTPUT", "").strip() == "1"
    finish = getattr(deps.DRAFT_LLM_THREAD_CONTEXT, "finish_reason", None)
    usage = getattr(deps.DRAFT_LLM_THREAD_CONTEXT, "last_provider_usage", None)
    transport = deps.LlmTransportResult(
        content=content, warnings=(*(("operator_disabled",) if operator_disabled else ()),
                                   *(("degeneration_stop",) if stopped else ())),
        finish_reason=finish, usage=usage if isinstance(usage, dict) else {},
        partial=stopped or finish in {"length", "missing_terminal_event"},
    )
    return deps.LlmContractResult(tuple(records), "legacy", content, manifest, transport)


def _with_stream_stop(on_progress: Callable[[str], None] | None,
                      stream_stop: Callable[[str], None] | None) -> Callable[[str], None] | None:
    """The text stream's progress callback plus the contract's opt-in degeneration stop (as the record stream has)."""
    if stream_stop is None:
        return on_progress

    def progress(content: str) -> None:
        if on_progress:
            on_progress(content)
        stream_stop(content)
    return progress


class _LoopCheck:
    """Re-reading the whole received text on every token would double the per-token work on an ordinary PC, so a
    record stream's loop check runs every LOOP_CHECK_EVERY characters, like StreamPublisher, and once at the end."""

    def __init__(self, contract: Any, loop_detector: Callable[[str], str | None] | None) -> None:
        self.contract, self.loop_detector, self.checked = contract, loop_detector, 0

    def __call__(self, content: str, records: list[dict[str, Any]], *, final: bool = False) -> None:
        contract = self.contract
        if not self.loop_detector or not (contract.loop_source or contract.loop_projection):
            return
        if not final and len(content) - self.checked < LOOP_CHECK_EVERY:
            return
        self.checked = len(content)
        projected = contract.loop_source(content) if contract.loop_source else contract.loop_projection(records)
        reason = self.loop_detector(projected)
        if reason:
            raise deps.DraftStreamLoopError(reason, projected)


def contract_records(content: str, contract: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    """A record stream's text read as at its normal end: the cleaned text, the contract's extractor and its field
    validation. A caller that stopped the stream early reads what it received with this, so each record keeps every
    field that closed before the stop, not the form it had when it first appeared."""
    raw, partial = deps.extract_contract_records(clean_llm_response(content), contract)
    records, manifest = deps.merge_record_fields(raw, contract)
    return records, manifest, partial


def _stream_records(request: Any, contract: Any, *, system: str, user: dict[str, Any], max_tokens: int,
                    temperature: float, on_records, should_cancel, debug_response_path, sampling_policy,
                    loop_detector, job_id, benchmark_seed, on_progress):
    published = 0
    stopped = False  # a degenerate stream was ended on purpose; the text before the degenerate part is kept
    check_loop = _LoopCheck(contract, loop_detector)

    def progress(content: str) -> None:
        nonlocal published
        if on_progress:
            on_progress(content)
        if contract.stream_stop:
            contract.stream_stop(content)
        raw, _ = deps.extract_contract_records(content, contract)
        records, _ = deps.merge_record_fields(raw, contract)
        if on_records and len(records) > published:
            on_records(records[published:])
            published = len(records)
        check_loop(content, records)
    if request.provider == "ollama":
        sampling = deps.resolve_sampling_settings(request, temperature, sampling_policy, contract.name)
        with llm_usage_scope(job_id, system=system, user=user, provider=request.provider, model=request.model,
                             from_thread_context=True) as ledger:
            try:
                ledger.output_text, _ = deps.ollama_native_completion(
                    request, system=system, user=user, max_tokens=max_tokens, sampling=sampling, stream=True,
                    on_progress=progress, loop_detector=None, should_cancel=should_cancel, job_id=job_id,
                    format_schema=contract.transport_schema(False), benchmark_seed=benchmark_seed,
                    debug_response_path=debug_response_path, feature=contract.name,
                )
            except StreamDegenerationStop as stop:
                ledger.output_text, stopped = stop.content, True
        content = ledger.output_text
    else:
        response_format = deps.contract_response_format(contract, optional_fields_transport(request))
        try:
            content = deps.openai_stream_text_completion(
                request, system=system, user=user, max_tokens=max_tokens, temperature=temperature,
                debug_response_path=debug_response_path, on_progress=progress, should_cancel=should_cancel,
                sampling_policy=sampling_policy, feature=contract.name, response_format=response_format,
                prompt_cache=contract.prompt_cache, loop_detector=None, job_id=job_id, benchmark_seed=benchmark_seed,
            )
        except StreamDegenerationStop as stop:
            content, stopped = stop.content, True
    content = clean_llm_response(content)
    records, manifest, partial = contract_records(content, contract)
    check_loop(content, records, final=True)  # the tail received after the last throttled check
    headers = getattr(deps.DRAFT_LLM_THREAD_CONTEXT, "response_headers", {})
    finish_reason = getattr(deps.DRAFT_LLM_THREAD_CONTEXT, "finish_reason", None)
    refusal = getattr(deps.DRAFT_LLM_THREAD_CONTEXT, "refusal", None)
    provider_usage = getattr(deps.DRAFT_LLM_THREAD_CONTEXT, "provider_usage", None)
    if not isinstance(provider_usage, dict):
        provider_usage = getattr(deps.DRAFT_LLM_THREAD_CONTEXT, "last_provider_usage", None)
    warning = str(headers.get("warning", "")) if isinstance(headers, dict) else ""
    unenforced = "response_format" in warning.casefold() and "not enforced" in warning.casefold()
    if unenforced:
        deps.set_structured_output_state(
            request.provider, request.base_url, request.model, stream=True,
            state="unsupported", reason_code="response_format_unenforced",
        )
        if not records and contract.legacy_parser:
            legacy = contract.legacy_parser(content)
            records = legacy if isinstance(legacy, list) else []
    if refusal:
        records = []
    if on_records and len(records) > published:
        on_records(records[published:])
    return deps.LlmContractResult(tuple(records), "schema", content, tuple(manifest),
                                  deps.LlmTransportResult(
                                      content=content,
                                      usage=provider_usage if isinstance(provider_usage, dict) else {},
                                      response_headers=headers if isinstance(headers, dict) else {},
                                      finish_reason=finish_reason, refusal=refusal,
                                      partial=partial or stopped or finish_reason in {"length", "missing_terminal_event"},
                                      warnings=(*(("response_format_unenforced",) if unenforced else ()),
                                                *(("degeneration_stop",) if stopped else ())),
                                  ))


deps.register(__name__, ["complete_records", "complete_stream_text", "complete_text", "contract_records"])
