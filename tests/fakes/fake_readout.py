"""A made-up local game feed (#689), in Tycho's own shapes: no game's schema."""

import time
from collections.abc import Callable, Mapping

from tycho.readings import Reading, Shows

SHOWS = {
    "doors_open": Shows("doors", "open"),
    "doors_close": Shows("doors", "closed"),
}
"""What the made-up feed shows for each command it knows."""


class FakeReadout:
    """Satisfies ``runtime.ports.Readout``. ``values`` is what it shows now, each read
    ``age`` seconds ago; once ``pressed()`` is true, ``then`` is shown instead, read just
    now: the game acting on the press."""

    def __init__(
        self,
        values: Mapping[str, str],
        *,
        then: Mapping[str, str] | None = None,
        age: float = 0.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.values, self.then, self.age, self._clock = dict(values), then, age, clock
        self.pressed: Callable[[], bool] = lambda: False
        self.reads = 0

    def readings(self) -> Mapping[str, Reading]:
        self.reads += 1
        now = self._clock()
        if self.then is not None and self.pressed():
            return {state: Reading(value, now) for state, value in self.then.items()}
        return {state: Reading(value, now - self.age) for state, value in self.values.items()}

    def shows(self, command: str) -> Shows | None:
        return SHOWS.get(command)
