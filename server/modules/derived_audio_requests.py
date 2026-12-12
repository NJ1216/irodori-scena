from __future__ import annotations

import time
from typing import Any

from server.modules import derived_audio_preparation as _p
from server.registry import deps

# Request-facing operations. All shared state and the helpers tests patch stay
# in derived_audio_preparation; they are looked up there at call time.


def refresh_overlap_preparation(project: dict[str, Any]) -> dict[str, Any]:
    """Replace the active plan while retaining work whose signature is unchanged."""
    from server.modules.timeline_queue import QUEUE
    from server.modules.timeline import project_timeline
    if QUEUE.background_plan_id is not None:
        QUEUE.background_plan(project_timeline(project))
    with _p._CONDITION:
        project_key = _p._CURRENT_PROJECT_KEY
        previous = _p._PLANS.get(project_key or "")
    if project_key is None or previous is None:
        return {"updated": False, "changedBoundaryIds": []}
    boundaries = deps.prepare_overlap_boundaries(project)
    old_signatures = {line_id: str(value["signature"]) for line_id, value in previous.boundaries.items()}
    new_signatures = {line_id: str(value["signature"]) for line_id, value in boundaries.items()}
    changed = {
        line_id
        for line_id in old_signatures.keys() | new_signatures.keys()
        if old_signatures.get(line_id) != new_signatures.get(line_id)
    }
    with _p._CONDITION:
        if _p._CURRENT_PROJECT_KEY != project_key or _p._PLANS.get(project_key) is not previous:
            return {"updated": False, "changedBoundaryIds": []}
        retained_signatures = set(new_signatures.values())
        _p._invalidate_work(project_key, set(old_signatures.values()) - retained_signatures)
        _p._PLANS[project_key] = _p._Plan(project_key, boundaries)
        previous_state = {line_id: value for (key, line_id), value in _p._STATE.items() if key == project_key}
        for key in [key for key in _p._STATE if key[0] == project_key]:
            _p._STATE.pop(key, None)
        by_signature: dict[str, set[str]] = {}
        for line_id, signature in new_signatures.items():
            by_signature.setdefault(signature, set()).add(line_id)
            work = _p._WORK.get((project_key, signature))
            state = previous_state.get(line_id, {}) if old_signatures.get(line_id) == signature else {}
            if work and work.complete.is_set() and work.result is not None and work.error is None:
                state = {**state, "status": "ready", "signature": signature, "audioUrl": work.result["audioUrl"]}
            _p._STATE[(project_key, line_id)] = {"leadingLineId": line_id, "status": "idle", **state}
        for signature, line_ids in by_signature.items():
            work = _p._WORK.get((project_key, signature))
            if work:
                work.line_ids = line_ids
                work.leading_line_id = next(iter(line_ids))
                work.boundary = boundaries[work.leading_line_id]
        for playback in _p._PLAYBACKS.values():
            if playback.project_key == project_key:
                playback.line_ids = [line_id for line_id in playback.line_ids if line_id in boundaries]
                playback.deadlines = {
                    line_id: value for line_id, value in playback.deadlines.items() if line_id in boundaries
                }
        active_id = _p._ACTIVE_PLAYBACKS.get(project_key)
        active_playback = _p._PLAYBACKS.get(active_id or "")
        urgent = list(active_playback.line_ids) if active_playback else []
        if any(not _p._line_ready(project_key, line_id) for line_id in urgent):
            _p._interrupt_background(project_key, set(urgent))
        for rank, line_id in enumerate(urgent[:2]):
            _p._enqueue(project_key, line_id, rank)
        scheduled = _p._schedule_background(project_key)
        _p._CONDITION.notify_all()
    if scheduled or urgent:
        _p._ensure_worker()
    return {"updated": True, "changedBoundaryIds": sorted(changed)}


