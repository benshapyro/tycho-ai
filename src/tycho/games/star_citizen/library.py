"""Tycho's local game library (#740, ADR 15's amendment of 13 Dec 2026): game data kept
on the player's PC, one SQLite file per kind of data and per patch, answered from first,
with the websites as the backup and the refresh.

A *kind* (``Kind``) says how to download its entries (``fetch``) and the schema of the
facts it keeps. ``shelf`` is the one entry point: it uses the copy for the current patch
if there is one, downloads one if not, and falls back to the newest copy on disk (marked
stale) when the source can't be reached. ``newest`` reads the newest copy on disk without
asking anything online, for when the download is still running.

The ship data (``data.py``) came first and keeps its own file; places (``map_places.py``)
are the first kind here. A new kind is a ``Kind`` and a reader of its ``Shelf``: see
``src/tycho/knowledge/AGENTS.md`` ("The local game library") before adding one.

Like the ship data, the copies are built on each PC in ``paths.knowledge_dir()/library``,
never in the repository: the Star Citizen Wiki API's data has no licence to share it.
"""

import asyncio
import datetime
import json
import logging
import os
import re
import sqlite3
import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tycho.games.star_citizen.wiki import WikiError, WikiSource, current_version

log = logging.getLogger(__name__)

FOLDER = "library"
"""The library's folder, in ``paths.knowledge_dir()``."""
_KIND = re.compile(r"[a-z][a-z0-9_]{0,31}")
SHORT_SHARE = 0.5
"""A download with under this share of the last copy's entries is taken as broken, not
as the patch: the source renamed a field, or served a patch before its data (#759)."""


class LibraryError(Exception):
    """There's no copy of this kind on this PC, and it couldn't be downloaded."""


@dataclass(frozen=True, slots=True)
class Entry:
    """One thing the library knows: its source's own id, its name, and its facts (JSON)."""

    key: str
    name: str
    facts: Mapping[str, Any] = field(default_factory=dict[str, Any])


@dataclass(frozen=True, slots=True)
class Kind:
    """A kind of data the library keeps (places, ...)."""

    name: str
    """Its file's name before the patch: ``places-4.10.3-LIVE.13165946.sqlite``."""
    schema: int
    """Bump when the facts kept change, so old copies are downloaded again."""
    fetch: Callable[[WikiSource], Awaitable[list[Entry]]]
    """Every entry for the current patch. Raises ``WikiError`` on any failure."""

    def __post_init__(self) -> None:
        if not _KIND.fullmatch(self.name):
            raise ValueError(f"a kind's name is lower-case letters: {self.name!r}")


@dataclass(frozen=True, slots=True)
class Shelf:
    """One kind's entries for one patch."""

    kind: str
    version: str
    """The patch, e.g. "4.10.3-LIVE.13165946"."""
    as_of: str
    """The day it was downloaded."""
    entries: tuple[Entry, ...]
    stale: bool = False
    """It's for an earlier patch, or the current patch couldn't be checked."""

    def __len__(self) -> int:
        return len(self.entries)


async def shelf(
    kind: Kind,
    source: WikiSource,
    folder: Path,
    today: Callable[[], datetime.date] = datetime.date.today,
) -> Shelf:
    """``kind``'s entries for the current patch: from the copy on disk if there is one,
    else downloaded and saved; the newest copy on disk, stale, if the source can't be
    reached. ``LibraryError`` if there's neither."""
    try:
        version = await current_version(source)
    except WikiError as e:
        return await _fallback(kind, folder, f"can't check the current patch ({e})")
    path = file_for(folder, kind, version)
    if await asyncio.to_thread(path.exists):
        try:
            return await asyncio.to_thread(load, path, kind)
        except (sqlite3.Error, ValueError, KeyError) as e:
            log.warning("Library: %s is unreadable (%s); downloading it again", path, e)
    try:
        entries = await kind.fetch(source)
        before = await asyncio.to_thread(newest, kind, folder)
        if short := too_few(len(entries), len(before) if before is not None else None):
            raise WikiError(short)
    except WikiError as e:
        return await _fallback(kind, folder, f"couldn't download the {version} {kind.name} ({e})")
    found = Shelf(kind.name, version, today().isoformat(), tuple(entries))
    try:
        await asyncio.to_thread(save, path, kind, found)
        await asyncio.to_thread(_remove_others, folder, kind, path)
    except (OSError, sqlite3.Error) as e:
        # A full disk or a locked file: use it this session rather than not at all.
        log.warning(
            "Library: couldn't save %s to %s (%s); using it until restart", kind.name, path, e
        )
    else:
        log.info("Library: %d %s for %s, saved to %s", len(found), kind.name, version, path)
    return found


