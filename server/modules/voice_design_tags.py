"""The v5 Voice Design suggestion: its prompt and the per-field acceptance of trial and emotion lines with tags.

Each field is judged on its own. A tags field only ever inserts tags into the plain text it belongs to; a bad
record is dropped and the line kept; nothing is invented and no repair call is made. Free tags are not accepted
here because Voice Design has no preview to show their reason.
"""
from __future__ import annotations

import re

from server.modules.llm_tag_policy import TagReport, apply_tag_records, llm_prose, parse_tag_records
from server.modules.llm_voice_design_parser import collapse_adjacent_voice_design_sentences, is_japanese_voice_design_caption
from server.modules.voice_design import VOICE_DESIGN_OPTIONS_V5
from server.registry import deps

TAG_FIELDS = {
    "BASELINE_TAGS": "BASELINE_TEXT",
    "JOY_TAGS": "JOY_TEXT",
    "ANGER_TAGS": "ANGER_TEXT",
    "SORROW_TAGS": "SORROW_TEXT",
    "DELIGHT_TAGS": "DELIGHT_TEXT",
}
TEXT_FIELDS = ("BASELINE_TEXT", "NORMAL_TEXT", "JOY_TEXT", "ANGER_TEXT", "SORROW_TEXT", "DELIGHT_TEXT")
_LABEL_ROW = re.compile(r"\s*([A-Z_]+)\|")
_ANNOTATION = re.compile(r"\[[^\]\n]*\]|</?[A-Za-z][A-Za-z0-9 _-]*>")


def voice_design_selects_entry(selects: object) -> dict[str, str]:
    """The form's current selects for the user message (after the stable system); empty when nothing is selected."""
    parts = [
        f"{label}={value}"
        for label, value in (
            ("年齢", getattr(selects, "age", None)),
            ("性別", getattr(selects, "gender", None)),
            ("声の高さ", getattr(selects, "pitch", None)),
            ("声質", "、".join(getattr(selects, "qualities", None) or [])),
            ("話し方", getattr(selects, "style", None)),
        )
        if value
    ]
    return {"current_form_selection": "現在のフォームの選択: " + "、".join(parts)} if parts else {}


def voice_design_system_prompt_v5() -> str:
    return (
        "あなたは日本語音声の設計者です。AGE、GENDER、PITCH、QUALITY、STYLEは提示された固定選択肢から返します。"
        "QUALITYは読点区切りで複数選択できます。"
        "NOTESは選択肢にない、声そのものの持続的な特徴（声の質感や響きなど）だけを短い日本語で返します。"
        "その場の感情、話す速さやテンポ、話しぶりはNOTESへ書きません。\n"
        "STYLE_NOTESは、どう話すか（話しぶり、口調、間の取り方など）だけを短い日本語で返します。"
        "年齢、性別、声の高さ、声質はSTYLE_NOTESへ書きません。\n"
        "NOTESとSTYLE_NOTESは、選択肢（現在のフォームの選択と、あなたが提案するAGE、GENDER、PITCH、QUALITY、STYLE）の言い換えや繰り返しにしません。"
        "選択肢で言い表せない内容だけを書き、なければ空にします。\n"
        "BASELINE_TEXTは声質を聞き分けやすい約60文字の日本語の試聴台詞にします。"
        "NORMAL_TEXT、JOY_TEXT、ANGER_TEXT、SORROW_TEXT、DELIGHT_TEXTは各々短い一〜二文の日本語です。"
        "すべての*_TEXTは記号、タグ、括弧書き、舞台指示、引用符を含まない普通の日本語だけにします。\n"
        "表情の指定は、BASELINE_TAGS、JOY_TAGS、ANGER_TAGS、SORROW_TAGS、DELIGHT_TAGSにだけ書き、"
        "それぞれ対応する*_TEXTの語句へ付けます。NORMAL_TEXTにはタグ欄がありません。"
        "タグが要らない場合は NONE と書きます。各項目は一度だけ提案します。\n"
        f"固定選択肢: {VOICE_DESIGN_OPTIONS_V5}\n{deps.voice_design_tag_rules()}"
    )


def last_cut_field(result: object) -> str:
    """The field a cut-off pipe-format response ended in; only the physically last row can be incomplete.

    A trailing newline, or any later line (even a partial field name), means the row before it is complete.
    This holds for any mode: a JSON-schema response that the server found unenforced is re-read as pipe rows.
    """
    transport = getattr(result, "transport", None)
    raw = str(getattr(result, "raw_response", ""))
    if not getattr(transport, "partial", False) or not raw or raw.endswith(("\n", "\r")):
        return ""
    match = _LABEL_ROW.match(raw.rsplit("\n", 1)[-1])
    return match.group(1) if match else ""


def plain_voice_prose(value: str) -> str:
    """Prose from the model: no emoji, no v5 markup, no bracket or angle-bracket annotation.

    Full-width parentheses and 「」 are ordinary Japanese and stay.
    """
    return _ANNOTATION.sub("", llm_prose(value, "tags"))


def _plain(value: str) -> str:
    cleaned = collapse_adjacent_voice_design_sentences(plain_voice_prose(value)).strip()
    return cleaned if 5 <= len(cleaned) <= 240 and is_japanese_voice_design_caption(cleaned) else ""


def v5_suggestion_texts(parsed: dict[str, str], report: TagReport | None = None, *, cut_field: str = "") -> dict[str, str]:
    """TEXT key -> final text. A cut-off text stays only if it still passes the length and Japanese check;
    a cut-off tags field loses only its last record."""
    tags_for = {text: tags for tags, text in TAG_FIELDS.items()}
    texts: dict[str, str] = {}
    for key in TEXT_FIELDS:
        if key not in parsed:
            continue
        plain = _plain(parsed[key])
        if not plain:
            continue
        tags_key = tags_for.get(key)
        records = parse_tag_records(
            parsed.get(tags_key, "") if tags_key else "", final_record_complete=tags_key != cut_field, report=report,
        )
        tagged = apply_tag_records(plain, [record for record in records if record.kind != "free"], report=report)
        texts[key] = tagged if tagged and len(tagged) <= 240 else plain
    return texts
