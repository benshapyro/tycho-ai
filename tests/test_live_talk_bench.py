"""Talk mode's stand-in for Tycho (tools/bench/live_talk.py): what was heard goes down
Tycho's own path, and nothing is pressed."""

import asyncio
import sys
from pathlib import Path

import pytest

from tests.fakes.fake_brain import FakeBrain
from tests.test_runtime import KEYBINDS
from tycho.brain import BrainError, Reply, RunActions
from tycho.commands import CommandMatcher
from tycho.packs import STAR_CITIZEN, as_run, built_in

sys.path.insert(0, str(Path(__file__).parent.parent / "tools" / "bench"))

import live_talk as lt

PACK = as_run(built_in(STAR_CITIZEN), key_actions=True)


class Clock:
    def __init__(self) -> None:
        self.at = 0.0

    def __call__(self) -> float:
        return self.at


def dry(brain: FakeBrain | None, clock: Clock | None = None) -> tuple[lt.Dry, list[str]]:
    said: list[str] = []
    matcher = CommandMatcher.default(pack=PACK)
    tycho = lt.Dry(brain, matcher, KEYBINDS, PACK, said=said.append, now=clock or Clock())
    return tycho, said


def test_a_built_in_phrase_never_reaches_the_brain() -> None:
    brain = FakeBrain()
    tycho, said = dry(brain)
    line = asyncio.run(tycho("gear down"))
    assert brain.asked == []
    assert line == "Done."
    assert any("would press: v_toggle_landing_system" in s for s in said)


def test_other_words_go_to_the_brain_and_its_line_comes_back() -> None:
    brain = FakeBrain(RunActions(("v_toggle_landing_system",), "Gear down."))
    tycho, said = dry(brain)
    assert asyncio.run(tycho("drop the wheels would you")) == "Gear down."
    assert brain.asked[0].text == "drop the wheels would you"
    assert any("would press: v_toggle_landing_system" in s for s in said)


def test_a_reply_is_passed_on_and_nothing_is_planned() -> None:
    tycho, said = dry(FakeBrain(Reply("The Prospector.")))
    assert asyncio.run(tycho("what is a good mining ship")) == "The Prospector."
    assert not any("would press" in s for s in said)


def test_a_confirm_grade_pick_asks_in_the_gates_words_and_waits() -> None:
    tycho, said = dry(FakeBrain(RunActions(("v_eject",), "Ejecting.")))
    question = asyncio.run(tycho("get me out of this seat now"))
    assert question.endswith("Say confirm.")
    assert "Ejecting" not in question
    assert not any("would press" in s for s in said)
    assert asyncio.run(tycho("confirm")) == "Confirmed."
    assert any("would press after confirm: v_eject" in s for s in said)


def test_confirm_with_nothing_asked_is_just_words() -> None:
    brain = FakeBrain()
    tycho, said = dry(brain)
    assert asyncio.run(tycho("confirm")) == lt.NOTHING_FOR_IT
    assert brain.asked == []
    assert not any("would press" in s for s in said)


def test_a_question_is_dropped_by_anything_else() -> None:
    brain = FakeBrain(RunActions(("v_eject",), ""), Reply("All right."))
    tycho, said = dry(brain)
    asyncio.run(tycho("get me out of this seat now"))
    asyncio.run(tycho("never mind that"))
    assert asyncio.run(tycho("confirm")) == lt.NOTHING_FOR_IT
    assert not any("after confirm" in s for s in said)


def test_the_last_exchanges_go_with_the_next_request_for_thirty_seconds() -> None:
    clock = Clock()
    brain = FakeBrain(Reply("Pyro."), Reply("Still Pyro."), Reply("Pyro."))
    tycho, _ = dry(brain, clock)
    asyncio.run(tycho("which system is this"))
    clock.at = 10.0
    asyncio.run(tycho("say that once more please"))
    assert [e.said for e in brain.asked[1].recent] == ["which system is this"]
    clock.at = 100.0
    asyncio.run(tycho("and now where are we"))
    assert brain.asked[2].recent == ()


def test_a_brain_error_presses_nothing_and_says_so() -> None:
    tycho, said = dry(FakeBrain(BrainError("no answer")))
    assert asyncio.run(tycho("do the thing with the stuff")) == "I couldn't do that."
    assert not any("would press" in s for s in said)


def test_the_brain_is_openrouters_where_its_key_is_stored() -> None:
    from tycho import settings

    current = settings.Settings()
    assert lt.with_brain(current, "openrouter", True).brain_provider == "openrouter"
    assert lt.with_brain(current, "openrouter", False) is current
    assert lt.with_brain(current, "settings", True) is current
    assert lt.with_brain(current, "anthropic", True).brain_provider == "anthropic"


def test_sounds_in_brackets_are_not_words() -> None:
    import live_voice_services as live

    assert live._words_only("[lip smack] Gear  down") == "Gear down"  # pyright: ignore[reportPrivateUsage, reportUnknownMemberType]
    assert live._words_only("[lip smack ]Mini mode") == "Mini mode"  # pyright: ignore[reportPrivateUsage, reportUnknownMemberType]


def test_the_brain_is_asked_for_an_answer_for_the_ear() -> None:
    brain = FakeBrain(Reply("The Prospector."))
    said: list[str] = []
    matcher = CommandMatcher.default(pack=PACK)
    tycho = lt.Dry(brain, matcher, KEYBINDS, PACK, said=said.append, now=Clock(), asking=" (short)")
    asyncio.run(tycho("what is a good mining ship"))
    assert brain.asked[0].text == "what is a good mining ship (short)"
    asyncio.run(tycho("gear down"))  # the instant lane never sees the note
    assert any("would press: v_toggle_landing_system" in s for s in said)


def test_a_talk_writes_a_copy_of_the_players_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tycho import paths

    real = tmp_path / "real"
    real.mkdir()
    (real / "fleet.toml").write_text("ships = []", encoding="utf-8")
    monkeypatch.setenv("TYCHO_CONFIG_DIR", str(real))
    copy = lt.scratch(tmp_path / "copy")
    assert paths.config_dir() == copy != real
    (paths.config_dir() / "fleet.toml").write_text("ships = ['Golem']", encoding="utf-8")
    assert (real / "fleet.toml").read_text(encoding="utf-8") == "ships = []"


def test_a_talk_keeps_more_of_the_conversation_than_play() -> None:
    """15 December 2026: "do I do it or not?" came 40 seconds after the cobalt run, and
    Tycho had nothing to go on."""
    clock = Clock()
    brain = FakeBrain(Reply("Cobalt."), Reply("Yes."), Reply("Yes."))
    matcher = CommandMatcher.default(pack=PACK)
    talk = lt.Dry(
        brain, matcher, KEYBINDS, PACK, said=lambda _: None, now=clock, keeps=lt.IN_A_TALK
    )
    asyncio.run(talk("what should I haul"))
    clock.at = 40.0
    asyncio.run(talk("so do I do it or not"))
    assert [e.said for e in brain.asked[1].recent] == ["what should I haul"]
    clock.at = 400.0
    asyncio.run(talk("so do I do it or not"))
    assert brain.asked[2].recent == ()
