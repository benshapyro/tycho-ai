"""Watching: the game's own feed around a request's presses (#689), on the PC only.

Before planning, a fresh reading that already shows what every part of the request asks
for means nothing is pressed ("shields on" with the shields on). After the presses, Tycho
watches the feed for up to ``WATCH_SECONDS`` for each change. Both only pick the done or
not-done sound and the Tile's card ("Doors open"): what Tycho says and what it sends stay
as they would with no reading at all (``tycho.readings``, ``messages.outward``).

Only a request whose every part the feed shows is watched; any other is planned, pressed
and said exactly as without a feed, the toggle's line included (#29).
"""

from collections.abc import Awaitable, Callable

from tycho.commands import Command
from tycho.readings import Shows, fresh
from tycho.runtime.messages import Progress, Status
from tycho.runtime.planning import Steps, toggle_receipt
from tycho.runtime.ports import Readout
from tycho.tile import Card
from tycho.tile.cards import BODY, clean

WATCH_SECONDS = 1.0
"""How long Tycho watches the feed for a change after pressing."""
POLL_SECONDS = 0.05
"""How often it looks: the feed sends about 20 readings a second."""


class Watching:
    def __init__(
        self,
        readout: Readout | None,
        clock: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]],
    ) -> None:
        self._readout, self._clock, self._sleep = readout, clock, sleep

    def before(self, commands: tuple[Command, ...], progress: Progress, trying: bool) -> bool:
        """Whether a fresh reading shows the whole request already done: nothing is
        pressed then. Never in setup's Try it, which presses nothing anyway."""
        if self._readout is None or trying:
            return False
        expected = self._expected(commands)
        if expected is None or not self._reading(expected):
            return False  # a feed that isn't reading them is no feed at all (#803, #805)
        progress.watched = True
        if not self._showing(expected, since=None):
            return False
        progress.seen, progress.seen_ok = tuple(s.line(already=True) for s in expected), True
        return True

    def _reading(self, expected: tuple[Shows, ...]) -> bool:
        """Whether the feed read every state in ``expected`` in the last
        ``FRESH_SECONDS``: off in the game, a wrong passphrase, on foot, or a ship whose
        frame has no such field means it hasn't."""
        assert self._readout is not None  # noqa: S101 - before() checks
        readings, now = self._readout.readings(), self._clock()
        return all(fresh(readings, s.state, now) is not None for s in expected)

    async def after(
        self,
        commands: tuple[Command, ...],
        planned: Steps,
        status: Status,
        progress: Progress,
        trying: bool,
    ) -> None:
        """After the presses: the toggle's line (#29) if the feed can't watch them, or
        up to ``WATCH_SECONDS`` of watching for the change if it can."""
        expected = self._expected(commands) if progress.watched else None
        blind = planned.toggled and not trying and not progress.announced
        if status == "done" and blind and expected is None:
            line = toggle_receipt(planned.toggled, progress.say, others=planned.others)
            progress.say, progress.toggled = line, True
        if status != "done" or expected is None:
            return
        pressed_at = self._clock()
        for _ in range(round(WATCH_SECONDS / POLL_SECONDS)):
            if self._showing(expected, since=pressed_at):
                progress.seen, progress.seen_ok = tuple(s.line() for s in expected), True
                return
            await self._sleep(POLL_SECONDS)
        progress.seen = tuple(f"{s.line()}: not seen yet" for s in expected)
        progress.seen_ok = False

    def _expected(self, commands: tuple[Command, ...]) -> tuple[Shows, ...] | None:
        """What each part leaves the feed showing, or None if any part's isn't shown."""
        assert self._readout is not None  # noqa: S101 - only asked with a feed
        found = [self._readout.shows(s.command.id) for c in commands for s in c.expand()]
        if not found or any(shows is None for shows in found):
            return None
        return tuple(dict.fromkeys(s for s in found if s is not None))

    def _showing(self, expected: tuple[Shows, ...], since: float | None) -> bool:
        """Whether fresh readings show all of ``expected``; with ``since``, only ones
        read after it count, so the state before a press isn't taken for its result."""
        assert self._readout is not None  # noqa: S101 - only asked with a feed
        readings, now = self._readout.readings(), self._clock()
        for shows in expected:
            reading = readings.get(shows.state)
            if fresh(readings, shows.state, now) != shows.value or reading is None:
                return False
            if since is not None and reading.at < since:
                return False
        return True


def seen_card(seen: tuple[str, ...]) -> Card:
    """The Tile's card for what the feed showed: drawn on the PC, never sent."""
    return Card("notice", label="From the game", body=tuple(clean(line, BODY) for line in seen))
