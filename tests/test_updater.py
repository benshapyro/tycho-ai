"""Download and install (#299): only the release's own installer, only when it matches
the SHA-256 GitHub lists, run only after Tycho quits, and never while the game is in
front."""

import contextlib
import hashlib
import threading
import time
from collections.abc import Generator, Iterator
from pathlib import Path
from typing import Any

import pytest

from tycho import updater, updates
from tycho.desktop.bridge import Bridge
from tycho.updates import Installer

PAYLOAD = b"MZ" + b"tycho installer " * 1000
SHA = hashlib.sha256(PAYLOAD).hexdigest()
TAG = "v99.0.0"
NAME = "TychoSetup-99.0.0.exe"
URL = f"https://github.com/benshapyro/tycho-ai/releases/download/{TAG}/{NAME}"
INSTALLER = Installer(name=NAME, url=URL, size=len(PAYLOAD), sha256=SHA)


def asset(**changes: Any) -> dict[str, Any]:
    found: dict[str, Any] = {
        "name": NAME,
        "browser_download_url": URL,
        "size": len(PAYLOAD),
        "digest": f"sha256:{SHA}",
        "state": "uploaded",
    }
    found.update(changes)
    return found


def release_json(*assets: dict[str, Any], tag: str = TAG) -> dict[str, Any]:
    return {
        "tag_name": tag,
        "html_url": f"https://github.com/benshapyro/tycho-ai/releases/tag/{tag}",
        "draft": False,
        "prerelease": False,
        "assets": list(assets),
    }


def serving(*bodies: bytes, chunk: int = 4096) -> tuple[updater.Fetch, list[str]]:
    """A stand-in download: each call gives the next body, in pieces."""
    asked: list[str] = []

    @contextlib.contextmanager
    def get(url: str) -> Generator[Iterator[bytes]]:
        body = bodies[min(len(asked), len(bodies) - 1)]
        asked.append(url)
        yield iter([body[i : i + chunk] for i in range(0, len(body), chunk)])

    return get, asked


# --- which installer is offered ----------------------------------------------------------


def test_the_release_s_installer_comes_with_github_s_sha256() -> None:
    release = updates.latest_release(lambda _url: release_json(asset()))
    assert release is not None
    assert release.installer == INSTALLER


@pytest.mark.parametrize(
    "changes",
    [
        {"name": "TychoSetup-98.0.0.exe"},  # another version's
        {"name": "evil.exe", "browser_download_url": URL.replace(NAME, "evil.exe")},
        {"browser_download_url": f"https://example.com/{NAME}"},  # not Tycho's release
        {"browser_download_url": URL.replace("benshapyro", "someone")},
        {"digest": None},  # nothing to check it against
        {"digest": "md5:abc"},
        {"digest": "sha256:" + "0" * 63},
        {"size": 0},
        {"size": updates.MAX_INSTALLER_BYTES + 1},
        {"size": "12"},
        {"state": "starter"},  # still uploading
    ],
)
def test_anything_else_is_never_offered(changes: dict[str, Any]) -> None:
    release = updates.latest_release(lambda _url: release_json(asset(**changes)))
    assert release is not None
    assert release.installer is None  # the release page is offered instead


def test_a_release_without_assets_still_says_it_is_out() -> None:
    data = release_json()
    del data["assets"]
    release = updates.latest_release(lambda _url: data)
    assert release == updates.Release("99.0.0", data["html_url"], None)


def test_a_tag_that_isn_t_a_plain_version_offers_no_installer() -> None:
    odd = "v99.0.0/../x"
    data = release_json(asset(browser_download_url=URL.replace(TAG, odd)), tag=odd)
    assert updates.installer_of(data, odd, odd.lstrip("v")) is None


# --- the download ---------------------------------------------------------------------------


def test_the_download_is_checked_and_kept(tmp_path: Path) -> None:
    get, asked = serving(PAYLOAD)
    seen: list[int] = []
    path = updater.download(INSTALLER, tmp_path, get=get, progress=seen.append)
    assert path == tmp_path / NAME
    assert path.read_bytes() == PAYLOAD
    assert asked == [URL]
    assert seen[-1] == len(PAYLOAD)
    assert not list(tmp_path.glob("*.part"))


