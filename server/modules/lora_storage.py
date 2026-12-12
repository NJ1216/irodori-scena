"""Device-local LoRA storage; project containers retain references only."""
from __future__ import annotations
import json
import re
from pathlib import Path
from fastapi import HTTPException
from server.modules.atomic_files import write_json_atomic
from server.registry import deps


def lora_root() -> Path:
    return deps.TTS_ASSETS_ROOT / "lora"


def write_json(path: Path, value: dict) -> None:
    write_json_atomic(path, value, trailing_newline=False)


def owned_path(kind: str, identifier: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{32}", identifier):
        raise HTTPException(422, "LoRA ID が不正です。")
    return lora_root() / kind / identifier


def read_record(kind: str, identifier: str) -> dict:
    try:
        return json.loads((owned_path(kind, identifier) / "record.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise HTTPException(404, "LoRA データが見つかりません。") from error
