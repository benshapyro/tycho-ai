"""Actions the brain presses only when the player's words single them out (#648).

In play, "switch laser tighten" (speech-to-text's guess at something) pressed Toggle Laser
Beam (High / low), the mining laser's module, and Tycho said "Toggling the laser beam,
high or low." A line in the briefing said to ask about words it can't place, and the
model did, mostly: in a later run it pressed again. The model's pick is untrusted (ADR
14), so for the actions a pack lists as ``named`` in ``safety.toml``, ``unnamed`` checks
the player's own words before anything is pressed:

- a word that's in no offered action's words ("tighten", "try"): Tycho can't tell what
  was meant, so it asks;
- words that another offered action has too ("mining laser" is the laser's fire, its
  type and its module): it asks which;
- no word of the action at all: it asks.

Small words, fillers and plain request words ("switch", "turn") never count as a word
Tycho can't place. A missed press is safer than a wrong one: the player says which.

When Tycho has just asked which one, the answer is read against that question only
(#742): "the module", "fire it" or "the first one" picks one of the choices Tycho named,
not the decoys that "fire" also fits."""

import re
from collections.abc import Collection, Iterable, Mapping, Sequence

from tycho.brain.briefing import SMALL
from tycho.brain.refusals import ACTION_WORDS
from tycho.text import normalize

FILLER = frozenset({"tycho", "hey", "ok", "okay", "so", "um", "uh", "er", "oh", "and", "well"})
"""Words before the ones that say what the player wants (``unasked`` uses them too)."""
SAYS_NOTHING = FILLER | {
    *("yes", "yeah", "yep", "right", "now", "just", "again", "quick", "quickly", "actually"),
    *("mate", "buddy", "man", "dude", "bro", "thanks", "thank", "you", "can", "could", "would"),
    *("will", "i", "we", "lets", "let", "need", "want", "like", "go", "ahead", "do", "that"),
    *("this", "those", "these", "one", "time", "for", "me", "at", "rock", "rocks"),
    *("asteroid", "deposit", "mean", "meant", "said", "option", "choice", "please"),
}
"""Words that say nothing about which action, so never a word Tycho can't place."""
ENDINGS = ("s", "es", "ing", "ed", "d")
"""Word endings dropped to find an action's word: "switching", "beams", "lowered"."""
WHICH_ONE = (
    "Not pressed: the player's words don't say which action they mean. Ask which, in a "
    "few words, and press nothing."
)
"""The result the model gets for an act refused this way."""
ORDINALS = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2, "last": -1}
"""Words that pick a choice by its place in Tycho's question: "the first one"."""
ASKING = frozenset({"which", "what", "whats", "mean", "do", "you", "did", "want"})
"""Words of the question itself, so a part of it with them isn't a choice."""


def unnamed(
    said: str,
    picked: Iterable[str],
    words: Mapping[str, Collection[str]],
    named: Collection[str],
    asked: str = "",
) -> str:
    """``WHICH_ONE`` when ``picked`` holds a ``named`` action that the player's words
    ``said`` don't single out among the offered actions' ``words`` (``spoken``), or "".
    ``asked``: Tycho's last line, when it was a question the words may answer (#742)."""
    listed = [name for name in picked if name in named]
    if not listed:
        return ""
    if "?" in asked:
        chosen = _answer(said, asked, {n: words[n] for n in named if n in words})
        if chosen is not None:
            return "" if listed == [chosen] else WHICH_ONE
    content = [w for w in normalize(said) if w not in SMALL | SAYS_NOTHING]
    everyone = {w for name_words in words.values() for w in name_words}
    if any(w not in ACTION_WORDS and not _has(everyone, w) for w in content):
        return WHICH_ONE  # "switch laser tighten": what's "tighten"?
    for name in listed:
        hits = [w for w in content if _has(words.get(name, ()), w)]
        others = (other for other in words if other != name)
        if not hits or any(all(_has(words[o], w) for w in hits) for o in others):
            return WHICH_ONE  # "the mining laser": its fire, its type or its module?
    return ""


def _has(action_words: Collection[str], word: str) -> bool:
    """Whether ``word``, or it without a common ending, is one of ``action_words``."""
    if word in action_words:
        return True
    stems = (word[: -len(e)] for e in ENDINGS if word.endswith(e) and len(word) - len(e) >= 3)
    return any(stem in action_words or f"{stem}e" in action_words for stem in stems)


def _answer(said: str, asked: str, named: Mapping[str, Collection[str]]) -> str | None:
    """The ``named`` action the answer ``said`` picks among the choices Tycho's question
    ``asked`` named ("fire it", "the module", "the first one"), or None when it can't
    tell, and the usual check decides."""
    choices = _choices(asked.rpartition("?")[0], named)
    if len(choices) < 2:
        return None
    content = [w for w in normalize(said) if w not in SMALL | SAYS_NOTHING]
    places = [ORDINALS[w] for w in content if w in ORDINALS]
    if places:
        if len(set(places)) != 1 or len(content) != 1 or places[0] >= len(choices):
            return None  # "the third one" of two choices: the usual check asks
        return choices[places[0]][0]
    if not content:
        return None
    scores = [
        (sum(w in part or _has(named[name], w) for w in content), name) for name, part in choices
    ]
    if any(not any(w in part or _has(named[n], w) for n, part in choices) for w in content):
        return None  # a word that fits none of the choices: "the tighten"
    best = max(score for score, _ in scores)
    winners = [name for score, name in scores if score == best]
    return winners[0] if best and len(winners) == 1 else None


def _choices(
    question: str, named: Mapping[str, Collection[str]]
) -> Sequence[tuple[str, frozenset[str]]]:
    """The ``named`` actions Tycho's ``question`` offers, in its order, each with the words
    of its part of the question. A part no action's words fit ("or the module") goes to the
    one action no other part fits, if there's exactly one of each."""
    parts = [frozenset(normalize(p)) for p in re.split(r",|;|:|\bor\b|\.", question)]
    parts = [p for p in parts if p]
    found: list[tuple[int, str | None, frozenset[str]]] = []
    for at, part in enumerate(parts):
        fits = {n: sum(_has(w_, w) for w in part) for n, w_ in named.items()}
        best = max(fits.values(), default=0)
        top = [n for n, f in fits.items() if f == best]
        if best and len(top) == 1:
            found.append((at, top[0], part))
        elif not best and not part & ASKING:
            found.append((at, None, part))
    named_here = [n for _, n, _ in found if n is not None]
    if len(set(named_here)) != len(named_here):
        return []  # two parts for one action: can't tell which is which
    left = [n for n in named if n not in named_here]
    blanks = [i for i, (_, n, _) in enumerate(found) if n is None]
    if len(blanks) == 1 and len(left) == 1:
        at, _, part = found[blanks[0]]
        found[blanks[0]] = (at, left[0], part)
    return [(n, part) for _, n, part in found if n is not None]
