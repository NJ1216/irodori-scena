"""Closing SCENA must not leave the built-in LLM server running.

Real processes throughout: the API runs through its release entry point and starts a stand-in runtime
(no model) exactly as it starts oMLX. Uvicorn re-raises SIGTERM, so Python's ``atexit`` never runs there.
"""

import scena_test_isolation  # noqa: F401
import os
import platform
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_RUNTIME = """
import os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b'{"data": []}')
    def log_message(self, *args): pass
open(os.environ["TEST_RUNTIME_PID"], "w").write(str(os.getpid()))
HTTPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), Handler).serve_forever()
"""

_API = """
from server.app import app
from server.modules.local_llm_runtime import start_local_llm
from server.modules.progress_events import sse_response
from server.sidecar import main
@app.get("/test/start")
def start():
    return {"running": start_local_llm()["running"]}
@app.get("/test/progress")
def progress():
    return sse_response(lambda job_id: {"id": job_id, "status": "running"}, "job", None)
main()
"""


def _running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _wait_until_gone(pid: int, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while _running(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    return not _running(pid)


def _kill(pid: int) -> None:
    """Never leave this test's own runtime behind when an assertion fails."""
    if _running(pid):
        os.kill(pid, signal.SIGKILL)


@unittest.skipUnless(platform.system() == "Darwin" and platform.machine() == "arm64", "oMLX runs on Apple Silicon only")
class LocalLlmLifetimeTests(unittest.TestCase):
    def test_closing_the_app_leaves_no_llm_server_running(self) -> None:
        # SIGTERM is the normal close, here with a progress screen still connected; SIGKILL is a crash.
        # The supervisor allows five seconds, and a normal close must not rely on the runtime's own watch.
        for closing, allowed in ((signal.SIGTERM, 0.0), (signal.SIGKILL, 4.0)):
            with self.subTest(closing=closing.name), tempfile.TemporaryDirectory() as directory:
                api, runtime_pid, stream = self._start(Path(directory))
                with stream:
                    api.send_signal(closing)
                    self.assertEqual(api.wait(timeout=5), -closing)
                    self.assertTrue(_wait_until_gone(runtime_pid, allowed), "the LLM server outlived SCENA")

    def _start(self, directory: Path):
        launcher, pid_file = directory / "launcher.py", directory / "runtime.pid"
        launcher.write_text(_RUNTIME, encoding="utf-8")
        environment = {key: value for key, value in os.environ.items()
                       if key not in {"SCENA_DESKTOP", "SCENA_LOCAL_LLM_ENDPOINT", "SCENA_LOCAL_LLM_PORT",
                                      "SCENA_OMLX_EXECUTABLE"}}
        environment.update(SCENA_DATA_ROOT=str(directory / "data"), SCENA_OMLX_LAUNCHER=str(launcher),
                           TEST_RUNTIME_PID=str(pid_file))
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            base = f"http://127.0.0.1:{listener.getsockname()[1]}"
            api = subprocess.Popen([sys.executable, "-c", _API, "--fd", str(listener.fileno())], cwd=ROOT,
                                   env=environment, pass_fds=[listener.fileno()], stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL)
        self.addCleanup(api.wait)
        self.addCleanup(api.kill)
        with urllib.request.urlopen(f"{base}/test/start", timeout=40) as response:
            self.assertEqual(response.read(), b'{"running":true}')
        stream = urllib.request.urlopen(f"{base}/test/progress", timeout=10)
        self.assertTrue(stream.readline())
        runtime_pid = int(pid_file.read_text())
        self.addCleanup(_kill, runtime_pid)
        self.assertTrue(_running(runtime_pid))
        return api, runtime_pid, stream


if __name__ == "__main__":
    unittest.main()
