"""Slay the Spire 2, a coach that only talks (#642, ADR 18's amendment of 13 December
2026): an advisor pack that names its game's window only so Tycho can look at it when
asked, and switch to it (#481). It never presses, whatever is in front."""

import shutil
from pathlib import Path

import pytest

from tests.fakes.fake_pack import ADVISOR, REGISTRY
from tycho import safety
from tycho.brain.briefing import instructions
from tycho.commands.matcher import Command
from tycho.keybinds import Action, KeyInput
from tycho.packs import PackError, built_in, installed, load_pack
from tycho.settings import Settings

STS2 = "slay-the-spire-2"


def test_slay_the_spire_2_ships_as_a_coach_that_only_talks() -> None:
    pack = built_in(STS2)
    assert STS2 in installed()
    assert (pack.name, pack.mode) == ("Slay the Spire 2", "advisor")
    assert pack.safety.keys_off  # the gate refuses every press
    assert pack.commands is None
    assert pack.parts.keybinds is None
    assert pack.route is None
    assert pack.why  # the player is told
    Settings(game=STS2)  # the game setting takes it


def test_its_window_is_only_where_tycho_looks_and_what_it_switches_to() -> None:
    pack = built_in(STS2)
    assert pack.window == "SlayTheSpire2.exe"
    assert pack.programs == ("SlayTheSpire2.exe",)  # #481
    assert "take a look" in pack.look
    assert "look at the cards" in pack.look


def test_the_gate_refuses_a_press_with_the_game_in_front() -> None:
    # A window doesn't make an advisor press: the gate's first check refuses, asked or not.
    lists = built_in(STS2).safety
    command = Command(id="end_turn", say=("end turn",), actions=("end_turn",))
    action = Action(name="end_turn", actionmap="combat", label="End Turn", inputs=(KeyInput("e"),))
    for confirmed in (False, True):
        verdict = safety.check(command, action, confirmed=confirmed, lists=lists)
        assert not verdict.allowed
        assert not verdict.ask
        assert verdict.reason == lists.keys_off


def test_the_briefing_says_it_presses_nothing_and_never_uses_the_seed() -> None:
    text = instructions(built_in(STS2))
    assert "Key actions are off" in text  # brain/advisor.md's tool rules
    assert "seed" in text
    assert "never state a card's" in text  # cards change: read them, don't recall them
    assert "{{" not in text


def _advisor(tmp_path: Path, extra: str) -> Path:
    folder = tmp_path / "fake-advisor"
    shutil.copytree(Path(str(ADVISOR)), folder)
    toml = folder / "pack.toml"
    text = toml.read_text(encoding="utf-8")
    toml.write_text(text.replace("\n[parts]", f"\n{extra}\n\n[parts]", 1), encoding="utf-8")
    return folder


def test_an_advisor_pack_may_name_a_window_to_look_at(tmp_path: Path) -> None:
    folder = _advisor(tmp_path, 'window = "FakeAdvisor.exe"\nlook = ["take a look"]')
    pack = load_pack(folder, built_in=False, registry=REGISTRY)
    assert (pack.window, pack.look) == ("FakeAdvisor.exe", ("take a look",))
    assert pack.safety.keys_off


def test_an_advisor_pack_still_can_t_plot_a_route(tmp_path: Path) -> None:
    folder = _advisor(tmp_path, 'window = "FakeAdvisor.exe"\n\n[route]\nsay = ["go to"]')
    with pytest.raises(PackError, match="route"):
        load_pack(folder, built_in=False, registry=REGISTRY)


def test_star_citizen_stays_first_in_the_game_list() -> None:
    assert installed()[0] == "star-citizen"  # the default, first in the picker
