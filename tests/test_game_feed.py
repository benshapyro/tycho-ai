"""Switching on Star Citizen's telemetry feed (#689, ADR 3's 27 December amendment):
off unless the player turns it on, only for Star Citizen, the passphrase from the
credential store."""

from collections.abc import Generator, Iterator
from dataclasses import replace
from pathlib import Path
from typing import NoReturn

import pytest

from tests.fakes.fake_key_check import FakeKeyCheck
from tycho import credentials, games, settings
from tycho.desktop.bridge import Bridge
from tycho.desktop.keys import ProviderKeyCheck
from tycho.games.star_citizen import telemetry
from tycho.packs import STAR_CITIZEN, built_in
from tycho.settings import Settings
from tycho.settings import rule as settings_rule

SC = built_in(STAR_CITIZEN)


def test_the_feed_is_off_unless_the_player_turns_it_on() -> None:
    assert Settings().game_feed is False
    assert games.game_feed(SC, Settings()) is None
    assert settings_rule("game_feed")["voice"] == "lower_only"  # never turned on by voice


def test_turned_on_it_reads_with_the_stored_passphrase(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    def stored(name: str) -> str | None:
        asked.append(name)
        raise credentials.CredentialStoreError("locked")

    monkeypatch.setattr(credentials, "get", stored)
    feed = games.game_feed(SC, Settings(game_feed=True))
    assert feed is not None
    assert feed.status == "off"  # not reading until the session starts it
    assert feed.read_once() == telemetry.RETRY_SECONDS
    assert asked == ["star-citizen-feed"]
    assert feed.status == "no passphrase"  # a locked store reads as none, never a crash
    feed.close()


def test_the_passphrase_is_one_tycho_key_stores() -> None:
    assert games.FEED_PASSPHRASE in credentials.PRODUCT
    assert credentials.set_command(games.FEED_PASSPHRASE) == "tycho key set star-citizen-feed"


def test_only_star_citizen_has_a_feed() -> None:
    other = replace(SC, parts=replace(SC.parts, game_state=None))
    assert games.game_feed(other, Settings(game_feed=True)) is None


def test_tycho_check_says_whether_the_feed_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    stored: dict[str, str] = {}
    monkeypatch.setattr(credentials, "get", stored.get)
    missing = games.feed_finding(lambda _: "reading")
    assert (missing.level, missing.detail) == ("warn", "on, but no passphrase stored")
    assert missing.fix.endswith("key set star-citizen-feed")
    stored["star-citizen-feed"] = "right"
    assert games.feed_finding(lambda _: "reading").level == "ok"
    wrong = games.feed_finding(lambda _: "wrong passphrase")
    assert "refused the passphrase" in wrong.detail
    assert "Game Telemetry" in games.feed_finding(lambda _: "waiting for the game").detail


def test_the_probe_reads_one_frame_at_most() -> None:
    def stream(passphrase: str) -> Iterator[telemetry.api_pb2.TelemetryStreamResponse]:
        yield telemetry.api_pb2.TelemetryStreamResponse()
        raise AssertionError("read past the first frame")

    assert telemetry.probe("right", stream) == "reading"
    assert telemetry.probe("right", lambda passphrase: iter(())) == "waiting for the game"
    no_game = telemetry.GrpcStream("127.0.0.1:1", timeout=1.0)
    assert telemetry.probe("right", no_game) == "waiting for the game"


def test_the_windows_quick_checks_leave_the_feed_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """The running Tycho is already reading it: no second connection beside it (#805)."""
    from tycho.games.star_citizen import checks

    def no_game(*_a: object, **_k: object) -> Generator[None]:
        return None
        yield

    def probed() -> object:
        raise AssertionError("the quick checks opened the feed")

    monkeypatch.setattr(checks, "game_findings", no_game)
    monkeypatch.setattr(games, "feed_finding", probed)
    on = Settings(game_feed=True)
    assert list(games.game_findings(on, None, ask=False, quick=True)) == []  # type: ignore[arg-type]
    with pytest.raises(AssertionError):
        list(games.game_findings(on, None, ask=False))  # type: ignore[arg-type]


@pytest.fixture
def vault(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    stored: dict[str, str] = {}
    monkeypatch.setattr(credentials, "get", stored.get)
    monkeypatch.setattr(credentials, "set_secret", stored.__setitem__)
    return stored


def test_the_keys_page_stores_the_passphrase_and_shows_none_of_it(
    tmp_path: Path, vault: dict[str, str]
) -> None:
    path = tmp_path / "settings.toml"
    settings.save(Settings(), path)
    check = FakeKeyCheck()
    bridge = Bridge(settings_path=path, key_check=check)
    words = "my own words 42"  # the player's: spaces and all, any length
    assert bridge.store_key("star-citizen-feed", f" {words} ") == {
        "ok": True,
        "ends": "",
        "applies": "restart",
    }
    assert vault["star-citizen-feed"] == words
    assert check.checked == ["star-citizen-feed"]
    shown = bridge.keys()["star-citizen-feed"]
    assert shown == {"label": "Game feed", "stored": True, "ends": ""}
    assert "words" not in repr(bridge.keys())
    empty = bridge.store_key("star-citizen-feed", "  ")
    assert empty["ok"] is False
    assert "Paste the passphrase" in str(empty["problem"])
    assert check.checked == ["star-citizen-feed"]  # not even asked


@pytest.mark.parametrize(
    ("answer", "refused"),
    [("wrong passphrase", True), ("reading", False), ("waiting for the game", False)],
)
def test_the_passphrase_is_checked_with_the_game_only(answer: str, refused: bool) -> None:
    def no_internet(*_a: object, **_k: object) -> NoReturn:
        raise AssertionError("the passphrase went to the internet")

    asked: list[str] = []

    def probe(passphrase: str) -> str:
        asked.append(passphrase)
        return answer

    problem = ProviderKeyCheck(no_internet, probe).check("star-citizen-feed", "words")
    assert asked == ["words"]
    assert ("refused that passphrase" in problem) if refused else problem == ""
