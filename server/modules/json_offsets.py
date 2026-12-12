"""Absolute-offset JSON decoding shared by the LLM response parsers."""
from __future__ import annotations

from json import JSONDecoder
from typing import Any


def decode_at(decoder: JSONDecoder, content: str, start: int) -> tuple[Any, int]:
    """Decode one value with an absolute end offset."""
    return decoder.raw_decode(content, start)
