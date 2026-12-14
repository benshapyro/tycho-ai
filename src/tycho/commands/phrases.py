"""The words that shape a command phrase (out of ``matcher.py``, ADR 19): filler that's
dropped, joiners that split a chain, negations that always defer, and the words whose
difference flips or redirects a command.

The fast path matches with them, the commands file is checked with them, and so is a
phrase Tycho offers to learn (``tycho.learning``): one rule book for all three.
"""

LEADING_FILLER = (
    ("okay",),
    ("ok",),
    ("hey",),
    ("tycho",),
    ("please",),
    ("can", "you"),
    ("could", "you"),
    ("would", "you"),
    ("go", "ahead", "and"),
    ("lets",),
    ("let", "us"),
    ("and",),
    ("then",),
)
TRAILING_FILLER = (("please",), ("now",), ("thanks",), ("thank", "you"))
JOINERS = frozenset({"and", "then"})
# Any of these anywhere means "not the fast path": "don't target the nearest hostile"
# must never match "target the nearest hostile". (normalize() turns "don't" into "dont".)
NEGATIONS = frozenset(
    {
        *("dont", "not", "no", "never", "nope", "cant", "wont", "shouldnt"),
        *("stop", "cancel", "abort", "belay", "wait", "hold", "undo", "nevermind"),
    }
)
# Words whose difference flips or redirects a command. A fuzzy match must agree on all of them.
MEANING_WORDS = frozenset(
    {
        *("on", "off", "up", "down", "open", "close", "shut", "lock", "unlock"),
        "closed",  # "closed doors" is close doors misheard (#358), and must say so
        *("enter", "exit"),  # in or out of a remote turret (#356)
        *("raise", "lower", "drop", "deploy", "retract"),
        *("front", "forward", "back", "rear", "left", "right", "top", "bottom"),
        *("engines", "engine", "thrusters", "shields", "shield", "weapons", "weapon", "guns"),
        *("max", "maximum", "full", "more", "reset", "next", "nearest", "closest"),
        *("min", "minimum", "less", "least"),
        *("enable", "disable", "engage", "disengage", "activate", "deactivate"),
        *("coupled", "decoupled", "couple", "decouple", "recouple"),
        *("1", "2", "3", "4", "5", "one", "two", "three", "four", "five"),
        *("first", "second", "third", "fourth", "fifth"),
        "loading",  # cargo loading is not landing
    }
)


def phrase_problem(words: tuple[str, ...]) -> str | None:
    """Why a command phrase could never be matched, or None if it's fine."""
    if not words:
        return "it's empty"
    if JOINERS.intersection(words):
        return 'it contains "and" or "then", which split a request into parts'
    if NEGATIONS.intersection(words):
        return "it contains a negation, which always defers"
    if strip_filler(list(words)) != words:
        return "it starts or ends with a filler word, which is stripped"
    return None


def strip_filler(words: list[str]) -> tuple[str, ...]:
    changed = True
    while changed and words:
        changed = False
        for filler in LEADING_FILLER:
            if tuple(words[: len(filler)]) == filler:
                words, changed = words[len(filler) :], True
        for filler in TRAILING_FILLER:
            if len(words) > len(filler) and tuple(words[-len(filler) :]) == filler:
                words, changed = words[: -len(filler)], True
    return tuple(words)


def split(words: tuple[str, ...]) -> list[tuple[str, ...]]:
    """Split a chain on "and"/"then". A joiner at the start or end isn't a split."""
    parts: list[tuple[str, ...]] = []
    current: list[str] = []
    for word in words:
        if word in JOINERS and current:
            parts.append(strip_filler(current))
            current = []
        else:
            current.append(word)
    if current:
        parts.append(strip_filler(current))
    return [p for p in parts if p]
