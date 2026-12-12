"""Decide, per generation, what a Voice Design candidate request sends to the model."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from fastapi import HTTPException

from server.modules.annotation_filter import text_for_model
from server.modules.speech_rate_range import clamp_speech_rate
from server.modules.voice_design import inference_caption, style_caption_keywords, voice_caption_keywords
from server.registry import deps

# Hidden style captions of v5 emotion candidates: the baseline WAV carries the speaker, these carry the delivery.
EMOTION_STYLE_CAPTIONS: dict[str, str] = {
    "normal": "落ち着いた、自然な話し方。",
    "joy": "嬉しそうに、明るく弾んだ話し方。",
    "anger": "怒りを込めた、強い口調。",
    "sorrow": "悲しげに沈んだ、静かな話し方。",
    "delight": "楽しそうに、軽やかで朗らかな話し方。",
}


# Default guidance of v5 emotion candidates (upstream: a reference pulls towards its own delivery, so the speaker
# scale is lowered and the tag and style scales raised). The step-3 sliders start here; text keeps the baseline's.
EMOTION_GUIDANCE: dict[str, float] = {"voiceCfg": 3.0, "tagCfg": 6.0, "styleCfg": 6.0}


@dataclass(frozen=True)
class CandidateInputs:
    text: str
    caption: str | None
    caption_role: Literal["voice", "style"] | None
    reference: Path | None
    speech_rate: float
    cfg: dict[str, float]
    style_caption: str | None = None  # v5 baseline: the delivery caption sent beside the voice caption


def _baseline_reference(request: Any, project: dict[str, Any]) -> tuple[Path, dict[str, Any]]:
    baseline = next(
        (item for item in project.get("candidates", []) if item.get("id") == request.reference_candidate_id), None
    )
    if baseline is None or baseline.get("kind", "baseline") != "baseline":
        raise HTTPException(status_code=422, detail="先に選択した基準ボイスが必要です。")
    reference = Path(str(baseline.get("file", ""))).resolve()
    if not reference.is_file():
        raise HTTPException(status_code=404, detail="選択した基準ボイスのWAVが見つかりません。")
    return reference, baseline


def candidate_inputs(
    request: Any, project: dict[str, Any], capabilities: dict[str, Any], keywords: str
) -> CandidateInputs:
    """Inputs of one candidate generation, from the model selected now."""
    is_v5 = capabilities.get("captionKind") == "voice+style"
    emotion = request.kind == "emotion"
    reference, baseline = _baseline_reference(request, project) if emotion else (None, {})
    # The candidate records the 話速 it was generated with: inside the engine's range (speech_rate_range.py).
    speech_rate = clamp_speech_rate(baseline.get("speechRate", 1.0) if emotion else request.speech_rate, 1.0, v5=is_v5)
    text_cfg = float(baseline.get("textCfg", request.text_cfg)) if emotion else request.text_cfg
    voice_cfg = request.voice_cfg
    if emotion:
        stored = request.emotion_voice_cfg if request.emotion_voice_cfg is not None else baseline.get("voiceCfg", request.voice_cfg)
        voice_cfg = float(stored)
    control = str(capabilities.get("expressionControl") or "emoji")
    text = text_for_model(deps.apply_pronunciation_dictionary(request.sample_text.strip(), ""), control)
    runtime_cfg = capabilities.get("supportsRuntimeCfg", True)
    if not is_v5:
        caption_cfg = float(baseline.get("captionCfg", request.caption_cfg)) if emotion else request.caption_cfg
        cfg = {"textCfg": text_cfg, "voiceCfg": voice_cfg, "captionCfg": caption_cfg} if runtime_cfg else {}
        return CandidateInputs(text, inference_caption(keywords), None, reference, speech_rate, cfg)
    if emotion:
        cfg = _emotion_guidance(request, text_cfg) if runtime_cfg else {}
        return CandidateInputs(text, EMOTION_STYLE_CAPTIONS[request.emotion], "style", reference, speech_rate, cfg)
    cfg = {"textCfg": text_cfg, "voiceCfg": voice_cfg, "voiceCaptionCfg": request.caption_cfg} if runtime_cfg else {}
    if runtime_cfg:
        cfg.update({key: value for key, value in (("styleCfg", request.style_cfg), ("tagCfg", request.tag_cfg)) if value is not None})
    design = request.voice_design.model_dump() if request.voice_design else None
    voice = voice_caption_keywords(design) if design else keywords
    style = style_caption_keywords(design) if design else ""
    return CandidateInputs(text, inference_caption(voice), "voice", None, speech_rate, cfg, style or None)


def _emotion_guidance(request: Any, text_cfg: float) -> dict[str, float]:
    """v5 emotion scales from the step-3 sliders; an absent one keeps the former fixed value."""
    chosen = {"voiceCfg": request.emotion_voice_cfg, "styleCfg": request.style_cfg, "tagCfg": request.tag_cfg}
    return {"textCfg": text_cfg, **{key: EMOTION_GUIDANCE[key] if value is None else float(value) for key, value in chosen.items()}}
