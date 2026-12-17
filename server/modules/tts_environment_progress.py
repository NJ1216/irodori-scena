"""uv's plain-output download lines, read into an engine installation's environment progress."""
from __future__ import annotations

import re
from typing import Any

_UNITS = {"B": 1, "KiB": 1024, "MiB": 1024**2, "GiB": 1024**3}
# Without a terminal uv prints one line when a large download starts and one when it ends.
_STARTED = re.compile(r"^Downloading (\S+) \(([\d.]+)(B|KiB|MiB|GiB)\)$")
_FINISHED = re.compile(r"^Downloaded (\S+)$")


class UvDownloadProgress:
    """Publish counts and sizes of announced and finished downloads as state["environmentDownload"]."""

    def __init__(self, state: dict[str, Any]) -> None:
        self.state = state
        self.pending = ""
        self.sizes: dict[str, int] = {}
        self.finished: set[str] = set()
        self._publish()

    def feed(self, text: str) -> None:
        *lines, self.pending = (self.pending + text).split("\n")
        for line in lines:
            self._read(line.strip())
        self._publish()

    def _read(self, line: str) -> None:
        if started := _STARTED.match(line):
            self.sizes.setdefault(started[1], int(float(started[2]) * _UNITS[started[3]]))
        elif (finished := _FINISHED.match(line)) and finished[1] in self.sizes:
            self.finished.add(finished[1])

    def _publish(self) -> None:
        self.state["environmentDownload"] = {
            "announcedCount": len(self.sizes), "doneCount": len(self.finished),
            "announcedBytes": sum(self.sizes.values()), "doneBytes": sum(self.sizes[name] for name in self.finished),
        }
