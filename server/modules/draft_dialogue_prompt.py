"""Prompt text for the forward dialogue call: the system prompt of both transports and the user sections."""
from __future__ import annotations

import math
from dataclasses import dataclass

from server.app_deps import json, Any
from server.registry import deps
from server.modules.draft_single_stage import (
    SINGLE_STAGE_LEGACY_HEAD, SINGLE_STAGE_RULES, SINGLE_STAGE_SCHEMA_LEAD, single_stage_example,
)
from server.modules.draft_tag_lines import expression_enabled_by_alias
from server.modules.llm_completion_service import optional_fields_transport, strict_transport
from server.modules.llm_expression_mode import splits_tag_kinds, tag_kinds_in_play

# previous_chapter_state once the chapter has accepted lines: they are the history's last lines, so they are not sent
# again here (docs/notes/ai-draft-pipeline.md, copies late in a long job).
CHAPTER_LATEST_POINTER = (
    "この章の確定済みの最新発話は accepted_dialogue_so_far の末尾にある。文脈としてだけ読み、書き写さず、その後から続ける。")
LATER_CHAPTER_START = "（この章の最初の場面。前章までの確定内容は accepted_dialogue_so_far と completion_ledger にある）"
# current_request after a response that was mostly copies of accepted lines.
COPY_NOTICE = (
    "直前の応答は確定済みの台詞の書き写しが大半だったため受理されなかった。accepted_dialogue_so_far は文脈としてだけ読み、"
    "一行も書き写さない。最後の確定発話の後に続く、まだ書かれていない新しいやり取りだけを書く。")


def _recent_dialogue_context(
    lines: list[dict[str, Any]], cast_alias_by_id: dict[str, str], *, lines_first: bool = False, start: int = 0,
) -> dict[str, Any]:
    """Keep accepted facts visible. Only a context too small for the next piece leaves out the oldest lines before
    `start` (draft_history_fit); the count of all accepted characters stays. With `lines_first` (v5) the lines,
    which only grow, come before the counts, which change on every call."""
    counts = {"accepted_spoken_characters": deps.spoken_dialogue_count({"lines": lines})}
    records = {"recent_complete_lines": deps.draft_dialogue_prompt_records(lines[start:], cast_alias_by_id)}
    total = {"resent_recent_line_count": len(lines) - start, **({"omitted_earlier_line_count": start} if start else {})}
    return {**records, **counts, **total} if lines_first else {**counts, **records, **total}


_CUE_JSON_RULE = (
    "\n同時発話へ移る合図と実際に同時に言う本文は別の発話にする。合図・カウント・前置きはcueを書かない独立した発話にし、"
    "同時発話の各発話にはtextへ全員と同時に発話する本文だけを書き、cueへ完全に同じ `SIM:S1` 形式の値を入れる。"
    "たとえば{\"speaker\":\"A\",\"text\":\"せーの！\"}、{\"speaker\":\"A\",\"text\":\"やっほ〜！\",\"cue\":\"SIM:S1\"}、"
    "{\"speaker\":\"B\",\"text\":\"こんにちは！\",\"cue\":\"SIM:S1\"}の連続した発話へ分ける。同時発話メンバーの本文は互いに同じ文章である必要はない。"
    "途中の語句だけを同時発話にする制御記号は使わない。\n"
)


# On Anthropic a line still writes these (null when empty): the recorded runs filled them on most lines, and leaving them
# optional dropped the direction from every line to two in three (docs/notes/ai-draft-pipeline.md). Only the fields
# that were almost always null (base, gap, cue) are left out when empty.
KEPT_LINE_FIELDS = ("tags", "rate", "direction")


