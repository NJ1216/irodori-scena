"""JSON scanning helpers shared by the LLM response parsers: code fences and embedded objects."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from json import JSONDecoder
from typing import Any, Iterator

from server.modules.json_offsets import decode_at


def loads_or_none(text: Any) -> Any:
    """The parsed JSON value, or None when the text is not JSON at all."""
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


@lru_cache(maxsize=None)
def _fence_pattern(languages: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile(rf"```(?:{'|'.join(languages)})?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


def whole_fence_content(text: str, languages: tuple[str, ...] = ("json",)) -> str | None:
    """The inside of text that is entirely one code fence, else None."""
    matched = _fence_pattern(languages).fullmatch(text)
    return matched.group(1) if matched else None


def fenced_candidates(content: Any) -> list[str]:
    """Where a JSON object may sit in a reply: each code fence (last first), then the whole text."""
    text = str(content or "").replace("\ufeff", "").strip()
    return [*reversed(_fence_pattern(("json",)).findall(text)), text]


def iter_json_objects(text: str, *, skip_nested: bool = False) -> Iterator[dict[str, Any]]:
    """Every complete JSON object that starts at a brace; skip_nested leaves out objects inside an earlier one."""
    decoder = JSONDecoder()
    consumed_until = 0
    for match in re.finditer("\\{", text):
        if match.start() < consumed_until:
            continue
        try:
            value, end = decode_at(decoder, text, match.start())
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            if skip_nested:
                consumed_until = end
            yield value
