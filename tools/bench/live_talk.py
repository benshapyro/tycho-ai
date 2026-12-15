"""Talk to a live voice service yourself, with Tycho's real brain behind it.

``live_voice.py`` scores the services on lines a voice model speaks. This is the part
a table can't show: the maintainer at his own microphone, talking to one service for
a few minutes, to hear how it feels.

    uv run --with websockets python tools/bench/live_talk.py gpt-live
    uv run --with websockets python tools/bench/live_talk.py elevenlabs-agent \
        --elevenlabs-agent AGENT_ID

Wear headphones: with speakers the service hears itself. Ctrl+C ends it.

What the service asks goes through Tycho's own path, as the brain eval's does: the
game's words, the built-in phrases, then the brain the settings pick with its real
look-ups, then the session's own planning and safety gate. **Nothing is pressed.**
What Tycho would have pressed is printed, and the line it would say goes back for the
service to speak. "Confirm" after a question is only acknowledged.

Paid: the service by the minute (about 5 to 8 cents at December 2026 list prices) and
the brain as in play (about $0.0002 a request). Ten minutes is under a dollar.
"""

import argparse
import asyncio
import time
from collections.abc import Callable, Sequence
from typing import Protocol

from tycho import credentials, safety, settings
from tycho.brain import BrainError, BrainRequest, Exchange, Reply
from tycho.commands import Command, CommandMatcher
from tycho.commands.keys import own_keys
from tycho.keybinds import Keybinds
from tycho.lexicon import Lexicon
from tycho.packs import GamePack
from tycho.runtime import routing
from tycho.runtime.planning import Questions, Refusal, plan_request
from tycho.runtime.ports import Brain
from tycho.runtime.routing import NotUnderstood, Picked, Reserved, from_brain

NOTHING_FOR_IT = "There's nothing for me to do with that right now."
"""For the session's own words (\"confirm\", \"cancel\", \"say that again\") in a talk."""
FOLLOW_UP_SECONDS = 30.0
"""How long the last few exchanges go with the next request, as in play (ADR 14)."""


class Talker(Protocol):
    name: str

    async def converse(self, tycho: Callable[[str], object], said: Callable[[str], None]) -> None:
        """Talk until cancelled: the microphone in, the service's voice out."""
        ...


class Dry:
    """Tycho for one talk: what it would do with what was heard, pressing nothing."""

    def __init__(
        self,
        brain: Brain | None,
        matcher: CommandMatcher,
        keybinds: Keybinds,
        pack: GamePack,
        *,
        said: Callable[[str], None] = print,
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self.brain, self.matcher, self.keybinds, self.pack = brain, matcher, keybinds, pack
        self.lexicon = Lexicon.default(pack)
        self.said, self.now = said, now
        self.recent: list[tuple[float, Exchange]] = []
        self.waiting: str = ""
        """What a "confirm" would press, if Tycho just asked."""

    async def __call__(self, heard: str) -> str:
        started = self.now()
        line = await self._answer(heard)
        self.said(f'  tycho ({self.now() - started:.1f} s): "{line}"')
        self.recent = [*self.recent[-2:], (self.now(), Exchange(heard, line))]
        return line

    async def _answer(self, heard: str) -> str:
        lists = self.pack.safety
        if self.waiting and "confirm" in heard.lower().split():
            would, self.waiting = self.waiting, ""
            self.said(f"  would press after confirm: {would}")
            return "Confirmed."
        self.waiting = ""
        corrected = self.lexicon.correct(heard)
        routed = routing.route(
            corrected.text, self.matcher, brain=self.brain is not None, keys=not lists.keys_off
        )
        if isinstance(routed, Reserved):
            return NOTHING_FOR_IT
        if isinstance(routed, NotUnderstood):
            return "I didn't catch that."
        if isinstance(routed, Picked):
            self.said("  the instant lane knows this phrase")
            return self._plan(routed.commands, "")
        assert self.brain is not None  # noqa: S101 - route gives ToBrain only with a brain
        cutoff = self.now() - FOLLOW_UP_SECONDS
        recent = tuple(exchange for at, exchange in self.recent if at >= cutoff)
        keys = own_keys(routed.matched, self.keybinds) if routed.matched else ""
        try:
            decision = await self.brain.decide(
                BrainRequest(corrected.for_brain, self.keybinds, recent, keys)
            )
            if isinstance(decision, Reply):
                return decision.text
            picked = from_brain(decision, self.matcher, lists)
        except BrainError as e:
            self.said(f"  brain error: {e}")
            return "I couldn't do that."
        assert isinstance(picked, Picked)  # noqa: S101 - a Reply returned above
        return self._plan(picked.commands, picked.say)

    def _plan(self, commands: tuple[Command, ...], say: str) -> str:
        """The session's own planning and gate. The line Tycho would say."""
        lists = self.pack.safety
        facts = safety.known_facts(lists)
        planned = plan_request(commands, self.keybinds, facts, lists=lists)
        if isinstance(planned, Refusal):
            self.said(f"  would press nothing ({planned.status}: {planned.detail})")
            return planned.detail
        if isinstance(planned, Questions):
            after = plan_request(commands, self.keybinds, facts, confirmed=True, lists=lists)
            self.waiting = (
                ", ".join(after.actions) if not isinstance(after, (Refusal, Questions)) else "?"
            )
            return planned.question()
        self.said(f"  would press: {', '.join(planned.actions)}")
        return say or "Done."


def with_brain(current: settings.Settings, wanted: str, openrouter_key: bool) -> settings.Settings:
    """The settings with the brain's provider the talk asked for. OpenRouter by default
    where its key is stored (the maintainer's PC runs on it), else what the settings say."""
    if wanted == "settings" or (wanted == "openrouter" and not openrouter_key):
        return current
    return current.model_copy(update={"brain_provider": wanted})


def _arguments(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("service", choices=["gpt-live", "elevenlabs-agent"])
    parser.add_argument("--elevenlabs-agent", default="", help="the test agent's id")
    parser.add_argument("--minutes", type=float, default=10.0, help="ends by itself after this")
    parser.add_argument(
        "--brain",
        choices=["openrouter", "anthropic", "settings"],
        default="openrouter",
        help="whose key the brain uses; openrouter unless it has no key stored",
    )
    return parser.parse_args(argv)


async def main(argv: Sequence[str] | None = None) -> None:
    import live_voice_services as live

    from tycho.brain_choice import load_brain
    from tycho.games import find_install, load_keys
    from tycho.packs import STAR_CITIZEN, as_run, built_in
    from tycho.start.assemble import load_commands

    args = _arguments(argv)
    current = with_brain(settings.load(), args.brain, credentials.get("openrouter") is not None)
    print(f"Brain: {current.brain_model} through {current.brain_provider}")
    pack = as_run(built_in(STAR_CITIZEN), key_actions=True)
    matcher = load_commands(pack)
    keybinds = load_keys(find_install(current)).keybinds
    brain = load_brain(matcher, current, pack=pack)
    if brain is None:
        raise SystemExit("No brain key stored, so there is nothing to talk to. See tycho check.")
    await brain.warm(keybinds)
    tycho = Dry(brain, matcher, keybinds, pack)
    talker: Talker = live.talker(args.service, elevenlabs_agent=args.elevenlabs_agent)
    print(f"Talking to {talker.name}. Nothing is pressed. Wear headphones. Ctrl+C to stop.")
    try:
        async with asyncio.timeout(args.minutes * 60):
            await talker.converse(tycho, print)
    except TimeoutError:
        print(f"{args.minutes:g} minutes are up.")
    finally:
        await brain.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Stopped.")
