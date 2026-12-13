"""Download and install a newer Tycho, only when the player presses the button (#299).

ADR 18's updater: the window's Download and install fetches the release's installer
from GitHub, checks it byte for byte against the SHA-256 GitHub lists for it, and,
once Tycho has quit and let go of its single-instance lock, runs it. Never in the
background, and never while the game is in front (the window's part, in
``desktop/bridge/updates_page.py``).

The installer isn't code-signed yet (#9), so the check proves the file is the one
uploaded to Tycho's own release, not who built it. Signing adds that later.

A download that doesn't match is deleted, never run. Only the newest installer is kept,
in ``paths.updates_dir()``; Windows' own installer (Inno Setup) does the rest, as when
the player runs it by hand, and keeps the player's files (they live elsewhere).
"""

import contextlib
import hashlib
import logging
import subprocess
import threading
from collections.abc import Callable, Generator, Iterator
from pathlib import Path

import httpx2

from tycho.updates import USER_AGENT, Installer, UpdateError

log = logging.getLogger(__name__)

CHUNK_BYTES = 1 << 20
TIMEOUT_SECONDS = 30.0
INSTALLER_ARGS = ("/SP-",)
"""Inno Setup's "This will install..." question is skipped; every other page shows."""
_DETACHED = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP

type Fetch = Callable[[str], contextlib.AbstractContextManager[Iterator[bytes]]]
"""Opens ``url`` and gives its bytes in pieces (``fetch``; a stand-in in tests)."""


class Mismatch(UpdateError):
    """The download wasn't the file the release lists: deleted, never run."""


class Cancelled(UpdateError):
    """The player pressed Cancel."""


@contextlib.contextmanager
def fetch(url: str) -> Generator[Iterator[bytes]]:
    """The bytes at ``url``, following GitHub's redirect to its download servers. Only
    HTTPS, from start to end."""
    headers = {"User-Agent": USER_AGENT, "Accept": "application/octet-stream"}
    try:
        with (
            httpx2.Client(headers=headers, timeout=TIMEOUT_SECONDS, follow_redirects=True) as c,
            c.stream("GET", url) as response,
        ):
            if response.url.scheme != "https":
                raise UpdateError("the download left HTTPS")
            response.raise_for_status()
            yield response.iter_bytes(CHUNK_BYTES)
    except httpx2.HTTPError as e:
        raise UpdateError(str(e) or type(e).__name__) from e


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def matches(path: Path, installer: Installer) -> bool:
    """Whether the file at ``path`` is the release's installer: its size and SHA-256."""
    try:
        return path.stat().st_size == installer.size and sha256_of(path) == installer.sha256
    except OSError:
        return False


def download(
    installer: Installer,
    folder: Path,
    *,
    get: Fetch = fetch,
    progress: Callable[[int], None] = lambda _done: None,
    cancelled: Callable[[], bool] = lambda: False,
) -> Path:
    """The installer in ``folder``, downloaded and checked; raises ``Mismatch`` (the
    file is deleted) or ``UpdateError``. An installer already there and matching isn't
    downloaded again; older ones are deleted. ``progress`` hears the bytes so far."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / installer.name
    for old in folder.glob("TychoSetup-*"):
        if old != target:
            old.unlink(missing_ok=True)
    if matches(target, installer):
        progress(installer.size)
        return target
    part = folder / f"{installer.name}.part"
    digest = hashlib.sha256()
    done = 0
    try:
        with get(installer.url) as chunks, part.open("wb") as out:
            for chunk in chunks:
                if cancelled():
                    raise Cancelled("cancelled")
                done += len(chunk)
                if done > installer.size:
                    raise Mismatch("it's bigger than the release says")
                digest.update(chunk)
                out.write(chunk)
                progress(done)
        if done != installer.size:
            raise Mismatch(f"it stopped at {done} of {installer.size} bytes")
        if digest.hexdigest() != installer.sha256:
            raise Mismatch("its SHA-256 isn't the release's")
        part.replace(target)
    except BaseException:
        part.unlink(missing_ok=True)
        target.unlink(missing_ok=True)
        raise
    log.info("Downloaded and checked %s (%d bytes)", installer.name, installer.size)
    return target


def run_installer(path: Path) -> None:
    """Start the installer on its own, so it outlives this Tycho."""
    subprocess.Popen(  # noqa: S603 - our own checked file, no shell
        [str(path), *INSTALLER_ARGS], creationflags=_DETACHED, close_fds=True
    )


class AfterExit:
    """The installer to run once Tycho has quit: Inno Setup waits for Tycho's lock
    (``AppMutex`` in packaging/tycho.iss), so it starts after ``SingleInstance`` lets
    go (``start/run.py``)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._waiting: tuple[Path, Installer] | None = None

    def install(self, path: Path, installer: Installer) -> None:
        with self._lock:
            self._waiting = (path, installer)

    def forget(self) -> None:
        with self._lock:
            self._waiting = None

    @property
    def waiting(self) -> bool:
        with self._lock:
            return self._waiting is not None

    def run(self, start: Callable[[Path], None] = run_installer) -> bool:
        """Run the waiting installer, checked once more first (it sat on disk). Never
        raises: Tycho is closing anyway. False if nothing ran."""
        with self._lock:
            waiting, self._waiting = self._waiting, None
        if waiting is None:
            return False
        path, installer = waiting
        if not matches(path, installer):
            log.error("The downloaded installer changed on disk, so it wasn't run")
            path.unlink(missing_ok=True)
            return False
        try:
            start(path)
        except OSError:
            log.exception("Couldn't start the installer %s", path)
            return False
        log.info("Started the installer %s", path.name)
        return True


after_exit = AfterExit()
"""The one Tycho process's installer to run as it ends."""
