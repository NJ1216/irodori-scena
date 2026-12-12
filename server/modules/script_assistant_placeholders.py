"""The placeholders a script assistant job puts where a line keeps its emoji or markup, and how a response is cleaned of them."""
from __future__ import annotations

import re
import unicodedata

# A model may write a placeholder loosely: any case, full-width brackets, {braces} or <angles>, missing brackets, a space instead of "_".
# The letter guard sits right before the word, so "xmark1" is the author's word while "OK[MARK_1]" is a placeholder.
def _wide(word: str) -> str:
    """A pattern for the word in any case, half or full width."""
    return "".join(f"[{c}{c.upper()}{chr(0xFF41 + ord(c) - 97)}{chr(0xFF21 + ord(c) - 97)}]" for c in word)


_LETTER_BEFORE = "A-Za-z" + chr(0xFF21) + "-" + chr(0xFF3A) + chr(0xFF41) + "-" + chr(0xFF5A)


def _loose(word: str) -> re.Pattern[str]:
    return re.compile(
        r"(?:[\[［{｛<＜]\s*)?(?<![" + _LETTER_BEFORE + "])" + _wide(word) + r"[_＿\s-]?(\d+)(?:\s*[\]］}｝>＞])?"
    )


LOOSE = {"mark": _loose("mark"), "emoji": _loose("emoji")}
_STRICT = {"mark": re.compile(r"\[MARK_(\d+)\]"), "emoji": re.compile(r"\[EMOJI_(\d+)\]")}
# A recognised placeholder is swapped for private-use brackets, so author words that look alike can never be mistaken for it.
_HOLD_OPEN, _HOLD_CLOSE = chr(0xE000), chr(0xE001)
HELD = re.compile(_HOLD_OPEN + r"(\d+)" + _HOLD_CLOSE)


def normal(token: str) -> str:
    """A placeholder-shaped token without case, width, spaces, underscores, hyphens or brackets: "Mark 12" == "MARK＿12"."""
    return re.sub(r"[\s_\-\[\]{}<>]", "", unicodedata.normalize("NFKC", token).casefold())


def reserved_words(word: str, author_text: str) -> set[str]:
    """The placeholder-like words (normalised) the author's own text already contains."""
    return {normal(match.group(0)) for match in LOOSE[word].finditer(author_text)}


def hold_placeholders(candidate: str, count: int, reserved: set[str], word: str) -> str:
    """Mark the model's `word` placeholders (1..count); strip other placeholder-shaped tokens; keep the author's own look-alikes.

    `reserved` holds the normalised placeholder-like words of the author's text. The strict "[MARK_n]" in range is always the job's
    own placeholder (an author's strict spelling is rejected before this).
    """

    def hold(match: re.Match[str]) -> str:
        number = int(match.group(1))
        in_range = 1 <= number <= count
        if in_range and _STRICT[word].fullmatch(match.group(0)):
            return f"{_HOLD_OPEN}{number}{_HOLD_CLOSE}"
        if normal(match.group(0)) in reserved:
            return match.group(0)  # the author's own word, however the model re-spelled it
        # A placeholder-shaped token the author never wrote is the model's wrapper: in range it is a placeholder, else it goes.
        return f"{_HOLD_OPEN}{number}{_HOLD_CLOSE}" if in_range else ""

    return LOOSE[word].sub(hold, candidate)


def collides(word: str, count: int, author_text: str) -> bool:
    """True when the author's own text already holds a job placeholder (1..count), so the model's copy cannot be told apart."""
    return any(1 <= int(match.group(1)) <= count for match in _STRICT[word].finditer(author_text))


_PAIRS = (("\\[", "\\]"), ("［", "］"), ("\\{", "\\}"), ("｛", "｝"), ("<", ">"), ("＜", "＞"))
_BRACKETED = {
    word: re.compile("|".join(f"{o}\\s*{_wide(word)}[_＿\\s-]?\\d+\\s*{c}" for o, c in _PAIRS)) for word in ("mark", "emoji")
}


def strip_stray_placeholders(text: str, author_text: str = "") -> str:
    """Remove the bracketed placeholders ("[EMOJI_1]", "{EMOJI_1}", "<MARK_2>", "［ｍａｒｋ＿2］", any case) the text still holds, so none is shown or stored.

    Unbracketed look-alikes ("Mark 2", "emoji 3つ") are ordinary words and stay; they are handled only where a line carried
    placeholders (hold_placeholders). Brackets the author's own text already holds stay. No other spacing is touched.
    """
    for word, pattern in _BRACKETED.items():
        reserved = reserved_words(word, author_text)
        text = pattern.sub(lambda match: match.group(0) if normal(match.group(0)) in reserved else "", text)
    return text
