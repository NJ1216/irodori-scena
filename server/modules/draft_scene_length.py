"""Tell an Ollama model in one sentence how many lines each scene of a dialogue call takes and where it ends.

The numbers of `current_request` alone were not followed: asked for 80 characters in 2 lines, gemma4:26b-mlx wrote
134-211 characters in 6-10 lines, hit the output limit and left no room for the scenes after it. The same model wrote
exactly the lines a sentence asked for (docs/notes/inference-findings.md, "AI draft scene length on Ollama").
"""
from __future__ import annotations

from typing import Any

from server.modules.draft_call_fit import dialogue_request_targets

# Characters of one line the model writes before the draft has enough lines of its own to measure (24-28 observed; the
# prompt's 45 asked for too few lines, and the model then ignored the count).
FIRST_LINE_CHARACTERS = 26
MEASURED_LINES = 8  # accepted lines from which their own average counts
LINE_CHARACTERS_RANGE = (18, 45)
MINIMUM_SCENE_LINES = 2


def uses_scene_length_rule(request: Any) -> bool:
    """Measured on Ollama tags jobs only; every other route keeps its request unchanged."""
    return request.provider == "ollama" and getattr(request, "expression_control", "emoji") == "tags"


def expected_line_characters(lines: list[dict[str, Any]]) -> float:
    if len(lines) < MEASURED_LINES:
        return FIRST_LINE_CHARACTERS
    average = sum(len(str(line.get("text", ""))) for line in lines) / len(lines)
    return min(max(average, LINE_CHARACTERS_RANGE[0]), LINE_CHARACTERS_RANGE[1])


def add_scene_length_rule(user: dict[str, Any], accepted_lines: list[dict[str, Any]]) -> None:
    """Replace the recommended line counts of the fitted request by ones from the real line length, and state them."""
    targets = dialogue_request_targets(user)
    characters = expected_line_characters(accepted_lines)
    shares = targets["source_target_characters"]
    counts = {source: max(MINIMUM_SCENE_LINES, round(share / characters)) for source, share in shares.items()}
    begun = {str(line.get("development_id", "")) for line in accepted_lines}
    targets["source_recommended_line_count"] = counts
    targets["recommended_new_line_count"] = sum(counts.values())
    targets["scene_length_rule"] = "".join(
        f"{source}は{'続きを' if source in begun else ''}{count}行、合計約{shares[source]}文字で書く。"
        for source, count in counts.items()
    ) + "この行数の中で各場面を終了状態まで進め、場面の最後の行で終了状態を成立させてcompleteをtrueにする。行数を超えて続けない。"
