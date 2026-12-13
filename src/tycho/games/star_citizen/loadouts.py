"""A ship's stock loadout (#617): what it comes fitted with, by slot and size, from the
Star Citizen Wiki API's own record for that ship (``/api/vehicles/{class name}``).

The bulk list the ship data is built from has no fitted parts: only each ship's own
record has them, as a tree of ports (a turret holds a mount, which holds a gun; a
missile rack holds missiles). It's 250 to 550 kB and about 0.3 s, so it's asked for
only when the player asks about a loadout, and kept a while.
"""

import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from typing import Any, cast

from tycho.games.star_citizen.wiki import WikiError, WikiSource
from tycho.knowledge.fresh import Fresh

KINDS: Mapping[str, str] = {
    "WeaponGun": "guns",
    "Missile": "missiles",
    "Bomb": "bombs",
    "WeaponMining": "mining_lasers",
    "SalvageHead": "salvage_heads",
    "TractorBeam": "tractor_beams",
    "Shield": "shields",
    "PowerPlant": "power_plants",
    "Cooler": "coolers",
    "QuantumDrive": "quantum_drive",
    "Radar": "radar",
}
"""The parts players ask about, by the API's port type, and what each slot is called
in the answer, in the order said. Racks, mounts, doors, seats, thrusters, fuel tanks
and the rest are left out: they're how parts are held, or not what a loadout means."""
COMPONENTS = frozenset({"Shield", "PowerPlant", "Cooler", "QuantumDrive", "Radar"})
"""Parts with a class and grade worth saying ("Military A")."""
PLACEHOLDER = "<= PLACEHOLDER =>"
DEPTH = 6
"""Ports inside ports this deep at most: a turret, its mount, its gun, with room."""
FRESH_SECONDS = 6 * 3600.0
"""A stock loadout changes only with a patch."""


type Loadout = dict[str, list[dict[str, object]]]
"""Each kind of part, biggest first: its rows' item, count (when over one) and size."""


def loadout(record: Mapping[str, Any]) -> Loadout:
    """Each kind of part the ship comes fitted with, biggest first: {"guns": [{"item":
    "CF-337 Panther Repeater", "count": 4, "size": "S3"}], "shields": [{"item": "AllStop
    (Military C)", "count": 2, "size": "S1"}]}. The size has its own field, as the
    loadout card has its own column for it, so it isn't said twice there (#754)."""
    found: dict[str, Counter[tuple[int, str]]] = {}
    for kind, size, name in _parts(cast(Sequence[Any], record.get("ports") or []), 0):
        found.setdefault(KINDS[kind], Counter())[(size, name)] += 1
    out: Loadout = {}
    for slot in KINDS.values():
        if slot not in found:
            continue
        ranked = sorted(found[slot].items(), key=lambda pair: (-pair[0][0], pair[0][1]))
        out[slot] = [_row(count, size, name) for (size, name), count in ranked]
    return out


def _parts(ports: Sequence[Any], depth: int) -> list[tuple[str, int, str]]:
    parts: list[tuple[str, int, str]] = []
    if depth > DEPTH:
        return parts
    for port in ports:
        if not isinstance(port, Mapping):
            continue
        p = cast(Mapping[str, Any], port)
        item = p.get("equipped_item")
        kind = p.get("type")
        if isinstance(item, Mapping) and isinstance(kind, str) and kind in KINDS:
            part = _part(kind, cast(Mapping[str, Any], item), p.get("installed_size"))
            if part is not None:
                parts.append(part)
        parts += _parts(cast(Sequence[Any], p.get("ports") or []), depth + 1)
    return parts


def _part(kind: str, item: Mapping[str, Any], installed: object) -> tuple[str, int, str] | None:
    name = item.get("name")
    if not isinstance(name, str) or not name.strip() or name.strip() == PLACEHOLDER:
        return None
    size = item.get("size", installed)
    if not isinstance(size, int) or isinstance(size, bool):
        size = installed if isinstance(installed, int) and not isinstance(installed, bool) else 0
    said = name.strip()
    if kind in COMPONENTS:
        grade = " ".join(
            str(v) for v in (item.get("class"), item.get("grade")) if isinstance(v, str) and v
        )
        if grade:
            said = f"{said} ({grade})"
    return kind, size, said


def _row(count: int, size: int, name: str) -> dict[str, object]:
    row: dict[str, object] = {"item": name}
    if count > 1:
        row["count"] = count
    if size > 0:
        row["size"] = f"S{size}"
    return row


class Loadouts:
    """Stock loadouts by the ship's class name, asked for when needed and kept a while."""

    def __init__(self, source: WikiSource, clock: Callable[[], float] = time.monotonic) -> None:
        self._source = source
        self._kept: Fresh[Loadout] = Fresh(FRESH_SECONDS, clock)

    async def of(self, key: str) -> Loadout:
        """The ship's stock loadout. Raises ``WikiError`` if the API doesn't answer
        with a record for it."""
        if (kept := self._kept.get(key)) is not None:
            return kept
        data: object = await self._source.get(f"/api/vehicles/{key}")
        record = cast(Mapping[str, Any], data).get("data") if isinstance(data, Mapping) else None
        if not isinstance(record, Mapping):
            raise WikiError("/api/vehicles: unexpected answer")
        found = loadout(cast(Mapping[str, Any], record))
        self._kept.keep(key, found)
        return found
