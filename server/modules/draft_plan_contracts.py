from __future__ import annotations

from server.app_deps import Any, parse_plan_protocol
from server.registry import deps
from server.modules.partial_json import extract_partial_records, scan_json_object
from copy import deepcopy
from server.modules.llm_contracts import relaxed_transport_options, strict_object
from server.modules.draft_scene_weight import WEIGHT_VALUES, scene_weight
from server.plan_protocol_variants import PLAN_LINE_TEMPLATE, PLAN_LINE_TEMPLATE_WEIGHTED


def _fallback_partial_plan_records(content):
    root = scan_json_object(content)
    rows = []
    fields = root.fields()
    title = fields.get("title") or fields.get("script_title")
    story = fields.get("story_bible") or fields.get("story")
    if title and title.closed and isinstance(title.value, str):
        rows.append({"kind": "title", "text": title.value})
    if story and story.closed and isinstance(story.value, str):
        rows.append({"kind": "story", "text": story.value})
    ending = fields.get("ending")
    for item in ending.items if ending and ending.kind == "array" else []:
        if item.closed and isinstance(item.value, str):
            rows.append({"kind": "ending", "text": item.value})
    chapters = fields.get("chapters")
    if chapters and chapters.kind == "array":
        aliases = {
            "chapter_index": "index",
            "chapter_title": "title",
            "purpose": "objective",
            "developments": "beats",
            "start_state": "opening",
            "end_state": "closing",
            "continuity_requirements": "continuity",
            "novelty_requirement": "novelty",
        }
        for item in chapters.items:
            if item.kind != "object":
                continue
            chapter = item.materialize()
            row = {"kind": "chapter"}
            for source, target in aliases.items():
                if source in chapter:
                    row[target] = chapter[source]
            for key in (
                "index",
                "title",
                "objective",
                "beats",
                "continuity",
                "opening",
                "closing",
                "novelty",
                "scenes",
            ):
                if key in chapter:
                    row[key] = chapter[key]
            has_content = any(
                row.get(key)
                for key in (
                    "title",
                    "objective",
                    "beats",
                    "continuity",
                    "opening",
                    "closing",
                    "novelty",
                    "scenes",
                )
            )
            if isinstance(row.get("index"), int) and has_content:
                rows.append(row)
    rows.extend(_ordered_cast_rows(fields))
    partial = not root.closed or not chapters or not chapters.closed
    return rows, partial


def _ordered_cast_rows(fields):
    """The cast introductions of the ordered plan object (after the chapters): each closed alias and text on its own."""
    cast = fields.get("cast") or fields.get("casts")
    rows = []
    for item in cast.items if cast and cast.kind == "array" else []:
        row = item.materialize() if item.kind == "object" else {}
        if isinstance(row.get("alias"), str) and isinstance(row.get("text"), str):
            rows.append({"kind": "cast", "alias": row["alias"], "role": row.get("role"), "text": row["text"]})
    return rows


def _partial_plan_records(content):
    rows, partial = extract_partial_records(content)
    if not rows:
        rows, partial = _fallback_partial_plan_records(content)
    for row in rows:
        scenes = row.get("scenes")
        if isinstance(scenes, list):
            row["scenes"] = [{key: deps.strip_draft_emojis(value) for key, value in scene.items() if key in {"purpose", "start", "end", "weight"} and isinstance(value, str)} for scene in scenes if isinstance(scene, dict) and isinstance(scene.get("purpose"), str)]
            row["scenes"] = [scene for scene in row["scenes"] if scene.get("purpose", "").strip()]
        for key in ("beats", "continuity"):
            if isinstance(row.get(key), list):
                row[key] = [deps.strip_draft_emojis(value) for value in row[key] if isinstance(value, str)]
    return rows, partial


def _legacy_plan_records(content: str, cast_names: dict[str, str] | None = None) -> list[dict[str, Any]]:
    plan = parse_plan_protocol(content)
    records: list[dict[str, Any]] = []
    if plan.get("title"):
        records.append({"kind": "title", "text": plan["title"]})
    if plan.get("story_bible"):
        records.append({"kind": "story", "text": plan["story_bible"]})
    records.extend({"kind": "ending", "text": quote} for quote in plan.get("ending_quotes", []))
    for alias, value in plan.get("cast_contexts", {}).items():
        role = value.get("role")
        # "A: ことは：紹介" names the cast where the template has the role; a name is not a role.
        if role and role == (cast_names or {}).get(alias):
            role = ""
        records.append({"kind": "cast", "alias": alias, "role": role, "text": value.get("description")})
    for index, chapter in enumerate(plan.get("chapters", []), 1):
        records.append(
            {
                "kind": "chapter",
                "index": index,
                "title": chapter.get("title"),
                "objective": chapter.get("objective"),
                "beats": chapter.get("beats", []),
                "continuity": chapter.get("continuity_requirements", []),
                "opening": chapter.get("opening_state"),
                "closing": chapter.get("closing_state"),
                "novelty": chapter.get("novelty_requirement"),
                "scenes": [{key: deps.strip_draft_emojis(text) for key, text in scene.items()}
                           for scene in chapter.get("scenes", [])] or None,
            }
        )
    return records


