"""Looking at the game window when the player asks (ADR 14's amendment, #31). Out of
``session.py``: the session asks ``wants_a_look`` where the words go, and ``look``
for the picture.

The code decides when Tycho looks, never the model. A look is asked for when what the
player said holds one of the pack's look phrases ("take a look"), or is a plain "yes"
within the follow-up window after the brain offered one (``LOOK_OFFER``). Then, only
with looking turned on (``look_at_screen``), one picture of the game window is taken,
the camera sound plays, and the picture goes to the brain with the words. Off, Tycho
says so and where to turn it on, and nothing is taken or sent.

A look only answers. If the brain picks keys to press in a request with a picture,
nothing is pressed (``ANSWER_ONLY``): nothing in a picture can press a key.

A scan's number is read, not seen (#691, ADR 14's amendment of 13 December 2026). The
pack's scan phrases ("what am I scanning") read the words on two frames on the PC, and
the brain gets only the number, and only if both frames show the same one near the
middle of the window (``ScanRead``). The frames never leave the PC.
"""

import asyncio
import logging
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass

from tycho.eyes import CaptureError, Picture
from tycho.eyes.words import Reading, Word
from tycho.runtime.mapports import ScreenReader, Warm
from tycho.runtime.messages import Progress, Result, Status, Trace
from tycho.runtime.ports import Camera, Feedback
from tycho.text import normalize

log = logging.getLogger(__name__)

LOOK = "look"
"""How a look shows in the log and the action log: the picture never does."""
YES_WORDS = frozenset(
    {"yes", "yeah", "yep", "yup", "sure", "yes please", "please do", "go ahead", "go for it"}
    | {"ok", "okay", "do it", "look"}
)
"""A whole utterance that says yes to the brain's offer to look, soon after it."""
OFF = "Looking at your game is off. You can turn it on in Tycho's window, under Settings, Privacy."
NOT_SEEN = "I can't see the game window. Is the game open, and not minimised?"
NOT_READ = "I couldn't read the scan's number clearly. Say it, and I'll look it up."
REACH = 0.35
"""How far from the middle of the window a scan's number may be, as a share of its width
and height: the scanner shows it beside what's under the crosshair."""
_NUMBER = re.compile(r"\d{1,3}(?:[,.]\d{3})+|\d{4,7}")
"""A scan's number as the game writes it: "10,620", or "10620"."""


@dataclass(frozen=True, slots=True)
class Eyes:
    """What the session needs to look: the pack's look phrases (``look`` in
    ``pack.toml``) and the camera on its game window. None for a pack with no window."""

    phrases: tuple[str, ...]
    camera: Camera
    scans: tuple[str, ...] = ()
    """The phrases that ask for a scan's number (``look`` in ``signatures.toml``), also
    in ``phrases``. They read the number instead of taking a picture."""
    reader: ScreenReader | None = None
    """Reads the words on the game window for a scan, on the PC."""


@dataclass(frozen=True, slots=True)
class ScanRead:
    """A scan's number read off the game window, the same on two frames: all that goes
    to the brain for a scan, never the frames (ADR 14's amendment of 13 December 2026)."""

    number: int

    @property
    def line(self) -> str:
        """What the brain is told, after the player's words."""
        return (
            f"[Tycho read the scan's number off the game window, the same on two frames: "
            f"{self.number:,}. Take it as the number the player asked about.]"
        )


@dataclass(frozen=True, slots=True)
class Unseen:
    """Why there's no picture: the request ends here, with a line for the player."""

    status: Status
    detail: str
    say: str

    def result(
        self, progress: Progress, request: int, trace: Trace, heard: str, text: str
    ) -> Result:
        """How the request ends: Tycho's own line, not the brain's."""
        progress.by_brain, progress.say = False, self.say
        return progress.result(request, self.status, trace, heard, text, self.detail)


ANSWER_ONLY = Unseen(
    "refused",
    "a look only answers",
    "I only look to answer questions, so I didn't press anything. Say the command on its own.",
)
"""The brain picked keys to press in a request with a picture: nothing is pressed."""


NOT_NOW = frozenset({"not", "dont", "never"})
"""Words that turn a look phrase around anywhere before it in the same clause ("I don't
really want you to look at my screen"): never a look. That goes to the brain, which can
turn looking off (``settings``)."""
NOT_NEAR = frozenset({"stop", "off", "disable", "without"})
"""Words that turn it around only just before it ("stop, take a look" is a clause apart;
"turn off ... looking"), within ``NOT_NEAR_REACH`` words. After the phrase ("take a look,
is my shield off?") neither kind counts: it's about something else (#554)."""
NOT_NEAR_REACH = 4
_CLAUSES = re.compile(r"[,.;:!?]+")


def asks_to_look(text: str, phrases: Sequence[str]) -> bool:
    """Whether ``text`` holds one of ``phrases``, word for word, anywhere in it, and
    doesn't say not to before it (``NOT_NOW``, ``NOT_NEAR``)."""
    wanted = [words for words in (normalize(p) for p in phrases) if words]
    return any(_asked(normalize(clause), wanted) for clause in _CLAUSES.split(text))


def _asked(words: list[str], phrases: list[list[str]]) -> bool:
    return any(
        words[start : start + len(phrase)] == phrase
        and not NOT_NOW.intersection(words[:start])
        and not NOT_NEAR.intersection(words[max(0, start - NOT_NEAR_REACH) : start])
        for phrase in phrases
        for start in range(len(words) - len(phrase) + 1)
    )


def says_yes(text: str) -> bool:
    """Whether the whole of ``text`` is a "yes", as an answer to the offer to look."""
    return " ".join(normalize(text)) in YES_WORDS


