"""Deterministic clean-up of stray characters and wrappers around LLM-authored spoken text."""
from __future__ import annotations

import re
from typing import Callable, Iterable

# Zero-width, bidi-control and soft-hyphen characters plus C0/C1 controls (tab and newlines stay). U+200D joins emoji and stays.
_INVISIBLE = re.compile(
    "[\u00ad\u200b\u200e\u200f\u202a-\u202e\u2060-\u2064\u2066-\u206f\ufeff"
    "\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]"
)
_CLOSING_THINK = re.compile(r"</think\s*>", re.IGNORECASE)
_OPENING_THINK = re.compile(r"<think\b", re.IGNORECASE)
_THINK_BLOCK = re.compile(r"<think\b[^>]*>.*?</think\s*>|</think\s*>", re.IGNORECASE | re.DOTALL)
_OPEN_TAG = re.compile(r"<think\b[^>]*>", re.IGNORECASE)
_STARTS_WITH_OPEN_TAG = re.compile(r"\s*<think\b[^>]*>", re.IGNORECASE)
_END_TOKENS = re.compile(r"(?:\s*(?:<\|(?:im_end|endoftext|eot_id|end)\|>|</s>))+\s*$")


# A line break inside one spoken text: the two characters "\n" (any number of backslashes, as a model escaped it once
# or twice) or a real one. ai_job_1f0566e3280f wrote "……眩暈、ですか。\\n\\nそれは、何か……" and "…歩んでいきましょう。\n".
_TEXT_BREAK = re.compile(r"[ \t\u3000]*(?:\\+[nr]|[\r\n])(?:[ \t\u3000]*(?:\\+[nr]|[\r\n]))*[ \t\u3000]*")
_CLOSES_SENTENCE = "。、！？!?…‥」』）)】〉》～〜ー―♪"


def join_text_breaks(text: str) -> str:
    """One spoken line with its line breaks removed: nothing is put after sentence punctuation or at either end, one
    space between two words. A break between rows was already split by the parser; no character is invented."""
    def joined(match: re.Match[str]) -> str:
        before, after = match.string[:match.start()], match.string[match.end():]
        return "" if not before or not after or before[-1] in _CLOSES_SENTENCE else " "
    return _TEXT_BREAK.sub(joined, text)


def strip_invisible_characters(value: object) -> str:
    """Remove characters nobody can read or hear (zero-width, bidi marks, control codes) and keep every visible one."""
    return _INVISIBLE.sub("", str(value or ""))


def strip_reasoning_wrappers(value: object) -> str:
    """Drop <think> blocks and trailing end-of-turn tokens from a finished response, keeping the answer verbatim.

    A response that starts inside the reasoning (only "</think>" present) loses everything before that closing tag.
    An unterminated block that starts the response is a truncated thought and is dropped to the end; an unclosed tag in the
    middle of the answer is not a thinking block, so only the bare tag goes and the text after it stays. Other token-like text
    is the author's.
    """
    text = str(value or "")
    closing = _CLOSING_THINK.search(text)
    if closing is not None and _OPENING_THINK.search(text[:closing.start()]) is None:
        text = text[closing.end():]
    text = _THINK_BLOCK.sub("", text)
    text = "" if _STARTS_WITH_OPEN_TAG.match(text) else _OPEN_TAG.sub("", text)
    return _END_TOKENS.sub("", text)


def clean_llm_response(value: object) -> str:
    """The hygiene every finished LLM response gets before it is read: no think blocks, end tokens or invisible characters."""
    return strip_invisible_characters(strip_reasoning_wrappers(value))


_LEADING_STAGE_DIRECTION = re.compile(r"^[（(]([^（）()]{1,40})[）)]\s*(.+)$", re.DOTALL)


