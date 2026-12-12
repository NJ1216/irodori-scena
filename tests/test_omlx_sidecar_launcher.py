import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).parents[1] / "tools" / "omlx-sidecar.py"


def load_launcher():
    spec = importlib.util.spec_from_file_location("scena_omlx_launcher", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class OmlxLauncherTests(unittest.TestCase):
    def test_loading_launcher_does_not_import_omlx(self) -> None:
        with patch.dict(sys.modules, {}):
            sys.modules.pop("omlx", None)
            load_launcher()
            self.assertNotIn("omlx.cli", sys.modules)

    def test_neutralises_cluster_exposure_and_home_shim(self) -> None:
        calls = []
        exposure = types.ModuleType("omlx.cluster.exposure")
        exposure.distributed_inference_enabled = lambda _settings: True
        shim = types.ModuleType("omlx.cluster.worker_shim")
        shim.ensure_cluster_python_shim = lambda **_kwargs: calls.append("written")
        modules = {"omlx": types.ModuleType("omlx"), "omlx.cluster": types.ModuleType("omlx.cluster"),
                   "omlx.cluster.exposure": exposure, "omlx.cluster.worker_shim": shim}
        with patch.dict(sys.modules, modules):
            load_launcher().disable_unused_side_effects()
            self.assertFalse(exposure.distributed_inference_enabled(object()))
            self.assertIsNone(shim.ensure_cluster_python_shim())
        self.assertEqual([], calls)

    def test_release_without_cluster_hooks_still_starts(self) -> None:
        with patch.dict(sys.modules, {"omlx": types.ModuleType("omlx"), "omlx.cluster": None}):
            load_launcher().disable_unused_side_effects()


if __name__ == "__main__":
    unittest.main()
