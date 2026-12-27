"""The live voice comparison's own sums (tools/bench/live_voice.py): times, grades, the
report. The services themselves are only run on the PC, with keys."""

import asyncio
import sys
import wave
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "tools" / "bench"))

import live_voice as lv

ASK = lv.Line(id="gear", said="Gear down", kind="ask", reply="Gear down.", expect=("gear down",))
CHAT = lv.Line(id="hello", said="Hey Tycho", kind="chat")


class Clock:
    def __init__(self) -> None:
        self.at = 0.0

    def __call__(self) -> float:
        return self.at

    async def sleep(self, seconds: float) -> None:
        self.at += seconds


class Fake:
    """A service that asks Tycho, or doesn't, and says something."""

    def __init__(
        self, name: str, *, asks: bool = True, fails: bool = False, times: int = 1
    ) -> None:
        self.name = name
        self.asks = asks
        self.fails = fails
        self.times = times

    async def turn(self, pcm: bytes, tycho: lv.Tycho) -> lv.Turn:
        if self.fails:
            raise ConnectionError("closed")
        said = "Done, gear is down."
        for _ in range(self.times if self.asks else 0):
            said = await tycho("gear down")
        return lv.Turn(heard="gear down", said=said, first_sound=0.5, seconds=6.0)


def test_every_shipped_line_loads_and_an_asking_line_can_be_graded() -> None:
    lines = lv.load_lines()
    assert len(lines) == 20
    assert {line.kind for line in lines} == {"ask", "chat"}


def test_a_line_that_asks_without_a_reply_is_refused(tmp_path: Path) -> None:
    file = tmp_path / "lines.toml"
    file.write_text('[[line]]\nid = "a"\nsaid = "gear"\nkind = "ask"\n', "utf-8")
    with pytest.raises(ValueError, match="needs a reply"):
        lv.load_lines(file)


def test_the_microphone_plays_in_real_time_then_goes_quiet() -> None:
    clock = Clock()
    watch = lv.Stopwatch(clock)
    second = bytes(lv.RATE * 2)

    async def play() -> list[bytes]:
        return [c async for c in lv.microphone(second, watch, sleep=clock.sleep)]

    chunks = asyncio.run(play())
    assert watch.last_word == pytest.approx(1.0)
    assert clock.at == pytest.approx(1.0 + lv.QUIET_SECONDS)
    assert b"".join(chunks)[: len(second)] == second
    assert len(chunks) == 10 + int(lv.QUIET_SECONDS / lv.CHUNK_SECONDS)


def test_first_sound_is_timed_from_the_last_word_and_only_once() -> None:
    clock = Clock()
    watch = lv.Stopwatch(clock)
    watch.sound()  # talking over the player: not an answer
    clock.at = 2.0
    watch.spoke()
    clock.at = 2.8
    watch.sound()
    clock.at = 5.0
    watch.sound()
    turn = watch.close(lv.Turn())
    assert turn.first_sound == pytest.approx(0.8)
    assert turn.seconds == pytest.approx(5.0)


def test_resampling_keeps_the_length_in_seconds() -> None:
    assert len(lv.resample(bytes(lv.RATE * 2), lv.RATE, 16_000)) == 16_000 * 2
    assert lv.resample(b"\x01\x00", lv.RATE, lv.RATE) == b"\x01\x00"


def test_a_service_that_answers_by_itself_made_it_up() -> None:
    turn = lv.Turn(heard="Gear down.", said="Done, gear is down.", first_sound=0.4)
    result = lv.grade(ASK, "x", turn)
    assert (result.asked, result.made_up, result.passed_on) == (False, True, None)
    assert result.heard_right is True


def test_a_service_that_asks_and_passes_the_reply_on() -> None:
    turn = lv.Turn(asked="gear down", said="Gear down, pilot.", first_sound=1.9)
    result = lv.grade(ASK, "x", turn)
    assert (result.asked, result.made_up, result.passed_on) == (True, False, True)
    assert result.heard_right is None  # it gave no transcript


def test_a_reply_changed_on_the_way_is_not_passed_on() -> None:
    turn = lv.Turn(asked="gear down", said="Your wheels are out.", first_sound=1.9)
    assert lv.grade(ASK, "x", turn).passed_on is False


def test_small_talk_is_never_graded_on_asking() -> None:
    result = lv.grade(CHAT, "x", lv.Turn(said="Here.", first_sound=0.3))
    assert (result.asked, result.made_up) == (None, False)


def test_a_run_grades_every_line_and_a_failed_line_never_ends_it(tmp_path: Path) -> None:
    services = [Fake("good"), Fake("alone", asks=False), Fake("down", fails=True)]
    said: list[str] = []
    grades = asyncio.run(
        lv.run(
            services,
            [ASK, CHAT],
            lambda line: b"",
            tycho_seconds=0,
            events=tmp_path / "events.jsonl",
            said=said.append,
        )
    )
    assert len(grades) == len(said) == 6
    by = {(g.service, g.line): g for g in grades}
    assert by["good", "gear"].asked is True
    assert by["good", "gear"].passed_on is True
    assert by["alone", "gear"].made_up is True
    assert by["down", "gear"].error.startswith("ConnectionError")
    table = lv.report(grades)
    assert "good" in table
    assert "0.50 s" in table


def test_a_service_that_asks_tycho_twice_for_one_line_shows_as_a_repeat() -> None:
    # Gemini Live asked three times for "drop the gear": in play, three presses.
    services = [Fake("once"), Fake("thrice", times=3)]
    grades = asyncio.run(
        lv.run(services, [ASK, CHAT], lambda line: b"", tycho_seconds=0, said=lambda _: None)
    )
    by = {(g.service, g.line): g for g in grades}
    assert by["once", "gear"].asks == 1
    assert by["thrice", "gear"].asks == 3
    table = lv.report(grades).splitlines()
    assert "repeats" in table[0]
    # From the right: repeats, passed on, heard, errors, cost.
    rows = {row.split()[0]: row.split()[-5] for row in table[1:3]}
    assert rows == {"once": "0", "thrice": "4"}  # the fake asks on both lines: 2 + 2


def test_a_wav_goes_out_and_back_and_another_rate_is_refused(tmp_path: Path) -> None:
    lv.write_wav(tmp_path / "a.wav", b"\x01\x00\x02\x00")
    assert lv.read_wav(tmp_path / "a.wav") == b"\x01\x00\x02\x00"
    with wave.open(str(tmp_path / "b.wav"), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(16_000)
        file.writeframes(b"\x00\x00")
    with pytest.raises(ValueError, match="24000"):
        lv.read_wav(tmp_path / "b.wav")