def _whole_quote_inner(text: str) -> str | None:
    """The inside of a 「…」 that wraps the whole text (its opening bracket closes at the very end), else None."""
    if len(text) < 3 or text[0] != "「" or text[-1] != "」":
        return None
    depth = 0
    for index, character in enumerate(text):
        depth += (character == "「") - (character == "」")
        if depth == 0 and index < len(text) - 1:
            return None
    inner = text[1:-1].strip()
    return inner if depth == 0 and inner else None


def strip_speaker_label(text: str, labels: Iterable[str]) -> str:
    """Remove the speaker's own label from the front of a spoken line, and a 「…」 that wraps the whole line.

    Only a label that names the line's own speaker ("A：", "A: ", "彩：", 彩「…」) is removed; another name is part of the
    speech. When nothing would be left, the text stays as it is.
    """
    result = text.strip()
    for label in sorted({label.strip() for label in labels if label and label.strip()}, key=len, reverse=True):
        escaped = re.escape(label)
        labelled = re.fullmatch(rf"{escaped}\s*[：:]\s*(.+)", result, re.DOTALL)
        if labelled:
            result = labelled.group(1).strip()
            break
        quoted = re.fullmatch(rf"{escaped}\s*(「.*」)", result, re.DOTALL)
        if quoted and _whole_quote_inner(quoted.group(1)) is not None:
            result = quoted.group(1)
            break
    inner = _whole_quote_inner(result)
    return inner if inner is not None else (result or text)


_ABBREVIATION_MARKS = frozenset("株有財社合医学宗労特名代他注仮旧新")


def _reads_as_direction(inner: str) -> bool:
    """A parenthesised lead is a stage direction only when it reads like one: two or more characters, no digits (a list
    number such as (1) or a circled one), not a corporate or legal abbreviation such as （株）, and not a short Latin marker."""
    content = inner.strip()
    if len(content) < 2 or any(char.isdigit() or 0x2460 <= ord(char) <= 0x24FF for char in content):
        return False
    if all(char in _ABBREVIATION_MARKS for char in content):
        return False
    return not (content.isascii() and len(content) <= 3)


def lift_leading_stage_direction(text: str, values: dict[str, str]) -> tuple[str, dict[str, str]]:
    """Move a leading （…） stage direction into an empty direction field; nothing else is rewritten or invented."""
    matched = _LEADING_STAGE_DIRECTION.match(text)
    if matched is None or values.get("direction", "").strip() not in {"", "NONE"} or not _reads_as_direction(matched.group(1)):
        return text, values
    return matched.group(2).strip(), {**values, "direction": matched.group(1).strip()}


# A stage direction in double braces inside the spoken text, with or without the speaker's letter: Gemma 4 26B wrote
# "……。{{A: 窓の外の夜風を見つめて}}……。貴方が…" (ai_job_25f26fc91a14 dialogue-17); braces are never spoken.
_BRACED_DIRECTION = re.compile(r"\{\{\s*(?:(?P<speaker>[A-Z]{1,3})\s*[:：]\s*)?(?P<direction>[^{}]{0,80}?)\s*\}\}")


def lift_braced_directions(text: str, values: dict[str, str], owns: Callable[[str], bool]) -> tuple[str, dict[str, str]]:
    """The text without its {{…}} directions. The first one moves into an empty direction field when the row owns it
    (no letter, or the letter of the row's speaker) and it reads as a direction; the others, one naming another
    speaker, or one meeting a direction the row already has, are removed. The rest of the text stays as written."""
    if "{{" not in text or not _BRACED_DIRECTION.search(text):
        return text, values
    lifted = dict(values)
    for matched in _BRACED_DIRECTION.finditer(text):
        speaker, direction = matched.group("speaker"), matched.group("direction").strip()
        if (lifted.get("direction", "").strip() in {"", "NONE"} and (speaker is None or owns(speaker))
                and _reads_as_direction(direction)):
            lifted["direction"] = direction
    cleaned = _BRACED_DIRECTION.sub("", text).strip()
    return (cleaned, lifted) if cleaned else (text, values)


