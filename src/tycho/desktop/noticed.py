"""The window's side of learning (#51): what Tycho noticed about how the player talks,
with Add and Not this, and the player's own phrase changes heard at once.

The window's calls come on threads of their own. Reading what was noticed is safe from
any of them; anything that changes the phrases the running Tycho hears goes to the
voice loop's thread (``on_loop``, the host's ``run_now``), where every match runs.
"""

import logging
from collections.abc import Callable

from tycho.learning import Learning, Outcome

log = logging.getLogger(__name__)

NOT_NOW = "Tycho is busy, so that couldn't be added just now. Try again in a moment."


class Noticed:
    def __init__(self, learning: Learning, on_loop: Callable[[Callable[[], None]], bool]) -> None:
        """``on_loop`` runs a call on the voice loop's thread and waits for it: False if
        the loop isn't running."""
        self._learning, self._on_loop = learning, on_loop

    def lessons(self) -> list[dict[str, object]]:
        """Each phrase Tycho could learn, newest first, as the page shows it."""
        return [
            {
                "phrase": lesson.phrase,
                "command": lesson.command,
                "name": lesson.name,
                "how": lesson.how,
                "times": lesson.times,
                "seconds": round(lesson.took_ms / 1000, 1),
            }
            for lesson in self._learning.learner.lessons()
        ]

    def learn(self, command_id: object, phrase: object) -> dict[str, object]:
        """Add: the phrase becomes the command's, by the same rules as one taught by voice."""
        if not isinstance(command_id, str) or not isinstance(phrase, str):
            return {"ok": False, "problem": "That isn't a phrase and a command."}
        done: list[Outcome] = []
        if not self._run(lambda: done.append(self._learning.book.learn(phrase, command_id))):
            return {"ok": False, "problem": NOT_NOW}
        outcome = done[0]
        return {"ok": True, "said": outcome.line} if outcome.ok else _no(outcome.line)

    def decline(self, command_id: object, phrase: object) -> dict[str, object]:
        """Not this: gone from the list, and never offered again."""
        if not isinstance(command_id, str) or not isinstance(phrase, str):
            return {"ok": False, "problem": "That isn't a phrase and a command."}
        self._learning.learner.decline(phrase, command_id)
        return {"ok": True}

    def reload(self) -> bool:
        """The commands file changed (the Commands page): hear it as it is now."""
        done: list[bool] = []
        return self._run(lambda: done.append(self._learning.book.reload())) and done == [True]

    def _run(self, call: Callable[[], None]) -> bool:
        try:
            return self._on_loop(call)
        except Exception:  # the loop was busy past its wait, or the call itself broke
            log.exception("A change to the phrases couldn't be applied now")
            return False


def _no(problem: str) -> dict[str, object]:
    return {"ok": False, "problem": problem}
