"""The packaged API must not need development-only libraries."""

import scena_test_isolation  # noqa: F401
import ast
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# numpy stays a development dependency for audio reference tests; the app mixes audio in scena_native.
# hf_xet is installed with huggingface_hub but serves only uploads; SCENA downloads with urllib.
_IMPORT_WITHOUT_NUMPY = """
import importlib, pkgutil, sys
sys.modules["numpy"] = None
sys.modules["hf_xet"] = None
import server.app
import server.modules
for module in pkgutil.iter_modules(server.modules.__path__):
    importlib.import_module(f"server.modules.{module.name}")
"""


def _excluded_from_bundle() -> set[str]:
    spec = (ROOT / "tools" / "pyinstaller" / "scena-api.spec").read_text(encoding="utf-8")
    listed = re.search(r"^excludedimports = (\[.*?^\])", spec, re.DOTALL | re.MULTILINE).group(1)
    return {name.split(".")[0] for name in ast.literal_eval(listed)}


class BundleDependencyTests(unittest.TestCase):
    def test_api_modules_never_import_an_excluded_library_even_on_use(self):
        """An import inside a function passes the import check above but fails in the released app when called.

        v26.12.18 and v26.12.20 failed every v5 generation on Windows with ModuleNotFoundError: numpy this way.
        """
        excluded = _excluded_from_bundle()
        self.assertIn("numpy", excluded)
        found = []
        for path in sorted((ROOT / "server" / "modules").glob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else \
                    [node.module] if isinstance(node, ast.ImportFrom) and node.module and not node.level else []
                found += [f"{path.name}:{node.lineno} {name}" for name in names if name.split(".")[0] in excluded]
        self.assertEqual(found, [])


    def test_api_modules_import_without_numpy_or_hf_xet(self):
        result = subprocess.run([sys.executable, "-c", _IMPORT_WITHOUT_NUMPY], cwd=ROOT, capture_output=True, text=True,
                                timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])


if __name__ == "__main__":
    unittest.main()
