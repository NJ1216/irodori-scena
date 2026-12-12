from __future__ import annotations

from server.app_deps import json, math, shutil, subprocess, sys, Path, Any, HTTPException
from server.registry import deps
from server.modules.draft_schedule import STRUCTURED_BATCH
from server.modules.connection_settings import delete_connection_api_key, read_connection_settings, write_engine_directory  # noqa: F401


def default_project() -> dict[str, Any]:
    return {
        "version": 1,
        "revision": 0,
        "id": deps.new_id("project"),
        "title": "",
        "characters": [],
        "candidates": [],
        "scenes": [{"id": deps.new_id("scene"), "title": "Scene A", "lines": [{
            "id": deps.new_id("line"),
            "characterId": "",
            "text": "",
            "stageDirection": "",
            "takes": [],
            "selectedTakeId": None,
        }]}],
        "settings": {
            "speechRate": 1.2,
            "steps": 16,
            "textCfg": 3.0,
            "voiceCfg": 5.0,
            "captionCfg": 3.0,
            "seed": 0,
            "quality": "fast",
            "lineGap": 0.7,
            "llmBaseUrl": "http://127.0.0.1:11434/v1",
            "llmModel": "",
        },
    }


def default_workspace_root() -> Path:
    return deps.DATA_ROOT.resolve()


def workspace_root_label(root: Path) -> str:
    return "scena-data（未保存）" if root.resolve() == default_workspace_root() else root.name


def workspace_info() -> dict[str, Any]:
    root = deps.ACTIVE_PROJECT_ROOT.resolve()
    project_path = deps.ACTIVE_PROJECT_PATH
    return {
        "path": str(project_path.resolve() if project_path else root),
        "name": project_path.name if project_path else workspace_root_label(root),
        "isScratch": project_path is None,
    }


