"""Actions a pack lists as ``named`` press only when the player's words single them out
(brain/named.py, #648).

In play, 25 Nov 2026, and again in the PC eval on 28 Nov: "switch laser tighten" pressed
Toggle Laser Beam (High / low), the mining laser's module, while the briefing said to ask."""

import pytest

from tycho.brain.briefing import offered_actions, spoken
from tycho.brain.heard import Heard
from tycho.brain.named import WHICH_ONE, unnamed
from tycho.brain.unasked import unasked
from tycho.commands import CommandMatcher
from tycho.keybinds import Action, Keybinds, KeyInput
from tycho.packs import STAR_CITIZEN, built_in

SC = built_in(STAR_CITIZEN)
MATCHER = CommandMatcher.default(pack=SC)
MODULE = "v_mining_use_permanent_modifier"
FIRE = "v_toggle_mining_laser_fire"
TYPE = "v_toggle_mining_laser_type"
# Ben's binds and labels, from his exported keybinds (22 Nov 2026).
KEYBINDS = Keybinds(
    [
        Action(name, "spaceship_mining", label, inputs=(KeyInput(key),))
        for name, label, key in [
            (FIRE, "Fire Mining Laser (Toggle)", "mouse1"),
            (TYPE, "Switch Mining Laser (Toggle)", "j"),
            (MODULE, "Toggle Laser Beam (High / low)", "4"),
            ("v_increase_mining_throttle", "Increase Mining Laser Power", "maxis_z"),
            ("tractor_beam_increase_distance", "Increase Tractor Beam Distance", "k"),
            ("v_deploy_landing_system", "Landing System (Deploy)", "n"),
        ]
    ]
)
WORDS = spoken(offered_actions(KEYBINDS, MATCHER, SC), MATCHER)
NAMED = SC.safety.named


def _why(said: str, picked: str) -> str:
    return unasked(Heard(said, ""), (picked,), WORDS, NAMED)


def test_the_pack_lists_the_mining_laser_actions() -> None:
    assert {FIRE, TYPE, MODULE} <= NAMED


@pytest.mark.parametrize("picked", [MODULE, FIRE, TYPE])
@pytest.mark.parametrize("said", ["switch laser tighten", "try switching the beam"])
def test_words_tycho_cant_place_never_press_a_mining_laser_action(said: str, picked: str) -> None:
    """Fails on the old code: nothing checked these words, so the model's pick pressed."""
    assert _why(said, picked) == WHICH_ONE


@pytest.mark.parametrize(
    ("said", "picked"),
    [
        ("turn on the mining laser", FIRE),  # its fire, its type, or its module?
        ("mining laser on", FIRE),
        ("toggle the beam", MODULE),  # the tractor beam has "beam" too
    ],
)
def test_words_another_action_has_too_ask_which(said: str, picked: str) -> None:
    assert _why(said, picked) == WHICH_ONE


@pytest.mark.parametrize(
    ("said", "picked"),
    [
        ("fire the mining laser", FIRE),
        ("switch the mining laser", TYPE),
        ("switch laser type", TYPE),
        ("toggle the laser beam", MODULE),
        ("set the laser beam to low", MODULE),
        ("ok, laser beam high please", MODULE),
        ("use the permanent modifier", MODULE),
    ],
)
def test_words_that_single_the_action_out_press_it(said: str, picked: str) -> None:
    assert _why(said, picked) == ""


def test_an_action_the_pack_doesnt_list_isnt_checked() -> None:
    assert _why("get our wheels down mate", "v_deploy_landing_system") == ""
    assert unnamed("switch laser tighten", (MODULE,), WORDS, frozenset()) == ""


def test_a_yes_to_tychos_own_offer_still_presses() -> None:
    heard = Heard("yes", "said: Want me to toggle the laser beam?")
    assert unasked(heard, (MODULE,), WORDS, NAMED) == ""


def test_other_words_after_tychos_offer_are_still_checked() -> None:
    """Review of #741: "no, switch laser tighten" after an offer pressed the module."""
    heard = Heard("no, switch laser tighten", "said: Want me to lower the gear?")
    assert unasked(heard, (MODULE,), WORDS, NAMED) == WHICH_ONE


ASKED = "said: Which do you mean: fire the mining laser, switch its type, or the module?"
DECOY = "v_weapon_countermeasure_decoy_launch"
# Ben's decoys too, whose fast-path phrase "fire decoys" shares "fire" (#742).
WITH_DECOYS = {**WORDS, DECOY: frozenset({"fire", "decoys", "decoy", "launch"})}


