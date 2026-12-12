from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from server.modules.atomic_files import write_json_atomic


class AtomicFilesTests(unittest.TestCase):
    def test_options_control_the_exact_bytes_and_parents_are_created(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "value.json"
            value = {"name": "声", "items": [1, 2]}

            write_json_atomic(path, value)
            self.assertEqual(path.read_text(encoding="utf-8"), '{\n  "name": "声",\n  "items": [\n    1,\n    2\n  ]\n}\n')
            write_json_atomic(path, value, indent=None, separators=(",", ":"), trailing_newline=False)
            self.assertEqual(path.read_text(encoding="utf-8"), '{"name":"声","items":[1,2]}')
            write_json_atomic(path, value, indent=None, ensure_ascii=True)
            escaped = "\\" + "u58f0"
            self.assertEqual(path.read_text(encoding="utf-8"), '{"name": "' + escaped + '", "items": [1, 2]}\n')
            self.assertEqual([item.name for item in path.parent.iterdir()], ["value.json"])

    def test_a_failed_write_keeps_the_previous_file_and_leaves_no_temporary(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "value.json"
            write_json_atomic(path, {"ok": True})

            with self.assertRaises(TypeError):
                write_json_atomic(path, {"bad": object()})

            self.assertEqual(path.read_text(encoding="utf-8"), '{\n  "ok": true\n}\n')
            self.assertEqual([item.name for item in Path(directory).iterdir()], ["value.json"])


if __name__ == "__main__":
    unittest.main()
