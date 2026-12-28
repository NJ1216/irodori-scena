"""Tie the built-in LLM server's life to the API process that started it.

``atexit`` is not enough: Uvicorn re-raises SIGTERM once it has shut down, so the API dies by signal
and Python's exit handlers never run. A normal close therefore stops the server from the FastAPI
shutdown hook, and the server also watches its owner for the cases where no hook can run.
"""

from __future__ import annotations

import os

from server import subprocess_boundary as subprocess
from server.registry import deps

# The desktop supervisor kills the API five seconds after asking it to close.
STOP_SECONDS = 1.0

# Runs inside the managed runtime's own Python, before its launcher. It is passed on the command line because
# installed runtimes keep a pinned launcher copy and release bundles hold no loose server source files.
_OWNED_LAUNCH = """
import os, runpy, sys, threading, time
owner = int(sys.argv[1])
def watch_owner():
    while os.getppid() == owner:
        time.sleep(1)
    os._exit(130)
threading.Thread(target=watch_owner, name="scena-owner-watchdog", daemon=True).start()
sys.argv = sys.argv[2:]
sys.path[0] = os.path.dirname(os.path.abspath(sys.argv[0]))
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def owned_command(command: list[str]) -> list[str]:
    """Make a ``[python, launcher]`` runtime exit by itself once this API process is gone.

    A bare executable (the ``SCENA_OMLX_EXECUTABLE`` development override) cannot carry the watch.
    """
    if len(command) != 2:
        return command
    python, launcher = command
    return [python, "-c", _OWNED_LAUNCH, str(os.getpid()), launcher]


@deps.app.on_event("shutdown")
def stop_local_llm_for_exit() -> None:
    """Stop the server without the runtime lock, which a running load may hold for longer than closing allows."""
    from server.modules import local_llm_runtime

    process = local_llm_runtime.RUNTIME_PROCESS
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=STOP_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=STOP_SECONDS)
