"""What a mining scan's number means (#691): the pack's table, the sums, and the
numbers as a player says them."""

import asyncio
import json
import re
import shutil
import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.fakes.fake_pack import FOLDER, REGISTRY
from tycho.games import BUILT_IN
from tycho.games.star_citizen.scan import ScanSignature, matches, readings
from tycho.packs import STAR_CITIZEN, PackError, built_in, load_pack
from tycho.packs.signatures import Signature, Signatures, read

BERYL = Signature("Beryl", 3540, "ore", "4.9", "community mining tables")


def _table() -> Signatures:
    table = built_in(STAR_CITIZEN).signatures
    assert table is not None
    return table


def _ask(number: str, table: Signatures | None = None) -> dict[str, Any]:
    result = asyncio.run(ScanSignature(table or _table()).run({"number": number}))
    assert not result.is_error
    return json.loads(result.content)


def _names(answer: dict[str, Any]) -> list[tuple[str, int]]:
    return [(match["name"], match["count"]) for match in answer["matches"]]


# --- The sums -----------------------------------------------------------------------------


def test_a_scan_s_number_is_one_rock_s_number_times_the_rocks() -> None:
    answer = _ask("10,620")
    assert _names(answer) == [("Beryl", 3)]
    assert answer["matches"][0] == {"name": "Beryl", "kind": "ore", "count": 3, "each": 3540}


def test_the_number_comes_back_for_tycho_to_say_first() -> None:
    # Most totals are one digit from another ore's: said back, a mishearing is heard.
    assert _ask("17700")["say_first"] == "17,700"
    assert _ask("17700")["number"] == "17,700"


def test_a_number_several_things_make_names_every_one() -> None:
    answer = _ask("57,600")
    assert _names(answer) == [("Aslarite", 15), ("Bexalite", 16), ("Savrilium", 18)]
    assert "3 things make 57,600" in answer["note"]
    assert _names(_ask("19200")) == [("Aslarite", 5), ("Savrilium", 6)]
    assert "note" not in _ask("10620")


def test_a_number_nothing_makes_is_a_miss_never_the_nearest() -> None:
    # 10,625 is 5 from three Beryl rocks: a guess would name the wrong ore.
    answer = _ask("10,625")
    assert "matches" not in answer
    assert "nothing in the table makes 10,625" in answer["not_found"]
    assert "Beryl" not in json.dumps(answer)
    assert "read it again" in answer["next"]


def test_words_with_no_number_are_a_miss() -> None:
    assert "no number" in _ask("that rock over there")["not_found"]
    assert "no number" in _ask("")["not_found"]


def test_the_sums_stop_at_the_table_s_largest_cluster() -> None:
    small = Signatures((BERYL,), most=3)
    assert sorted(matches(small)) == [3540, 7080, 10620]
    assert "not_found" in _ask("14160", small)  # four rocks: more than this table tries
    assert _names(_ask("14160")) == [("Beryl", 4)]


def test_every_total_is_exact_for_the_whole_table() -> None:
    table = _table()
    totals = matches(table)
    assert all(
        any(entry.base * count == total for entry, count in made) for total, made in totals.items()
    )
    assert len(table.entries) == 29
    assert len(totals) == 536  # 29 things x 20, less the 44 a tie shares
    assert sum(len(made) > 1 for made in totals.values()) == 34


def test_the_source_names_the_newest_patch_as_versions_sort() -> None:
    """#758: "4.10" sorted before "4.9" as text, so the source named the older patch."""
    newer = Signature("Agricium", 3580, "ore", "4.10.3", "community mining tables")
    table = Signatures((BERYL, newer))
    assert table.patches == ("4.9", "4.10.3")
    assert "checked in patch 4.10.3" in _ask("3,540", table)["source"]


def test_a_scan_is_kept_for_the_follow_ups_unlike_a_fleet_note() -> None:
    """#758: instant, but a real look-up: "and two of them?" needs it."""
    from tycho.brain.lookups import recorded
    from tycho.games.star_citizen.fleet import FleetUpdate

    assert recorded(ScanSignature(_table()))
    assert not recorded(FleetUpdate.__new__(FleetUpdate))


def test_it_answers_at_once() -> None:
    lookup = ScanSignature(_table())
    assert lookup.instant is True
    assert lookup.name == "scan_signature"
    assert lookup.input_schema["additionalProperties"] is False
    asyncio.run(lookup.prepare())


# --- A number as the player says it -------------------------------------------------------


@pytest.mark.parametrize(
    ("said", "number"),
    [
        ("10620", 10620),
        ("10,620", 10620),
        ("10.620", 10620),
        ("10 620", 10620),
        ("106 20", 10620),
        ("10 6 20", 10620),
        ("ten six twenty", 10620),
        ("ten thousand six hundred twenty", 10620),
        ("ten thousand six hundred and twenty", 10620),
        ("ten thousand six twenty", 10620),
        ("one oh six two oh", 10620),
        ("10 thousand 620", 10620),
        ("thirty-five forty", 3540),
        ("thirty five hundred forty", 3540),
        ("three thousand five hundred forty", 3540),
        ("seventeen seven hundred", 17700),
        ("seventeen point seven K", 17700),
        ("17.7k", 17700),
        # #758: a short form inside a sentence, a point before "thousand", and a stray
        # number word before written digits.
        ("it's 17.7k", 17700),
        ("17.700k", 17700),
        ("ten point six thousand", 10600),
        ("10.6 thousand", 10600),
        ("this one 10,620", 10620),
        ("point six thousand", 0),
        ("ten point six", 0),
        ("3k", 3000),
        ("a signature of 3,540 I think", 3540),
        ("Twenty-One Two Forty", 21240),
        ("eighty five thousand six hundred", 85600),
    ],
)
def test_a_spoken_number_is_read_as_it_was_meant(said: str, number: int) -> None:
    read_as = readings(said)
    if number:
        assert read_as[0] == number
    else:  # not a way Tycho reads a number: it never half-reads one into a match
        assert all(n not in matches(_table()) for n in read_as)


