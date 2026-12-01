from __future__ import annotations

import scena_test_isolation  # noqa: F401
import os
import unittest
from unittest.mock import patch

from server import app as _app  # noqa: F401
from server.modules import project_routes
from server.registry import deps


class HealthSchemaHashTests(unittest.TestCase):
    def test_release_health_answers_without_building_the_api_schema(self) -> None:
        # The release screen and API ship together, so only DEV needs the stale-API check.
        with patch.dict(os.environ, {"SCENA_DEV_MODE": "0"}), patch.object(
            deps.app, "openapi", side_effect=AssertionError("release health built the API schema")
        ):
            health = project_routes.health()
        self.assertTrue(health["ok"])
        self.assertNotIn("apiSchemaHash", health)

    def test_development_health_reports_the_schema_hash(self) -> None:
        for mode in ("1", None):
            environment = {key: value for key, value in os.environ.items() if key != "SCENA_DEV_MODE"}
            if mode:
                environment["SCENA_DEV_MODE"] = mode
            with self.subTest(mode=mode), patch.dict(os.environ, environment, clear=True):
                self.assertRegex(project_routes.health()["apiSchemaHash"], "^[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()
