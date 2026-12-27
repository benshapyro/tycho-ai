"""Route places from the game's own map list in the local library (#690, #740)."""

import asyncio
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from tests.fakes.fake_uex import FakeTradeUex
from tests.fakes.fake_wiki import FakeWiki, location
from tycho.games import BUILT_IN
from tycho.games.star_citizen.library import FOLDER, shelf
from tycho.games.star_citizen.map_places import PLACES, LibraryPlaces, place_entries
from tycho.games.star_citizen.places import UexPlaces
from tycho.games.star_citizen.wiki import WikiError, all_locations

MAP = [
    location("Levski", "Manmade", "Nyx"),
    location("Lorville", "LandingZone"),
    location("Area18", "LandingZone"),
    location("Hurston", "Planet", tag="Stanton1"),
    location("microTech", "Planet", tag="Stanton4"),
    location("Green", "Moon", tag="Stanton4"),  # carried microTech's tag in 4.10.3
    location("Bloom", "Planet", "Pyro", tag="Pyro3"),
    location("Shepherd's Rest", "Outpost", "Pyro", tag="Pyro3"),  # its planet's tag
    location("Checkmate", "Manmade_VisibleOnInteraction", "Pyro"),
    location("Pyro Gateway", "Manmade"),
    location("Pyro Gateway", "Manmade", "Nyx"),
    location("Comm Array ST1-48", "Manmade"),
    location("Covalex Shipping Hub Gundo", "Manmade"),
    location("Distress Beacon", "PointOfInterest"),
    location("<= UNINITIALIZED =>", "PointOfInterest"),
    location("WIP" + chr(0xA0) + "Refinery_0001", "Manmade"),
    location("Pyro3 Outpost Col S Frm Otlw 001", "Outpost", "Pyro", tag="Pyro3"),
    location("Hurston Lagrange Point 1", "LagrangePoint", quantum=False),
    location("Secret Base", "Outpost", hidden=True),
]


def wiki(per_page: int = 4) -> FakeWiki:
    source = FakeWiki([], version="4.10.3-LIVE.13165946", per_page=per_page)
    source.locations = list(MAP)
    return source


def places(tmp_path: Path, source: FakeWiki | None = None, wait: float = 2.5) -> LibraryPlaces:
    return LibraryPlaces(source or wiki(), tmp_path, UexPlaces(FakeTradeUex()), wait=wait)


def test_only_places_the_map_plots_to_with_finished_names() -> None:
    names = [e.name for e in place_entries(MAP)]
    assert {"Levski", "Checkmate", "Distress Beacon"} <= set(names)
    for left_out in (
        "<= UNINITIALIZED =>",
        "WIP Refinery_0001",
        "Pyro3 Outpost Col S Frm Otlw 001",
        "Hurston Lagrange Point 1",
        "Secret Base",
    ):
        assert left_out not in names
    assert names.count("Pyro Gateway") == 2  # one in each system