def too_few(found: int, before: int | None) -> str:
    """Why a download of ``found`` entries can't be right, or "": none at all, or under
    ``SHORT_SHARE`` of the ``before`` the last copy had. It never replaces a good copy
    then: the older copy, or the backup source, answers instead (#759)."""
    if found <= 0:
        return "it had nothing in it"
    if before and found < before * SHORT_SHARE:
        return f"it had {found} entries, against {before} before"
    return ""


def newest(kind: Kind, folder: Path) -> Shelf | None:
    """The newest readable copy of ``kind`` on disk, marked stale; None if there's none.
    Blocking, and online for nothing."""
    for path in _copies(folder, kind):
        try:
            return load(path, kind, stale=True)
        except sqlite3.Error, ValueError, KeyError:
            continue
    return None


def file_for(folder: Path, kind: Kind, version: str) -> Path:
    return folder / f"{kind.name}-{re.sub(r'[^A-Za-z0-9._-]', '_', version)}.sqlite"


def save(path: Path, kind: Kind, found: Shelf) -> None:
    """Write the whole copy to a temporary file, then swap it in, so a crash halfway
    never leaves a broken copy behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.stem}.{uuid.uuid4().hex[:8]}.partial")
    try:
        with closing(sqlite3.connect(partial)) as db, db:
            db.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute(
                "CREATE TABLE entries (key TEXT PRIMARY KEY, name TEXT NOT NULL,"
                " facts TEXT NOT NULL)"
            )
            db.execute("CREATE INDEX entries_by_name ON entries (name)")
            db.executemany(
                "INSERT INTO meta VALUES (?, ?)",
                [
                    ("kind", kind.name),
                    ("schema", str(kind.schema)),
                    ("version", found.version),
                    ("as_of", found.as_of),
                    ("source", "api.star-citizen.wiki"),
                ],
            )
            db.executemany(
                "INSERT OR REPLACE INTO entries VALUES (?, ?, ?)",
                [(e.key, e.name, json.dumps(dict(e.facts))) for e in found.entries],
            )
        os.replace(partial, path)
    finally:
        partial.unlink(missing_ok=True)  # left only if writing or the swap failed


def load(path: Path, kind: Kind, *, stale: bool = False) -> Shelf:
    """The copy at ``path``. ``ValueError`` if it's another kind's or an old schema's."""
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        meta = dict(db.execute("SELECT key, value FROM meta").fetchall())
        if meta.get("kind") != kind.name or meta.get("schema") != str(kind.schema):
            raise ValueError(
                f"{meta.get('kind')} schema {meta.get('schema')}, expected"
                f" {kind.name} schema {kind.schema}"
            )
        rows = db.execute("SELECT key, name, facts FROM entries ORDER BY rowid").fetchall()
    entries = tuple(Entry(k, n, json.loads(f)) for k, n, f in rows)
    return Shelf(kind.name, meta["version"], meta["as_of"], entries, stale=stale)


async def _fallback(kind: Kind, folder: Path, problem: str) -> Shelf:
    if (found := await asyncio.to_thread(newest, kind, folder)) is not None:
        log.warning("Library: %s, so using the %s for %s", problem, kind.name, found.version)
        return found
    raise LibraryError(f"no {kind.name} on this PC, and {problem}")


def _copies(folder: Path, kind: Kind) -> list[Path]:
    """The copies of ``kind`` on disk, newest first."""
    try:
        found = list(folder.glob(f"{kind.name}-*.sqlite"))
        return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return []


def _remove_others(folder: Path, kind: Kind, keep: Path) -> None:
    for old in _copies(folder, kind):
        if old != keep:
            try:
                old.unlink()
            except OSError as e:
                log.debug("Library: couldn't remove the old copy %s: %s", old, e)


def entries_of(rows: Iterable[Entry]) -> tuple[Entry, ...]:
    """``rows`` without a second entry for the same key (the first is kept)."""
    seen: set[str] = set()
    kept: list[Entry] = []
    for row in rows:
        if row.key not in seen:
            seen.add(row.key)
            kept.append(row)
    return tuple(kept)
