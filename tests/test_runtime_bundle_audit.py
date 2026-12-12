import importlib.util
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "tools" / "audit-runtime-bundle.py"
SPEC = importlib.util.spec_from_file_location("runtime_bundle_audit", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class RuntimeBundleAuditTests(unittest.TestCase):
    def test_external_runtime_pins_every_package_exactly(self) -> None:
        requirements = (Path(__file__).parents[1] / "tools" / "omlx-runtime-requirements.txt").read_text()
        lines = [line for line in requirements.splitlines() if line and not line.startswith("#")]
        git_pins = {line.split(" @ ")[0]: line for line in lines if " @ " in line}
        self.assertEqual({"omlx", "mlx-lm", "mlx-vlm", "mlx-audio"}, set(git_pins))
        for line in git_pins.values():
            self.assertRegex(line, r"^[\w-]+ @ git\+https://github\.com/[\w.-]+/[\w.-]+\.git@[0-9a-f]{40}$")
        self.assertTrue(all("==" in line for line in lines if " @ " not in line))
        self.assertIn("omlx @ git+https://github.com/jundot/omlx.git@318f6c65e1ba74772233e67b0c0e1b094f5ba96c", lines)
        self.assertNotIn("dflash-mlx", requirements)
        self.assertNotIn("torch", requirements.replace("apache-tvm-ffi", ""))

    def test_reports_large_duplicate_content(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payload = b"x" * MODULE.LARGE_FILE_BYTES
            (root / "one.bin").write_bytes(payload)
            (root / "two.bin").write_bytes(payload)
            result = MODULE.audit(root)
        self.assertEqual([["one.bin", "two.bin"]], result["duplicateLargeFiles"])

    def test_reports_forbidden_package_content(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "_internal" / "pyarrow" / "lib.dylib"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"arrow")
            result = MODULE.audit(root)
        self.assertEqual(["_internal/pyarrow/lib.dylib"], result["forbiddenFiles"])

    def test_calculates_baseline_reduction(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "runtime").write_bytes(b"x" * 70)
            result = MODULE.audit(root, baseline=100)
        self.assertEqual(30.0, result["reductionPercent"])

    def test_symlink_is_not_counted_as_duplicate_storage(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payload = root / "libmlx.dylib"
            payload.write_bytes(b"x" * MODULE.LARGE_FILE_BYTES)
            link = root / "mlx" / "lib" / "libmlx.dylib"
            link.parent.mkdir(parents=True)
            link.symlink_to(Path("../../libmlx.dylib"))
            result = MODULE.audit(root)
        self.assertEqual([], result["duplicateLargeFiles"])
        self.assertEqual(["mlx/lib/libmlx.dylib"], result["symlinks"])
        self.assertEqual([], result["brokenSymlinks"])
