"""On-disk error log for diagnosing failures in released apps, scrubbed of personal information.

Entries go to `DATA_ROOT/error_log/YYYY-MM-DD.log` as JSON lines. Every free-text field passes `scrub`,
and the structured fields come only from an allowlist, so the log never holds line text, names, captions,
project or file names, keys, contact details or the OS user name.
Design: docs/superpowers/specs/2026-12-20-production-error-log-design.md
"""
from __future__ import annotations

import functools
import getpass
import json
import os
import platform
import re
import socket
import sys
import threading
import time
import traceback
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from server.modules.constants import DATA_ROOT, PROJECT_ROOT

ERROR_LOG_DIR = DATA_ROOT / "error_log"
RETENTION_DAYS = 14
FOLDER_LIMIT_BYTES = 5 * 1024 * 1024
TEXT_LIMIT = 8000
_RECORDED_ATTRIBUTE = "__scena_error_recorded__"
_WRITE_LOCK = threading.Lock()


@dataclass(frozen=True)
class Identity:
    data_roots: tuple[str, ...]
    app_roots: tuple[str, ...]
    home_roots: tuple[str, ...]
    users: tuple[str, ...]
    hosts: tuple[str, ...]


def _unique(values: list[str | None], minimum: int) -> tuple[str, ...]:
    result: list[str] = []
    for value in values:
        text = str(value or "").rstrip("\\/")
        if len(text) >= minimum and text not in result:
            result.append(text)
    return tuple(result)


@functools.cache
def _identity() -> Identity:
    def resolved(path: Path) -> list[str]:
        try:
            return [str(path), str(path.resolve())]
        except OSError:
            return [str(path)]

    app = [sys.prefix, sys.base_prefix, os.path.dirname(sys.executable), str(PROJECT_ROOT)]
    users = [os.environ.get("USERNAME"), os.environ.get("USER")]
    hosts = [os.environ.get("COMPUTERNAME")]
    for names, probe in ((users, getpass.getuser), (hosts, socket.gethostname)):
        try:
            names.append(probe())
        except Exception:  # noqa: BLE001 - an unknown identity is simply not masked by name; paths still are.
            pass
    return Identity(
        data_roots=_unique(resolved(DATA_ROOT), 4),
        app_roots=_unique(app, 4),
        home_roots=_unique([*resolved(Path.home()), os.environ.get("USERPROFILE")], 4),
        users=_unique(users, 3),
        hosts=_unique(hosts, 3),
    )


