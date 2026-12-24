from __future__ import annotations

from typing import Any

from server.modules.ai_direction_line_prompt import line_protocol_prompt, uses_line_protocol
from server.modules.llm_expression_prompts import tag_direction_protocol, tag_pace_rules, tag_performance_rulebook
from server.modules.tag_kinds import GROUP_LABELS
from server.modules.v5_pace import rate_band_prompt
from server.registry import deps


_TAG_ROW_KEYS = {"expression": "tag_allowed", "sound": "sound_allowed", "scope": "scope_allowed"}
PIPE_RECORD_RULE = "依頼された行ごとに、入力順で `L番号|項目名=値|...` の記録をちょうど1つ返す。"
_JSON_RECORDS = "{\"records\": [...]} という1つのJSONオブジェクトを返し、依頼された行ごとに入力順でオブジェクトをちょうど1つ入れる。"
_NEVER_PIPE = ("`TAG@TARGET` の記録は\"tags\"項目に入れ（tags以外の項目にタグは入れない）、"
               "値の中に L番号|項目名=値 形式の記録を書かない。")
# Optional fields (Ollama's native format) versus every field present (strict structured outputs): the text matches the schema sent.
def _json_record_rule(strict: bool) -> str:
    return (_JSON_RECORDS + "各オブジェクトは\"line\"（L番号）と"
            + ("次に挙げる全項目を持ち、提案のない項目はプレースホルダーを書かずnullにする。"
               if strict else
               "次に挙げる任意の文字列項目だけを持ち、提案のない項目はプレースホルダーを書かず省略する。")
            + _NEVER_PIPE)


JSON_RECORD_RULE = _json_record_rule(False)
JSON_STRICT_RECORD_RULE = _json_record_rule(True)
_DIRECTOR_ROLE = (
    "あなたは日本語ボイスドラマの演出担当です。依頼された行の演出だけを行い、台詞本文の書き換え、翻訳、引用、続きの執筆はしない。"
    "各キャストのプロフィール、一人称・二人称、呼び方、関係性、確立した話し方を守る。説明やMarkdownは返さない。\n"
)
_TAG_ITEM_LABELS = {"expression": "表情タグの挿入・基本の話し方", "sound": "音タグの挿入", "scope": "範囲タグの挿入"}


def _row(prefix: str, item: dict[str, Any]) -> str:
    fields = [prefix, item["alias"], item["name"], item["text"]]
    if "emoji_allowed" in item:
        fields.append(f"表情EMOJI={'許可' if item['emoji_allowed'] else '禁止'}")
    for key, label in (("tag_allowed", "表情タグ"), ("sound_allowed", "音タグ"), ("scope_allowed", "範囲タグ")):
        if key in item:
            fields.append(f"{label}={'許可' if item[key] else '禁止'}")
    for label, key in (("既存話速", "rate"), ("既存間隔", "gap"), ("既存ト書き", "stage")):
        if item[key] not in (None, "", "未設定"):
            fields.append(f"{label}={item[key]}")
    if isinstance(item.get("baseDelivery"), list) and item["baseDelivery"]:
        fields.append(f"既存base={', '.join(map(str, item['baseDelivery']))}")
    return "|".join(str(value) for value in fields)