def _schema_line_rule(
    tags_job: bool, strict: bool, field: str, base_field: bool, cue: bool = True, omit_empty: bool = False,
) -> str:
    """The sentence on which fields a spoken line carries; on a tags job it states the schema actually sent."""
    fields = field + ("、base" if base_field else "") + "、rate、gap、direction" + ("、cue" if cue else "")
    if not tags_job:
        return f"各発話はspeaker、text、{fields}を持つ。"
    if omit_empty:  # Anthropic: the kept fields are required, the rest optional (draft_dialogue._tags_contract_options)
        optional = ("base、" if base_field else "") + "gap" + ("、cue" if cue else "")
        return (f"各発話はspeaker、text、{field}、rate、directionを必ず持ち、値のない項目はnullにする。"
                f"{optional}は提案する値がある場合だけ書き、値がない場合はプレースホルダーを書かずに省略する。")
    if strict:  # strict structured outputs need every key present
        return f"各発話はspeaker、text、{fields}を持つ。値のない項目はnullにする。"
    # Ollama: every field but cue is required (draft_dialogue._tags_contract_options)
    rule = f"各発話はspeaker、text、{fields.removesuffix('、cue')}を必ず持ち、値のない項目はnullにする。"
    return rule + ("cueは提案する値がある場合だけ書き、値がない場合はプレースホルダーを書かずに省略する。" if cue else "")


def _example_for_cues(example: dict[str, Any], tags_job: bool, cues: bool) -> dict[str, Any]:
    """A tags job's schema has no cue key unless it uses simultaneous cues, so its example shows none."""
    if tags_job and not cues:
        for line in example["developments"][0]["lines"]:
            line.pop("cue", None)
    return example


def _example_without_empty_fields(example: dict[str, Any], keep: tuple[str, ...] = KEPT_LINE_FIELDS) -> dict[str, Any]:
    """Where the schema leaves fields optional, the example writes none of them empty (Anthropic keeps `keep`)."""
    for development in example["developments"]:
        development["lines"] = [{key: value for key, value in line.items()
                                 if value is not None or key in keep}
                                for line in development["lines"]]
    return example


@dataclass(frozen=True)
class DialogueExpression:
    """How the request expresses emotion: the wording, the record field and the per-cast switches."""

    tags_job: bool
    wording: dict[str, str]
    field: str
    enabled_by_alias: dict[str, bool]
    allowed_emojis: Any
    tag_kinds: frozenset[str]
    base_field: bool


def dialogue_expression(request: deps.DraftRequest, cast_alias_by_id: dict[str, str]) -> DialogueExpression:
    tags_job = request.expression_control == "tags"
    wording = deps.dialogue_expression_text(tags_job)
    tag_kinds = tag_kinds_in_play(request) if tags_job else frozenset()
    return DialogueExpression(
        tags_job=tags_job,
        wording=wording,
        field=wording["field"],
        enabled_by_alias=expression_enabled_by_alias(request, cast_alias_by_id),
        allowed_emojis=deps.ai_allowed_emojis(request, request.allowed_emojis),
        tag_kinds=tag_kinds,
        # The base delivery belongs to the 表情 kind: omit its field when casts use only sound or scope tags.
        base_field=tags_job and (not tag_kinds or "expression" in tag_kinds),
    )


def _simultaneous_writing_rule(request: deps.DraftRequest) -> str:
    return """
同時発話へ移る合図と、実際に複数人が同時に言う本文を一つの発話行へ混在させない。各行の先頭種別を本文を書く前に決める。合図・カウント・前置きは必ずNORMALの独立行にし、SIM行には最初の一文字から最後の一文字まで全員と同時に発話する本文だけを書く。たとえば一人が「せーの！やっほ〜！」と呼びかけ、もう一人が同時に別の「こんにちは！」を言う場面は、`NORMAL|A|せーの！`、`SIM:S1|A|やっほ〜！`、`SIM:S1|B|こんにちは！` の連続行へ分ける。同時発話メンバーの本文は互いに同じ文章である必要はない。途中の語句だけを同時発話にする制御記号は使わない。
""" if request.simultaneous_cues else ""


