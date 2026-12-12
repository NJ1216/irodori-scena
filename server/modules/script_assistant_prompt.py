from __future__ import annotations

from typing import Any

from server.registry import deps

# One system for the rewrite plan and every dialogue attempt of a group, so a provider prompt cache can reuse
# the system and the leading group context; each call's own role and format follow as task_instructions.
SCRIPT_ASSISTANT_SHARED_SYSTEM = (
    "あなたは日本語音声ドラマの台本編集担当です。入力の先頭は台本の文脈で、"
    "この呼び出しの役割、規則、出力形式は task_instructions（または dialogue_instructions）に従う。"
)


def rewrite_plan_instructions(simultaneous_requirement: str = "") -> str:
    return (
        "あなたは日本語音声ドラマの書き直し構成担当です。台詞本文は執筆せず、対象範囲を別の会話経路で"
        "再構成するための短い方針だけを書く。元台詞、前の確定文脈、後続3行、キャスト設定、作者の要望から、"
        "守るべき事実と意図、会話後の到達点、別の会話経路、避ける反復を整理する。飛び飛びの選択では、"
        "未選択アンカーを変更せず、各置換位置が担う役割を順番に明記する。作者の要望を変更方針として優先するが、"
        "前後との整合は壊さない。要望が空でも、新しい不可逆な設定や唐突な事件を足さず、入口、話題の運び、"
        "応答順、感情の推移を元とは異なる形にする。元台詞の引用や言い換え、完成台詞、JSON、Markdownは禁止。"
        "途中まででも利用できる、簡潔な日本語本文だけを返す。" +
        (" 同時発話要件は省略せず、発話順と参加話者の役割を方針へ明記する。" if simultaneous_requirement else "")
    )


def with_task(
    shared: dict[str, Any], instructions: str, fields: dict[str, Any], *, key: str = "task_instructions",
) -> dict[str, Any]:
    """The shared group context first, then this call's instructions and fields.

    A `dialogue_instructions` call (insert, paraphrase) repeats the same instructions in every attempt, so they join
    the cached prefix; the rewrite plan and the attempts after it keep `task_instructions` after the cache breakpoint,
    so the plan and its attempts still share the group context.
    """
    return {**shared, key: instructions, **fields}


def _system_prompt(request: Any, group: dict[str, Any], simultaneous_requirement: str = "") -> str:
    tags_job = getattr(request, "expression_control", "emoji") == "tags"
    if request.operation == "cast-compose":
        placeholder = "[MARK_n] プレースホルダー" if tags_job else "emoji placeholder"
        return (
            "あなたは日本語音声台本のキャスト整合編集者です。各対象行を、指定キャストのプロフィール、"
            "台本内設定、前後の会話と照合する。プロフィールから逸脱する語彙、口調、価値判断、反応だけを"
            "自然に整え、逸脱していない本文は変えない。事実、意図、話者、行数、順番、ト書き、演出値は変えない。"
            f"original_target_rows の rewrite_id と {placeholder} を各行で正確に維持する。"
            "preceding_processed_rows は直前までに確定した処理結果なので、会話の連続性を保つ。"
            "出力は一発話一行の `R1|A|本文` 形式とし、対象行を省略しない。JSON、Markdown、説明は禁止。"
        )
    policy = deps.performance_direction_policy(request)
    if request.operation == "paraphrase":
        mode = (
            "元行と同じ順番・話者・事実・意図を保ち、各行を別の自然な表現へ言い換える。"
            "各行は元行と同程度の長さを目安にするが、文字数の完全一致は要求しない。行の追加・削除は禁止。"
            "original_target_rows の rewrite_id を各出力行の先頭へ正確に維持する。"
            "各行で語彙、構文、情報の焦点、台詞のリズムのうち複数を変える。固有名詞や必須用語を除き、"
            "特徴的な言い回しをそのまま再利用せず、語尾だけを変えた提案は禁止する。"
        )
    elif group["fixed"]:
        mode = (
            "書き直し方針に示された置換位置の役割どおり、指定された飛び飛びの行だけを順番どおり"
            "一行ずつ完全に書き直す。行の追加・削除と未選択行の変更は禁止。"
        )
    elif request.operation == "rewrite":
        mode = (
            "書き直し方針に従って対象範囲を新しく執筆する。選択キャスト内で話者・構成・同時発話を"
            "自然に再設計し、入口、ターン配分、感情推移、具体例、文構造のうち複数を元の経路から変える。"
        )
    else:
        mode = "指定位置へ前後につながる新しい発話を挿入する。"
    field = "tags" if tags_job else "emoji"
    # A tags job shows a real tag and no base field (the line-start tag becomes the base, 2026-12-11); v4.1 is pinned.
    record_field = "tags=calm@line_start" if tags_job else f"{field}=NONE"
    # A tags job leaves cue out unless simultaneous speech is requested (every recorded row ended in "|cue=NONE").
    normal_cue = "" if tags_job and not simultaneous_requirement else "|cue=NONE"
    cue_rule = (
        simultaneous_requirement +
        f" 同時発話は `A|本文||{record_field}|rate=1.00|gap=0.70|direction=穏やかに|cue=SIM:S1` に続けて、"
        "異なる話者を同じ `cue=SIM:S1` で2〜8行出力する。要件を通常発話だけで済ませてはならない。"
        if simultaneous_requirement else ""
    )
    return (
        "あなたは日本語の音声ドラマ脚本家・演出家です。" + mode +
        ("selected_casts の preferences に従う。tags が禁止の話者はtagsなし。" if tags_job
         else "selected_casts の preferences に従う。emoji 禁止の話者はEMOJIなし。") +
        "fillers 多めの話者は自然なフィラーを増やす。"
        "話者配分を変更できる場合、priority main は多め、supporting は控えめにする。" +
        "変更不可の文脈と後続3行に矛盾させない。出力は一発話一行、通常行は"
        f"`A|本文||{record_field}|rate=1.00|gap=0.70|direction=穏やかに{normal_cue}` とする。" + cue_rule +
        deps.performance_direction_prompt_rules(policy) + "JSON、Markdown、説明は禁止。"
    )


def _author_instruction(request: Any) -> str:
    if request.instruction.strip():
        return request.instruction
    if request.operation == "paraphrase":
        return "意味を保ちながら語彙・文構造・台詞のリズムを変え、語尾だけの変更ではない自然な別表現にする"
    if request.operation == "cast-compose":
        return "キャスト設定から逸脱している箇所だけを整え、適合している台詞は維持する"
    return "前後の文脈に自然につながるようにする"
