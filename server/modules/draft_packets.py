from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from server.registry import deps
from server.modules.llm_contracts import strict_object
from server.modules.partial_json import extract_source_lines
from server.modules import draft_schedule
from server.modules.draft_scene_weight import WEIGHT_RATIOS, scene_weight, weighted_allocation


@dataclass(frozen=True)
class DraftBeat:
    source: str
    chapter_index: int
    text: str
    target_characters: int


def _allocated(total: int, count: int) -> list[int]:
    if count <= 0:
        return []
    return [total // count + (1 if index < total % count else 0) for index in range(count)]


def planned_draft_beats(
    chapters: list[dict[str, Any]], target: int, *, source_capacity: int | None = None, short_framing: bool = False,
    call_capacity: int | None = None,
) -> list[DraftBeat]:
    """Assign stable ownership IDs without splitting a story beat by length.

    Capacity is a packet-packing concern. If a beat is too large, planning must
    produce additional semantic beats with their own state transition. `source_capacity` (the learned accepted
    size) sizes how many developments there are; `call_capacity` (one dialogue call's capacity, 400-900) bounds one
    weighted scene. The two differ on purpose: sizing the count and capping a scene with the same value makes every
    scene's share equal to the cap, and a climax could never get more than a normal scene (ai_job_902a6e7c4086).
    """
    capacity = draft_schedule.development_capacity(source_capacity or 600)
    scene_capacity = draft_schedule.development_capacity(call_capacity) if call_capacity else capacity
    desired = draft_schedule.required_developments(target, capacity=capacity)
    existing = sum(max(1, len([item for item in chapter.get("beats", []) if str(item).strip()]))
                   for chapter in chapters)
    extras = max(0, desired - existing)
    phases = ("開始状態を具体化する", "関係と状況を深化させる", "新しい事実で転換する", "選択を確定する")
    expanded: list[list[str]] = []
    weights: list[str] = []
    for chapter_index, chapter in enumerate(chapters):
        beat_weights = chapter.get("beat_weights") if isinstance(chapter.get("beat_weights"), list) else []
        texts, chapter_weights = [], []
        for index, item in enumerate(chapter.get("beats", [])):
            if str(item).strip():
                texts.append(str(item).strip())
                chapter_weights.append(scene_weight(beat_weights[index] if index < len(beat_weights) else None))
        if not texts:
            texts = [str(chapter.get("objective", "章の目的")).strip() or "章の目的を会話で進める。"]
            chapter_weights = ["normal"]
        share = extras // len(chapters) + int(chapter_index < extras % len(chapters))
        slots = [f"技術スロット{offset + 1}: {phases[offset % len(phases)]}。"
                 f"開始: 直前の終了状態 / 進展: {chapter.get('objective', '')} / 終了: 次の状態へ移る"
                 for offset in range(share)]
        # The last chapter's slots come before its last planned scene, so the script ends on the planned closing
        # scene, not on a slot written after the story closed (ai_job_3b8b35164bb1, docs/notes/ai-draft-pipeline.md).
        at = len(texts) - 1 if chapter_index == len(chapters) - 1 and slots else len(texts)
        texts[at:at] = slots
        chapter_weights[at:at] = ["normal"] * share
        expanded.append(texts)
        weights.extend(chapter_weights)
    sources: list[tuple[int, str, str]] = []
    for chapter_index, chapter in enumerate(chapters):
        texts = expanded[chapter_index]
        sources.extend((chapter_index, f"D{chapter_index + 1}.{beat_index + 1}", text)
                       for beat_index, text in enumerate(texts))
        ending = chapter.get("author_ending")
        if isinstance(ending, dict) and str(ending.get("text", "")).strip():
            prompt = (f"{str(ending['text']).strip()} "
                      "この状態を実際に成立させて場面を閉じる。予告や言及だけで完了扱いにしない。")
            owner_index, owner, final_beat = sources[-1]
            sources[-1] = (owner_index, owner, f"{final_beat} / 必須終了条件: {prompt}")
            ending["id"] = owner
    # The opening keeps its fixed share; the other scenes follow their weights (all normal: the even split).
    allocations = weighted_allocation(target, ["normal", *weights[1:]], max(1, target))
    if short_framing and len(sources) >= 3 and target >= 960:
        intro = min(320, max(160, target // 12))
        ending = min(600, max(400, target // 12))
        ratio = WEIGHT_RATIOS[weights[-1]]
        ending = round(ending * ratio) if ratio <= 1 else min(round(ending * ratio), max(ending, scene_capacity))
        allocations = [intro, *weighted_allocation(target - intro - ending, weights[1:-1], scene_capacity), ending]
    if len(sources) > 1 and target >= 320:
        allocations[0] = max(160, allocations[0])
        allocations[-1] = max(160, allocations[-1])
        excess = sum(allocations) - target
        for index in range(len(allocations) - 2, 0, -1):
            reduction = min(excess, allocations[index])
            allocations[index] -= reduction
            excess -= reduction
            if not excess:
                break
    result: list[DraftBeat] = []
    for (chapter_index, source, text), beat_target in zip(sources, allocations):
        if source == "AUTHOR_ENDING":
            result.append(DraftBeat(source, chapter_index, text, beat_target))
            continue
        else:
            result.append(DraftBeat(source, chapter_index, text, beat_target))
    return result


def allocate_source_targets(source_ids: list[str], total: int,
                            planned_targets: dict[str, int]) -> dict[str, int]:
    """Allocate the exact call target using the plan's source proportions."""
    weights = [max(0, int(planned_targets.get(source, 0))) for source in source_ids]
    if not source_ids:
        return {}
    if not sum(weights):
        weights = [1] * len(source_ids)
    raw = [max(0, total) * weight / sum(weights) for weight in weights]
    allocated = [int(value) for value in raw]
    remainder = max(0, total) - sum(allocated)
    order = sorted(range(len(source_ids)), key=lambda index: (raw[index] - allocated[index], -index), reverse=True)
    for index in order[:remainder]:
        allocated[index] += 1
    return dict(zip(source_ids, allocated))


def dialogue_developments_schema(line_schema: dict[str, Any]) -> dict[str, Any]:
    """The dialogue response schema, identical for every packet of a job: a provider's prompt cache (Anthropic's
    output_config.format, OpenAI's schema prefix) is lost when it changes, so the packet's development IDs are not
    schema keys or an enum. extract_required_sources and the contract's owner aliases enforce them per record."""
    development = strict_object({"id": {"type": "string"}, "lines": {"type": "array", "items": line_schema},
                                 "complete": {"type": "boolean"}})
    return strict_object({"developments": {"type": "array", "items": development}})


def extract_required_sources(content: str, source_ids: list[str]) -> tuple[list[dict[str, Any]], bool]:
    return extract_source_lines(content, source_ids)


deps.register(__name__, ["DraftBeat", "allocate_source_targets", "dialogue_developments_schema", "extract_required_sources", "planned_draft_beats"])