def _common_system(request: deps.DraftRequest, expression: DialogueExpression, simultaneous_writing_rule: str) -> str:
    wording = expression.wording
    performance_rules = deps.performance_direction_prompt_rules(deps.performance_direction_policy(request))
    cast_emoji_rules = deps.dialogue_cast_expression_rules(expression.tags_job, splits_tag_kinds(request))
    return """あなたは日本語の音声ドラマ脚本家・演出家です。全体台本の連続した章・展開について新しい台詞だけを書く。これは scena-integrated-draft-forward-v3 プロトコルである。
global_chapter_outlineとcurrent_packetを守り、未完了のbeatsを会話として前へ進める。会話の往復、具体例、相手の反応、迷い、判断、次の話題への変化を掘り下げ、同じフィラー・語句・句読点の反復で長さを作らない。一発話は約45文字を目安に、自然な一行として書く。
source_target_charactersとsource_recommended_line_countは展開IDごとの配分であり、総量を一場面で使わない。各場面の配分内で開始状態から終了状態までの具体的な内容を語り、その場面のlinesを閉じてから次のIDへ移る。target_new_spoken_charactersは全場面の合計目安で、最大量を超えて尺を延ばさない。予定行数の前半に具体的な出来事と異なる反応、中盤に疑問・試行・判断、最後にその場面の解決を配置し、解決後に行数を埋める反復を追加しない。
今回指定されていない後続場面の話題を先取りして詳しく語らない。特に導入では挨拶と見通しまでに留める。既に紹介した話題へ戻る場合も導入をやり直さず、未提示の具体的な出来事や判断へ進む。「これから詳しく話す」「準備はいい？」といった予告だけを重ねず、その場面で実際に内容を語る。
accepted_dialogue_so_far は既に確定している。内容を変更、要約、復唱、言い換えせず、最後の発話から自然に続く新規部分だけを返す。確定済み台詞を出力へ含めない。
final_conclusionがfalseの場面では物語や配信全体を終了しない。trueの最終場面だけで結末・配信の締めを成立させ、その後に新しい話題や展開を追加しない。
completion_ledger に載る完了済み展開は、既に物語上で成立し終えた事実である。再演、再導入、初発見としての扱い、別表現での繰り返しをせず、確定済みの最新状態の後から開始する。
「…」「!?」「ーっ」などはIrodori-TTSが発話する有効な本文なので、演技上必要ならそのまま使う。""" + wording["body_rule"] + """
theme_or_situation と current_packet の舞台・出来事を最優先し、キャストの職業・背景から作者未指定の事件や世界観を追加しない。
participating_casts の profile、一人称・二人称・呼び方・relationsを守る。preferences.priority が main の各キャストは supporting より、supporting は standard より、章全体の発話量が多くなるよう配分する。キャスト名は name と完全一致させ、簡体字中国語を混ぜず自然な日本語で書く。
二人称代名詞と敬称は機械的に連結しない。relations.address があればその呼び方を最優先し、基本の敬称は人名または明示された呼称へだけ付ける。「あなたさん」「君さん」のような不自然な合成呼称は禁止する。
選別済みの任意設定も使用必須ではなく、自然な場合だけ短く言及できる参考情報である。テーマと現在の会話目的を最優先し、キャスト設定を順番に紹介したり台詞で自己申告させたりしない。無関係な趣味・好物・苦手・職業・過去を新しい話題や事件のきっかけにしない。設定を使わなくても人物像と矛盾しなければ正常であり、作者がテーマ文で明示した設定は題材として優先する。
""" + simultaneous_writing_rule + performance_rules + cast_emoji_rules


def _schema_system(
    request: deps.DraftRequest, expression: DialogueExpression, common_system: str, simultaneous_writing_rule: str,
    single_stage: bool = False,
) -> str:
    tags_job, field = expression.tags_job, expression.field
    emoji_enabled_by_alias, allowed_ai_emojis, tag_kinds = (
        expression.enabled_by_alias, expression.allowed_emojis, expression.tag_kinds)
    schema_example = deps.dialogue_schema_example(
        tags_job, emoji_enabled_by_alias, allowed_ai_emojis, tag_kinds or frozenset({"expression"}))
    schema_example = _example_for_cues(schema_example, tags_job, request.simultaneous_cues)
    # A tags job on Anthropic sends optional base/gap/cue (draft_dialogue._tags_contract_options): omit, never null.
    omit_empty = tags_job and optional_fields_transport(request)
    every_key = strict_transport(request) and not omit_empty
    if omit_empty:
        schema_example = _example_without_empty_fields(schema_example)
    elif tags_job and not every_key:  # Ollama: only an empty cue is left out
        schema_example = _example_without_empty_fields(schema_example, keep=(*KEPT_LINE_FIELDS, "gap"))
    if single_stage:
        schema_example = single_stage_example(schema_example, list(emoji_enabled_by_alias))
    lead = (SINGLE_STAGE_RULES + SINGLE_STAGE_SCHEMA_LEAD) if single_stage else "出力はdevelopments配列を持つJSON objectだけとする。"
    # A tags job asks for no base field (the whole-line delivery is a line-start tag the app lifts into the base).
    schema_rule = _schema_line_rule(tags_job, every_key, field, False, request.simultaneous_cues or not tags_job,
                                    omit_empty=omit_empty)
    return (
        common_system.replace(simultaneous_writing_rule, _CUE_JSON_RULE) if tags_job and request.simultaneous_cues else common_system
    ) + "\n" + lead + """developmentsにはcurrent_packetに示された全展開IDを計画順に一度ずつ必ず並べ、各要素はid（展開ID）、lines配列、completeを持つobjectとする。場面の終了状態が本文で実際に成立した場合だけcompleteをtrueにする。今回の出力量では途中までの場合はfalseにし、次の場面を始めない。""" + schema_rule + """speakerは短いcast記号とする。展開を完了してから次の展開へ進む。textには発話本文だけを書き、`台詞本文」「""" + field + """":"…」「rate":"…`のように兄弟プロパティを複写しない。
例: """ + json.dumps(schema_example, ensure_ascii=False, separators=(",", ":"))


