from __future__ import annotations

import re
from typing import Any, Iterable

from server.app_deps import HTTPException
from server.modules.annotation_filter import FREE_TAG_MARKUP, SCOPE_MARKUP
from server.modules.llm_tag_policy import llm_prose
from server.modules.script_assistant_placeholders import (
    HELD as _HELD, LOOSE, collides, hold_placeholders, normal as _normal, reserved_words,
)
from server.registry import deps



def _emoji_runs(value: str) -> list[tuple[int, str]]:
    runs: list[tuple[int, str]] = []
    plain_index = 0
    index = 0
    while index < len(value):
        if not deps.is_emoji_component(value[index]):
            plain_index += 1
            index += 1
            continue
        end = index + 1
        while end < len(value) and deps.is_emoji_component(value[end]):
            end += 1
        runs.append((plain_index, value[index:end]))
        index = end
    return runs


def _mark_runs(value: str) -> list[tuple[int, str]]:
    """Tags jobs: every emoji run and every tag or scope marker, in text order, with its plain-text position."""
    spans = [(match.start(), match.end()) for match in (*FREE_TAG_MARKUP.finditer(value), *SCOPE_MARKUP.finditer(value))]
    index = 0
    while index < len(value):
        if deps.is_emoji_component(value[index]):
            end = index + 1
            while end < len(value) and deps.is_emoji_component(value[end]):
                end += 1
            spans.append((index, end))
            index = end
        else:
            index += 1
    runs: list[tuple[int, str]] = []
    plain_index = cursor = 0
    for begin, finish in sorted(spans):
        if begin < cursor:
            continue
        plain_index += begin - cursor
        runs.append((plain_index, value[begin:finish]))
        cursor = finish
    return runs


def _plain_text(value: str, *, tags: bool) -> str:
    """The text without the runs that cast composition masks."""
    return llm_prose(value, "tags") if tags else deps.strip_draft_emojis(value)


def mask_cast_composition_rows(
    rows: list[dict[str, Any]], *, start_index: int = 1, tags: bool = False,
) -> list[dict[str, Any]]:
    masked: list[dict[str, Any]] = []
    name = "MARK" if tags else "EMOJI"
    for row_index, row in enumerate(rows, start_index):
        text = str(row.get("text", ""))
        offset = 0
        parts: list[str] = []
        for run_index, (_position, run) in enumerate((_mark_runs if tags else _emoji_runs)(text), 1):
            found = text.find(run, offset)
            parts.extend((text[offset:found], f"[{name}_{run_index}]"))
            offset = found + len(run)
        parts.append(text[offset:])
        masked.append({**row, "rewrite_id": f"R{row_index}", "text": "".join(parts)})
    return masked


_STRICT_MARK = re.compile(r"\[MARK_(\d+)\]")
_SCOPE_TOKEN = re.compile(r"<(/?)([a-z]+)>")


def _scope_pairs(runs: list[tuple[int, str]], live: list[int] | None = None) -> list[tuple[int, int]]:
    """Index pairs (open, close) of the scope markers among the (live) runs, matched by name."""
    open_runs: dict[str, list[int]] = {}
    pairs: list[tuple[int, int]] = []
    for index in range(len(runs)) if live is None else live:
        token = _SCOPE_TOKEN.fullmatch(runs[index][1])
        if token is None:
            continue
        if token.group(1):
            if open_runs.get(token.group(2)):
                pairs.append((open_runs[token.group(2)].pop(), index))
        else:
            open_runs.setdefault(token.group(2), []).append(index)
    return pairs


def _live(runs: list[tuple[int, str]], skip: set[int]) -> list[int]:
    return [index for index in range(len(runs)) if index not in skip]


def _place_runs(runs: list[tuple[int, str]], targets: list[int], length: int, skip: set[int]) -> list[int]:
    """Move insert positions (run order kept) until every sound scope pair encloses a spoken character."""
    pairs = _scope_pairs(runs, _live(runs, skip))
    for _ in range(2 * len(runs) + 2 if length else 0):
        for index in range(1, len(targets)):
            targets[index] = max(targets[index], targets[index - 1])
        for opening, closing in pairs:
            targets[closing] = max(targets[closing], targets[opening] + 1)
        targets = [min(target, length) for target in targets]
        for opening, closing in pairs:
            if targets[closing] <= targets[opening]:
                targets[opening] = max(0, targets[closing] - 1)
        for index in range(len(targets) - 2, -1, -1):
            targets[index] = min(targets[index], targets[index + 1])
        if all(targets[closing] > targets[opening] for opening, closing in pairs):
            break
    return targets