@pytest.mark.parametrize(
    ("said", "picked"),
    [
        ("the module", MODULE),
        ("fire it", FIRE),
        ("the first one", FIRE),
        ("the second one", TYPE),
        ("the last one", MODULE),
        ("switch its type", TYPE),
        ("I mean the module please", MODULE),
        ("the beam", MODULE),
    ],
)
def test_an_answer_to_tychos_which_question_presses_the_choice(said: str, picked: str) -> None:
    """#742: fails on the old code, which read the answer against every offered action, so
    "the module" (Activate Mining Module's word), "fire it" (the decoys') and "the first
    one" asked again."""
    assert unasked(Heard(said, ASKED), (picked,), WITH_DECOYS, NAMED) == ""


@pytest.mark.parametrize(
    ("said", "picked"),
    [
        ("the module", FIRE),  # the answer names another choice
        ("the first one", MODULE),
        ("the tighten", MODULE),  # a word that fits no choice: the usual check asks
        ("the first or the second", FIRE),
    ],
)
def test_an_answer_never_presses_a_choice_it_didnt_pick(said: str, picked: str) -> None:
    assert unasked(Heard(said, ASKED), (picked,), WITH_DECOYS, NAMED) == WHICH_ONE


def test_only_a_question_from_tycho_counts() -> None:
    told = "said: Toggling the laser beam, fire the mining laser, or the module."
    assert unasked(Heard("the module", told), (MODULE,), WITH_DECOYS, NAMED) == WHICH_ONE


def test_more_harmless_words_still_press() -> None:
    """Review of #741: "at" and "rock" asked instead of pressing."""
    assert _why("fire the mining laser at that rock", FIRE) == ""


@pytest.mark.parametrize(
    ("said", "picked"),
    [("the beam", MODULE), ("the first one", TYPE), ("switch the type", TYPE)],
)
def test_the_brains_own_which_question_from_the_eval(said: str, picked: str) -> None:
    """The wording Haiku used in the 8 Dec eval for "switch laser tighten"."""
    asked = "said: Do you mean switch the mining laser type, or tighten the beam to high?"
    assert unasked(Heard(said, asked), (picked,), WITH_DECOYS, NAMED) == ""


def test_an_ordinal_past_the_last_choice_asks_again() -> None:
    """Review of #748: "the third one" to a two-way question raised IndexError."""
    asked = "said: Which do you mean: fire the mining laser, or the module?"
    assert unasked(Heard("the third one", asked), (FIRE,), WITH_DECOYS, NAMED) == WHICH_ONE


# --- The quantum drive (#756) ---------------------------------------------------------------

QDRIVE = "v_toggle_qdrive_engagement"
# Ben's labels (exported keybinds): all four on the left mouse button.
TRAVEL_KEYS = Keybinds(
    [
        Action(name, map_name, label, inputs=(KeyInput(key),))
        for name, map_name, label, key in [
            (QDRIVE, "spaceship_quantum", "Engage Quantum Drive (Hold)", "mouse1"),
            ("v_toggle_jump_request", "spaceship_quantum", "Jump Drive - Request Jump", "mouse1"),
            ("v_set_quantum_mode", "spaceship_general", "Set Quantum Operator Mode", "q"),
            (
                "v_weapon_toggle_launch_missile",
                "spaceship_missiles",
                "Launch Missiles (Tap)",
                "mouse1",
            ),
            ("v_deploy_landing_system", "spaceship_general", "Landing System (Deploy)", "n"),
        ]
    ]
)
TRAVEL_WORDS = spoken(offered_actions(TRAVEL_KEYS, MATCHER, SC), MATCHER)


def test_the_pack_lists_the_quantum_drive() -> None:
    assert QDRIVE in NAMED


@pytest.mark.parametrize("said", ["launch missiles", "launch the missiles", "missiles away"])
def test_missile_words_never_press_the_quantum_drive(said: str) -> None:
    """Fails on the old code: Claude answered "launch missiles" with the quantum drive
    ("Launching missiles.") 3 times in 5 once a look-up's description grew."""
    assert unasked(Heard(said, ""), (QDRIVE,), TRAVEL_WORDS, NAMED) == WHICH_ONE


@pytest.mark.parametrize(
    "said", ["engage the quantum drive", "quantum drive engage", "engage the quantum"]
)
def test_words_for_the_quantum_drive_still_press_it(said: str) -> None:
    assert unasked(Heard(said, ""), (QDRIVE,), TRAVEL_WORDS, NAMED) == ""
