"""Tycho learns the way the player talks (#51, ADR 14's amendment of 13 December 2026).

A phrase the fast path knows is pressed in about a quarter of a second, with no brain
and no key for one. A phrase it doesn't know goes to the brain: two or three seconds, a
paid request, and none at all without a key. So the fastest Tycho is one that knows the
player's own words, and this package gets it there three ways:

- ``lessons``: it notices words the brain keeps resolving to one command, and a miss
  the player then said another way, and offers them;
- ``teaching``: the player teaches by voice ("when I say wheels out, gear down"), says
  yes to an offer ("learn that"), or takes one back ("unlearn that");
- ``book``: a learned phrase goes into the player's own commands file and is heard on
  the next request, with no restart.

What never happens: nothing is learned without the player's yes; nothing is learned for
a command that asks first, for travel, or with a word that flips a command's meaning
(``rules``); nothing about how the player talks is saved but the phrases they accepted
(``commands.toml``) and the offers they turned down (``learning.toml``); and nothing
leaves the PC.
"""

from dataclasses import dataclass
from pathlib import Path

from tycho.commands import CommandMatcher
from tycho.learning.book import Editor, Outcome, Phrasebook
from tycho.learning.declined import Declined
from tycho.learning.lessons import Learner, Lesson
from tycho.learning.teaching import Teacher
from tycho.packs import GamePack
from tycho.runtime.ports import Display
from tycho.tile.cards import notice

__all__ = ["Learner", "Learning", "Lesson", "Outcome", "Phrasebook", "Teacher", "start"]


@dataclass(frozen=True, slots=True)
class Learning:
    """One game's learning, for the running session and the window."""

    learner: Learner
    book: Phrasebook
    teacher: Teacher


def start(
    matcher: CommandMatcher,
    pack: GamePack,
    editor: Editor,
    user_file: Path,
    declined_file: Path | None,
    *,
    display: Display | None = None,
    spoken: bool = True,
) -> Learning | None:
    """Learning for ``pack``, around the session's own ``matcher``. None for a game
    Tycho presses nothing in: there are no commands to learn words for. ``display``: the
    Tile, for the one-time offer; and for Tycho's line too when it has no voice
    (``spoken`` False)."""
    if pack.safety.keys_off or not matcher.commands:
        return None

    def show(line: str) -> None:
        # Never over an answer's card that's still being read (#550).
        if display is not None and not display.answering():
            display.show(notice(line))

    learner = Learner(
        matcher,
        pack.safety,
        pack.terms,
        Declined(declined_file),
        offer=lambda lesson: show(lesson.offer),
    )
    book = Phrasebook(matcher, pack, editor, user_file, learner)
    teacher = Teacher(book, learner, matcher, show=None if spoken else show)
    return Learning(learner, book, teacher)