_TO_LINE_END = r"[^\n\"'<>|*?]*"
# Unquoted Windows and personal POSIX paths may hold spaces, so they run to the end of the line.
_WINDOWS_PATH = re.compile(r"(?<![\w<>])(?:[A-Za-z]:[\\/]|\\(?=[^\s\\<]))" + _TO_LINE_END)
_PERSONAL_POSIX_PATH = re.compile(r"(?<![\w.<>:/\\-])/(?:Users|home|Volumes|mnt|media|private|root|tmp|var)/" + _TO_LINE_END)
_POSIX_PATH = re.compile(r"(?<![\w.<>:/\\-])/(?:[^\s\"'<>/:]+/)+[^\s\"'<>:]*")
_QUOTED = re.compile(r"(?P<quote>[\"'])(?P<body>[^\"'\n]*)(?P=quote)")
# Relative code file names (a frozen app's traceback frames) name SCENA's or a library's source, never user data.
_SAFE_QUOTED = re.compile(r"[a-z0-9_.\-]*|<(?:data|app|path)>.*|(?:[A-Za-z0-9_.\-]+[\\/])*[A-Za-z0-9_.\-]+\.py")
_INPUT_VALUE = re.compile(r"input_value=(?:'[^'\n]*'|\"[^\"\n]*\"|[^\s,\]]+)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_URL_USER = re.compile(r"(?<=://)[^/\s:@]+(?::[^/\s@]*)?@")
_ASSIGNED_SECRET = re.compile(r"(?i)\b(api[_-]?key|key|token|secret|password|passwd|authorization)(\s*[=:]\s*)[^\s&\"',]+")
_BEARER = re.compile(r"(?i)\bbearer\s+[^\s\"']+")
_KEYS = re.compile(r"\b(?:sk|hf|pk|rk|gsk|ghp|gho|ghs|xox[abpr])[-_][A-Za-z0-9_\-]{8,}|\bAIza[0-9A-Za-z_\-]{35}")
_HEX = re.compile(r"\b[0-9a-fA-F]{32,}\b")
_LONG_TOKEN = re.compile(r"[A-Za-z0-9+/_\-]{40,}={0,2}")
_NON_ASCII = re.compile(r"[^\x00-\x7F]+")


def _root_pattern(root: str) -> str:
    return "".join(r"[\\/]" if char in "\\/" else re.escape(char) for char in root)


def _root_alternatives(roots: list[str]) -> str:
    return "|".join(f"(?:{_root_pattern(root)})" for root in sorted(roots, key=len, reverse=True))


def _replace_roots(text: str, identity: Identity, personal_rest: str) -> str:
    """App-owned locations keep their structure; anything else under the data root or the home becomes <path>."""
    boundary = r"(?![^\\/\s\"'<>|*?])"
    if identity.app_roots:
        text = re.sub(f"(?:{_root_alternatives(list(identity.app_roots))}){boundary}", "<app>", text, flags=re.IGNORECASE)
    if identity.data_roots:
        data = _root_alternatives(list(identity.data_roots))
        text = re.sub(f"(?:{data})(?=[\\\\/]tts[\\\\/])", "<data>", text, flags=re.IGNORECASE)
        text = re.sub(f"(?:{data}){boundary}(?P<sep>[\\\\/]?){personal_rest}",
                      lambda match: "<data>" + (match.group("sep") + "<path>" if match.group("sep") else ""), text, flags=re.IGNORECASE)
    if identity.home_roots:
        text = re.sub(f"(?:{_root_alternatives(list(identity.home_roots))}){boundary}{personal_rest}", "<path>", text, flags=re.IGNORECASE)
    return text


def _scrub_paths(text: str, identity: Identity) -> str:
    def quoted(match: re.Match[str]) -> str:
        body = match.group("body")
        if re.match(r"(?:[A-Za-z]:[\\/]|[\\/])", body):
            body = _replace_roots(body, identity, r".*")
            if not body.startswith("<"):
                body = "<path>"
        return match.group("quote") + body + match.group("quote")

    text = _QUOTED.sub(quoted, text)
    text = _replace_roots(text, identity, _TO_LINE_END)
    for expression in (_WINDOWS_PATH, _PERSONAL_POSIX_PATH, _POSIX_PATH):
        text = expression.sub("<path>", text)
    return text


def scrub(text: str) -> str:
    """Remove personal information from free text while keeping error types and app-owned code locations."""
    identity = _identity()
    text = re.sub(r"\\{2,}", lambda _match: "\\", text)
    text = _INPUT_VALUE.sub("input_value=<value>", text)
    text = _scrub_paths(text, identity)
    for word, label in [*((host, "<host>") for host in identity.hosts), *((user, "<user>") for user in identity.users)]:
        text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(word)}(?![A-Za-z0-9])", label, text, flags=re.IGNORECASE)
    text = _EMAIL.sub("<email>", text)
    text = _URL_USER.sub("<secret>@", text)
    text = _BEARER.sub("Bearer <secret>", text)
    text = _ASSIGNED_SECRET.sub(lambda match: match.group(1) + match.group(2) + "<secret>", text)
    for expression in (_KEYS, _HEX, _LONG_TOKEN):
        text = expression.sub("<secret>", text)
    text = _NON_ASCII.sub("<text>", text)
    # Quoted values can be names or line text in any script; only lowercase identifiers and placeholders stay.
    return _QUOTED.sub(lambda match: match.group(0) if _SAFE_QUOTED.fullmatch(match.group("body")) else match.group("quote") + "<value>" + match.group("quote"), text)


def _tail(text: str) -> str:
    return text[-TEXT_LIMIT:]


def _app_version() -> str:
    version = os.environ.get("SCENA_APP_VERSION")
    if version:
        return version
    try:
        import tomllib
        return str(tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"])
    except Exception:  # noqa: BLE001
        return "unknown"


@functools.cache
def _gpu_names() -> list[str]:
    from server.modules import windows_gpu
    return windows_gpu.nvidia_gpu_names()


@functools.cache
def _compute_capability() -> tuple[int, int] | None:
    from server.modules.tts_windows_quantized_variants import cuda_compute_capability
    return cuda_compute_capability()


def _gpu() -> dict[str, Any]:
    if sys.platform != "win32":
        return {}
    from server.modules import windows_gpu
    result: dict[str, Any] = {}
    probes = {"names": _gpu_names, "memory": windows_gpu.gpu_memory, "computeCapability": _compute_capability}
    for key, probe in probes.items():
        try:
            value = probe()
        except Exception:  # noqa: BLE001 - a missing driver leaves the field empty.
            continue
        if key == "memory" and value:
            result.update(vramUsedBytes=value[0], vramTotalBytes=value[1])
        elif key == "computeCapability" and value:
            result[key] = f"{value[0]}.{value[1]}"
        elif value:
            result[key] = [scrub(str(name)) for name in value]
    return result


def _tts() -> dict[str, Any]:
    from server.modules.tts_registry import selected_tts_runtime
    model = (selected_tts_runtime() or {}).get("model") or {}
    fields = ("variantId", "precision", "computePrecision", "backend", "quantization", "optimizationProfile")
    result = {key: model.get(key) for key in fields if model.get(key) is not None}
    if model.get("source") == "managed":
        result.update(repo=model.get("repo"), revision=model.get("revision"))
    return result


def _environment() -> dict[str, Any]:
    result: dict[str, Any] = {"appVersion": _app_version(), "os": platform.platform(), "machine": platform.machine(),
                              "python": platform.python_version()}
    for key, probe in (("gpu", _gpu), ("tts", _tts)):
        try:
            result[key] = probe()
        except Exception:  # noqa: BLE001 - diagnostics must never fail the log entry.
            result[key] = {}
    return result


def mark_recorded(error: BaseException) -> None:
    try:
        setattr(error, _RECORDED_ATTRIBUTE, True)
    except AttributeError:
        pass


def is_recorded(error: BaseException) -> bool:
    return bool(getattr(error, _RECORDED_ATTRIBUTE, False))


def _message(error: BaseException) -> str:
    detail = getattr(error, "detail", None)
    if isinstance(detail, dict):
        return json.dumps(detail, ensure_ascii=False)
    return str(detail if detail is not None else error)


def _prune(folder: Path, today: Path) -> None:
    files = [path for path in folder.glob("*.log") if path.is_file() and path != today]
    cutoff = time.time() - RETENTION_DAYS * 86400
    for path in [path for path in files if path.stat().st_mtime < cutoff]:
        path.unlink(missing_ok=True)
        files.remove(path)
    files.sort(key=lambda path: path.stat().st_mtime)
    total = sum(path.stat().st_size for path in [*files, today] if path.exists())
    while files and total > FOLDER_LIMIT_BYTES:
        oldest = files.pop(0)
        total -= oldest.stat().st_size
        oldest.unlink(missing_ok=True)


def record_error(operation: str, error: BaseException | None = None, *, engine_output: str | None = None) -> None:
    """Append one scrubbed entry; never raises, so logging cannot change how the failure is reported."""
    try:
        try:
            environment = _environment()
        except Exception:  # noqa: BLE001
            environment = {}
        entry: dict[str, Any] = {"time": datetime.now().astimezone().isoformat(timespec="seconds"),
                                 "operation": operation, "environment": environment}
        if error is not None:
            entry.update(errorType=type(error).__name__, message=_tail(scrub(_message(error))),
                         traceback=_tail(scrub("".join(traceback.format_exception(error)))))
            mark_recorded(error)
        if engine_output:
            entry["engineOutput"] = _tail(scrub(engine_output))
        line = json.dumps(entry, ensure_ascii=True) + "\n"
        with _WRITE_LOCK:
            folder = ERROR_LOG_DIR
            folder.mkdir(parents=True, exist_ok=True)
            today = folder / f"{datetime.now().strftime('%Y-%m-%d')}.log"
            if not today.exists() or today.stat().st_size < FOLDER_LIMIT_BYTES:
                with today.open("a", encoding="utf-8") as handle:
                    handle.write(line)
            _prune(folder, today)
    except Exception:  # noqa: BLE001 - an unwritable or full disk must not break the failing request further.
        pass
