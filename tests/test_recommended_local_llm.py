from __future__ import annotations

import scena_test_isolation  # noqa: F401
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import server.app  # noqa: F401
from server.modules import recommended_local_llm as rec
from server.modules.huggingface_models import PINNED_REVISIONS

GIB = 1024**3


class RuleTableTests(unittest.TestCase):
    def test_windows_boundaries(self) -> None:
        cases = [
            # (ram, nvidia vram, expected)
            (16, 6, rec.LARGE),
            (64, 24, rec.LARGE),
            (15, 6, rec.SMALL),  # enough VRAM, too little RAM
            (16, 5, rec.MID),  # enough RAM, too little VRAM
            (16, None, rec.MID),  # no GPU, 16 GB
            (15, None, rec.SMALL),  # no GPU, just under 16 GB
            (32, None, rec.MID),  # AMD / Intel GPU counts as no NVIDIA
            (15, 5, rec.SMALL),
            (8, None, rec.SMALL),
            (8, 12, rec.SMALL),
            (7, None, None),
            (7, 8, None),
            (None, 8, None),
        ]
        for ram, vram, expected in cases:
            with self.subTest(ram=ram, vram=vram):
                self.assertEqual(rec.recommended_tier("win32", ram_gb=ram, nvidia_vram_gb=vram), expected)

    def test_mac_boundaries(self) -> None:
        cases = [(128, rec.TOP), (64, rec.TOP), (48, rec.TOP), (47, rec.LARGE), (36, rec.LARGE), (35, rec.SMALL), (32, rec.SMALL), (24, rec.SMALL),
                 (16, rec.SMALL), (15, None), (8, None), (None, None)]
        for ram, expected in cases:
            with self.subTest(ram=ram):
                self.assertEqual(rec.recommended_tier("darwin", ram_gb=ram), expected)

    def test_intel_mac_and_other_platforms_get_nothing(self) -> None:
        self.assertIsNone(rec.recommended_tier("darwin", ram_gb=64, apple_silicon=False))
        self.assertIsNone(rec.recommended_tier("linux", ram_gb=64, nvidia_vram_gb=24))

    def test_windows_detection_uses_installed_totals(self) -> None:
        with patch.object(rec.sys, "platform", "win32"), \
                patch.object(rec, "_installed_ram_bytes", return_value=int(15.8 * GIB)), \
                patch.object(rec, "_nvidia_vram_bytes", return_value=6 * GIB):
            hardware = rec.detect_hardware()
        self.assertEqual((hardware["ramGb"], hardware["nvidiaVramGb"], hardware["appleSilicon"]), (16, 6, False))
        self.assertEqual(rec.recommendation(hardware)["tier"], rec.LARGE)

    def test_installed_totals_round_to_whole_gb(self) -> None:
        self.assertEqual(rec._whole_gb(int(15.8 * GIB)), 16)
        self.assertEqual(rec._whole_gb(int(5.9 * GIB)), 6)
        self.assertEqual(rec._whole_gb(int(5.4 * GIB)), 5)
        self.assertIsNone(rec._whole_gb(None))
        self.assertIsNone(rec._whole_gb(0))


