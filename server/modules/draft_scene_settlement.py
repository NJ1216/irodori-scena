"""Which scenes of a dialogue call count as finished besides the model's own `complete` flag.

docs/notes/ai-draft-pipeline.md (scene completion, 2026-12-11): a scene the model left open but went past in the
same response, or that already holds its planned share, is finished; a scene whose response was mostly copies of
earlier lines, dropped by the duplicate filter, is not finished by its flag when it kept under half its request.
No line is added or changed here, except that a third or later repeat of a line in the last chapter is not accepted
(owner decisions A and C, drop_ending_repeats); otherwise this only decides whether a scene is continued and how it is
counted. Such a drop in the ending finishes the ending (owner decision B, settle_ending_call).
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from typing import Any

from server.modules.draft_algorithms import draft_dialogue_signature
from server.modules.llm_token_ratio import runs_locally
from server.registry import deps

# A context-sized piece's `complete` finishes its scene once the scene holds this share of its request.
PIECE_COMPLETE_RATIO = 0.7
# All-copies responses of the ending that do not use up one of its two attempts, per job.
ENDING_COPY_REFUNDS = 2
# The ending's own call finishes it only once its new lines hold this share of its planned characters, the same share as
# a context-sized piece (owner rule 2026-12-11: the ending is never abrupt, its share is protected, finishing slightly
# long is preferred). Its own `complete` before that is not enough.
ENDING_COMPLETE_RATIO = PIECE_COMPLETE_RATIO
# Ending responses that wrote new lines short of that share and do not use up one of its two attempts, per job.
ENDING_SHORT_REFUNDS = 4

# SCENA's own runtime and Ollama: a script that runs long is acceptable, an unfinished scene or a climax cut down to
# save length is not (owner decision 2026-12-24). A cloud model keeps the length rules, since every call is billed.
COMPLETION_FIRST_PROVIDERS = frozenset({"scena-local", "ollama"})


def completion_first(run: Any) -> bool:
    request = run.__dict__.get("request")
    provider = getattr(request, "provider", "")
    return provider in COMPLETION_FIRST_PROVIDERS and runs_locally(provider, getattr(request, "model", ""))


def without_unread_endings(run: Any, inferred: dict[str, str]) -> dict[str, str]:
    """Completion first: a scene the model says is unfinished gets its one continuation although it already holds its
    share; only after that does the share finish it."""
    if not completion_first(run):
        return inferred
    return {source: reason for source, reason in inferred.items()
            if reason != "share_written" or run.attempt_counts.get(source, 0) >= 2}


def piece_refund_limit(share: int, piece: int) -> int:
    """Context-sized pieces of one scene that do not use up an attempt: the pieces its share needs, plus two."""
    return math.ceil(max(0, share) / max(1, piece)) + 2


def new_characters_by_source(lines: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for line in lines:
        source = str(line.get("development_id", ""))
        counts[source] = counts.get(source, 0) + len(str(line.get("text", "")))
    return counts


def fresh_characters_by_source(lines: list[dict[str, Any]], prior_texts: list[str]) -> dict[str, int]:
    """Characters of the lines that are not word for word an accepted line or an earlier line of the response. The
    duplicate filter keeps short lines, so a closing line repeated nine times ("ああ。さあ、行きましょう。",
    ai_job_7f64ec6b723e D8.2-D8.4) was accepted each time; such a repeat does not write the ending's share."""
    seen = {draft_dialogue_signature(text) for text in prior_texts}
    counts: dict[str, int] = {}
    for line in lines:
        text = str(line.get("text", ""))
        signature = draft_dialogue_signature(text)
        if signature and signature not in seen:
            source = str(line.get("development_id", ""))
            counts[source] = counts.get(source, 0) + len(text)
        seen.add(signature)
    return counts


def settle_ending(completed: set[str], *, ending: str, fresh_total: int, fresh_now: int,
                  share: int) -> tuple[set[str], bool]:
    """(completed, short) for a call that wrote the ending. Short of ENDING_COMPLETE_RATIO of its share in new lines,
    its `complete` does not finish it, and `short` says whether the call wrote new lines that should not use up one
    of its two attempts. ai_job_7f64ec6b723e: the ending D8.5 closed with "ええ。共に。」「さあ、行こう。」「はい。"
    after 155 of its 900 characters and was accepted as finished."""
    if share <= 0 or fresh_total >= ENDING_COMPLETE_RATIO * share:
        return completed, False
    return completed - {ending}, fresh_now > 0


