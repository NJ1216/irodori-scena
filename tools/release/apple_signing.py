"""Apple guards for public snapshots, switched per repository. Findings name a file and a category, never a value.

`release-private.json` holds the switches under `github_guards`:
- `block_dmg` (on unless set to false): built Apple apps, disk images and GitHub workflows that sign or package them
  never publish.
- `apple_identity_guard` (off unless set to true): signing files, identity traces and this Mac's real signing values (Team ID,
  certificate user ID, holder name and email, signing identity, Apple ID) never publish. The values are read
  at run time from the owner-local settings file outside every repository and the login keychain, never stored.
`guard <export> --terms <file> [--block-dmg] [--identity]` is the pre-push check of an exported snapshot: every commit
to be pushed, each whole tree, file names and message; a missing terms file or, with the identity guard on, unreadable
signing values stop it (fail closed).
"""
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath

SETTINGS_FILE = Path(os.environ.get("APPLE_SIGNING_SETTINGS", Path.home() / ".config" / "apple-signing" / "signing.env"))
SETTING_KEYS = ("APPLE_TEAM_ID", "APPLE_SIGNING_IDENTITY", "APPLE_ID")
CERTIFICATE_NAMES = ("Developer\x20ID", "Apple Development", "Apple Distribution", "Mac Developer", "3rd Party Mac Developer")
SUBJECT_CODE = re.compile(r"\b(?:OU|UID)\s*=\s*([A-Z0-9]{10})\b")
SUBJECT_ORGANIZATION = re.compile(r"\bO\s*=\s*([^,/\n]+)")
SUBJECT_COMMON = re.compile(r"\bCN\s*=\s*[^:,/\n]+:\s*([^,/\n(]+?)\s*\(")
IDENTITY_CODE = re.compile(r"\(([A-Z0-9]{10})\)")
DISTRIBUTION_SUFFIXES = (".dmg", ".ipa")
BUNDLE_DIRS = (".xcarchive", ".app")
SIGNING_SUFFIXES = (".cer", ".p12", ".p8", ".pfx", ".provisionprofile", ".mobileprovision", ".certsigningrequest",
                    ".keychain", ".keychain-db")
SIGNING_FILES = {"exportoptions.plist"}
# Patterns avoid spelling their own targets literally, so this published file never matches itself.
IDENTITY_RULES = {
    # An Xcode-style file header naming its author ("//  Created by <name> on <date>").
    "author-file-header": re.compile(rb"^[ \t]*//[ \t]+Created by [^\n]+ on [0-9]{1,4}[/.-][0-9]{1,2}[/.-][0-9]{1,4}", re.M),
    "apple-signing-identity": re.compile(
        rb"Developer[ ]ID|(?:Apple Development|Apple Distribution|Mac Developer|3rd Party Mac Developer [A-Za-z]+)\s*:[^\n]{0,120}\([A-Z0-9]{10}\)"),
    "apple-team-id": re.compile(
        rb"(?i:DEVELOPMENT_TEAM|TeamIdentifier|team[_-]?id|--team-id)[\"']?\s*(?:[=:]|</key>\s*<string>|\s)\s*[\"']?[A-Z0-9]{10}(?![A-Za-z0-9])"),
    "apple-credential": re.compile(rb"\bAPPLE_[A-Z0-9_]+[\"']?\s*[=:]\s*[\"']?(?![\s\"'$%{\\]|$)|secrets[.]APPLE_", re.M),
}
XCCONFIG_SIGNING = re.compile(rb"^\s*(?:CODE_SIGN_IDENTITY|DEVELOPMENT_TEAM|PROVISIONING_PROFILE(?:_SPECIFIER)?)\b[^=\n]*=[ \t]*[^\s]", re.M)
WORKFLOW = re.compile(r"^\.github/workflows/[^/]+\.ya?ml$")
WORKFLOW_DISTRIBUTION = re.compile(rb"\b(?:codesign|notarytool|altool|stapler|productsign|security\s+(?:import|create-keychain))\b|[.](?:dmg|xcarchive|ipa)\b")


def switches(root):
    """(block_dmg, apple_identity_guard): disk images stay off GitHub unless release-private.json switches it off;
    the identity guard is on only when release-private.json turns it on."""
    path = Path(root) / "release-private.json"
    guards = json.loads(path.read_text()).get("github_guards", {}) if path.is_file() else {}
    return guards.get("block_dmg", True) is not False, guards.get("apple_identity_guard") is True


def parts(name):
    return [part.lower() for part in PurePosixPath(name.replace("\\", "/")).parts]


def distribution_path(name):
    """Disk images, iOS archives and files inside .app or .xcarchive bundles."""
    names = parts(name)
    return bool(names) and (names[-1].endswith(DISTRIBUTION_SUFFIXES) or any(part.endswith(BUNDLE_DIRS) for part in names[:-1]))


