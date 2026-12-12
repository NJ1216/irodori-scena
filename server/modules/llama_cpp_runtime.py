from __future__ import annotations

import json
import shutil
import ctypes
import os
import threading
import uuid
import zipfile
import stat
from pathlib import Path, PurePosixPath
from typing import Any

from server.app_deps import HTTPException
from server.modules.download_stream import resumable_download
from server.modules.file_hash import file_sha256
from server.modules import llama_cpp_versions as versions
from server.registry import deps

LOCK = threading.RLock()
CANCEL = threading.Event()
JOB: dict[str, Any] = {"state": "idle"}


def _manifest() -> dict[str, Any]:
    path = deps.PROJECT_ROOT / "server" / "catalogs" / "llama-cpp-runtime.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _spec(version: str | None = None) -> dict[str, Any]:
    spec = versions.version_spec(_manifest(), version)
    if spec is None:
        raise HTTPException(409, f"llama.cpp {version} はこのSCENA版のカタログにありません。")
    return spec


def card_runtime_version(runtime_id: str | None, backend: str) -> str:
    return versions.bound_version(_manifest(), _root(), runtime_id, backend)


def llama_cpp_version_known(version: str) -> bool:
    return versions.version_spec(_manifest(), version) is not None


def recommended_runtime_id(backend: str | None = None) -> str:
    return versions.runtime_id(_manifest()["version"], backend or selected_backend())


def _root() -> Path:
    return deps.LOCAL_LLM_ROOT / "runtimes" / "llama.cpp"


def _runtime_path(version: str, backend: str) -> Path:
    return _root() / f"{version}-{backend}"


def _cuda_driver_available() -> bool:
    if os.name != "nt":
        return False
    try:
        driver = ctypes.WinDLL("nvcuda.dll")
        count = ctypes.c_int()
        return driver.cuInit(0) == 0 and driver.cuDeviceGetCount(ctypes.byref(count)) == 0 and count.value > 0
    except (OSError, AttributeError):
        return False


def nvidia_available() -> bool:
    """Use the desktop's startup topology; manual API starts use CUDA directly."""
    encoded = os.environ.get("SCENA_ACCELERATOR_TOPOLOGY")
    if encoded:
        try:
            topology = json.loads(encoded)
            if isinstance(topology, dict) and topology.get("kind") in {"dedicated", "system-only", "unified"}:
                return topology.get("kind") == "dedicated"
        except (TypeError, ValueError):
            pass
    return _cuda_driver_available()


def recommended_backend() -> str:
    return "cuda" if nvidia_available() else "cpu"


def selected_backend() -> str:
    try:
        value = (_root() / "active-backend").read_text(encoding="utf-8").strip()
        if value in {"cuda", "cpu"}:
            return value
    except OSError:
        pass
    return recommended_backend()


def select_llama_cpp_backend(backend: str | None) -> dict[str, Any]:
    if backend not in {"cuda", "cpu"}:
        raise HTTPException(422, "backendはcudaまたはcpuを指定してください。")
    if backend == "cuda" and not nvidia_available():
        raise HTTPException(409, "NVIDIA GPUを確認できません。CPUを選択してください。")
    _root().mkdir(parents=True, exist_ok=True)
    temporary = _root() / "active-backend.tmp"
    temporary.write_text(backend + "\n", encoding="utf-8")
    temporary.replace(_root() / "active-backend")
    return llama_cpp_runtime_status(backend)


def llama_cpp_runtime_status(backend: str | None = None, version: str | None = None) -> dict[str, Any]:
    """Readiness of one version (default: the recommended one) for one backend."""
    recommended = _manifest()["version"]
    selected, version = backend or selected_backend(), version or recommended
    target = _runtime_path(version, selected)
    ready = versions.ready(target)
    with LOCK:
        job = dict(JOB)
    return {"engine": "llama.cpp", "version": version, "recommendedVersion": recommended, "backend": selected,
            "ready": ready, "path": str(target) if ready else None, "job": job,
            "installedVersions": versions.installed_versions(_root(), selected)}


