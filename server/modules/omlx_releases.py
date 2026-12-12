"""GitHub Releases of the oMLX runtime: the published list and the tag-to-commit resolution."""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from server.app_deps import HTTPException

REPOSITORY = "jundot/omlx"


def _github(path: str) -> Any:
    base = os.getenv("SCENA_OMLX_GITHUB_API", "https://api.github.com").rstrip("/")
    request = urllib.request.Request(
        base + path, headers={"Accept": "application/vnd.github+json", "User-Agent": "irodori-scena"}
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode())


def list_omlx_releases() -> list[dict[str, Any]]:
    try:
        releases = _github(f"/repos/{REPOSITORY}/releases?per_page=100")
    except (OSError, ValueError, urllib.error.HTTPError) as error:
        raise HTTPException(status_code=502, detail=f"GitHub Releasesを取得できませんでした: {error}") from error
    return [
        {
            "tag": x["tag_name"],
            "name": x.get("name") or x["tag_name"],
            "prerelease": bool(x.get("prerelease")),
            "publishedAt": x.get("published_at"),
        }
        for x in releases
        if isinstance(x, dict) and not x.get("draft") and x.get("tag_name")
    ]


def _resolve_release(tag: str) -> tuple[dict[str, Any], str]:
    release = _github(f"/repos/{REPOSITORY}/releases/tags/{urllib.parse.quote(tag, safe='')}")
    if release.get("draft") or release.get("tag_name") != tag:
        raise HTTPException(422, "公開済みoMLX Releaseではありません。")
    target = _github(f"/repos/{REPOSITORY}/git/ref/tags/{urllib.parse.quote(tag, safe='')}").get("object", {})
    if target.get("type") == "tag":
        target = _github(f"/repos/{REPOSITORY}/git/tags/{target.get('sha')}").get("object", {})
    commit = str(target.get("sha", ""))
    if target.get("type") != "commit" or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise HTTPException(502, "Releaseのcommitを検証できませんでした。")
    return release, commit