def settle_ending_call(run: Any, sources: list[str], completed: set[str], lines: list[dict[str, Any]], *,
                       piece: int, dominated: bool) -> set[str]:
    """DraftDialogueRun._settle for the ending's own call: settle_ending on the new lines of the ending written so far
    (kept on the run as `ending_fresh`, in forward-pipeline.json). A short response with new lines gives its attempt
    back, ENDING_SHORT_REFUNDS times per job; a context-sized piece has its own refunds and a mostly copied response
    the copy refunds. A short draft written in one call, and a call that writes the ending with other scenes, is not
    settled here: nothing follows it (docs/notes/ai-draft-pipeline.md, short drafts)."""
    ending = run.ending_source
    if settled_by_repeat_now(run):  # owner decision B, settle_by_repeat
        return completed | {ending}
    if list(sources) != [ending] or (run.__dict__.get("plan") or {}).get("_single_stage") is True:
        return completed
    fresh_now = fresh_characters_by_source(lines, run.__dict__.get("prior_texts", [])).get(ending, 0)
    fresh = run.__dict__.setdefault("ending_fresh", {"total": 0, "refunds": 0})
    fresh["total"] += fresh_now
    reported = ending in completed
    completed, short = settle_ending(completed, ending=ending, fresh_total=fresh["total"], fresh_now=fresh_now,
                                     share=run.planned_shares.get(ending, 0))
    refunded = run.__dict__.get("refunded_now", set())
    if short and not piece and not dominated and ending not in refunded and fresh["refunds"] < ENDING_SHORT_REFUNDS:
        fresh["refunds"] += 1
        run.attempt_counts[ending] -= 1
        run.refunded_now = refunded | {ending}
        # The continuation is a call of its own: the cap grows by one with it (at most ENDING_SHORT_REFUNDS per job),
        # as only two ending calls were reserved in it (draft_schedule.planned_call_budget).
        if "call_limit" in run.__dict__:
            run.call_limit += 1
            run.reserve_limit = run.__dict__.get("reserve_limit", 0) + 1
            if "job_id" in run.__dict__:  # the progress view shows the grown cap, as _scale_call_limit does
                deps.update_draft_job(run.job_id, hardCallCap=run.call_limit, plannedDialogueCalls=run.call_limit,
                                      plannedReserveCalls=run.reserve_limit)
    limit = run.__dict__.get("call_limit")
    if reported and ending not in completed and limit is not None and run.__dict__.get("calls", 0) >= limit:
        completed = completed | {ending}  # no call left for a continuation: the model's own end marker stands
    return completed


def ending_line_key(text: str) -> str:
    """The text a repeat in the ending is compared by: NFKC (full and half width), no whitespace, one form of the wave
    dash and of a middle-dot ellipsis. Punctuation stays, so 「……。」 is a line of its own, not an empty key."""
    normalized = re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text)))
    return normalized.replace("〜", "~").replace("・・・", "...")


# Decision C leaves short backchannels outside the ending alone: a duplicate-filter signature (NFKC, casefolded, no
# punctuation, ellipsis, symbols or spaces) of at most this many characters, 「はい。」「ええ。」「……。」.
LAST_CHAPTER_SHORT_LINE = 4


def last_chapter_sources(run: Any) -> set[str]:
    """The scenes of the chapter that holds the ending, from the plan's scenes per chapter (owner decision C). With one
    chapter that has scenes, or without the plan's chapters, the ending alone (decision A only)."""
    ending = run.ending_source
    chapters = [{str(item).split("|", 1)[0] for item in items} for items in run.__dict__.get("developments", [])]
    chapters = [sources for sources in chapters if sources]
    if len(chapters) > 1:
        for sources in chapters:
            if ending in sources:
                return sources
    return {ending}


def _repeat_key(line: dict[str, Any], *, ending: str, chapter: set[str]) -> str:
    """The key a line is counted by under decisions A and C, or "" when it is neither counted nor dropped."""
    source, text = line.get("development_id"), str(line.get("text", ""))
    if source not in chapter:
        return ""
    if source != ending and len(draft_dialogue_signature(text)) <= LAST_CHAPTER_SHORT_LINE:
        return ""
    return ending_line_key(text)


