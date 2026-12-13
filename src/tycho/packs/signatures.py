"""A pack's ``signatures.toml`` (ADR 18, #691): numbers the game shows for something the
player scans, each with the thing it means. Out of ``pack.py`` (ADR 19's line limit).

The game shows one number for a cluster: a thing's own number times how many of it there
are. The table is data, kept by hand and checked in the game, so every entry names the
patch it was checked in and where the number came from. The sums are code
(``games/star_citizen/scan.py``): a pack never runs anything.

    most = 20          # the largest count the sums try
    look = ["what am i scanning"]   # asks Tycho to read the number off the screen


    [[signature]]
    name = "Beryl"
    base = 3540
    kind = "ore"
    patch = "4.9"
    source = "community tables"
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import cast

MOST = 20
"""The largest count tried when a table doesn't say."""
_LIMIT = 100
"""No table may ask for a larger count than this: every count is one more sum."""
_KEYS = frozenset({"name", "base", "kind", "patch", "source"})
_PHRASES = 12
"""The most look phrases a table may give."""


@dataclass(frozen=True, slots=True)
class Signature:
    name: str
    base: int
    """The number shown for one of it."""
    kind: str
    """What sort of thing it is, in the pack's own word ("ore")."""
    patch: str
    """The game patch the number was last checked in."""
    source: str
    """Where the number came from."""


@dataclass(frozen=True, slots=True)
class Signatures:
    entries: tuple[Signature, ...]
    most: int = MOST
    """The largest count the sums try."""
    look: tuple[str, ...] = ()
    """What asks Tycho to read a scan's number off the game window (#691): only these,
    never the pack's other look phrases (Ben, 28 November 2026)."""

    @property
    def patches(self) -> tuple[str, ...]:
        """Every patch an entry was checked in, oldest first, as versions ("4.9" before
        "4.10", #758)."""
        return tuple(sorted({entry.patch for entry in self.entries}, key=_version))


def read(table: Mapping[str, object], where: str) -> Signatures:
    """``signatures.toml`` checked; ``ValueError`` says what's wrong with it."""
    if extra := sorted(table.keys() - {"most", "look", "signature"}):
        raise ValueError(f"{where}: unknown settings: {', '.join(extra)}")
    most = table.get("most", MOST)
    if not _whole(most) or not 1 <= cast(int, most) <= _LIMIT:
        raise ValueError(f"{where}: most must be a whole number from 1 to {_LIMIT}")
    rows = table.get("signature")
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"{where}: needs at least one [[signature]]")
    entries: list[Signature] = []
    names: set[str] = set()
    bases: dict[int, str] = {}
    for row in cast(list[object], rows):
        if not isinstance(row, dict):
            raise ValueError(f"{where}: each [[signature]] is a table")
        entry = _entry(cast(dict[str, object], row), where)
        if entry.name.lower() in names:
            raise ValueError(f"{where}: {entry.name} is listed twice")
        if entry.base in bases:
            raise ValueError(
                f"{where}: {entry.name} and {bases[entry.base]} have the same base, "
                f"{entry.base}: nothing could tell them apart"
            )
        names.add(entry.name.lower())
        bases[entry.base] = entry.name
        entries.append(entry)
    return Signatures(tuple(entries), cast(int, most), _phrases(table.get("look", []), where))


def _phrases(value: object, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or len(cast(list[object], value)) > _PHRASES:
        raise ValueError(f"{where}: look must be a list of at most {_PHRASES} phrases")
    phrases = cast(list[object], value)
    if not all(isinstance(p, str) and p.strip() for p in phrases):
        raise ValueError(f"{where}: each look phrase must be words")
    return tuple(" ".join(cast(str, p).split()) for p in phrases)


def _entry(row: Mapping[str, object], where: str) -> Signature:
    if extra := sorted(row.keys() - _KEYS):
        raise ValueError(f"{where}: a signature has no {', '.join(extra)}")
    name = _words(row, "name", where, "a signature")
    base = row.get("base")
    if not _whole(base) or cast(int, base) < 1:
        raise ValueError(f"{where}: {name}'s base must be a whole number above 0")
    return Signature(
        name=name,
        base=cast(int, base),
        kind=_words(row, "kind", where, name),
        patch=_words(row, "patch", where, name),
        source=_words(row, "source", where, name),
    )


def _words(row: Mapping[str, object], key: str, where: str, whose: str) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where}: {whose} needs a {key}")
    return " ".join(value.split())


def _whole(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _version(patch: str) -> tuple[int, ...]:
    """A patch's numbers, to sort by: "4.10.3-LIVE.13165946" is (4, 10, 3, 13165946)."""
    return tuple(int(n) for n in re.findall(r"\d+", patch))
