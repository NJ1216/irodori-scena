"""Streaming SHA-256 identities for local files."""
from __future__ import annotations

import hashlib
from collections.abc import Iterable
from pathlib import Path


def _update_from_file(digest: "hashlib._Hash", path: Path) -> None:
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)


def file_sha256(path: Path) -> str:
    """Hex SHA-256 of one file, read in blocks so large assets never sit in memory."""
    return files_sha256([path])


def files_sha256(paths: Iterable[Path]) -> str:
    """One hex SHA-256 over the concatenated bytes of several files, in the order given."""
    digest = hashlib.sha256()
    for path in paths:
        _update_from_file(digest, path)
    return digest.hexdigest()
