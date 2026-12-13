"""Ships' stock loadouts (#617): the parts a ship comes fitted with, from its own record in
the Wiki API, and the ship look-up's ``loadout``."""

import asyncio
import json
from pathlib import Path
from typing import Any

from tests.fakes.fake_wiki import FakeUex, FakeWiki, uex_vehicle, vehicle
from tycho.games.star_citizen import ship_lookup
from tycho.games.star_citizen.loadouts import Loadouts, loadout
from tycho.games.star_citizen.ship_lookup import ShipLookup
from tycho.games.star_citizen.ships import ShipLibrary, concepts_from_uex, ships_from_wiki


def _port(kind: str, size: int, name: str, *inside: dict[str, Any], **item: Any) -> dict[str, Any]:
    """A port shaped like the API's (4.10.3-LIVE.13165946), with only what Tycho reads."""
    return {
        "type": kind,
        "installed_size": size,
        "equipped_item": {"name": name, "size": size, "grade": "A", "class": None} | item,
        "ports": list(inside) or None,
    }


def _military(kind: str, size: int, name: str) -> dict[str, Any]:
    return _port(kind, size, name, grade="C", **{"class": "Military"})


GLADIUS = {
    # The Gladius's ports, 4.10.3: guns inside gimbal mounts, missiles inside racks, the
    # components on their own, and parts no one means by "loadout".
    "class_name": "AEGS_Gladius",
    "ports": [
        _port("WeaponDefensive", 1, "Aegis Gladius - Noise Launcher"),
        _port(
            "MissileLauncher",
            3,
            "MSD-322 Missile Rack",
            _port("Missile", 2, "Ignite II Missile"),
            _port("Missile", 2, "Ignite II Missile"),
        ),
        _port(
            "MissileLauncher",
            3,
            "MSD-313 Missile Rack",
            _port("Missile", 3, "Arrester III Missile"),
        ),
        _port(
            "Turret",
            3,
            "VariPuck S3 Gimbal Mount",
            _port("WeaponGun", 3, "CF-337 Panther Repeater"),
        ),
        _port(
            "Turret",
            3,
            "VariPuck S3 Gimbal Mount",
            _port("WeaponGun", 3, "CF-337 Panther Repeater"),
        ),
        _port(
            "Turret", 3, "VariPuck S3 Gimbal Mount", _port("WeaponGun", 3, "Mantis GT-220 Gatling")
        ),
        _military("Cooler", 1, "Bracer"),
        _military("Cooler", 1, "Bracer"),
        _military("PowerPlant", 1, "Regulus"),
        _military("Shield", 1, "AllStop"),
        _military("Shield", 1, "AllStop"),
        _military("QuantumDrive", 1, "Beacon"),
        _port("ManneuverThruster", 2, "<= PLACEHOLDER =>"),
        _port("Seat", 1, "TRGT. STATUS"),
        _port("WeaponGun", 1, "<= PLACEHOLDER =>"),
    ],
}


def test_a_loadout_is_each_kind_of_part_biggest_first() -> None:
    # The size in its own field, never in the item's words too: the loadout card has
    # a column for it, and the rows read "... S3 | S3" (#754).
    assert loadout(GLADIUS) == {
        "guns": [
            {"item": "CF-337 Panther Repeater", "count": 2, "size": "S3"},
            {"item": "Mantis GT-220 Gatling", "size": "S3"},
        ],
        "missiles": [
            {"item": "Arrester III Missile", "size": "S3"},
            {"item": "Ignite II Missile", "count": 2, "size": "S2"},
        ],
        "shields": [{"item": "AllStop (Military C)", "count": 2, "size": "S1"}],
        "power_plants": [{"item": "Regulus (Military C)", "size": "S1"}],
        "coolers": [{"item": "Bracer (Military C)", "count": 2, "size": "S1"}],
        "quantum_drive": [{"item": "Beacon (Military C)", "size": "S1"}],
    }


def test_a_record_with_no_ports_has_no_loadout() -> None:
    assert loadout({"ports": None}) == {}
    assert loadout({}) == {}


