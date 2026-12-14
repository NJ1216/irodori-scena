import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import apple_signing
from privacy import audit_file

# Fictional values assembled at run time: this published test never spells an identity literally.
TEAM = "AB" + "12CD34EF"
IDENTITY = "Developer" + " ID Application: Example Person (" + TEAM + ")"
DEVELOPMENT = "Apple " + "Development"
GIT_ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, env=GIT_ENV)


def git_out(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True, env=GIT_ENV).stdout.strip()


class ApplePathAndContentTest(unittest.TestCase):
    def audit(self, name, data, switches=(True, True)):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            return [finding["kind"] for finding in audit_file(Path(directory), name, apple_switches=switches)]

    def test_distribution_and_signing_files_follow_the_switches(self):
        for name in ["out/App_1.dmg", "a.ipa", "out/App.app/Contents/Info.plist", "x/App.xcarchive/Info.plist"]:
            self.assertEqual(self.audit(name, b"x"), ["apple-distribution-file"], name)
            self.assertEqual(self.audit(name, b"x", (False, True)), [], name)
        for name in ["certs/a.cer", "a.p12", "AuthKey.p8", "a.provisionprofile", "ExportOptions.plist", "a.certSigningRequest"]:
            self.assertEqual(self.audit(name, b"x"), ["apple-signing-file"], name)
            self.assertEqual(self.audit(name, b"x", (True, False)), [], name)
        self.assertEqual(self.audit("src-tauri/Info.plist", b"<plist/>"), [])

    def test_switch_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(apple_signing.switches(root), (True, False))
            (root / "release-private.json").write_text('{"github_guards": {"block_dmg": false, "apple_identity_guard": true}}')
            self.assertEqual(apple_signing.switches(root), (False, True))
        self.assertEqual(apple_signing.switches(Path(__file__).resolve().parents[2]), (True, True))

    def test_identity_team_credentials_and_headers(self):
        self.assertIn("apple-signing-identity", self.audit("a.md", IDENTITY.encode()))
        self.assertIn("apple-signing-identity", self.audit("a.md", b"Developer" + b" ID signing"))
        self.assertIn("apple-team-id", self.audit("a.json", ('"teamId": "' + TEAM + '"').encode()))
        self.assertIn("apple-credential", self.audit("a.env", ("APPLE_TEAM_ID=" + TEAM).encode()))
        self.assertIn("apple-credential", self.audit("a.yml", b"x: ${{ secrets." + b"APPLE_ID }}"))
        self.assertIn("author-file-header", self.audit("a.swift", b"//  Created by Some Person on 14/12/2026.\n"))
        self.assertIn("xcconfig-signing", self.audit("Release.xcconfig", b"DEVELOPMENT_TEAM = $(TEAM)\n"))
        self.assertEqual(self.audit("a.md", b"APPLE_TEAM_ID=$APPLE_TEAM_ID and Apple Silicon"), [])
        self.assertEqual(self.audit("a.md", IDENTITY.encode(), (True, False)), [])

    def test_github_workflow_signing_steps(self):
        name = ".github/workflows/x.yml"
        self.assertIn("workflow-apple-distribution", self.audit(name, b"run: xcrun notarytool submit a"))
        self.assertIn("workflow-apple-distribution", self.audit(name, b"path: bundle/dmg/App.dmg"))
        self.assertEqual(self.audit(name, b"run: pnpm validate"), [])

    def test_this_file_set_does_not_match_itself(self):
        for name in ["apple_signing.py", "privacy.py", "test_apple_signing.py"]:
            data = (Path(__file__).parent / name).read_bytes()
            self.assertEqual(apple_signing.file_findings("tools/release/" + name, data, True, True), [], name)


