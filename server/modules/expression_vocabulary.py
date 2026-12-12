"""The v5 expression-tag vocabulary shared by the palette and the server.

The single source is server/catalogs/expression-tags.json; the frontend imports
the same file. Labels are Japanese hints for prompts only and are never stored.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal

CATALOG_PATH = Path(__file__).resolve().parents[1] / "catalogs" / "expression-tags.json"

_CATALOG = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
_ENTRIES: list[dict[str, Any]] = _CATALOG["entries"]

# Items and their variants flattened in catalog order: (tag, label, kind, item tag or None).
_PALETTE_ROWS: list[tuple[str, str, str, str | None]] = []
VARIANTS: dict[str, tuple[str, ...]] = {}
for _entry in _ENTRIES:
    if _entry["kind"] not in ("delivery", "sound"):
        continue
    _PALETTE_ROWS.append((_entry["tag"], _entry["label"], _entry["kind"], None))
    if _entry.get("variants"):
        VARIANTS[_entry["tag"]] = tuple(variant["tag"] for variant in _entry["variants"])
        _PALETTE_ROWS.extend((variant["tag"], variant["label"], _entry["kind"], _entry["tag"]) for variant in _entry["variants"])

PALETTE_TAGS: dict[str, Literal["delivery", "sound"]] = {tag: kind for tag, _, kind, _ in _PALETTE_ROWS}  # type: ignore[misc]
PALETTE_LABELS: dict[str, str] = {tag: label for tag, label, _, _ in _PALETTE_ROWS}
DELIVERY_VOCABULARY: tuple[str, ...] = tuple(tag for tag, _, kind, _ in _PALETTE_ROWS if kind == "delivery")
SCOPE_LABELS: dict[str, str] = {entry["tag"]: entry["label"] for entry in _ENTRIES if entry["kind"] == "scope"}
SCOPE_TAGS: tuple[str, ...] = tuple(entry["tag"] for entry in _ENTRIES if entry["kind"] == "scope")
FREE_TAG_PATTERN: re.Pattern[str] = re.compile(_CATALOG["freeTagPattern"])
EXCLUDED_WORDS: frozenset[str] = frozenset(_CATALOG["excludedWords"])


def split_tag_parts(tag: str) -> list[tuple[str, str | None]]:
    """Split a comma tag into (part, kind or None) pairs.

    Parts are the comma-separated pieces, trimmed. Starting from each position
    the longest run of pieces whose ", "-join is a palette tag is taken as one
    part with that tag's kind; a piece that starts no such run is one unknown part.
    The TypeScript twin is splitTagParts in deliveryVocabulary.ts; both are
    pinned by tests/fixtures/tag-parts-cases.json.
    """
    pieces = [piece.strip() for piece in tag.split(",")]
    parts: list[tuple[str, str | None]] = []
    index = 0
    while index < len(pieces):
        for end in range(len(pieces), index, -1):
            joined = ", ".join(pieces[index:end])
            if joined in PALETTE_TAGS:
                parts.append((joined, PALETTE_TAGS[joined]))
                index = end
                break
        else:
            parts.append((pieces[index], None))
            index += 1
    return parts
