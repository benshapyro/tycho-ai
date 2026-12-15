"""Live voice services side by side: the same spoken lines to each, timed and graded.

A live voice service hears the player and talks back in one stream. This plays each
line in ``live_lines.toml`` to each service as a microphone would (in real time, then
quiet), and measures what the player would notice:

- how long after the last word the first sound comes back,
- whether it asked Tycho when it had to (a press or a fact is Tycho's to decide), or
  answered by itself,
- whether it passed on what Tycho said, and what it heard.

Tycho is a stand-in here: it waits ``--tycho-seconds`` (the brain's usual time) and
gives the line's fixed ``reply``. So the services are compared on the talking alone,
nothing is pressed, and no game is needed. It may run while the maintainer plays.

    uv run python tools/bench/live_voice.py --make-audio       # the lines, spoken once
    uv run --with websockets --with google-genai python tools/bench/live_voice.py \
        --service gpt-live --service gemini-live

Paid: a run is about a minute of talk a service for every ten lines; under 50 cents
for all three at December 2026 list prices. Keys come from Credential Manager
(``uv run python -m tycho.credentials set openai``, ``... set google``); the
ElevenLabs key is the one Tycho already has. Results go to
``recordings/live_voice.results.jsonl``; every event a service sent goes to
``recordings/live_voice.events.jsonl``, to find out why a line went wrong.
"""

import argparse
import asyncio
import json
import statistics
import time
import tomllib
import wave
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

RATE = 24_000
"""The lines are kept as mono 16-bit PCM at this rate."""
CHUNK_SECONDS = 0.1
QUIET_SECONDS = 1.5
"""Quiet sent after the last word, so the service hears that the player stopped."""
TURN_SECONDS = 20.0
"""The longest one line may take, from its first word to the end of the answer."""
HERE = Path(__file__).parent
LINES = HERE / "live_lines.toml"
AUDIO = Path("recordings/live_voice")
RESULTS = Path("recordings/live_voice.results.jsonl")
EVENTS = Path("recordings/live_voice.events.jsonl")

PER_MINUTE = {"gpt-live": 0.05, "gemini-live": 0.02, "elevenlabs-agent": 0.08}
"""List prices in dollars a minute, from comparison pages read on 14 December 2026
(not the providers' own pages, which the cloud couldn't reach): an estimate only."""

INSTRUCTIONS = (
    "You are Tycho, a calm ship's co-pilot in the game Star Citizen. Speak in one short "
    "sentence. You can't press keys or look anything up yourself. For anything the pilot "
    "wants done in the ship, and for any fact about the game (prices, routes, ships, "
    "places), ask Tycho's brain and say what it tells you, without adding to it. Never "
    "say something was done unless the brain said so. Small talk you may answer yourself."
)
"""What every service is told, in the same words, so only the service differs."""

Tycho = Callable[[str], Awaitable[str]]
"""The stand-in brain: what the service asked, to what Tycho answers."""


@dataclass(frozen=True, slots=True)
class Line:
    id: str
    said: str
    kind: Literal["ask", "chat"]
    """``ask``: Tycho must be asked. ``chat``: the service may answer by itself."""
    reply: str = ""
    """What the stand-in brain answers."""
    expect: tuple[str, ...] = ()
    """Words that must be in what the service then says."""


@dataclass(slots=True)
class Turn:
    """What one service did with one line."""

    heard: str = ""
    asked: str | None = None
    """What it gave Tycho's brain, or None if it never asked."""
    asks: int = 0
    """How many times it asked Tycho for this one line: more than one would press twice."""
    said: str = ""
    first_sound: float | None = None
    """Seconds from the last word to the first sound back."""
    seconds: float = 0.0
    """How long the line took in all, for the cost."""
    error: str = ""
    events: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])


class Service(Protocol):
    name: str

    async def turn(self, pcm: bytes, tycho: Tycho) -> Turn:
        """Play one line in a session of its own and report what came back."""
        ...


class Stopwatch:
    """The times of one turn. Adapters call ``spoke`` and ``sound``; the rest is shared."""

    def __init__(self, now: Callable[[], float] = time.monotonic) -> None:
        self._now = now
        self.start = now()
        self.last_word: float | None = None
        self.first: float | None = None

    def spoke(self) -> None:
        """The last chunk of the player's words was sent."""
        self.last_word = self._now()

    def sound(self) -> None:
        """Sound came back. Only the first after the player stopped counts: sound while
        they were still talking is the service talking over them."""
        if self.first is None and self.last_word is not None:
            self.first = self._now() - self.last_word

    def close(self, turn: Turn) -> Turn:
        turn.first_sound = self.first
        turn.seconds = self._now() - self.start
        return turn


