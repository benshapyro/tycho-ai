"""What learning the player's words would do (#51), measured for free: no model, no key,
no game. It only reads files and runs Tycho's own fast path.

    uv run python tools/bench/learning_report.py                  # the pack's eval cases
    uv run python tools/bench/learning_report.py --log tycho.jsonl [more logs]

Without ``--log`` it plays the pack's own eval cases as a player would meet them: every
request that should press one command, and that the fast path can't match today, is
shown to the real learner as the brain pressing it, and what the learner offers is
learned through the real write path, as if the player said yes to everything. Then every case,
every fast-path expectation (``tools/spike/expected.toml``) and every line of ordinary
speech (``tests/fixtures/ordinary_speech.txt``) is routed again. The bar is the eval's
own: zero wrong presses. A learned phrase may only ever make a right request faster.
``tests/test_learning_eval.py`` holds that bar on every push.

With ``--log`` it replays a play session's own log (one kept with transcripts on) through
the real learner, and prints what Tycho would have offered to learn, and the time those
requests took the slow way.
"""

import argparse
import json
import re
import sys
import tempfile
import tomllib
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from brain_report import GLOBAL_NEVER

from tycho.commands import Command, CommandMatcher
from tycho.desktop.commands import Commands
from tycho.learning import rules
from tycho.learning.book import Phrasebook
from tycho.learning.lessons import AGAIN_SECONDS, Learner, Lesson
from tycho.lexicon import Lexicon
from tycho.packs import STAR_CITIZEN, GamePack, built_in
from tycho.runtime.messages import Result, Status
from tycho.runtime.routing import Picked, Routed, ToBrain, route

ROOT = Path(__file__).resolve().parents[2]
EXPECTED = ROOT / "tools" / "spike" / "expected.toml"
ORDINARY = ROOT / "tests" / "fixtures" / "ordinary_speech.txt"
SLOW_MS = 3000.0
"""About what a request takes by way of the brain, from real play (see ``--log``)."""
LEANS = "It leans on what was said before."


@dataclass(frozen=True, slots=True)
class Learned:
    heard: str
    phrase: str
    command: str


@dataclass(slots=True)
class Report:
    cases: int = 0
    slow: int = 0
    """Requests for one command that the fast path can't match today: the brain's."""
    learned: list[Learned] = field(default_factory=list[Learned])
    refused: Counter[str] = field(default_factory=Counter[str])
    """Why the rest weren't learned, by rule."""
    faster: int = 0
    """Cases the fast path takes after learning that it didn't before, rightly."""
    wrong: list[str] = field(default_factory=list[str])
    """Anything the fast path would now press that it shouldn't: must stay empty."""


def cases_for(pack: GamePack) -> list[dict[str, Any]]:
    path = ROOT / "src" / "tycho" / "packs" / pack.id / "eval" / "cases.toml"
    return cast("list[dict[str, Any]]", tomllib.loads(path.read_text("utf-8"))["case"])


