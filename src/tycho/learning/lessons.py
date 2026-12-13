"""What Tycho noticed about how the player talks (#51): phrases it could hear at once.

Two things teach it, both from how a request ended, never from listening in:

- the brain pressed one command for words the fast path didn't know ("miny mode" for
  mining mode). Learned, those words skip the brain: about a quarter of a second, not
  two or three;
- Tycho missed something, and the player said it again within a few seconds in a way
  that worked ("binding mode", then "mining mode"). The miss is likely the same command
  misheard.

A lesson is only an offer. It's kept in memory, shown on the Commands page and once on
the Tile, and gone when Tycho quits. Nothing changes until the player says yes (the
window's Add, or "learn that"), and what they turn down is never offered again
(``declined``). ``rules`` decides what may be offered at all.

``observe`` is the session's ``on_result``, on the voice loop's thread; the window reads
``lessons`` from its own.
"""

import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from typing import Literal

from tycho.commands import Command, CommandMatcher
from tycho.learning import rules
from tycho.learning.declined import Declined
from tycho.packs import Safety
from tycho.runtime.messages import LEARN, Result
from tycho.text import normalize, similarity

AGAIN_SECONDS = 20.0
"""Saying it again this soon after a miss is the same request, said another way."""
RECENT_SECONDS = 60.0
"""How far back "learn that" reaches."""
RELATED = 0.5
"""How alike a miss and what worked must be, letter for letter. From real play: "cross
landing" and "request landing" are 0.57 alike, "binding mode" and "mining mode" 0.82;
"what's my fuel" and "lights on" 0.09."""
OFFER_AT = 2
"""Seen this often, a lesson is offered on the Tile, once."""
MOST = 30
LEANS_BACK = frozenset(
    {
        *("it", "that", "this", "them", "those", "these", "again", "same", "too", "also"),
        *("instead", "other", "another", "both", "yes", "yeah", "yep", "sure"),
    }
)
"""Words that lean on what was said before: the brain read "do it" or "that one too"
with the talk so far in mind, and next time they'd mean something else. Never noticed;
the player can still teach "dig it" themselves, since then they've said what it means."""
TAKES_BACK = frozenset({"no", "nope", "wrong", "not", "undo", "oops", "didnt", "mistake"})
"""Said straight after a press, the press was wrong: nothing is learned from it."""

type How = Literal["brain", "rephrase"]


@dataclass(frozen=True, slots=True)
class Lesson:
    phrase: str
    """The player's words, as the fast path would hear them."""
    command: str
    name: str
    """How the command is said today: its first phrase."""
    how: How
    times: int = 1
    took_ms: float = 0.0
    """How long the request took the last time, the slow way."""
    at: float = 0.0

    @property
    def offer(self) -> str:
        """The Tile's line: what Tycho noticed, and the words that say yes."""
        if self.how == "rephrase":
            return f"Did “{self.phrase}” mean {self.name}? Say “learn that” and it will."
        slow = (
            f" took {self.took_ms / 1000:.1f} s" if self.took_ms >= 1000 else " went the slow way"
        )
        return f"“{self.phrase}”{slow}. Say “learn that” to make it instant."


@dataclass(frozen=True, slots=True)
class _Before:
    """The request before this one, while it can still teach something."""

    at: float
    said: str
    """The words as they were heard: the rules read their "?" and "they're"."""
    missed: bool = False
    took_ms: float = 0.0
    lesson: str = ""
    """The lesson it gave, which "no, wrong" straight after takes back."""


