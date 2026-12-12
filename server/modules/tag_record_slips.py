"""Deterministic repair of tag-record slips that have exactly one reading (owner-approved 2026-12-11).

Recorded local models (Gemma 4 26B/31B, gemma4:12b) and Claude Sonnet 5.5 wrote usable proposals with small
syntax slips. Each rule below fires only when the slip can be read one way; anything else is left as written,
so the parser drops it as before. A repaired record is validated and anchored like any other record: a phrase
that is not in the line is still dropped, never guessed. A bare delivery tag without `@` means the whole line
(`@line_start`, owner decision 2026-12-11); any other bare tag is left alone.
"""
from __future__ import annotations

import re
from collections.abc import Callable

from server.modules.expression_vocabulary import SCOPE_TAGS

_POSITIONS = ("line_start", "line_end")
_SPEAKER_ALIAS = re.compile(r"[A-Z]{1,2}")
_BRACKETED_OCCURRENCE = re.compile(r"\[\s*#\s*(\d+)\s*\]$")
# A comma (instead of ";") followed by a whole next record "tag@": only a known tag counts as a record start.
_JOINED_RECORD = re.compile(r"[,，、]\s*(\[?[A-Za-z][A-Za-z ,'\-]*?\]?|<[A-Za-z]+>)\s*@")


def _word(text: str) -> str:
    return " ".join(text.strip().strip("[]").lower().split())


def _is_record_start(tag: str, known: Callable[[str], object]) -> bool:
    if tag.startswith("<"):
        return tag[1:-1].strip().lower() in SCOPE_TAGS
    return known(_word(tag)) is not None


def _split_joined(item: str, known: Callable[[str], object]) -> list[str]:
    """`smug@ふふ,gentle@そう言って` is two records; a comma tag such as `calm, deadpan@line_start` is one."""
    head, separator, rest = item.partition("@")
    if not separator:
        return [item]
    cuts = [match.start() for match in _JOINED_RECORD.finditer(rest) if _is_record_start(match.group(1), known)]
    if not cuts:
        return [item]
    pieces, start = [], 0
    for cut in cuts:
        pieces.append(rest[start:cut])
        start = cut + 1
    pieces.append(rest[start:])
    return [f"{head}@{pieces[0]}".strip(), *(piece.strip() for piece in pieces[1:])]


def _clean_target(target: str) -> str:
    """`X@X` is X; a trailing speaker alias (`これ@B`) is dropped; `あはは[#1]` is `あはは#1`."""
    target = _BRACKETED_OCCURRENCE.sub(lambda match: f"#{match.group(1)}", target.strip())
    if "@" not in target:
        return target
    segments = [segment.strip() for segment in target.split("@")]
    if len(set(segments)) == 1:
        return segments[0]
    phrase = "@".join(segments[:-1])
    # An e-mail address or handle ("info@AB") ends its phrase in an ASCII word character: that is text, kept as is.
    if _SPEAKER_ALIAS.fullmatch(segments[-1]) and phrase and not (phrase[-1].isascii() and phrase[-1].isalnum()):
        return _clean_target(phrase)
    return target


def _repair(item: str, known: Callable[[str], object]) -> str:
    head, separator, rest = item.partition("@")
    if not separator:
        # A delivery tag without a target is the whole line (owner decision 2026-12-11: line start and base are one).
        return f"{item.strip()}@line_start" if known(_word(item)) == "delivery" else item
    if "~" in head and "~" not in rest:  # "tag~reason@target"
        head, _, reason = head.partition("~")
        rest = f"{rest}~{reason}"
    target, tilde, reason = rest.partition("~")
    target = _clean_target(target)
    tag = head.strip()
    if tag in _POSITIONS and known(_word(target)) is not None:  # "line_end@soft breathy giggle"
        tag, target = target.strip(), tag
    word = _word(tag)
    if (not tag.startswith(("<", "[")) and word in SCOPE_TAGS and known(word) is None
            and target not in _POSITIONS and not reason.strip()):
        tag = f"<{word}>"  # "emphasis@違います": a scope name written without its brackets
    return f"{tag}@{target}{tilde}{reason}"


def repair_tag_items(item: str, known: Callable[[str], object]) -> list[str]:
    """One `;`-separated item as one or more records with their one-reading slips repaired."""
    return [_repair(piece, known) for piece in _split_joined(item, known) if piece]
