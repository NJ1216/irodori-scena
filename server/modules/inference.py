from __future__ import annotations

from contextlib import nullcontext
from server.scena_mlx_lora import supports_lora_model
from server.file_lock import lock_exclusive, unlock
import signal
import sys

import psutil

from server.app_deps import (
    atexit,
    os,
    subprocess,
    threading,
    Path,
    Any,
    Callable,
    HTTPException,
)
from server.registry import deps
from server.modules.llm_runtime_binding import LOCK as RUNTIME_SERIALIZATION, serialized
from server.modules.speech_rate_range import clamp_speech_rate
from server.modules.v5_pace import V5_DURATION_SCALE, is_v5, with_pace_scope
from server.modules.v5_synthesis_request import v5_request
from server.modules.worker_exchange import generation_response, keeps_worker, preparation_response

INFERENCE_SYNTHESIS_LOCK = threading.Lock()
INFERENCE_METAL_BYTES: int | None = None
INFERENCE_WORKER_FAILED = False
_INFERENCE_THREAD_EXECUTION = threading.local()
LAST_INFERENCE_EXECUTION: dict[str, Any] = {"optimizationProfile": "upstream-eager"}


def _runtime_serialization():
    """Keep Windows runtimes exclusive without stalling macOS API reads."""
    return RUNTIME_SERIALIZATION if sys.platform == "win32" else nullcontext()


