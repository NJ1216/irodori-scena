"""Catalog-declared binary wheel replacements for engine dependencies.

An engine's uv.lock can pin a release that has no wheel for the engine's Python (for example
sentencepiece 0.1.99 on CPython 3.12), which would force a source build that fails on user
machines. The catalog may then declare a hash-pinned wheel; the lock file itself stays untouched.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

REQUIREMENTS_NAME = "wheel-overrides.txt"
_PACKAGE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_VERSION = re.compile(r"^[0-9][0-9A-Za-z.+!_-]*$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def validate_wheel_overrides(overrides: Any) -> list[dict[str, Any]]:
    """Return the overrides when each names a package, a version and sha256 hashes; raise ValueError otherwise."""
    if not isinstance(overrides, list) or not overrides:
        raise ValueError("エンジンのwheel差し替え情報が不正です。")
    seen: set[str] = set()
    for entry in overrides:
        package = entry.get("package") if isinstance(entry, dict) else None
        version = entry.get("version") if isinstance(entry, dict) else None
        hashes = entry.get("sha256") if isinstance(entry, dict) else None
        if (
            not isinstance(package, str) or not _PACKAGE.fullmatch(package) or package.lower() in seen
            or not isinstance(version, str) or not _VERSION.fullmatch(version)
            or not isinstance(hashes, list) or not hashes
            or any(not isinstance(value, str) or not _SHA256.fullmatch(value) for value in hashes)
        ):
            raise ValueError("エンジンのwheel差し替え情報が不正です。")
        seen.add(package.lower())
    return overrides


def skipped_package_options(overrides: list[dict[str, Any]]) -> list[str]:
    """Return the uv sync options that leave the overridden packages for the wheel install."""
    return [argument for entry in overrides for argument in ("--no-install-package", entry["package"])]


def write_requirements(overrides: list[dict[str, Any]], directory: Path) -> Path:
    """Write a hash-pinned requirements file that accepts any of the listed wheels per package."""
    lines = []
    for entry in overrides:
        hashes = "".join(f" \\\n    --hash=sha256:{value}" for value in entry["sha256"])
        lines.append(f"{entry['package']}=={entry['version']}{hashes}")
    path = directory / REQUIREMENTS_NAME
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def install_command(uv: str, python: Path, requirements: Path) -> list[str]:
    """Return the command that installs only hash-verified binary wheels into the staged environment."""
    return [uv, "pip", "install", "--python", str(python), "--only-binary", ":all:", "--require-hashes", "-r", str(requirements)]
