"""Long-lived Irodori-TTS v5 worker for irodori SCENA.

Same JSON-lines loop and response shape as `irodori_worker.py`.  v5 uses the
upstream API directly (`InferenceRuntime.from_key`, `runtime.synthesize`,
`save_wav`) through SCENA's v5 acceleration boundary, which stays upstream eager
until a candidate is promoted for the platform.  Nothing here imports torch or
the engine at import time, so the pure request mapping can be tested without an
engine.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import re
import shutil
import signal
import sys
import tempfile
import traceback
from pathlib import Path
from typing import Any

try:
    from irodori_cuda_calibration import CalibrationStore
    from irodori_load_adapter import v5_load_scope
    from irodori_watermark import install_managed_watermark
    from irodori_v5_acceleration import (
        calibration_needed, clear_worker_caches, platform_of, promoted_candidates, release_cuda_headroom,
        run as run_v5_adapter,
    )
except ImportError:
    from server.irodori_cuda_calibration import CalibrationStore
    from server.irodori_load_adapter import v5_load_scope
    from server.irodori_watermark import install_managed_watermark
    from server.irodori_v5_acceleration import (
        calibration_needed, clear_worker_caches, platform_of, promoted_candidates, release_cuda_headroom,
        run as run_v5_adapter,
    )

# The desktop sends SIGUSR1 on UI interaction (idle-lease hint). Python's default
# action would terminate the worker, so ignore it like the other workers do.
if hasattr(signal, "SIGUSR1"):
    signal.signal(signal.SIGUSR1, signal.SIG_IGN)

RESULT_PREFIX = "__SCENA_RESULT__"
# Upstream `encode_strict` (irodori_tts/tokenizer.py): "{name} row {row}: {n} tokens outside [1,{limit}]; truncation is disabled".
_CAPTION_LIMIT = re.compile(r"^(voice|style) row \d+: \d+ tokens outside \[1,\d+\]")
_RUNTIME: Any = None
_RUNTIME_KEY: Any = None
_REFERENCE_PROBE: Path | None = None
_PROBE_PLACEHOLDER = "scena-calibration-reference"


def _text_or_none(value: Any) -> str | None:
    return str(value or "").strip() or None


def caption_limit_kind(message: str) -> str | None:
    """Return "voice" or "style" when the engine rejected a caption for its token length."""
    match = _CAPTION_LIMIT.match(message)
    return match.group(1) if match else None


def build_sampling_kwargs(request: dict[str, Any]) -> dict[str, Any]:
    """Map the SCENA v5 request to `SamplingRequest` keyword arguments."""
    cfg = request.get("cfg") or {}
    seconds = request.get("seconds")
    return {
        "text": str(request["text"]),
        "style_caption": _text_or_none(request.get("styleCaption")),
        "voice_caption": _text_or_none(request.get("voiceCaption")),
        "ref_wav": _text_or_none(request.get("refWav")),
        "num_steps": int(request["steps"]),
        "duration_scale": float(request["durationScale"]),
        "seconds": float(seconds) if seconds is not None else None,
        "num_candidates": int(request["numCandidates"]),
        "seed": int(request["seed"]),
        "cfg_scale_text": float(cfg["text"]),
        "cfg_scale_speaker": float(cfg["speaker"]),
        "cfg_scale_voice": float(cfg["voice"]),
        "cfg_scale_style": float(cfg["style"]),
        "cfg_scale_tag": float(cfg["tag"]),
        "t_schedule_mode": str(request["schedule"]),
    }


def emit(payload: dict[str, Any]) -> None:
    print(f"{RESULT_PREFIX}{json.dumps(payload, ensure_ascii=False)}", flush=True)


def mps_driver_memory() -> int | None:
    try:
        import torch

        return max(0, int(torch.mps.driver_allocated_memory()))
    except (ImportError, AttributeError, RuntimeError, TypeError, ValueError):
        return None


def _required_paths() -> tuple[Path, Path, Path]:
    checkpoint, codec, engine = (os.environ.get(name, "") for name in
                                 ("IRODORI_TTS_CHECKPOINT", "IRODORI_TTS_CODEC", "IRODORI_TTS_ENGINE_DIR"))
    if not checkpoint or not codec:
        raise RuntimeError("SCENA must provide checkpoint and Codec paths explicitly.")
    if not Path(checkpoint).is_file() or not Path(codec).is_file():
        raise FileNotFoundError("The selected local TTS runtime is incomplete.")
    return Path(checkpoint), Path(codec), Path(engine or ".").resolve()


def model_precision() -> str:
    """BF16 for the torchao quantized variants (as upstream's model cards require), else FP32."""
    precision = os.environ.get("IRODORI_TTS_COMPUTE_PRECISION", "fp32").strip().lower() or "fp32"
    if precision not in {"fp32", "bf16"}:
        raise RuntimeError(f"Unsupported model precision: {precision}")
    return precision


def runtime_key_fields(checkpoint: Path, codec: Path, device: str) -> dict[str, Any]:
    """`RuntimeKey` fields; upstream reads a quantized checkpoint's torchao metadata and finds the
    shared `tokenizer/` one folder up, so only the model precision differs from FP32."""
    return {"checkpoint": str(checkpoint), "model_device": device, "codec_repo": str(codec),
            "model_precision": model_precision(), "codec_device": device, "codec_precision": "fp32"}


def _identity() -> dict[str, Any]:
    """What the acceleration boundary verifies; SCENA's server sets these for every PyTorch worker."""
    path = os.environ.get("IRODORI_TTS_CUDA_CALIBRATION")
    return {"engine_commit": os.environ.get("IRODORI_TTS_ENGINE_COMMIT"),
            "model_identity": os.environ.get("IRODORI_TTS_MODEL_IDENTITY"),
            "variant_id": os.environ.get("IRODORI_TTS_VARIANT_ID", "pytorch-fp32"),
            "calibration": CalibrationStore(Path(path)) if path else None}


def _runtime() -> Any:
    """Load the upstream runtime once and keep it between requests."""
    global _RUNTIME, _RUNTIME_KEY
    import torch

    from irodori_host import configure_cpu_threads, inference_device

    checkpoint, codec, engine = _required_paths()
    if str(engine) not in sys.path:
        sys.path.insert(0, str(engine))
    import irodori_tts.checkpoint as checkpoint_module
    from irodori_tts.inference_runtime import InferenceRuntime, RuntimeKey

    device = inference_device(torch)
    configure_cpu_threads(torch, device)
    key = RuntimeKey(**runtime_key_fields(checkpoint, codec, device))
    install_managed_watermark()
    if _RUNTIME is None or _RUNTIME_KEY != key:
        # The V2 cache belongs to the runtime being replaced; release its tensors before loading.
        clear_worker_caches()
        _RUNTIME = None
        identity = _identity()
        with v5_load_scope(checkpoint_module=checkpoint_module, torch=torch, engine_commit=identity["engine_commit"],
                           model_identity=identity["model_identity"], device=str(device),
                           variant_id=str(identity["variant_id"]),
                           enabled="V7" in promoted_candidates(platform_of(device))):
            _RUNTIME, _RUNTIME_KEY = InferenceRuntime.from_key(key), key
    return _RUNTIME


def _reference_probe(runtime: Any) -> str:
    """A short worker-made voice used only as calibration reference audio; deleted on exit."""
    global _REFERENCE_PROBE
    from irodori_tts.inference_runtime import SamplingRequest, save_wav

    if _REFERENCE_PROBE is None or not _REFERENCE_PROBE.is_file():
        result = runtime.synthesize(SamplingRequest(text="参照音声の確認用です。", num_steps=8, seed=0,
                                                    t_schedule_mode="sway"), log_fn=None)
        directory = Path(tempfile.mkdtemp(prefix="scena-calibration-"))
        _REFERENCE_PROBE = Path(str(save_wav(directory / "reference.wav", result.audio, result.sample_rate)))
    return str(_REFERENCE_PROBE)


def synthesize(request: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    operation = request.get("operation")
    identity = _identity()
    labels = {"variantId": identity["variant_id"], "precision": model_precision().upper()}
    not_needed = {**labels, "optimizationProfile": "not-run", "fallbackReason": "calibration-not-needed"}
    # Only CUDA routes calibrate; nothing to do (and no model to load) until CUDA has a candidate.
    if operation == "calibrate" and not promoted_candidates("cuda"):
        return [], not_needed
    runtime = _runtime()
    from irodori_tts.inference_runtime import SamplingRequest, save_wav

    sampling_request = SamplingRequest(**build_sampling_kwargs(request))
    if operation == "calibrate":
        if request.get("referenceProbe"):
            sampling_request = dataclasses.replace(sampling_request, ref_wav=_PROBE_PLACEHOLDER)
        if not calibration_needed(runtime, sampling_request, **identity):
            return [], not_needed
        if sampling_request.ref_wav == _PROBE_PLACEHOLDER:
            sampling_request = dataclasses.replace(sampling_request, ref_wav=_reference_probe(runtime))
    result, execution = run_v5_adapter(runtime, sampling_request, prepare=operation == "prepare", **identity)
    execution = {**execution, **labels}
    if operation in {"prepare", "calibrate"}:
        return [], execution
    output = Path(str(request["output"]))
    output.parent.mkdir(parents=True, exist_ok=True)
    if int(request["numCandidates"]) == 1:
        return [str(save_wav(output, result.audio, result.sample_rate))], execution
    suffix = output.suffix or ".wav"
    return [
        str(save_wav(output.with_name(f"{output.stem}_{index:03d}{suffix}"), audio, result.sample_rate))
        for index, audio in enumerate(result.audios, start=1)
    ], execution


def release_after_request(execution: dict[str, Any] | None = None) -> None:
    """Free cached CUDA blocks after a request, successful or not, when the device is nearly full."""
    try:
        device = getattr(_RUNTIME, "model_device", "")
        stats = execution.get("optimizationStats") if isinstance(execution, dict) else None
        release_cuda_headroom(platform_of(device), device, stats if isinstance(stats, dict) else None)
    except Exception:  # noqa: BLE001 - never fail or lose a response over memory housekeeping.
        pass


def main() -> None:
    try:
        for raw_line in sys.stdin:
            try:
                request = json.loads(raw_line)
                # Keep upstream diagnostics out of the JSON response stream.
                with contextlib.redirect_stdout(sys.stderr):
                    outputs, execution = synthesize(request)
                    release_after_request(execution)
                emit({"ok": True, "outputs": outputs, "prepared": request.get("operation") == "prepare",
                      "execution": execution, "metrics": {"mpsDriverAllocatedBytes": mps_driver_memory()}})
            except Exception as error:  # Keep this worker alive after a bad request.
                traceback.print_exc(file=sys.stderr)
                release_after_request()
                kind = caption_limit_kind(str(error)) if isinstance(error, ValueError) else None
                emit({"ok": False, "error": str(error), **({"code": "caption_too_long", "caption": kind} if kind else {})})
    finally:
        clear_worker_caches()
        if _REFERENCE_PROBE is not None:
            shutil.rmtree(_REFERENCE_PROBE.parent, ignore_errors=True)


if __name__ == "__main__":
    main()
