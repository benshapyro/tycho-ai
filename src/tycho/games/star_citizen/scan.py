"""What a mining scan's number means (#691): satisfies ``brain.lookups.Lookup``.

The scanner shows one number for a cluster of rocks: one rock's number times how many
rocks there are, so 10,620 is three Beryl rocks (3 x 3,540). The pack's
``signatures.toml`` holds each thing's own number (``packs/signatures.py``); the sums are
here, in code, because a model does them badly and one wrong digit names another ore
(most totals are one digit away from a total that means something else).

So the look-up only ever names an exact match. A number nothing makes is a miss that
says so, never the nearest thing. A number several things make names every one of them.
And every result carries the number as it was read, for Tycho to say back first: the
player hears at once if it was misheard.

A number comes in as the player said it. Speech-to-text writes "10,620", "10 620" or
"ten six twenty" for the same thing, so ``readings`` turns words and digits into the
numbers they could mean, the plain reading first, and the first one the table makes wins.
"""

import json
import re
from collections.abc import Iterator, Mapping, Sequence

from tycho.brain.lookups import LookupResult
from tycho.packs.signatures import Signature, Signatures

DESCRIPTION = """\
What the number on a mining scan means in Star Citizen. The scanner shows one number \
(the signature) for a cluster of rocks: this works out which ore it is and how many \
rocks, from Tycho's own table, with exact sums. Pass the number as the player said it \
("10,620", "ten six twenty"): never add it up or correct it yourself. Use it for \
"what's a 10,620?", "I'm scanning 17,700, what is that?", "signature of 3,540". In the \
answer, say the number back first, then what it is ("10,620 is three Beryl rocks"), so \
the player hears it if you misheard. More than one match: name each. A result with \
not_found: say nothing matches that number and ask them to read it again; never name \
the nearest ore. For where to find an ore use mining_lookup."""

LONGEST = 12
"""The most number words or digit groups read: a scan's number is five digits."""
LARGEST = 9_999_999
_UNITS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
_TEENS = (
    *("ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen"),
    *("seventeen", "eighteen", "nineteen"),
)
_TENS = ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_WORDS: Mapping[str, int] = {
    **{word: n for n, word in enumerate(_UNITS)},
    **{word: n + 10 for n, word in enumerate(_TEENS)},
    **{word: (n + 2) * 10 for n, word in enumerate(_TENS)},
    "oh": 0,
    "o": 0,
    "fourty": 40,
}
_GROUPED = re.compile(r"(?<=\d)[,.](?=\d{3}(?!\d))")
"""The comma (or, written the European way, the dot) in "10,620"."""
_SHORT = re.compile(r"\s*(\d+)(?:\.(\d{1,3}))?\s*k\s*", re.IGNORECASE)
"""A number written short: "10.6k" is 10,600."""

Piece = int | str
"""One part of a spoken number: a number word's value, a group of digits as written
("620", "06"), or "hundred" or "thousand"."""


def readings(said: str) -> list[int]:
    """The numbers ``said`` could mean, the plain reading first; empty if it holds no
    number. "ten thousand six hundred twenty", "10,620", "10 620" and "ten six twenty"
    all read 10620; "thirty five forty" reads 3540, then 30540."""
    if short := _SHORT.fullmatch(said):
        whole, part = short.group(1), (short.group(2) or "").ljust(3, "0")
        return _kept([int(whole) * 1000 + int(part)])
    pieces = _pieces(said)
    if not pieces or len(pieces) > LONGEST or pieces.count("thousand") > 1:
        return []
    if "thousand" not in pieces:
        return _kept(_below_a_thousand(pieces, 10**7))
    at = pieces.index("thousand")
    thousands = list(_below_a_thousand(pieces[:at], 10**4)) if at else []
    rest = list(_below_a_thousand(pieces[at + 1 :], 1000)) if pieces[at + 1 :] else [0]
    return _kept(t * 1000 + r for t in thousands for r in rest)


def _kept(numbers: Iterator[int] | Sequence[int]) -> list[int]:
    return list(dict.fromkeys(n for n in numbers if 0 < n <= LARGEST))


def _pieces(said: str) -> list[Piece]:
    """The number words and digit groups in ``said``, in order. Any other word is left
    out ("a signature of", "and"), so the brain may pass the player's words whole."""
    pieces: list[Piece] = []
    for token in re.findall(r"[a-z]+|\d+", _GROUPED.sub("", said.lower())):
        if token.isdigit() or token in ("hundred", "thousand"):
            pieces.append(token)
        elif token in _WORDS:
            pieces.append(_WORDS[token])
    return pieces


