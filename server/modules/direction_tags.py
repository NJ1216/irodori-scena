"""Tag proposals inside one AI-direction record (tags models only)."""
from __future__ import annotations

from server.modules.base_delivery_proposals import BaseProposal, lift_line_start_delivery
from server.modules.llm_tag_policy import TagReport, apply_tag_records, parse_tag_records
from server.modules.tag_kinds import ALL_TAG_GROUPS, keep_enabled_records, markup_groups, strip_markup_groups


def directed_tag_text(
    source: str, proposal: str, *, overwrite: bool, complete: bool, report: TagReport | None = None,
    kinds: frozenset[str] = ALL_TAG_GROUPS,
) -> str | None:
    """The line text with the accepted tag records inserted, or None when nothing changes.

    Only records of the enabled kinds are kept; each other record is dropped on its own. Existing tags of the
    enabled kinds are replaced only under overwrite, and only when a record was actually accepted; tags of the
    other kinds are never touched. Without overwrite a kind that already has a tag on the line gets no proposal
    (each kind is judged on its own).
    """
    return directed_tags(source, proposal, overwrite=overwrite, complete=complete, report=report, kinds=kinds)[0]


def directed_tags(
    source: str, proposal: str, *, overwrite: bool, complete: bool, report: TagReport | None = None,
    kinds: frozenset[str] = ALL_TAG_GROUPS, current_base: object = None, base_proposal: BaseProposal | None = None,
    lift_base: bool = False,
) -> tuple[str | None, list[str] | None]:
    """directed_tag_text plus, when `lift_base` is on and the rules allow it, the line-start delivery tag as base values.

    The lifted tag is counted as accepted but not inserted (see `lift_line_start_delivery`).
    """
    proposal = proposal.strip()
    if proposal in {"", "NONE"} or not kinds:
        return None, None
    blocked = frozenset() if overwrite else kinds & markup_groups(source)
    kinds = kinds - blocked
    if not kinds:
        return None, None
    records = keep_enabled_records(parse_tag_records(proposal, final_record_complete=complete, report=report), kinds, report, blocked)
    base_values = None
    if lift_base:
        records, base_values = lift_line_start_delivery(records, current_base, base_proposal, overwrite=overwrite)
        if base_values is not None and report is not None:
            report.accepted += 1
    base_text = strip_markup_groups(source, kinds) if overwrite else source
    directed = apply_tag_records(base_text, records, report=report)
    if directed is None and base_values is not None:
        directed = base_text  # the lifted tag counts as accepted: overwrite still clears the old tags of these kinds
    return (directed if directed not in (None, source) else None), base_values
