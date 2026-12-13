"""Download and install (#299): only the release's own installer, only when it matches
the SHA-256 GitHub lists, run only after Tycho quits, and never while the game is in
front."""

import contextlib
import hashlib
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
