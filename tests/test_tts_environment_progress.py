import scena_test_isolation  # noqa: F401
import sys
import unittest

from server.modules.tts_environment_commands import run_environment_command
from server.modules.tts_environment_progress import UvDownloadProgress


class UvDownloadProgressTests(unittest.TestCase):
    def test_counts_announced_and_finished_downloads_across_split_chunks(self):
        state = {}
        progress = UvDownloadProgress(state)
        progress.feed("Resolved 80 packages in 1.2s\nDownloading torch (2.3Gi")
        self.assertEqual(state["environmentDownload"], {"announcedCount": 0, "doneCount": 0, "announcedBytes": 0, "doneBytes": 0})
        progress.feed("B)\nDownloading numpy (12.5MiB)\r\nDownloading tiny (512KiB)\n Downloaded numpy\n")
        expected_total = int(2.3 * 1024**3) + int(12.5 * 1024**2) + 512 * 1024
        self.assertEqual(state["environmentDownload"], {
            "announcedCount": 3, "doneCount": 1, "announcedBytes": expected_total, "doneBytes": int(12.5 * 1024**2),
        })
        progress.feed(" Downloaded torch\n Downloaded numpy\n Downloaded unknown\nInstalled 80 packages in 3s\n")
        download = state["environmentDownload"]
        self.assertEqual((download["announcedCount"], download["doneCount"]), (3, 2))
        self.assertEqual(download["doneBytes"], int(2.3 * 1024**3) + int(12.5 * 1024**2))

    def test_reads_the_python_download_of_uv_venv(self):
        state = {}
        UvDownloadProgress(state).feed("Downloading cpython-3.10.19-windows-x86_64-none (21.0MiB)\n Downloaded cpython-3.10.19-windows-x86_64-none\n")
        self.assertEqual(state["environmentDownload"]["doneCount"], 1)


class EnvironmentCommandOutputTests(unittest.TestCase):
    def test_streams_output_while_the_command_runs(self):
        received = []
        code = "import time; print('Downloading a (1MiB)', flush=True); time.sleep(0.4); print(' Downloaded a', flush=True)"
        run_environment_command([sys.executable, "-c", code], timeout=10, on_output=received.append)
        self.assertEqual("".join(received).replace("\r\n", "\n"), "Downloading a (1MiB)\n Downloaded a\n")
        self.assertGreaterEqual(len(received), 2)


if __name__ == "__main__":
    unittest.main()