class Learner:
    def __init__(
        self,
        matcher: CommandMatcher,
        lists: Safety,
        terms: Iterable[str],
        declined: Declined | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        offer: Callable[[Lesson], None] | None = None,
    ) -> None:
        """``matcher``: the running session's own, so a lesson is checked against the
        phrases as they are now. ``offer``: shows a lesson on the Tile."""
        self._matcher, self._lists, self._terms = matcher, lists, tuple(terms)
        self._declined = declined or Declined(None)
        self._clock, self._offer = clock, offer
        self._lock = threading.Lock()
        self._lessons: dict[str, Lesson] = {}
        self._doubted: set[str] = set()
        """Phrases that meant two things, or were taken back: not offered this session."""
        self._before: _Before | None = None

    def observe(self, result: Result) -> None:
        """Take in how a request ended. On the voice loop's thread."""
        said = rules.phrase_of(result.text)
        if result.tried or result.commands == (LEARN,) or not said:
            return  # setup's Try it and teaching aren't play
        if result.status in ("empty", "cancelled"):
            return
        now = self._clock()
        before, self._before = self._before, None
        soon = before is not None and now - before.at <= AGAIN_SECONDS
        if before is not None and soon and before.lesson and _takes_back(result):
            self.doubt(before.lesson)
            return
        command = self._pressed(result)
        if command is not None and result.by_brain:
            noted = self._note(result.text, command, "brain", result.total_ms, now)
            self._before = _Before(now, result.text, lesson=noted)
        elif command is not None and before is not None and soon and before.missed:
            if _related(before.said, said, command):
                self._note(before.said, command, "rephrase", before.took_ms, now)
        elif _missed(result, said):
            self._before = _Before(now, result.text, missed=True, took_ms=result.total_ms)

    def lessons(self) -> list[Lesson]:
        """What there is to offer, newest first. From any thread."""
        with self._lock:
            return sorted(self._lessons.values(), key=lambda lesson: -lesson.at)

    def latest(self) -> Lesson | None:
        """The lesson "learn that" means: the newest, if it's recent."""
        newest = next(iter(self.lessons()), None)
        if newest is None or self._clock() - newest.at > RECENT_SECONDS:
            return None
        return newest

    def find(self, phrase: str, command: str) -> Lesson | None:
        with self._lock:
            lesson = self._lessons.get(phrase)
        return lesson if lesson is not None and lesson.command == command else None

    def decline(self, phrase: str, command: str) -> None:
        """Not this: gone, and never offered again (``declined``). From any thread."""
        self._declined.add(phrase, command)
        self.learned(phrase)

    def learned(self, phrase: str) -> None:
        """The phrase is a command's now, or was turned down: nothing left to offer."""
        with self._lock:
            self._lessons.pop(phrase, None)

    def doubt(self, phrase: str) -> None:
        """The phrase was taken back, or meant two things: not offered this session."""
        with self._lock:
            self._lessons.pop(phrase, None)
            self._doubted.add(phrase)

    def _pressed(self, result: Result) -> Command | None:
        """The one command a request pressed, if it was that simple: no confirm
        question, no toggle pressed blind, nothing half done."""
        if not (result.done and result.pressed and len(result.commands) == 1):
            return None
        if result.confirmed or result.toggled or result.would_press:
            return None
        return self._matcher.get(result.commands[0])

    def _note(self, said: str, command: Command, how: How, took_ms: float, now: float) -> str:
        """Count what was ``said`` as a phrase for ``command``, if the rules let it be
        offered: the phrase, or "" when nothing was noted."""
        phrase = rules.phrase_of(said)
        if self._declined.has(phrase, command.id) or LEANS_BACK.intersection(phrase.split()):
            return ""
        if rules.problem(said, command, self._matcher, self._lists, self._terms):
            return ""
        with self._lock:
            if phrase in self._doubted:
                return ""
            old = self._lessons.get(phrase)
            if old is not None and old.command != command.id:
                del self._lessons[phrase]  # the same words, two commands: neither
                self._doubted.add(phrase)
                return ""
            if old is None:
                lesson = Lesson(phrase, command.id, rules.name_of(command), how, 1, took_ms, now)
            else:
                lesson = replace(old, times=old.times + 1, took_ms=took_ms or old.took_ms, at=now)
            self._lessons[phrase] = lesson
            for stale in sorted(self._lessons.values(), key=lambda kept: kept.at)[:-MOST]:
                del self._lessons[stale.phrase]
        if lesson.times == OFFER_AT and self._offer is not None:
            self._offer(lesson)
        return phrase


def _takes_back(result: Result) -> bool:
    return result.commands == ("cancel",) or bool(TAKES_BACK.intersection(normalize(result.text)))


def _missed(result: Result, said: str) -> bool:
    """Whether Tycho failed to act on a few plain words: not understood, the brain
    couldn't answer, or it only asked back. A real question's answer is no miss."""
    if result.commands or result.pressed or len(said.split()) > rules.MAX_WORDS:
        return False
    if result.status == "not_understood":
        return True
    if not result.by_brain or result.text.rstrip().endswith("?"):
        return False
    if result.status == "failed":
        return True
    return result.status == "replied" and not result.looked_up and result.card is None


def _related(missed: str, worked: str, command: Command) -> bool:
    """Whether the miss reads like what then worked, or like one of its command's phrases."""
    letters = "".join(normalize(missed))
    return any(
        similarity(letters, "".join(normalize(other))) >= RELATED
        for other in (worked, *command.say)
    )
