"""話速 on Irodori-TTS v5: a whole-line pace scope instead of a duration scale.

v4.1 reads 話速 as `duration_scale = 1 / rate` (its predicted length has slack). v5's tag-aware duration
predictor is tight and v5 always fills exactly the planned length, so shrinking the budget cut the end of a
line off (measured 2026-12-12 JST, docs/notes/inference-findings.md). On v5 the length is left to the
predictor (`duration_scale` 1.0) and 話速 is sent as a whole-line `<slow>` / `<fast>` scope on a copy of
the text, which changes the predicted length itself. The stored line text is never changed.
"""

from __future__ import annotations

import re
import unicodedata

from server.modules.annotation_filter import FREE_TAG_MARKUP, SCOPE_MARKUP

V5_DURATION_SCALE = 1.0
SLOW_BELOW = 0.9  # 話速 under this sends <slow>
FAST_ABOVE = 1.3  # 話速 over this sends <fast>
PACE_SCOPES = ("slow", "fast")
# Measured total length against the untagged line at duration_scale 1.0 (590 takes, 3 voices, 5 lines, 2 seeds).
PACE_LENGTH_FACTORS = {"slow": 1.38, "fast": 0.745}
# Measured characters per second of an untagged v5 line at duration_scale 1.0 (whole file, same takes).
V5_CHARACTERS_PER_SECOND = 5.0

_MARKUP = re.compile(f"{FREE_TAG_MARKUP.pattern}|{SCOPE_MARKUP.pattern}")
_PACE_MARKER = re.compile(r"<(/?)(slow|fast)>")


def rate_band_prompt(rate_min: float, rate_max: float) -> str:
    """The LLM instruction for v5 rate (prompt text only): 話速 acts in bands, so only a value across a band
    boundary changes the pace. Examples are 0.8 / 1.4 kept inside the request's rate range."""
    slow = f"{max(rate_min, 0.8):.2f}" if rate_min < SLOW_BELOW else None
    fast = f"{min(rate_max, 1.4):.2f}" if rate_max > FAST_ABOVE else None
    rule = (f"rateは段階で効く：{SLOW_BELOW}未満はゆっくり、{SLOW_BELOW}〜{FAST_ABOVE}は普通の速さ（この中の違いは音声に出ない）、"
            f"{FAST_ABOVE}超は速い。")
    examples = "や".join(value for value in (slow, fast) if value)
    if not examples:
        return rule + "rateは1.00にする。"
    return rule + f"行全体の速さをはっきり変えたいときだけ{examples}のように段階をまたぐ値にし、それ以外は1.00にする。"


def is_v5(capabilities: dict | None) -> bool:
    """The v5 (voice + style caption) models; the same switch that selects the v5 request."""
    return (capabilities or {}).get("captionKind") == "voice+style"


def pace_scope_for_rate(rate: float) -> str | None:
    if rate < SLOW_BELOW:
        return "slow"
    if rate > FAST_ABOVE:
        return "fast"
    return None


def _spoken_bounds(text: str) -> tuple[int, int] | None:
    """The first and last spoken character outside markup, whitespace and punctuation (end exclusive), as the
    AI tag policy reads a whole-line scope (llm_tag_policy._spoken_bounds)."""
    spoken = [index for index, char in enumerate(_MARKUP.sub(lambda m: "\0" * len(m.group(0)), text))
              if char != "\0" and not char.isspace() and not unicodedata.category(char).startswith("P")]
    return (spoken[0], spoken[-1] + 1) if spoken else None


def _pace_ranges(text: str) -> list[tuple[str, int, int]]:
    """Author pace scopes as (name, inner start, inner end); an unclosed scope runs to the end of the text."""
    ranges: list[tuple[str, int, int]] = []
    open_markers: list[tuple[str, int]] = []
    for match in _PACE_MARKER.finditer(text):
        name = match.group(2)
        if not match.group(1):
            open_markers.append((name, match.end()))
            continue
        for index in range(len(open_markers) - 1, -1, -1):
            if open_markers[index][0] == name:
                ranges.append((name, open_markers[index][1], match.start()))
                del open_markers[index:]
                break
    ranges.extend((name, start, len(text)) for name, start in open_markers)
    return ranges


def author_whole_line_pace(text: str) -> str | None:
    """The author's pace scope that covers the whole spoken text, if any (outermost first)."""
    bounds = _spoken_bounds(text)
    if bounds is None:
        return None
    covering = [(start, name) for name, start, end in _pace_ranges(text) if start <= bounds[0] and bounds[1] <= end]
    return min(covering)[1] if covering else None


def whole_line_pace_scope(text: str, rate: float) -> str | None:
    """The scope 話速 adds to the whole line, or None.

    The author's tags win: nothing is added when the author already wrapped the whole line in a pace scope,
    or uses the same scope inside the line (nesting the same scope is refused). A different pace scope on a
    phrase stays and combines with the whole-line one.
    """
    scope = pace_scope_for_rate(rate)
    if scope is None or _spoken_bounds(text) is None or author_whole_line_pace(text) is not None:
        return None
    if re.search(rf"</?{scope}>", text):
        return None
    return scope


def with_pace_scope(text: str, rate: float) -> str:
    """A copy of the text to send to v5, wrapped in the 話速 scope when one applies."""
    scope = whole_line_pace_scope(text, rate)
    return f"<{scope}>{text}</{scope}>" if scope else text


def v5_length_factor(text: str, rate: float) -> float:
    """The expected length against the untagged line: the whole-line pace actually sent (author's or 話速's)."""
    scope = author_whole_line_pace(text) or whole_line_pace_scope(text, rate)
    return PACE_LENGTH_FACTORS.get(scope or "", 1.0)
