"""Whether a phrase may be learned for a command (#51): one rule book for a phrase Tycho
noticed and one the player taught by voice.

Pure: no clock, no files. A wrong action is worse than a slow one, so every rule here
only makes Tycho learn less. What it refuses, the player can still add with their own
hands on the Commands page, which has always been theirs to decide.

A phrase is refused when:

1. it could never match (empty, too long, "and" or "then", a negation), is one of the
   session's own words, or is said as news or a question, which the fast path defers;
2. it trails off ("switch to"): the player was cut short, or Tycho heard half;
3. the command asks first (confirm-grade), is travel, or is one the brain presses only
   when the words single it out (the pack's ``named`` list): looser words for those are
   never learned by ear;
4. it holds a word that flips or redirects a command ("up", "off", "front") which none
   of the command's own phrases has: "wheels up" is never learned for gear down;
5. the fast path already hears it, as this command or another;
6. it's close enough to another command's phrase for a near match to cross over.

``tools/bench/learning_report.py`` plays every eval case through these rules, and
``tests/test_learning_eval.py`` holds what it finds: no wrong press.
"""

from collections.abc import Iterable

from tycho import safety
from tycho.commands import Command, CommandMatcher, Match
from tycho.commands.phrases import JOINERS, MEANING_WORDS, NEGATIONS, strip_filler
from tycho.commands.reserved import USES, reserved_for
from tycho.packs import Safety
from tycho.text import normalize, similarity, states

MAX_WORDS = 5
"""A phrase is a few words, as the longest built-in ones are: a sentence is the brain's
to read, each time."""
MAX_LETTERS = 60
"""As the Commands page allows."""
MIN_LETTERS = 3
CLOSE = 0.82
"""How near another command's phrase is too near: the fast path's threshold less its
margin, where a near match starts to count."""

TRAILS_OFF = frozenset({"to", "the", "a", "an", "of", "for", "at", "with", "my", "our", "some"})
"""Last words that say the player was cut short, or Tycho heard half: "switch to"."""

BY_HAND = "You can add it yourself in Tycho's window, under What to say."


def phrase_of(said: str) -> str:
    """``said`` as a phrase to learn: its plain words, without the filler the fast path
    drops ("okay ... please")."""
    return " ".join(strip_filler(normalize(said)))


def name_of(command: Command) -> str:
    """How to name a command to the player: the first way to say it."""
    return command.say[0] if command.say else command.id.replace("_", " ")


def problem(
    said: str, command: Command, matcher: CommandMatcher, lists: Safety, terms: Iterable[str]
) -> str:
    """Why ``said`` can't be learned as a way to say ``command``, in a line for the
    player; "" if it can. ``said``: the words as they were heard, so "they're" and a
    "?" still show; the phrase judged and learned is ``phrase_of(said)``."""
    phrase = phrase_of(said)
    words = tuple(phrase.split())
    letters = "".join(words)
    if len(letters) < MIN_LETTERS:
        return "That's too short to learn: a word that short is easy to mishear."
    if len(words) > MAX_WORDS or len(phrase) > MAX_LETTERS:
        return "That's too long to learn. Keep it to a few words."
    if JOINERS.intersection(words):
        return "It has “and” or “then” in it, which split a request in two."
    if NEGATIONS.intersection(words):
        return "It has a word like “no” or “stop” in it, and those always make Tycho think first."
    if (use := reserved_for(phrase, terms)) is not None:
        return f"Those are Tycho's own words, for {USES[use]}."
    if states(said) or said.rstrip().endswith("?"):
        return "It sounds like news or a question, and Tycho thinks about those first."
    if words[-1] in TRAILS_OFF:
        return f"It trails off at “{words[-1]}”, so it may be only half of what you said."
    name = name_of(command)
    if (guarded := _guarded(command, lists)) is not None:
        return f"{name.capitalize()} {guarded}, so Tycho won't learn new words for it. {BY_HAND}"
    own = {word for said_so in command.say for word in normalize(said_so)} & MEANING_WORDS
    if flips := sorted(MEANING_WORDS.intersection(words) - own):
        return f"“{flips[0]}” can change what a command means, and {name} doesn't say it. {BY_HAND}"
    heard = matcher.match(phrase)
    if isinstance(heard, Match):
        if heard.commands == (command,):
            return "Tycho already knows that one."
        return f"Tycho already hears that as {name_of(heard.commands[0])}."
    meaning = MEANING_WORDS.intersection(words)
    for other in matcher.commands:
        if other.id == command.id:
            continue
        for theirs in other.say:
            there = tuple(normalize(theirs))
            if MEANING_WORDS.intersection(there) != meaning:
                continue
            if similarity(letters, "".join(there)) >= CLOSE:
                return f"It's too close to “{theirs}”, which does something else."
    return ""


def _guarded(command: Command, lists: Safety) -> str | None:
    """Why a command's words are never learned by ear, or None."""
    steps = [step.command for step in command.expand()]
    pressed = [name for step in steps for name in (*step.setup, *step.actions)]
    if command.confirm or any(s.confirm for s in steps):
        return "always asks first"
    if any(safety.is_confirm_grade(name, lists) for name in pressed):
        return "always asks first"
    if any(name in lists.travel or name in lists.named for name in pressed):
        return "is only done when your words name it exactly"
    return None
