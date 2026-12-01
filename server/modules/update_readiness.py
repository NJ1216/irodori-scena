"""Tells the desktop shell whether the API may be stopped to install an update."""
from __future__ import annotations

from typing import Any

from server.registry import deps


def _sources() -> list[tuple[str, bool]]:
    # Imported lazily so the module list in server.app controls load order.
    from server.modules import (
        llm_runtime_binding,
        lora_preview,
        lora_resource_guard,
        model_runtime_jobs,
        mtp_assets,
        profile_suggestion_routes,
        rhubarb_runtime,
        tts_downloads,
    )

    return [
        ("draft", bool(deps.active_draft_job())),
        ("export", bool(deps.active_export_job())),
        # Voice-candidate generation also runs under the synthesis lock.
        ("synthesis", bool(deps.INFERENCE_SYNTHESIS_LOCK.locked()) or deps.AUTO_RENDER_ACTIVE["lineId"] is not None),
        ("model-runtime", bool(model_runtime_jobs.active_jobs())),
        ("lora", lora_resource_guard.training_job_id() is not None or lora_preview.preview_active()),
        ("tts-install", tts_downloads.tts_install_active() or mtp_assets.mtp_download_active()),
        ("rhubarb", rhubarb_runtime.rhubarb_install_active()),
        ("script-assistant", bool(deps.active_script_assistant_job())),
        ("profile-suggestion", profile_suggestion_routes.profile_suggestion_active()),
        ("local-llm", bool(llm_runtime_binding.local_processing())),
        ("llm-model-test", bool(deps.llm_model_test_active())),
    ]


def update_readiness() -> dict[str, Any]:
    reasons = [name for name, busy in _sources() if busy]
    return {"ready": not reasons, "reasons": reasons}


@deps.app.get("/api/app/update-readiness")
def get_update_readiness() -> dict[str, Any]:
    return update_readiness()
