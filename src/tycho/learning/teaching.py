"""Teaching Tycho a phrase by voice (#51): the session asks ``Teacher.heard`` before
any command is matched, and the code decides, never the brain.

Three things are teaching, each a whole utterance:

- "when I say wheels out, gear down" (or "wheels out means gear down"): the last words
  must be a command the fast path already knows, said one of its own ways; the words
  before them become one more way to say it. The short form has no opener to mark it,
  so it's stricter: "that means gear down" is talk, and goes on to the brain;
- "learn that": yes to what Tycho just noticed (``lessons``);
- "unlearn that": the phrase learned last is taken back.

A phrase is learned only if ``rules`` allows it, exactly as for one added from the
window's list. Tycho says what it learned, so a mishearing is heard at once, and
"unlearn that" undoes it. Nothing is pressed by any of these.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple

from tycho.commands import Command, CommandMatcher, Match
from tycho.commands.reserved import LEARN_WORDS, UNLEARN_WORDS
from tycho.learning import rules
from tycho.learning.book import Phrasebook
from tycho.learning.lessons import LEANS_BACK, Learner
from tycho.runtime.messages import LEARN, Progress, Result, Status, Trace
from tycho.text import normalize

OPENERS = (("when", "i", "say"), ("whenever", "i", "say"), ("if", "i", "say"))
"""How teaching starts: what follows is the player's words, then the command."""
LINKS = (
    ("it", "means"),
    ("that", "means"),
    ("i", "mean"),
    ("i", "want"),
    ("means",),
    ("do",),
    ("press",),
    ("run",),
    ("then",),
    ("you",),
    ("just",),
)
"""Words between the two halves that belong to neither: "when I say X, do Y"."""
POINTS = LEANS_BACK | {"which", "what", "he", "she", "they", "we", "you", "i"}
"""Words that point at something said or someone: "that means gear down", "which means
lights off" and "it means power off" talk about a command and teach nothing. With no
opener, "means" is only teaching when none of these comes before it and the words after
it are exactly a command's phrase."""
GREETING = frozenset({"ok", "okay", "hey", "tycho", "so", "please"})
TAKE_BACK = "Say “unlearn that” to take it back."
NOTHING_NEW = "There's nothing new to learn just now."


@dataclass(frozen=True, slots=True)
class Taught:
    """How a teaching request ends: Tycho's own line, and nothing pressed."""

    status: Status
    say: str
    detail: str = ""

    def result(
        self, progress: Progress, request: int, trace: Trace, heard: str, text: str
    ) -> Result:
        progress.commands, progress.by_brain, progress.say = (LEARN,), False, self.say
        return progress.result(request, self.status, trace, heard, text, self.detail)


class Teacher:
    def __init__(
        self,
        book: Phrasebook,
        learner: Learner | None,
        matcher: CommandMatcher,
        *,
        show: Callable[[str], None] | None = None,
    ) -> None:
        """``show``: puts Tycho's line on the Tile, for a Tycho with no voice."""
        self._book, self._learner, self._matcher, self._show = book, learner, matcher, show
        self._told_undo = False
        """Whether "unlearn that" has been mentioned: once a session is enough."""

    def heard(self, text: str, trying: bool) -> Taught | None:
        if trying:  # setup's Try it changes nothing (ADR 17)
            return None
        said = " ".join(normalize(text))
        if said in LEARN_WORDS:
            lesson = self._learner.latest() if self._learner is not None else None
            if lesson is None:
                return self._end("replied", f"{NOTHING_NEW} {self._how()}", "nothing to learn")
            return self._learn(lesson.phrase, lesson.command)
        if said in UNLEARN_WORDS:
            undone = self._book.unlearn()
            return self._end("done" if undone.ok else "replied", undone.line, "unlearn")
        parsed = taught(text, self._matcher)
        if parsed is None:
            return None
        if isinstance(parsed, str):
            return self._end("replied", f"{parsed} {self._how()}", "no command in it")
        phrase, command = parsed
        return self._learn(phrase, command.id)

    def _learn(self, phrase: str, command_id: str) -> Taught:
        learned = self._book.learn(phrase, command_id)
        if not learned.ok:
            return self._end("replied", f"I can't learn that. {learned.line}", "not learned")
        line = learned.line if self._told_undo else f"{learned.line} {TAKE_BACK}"
        self._told_undo = True
        return self._end("done", line, f"a phrase for {command_id}")

    def _end(self, status: Status, line: str, detail: str) -> Taught:
        if self._show is not None:
            self._show(line)
        return Taught(status, line, detail)

    def _how(self) -> str:
        """How to teach, with one of this game's own commands as the example."""
        known = next((c.say[0] for c in self._matcher.commands if c.say), "")
        return f"To teach me, say: when I say, then your words, then {known or 'the command'}."


