"""Learning a phrase for good (#51): into the player's commands file, and heard at once.

The write is the Commands page's own (``desktop.commands``, given here as ``editor``):
checked, and written only once the new file loads as Tycho loads it. Then the running
matcher takes the file's phrases (``CommandMatcher.take``), so the words work on the
very next request, with no restart. The brain's briefing isn't rebuilt: a learned phrase
never reaches the brain, which is the point.

Everything here runs on the voice loop's thread, where every match runs.
"""

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from tycho.commands import CommandFileError, CommandMatcher
from tycho.learning import rules
from tycho.learning.lessons import Learner
from tycho.packs import GamePack

log = logging.getLogger(__name__)

NOTHING_LEARNED = "I haven't learned anything to take back."


class Editor(Protocol):
    """The player's commands file, as the Commands page edits it."""

    def add_phrase(self, command_id: object, phrase: object) -> dict[str, object]: ...

    def remove_phrase(self, command_id: object, phrase: object) -> dict[str, object]: ...


@dataclass(frozen=True, slots=True)
class Outcome:
    ok: bool
    line: str
    """For the player: what was learned, or why not."""
    command: str = ""


class Phrasebook:
    def __init__(
        self,
        matcher: CommandMatcher,
        pack: GamePack,
        editor: Editor,
        user_file: Path,
        learner: Learner | None = None,
    ) -> None:
        self._matcher, self._pack, self._editor = matcher, pack, editor
        self._file, self._learner = user_file, learner
        self._last: tuple[str, str] | None = None
        """The phrase learned last, and its command: what "unlearn that" takes back."""

    def learn(self, said: str, command_id: str) -> Outcome:
        """Make what was ``said`` a way to say the command, if the rules allow it."""
        phrase = rules.phrase_of(said)
        command = self._matcher.get(command_id)
        if command is None:
            return Outcome(False, "That command isn't one Tycho knows.")
        lists, terms = self._pack.safety, self._pack.terms
        if why := rules.problem(said, command, self._matcher, lists, terms):
            return Outcome(False, why, command_id)
        written = self._editor.add_phrase(command_id, phrase)
        if written.get("ok") is not True:
            return Outcome(False, str(written.get("problem") or "That couldn't be saved."))
        self.reload()
        self._last = (phrase, command_id)
        if self._learner is not None:
            self._learner.learned(phrase)
        log.info("Learned a phrase for %s", command_id)  # the words stay out of the log
        name = rules.name_of(command)
        return Outcome(True, f"Learned. {phrase.capitalize()} now means {name}.", command_id)

    def unlearn(self) -> Outcome:
        """Take back the phrase learned last."""
        if self._last is None:
            return Outcome(False, NOTHING_LEARNED)
        phrase, command_id = self._last
        removed = self._editor.remove_phrase(command_id, phrase)
        if removed.get("ok") is not True:
            return Outcome(False, str(removed.get("problem") or "That couldn't be undone."))
        self._last = None
        self.reload()
        if self._learner is not None:
            self._learner.doubt(phrase)
        log.info("Unlearned a phrase for %s", command_id)
        return Outcome(True, f"Forgotten. {phrase.capitalize()} is no longer a command.")

    def reload(self) -> bool:
        """Hear the commands file as it is now. False, and nothing changes, if the file
        can't be used: the phrases Tycho had stay."""
        try:
            fresh = CommandMatcher.default(self._file, pack=self._pack)
        except CommandFileError as e:
            log.warning("Couldn't take up the changed commands file: %s", e)
            return False
        self._matcher.take(fresh)
        return True
