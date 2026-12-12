from __future__ import annotations

from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator
from server.modules.request_model import LLM_PROVIDER_PATTERN, StrictRequestModel
from server.modules.speech_rate_range import STORED_SPEECH_RATE_MAX, STORED_SPEECH_RATE_MIN
from server.modules.constants import VOICE_SAMPLE_TEXT

VOICE_DESIGN_AUDIO_QUALITY_SUFFIX = "コンデンサーマイクで近接収録したような、クリアで明瞭な音質。"
VOICE_DESIGN_OPTIONS = {
    "AGE": (
        "小学校低学年",
        "小学校高学年",
        "中学生",
        "高校生",
        "大学生",
        "20代",
        "30代",
        "40代",
        "50代",
        "60代",
        "初老",
        "長老",
    ),
    "GENDER": ("男児", "女児", "男の子", "女の子", "男性", "女性", "中性"),
    "PITCH": {"かなり低い", "低い", "やや低い", "やや高い", "高い", "かなり高い"},  # the v4.1 prompt prints this; frozen
    "STYLE": {
        "優しい",
        "穏やか",
        "快活",
        "落ち着いた",
        "淡々とした",
        "上品",
        "力強い",
        "威厳のある",
        "色気のある",
        "無邪気",
        "幼い",
        "ささやくような",
        "舌足らず",
        "歯切れがよい",
        "冷たい",
        "気だるい",
        "感情豊か",
        "おっとり",
    },
    "QUALITY": {
        "ハスキー",
        "かすれた",
        "艶のある",
        "透明感のある",
        "甘い",
        "乾いた",
        "ざらついた",
        "金属的",
        "太い",
        "細い",
        "軽い",
        "重厚",
        "息を多く含む",
        "息が少ない",
        "鼻にかかった",
        "胸に響く",
        "こもった",
        "よく通る",
    },
}

NORMAL_PITCH = "普通"
# v4.1 keeps printing VOICE_DESIGN_OPTIONS byte-for-byte (its golden prompt is frozen); v5 offers 普通 as well, and
# both suggestion flows accept it if the LLM returns it.
VOICE_DESIGN_OPTIONS_V5 = {**VOICE_DESIGN_OPTIONS, "PITCH": {*VOICE_DESIGN_OPTIONS["PITCH"], NORMAL_PITCH}}


class VoiceDesignCurrentSelects(StrictRequestModel):
    """The form's selects at request time; only the v5 prompt uses them (so the free fields do not restate them)."""

    age: str | None = Field(default=None, max_length=40)
    gender: str | None = Field(default=None, max_length=40)
    pitch: str | None = Field(default=None, max_length=40)
    qualities: list[str] = Field(default_factory=list, max_length=20)
    style: str | None = Field(default=None, max_length=40)


class VoiceDesignSuggestionRequest(StrictRequestModel):
    base_url: str = Field(default="", max_length=400)
    model: str = Field(default="", max_length=160)
    api_key: str = Field(default="", max_length=500)
    provider: str = Field(default="openai", pattern=LLM_PROVIDER_PATTERN)
    keywords: str = Field(min_length=3, max_length=1000)
    character_context: str = Field(default="", max_length=8000)
    expression_control: Literal["emoji", "tags"] = "emoji"  # server-only: the public API model drops it
    current_selects: VoiceDesignCurrentSelects | None = None  # v5 prompt only; ignored on v4.1

class VoiceDesignModel(BaseModel):
    age: (
        Literal[
            "小学校低学年",
            "小学校高学年",
            "中学生",
            "高校生",
            "大学生",
            "20代",
            "30代",
            "40代",
            "50代",
            "60代",
            "初老",
            "長老",
        ]
        | None
    ) = None
    gender: Literal["男児", "女児", "男の子", "女の子", "男性", "女性", "中性"] | None = None
    pitch: Literal["かなり低い", "低い", "やや低い", "普通", "やや高い", "高い", "かなり高い"] | None = None
    qualities: list[
        Literal[
            "ハスキー",
            "かすれた",
            "艶のある",
            "透明感のある",
            "甘い",
            "乾いた",
            "ざらついた",
            "金属的",
            "太い",
            "細い",
            "軽い",
            "重厚",
            "息を多く含む",
            "息が少ない",
            "鼻にかかった",
            "胸に響く",
            "こもった",
            "よく通る",
        ]
    ] = Field(default_factory=list, max_length=18)
    style: (
        Literal[
            "優しい",
            "穏やか",
            "快活",
            "落ち着いた",
            "淡々とした",
            "上品",
            "力強い",
            "威厳のある",
            "色気のある",
            "無邪気",
            "幼い",
            "ささやくような",
            "舌足らず",
            "歯切れがよい",
            "冷たい",
            "気だるい",
            "感情豊か",
            "おっとり",
        ]
        | None
    ) = None
    notes: str = Field(default="", max_length=600)
    # Delivery side (v5 話しぶり); optional so casts saved before it load unchanged.
    styleNotes: str = Field(default="", max_length=600)

    def model_dump(self, **kwargs: Any) -> dict[str, Any]:
        """The stored shape: an empty styleNotes is left out, so designs written without it stay identical."""
        data = super().model_dump(**kwargs)
        if not data.get("styleNotes"):
            data.pop("styleNotes", None)
        return data

    @field_validator("gender", mode="before")
    @classmethod
    def normalize_legacy_gender(cls, value: object) -> object:
        return "中性" if value == "中性的" else value


# The structured design (two 600-character notes plus the selects) is what generation reads; the combined text a client
# also sends as `keywords` can exceed LEGACY_KEYWORDS_MAX, so that limit only applies to a keywords-only request.
LEGACY_KEYWORDS_MAX = 1000
COMBINED_KEYWORDS_MAX = 3000


