"""Reading a scan's number off the game window (#691, ADR 14's amendment of 13 December
2026): only when the player asks with a scan phrase, only with looking on, read on the
PC on two frames that must agree, and only the number goes to the brain."""

import asyncio
from collections.abc import Sequence

import pytest

from tests.fakes.fake_brain import FakeBrain
from tests.fakes.fake_pack import advisor_pack
from tests.fakes.fake_runtime import FakeCamera, FakeFeedback
from tests.fakes.fake_speaker import FakeSpeaker
from tests.test_runtime import SC, Rig, rig, run
from tycho.brain import Reply, RunActions
from tycho.eyes import CaptureError, Picture
from tycho.eyes.words import Reading, Word
from tycho.runtime.look import (
    NOT_READ,
    NOT_SEEN,
    OFF,
    Eyes,
    ScanRead,
    Unseen,
    look,
    scan_number,
)
from tycho.start.assemble import eyes_for

PICTURE = Picture(b"\xff\xd8 a jpeg", 160, 90)
W, H = 1920, 1080
SCANS = SC.signatures.look if SC.signatures is not None else ()


def _frame(*words: tuple[str, int, int], line: int = 0) -> Reading:
    """Words at (x, y), each 20 px tall; each word on its own line unless they share y."""
    lines: dict[int, int] = {}
    found: list[Word] = []
    for text, x, y in words:
        number = lines.setdefault(y, len(lines))
        found.append(Word(text, x, y, 12 * len(text), 20, number + line))
    return Reading(W, H, tuple(found))


SCAN = _frame(("RS", 1010, 600), ("10,620", 1040, 600), ("FUEL", 100, 1000), ("3,000", 120, 60))


class Reader:
    """Hands back each frame in turn, the last one again after that."""

    def __init__(self, *frames: Reading | Exception) -> None:
        self.frames: list[Reading | Exception] = list(frames)
        self.read_count = 0
        self.warmed = self.finished = 0

    def read(self) -> Reading:
        frame = self.frames[min(self.read_count, len(self.frames) - 1)]
        self.read_count += 1
        if isinstance(frame, Exception):
            raise frame
        return frame

    def warm(self) -> None:
        self.warmed += 1

    def finish(self) -> None:
        self.finished += 1


def _eyes(reader: Reader | None, camera: FakeCamera | None = None) -> Eyes:
    return Eyes((*SC.look, *SCANS), camera or FakeCamera(PICTURE), SCANS, reader)


def _talk(*lines: str, **options: object) -> Rig:
    async def scenario() -> Rig:
        r = rig(*lines, **options)  # type: ignore[arg-type]
        for _ in lines:
            r.say()
            await r.session.idle()
        await r.session.close()
        return r

    return run(scenario)


# --- Finding the number on one frame ------------------------------------------------------


def test_the_number_nearest_the_middle_is_the_scan_s() -> None:
    assert scan_number(SCAN) == 10620  # not the 3,000 in the corner
    assert scan_number(_frame(("10620", 960, 540))) == 10620
    assert scan_number(_frame(("10.620", 960, 540))) == 10620


@pytest.mark.parametrize(
    "words",
    [
        (("10,", 940, 540), ("620", 975, 540)),  # read as two words side by side
        (("10", 940, 540), (",620", 966, 540)),
    ],
)
def test_a_number_read_as_two_words_side_by_side_is_joined(
    words: Sequence[tuple[str, int, int]],
) -> None:
    assert scan_number(_frame(*words)) == 10620


@pytest.mark.parametrize(
    "words",
    [
        (("3,000", 120, 60),),  # a number, but far from the middle
        (("SCANNING", 960, 540),),
        (("620", 960, 540),),  # too short for a scan's number
        (("10,62", 960, 540),),
        (("10", 900, 540), ("620", 1000, 540)),  # too far apart to be one number
    ],
)
def test_no_scan_number_on_a_frame_is_none(words: Sequence[tuple[str, int, int]]) -> None:
    assert scan_number(_frame(*words)) is None


# --- Two frames, and what happens with them -----------------------------------------------


def _look(reader: Reader, said: str = "what am I scanning", on: bool = True) -> object:
    return asyncio.run(look(_eyes(reader), on, FakeFeedback(), said))


def test_a_number_two_frames_agree_on_is_read_once_warm_and_put_away() -> None:
    reader = Reader(SCAN, SCAN)
    assert _look(reader) == ScanRead(10620)
    assert (reader.read_count, reader.warmed, reader.finished) == (2, 1, 1)


@pytest.mark.parametrize(
    "frames",
    [
        (SCAN, _frame(("10,820", 1040, 600))),  # one digit misread on one frame
        (SCAN, _frame(("FUEL", 100, 1000))),  # nothing on the second
        (_frame(("FUEL", 100, 1000)),),
    ],
)
def test_frames_that_don_t_agree_give_no_number(frames: tuple[Reading, ...]) -> None:
    seen = _look(Reader(*frames))
    assert isinstance(seen, Unseen)
    assert (seen.status, seen.say) == ("failed", NOT_READ)


def test_a_reader_that_fails_is_put_away_and_says_why() -> None:
    reader = Reader(CaptureError("no StarCitizen.exe window is open"))
    seen = _look(reader)
    assert isinstance(seen, Unseen)
    assert seen.say == NOT_SEEN
    assert reader.finished == 1


