"""Request models of the AI jobs: AI draft, AI direction and the combined job contract."""
from __future__ import annotations

from typing import ClassVar, Literal

from pydantic import field_validator, model_validator

from server.app_deps import Field
from server.modules.request_model import LLM_PROVIDER_PATTERN, StrictRequestModel
from server.modules.speech_rate_range import DEFAULT_AI_SPEECH_RATE_MAX, DEFAULT_AI_SPEECH_RATE_MIN, STORED_SPEECH_RATE_MAX, STORED_SPEECH_RATE_MIN
from server.registry import deps


class DraftCastSettings(StrictRequestModel):
    emoji_expressions: bool = False
    # v5 tag kinds: 表情 (delivery, free tags, base delivery), 音 (sound), 範囲 (scope). Old clients send only tag_expressions.
    tag_expressions: bool = False
    sound_tags: bool = False
    scope_tags: bool = False
    filler_richness: bool = False
    appearance_priority: Literal["main", "supporting", "standard"] = "standard"


class DraftRequest(StrictRequestModel):
    base_url: str = Field(default="", max_length=400)
    model: str = Field(default="", max_length=160)
    api_key: str = Field(default="", max_length=500)
    character_ids: list[str] = Field(min_length=1, max_length=8)
    target_minutes: float = Field(ge=1, le=60)
    theme: str = Field(min_length=1, max_length=4000)
    speech_rate: float = Field(default=1.2, ge=STORED_SPEECH_RATE_MIN, le=STORED_SPEECH_RATE_MAX)
    line_gap: float = Field(default=0.7, ge=0, le=9999)
    provider: str = Field(default="openai", pattern=LLM_PROVIDER_PATTERN)
    emoji_expressions: bool = False
    tag_expressions: bool = False
    sound_tags: bool = False
    scope_tags: bool = False
    # Server-only: decided at job start from the selected TTS model; the public API models drop it.
    expression_control: Literal["emoji", "tags"] = "emoji"
    filler_richness: bool = False
    simultaneous_cues: bool = False
    overlapping_speech: bool | None = None
    cast_settings: dict[str, DraftCastSettings] = Field(default_factory=dict)
    performance_speech_rate_min: float = Field(default=DEFAULT_AI_SPEECH_RATE_MIN, ge=STORED_SPEECH_RATE_MIN, le=STORED_SPEECH_RATE_MAX)
    performance_speech_rate_max: float = Field(default=DEFAULT_AI_SPEECH_RATE_MAX, ge=STORED_SPEECH_RATE_MIN, le=STORED_SPEECH_RATE_MAX)
    performance_gap_min: float = Field(default=-2.0, ge=-30, le=9999)
    performance_gap_max: float = Field(default=5, ge=0, le=9999)
    allowed_emojis: list[str] = Field(
        default_factory=lambda: [emoji for emoji, _label, _description in deps.IRODORI_EMOJI_CATALOG],
        max_length=45,
    )

    @model_validator(mode="after")
    def validate_performance_constraints(self) -> "DraftRequest":
        if self.overlapping_speech is None:
            self.overlapping_speech = self.simultaneous_cues
        if not self.overlapping_speech and self.performance_gap_min < 0:
            self.performance_gap_min = 0
        if self.performance_speech_rate_min > self.performance_speech_rate_max:
            raise ValueError("performance_speech_rate_min must not exceed performance_speech_rate_max")
        if self.performance_gap_min > self.performance_gap_max:
            raise ValueError("performance_gap_min must not exceed performance_gap_max")
        if unsupported := set(self.allowed_emojis) - deps.IRODORI_EMOJIS:
            raise ValueError(f"allowed_emojis contains unsupported emoji: {', '.join(sorted(unsupported))}")
        return self

    @field_validator("theme")
    @classmethod
    def validate_theme(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("theme must not be blank")
        return value


class AiDirectionRequest(StrictRequestModel):
    """A deliberately small, project-backed request for changing existing lines."""

    # AI direction needs its job-level tag item on as well as the cast switch; other screens send the cast switches alone.
    requires_job_tag_item: ClassVar[bool] = True

    base_url: str = Field(default="", max_length=400)
    model: str = Field(default="", max_length=160)
    api_key: str = Field(default="", max_length=500)
    provider: str = Field(default="openai", pattern=LLM_PROVIDER_PATTERN)
    line_ids: list[str] = Field(min_length=1, max_length=500)
    emoji_expressions: bool = True
    # Job-level tag kinds; each cast's own tag_expressions is the switch that gates all three.
    tag_expressions: bool = False
    sound_tags: bool = False
    scope_tags: bool = False
    expression_control: Literal["emoji", "tags"] = "emoji"
    cast_settings: dict[str, DraftCastSettings] = Field(default_factory=dict)
    speech_rate: bool = True
    gap_seconds: bool = True
    stage_direction: bool = True
    remove_emoji_expressions: bool = False
    remove_tag_expressions: bool = False
    remove_sound_tags: bool = False
    remove_scope_tags: bool = False
    remove_speech_rate: bool = False
    remove_gap_seconds: bool = False
    remove_stage_direction: bool = False
    overwrite_existing: bool = False
    allowed_emojis: list[str] = Field(default_factory=list, max_length=45)
    speech_rate_min: float = Field(default=DEFAULT_AI_SPEECH_RATE_MIN, ge=STORED_SPEECH_RATE_MIN, le=STORED_SPEECH_RATE_MAX)
    speech_rate_max: float = Field(default=DEFAULT_AI_SPEECH_RATE_MAX, ge=STORED_SPEECH_RATE_MIN, le=STORED_SPEECH_RATE_MAX)
    gap_min: float = Field(default=0, ge=-30, le=9999)
    gap_max: float = Field(default=5, ge=0, le=9999)
    allow_negative_gap: bool = Field(default=False, exclude=True)

    @model_validator(mode="after")
    def validate_direction_constraints(self) -> "AiDirectionRequest":
        if not any(
            (
                self.emoji_expressions,
                self.tag_expressions,
                self.sound_tags,
                self.scope_tags,
                self.speech_rate,
                self.gap_seconds,
                self.stage_direction,
                self.remove_emoji_expressions,
                self.remove_tag_expressions,
                self.remove_sound_tags,
                self.remove_scope_tags,
                self.remove_speech_rate,
                self.remove_gap_seconds,
                self.remove_stage_direction,
            )
        ):
            raise ValueError("Select at least one direction item.")
        conflicting = (
            (self.emoji_expressions, self.remove_emoji_expressions),
            (self.tag_expressions, self.remove_tag_expressions),
            (self.sound_tags, self.remove_sound_tags),
            (self.scope_tags, self.remove_scope_tags),
            (self.speech_rate, self.remove_speech_rate),
            (self.gap_seconds, self.remove_gap_seconds),
            (self.stage_direction, self.remove_stage_direction),
        )
        if any(add and remove for add, remove in conflicting):
            raise ValueError("A direction item cannot be generated and deleted together.")
        if self.gap_min < 0 and not self.allow_negative_gap:
            raise ValueError("negative gaps are available only to AI drafts with simultaneous cues")
        if self.speech_rate_min > self.speech_rate_max or self.gap_min > self.gap_max:
            raise ValueError("minimum must not exceed maximum")
        if unsupported := set(self.allowed_emojis) - deps.IRODORI_EMOJIS:
            raise ValueError(f"allowed_emojis contains unsupported emoji: {', '.join(sorted(unsupported))}")
        return self


class DraftDirectionRequest(AiDirectionRequest):
    """The performance pass of an AI draft: the casts' own tag kinds decide, not job-level items."""

    requires_job_tag_item: ClassVar[bool] = False


class AiJobRequest(StrictRequestModel):
    """One asynchronous AI job contract for drafting and directing."""

    requires_job_tag_item: ClassVar[bool] = True

    mode: Literal["draft", "direction"]
    base_url: str = Field(default="", max_length=400)
    model: str = Field(default="", max_length=160)
    api_key: str = Field(default="", max_length=500)
    provider: str = Field(default="openai", pattern=LLM_PROVIDER_PATTERN)

    # Draft-only inputs.
    character_ids: list[str] = Field(default_factory=list, max_length=8)
    target_minutes: float = Field(default=1, ge=1, le=60)
    theme: str = Field(default="", max_length=4000)
    # Draft uses a numeric default; direction accepts the legacy boolean field.
    speech_rate: bool | float = 1.2
    line_gap: float = Field(default=0.7, ge=0, le=9999)
    emoji_expressions: bool = False
    tag_expressions: bool = False
    sound_tags: bool = False
    scope_tags: bool = False
    expression_control: Literal["emoji", "tags"] = "emoji"
    filler_richness: bool = False
    simultaneous_cues: bool = False
    overlapping_speech: bool | None = None
    cast_settings: dict[str, DraftCastSettings] = Field(default_factory=dict)
    performance_speech_rate_min: float = Field(default=DEFAULT_AI_SPEECH_RATE_MIN, ge=STORED_SPEECH_RATE_MIN, le=STORED_SPEECH_RATE_MAX)
    performance_speech_rate_max: float = Field(default=DEFAULT_AI_SPEECH_RATE_MAX, ge=STORED_SPEECH_RATE_MIN, le=STORED_SPEECH_RATE_MAX)
    performance_gap_min: float = Field(default=-2.0, ge=-30, le=9999)
    performance_gap_max: float = Field(default=5, ge=0, le=9999)

    # Direction-only inputs.
    line_ids: list[str] = Field(default_factory=list, max_length=500)
    # This is also the draft's emoji preference; its meaning is mode-specific.
    emoji_expressions: bool = False
    direction_speech_rate: bool | None = None
    gap_seconds: bool = True
    stage_direction: bool = True
    remove_emoji_expressions: bool = False
    remove_tag_expressions: bool = False
    remove_sound_tags: bool = False
    remove_scope_tags: bool = False
    remove_speech_rate: bool = False
    remove_gap_seconds: bool = False
    remove_stage_direction: bool = False
    overwrite_existing: bool = False
    allowed_emojis: list[str] = Field(default_factory=list, max_length=45)
    speech_rate_min: float = Field(default=DEFAULT_AI_SPEECH_RATE_MIN, ge=STORED_SPEECH_RATE_MIN, le=STORED_SPEECH_RATE_MAX)
    speech_rate_max: float = Field(default=DEFAULT_AI_SPEECH_RATE_MAX, ge=STORED_SPEECH_RATE_MIN, le=STORED_SPEECH_RATE_MAX)
    gap_min: float = Field(default=0, ge=0, le=9999)
    gap_max: float = Field(default=5, ge=0, le=9999)

    @model_validator(mode="after")
    def validate_job(self) -> "AiJobRequest":
        if self.mode == "draft":
            if isinstance(self.speech_rate, bool):
                raise ValueError("draft speech_rate must be numeric")
            DraftRequest.model_validate(self.model_dump(include=set(DraftRequest.model_fields)))
        else:
            values = self.model_dump(include=set(AiDirectionRequest.model_fields))
            if self.direction_speech_rate is not None:
                values["speech_rate"] = self.direction_speech_rate
            AiDirectionRequest.model_validate(values)
        return self

    def draft_request(self) -> DraftRequest:
        return DraftRequest.model_validate(self.model_dump(include=set(DraftRequest.model_fields)))

    def direction_request(self) -> AiDirectionRequest:
        values = self.model_dump(include=set(AiDirectionRequest.model_fields))
        if self.direction_speech_rate is not None:
            values["speech_rate"] = self.direction_speech_rate
        return AiDirectionRequest.model_validate(values)


deps.register(__name__, ["AiDirectionRequest", "AiJobRequest", "DraftCastSettings", "DraftDirectionRequest", "DraftRequest"])
