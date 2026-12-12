from __future__ import annotations

import scena_test_isolation  # noqa: F401
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

import server.app  # noqa: F401
from server.app import app
from server.modules import inline_llm_cancellation as inline, llm_transport, runtime_state

KEY = "inline_testcancel01"


class SilentLlm:
    """An LLM endpoint that accepts the request and never answers, counting requests and closed sockets."""

    def __init__(self) -> None:
        self.requests = 0
        self.received = threading.Event()
        self.closed = threading.Event()
        self.release = threading.Event()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                owner.requests += 1
                owner.received.set()
                # Wait until the client closes its socket (EOF) or the test ends.
                self.connection.settimeout(0.05)
                while not owner.release.is_set():
                    try:
                        if self.connection.recv(1) == b"":
                            owner.closed.set()
                            return
                    except TimeoutError:
                        continue
                    except OSError:
                        owner.closed.set()
                        return

            def log_message(self, *_args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1/chat/completions"

    def stop(self) -> None:
        self.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)


def _call_llm(url: str) -> dict:
    request = SimpleNamespace(provider="custom", base_url=url.rsplit("/chat", 1)[0], api_key="", model="m")
    with patch.object(llm_transport, "prepare_gemini_payload", side_effect=lambda _r, payload: payload):
        return llm_transport.openai_nonstream_payload(request, url, {"messages": []}, None)


class InlineLlmCancellationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.peer = SilentLlm()
        self.addCleanup(self.peer.stop)

    def test_cancel_closes_the_llm_connection_and_makes_no_further_attempt(self) -> None:
        outcome: dict = {}

        def run() -> None:
            try:
                with inline.inline_llm_cancellation(KEY):
                    _call_llm(self.peer.url)
            except Exception as error:  # noqa: BLE001 - the test inspects what the route would answer
                outcome["error"] = error
            outcome["context"] = getattr(runtime_state.DRAFT_LLM_THREAD_CONTEXT, "cancel_key", None)

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        self.assertTrue(self.peer.received.wait(3))
        started = time.monotonic()
        response = TestClient(app).post(f"/api/llm/inline/{KEY}/cancel")
        self.assertEqual(response.status_code, 200)
        worker.join(3)
        self.assertFalse(worker.is_alive(), "the request kept waiting for the LLM after cancel")
        self.assertLess(time.monotonic() - started, 2)
        self.assertTrue(self.peer.closed.wait(2), "the LLM connection stayed open")
        self.assertEqual(getattr(outcome["error"], "status_code", None), 409)
        self.assertEqual(self.peer.requests, 1, "a cancelled request was sent to the LLM again")
        self.assertIsNone(outcome["context"])
        self.assertFalse(inline.inline_cancel_requested(KEY))
        with runtime_state.DRAFT_LLM_RESPONSES_LOCK:
            self.assertNotIn(KEY, runtime_state.DRAFT_LLM_RESPONSES)

    def test_a_cancel_that_arrives_first_stops_the_request_before_the_llm(self) -> None:
        TestClient(app).post(f"/api/llm/inline/{KEY}/cancel")
        with self.assertRaises(Exception) as raised:
            with inline.inline_llm_cancellation(KEY):
                _call_llm(self.peer.url)
        self.assertEqual(getattr(raised.exception, "status_code", None), 409)
        self.assertEqual(self.peer.requests, 0)

    def test_without_a_key_nothing_changes_and_bad_keys_are_rejected(self) -> None:
        with inline.inline_llm_cancellation(None):
            self.assertIsNone(getattr(runtime_state.DRAFT_LLM_THREAD_CONTEXT, "cancel_key", None))
        self.assertEqual(TestClient(app).post("/api/llm/inline/../cancel").status_code, 404)
        self.assertEqual(TestClient(app).post("/api/llm/inline/not-a-key/cancel").status_code, 422)

    def test_theme_route_answers_409_when_cancelled_mid_call(self) -> None:
        outcome: dict = {}

        def run() -> None:
            with patch("server.modules.suggestions.suggest_theme_completion", side_effect=lambda *_a, **_k: _call_llm(self.peer.url)):
                outcome["response"] = TestClient(app).post(
                    "/api/drafts/theme-suggestion",
                    json={"theme": "放課後の教室", "character_ids": ["cast"], "target_minutes": 3},
                    headers={"X-SCENA-Cancel-Key": KEY},
                )

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        self.assertTrue(self.peer.received.wait(3), outcome.get("response") and outcome["response"].text)
        TestClient(app).post(f"/api/llm/inline/{KEY}/cancel")
        worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(outcome["response"].status_code, 409)
        self.assertEqual(outcome["response"].json()["detail"], inline.CANCELLED_MESSAGE)
        self.assertEqual(self.peer.requests, 1)


if __name__ == "__main__":
    unittest.main()
