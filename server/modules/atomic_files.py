"""Atomic JSON replacement: readers see the old file or the complete new one."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def write_json_atomic(
    path: Path,
    value: Any,
    *,
    indent: int | None = 2,
    separators: tuple[str, str] | None = None,
    ensure_ascii: bool = False,
    trailing_newline: bool = True,
) -> None:
    """Write UTF-8 JSON beside `path` and swap it in; a failure leaves the old file untouched."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.tmp")
    text = json.dumps(value, ensure_ascii=ensure_ascii, indent=indent, separators=separators)
    try:
        temporary.write_text(text + "\n" if trailing_newline else text, encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