def drop_ending_repeats(run: Any, candidate: dict[str, Any]) -> int:
    """Owner decisions A (2026-12-11) and C (2026-12-12, docs/notes/ai-draft-pipeline.md): a line of the last chapter
    whose text already occurs twice among the chapter's accepted lines and the earlier lines of this response is not
    accepted, whichever of the chapter's scenes it is in; in the ending whatever its length, before it not a short line
    (LAST_CHAPTER_SHORT_LINE). A drop in the ending usually finishes the ending (owner decision B, settle_by_repeat;
    `ending_repeats_now` counts those); a drop in an earlier scene of the chapter finishes nothing. ai_job_5e3ce5b2db0a
    kept 「共に、光の先へと。」「共に、未来へ。」 five times each in D8.5, ai_job_4acfb21d3f7c 「ええ。一歩ずつ、大切に。」
    six times across D8.3 to D8.5 (the duplicate filter keeps lines under 12 characters). Returns how many lines were
    dropped; they are kept in `ending_repeat_drops`."""
    ending, chapter = run.ending_source, last_chapter_sources(run)
    counts = Counter(_repeat_key(line, ending=ending, chapter=chapter) for item in run.drafted
                     for line in item["dialogue"].get("lines", []))
    kept, drops = [], run.__dict__.setdefault("ending_repeat_drops", [])
    before, run.ending_repeats_now = len(drops), 0
    for line in candidate.get("lines", []):
        source, key = line.get("development_id"), _repeat_key(line, ending=ending, chapter=chapter)
        if key and counts[key] >= 2:
            drops.append({"call": run.__dict__.get("calls", 0), "source": str(source), "text": str(line.get("text", ""))})
            run.ending_repeats_now += int(source == ending)
            continue
        if key:
            counts[key] += 1
        kept.append(line)
    candidate["lines"] = kept
    return len(drops) - before


# Failures of the call itself: the transport, the request, or a stream that ended without its final event.
INTERRUPTED_FAILURES = {"draft_transport_failed", "dialogue_call_failures", "draft_context_insufficient"}


def call_interrupted(raw: dict[str, Any], failure: str) -> bool:
    """The transport or the output limit cut the call. The app's own repetition stop is not such a cut."""
    return (failure in INTERRUPTED_FAILURES or str(failure).startswith("stream interrupted")
            or raw.get("_finish_reason") in {"length", "missing_terminal_event"})


def settle_by_repeat(run: Any, candidate: dict[str, Any], raw: dict[str, Any], failure: str) -> bool:
    """Owner decision B (2026-12-12, docs/notes/ai-draft-pipeline.md, ending repeats): a call that dropped a line of
    the ending (not of an earlier scene of the last chapter) under drop_ending_repeats finishes the ending with its
    other lines; no continuation, piece refund or
    call-cap growth follows for its share. ai_job_76d38ebe0a2a dropped one in dialogue-58, and its three continuations
    (dialogue-59 to 61) only wrote variants of the same closing lines, ending_incomplete. Not when the call was cut
    (call_interrupted), nor when the ending would hold no stored line after it (two copies and the dropped third in
    one response, kept lines that are all near-empty): then decision A's continuation rules apply."""
    dropped = run.__dict__.get("ending_repeats_now", 0)
    if not dropped or call_interrupted(raw, failure):
        return False
    ending = run.ending_source
    kept = (any(line.get("development_id") == ending for line in candidate.get("lines", []))
            and deps.dialogue_has_semantic_content(candidate))
    if not kept and run.source_characters.get(ending, 0) <= 0:
        return False
    run.ending_settled_by_repeat = {"call": run.__dict__.get("calls", 0), "dropped": dropped}
    return True


def settled_by_repeat_now(run: Any) -> bool:
    """Whether this call finished the ending under owner decision B (settle_by_repeat)."""
    settled = run.__dict__.get("ending_settled_by_repeat")
    return bool(settled) and settled["call"] == run.__dict__.get("calls", 0)


def repetition_dominated(discarded: int, kept: int) -> bool:
    """More of the response was dropped as repeats (or a filler loop) than was kept."""
    return discarded > kept


def reopened_by_repetition(completed: set[str], new: dict[str, int], requested: dict[str, int],
                           dominated: bool) -> set[str]:
    """Reported-complete scenes whose kept new characters are under half their request in a repeat-dominated call."""
    if not dominated:
        return set()
    return {source for source in completed if new.get(source, 0) * 2 < int(requested.get(source, 0) or 0)}


def inferred_completion(sources: list[str], completed: set[str], *, ending: str, written_sources: set[str],
                        written: dict[str, int], shares: dict[str, int], reopened: set[str]) -> dict[str, str]:
    """Scenes the call leaves open that count as finished: `moved_on` when the response went on to a later scene of
    the same call (the protocol only starts the next scene after closing this one), `share_written` when the scene
    already holds its planned share. Never the ending, a scene without lines, or a reopened one."""
    result: dict[str, str] = {}
    for index, source in enumerate(sources):
        if source in completed or source in reopened or source == ending or not written.get(source):
            continue
        if any(later in written_sources for later in sources[index + 1:]):
            result[source] = "moved_on"
        elif written[source] >= int(shares.get(source, 0) or 0) > 0:
            result[source] = "share_written"
    return result