def test_a_download_that_doesn_t_match_is_deleted_never_kept(tmp_path: Path) -> None:
    tampered = PAYLOAD[:-1] + b"!"
    get, _ = serving(tampered)
    with pytest.raises(updater.Mismatch):
        updater.download(INSTALLER, tmp_path, get=get)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("body", [PAYLOAD + b"more", PAYLOAD[:100]])
def test_a_download_of_the_wrong_size_is_deleted(tmp_path: Path, body: bytes) -> None:
    get, _ = serving(body)
    with pytest.raises(updater.Mismatch):
        updater.download(INSTALLER, tmp_path, get=get)
    assert list(tmp_path.iterdir()) == []


def test_a_cancelled_download_leaves_nothing(tmp_path: Path) -> None:
    get, _ = serving(PAYLOAD)
    with pytest.raises(updater.Cancelled):
        updater.download(INSTALLER, tmp_path, get=get, cancelled=lambda: True)
    assert list(tmp_path.iterdir()) == []


def test_an_installer_already_downloaded_isn_t_downloaded_again(tmp_path: Path) -> None:
    (tmp_path / NAME).write_bytes(PAYLOAD)
    (tmp_path / "TychoSetup-98.0.0.exe").write_bytes(b"old")
    get, asked = serving(PAYLOAD)
    assert updater.download(INSTALLER, tmp_path, get=get) == tmp_path / NAME
    assert asked == []
    assert [p.name for p in tmp_path.iterdir()] == [NAME]  # the old one is gone


# --- running it after Tycho quits -----------------------------------------------------------


def test_the_installer_runs_once_after_exit_checked_again(tmp_path: Path) -> None:
    path = tmp_path / NAME
    path.write_bytes(PAYLOAD)
    after = updater.AfterExit()
    ran: list[Path] = []
    assert not after.run(ran.append)  # nothing pressed: nothing runs
    after.install(path, INSTALLER)
    assert after.run(ran.append)
    assert ran == [path]
    assert not after.run(ran.append)  # only once


def test_an_installer_changed_on_disk_is_never_run(tmp_path: Path) -> None:
    path = tmp_path / NAME
    path.write_bytes(PAYLOAD)
    after = updater.AfterExit()
    after.install(path, INSTALLER)
    path.write_bytes(PAYLOAD[:-1] + b"!")
    ran: list[Path] = []
    assert not after.run(ran.append)
    assert ran == []
    assert not path.exists()


def test_an_installer_that_won_t_start_doesn_t_stop_tycho_closing(tmp_path: Path) -> None:
    path = tmp_path / NAME
    path.write_bytes(PAYLOAD)
    after = updater.AfterExit()
    after.install(path, INSTALLER)

    def broken(_path: Path) -> None:
        raise OSError("blocked")

    assert not after.run(broken)


# --- the window's button ---------------------------------------------------------------------


NEWER = updates.Release("99.0.0", "https://github.com/benshapyro/tycho-ai/releases/tag/v99.0.0")
WITH_INSTALLER = updates.Release(NEWER.version, NEWER.url, INSTALLER)


class Window:
    def __init__(
        self, tmp_path: Path, *, body: bytes = PAYLOAD, game_in_front: bool = False
    ) -> None:
        self.quits: list[int] = []
        self.in_front = game_in_front
        self.after = updater.AfterExit()
        self.get, self.asked = serving(body)
        self.bridge = Bridge(
            settings_path=tmp_path / "settings.toml",
            latest_release=lambda: WITH_INSTALLER,
            quit_tycho=lambda: self.quits.append(1),
            game_in_front=lambda: self.in_front,
            fetch=self.get,
            after_exit=self.after,
            updates_folder=tmp_path / "updates",
        )

    def settle(self) -> dict[str, object]:
        """The progress once the download's thread is done."""
        for _ in range(500):
            progress = self.bridge.update_progress()
            if progress["state"] != "downloading":
                return progress
            time.sleep(0.01)
        raise AssertionError("the download never finished")