def test_looking_off_reads_nothing() -> None:
    reader = Reader(SCAN)
    seen = _look(reader, on=False)
    assert isinstance(seen, Unseen)
    assert seen.say == OFF
    assert reader.read_count == 0


def test_only_the_scan_phrases_read_the_number() -> None:
    reader = Reader(SCAN)
    assert _look(reader, "take a look") is PICTURE  # the pack's other phrases: a picture
    assert reader.read_count == 0


# --- In the session -----------------------------------------------------------------------


def test_asked_what_s_being_scanned_the_brain_gets_the_number_and_never_the_picture() -> None:
    camera = FakeCamera(PICTURE)
    reader = Reader(SCAN, SCAN)
    brain = FakeBrain(Reply("10,620 is three Beryl rocks."))
    speaker = FakeSpeaker()
    r = _talk(
        "what's that signature?",
        brain=brain,
        eyes=_eyes(reader, camera),
        looking=True,
        speaker=speaker,
    )
    assert camera.taken == 0  # no picture taken, so none sent
    assert r.feedback.played[0] == "camera"  # but the reading is heard
    (asked,) = brain.asked
    assert asked.picture is None
    assert asked.may_look is False
    assert asked.text.startswith("what")
    assert "the same on two frames: 10,620" in asked.text
    result = r.results[0]
    assert (result.status, result.commands) == ("replied", ("look",))
    assert speaker.spoken == ["10,620 is three Beryl rocks."]


def test_a_number_that_doesn_t_read_clearly_never_reaches_the_brain() -> None:
    brain = FakeBrain()
    speaker = FakeSpeaker()
    reader = Reader(SCAN, _frame(("10,820", 1040, 600)))
    r = _talk("what am I scanning", brain=brain, eyes=_eyes(reader), looking=True, speaker=speaker)
    assert brain.asked == []
    assert r.results[0].status == "failed"
    assert speaker.spoken == [NOT_READ]


def test_a_scan_with_looking_off_reads_nothing_and_says_how_to_turn_it_on() -> None:
    brain = FakeBrain()
    reader = Reader(SCAN)
    speaker = FakeSpeaker()
    _talk("what am I scanning", brain=brain, eyes=_eyes(reader), looking=False, speaker=speaker)
    assert reader.read_count == 0
    assert brain.asked == []
    assert speaker.spoken == [OFF]


def test_a_scan_never_presses_even_if_the_brain_picks_keys() -> None:
    brain = FakeBrain(RunActions(("v_toggle_landing_system",), "Gear down."))
    r = _talk("what am I scanning", brain=brain, eyes=_eyes(Reader(SCAN)), looking=True)
    assert r.pressed() == []
    assert r.results[0].status == "refused"


def test_the_number_is_never_kept_for_the_next_request() -> None:
    brain = FakeBrain(Reply("Three Beryl rocks."), Reply("About 4,000 aUEC."))
    _talk(
        "what's this signature",
        "what's it worth",
        brain=brain,
        eyes=_eyes(Reader(SCAN)),
        looking=True,
    )
    first, second = brain.asked
    assert "10,620" in first.text
    assert "10,620" not in second.text


# --- What the session is built with -------------------------------------------------------


def test_star_citizen_reads_scans_only_with_a_reader() -> None:
    camera = FakeCamera(PICTURE)
    reader = Reader(SCAN)
    eyes = eyes_for(SC, camera, reader)  # pyright: ignore[reportArgumentType]
    assert eyes is not None
    assert eyes.reader is reader
    assert "what am i scanning" in eyes.scans
    assert set(eyes.scans) < set(eyes.phrases)
    plain = eyes_for(SC, camera, None)
    assert plain is not None
    assert (plain.scans, plain.reader, plain.phrases) == ((), None, SC.look)
    assert eyes_for(SC, None, reader) is None  # pyright: ignore[reportArgumentType]


def test_a_pack_without_a_scan_table_reads_no_scans() -> None:
    pack = advisor_pack()
    assert pack.signatures is None
    eyes = eyes_for(pack, FakeCamera(PICTURE), Reader(SCAN))  # pyright: ignore[reportArgumentType]
    assert eyes is None or eyes.reader is None


@pytest.mark.parametrize(
    "said",
    [
        "what's the signature of the Gladius?",  # review of #762: a question, not a scan
        "what's that signature, it's 10,620",  # the player said the number
        "read the scan and tell me if Gold sells well",
    ],
)
def test_a_question_with_a_scan_phrase_in_it_goes_to_the_brain_unread(said: str) -> None:
    camera = FakeCamera(PICTURE)
    reader = Reader(CaptureError("no window"))
    brain = FakeBrain(Reply("The Gladius is a light fighter."))
    r = _talk(said, brain=brain, eyes=_eyes(reader, camera), looking=True)
    assert (reader.read_count, camera.taken) == (0, 0)
    (asked,) = brain.asked
    assert asked.picture is None
    assert "same on two frames" not in asked.text
    assert r.results[0].status == "replied"
    assert "camera" not in r.feedback.played


@pytest.mark.parametrize(
    "said", ["Tycho, what am I scanning right now?", "what's that scan please"]
)
def test_a_scan_phrase_with_only_filler_still_reads(said: str) -> None:
    reader = Reader(SCAN, SCAN)
    assert _look(reader, said) == ScanRead(10620)