def test_every_page_is_read_once() -> None:
    source = wiki(per_page=3)
    records = asyncio.run(all_locations(source))
    assert len(records) == len(MAP)
    assert source.calls.count("/api/locations") == -(-len(MAP) // 3)


@pytest.mark.parametrize(
    ("said", "system", "name"),
    [
        ("levski", None, "Levski"),
        ("lewski", None, "Levski"),  # misheard (#647)
        ("area 18", None, "Area18"),
        ("a18", None, "Area18"),
        ("checkmate", "Pyro", "Checkmate"),
        ("shepherd's rest", "Pyro", "Shepherd's Rest"),
        ("comm array st1-48", "Stanton", "Comm Array ST1-48"),
        ("pyro gateway", "Nyx", "Pyro Gateway"),
        ("lorville", "Stanton", "Lorville"),  # a city before its planet
        ("narnia", None, None),
    ],
)
def test_the_game_list_finds_the_name_the_map_knows(
    tmp_path: Path, said: str, system: str | None, name: str | None
) -> None:
    assert asyncio.run(places(tmp_path).find(said, system)) == name


def test_a_place_only_the_game_list_has_is_found(tmp_path: Path) -> None:
    """UEX has no terminal at Checkmate's name or the comm arrays: before #690 Tycho
    said it didn't know them."""
    assert asyncio.run(UexPlaces(FakeTradeUex()).find("comm array st1-48")) is None
    assert asyncio.run(places(tmp_path).find("comm array st1-48")) == "Comm Array ST1-48"


def test_route_ids_are_named_by_tag_then_by_first_word(tmp_path: Path) -> None:
    found = places(tmp_path)
    asyncio.run(found.find("levski"))
    assert found.name_of("pyro3") == "Bloom"  # not Shepherd's Rest, which carries it too
    assert found.name_of("stanton4") == "microTech"  # the planet, not its moon
    assert found.name_of("levski_all-001") == "Levski"
    assert found.name_of("area18_all-002") == "Area18"
    assert found.name_of("rs_ext_pyro3_leo") is None
    assert found.name_of("") is None


def test_the_copy_is_saved_and_read_back_without_asking_again(tmp_path: Path) -> None:
    source = wiki()
    asyncio.run(places(tmp_path, source).find("levski"))
    asked = source.calls.count("/api/locations")
    assert asyncio.run(places(tmp_path, source).find("checkmate")) == "Checkmate"
    assert source.calls.count("/api/locations") == asked
    assert list(tmp_path.glob("places-4.10.3-LIVE.13165946.sqlite"))


def test_offline_with_no_copy_asks_uex(tmp_path: Path) -> None:
    source = wiki()
    source.offline = True
    found = places(tmp_path, source)
    assert asyncio.run(found.find("lorville")) == "Lorville"  # UEX's list
    assert found.name_of("pyro3") == "Bloom"  # UEX's BODIES
    assert found.name_of("nyx1") == "Nyx I"  # 5.0's numbered route to Nyx I (27 Dec 2026)


def test_offline_with_a_copy_uses_it(tmp_path: Path) -> None:
    asyncio.run(shelf(PLACES, wiki(), tmp_path))
    source = wiki()
    source.offline = True
    assert asyncio.run(places(tmp_path, source).find("checkmate", "Pyro")) == "Checkmate"


class Slow(FakeWiki):
    """A Wiki API whose location list takes longer than a route request waits."""

    async def get(self, path: str, params: object = None) -> object:  # type: ignore[override]
        if path == "/api/locations":
            await asyncio.sleep(0.3)
        return await super().get(path, params)  # type: ignore[arg-type]


def slow() -> Slow:
    source = Slow([], version="4.10.4-LIVE.2", per_page=50)
    source.locations = list(MAP)
    return source


def test_while_the_first_copy_downloads_uex_answers(tmp_path: Path) -> None:
    async def run() -> tuple[str | None, str | None]:
        found = places(tmp_path, slow(), wait=0.01)
        first = await found.find("area 18")  # UEX's spelling
        then = first
        for _ in range(200):  # the copy takes 0.3 s here, longer on a busy CI runner
            await asyncio.sleep(0.05)
            then = await found.find("area 18")
            if then != first:
                break
        return first, then

    first, then = asyncio.run(run())
    assert (first, then) == ("Area 18", "Area18")


def test_while_a_new_patch_downloads_the_old_copy_answers(tmp_path: Path) -> None:
    asyncio.run(shelf(PLACES, wiki(), tmp_path))  # 4.10.3 on disk; the API now has 4.10.4
    found = places(tmp_path, slow(), wait=0.01)
    assert asyncio.run(found.find("checkmate", "Pyro")) == "Checkmate"


def test_close_stops_a_download_and_closes_both_lists(tmp_path: Path) -> None:
    closed: list[str] = []

    async def wiki_closed() -> None:
        closed.append("wiki")

    async def uex_closed() -> None:
        closed.append("uex")

    async def run() -> None:
        found = LibraryPlaces(
            slow(), tmp_path, UexPlaces(FakeTradeUex(), uex_closed), wiki_closed, wait=0.01
        )
        await found.find("levski")
        await found.close()
        await found.close()  # twice is fine

    asyncio.run(run())
    assert closed == ["wiki", "uex"]
    assert not list(tmp_path.glob("places-*.sqlite"))


def test_the_star_citizen_pack_plots_from_the_game_list(tmp_path: Path) -> None:
    found = BUILT_IN.places["star-citizen"]()
    assert isinstance(found, LibraryPlaces)
    asyncio.run(found.close())


def test_a_broken_page_is_a_wiki_error() -> None:
    class Broken(FakeWiki):
        async def get(self, path: str, params: object = None) -> object:  # type: ignore[override]
            return {"data": "nope"}

    with pytest.raises(WikiError, match="locations page 1"):
        asyncio.run(all_locations(Broken([])))


def test_a_failed_page_stops_the_other_pages() -> None:
    """#760: ``gather`` raised on the first failed page and left the rest running."""
    finished: list[int] = []

    class OnePageFails(FakeWiki):
        async def get(self, path: str, params: Mapping[str, str | int] | None = None) -> Any:
            number = int((params or {}).get("page[number]", 1))
            if number == 2:
                raise WikiError("/api/locations: HTTP 500")
            if number > 2:
                await asyncio.sleep(0.2)
                finished.append(number)
            return await super().get(path, params)

    async def run() -> None:
        source = OnePageFails([], per_page=2)
        source.locations = list(MAP)
        with pytest.raises(WikiError, match="HTTP 500"):
            await all_locations(source)
        await asyncio.sleep(0.3)

    asyncio.run(run())
    assert finished == []


def test_a_failed_download_no_one_waited_for_isn_t_left_unread(tmp_path: Path) -> None:
    """#760: asyncio logged "Task exception was never retrieved" for it."""
    import gc

    unread: list[object] = []

    async def run() -> None:
        asyncio.get_running_loop().set_exception_handler(lambda _loop, ctx: unread.append(ctx))
        source = slow()
        source.offline = True
        found = places(tmp_path, source, wait=0.0)
        await found.find("levski")
        await asyncio.sleep(0.05)
        gc.collect()

    asyncio.run(run())
    gc.collect()
    assert unread == []


def test_the_library_folder_is_in_the_knowledge_folder() -> None:
    assert FOLDER == "library"
