"""Delete and verify installed TTS engines and models (registry reads go through deps)."""
from __future__ import annotations

from server.app_deps import shutil, time, Path, Any, HTTPException
from server.registry import deps
from server.modules.llm_runtime_binding import serialized
from server.modules.lora_resource_guard import require_runtime_available
from server.modules.tts_watermark import watermark_complete


def _remove_managed_runtime(registry: dict[str, Any]) -> None:
    for engine in registry["engines"]:
        if engine.get("source") != "managed":
            continue
        locations = ((Path(str(engine.get("path", ""))), deps.TTS_ENGINES_ROOT), (Path(str(engine.get("pythonPath", ""))).parent.parent, deps.TTS_ENVIRONMENTS_ROOT))
        for candidate, root in locations:
            try:
                candidate.resolve().relative_to(root.resolve())
            except ValueError:
                continue
            shutil.rmtree(candidate, ignore_errors=True)
    registry["engines"] = [item for item in registry["engines"] if item.get("source") != "managed"]
    registry["defaultEngineId"] = None


def _cleanup_after_final_model(registry: dict[str, Any], project: dict[str, Any], kind: str, source: str | None) -> None:
    if kind != "model" or registry["models"]:
        return
    if source == "managed":
        _remove_managed_runtime(registry)
        shutil.rmtree(deps.TTS_CODECS_ROOT, ignore_errors=True)
        shutil.rmtree(deps.TTS_WATERMARKS_ROOT, ignore_errors=True)
    registry["defaultModelId"] = None


@serialized
def delete_tts_asset(kind: str, asset_id: str) -> dict[str, Any]:
    require_runtime_available()
    registry = deps.read_tts_registry()
    key = "engines" if kind == "engine" else "models"
    default_key = "defaultEngineId" if kind == "engine" else "defaultModelId"
    card = _require_card(registry[key], asset_id, "資産")
    external_engine = kind == "engine" and card.get("source") == "external"
    if deps.active_export_job() or deps.active_draft_job():
        raise HTTPException(status_code=409, detail="音声生成・エクスポート中は資産を削除できません。")
    was_selected = _selection_uses(deps.effective_tts_selection(registry), kind, asset_id, registry)
    if registry.get(default_key) == asset_id:
        registry[default_key] = None
    project = deps.read_project()
    if was_selected:
        deps.release_tts_worker("model-changed")
    if card.get("source") == "managed":
        owned_roots = (deps.TTS_ENGINES_ROOT, deps.TTS_ENVIRONMENTS_ROOT) if kind == "engine" else (deps.TTS_MODELS_ROOT,)
        for key_name, root in zip(("path", "pythonPath"), owned_roots, strict=False):
            candidate = Path(str(card.get(key_name, ""))).resolve()
            if key_name == "pythonPath":
                candidate = candidate.parent.parent
            try:
                candidate.relative_to(root.resolve())
            except ValueError:
                continue
            if candidate.is_dir():
                shutil.rmtree(candidate)
        if kind == "model" and (codec_path := card.get("codecPath")):
            codec = Path(str(codec_path)).resolve()
            still_used = any(item.get("id") != asset_id and item.get("codecPath") == str(codec) for item in registry["models"])
            try:
                codec.relative_to(deps.TTS_CODECS_ROOT.resolve())
                if not still_used and codec.is_dir():
                    shutil.rmtree(codec)
            except ValueError:
                pass
    if external_engine:
        legacy_path = str(deps.read_connection_settings().get("engineDir", "")).strip()
        if legacy_path and Path(legacy_path).expanduser().resolve() == Path(str(card.get("path"))).resolve():
            deps.write_engine_directory("")
    registry[key] = [item for item in registry[key] if item.get("id") != asset_id]
    _cleanup_after_final_model(registry, project, kind, card.get("source"))
    deps.write_tts_registry(registry)
    return deps.tts_registry_view()


def _variant_files_present(card: dict[str, Any], variant: dict[str, Any]) -> bool:
    if not (Path(str(variant.get("path", card.get("path", "")))) / str(variant.get("checkpointFile") or "model.safetensors")).is_file():
        return False
    codec = Path(str(variant.get("codecPath", card.get("codecPath", ""))))
    if variant.get("backend") == "mlx":
        return (codec / "model.safetensors").is_file()
    # The PyTorch runtime also needs the pinned watermark files; the MLX runtime does not watermark.
    return (codec / "weights.pth").is_file() and watermark_complete(deps.TTS_WATERMARKS_ROOT)


def verify_tts_asset(kind: str, asset_id: str) -> dict[str, Any]:
    registry = deps.read_tts_registry()
    cards = registry["engines" if kind == "engine" else "models"]
    card = _require_card(cards, asset_id, "資産")
    if kind == "engine":
        valid = (Path(str(card.get("path", ""))) / "infer.py").is_file()
        if card.get("source") == "managed":
            valid = valid and Path(str(card.get("pythonPath", ""))).is_file()
    else:
        variants = card.get("installedVariants") or [{}]
        valid = all(_variant_files_present(card, variant) for variant in variants)
    card["verification"] = "verified" if valid and card.get("source") == "managed" else "unverified" if valid else "failed"
    card["checkedAt"] = int(time.time())
    deps.write_tts_registry(registry)
    return {"valid": valid, "card": card}


def _require_card(cards: list[dict[str, Any]], card_id: str | None, label: str) -> dict[str, Any]:
    card = next((item for item in cards if item.get("id") == card_id), None)
    if card is None:
        raise HTTPException(status_code=404, detail=f"{label}が見つかりません。")
    return card


def _selection_uses(selection: dict[str, Any] | None, kind: str, asset_id: str, registry: dict[str, Any]) -> bool:
    if not selection:
        return False
    card = next((item for item in registry["engines" if kind == "engine" else "models"] if item.get("id") == asset_id), {})
    selected = selection.get("engine" if kind == "engine" else "model") or {}
    return selected.get("externalId") == asset_id or (
        selected.get("repo") == card.get("repo") and selected.get("commit" if kind == "engine" else "revision") == card.get("commit" if kind == "engine" else "revision")
    )
