"""The dialogue run's diagnostics file, forward-pipeline.json (docs/notes/ai-draft-pipeline.md, diagnostic records)."""
from __future__ import annotations

import json
from typing import Any

from server.registry import deps


def write_forward_pipeline(run: Any) -> None:
    """Write DraftDialogueRun's counters, decisions and per-call evidence; diagnostics only, never read back."""
    deps.write_draft_debug_response(run.debug_directory / "forward-pipeline.json", json.dumps({
        "target": run.target, "targetMinutes": run.request.target_minutes,
        "plannedDialogueCalls": run.call_limit, "stopReason": run.stop_reason,
        "initialDialogueCalls": run.__dict__.get("initial_call_limit", run.call_limit),
        "plannedPrimaryCalls": run.primary_limit, "plannedReserveCalls": run.reserve_limit,
        "usedPrimaryCalls": run.used_primary, "usedReserveCalls": run.used_reserve,
        "plannedContext": run.capability.get("jobContext", run.capability.get("effectiveContext")),
        "plannedDevelopments": len(run.planned_targets), "completedSources": run.completed,
        "pendingSources": run.pending, "partialContinuationUsed": run.partial_continuation,
        "developmentAttempts": run.attempt_counts,
        "finalizedIncomplete": sorted(run.finalized_incomplete),
        "inferredComplete": run.inferred_complete, "repetitionReopened": sorted(run.reopened),
        "authorEndingText": (run.plan.get("_author_ending") or {}).get("text", ""),
        # Diagnostics only: history cuts of a small context, context-sized calls, calls sent with the copy notice.
        "historyTrims": run.capability.get("historyTrims", 0), "cappedCalls": run.capped_calls,
        "copyContinuations": run.copy_continuations, "pieceRefunds": run.__dict__.get("piece_refunds", {}),
        "endingCopyRefunds": run.ending_copy_refunds, "endingFresh": run.__dict__.get("ending_fresh", {}),
        "endingRepeatDrops": run.__dict__.get("ending_repeat_drops", []),
        "endingSettledByRepeat": run.__dict__.get("ending_settled_by_repeat"),
        "acceptedDialogue": [line for item in run.drafted for line in item["dialogue"].get("lines", [])],
        "calls": run.evidence,
    }, ensure_ascii=False, indent=2))
