from __future__ import annotations

import scena_test_isolation  # noqa: F401
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
import socket
import threading
import unittest
from unittest.mock import patch

import server.app  # noqa: F401
from server.modules import common, runtime_state


class LlmSocketCancellationTests(unittest.TestCase):
    def _cancel_silent_response(self) -> None:
        """Cancel a reader blocked on a silent peer; the reader must end promptly."""
        release_peer = threading.Event()
        reading = threading.Event()
        cancelled = threading.Event()
        finished = threading.Event()
        job_id = "silent_socket_test"

        class SilentPeer(BaseHTTPRequestHandler):
            def do_POST(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.flush()
                release_peer.wait(3)

            def log_message(self, *_args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), SilentPeer)
        serving = threading.Thread(target=server.serve_forever, daemon=True)
        serving.start()

        def read_body():
            runtime_state.DRAFT_LLM_THREAD_CONTEXT.job_id = job_id
            connection = None
            try:
                connection, response = common.openai_http_post(
                    f"http://127.0.0.1:{server.server_port}/chat/completions", body=b"{}", headers={})
                reading.set()
                response.read(1)
            except OSError:
                if os.name != "nt":
                    raise
                # Windows reports the released handle as an error instead of EOF.
            finally:
                if connection is not None:
                    common.close_openai_http_post(connection)
                runtime_state.DRAFT_LLM_THREAD_CONTEXT.job_id = None
                finished.set()

        def cancel():
            common.close_draft_llm_response(job_id)
            cancelled.set()

        worker = threading.Thread(target=read_body, daemon=True)
        cancel_worker = threading.Thread(target=cancel, daemon=True)
        try:
            worker.start()
            self.assertTrue(reading.wait(1))
            cancel_worker.start()
            self.assertTrue(cancelled.wait(1), "Cancellation waited for the silent peer")
            self.assertTrue(finished.wait(1), "Response reader remained blocked after cancellation")
        finally:
            release_peer.set()
            server.shutdown()
            server.server_close()
            worker.join(3)
            if cancel_worker.ident is not None:
                cancel_worker.join(3)
            serving.join(1)

    def test_cancel_interrupts_a_silent_response_body_without_waiting_for_peer(self) -> None:
        # Runs with this OS's own wake-up rule; on Windows shutdown() alone left the reader blocked.
        self._cancel_silent_response()

    def _cancel_registered_socket(self, release_handle: bool) -> int:
        """Cancel a registered socket whose reader is still open; return its fileno right after cancellation."""
        job_id = "registered_socket_test"
        stream, peer = socket.socketpair()
        self.addCleanup(peer.close)
        self.addCleanup(stream.close)
        reader = stream.makefile("rb")  # like HTTPResponse.fp, it defers socket.close()
        self.addCleanup(reader.close)
        connection = type("Connection", (), {"sock": stream})()
        runtime_state.DRAFT_LLM_RESPONSES[job_id] = connection
        try:
            with patch.object(common, "RELEASE_SOCKET_HANDLE_ON_CANCEL", release_handle):
                common.close_draft_llm_response(job_id)
            # Read before the reader closes: closing it would release the handle anyway.
            fileno = stream.fileno()
            self.assertEqual(peer.recv(1), b"", "cancellation must still send FIN to the peer")
        finally:
            runtime_state.DRAFT_LLM_RESPONSES.pop(job_id, None)
        return fileno

    def test_windows_cancellation_releases_the_handle_despite_open_readers(self) -> None:
        # closesocket() is the only call that wakes a Winsock reader; socket.close()
        # alone would wait for the response's file object.
        self.assertEqual(self._cancel_registered_socket(release_handle=True), -1)

    def test_posix_cancellation_keeps_the_handle_for_the_reader_to_close(self) -> None:
        # Closing a descriptor another thread may be polling risks descriptor reuse on POSIX.
        self.assertNotEqual(self._cancel_registered_socket(release_handle=False), -1)

if __name__ == "__main__":
    unittest.main()
