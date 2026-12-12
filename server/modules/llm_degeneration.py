"""Detect a degenerating stream: a long whitespace run or a short phrase repeated again and again.

A constrained decoder that has nothing valid to write may emit whitespace until the token limit, and a sampler
may loop on one phrase. Both cost the whole remaining token budget for nothing, so an opted-in contract stops
the call and keeps everything before the degenerate part.
"""
from __future__ import annotations

WHITESPACE_RUN_LIMIT = 200  # consecutive whitespace characters at the end of the text
SHORT_UNIT_MAX = 3  # a 1-3 character period (a scream "あああ", a prolonged "ーーー") is judged by its length alone
REPEAT_RUN_LIMIT = 120  # characters a repeated period (any length) must cover at the end of the text: a laugh is not a loop
REPEAT_UNIT_MIN = 4  # characters in the shortest repeated phrase
REPEAT_UNIT_MAX = 20  # characters in the longest repeated phrase
REPEAT_COUNT_LIMIT = 8  # consecutive repetitions of one phrase
LINE_UNIT_MAX = 4  # inside one accepted line, a 1-4 character unit repeated over REPEAT_RUN_LIMIT characters is collapsed
_TAIL_WINDOW = max(REPEAT_UNIT_MAX * REPEAT_COUNT_LIMIT, REPEAT_RUN_LIMIT) * 2


class StreamDegenerationStop(RuntimeError):
    """A stream was stopped on purpose; `content` is everything before the degenerate part."""

    def __init__(self, reason: str, content: str) -> None:
        super().__init__(reason)
        self.reason = reason
        self.content = content


def _whitespace_run_start(text: str) -> int | None:
    stripped = len(text.rstrip())
    return stripped if len(text) - stripped >= WHITESPACE_RUN_LIMIT else None


def _repeat_run(text: str) -> tuple[int, int] | None:
    """(start, unit length) of a run of one repeated phrase that ends the text (the earliest start over the lengths)."""
    tail = text[-_TAIL_WINDOW:]
    offset = len(text) - len(tail)
    best: tuple[int, int] | None = None
    for size in range(1, REPEAT_UNIT_MAX + 1):
        unit = tail[-size:]
        if len(unit) < size or not unit.strip() or (size > SHORT_UNIT_MAX and (unit + unit).find(unit, 1) != size):
            continue  # a phrase made of a shorter period is judged as that period (a scream is not a repeated phrase)
        end = len(tail)
        count = 0
        while end - size >= 0 and tail[end - size:end] == unit:
            end -= size
            count += 1
        long_enough = count * size >= REPEAT_RUN_LIMIT and (size <= SHORT_UNIT_MAX or count >= REPEAT_COUNT_LIMIT)
        if long_enough and (best is None or end + offset < best[0]):
            best = end + offset, size
    return best


def _repeat_start(text: str) -> int | None:
    run = _repeat_run(text)
    return run[0] if run else None


def degeneration_cut(text: str) -> int | None:
    """The length of the text to keep when its end is degenerate, or None while it is healthy."""
    starts = [start for start in (_whitespace_run_start(text), _repeat_start(text)) if start is not None]
    return min(starts) if starts else None


def stop_on_degeneration(content: str) -> None:
    """Raise StreamDegenerationStop (carrying the healthy prefix) when the streamed text has degenerated.

    A repeated phrase keeps its first occurrence: only the repetitions are degenerate, and a line that is nothing but
    one dramatic silence (「……。」) is a valid line.
    """
    cut = degeneration_cut(content)
    if cut is None:
        return
    if _whitespace_run_start(content) == cut:
        raise StreamDegenerationStop("whitespace_run", content[:cut])
    run = _repeat_run(content)
    raise StreamDegenerationStop("repeated_phrase", content[:cut + (run[1] if run and run[0] == cut else 0)])


def _short_period(unit: str) -> bool:
    """A unit that is itself a repetition of a shorter one ("ああ") is judged as that shorter unit."""
    return (unit + unit).find(unit, 1) != len(unit)


def _first_line_run(text: str) -> tuple[int, int, int] | None:
    """(start, length, unit length) of the earliest run of a 1-4 character unit that covers REPEAT_RUN_LIMIT characters."""
    best: tuple[int, int, int] | None = None
    for size in range(1, LINE_UNIT_MAX + 1):
        index, limit = 0, len(text) - size
        while index < limit:
            if text[index] != text[index + size]:
                index += 1
                continue
            end = index
            while end < limit and text[end] == text[end + size]:
                end += 1
            length = end - index + size
            if length >= REPEAT_RUN_LIMIT and text[index:index + size].strip() and not _short_period(text[index:index + size]):
                if best is None or index < best[0]:
                    best = (index, length, size)
                break
            index = end + 1
    return best


def collapse_repeated_runs(text: str) -> str:
    """One accepted line with a degenerate run (a 1-4 character unit repeated over REPEAT_RUN_LIMIT characters, such as
    two thousand characters of 「……。」) keeps the text around it and one unit of the run; shorter repeats stay."""
    while run := _first_line_run(text):
        start, length, size = run
        text = text[:start + size] + text[start + (length // size) * size:]
    return text