def _observed_engine_commit(runtime: dict[str, Any], engine: Path) -> str:
    configured = str(runtime["engine"].get("commit") or "")
    if runtime["engine"].get("source") != "external-library":
        return configured
    try:
        observed = subprocess.check_output(
            ["git", "-C", str(engine), "rev-parse", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=3,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return ""
    return observed if len(observed) == 40 and all(char in "0123456789abcdef" for char in observed) else ""


def _model_tokenizer_path(model: dict[str, Any]) -> Path:
    configured = str(model.get("tokenizerPath") or "").strip()
    if configured:
        return Path(configured)
    return Path(str(model["path"])) / "tokenizer"


def engine_dir() -> Path:
    runtime = deps.selected_tts_runtime()
    if runtime is None or runtime.get("model") is None:
        raise HTTPException(status_code=409, detail="このプロジェクトで使用する音声モデルが見つかりません。音声モデルを選択または追加してください。")
    if runtime["model"].get("backend") == "mlx":
        return deps.PROJECT_ROOT
    configured = runtime["engine"].get("path")
    path = Path(str(configured)).expanduser()
    resolved = path.resolve()
    if not (resolved / "infer.py").is_file():
        raise HTTPException(
            status_code=503,
            detail="Irodori-TTS was not found. Set IRODORI_TTS_ENGINE_DIR or place the engine at ../_ExternalRepos/Irodori-TTS.",
        )
    return resolved


WORKER_GRACEFUL_EXIT_SECONDS = 3


def stop_inference_worker_locked(*, graceful: bool = True) -> None:
    """Stop the worker while ``INFERENCE_WORKER_LOCK`` is held.

    An idle worker leaves its loop when stdin closes and removes its runtime
    directories on the way out. Callers that stop a busy or broken worker pass
    ``graceful=False``: waiting for stdin would only delay the interruption.
    """
    global INFERENCE_METAL_BYTES, INFERENCE_WORKER_FAILED
    worker = deps.INFERENCE_WORKER
    generation = deps.memory_generation("tts")
    INFERENCE_WORKER_FAILED = worker is not None
    if graceful and worker is not None and worker.poll() is None:
        try:
            worker.stdin.close()
            worker.wait(timeout=WORKER_GRACEFUL_EXIT_SECONDS)
        except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
            pass
    if worker is not None and worker.poll() is None:
        # SIGTERM can stall in a native call; ungraceful stops kill at once (startup sweep cleans up).
        worker.terminate() if graceful else worker.kill()
        try:
            worker.wait(timeout=5)
        except subprocess.TimeoutExpired:
            worker.kill()
            worker.wait(timeout=5)
    # A failed stop keeps its process and ownership visible for a later retry.
    if deps.INFERENCE_WORKER is worker:
        deps.INFERENCE_WORKER = None
        INFERENCE_METAL_BYTES = None
        INFERENCE_WORKER_FAILED = False
        deps.release_memory("tts", generation=generation)


@serialized
def shutdown_inference_worker() -> None:
    with deps.INFERENCE_WORKER_LOCK:
        stop_inference_worker_locked()


def tts_metal_memory() -> int | None:
    worker = deps.INFERENCE_WORKER
    if worker is None or worker.poll() is not None:
        return 0
    return INFERENCE_METAL_BYTES


def _record_inference_metal(metric: object) -> None:
    global INFERENCE_METAL_BYTES
    if isinstance(metric, int) and not isinstance(metric, bool):
        INFERENCE_METAL_BYTES = max(0, metric)


atexit.register(shutdown_inference_worker)


@deps.app.post("/api/inference/interaction-lease")
def interaction_lease() -> dict[str, bool]:
    deps.note_tts_interaction()
    worker = deps.INFERENCE_WORKER
    if worker is not None and worker.poll() is None and hasattr(signal, "SIGUSR1"):
        try:
            os.kill(worker.pid, signal.SIGUSR1)
        except ProcessLookupError:
            pass
    return {"ok": True}


def _managed_watermark_dir() -> Path:
    """The pinned watermark files, completed first for installs that predate them; without them the runtime is incomplete."""
    try:
        return deps.ensure_watermark_assets()
    except Exception as error:  # noqa: BLE001 - any failure (offline, integrity, disk) leaves the runtime incomplete, like a missing Codec
        raise HTTPException(status_code=409, detail="選択中の音声モデルに必要なmodel、Codec、tokenizerが揃っていません。") from error


def inference_worker_locked(engine: Path) -> subprocess.Popen[str]:
    """Return a live persistent inference process while its lock is held."""
    global INFERENCE_METAL_BYTES
    if INFERENCE_WORKER_FAILED:
        stop_inference_worker_locked()
    if deps.INFERENCE_WORKER is not None and deps.INFERENCE_WORKER.poll() is None:
        return deps.INFERENCE_WORKER
    deps.INFERENCE_WORKER = None
    runtime = deps.selected_tts_runtime()
    if runtime is None or runtime.get("model") is None:
        raise HTTPException(status_code=409, detail="このプロジェクトで使用する音声モデルが見つかりません。")
    model = runtime["model"]
    mlx = model.get("backend") == "mlx"
    worker_script = deps.PROJECT_ROOT / "server" / worker_script_name(mlx, deps.selected_model_capabilities() or {})
    python = runtime["engine"].get("pythonPath")
    if not python:
        raise HTTPException(status_code=409, detail="選択中の音声モデルに対応するPython環境がありません。")
    command = [str(python), str(worker_script)]
    worker_env = {**os.environ, "IRODORI_TTS_ENGINE_DIR": str(engine), "PYTHONIOENCODING": "utf-8"}
    if mlx:
        model_root = Path(str(model.get("mlxAssetsPath") or model["path"]))
        required = (model_root / "model.safetensors", model_root / "dacvae" / "model.safetensors", model_root / "tokenizer")
        if not all(path.exists() for path in required):
            raise HTTPException(status_code=409, detail="選択中のMLXモデルに必要な資産が揃っていません。")
        worker_env.update(IRODORI_TTS_MODEL_PATH=str(model_root),
                          IRODORI_TTS_BASE_REPO=str(model.get("baseModelRepo") or model.get("repo") or ""),
                          IRODORI_TTS_BASE_REVISION=str(model.get("baseModelRevision") or model.get("revision") or ""),
                          IRODORI_TTS_ARTIFACT_REPO=str(model.get("repo") or ""),
                          IRODORI_TTS_ARTIFACT_REVISION=str(model.get("revision") or ""))
        if supports_lora_model(model) and model.get("variantId") == "mlx-fp16":
            worker_env.update(IRODORI_TTS_CODEC_ARTIFACT_REPO=str(model.get("repo") or ""),
                              IRODORI_TTS_CODEC_ARTIFACT_REVISION=str(model.get("revision") or ""))
        if model.get("variantId") == "mlx-fp32":
            worker_env["IRODORI_TTS_FP32_CHECKPOINT"] = str(Path(str(model["path"])) / "model.safetensors")
            worker_env.update(IRODORI_TTS_CODEC_ARTIFACT_REPO=str(model.get("mlxAssetsRepo") or ""),
                              IRODORI_TTS_CODEC_ARTIFACT_REVISION=str(model.get("mlxAssetsRevision") or ""))
        worker_env.update(IRODORI_TTS_VARIANT_ID=str(model.get("variantId")), IRODORI_TTS_PRECISION=str(model.get("precision")), IRODORI_TTS_OPTIMIZATION_PROFILE=str(model.get("optimizationProfile")),
                          IRODORI_TTS_RUNTIME_ENGINE_ID=str(runtime["engine"].get("id") or ""))
    else:
        worker_env.update(IRODORI_TTS_ENGINE_DIR=str(engine))
    checkpoint = Path(str(model["path"])) / str(model.get("checkpointFile") or "model.safetensors")
    codec = Path(str(model["codecPath"]))
    codec = codec / "weights.pth" if codec.is_dir() else codec
    tokenizer = _model_tokenizer_path(model)
    if not mlx and (not checkpoint.is_file() or not codec.is_file() or not tokenizer.exists()):
        raise HTTPException(status_code=409, detail="選択中の音声モデルに必要なmodel、Codec、tokenizerが揃っていません。")
    if not mlx:
        worker_env.update(IRODORI_TTS_CHECKPOINT=str(checkpoint), IRODORI_TTS_CODEC=str(codec),
                      IRODORI_TTS_TOKENIZER=str(tokenizer),
                      IRODORI_TTS_ENGINE_COMMIT=_observed_engine_commit(runtime, engine),
                      IRODORI_TTS_MODEL_IDENTITY=f"{model.get('repo')}@{model.get('revision')}",
                      IRODORI_TTS_VARIANT_ID=str(model.get("variantId") or "pytorch-fp32"),
                      IRODORI_TTS_COMPUTE_PRECISION=str(model.get("computePrecision") or "fp32"))
        worker_env["IRODORI_TTS_WATERMARK_DIR"] = str(_managed_watermark_dir())
        worker_env["IRODORI_TTS_CUDA_CALIBRATION"] = str(deps.DATA_ROOT / "tts" / "cuda-acceleration-calibration.json")
        if cores := psutil.cpu_count(logical=False):
            worker_env["IRODORI_TTS_CPU_THREADS"] = str(cores)
    try:
        deps.INFERENCE_WORKER = subprocess.Popen(
            command,
            cwd=engine,
            env=worker_env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
    except OSError as error:
        raise HTTPException(status_code=500, detail="Irodori-TTS worker could not be started.") from error
    INFERENCE_METAL_BYTES = 0
    return deps.INFERENCE_WORKER


runtime_serialization = _runtime_serialization


def _exchange_response(worker, request, should_cancel=None):
    global INFERENCE_WORKER_FAILED
    try:
        if request["operation"] == "prepare":
            return preparation_response(worker, request)
        return generation_response(worker, request, should_cancel)
    except Exception as error:
        if keeps_worker(error):
            raise
        INFERENCE_WORKER_FAILED = True
        try:
            stop_inference_worker_locked(graceful=False)
        except Exception:
            # Best-effort cleanup: keep the exchange failure (GenerationCancelled) for the route.
            pass
        raise


exchange_worker_request = _exchange_response


def _exchange_with_selected_worker(engine: Path, request: dict[str, Any], *, background: bool,
                                   should_cancel: Callable[[], bool] | None = None) -> dict[str, Any]:
    """Send one request to the selected model's worker, starting it if needed (preload and generation)."""
    with deps.INFERENCE_WORKER_LOCK:
        worker = inference_worker_locked(engine)
        deps.set_worker_background(worker, background)  # a generation takes back a background-loaded worker
        response = _exchange_response(worker, request, should_cancel)
        _record_inference_metal((response.get("metrics") or {}).get("mpsDriverAllocatedBytes"))
        return response


def worker_script_name(mlx: bool, capabilities: dict[str, Any]) -> str:
    """The v5 (tag-expression) models run on their own upstream-eager worker."""
    if mlx:
        return "mlx_irodori_worker.py"
    return "irodori_v5_worker.py" if capabilities.get("expressionControl") == "tags" else "irodori_worker.py"


def _selected_model() -> dict[str, Any]:
    return (deps.selected_tts_runtime() or {}).get("model") or {}


DEFAULT_CFG = {"textCfg": 3.0, "voiceCfg": 5.0, "captionCfg": 3.0}


def synthesis_request(
    *,
    text: str,
    caption: str | None,
    output: str | None,
    seed: int,
    ref_wav: str | None,
    quality: str,
    generation_settings: dict[str, Any] | None,
    num_candidates: int,
    lora_adapter: dict[str, Any] | None,
    capabilities: dict[str, Any],
    caption_role: str = "style",
    style_caption: str | None = None,
) -> dict[str, Any]:
    """Build the worker request; quality decides steps and schedule for every caller."""
    generation_settings = generation_settings or {}
    is_meanflow = capabilities.get("flowParameterization") == "meanflow"
    default_steps = 40 if quality == "quality" else 8 if quality == "turbo" else 16
    steps = int(capabilities.get("fixedSteps") or generation_settings.get("steps", default_steps))
    # Every synthesis (lines, Voice Design, previews) gets 話速 inside the engine's range (speech_rate_range.py).
    speech_rate = clamp_speech_rate(generation_settings.get("speechRate"), 1.2, v5=is_v5(capabilities))
    seconds = deps.normalize_target_duration(generation_settings.get("targetDurationSeconds"))
    if is_v5(capabilities):
        # v5: the predictor sets the length and 話速 travels as a whole-line pace scope (v5_pace.py); a
        # target duration is the author's exact length, so 話速 is not applied on top of it. Only the cut-tail
        # retry (v5_take_recovery.py) sends another duration scale.
        return v5_request(
            text=text if seconds is not None else with_pace_scope(text, speech_rate), caption=caption,
            output=output, seed=seed, ref_wav=ref_wav, quality=quality,
            settings=generation_settings, steps=steps, duration_scale=float(generation_settings.get("v5DurationScale", V5_DURATION_SCALE)), seconds=seconds,
            num_candidates=num_candidates, capabilities=capabilities, caption_role=caption_role,
            style_caption=style_caption,
        )
    duration_scale = round(1 / speech_rate, 4)
    request = {
        "operation": "synthesize",
        "text": text,
        "caption": caption,
        "output": output,
        "seed": seed,
        "refWav": ref_wav,
        "steps": steps,
        "durationScale": duration_scale,
        "seconds": seconds,
        "numCandidates": num_candidates,
        "loraAdapter": lora_adapter,
    }
    if not is_meanflow:
        request.update({
            **{key: float(generation_settings.get(key, value)) for key, value in DEFAULT_CFG.items()},
            "schedule": "linear" if quality == "quality" else "sway",
        })
    return request


def _run_irodori(
    *,
    text: str,
    caption: str | None,
    output: Path,
    seed: int,
    ref_wav: Path | None,
    quality: str,
    generation_settings: dict[str, Any] | None = None,
    num_candidates: int = 1,
    lora_adapter: dict[str, Any] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    caption_role: str = "style",
    style_caption: str | None = None,
) -> list[Path]:
    global INFERENCE_METAL_BYTES, LAST_INFERENCE_EXECUTION
    engine = engine_dir()
    if lora_adapter and not supports_lora_model(_selected_model()):
        raise HTTPException(status_code=409, detail="LoRAは公式v4.1 Smallの固定MLX FP16／FP32構成で利用できます。音声モデル設定で選択してください。")
    output.parent.mkdir(parents=True, exist_ok=True)
    request = synthesis_request(
        text=text, caption=caption, output=str(output), seed=seed, ref_wav=str(ref_wav) if ref_wav else None,
        quality=quality, generation_settings=generation_settings, num_candidates=num_candidates,
        lora_adapter=lora_adapter, capabilities=deps.selected_model_capabilities() or {},
        caption_role=caption_role, style_caption=style_caption,
    )
    response = _exchange_with_selected_worker(engine, request, background=False, should_cancel=should_cancel)
    execution = response.get("execution")
    LAST_INFERENCE_EXECUTION = dict(execution) if isinstance(execution, dict) else {"optimizationProfile": "upstream-eager", "fallbackReason": "missing-worker-metadata"}
    runtime_model = _selected_model()
    LAST_INFERENCE_EXECUTION.update({
        "variantId": runtime_model.get("variantId", "pytorch-fp32"),
        "backend": runtime_model.get("backend", "pytorch"),
        "artifactRepo": runtime_model.get("repo"),
        "artifactRevision": runtime_model.get("revision"),
        "precision": runtime_model.get("precision", LAST_INFERENCE_EXECUTION.get("precision", "FP32")),
    })
    _INFERENCE_THREAD_EXECUTION.value = dict(LAST_INFERENCE_EXECUTION)
    outputs = [Path(item) for item in response.get("outputs", [])]
    if len(outputs) != num_candidates or not all((path.is_file() for path in outputs)):
        raise HTTPException(status_code=500, detail="Irodori-TTS did not produce the expected WAV files.")
    return outputs


def prepare_irodori_worker(*, coexist: bool = False) -> None:
    """Load all selected assets and run one short, unsaved MPS inference."""
    with _runtime_serialization():
        deps.acquire_tts_memory("Irodori-TTS準備", coexist=coexist)
        engine = engine_dir()
        capabilities = deps.selected_model_capabilities() or {}
        if capabilities.get("captionKind") == "voice+style":
            request = v5_request(
                text="準備します。", caption=None, output=None, seed=0, ref_wav=None, quality="fast", settings={},
                steps=4, duration_scale=1.0, seconds=None, num_candidates=1, capabilities=capabilities,
                caption_role="style", operation="prepare",
            )
            _exchange_with_selected_worker(engine, request, background=True)
            return
        is_meanflow = capabilities.get("flowParameterization") == "meanflow"
        request = {
            "operation": "prepare", "text": "準備します。", "caption": None, "output": None,
            "seed": 0, "refWav": None, "steps": int(capabilities.get("fixedSteps") or 1),
            "durationScale": 1.0, "numCandidates": 1,
        }
        if not is_meanflow:
            request.update({**DEFAULT_CFG, "schedule": "sway"})
        _exchange_with_selected_worker(engine, request, background=True)


def last_inference_execution() -> dict[str, Any]:
    return dict(getattr(_INFERENCE_THREAD_EXECUTION, "value", {"optimizationProfile": "upstream-eager"}))


def run_irodori(
    *,
    text: str,
    caption: str | None,
    output: Path,
    seed: int,
    ref_wav: Path | None,
    quality: str,
    generation_settings: dict[str, Any] | None = None,
    num_candidates: int = 1,
    lora_adapter: dict[str, Any] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    caption_role: str = "style",
    style_caption: str | None = None,
) -> list[Path]:
    """Run exactly one Irodori-TTS synthesis at a time; never queue a second one."""
    if not INFERENCE_SYNTHESIS_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=409, detail={
            "code": "operation_conflict",
            "message": "Irodori-TTSの音声合成を実行中です。完了または停止後に再試行してください。",
        })
    try:
        deps.set_worker_background(deps.INFERENCE_WORKER, False)  # before waiting for a background load
        with _runtime_serialization():
            return _run_with_memory(text=text, caption=caption, output=output, seed=seed, ref_wav=ref_wav,
                                    quality=quality, generation_settings=generation_settings,
                                    num_candidates=num_candidates, lora_adapter=lora_adapter, should_cancel=should_cancel,
                                    caption_role=caption_role, style_caption=style_caption)
    finally:
        INFERENCE_SYNTHESIS_LOCK.release()


def _run_with_memory(**kwargs) -> list[Path]:
    lock_file = None
    locked = False
    try:
        deps.acquire_tts_memory("Irodori-TTS音声生成")
        deps.mark_tts_in_use(_selected_model().get("id"))
        lock_path = deps.MEDIA_ROOT / ".irodori-synthesis.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_file = lock_path.open("a+")
        try:
            lock_exclusive(lock_file)
            locked = True
        except BlockingIOError as error:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "operation_conflict",
                    "message": "別のアプリプロセスでIrodori-TTSの音声合成を実行中です。",
                },
            ) from error
        return _run_irodori(**kwargs)
    finally:
        if lock_file is not None:
            if locked:
                unlock(lock_file)
            lock_file.close()
        worker = deps.INFERENCE_WORKER
        if worker is None or worker.poll() is not None:
            deps.release_memory("tts")
        elif not INFERENCE_WORKER_FAILED:
            deps.mark_tts_ready(_selected_model().get("id"))


deps.register(
    __name__,
    [
        "engine_dir",
        "exchange_worker_request",
        "inference_worker_locked",
        "INFERENCE_SYNTHESIS_LOCK",
        "runtime_serialization",
        "synthesis_request",
        "run_irodori",
        "last_inference_execution",
        "prepare_irodori_worker",
        "interaction_lease",
        "shutdown_inference_worker",
        "tts_metal_memory",
        "stop_inference_worker_locked",
    ],
)
