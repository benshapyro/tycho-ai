"""Where a route may go, from the game's own map list (#690, ADR 3's amendment of 13 Dec
2026): the Star Citizen Wiki API's ``/api/locations``, which is the game's location
records for the current patch, kept in the local library (``library.py``).

Only places the map plots to: the game marks them a valid quantum travel destination,
not hidden on the star map, with unfinished names left out. On 4.10.3 that's 579 names,
where UEX's terminal list has 184: every outpost, comm array, Pyro's settlements and
stations, Nyx's places.

The name is still only what Tycho types into the map's search: the map's own result must
show it before anything more is clicked (``runtime/route.py``). UEX's list (``places.py``)
is the backup, used only while the first copy is downloaded, or when there's no copy and
the Wiki API can't be reached.
"""

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable, Iterable, Mapping
from pathlib import Path
from typing import Any, cast

from tycho.games.star_citizen.library import (
    Entry,
    Kind,
    LibraryError,
    Shelf,
    entries_of,
    newest,
    shelf,
)
from tycho.games.star_citizen.places import SYSTEM, best_place, guessed
from tycho.games.star_citizen.trade import squash
from tycho.games.star_citizen.wiki import WikiSource, all_locations
from tycho.packs.routes import Places

log = logging.getLogger(__name__)

FIELDS = {
    "LandingZone": "city_name",
    "Manmade": "space_station_name",
    "Manmade_VisibleOnInteraction": "space_station_name",
    "Outpost": "outpost_name",
    "Moon": "moon_name",
    "Planet": "planet_name",
}
"""The game's kind of place, as ``best_place``'s kinds (``places.ROUTE_FIELDS``): a
city before a station before the planet it's near. Any other kind (points of interest,
asteroid bases, nav points) is a point of interest."""
POI = "poi_name"
BODIES = frozenset({"Planet", "Moon"})
"""Kinds whose tag is their own id in Game.log ("pyro3" is Bloom); an outpost carries its
planet's tag."""
JUNK = re.compile(r"UNINITIALIZED|\bWIP\b|_|^[A-Za-z]+\d\b")
"""Names the game hasn't finished: "<= UNINITIALIZED =>", "WIP Refinery_0001", and
internal ones such as "Pyro3 Outpost Col S Frm Otlw 001" (4.10.3)."""

FIRST_WAIT = 2.5
"""How long a route request waits for the first copy before asking UEX instead: under
``runtime.plotting.PLACES_SECONDS`` (6 s), so UEX still has time to answer."""


def place_entries(records: Iterable[Any]) -> list[Entry]:
    """The places the map plots to, from the API's location records."""
    found: list[Entry] = []
    for record in records:
        if (row := _mapping(record)) is None:
            continue
        kind = _mapping(row.get("type"))
        if kind is None or row.get("hide_in_starmap"):
            continue
        if kind.get("valid_quantum_travel_destination") is not True:
            continue
        name = " ".join(str(row.get("name") or "").split())
        key = row.get("uuid")
        if not name or JUNK.search(name) or not isinstance(key, str):
            continue
        type_name = str(kind.get("name") or "")
        facts: dict[str, Any] = {"field": FIELDS.get(type_name, POI), "system": _system(row)}
        tag = _mapping(row.get("tag"))
        if type_name in BODIES and tag is not None and tag.get("name"):
            facts["tag"] = str(tag["name"]).lower()
            facts["planet"] = type_name == "Planet"
        found.append(Entry(key, name, facts))
    return list(entries_of(found))


def _mapping(value: object) -> Mapping[str, Any] | None:
    return cast(Mapping[str, Any], value) if isinstance(value, Mapping) else None


def _system(row: Mapping[str, Any]) -> str:
    star = _mapping(row.get("star"))
    if star is not None and star.get("name"):
        return str(star["name"])
    return re.sub(r"\s+System$", "", str(row.get("system") or ""))


async def _fetch(source: WikiSource) -> list[Entry]:
    return place_entries(await all_locations(source))