class AppleValuesTest(unittest.TestCase):
    def test_settings_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "signing.env"
            path.write_text(f"APPLE_TEAM_ID={TEAM}\nAPPLE_SIGNING_IDENTITY='{IDENTITY}'\n# APPLE_" + "ID=hidden\nAPPLE_NOTARY_" + "PROFILE=p\n")
            self.assertEqual(apple_signing.settings_values(path), [TEAM, IDENTITY, TEAM])

    def test_certificate_subject_values(self):
        subject = f"subject=UID=ZY98XW76VU, CN={DEVELOPMENT}: " + "someone" + f"@example.org (ZY98XW76VU), OU={TEAM}, O=山田 太郎, C=JP"
        values = apple_signing.subject_values(subject)
        for expected in ["ZY98XW76VU", TEAM, "someone" + "@example.org", "山田 太郎", "山田"]:
            self.assertIn(expected, values)
        self.assertEqual(apple_signing.subject_values("subject=CN=Developer" + " ID Certification Authority, OU=G2, O=Apple Inc., C=US"), [])

    def test_export_terms_include_this_macs_values(self):
        import export_source
        args = mock.Mock(private_terms=None, public_base=None)
        with mock.patch.object(apple_signing, "signing_values", return_value=[TEAM]):
            with mock.patch.object(apple_signing, "switches", return_value=(True, True)):
                self.assertEqual(export_source.publication_terms(args, {"files": []}), [TEAM])
            with mock.patch.object(apple_signing, "switches", return_value=(True, False)):
                self.assertEqual(export_source.publication_terms(args, {"files": []}), [])
        with mock.patch.object(apple_signing, "signing_values", return_value=[]), \
                mock.patch.object(apple_signing, "switches", return_value=(True, True)):
            with self.assertRaisesRegex(SystemExit, "no signing values could be read"):
                export_source.publication_terms(args, {"files": []})