def signing_path(name):
    """Certificates, keys, provisioning profiles and export options."""
    names = parts(name)
    return bool(names) and (names[-1].endswith(SIGNING_SUFFIXES) or names[-1] in SIGNING_FILES)


def distribution_findings(name, data):
    return ["workflow-apple-distribution"] if WORKFLOW.match(name.replace("\\", "/")) and WORKFLOW_DISTRIBUTION.search(data) else []


def identity_findings(name, data):
    kinds = [kind for kind, pattern in IDENTITY_RULES.items() if pattern.search(data)]
    if name.lower().endswith(".xcconfig") and XCCONFIG_SIGNING.search(data):
        kinds.append("xcconfig-signing")
    return kinds


def file_findings(name, data, block_dmg, identity):
    """Kinds for one published file under the repository's switches; no exception can silence them."""
    if block_dmg and distribution_path(name):
        return ["apple-distribution-file"]
    if identity and signing_path(name):
        return ["apple-signing-file"]
    return (distribution_findings(name, data) if block_dmg else []) + (identity_findings(name, data) if identity else [])


def subject_values(subject):
    """Team ID, certificate user ID, holder name (whole and each part) and the name or email in a developer certificate."""
    if not re.search(r"\bUID\s*=", subject):
        return []  # Apple's own intermediate certificates (O=Apple Inc.) carry no developer UID.
    values = SUBJECT_CODE.findall(subject)
    for holder in SUBJECT_ORGANIZATION.findall(subject) + SUBJECT_COMMON.findall(subject):
        holder = holder.strip()
        values.append(holder)
        values += [part for part in holder.split() if len(part) >= (4 if part.isascii() else 2)]
    return values


def settings_values(path=SETTINGS_FILE):
    path = Path(path)
    if not path.is_file():
        return []
    values = []
    for line in path.read_text(encoding="utf-8").splitlines():
        key, _, value = line.strip().partition("=")
        value = value.strip().strip("\"'")
        if key.strip() in SETTING_KEYS and value and not line.lstrip().startswith("#"):
            values += [value, *IDENTITY_CODE.findall(value)]
    return values