def build_direction_prompt(
    request: Any,
    rows: list[dict[str, Any]],
    before: list[dict[str, Any]],
    after: list[dict[str, Any]],
    cast_context: list[dict[str, Any]] | None = None,
    *,
    benchmark_prompt_order: str = "cache-first",
    tag_kinds: frozenset[str] | None = None,
) -> tuple[str, dict[str, Any]]:
    """`tag_kinds` is the job-wide set of tag kinds (tags model only); without it the kinds of `rows` are used."""
    if getattr(request, "expression_control", "emoji") == "tags":
        return _build_tag_direction_prompt(request, rows, before, after, cast_context, benchmark_prompt_order, tag_kinds)
    enabled = [
        label
        for flag, label in (
            (request.emoji_expressions, "表情EMOJIの挿入"),
            (request.speech_rate, "話速"),
            (request.gap_seconds, "発話後の間"),
            (request.stage_direction, "ト書き"),
        )
        if flag
    ]
    emoji = "、".join(sorted(deps.ai_allowed_emojis(request, request.allowed_emojis))) or "なし"
    overwrite_rule = (
        "既存の話速・発話間隔・ト書き・表情EMOJIは今回の演出で置き換えてよい。"
        if request.overwrite_existing
        else "既存の話速・発話間隔・ト書きは変更せず、未設定の項目だけを提案する。既存の表情EMOJIがある行には表情EMOJIを提案しない。"
    )
    emoji_rules = deps.EMOJI_PERFORMANCE_RULEBOOK if request.emoji_expressions and emoji != "なし" else ""
    fixed_system = (
        _DIRECTOR_ROLE
        + emoji_rules
        + "\n【出力形式】\n"
        + PIPE_RECORD_RULE
        + "使う項目はemoji, rate, gap, directionだけで、台詞本文を項目として出力しない。"
        "directionはEMOJI・台詞・括弧・メタ情報を含まない、簡潔で自然な日本語にする。"
    ) + deps.emoji_direction_protocol()
    request_settings = (
        (
            "既存のIrodori-TTS表情EMOJIを置き換え、許可済み表情EMOJIだけを設定する。"
            if request.overwrite_existing
            else "既存のIrodori-TTS表情EMOJIを消さず、許可済み表情EMOJIだけを追加する。"
        )
        + f"今回返す項目は{'・'.join(enabled)}だけ。許可EMOJI: {emoji}。"
        + overwrite_rule
        + f"rateは{request.speech_rate_min:.2f}〜{request.speech_rate_max:.2f}、"
        f"gapは{request.gap_min:.2f}〜{request.gap_max:.2f}。rateとgapは省略可、directionは非空でEMOJIなし。"
    )
    if getattr(request, "allow_negative_gap", False):
        request_settings += _negative_gap_rule()
    return _assemble_prompt(fixed_system, request_settings, rows, before, after, cast_context, benchmark_prompt_order)


def _negative_gap_rule() -> str:
    return (
        " gapは現在行の発話終了から次の発話単位の開始までの符号付き秒数である。"
        "負値は、次の台詞を現在行が終わる前に明示的に開始させる被せ・割り込みが演出上必要な場合だけ使う。"
        "単なる素早い応答、自然な会話継続、間を詰めるだけの場面には負値を使わず0以上にする。"
        "割り込む後発行自身ではなく、その直前の先行行のgapへ負値を設定する。"
        "cueは複数行の全文を同時開始する指定であり、被せ・割り込みの代用にしない。"
        "cue候補内では最後のメンバーのgapだけを同時発話群の後の間として判断し、それ以外のメンバーへ負値を付けない。"
    )


def _assemble_prompt(
    fixed_system: str, request_settings: str, rows: list[dict[str, Any]], before: list[dict[str, Any]],
    after: list[dict[str, Any]], cast_context: list[dict[str, Any]] | None, benchmark_prompt_order: str,
) -> tuple[str, dict[str, Any]]:
    if benchmark_prompt_order not in {"production", "cache-first"}:
        raise ValueError(f"unknown benchmark prompt order: {benchmark_prompt_order}")
    system = fixed_system + (
        "【今回の設定】\n" + request_settings if benchmark_prompt_order == "production" else ""
    )
    context = [
        *(_row("変更不可の直前文脈", item) for item in before),
        *(_row("変更対象", item) for item in rows),
        *(_row("変更不可の直後文脈", item) for item in after),
    ]
    if benchmark_prompt_order == "cache-first":
        user = {"sections": [
            {"request_settings": request_settings}, {"participating_casts": cast_context or []},
            {"lines": "\n".join(context)},
        ]}
    else:
        user = {"participating_casts": cast_context or [], "lines": "\n".join(context)}
    return system, user


def active_tag_kinds(rows: list[dict[str, Any]]) -> frozenset[str]:
    """The tag kinds at least one requested row may use."""
    return frozenset(group for group, key in _TAG_ROW_KEYS.items() if any(item.get(key) for item in rows))