def _download(url: str, expected_hash: str, partial: Path) -> Path:

    def opened(response: Any, offset: int) -> None:
        length = getattr(response, "headers", {}).get("Content-Length")
        if length:
            with LOCK:
                JOB["totalBytes"] += offset + int(length)

    def advanced(size: int) -> None:
        with LOCK:
            JOB["downloadedBytes"] += size

    resumable_download(url, partial, cancel=CANCEL, on_open=opened, on_chunk=advanced)
    if file_sha256(partial) != expected_hash:
        partial.unlink(missing_ok=True)
        raise ValueError("llama.cpp配布物のSHA-256が一致しません。")
    completed = partial.with_suffix("")
    partial.replace(completed)
    return completed


def _safe_extract(archive: Path, staging: Path) -> None:
    with zipfile.ZipFile(archive) as source:
        for member in source.infolist():
            path = PurePosixPath(member.filename.replace("\\", "/"))
            if stat.S_ISLNK(member.external_attr >> 16):
                raise ValueError("llama.cpp ZIPにsymlinkが含まれています。")
            if path.is_absolute() or ".." in path.parts or member.is_dir():
                if path.is_absolute() or ".." in path.parts:
                    raise ValueError("llama.cpp ZIPに不正なパスがあります。")
                continue
            name = path.name
            keep = name == "llama-server.exe" or name.lower() in {"license", "license.txt", "notice", "notice.txt"} or name.lower().endswith(".dll")
            if not keep:
                continue
            destination = staging / ("LICENSE" if name.lower() in {"license", "license.txt"} else name)
            data = source.read(member)
            if destination.exists() and destination.read_bytes() != data:
                raise ValueError(f"llama.cpp ZIP内で{name}が重複しています。")
            destination.write_bytes(data)


def _install(backend: str, version: str | None = None) -> None:
    spec = _spec(version)
    target = _runtime_path(spec["version"], backend)
    downloads = _root() / "downloads"
    staging = _root() / f".staging-{uuid.uuid4().hex}"
    old = target.with_name(target.name + ".old")
    archives: list[Path] = []
    try:
        downloads.mkdir(parents=True, exist_ok=True)
        staging.mkdir(parents=True)
        with LOCK:
            JOB.update(state="downloading", backend=backend, downloadedBytes=0, totalBytes=0, error=None)
        for index, artifact in enumerate(spec["backends"][backend]["artifacts"]):
            partial = downloads / f"{spec['version']}-{backend}-{index}.zip.partial"
            archives.append(_download(artifact["url"], artifact["sha256"], partial))
        with LOCK:
            JOB["state"] = "verifying"
        for archive in archives:
            _safe_extract(archive, staging)
        if not (staging / "LICENSE").is_file() and spec.get("license", {}).get("sha256"):
            license_spec = spec["license"]
            license_file = _download(license_spec["url"], license_spec["sha256"],
                                     downloads / f"{spec['version']}-LICENSE.partial")
            archives.append(license_file)
            shutil.copyfile(license_file, staging / "LICENSE")
        for required in spec["required"]:
            if not (staging / required).is_file():
                raise ValueError(f"llama.cpp配布物に必須ファイル {required} がありません。")
        (staging / "scena-runtime.json").write_text(json.dumps({"version": spec["version"], "backend": backend,
            "artifacts": spec["backends"][backend]["artifacts"]}, indent=2) + "\n", encoding="utf-8")
        (staging / ".ready").write_text("ready\n", encoding="utf-8")
        shutil.rmtree(old, ignore_errors=True)
        if target.exists():
            target.replace(old)
        try:
            staging.replace(target)
        except OSError:
            if old.exists() and not target.exists():
                old.replace(target)
            raise
        active = _root() / "active-backend.tmp"
        active.write_text(backend + "\n", encoding="utf-8")
        active.replace(_root() / "active-backend")
        shutil.rmtree(old, ignore_errors=True)
        for archive in archives:
            archive.unlink(missing_ok=True)
        try:
            _remove_unused_versions(spec["version"])
        except Exception:  # noqa: BLE001 - cleanup is best effort; the new version is already installed
            pass
        with LOCK:
            JOB.update(state="complete", path=str(target))
    except InterruptedError:
        with LOCK:
            JOB["state"] = "cancelled"
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        for archive in archives:
            archive.unlink(missing_ok=True)
        with LOCK:
            JOB.update(state="failed", error=str(error))
    finally:
        for archive in archives:
            archive.unlink(missing_ok=True)
        shutil.rmtree(staging, ignore_errors=True)


