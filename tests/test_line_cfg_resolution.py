from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest

from server.modules.line_cfg_resolution import resolve_effective_cfg, sampling_project_settings
from server.modules.tts_catalog import capability_fields

V5 = {**capability_fields("v5", True), "supportsRuntimeCfg": True}
V41 = {**capability_fields("v41", True), "supportsRuntimeCfg": True}
FIXED = {**capability_fields("v41-mf", False), "supportsRuntimeCfg": False}


class ResolveEffectiveCfgTests(unittest.TestCase):
    def test_tags_model_prefers_take_then_line_then_project_then_default(self) -> None:
        project = {"styleCfg": 2.0, "tagCfg": 2.5}
        self.assertEqual(resolve_effective_cfg(V5, {"styleCfg": 1.0}, {"styleCfg": 9.0}, project)["styleCfg"], 1.0)
        self.assertEqual(resolve_effective_cfg(V5, {}, {"styleCfg": 9.0}, project)["styleCfg"], 9.0)
        self.assertEqual(resolve_effective_cfg(V5, {}, {}, project)["styleCfg"], 2.0)
        self.assertEqual(resolve_effective_cfg(V5, {}, {}, {})["tagCfg"], 5.0)

    def test_v41_records_no_style_or_tag_cfg(self) -> None:
        cfg = resolve_effective_cfg(V41, {}, {"styleCfg": 1.0}, {"tagCfg": 1.0})
        self.assertEqual(set(cfg), {"textCfg", "voiceCfg", "captionCfg"})

    def test_fixed_cfg_model_gets_nothing_and_drops_project_scales(self) -> None:
        self.assertEqual(resolve_effective_cfg(FIXED, {}, {}, {}), {})
        self.assertEqual(sampling_project_settings(FIXED, {"textCfg": 1, "seed": 2}), {"seed": 2})
        self.assertEqual(sampling_project_settings(V5, {"textCfg": 1}), {"textCfg": 1})


if __name__ == "__main__":
    unittest.main()
