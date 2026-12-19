from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from server.modules import error_log


# Built at run time so the release privacy audit does not read these synthetic fixtures as real addresses.
POSIX_USERS = "/" + "Users"
WINDOWS_USERS = "C:\\" + "Users"
HOME = WINDOWS_USERS + "\\Taro Yamada"
AT = "@"
DATA = HOME + "\\AppData\\Roaming\\irodori-SCENA"
APP = "C:\\Program Files\\irodori SCENA"


class ScrubTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(error_log, "_identity", return_value=error_log.Identity(
            data_roots=(DATA,), app_roots=(APP,), home_roots=(HOME, POSIX_USERS + "/taro"), users=("tyamada",), hosts=("TARO-PC",)))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_paths_keep_only_app_owned_structure(self):
        text = (f'File "{DATA}\\tts\\engines\\abc\\.venv\\Lib\\site-packages\\torch\\nn\\functional.py", line 12\n'
                f'File "{APP}\\_internal\\server\\modules\\inference.py", line 3\n'
                f'opened {DATA}\\projects\\secret-play\\project.json\n'
                f'saved D:\\Scripts\\my-play.scena and {POSIX_USERS}/taro/Documents/play.scena and /Volumes/USB/play/x.wav\n')
        out = error_log.scrub(text)
        self.assertIn("<data>\\tts\\engines\\abc\\.venv\\Lib\\site-packages\\torch\\nn\\functional.py", out)
        self.assertIn("<app>\\_internal\\server\\modules\\inference.py", out)
        for leaked in ("Taro", "taro", "Yamada", "secret-play", "my-play", "Scripts", "Documents", "USB"):
            self.assertNotIn(leaked, out)
        self.assertIn("<data>\\<path>", out)
        self.assertIn("saved <path>", out)

    def test_identity_contact_secrets_and_japanese_text_are_removed(self):
        text = (f"RuntimeError: user tyamada on TARO-PC mail taro.yamada{AT}example.com "
                "key sk-ant-api03-abcdefghijklmnop hf_ABCDEFGHIJKLMNOPQRSTUV Bearer abc.def-ghi "
                "hash 0123456789abcdef0123456789abcdef0123 line 「こんにちは、花子さん」 failed")
        out = error_log.scrub(text)
        for leaked in ("tyamada", "TARO-PC", "example.com", "sk-ant", "hf_ABC", "abc.def-ghi", "0123456789abcdef", "こんにちは", "花子"):
            self.assertNotIn(leaked, out)
        for kept in ("RuntimeError:", "<user>", "<host>", "<email>", "<secret>", "<text>", "failed"):
            self.assertIn(kept, out)

    def test_review_regressions_doubled_separators_spaces_values_and_keys(self):
        cases = [
            "[Errno 2] No such file: '" + HOME.replace("\\", "\\\\") + "\\\\Documents\\\\My novel.txt'",
            '{"message": "' + DATA.replace("\\", "\\\\") + '\\\\projects\\\\p1\\\\x.wav"}',
            "open failed: D:\\My Stories\\Taro Yamada script.json",
            "open failed: \\\\server\\share\\My Folder\\Yamada.txt",
            f"open failed: {POSIX_USERS}/taro/My Project/Yamada b.wav",
            f"open failed: {DATA}\\projects\\My Story\\Yamada.json",
            "1 validation error [type=string_type, input_value='Alice Yamada', input_type=str]",
            "KeyError: 'Yamada'",
            "GET https://x.example/v1?key=AIzaSyA1234567890abcdefghijklmnopqrstuv0 api_key=gsk_abcdEFGH1234 http://bob:hunter2" + AT + "host/v1",
        ]
        for text in cases:
            with self.subTest(text=text):
                out = error_log.scrub(text)
                for leaked in ("Yamada", "Taro", "novel", "Stories", "Folder", "Project", "Story", "Alice", "AIza", "gsk_", "bob", "hunter2"):
                    self.assertNotIn(leaked, out)
        self.assertEqual(error_log.scrub("ModuleNotFoundError: No module named 'torchao'"), "ModuleNotFoundError: No module named 'torchao'")

    def test_code_file_names_in_a_frozen_traceback_survive(self):
        text = 'File "server\\modules\\take_tail_diagnostic.py", line 48, in f\nFile "starlette/routing.py", line 3\nKeyError: \'Alice\''
        out = error_log.scrub(text)
        self.assertIn('"server\\modules\\take_tail_diagnostic.py"', out)
        self.assertIn('"starlette/routing.py"', out)
        self.assertNotIn("Alice", out)

    def test_ascii_engine_messages_survive(self):
        text = "torch.OutOfMemoryError: CUDA out of memory. Tried to allocate 20.00 MiB (GPU 0; 8.00 GiB total capacity)"
        self.assertEqual(error_log.scrub(text), text)


