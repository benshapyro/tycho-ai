"""Switching on Star Citizen's telemetry feed (#689, ADR 3's 27 December amendment):
off unless the player turns it on, only for Star Citizen, the passphrase from the
credential store."""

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
    started: list[telemetry.TelemetryFeed] = []

    def start(self: telemetry.TelemetryFeed) -> None:
        started.append(self)

    monkeypatch.setattr(telemetry.TelemetryFeed, "start", start)
    feed = games.game_feed(SC, Settings(game_feed=True))
    assert feed is not None
    assert started == [feed]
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
