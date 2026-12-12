"""The AI's proposal of a line's base delivery (the `base` field of a tags job).

The field is read part by part: an unknown, sound, non-ASCII or surplus part is dropped on its own and the
usable parts stay. Nothing is invented, no repair call is made, and the current value is kept whenever the
proposal is missing, unusable, or not allowed to overwrite it.
"""
from __future__ import annotations

from dataclasses import dataclass

from server.modules.base_delivery import base_delivery_tag, checked_base_delivery
from server.modules.expression_vocabulary import split_tag_parts
from server.modules.llm_tag_policy import TagRecord, TagReport, drop_tag

BASE_CAP = 2
_NONE_WORDS = frozenset({"none", "指定なし"})


@dataclass(frozen=True)
class BaseProposal:
    values: tuple[str, ...] | None  # None is an explicit "none" (指定なし)


def _normalized(text: str) -> str:
    lowered = "".join(character.lower() if character.isascii() else character for character in text)
    return " ".join(lowered.replace("[", " ").replace("]", " ").split())


def parse_base_proposal(value: object, *, report: TagReport | None = None) -> BaseProposal | None:
    """The usable base delivery of one `base=` value; None when nothing in it is usable."""
    if not isinstance(value, str):
        return None
    text = _normalized(value)
    if not text:
        return None
    if text in _NONE_WORDS:
        return BaseProposal(None)
    values: list[str] = []
    for part, kind in split_tag_parts(text):
        if not part:
            continue
        if not part.isascii():
            drop_tag(report, part, "non_ascii")
        elif kind is None:
            drop_tag(report, part, "base_unknown")
        elif kind != "delivery":
            drop_tag(report, part, "base_sound")
        elif part in values:
            continue
        elif len(values) >= BASE_CAP:
            drop_tag(report, part, "cap")
        else:
            values.append(part)
    return BaseProposal(tuple(values)) if values else None


def base_delivery_patch(current: object, proposal: BaseProposal | None, *, overwrite: bool) -> dict[str, list[str]]:
    """{"baseDelivery": [...]} when the proposal changes the line; [] clears it. Empty when nothing changes."""
    if proposal is None:
        return {}
    has_current = base_delivery_tag(current) is not None
    if has_current and not overwrite:
        return {}
    if proposal.values is None:
        return {"baseDelivery": []} if has_current else {}
    proposed = list(proposal.values)
    if base_delivery_tag(proposed) is None or (has_current and current == proposed):
        return {}
    return {"baseDelivery": proposed}


def lift_line_start_delivery(
    records: list[TagRecord], current: object, proposal: BaseProposal | None, *, overwrite: bool = False,
) -> tuple[list[TagRecord], list[str] | None]:
    """Split the first delivery tag at line_start off the records when it should be the line's base delivery.

    The line's final base is: the AI's usable base, else this tag under overwrite, else the kept existing base, else
    this tag. So it moves only when the AI proposed no usable base (null, empty, omitted, none and an unusable value are
    not a proposal: a strict transport writes null for every field it has nothing for) and either overwrite is on or
    the line ends with no base: none is stored, or an explicit `none` clears it under overwrite. Sound, scope, mid-line and later
    delivery tags stay in the records. Returns (the remaining records, the base values or None).
    """
    cleared = proposal is not None and proposal.values is None and overwrite
    # Since 2026-12-11 no base field is asked for: under overwrite the line-start tag replaces a stored base, as a
    # written base did (base_delivery_patch still keeps an unchanged one).
    replaces = overwrite and proposal is None
    if (proposal is not None and proposal.values is not None) or (
            base_delivery_tag(current) is not None and not (cleared or replaces)):
        return records, None
    for index, record in enumerate(records):
        if record.kind != "delivery" or record.placement != "line_start":
            continue
        values = checked_base_delivery([part.strip() for part in record.tag.split(",")])
        if values is None or len(values) > BASE_CAP:
            return records, None
        return records[:index] + records[index + 1:], values
    return records, None


def base_delivery_rules(number: int = 8) -> str:
    """The prompt rule of the line's base delivery: a line-start delivery tag that the app lifts into the base
    (owner decision 2026-12-11; no separate base field is asked for). The candidates are in the delivery-tag rule."""
    return (
        f"{number}. 行全体の基本の話し方は、tagsの最初の記録として話し方タグを`@line_start`で書く（最大2個はカンマで一つの記録にする。"
        "例: `calm, deadpan@line_start`）。行の途中の変化は語句の直前に置く話し方タグで書く。基本の話し方の欄は別に書かない。"
        "既存の基本の話し方がある行は、置き換えが許可されている場合だけ`@line_start`で新しい話し方を書く。"
    )
