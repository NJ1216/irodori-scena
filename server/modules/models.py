from __future__ import annotations

from typing import Any, Literal

from server.app_deps import Field
from pydantic import model_validator
from server.modules.ai_job_models import AiDirectionRequest, AiJobRequest, DraftCastSettings, DraftRequest  # noqa: F401
from server.modules.image_prompt_models import ImagePromptPreferences
from server.modules.request_model import LLM_PROVIDER_PATTERN, StrictRequestModel
from server.modules.speech_rate_range import STORED_SPEECH_RATE_MAX, STORED_SPEECH_RATE_MIN
from server.modules.lora_reference import LoraReference
from server.modules.lora_mix import LoraMix
from server.registry import deps
from server.modules.voice_design import COMBINED_KEYWORDS_MAX, LEGACY_KEYWORDS_MAX, CandidateRequest, VoiceDesignModel, VoiceDesignSuggestionRequest, voice_design_keywords  # noqa: F401


class ImportVoiceDesignReferenceRequest(StrictRequestModel):
    audio_base64: str = Field(min_length=16, max_length=34952536)
    kind: Literal["baseline", "emotion"] = "baseline"
    emotion: Literal["normal", "joy", "anger", "sorrow", "delight"] | None = None
    reference_candidate_id: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def validate_voice_design_phase(self) -> "ImportVoiceDesignReferenceRequest":
        if self.kind == "emotion" and (self.emotion is None or not self.reference_candidate_id):
            raise ValueError("Emotion references require an emotion and selected baseline candidate.")
        if self.kind == "baseline" and (self.emotion is not None or self.reference_candidate_id is not None):
            raise ValueError("Baseline references cannot have an emotion or reference candidate.")
        return self


class AcceptCandidateRequest(StrictRequestModel):
    candidate_id: str
    name: str = Field(min_length=1, max_length=80)
    profile: str = Field(default="", max_length=2000)


class SaveVoiceDesignRequest(StrictRequestModel):
    baseline_candidate_id: str = Field(min_length=1, max_length=120)
    emotion_candidate_ids: dict[Literal["normal", "joy", "anger", "sorrow", "delight"], str] = Field(default_factory=dict)
    name: str = Field(min_length=1, max_length=80)
    profile: str = Field(default="", max_length=2000)
    # The client sends the combined caption of the design; the server rebuilds it from the design when present.
    voice_keywords: str = Field(default="", max_length=COMBINED_KEYWORDS_MAX)
    voice_design: VoiceDesignModel | None = None
    character_id: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def validate_emotion_candidates(self) -> "SaveVoiceDesignRequest":
        if self.voice_design is None and len(self.voice_keywords) > LEGACY_KEYWORDS_MAX:
            raise ValueError(f"voice_keywords must be at most {LEGACY_KEYWORDS_MAX} characters without a voice design.")
        if not self.voice_keywords.strip() and (self.voice_design is None or not voice_design_keywords(self.voice_design.model_dump())):
            raise ValueError("VoiceDesign requires voice_keywords or at least one structured field.")
        required = {"normal", "joy", "anger", "sorrow", "delight"}
        if self.emotion_candidate_ids and (set(self.emotion_candidate_ids) != required or not all(self.emotion_candidate_ids.values())):
            raise ValueError("VoiceDesign emotion references require one candidate for each emotion.")
        return self


class ImportReferenceRequest(StrictRequestModel):
    name: str = Field(min_length=1, max_length=80)
    profile: str = Field(default="", max_length=2000)
    audio_base64: str = Field(min_length=16, max_length=34952536)


class UpdateReferenceRequest(StrictRequestModel):
    audio_base64: str = Field(min_length=16, max_length=34952536)


class ApplyCandidateReferenceRequest(StrictRequestModel):
    candidate_id: str = Field(min_length=1, max_length=120)