def update_playback(
    playback_id: str,
    line_ids: list[str],
    deadlines_in_ms: dict[str, float] | None = None,
    *,
    start: bool = False,
) -> dict[str, Any]:
    plan = _p._current_plan()
    project_key = plan.project_key
    requested = list(dict.fromkeys(line_ids))[:2]
    valid = set(plan.boundaries)
    requested = [line_id for line_id in requested if line_id in valid]
    deadlines_in_ms = deadlines_in_ms or {}
    with _p._CONDITION:
        active_id = _p._ACTIVE_PLAYBACKS.get(project_key)
        if not start and active_id is not None and active_id != playback_id:
            return {
                "projectKey": project_key,
                "playbackId": playback_id,
                "leadingLineIds": [],
                "stale": True,
            }
        if start:
            for old_id, playback in list(_p._PLAYBACKS.items()):
                if playback.project_key == project_key and old_id != playback_id:
                    _p._PLAYBACKS.pop(old_id, None)
        _p._ACTIVE_PLAYBACKS[project_key] = playback_id
        received_at = time.time()
        deadlines = {
            line_id: received_at + max(0.0, float(deadlines_in_ms.get(line_id, 0))) / 1000 for line_id in requested
        }
        _p._PLAYBACKS[playback_id] = _p._Playback(project_key, requested, deadlines, not start)
        if start or any(not _p._line_ready(project_key, line_id) for line_id in requested):
            _p._interrupt_background(project_key, set(requested))
        for rank, line_id in enumerate(requested):
            previous = _p._STATE.get((project_key, line_id), {})
            _p._STATE[(project_key, line_id)] = {
                **previous,
                "deadlineAt": deadlines[line_id],
                "deadlineInMs": max(0.0, float(deadlines_in_ms.get(line_id, 0))),
            }
            _p._enqueue(project_key, line_id, rank)
        _p._schedule_background(project_key)
        _p._CONDITION.notify_all()
    _p._ensure_worker()
    return {
        "projectKey": project_key,
        "playbackId": playback_id,
        "leadingLineIds": requested,
    }


def prioritize_overlap_preparation(line_ids: list[str]) -> dict[str, Any]:
    plan = _p._current_plan()
    project_key = plan.project_key
    valid = set(plan.boundaries)
    with _p._CONDITION:
        requested = [line_id for line_id in list(dict.fromkeys(line_ids))[:2] if line_id in valid]
        if any(not _p._line_ready(project_key, line_id) for line_id in requested):
            _p._interrupt_background(project_key, set(requested))
        for rank, line_id in enumerate(requested):
            _p._enqueue(project_key, line_id, rank)
        _p._CONDITION.notify_all()
    _p._ensure_worker()
    return overlap_preparation_status()


def stop_playback(playback_id: str) -> dict[str, bool]:
    with _p._CONDITION:
        playback = _p._PLAYBACKS.pop(playback_id, None)
        if playback and _p._ACTIVE_PLAYBACKS.get(playback.project_key) == playback_id:
            _p._ACTIVE_PLAYBACKS.pop(playback.project_key, None)
            _p._schedule_background(playback.project_key)
        _p._CONDITION.notify_all()
    _p._ensure_worker()
    return {"stopped": True}


def request_overlap(leading_line_id: str) -> dict[str, Any]:
    plan = _p._current_plan()
    if leading_line_id not in plan.boundaries:
        from fastapi import HTTPException
        raise HTTPException(422, "指定された境界は隣接2行mixでは処理できません。")
    project_key = plan.project_key
    with _p._CONDITION:
        if not _p._line_ready(project_key, leading_line_id):
            _p._interrupt_background(project_key, {leading_line_id})
        work = _p._enqueue(project_key, leading_line_id, 0)
        _p._CONDITION.notify_all()
    _p._ensure_worker()
    work.complete.wait()
    if work.error:
        raise work.error
    if work.result is None:
        raise RuntimeError("Overlap preparation ended without a result.")
    result = dict(work.result)
    diagnostics = dict(result.get("diagnostics", {}))
    state = _p._STATE.get((project_key, leading_line_id), {})
    diagnostics["queueWaitMs"] = round(float(state.get("queueWaitMs", 0.0)), 3)
    result["diagnostics"] = diagnostics
    return result


def overlap_preparation_status() -> dict[str, Any]:
    project_key = _p._current_plan().project_key
    with _p._CONDITION:
        boundaries = [dict(value) for (key, _line_id), value in _p._STATE.items() if key == project_key]
    return {"projectKey": project_key, "boundaries": boundaries}


deps.register(
    __name__,
    [
        "overlap_preparation_status",
        "prioritize_overlap_preparation",
        "refresh_overlap_preparation",
        "request_overlap",
        "stop_playback",
        "update_playback",
    ],
)
