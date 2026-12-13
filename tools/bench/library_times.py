"""The local game library against the online look-ups (#740, #690): free, no keys.

Ben's rule (28 Nov 2026): a kind of data moves to the local library only once a benchmark
shows it's at least as right and faster or cheaper. This one measures route places:

- right answers: the same place questions through the library's copy of the game's map
  list (``map_places.LibraryPlaces``) and through UEX's terminal list (``UexPlaces``),
  graded against the place the map knows;
- time: building the copy (download and save), opening it from disk at the next start,
  and each question, both cold (a new session's first request) and warm;
- how many places each knows.

    uv run python tools/bench/library_times.py            # 5 rounds
    uv run python tools/bench/library_times.py --rounds 10

Both sources are free, so cost per question is $0 for each. It writes nothing outside a
temporary folder. About 13 requests to the Wiki API and 2 to UEX a round.
"""

import argparse
import asyncio
import statistics
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from tycho.games.star_citizen.library import FOLDER, file_for, load, shelf
from tycho.games.star_citizen.map_places import PLACES, LibraryPlaces
from tycho.games.star_citizen.places import ROUTE_FIELDS, UexPlaces
from tycho.games.star_citizen.trade import Trade, squash
from tycho.games.star_citizen.uex import UexApi
from tycho.games.star_citizen.wiki import WikiApi
from tycho.packs.routes import Places
from tycho.runtime.mapwords import map_name

QUESTIONS: list[tuple[str, str | None, str | None]] = [
    # (what the player said, their system, the place the map knows it by)
    ("Levski", "Nyx", "Levski"),
    ("Lewski", "Nyx", "Levski"),  # misheard (#647)
    # Misheard on Ben's PC tries (#647, #682), now against the game list's 579 names (#761).
    ("Lipsky", "Nyx", "Levski"),
    ("Lepski", "Nyx", "Levski"),
    ("Lefsky", "Nyx", "Levski"),
    ("dlevsky", "Nyx", "Levski"),
    ("Ariel", "Stanton", "Arial"),
    ("lorvile", "Stanton", "Lorville"),
    ("orisun", "Stanton", "Orison"),
    ("new babage", "Stanton", "New Babbage"),
    ("port tresler", "Stanton", "Port Tressler"),
    ("terminous", "Pyro", "Terminus"),
    ("orbitary", "Pyro", "Orbituary"),
    ("Lorville", "Stanton", "Lorville"),
    ("Area 18", "Stanton", "Area18"),  # the map writes it as one word
    ("New Babbage", "Stanton", "New Babbage"),
    ("Orison", "Stanton", "Orison"),
    ("Port Tressler", "Stanton", "Port Tressler"),
    ("Everus Harbor", "Stanton", "Everus Harbor"),
    ("Grim Hex", "Stanton", "Grim HEX"),
    ("wide forest", "Stanton", "ARC-L1 Wide Forest Station"),
    ("Pyro Gateway", "Stanton", "Pyro Gateway"),
    ("Stanton Gateway", "Pyro", "Stanton Gateway"),
    ("Orbituary", "Pyro", "Orbituary"),
    ("Ruin Station", "Pyro", "Ruin Station"),
    ("Checkmate", "Pyro", "Checkmate"),
    ("Rat's Nest", "Pyro", "Rat's Nest"),
    ("Patch City", "Pyro", "Patch City"),
    ("Bloom", "Pyro", "Bloom"),
    ("Blum", "Pyro", "Bloom"),  # misheard (27 Nov 2026)
    ("Terminus", "Pyro", "Terminus"),
    ("Daymar", "Stanton", "Daymar"),
    ("Shepherd's Rest", "Pyro", "Shepherd's Rest"),
    ("Klescher Rehabilitation Facility", "Stanton", "Klescher Rehabilitation Facility"),
    ("Security Post Kareah", "Stanton", "Security Post Kareah"),
    ("Comm Array ST1-48", "Stanton", "Comm Array ST1-48"),
    ("Lagrange", "Stanton", None),  # too many to guess among
    ("Narnia", None, None),
]


type Asked = tuple[list[float], list[str | None]]
"""Each question's time, and the place found."""


@dataclass(frozen=True, slots=True)
class Round:
    build: float
    opening: float
    local: tuple[Asked, Asked]
    """Cold (a new session's first questions), then warm."""
    online: tuple[Asked, Asked]
    local_names: int
    online_names: int
    version: str


