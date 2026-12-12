"""The v5 worker request: separate style/voice captions and five guidance scales."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

V5_CFG_KEYS = {"textCfg": "text", "voiceCfg": "speaker", "voiceCaptionCfg": "voice", "styleCfg": "style", "tagCfg": "tag"}

# Upstream defaults, used when the capabilities carry no scale list or lack a key.
V5_CFG_FALLBACKS = {"textCfg": 3.0, "voiceCfg": 5.0, "voiceCaptionCfg": 3.0, "styleCfg": 5.0, "tagCfg": 5.0}


def v5_request(*, text, caption, output, seed, ref_wav, quality, settings, steps, duration_scale, seconds,
               num_candidates, capabilities, caption_role, style_caption=None, operation="synthesize") -> dict[str, Any]:
    """The v5 request: separate style/voice captions and five guidance scales.

    A voice-role caption may come with a style caption of its own (Voice Design baseline candidates).
    """
    voice = caption_role == "voice"
    if voice and ref_wav:
        raise HTTPException(status_code=409, detail="声の指定と基準ボイスは同時に使えません。")
    defaults = {**V5_CFG_FALLBACKS, **{item["key"]: item["default"] for item in capabilities.get("cfgScales") or []}}
    cfg = {}
    for key, name in V5_CFG_KEYS.items():
        value = settings.get(key)
        cfg[name] = float(value if value is not None else defaults[key])
    return {
        "operation": operation, "text": text,
        "styleCaption": style_caption if voice else caption, "voiceCaption": caption if voice else None,
        "output": output, "seed": seed, "refWav": ref_wav, "steps": steps, "durationScale": duration_scale,
        "seconds": seconds, "numCandidates": num_candidates, "loraAdapter": None, "cfg": cfg,
        "schedule": "linear" if quality == "quality" else "sway",
    }