def _legacy_system(
    request: deps.DraftRequest, expression: DialogueExpression, common_system: str, single_stage: bool = False,
) -> str:
    tags_job, field = expression.tags_job, expression.field
    wording = expression.wording
    cue_contract = (
        "明確な同時発話候補の連続2〜8行だけ、行頭種別へ完全に同じ `SIM:S1` 形式の値を書く。"
        "SAME_1、S1、H-SAME_1など別形式は禁止。通常行はNORMAL。章のbeatsやテーマが一斉反応、唱和、"
        "複数人が同時に話す実演を明示する場合は、少なくとも一組を実際の連続SIM行として作る。"
        if request.simultaneous_cues else "行頭種別は常にNORMAL。"
    )
    # A tags job without simultaneous cues has no row type at all (`A|台詞||…`; a NORMAL| prefix is still read).
    typed_rows = request.simultaneous_cues or not tags_job
    overlap_contract = (
        "割り込み、遮り、畳み掛け、前の発話が終わる前の被せが自然な箇所では、先行行のgapへ許容範囲内の負値を使う。"
        "たとえばBがAへ割り込む二行は、Aの行を`gap=-0.40`、Bの行を通常のgapにする。"
        "割り込むB自身へ負値を書くと、さらに次のCがBへ被さる逆の意味になるため禁止する。"
        "テーマやbeatsが被せ発話を明示する場合は、少なくとも一箇所で負のgapを使う。"
        if request.overlapping_speech else "gapへ負値を書かない。"
    )
    output_record = deps.dialogue_output_record(
        request.simultaneous_cues, tags_job, expression.tag_kinds or frozenset({"expression"}))
    record_prefix = "NORMALまたはSIM:S1形式" if request.simultaneous_cues else "NORMAL"
    head = (SINGLE_STAGE_RULES + SINGLE_STAGE_LEGACY_HEAD) if single_stage else ""
    typed_rule = "行頭種別は本文を書く前に必ず" + record_prefix + "で決定する。" if typed_rows else ""
    cue_rule = "行頭種別は" + cue_contract if typed_rows else ""
    example = ("NORMAL|" if typed_rows else "") + "A|今日はどうしたの？||" + field + "=" + (
        deps.text_tag_sample(expression.tag_kinds or frozenset({"expression"})).replace("calm@", "gentle@")
        if tags_job else "NONE") + "|rate=1.00|gap=0.70|direction=気遣うように"
    return common_system + "\n" + head + """各展開を ::SOURCE|展開ID の行で開始し、書き終えたら ::SOURCE_END|同じ展開ID の行で閉じる。
指定された全展開を順番に書き、source_target_charactersの配分とtarget_new_spoken_charactersの総量を守る。
出力は一発話一行の """ + output_record + """ とする。""" + typed_rule + """展開IDはSOURCEマーカーだけで示す。章番号は台詞へ書かない。""" + wording["no_marks"] + """gapは""" + overlap_contract + cue_rule + """SOURCEマーカー以外のJSON、Markdown、見出し、説明は禁止。
例: """ + example