def grade(found: str | None, expected: str | None) -> str:
    """Right when Tycho would type the map's name: UEX's "Pyro Gateway (Stanton)" is
    typed without its system (``map_name``), and the search ignores case and spaces."""
    if found is None or expected is None:
        return "right" if found == expected else ("none" if found is None else "wrong")
    return "right" if squash(map_name(found)) == squash(expected) else "wrong"


async def ask_all(places: Places) -> Asked:
    times: list[float] = []
    answers: list[str | None] = []
    for said, system, _ in QUESTIONS:
        start = time.perf_counter()
        answers.append(await places.find(said, system))
        times.append(time.perf_counter() - start)
    return times, answers


async def one_round(folder: Path) -> Round:
    wiki, uex = WikiApi(), UexApi()
    try:
        start = time.perf_counter()
        built = await shelf(PLACES, wiki, folder)  # first run: download and save
        build = time.perf_counter() - start
        path = file_for(folder, PLACES, built.version)
        start = time.perf_counter()
        load(path, PLACES)  # the next start: open the copy from disk
        opening = time.perf_counter() - start

        local = LibraryPlaces(wiki, folder, UexPlaces(uex))
        cold_local = await ask_all(local)  # checks the patch once, then answers from disk
        warm_local = await ask_all(local)
        online = UexPlaces(uex)
        cold_online = await ask_all(online)  # fetches UEX's terminal list first
        warm_online = await ask_all(online)
        trade = Trade(uex)
        await trade.load()
        uex_names = {str(t[f]) for t in trade.terminals.values() for f in ROUTE_FIELDS if t.get(f)}
        return Round(
            build,
            opening,
            (cold_local, warm_local),
            (cold_online, warm_online),
            len({e.name for e in built.entries}),
            len(uex_names),
            built.version,
        )
    finally:
        await wiki.aclose()
        await uex.aclose()


def summary(name: str, asked: list[tuple[Asked, Asked]]) -> None:
    cold = [pair[0] for pair in asked]
    warm = [pair[1] for pair in asked]
    first = [times[0] for times, _ in cold]
    rest = [t for times, _ in cold for t in times[1:]] + [t for times, _ in warm for t in times]
    _, answers = warm[-1]
    grades = [grade(a, q[2]) for a, q in zip(answers, QUESTIONS, strict=True)]
    print(
        f"{name:<8}{grades.count('right'):>6}{grades.count('wrong'):>6}{grades.count('none'):>6}"
        f"{statistics.median(first):>11.3f}s{statistics.median(rest) * 1000:>11.3f}ms"
        f"{max(rest) * 1000:>10.3f}ms"
    )
    for answer, (said, _, expected) in zip(answers, QUESTIONS, strict=True):
        if grade(answer, expected) != "right":
            print(f"    {said!r}: {answer!r}, the map's is {expected!r}")


def main() -> None:
    parser = argparse.ArgumentParser(description="The local library against online look-ups.")
    parser.add_argument("--rounds", type=int, default=5)
    rounds_wanted = parser.parse_args().rounds
    rounds: list[Round] = []
    for n in range(rounds_wanted):
        with tempfile.TemporaryDirectory() as temp:
            rounds.append(asyncio.run(one_round(Path(temp) / FOLDER)))
        print(f"round {n + 1} of {rounds_wanted} done")
    last = rounds[-1]
    builds = [r.build for r in rounds]
    opens = [r.opening for r in rounds]
    print(f"\nPatch {last.version}, {len(QUESTIONS)} place questions, {rounds_wanted} rounds")
    print(f"Places known: library {last.local_names}, UEX {last.online_names}")
    print(
        f"Library copy: built in {statistics.median(builds):.2f} s (slowest {max(builds):.2f} s),"
        f" opened from disk in {statistics.median(opens) * 1000:.1f} ms"
    )
    head = f"{'source':<8}{'right':>6}{'wrong':>6}{'none':>6}"
    print(f"\n{head}{'1st ask':>12}{'then':>13}{'slowest':>12}")
    summary("local", [r.local for r in rounds])
    summary("online", [r.online for r in rounds])
    print("\nCost per question: $0 for both (free APIs, no Claude call).")


if __name__ == "__main__":
    main()
