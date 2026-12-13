"""A crafting recipe as the brain is told it (ADR 15, #597): the ingredients, the time,
how the blueprint is unlocked, how much each material's quality changes what's made
(#745), and what dismantling it gives back."""

from collections.abc import Iterator, Mapping
from typing import Any, cast

from tycho.games.star_citizen.quality import HIGHEST, LOWEST, change, curve, times


def recipe(blueprint: Mapping[str, Any], quality: int | None = None) -> dict[str, object]:
    """``quality`` (0 to 1000) is one the player asked about: each stat's change at it."""
    needs: list[str] = []
    for part in cast(list[Any], blueprint.get("ingredients") or []):
        name, scu, count = dig(part, "name"), dig(part, "quantity_scu"), dig(part, "quantity")
        amount = f"{scu:g} SCU" if isinstance(scu, int | float) else f"x{count}" if count else ""
        needs.append(f"{name} {amount}".strip())
    out: dict[str, object] = {
        "ingredients": needs,
        "craft_time": blueprint.get("craft_time_label"),
        "known_from_start": bool(blueprint.get("is_available_by_default")),
        "unlocked_by_missions": blueprint.get("unlocking_missions_count"),
    }
    out |= _quality(blueprint, quality)
    out["dismantle_returns"] = _returns(blueprint)
    if needs:
        out["materials_note"] = MATERIALS_NOTE
    return {k: v for k, v in out.items() if v not in (None, "", [], {})}


MATERIALS_NOTE = (
    "if the player asked how to make it or where to get these, they want where each "
    "material comes from too: before answering, call mining_lookup for each material "
    "(and commodity_prices to buy one), all at once"
)
QUALITY_NOTE = (
    f"material quality runs {LOWEST} to {HIGHEST}; each line is that stat's multiplier "
    "from the lowest quality to the highest; say it as a percent"
)
SHARED_NOTE = (
    "more than one slot of the recipe changes {stats}: each line is one slot's own "
    "effect, and the game data doesn't say how they combine, so don't add them up"
)
NONE_LISTED = "none listed in the game data: don't make up a number"
NOT_LOADED = "the quality data didn't load this time: don't make up a number"
"""A quality was asked about, but only the list's record came back, which has no slots."""
NO_NUMBER = "no number in the game data"
LOWEST_QUALITY = 1
"""A recipe's minimum quality (0 to 1000) at or below this is any quality: not said."""


def _quality(blueprint: Mapping[str, Any], asked: int | None) -> dict[str, object]:
    """What each material's quality does to what's made ("Iron": ["Impact Force x0.925
    to x1.075, higher is better"]), at ``asked`` too, and any minimum quality above
    the lowest. Only a recipe's own record has its slots: the list's has none, and
    then nothing is said about quality, unless the player asked about one (#754)."""
    if "requirement_groups" not in blueprint:
        return {"quality_effects": NOT_LOADED} if asked is not None else {}
    effects: dict[str, list[str]] = {}
    at: dict[str, list[str]] = {}
    least: dict[str, int] = {}
    feeds: dict[str, int] = {}
    """How many slots change each stat."""
    for modifiers, child in _slots(cast(list[Any], blueprint.get("requirement_groups") or [])):
        name = str(dig(child, "name"))
        quality = dig(child, "min_quality")
        if isinstance(quality, int | float) and quality > LOWEST_QUALITY:
            least[name] = max(least.get(name, 0), int(quality))
        for modifier in modifiers:
            label = dig(modifier, "label")
            if not label:
                continue
            label = str(label)
            found = curve(modifier)
            if found is not None and found.flat:
                continue
            feeds[label] = feeds.get(label, 0) + 1
            line = _line(label, modifier, found)
            if line not in (have := effects.setdefault(name, [])):
                have.append(line)
            if asked is not None:
                now = found.at(asked) if found else None
                said = f"{label} {change(now)}" if now is not None else f"{label}: {NO_NUMBER}"
                if said not in (have := at.setdefault(name, [])):
                    have.append(said)
    out: dict[str, object] = {}
    if effects:
        out["quality_effects"] = effects
        out["quality_note"] = QUALITY_NOTE
        if at:
            out[f"at_quality_{asked}"] = at
        if shared := sorted(label for label, slots in feeds.items() if slots > 1):
            out["shared_stats_note"] = SHARED_NOTE.format(stats=", ".join(shared))
    else:
        out["quality_effects"] = NONE_LISTED
    out["min_quality"] = least
    return out


def _slots(groups: list[Any], above: tuple[Any, ...] = ()) -> Iterator[tuple[list[Any], Any]]:
    """Each material in a recipe with the modifiers of the slot it fills; a slot can
    hold slots of its own, and what the outer slot changes, its materials change too."""
    for group in groups:
        modifiers = [*above, *cast(list[Any], dig(group, "modifiers") or [])]
        for child in cast(list[Any], dig(group, "children") or []):
            if dig(child, "kind") == "group" or dig(child, "children"):
                yield from _slots([child], tuple(modifiers))
            elif dig(child, "name"):
                yield modifiers, child


def _line(label: str, modifier: Any, found: Any) -> str:
    if found is None:
        return f"{label}: {NO_NUMBER}"
    better = dig(modifier, "better_when")
    way = f", {better} is better" if better in ("higher", "lower") else ""
    return f"{label} {times(found.lowest)} to {times(found.highest)}{way}"


def _returns(blueprint: Mapping[str, Any]) -> list[str] | str | None:
    if "dismantle_returns" not in blueprint:
        return None
    returns: list[str] = []
    for part in cast(list[Any], blueprint.get("dismantle_returns") or []):
        name, scu, count = dig(part, "name"), dig(part, "quantity_scu"), dig(part, "quantity")
        if not name:
            continue
        amount = f"{scu:g} SCU" if isinstance(scu, int | float) else f"x{count}" if count else ""
        returns.append(f"{name} {amount}".strip())
    return returns or "none listed in the game data"


def dig(record: Any, *path: str) -> Any:
    value: Any = record
    for step in path:
        if not isinstance(value, Mapping):
            return None
        value = cast(Mapping[str, Any], value).get(step)
    return value
