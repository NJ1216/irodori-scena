"""Script assistant on tags models: reading the response, free-tag proposals and counters."""
from __future__ import annotations

from typing import Any

from server.draft_protocol import parse_dialogue_protocol
from server.modules.dialogue_text_hygiene import cast_speaker_names
from server.modules.draft_tag_lines import finish_tag_lines
from server.modules.llm_tag_policy import TagReport, llm_prose, strip_tag_markup
from server.modules.script_assistant_cast_composition import with_rewrite_speakers
from server.registry import deps

_CUT_FINISH_REASONS = {"length", "missing_terminal_event"}


def is_tags_job(request: Any) -> bool:
    return getattr(request, "expression_control", "emoji") == "tags"


def forget_finish_reason() -> None:
    deps.DRAFT_LLM_THREAD_CONTEXT.finish_reason = None


def response_cut_off() -> bool:
    """True when the provider stopped the last response before its natural end."""
    return getattr(deps.DRAFT_LLM_THREAD_CONTEXT, "finish_reason", None) in _CUT_FINISH_REASONS


def parse_assistant_lines(
    request: Any, raw: str, *, allowed_speakers: set[str], speaker_aliases: dict[str, str],
    cast: list[dict[str, Any]] | None = None, originals: list[dict[str, Any]] | None = None,
    request_names: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Parse the pipe response; on a tags job also clean the bodies and mark a cut-off tags record.

    `originals` (a paraphrase's target rows) let a record that names its row but not its speaker keep its owner;
    `request_names` (the names of every cast of the request) mark a speaker field that is no part of the text.
    """
    names = cast_speaker_names(cast or [])
    if originals and request.operation == "paraphrase":
        cast_names = [*(name for values in names.values() for name in values), *(request_names or [])]
        raw = with_rewrite_speakers(raw, originals, speaker_aliases, cast_names)
    parsed = parse_dialogue_protocol(
        raw, allowed_speakers=allowed_speakers, speaker_aliases=speaker_aliases,
        expression_control=request.expression_control, speaker_names=names,
    )
    if is_tags_job(request) and request.operation != "cast-compose":
        # Only a pipe response can end mid-item; cast composition returns text only and keeps its placeholders.
        parsed["_partial"] = response_cut_off()
        parsed["_contract_mode"] = "legacy"
        finish_tag_lines(parsed, raw, "tags")
    return parsed.get("lines", [])


def body_text(request: Any, raw_text: str) -> str:
    """The model-authored body: no emoji, and on a tags job no markup either. Cast composition keeps its placeholders."""
    if request.operation == "cast-compose" and not is_tags_job(request):
        return deps.strip_draft_emojis(raw_text).strip()
    return llm_prose(deps.strip_draft_emojis(raw_text), request.expression_control).strip()


def editable_direction(request: Any, direction: dict[str, str]) -> dict[str, str]:
    """Cast composition is text only: a tags field the model adds never replaces the author's tags."""
    if is_tags_job(request) and request.operation == "cast-compose":
        return {key: value for key, value in direction.items() if key not in ("tags", "base")}
    return direction


def row_base_delivery(patch: dict[str, Any], source: dict[str, Any] | None) -> dict[str, list[str]]:
    """The base delivery a proposal row carries: the accepted proposal, else the one of the line it replaces ([] clears)."""
    base = patch["baseDelivery"] if "baseDelivery" in patch else (source or {}).get("baseDelivery")
    return {"baseDelivery": list(base)} if isinstance(base, list) and base else {}


def has_spoken_text(text: str) -> bool:
    return bool(llm_prose(text, "tags").strip())


def free_tag_rows(report: TagReport) -> list[dict[str, str]]:
    return [{"tag": tag, "reason": reason} for tag, reason in report.free_tags]


def spoken_length(request: Any, text: str) -> int:
    plain = deps.strip_draft_emojis(text)
    return len(strip_tag_markup(plain) if is_tags_job(request) else plain)


def free_tag_count(groups: list[dict[str, Any]]) -> int:
    """Free tags of the rows that stay in the proposal (never of rows dropped on the way)."""
    return sum(len(row.get("freeTags", [])) for group in groups for row in group.get("rows", []))
