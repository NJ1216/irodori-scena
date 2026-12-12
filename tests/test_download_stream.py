from __future__ import annotations

import scena_test_isolation  # noqa: F401
import io
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from server.modules import download_stream


class _Response(io.BytesIO):
    def __init__(self, payload: bytes, status: int) -> None:
        super().__init__(payload)
        self.status = status
        self.headers = {"Content-Length": str(len(payload))}

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()


class ResumableDownloadTests(unittest.TestCase):
    def run_download(self, partial: Path, response: _Response, cancel: threading.Event | None = None):
        requests: list[dict[str, str]] = []
        opened: list[int] = []
        sizes: list[int] = []

        def urlopen(request, timeout):
            requests.append(dict(request.header_items()))
            return response

        with patch.object(download_stream.urllib.request, "urlopen", urlopen):
            download_stream.resumable_download(
                "https://example.invalid/file", partial, cancel=cancel or threading.Event(),
                on_open=lambda _response, offset: opened.append(offset), on_chunk=sizes.append,
            )
        return requests, opened, sizes

    def test_range_response_appends_to_the_partial_file(self) -> None:
        with TemporaryDirectory() as directory:
            partial = Path(directory) / "file.part"
            partial.write_bytes(b"abc")
            requests, opened, sizes = self.run_download(partial, _Response(b"def", 206))
            self.assertEqual(requests[0]["Range"], "bytes=3-")
            self.assertEqual((opened, sizes, partial.read_bytes()), ([3], [3], b"abcdef"))

    def test_server_ignoring_range_restarts_from_zero(self) -> None:
        with TemporaryDirectory() as directory:
            partial = Path(directory) / "file.part"
            partial.write_bytes(b"abc")
            _requests, opened, _sizes = self.run_download(partial, _Response(b"whole", 200))
            self.assertEqual((opened, partial.read_bytes()), ([0], b"whole"))

    def test_cancel_raises_and_keeps_the_partial_file(self) -> None:
        with TemporaryDirectory() as directory:
            partial = Path(directory) / "file.part"
            cancel = threading.Event()
            cancel.set()
            with self.assertRaises(InterruptedError):
                self.run_download(partial, _Response(b"data", 200), cancel)
            self.assertTrue(partial.exists())


if __name__ == "__main__":
    unittest.main()