def ordered_plan_schema(cast_aliases: set[str], scene: dict[str, Any], *, strict: bool = False) -> dict[str, Any]:
    """Ollama's (and the built-in runtime's) plan format: one object whose keys a decoder must write in this order.

    A record array accepts its records in any order and may close after any of them; gemma4 12b ended the array after
    the cast introductions (or the title) in 6 of 10 recorded plans, leaving no chapter. Here the short title, story
    and ending quotes come first, then every chapter with its scenes, and the long cast introductions last, so a cut
    or early end loses the introductions (which have a profile-based fallback) instead of the structure. A chapter
    needs its objective and scenes before the optional states; optional fields stay optional because a constrained
    model pads with whitespace when it has nothing to write.

    `strict` is the built-in runtime's variant (an OpenAI-compatible strict schema): every key required, and no
    `minItems`, which the record array it replaces never sent (whether its decoders accept it is unverified).
    """
    text = {"type": "string"}
    alias = {"type": "string", "enum": sorted(cast_aliases)} if cast_aliases else text
    at_least_one = {} if strict else {"minItems": 1}
    chapter = strict_object({
        "index": {"type": "integer"}, "title": text, "objective": text,
        "scenes": {"type": "array", "items": scene, **at_least_one},
        "opening": text, "closing": text, "novelty": text,
    }, None if strict else ["index", "title", "objective", "scenes"])
    return strict_object({
        "title": text, "story": text, "ending": {"type": "array", "items": text},
        "chapters": {"type": "array", "items": chapter, **at_least_one},
        "cast": {"type": "array", "items": strict_object({"alias": alias, "role": text, "text": text})},
    })


def draft_plan_contract(cast_aliases: set[str], *, tags: bool = False, cast_names: dict[str, str] | None = None,
                        ordered_strict: bool = False):
    """ordered_strict: a tags job on the built-in runtime gets the ordered plan object in its strict form instead of
    the record array (its records ended after the title and casts in 3 of 4 recorded plans, ai_job_2aca2b8c9db1)."""
    def nullable(kind: str) -> dict[str, list[str]]:
        return {"type": [kind, "null"]}

    scene = strict_object({
        "purpose": {"type": "string"},
        "start": {"type": "string"},
        "end": {"type": "string"},
        # Tags jobs only: the last key, so a cut loses just the weight (docs/notes/ai-draft-pipeline.md).
        **({"weight": {"type": "string", "enum": list(WEIGHT_VALUES)}} if tags else {}),
    })
    properties = {
        "kind": {"type": "string", "enum": ["title", "story", "cast", "chapter", "ending"]},
        "index": nullable("integer"),
        "alias": {"type": ["string", "null"], "enum": [*sorted(cast_aliases), None]},
        "title": nullable("string"),
        "text": nullable("string"),
        "role": nullable("string"),
        "objective": nullable("string"),
        "beats": {"type": ["array", "null"], "items": {"type": "string"}},
        "continuity": {"type": ["array", "null"], "items": {"type": "string"}},
        "opening": nullable("string"),
        "closing": nullable("string"),
        "novelty": nullable("string"),
        "scenes": {"type": ["array", "null"], "items": scene},
    }
    schema = strict_object(properties)
    variants = []
    for kind, fields in {
        "title": ["text"],
        "story": ["text"],
        "ending": ["text"],
        "cast": ["alias", "role", "text"],
        "chapter": ["index", "title", "objective", "scenes", "opening", "closing", "novelty"],
    }.items():
        selected = {"kind": {"type": "string", "enum": [kind]}, **{key: deepcopy(properties[key]) for key in fields}}
        variants.append(strict_object(selected))

    def wrapped(items: list[dict[str, Any]]) -> dict[str, Any]:
        return strict_object({"records": {"type": "array", "items": {"anyOf": items}}})

    response_schema = wrapped(variants)
    tags_only: dict[str, Any] = {}
    if tags:  # tags jobs only (v4.1 payloads stay byte-identical)
        # Strict structured outputs keep the record array with every key required; Ollama's native format gets the
        # ordered plan object (docs/notes/ai-draft-pipeline.md).
        tags_only = relaxed_transport_options(
            ordered_plan_schema(cast_aliases, scene, strict=True) if ordered_strict else response_schema)
        response_schema = ordered_plan_schema(cast_aliases, scene)
    # Receive old nullable records and individually usable partial scenes too.
    schema["properties"]["scenes"]["items"] = {**scene, "required": ["purpose"]}
    return deps.LlmRecordContract(
        "draft-planning",
        2,
        schema,
        "kind",
        frozenset({"title", "story", "cast", "chapter", "ending"}),
        legacy_suffix=PLAN_LINE_TEMPLATE_WEIGHTED if tags else PLAN_LINE_TEMPLATE,
        legacy_parser=lambda content: _legacy_plan_records(content, cast_names),
        merge_by_owner=False,
        response_schema_override=response_schema,
        record_extractor=_partial_plan_records,
        # Read by no later call of the job (the dialogue calls send another schema), so no Anthropic cache write
        # (decisions/Provider prompt caching for official LLM endpoints.md).
        prompt_cache=False,
        **tags_only,
    )


