from __future__ import annotations

import scena_test_isolation  # noqa: F401
import io
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from server import application
from server.modules import error_log, runtime_state, worker_exchange


class HttpBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        patcher = patch.object(error_log, "record_error", side_effect=self.record)
        patcher.start()
        self.addCleanup(patcher.stop)
        app = application.create_base_app()

        @app.get("/boom/{item_id}")
        def boom(item_id: str):
            raise RuntimeError(f"failed {item_id}")

        @app.get("/http/{status}")
        def http(status: int):
            raise HTTPException(status_code=status, detail={"code": "x", "message": "m"})

        @app.get("/recorded")
        def recorded():
            error = HTTPException(status_code=500, detail="engine")
            error_log.mark_recorded(error)
            raise error

        self.client = TestClient(app, raise_server_exceptions=False)

    def record(self, operation, error=None, *, engine_output=None):
        self.calls.append((operation, error))

    def test_unhandled_error_is_recorded_with_the_route_template_and_same_response(self):
        response = self.client.get("/boom/secret-id")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json(), {"detail": application.INTERNAL_ERROR_DETAIL})
        [(operation, error)] = self.calls
        self.assertEqual(operation, "GET /boom/{item_id}")
        self.assertIsInstance(error, RuntimeError)

    def test_server_http_errors_are_recorded_and_client_errors_are_not(self):
        response = self.client.get("/http/500")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json(), {"detail": {"code": "x", "message": "m"}})
        self.assertEqual([call[0] for call in self.calls], ["GET /http/{status}"])
        for status in (404, 409, 422):
            self.assertEqual(self.client.get(f"/http/{status}").status_code, status)
        self.assertEqual(len(self.calls), 1)

    def test_an_already_recorded_failure_is_not_written_twice(self):
        self.assertEqual(self.client.get("/recorded").status_code, 500)
        self.assertEqual(self.calls, [])


class EngineFailureTests(unittest.TestCase):
    def worker(self, data):
        read_fd, write_fd = os.pipe()
        os.write(write_fd, data.encode())
        os.close(write_fd)
        stdout = os.fdopen(read_fd, "r")
        self.addCleanup(stdout.close)
        return SimpleNamespace(stdin=io.StringIO(), stdout=stdout)

    def test_failed_result_records_the_worker_traceback_once(self):
        prefix = runtime_state.WORKER_RESULT_PREFIX
        output = 'Traceback (most recent call last):\nRuntimeError: CUDA error: out of memory\n' + prefix + '{"ok":false,"error":"CUDA error: out of memory"}\n'
        with patch.object(error_log, "record_error", wraps=lambda *a, **k: error_log.mark_recorded(a[1])) as record:
            with self.assertRaises(HTTPException) as caught:
                worker_exchange.generation_response(self.worker(output), {"operation": "synthesize"}, None)
        record.assert_called_once()
        operation, error = record.call_args.args
        self.assertEqual(operation, "tts generation")
        self.assertIs(error, caught.exception)
        self.assertIn("RuntimeError: CUDA error: out of memory", record.call_args.kwargs["engine_output"])
        self.assertTrue(error_log.is_recorded(caught.exception))

    def test_crash_and_preparation_failures_are_recorded(self):
        def mark(_operation, error=None, **_kwargs):
            error_log.mark_recorded(error)

        with patch.object(error_log, "record_error", side_effect=mark) as record:
            with self.assertRaises(HTTPException):
                worker_exchange.generation_response(self.worker("Windows fatal exception: access violation\n"), {"operation": "synthesize"}, None)
            with self.assertRaises(RuntimeError):
                worker_exchange.preparation_response(self.worker(""), {"operation": "prepare"})
        self.assertEqual([call.args[0] for call in record.call_args_list], ["tts generation", "tts preparation"])
        self.assertIn("access violation", record.call_args_list[0].kwargs["engine_output"])

    def test_caption_too_long_is_not_recorded(self):
        prefix = runtime_state.WORKER_RESULT_PREFIX
        output = prefix + '{"ok":false,"error":"too long","code":"caption_too_long","caption":"voice"}\n'
        with patch.object(error_log, "record_error") as record, self.assertRaises(HTTPException):
            worker_exchange.generation_response(self.worker(output), {"operation": "synthesize"}, None)
        record.assert_not_called()


if __name__ == "__main__":
    unittest.main()