# A row's fields written on a line of their own after a written break, behind a stray Latin column and a speaker
# column: "…知っている。\n\tnon-existent|B|thoughtful@line_start|rate=1.00|gap=0.80|direction=覚悟を決めたように"
# (Gemma 4 26B, ai_job_25f26fc91a14 dialogue-32, six rows in a row). A bar is never spoken.
_FIELD_RESIDUE = re.compile(
    r"(?:[ \t\u3000]*(?:\\+[ntr]|[\t\r\n]))+[ \t\u3000]*[A-Za-z0-9_. -]{0,40}?\s*[|｜]\s*(?P<speaker>[A-Z]{1,3})\s*[|｜]"
    r"(?![|｜])(?P<fields>.*)$", re.DOTALL)


def split_field_residue(payload: str, owns: Callable[[str], bool], *, tags: bool) -> str:
    """The record body with such a residue turned back into "text||fields" when its speaker column is the row's own
    speaker (a bare tags record gets its "tags=" key back), or cut off when it names another speaker, whose fields
    these would be. The spoken text before the break is not changed; a body that already has "||" is left alone."""
    matched = _FIELD_RESIDUE.search(payload)
    if matched is None or "||" in payload[:matched.start()] or not payload[:matched.start()].strip():
        return payload
    text = payload[:matched.start()]
    if not owns(matched.group("speaker")):
        return text
    fields = matched.group("fields").strip()
    if tags and not re.match(r"[A-Za-z]+\s*[=＝]", fields):
        fields = f"tags={fields}"
    return f"{text}||{fields}"


# The name lines of a compiled cast profile (draft_cast_context.draft_character_profile, DRAFT_PROFILE_LABELS).
_PROFILE_NAME = re.compile(r"^(苗字|名前|苗字のふりがな|名前のふりがな|愛称): (.+)$", re.MULTILINE)


def _profile_names(profile: object) -> list[str]:
    """The family name, given name, full name, their readings and the nicknames written in a compiled profile."""
    found: dict[str, list[str]] = {}
    for label, value in _PROFILE_NAME.findall(str(profile or "")):
        found.setdefault(label, []).extend(part.strip() for part in value.split("／") if part.strip())
    full = [family + given for family in found.get("苗字", [])[:1] for given in found.get("名前", [])[:1]]
    return [*full, *(name for values in found.values() for name in values)]


def cast_speaker_names(cast: Iterable[dict], alias_key: str = "alias") -> dict[str, list[str]]:
    """Cast alias -> the names of that cast member (display name, and the names of a compiled profile), for removing a
    line's own "彩：" / 彩「…」 / "悠希|" label.

    Only the speaker's own names are listed per alias, so another character's name inside a line stays spoken text."""
    names: dict[str, list[str]] = {}
    for item in cast:
        alias, name = str(item.get(alias_key) or "").strip(), str(item.get("name") or "").strip()
        if alias and name:
            names.setdefault(alias, []).extend(dict.fromkeys([name, *_profile_names(item.get("profile"))]))
    return names


def leading_name_label(text: str, names: dict[str, Iterable[str]]) -> tuple[set[str], str]:
    """(speakers named, rest) for a text that starts with a known cast name and a bar ("悠希|ふふ。…"): a name column the
    model added after the speaker column (Gemma 4 26B, ai_job_ef3fa871c88f). A bar is never spoken, so the label is
    always removed; every speaker that has that name is returned for the caller to compare with the row's speaker.
    Text without such a label, or with nothing after it, comes back unchanged with no speakers."""
    stripped = text.lstrip()
    for name in sorted({str(item).strip() for values in names.values() for item in values if str(item).strip()},
                       key=len, reverse=True):
        labelled = re.match(rf"{re.escape(name)}\s*[|｜](?![|｜])\s*(.+)", stripped, re.DOTALL)
        if labelled:
            owners = {speaker for speaker, values in names.items() if name in {str(item).strip() for item in values}}
            return owners, labelled.group(1).strip()
    return set(), text