def _first_bad_pair(order: list[int], runs: list[tuple[int, str]], targets: list[int]) -> int | None:
    """The run index of a scope marker whose pair is empty, crossing or nested in a same-name scope, or None."""
    stack: list[tuple[str, int]] = []
    for index in order:
        token = _SCOPE_TOKEN.fullmatch(runs[index][1])
        if token is None:
            continue
        name = token.group(2)
        if not token.group(1):
            if any(open_name == name for open_name, _ in stack):
                return index
            stack.append((name, index))
        elif not stack or stack[-1][0] != name or targets[stack[-1][1]] == targets[index]:
            return index
        else:
            stack.pop()
    return stack[-1][1] if stack else None


def _structure_ok(runs: list[tuple[int, str]], targets: list[int], skip: set[int]) -> bool:
    order = [index for index in sorted(_live(runs, skip), key=lambda item: (targets[item], item))]
    return _first_bad_pair(order, runs, targets) is None


def _broken_markers(runs: list[tuple[int, str]]) -> set[int]:
    """Scope markers already broken in the author's own text (unclosed, stray, crossing, nested in the same name, empty)."""
    partner = {index: other for pair in _scope_pairs(runs) for index, other in (pair, pair[::-1])}
    positions = [position for position, _run in runs]
    broken: set[int] = set()
    while True:
        order = sorted(_live(runs, broken), key=lambda item: (positions[item], item))
        bad = _first_bad_pair(order, runs, positions)
        if bad is None:
            return broken
        broken.update({bad, partner.get(bad, bad)})


def _adjacent_junction(runs: list[tuple[int, str]], skip: set[int]) -> tuple[int, int] | None:
    """A close marker directly followed (in the author's text) by the open marker of the same scope name."""
    live = [index for index in _live(runs, skip) if _SCOPE_TOKEN.fullmatch(runs[index][1])]
    for first, second in zip(live, live[1:]):
        one, two = _SCOPE_TOKEN.fullmatch(runs[first][1]), _SCOPE_TOKEN.fullmatch(runs[second][1])
        if one and two and one.group(1) and not two.group(1) and one.group(2) == two.group(2) and runs[first][0] == runs[second][0]:
            return first, second
    return None


def _place_markup(runs: list[tuple[int, str]], source_length: int, length: int) -> tuple[list[int], set[int]] | None:
    """Positions for the runs in a text of `length` characters, plus markers merged away; None when a sound scope cannot be kept.

    Markers broken in the author's text are placed proportionally as they were. Two adjacent same-name scopes may become one.
    """
    base = [round(position / source_length * length) for position, _run in runs]
    broken = _broken_markers(runs)
    merged: set[int] = set()
    while True:
        skip = broken | merged
        targets = _place_runs(runs, list(base), length, skip)
        if _structure_ok(runs, targets, skip):
            return targets, merged
        junction = _adjacent_junction(runs, skip)
        if junction is None:
            return None
        merged.update(junction)


def _held_positions(clean: str, count: int) -> list[int]:
    """Plain-text position of each held placeholder, in placeholder order."""
    positions = [0] * count
    plain = cursor = 0
    for match in _HELD.finditer(clean):
        plain += match.start() - cursor
        positions[int(match.group(1)) - 1] = plain
        cursor = match.end()
    return positions


