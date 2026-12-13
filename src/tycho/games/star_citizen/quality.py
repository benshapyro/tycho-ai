"""How much a crafting material's quality changes a stat (#745), from a blueprint's own
record in the Star Citizen Wiki API.

Each slot of a recipe has modifiers: a stat (``label``), which way is better
(``better_when``), and a curve from quality to a multiplier on that stat. The curve is
either a straight line (``value_range_type`` "linear", ``modifier_range`` from
``at_min_quality`` to ``at_max_quality`` over ``quality_range``) or pieces of straight
lines (``value_segments``, each from ``quality_min`` to ``quality_max``). Pieces win
over the overall range: some records give the first piece's range as the whole one.

Anything else (steps, as "linear_integer_additive" for power pips, or a range with no
numbers) has no multiplier here: Tycho says so and never guesses one.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

LOWEST, HIGHEST = 0, 1000
"""The game's quality scale."""
PLAUSIBLE = (0.1, 3.0)
"""A multiplier outside this is a slip in the data (one record says x9 for x0.9), not a
stat that grows ninefold: that curve is left out rather than said."""


@dataclass(frozen=True, slots=True)
class Piece:
    low: float
    high: float
    at_low: float
    at_high: float

    def at(self, quality: float) -> float:
        if self.high == self.low:
            return self.at_high
        share = (quality - self.low) / (self.high - self.low)
        return self.at_low + share * (self.at_high - self.at_low)


@dataclass(frozen=True, slots=True)
class Curve:
    """Quality to a multiplier on one stat, in straight pieces, lowest quality first."""

    pieces: tuple[Piece, ...]

    @property
    def lowest(self) -> float:
        return self.pieces[0].at_low

    @property
    def highest(self) -> float:
        return self.pieces[-1].at_high

    @property
    def flat(self) -> bool:
        return all(p.at_low == p.at_high == 1 for p in self.pieces)

    def at(self, quality: float) -> float | None:
        """The multiplier at ``quality``, or None outside the curve."""
        for piece in self.pieces:
            if piece.low <= quality <= piece.high:
                return piece.at(quality)
        # Between pieces ("0 to 500", then "501 to 1000"): the next one's start.
        for before, after in zip(self.pieces, self.pieces[1:], strict=False):
            if before.high < quality < after.low:
                return after.at_low
        return None


def curve(modifier: Mapping[str, Any]) -> Curve | None:
    """The modifier's curve, or None when the data has no numbers for one."""
    kind = modifier.get("value_range_type")
    if kind != "linear":
        return None
    segments = cast(Sequence[Any], modifier.get("value_segments") or [])
    pieces = [p for s in segments if (p := _segment(s)) is not None]
    if segments and len(pieces) != len(segments):
        return None
    if not pieces:
        whole = _whole(modifier)
        if whole is None:
            return None
        pieces = [whole]
    pieces.sort(key=lambda p: p.low)
    found = Curve(tuple(pieces))
    low, high = PLAUSIBLE
    if any(not low <= v <= high for p in found.pieces for v in (p.at_low, p.at_high)):
        return None
    return found


def change(multiplier: float) -> str:
    """A multiplier as players say it: "+4.5%", "-12%", "no change"."""
    percent = round((multiplier - 1) * 100, 1)
    if percent == 0:
        return "no change"
    return f"{percent:+g}%"


def times(multiplier: float) -> str:
    """ "x1.05": up to three decimals, no trailing zeros."""
    return f"x{round(multiplier, 3):g}"


def _segment(segment: Any) -> Piece | None:
    if not isinstance(segment, Mapping):
        return None
    s = cast(Mapping[str, Any], segment)
    low, high = _number(s.get("quality_min")), _number(s.get("quality_max"))
    at_low, at_high = _number(s.get("modifier_at_start")), _number(s.get("modifier_at_end"))
    if low is None or high is None or at_low is None or at_high is None or low > high:
        return None
    return Piece(low, high, at_low, at_high)


def _whole(modifier: Mapping[str, Any]) -> Piece | None:
    span = cast(Mapping[str, Any], modifier.get("modifier_range") or {})
    at_low, at_high = _number(span.get("at_min_quality")), _number(span.get("at_max_quality"))
    if at_low is None or at_high is None:
        return None
    scale = cast(Mapping[str, Any], modifier.get("quality_range") or {})
    low, high = _number(scale.get("min")), _number(scale.get("max"))
    low = LOWEST if low is None else low
    high = HIGHEST if high is None else high
    return Piece(low, high, at_low, at_high) if low <= high else None


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)
