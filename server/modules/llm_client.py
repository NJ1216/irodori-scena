from __future__ import annotations

from typing import Any, Callable, Literal
import sys

from server.app_deps import HTTPException, Path, http, json, urllib
from server.registry import deps
from server.modules.llm_response_reading import (  # noqa: F401 - registered below
    _lmstudio_stream_result,
    _non_stream_response_content,
    _read_text_completion_response,
    _stream_response_content,
    extract_total_tokens,
    extract_usage_metrics,
)
from server.modules.windows_external_memory import windows_accelerator_handoff
from server.modules.anthropic_messages import anthropic_headers, anthropic_models_url, is_anthropic_base_url, model_ids
from server.modules.llm_call_setup import (
    apply_call_options as _apply_call_options,
    begin_call as _begin_call,
    chat_payload,
    prepare_call,
)
from server.modules.llm_official_endpoints import chat_completions_endpoint, chat_model_ids
from server.modules.llm_usage_ledger import record_llm_usage
from server.modules.llm_degeneration import StreamDegenerationStop

def request_headers(api_key: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if api_key == deps.KEYCHAIN_API_KEY_MARKER:
        api_key = deps.read_connection_api_key()
        if not api_key:
            raise HTTPException(status_code=422, detail="API Key が未設定です。接続ページで設定してください。")
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    return headers


def list_llm_models(request: deps.ModelListRequest) -> list[str]:
    if request.provider == "scena-local":
        root = deps.LOCAL_LLM_ROOT / "models"
        managed = [item.name for item in root.iterdir() if item.is_dir()] if root.is_dir() else []
        external = [str(item["id"]) for item in deps.external_local_llm_models() if item["pathAvailable"]]
        return [*managed, *external]
    base = request.base_url.rstrip("/")
    if getattr(request, "provider", "openai") == "ollama":
        endpoint = f"{deps.ollama_api_root(base)}/api/tags"
    elif request.provider == "lmstudio":
        return deps.list_lmstudio_models(request)
    elif is_anthropic_base_url(base):
        return _list_anthropic_models(request)
    else:
        endpoint = base if base.endswith("/models") else f"{base}/models"
    payload = _fetch_model_page(endpoint, request_headers(request.api_key))
    items = payload.get("models", []) if request.provider == "ollama" else payload.get("data", [])
    names = [
        str(item.get("name") or item.get("model") or item.get("id") or "").strip()
        for item in items
        if isinstance(item, dict)
    ]
    return sorted(set(chat_model_ids(base, [name for name in names if name])))


def _fetch_model_page(endpoint: str, headers: dict[str, str]) -> Any:
    call = urllib.request.Request(endpoint, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(call, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise HTTPException(status_code=502, detail=str(deps.classify_http_failure(error.code, detail, stage="model list"))) from error
    except OSError as error:
        raise HTTPException(status_code=502, detail=str(deps.connection_failure(error))) from error


def _list_anthropic_models(request: deps.ModelListRequest) -> list[str]:
    """Anthropic's Models API pages with x-api-key; the bearer header is never sent there."""
    headers = anthropic_headers(request_headers(request.api_key))
    names: list[str] = []
    after: str | None = None
    for _ in range(20):
        ids, after = model_ids(_fetch_model_page(anthropic_models_url(after), headers))
        names.extend(ids)
        if not after:
            break
    return sorted(set(names))

def _lmstudio_json_result(
    request: deps.DraftRequest, *, system: str, user: dict[str, Any], max_tokens: int, temperature: float,
    allow_plain_draft: bool, return_content: bool, debug_response_path: Path | None,
    should_cancel: Callable[[], bool] | None, job_id: str | None, sampling: dict[str, Any],
) -> dict[str, Any] | str:
    deps.DRAFT_LLM_THREAD_CONTEXT.provider_usage = None
    deps.DRAFT_LLM_THREAD_CONTEXT.last_provider_usage = None
    if debug_response_path is not None:
        deps.write_draft_debug_request(debug_response_path, request=request, system=system, user=user, max_tokens=max_tokens, sampling=sampling)
    content, usage = deps.retry_after_context_change(lambda: deps.lmstudio_json_completion(
        request, system=system, user=user, max_tokens=max_tokens, sampling=sampling, should_cancel=should_cancel))
    record_llm_usage(job_id, usage, system=system, user=user, output_text=content,
                     provider=request.provider, model=request.model)
    if debug_response_path is not None:
        deps.write_draft_debug_response(debug_response_path, content)
    if return_content:
        return content
    return deps.parse_json_content(content, allow_plain_draft=allow_plain_draft)


@windows_accelerator_handoff
def openai_json_completion(
    request: deps.DraftRequest,
    *,
    system: str,
    user: dict[str, Any],
    max_tokens: int,
    temperature: float = 0.75,
    allow_plain_draft: bool = False,
    return_content: bool = False,
    debug_response_path: Path | None = None,
    should_cancel: Callable[[], bool] | None = None,
    job_id: str | None = None,
    sampling_policy: Literal["creative", "deterministic"] = "creative",
    feature: str = "llm-json",
    benchmark_seed: int | None = None,
) -> dict[str, Any] | str:
    call = prepare_call(request, system=system, user=user, max_tokens=max_tokens, temperature=temperature,
                        sampling_policy=sampling_policy, feature=feature)
    if call.request.provider == "lmstudio":
        return _lmstudio_json_result(call.request, system=system, user=user, max_tokens=call.max_tokens, temperature=temperature,
                                     allow_plain_draft=allow_plain_draft, return_content=return_content,
                                     debug_response_path=debug_response_path, should_cancel=should_cancel, job_id=job_id, sampling=call.sampling)
    if deps.ollama_native_enabled(call.request):
        return deps.ollama_native_json_result(call.request, system=system, user=user, max_tokens=call.max_tokens,
            allow_plain_draft=allow_plain_draft, return_content=return_content, debug_response_path=debug_response_path,
            should_cancel=should_cancel, job_id=job_id, sampling=call.sampling, benchmark_seed=benchmark_seed)
    observation = _begin_call(call, system=system, user=user, feature=feature, benchmark_seed=benchmark_seed,
                              debug_response_path=debug_response_path)
    endpoint = chat_completions_endpoint(call.request.base_url)
    payload = chat_payload(call.request, system=system, user=user, max_tokens=call.max_tokens, stream=False)
    _apply_call_options(payload, call, benchmark_seed)
    usage_identity = {"system": system, "user": user, "provider": call.logical.provider, "model": call.logical.model}
    try:
        response_payload = deps.openai_nonstream_payload(call.request, endpoint, payload, should_cancel)
    except Exception:
        record_llm_usage(job_id, None, output_text="", failed=True, **usage_identity)
        raise
    usage_metrics = extract_usage_metrics(response_payload)
    deps.finish_llm_observation(
        observation, response_path=debug_response_path,
        provider_tokens=extract_total_tokens(response_payload), provider_usage=usage_metrics,
    )
    try:
        content = response_payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as error:
        raise deps.TransportFailure("invalid_response", "response") from error
    record_llm_usage(job_id, usage_metrics, output_text=str(content), **usage_identity)
    if debug_response_path is not None:
        deps.write_draft_debug_response(debug_response_path, content)
    if return_content:
        return str(content)
    return deps.parse_json_content(content, allow_plain_draft=allow_plain_draft)


def openai_text_completion(
    request: deps.DraftRequest, *, system: str,
    user: dict[str, Any],
    max_tokens: int,
    temperature: float = 0.7,
    debug_response_path: Path | None = None,
    should_cancel: Callable[[], bool] | None = None, job_id: str | None = None,
    sampling_policy: Literal["creative", "deterministic"] = "creative",
    feature: str = "llm-text", benchmark_seed: int | None = None,
) -> tuple[str, int | None]:
    result = openai_json_completion(
        request,
        system=system,
        user=user,
        max_tokens=max_tokens,
        temperature=temperature,
        return_content=True,
        debug_response_path=debug_response_path,
        should_cancel=should_cancel,
        job_id=job_id,
        sampling_policy=sampling_policy,
        feature=feature,
        benchmark_seed=benchmark_seed,
    )
    return str(result)


def _log_stream_cancelled(path: Path | None, content: str) -> None:
    deps.write_llm_stream_diagnostic(path, "request_cancelled", details={"receivedCharacters": len(content)})


def _log_stream_failed(path: Path | None, content: str, error: Exception) -> None:
    details: dict[str, Any] = {"errorType": type(error).__name__, "receivedCharacters": len(content)}
    if isinstance(error, StreamDegenerationStop):
        details["reason"] = error.reason  # receivedCharacters then counts the kept text before the degenerate part
    deps.write_llm_stream_diagnostic(path, "request_failed", details=details)


@windows_accelerator_handoff
def openai_stream_text_completion(
    request: deps.DraftRequest,
    *,
    system: str,
    user: dict[str, Any],
    max_tokens: int,
    temperature: float = 0.7,
    debug_response_path: Path | None = None,
    on_progress: Callable[[str], None] | None = None,
    loop_detector: Callable[[str], str | None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    job_id: str | None = None,
    sampling_policy: Literal["creative", "deterministic"] = "creative",
    feature: str = "llm-stream",
    benchmark_seed: int | None = None,
    response_format: dict[str, Any] | None = None,
    prompt_cache: bool = True,
) -> str:
    call = prepare_call(request, system=system, user=user, max_tokens=max_tokens, temperature=temperature,
                        sampling_policy=sampling_policy, feature=feature, prompt_cache=prompt_cache)
    deps.DRAFT_LLM_THREAD_CONTEXT.finish_reason = None
    deps.DRAFT_LLM_THREAD_CONTEXT.refusal = None
    if call.request.provider == "lmstudio" and response_format is None:
        return _lmstudio_stream_result(call.request, system=system, user=user, max_tokens=call.max_tokens, temperature=temperature,
                                       debug_response_path=debug_response_path, on_progress=on_progress,
                                       loop_detector=loop_detector, should_cancel=should_cancel, job_id=job_id, sampling=call.sampling)
    if deps.ollama_native_enabled(call.request) and response_format is None:
        return deps.ollama_native_stream_result(call.request, system=system, user=user, max_tokens=call.max_tokens,
            debug_response_path=debug_response_path, on_progress=on_progress, loop_detector=loop_detector,
            should_cancel=should_cancel, job_id=job_id, sampling=call.sampling, benchmark_seed=benchmark_seed)
    observation = _begin_call(call, system=system, user=user, feature=feature, benchmark_seed=benchmark_seed,
                              debug_response_path=debug_response_path)
    endpoint = chat_completions_endpoint(call.request.base_url)
    payload = chat_payload(call.request, system=system, user=user, max_tokens=call.max_tokens, stream=True,
                           response_format=response_format)
    if response_format is not None and call.logical.provider == "lmstudio":
        payload["store"] = False
    _apply_call_options(payload, call, benchmark_seed)
    content = ""
    usage: int | None = None
    try:
        content, usage = deps.openai_stream_response(
            call.request,
            endpoint=endpoint,
            payload=payload,
            debug_response_path=debug_response_path,
            on_progress=on_progress,
            loop_detector=loop_detector,
            should_cancel=should_cancel,
            read_response=_read_text_completion_response,
        )
    except deps.GenerationCancelled:
        _log_stream_cancelled(debug_response_path, content)
        raise
    except StreamDegenerationStop as stop:
        content = stop.content  # the debug record and the ledger keep what was streamed before the degenerate part
        _log_stream_failed(debug_response_path, content, stop)
        raise
    except (OSError, ValueError, http.client.HTTPException) as error:
        if deps._cancel_requested(should_cancel):
            _log_stream_cancelled(debug_response_path, content)
            raise deps.GenerationCancelled("台本生成をキャンセルしました。") from error
        _log_stream_failed(debug_response_path, content, error)
        raise deps.connection_failure(error) from error
    except Exception as error:
        _log_stream_failed(debug_response_path, content, error)
        raise
    else:
        deps.write_llm_stream_diagnostic(
            debug_response_path,
            "response_completed",
            details={"receivedCharacters": len(content), "totalTokens": usage},
        )
    finally:
        provider_usage = getattr(deps.DRAFT_LLM_THREAD_CONTEXT, "provider_usage", None)
        deps.finish_llm_observation(
            observation, response_path=debug_response_path, provider_tokens=usage,
            provider_usage=provider_usage if isinstance(provider_usage, dict) else None,
        )
        deps.DRAFT_LLM_THREAD_CONTEXT.last_provider_usage = provider_usage
        deps.DRAFT_LLM_THREAD_CONTEXT.provider_usage = None
        # A degeneration stop is the app ending a stream it then reads: the provider sends no usage chunk for the
        # cut stream, so the call is counted from the sent prompt and the kept text (as the Ollama path does).
        raised = sys.exc_info()[0]
        record_llm_usage(job_id, provider_usage if isinstance(provider_usage, dict) and provider_usage else usage,
                         system=system, user=user, output_text=content, provider=call.logical.provider,
                         model=call.logical.model,
                         failed=raised is not None and not issubclass(raised, StreamDegenerationStop))
        if debug_response_path is not None:
            deps.write_draft_debug_response(debug_response_path, content)
    if on_progress:
        on_progress(content)
    if not content.strip() and not getattr(deps.DRAFT_LLM_THREAD_CONTEXT, "refusal", None):
        raise deps.TransportFailure("invalid_response", "response")
    return content

deps.register(
    __name__,
    ["extract_total_tokens", "extract_usage_metrics", "list_llm_models", "openai_json_completion",
     "openai_stream_text_completion", "openai_text_completion", "request_headers"],
)