class ThisMachineScrubTests(unittest.TestCase):
    def test_real_home_user_and_host_are_masked(self):
        import getpass
        import socket
        text = f'File "{Path.home() / "Documents" / "play.scena"}", user {getpass.getuser()} on {socket.gethostname()}'
        out = error_log.scrub(text)
        for leaked in (str(Path.home()), getpass.getuser(), "Documents", "play.scena"):
            self.assertNotIn(leaked, out)


class RecordTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        for patcher in (patch.object(error_log, "ERROR_LOG_DIR", self.folder),
                        patch.object(error_log, "_environment", return_value={"os": "test"})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def entries(self):
        today = self.folder / (time.strftime("%Y-%m-%d") + ".log")
        return [json.loads(line) for line in today.read_text(encoding="utf-8").splitlines()]

    def test_one_json_line_per_error_with_traceback_and_engine_output(self):
        try:
            raise ValueError("台詞「秘密」 is bad")
        except ValueError as error:
            error_log.record_error("POST /api/lines/{line_id}/generate", error, engine_output="Traceback\nRuntimeError: CUDA error: out of memory\n")
        [entry] = self.entries()
        self.assertEqual(entry["operation"], "POST /api/lines/{line_id}/generate")
        self.assertEqual(entry["errorType"], "ValueError")
        self.assertNotIn("秘密", json.dumps(entry, ensure_ascii=False))
        self.assertIn("test_error_log.py", entry["traceback"])
        self.assertIn("RuntimeError: CUDA error: out of memory", entry["engineOutput"])
        self.assertEqual(entry["environment"], {"os": "test"})
        self.assertRegex(entry["time"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")
        self.assertTrue(self.folder.joinpath(time.strftime("%Y-%m-%d") + ".log").is_file())

    def test_long_output_keeps_its_tail(self):
        error_log.record_error("tts generation", engine_output="step 10/40\n" * 2000 + "LastError: end")
        [entry] = self.entries()
        self.assertLessEqual(len(entry["engineOutput"]), error_log.TEXT_LIMIT)
        self.assertTrue(entry["engineOutput"].endswith("LastError: end"))

    def test_old_and_excess_files_are_removed_but_today_is_kept(self):
        old = self.folder / "2000-01-01.log"
        old.write_text("{}\n")
        os.utime(old, (time.time() - 15 * 86400,) * 2)
        big = [self.folder / f"2099-01-0{day}.log" for day in (1, 2)]
        for index, path in enumerate(big):
            path.write_bytes(b"x" * (3 * 1024 * 1024))
            os.utime(path, (time.time() - (10 - index) * 86400,) * 2)
        error_log.record_error("op")
        self.assertFalse(old.exists())
        self.assertFalse(big[0].exists())
        self.assertTrue(big[1].exists())
        self.assertEqual(len(self.entries()) , 1)

    def test_full_day_file_stops_growing(self):
        today = self.folder / (time.strftime("%Y-%m-%d") + ".log")
        today.write_bytes(b"x" * error_log.FOLDER_LIMIT_BYTES)
        error_log.record_error("op")
        self.assertEqual(today.stat().st_size, error_log.FOLDER_LIMIT_BYTES)

    def test_unwritable_folder_never_raises(self):
        blocker = self.folder / "file"
        blocker.write_text("")
        with patch.object(error_log, "ERROR_LOG_DIR", blocker / "error_log"):
            error_log.record_error("op", RuntimeError("x"))

    def test_environment_failure_never_raises(self):
        with patch.object(error_log, "_environment", side_effect=RuntimeError("probe")):
            error_log.record_error("op")
        [entry] = self.entries()
        self.assertEqual(entry["environment"], {})

    def test_recorded_mark(self):
        error = RuntimeError("x")
        self.assertFalse(error_log.is_recorded(error))
        error_log.mark_recorded(error)
        self.assertTrue(error_log.is_recorded(error))


if __name__ == "__main__":
    unittest.main()