def _restore_marks(candidate: str, source: str) -> str | None:
    """The model's text with the author's markup back, or None when it cannot be kept (the line then stays as it is)."""
    runs = _mark_runs(source)
    source_text = _plain_text(source, tags=True)
    spellings = {match.group(0) for match in LOOSE["mark"].finditer(source_text)}
    if any(spelling in candidate for spelling in spellings if (found := _STRICT_MARK.fullmatch(spelling)) and int(found.group(1)) <= len(runs)):
        return None  # the author's own "[MARK_n]" cannot be told from a placeholder
    candidate = hold_placeholders(candidate, len(runs), {_normal(spelling) for spelling in spellings}, "mark")
    clean = _plain_text(candidate, tags=True).strip()
    plain_candidate = _HELD.sub("", clean)
    if not runs:
        return plain_candidate
    if [int(match.group(1)) for match in _HELD.finditer(clean)] == list(range(1, len(runs) + 1)):
        if _structure_ok(runs, _held_positions(clean, len(runs)), _broken_markers(runs)):
            return _HELD.sub(lambda match: runs[int(match.group(1)) - 1][1], clean)
    placed = _place_markup(runs, max(1, len(source_text)), len(plain_candidate))
    if placed is None:
        return None
    targets, merged = placed
    insertions: dict[int, list[str]] = {}
    for index, ((_position, run), target) in enumerate(zip(runs, targets)):
        if index not in merged:
            insertions.setdefault(target, []).append(run)
    result = plain_candidate
    for position in sorted(insertions, reverse=True):
        result = result[:position] + "".join(insertions[position]) + result[position:]
    return result


def _hold_emoji_placeholders(candidate: str, count: int, source: str) -> str:
    """Mark the job's emoji placeholders (1..count); every other placeholder of either kind goes."""
    plain_source = deps.strip_draft_emojis(source)
    held = hold_placeholders(candidate, count, reserved_words("emoji", plain_source), "emoji")
    return hold_placeholders(held, 0, reserved_words("mark", plain_source), "mark")


def restore_cast_composition_emojis(candidate: str, source: str, *, tags: bool = False) -> str | None:
    """Put the masked runs of the source back into the model's text (placeholders, else proportional positions).

    None when the author's markup cannot be kept (tags scopes, or an own placeholder-like literal): the line stays as written."""
    if tags:
        return _restore_marks(candidate, source)
    runs = _emoji_runs(source)
    if collides("emoji", len(runs), deps.strip_draft_emojis(source)):
        return None  # the author's own "[EMOJI_n]" cannot be told from a placeholder: the line stays as it is
    held = _hold_emoji_placeholders(deps.strip_draft_emojis(candidate), len(runs), source)
    plain_candidate = _HELD.sub("", held).strip()
    if not runs:
        return plain_candidate
    if [int(match.group(1)) for match in _HELD.finditer(held)] == list(range(1, len(runs) + 1)):
        return _HELD.sub(lambda match: runs[int(match.group(1)) - 1][1], held.strip())
    source_plain_length = max(1, len(deps.strip_draft_emojis(source)))
    insertions: dict[int, list[str]] = {}
    for position, emoji in runs:
        target = round(position / source_plain_length * len(plain_candidate))
        insertions.setdefault(target, []).append(emoji)
    result = plain_candidate
    for position in sorted(insertions, reverse=True):
        result = result[:position] + "".join(insertions[position]) + result[position:]
    return result


def restore_paraphrase_emojis(candidate: str, source: str) -> str | None:
    """A paraphrase is a new performance: an emoji of the source returns only where its placeholder survived, once.

    A dropped placeholder drops its emoji; a repeated one restores the first; an unknown or foreign one is removed.
    """
    runs = _emoji_runs(source)
    if collides("emoji", len(runs), deps.strip_draft_emojis(source)):
        return None  # the author's own "[EMOJI_n]" cannot be told from a placeholder: the line stays as it is
    held = _hold_emoji_placeholders(candidate, len(runs), source)
    restored: set[int] = set()

    def put(match: re.Match[str]) -> str:
        number = int(match.group(1))
        if number in restored:
            return ""
        restored.add(number)
        return runs[number - 1][1]

    return _HELD.sub(put, held).strip()


def cast_composition_original(
    raw: dict[str, Any], index: int, parsed_count: int, originals: list[dict[str, Any]],
) -> dict[str, Any] | None:
    rewrite_id = str(raw.get("development_id", ""))
    if match := re.fullmatch(r"R(\d+)", rewrite_id):
        position = int(match.group(1)) - 1
        return originals[position] if 0 <= position < len(originals) else None
    if parsed_count == len(originals) and index < len(originals):
        return originals[index]
    return None


