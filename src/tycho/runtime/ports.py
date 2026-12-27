"""The runtime's boundaries: speech recognition, sound, game state, the game window's
picture (ADR 4: each a Protocol)."""

from collections.abc import Mapping
from typing import Protocol

from tycho.audio.clip import Samples
from tycho.brain import BrainRequest, Decision
from tycho.eyes import Picture
from tycho.keybinds import Keybinds
from tycho.readings import Reading, Shows
from tycho.runtime.messages import Progress, Result, Trace
from tycho.situation import Situation
from tycho.tile import Card


class RecognitionUnavailable(Exception):
    """The transcriber can't hear this request right now (say, it's switching from the
    graphics card to the processor). The request fails, the player hears the not-done
    sound and says it again: Tycho never acts on speech it heard long ago (#204)."""


class Transcriber(Protocol):
    """Speech to text. Blocking; the session runs it on its own worker thread. May raise
    ``RecognitionUnavailable``."""

    def transcribe(self, samples: Samples, samplerate: int) -> str: ...


class Feedback(Protocol):
    """The sounds that tell the player how a request went. Must return at once, never block."""

    def done(self) -> None: ...

    def not_done(self) -> None: ...

    def ask(self) -> None:
        """Tycho wants the player to say "confirm" before it acts."""
        ...

    def camera(self) -> None:
        """A picture of the game window was just taken (#31): never silently."""
        ...


class Camera(Protocol):
    """One picture of the game window, for a player who asked Tycho to look (ADR 14,
    #31). Blocking; the session calls it off the event loop. Raises
    ``tycho.eyes.CaptureError`` with why, if there's no picture to take."""

    def take(self) -> Picture: ...


class Brain(Protocol):
    """Decides what to do with a request the fast path couldn't match (ADR 14).

    Raises ``tycho.brain.BrainError`` when it has no usable answer. Its decision
    is untrusted: the session turns it into commands and the safety gate checks them.
    """

    async def decide(self, request: BrainRequest) -> Decision: ...

    async def warm(self, keybinds: Keybinds) -> None:
        """Get ready for the next request, e.g. by caching the briefing. Called at the
        start and again when the keybinds change. Never raises."""
        ...

    def prime(self) -> None:
        """Push-to-talk went down, so a request may follow: get ready while the player
        talks (#21), e.g. by opening a connection. Runs on the event loop, returns at
        once, never raises."""
        ...

    async def close(self) -> None:
        """Let go of connections. Called once, when Tycho stops."""
        ...


class Speaker(Protocol):
    """Speaks what the brain says (ADR 14). Cancelling ``speak`` stops it at once.

    ``speak`` raises ``tycho.voice.SpeechError`` only if nothing could be spoken,
    so the session can play a sound instead.
    """

    async def speak(self, text: str, *, keep: bool = False) -> None:
        """``keep`` is for lines said again and again (the filler while a search
        runs): the speaker may keep their audio and play it with no wait."""
        ...

    async def warm(self) -> None:
        """Get ready to speak soon, e.g. by opening a connection. Never raises."""
        ...

    async def close(self) -> None: ...


class ActionLog(Protocol):
    """A record of every request that matched a command, for the player to review (ADR 13)."""

    def record(self, entry: dict[str, object]) -> None: ...


class GameState(Protocol):
    """Facts about the player's situation that commands can require, e.g. from Game.log.

    Blocking (it may read a file); the session calls it off the event loop.
    """

    def facts(self) -> frozenset[str]: ...

    def situation(self) -> Situation:
        """``facts`` and what else the log shows. Blocking, like ``facts``."""
        ...


class Readout(Protocol):
    """A game's own local feed (#689): what it shows now, kept by a reader of its own.

    Not blocking: it hands over the latest readings it has. What they say stays on the
    PC (``tycho.readings``)."""

    def readings(self) -> Mapping[str, Reading]: ...

    def shows(self, command: str) -> Shows | None:
        """What ``command`` leaves the feed showing when it worked, if the feed shows it."""
        ...


class Display(Protocol):
    """The Tile, the panel over the game (ADR 16). Every call returns at once."""

    @property
    def on(self) -> bool: ...

    def listening(self) -> None:
        """Push-to-talk is held: the talk light pulses."""
        ...

    def thinking(self) -> None: ...

    def idle(self) -> None: ...

    def show(self, card: Card, *, pinned: bool = False, asked: str = "", said: str = "") -> bool:
        """False if the Tile is off or the player hid this kind: say it, don't show it.
        ``asked`` and ``said``: the request and the reply it came with, for the Tile's
        record when that's on (``tile.record``)."""
        ...

    def ask(self, question: str, seconds: float) -> None:
        """The safety gate's question, with its countdown."""
        ...

    def answered(self) -> None:
        """The question was answered or replaced: its card goes."""
        ...

    def pin(self) -> bool:
        """ "Keep that up". False if there's nothing to keep."""
        ...

    def again(self) -> bool:
        """ "Show that again", "go back a card": the card before. False if there's none."""
        ...

    def forward(self) -> bool:
        """ "Next card", after going back: the card after. False if there's none."""
        ...

    def clear(self) -> None: ...

    def answering(self) -> bool:
        """Whether an answer's card is up in full, not yet read down to a strip (#550)."""
        ...


class Aside(Protocol):
    """A request Tycho ends itself, with a line of its own: no command, no brain."""

    def result(
        self, progress: Progress, request: int, trace: Trace, heard: str, text: str
    ) -> Result: ...


class Teacher(Protocol):
    """Teaching Tycho a phrase by voice (#51, ``tycho.learning``)."""

    def heard(self, text: str, trying: bool) -> Aside | None:
        """How the request ends if ``text`` teaches, or takes back, a phrase; None for
        anything else, which goes on to be matched as usual."""
        ...
