"""Fixed inputs, routes and statistics for `validate_v5_adapter.py`.

The routes use SCENA's own v5 request mapping (`irodori_v5_worker.build_sampling_kwargs`)
with the quality presets SCENA sends: Turbo = Sway 8, Fast = Sway 16, Quality = Linear 40.
"""

from __future__ import annotations

import fnmatch
import math
import re
import statistics
from dataclasses import dataclass
from typing import Any

SEED = 19451217
# 1 / speech rate 1.2, as `server.modules.inference.synthesis_request` sends by default.
DURATION_SCALE = round(1 / 1.2, 4)
CFG = {"text": 3.0, "speaker": 5.0, "voice": 3.0, "style": 5.0, "tag": 5.0}
PRESETS = {"sway8": ("sway", 8), "sway16": ("sway", 16), "linear40": ("linear", 40)}
# About 2 s, 6 s and 15 s of speech, with English tags as v5 reads them.
LINES = {
    "short": "<laugh>ふふ、本当にそう思う？",
    "medium": "[sigh] 今日は朝からずっと雨で、なんだか気持ちまで沈んでしまいそうです。でも、あなたの声を聞いたら少し元気が出ました。",
    "long": (
        "<whisper>ねえ、聞いて。</whisper>昨日の帰り道、駅前の古い本屋さんに寄ったら、ずっと探していた絵本が"
        "棚の一番上にあったの。<laugh>思わず声が出ちゃって、店員さんに笑われちゃった。でも、それくらい嬉しかったんだ。"
        "今度一緒に行こうよ。きっとあなたの好きな本も見つかると思うから。"
    ),
}
STYLE_CAPTION = "落ち着いて自然に話す。"
VOICE_CAPTION = "二十代の女性の、やわらかく明るい声。"
CONDITIONS = ("style", "voice", "reference")
_TAG = re.compile(r"\[[^\[\]]*\]|<[^<>]*>")


@dataclass(frozen=True)
class Route:
    id: str
    request: dict[str, Any]


def untagged(text: str) -> str:
    return _TAG.sub("", text)


def scena_request(text: str, *, schedule: str, steps: int, candidates: int, style: str | None = None,
                  voice: str | None = None, reference: str | None = None) -> dict[str, Any]:
    """The worker request SCENA sends for one line (see `server.modules.v5_synthesis_request`)."""
    return {"operation": "synthesize", "text": text, "styleCaption": style, "voiceCaption": voice, "output": None,
            "seed": SEED, "refWav": reference, "steps": steps, "durationScale": DURATION_SCALE, "seconds": None,
            "numCandidates": candidates, "loraAdapter": None, "cfg": dict(CFG), "schedule": schedule}


def routes(reference: str | None, patterns: list[str] | None = None) -> list[Route]:
    """(i) style only, (ii) voice + style + tags, (iii) reference + style + tags; two candidates for (i) Sway 16."""
    result = []
    for condition in CONDITIONS:
        if condition == "reference" and not reference:
            continue
        for preset, (schedule, steps) in PRESETS.items():
            for line, text in LINES.items():
                counts = (1, 2) if condition == "style" and preset == "sway16" else (1,)
                for count in counts:
                    request = scena_request(
                        untagged(text) if condition == "style" else text, schedule=schedule, steps=steps,
                        candidates=count, style=STYLE_CAPTION, voice=VOICE_CAPTION if condition == "voice" else None,
                        reference=reference if condition == "reference" else None,
                    )
                    result.append(Route(f"{condition}-{preset}-{line}-c{count}", request))
    if patterns:
        result = [route for route in result if any(fnmatch.fnmatch(route.id, pattern) for pattern in patterns)]
    return result


def percentile95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def gain(eager: float, candidate: float) -> float:
    return round((eager - candidate) / eager * 100, 2) if eager > 0 else 0.0


def drift(values: list[float]) -> float:
    """Median of the second half of the eager series against the first half, in percent."""
    if len(values) < 2:
        return 0.0
    half = len(values) // 2
    first, second = statistics.median(values[:half]), statistics.median(values[half:])
    return round((second - first) / first * 100, 2) if first > 0 else 0.0


def summarize(eager: list[float], candidate: list[float]) -> dict[str, Any]:
    eager_median, candidate_median = statistics.median(eager), statistics.median(candidate)
    eager_p95, candidate_p95 = percentile95(eager), percentile95(candidate)
    return {
        "eagerMedianMs": round(eager_median * 1000, 1), "eagerP95Ms": round(eager_p95 * 1000, 1),
        "candidateMedianMs": round(candidate_median * 1000, 1), "candidateP95Ms": round(candidate_p95 * 1000, 1),
        "medianGainPct": gain(eager_median, candidate_median), "p95GainPct": gain(eager_p95, candidate_p95),
        "eagerDriftPct": drift(eager),
    }


def stage_means(samples: list[list[tuple[str, float]]]) -> dict[str, float]:
    totals: dict[str, list[float]] = {}
    for timings in samples:
        for name, seconds in timings:
            totals.setdefault(name, []).append(seconds * 1000)
    return {name: round(statistics.fmean(values), 1) for name, values in totals.items()}


def passes_gate(route: dict[str, Any]) -> bool:
    """A run that fell back to upstream eager is a failure of the route, whatever its audio."""
    return (bool(route.get("bitIdentical")) and not route.get("fallbackRuns")
            and route.get("medianGainPct", 0) >= 5 and route.get("p95GainPct", -1) >= 0)


def table(results: list[dict[str, Any]]) -> str:
    header = f"{'set':<14} {'route':<30} {'eager med/p95 ms':>18} {'cand med/p95 ms':>18} {'gain%':>7} {'p95%':>7} {'same':>5} {'drift%':>7} {'gate':>5}"
    lines = [header, "-" * len(header)]
    for result in results:
        label = "+".join(result["candidates"]) or "-"
        for route in result["routes"]:
            if route.get("notApplicable"):
                lines.append(f"{label:<14} {route['route']:<30} not applicable: {route.get('fallbackReason')}")
                continue
            if "eagerMedianMs" not in route:
                lines.append(f"{label:<14} {route['route']:<30} FAIL fallback to eager: {route.get('fallbackReason')}")
                continue
            fallback = f" FAIL {route['fallbackRuns']} fallback(s): {route['fallbackReason']}" if route.get("fallbackRuns") else ""
            lines.append(
                f"{label:<14} {route['route']:<30} {route['eagerMedianMs']:>8}/{route['eagerP95Ms']:<9} "
                f"{route['candidateMedianMs']:>8}/{route['candidateP95Ms']:<9} {route['medianGainPct']:>7} "
                f"{route['p95GainPct']:>7} {'yes' if route['bitIdentical'] else 'NO':>5} {route['eagerDriftPct']:>7} "
                f"{'pass' if passes_gate(route) else 'fail':>5}{fallback}"
            )
    return "\n".join(lines)