class CandidateRequest(StrictRequestModel):
    keywords: str = Field(default="", max_length=COMBINED_KEYWORDS_MAX)
    count: int = Field(default=3, ge=1, le=10)
    sample_text: str = Field(default=VOICE_SAMPLE_TEXT, min_length=5, max_length=240)
    kind: Literal["baseline", "emotion"] = "baseline"
    emotion: Literal["normal", "joy", "anger", "sorrow", "delight"] | None = None
    reference_candidate_id: str | None = Field(default=None, max_length=120)
    speech_rate: float = Field(default=1.0, ge=STORED_SPEECH_RATE_MIN, le=STORED_SPEECH_RATE_MAX)
    text_cfg: float = Field(default=3.0, ge=0.0, le=10.0)
    voice_cfg: float = Field(default=5.0, ge=0.0, le=10.0)
    caption_cfg: float = Field(default=3.0, ge=0.0, le=10.0)
    # v5 guidance: step 2 (baseline) and step 3 (emotion) sliders. Absent = the server's own defaults.
    style_cfg: float | None = Field(default=None, ge=0.0, le=10.0)
    tag_cfg: float | None = Field(default=None, ge=0.0, le=10.0)
    # Step 3 「基準ボイスへの追従」 (emotion candidates only). Absent = the baseline's stored value (v4.1) or 3.0 (v5).
    emotion_voice_cfg: float | None = Field(default=None, ge=0.0, le=10.0)
    voice_design: VoiceDesignModel | None = None

    @model_validator(mode="after")
    def validate_voice_design_phase(self) -> "CandidateRequest":
        if self.voice_design is None and len(self.keywords) > LEGACY_KEYWORDS_MAX:
            raise ValueError(f"keywords must be at most {LEGACY_KEYWORDS_MAX} characters without a voice design.")
        if not self.keywords.strip() and (
            self.voice_design is None or not voice_design_keywords(self.voice_design.model_dump())
        ):
            raise ValueError("VoiceDesign requires keywords or at least one structured field.")
        if self.kind == "emotion" and (self.emotion is None or not self.reference_candidate_id):
            raise ValueError("Emotion candidates require an emotion and selected baseline candidate.")
        if self.kind == "baseline" and (self.emotion is not None or self.reference_candidate_id is not None):
            raise ValueError("Baseline candidates cannot have a reference candidate.")
        return self


def _field_text(item: Any) -> str:
    return "" if item is None else str(item).strip()


def _sentences(parts: list[str]) -> str:
    return "".join(f"{part.rstrip('。')}。" for part in parts)


def _voice_parts(value: dict[str, Any]) -> list[str]:
    parts = []
    for key, suffix in (("age", "の声"), ("gender", "の声"), ("pitch", "声")):
        if item := _field_text(value.get(key)):
            parts.append(f"{item}の高さの声" if key == "pitch" and item == NORMAL_PITCH else f"{item}{suffix}")
    parts.extend(
        f"{item}{'な' if item == 'ハスキー' else ''}声質"
        for item in map(_field_text, value.get("qualities") or [])
        if item
    )
    return parts


def _style_part(value: dict[str, Any]) -> list[str]:
    item = _field_text(value.get("style"))
    return [f"{item}話し方"] if item else []


def _notes_part(value: dict[str, Any], key: str) -> list[str]:
    note = _field_text(value.get(key))
    return [note] if note else []


def voice_design_keywords(value: dict[str, Any]) -> str:
    """The single caption of v4.1 (and the cast's summary): voice, 話し方, notes, then the delivery notes."""
    return _sentences(
        _voice_parts(value) + _style_part(value) + _notes_part(value, "notes") + _notes_part(value, "styleNotes")
    )


def voice_caption_keywords(value: dict[str, Any]) -> str:
    """v5 voice caption (who speaks): age, gender, pitch, qualities and the voice notes."""
    return _sentences(_voice_parts(value) + _notes_part(value, "notes"))


def style_caption_keywords(value: dict[str, Any]) -> str:
    """v5 style caption (how it is spoken): 話し方 and the delivery notes; empty when both are empty."""
    return _sentences(_style_part(value) + _notes_part(value, "styleNotes"))


def inference_caption(keywords: str) -> str:
    user_caption = keywords.strip().replace(VOICE_DESIGN_AUDIO_QUALITY_SUFFIX, "").strip()
    separator = "" if not user_caption or user_caption.endswith(("。", "！", "？", "!", "?", "、", ",")) else "。"
    return f"{user_caption}{separator}{VOICE_DESIGN_AUDIO_QUALITY_SUFFIX}"


def selected_voice_design_candidates(project: dict[str, Any], request: Any) -> list[dict[str, Any]]:
    by_id = {str(item.get("id", "")): item for item in project.get("candidates", [])}
    baseline = by_id.get(request.baseline_candidate_id)
    if baseline is None or baseline.get("kind", "baseline") != "baseline":
        raise HTTPException(status_code=422, detail="選択した基準ボイスが見つかりません。")
    clips = [baseline]
    for emotion, candidate_id in request.emotion_candidate_ids.items():
        candidate = by_id.get(candidate_id)
        if (
            candidate is None
            or candidate.get("kind") != "emotion"
            or candidate.get("emotion") != emotion
            or candidate.get("referenceCandidateId") != baseline["id"]
        ):
            raise HTTPException(
                status_code=422, detail="基準ボイスを参照した5種類すべての感情クリップを選んでください。"
            )
        clips.append(candidate)
    return clips
