import scena_test_isolation  # noqa: F401

import copy
import unittest

from server.modules import tts_catalog as cat

V4_LOCK = "8175adbb9ad7ae77d1f048344343a63876e57c333b659314bcc054230b5b3e6c"


class V5CatalogTest(unittest.TestCase):
    def setUp(self):
        self.catalog = cat.tts_catalog()
        self.engines = {item["id"]: item for item in self.catalog["engines"]}
        self.models = {item["id"]: item for item in self.catalog["models"]}

    def test_v5_engine_and_model_in_catalog(self):
        self.assertEqual(cat.V5_ENGINE_COMMIT, "2cb61fbec0594815809cb59ed01487b1c7157060")
        self.assertEqual(cat.V5_MODEL_REPO, "Aratako/Irodori-TTS-v5-Small")
        self.assertEqual(cat.V5_MODEL_REVISION, "c3d7e80b0a139367c55c366b1b66106fed10ba06")
        engine = self.engines[cat.V5_ENGINE_ID]
        self.assertEqual(engine["displayName"], "Irodori-TTS v5 対応版")
        self.assertEqual(engine["commit"], cat.V5_ENGINE_COMMIT)
        self.assertEqual(engine["pythonVersion"], "3.12")
        self.assertEqual(engine["archiveSha256"], "cdf298d90fce63a2434de470ceafc3aff0f57581137af6dab1a7dd6d4f46e83f")
        self.assertEqual(engine["dependencyLockSha256"], "692305ad57d51436666c69d7d337d7c79cf840d60910cb2f8a6632b23030c0eb")
        self.assertEqual(engine["optimizationProfile"], "upstream-eager")
        model = self.models[f"{cat.V5_MODEL_REPO}@{cat.V5_MODEL_REVISION}"]
        self.assertEqual(model["supportedEngineIds"], [cat.V5_ENGINE_ID])
        self.assertEqual(engine["supportedModelIds"], [model["id"]])
        self.assertEqual(model["generation"], "v5")
        self.assertEqual(model["modelSha256"], "2f586748437a555f8d319b4c9b80c17563a50542715a6565ac351022c35ba718")
        self.assertEqual(model["sizeBytes"], 4747968826)
        for key, value in (("referenceVoice", True), ("voiceDesign", True), ("combinedReferenceCaption", True), ("legacy", False),
                           ("flowParameterization", "rf_velocity"), ("fixedSteps", None), ("supportsRuntimeCfg", True),
                           ("supportsQualityPresets", True), ("recommendedOrder", 8)):
            self.assertEqual(model[key], value, key)
        self.assertEqual(model["tokenizerRepo"], cat.V5_MODEL_REPO)
        self.assertEqual(model["tokenizerRevision"], cat.V5_MODEL_REVISION)
        # FP32 everywhere plus the Windows-only torchao formats (visible on win32 only).
        self.assertEqual([variant["id"] for variant in model["variants"] if variant["backend"] == "pytorch"],
                         ["pytorch-fp32", "pytorch-w8a16", "pytorch-w8a8", "pytorch-w4a16", "pytorch-fp8-weight-only", "pytorch-fp8-dynamic"])
        self.assertTrue(all(variant["supportedOs"] == ["windows" if variant["backend"] == "pytorch" else "macos"] for variant in model["variants"][1:]))
        gib = 1024 ** 3
        self.assertEqual(cat.VERIFIED_VRAM_REQUIREMENTS[cat.V5_MODEL_REVISION], 10 * gib)
        self.assertEqual(cat.VERIFIED_VRAM_REQUIREMENTS[cat.QUANTIZED_REPOS[cat.V5_MODEL_REPO]["revision"]], int(6.5 * gib))

    def test_v5_download_allow_list_matches_the_cached_snapshot_files(self):
        expected = ["model.safetensors", "tokenizer/tokenizer.json", "tokenizer/tokenizer_config.json"]
        model = self.models[f"{cat.V5_MODEL_REPO}@{cat.V5_MODEL_REVISION}"]
        self.assertEqual(model["downloadFiles"], expected)
        self.assertEqual(model["variants"][0]["downloadFiles"], expected)
        self.assertIsNone(self.models[f"Aratako/Irodori-TTS-v4.1-Small@{next(m['revision'] for m in self.models.values() if m['repo'] == 'Aratako/Irodori-TTS-v4.1-Small')}"].get("downloadFiles"))

    def test_v41_engine_still_python_310(self):
        for engine_id in (cat.ENGINE_ID, cat.MEANFLOW_ENGINE_ID):
            self.assertEqual(self.engines[engine_id]["pythonVersion"], "3.10")
            self.assertEqual(self.engines[engine_id]["dependencyLockSha256"], V4_LOCK)
        self.assertEqual(len(self.engines), 3)
        self.assertEqual(len(self.models), 8)
        self.assertEqual(self.engines[cat.ENGINE_ID]["commit"], cat.ENGINE_COMMIT)
        self.assertNotIn(cat.V5_MODEL_REVISION, [m["revision"] for m in self.models.values() if m["generation"] != "v5"])

    def test_only_v5_declares_hash_pinned_wheel_overrides(self):
        for engine_id in (cat.ENGINE_ID, cat.MEANFLOW_ENGINE_ID):
            self.assertNotIn("wheelOverrides", self.engines[engine_id])
        override, = self.engines[cat.V5_ENGINE_ID]["wheelOverrides"]
        self.assertEqual((override["package"], override["version"], len(override["sha256"])), ("sentencepiece", "0.2.3", 5))

    def test_malformed_wheel_overrides_are_rejected(self):
        good = self.engines[cat.V5_ENGINE_ID]["wheelOverrides"][0]
        for bad in ("x", [], [{"package": "sentencepiece", "version": "0.2.3", "sha256": ["abc"]}],
                    [{"package": "--index-url", "version": "1", "sha256": good["sha256"]}],
                    [{"package": "a", "version": "1 --hash", "sha256": good["sha256"]}], [good, good]):
            catalog = copy.deepcopy(self.catalog)
            next(e for e in catalog["engines"] if e["id"] == cat.V5_ENGINE_ID)["wheelOverrides"] = bad
            with self.assertRaises(ValueError, msg=str(bad)):
                cat.validate_tts_catalog(catalog, signature_verified=True)

    def test_catalog_validates(self):
        self.assertIs(cat.validate_tts_catalog(self.catalog, signature_verified=True), self.catalog)

    def test_v5_is_never_recommended_first(self):
        order = {m["id"]: m["recommendedOrder"] for m in self.catalog["models"]}
        v5 = order[f"{cat.V5_MODEL_REPO}@{cat.V5_MODEL_REVISION}"]
        self.assertEqual(v5, max(order.values()))
        self.assertEqual(len(set(order.values())), len(order))

    def test_v5_capability_fields_in_catalog(self):
        model = self.models[f"{cat.V5_MODEL_REPO}@{cat.V5_MODEL_REVISION}"]
        self.assertEqual({key: model[key] for key in ("expressionControl", "captionKind", "cfgScales", "speechRateRange")}, cat.capability_fields("v5", True))
        self.assertEqual(model["expressionControl"], "tags")


if __name__ == "__main__":
    unittest.main()
