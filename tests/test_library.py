"""The local game library (#740): one SQLite copy per kind and patch, downloaded once."""

import asyncio
import datetime
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from tests.fakes.fake_wiki import FakeWiki
from tycho.games.star_citizen.library import (
    Entry,
    Kind,
    LibraryError,
    Shelf,
    entries_of,
    file_for,
    load,
    newest,
    save,
    shelf,
)
from tycho.games.star_citizen.wiki import WikiError, WikiSource

TODAY = datetime.date(2026, 12, 13)


class Counted:
    """A kind whose download is counted, and can fail."""

    def __init__(self, entries: list[Entry]) -> None:
        self.entries = entries
        self.downloads = 0
        self.broken = False
        self.kind = Kind("things", schema=1, fetch=self.fetch)

    async def fetch(self, source: WikiSource) -> list[Entry]:
        self.downloads += 1
        if self.broken:
            raise WikiError("/api/things: HTTP 500")
        return list(self.entries)


THINGS = [Entry("a", "Alpha", {"n": 1}), Entry("b", "Beta", {"n": [2, 3]})]


def get(kind: Kind, wiki: FakeWiki, folder: Path) -> Shelf:
    return asyncio.run(shelf(kind, wiki, folder, lambda: TODAY))


def test_the_first_ask_downloads_and_saves_and_the_next_reads_the_copy(tmp_path: Path) -> None:
    things, wiki = Counted(THINGS), FakeWiki([], version="4.10.3-LIVE.1")
    first = get(things.kind, wiki, tmp_path)
    assert first.entries == tuple(THINGS)
    assert not first.stale
    assert (first.version, first.as_of) == ("4.10.3-LIVE.1", "2026-12-13")
    assert file_for(tmp_path, things.kind, "4.10.3-LIVE.1").exists()
    again = get(things.kind, wiki, tmp_path)
    assert again.entries == tuple(THINGS)
    assert things.downloads == 1


def test_a_new_patch_downloads_again_and_removes_the_old_copy(tmp_path: Path) -> None:
    things = Counted(THINGS)
    get(things.kind, FakeWiki([], version="4.10.3-LIVE.1"), tmp_path)
    things.entries = [Entry("c", "Gamma")]
    found = get(things.kind, FakeWiki([], version="4.10.4-LIVE.2"), tmp_path)
    assert [e.name for e in found.entries] == ["Gamma"]
    assert things.downloads == 2
    assert [p.name for p in tmp_path.glob("things-*")] == ["things-4.10.4-LIVE.2.sqlite"]


def test_offline_uses_the_newest_copy_marked_stale(tmp_path: Path) -> None:
    things, wiki = Counted(THINGS), FakeWiki([], version="4.10.3-LIVE.1")
    get(things.kind, wiki, tmp_path)
    wiki.offline = True
    found = get(things.kind, wiki, tmp_path)
    assert found.stale
    assert found.version == "4.10.3-LIVE.1"
    assert things.downloads == 1


def test_a_failed_download_of_a_new_patch_keeps_the_old_copy(tmp_path: Path) -> None:
    things = Counted(THINGS)
    get(things.kind, FakeWiki([], version="4.10.3-LIVE.1"), tmp_path)
    things.broken = True
    found = get(things.kind, FakeWiki([], version="4.10.4-LIVE.2"), tmp_path)
    assert found.stale
    assert found.version == "4.10.3-LIVE.1"


def test_an_empty_or_much_smaller_download_never_replaces_a_good_copy(tmp_path: Path) -> None:
    """#759: the API renamed a field, or served a patch before its data: every route
    said "I don't know a place called X" for the whole patch."""
    many = [Entry(str(n), f"Place {n}") for n in range(10)]
    things = Counted(many)
    get(things.kind, FakeWiki([], version="4.10.3-LIVE.1"), tmp_path)
    for left in ([], many[:4]):
        things.entries = left
        found = get(things.kind, FakeWiki([], version="4.10.4-LIVE.2"), tmp_path)
        assert found.stale
        assert len(found) == 10
    assert [p.name for p in tmp_path.glob("things-*")] == ["things-4.10.3-LIVE.1.sqlite"]
    things.entries = many[:6]  # a patch may drop a few
    assert len(get(things.kind, FakeWiki([], version="4.10.4-LIVE.2"), tmp_path)) == 6


def test_an_empty_download_with_nothing_on_disk_is_a_library_error(tmp_path: Path) -> None:
    with pytest.raises(LibraryError, match="nothing in it"):
        get(Counted([]).kind, FakeWiki([]), tmp_path)


def test_nothing_on_disk_and_offline_is_a_library_error(tmp_path: Path) -> None:
    wiki = FakeWiki([])
    wiki.offline = True
    with pytest.raises(LibraryError, match="no things on this PC"):
        get(Counted(THINGS).kind, wiki, tmp_path)
    assert newest(Counted(THINGS).kind, tmp_path) is None


def test_an_unreadable_copy_is_downloaded_again(tmp_path: Path) -> None:
    things, wiki = Counted(THINGS), FakeWiki([], version="4.10.3-LIVE.1")
    path = file_for(tmp_path, things.kind, "4.10.3-LIVE.1")
    path.write_bytes(b"not a database")
    assert get(things.kind, wiki, tmp_path).entries == tuple(THINGS)
    assert things.downloads == 1


def test_an_old_schema_or_another_kind_is_refused(tmp_path: Path) -> None:
    things = Counted(THINGS)
    path = tmp_path / "x.sqlite"
    save(path, things.kind, Shelf("things", "v", "d", tuple(THINGS)))
    newer = Kind("things", schema=2, fetch=things.fetch)
    with pytest.raises(ValueError, match="expected things schema 2"):
        load(path, newer)
    with pytest.raises(ValueError, match="other schema 1"):
        load(path, Kind("other", schema=1, fetch=things.fetch))
    assert load(path, things.kind).entries == tuple(THINGS)


def test_a_copy_that_cant_be_saved_is_still_used(tmp_path: Path) -> None:
    blocked = tmp_path / "file"
    blocked.write_text("a file where the folder should be")
    found = get(Counted(THINGS).kind, FakeWiki([]), blocked / "library")
    assert found.entries == tuple(THINGS)


def test_saving_leaves_no_partial_file_behind(tmp_path: Path) -> None:
    things = Counted(THINGS)
    get(things.kind, FakeWiki([]), tmp_path)
    assert not list(tmp_path.glob("*.partial"))
    with closing(sqlite3.connect(next(tmp_path.glob("*.sqlite")))) as db:
        assert db.execute("SELECT count(*) FROM entries").fetchone() == (2,)


def test_a_kinds_name_is_plain() -> None:
    with pytest.raises(ValueError, match="lower-case"):
        Kind("../escape", schema=1, fetch=Counted(THINGS).fetch)


def test_entries_of_keeps_the_first_of_each_key() -> None:
    rows = [Entry("a", "One"), Entry("a", "Two"), Entry("b", "Three")]
    assert [e.name for e in entries_of(rows)] == ["One", "Three"]