def test_a_loadout_is_asked_for_once_a_while() -> None:
    wiki = FakeWiki([])
    wiki.records["AEGS_Gladius"] = GLADIUS
    loadouts = Loadouts(wiki)

    async def twice() -> None:
        await loadouts.of("AEGS_Gladius")
        await loadouts.of("AEGS_Gladius")

    asyncio.run(twice())
    assert wiki.calls == ["/api/vehicles/AEGS_Gladius"]


# --- The look-up --------------------------------------------------------------------------------


GLADIUS_SHIP = vehicle("Gladius", "Aegis Dynamics", class_name="AEGS_Gladius")
SHIPS = ships_from_wiki([GLADIUS_SHIP])
LIBRARY = ShipLibrary(
    [*SHIPS, *concepts_from_uex([uex_vehicle("Kraken", scu=3792)], SHIPS)],
    version="4.10.3-LIVE.1",
    as_of="2026-12-13",
)


def _run(wiki: FakeWiki, arguments: dict[str, Any]) -> list[Any]:
    lookup = ShipLookup(wiki, Path(), concepts=FakeUex([]), library=LIBRARY)
    result = asyncio.run(lookup.run(arguments))
    assert not result.is_error
    return json.loads(result.content)["ships"]


def _wiki() -> FakeWiki:
    wiki = FakeWiki([])
    wiki.records["AEGS_Gladius"] = GLADIUS
    return wiki


def test_asked_for_a_loadout_the_look_up_adds_the_stock_one() -> None:
    (gladius,) = _run(_wiki(), {"names": ["Gladius"], "loadout": True})
    assert gladius["stock_loadout"]["guns"][0] == {
        "item": "CF-337 Panther Repeater",
        "count": 2,
        "size": "S3",
    }


def test_without_loadout_the_api_isnt_asked() -> None:
    wiki = _wiki()
    (gladius,) = _run(wiki, {"names": ["Gladius"]})
    assert "stock_loadout" not in gladius
    assert not any(c.startswith("/api/vehicles/") for c in wiki.calls)


def test_a_ship_in_concept_has_no_loadout_and_says_why() -> None:
    (kraken,) = _run(_wiki(), {"names": ["Kraken"], "loadout": True})
    assert kraken["stock_loadout"] == ship_lookup.NO_LOADOUT_CONCEPT


def test_a_slow_or_missing_loadout_says_so_and_never_guesses(monkeypatch: Any) -> None:
    monkeypatch.setattr(ship_lookup, "LOADOUT_SECONDS", 0.05)
    wiki = _wiki()
    wiki.delay = 0.5
    (gladius,) = _run(wiki, {"names": ["Gladius"], "loadout": True})
    assert gladius["stock_loadout"] == ship_lookup.NO_LOADOUT_SLOW
    (gone,) = _run(FakeWiki([]), {"names": ["Gladius"], "loadout": True})
    assert gone["stock_loadout"] == ship_lookup.NO_LOADOUT_DOWN


def test_a_loadout_fits_in_the_look_up_s_time() -> None:
    assert ship_lookup.LOADOUT_SECONDS < ship_lookup.SECONDS - ship_lookup.SPARE_SECONDS
    assert ship_lookup.SEARCH_SECONDS < ship_lookup.SECONDS - ship_lookup.SPARE_SECONDS


def test_a_slow_search_and_a_slow_loadout_still_answer_in_time(monkeypatch: Any) -> None:
    """#754: a renamed ship's search and a slow loadout once added up to the whole
    look-up's time, so the player could lose the ship's facts as well."""
    import time

    monkeypatch.setattr(ship_lookup, "SECONDS", 0.4)
    monkeypatch.setattr(ship_lookup, "SPARE_SECONDS", 0.1)
    monkeypatch.setattr(ship_lookup, "SEARCH_SECONDS", 0.2)
    monkeypatch.setattr(ship_lookup, "LOADOUT_SECONDS", 0.25)
    wiki = _wiki()
    wiki.delay = 1.0
    wiki.search.delay = 1.0
    started = time.monotonic()
    gladius, _missed = _run(wiki, {"names": ["Gladius", "Zorblax"], "loadout": True})
    assert time.monotonic() - started < 0.4
    assert gladius["name"] == "Aegis Gladius"  # the ship's facts are still there
    assert gladius["stock_loadout"] == ship_lookup.NO_LOADOUT_SLOW