def test_download_and_install_is_offered_with_a_checkable_installer(tmp_path: Path) -> None:
    window = Window(tmp_path)
    assert window.bridge.check_updates()["can_install"] is True


def test_during_setup_there_s_no_tycho_to_quit_so_only_the_page(tmp_path: Path) -> None:
    bridge = Bridge(settings_path=tmp_path / "s.toml", latest_release=lambda: WITH_INSTALLER)
    assert bridge.check_updates()["can_install"] is False
    assert bridge.install_update()["state"] == "error"


def test_nothing_is_downloaded_before_a_check_found_a_newer_one(tmp_path: Path) -> None:
    window = Window(tmp_path)
    answer = window.bridge.install_update()
    assert answer["state"] == "error"
    assert "release page" in str(answer["problem"])
    assert window.asked == []


def test_pressed_it_downloads_checks_quits_and_leaves_the_installer_to_run(
    tmp_path: Path,
) -> None:
    window = Window(tmp_path)
    window.bridge.check_updates()
    assert window.bridge.install_update()["state"] == "downloading"
    assert window.settle()["state"] == "installing"
    assert window.quits == [1]
    assert window.after.waiting
    ran: list[Path] = []
    assert window.after.run(ran.append)
    assert ran == [tmp_path / "updates" / NAME]


def test_with_the_game_in_front_it_waits_for_a_press(tmp_path: Path) -> None:
    window = Window(tmp_path, game_in_front=True)
    window.bridge.check_updates()
    window.bridge.install_update()
    assert window.settle()["state"] == "ready"
    assert window.quits == []
    assert not window.after.waiting
    assert window.bridge.install_update()["state"] == "ready"  # still in front: waits
    window.in_front = False
    assert window.bridge.install_update()["state"] == "installing"
    assert window.quits == [1]
    assert window.after.waiting


def test_a_download_that_doesn_t_match_says_so_and_installs_nothing(tmp_path: Path) -> None:
    window = Window(tmp_path, body=PAYLOAD[:-1] + b"!")
    window.bridge.check_updates()
    window.bridge.install_update()
    progress = window.settle()
    assert progress["state"] == "error"
    assert "didn't match" in str(progress["problem"])
    assert window.quits == []
    assert not window.after.waiting
    assert not list((tmp_path / "updates").iterdir())


def test_a_waiting_install_can_be_cancelled(tmp_path: Path) -> None:
    window = Window(tmp_path, game_in_front=True)
    window.bridge.check_updates()
    window.bridge.install_update()
    window.settle()
    assert window.bridge.cancel_update()["state"] == ""
    window.in_front = False
    assert window.bridge.update_progress()["state"] == ""
    assert window.quits == []


# --- review of #750 (#752) ---------------------------------------------------------------


def test_an_unexpected_error_in_the_download_says_so_instead_of_hanging(tmp_path: Path) -> None:
    window = Window(tmp_path)

    @contextlib.contextmanager
    def broken(_url: str) -> Generator[Iterator[bytes]]:
        raise RuntimeError("something odd")
        yield iter([])  # pyright: ignore[reportUnreachable]

    window.bridge._fetch = broken  # pyright: ignore[reportPrivateUsage]
    window.bridge.check_updates()
    window.bridge.install_update()
    progress = window.settle()
    assert progress["state"] == "error"
    assert "Try again" in str(progress["problem"])
    assert window.quits == []


def test_cancel_pressed_with_the_last_piece_doesn_t_quit_or_install(tmp_path: Path) -> None:
    window = Window(tmp_path)

    @contextlib.contextmanager
    def get(_url: str) -> Generator[Iterator[bytes]]:
        def pieces() -> Iterator[bytes]:
            yield PAYLOAD
            window.bridge.cancel_update()  # pressed as the last piece came in

        yield pieces()

    window.bridge._fetch = get  # pyright: ignore[reportPrivateUsage]
    window.bridge.check_updates()
    window.bridge.install_update()
    assert window.settle()["state"] == ""
    assert window.quits == []
    assert not window.after.waiting


