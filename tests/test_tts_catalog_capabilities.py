from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest

from server.modules.tts_catalog import CAPABILITY_KEYS, TOKENIZER_FROM_MODEL_GENERATIONS, capability_fields, tts_catalog
from server.modules.tts_registry import model_capabilities_for_selection


def _scales(item: dict) -> list[tuple[str, float]]:
    return [(scale["key"], scale["default"]) for scale in item["cfgScales"]]


def _selection(item: dict) -> dict:
    return {"model": {"repo": item["repo"], "revision": item["revision"]}}


class CatalogCapabilityTests(unittest.TestCase):
    def test_every_model_spec_exposes_capability_fields(self) -> None:
        self.assertEqual(len(CAPABILITY_KEYS), 14)
        for item in tts_catalog()["models"]:
            for key in CAPABILITY_KEYS:
                self.assertIn(key, item, f"{item['id']} lacks {key}")

    def test_v4_family_cfg_scales_match_current_defaults(self) -> None:
        item = next(entry for entry in tts_catalog()["models"] if entry["generation"] == "v4.1" and entry["supportsRuntimeCfg"])
        self.assertEqual(_scales(item), [("textCfg", 3.0), ("voiceCfg", 5.0), ("captionCfg", 3.0)])
        self.assertEqual(item["expressionControl"], "emoji")
        self.assertEqual(item["captionKind"], "single")
        self.assertTrue(all(scale["scope"] == "line" for scale in item["cfgScales"]))

    def test_meanflow_has_no_cfg_scales(self) -> None:
        items = [entry for entry in tts_catalog()["models"] if entry["flowParameterization"] == "meanflow"]
        self.assertTrue(items)
        for item in items:
            self.assertEqual(item["cfgScales"], [])

    def test_v5_capability_fields(self) -> None:
        fields = capability_fields("v5", True)
        self.assertEqual(fields["expressionControl"], "tags")
        self.assertEqual(fields["captionKind"], "voice+style")
        self.assertEqual(
            [(s["key"], s["default"], s["scope"]) for s in fields["cfgScales"]],
            [("textCfg", 3.0, "line"), ("voiceCfg", 5.0, "line"), ("styleCfg", 5.0, "line"), ("tagCfg", 5.0, "line"), ("voiceCaptionCfg", 3.0, "voiceDesign")],
        )
        self.assertEqual(capability_fields("v5", False)["cfgScales"], [])

    def test_v5_generation_uses_model_tokenizer(self) -> None:
        self.assertIn("v5", TOKENIZER_FROM_MODEL_GENERATIONS)
        self.assertNotIn("v3", TOKENIZER_FROM_MODEL_GENERATIONS)
        self.assertTrue({"v4", "v4.1", "v4.1-mf"} <= TOKENIZER_FROM_MODEL_GENERATIONS)

    def test_registry_returns_exactly_capability_keys(self) -> None:
        item = tts_catalog()["models"][0]
        capabilities = model_capabilities_for_selection(_selection(item))
        self.assertEqual(set(capabilities), set(CAPABILITY_KEYS))


if __name__ == "__main__":
    unittest.main()
