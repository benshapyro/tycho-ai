"""The conversation: what was said lately, for follow-ups and "say that again" (#55).

Follow-ups now (ADR 10, ADR 14); memory later. It holds no threads and does no I/O.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass

from tycho.brain import Exchange
from tycho.brain.looking import LOOK_OFFER
from tycho.brain.lookups import RECALLED
from tycho.runtime.look import LOOK
from tycho.runtime.messages import LEARN, Result
from tycho.runtime.plotting import ROUTE
from tycho.tile import Card

FOLLOW_UP_SECONDS = 30.0
"""Exchanges this recent go to the brain with the next request (ADR 10, ADR 14)."""
FOLLOW_UP_LIMIT = 4


@dataclass(frozen=True, slots=True)
class Line:
    """The last line for the player (#226): spoken, or shown in the console without a
    voice. Kept whether or not the voice managed to say it."""

    text: str = ""
    question: int | None = None
    """For the safety gate's confirm question: the request it asked about."""


def would_speak(result: Result) -> bool:
    """Whether this result has a line for the player, given a voice to say it."""
    if result.status == "modifier_held":  # "Let go of Ctrl and say it again." (#645)
        return bool(result.say.strip())
    if result.commands == ("say_again",):
        return result.done and bool(result.say)
    if result.commands in ((ROUTE,), (LEARN,)):  # Tycho's own line: a route (#588), a phrase (#51)
        return bool(result.say.strip())
    if result.commands == (LOOK,) and not result.by_brain:
        return bool(result.say.strip())  # Tycho's own line: looking is off, or no window (#31)
    if result.toggled:  # the fast path's too: it can't tell which way a toggle went
        return result.done and not result.announced and bool(result.say)
    if not result.by_brain or not result.say.strip():
        return False
    return result.status == "replied" or (result.done and not result.announced)


class Conversation:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._recent: list[Exchange] = []
        self._recent_at = 0.0
        self.last_reply: tuple[str, Card | None] = ("", None)
        """The brain's last answer, for "show me that" (ADR 16)."""
        self.last_line = Line()
        """The last line for the player, for "say that again" (#222, #226)."""
        self._offered_at: float | None = None
        """When Tycho's line offered to look (#31), until the next request (#553)."""

    def offered_look(self) -> bool:
        """Whether Tycho's last line offered to look at the game window, and recently
        (#31): a "yes" now asks for the look."""
        if self._offered_at is None:
            return False
        return self._clock() - self._offered_at <= FOLLOW_UP_SECONDS

    def follow_ups(self) -> tuple[Exchange, ...]:
        """The last few exchanges, if the latest was recent; otherwise a fresh start."""
        if self._clock() - self._recent_at > FOLLOW_UP_SECONDS:
            self._recent.clear()
        return tuple(self._recent)

    def heard(self, result: Result) -> None:
        """Take in how a request ended."""
        if result.text and result.commands != ("say_again",):
            # Any other request, a silent command too, means a "yes" after it isn't an
            # answer to the offer (#553). Replaying the offer leaves it standing.
            self._offered_at = None
        if result.commands == ("cancel",):
            # "Never mind" ends the talk so far: the next request starts fresh, not as
            # an answer to whatever Tycho last asked (#351).
            self._recent.clear()
            return
        self._remember(result)
        if result.status == "replied":
            self.last_reply = (result.say, result.card)
        if result.commands != ("say_again",):  # a replay leaves the line it replayed
            if result.status == "asking" and result.question:
                self.last_line = Line(result.question, question=result.request)
            elif would_speak(result):
                self.last_line = Line(result.say)
                if LOOK_OFFER.lower() in result.say.lower():
                    self._offered_at = self._clock()

    def _remember(self, result: Result) -> None:
        if not result.text or result.status in ("empty", "cancelled"):
            return
        if result.commands == ("say_again",):  # the answer it repeats is already there
            return
        if result.commands == (LEARN,):  # teaching a phrase isn't part of the talk (#51)
            return
        if result.status == "replied":
            # What it looked up and showed too (#564): told only what it said, the brain
            # denied searching, and searched the same thing again.
            did = [*result.looked_up]
            if RECALLED in did:
                # Nothing from past talk goes into the follow-ups (ADR 14): "do that
                # again" after it has nothing to press, and asks.
                self._remember_only(result.text, RECALLED)
                return
            if result.card is not None:
                did.append(f"showed a card on the Tile: {result.card.title or result.card.kind}")
            outcome = "; ".join([*did, f"said: {result.say}"])
        elif result.status == "asking":
            outcome = f"asked the player to confirm {', '.join(result.commands)}"
        elif result.would_press:
            # Setup's Try it (#465): nothing reached the game, so a follow-up such as
            # "and the lights" mustn't take the gear as down.
            tried = ", ".join(result.commands)
            outcome = f"only tried {tried} in setup: nothing was pressed in the game"
        elif result.done and result.watched:
            # The game's feed may have skipped the press (#689): never which keys.
            outcome = f"did {', '.join(result.commands)}"
        elif result.done and result.pressed:
            outcome = f"did {', '.join(result.commands)} (pressed {', '.join(result.pressed)})"
        else:
            outcome = f"couldn't: {result.status}" + (f", {result.detail}" if result.detail else "")
        self._remember_only(result.text, outcome)

    def _remember_only(self, said: str, outcome: str) -> None:
        self._recent = [*self._recent, Exchange(said, outcome)][-FOLLOW_UP_LIMIT:]
        self._recent_at = self._clock()
