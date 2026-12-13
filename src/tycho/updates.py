"""Is there a newer Tycho? One small request to GitHub's releases API (#9).

Tycho never updates itself on its own: it says a newer version is out, and the player
either gets it from the release page or presses Download and install in the window
(``tycho.updater``, #299), which needs the release's installer, as ``Installer``.
Anything that goes wrong (offline, GitHub down, rate limited, no releases yet) means no
message, never an error: it mustn't stop Tycho starting. Turn it off with
``check_for_updates = false``.
"""

import logging
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

import httpx2

log = logging.getLogger(__name__)

REPO = "benshapyro/tycho-ai"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
USER_AGENT = f"Tycho (+https://github.com/{REPO})"
TIMEOUT_SECONDS = 5.0

_VERSION = re.compile(r"v?(\d+(?:\.\d+)*)")
_PRE_RELEASE = re.compile(r"v?(\d+(?:\.\d+)*)[-.]?(?:a|b|rc|alpha|beta|pre|dev)\.?\d*", re.I)
_POST_RELEASE = re.compile(r"v?(\d+(?:\.\d+)*)[-.]?post\.?\d*", re.I)


class UpdateError(Exception):
    """GitHub couldn't be asked, or answered with something unexpected."""


class RateLimited(UpdateError):
    """GitHub answered, but won't say more for now (403 or 429): the PC is online (#376)."""


MAX_INSTALLER_BYTES = 1 << 30
"""No Tycho installer comes near 1 GB (1.0's is 197 MB): a bigger one isn't offered."""
_SHA256 = re.compile(r"sha256:([0-9a-f]{64})")


@dataclass(frozen=True)
class Installer:
    """A release's installer, as GitHub lists it: where it is, its size, and the SHA-256
    GitHub worked out when it was uploaded, which the download must match (#299)."""

    name: str
    url: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    installer: Installer | None = None
    """None when the release has no installer Tycho can check: the page is offered."""


def installer_of(data: Any, tag: str, version: str) -> Installer | None:
    """The release's ``TychoSetup-<version>.exe``, only from this repo's own release
    download address and only with GitHub's SHA-256 for it; else None. ``data`` is the
    releases API's answer: untrusted, so everything is checked."""
    name = f"TychoSetup-{version}.exe"
    url = f"https://github.com/{REPO}/releases/download/{tag}/{name}"
    if version_key(version) is None or tag not in (version, f"v{version}"):
        return None  # the version goes in a file name: digits and dots only
    assets = data.get("assets")
    if not isinstance(assets, list):
        return None
    for asset in cast(list[Any], assets):
        if not isinstance(asset, dict):
            continue
        found = cast(dict[str, Any], asset)
        if found.get("name") != name or found.get("browser_download_url") != url:
            continue
        if found.get("state", "uploaded") != "uploaded":
            return None
        size, digest = found.get("size"), found.get("digest")
        match = _SHA256.fullmatch(digest) if isinstance(digest, str) else None
        if type(size) is not int or not 0 < size <= MAX_INSTALLER_BYTES or match is None:
            return None
        return Installer(name=name, url=url, size=size, sha256=match.group(1))
    return None


def version_key(text: str) -> tuple[int, ...] | None:
    """``"v1.2.3"`` or ``"1.2.3+local"`` -> ``(1, 2, 3)``. Pre-releases (``1.2.0rc1``,
    ``1.2.0-beta``) and anything else -> None, so they're never offered."""
    match = _VERSION.fullmatch(text.strip().split("+")[0])
    if match is None:
        return None
    parts = [int(p) for p in match.group(1).split(".")]
    while len(parts) > 1 and parts[-1] == 0:  # 1.2 == 1.2.0
        parts.pop()
    return tuple(parts)


def _pre_release_key(text: str) -> tuple[int, ...] | None:
    """``"1.0.0rc1"`` or ``"v1.0.0-beta.2"`` -> ``(1,)``, the version it comes before."""
    match = _PRE_RELEASE.fullmatch(text.strip().split("+")[0])
    return None if match is None else version_key(match.group(1))


def is_newer(latest: str, current: str) -> bool:
    """Whether ``latest`` is a newer release than the Tycho running. A tester on a
    release candidate (``1.0.0rc1``) is told when ``1.0.0`` or later is out, since a
    pre-release comes before its own version; a pre-release is never offered. A
    post-release (``1.0.0.post1``) hears of anything newer than its own version."""
    new = version_key(latest)
    if new is None:
        return False
    old = version_key(current)
    if old is not None:
        return new > old
    before = _pre_release_key(current)
    if before is not None:
        return new >= before
    after = _POST_RELEASE.fullmatch(current.strip().split("+")[0])  # 1.0.0.post1 is 1.0.0's
    base = None if after is None else version_key(after.group(1))
    return base is not None and new > base


def latest_json(url: str) -> Any:
    """The JSON at ``url``, or None for 404 (no release published yet)."""
    headers = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
    try:
        with httpx2.Client(headers=headers, timeout=TIMEOUT_SECONDS) as client:
            response = client.get(url)
            if response.status_code == 404:
                return None
            if response.status_code in (403, 429):
                raise RateLimited(f"GitHub answered {response.status_code}")
            response.raise_for_status()
            return response.json()
    except (httpx2.HTTPError, ValueError) as e:
        raise UpdateError(str(e) or type(e).__name__) from e


def latest_release(get: Callable[[str], Any] = latest_json) -> Release | None:
    """The latest published release, or None if there isn't one yet."""
    data = get(LATEST_URL)
    if data is None:
        return None
    try:
        if data.get("draft") or data.get("prerelease"):
            return None
        tag = str(data["tag_name"])
        version = tag.lstrip("v")
        return Release(
            version=version, url=str(data["html_url"]), installer=installer_of(data, tag, version)
        )
    except (AttributeError, KeyError) as e:
        raise UpdateError(f"unexpected answer from GitHub: {e}") from e


def newer_release(current: str, get: Callable[[str], Any] = latest_json) -> Release | None:
    """The latest release if it's newer than ``current``; else None."""
    release = latest_release(get)
    return release if release is not None and is_newer(release.version, current) else None


def announce_in_background(
    current: str, get: Callable[[str], Any] = latest_json, say: Callable[[str], None] = log.warning
) -> threading.Thread:
    """Check without holding up startup, and say so if there's a newer Tycho."""

    def check() -> None:
        try:
            release = newer_release(current, get)
        except UpdateError as e:
            log.debug("Couldn't check for a newer Tycho: %s", e)
            return
        if release is not None:
            say(f"Tycho {release.version} is out (you have {current}): {release.url}")

    thread = threading.Thread(target=check, name="tycho-update-check", daemon=True)
    thread.start()
    return thread