def rewrite_original(
    raw: dict[str, Any], originals: list[dict[str, Any]], *,
    index: int = 0, parsed: list[dict[str, Any]] | None = None, requested: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """The source row a paraphrase record replaces: the row its rewrite id names, else the row at its position.

    Without rewrite ids, the records of one call own the rows that call asked for (`requested`) in order, but only
    when no record has an id, their count equals the requested count and every record's speaker is its row's
    speaker; otherwise the position would be a guess and such a record stays unowned (owner decision 2026-12-11).
    """
    rewrite_id = str(raw.get("development_id", ""))
    if match := re.fullmatch(r"R(\d+)", rewrite_id):
        position = int(match.group(1)) - 1
        return originals[position] if 0 <= position < len(originals) else None
    rows, targets = parsed or [raw], requested if requested is not None else originals
    if rewrite_id or len(rows) != len(targets) or not 0 <= index < len(targets):
        return None
    if any(str(row.get("development_id", "")) for row in rows):
        return None
    speakers_match = all(
        str(row.get("character_id", "")) == str(target.get("characterId", "")) for row, target in zip(rows, targets)
    )
    return targets[index] if speakers_match else None


_REWRITE_HEAD = re.compile(r"^(\s*R(\d+)\s*\|)(.*)$")
_FIELDS_START = re.compile(r"\|(?=\|)|\|\s*[A-Za-z_]+\s*=")


def with_rewrite_speakers(
    raw: str, originals: list[dict[str, Any]], alias_to_id: dict[str, str], cast_names: Iterable[str],
) -> str:
    """Rewrite records that left out their speaker get the speaker of the row their rewrite id names.

    "R1|本文||tags=..." (no speaker field) or "R1|蓮|本文" (any cast's alias, id or name) still has one clear owner:
    original row R1, whose speaker a paraphrase keeps anyway, so the speaker field is replaced by that row's alias.
    A body that would still hold a "|" is not clear text: such a record is dropped, never stored with the separator.
    """
    id_to_alias = {character_id: alias for alias, character_id in alias_to_id.items()}
    speakers = {*alias_to_id, *alias_to_id.values(), *(name for name in cast_names if name)}

    def fill(line: str) -> str:
        match = _REWRITE_HEAD.match(line)
        position = int(match.group(2)) - 1 if match else -1
        if match is None or not 0 <= position < len(originals):
            return line
        alias = id_to_alias.get(str(originals[position].get("characterId", "")))
        if alias is None:
            return line
        head, rest = match.group(1), match.group(3)
        second, _, after = rest.partition("|")
        payload = after if second.strip() in speakers else rest
        if "|" in _FIELDS_START.split(payload, maxsplit=1)[0]:
            return ""
        return f"{head}{alias}|{payload}"

    return "\n".join(fill(line) for line in raw.split("\n"))


def validate_cast_composition_target(groups: list[dict[str, Any]], request: Any) -> None:
    if request.operation != "cast-compose":
        return
    selected_speakers = {
        str(line.get("characterId", "")) for group in groups for line in group["originalLines"]
    }
    if not selected_speakers.issubset(set(request.character_ids)):
        raise HTTPException(status_code=422, detail="キャスト構成の対象行と対象キャストが一致しません。")


def cast_composition_changes(
    operation: str, accepted: list[dict[str, Any]], originals: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    if operation != "cast-compose":
        return accepted, 0
    by_id = {str(item.get("id", "")): item for item in originals}
    order = {str(item.get("id", "")): index for index, item in enumerate(originals)}
    unique: dict[str, dict[str, Any]] = {}
    for row in accepted:
        original_id = str(row.get("originalLineId", ""))
        if original_id in by_id and original_id not in unique:
            unique[original_id] = row
    reviewed = sorted(unique.values(), key=lambda row: order[str(row["originalLineId"])])
    changed = [
        row for row in reviewed
        if row["text"] != str(by_id.get(str(row.get("originalLineId", "")), {}).get("text", ""))
    ]
    return changed, len(reviewed)


def cast_composition_warnings(operation: str, reviewed: int, target: int, has_rows: bool) -> list[str]:
    if operation != "cast-compose":
        return []
    warnings = [] if has_rows else ["キャスト設定から逸脱している提案対象はありませんでした。"]
    if reviewed < target:
        warnings.append(f"対象{target}行のうち{reviewed}行を確認できました。")
    return warnings