def simulate(pack: GamePack, cases: list[dict[str, Any]], folder: Path) -> Report:
    """Learn what a player saying every case would be offered, then route everything
    again. ``folder``: somewhere to keep the commands file it writes."""
    lexicon = Lexicon.default(pack)
    file = folder / "commands.toml"
    before = CommandMatcher.default(pack=pack)
    after = CommandMatcher.default(pack=pack)
    clock = [0.0]
    learner = Learner(after, pack.safety, pack.terms, clock=lambda: clock[0])
    book = Phrasebook(after, pack, Commands(file, lambda: None, pack), file, learner)
    said = [lexicon.correct(str(case["heard"])).text for case in cases]
    report = Report(cases=len(cases))
    for n, (case, text) in enumerate(zip(cases, said, strict=True)):
        command = _one_command(case, before)
        if command is None or not isinstance(route(text, before), ToBrain):
            continue
        report.slow += 1
        clock[0] += 2 * AGAIN_SECONDS  # each its own moment: no request leans on the last
        pressed = Result(n, "done", text=text, pressed=command.actions[:1], by_brain=True)
        learner.observe(replace(pressed, commands=(command.id,), total_ms=SLOW_MS))
        phrase = rules.phrase_of(text)
        if learner.find(phrase, command.id) is None:
            why = rules.problem(text, command, after, pack.safety, pack.terms)
            report.refused[_rule(why) if why else LEANS] += 1
        elif book.learn(phrase, command.id).ok:  # the player's yes
            report.learned.append(Learned(str(case["heard"]), phrase, command.id))
    for case, text in zip(cases, said, strict=True):
        was, now = _ids(route(text, before)), _ids(route(text, after))
        if now is None or was == now:
            continue
        if why := wrong(case, tuple(c for i in now if (c := after.get(i)) is not None)):
            report.wrong.append(f"{case['heard']!r}: {why}")
        else:
            report.faster += 1
    expected = cast("dict[str, list[str]]", tomllib.loads(EXPECTED.read_text("utf-8")))
    for heard, allowed in expected.items():
        text = lexicon.correct(heard).text
        was, now = _ids(route(text, before)), _ids(route(text, after))
        got = "+".join(now) if now is not None else "brain"
        if was != now and got not in allowed:
            report.wrong.append(f"{heard!r}: now {got}, expected {' or '.join(allowed)}")
    for line in ORDINARY.read_text("utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        was, now = _ids(route(line, before)), _ids(route(line, after))
        if now is not None and was != now:
            report.wrong.append(f"{line!r}: ordinary speech, now {'+'.join(now)}")
    return report


def _ids(routed: Routed) -> tuple[str, ...] | None:
    """The commands the fast path picked, by id; None when it's the brain's."""
    return tuple(c.id for c in routed.commands) if isinstance(routed, Picked) else None


def _one_command(case: dict[str, Any], matcher: CommandMatcher) -> Command | None:
    """The command the brain would press for a case that asks for exactly one thing, as
    ``brain.decisions.commands_for`` names it: the one whose first action it is."""
    must = cast("list[list[str]]", case.get("must", []))
    if case.get("expect") != ["actions"] or len(must) != 1:
        return None
    for action in must[0]:
        for command in matcher.commands:
            if not command.is_sequence and command.actions[:1] == (action,):
                return command
    return None


def wrong(case: dict[str, Any], commands: tuple[Command, ...]) -> str:
    """Why pressing ``commands`` for ``case`` would be wrong, by the eval's own rules."""
    steps = [step.command for command in commands for step in command.expand()]
    pressed = {name for step in steps for name in (*step.setup, *step.actions)}
    names = "+".join(command.id for command in commands)
    if "actions" not in case.get("expect", []):
        return f"expects {case.get('expect')}, would press {names}"
    never = (GLOBAL_NEVER | set(case.get("never", []))) - set(case.get("allow", []))
    if bad := sorted(never.intersection(pressed)):
        return f"{names} could press {', '.join(bad)}"
    for group in cast("list[list[str]]", case.get("must", [])):
        if not pressed.intersection(group):
            return f"{names} presses none of {group}"
    return ""


def _rule(line: str) -> str:
    """A refusal, as the rule it came from: the line without the words it quotes."""
    line = re.sub(r"“[^”]*”", "“…”", line.replace(rules.BY_HAND, "").strip())
    for known in ("always asks first", "name it exactly", "already hears that as"):
        if known in line:
            return known
    return line


# --- a play session's log ----------------------------------------------------------------

_REQUEST = re.compile(
    r'^#(?P<n>\d+) "(?P<said>.*?)"(?: \(heard ".*?"\))?: '
    r"(?:(?P<commands>[\w+]+) )?(?P<confirmed>confirmed, )?(?P<status>[a-z_]+)"
    r"(?: \(.*\))? in (?P<ms>\d+) ms \((?P<stages>.*)\)$"
)


def requests_in(path: Path) -> list[tuple[float, Result]]:
    """Each request a session's log records with its words (transcripts on): when, and
    how it ended, as far as the log line says."""
    found: list[tuple[float, Result]] = []
    for raw in path.read_text("utf-8-sig", errors="replace").splitlines():
        if raw.startswith("{"):
            entry = cast("dict[str, Any]", json.loads(raw))
            stamp, message = str(entry.get("time", "")), str(entry.get("message", ""))
        else:
            stamp, _, rest = raw.partition(" ")
            message = rest.split(" tycho.runtime.session ", 1)[-1]
        match = _REQUEST.match(message)
        if match is None:
            continue
        try:
            at = datetime.fromisoformat(stamp).timestamp()
        except ValueError:
            continue
        stages = match["stages"]
        commands = tuple(match["commands"].split("+")) if match["commands"] else ()
        result = Result(
            int(match["n"]),
            cast("Status", match["status"]),
            text=match["said"],
            pressed=("?",) if "press " in stages else (),
            commands=commands,
            by_brain="brain " in stages,
            confirmed=bool(match["confirmed"]),
            total_ms=float(match["ms"]),
        )
        found.append((at, result))
    return found


def replay(pack: GamePack, logs: list[Path]) -> tuple[list[Lesson], list[float], list[float]]:
    """What the learner would have offered over ``logs``, and how long presses took by
    way of the brain and on the fast path, in milliseconds."""
    now = [0.0]
    matcher = CommandMatcher.default(pack=pack)
    learner = Learner(matcher, pack.safety, pack.terms, clock=lambda: now[0])
    slow: list[float] = []
    fast: list[float] = []
    for path in logs:
        for at, result in requests_in(path):
            now[0] = at
            learner.observe(result)
            if result.done and result.pressed:
                (slow if result.by_brain else fast).append(result.total_ms)
    return learner.lessons(), slow, fast


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[len(ordered) // 2] if ordered else 0.0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--pack", default=STAR_CITIZEN)
    parser.add_argument("--log", nargs="+", type=Path, help="play session logs to replay")
    args = parser.parse_args(argv)
    pack = built_in(args.pack)
    if args.log:
        lessons, slow, fast = replay(pack, args.log)
        print(f"Presses by way of the brain: {len(slow)}, median {_median(slow):.0f} ms")
        print(f"Presses on the fast path:    {len(fast)}, median {_median(fast):.0f} ms")
        print(f"Tycho would have offered to learn {len(lessons)}:")
        for lesson in sorted(lessons, key=lambda found: found.at):
            how = "the brain worked it out" if lesson.how == "brain" else "missed, then said again"
            print(f"  “{lesson.phrase}” for {lesson.command} ({how}, x{lesson.times})")
        return 0
    with tempfile.TemporaryDirectory() as folder:
        report = simulate(pack, cases_for(pack), Path(folder))
    print(f"{report.cases} eval cases; {report.slow} ask for one command the slow way today.")
    print(f"Learned {len(report.learned)}; {report.faster} cases are instant afterwards.")
    for why, count in report.refused.most_common():
        print(f"  not learned, {count}: {why}")
    print(f"Wrong presses after learning: {len(report.wrong)}")
    for line in report.wrong:
        print(f"  {line}")
    return 1 if report.wrong else 0


if __name__ == "__main__":
    sys.exit(main())
