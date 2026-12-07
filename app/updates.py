"""Is there a newer EF Image Tool? Asks GitHub which release is the latest.

The request carries the app's name and version and nothing else: nothing about the person or their pictures
is sent. Only the version number and the download links come back.
"""
from __future__ import annotations

import json
import platform
import re
import urllib.request
from typing import NamedTuple

REPO = "EFilkovsky/ef-image-tool"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
_INSTALLER = {False: re.compile(r"EF-Image-Tool-Setup-[0-9.]+\.exe"),            # x64
              True: re.compile(r"EF-Image-Tool-Setup-[0-9.]+-arm64\.exe")}      # Windows on ARM


class Release(NamedTuple):
    version: str     # "1.0.4"
    page: str        # the release's page on GitHub, with what is new
    installer: str   # direct link to the installer, or "" if the release has none


def parse_version(text) -> tuple[int, ...]:
    m = re.match(r"\s*v?(\d+(?:\.\d+)*)", str(text))
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def is_newer(latest: str, current: str) -> bool:
    a, b = parse_version(latest), parse_version(current)
    n = max(len(a), len(b))
    return bool(a) and a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def latest(current_version: str, timeout: float = 10, opener=urllib.request.urlopen,
           arm: bool | None = None) -> Release:
    """The latest published release, with the installer for this PC (Windows on ARM gets the ARM64 one when
    the release has it). Raises OSError (no connection, GitHub not answering) or ValueError (an answer that is
    not a release)."""
    if arm is None:
        arm = platform.machine().upper() == "ARM64"
    req = urllib.request.Request(LATEST_API, headers={  # noqa: S310 - a fixed https address
        "Accept": "application/vnd.github+json",
        "User-Agent": f"EF-Image-Tool/{current_version}"})
    with opener(req, timeout=timeout) as r:
        data = json.loads(r.read(2_000_000).decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("GitHub's answer is not a release")
    version = str(data.get("tag_name") or "").lstrip("vV")
    if not parse_version(version):
        raise ValueError("GitHub's answer has no version number")
    page = data.get("html_url") if str(data.get("html_url", "")).startswith("https://github.com/") else RELEASES_PAGE
    found = {}
    for a in data.get("assets") or []:
        if not isinstance(a, dict):
            continue
        name, url = str(a.get("name", "")), str(a.get("browser_download_url", ""))
        if url.startswith(f"https://github.com/{REPO}/releases/download/"):
            for kind, pattern in _INSTALLER.items():
                if pattern.fullmatch(name):
                    found.setdefault(kind, url)
    return Release(version, page, found.get(arm) or found.get(False, ""))