class UpdateCharacterRequest(StrictRequestModel):
    lora: LoraReference | None = None
    loraMix: LoraMix | None = None
    name: str = Field(min_length=1, max_length=80)
    profile: str = Field(default="", max_length=2000)
    # A designed voice stores the server-built caption (up to the combined limit) and the editor sends it back unchanged.
    voice_keywords: str = Field(default="", max_length=COMBINED_KEYWORDS_MAX)
    profile_details: dict[str, Any] | None = None
    image_prompt: str | None = Field(default=None, max_length=12000)
    image_prompt_preferences: ImagePromptPreferences | None = None


class UpdateCharacterAvatarRequest(StrictRequestModel):
    original_image_base64: str = Field(min_length=32, max_length=12000000)
    thumbnail_image_base64: str = Field(min_length=32, max_length=1200000)


class LineAssistantRequest(StrictRequestModel):
    base_url: str = Field(default="", max_length=400)
    model: str = Field(default="", max_length=160)
    api_key: str = Field(default="", max_length=500)
    provider: str = Field(default="openai", pattern=LLM_PROVIDER_PATTERN)
    scene_id: str = Field(min_length=1, max_length=120)
    before_line_id: str = Field(default="", max_length=120)
    character_id: str = Field(min_length=1, max_length=120)
    instruction: str = Field(min_length=2, max_length=3000)
    line_count: int = Field(default=1, ge=1, le=10)
    speech_rate: float = Field(default=1.2, ge=STORED_SPEECH_RATE_MIN, le=STORED_SPEECH_RATE_MAX)
    line_gap: float = Field(default=0.7, ge=0, le=9999)
    emoji_expressions: bool = False
    tag_expressions: bool = False
    expression_control: Literal["emoji", "tags"] = "emoji"
    filler_richness: bool = False


class ThemeSuggestionRequest(StrictRequestModel):
    base_url: str = Field(default="", max_length=400)
    model: str = Field(default="", max_length=160)
    api_key: str = Field(default="", max_length=500)
    provider: str = Field(default="openai", pattern=LLM_PROVIDER_PATTERN)
    theme: str = Field(default="", max_length=4000)
    target_minutes: float = Field(default=3, ge=1, le=60)
    character_ids: list[str] = Field(min_length=1, max_length=8)
    cast_settings: dict[str, DraftCastSettings] = Field(default_factory=dict)
    expression_control: Literal["emoji", "tags"] = "emoji"


class CharacterProfileSuggestionRequest(StrictRequestModel):
    base_url: str = Field(default="", max_length=400)
    model: str = Field(default="", max_length=160)
    api_key: str = Field(default="", max_length=500)
    provider: str = Field(default="openai", pattern=LLM_PROVIDER_PATTERN)
    mode: Literal["fill_missing", "replace_details"] = "fill_missing"
    scope: Literal["all", "profile", "relations"] = "all"
    name: str = Field(default="", max_length=80)
    profile: str = Field(default="", max_length=2000)
    profile_details: dict[str, Any] = Field(default_factory=dict)
    idea: str = Field(default="", max_length=2000)
    other_casts: list[dict[str, Any]] = Field(default_factory=list, max_length=100)


class ImagePromptSuggestionRequest(ImagePromptPreferences):
    base_url: str = Field(default="", max_length=400)
    model: str = Field(default="", max_length=160)
    api_key: str = Field(default="", max_length=500)
    provider: str = Field(default="openai", pattern=LLM_PROVIDER_PATTERN)
    name: str = Field(default="", max_length=80)
    profile: str = Field(default="", max_length=2000)
    profile_details: dict[str, Any] = Field(default_factory=dict)


class ModelListRequest(StrictRequestModel):
    base_url: str = Field(min_length=8, max_length=400)
    api_key: str = Field(default="", max_length=500)
    provider: str = Field(default="openai", pattern=LLM_PROVIDER_PATTERN)


class ProjectPatch(StrictRequestModel):
    base_revision: int = Field(alias="baseRevision", ge=0)
    changes: dict[str, Any]


class CharacterOrderRequest(StrictRequestModel):
    base_revision: int = Field(alias="baseRevision", ge=0)
    character_ids: list[str] = Field(alias="characterIds", max_length=200)