def save_active_workspace_state() -> None:
    deps.DATA_ROOT.mkdir(parents=True, exist_ok=True)
    state = {"activeProjectPath": str(deps.ACTIVE_PROJECT_PATH.resolve()) if deps.ACTIVE_PROJECT_PATH else ""}
    deps.atomic_write(deps.APP_STATE_FILE, (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def activate_project_root(root: Path, *, persist: bool = True) -> None:
    """Switch the single local workspace used by the API process."""
    resolved = root.expanduser().resolve()
    deps.release_container_lock()
    with deps.PROJECT_ROOT_LOCK:
        deps.ACTIVE_PROJECT_ROOT = resolved
        deps.ACTIVE_PROJECT_PATH = None
        deps.PROJECT_FILE = resolved / "project.json"
        deps.MEDIA_ROOT = resolved / "media"
        if persist:
            save_active_workspace_state()


def restore_active_workspace() -> None:
    from server.modules.workspace_restore import restore_active_workspace as restore

    restore()


def activate_project_container(path: Path, *, persist: bool = True, prepared_root: Path | None = None, expected_signature: tuple[int, int, int] | None = None) -> None:
    resolved = path.expanduser().resolve()
    previous = deps.active_container_path()
    old_state = (deps.ACTIVE_PROJECT_PATH, deps.ACTIVE_PROJECT_ROOT, deps.PROJECT_FILE, deps.MEDIA_ROOT)
    deps.acquire_container_lock(resolved)
    root = deps.working_root(resolved)
    previous_root = root.with_name(f".{root.name}.previous")
    # Roll back only the steps that actually happened: root may be the live
    # working copy of the currently open container.
    moved_previous = placed = False
    try:
        if expected_signature is not None and deps.container_signature(resolved) != expected_signature:
            raise HTTPException(status_code=409, detail="確認中に.scenaプロジェクトが変更されました。もう一度開いてください。")
        if prepared_root is None:
            deps.extract_container(resolved, root)
        else:
            root.parent.mkdir(parents=True, exist_ok=True)
            if previous_root.exists():
                shutil.rmtree(previous_root)
            if root.exists():
                root.replace(previous_root)
                moved_previous = True
            prepared_root.replace(root)
            placed = True
        with deps.PROJECT_ROOT_LOCK:
            deps.ACTIVE_PROJECT_PATH = resolved
            deps.ACTIVE_PROJECT_ROOT = root
            deps.PROJECT_FILE = root / "project.json"
            deps.MEDIA_ROOT = root / "media"
            if persist:
                save_active_workspace_state()
        if prepared_root is not None and previous_root.exists():
            shutil.rmtree(previous_root)
    except Exception:
        with deps.PROJECT_ROOT_LOCK:
            deps.ACTIVE_PROJECT_PATH, deps.ACTIVE_PROJECT_ROOT, deps.PROJECT_FILE, deps.MEDIA_ROOT = old_state
        if placed:
            shutil.rmtree(root, ignore_errors=True)
        if moved_previous and previous_root.exists() and not root.exists():
            previous_root.replace(root)
        deps.release_container_lock()
        if previous is not None:
            deps.acquire_container_lock(previous)
        raise


def discard_restored_voice_candidates() -> None:
    """Remove audition-only VoiceDesign state when a new API process starts."""
    with deps.PROJECT_ROOT_LOCK:
        project = deps.read_project()
        if not project.get("candidates"):
            return
        deps.clear_voice_candidates(project)
        deps.write_project(project)


def choose_directory(prompt: str) -> Path:
    """Open a native folder picker on the local macOS host."""
    if sys.platform != "darwin":
        raise HTTPException(status_code=501, detail="プロジェクトフォルダの選択は現在macOSでのみ利用できます。")
    script = f"POSIX path of (choose folder with prompt {json.dumps(prompt, ensure_ascii=False)})"
    try:
        completed = subprocess.run(["osascript", "-e", script], check=True, capture_output=True, text=True, timeout=120)
    except subprocess.CalledProcessError as error:
        raise HTTPException(status_code=499, detail="フォルダの選択をキャンセルしました。") from error
    except subprocess.TimeoutExpired as error:
        raise HTTPException(status_code=504, detail="フォルダの選択がタイムアウトしました。") from error
    path = Path(completed.stdout.strip()).expanduser()
    if not path.is_dir():
        raise HTTPException(status_code=422, detail="選択されたフォルダを開けませんでした。")
    return path.resolve()


def is_within_directory(path: Path, directory: Path) -> bool:
    """Return whether path is the directory itself or one of its descendants."""
    try:
        path.resolve().relative_to(directory.resolve())
        return True
    except ValueError:
        return False


def require_external_project_destination(destination_parent: Path) -> None:
    if is_within_directory(destination_parent, deps.DATA_ROOT):
        raise HTTPException(
            status_code=422,
            detail="scena-data とその配下は内部作業用フォルダのため、プロジェクトの保存先には選べません。別のフォルダを選択してください。",
        )


def discard_legacy_llm_settings() -> None:
    try:
        loaded = json.loads(deps.CONNECTION_SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return
    if not isinstance(loaded, dict) or not any(key in loaded for key in ("provider", "baseUrl", "model", "apiKeyEnabled")):
        return
    delete_connection_api_key(loaded)
    write_engine_directory(str(loaded.get("engineDir", "")))


def ensure_data_root() -> None:
    deps.DATA_ROOT.mkdir(parents=True, exist_ok=True)
    discard_legacy_llm_settings()
    deps.GLOBAL_CHARACTERS_ROOT.mkdir(parents=True, exist_ok=True)
    deps.GLOBAL_MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    if not deps.GLOBAL_CHARACTERS_FILE.exists():
        deps.GLOBAL_CHARACTERS_FILE.write_text("[]\n", encoding="utf-8")
    deps.MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    if not deps.PROJECT_FILE.exists():
        deps.write_project(default_project())


def draft_debug_directory(job_id: str) -> Path:
    """Return the raw-response path, creating it only in development."""
    directory = deps.LLM_DEBUG_ROOT / deps.safe_segment(job_id)
    if deps.LLM_DEBUG_ENABLED:
        directory.mkdir(parents=True, exist_ok=True)
    return directory


def write_draft_debug_response(path: Path, content: object) -> None:
    """Persist raw model output before any JSON recovery or scene filtering."""
    if not deps.LLM_DEBUG_ENABLED:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f"{path.suffix}.tmp")
    temporary.write_text(str(content), encoding="utf-8")
    temporary.replace(path)


def write_draft_debug_request(
    response_path: Path,
    *,
    request: deps.DraftRequest,
    system: str,
    user: dict[str, Any],
    max_tokens: int,
    sampling: dict[str, Any],
) -> None:
    """Persist the exact prompt without endpoint credentials or API secrets."""
    request_path = response_path.with_name(f"{response_path.stem}-request.json")
    write_draft_debug_response(
        request_path,
        json.dumps(
            {
                "provider": request.provider,
                "model": request.model,
                "sampling": sampling,
                "max_tokens": max_tokens,
                "callBudget": (deps.active_draft_capability_profile() or {}).get("lastCall", {}),
                "system": system,
                "user": user,
            },
            ensure_ascii=False,
            indent=2,
        ),
    )


def _yield_key_parts(request: deps.DraftRequest) -> tuple[str, str, str]:
    profile = deps.active_draft_capability_profile() or {}
    backend = str(profile.get("runtimeBackend") or profile.get("backend") or request.provider)
    structured = "structured" if deps.ollama_structured_enabled(request) else "plain"
    return str(profile.get("modelFingerprint") or request.model), backend, structured


def draft_yield_profile_key(request: deps.DraftRequest) -> str:
    """Model, backend and protocol; the context size is not part of it (it split one model's learning)."""
    fingerprint, backend, structured = _yield_key_parts(request)
    return f"draft-performance-v5:{fingerprint}:{backend}:{structured}"


def _legacy_yield_keys(payload: dict[str, Any], request: deps.DraftRequest) -> list[str]:
    """draft-performance-v4 keys of the same model, backend and protocol under any context size."""
    fingerprint, backend, structured = _yield_key_parts(request)
    prefix, suffix = f"draft-performance-v4:{fingerprint}:{backend}:", f":{structured}"
    return [key for key in payload if key.startswith(prefix) and key.endswith(suffix)
            and ":" not in key[len(prefix):-len(suffix)]]


def _yield_history(payload: Any, request: deps.DraftRequest) -> list[dict[str, Any]]:
    """The model's last twenty samples: v4 records of every context size (oldest update first), then the v5 one."""
    if not isinstance(payload, dict):
        return []
    keys = [*sorted(_legacy_yield_keys(payload, request), key=lambda key: payload[key].get("updatedAt", 0)
                    if isinstance(payload[key], dict) else 0), draft_yield_profile_key(request)]
    history = []
    for key in keys:
        record = payload.get(key)
        if isinstance(record, dict) and record.get("schemaVersion") == 4:
            history.extend(item for item in record.get("history", []) if isinstance(item, dict))
    return history[-20:]


def draft_performance_profile(request: deps.DraftRequest, maximum_batch: int = STRUCTURED_BATCH) -> dict[str, Any]:
    """Return conservative accepted characters and healthy batch (at most maximum_batch) after three responses."""
    with deps.DRAFT_YIELD_PROFILES_LOCK:
        try:
            payload = json.loads(deps.LLM_YIELD_PROFILES_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"samples": 0, "acceptedCharacters": 600, "batch": 1}
    valid = _yield_history(payload, request)
    if len(valid) < 3:
        return {"samples": len(valid), "acceptedCharacters": 600, "batch": 1}
    accepted = sorted(max(0, int(item.get("acceptedCharacters", 0))) for item in valid)
    position = max(0, math.ceil(len(accepted) * .20) - 1)
    # The first call and the ending are written alone by design, so only body calls show how many scenes fit a call.
    healthy = [max(1, int(item.get("completedDevelopments", 0))) for item in valid
               if item.get("section", "body") == "body"
               and not any(item.get(flag) for flag in ("truncated", "repeated", "transportFailed"))
               and int(item.get("completedDevelopments", 0)) == int(item.get("requestedDevelopments", 0))]
    batch = sorted(healthy)[max(0, math.ceil(len(healthy) * .20) - 1)] if len(healthy) >= 3 else 1
    return {"samples": len(valid), "acceptedCharacters": max(400, min(900, accepted[position])),
            "batch": max(1, min(maximum_batch, batch))}


def draft_yield_ratio(request: deps.DraftRequest) -> tuple[float, int]:
    """Return the recent validated-yield 20th percentile after three samples."""
    with deps.DRAFT_YIELD_PROFILES_LOCK:
        try:
            payload = json.loads(deps.LLM_YIELD_PROFILES_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return (deps.DRAFT_DEFAULT_YIELD_RATIO, 0)
        valid = [float(item.get("acceptedCharacters", 0)) / max(1, float(item.get("requestedCharacters", 1)))
                 for item in _yield_history(payload, request)]
        if len(valid) < 3:
            return (deps.DRAFT_DEFAULT_YIELD_RATIO, len(valid))
        ordered = sorted(valid)
        ratio = ordered[max(0, math.ceil(len(ordered) * 0.20) - 1)]
        return (max(0.25, min(deps.DRAFT_MAX_YIELD_RATIO, ratio)), len(valid))


def record_draft_yield(request: deps.DraftRequest, *, requested: int, accepted: int,
                       requested_developments: int = 1, completed_developments: int = 0,
                       batch_size: int = 1, truncated: bool = False, repeated: bool = False,
                       transport_failed: bool = False, section: str = "body") -> float:
    """Persist the latest twenty successful validated-character yields."""
    observed = accepted / max(1, requested)
    observed = max(deps.DRAFT_MIN_YIELD_RATIO, min(deps.DRAFT_MAX_YIELD_RATIO, observed))
    with deps.DRAFT_YIELD_PROFILES_LOCK:
        try:
            payload = json.loads(deps.LLM_YIELD_PROFILES_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        key = draft_yield_profile_key(request)
        history = _yield_history(payload, request)
        for legacy in _legacy_yield_keys(payload, request):  # merged into the v5 record written below
            payload.pop(legacy)
        history = [*history[-19:], {
            "requestedCharacters": int(requested), "acceptedCharacters": int(accepted),
            "requestedDevelopments": int(requested_developments),
            "completedDevelopments": int(completed_developments), "batchSize": int(batch_size),
            "truncated": bool(truncated), "repeated": bool(repeated),
            "transportFailed": bool(transport_failed), "section": section,
        }]
        payload[key] = {
            "schemaVersion": 4, "history": history, "samples": len(history), "updatedAt": deps.now_ms(),
        }
        deps.LLM_YIELD_PROFILES_FILE.parent.mkdir(parents=True, exist_ok=True)
        deps.atomic_write(deps.LLM_YIELD_PROFILES_FILE, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return draft_yield_ratio(request)[0]


deps.register(
    __name__,
    [
        "activate_project_root",
        "activate_project_container",
        "choose_directory",
        "default_project",
        "default_workspace_root",
        "discard_legacy_llm_settings",
        "draft_debug_directory",
        "draft_yield_profile_key",
        "draft_performance_profile",
        "draft_yield_ratio",
        "ensure_data_root",
        "is_within_directory",
        "record_draft_yield",
        "require_external_project_destination",
        "restore_active_workspace",
        "discard_restored_voice_candidates",
        "save_active_workspace_state",
        "workspace_info",
        "workspace_root_label",
        "write_draft_debug_request",
        "write_draft_debug_response",
    ],
)