FILLER = frozenset(
    {"tycho", "please", "hey", "ok", "okay", "can", "could", "would", "you", "go", "ahead"}
    | {"right", "now", "here"}
)
"""Words around a look phrase that still leave it only a look ("tycho, take a look please")."""


def only_a_look(text: str, phrases: Sequence[str]) -> bool:
    """Whether all of ``text`` is a look: a "yes", or one look phrase with at most
    ``FILLER`` around it. "Take a look at what Laranite sells for" is a question too."""
    said = " ".join(normalize(text))
    if said in YES_WORDS:
        return True
    for phrase in filter(None, (" ".join(normalize(p)) for p in phrases)):
        before, found, after = f" {said} ".partition(f" {phrase} ")
        if found and FILLER.issuperset((before + " " + after).split()):
            return True
    return False


def wants_a_look(text: str, eyes: Eyes | None, offered: bool, on: bool = True) -> bool:
    """Whether the player asked to look: a look phrase, or "yes" just after an offer.
    With looking off, only a request that is all a look is (to say it's off): a
    question that also says "take a look" goes on to be answered as before."""
    if eyes is None:
        return False
    asked = asks_to_look(text, eyes.phrases) or (offered and says_yes(text))
    return asked and (on or only_a_look(text, eyes.phrases))


async def look(
    eyes: Eyes | None, on: bool, feedback: Feedback, text: str = "", wanted: bool = True
) -> Picture | ScanRead | Unseen | None:
    """One picture of the game window, if looking is ``on``, with the camera sound; or
    why there's none. Taken off the event loop, and never kept here. None when no look
    was ``wanted``, or with no picture and more asked than a look (``only_a_look``):
    the brain answers without one."""
    if not wanted:
        return None
    if not on:
        return Unseen("refused", "looking at the game window is off", OFF)
    if eyes is None:
        return Unseen("failed", "this game has no window to look at", NOT_SEEN)
    if eyes.reader is not None and asks_to_look(text, eyes.scans):
        if only_a_look(text, eyes.scans) and not any(c.isdigit() for c in text):
            return await read_scan(eyes.reader, feedback)
        # More than the scan phrase ("what's the signature of the Gladius?", or a number
        # said with it): the brain answers from the words, with nothing read or taken.
        return None
    try:
        picture = await asyncio.to_thread(eyes.camera.take)
    except Exception as e:  # anything, in the frozen build too: the player hears why (#552)
        if isinstance(e, CaptureError):
            log.warning("No picture of the game window: %s", e)
        else:
            log.exception("Taking a picture of the game window failed")
        if not only_a_look(text, eyes.phrases):
            return None
        return Unseen("failed", f"no picture: {e}", NOT_SEEN)
    feedback.camera()  # every capture is heard (ADR 14)
    log.info("Took a picture of the game window (%d bytes, %dx%d)", *_shape(picture))
    return picture


def _shape(picture: Picture) -> tuple[int, int, int]:
    return picture.size, picture.width, picture.height


async def read_scan(reader: ScreenReader, feedback: Feedback) -> ScanRead | Unseen:
    """A scan's number, read on two frames off the event loop; or why there's none. Only
    a number both frames agree on counts: one misread digit names another thing. The
    log says only whether it was read, never what the frames said (ADR 14)."""
    try:
        first, second = await asyncio.to_thread(_twice, reader)
    except Exception as e:  # anything: the player hears why (#552)
        if isinstance(e, CaptureError):
            log.warning("No reading of the game window for a scan: %s", e)
        else:
            log.exception("Reading the game window for a scan failed")
        return Unseen("failed", f"no reading: {e}", NOT_SEEN)
    feedback.camera()  # every capture is heard (ADR 14)
    if first is None or first != second:
        found = "no number" if first is None and second is None else "two different numbers"
        log.info("A scan's number didn't read the same on two frames (%s)", found)
        return Unseen("failed", f"the scan's number didn't read clearly ({found})", NOT_READ)
    log.info("Read a scan's number the same on two frames")
    return ScanRead(first)


def _twice(reader: ScreenReader) -> tuple[int | None, int | None]:
    """The number on two fresh frames, one reading process for both when it can."""
    if isinstance(reader, Warm):
        reader.warm()
    try:
        return scan_number(reader.read()), scan_number(reader.read())
    finally:
        if isinstance(reader, Warm):
            reader.finish()


def scan_number(reading: Reading) -> int | None:
    """The number nearest the middle of the frame, within ``REACH`` of it, written as
    the game writes a scan's number; None if there's none. Words side by side on a line
    are joined first: text recognition can read "10,620" as "10," and "620"."""
    middle_x, middle_y = reading.width / 2, reading.height / 2
    found: list[tuple[float, int]] = []
    for text, x, y in _tokens(reading):
        if not _NUMBER.fullmatch(text):
            continue
        if abs(x - middle_x) > reading.width * REACH or abs(y - middle_y) > reading.height * REACH:
            continue
        found.append((math.hypot(x - middle_x, y - middle_y), int(re.sub(r"[,.]", "", text))))
    return min(found)[1] if found else None


def _tokens(reading: Reading) -> list[tuple[str, float, float]]:
    """Each word, and each run of words that touch on one line joined, with its middle."""
    tokens: list[tuple[str, float, float]] = []
    for line in reading.lines():
        for start, word in enumerate(line):
            run: list[Word] = [word]
            tokens.append((word.text.strip(), *word.middle))
            for after in line[start + 1 :]:
                if after.left - run[-1].right > max(run[-1].height, after.height):
                    break
                run.append(after)
                left, right = run[0].left, run[-1].right
                text = "".join(w.text.strip() for w in run)
                tokens.append((text, (left + right) / 2, sum(w.middle[1] for w in run) / len(run)))
    return tokens