class GlobalCastUpdatesRequest(StrictRequestModel):
    character_ids: list[str] = Field(min_length=1, max_length=200)


class ScriptImportLine(StrictRequestModel):
    character_id: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=10000)


class ScriptImportRequest(StrictRequestModel):
    lines: list[ScriptImportLine] = Field(min_length=1, max_length=2000)


class GenerateLineRequest(StrictRequestModel):
    quality: str = Field(default="fast", pattern="^(turbo|fast|quality)$")
    mode: Literal["append", "replace"] = "append"
    interruptible: bool = False
    targetTakeId: str | None = None
    seed: int | None = Field(default=None, ge=0, lt=2_000_000_000)


class CancelAutoRenderRequest(StrictRequestModel):
    lineId: str | None = None


class ManualPronunciationEntryRequest(StrictRequestModel):
    term: str = Field(min_length=1, max_length=160)
    reading: str = Field(default="", max_length=160)


class CastPronunciationReadingRequest(StrictRequestModel):
    reading: str = Field(default="", max_length=160)


class PronunciationLockRequest(StrictRequestModel):
    locked: bool


class CastPronunciationEntryRequest(StrictRequestModel):
    character_id: str = Field(min_length=1, max_length=120)
    term: str = Field(min_length=1, max_length=160)
    reading: str = Field(default="", max_length=160)


class PronunciationChangeRequest(StrictRequestModel):
    operation: Literal[
        "add-manual",
        "update-manual",
        "delete-manual",
        "add-cast",
        "update-cast",
        "delete-cast",
        "suggest-manual",
        "suggest-cast",
        "toggle-scope",
    ]
    entry_id: str = Field(default="", max_length=120)
    character_id: str = Field(default="", max_length=120)
    term: str = Field(default="", max_length=160)
    reading: str = Field(default="", max_length=160)
    scope: Literal["global", "project"] = "global"
    scopes: list[Literal["global", "project"]] | None = None
    enabled: bool = True
    replace_conflict: bool = False
    global_id: str = Field(default="", max_length=120)
    project_id: str = Field(default="", max_length=120)
    locked: bool | None = None


class WorkspaceRequest(StrictRequestModel):
    path: str = Field(min_length=1, max_length=8000)


class AddCueMemberRequest(StrictRequestModel):
    character_id: str = Field(min_length=1, max_length=120)


class ChangeLineCharacterRequest(StrictRequestModel):
    character_id: str = Field(min_length=1, max_length=120)


class CastSwitchMapping(StrictRequestModel):
    from_character_id: str = Field(min_length=1, max_length=120)
    to_character_id: str = Field(min_length=1, max_length=120)


class BulkSwitchCharactersRequest(StrictRequestModel):
    mappings: list[CastSwitchMapping] = Field(min_length=1, max_length=200)


deps.register(
    __name__,
    [
        "AcceptCandidateRequest",
        "AddCueMemberRequest",
        "ApplyCandidateReferenceRequest",
        "BulkSwitchCharactersRequest",
        "CastSwitchMapping",
        "CandidateRequest",
        "SaveVoiceDesignRequest",
        "ChangeLineCharacterRequest",
        "CharacterOrderRequest",
        "CharacterProfileSuggestionRequest",
        "GenerateLineRequest",
        "CancelAutoRenderRequest",
        "GlobalCastUpdatesRequest",
        "ImportVoiceDesignReferenceRequest",
        "ImagePromptSuggestionRequest",
        "ImportReferenceRequest",
        "LineAssistantRequest",
        "ManualPronunciationEntryRequest",
        "PronunciationChangeRequest",
        "CastPronunciationReadingRequest",
        "CastPronunciationEntryRequest",
        "PronunciationLockRequest",
        "ModelListRequest",
        "ProjectPatch",
        "ScriptImportLine",
        "ScriptImportRequest",
        "ThemeSuggestionRequest",
        "UpdateCharacterAvatarRequest",
        "UpdateCharacterRequest",
        "UpdateReferenceRequest",
        "VoiceDesignSuggestionRequest",
        "WorkspaceRequest",
    ],
)
