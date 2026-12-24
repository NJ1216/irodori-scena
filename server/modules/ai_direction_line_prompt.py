"""The AI-direction prompt of local LLMs (SCENA's built-in LLM and Ollama) on a tags model: one text row per line, no JSON.

A local model kept ending the JSON records array after the first line, or wrote whitespace instead of a value, and it
misplaced most positioned tags (`gentle@line_end`, `soft@語句@line_end`). Here the whole-line delivery is its own field
without a position, the app places it, and `tags` carries only what changes inside the line. The rows are read by
`ai_direction_rows`. Measurements: docs/notes/inference-findings.md, "AI direction row format on local LLMs".
"""
from __future__ import annotations

from typing import Any

from server.modules.expression_vocabulary import PALETTE_TAGS, SCOPE_LABELS
from server.modules.llm_expression_prompts import SCOPE_USAGE, palette_hints, tag_hints, tag_pace_rules
from server.modules.v5_pace import rate_band_prompt

_SAMPLES = (
    {"base": "worried", "rate": "1.00", "gap": "0.8", "direction": "相手の顔をのぞき込むように、声を落として"},
    {"base": "delighted", "rate": "1.00", "gap": "0.4", "direction": "ほっとして、思わず声が弾む"},
)

_PROVIDERS = frozenset({"scena-local", "ollama"})


def uses_line_protocol(request: Any) -> bool:
    """The author's AI direction (not the AI draft's own performance pass) on a local LLM with a tags model."""
    return (
        getattr(request, "provider", "") in _PROVIDERS
        and getattr(request, "expression_control", "emoji") == "tags"
        and bool(getattr(request, "requires_job_tag_item", False))
    )


def _tag_rules(kinds: frozenset[str]) -> str:
    rules = []
    if "expression" in kinds:
        rules += [
            "baseは行全体の話し方。次の候補から、その行の気持ちに一番近いものを1つ選び、英語の部分だけを書く。"
            f"二つの気持ちが重なる行だけカンマで2つ書く。位置や@は書かない。候補: {palette_hints('delivery')}。",
            "baseは台詞の内容と前後の流れを読んで行ごとに選び直す。話し手の気持ちが動いた行では、前の行と違う話し方にする。"
            "calmは、本当に淡々と落ち着いて話す行だけに使い、迷ったときの代わりにしない。",
        ]
    rules.append(
        "tagsは、行の途中で起きる変化や音だけに使う。`タグ@語句`を`;`で区切り、語句はその行の本文から一字一句そのまま写す。"
        "@は1つの記録に1回だけ書く。行全体の話し方はtagsに書かない。途中の変化がない行ではtagsの項目ごと省く。"
    )
    if "expression" in kinds:
        rules.append("途中で話し方が変わる行は、変わり始める語句に話し方のタグを付ける（例: `surprised@えっ`）。")
    if "sound" in kinds:
        rules.append(
            "音のタグは、本文またはト書きに根拠があるときだけ、音が入る直後の語句に付ける。"
            f"台詞を言い終えた後の音だけは語句の代わりにline_endと書く。候補: {palette_hints('sound')}。"
        )
    if "scope" in kinds:
        rules.append(
            "一部の語句だけ声の出し方を変えるときは`<名前>@語句`と書く。行全体は囲まない。"
            f"候補: {tag_hints(list(SCOPE_LABELS), SCOPE_LABELS)}。{SCOPE_USAGE}"
        )
    return "【タグの選び方】\n" + "\n".join(f"{number}. {rule}" for number, rule in enumerate(rules, 1)) + "\n"


def _tag_sample(kinds: frozenset[str]) -> str:
    if "scope" in kinds:
        return "<emphasis>@本当に"
    if "expression" in kinds:
        return "surprised@本当に"
    return f"{next(tag for tag, kind in PALETTE_TAGS.items() if kind == 'sound')}@line_end"


def _row_format(request: Any, kinds: frozenset[str]) -> str:
    offered = {"base": "expression" in kinds, "rate": request.speech_rate, "gap": request.gap_seconds,
               "tags": bool(kinds), "direction": request.stage_direction}
    fields = [key for key, enabled in offered.items() if enabled]
    required = [key for key in fields if key != "tags"]
    samples = [
        "|".join([f"L{number}", *(f"{key}={sample[key]}" for key in fields if key in sample)])
        for number, sample in enumerate((_SAMPLES[0], {**_SAMPLES[1], "tags": _tag_sample(kinds)}), 1)
    ]
    return (
        "【出力形式】\n依頼された行ごとに、入力順で1行ずつ、全部の行を返す。1行の形は "
        f"L番号|{'|'.join(f'{key}=値' for key in fields)} 。"
        + (f"{'・'.join(required)}はどの行にも必ず書く。" if required else "")
        + "台詞本文、説明、見出しは書かない。"
        + ("directionはタグ・台詞・括弧を含まない、簡潔で自然な日本語にする。" if request.stage_direction else "")
        + "\n書き方の例（値は例なので写さない）:\n" + "\n".join(samples) + "\n"
        + ("表情タグ=禁止の行ではbaseと話し方のタグを、音タグ=禁止・範囲タグ=禁止の行ではその種類のタグを書かない。\n" if kinds else "")
    )


def _request_settings(request: Any, rows: list[dict[str, Any]]) -> str:
    settings = (
        "既存の設定は今回の演出で置き換えてよい。" if request.overwrite_existing else
        "既存の話速・間隔・ト書き・baseがある行では、その項目だけを省く。ある種類のタグが既にある行には、その種類のタグを提案しない。"
    )
    if request.speech_rate:
        settings += (f"rateは{request.speech_rate_min:.2f}〜{request.speech_rate_max:.2f}。"
                     + rate_band_prompt(request.speech_rate_min, request.speech_rate_max))
    if request.gap_seconds:
        settings += (f"gapは台詞の後の間の秒数で{request.gap_min:.2f}〜{request.gap_max:.2f}。"
                     "会話の受け答えは短く、余韻や場面の切れ目は長くする。")
    return settings + f"対象は{rows[0]['alias']}から{rows[-1]['alias']}までの{len(rows)}行。"


def line_protocol_prompt(request: Any, rows: list[dict[str, Any]], kinds: frozenset[str]) -> tuple[str, str]:
    """(the system text after the shared role, the request settings) for the kinds the job uses."""
    system = tag_pace_rules() + (_tag_rules(kinds) if kinds else "") + _row_format(request, kinds)
    return system, _request_settings(request, rows)