PLACES = Kind("places", schema=1, fetch=_fetch)
"""The library's places: the game's map list."""


class LibraryPlaces:
    """``packs.routes.Places`` from the local library's copy of the game's map list,
    with ``backup`` (UEX's list) while there's no copy yet."""

    def __init__(
        self,
        source: WikiSource,
        folder: Path,
        backup: Places,
        closing: Callable[[], Awaitable[None]] | None = None,
        *,
        wait: float = FIRST_WAIT,
    ) -> None:
        self._source, self._folder, self._backup = source, folder, backup
        self._closing = closing
        """Closes ``source``'s connections, if it has any (#644)."""
        self._wait = wait
        self._task: asyncio.Task[Shelf] | None = None
        self._shelf: Shelf | None = None
        self._rows: list[dict[str, str]] = []
        self._tags: dict[str, str] = {}

    async def find(self, said: str, system: str | None = None) -> str | None:
        if await self._current() is None:
            return await self._backup.find(said, system)
        return best_place(self._rows, said, system)

    def guessed(self, said: str, name: str) -> bool:
        return guessed(said, name)

    def name_of(self, route_id: str) -> str | None:
        """ "pyro3" is Bloom (its tag); "levski_all-001" is Levski: the id's first word
        is a place's whole name."""
        if self._shelf is None:
            return self._backup.name_of(route_id)
        if body := self._tags.get(route_id.lower()):
            return body
        first = re.split(r"[^a-z0-9]+", route_id.lower())[0]
        if not first:
            return None
        return next((e.name for e in self._shelf.entries if squash(e.name) == first), None)

    async def close(self) -> None:
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
        closing, self._closing = self._closing, None
        if closing is not None:
            await closing()
        await self._backup.close()

    async def _current(self) -> Shelf | None:
        """The copy to answer from: the current patch's, once it's here; until then the
        newest on disk; None if there's none, for UEX's list to answer instead."""
        if self._shelf is not None and not self._shelf.stale:
            return self._shelf
        loop = asyncio.get_running_loop()
        if self._task is None or self._task.get_loop() is not loop:
            self._task = loop.create_task(shelf(PLACES, self._source, self._folder))
            self._task.add_done_callback(_retrieved)
        task = self._task
        # ``wait``, not ``wait_for(shield(...))``: a shielded download that failed after
        # its wait ran out was logged as never retrieved (#760).
        done, _ = await asyncio.wait({task}, timeout=self._wait)
        if not done:
            if self._shelf is None and (
                old := await asyncio.to_thread(newest, PLACES, self._folder)
            ):
                self._use(old)
            log.info("Places: still downloading the game's list; using %s", self._using())
            return self._shelf
        try:
            self._use(task.result())
        except LibraryError as e:
            self._task = None  # the next request tries again
            log.warning("Places: %s; using %s", e, self._using())
        return self._shelf

    def _using(self) -> str:
        return "the copy for " + self._shelf.version if self._shelf else "UEX's list"

    def _use(self, found: Shelf) -> None:
        if found is self._shelf:
            return
        self._shelf = found
        self._rows = [
            {str(e.facts.get("field") or POI): e.name, SYSTEM: str(e.facts.get("system") or "")}
            for e in found.entries
        ]
        # Planets first: microTech's moon Green carried microTech's tag in 4.10.3.
        bodies = sorted(
            (e for e in found.entries if e.facts.get("tag")),
            key=lambda e: not e.facts.get("planet"),
        )
        self._tags = {}
        for entry in bodies:
            self._tags.setdefault(str(entry.facts["tag"]), entry.name)


def _retrieved(task: asyncio.Task[Shelf]) -> None:
    """Reads a failed download's error, so one no request waited for isn't logged as
    "Task exception was never retrieved" (#760); the next request says what failed."""
    if not task.cancelled() and (error := task.exception()) is not None:
        log.debug("Places: the download failed: %s", error)