def _shown(item: dict[str, Any], active: frozenset[str]) -> dict[str, Any]:
    """The row without the markers of the kinds this prompt does not use (nothing is hidden when no kind is in use)."""
    if not active:
        return item
    return {key: value for key, value in item.items() if key not in _TAG_ROW_KEYS.values() or key in {_TAG_ROW_KEYS[g] for g in active}}


def _build_tag_direction_prompt(
    request: Any, rows: list[dict[str, Any]], before: list[dict[str, Any]], after: list[dict[str, Any]],
    cast_context: list[dict[str, Any]] | None, benchmark_prompt_order: str, tag_kinds: frozenset[str] | None = None,
) -> tuple[str, dict[str, Any]]:
    """The tags-model prompt; it names no generation, carries no emoji vocabulary and only the rules of the kinds in use.

    The kinds are the job's, not the chunk's, so every chunk of a job sends the same system (provider prompt caching);
    each row's own markers and the per-record kind filter still keep a disallowed kind out.
    """
    kinds = active_tag_kinds(rows) if tag_kinds is None else tag_kinds
    shown = [[_shown(item, kinds) for item in group] for group in (rows, before, after)]
    if uses_line_protocol(request):
        rules, settings = line_protocol_prompt(request, rows, kinds)
        return _assemble_prompt(_DIRECTOR_ROLE + rules, settings, *shown, cast_context, benchmark_prompt_order)
    active = bool(kinds)
    enabled = [
        label
        for flag, label in (
            *((group in kinds, _TAG_ITEM_LABELS[group]) for group in _TAG_ROW_KEYS),
            (request.speech_rate, "話速"), (request.gap_seconds, "発話後の間"), (request.stage_direction, "ト書き"),
        )
        if flag
    ]
    kind_names = "・".join(f"{GROUP_LABELS[group]}タグ" for group in _TAG_ROW_KEYS if group in kinds) or "表情タグ"
    overwrite_rule = (
        f"既存の話速・発話間隔・ト書き・{kind_names}は今回の演出で置き換えてよい。"
        if request.overwrite_existing
        else "既存の話速・発話間隔・ト書きは変更せず、未設定の項目だけを提案する。ある種類のタグが既にある行には、その種類のタグを提案しない（他の種類は提案できる）。"
    )
    # No base field (2026-12-11): the whole-line delivery is a line-start tag that the app lifts into the base.
    fields = "tags, rate, gap, direction" if active else "rate, gap, direction"
    fixed_system = (
        _DIRECTOR_ROLE
        + tag_pace_rules()
        + (tag_performance_rulebook(kinds) if active else "")
        + "\n【出力形式】\n"
        + PIPE_RECORD_RULE
        + f"使う項目は{fields}だけで、台詞本文を項目として出力しない。"
        "directionはタグ・台詞・括弧・メタ情報を含まない、簡潔で自然な日本語にする。"
    ) + tag_direction_protocol(active, kinds)
    request_settings = (
        f"今回返す項目は{'・'.join(enabled)}だけ。" + overwrite_rule
        + f"rateは{request.speech_rate_min:.2f}〜{request.speech_rate_max:.2f}、"
        f"gapは{request.gap_min:.2f}〜{request.gap_max:.2f}。rateとgapは省略可、directionは非空でタグなし。"
        + (rate_band_prompt(request.speech_rate_min, request.speech_rate_max) if request.speech_rate else "")
    )
    if getattr(request, "allow_negative_gap", False):
        request_settings += _negative_gap_rule()
    return _assemble_prompt(fixed_system, request_settings, *shown, cast_context, benchmark_prompt_order)


def json_protocol_system(system: str, strict: bool = False) -> str:
    """The tags system prompt for a call that is constrained to the JSON schema (the pipe rule is for the legacy fallback)."""
    return system.replace(PIPE_RECORD_RULE, JSON_STRICT_RECORD_RULE if strict else JSON_RECORD_RULE, 1)


deps.register(__name__, ["build_direction_prompt"])
