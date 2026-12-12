from __future__ import annotations

from server.app_deps import difflib, math, re, unicodedata, Any
from server.registry import deps


def normalize_line_speech_rate(value: Any, default: float) -> float:
    try:
        rate = float(value)
    except (TypeError, ValueError):
        rate = default
    return round(max(deps.LINE_SPEECH_RATE_MIN, min(deps.LINE_SPEECH_RATE_MAX, rate)), 2)


def has_excessive_draft_repetition(scenes: list[dict[str, Any]]) -> bool:
    """Reject one long filler loop without penalising ordinary dramatic pauses.

    Punctuation remains valid Irodori-TTS input and is never removed from an
    accepted line.  It is ignored *only* for this quality gate so a model
    cannot satisfy a length target by repeating the same short phrase behind
    different comma or ellipsis spacing.
    """
    for scene in scenes:
        for line in scene.get("lines", []):
            normalized = re.sub(
                "[^\\wぁ-んァ-ヶ一-龠々ー]", "", unicodedata.normalize("NFKC", str(line.get("text", "")))
            )
            if len(normalized) < 120:
                continue
            maximum_unit = min(24, len(normalized) // 5)
            for unit_length in range(4, maximum_unit + 1):
                repeated = re.search(f"(.{{{unit_length}}})\\1{{4,}}", normalized)
                if repeated and len(repeated.group(0)) >= max(80, len(normalized) * 0.35):
                    return True
    return False


def safe_draft_chapter_characters(token_budget: int) -> int:
    """Maximum spoken-text target representable by the available output tokens."""
    return max(
        deps.MIN_DRAFT_CHUNK_CHARACTERS,
        min(
            deps.MAX_DRAFT_CHUNK_CHARACTERS,
            math.floor((token_budget - deps.DRAFT_DIALOGUE_TOKEN_OVERHEAD) / 2.2),
        ),
    )


def draft_dialogue_signature(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", str(text)).casefold()
    return re.sub("[^\\wぁ-んァ-ヶ一-龠々ー]", "", normalized)


def is_repeated_draft_dialogue(signature: str, prior_signatures: list[str]) -> bool:
    if len(signature) < 12:
        return False
    for prior in prior_signatures:
        if signature == prior:
            return True
        if len(prior) < 12 or abs(len(signature) - len(prior)) > max(len(signature), len(prior)) * 0.35:
            continue
        if difflib.SequenceMatcher(a=signature, b=prior, autojunk=False).ratio() >= 0.9:
            return True
    return False


def remove_repeated_draft_dialogue(dialogue: dict[str, Any], prior_texts: list[str]) -> tuple[dict[str, Any], int]:
    signatures = [draft_dialogue_signature(text) for text in prior_texts]
    lines: list[dict[str, Any]] = []
    discarded = 0
    for line in dialogue.get("lines", []):
        text = str(line.get("text", ""))
        signature = draft_dialogue_signature(text)
        values = line.get("integrated_direction")
        prior_line = lines[-1] if lines else None
        prior_values = prior_line.get("integrated_direction") if isinstance(prior_line, dict) else None
        marker = str(values.get("cue", "")).strip() if isinstance(values, dict) else ""
        prior_marker = str(prior_values.get("cue", "")).strip() if isinstance(prior_values, dict) else ""
        intentional_cue_repeat = bool(
            prior_line
            and marker == prior_marker
            and re.fullmatch(r"SIM:[A-Za-z0-9_-]{1,32}", marker)
            and str(line.get("character_id", "")) != str(prior_line.get("character_id", ""))
            and signature == draft_dialogue_signature(str(prior_line.get("text", "")))
        )
        if is_repeated_draft_dialogue(signature, signatures) and not intentional_cue_repeat:
            discarded += 1
            continue
        lines.append(line)
        if signature:
            signatures.append(signature)
    return ({**dialogue, "lines": lines}, discarded)


def _draft_block_signature(line: dict[str, Any]) -> str:
    return f"{str(line.get('character_id', ''))}\x1f{draft_dialogue_signature(str(line.get('text', '')))}"


def _largest_repeated_draft_block(lines: list[dict[str, Any]], candidate_start: int) -> tuple[int, int] | None:
    """Find the later side of one substantial, non-overlapping repeated block."""
    signatures = [_draft_block_signature(line) for line in lines]
    best: tuple[int, int] | None = None
    for earlier in range(len(lines)):
        for later in range(max(candidate_start, earlier + 3), len(lines)):
            if signatures[earlier] != signatures[later]:
                continue
            length = 0
            while (
                earlier + length < later
                and later + length < len(lines)
                and signatures[earlier + length] == signatures[later + length]
            ):
                length += 1
            if length < 3:
                continue
            characters = sum((len(draft_dialogue_signature(str(line.get("text", "")))) for line in lines[later : later + length]))
            if characters < 30:
                continue
            if best is None or length > best[1]:
                best = (later, length)
    return best


def remove_repeated_draft_blocks(
    dialogue: dict[str, Any], prior_lines: list[dict[str, Any]]
) -> tuple[dict[str, Any], int]:
    """Drop only later copies of substantial dialogue blocks.

    Single short acknowledgements remain untouched.  Earlier accepted dialogue
    is read-only; when a new response repeats its tail, only the new copy is
    removed.
    """
    candidate_lines = list(dialogue.get("lines", []))
    discarded = 0
    while True:
        combined = [*prior_lines, *candidate_lines]
        repeated = _largest_repeated_draft_block(combined, len(prior_lines))
        if repeated is None:
            break
        start, length = repeated
        candidate_offset = start - len(prior_lines)
        del candidate_lines[candidate_offset : candidate_offset + length]
        discarded += length
    return ({**dialogue, "lines": candidate_lines}, discarded)


def resequence_draft_dialogue(dialogue: dict[str, Any], chapter_index: int) -> None:
    """Assign contiguous IDs after all acceptance filters have run."""
    for number, line in enumerate(dialogue.get("lines", []), start=1):
        line["line_id"] = f"C{chapter_index + 1:03d}L{number:03d}"


def spoken_dialogue_count(dialogue: dict[str, Any]) -> int:
    return sum((len(str(line.get("text", ""))) for line in dialogue.get("lines", [])))


def dialogue_has_semantic_content(dialogue: dict[str, Any]) -> bool:
    return any((len(draft_dialogue_signature(str(line.get("text", "")))) >= 2 for line in dialogue.get("lines", [])))


def compact_performance_state(scenes: list[dict[str, Any]], character_names: dict[str, str]) -> str:
    records: list[str] = []
    for scene in scenes:
        for line in scene.get("lines", []):
            records.append(
                f"{character_names.get(str(line.get('characterId', '')), 'キャスト')}: {str(line.get('text', ''))[:80]} / {str(line.get('stageDirection', ''))[:80]} / rate={line.get('speechRate')} / gap={line.get('gapSeconds')}"
            )
    return "\n".join(records[-3:])[:600]


deps.register(
    __name__,
    [
        "compact_performance_state",
        "dialogue_has_semantic_content",
        "draft_dialogue_signature",
        "has_excessive_draft_repetition",
        "is_repeated_draft_dialogue",
        "normalize_line_speech_rate",
        "remove_repeated_draft_dialogue",
        "remove_repeated_draft_blocks",
        "resequence_draft_dialogue",
        "safe_draft_chapter_characters",
        "spoken_dialogue_count",
    ],
)