def test_a_stray_word_before_written_digits_is_read_without_it_first() -> None:
    assert readings("this one 10,620") == [10620, 110620]
    assert _ask("I've got one at 10,620")["number"] == "10,620"


def test_the_plain_reading_comes_first_and_the_table_picks() -> None:
    assert readings("thirty five forty") == [3540, 30540]
    assert _ask("thirty five forty")["number"] == "3,540"
    assert _ask("ten six twenty")["number"] == "10,620"
    assert _names(_ask("seventeen seven hundred")) == [("Beryl", 5)]


@pytest.mark.parametrize(
    "said",
    ["", "hundred", "thousand", "one thousand two thousand", "1 2 3 4 5 6 7 8 9 10 11 12 13"],
)
def test_what_isn_t_a_number_reads_as_none(said: str) -> None:
    assert readings(said) == []


def test_a_number_given_as_a_number_is_read_too() -> None:
    result = asyncio.run(ScanSignature(_table()).run({"number": 10620}))
    assert _names(json.loads(result.content)) == [("Beryl", 3)]


# --- The pack's table ---------------------------------------------------------------------


def test_star_citizen_s_table_says_where_each_number_came_from() -> None:
    table = _table()
    assert table.most == 20
    assert all(entry.patch and entry.source for entry in table.entries)
    assert table.patches == ("4.9",)
    assert next(e for e in table.entries if e.name == "Quantainium").base == 3170


def test_a_pack_without_the_table_has_no_scan_look_up() -> None:
    build = BUILT_IN.lookups["mining"]
    with_table = build(SimpleNamespace(pack=built_in(STAR_CITIZEN)))  # pyright: ignore[reportArgumentType]
    assert [lookup.name for lookup in with_table.lookups] == ["mining_lookup", "scan_signature"]
    without = build(SimpleNamespace(pack=SimpleNamespace(signatures=None)))  # pyright: ignore[reportArgumentType]
    assert [lookup.name for lookup in without.lookups] == ["mining_lookup"]


ROW = '[[signature]]\nname = "Beryl"\nbase = 3540\nkind = "ore"\npatch = "4.9"\nsource = "s"\n'


def test_a_pack_may_bring_a_table(tmp_path: Path) -> None:
    folder = tmp_path / "fake-game"
    shutil.copytree(Path(str(FOLDER)), folder)
    assert load_pack(folder, built_in=False, registry=REGISTRY).signatures is None
    (folder / "signatures.toml").write_text("most = 5\n" + ROW, "utf-8")
    table = load_pack(folder, built_in=False, registry=REGISTRY).signatures
    assert table == Signatures((Signature("Beryl", 3540, "ore", "4.9", "s"),), most=5)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("most = 5\n", "needs at least one [[signature]]"),
        ("colour = 1\n" + ROW, "unknown settings: colour"),
        ("most = 0\n" + ROW, "most must be a whole number from 1 to 100"),
        ("most = 101\n" + ROW, "most must be a whole number from 1 to 100"),
        ("most = true\n" + ROW, "most must be a whole number"),
        (ROW + ROW, "Beryl is listed twice"),
        (ROW + ROW.replace("Beryl", "Gold"), "Gold and Beryl have the same base, 3540"),
        (ROW.replace("3540", "0"), "Beryl's base must be a whole number above 0"),
        (ROW.replace("3540", "35.4"), "Beryl's base must be a whole number above 0"),
        (ROW.replace('patch = "4.9"\n', ""), "Beryl needs a patch"),
        (ROW.replace('source = "s"', 'source = " "'), "Beryl needs a source"),
        (ROW.replace('name = "Beryl"\n', ""), "a signature needs a name"),
        (ROW + "chance = 3\n", "a signature has no chance"),
        ('look = "read it"\n' + ROW, "look must be a list of at most 12 phrases"),
        ("look = [" + '"a", ' * 13 + "]\n" + ROW, "look must be a list of at most 12 phrases"),
        ('look = ["  "]\n' + ROW, "each look phrase must be words"),
        ("look = [3]\n" + ROW, "each look phrase must be words"),
    ],
)
def test_a_table_that_isn_t_right_is_refused_with_why(
    tmp_path: Path, text: str, message: str
) -> None:
    folder = tmp_path / "fake-game"
    shutil.copytree(Path(str(FOLDER)), folder)
    (folder / "signatures.toml").write_text(text, "utf-8")
    with pytest.raises(PackError, match=re.escape(f"fake-game/signatures.toml: {message}")):
        load_pack(folder, built_in=False, registry=REGISTRY)
    table = tomllib.loads(text)
    with pytest.raises(ValueError, match=re.escape(message)):
        read(table, "x")