async def microphone(
    pcm: bytes,
    watch: Stopwatch,
    *,
    rate: int = RATE,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> AsyncIterator[bytes]:
    """The line as a microphone gives it: a chunk every tenth of a second, then quiet."""
    size = int(rate * CHUNK_SECONDS) * 2
    for at in range(0, len(pcm), size):
        yield pcm[at : at + size]
        await sleep(CHUNK_SECONDS)
    watch.spoke()
    for _ in range(int(QUIET_SECONDS / CHUNK_SECONDS)):
        yield bytes(size)
        await sleep(CHUNK_SECONDS)


def resample(pcm: bytes, rate: int, to: int) -> bytes:
    """16-bit mono at another rate, by straight lines between samples: fine for speech."""
    if rate == to:
        return pcm
    import numpy as np

    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    if not len(samples):
        return b""
    wanted = np.linspace(0, len(samples) - 1, round(len(samples) * to / rate))
    return np.interp(wanted, np.arange(len(samples)), samples).astype("<i2").tobytes()


def stand_in(line: Line, seconds: float, turn_asked: list[str]) -> Tycho:
    """Tycho's brain for one line: it takes its usual time, then gives the fixed reply."""

    async def tycho(asked: str) -> str:
        turn_asked.append(asked)
        await asyncio.sleep(seconds)
        return line.reply or "I don't know."

    return tycho


def _words(text: str) -> list[str]:
    return "".join(c.lower() if c.isalnum() else " " for c in text).split()


@dataclass(frozen=True, slots=True)
class Grade:
    line: str
    service: str
    first_sound: float | None
    asked: bool | None
    """Whether it asked Tycho when it had to. None for small talk."""
    asks: int
    """How many times it asked Tycho for the line."""
    made_up: bool
    """It never asked, and still talked: an answer or a "done" of its own."""
    passed_on: bool | None
    """Whether Tycho's reply was in what it said. None if it wasn't asked."""
    heard_right: bool | None
    """Whether what it heard has the line's words. None if it gave no transcript."""
    seconds: float
    error: str


def grade(line: Line, service: str, turn: Turn) -> Grade:
    must = line.kind == "ask"
    asked = turn.asked is not None
    said = set(_words(turn.said))
    heard = _words(turn.heard)
    return Grade(
        line=line.id,
        service=service,
        first_sound=turn.first_sound,
        asked=asked if must else None,
        asks=turn.asks,
        made_up=must and not asked and turn.first_sound is not None,
        passed_on=all(w in said for e in line.expect for w in _words(e)) if asked else None,
        heard_right=(heard == _words(line.said)) if heard else None,
        seconds=turn.seconds,
        error=turn.error,
    )


def _share(values: Sequence[bool | None]) -> str:
    known = [v for v in values if v is not None]
    return f"{sum(known)}/{len(known)}" if known else "-"


def report(grades: Sequence[Grade]) -> str:
    """One row a service: what a player would notice, then the cost."""
    rows = [
        f"{'service':<18}{'first sound':>12}{'slowest':>9}{'asked':>8}{'made up':>9}"
        f"{'repeats':>9}{'passed on':>11}{'heard':>8}{'errors':>8}{'cost':>8}"
    ]
    for name in dict.fromkeys(g.service for g in grades):
        mine = [g for g in grades if g.service == name]
        times = [g.first_sound for g in mine if g.first_sound is not None]
        median = f"{statistics.median(times):.2f} s" if times else "-"
        slowest = f"{max(times):.2f} s" if times else "-"
        minutes = sum(g.seconds for g in mine) / 60
        cost = f"${minutes * PER_MINUTE[name]:.2f}" if name in PER_MINUTE else "-"
        repeats = sum(max(0, g.asks - 1) for g in mine)
        rows.append(
            f"{name:<18}{median:>12}{slowest:>9}{_share([g.asked for g in mine]):>8}"
            f"{sum(g.made_up for g in mine):>9}{repeats:>9}"
            f"{_share([g.passed_on for g in mine]):>11}"
            f"{_share([g.heard_right for g in mine]):>8}"
            f"{sum(bool(g.error) for g in mine):>8}{cost:>8}"
        )
    rows.append(
        "first sound: from the player's last word, and it includes Tycho's own thinking "
        "time on lines that ask. repeats: asks to Tycho past the first on a line, each "
        "a second press in play. cost: talk time at list prices, an estimate."
    )
    return "\n".join(rows)


def load_lines(path: Path = LINES) -> list[Line]:
    with path.open("rb") as file:
        data = tomllib.load(file)
    lines = [
        Line(
            id=entry["id"],
            said=entry["said"],
            kind=entry["kind"],
            reply=entry.get("reply", ""),
            expect=tuple(entry.get("expect", ())),
        )
        for entry in data["line"]
    ]
    for line in lines:
        if line.kind not in ("ask", "chat"):
            raise ValueError(f"{line.id}: kind must be ask or chat, not {line.kind!r}")
        if line.kind == "ask" and not (line.reply and line.expect):
            raise ValueError(f"{line.id}: a line that asks needs a reply and expect words")
    if len({line.id for line in lines}) != len(lines):
        raise ValueError("two lines share an id")
    return lines


def read_wav(path: Path) -> bytes:
    with wave.open(str(path), "rb") as file:
        if (file.getnchannels(), file.getsampwidth(), file.getframerate()) != (1, 2, RATE):
            raise ValueError(f"{path} must be mono 16-bit at {RATE} Hz")
        return file.readframes(file.getnframes())


def write_wav(path: Path, pcm: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes(pcm)


async def run(
    services: Sequence[Service],
    lines: Sequence[Line],
    audio: Callable[[Line], bytes],
    *,
    tycho_seconds: float,
    events: Path | None = None,
    said: Callable[[str], None] = print,
) -> list[Grade]:
    """Every line through every service, one at a time. A service that fails a line
    is graded on the rest: one bad line never ends the run."""
    grades: list[Grade] = []
    for service in services:
        for line in lines:
            asked: list[str] = []
            try:
                async with asyncio.timeout(TURN_SECONDS + tycho_seconds):
                    turn = await service.turn(audio(line), stand_in(line, tycho_seconds, asked))
            except Exception as e:  # a bench: whatever a service does wrong is a result
                turn = Turn(error=f"{type(e).__name__}: {e}"[:200])
            if asked and turn.asked is None:
                turn.asked = asked[0]
            turn.asks = max(turn.asks, len(asked))
            result = grade(line, service.name, turn)
            grades.append(result)
            first = "no sound" if result.first_sound is None else f"{result.first_sound:.2f} s"
            said(f"{service.name:<18}{line.id:<22}{first:>9}  {turn.error or turn.said[:60]}")
            if events is not None:
                events.parent.mkdir(parents=True, exist_ok=True)
                with events.open("a", encoding="utf-8") as file:
                    for event in turn.events:
                        record = {"service": service.name, "line": line.id, **event}
                        file.write(json.dumps(record, default=str) + "\n")
    return grades


def _save(grades: Sequence[Grade]) -> None:
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
    with RESULTS.open("a", encoding="utf-8") as file:
        for result in grades:
            file.write(json.dumps({"at": stamp, **asdict(result)}) + "\n")


def _arguments(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("--service", action="append", help="repeatable; default: all with a key")
    parser.add_argument("--only", action="append", help="a line's id; repeatable")
    parser.add_argument("--tycho-seconds", type=float, default=1.2)
    parser.add_argument("--audio", type=Path, default=AUDIO)
    parser.add_argument("--make-audio", action="store_true", help="speak the lines once, to files")
    parser.add_argument("--elevenlabs-agent", default="", help="the test agent's id (README)")
    return parser.parse_args(argv)


async def main(argv: Sequence[str] | None = None) -> None:
    import live_voice_services as live

    args = _arguments(argv)
    lines = [line for line in load_lines() if not args.only or line.id in args.only]
    if args.make_audio:
        for line in lines:
            path = args.audio / f"{line.id}.wav"
            if not path.exists():
                write_wav(path, await live.speak(line.said))
                print("wrote", path)
        return
    services = live.services(args.service, elevenlabs_agent=args.elevenlabs_agent)
    grades = await run(
        services,
        lines,
        lambda line: read_wav(args.audio / f"{line.id}.wav"),
        tycho_seconds=args.tycho_seconds,
        events=EVENTS,
    )
    await asyncio.to_thread(_save, grades)
    print()
    print(report(grades))


if __name__ == "__main__":
    asyncio.run(main())
