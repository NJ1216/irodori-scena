from __future__ import annotations

from server.app_deps import re, Any
from server.registry import deps


# These are glyph-only substitutions whose Japanese form is unambiguous.  The
# remaining disallowed glyphs deliberately go through the small reviewed-patch
# request below; a nearest-character substitution is not safe for them.
SAFE_SIMPLIFIED_GLYPH_REPLACEMENTS = {
    "说": "説", "为": "為", "个": "個", "门": "門", "见": "見", "听": "聴", "话": "話",
    "让": "譲", "过": "過", "对": "対", "实": "実", "问": "問", "间": "間", "开": "開",
    "关": "関", "应": "応", "现": "現", "样": "様", "从": "従", "进": "進", "远": "遠",
    "动": "動", "觉": "覚", "认": "認", "给": "給", "带": "帯", "种": "種", "书": "書",
    "车": "車", "东": "東", "长": "長", "难": "難", "无": "無", "乐": "楽", "头": "頭",
    "脸": "顔", "处": "処", "变": "変", "并": "並", "层": "層", "压": "圧", "严": "厳",
    "亲": "親", "纱": "紗", "还": "還",
}
CONTEXTUAL_SIMPLIFIED_GLYPHS = deps.DISALLOWED_SIMPLIFIED_CHINESE - SAFE_SIMPLIFIED_GLYPH_REPLACEMENTS.keys()
PRONOUNS = frozenset(("私", "わたし", "僕", "ぼく", "俺", "おれ", "あたし", "わし", "あなた", "あんた", "きみ", "お前", "おまえ", "貴方", "てめえ", "おたく"))
PRONOUN_EXCLUSIONS = frozenset(("自分", "うち", "我", "君"))


def _protected_ranges(text: str) -> list[range]:
    ranges: list[range] = []
    for opener, closer in (("「", "」"), ("『", "』"), ("“", "”")):
        start = 0
        while (open_at := text.find(opener, start)) >= 0:
            close_at = text.find(closer, open_at + 1)
            if close_at < 0:
                break
            ranges.append(range(open_at, close_at + 1))
            start = close_at + 1
    # Do not alter a phrase being repeated or cited without explicit quotes.
    for match in re.finditer(r"[^「」『』“”\n]{0,80}[。！？!?]?(?:って|だって|という)(?:[。！？!?]|$)", text):
        ranges.append(range(match.start(), match.end()))
    return ranges


def _is_protected(index: int, ranges: list[range]) -> bool:
    return any(index in item for item in ranges)


def _apply_safe_glyphs(drafted_chapters: list[dict[str, Any]]) -> list[dict[str, Any]]:
    chapters = []
    for item in drafted_chapters:
        lines = []
        for line in item["dialogue"].get("lines", []):
            text = str(line.get("text", ""))
            protected = _protected_ranges(text)
            normalized = "".join(
                SAFE_SIMPLIFIED_GLYPH_REPLACEMENTS.get(character, character)
                if not _is_protected(index, protected) else character
                for index, character in enumerate(text)
            )
            lines.append({**line, "text": normalized})
        dialogue = {**item["dialogue"], "lines": lines}
        chapters.append({**item, "dialogue": dialogue, "spoken": deps.spoken_dialogue_count(dialogue)})
    return chapters


def normalize_draft_notation_locally(drafted_chapters):
    """Apply only deterministic one-to-one glyph substitutions."""
    return _apply_safe_glyphs(drafted_chapters)


deps.register(__name__, ["normalize_draft_notation_locally"])
