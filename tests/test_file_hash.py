from __future__ import annotations

import scena_test_isolation  # noqa: F401
import hashlib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from server.modules.file_hash import file_sha256, files_sha256


class FileHashTests(unittest.TestCase):
    def test_streaming_digests_match_hashlib_across_block_boundaries(self) -> None:
        with TemporaryDirectory() as directory:
            first = Path(directory) / "first.bin"
            second = Path(directory) / "second.bin"
            first.write_bytes(b"a" * (3 * 1024 * 1024 + 7))
            second.write_bytes(b"")

            self.assertEqual(file_sha256(first), hashlib.sha256(first.read_bytes()).hexdigest())
            self.assertEqual(file_sha256(second), hashlib.sha256(b"").hexdigest())
            self.assertEqual(files_sha256([first, second]), file_sha256(first))
            self.assertEqual(files_sha256([second, first]), file_sha256(first))


if __name__ == "__main__":
    unittest.main()
