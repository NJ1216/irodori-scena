import hashlib
import gzip
import json
import unittest
from pathlib import Path

from licenses import markdown, compressed_display
from license_sources import javascript
from runtime_inventory import runtime_entries

ROOT = Path(__file__).resolve().parents[2]


class LicenseTest(unittest.TestCase):
    def test_runtime_inventory_includes_pinned_optional_tts_models(self):
        entries = {entry["id"]: entry for entry, _ in runtime_entries(ROOT)}
        mf_id = "download:Aratako/Irodori-TTS-v4.1-Small-MF@ccc78f5d480b6e51b69b2d5042a14c4da04fea6e"
        anime_id = "download:phasefield-audio/Irodori-TTS-v4.1-Anime@6b259f5baa5e236b3d14cbd1f8555ca87d92b530"
        self.assertIn("download:Aratako/Irodori-TTS-v4-Large@2e0c55428ce97268a507f1feeb2478f8d9148e8b", entries)
        self.assertIn("download:Aratako/Irodori-TTS-v4-Large-Quantized@bdef9592db4426bd1c99ccdf0cfc3a213223fb61", entries)
        self.assertIn(mf_id, entries)
        self.assertIn(anime_id, entries)
        inventory = {entry["id"]: entry for entry in json.loads((ROOT / "licenses/inventory.json").read_text())["entries"]}
        self.assertEqual(inventory[mf_id]["license"], "mit")
        self.assertEqual(inventory[anime_id]["license"], "mit")
        self.assertEqual(inventory[anime_id]["status"], "collected")
        v5_ids = ("download:Aratako/Irodori-TTS-v5-Small@c3d7e80b0a139367c55c366b1b66106fed10ba06",
                  "download:Aratako/Irodori-TTS-v5-Small-Quantized@7d55569c9b1c54fc2713a4cf93e8d7d21187b3f1")
        for identity in v5_ids:
            self.assertIn(identity, entries)
            self.assertEqual((inventory[identity]["license"], inventory[identity]["status"]), ("mit", "collected"))
        quantized_ids = ("download:Aratako/Irodori-TTS-v4-Small-Quantized@4a5a4d68c5a73d2742fbdb0ce679522f8c7fbdab",
                         "download:Aratako/Irodori-TTS-v4.1-Small-Quantized@ef04e6c3ba56138ae23e86a2eabc004f76990e37")
        for identity in quantized_ids:
            self.assertIn(identity, entries)
            self.assertEqual((inventory[identity]["license"], inventory[identity]["status"]), ("mit", "collected"))
        mlx = [identity for identity in entries if identity.startswith("download:mlx-community/") or identity.startswith("download:mlx-audio@") or identity.startswith("download:pypi:mlx-audio@")]
        for identity in ("download:Aratako/Irodori-TTS@89f9d8fbd4d51ea019867ee1197725ede1df13c5", "download:Aratako/Irodori-TTS@2cb61fbec0594815809cb59ed01487b1c7157060",
                         "download:google/gemma-4-31B-it-assistant@627c5ec1458b9086b841a91e0512fd31fd2fbbf1", "download:ggml-org/llama.cpp@b13171", "download:cudart-llama-bin-win-cuda-12.4-x64@b13171", "download:llvm-openmp-bundled-in-llama-cpp-windows@b13171",
                         "download:DanielSWolf/rhubarb-lip-sync@9b9573cd21b253c9ba58739bbd1aa0b50b991bff"):
            self.assertEqual(inventory[identity]["status"], "collected")
        self.assertEqual(len(mlx), 19)
        self.assertEqual(inventory["download:sony/silentcipher@a1c4d021905e0dc5b24be5f68db5fc4dba410ee1"]["status"], "collected")
        for identity in mlx:
            self.assertEqual(inventory[identity]["status"], "collected")
            self.assertNotEqual(inventory[identity]["license"], "UNKNOWN")
        self.assertEqual(inventory["download:mlx-community/gemma-4-31b-it-nvfp4@a0a935b105621b98907915fa12f05348bb9c3c24"]["license"], "gemma")
        self.assertFalse(any("Irodori-TTS-500M-v2" in identity for identity in entries))
        self.assertFalse(any("Irodori-TTS-500M-v2" in identity for identity in inventory))

    def test_every_locked_javascript_identity_is_unique(self):
        packages = list(javascript(ROOT))
        identities = [(entry["name"], entry["version"]) for entry, _ in packages]
        self.assertEqual(len(identities), len(set(identities)))
        self.assertIn(("react", "19.2.8"), identities)

    def test_compressed_resource_preserves_every_notice_and_is_deterministic(self):
        data = json.loads((ROOT / "licenses/inventory.json").read_text())
        compressed = compressed_display(data)
        decoded = json.loads(gzip.decompress(compressed))
        self.assertEqual(decoded["texts"], data["texts"])
        self.assertEqual(decoded["applicationLicense"], data["applicationLicense"])
        self.assertEqual([entry["id"] for entry in decoded["entries"]], [entry["id"] for entry in data["entries"]])
        self.assertEqual(compressed, compressed_display(data))
        self.assertLess(len(compressed), len(json.dumps(data).encode()) // 4)

    def test_markdown_contains_exact_license_text(self):
        text = "Copyright Example\nPermission is granted.\n"
        digest = hashlib.sha256(text.encode()).hexdigest()
        data = {"entries": [{"id": "example", "scope": "build", "license": "MIT", "status": "collected", "source": "https://example.com", "texts": [{"name": "LICENSE", "sha256": digest}]}], "texts": {digest: text}}
        self.assertIn(text, markdown(data))
        self.assertEqual(markdown(data), markdown(json.loads(json.dumps(data))))


if __name__ == "__main__":
    unittest.main()