def keychain_values():
    """Team IDs (OU) and certificate user IDs (UID) of Apple code-signing certificates in the keychain."""
    if not (shutil.which("security") and shutil.which("openssl")):
        return []
    values = []
    for name in CERTIFICATE_NAMES:
        found = subprocess.run(["security", "find-certificate", "-a", "-p", "-c", name], capture_output=True, text=True)
        for pem in re.findall(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", found.stdout, re.S):
            subject = subprocess.run(["openssl", "x509", "-noout", "-subject"], input=pem, capture_output=True, text=True)
            values += subject_values(subject.stdout) if subject.returncode == 0 else []
    return values


def signing_values(settings_path=SETTINGS_FILE):
    return list(dict.fromkeys(v for v in [*settings_values(settings_path), *keychain_values()] if len(v) >= (4 if v.isascii() else 2)))


def value_hit(data, values):
    lowered = data.lower()
    return any(value.encode().lower() in lowered for value in values if value)


def required_signing_values(settings_path=None):
    """This Mac's signing values for an active identity guard; stops (fail closed) when none can be read."""
    values = signing_values(SETTINGS_FILE if settings_path is None else settings_path)
    if not values:
        raise SystemExit("The Apple identity guard is on, but no signing values could be read from the keychain or the "
                         "owner-local signing settings file; refusing to continue. Restore them, or switch "
                         "apple_identity_guard off in release-private.json only if the owner decides to publish.")
    return values


def read_private_terms(path):
    """Owner-local private terms: one per line, surrounding spaces and blank or `#` comment lines ignored; None if absent."""
    path = Path(path)
    if not path.is_file():
        return None
    lines = (line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def git_output(export, *args, data=None):
    return subprocess.run(["git", "-C", str(export), *args], check=True, capture_output=True, input=data).stdout


def read_blobs(export, shas):
    """{sha: bytes} read in one git cat-file call."""
    shas = sorted(set(shas))
    batch = git_output(export, "cat-file", "--batch", data="".join(f"{sha}\n" for sha in shas).encode()) if shas else b""
    blobs, position = {}, 0
    for sha in shas:
        end = batch.index(b"\n", position)
        size = int(batch[position:end].split()[2])
        blobs[sha] = batch[end + 1:end + 1 + size]
        position = end + 2 + size
    return blobs


def commit_tree(export, commit):
    """{path: blob sha} of every file in one commit (submodule entries have no bytes and are skipped)."""
    listing = git_output(export, "ls-tree", "-r", "-z", commit)
    entries = {}
    for item in listing.split(b"\0"):
        if item:
            meta, name = item.split(b"\t", 1)
            if meta.split()[1] == b"blob":
                entries[name.decode()] = meta.split()[2].decode()
    return entries


ZERO = "0" * 40


def pending_commits(export, updates=None):
    """Every commit a push would send: for each pre-push line (local ref, local sha, remote ref, remote sha) the commits
    reachable from the local sha and not from the remote sha; without lines, those not on any remote-tracking branch."""
    commits = []
    for local, remote in updates if updates is not None else [("HEAD", ZERO)]:
        if set(local) == {"0"}:
            continue  # a deletion sends no commit
        known = set(remote) != {"0"} and subprocess.run(["git", "-C", str(export), "cat-file", "-e", f"{remote}^{{commit}}"],
                                                        capture_output=True).returncode == 0
        exclude = [f"^{remote}"] if known else ["--not", "--remotes"]
        commits += git_output(export, "rev-list", local, *exclude).decode().split()
    return list(dict.fromkeys(commits))


def withheld(name):
    """Label for a file whose own name contains a private value: reported without spelling the name."""
    return "path-sha256:" + hashlib.sha256(name.encode()).hexdigest()[:12]


def term_hit(data, terms):
    lowered = data.lower()
    return any(term.encode().lower() in lowered for term in terms if term)


def guard(export, block_dmg, identity, values=None, terms=(), commits=None):
    """Findings for every commit to be pushed (each whole tree, file names and message); empty means it may be pushed.
    values: this Mac's Apple signing values (identity guard); terms: the owner's private terms, always checked."""
    values = (required_signing_values() if identity else []) if values is None else values
    commits = pending_commits(export) if commits is None else commits
    findings, seen, blobs = [], set(), {}

    def add(name, kind):
        if (name, kind) not in seen:
            seen.add((name, kind))
            findings.append({"file": name, "kind": kind})

    for commit in commits:
        entries = commit_tree(export, commit)
        blobs.update(read_blobs(export, set(entries.values()) - set(blobs)))
        for name, sha in entries.items():
            data, path = blobs[sha], name.encode()
            # A name that itself holds a value or term is reported withheld, so the refusal never prints it.
            named = (identity and value_hit(path, values)) or term_hit(path, terms)
            label = withheld(name) if named else name
            kinds = file_findings(name, data, block_dmg, identity)
            if kinds or (identity and value_hit(data + b"\n" + path, values)):
                add(label, kinds[0] if kinds else "apple-signing-value")
            if term_hit(path, terms):
                add(label, "private-term-in-path")
            if term_hit(data, terms):
                add(label, "private-term")
        author_and_message = git_output(export, "log", "-1", "--format=%an%n%ae%n%B", commit)
        message = git_output(export, "log", "-1", "--format=%B", commit)
        if identity and (identity_findings("commit-message", author_and_message) or value_hit(author_and_message, values)):
            add("commit-message", "apple-signing-value")
        if term_hit(message, terms):
            add("commit-message", "private-term")
    return findings


def install_pre_push(export, hooks, block_dmg, identity, terms_file):
    """Make a plain `git push` from the export run the guard first; the hook folder stays outside the snapshot."""
    flags = " --block-dmg" * block_dmg + " --identity" * identity
    hooks.mkdir()
    hook = hooks / "pre-push"
    command = f"{shlex.quote(sys.executable)} {shlex.quote(str(Path(__file__).resolve()))}"
    hook.write_text(f"#!/bin/sh\nexec {command} guard \"$(git rev-parse --show-toplevel)\" "
                    f"--terms {shlex.quote(str(Path(terms_file).resolve()))}{flags}\n")
    hook.chmod(0o755)
    subprocess.run(["git", "-C", str(export), "config", "core.hooksPath", str(hooks)], check=True)


USAGE = "usage: apple_signing.py guard <export> --terms <private-terms file> [--block-dmg] [--identity]"


def main(argv, stdin):
    """Pre-push entry point: refuses (exit 1) unless every pushed commit is clean; never prints a found value."""
    if len(argv) < 2 or argv[0] != "guard" or "--terms" not in argv[2:]:
        raise SystemExit(USAGE)
    options = argv[2:]
    at = options.index("--terms")
    if at + 1 >= len(options) or not set(options[:at] + options[at + 2:]) <= {"--block-dmg", "--identity"}:
        raise SystemExit(USAGE)
    terms = read_private_terms(options[at + 1])
    if terms is None:
        raise SystemExit("The owner's private terms file is missing; push refused")
    identity = "--identity" in options
    values = required_signing_values() if identity else []
    lines = [line.split() for line in stdin if line.strip()]
    updates = [(fields[1], fields[3]) for fields in lines if len(fields) == 4] if lines else None
    problems = guard(Path(argv[1]), "--block-dmg" in options, identity, values, terms, pending_commits(Path(argv[1]), updates))
    if problems:
        print("Private or Apple data in the commits to push; push refused:", *(f"{p['file']} ({p['kind']})" for p in problems),
              sep="\n  ", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main(sys.argv[1:], sys.stdin)