class CatalogPinTests(unittest.TestCase):
    def test_pins_are_complete_and_hash_shaped(self) -> None:
        self.assertEqual({(item.platform, item.tier) for item in rec.CATALOG},
                         {("win32", rec.LARGE), ("win32", rec.MID), ("win32", rec.SMALL), ("darwin", rec.TOP), ("darwin", rec.LARGE), ("darwin", rec.SMALL)})
        for item in rec.CATALOG:
            with self.subTest(repo=item.repo_id):
                self.assertRegex(item.revision, r"^[0-9a-f]{40}$")
                self.assertTrue(item.files)
                for pin in item.files:
                    self.assertRegex(pin.sha256, r"^[0-9a-f]{64}$")
                    self.assertGreater(pin.size, 0)
                self.assertGreaterEqual(item.download_bytes, sum(pin.size for pin in item.files))
                self.assertEqual(PINNED_REVISIONS[item.repo_id], item.revision)

    def test_exact_windows_and_mac_pins(self) -> None:
        large = rec.catalog_entry("win32", rec.LARGE)
        self.assertEqual((large.repo_id, large.variant, large.files[0].name, large.files[0].size),
                         ("JMingo/gemma-4-26B-A4B-it-Japanese-96e-GGUF", "gemma-4-26B-A4B-it-Japanese-96e-Q4_K_M",
                          "gemma-4-26B-A4B-it-Japanese-96e-Q4_K_M.gguf", 13129643936))
        self.assertEqual(large.revision, "f537bee04ecbcfb0c82a2e5dce616a0c6257d7bd")
        self.assertEqual(large.files[0].sha256, "0bacada0568df2946f51f1aab7c3688bc89e9d88063156536fb93874afb82c33")
        self.assertLessEqual(large.download_bytes, int(14.6 * 1e9))
        mid = rec.catalog_entry("win32", rec.MID)
        self.assertEqual((mid.repo_id, mid.revision, mid.variant, mid.display_name, mid.download_bytes),
                         ("JMingo/gemma-4-26B-A4B-it-qat-japanese-pruned-GGUF", "ef0c9db86c530bf70c531f6bbfa27447d2bf42be",
                          "gemma-4-26B-A4B-it-qat-japanese-72e-Q4_0", "Gemma 4 26B-A4B Japanese 72e", 8609829824))
        self.assertEqual((mid.files[0].name, mid.files[0].size, mid.files[0].sha256),
                         ("gemma-4-26B-A4B-it-qat-japanese-72e-Q4_0.gguf", 8609829824,
                          "d3f1dc77ea00e786676effc04c0792fa199867d57963c624cec764a8b8b36012"))
        small = rec.catalog_entry("win32", rec.SMALL)
        self.assertEqual((small.repo_id, small.variant, small.files[0].name, small.files[0].size),
                         ("unsloth/gemma-4-E4B-it-GGUF", "gemma-4-E4B-it-UD-Q4_K_XL", "gemma-4-E4B-it-UD-Q4_K_XL.gguf", 5126306944))

    def test_windows_variants_map_through_the_gguf_catalog_without_mmproj(self) -> None:
        from server.modules.huggingface_gguf import variants_from_info

        for entry in (rec.catalog_entry("win32", rec.LARGE), rec.catalog_entry("win32", rec.MID), rec.catalog_entry("win32", rec.SMALL)):
            siblings = [SimpleNamespace(rfilename=pin.name, size=pin.size) for pin in entry.files]
            siblings += [SimpleNamespace(rfilename="mmproj-BF16.gguf", size=1), SimpleNamespace(rfilename="README.md", size=1)]
            variants = variants_from_info(entry.repo_id, SimpleNamespace(sha=entry.revision, siblings=siblings))["variants"]
            selected = next(item for item in variants if item["id"] == entry.variant)
            self.assertEqual(selected["files"], [pin.name for pin in entry.files])
            self.assertNotIn("mmproj-BF16", [item["id"] for item in variants])
        mac_top = rec.catalog_entry("darwin", rec.TOP)
        self.assertEqual((mac_top.repo_id, mac_top.revision, len(mac_top.files), mac_top.download_bytes),
                         ("unsloth/gemma-4-31b-it-UD-MLX-4bit", "11b7273c35300799e2d77476590cd676c17c1c6b", 6, 23304754954))
        self.assertEqual(sum(pin.size for pin in mac_top.files) + 28155 + 18924 + 106089 + 208 + 205194 + 903 + 2712 + 1570,
                         mac_top.download_bytes)
        mac_large, mac_small = rec.catalog_entry("darwin", rec.LARGE), rec.catalog_entry("darwin", rec.SMALL)
        self.assertEqual((mac_large.repo_id, mac_large.revision, len(mac_large.files), mac_large.download_bytes),
                         ("unsloth/gemma-4-26b-a4b-it-UD-MLX-4bit", "ea6005b2a9b3dda91bcb26cb94a6ddf3a2eea4df", 5, 16137119602))
        self.assertEqual((mac_small.repo_id, mac_small.revision, len(mac_small.files), mac_small.download_bytes),
                         ("unsloth/gemma-4-E4B-it-UD-MLX-4bit", "549bd405037d98ba91de026f851569932fd73d3b", 3, 6607317601))

    def test_untagged_pinned_mac_builds_count_as_mlx(self) -> None:
        from server.modules.huggingface_models import _compatibility

        for repo in rec.pinned_mlx_repos():
            with self.subTest(repo=repo):
                self.assertEqual(_compatibility(SimpleNamespace(id=repo, tags=[], library_name=None)), ("mlx", None))
        self.assertEqual(_compatibility(SimpleNamespace(id="other/untagged", tags=[], library_name=None))[0], "unknown")

    def test_mac_48_gb_gets_31b_and_47_gb_gets_26b(self) -> None:
        with patch.object(rec, "is_installed", return_value=False):
            top = rec.recommendation({"platform": "darwin", "ramGb": 48, "nvidiaVramGb": None, "appleSilicon": True})
            large = rec.recommendation({"platform": "darwin", "ramGb": 47, "nvidiaVramGb": None, "appleSilicon": True})
        self.assertEqual((top["tier"], top["model"]["repoId"], top["model"]["displayName"]),
                         (rec.TOP, "unsloth/gemma-4-31b-it-UD-MLX-4bit", "Gemma 4 31B"))
        self.assertEqual((large["tier"], large["model"]["repoId"]), (rec.LARGE, "unsloth/gemma-4-26b-a4b-it-UD-MLX-4bit"))

    def test_hub_hash_mismatch_refuses_the_mac_31b_download(self) -> None:
        pin = rec.catalog_entry("darwin", rec.TOP).files[0]
        repo = "unsloth/gemma-4-31b-it-UD-MLX-4bit"
        rec.verify_pinned_hashes(repo, [SimpleNamespace(rfilename=pin.name, size=pin.size, lfs={"sha256": pin.sha256})])
        with self.assertRaises(ValueError):
            rec.verify_pinned_hashes(repo, [SimpleNamespace(rfilename=pin.name, size=pin.size, lfs={"sha256": "0" * 64})])

    def test_mac_16_to_32_gb_gets_e4b(self) -> None:
        with patch.object(rec, "is_installed", return_value=False):
            result = rec.recommendation({"platform": "darwin", "ramGb": 16, "nvidiaVramGb": None, "appleSilicon": True})
        self.assertEqual((result["tier"], result["model"]["repoId"]), (rec.SMALL, "unsloth/gemma-4-E4B-it-UD-MLX-4bit"))

    def test_hub_hash_mismatch_refuses_the_download(self) -> None:
        pin = rec.catalog_entry("win32", rec.SMALL).files[0]
        good = SimpleNamespace(rfilename=pin.name, size=pin.size, lfs={"sha256": pin.sha256})
        rec.verify_pinned_hashes("unsloth/gemma-4-E4B-it-GGUF", [good])
        for bad in (SimpleNamespace(rfilename=pin.name, size=pin.size, lfs={"sha256": "0" * 64}),
                    SimpleNamespace(rfilename=pin.name, size=pin.size + 1, lfs={"sha256": pin.sha256}),
                    SimpleNamespace(rfilename=pin.name, size=pin.size, lfs=None)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                rec.verify_pinned_hashes("unsloth/gemma-4-E4B-it-GGUF", [bad])
        other = SimpleNamespace(rfilename="other.gguf", size=1, lfs=None)
        rec.verify_pinned_hashes("org/unrelated", [other])


class InstalledTests(unittest.TestCase):
    def test_installed_needs_card_and_pinned_sizes(self) -> None:
        entry = rec.RecommendedModel(rec.SMALL, "win32", "org/model", "a" * 40, "Model", "m",
                                     (rec.PinnedFile("m.gguf", 4, "b" * 64),), 4)
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "org--model"
            target.mkdir()
            cards = [{"source": "managed", "modelId": "org--model"}]
            with patch.object(rec, "_managed_dir", return_value=target), \
                    patch.object(rec, "_registry_cards", return_value=cards):
                self.assertFalse(rec.is_installed(entry))
                (target / "m.gguf").write_bytes(b"abc")
                self.assertFalse(rec.is_installed(entry))
                (target / "m.gguf").write_bytes(b"abcd")
                self.assertTrue(rec.is_installed(entry))
                cards[0]["source"] = "external"
                self.assertFalse(rec.is_installed(entry))

    def test_recommendation_reports_pinned_model(self) -> None:
        with patch.object(rec, "is_installed", return_value=True):
            result = rec.recommendation({"platform": "win32", "ramGb": 32, "nvidiaVramGb": 12, "appleSilicon": False})
        self.assertEqual(result["model"], {
            "tier": rec.LARGE, "repoId": "JMingo/gemma-4-26B-A4B-it-Japanese-96e-GGUF",
            "revision": "f537bee04ecbcfb0c82a2e5dce616a0c6257d7bd", "variant": "gemma-4-26B-A4B-it-Japanese-96e-Q4_K_M",
            "displayName": "Gemma 4 26B-A4B Japanese-96e", "downloadBytes": 13129643936, "installed": True,
        })
        with patch.object(rec, "is_installed", return_value=False):
            mid = rec.recommendation({"platform": "win32", "ramGb": 16, "nvidiaVramGb": None, "appleSilicon": False})
        self.assertEqual((mid["tier"], mid["model"]["repoId"], mid["model"]["displayName"]),
                         (rec.MID, "JMingo/gemma-4-26B-A4B-it-qat-japanese-pruned-GGUF", "Gemma 4 26B-A4B Japanese 72e"))
        none = rec.recommendation({"platform": "win32", "ramGb": 4, "nvidiaVramGb": None, "appleSilicon": False})
        self.assertEqual((none["tier"], none["model"]), (None, None))


if __name__ == "__main__":
    unittest.main()
