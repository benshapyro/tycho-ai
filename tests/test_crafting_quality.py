"""How much a material's quality changes what's crafted (#745): the curve from quality to a
multiplier, what a recipe says about it, and the item look-up's ``quality``."""

import asyncio
import json
from typing import Any

import pytest

from tests.fakes.fake_items import FakeItemsWiki, modifier
from tycho.games.star_citizen import crafting
from tycho.games.star_citizen.crafting import recipe
from tycho.games.star_citizen.item_lookup import ItemLookup
from tycho.games.star_citizen.quality import change, curve, times

# --- The curve ----------------------------------------------------------------------------------


def _linear(low: float, high: float, **more: Any) -> dict[str, Any]:
    return {
        "label": "Impact Force",
        "better_when": "higher",
        "quality_range": {"min": 0, "max": 1000},
        "modifier_range": {"at_min_quality": low, "at_max_quality": high},
        "value_range_type": "linear",
        "value_segments": None,
    } | more


def test_a_straight_line_from_the_lowest_quality_to_the_highest() -> None:
    # The Omnisky III Cannon's Impact Force, 4.10.3: x0.95 at quality 0 to x1.05 at 1000.
    found = curve(_linear(0.95, 1.05))
    assert found is not None
    assert found.at(0) == pytest.approx(0.95)
    assert found.at(800) == pytest.approx(1.03)
    assert found.at(1000) == pytest.approx(1.05)
    assert change(found.at(800) or 0) == "+3%"


def test_pieces_win_over_the_whole_range() -> None:
    # The Falco's Integrity, 4.10.3: its range says x0.8 to x1 over 0 to 500, but its
    # pieces go on to x1.2 at 1000. The pieces are the curve.
    segments = [
        {"quality_min": 0, "quality_max": 500, "modifier_at_start": 0.8, "modifier_at_end": 1},
        {"quality_min": 501, "quality_max": 1000, "modifier_at_start": 1, "modifier_at_end": 1.2},
    ]
    found = curve(_linear(0.8, 1, quality_range={"min": 0, "max": 500}, value_segments=segments))
    assert found is not None
    assert (found.lowest, found.highest) == (0.8, 1.2)
    assert found.at(250) == pytest.approx(0.9)
    assert found.at(1000) == pytest.approx(1.2)
    assert found.at(500.5) == pytest.approx(1.0)  # between pieces: the next one's start


def test_a_quality_off_the_scale_has_no_number() -> None:
    found = curve(_linear(0.95, 1.05))
    assert found is not None
    assert found.at(1200) is None


@pytest.mark.parametrize(
    "record",
    [
        # Steps, as a power plant's pips: no multiplier to give.
        _linear(1, 1, value_range_type="linear_integer_additive"),
        # A stat listed with no numbers ("neutral", every field null).
        _linear(0.9, 1.1, value_range_type=None),
        {"label": "Damage Mitigation", "modifier_range": {"at_min_quality": None}},
        # A slip in the data: x9 where x0.9 was meant (Aztalan legs, 4.10.3).
        _linear(9, 1.1),
    ],
)
def test_no_number_is_made_up(record: dict[str, Any]) -> None:
    assert curve(record) is None


def test_multipliers_and_changes_as_players_say_them() -> None:
    assert times(0.925) == "x0.925"
    assert times(1.0) == "x1"
    assert change(0.88) == "-12%"
    assert change(1.045) == "+4.5%"
    assert change(1.0) == "no change"


# --- The recipe ---------------------------------------------------------------------------------


def _slot(material: str, *stats: str, **child: Any) -> dict[str, Any]:
    return {
        "name": f"{material} slot",
        "kind": "group",
        "modifiers": [modifier(s) for s in stats],
        "children": [{"name": material, "kind": "resource", "min_quality": 0} | child],
    }


def _blueprint(*groups: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"ingredients": [], "requirement_groups": list(groups), "dismantle_returns": []} | more


def test_a_quality_the_player_named_gives_each_stat_s_change() -> None:
    said = recipe(_blueprint(_slot("Iron", "Impact Force", "Fire Rate")), quality=800)
    assert said["at_quality_800"] == {"Iron": ["Impact Force +4.5%", "Fire Rate +7.2%"]}


def test_a_stat_from_several_slots_says_they_aren_t_added_up() -> None:
    said = recipe(_blueprint(_slot("Hadanite", "Impact Force"), _slot("Dolivine", "Impact Force")))
    assert said["shared_stats_note"] == crafting.SHARED_NOTE.format(stats="Impact Force")


def test_a_slot_inside_a_slot_names_its_material_not_the_slot() -> None:
    # Aztalan legs (4.10.3): a part's slot holds a slot of its own, whose material is
    # Taranite. The old reading named "Segment Paneling" as a material.
    inner = _slot("Taranite", "Fire Rate")
    said = recipe(_blueprint({"name": "Legs", "modifiers": [], "children": [inner]}))
    assert said["quality_effects"] == {"Taranite": ["Fire Rate x0.88 to x1.12, higher is better"]}


def test_with_no_numbers_or_returns_it_says_so_once() -> None:
    said = recipe(_blueprint(_slot("Iron")), quality=800)
    assert said["quality_effects"] == crafting.NONE_LISTED
    assert "at_quality_800" not in said
    assert said["dismantle_returns"] == "none listed in the game data"


def test_a_stat_with_no_number_is_named_without_one() -> None:
    steps = _slot("Laranite") | {
        "modifiers": [_linear(1, 1, label="Power Pips", value_range_type="linear_integer_additive")]
    }
    said = recipe(_blueprint(steps), quality=500)
    assert said["quality_effects"] == {"Laranite": ["Power Pips: no number in the game data"]}
    assert said["at_quality_500"] == {"Laranite": ["Power Pips: no number in the game data"]}


# --- The look-up --------------------------------------------------------------------------------


def _run(arguments: dict[str, Any]) -> Any:
    result = asyncio.run(ItemLookup(FakeItemsWiki()).run(arguments))
    assert not result.is_error
    return json.loads(result.content)["items"][0]


def test_the_look_up_passes_on_a_quality_the_player_named() -> None:
    lmg = _run({"names": ["fs9 lmg"], "quality": 800})
    assert lmg["crafting"]["at_quality_800"]["Iron"] == ["Impact Force +4.5%", "Fire Rate +7.2%"]


@pytest.mark.parametrize("quality", [1500, -3, "high", True])
def test_a_quality_off_the_scale_is_left_out(quality: object) -> None:
    lmg = _run({"names": ["fs9 lmg"], "quality": quality})
    assert not any(key.startswith("at_quality") for key in lmg["crafting"])


def test_a_named_quality_with_only_the_list_s_record_says_it_didn_t_load() -> None:
    """#754: the recipe's own record ran out of time, and the list's has no slots."""
    listed: dict[str, Any] = {"ingredients": [], "dismantle_returns": []}
    assert recipe(listed, quality=800)["quality_effects"] == crafting.NOT_LOADED
    assert "quality_effects" not in recipe(listed)  # nothing asked: nothing said
