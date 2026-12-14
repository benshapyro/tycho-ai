"""The suggestions the player turned down (#51), so Tycho doesn't offer them again.

A small file beside the player's commands, ``learning.toml``: each entry is a phrase and
the command it was offered for, written only when the player presses Not this. Nothing
else is kept about how they talk: what Tycho noticed lives in memory and goes when Tycho
quits. A file that can't be read is taken as empty and never written over (#612): until
the player mends or deletes it, a Not this lasts only while Tycho runs, and the worst
that happens is an offer made twice.
"""

import logging
import threading
import tomllib
from pathlib import Path
from typing import Any, cast

from tycho.settings_toml import toml_value, write_atomic
from tycho.text import normalize

log = logging.getLogger(__name__)

MOST = 500
"""The most kept: the oldest go first."""
NEW_FILE = (
    "# Phrases Tycho offered to learn and you turned down (Not this), so it won't offer\n"
    "# them again. Delete an entry, or this file, to be offered it again.\n"
)


class Declined:
    """The list, read once and kept in step with its file. Safe from any thread."""

    def __init__(self, path: Path | None) -> None:
        """``path``: None keeps the list in memory only (tests, and the replay tool)."""
        self._path = path
        self._lock = threading.Lock()
        self._broken = False
        """The file couldn't be read: it's the player's to mend, so it's never written."""
        self._kept: list[tuple[str, str]] = self._read()

    def has(self, phrase: str, command: str) -> bool:
        with self._lock:
            return (_key(phrase), command) in self._kept

    def add(self, phrase: str, command: str) -> None:
        entry = (_key(phrase), command)
        with self._lock:
            if not entry[0] or entry in self._kept:
                return
            self._kept = [*self._kept, entry][-MOST:]
            if self._path is None or self._broken:
                return
            lines = [NEW_FILE]
            for said, for_command in self._kept:
                lines += [
                    "[[declined]]",
                    f"phrase = {toml_value(said)}",
                    f"command = {toml_value(for_command)}",
                    "",
                ]
            try:
                write_atomic(self._path, "\n".join(lines))
            except OSError as e:
                log.warning("Couldn't save %s: %s", self._path.name, e)

    def _read(self) -> list[tuple[str, str]]:
        if self._path is None or not self._path.exists():
            return []
        try:
            data = tomllib.loads(self._path.read_text("utf-8-sig"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
            log.warning("Couldn't read %s, so it's taken as empty: %s", self._path.name, e)
            self._broken = True
            return []
        raw: Any = data.get("declined", [])
        found: list[tuple[str, str]] = []
        for entry in cast(list[Any], raw) if isinstance(raw, list) else []:
            if not isinstance(entry, dict):
                continue
            table = cast(dict[str, Any], entry)
            phrase, command = table.get("phrase"), table.get("command")
            if isinstance(phrase, str) and isinstance(command, str) and _key(phrase):
                found.append((_key(phrase), command))
        return found[-MOST:]


def _key(phrase: str) -> str:
    return " ".join(normalize(phrase))