def test_a_new_game_picked_mid_download_leaves_nothing_to_install_later(tmp_path: Path) -> None:
    from tycho.desktop.window import AppWindow

    window = Window(tmp_path)
    started, go_on = threading.Event(), threading.Event()

    @contextlib.contextmanager
    def get(_url: str) -> Generator[Iterator[bytes]]:
        def pieces() -> Iterator[bytes]:
            started.set()
            go_on.wait(5)
            yield PAYLOAD

        yield pieces()

    window.bridge._fetch = get  # pyright: ignore[reportPrivateUsage]
    window.bridge.check_updates()
    window.bridge.install_update()
    assert started.wait(5)
    AppWindow(window.bridge).session_over()  # the restart's new window takes over (#295)
    go_on.set()
    assert window.settle()["state"] == ""
    assert window.quits == []
    assert not window.after.waiting


def test_a_restart_forgets_an_update_waiting_for_the_game(tmp_path: Path) -> None:
    from tycho.desktop.window import AppWindow

    window = Window(tmp_path, game_in_front=True)
    window.bridge.check_updates()
    window.bridge.install_update()
    assert window.settle()["state"] == "ready"
    AppWindow(window.bridge).session_over()
    window.in_front = False
    assert window.bridge.update_progress()["state"] == ""
    assert window.quits == []
    assert not window.after.waiting


def test_when_tycho_can_t_tell_what_s_in_front_it_waits_and_says_so(tmp_path: Path) -> None:
    window = Window(tmp_path)
    in_front: list[bool | None] = [None]
    window.bridge._game_in_front = lambda: in_front[0]  # pyright: ignore[reportPrivateUsage]
    window.bridge.check_updates()
    window.bridge.install_update()
    progress = window.settle()
    assert progress["state"] == "ready"
    assert progress["unsure"] is True
    assert window.quits == []
    in_front[0] = False
    assert window.bridge.install_update()["state"] == "installing"
    assert "unsure" not in window.bridge.update_progress()


@pytest.mark.parametrize(
    ("front", "expected"), [("", None), ("StarCitizen.exe", True), ("explorer.exe", False)]
)
def test_no_program_found_in_front_counts_as_unsure(
    monkeypatch: pytest.MonkeyPatch, front: str, expected: bool | None
) -> None:
    import tycho.input.windows
    from tycho.desktop import shell
    from tycho.settings import Settings

    monkeypatch.setattr(shell.settings, "load", lambda: Settings())
    monkeypatch.setattr(tycho.input.windows, "foreground_executable", lambda: front)
    assert shell.game_in_front() is expected


def test_unreadable_settings_count_as_unsure(monkeypatch: pytest.MonkeyPatch) -> None:
    from tycho.desktop import shell
    from tycho.settings import SettingsError

    def broken() -> object:
        raise SettingsError("line 3 isn't TOML")

    monkeypatch.setattr(shell.settings, "load", broken)
    assert shell.game_in_front() is None


def test_the_installer_runs_only_after_the_single_instance_lock_is_let_go(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import tycho.runtime
    from tycho import logs
    from tycho.settings import Settings
    from tycho.start import run as start_run

    order: list[str] = []

    class Lock:
        def __enter__(self) -> None:
            order.append("locked")

        def __exit__(self, *_exc: object) -> None:
            order.append("let go")

    monkeypatch.setattr(logs, "setup", lambda verbose=False: tmp_path / "tycho.jsonl")
    monkeypatch.setattr(tycho.runtime, "SingleInstance", Lock)

    def ran(*_args: object, **_kwargs: object) -> int:
        order.append("ran")
        return 0

    def no_reports(_current: object) -> None:
        pass

    monkeypatch.setattr(start_run, "_crash_reports", no_reports)
    monkeypatch.setattr(start_run, "_run", ran)
    monkeypatch.setattr(updater.after_exit, "run", lambda: order.append("installer") or False)
    assert start_run.run_command(Settings(), window=False) == 0
    assert order == ["locked", "ran", "let go", "installer"]
