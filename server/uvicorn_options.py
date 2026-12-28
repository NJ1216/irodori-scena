"""Uvicorn options shared by every way SCENA starts the bundled API.

The API serves no WebSocket routes and runs on the standard asyncio loop. Naming both stops Uvicorn
from probing for optional packages: a leftover websockets or uvloop folder (an in-place Windows
install once left websockets/speedups.pyd behind) imports as an empty namespace and breaks startup.

An open progress stream never ends by itself, and Uvicorn waits for open connections without limit
before running shutdown hooks. The bound leaves the hooks time to finish inside the desktop supervisor's
five seconds. Development starts Uvicorn from its command line and repeats the value there.
"""

from typing import Any

UVICORN_OPTIONS: dict[str, Any] = {"loop": "asyncio", "ws": "none", "timeout_graceful_shutdown": 2}
