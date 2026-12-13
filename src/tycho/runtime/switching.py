"""Switching games by itself (#481, ADR 18's amendment of 13 Dec 2026).

Every pack names its game's programs (``GamePack.programs``). Once a second, Tycho
reads the name of the program whose window is in front: only that name, as the press
check already does, and nothing else about any program. When another known game's
program stays in front for ``HOLD_SECONDS`` while Tycho is idle, the game setting is
saved and the voice loop starts again for that game, as picking it in the window does
(#295). After the restart, Tycho says "Switched to <game>." once.

What never changes: a press still needs the running pack's own window in front at
the moment of the press (the focus check), nothing said changes the game, and no
switch happens during a request, a confirmation, a sequence, while Tycho is speaking,
or while it's paused (``Session.busy``).
"""

import asyncio
import logging
import time
from collections.abc import Callable, Mapping

log = logging.getLogger(__name__)

HOLD_SECONDS = 5.0
"""How long another game must stay in front before Tycho switches to it."""
STEP_SECONDS = 1.0
"""How often Tycho reads the name of the program in front."""
SWITCHED = "Switched to {name}."
"""Said once, after the restart for the new game."""


class GameSwitch:
    """Watches which game is in front and switches to it (``run`` on the voice loop).

    ``games``: each known program's name, lower case, with its pack's id. ``front``: the
    name of the program in front, or "". ``busy``: whether switching now would cut
    something off. ``save``: saves the game setting; it raises if it can't. The tray
    sets ``restart`` and ``window_open`` once it's up. ``skip``: games that failed to
    start this run, never switched to again until Tycho starts afresh. ``arrived``: said
    once, as the watch begins."""

    def __init__(
        self,
        games: Mapping[str, str],
        current: str,
        *,
        front: Callable[[], str],
        busy: Callable[[], bool],
        say: Callable[[str], bool],
        save: Callable[[str], object],
        on: bool = True,
        skip: frozenset[str] = frozenset(),
        arrived: str = "",
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._games = {name.lower(): game for name, game in games.items()}
        self.current = current
        self._front, self._busy, self._say, self._save = front, busy, say, save
        self._skip = skip
        self._arrived = arrived
        self._clock = clock
        self.on = on
        self.restart: Callable[[], bool] | None = None
        """Starts the voice loop again: the tray's, set once it's up. Until then (and with
        no tray at all) nothing switches, since nothing could start the new game."""
        self.window_open: Callable[[], bool] = lambda: False
        """Whether Tycho's window is open: it opens again after the switch only if so."""
        self.switched: str | None = None
        """The game switched to: the restart is on its way."""
        self.reopen = False
        """Tycho's window was open when it switched."""
        self._seen: str | None = None
        self._since = 0.0

    def turn_on(self, value: object) -> None:
        """The ``switch_games`` setting, changed in the window: applies at once."""
        self.on = value is True
        self._seen = None

    async def run(self) -> None:
        """Watch until cancelled. A failure is logged and the watch goes on."""
        while self.switched is None:
            await asyncio.sleep(STEP_SECONDS)
            try:
                program = await asyncio.to_thread(self._front) if self.on else ""
                self.step(program)
            except Exception:
                log.exception("Couldn't tell which game is in front")

    def step(self, program: str) -> str | None:
        """One look at ``program``, the name of the one in front: the game switched to,
        if Tycho switched now."""
        if self._arrived and not self._busy() and self._say(self._arrived):
            self._arrived = ""
        if self.switched is not None or not self.on or self.restart is None:
            return None
        game = self._games.get(program.lower())
        if game is None or game == self.current or game in self._skip:
            self._seen = None  # back to this game, or no game: start counting afresh
            return None
        now = self._clock()
        if game != self._seen:
            self._seen, self._since = game, now
            return None
        if now - self._since < HOLD_SECONDS or self._busy():
            return None
        return self._switch(game)

    def _switch(self, game: str) -> str | None:
        try:
            self._save(game)
        except Exception:
            log.exception("Couldn't save %s as the game; staying on %s", game, self.current)
            self.on = False  # it would only fail again
            return None
        self.reopen = self.window_open()
        self.switched = game
        log.info("%s stayed in front: switching from %s", game, self.current)
        if self.restart is None or not self.restart():
            log.warning("Tycho couldn't start again for %s; it applies at the next start", game)
        return game


def known_programs(packs: Mapping[str, tuple[str, ...]]) -> dict[str, str]:
    """Each program name, lower case, with the pack it belongs to: ``packs`` is each
    pack's id with its programs. A name two packs share belongs to the first."""
    games: dict[str, str] = {}
    for game, programs in packs.items():
        for program in programs:
            games.setdefault(program.lower(), game)
    return games
