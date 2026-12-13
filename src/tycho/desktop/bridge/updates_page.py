"""About, the status checks and updates: whether a newer Tycho is out, opening its
release page, and Download and install (#299): only when the player presses it, never
while the game is in front."""

import logging
import threading
import time
from collections.abc import Mapping

from tycho import __version__, settings, updater, updates
from tycho.desktop import setup
from tycho.desktop.bridge.state import RELEASES_PAGE, UPDATE_SECONDS, State
from tycho.settings import SettingsError

log = logging.getLogger(__name__)


class UpdatesPage(State):
    def about(self) -> dict[str, object]:
        """``first_run``: Tycho is waiting for setup before it starts listening.
        ``ask_privacy``: the privacy questions a player set up before they existed was
        never asked (crash reports, looking at the game window), so the window opens on
        setup's Privacy step until the player answers (ADR 4, #199; ADR 14, #31).
        ``opening``: "try_it" the first time the window opens after a first run's
        setup, so it opens on setup's Try it, now that Tycho is listening (ADR 17)."""
        try:
            asks = setup.unasked(settings.load(self._path))
        except SettingsError:
            asks = ()  # the window says what's wrong with the file instead
        opening, self._opening = self._opening, ""  # once: reopened later, it's Home
        return {
            "version": __version__,
            "first_run": self._first_run,
            "ask_privacy": [] if self._first_run else list(asks),
            "can_quit": self._quit is not None,
            "opening": opening,
        }

    def quit(self) -> dict[str, object]:
        """Stop Tycho, as Quit on the tray's menu does (#424): the icon can be hidden
        among Windows' other icons, or gone. Any held key is let go first."""
        if self._quit is None:
            return {"ok": False, "problem": "Tycho isn't listening yet, so close this window."}
        log.info("Quit from the window")
        self._quit()
        return {"ok": True}

    def status(self) -> list[Mapping[str, str]]:
        """The same checks as ``tycho check``, quick ones only."""
        try:
            return list(self._findings())
        except Exception as e:  # a broken check must not break the page
            log.exception("The status checks failed")
            return [{"level": "fail", "what": "Checks", "detail": f"couldn't run: {e}", "fix": ""}]

    def check_updates(self, asked: object = True) -> dict[str, object]:
        """Is a newer Tycho out? ``asked`` is the player pressing Check for updates, so
        GitHub is asked even with ``check_for_updates`` off; the window's own check when
        it opens (``asked`` false) honours the setting, and is kept for an hour.

        ``state`` is ``newer``, ``latest``, ``none`` (no release yet), ``off`` or
        ``error``. With ``newer``, ``can_install`` says whether Download and install can
        get it: the release lists its installer with a SHA-256, and this Tycho can quit
        to let it run (not during first-run setup). Tycho never updates itself unasked."""
        current = __version__
        if asked is not True:
            try:
                if not settings.load(self._path).check_for_updates:
                    return {"state": "off", "current": current}
            except SettingsError:
                return {"state": "off", "current": current}
        now = time.monotonic()
        try:
            if asked is not True and self._checked and now - self._checked[0] < UPDATE_SECONDS:
                release = self._checked[1]  # an hour since the last check, not the clock's
            else:
                release = self._latest_release()
                self._checked = (now, release)
        except updates.RateLimited as e:
            log.debug("GitHub wouldn't say if a newer Tycho is out: %s", e)
            return {
                "state": "error",
                "current": current,
                "problem": "GitHub didn't answer. Try again later.",
            }
        except updates.UpdateError as e:
            log.debug("Couldn't check for a newer Tycho: %s", e)
            return {
                "state": "error",
                "current": current,
                "problem": "Couldn't reach GitHub to check. Is the PC online? Try again later.",
            }
        if release is None:
            return {"state": "none", "current": current}
        if updates.is_newer(release.version, current):
            self._release = release
            return {
                "state": "newer",
                "current": current,
                "latest": release.version,
                "can_install": release.installer is not None and self._quit is not None,
            }
        return {"state": "latest", "current": current, "latest": release.version}

    def open_release(self) -> dict[str, object]:
        """Open the newer release's page (its installer is there) in the player's browser.
        Only a page of Tycho's own releases: anything else opens the list of releases."""
        found = self._release.url if self._release is not None else ""
        url = found if found.startswith(RELEASES_PAGE + "/") else RELEASES_PAGE
        try:
            self._open_page(url)
        except Exception as e:
            log.warning("Couldn't open the browser: %s", e)
            return {"ok": False, "problem": f"Couldn't open the browser. The page is {url}"}
        return {"ok": True, "url": url}

    def install_update(self) -> dict[str, object]:
        """Download and install, pressed by the player (#299): downloads the newer
        release's installer on a thread of its own and checks its SHA-256; then Tycho
        quits and the installer runs. Pressed again once it's downloaded (it waited for
        the game to leave the front), it installs. Answers what ``update_progress`` does."""
        with self._update_lock:
            state = self._update["state"]
            if state in ("downloading", "installing"):
                return dict(self._update)
            if state == "ready":
                return self._install_now()
            release = self._release
            installer = release.installer if release is not None else None
            if release is None or installer is None or self._quit is None:
                return {
                    "state": "error",
                    "problem": "Tycho can't install this one itself. Use the release page.",
                }
            self._cancel_update.clear()
            self._update = {
                "state": "downloading",
                "version": release.version,
                "done": 0,
                "total": installer.size,
            }
            threading.Thread(
                target=self._download, args=(installer,), name="tycho-update", daemon=True
            ).start()
            return dict(self._update)

    def update_progress(self) -> dict[str, object]:
        """``state``: ``downloading`` (``done`` and ``total`` bytes), ``ready`` (downloaded
        and checked, waiting for the game to leave the front; ``unsure``: Tycho couldn't
        tell which window is in front, so it waits too), ``installing`` (Tycho is
        quitting so the installer can run), ``error`` (``problem``), or "" (nothing)."""
        with self._update_lock:
            return dict(self._update)

    def cancel_update(self) -> dict[str, object]:
        """Stop a download (what came so far is deleted), or one waiting to install."""
        self._cancel_update.set()
        with self._update_lock:
            if self._update["state"] == "ready":
                self._update, self._update_file = {"state": ""}, None
            return dict(self._update)

    def _download(self, installer: updates.Installer) -> None:
        def progress(done: int) -> None:
            with self._update_lock:
                self._update["done"] = done

        problem = ""
        path = None
        try:
            path = updater.download(
                installer,
                self._updates_folder,
                get=self._fetch,
                progress=progress,
                cancelled=self._cancel_update.is_set,
            )
        except updater.Cancelled:
            log.info("Update download cancelled")
            with self._update_lock:
                self._update = {"state": ""}
            return
        except updater.Mismatch as e:
            log.error("The downloaded installer didn't match the release (%s): deleted", e)
            problem = (
                "The download didn't match the release, so Tycho deleted it. "
                "Try again, or use the release page."
            )
        except updates.UpdateError as e:
            log.warning("Couldn't download the update: %s", e)
            problem = "The download didn't finish. Is the PC online? Try again."
        except OSError as e:
            log.warning("Couldn't save the update: %s", e)
            problem = f"Tycho couldn't save the download ({e.strerror or e}). Try again."
        except Exception:  # anything else: never left on "Downloading…" (#752)
            log.exception("The update download failed")
            problem = "The download didn't finish. Try again, or use the release page."
        with self._update_lock:
            if self._update_ended:
                return  # the window's session is over: a new one shows its own (#752)
            if problem or path is None:
                self._update = {"state": "error", "problem": problem or "Try again."}
                return
            if self._cancel_update.is_set():
                log.info("Update cancelled as its download finished")
                self._update = {"state": ""}  # Cancel pressed with the last piece: no quit
                return
            self._update_file = (path, installer)
            self._update["state"] = "ready"
            self._install_now()

    def _end_update(self) -> None:
        """This window's session is over: a new game was picked and Tycho restarts with a
        new window and bridge (#295). A download still going is cancelled and one waiting
        to install is forgotten, so no installer is left to run at a later quit (#752).
        One already installing stays: Tycho is quitting, which wins over a restart."""
        self._cancel_update.set()
        with self._update_lock:
            if self._update["state"] == "installing":
                return
            self._update_ended = True
            self._update, self._update_file = {"state": ""}, None

    def _install_now(self) -> dict[str, object]:
        """With the update lock held: quit, and run the installer once Tycho has let go
        of its lock. Never while the game is in front: then it waits for a press."""
        if self._update_file is None or self._quit is None:
            self._update = {"state": "error", "problem": "Download it again."}
            return dict(self._update)
        if self._update_ended:
            return {"state": ""}
        front = self._game_in_front()
        if front is not False:
            if front is None:
                log.info("Update downloaded; can't tell which window is in front, so it waits")
            else:
                log.info("Update downloaded; waiting until the game isn't in front")
            self._update["state"] = "ready"
            self._update["unsure"] = front is None
            return dict(self._update)
        path, installer = self._update_file
        self._after_exit.install(path, installer)
        self._update["state"] = "installing"
        self._update.pop("unsure", None)
        log.info("Quitting to install Tycho %s", self._update.get("version"))
        self._quit()
        return dict(self._update)
