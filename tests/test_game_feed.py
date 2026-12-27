"""Switching on Star Citizen's telemetry feed (#689, ADR 3's 27 December amendment):
off unless the player turns it on, only for Star Citizen, the passphrase from the
credential store."""

from collections.abc import Iterator
from dataclasses import replace

import pytest

from tycho import credentials, games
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