def _remove_unused_versions(installed: str) -> None:
    """After a successful install, drop older version folders that no model card is bound to."""
    keep = {installed, _manifest()["version"]}
    for card in deps.read_llm_registry()["cards"]:
        if card.get("source") in {"managed", "external"}:
            backend = str((card.get("localMetadata") or {}).get("backend") or selected_backend())
            keep.add(card_runtime_version(card.get("runtimeId"), backend))
    running = versions.parse_version(deps.local_llm_status().get("runtimeId"))
    keep.update([running] if running else [])
    versions.remove_unreferenced(_root(), keep)


def install_llama_cpp_runtime(backend: str | None = None, version: str | None = None) -> dict[str, Any]:
    selected = backend or recommended_backend()
    version = _spec(version)["version"]
    if selected not in {"cuda", "cpu"}:
        raise HTTPException(422, "backendはcudaまたはcpuを指定してください。")
    if selected == "cuda" and not nvidia_available():
        raise HTTPException(409, "NVIDIA GPUを確認できません。CPU版を明示的に選択してください。")
    with LOCK:
        if JOB.get("state") in {"downloading", "verifying"}:
            return llama_cpp_runtime_status(selected, version)
        CANCEL.clear()
        JOB.clear()
        JOB.update(id=uuid.uuid4().hex, state="queued", backend=selected, version=version,
                   downloadedBytes=0, totalBytes=0, error=None)
    threading.Thread(target=_install, args=(selected, version), daemon=True).start()
    return llama_cpp_runtime_status(selected, version)


def cancel_llama_cpp_runtime_install() -> dict[str, Any]:
    CANCEL.set()
    with LOCK:
        if JOB.get("state") in {"queued", "downloading", "verifying"}:
            JOB["state"] = "cancelling"
    return llama_cpp_runtime_status(str(JOB.get("backend") or recommended_backend()))


def delete_llama_cpp_runtime(backend: str) -> dict[str, Any]:
    if backend not in {"cuda", "cpu"}:
        raise HTTPException(422, "backendはcudaまたはcpuを指定してください。")
    references = [card for card in deps.read_llm_registry()["cards"]
                  if card.get("source") in {"managed", "external"}]
    if references:
        raise HTTPException(409, "登録モデルが使用しています。先にすべての内蔵LLMモデルを削除してください。")
    with LOCK:
        if JOB.get("state") in {"queued", "downloading", "verifying", "cancelling"}:
            raise HTTPException(409, "llama.cppを準備中です。完了または取消後に削除してください。")
    deps.stop_local_llm()
    for version in {_manifest()["version"], *versions.installed_versions(_root(), backend)}:
        shutil.rmtree(_runtime_path(version, backend), ignore_errors=True)
    active = _root() / "active-backend"
    if active.is_file() and active.read_text(encoding="utf-8").strip() == backend:
        active.unlink()
    return llama_cpp_runtime_status(backend)


deps.register(__name__, ["cancel_llama_cpp_runtime_install", "card_runtime_version", "delete_llama_cpp_runtime",
                         "install_llama_cpp_runtime", "llama_cpp_runtime_status", "llama_cpp_version_known", "nvidia_available",
                         "recommended_backend", "recommended_runtime_id", "select_llama_cpp_backend", "selected_backend"])
