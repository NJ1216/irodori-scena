from __future__ import annotations

from server.app_deps import json, re, Any, HTTPException
from server.registry import deps
from server.modules.json_scanning import fenced_candidates, iter_json_objects


def extract_json(content: str) -> dict[str, Any]:
    """Extract a JSON object even when a local model adds prose or a code fence.

    OpenAI-compatible local models do not all honour ``response_format``. In
    particular, some Qwen variants prepend a short explanation or ``<think>``
    block before returning the requested object. ``raw_decode`` lets us accept
    the first complete JSON object without trying to parse that surrounding
    text as JSON.
    """
    for candidate in fenced_candidates(content):
        candidate = candidate.strip()
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
        objects = list(iter_json_objects(candidate, skip_nested=True))
        if objects:
            return objects[-1]
    raise HTTPException(status_code=502, detail="The LLM response did not contain a valid JSON object.")


class DraftResponseFormatError(RuntimeError):
    """The model returned a draft-shaped response that cannot be trusted."""


class DraftStreamLoopError(RuntimeError):
    """Streaming was stopped after detecting a degenerate repeated response."""

    def __init__(self, reason: str, content: str) -> None:
        super().__init__(reason)
        self.content = content


def extract_complete_draft_json(content: str) -> dict[str, Any]:
    """Parse one complete top-level JSON object for a draft response.

    ``extract_json`` intentionally recovers the last object embedded in a
    loose response, which is useful for small suggestion endpoints.  A draft
    response is different: a malformed outer object may still contain valid
    nested line objects.  Treating one of those as the complete script loses
    nearly every line while appearing successful, so this parser never scans
    inside an invalid top-level draft object.
    """
    for candidate in fenced_candidates(content):
        candidate = candidate.strip()
        if not candidate:
            continue
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    raise DraftResponseFormatError("The LLM draft response was not one complete valid JSON object.")


def _apply_draft_line_metadata(value: str, current: dict[str, Any] | None) -> bool:
    if current is None:
        return False
    if value.startswith(">"):
        direction_text = re.sub(
            "^>\\s*(?:ト書き|演技(?:指示)?|指示|stage(?:_direction)?)?\\s*[:：]?\\s*", "", value
        ).strip()
        if direction_text:
            current["stage_direction"] = direction_text
        return True
    if value.startswith("@"):
        rate = re.search("(?:speech_rate|話速)\\s*[:=：]\\s*(-?\\d+(?:\\.\\d+)?)", value, re.IGNORECASE)
        gap = re.search("(?:gap_seconds|発話間隔)\\s*[:=：]\\s*(-?\\d+(?:\\.\\d+)?)", value, re.IGNORECASE)
        if rate:
            current["speech_rate"] = rate.group(1)
        if gap:
            current["gap_seconds"] = gap.group(1)
        return True
    direction = re.match("^(?:ト書き|演技(?:指示)?|指示|stage(?:_direction)?)\\s*[:：]\\s*(.+)$", value, re.IGNORECASE)
    if not direction:
        return False
    current["stage_direction"] = direction.group(1).strip()
    return True


def _match_draft_dialogue_line(value: str):
    patterns = (
        ("^[【\\[]\\s*([^】\\]]{1,48}?)\\s*[】\\]]\\s*(.+)$", 0),
        (
            "^(?:話者|speaker|character|キャラクター)\\s*[:：]\\s*([^:：]+?)\\s*[:：]\\s*(.+)$",
            re.IGNORECASE,
        ),
        ("^([^:：]{1,48}?)\\s*[:：]\\s*(.+)$", 0),
        ("^([^「『]{1,48}?)\\s*[「『](.+)[」』]\\s*$", 0),
    )
    for pattern, flags in patterns:
        if matched := re.match(pattern, value, flags):
            return matched
    return None


def extract_draft_response(content: str) -> dict[str, Any]:
    """Return a draft-shaped payload from JSON *or* conventional script text.

    JSON mode makes well-behaved endpoints more reliable, but it is not a
    prerequisite for writing a usable script.  This fallback deliberately
    understands the small set of formats models commonly produce when they
    ignore a structured-output request: ``話者: 台詞``, ``【話者】台詞``, and
    a following ``ト書き: ...`` line.  Speaker names are resolved to saved
    character IDs by the caller.
    """
    text = str(content or "").replace("\ufeff", "").strip()
    json_attempt = bool(re.match("^(?:```(?:json)?\\s*)?\\{", text, re.IGNORECASE))
    if json_attempt:
        return extract_complete_draft_json(text)
    lines: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for source in text.replace("\r\n", "\n").split("\n"):
        value = re.sub("^\\s*(?:[-*•]|\\d+[.)])\\s*", "", source).strip()
        if not value or value.startswith("```") or value.startswith("<think") or value.startswith("</think"):
            continue
        if _apply_draft_line_metadata(value, current):
            continue
        matched = _match_draft_dialogue_line(value)
        if not matched:
            continue
        speaker, text = (part.strip() for part in matched.groups())
        if speaker.lower() in {"title", "タイトル", "scene", "シーン", "出力形式", "format"} or not text:
            continue
        current = {"speaker": speaker, "text": text.strip("「」『』 ")}
        lines.append(current)
    if lines:
        return {"scenes": [{"title": "Scene", "lines": lines}]}
    raise DraftResponseFormatError("The LLM response did not contain readable script lines.")


def parse_json_content(content: Any, *, allow_plain_draft: bool = False) -> dict[str, Any]:
    """Parse completion text into a record dict; format problems surface as RuntimeError for the job layer."""
    try:
        return extract_draft_response(content) if allow_plain_draft else extract_json(content)
    except HTTPException as error:
        raise RuntimeError(str(error.detail)) from error


def strip_draft_emojis(value: str) -> str:
    """Remove both supported annotations and arbitrary emoji from LLM-authored prose."""
    text = str(value)
    result: list[str] = []
    index = 0
    supported = sorted(deps.IRODORI_EMOJIS, key=len, reverse=True)
    while index < len(text):
        match = next((emoji for emoji in supported if text.startswith(emoji, index)), None)
        if match:
            index += len(match)
        elif span := deps.emoji_span(text, index):
            index += span
        else:
            result.append(text[index])
            index += 1
    return "".join(result)


deps.register(
    __name__,
    [
        "DraftResponseFormatError",
        "DraftStreamLoopError",
        "extract_complete_draft_json",
        "extract_draft_response",
        "extract_json",
        "parse_json_content",
        "strip_draft_emojis",
    ],
)