def dialogue_system_prompt(
    request: deps.DraftRequest, expression: DialogueExpression, *, schema: bool, single_stage: bool = False,
) -> str:
    """The structured-output system prompt when `schema` is set, otherwise the one-line-per-utterance prompt; a
    single-stage call adds the outline rules and the title / casts / outline output in front of the dialogue."""
    simultaneous_writing_rule = _simultaneous_writing_rule(request)
    common_system = _common_system(request, expression, simultaneous_writing_rule)
    if schema:
        return _schema_system(request, expression, common_system, simultaneous_writing_rule, single_stage)
    return _legacy_system(request, expression, common_system, single_stage)


def dialogue_user_message(
    request: deps.DraftRequest,
    expression: DialogueExpression,
    *,
    cast_context: list[dict[str, Any]],
    plan: dict[str, Any],
    packet_chapters: list[dict[str, Any]],
    requested_characters: int,
    remaining_characters: int,
    accepted_dialogue: dict[str, Any],
    continuity_state: str,
    completion_ledger: dict[str, Any] | None,
    cast_alias_by_id: dict[str, str],
    source_targets: dict[str, int] | None,
    assumed_line_characters: int = 45,
    history_start: int = 0,
    copy_notice: bool = False,
) -> dict[str, Any]:
    """assumed_line_characters sets the recommended line count while no line is accepted (a single-stage call plans
    shorter lines, draft_single_stage.single_stage_line_characters); history_start leaves out the oldest accepted
    lines in a small context (draft_history_fit); copy_notice says the previous response was mostly copies."""
    tags_job, wording = expression.tags_job, expression.wording
    emoji_enabled_by_alias = expression.enabled_by_alias
    _, filler_guidance = deps.draft_expression_guidance(request)
    existing_lines = accepted_dialogue.get("lines", [])
    average_line_length = (
        sum(len(str(line.get("text", ""))) for line in existing_lines) / len(existing_lines)
        if existing_lines else assumed_line_characters
    )
    recommended_line_count = max(1, math.ceil(requested_characters / max(1, average_line_length)))
    # A tags job sends the theme and the casts at the head of the system prompt instead (draft_shared_job_block).
    shared_block = deps.uses_shared_job_block(request)
    settings = {"request_settings": {
        "protocol_version": "scena-integrated-draft-forward-v3",
        "performance_ranges": {
            "speech_rate": [request.performance_speech_rate_min, request.performance_speech_rate_max],
            "gap_seconds": [request.performance_gap_min, request.performance_gap_max],
            "negative_gap_allowed": request.overlapping_speech,
        },
        # The system prompt already lists the allowed emojis; only their absence is stated here.
        **({} if tags_job or deps.emoji_enabled_for_request(request) else {"allowed_emojis": []}),
        wording["enabled_key"]: emoji_enabled_by_alias,
        "simultaneous_cues_enabled": request.simultaneous_cues,
        "filler_guidance": filler_guidance,
    }}
    story = {"story_bible_and_global_outline": deps.draft_story_outline_context(plan, request.theme)}
    previous_state = {"previous_chapter_state": continuity_state or "（最初の章。前章はない）"}
    ledger = {"completion_ledger": completion_ledger or {
        "completed_sources": [], "completed_chapters": [], "confirmed_closing_states": [],
    }}
    current_request = {
        "minimum_new_spoken_characters": min(remaining_characters, requested_characters),
        "target_new_spoken_characters": requested_characters,
        "source_target_characters": source_targets or {},
        "recommended_new_line_count": recommended_line_count,
        **({"repeat_notice": COPY_NOTICE} if copy_notice else {}),
    }
    history = _recent_dialogue_context(
        existing_lines, cast_alias_by_id, lines_first=shared_block, start=history_start,
    ) if existing_lines else "（まだない）"
    if shared_block:
        # Append-only (v5): the stable entries, then the accepted history, which only grows, then what changes on
        # every call, so a local KV cache and Anthropic's prompt cache reuse everything up to the history's end.
        return {"sections": [settings, story, {"accepted_dialogue_so_far": history}, previous_state,
                             {"current_packet": packet_chapters}, ledger, {"current_request": current_request}]}
    return {"sections": [  # the v4.1 layout, pinned by test_llm_v41_prompt_golden.py
        {"theme_or_situation": request.theme}, settings, {"participating_casts": cast_context}, story,
        {"current_packet": packet_chapters}, previous_state, ledger,
        {"accepted_dialogue_and_current_request": {**current_request, "accepted_dialogue_so_far": history}},
    ]}
