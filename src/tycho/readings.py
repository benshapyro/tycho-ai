"""Readings: what a game's own local feed shows right now (#689), the general types every
game uses, as ``tycho.situation`` is for the game's log.

Star Citizen 5.0's local telemetry feed is the first such feed. Its terms keep what it
shows on the player's PC, so readings live on an island: they may decide only what never
leaves the PC (whether a press is needed, the done or not-done sound, a Tile card), and
nothing Tycho sends anywhere (the brain's request, the voice's text, the talk so far,
history) may change with what a reading said. ``tests/test_readings.py`` holds that.

Star Citizen's telemetry feed is read by ``tycho.games.star_citizen.telemetry``, only with
``game_feed`` on (ADR 3's 27 December amendment). The tests use a made-up feed.
"""

from collections.abc import Mapping
from dataclasses import dataclass

FRESH_SECONDS = 1.0
"""How old a reading may be to skip a press (Ben, 28 Nov 2026: under a second)."""


@dataclass(frozen=True, slots=True)
class Reading:
    """One state the feed shows, as the game part names it."""

    value: str
    """In the game part's words (``"open"``, ``"down"``)."""
    at: float
    """When it was read, on the session's clock (seconds)."""


@dataclass(frozen=True, slots=True)
class Shows:
    """What a command leaves the feed showing when it worked: doors open."""

    state: str
    value: str

    def line(self, already: bool = False) -> str:
        """The Tile's words: "Doors open", or "Doors already open"."""
        state = self.state[:1].upper() + self.state[1:]
        return f"{state} already {self.value}" if already else f"{state} {self.value}"


def fresh(
    readings: Mapping[str, Reading], state: str, now: float, max_age: float = FRESH_SECONDS
) -> str | None:
    """The value a reading under ``max_age`` seconds old shows, or None: an old reading
    may be out of date, so it never skips a press."""
    reading = readings.get(state)
    if reading is None or not 0 <= now - reading.at < max_age:
        return None
    return reading.value