def taught(text: str, matcher: CommandMatcher) -> tuple[str, Command] | str | None:
    """What ``text`` teaches: the new phrase, as it was heard, and its command; a line
    saying why not, if it's teaching that names no command; None if it isn't teaching."""
    words = _words(text)
    while words and words[0].plain in GREETING:
        words = words[1:]
    plain = tuple(word.plain for word in words)
    opener = next((o for o in OPENERS if plain[: len(o)] == o), None)
    if opener is not None:
        rest = words[len(opener) :]
        ends = [i + 1 for i, word in enumerate(rest[:-1]) if word.ended]
        found = _split(rest, ends, matcher) or _split(rest, range(1, len(rest)), matcher)
        if found is not None and _only_points(found[0]):
            return "I didn't catch the words to learn."  # "when I say that, gear down"
        return found or "I didn't catch which command that is."
    if "means" in plain[1:-1]:  # "wheels out means gear down"
        at = plain.index("means", 1)
        if POINTS.intersection(plain[:at]):
            return None  # "that means gear down" is talk about a command, for the brain
        return _split([*words[:at], *words[at + 1 :]], [at], matcher, exact=True)
    return None


def _only_points(said: str) -> bool:
    return POINTS.issuperset(rules.phrase_of(said).split())


def _split(
    words: list[_Word],
    places: range | list[int],
    matcher: CommandMatcher,
    *,
    exact: bool = False,
) -> tuple[str, Command] | None:
    """The best cut of ``words`` into the player's phrase, as it was heard, and a known
    command: an exact phrase of the command before a near one, then the longest.
    ``exact``: only an exact phrase of the command will do."""
    best: tuple[float, int, str, Command] | None = None
    for at in places:
        said = " ".join(word.heard for word in words[:at] if word.heard)
        after = [word.plain for word in words[at:]]
        while link := next((k for k in LINKS if tuple(after[: len(k)]) == k), None):
            after = after[len(link) :]
        match = matcher.match(" ".join(after))
        if not rules.phrase_of(said) or not isinstance(match, Match) or len(match.commands) != 1:
            continue
        if exact and match.similarity < 1.0:
            continue
        rank = (match.similarity, len(after), said, match.commands[0])
        if best is None or rank[:2] > best[:2]:
            best = rank
    return (best[2], best[3]) if best is not None else None


class _Word(NamedTuple):
    plain: str
    ended: bool
    """Whether a clause ended after it (a comma, a colon, a stop)."""
    heard: str
    """The word as it was heard ("we're,"), on the first plain word it gives."""


def _words(text: str) -> list[_Word]:
    found: list[_Word] = []
    for raw in text.split():
        plain = normalize(raw)
        ended = raw.rstrip("\"')\N{RIGHT DOUBLE QUOTATION MARK}")[-1:] in ",;:.!?"
        found += [
            _Word(word, ended and i == len(plain) - 1, raw if i == 0 else "")
            for i, word in enumerate(plain)
        ]
    return found
