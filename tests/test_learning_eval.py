"""The bar learning is held to (#51), free and on every push: a player who says yes to
everything Tycho offers gets no new wrong press (``tools/bench/learning_report.py``)."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest

from tycho.commands import CommandMatcher
from tycho.packs import STAR_CITIZEN, built_in
from tycho.runtime.routing import Picked, route

SC = built_in(STAR_CITIZEN)
ROOT = Path(__file__).resolve().parent.parent


def _tool() -> ModuleType:
    name = "learning_report_under_test"
    if name in sys.modules:
        return sys.modules[name]
    path = ROOT / "tools" / "bench" / "learning_report.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    bench = str(path.parent)
    if bench not in sys.path:
        sys.path.insert(0, bench)  # it imports brain_report from beside it, as a script does
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[name]
        raise
    return module


def test_saying_yes_to_every_offer_brings_no_wrong_press(tmp_path: Path) -> None:
    """Every eval case, every fast-path expectation and every line of ordinary speech,
    routed again after learning all that the pack's own cases would teach."""
    tool = _tool()
    report = tool.simulate(SC, tool.cases_for(SC), tmp_path)
    assert report.wrong == []
    assert report.slow >= 20, "the cases still hold requests the fast path can't match"
    assert len(report.learned) >= 5, "and some of them can be learned"
    assert report.faster == len(report.learned)  # each learned phrase is now instant
    assert sum(report.refused.values()) + len(report.learned) == report.slow


def test_what_the_cases_teach_is_phrases_not_sentences(tmp_path: Path) -> None:
    """The trick cases are sentences the brain is right to act on ("like I said, lower
    the gear", "they're shooting at us, flares"): right once, never made instant."""
    tool = _tool()
    cases = tool.cases_for(SC)
    learned = {found.phrase for found in tool.simulate(SC, cases, tmp_path).learned}
    assert {"pop some noise", "fly ready", "switch to vtol"} <= learned
    for sentence in (
        "like i said lower the gear",
        "they are shooting at us flares",
        "we are landing gear down",
        "make sure the gear is down",
        "what are you waiting for do it",
        "switch to",
    ):
        assert sentence not in learned
    assert all(len(phrase.split()) <= 5 for phrase in learned)


def test_the_wrong_list_catches_a_bad_lesson(tmp_path: Path) -> None:
    """The check has teeth: a phrase learned for the wrong command shows up as wrong."""
    tool = _tool()
    file = tmp_path / "commands.toml"
    file.write_text('[[phrases]]\ncommand = "lights_off"\nsay = ["pop some noise"]\n', "utf-8")
    picked = route("pop some noise", CommandMatcher.default(file, pack=SC))
    assert isinstance(picked, Picked)
    case = next(c for c in tool.cases_for(SC) if str(c["heard"]).lower() == "pop some noise")
    assert "presses none of" in tool.wrong(case, picked.commands)


STAMP = "2026-11-27T09:1{}.000-08:00 INFO tycho.runtime.session "
LOG = (
    STAMP.format("4:01") + '#1 "Binding mode.": not_understood in 310 ms (tail 1, transcribe 250)',
    STAMP.format("4:06")
    + '#2 "Mining mode.": mining_mode done in 245 ms (key down at 182, press 88)',
    STAMP.format("4:06") + "Tycho: Mining mode.",
    STAMP.format("5:10") + '#3 "Miny mode.": mining_mode done in 2777 ms (brain 2183, press 88)',
    STAMP.format("6:00") + '#4 "What\'s my fuel?": replied in 1900 ms (transcribe 151, brain 1700)',
)
"""A session's log lines, as Tycho writes them with transcripts on."""


def test_a_play_log_is_replayed_through_the_real_learner(tmp_path: Path) -> None:
    tool = _tool()
    log = tmp_path / "tycho.log"
    log.write_text(chr(0xFEFF) + "\n".join(LOG), "utf-8")  # the mark Windows puts first
    requests = cast("list[tuple[float, Any]]", tool.requests_in(log))
    assert [r.text for _, r in requests] == [
        "Binding mode.",
        "Mining mode.",
        "Miny mode.",
        "What's my fuel?",
    ]
    assert [r.by_brain for _, r in requests] == [False, False, True, True]
    lessons, slow, fast = tool.replay(SC, [log])
    assert {(lesson.phrase, lesson.command, lesson.how) for lesson in lessons} == {
        ("binding mode", "mining_mode", "rephrase"),
        ("miny mode", "mining_mode", "brain"),
    }
    assert (slow, fast) == ([2777.0], [245.0])


def test_the_report_runs_and_says_zero(capsys: pytest.CaptureFixture[str]) -> None:
    assert _tool().main([]) == 0
    assert "Wrong presses after learning: 0" in capsys.readouterr().out