def _below_a_thousand(pieces: Sequence[Piece], limit: int) -> Iterator[int]:
    """What the pieces on one side of "thousand" could mean, under ``limit``."""
    if "thousand" in pieces or pieces.count("hundred") > 1:
        return
    if "hundred" not in pieces:
        yield from (n for n in _run(pieces) if n < limit)
        return
    at = pieces.index("hundred")
    if not at:  # "hundred" with nothing before it
        return
    tens = list(_run(pieces[at + 1 :])) if pieces[at + 1 :] else [0]
    for hundreds in _run(pieces[:at]):  # "thirty five hundred forty" is 3540
        yield from (hundreds * 100 + t for t in tens if t < 100 and hundreds * 100 + t < limit)


def _run(pieces: Sequence[Piece]) -> Iterator[int]:
    """Number words said one after another, as digits side by side: "ten six twenty"
    is 10, 6, 20, so 10620. "twenty one" is 21 first, then 20 and 1 (201)."""
    for digits in _joined(pieces):
        yield int(digits)


def _joined(pieces: Sequence[Piece]) -> Iterator[str]:
    if not pieces:
        yield ""
        return
    first = pieces[0]
    if isinstance(first, str):  # digits as written
        yield from (first + rest for rest in _joined(pieces[1:]))
        return
    after = pieces[1] if len(pieces) > 1 else None
    if first >= 20 and isinstance(after, int) and 0 < after < 10:
        yield from (str(first + after) + rest for rest in _joined(pieces[2:]))
    yield from (str(first) + rest for rest in _joined(pieces[1:]))


def matches(table: Signatures) -> dict[int, list[tuple[Signature, int]]]:
    """Every total the table makes, with what makes it: one of something up to
    ``table.most`` of it, fewest first."""
    totals: dict[int, list[tuple[Signature, int]]] = {}
    for entry in table.entries:
        for count in range(1, table.most + 1):
            totals.setdefault(entry.base * count, []).append((entry, count))
    for made in totals.values():
        made.sort(key=lambda match: match[1])
    return totals


class ScanSignature:
    """Satisfies ``brain.lookups.Lookup``."""

    instant = True
    """Sums over a table in memory: no "Checking." first."""

    def __init__(self, table: Signatures) -> None:
        self._table = table
        self._totals = matches(table)
        sources = ", ".join(sorted({entry.source for entry in table.entries}))
        self._source = f"Tycho's own table ({sources}; checked in patch {table.patches[-1]})"

    @property
    def name(self) -> str:
        return "scan_signature"

    @property
    def description(self) -> str:
        return DESCRIPTION

    @property
    def input_schema(self) -> Mapping[str, object]:
        return {
            "type": "object",
            "properties": {
                "number": {
                    "type": "string",
                    "description": "The number on the scan, as the player said it.",
                }
            },
            "required": ["number"],
            "additionalProperties": False,
        }

    async def prepare(self) -> None:
        """Nothing to load: the pack's table came with the pack."""

    async def run(self, arguments: Mapping[str, object]) -> LookupResult:
        said = " ".join(str(arguments.get("number", "")).split())
        read = readings(said)
        if not read:
            return _result(
                not_found=f"there's no number in {said!r}",
                next="Ask the player to read the scan's number again.",
            )
        number = next((n for n in read if n in self._totals), read[0])
        made = self._totals.get(number)
        if made is None:
            return _result(
                number=f"{number:,}",
                not_found=(
                    f"nothing in the table makes {number:,}, as 1 to {self._table.most} "
                    "of anything. It may be misheard, or changed in a patch."
                ),
                next=(
                    f"Say {number:,} matches nothing you know and ask them to read it "
                    "again. Don't name a near number's ore."
                ),
            )
        found = [
            {"name": entry.name, "kind": entry.kind, "count": count, "each": entry.base}
            for entry, count in made
        ]
        note = (
            f"{len(found)} things make {number:,}: name each, the scan alone can't tell them apart."
            if len(found) > 1
            else ""
        )
        return _result(
            number=f"{number:,}",
            matches=found,
            note=note,
            say_first=f"{number:,}",
            source=self._source,
        )


def _result(**fields: object) -> LookupResult:
    kept = {key: value for key, value in fields.items() if value != ""}
    return LookupResult(json.dumps(kept, separators=(",", ":")))