class PrePushGuardTest(unittest.TestCase):
    PUB = ["-c", "user.name=Pub", "-c", "user.email=pub" + "@example.invalid"]

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.base = Path(self.directory.name)
        self.export, self.remote = self.base / "export", self.base / "public.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.remote)], check=True, env=GIT_ENV)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.export)], check=True, env=GIT_ENV)
        git(self.export, "remote", "add", "origin", str(self.remote))
        self.terms = self.base / "private-terms.txt"
        self.terms.write_text("# owner-local list\n\n  Hanako Example  \n")

    def tearDown(self):
        self.directory.cleanup()

    def commit(self, files, message="Source snapshot"):
        for name, data in files.items():
            path = self.export / name
            if data is None:
                git(self.export, "rm", "-q", name)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(data)
            git(self.export, "add", name)
        git(self.export, *self.PUB, "commit", "-q", "-m", message)

    def push(self, block_dmg=True, identity=False, env=None):
        hooks = self.base / "export.hooks"
        if hooks.exists():
            shutil.rmtree(hooks)
        apple_signing.install_pre_push(self.export, hooks, block_dmg, identity, self.terms)
        return subprocess.run(["git", "-C", str(self.export), "push", "-q", "origin", "main"], capture_output=True, text=True,
                              env={**GIT_ENV, **(env or {})})

    def remote_refs(self):
        return subprocess.run(["git", "-C", str(self.remote), "for-each-ref"], capture_output=True, text=True, env=GIT_ENV).stdout.strip()

    def test_guard_and_hook_refuse_a_real_value(self):
        self.commit({"README.md": "built by team " + TEAM.lower() + "\n"})
        self.assertEqual(apple_signing.guard(self.export, True, True, [TEAM]), [{"file": "README.md", "kind": "apple-signing-value"}])
        self.assertEqual(apple_signing.guard(self.export, True, False, [TEAM]), [])
        self.assertEqual(apple_signing.guard(self.export, True, True, ["unrelated-value"]), [])
        settings = self.base / "signing.env"
        settings.write_text(f"APPLE_TEAM_ID={TEAM}\n")
        pushed = self.push(identity=True, env={"APPLE_SIGNING_" + "SETTINGS": str(settings)})
        self.assertNotEqual(pushed.returncode, 0)
        self.assertIn("push refused", pushed.stderr)
        self.assertNotIn(TEAM, pushed.stderr)
        self.assertEqual(self.remote_refs(), "")

    def test_every_commit_to_push_is_checked_not_only_head(self):
        self.commit({"README.md": "public\n"}, "Seed")
        self.assertEqual(self.push().returncode, 0)
        self.commit({"out/App.dmg": "image", "notes.md": "by team " + TEAM + "\n"}, "Add")
        self.commit({"out/App.dmg": None, "notes.md": None}, "Remove again")
        self.assertEqual(apple_signing.guard(self.export, True, True, [TEAM], commits=["HEAD"]), [])
        found = apple_signing.guard(self.export, True, True, [TEAM])
        self.assertIn({"file": "out/App.dmg", "kind": "apple-distribution-file"}, found)
        self.assertIn({"file": "notes.md", "kind": "apple-signing-value"}, found)
        self.commit({"team-" + TEAM + ".txt": "x\n"}, "Named")
        self.assertIn({"file": apple_signing.withheld("team-" + TEAM + ".txt"), "kind": "apple-signing-value"},
                      apple_signing.guard(self.export, True, True, [TEAM]))
        self.assertEqual(len(apple_signing.pending_commits(self.export)), 3)
        before = self.remote_refs()
        pushed = self.push()
        self.assertNotEqual(pushed.returncode, 0)
        self.assertIn("out/App.dmg (apple-distribution-file)", pushed.stderr)
        self.assertEqual(self.remote_refs(), before)

    def test_already_published_commits_are_not_rechecked(self):
        self.commit({"README.md": "public\n"}, "Seed")
        self.assertEqual(self.push().returncode, 0)
        self.commit({"src/app.py": "print('public')\n"})
        self.assertEqual(apple_signing.pending_commits(self.export), [git_out(self.export, "rev-parse", "HEAD")])
        head, base = git_out(self.export, "rev-parse", "HEAD"), git_out(self.export, "rev-parse", "HEAD~1")
        self.assertEqual(apple_signing.pending_commits(self.export, [(head, base)]), [head])
        self.assertEqual(apple_signing.pending_commits(self.export, [("0" * 40, base)]), [])

    def test_hook_rechecks_private_terms_in_contents_names_and_message(self):
        self.commit({"docs/hanako example.md": "x\n", "README.md": "Thanks to HANAKO EXAMPLE\n"}, "Snapshot for hanako example")
        found = apple_signing.guard(self.export, True, False, [], apple_signing.read_private_terms(self.terms))
        self.assertIn({"file": apple_signing.withheld("docs/hanako example.md"), "kind": "private-term-in-path"}, found)
        self.assertIn({"file": "README.md", "kind": "private-term"}, found)
        self.assertIn({"file": "commit-message", "kind": "private-term"}, found)
        pushed = self.push(block_dmg=False)
        self.assertNotEqual(pushed.returncode, 0)
        self.assertIn("README.md (private-term)", pushed.stderr)
        self.assertIn("(private-term-in-path)", pushed.stderr)
        self.assertNotIn("hanako", pushed.stderr.lower())
        self.assertEqual(self.remote_refs(), "")

    def test_hook_refuses_when_the_private_terms_file_is_missing(self):
        self.commit({"README.md": "public\n"})
        self.terms.unlink()
        pushed = self.push()
        self.assertNotEqual(pushed.returncode, 0)
        self.assertIn("private terms file is missing", pushed.stderr)
        self.assertEqual(self.remote_refs(), "")

    def test_identity_guard_fails_closed_without_signing_values(self):
        self.commit({"README.md": "public\n"})
        missing = self.base / "no-signing.env"
        with mock.patch.object(apple_signing, "keychain_values", return_value=[]), \
                mock.patch.object(apple_signing, "SETTINGS_FILE", missing):
            with self.assertRaisesRegex(SystemExit, "no signing values could be read"):
                apple_signing.required_signing_values()
            with self.assertRaisesRegex(SystemExit, "no signing values could be read"):
                apple_signing.main(["guard", str(self.export), "--terms", str(self.terms), "--identity"], [])
            with self.assertRaisesRegex(SystemExit, "no signing values could be read"):
                apple_signing.guard(self.export, True, True)
            # Without the identity guard nothing needs to be read, and a clean commit passes.
            apple_signing.main(["guard", str(self.export), "--terms", str(self.terms), "--block-dmg"], [])

    def test_hook_usage_requires_a_terms_file(self):
        with self.assertRaisesRegex(SystemExit, "usage"):
            apple_signing.main(["guard", str(self.export), "--block-dmg"], [])
        with self.assertRaisesRegex(SystemExit, "usage"):
            apple_signing.main(["guard", str(self.export), "--terms", str(self.terms), "--force"], [])


class PrivateTermsFileTest(unittest.TestCase):
    def test_comments_blank_lines_and_spaces_are_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "terms.txt"
            path.write_text("\ufeff# comment\n\n  Taro Example \n\t山田\n   # indented comment\n", encoding="utf-8")
            self.assertEqual(apple_signing.read_private_terms(path), ["Taro Example", "山田"])
            self.assertIsNone(apple_signing.read_private_terms(Path(directory) / "missing.txt"))


if __name__ == "__main__":
    unittest.main()