def plan_from_records(records: tuple[dict[str, Any], ...]) -> dict[str, Any]:
    plan: dict[str, Any] = {"title": "", "story_bible": "", "cast_contexts": {}, "chapters": []}
    indexed: list[tuple[int, dict[str, Any]]] = []
    for record in records:
        kind = record.get("kind")
        if kind == "ending" and isinstance(record.get("text"), str):
            plan.setdefault("ending_quotes", []).append(record["text"])
        if kind == "title" and not plan["title"] and record.get("text"):
            plan["title"] = record["text"]
        if kind == "story" and record.get("text"):
            plan["story_bible"] = " ".join(filter(None, [plan["story_bible"], record["text"]]))
        if kind == "cast" and record.get("alias") and record.get("text"):
            plan["cast_contexts"].setdefault(
                record["alias"],
                {
                    "role": record.get("role") or "登場人物",
                    "description": record["text"],
                },
            )
        # Some constrained local models collapse several requested records into
        # one object and leave ``kind`` set to the first record.  An integer
        # index plus chapter-only content makes ownership unambiguous, so retain
        # those useful sibling fields instead of rejecting the whole outline.
        has_chapter_content = any(
            record.get(field)
            for field in (
                "objective",
                "beats",
                "continuity",
                "opening",
                "closing",
                "novelty",
                "scenes",
            )
        )
        if isinstance(record.get("index"), int) and (kind == "chapter" or has_chapter_content):
            chapter = _plan_chapter(record)
            previous = next((item for index, item in reversed(indexed) if index == record["index"]), None)
            if previous is not None and _continues_chapter(previous, record):
                for key, value in chapter.items():
                    previous[key] = previous[key] or value
            else:
                indexed.append((record["index"], chapter))
    plan["chapters"] = [chapter for _, chapter in sorted(indexed, key=lambda item: item[0])]
    return plan


def _plan_chapter(record: dict[str, Any]) -> dict[str, Any]:
    scenes, seen = [], []
    for scene in record.get("scenes") if isinstance(record.get("scenes"), list) else []:
        identity = [str(scene.get(key, "")).strip() for key in ("purpose", "start", "end")] if isinstance(
            scene, dict) else [""]
        # A scene written again (a sampling loop), or cut while repeating one, adds nothing: it counts once.
        repeated = any(all(not part or part == other for part, other in zip(identity, earlier)) for earlier in seen)
        if identity[0] and not repeated:
            seen.append(identity)
            scenes.append(scene)
    semantic_beats = [f"開始状態: {scene.get('start', '')} / 目的: {scene.get('purpose', '')} / 終了状態: {scene.get('end', '')}"
                      for scene in scenes]
    # A scene without a readable weight is normal; the beats taken from `beats` have none.
    weights = [scene_weight(scene.get("weight")) for scene in scenes] if semantic_beats else []
    return {
        "title": record.get("title") or "",
        "objective": record.get("objective") or "",
        "beats": semantic_beats or record.get("beats") or [],
        "semantic_scenes": scenes,
        "beat_weights": weights,
        "continuity_requirements": record.get("continuity") or [],
        "opening_state": record.get("opening") or "",
        "closing_state": record.get("closing") or "",
        "novelty_requirement": record.get("novelty") or "",
    }


def _continues_chapter(previous: dict[str, Any], record: dict[str, Any]) -> bool:
    """A record with the same chapter index that only adds the scenes the first one left out, and no objective of its
    own, is the rest of that chapter (gemma4 12b writes a chapter's fields, then its scenes, as two records); any
    other repeated index stays a separate chapter as before."""
    return not previous["beats"] and not record.get("objective") and bool(record.get("scenes") or record.get("beats"))


deps.register(__name__, ["draft_plan_contract", "plan_from_records"])
