"""Tycho learns the way the player talks (#51): what may be learned, what it notices,
teaching by voice, and a learned phrase heard at once."""

import dataclasses
import tomllib
from pathlib import Path

import pytest

from tests.fakes.fake_brain import FakeBrain
from tests.fakes.fake_display import FakeDisplay
from tests.fakes.fake_speaker import FakeSpeaker
from tests.test_runtime import (
    MODES,
    Rig,
    _action,  # pyright: ignore[reportPrivateUsage]
    rig,
    run,
)
from tycho import learning
from tycho.brain import Reply, RunActions
from tycho.commands import Command, CommandMatcher, Defer, Match, Step
from tycho.desktop.commands import Commands
from tycho.keybinds import Keybinds
from tycho.learning import rules
from tycho.learning.declined import Declined
from tycho.learning.lessons import AGAIN_SECONDS, OFFER_AT, RECENT_SECONDS, Learner, Lesson
from tycho.learning.teaching import TAKE_BACK, taught
from tycho.packs import STAR_CITIZEN, built_in
from tycho.runtime.messages import LEARN, Result

SC = built_in(STAR_CITIZEN)
BINDS = Keybinds(
    [
        _action("v_toggle_landing_system", "n"),
        _action("v_atc_request", "lalt+n"),
        _action("v_set_mining_mode", "m"),
    ],
    MODES,
)


def _matcher(user_file: Path | None = None) -> CommandMatcher:
    return CommandMatcher.default(user_file, pack=SC)


def _why(phrase: str, command_id: str, matcher: CommandMatcher | None = None) -> str:
    matcher = matcher or _matcher()
    command = matcher.get(command_id)
    assert command is not None
    return rules.problem(phrase, command, matcher, SC.safety, SC.terms)


# --- What may be learned ---------------------------------------------------------------


def test_a_few_plain_words_for_an_ordinary_command_may_be_learned() -> None:
    assert _why("wheels out", "landing_gear_down") == ""
    assert _why("miny mode", "mining_mode") == ""


def test_nothing_is_learned_for_a_command_that_asks_first() -> None:
    assert "always asks first" in _why("punch it chewie", "eject")
    # By what it presses too, as the gate decides it: its own flag isn't needed.
    boom = Command("boom", ("boom",), ("v_self_destruct",))
    sequence = Command("away", ("away",), (), steps=(Step(boom),))
    for command in (boom, sequence):
        matcher = CommandMatcher([boom, sequence])
        why = rules.problem("light the fuse", command, matcher, SC.safety, SC.terms)
        assert "always asks first" in why, command.id


def test_nothing_is_learned_for_travel_or_a_command_the_words_must_name() -> None:
    matcher = _matcher()
    guarded = [
        c
        for c in matcher.commands
        if any(a in SC.safety.travel or a in SC.safety.named for a in c.actions)
    ]
    assert guarded, "the pack lists travel and named actions"
    for command in guarded:
        why = rules.problem("make it so", command, matcher, SC.safety, SC.terms)
        assert "name it exactly" in why or "asks first" in why, command.id


def test_a_word_that_flips_a_command_is_never_learned_for_the_other_way() -> None:
    assert "“up”" in _why("wheels up", "landing_gear_down")
    assert "“off”" in _why("kill it off", "lights_on")
    assert _why("wheels down", "landing_gear_down") == ""  # its own direction is fine


def test_what_the_fast_path_already_hears_isnt_learned_again() -> None:
    assert _why("landing gear down", "landing_gear_down") == "Tycho already knows that one."
    assert "already hears that as" in _why("request landing", "scan_mode")


def test_a_phrase_one_slip_from_another_commands_isnt_learned() -> None:
    """Near enough for a fuzzy match to cross over (the pack's own rule for built-ins)."""
    one = Command("pods", ("cycle the pods",), ("a",))
    other = Command("scan", ("ping",), ("b",))
    matcher = CommandMatcher([one, other])
    assert isinstance(matcher.match("cicle the bods"), Defer)  # not heard as pods today
    why = rules.problem("cicle the bods", other, matcher, SC.safety, SC.terms)
    assert why == "It's too close to “cycle the pods”, which does something else."


@pytest.mark.parametrize(
    ("phrase", "part"),
    [
        ("go", "too short"),
        ("one two three four five six", "too long"),
        ("make sure the gear is down", "too long"),  # a sentence is the brain's, each time
        ("switch to", "trails off"),
        ("gear and lights", "split a request"),
        ("dont wait", "think first"),
        ("confirm", "own words"),
        ("learn that", "own words"),
        ("say that again", "own words"),
    ],
)
def test_a_phrase_that_could_never_match_isnt_learned(phrase: str, part: str) -> None:
    assert part in _why(phrase, "landing_gear_down")


def test_news_and_questions_arent_learned() -> None:
    """Judged on the words as they were heard: the fast path defers these (``route``),
    so a learned one would never be heard anyway."""
    assert "news or a question" in _why("gear's stuck", "landing_gear_down")
    assert "news or a question" in _why("We're landing, wheels out", "landing_gear_down")
    assert "news or a question" in _why("wheels out?", "landing_gear_down")


def test_filler_and_case_dont_count_against_a_phrase() -> None:
    assert _why("Okay, wheels out please.", "landing_gear_down") == ""
    assert rules.phrase_of("Okay, wheels out please.") == "wheels out"


# --- What Tycho notices ----------------------------------------------------------------


@dataclasses.dataclass
class Watch:
    learner: Learner
    offered: list[Lesson]
    now: list[float]
    declined: Declined

    def at(self, seconds: float) -> None:
        self.now[0] = seconds


def _watch(matcher: CommandMatcher | None = None, declined: Declined | None = None) -> Watch:
    now, offered = [0.0], list[Lesson]()
    declined = declined or Declined(None)
    learner = Learner(
        matcher or _matcher(),
        SC.safety,
        SC.terms,
        declined,
        clock=lambda: now[0],
        offer=offered.append,
    )
    return Watch(learner, offered, now, declined)


def _brain(text: str, command: str, **changes: object) -> Result:
    result = Result(
        1, "done", text, text, ("v_x",), commands=(command,), by_brain=True, total_ms=2225.0
    )
    return dataclasses.replace(result, **changes)  # type: ignore[arg-type]


def _fast(text: str, command: str) -> Result:
    return Result(1, "done", text, text, ("v_x",), commands=(command,), total_ms=240.0)


def test_words_the_brain_resolves_to_one_command_become_a_lesson() -> None:
    w = _watch()
    w.learner.observe(_brain("Okay, miny mode please.", "mining_mode"))
    [lesson] = w.learner.lessons()
    assert (lesson.phrase, lesson.command, lesson.how, lesson.times) == (
        "miny mode",
        "mining_mode",
        "brain",
        1,
    )
    assert lesson.name == "mining mode"
    assert w.offered == []  # once could be chance


@pytest.mark.parametrize("said", ["Do it.", "That one too", "same again", "yes, go on"])
def test_words_that_lean_on_what_was_said_before_arent_noticed(said: str) -> None:
    """The brain read them with the talk so far in mind: next time they mean something
    else. The rule book still lets the player teach "dig it" themselves."""
    w = _watch()
    w.learner.observe(_brain(said, "mining_mode"))
    assert w.learner.lessons() == []
    assert _why("dig it", "mining_mode") == ""


def test_news_the_brain_acted_on_isnt_noticed() -> None:
    """ "They're shooting at us, flares": right to press this once, wrong to make instant."""
    w = _watch()
    w.learner.observe(_brain("We're landing, wheels out", "landing_gear_down"))
    w.learner.observe(_brain("Wheels out?", "landing_gear_down"))
    assert w.learner.lessons() == []


def test_a_lesson_is_offered_once_the_second_time_it_happens() -> None:
    w = _watch()
    for second in range(4):
        w.at(second * 100.0)
        w.learner.observe(_brain("Miny mode.", "mining_mode"))
    assert [lesson.times for lesson in w.offered] == [OFFER_AT]
    assert w.offered[0].offer == "“miny mode” took 2.2 s. Say “learn that” to make it instant."
    assert w.learner.lessons()[0].times == 4


@pytest.mark.parametrize(
    "changes",
    [
        {"confirmed": True},
        {"toggled": True},
        {"tried": True},
        {"status": "refused"},
        {"pressed": ()},
        {"commands": ("mining_mode", "scan_mode")},
        {"commands": ("v_some_bare_action",)},
        {"commands": ("eject",)},
    ],
)
def test_nothing_is_learned_from_a_request_that_wasnt_one_plain_press(
    changes: dict[str, object],
) -> None:
    w = _watch()
    w.learner.observe(_brain("Miny mode.", "mining_mode", **changes))
    assert w.learner.lessons() == []


def test_a_press_taken_back_straight_after_teaches_nothing() -> None:
    w = _watch()
    w.learner.observe(_brain("Miny mode.", "mining_mode"))
    w.at(5.0)
    w.learner.observe(Result(2, "replied", text="No, wrong one.", by_brain=True, say="Sorry."))
    assert w.learner.lessons() == []
    w.at(50.0)
    w.learner.observe(_brain("Miny mode.", "mining_mode"))
    assert w.learner.lessons() == []  # not this session


def test_the_same_words_for_two_commands_teach_neither() -> None:
    w = _watch()
    w.learner.observe(_brain("Go time.", "mining_mode"))
    w.at(100.0)
    w.learner.observe(_brain("Go time.", "scan_mode"))
    w.at(200.0)
    w.learner.observe(_brain("Go time.", "scan_mode"))
    assert w.learner.lessons() == []


def test_a_miss_said_again_in_a_way_that_worked_becomes_a_lesson() -> None:
    w = _watch()
    w.learner.observe(
        Result(1, "replied", text="Binding mode.", by_brain=True, say="Which?", total_ms=2448.0)
    )
    w.at(3.0)
    w.learner.observe(_fast("Mining mode.", "mining_mode"))
    [lesson] = w.learner.lessons()
    assert (lesson.phrase, lesson.command, lesson.how) == (
        "binding mode",
        "mining_mode",
        "rephrase",
    )
    assert lesson.offer == "Did “binding mode” mean mining mode? Say “learn that” and it will."


def test_without_a_brain_a_miss_said_again_teaches_too() -> None:
    w = _watch()
    w.learner.observe(Result(1, "not_understood", text="Cross landing", detail="no_match"))
    w.at(4.0)
    w.learner.observe(_fast("Request landing.", "request_landing"))
    assert [(x.phrase, x.command) for x in w.learner.lessons()] == [
        ("cross landing", "request_landing")
    ]


def test_a_miss_teaches_nothing_when_what_follows_is_late_or_unrelated() -> None:
    w = _watch()
    w.learner.observe(Result(1, "not_understood", text="Binding mode"))
    w.at(AGAIN_SECONDS + 1)
    w.learner.observe(_fast("Mining mode.", "mining_mode"))
    w.at(100.0)
    w.learner.observe(Result(2, "not_understood", text="Purple monkey"))
    w.at(102.0)
    w.learner.observe(_fast("Request landing.", "request_landing"))
    assert w.learner.lessons() == []


def test_an_answered_question_is_no_miss() -> None:
    w = _watch()
    question = Result(1, "replied", text="Mining mode?", by_brain=True, say="It's off.")
    looked_up = Result(
        2, "replied", text="Mining mods", by_brain=True, say="Three.", looked_up=("items",)
    )
    for seconds, result in ((0.0, question), (30.0, looked_up)):
        w.at(seconds)
        w.learner.observe(result)
        w.at(seconds + 2)
        w.learner.observe(_fast("Mining mode.", "mining_mode"))
    assert w.learner.lessons() == []


def test_not_this_is_kept_and_never_offered_again(tmp_path: Path) -> None:
    file = tmp_path / "learning.toml"
    w = _watch(declined=Declined(file))
    w.learner.observe(_brain("Miny mode.", "mining_mode"))
    w.learner.decline("miny mode", "mining_mode")
    assert w.learner.lessons() == []
    assert tomllib.loads(file.read_text("utf-8"))["declined"] == [
        {"phrase": "miny mode", "command": "mining_mode"}
    ]
    again = _watch(declined=Declined(file))  # the next time Tycho starts
    again.learner.observe(_brain("Miny mode.", "mining_mode"))
    again.learner.observe(_brain("Miny mode.", "scan_mode"))  # only that pairing is declined
    assert [(x.phrase, x.command) for x in again.learner.lessons()] == [("miny mode", "scan_mode")]


def test_a_declined_file_that_cant_be_read_is_taken_as_empty(tmp_path: Path) -> None:
    file = tmp_path / "learning.toml"
    file.write_text("declined = [[[", "utf-8")
    assert not Declined(file).has("miny mode", "mining_mode")
    file.write_text('declined = "all of them"\n[[other]]\nx = 1\n', "utf-8")
    assert not Declined(file).has("miny mode", "mining_mode")


def test_learn_that_means_the_newest_lesson_while_its_recent() -> None:
    w = _watch()
    w.learner.observe(_brain("Miny mode.", "mining_mode"))
    w.at(10.0)
    w.learner.observe(_brain("Scanny mode.", "scan_mode"))
    latest = w.learner.latest()
    assert latest is not None
    assert latest.phrase == "scanny mode"
    w.at(10.0 + RECENT_SECONDS + 1)
    assert w.learner.latest() is None


# --- Teaching by voice, and hearing it at once -----------------------------------------


@pytest.mark.parametrize(
    ("said", "phrase", "command"),
    [
        ("When I say wheels out, gear down.", "wheels out", "landing_gear_down"),
        ("when i say wheels out gear down", "wheels out", "landing_gear_down"),
        ("Tycho, when I say go dark, do lights off", "go dark", "lights_off"),
        ("Wheels out means gear down.", "wheels out", "landing_gear_down"),
        ("When I say miny mode, I mean mining mode.", "miny mode", "mining_mode"),
        ("If I say dig time, then mining mode please", "dig time", "mining_mode"),
    ],
)
def test_teaching_names_a_new_phrase_and_a_command_tycho_knows(
    said: str, phrase: str, command: str
) -> None:
    found = taught(said, _matcher())
    assert isinstance(found, tuple)
    assert (rules.phrase_of(found[0]), found[1].id) == (phrase, command)


@pytest.mark.parametrize(
    "said",
    [
        "That means gear down.",
        "which means lights off",
        "it means landing gear down",
        "I think that one means gear down",
        "wheels out means gear dawn",  # no opener, so the command must be said exactly
    ],
)
def test_talk_about_a_command_with_means_in_it_isnt_teaching(said: str) -> None:
    """Review of #770: "that means gear down" taught a lone "that" to lower the gear.
    With no opener to mark it, this is the brain's to read."""
    assert taught(said, _matcher()) is None


def test_a_phrase_of_pointing_words_alone_isnt_taught() -> None:
    assert taught("When I say that, gear down.", _matcher()) == "I didn't catch the words to learn."
    found = taught("When I say dig it, mining mode.", _matcher())  # a phrase with one is fine
    assert isinstance(found, tuple)
    assert rules.phrase_of(found[0]) == "dig it"


def test_teaching_that_names_no_command_says_so_and_ordinary_talk_isnt_teaching() -> None:
    matcher = _matcher()
    assert taught("When I say banana, fly me to the moon", matcher) == (
        "I didn't catch which command that is."
    )
    for said in ("landing gear", "this means war", "what does SCM mean", "when do I say go"):
        assert taught(said, matcher) is None, said


@dataclasses.dataclass
class School:
    learning: learning.Learning
    matcher: CommandMatcher
    file: Path
    display: FakeDisplay

    def heard(self, text: str, trying: bool = False) -> Result | None:
        from tycho.runtime.messages import Progress, Trace

        aside = self.learning.teacher.heard(text, trying)
        return None if aside is None else aside.result(Progress(), 1, Trace(), text, text)

    def phrases(self) -> dict[str, list[str]]:
        if not self.file.exists():
            return {}
        data = tomllib.loads(self.file.read_text("utf-8"))
        return {p["command"]: p["say"] for p in data.get("phrases", [])}


def _school(tmp_path: Path, *, spoken: bool = True) -> School:
    file = tmp_path / "commands.toml"
    matcher, display = _matcher(file), FakeDisplay()
    editor = Commands(file, lambda: None, SC)
    made = learning.start(
        matcher, SC, editor, file, tmp_path / "learning.toml", display=display, spoken=spoken
    )
    assert made is not None
    return School(made, matcher, file, display)


def test_a_taught_phrase_is_saved_and_heard_at_once(tmp_path: Path) -> None:
    s = _school(tmp_path)
    assert isinstance(s.matcher.match("wheels out"), Defer)
    result = s.heard("When I say wheels out, gear down.")
    assert result is not None
    assert (result.status, result.commands, result.pressed) == ("done", (LEARN,), ())
    assert result.say == f"Learned. Wheels out now means lower the landing gear. {TAKE_BACK}"
    assert "wheels out" not in result.detail  # the log keeps no words
    assert s.phrases() == {"landing_gear_down": ["wheels out"]}
    heard = s.matcher.match("wheels out")  # the very matcher the session holds
    assert isinstance(heard, Match)
    assert [c.id for c in heard.commands] == ["landing_gear_down"]
    again = s.heard("when I say dig time, mining mode")
    assert again is not None
    assert again.say == "Learned. Dig time now means mining mode."  # the undo hint only once


def test_unlearn_that_takes_the_last_phrase_back(tmp_path: Path) -> None:
    s = _school(tmp_path)
    s.heard("When I say wheels out, gear down.")
    result = s.heard("Unlearn that.")
    assert result is not None
    assert (result.status, result.say) == ("done", "Forgotten. Wheels out is no longer a command.")
    assert s.phrases() == {"landing_gear_down": []}
    assert isinstance(s.matcher.match("wheels out"), Defer)
    nothing = s.heard("unlearn that")
    assert nothing is not None
    assert (nothing.status, nothing.say) == ("replied", "I haven't learned anything to take back.")


def test_learn_that_says_yes_to_what_tycho_just_noticed(tmp_path: Path) -> None:
    s = _school(tmp_path)
    empty = s.heard("Learn that.")
    assert empty is not None
    assert empty.status == "replied"
    assert empty.say.startswith("There's nothing new to learn just now. To teach me, say: ")
    s.learning.learner.observe(_brain("Miny mode.", "mining_mode"))
    result = s.heard("Learn that.")
    assert result is not None
    assert result.say.startswith("Learned. Miny mode now means mining mode.")
    assert s.phrases() == {"mining_mode": ["miny mode"]}
    assert s.learning.learner.lessons() == []  # nothing left to offer


def test_teaching_refuses_what_the_rules_refuse_and_changes_nothing(tmp_path: Path) -> None:
    s = _school(tmp_path)
    for said, part in (
        ("When I say punch out, eject.", "always asks first"),
        ("When I say wheels up, gear down.", "“up” can change what a command means"),
        ("When I say request landing, scan mode.", "already hears that as request landing"),
    ):
        result = s.heard(said)
        assert result is not None, said
        assert result.status == "replied"
        assert result.say.startswith("I can't learn that. ")
        assert part in result.say
    assert not s.file.exists()


def test_nothing_is_taught_during_try_it(tmp_path: Path) -> None:
    s = _school(tmp_path)
    assert s.heard("When I say wheels out, gear down.", trying=True) is None
    assert s.heard("learn that", trying=True) is None
    assert not s.file.exists()


def test_the_offer_goes_on_the_tile_once_and_a_silent_tycho_shows_its_line(
    tmp_path: Path,
) -> None:
    s = _school(tmp_path, spoken=False)
    for _ in range(3):
        s.learning.learner.observe(_brain("Miny mode.", "mining_mode"))
    assert [card.body for card in s.display.shown] == [
        ("“miny mode” took 2.2 s. Say “learn that” to make it instant.",)
    ]
    s.heard("learn that")
    assert s.display.shown[-1].body[0].startswith("Learned. Miny mode now means mining mode.")


def test_a_game_tycho_presses_nothing_in_has_nothing_to_learn(tmp_path: Path) -> None:
    from tycho.packs import as_run

    off = as_run(SC, key_actions=False)
    file = tmp_path / "commands.toml"
    assert learning.start(_matcher(), off, Commands(file, lambda: None, off), file, None) is None


def test_the_learning_words_cant_be_given_to_a_command(tmp_path: Path) -> None:
    commands = Commands(tmp_path / "commands.toml", lambda: None, SC)
    for words in ("learn that", "unlearn that"):
        refused = commands.add_phrase("landing_gear_down", words)
        assert refused["ok"] is False
        assert "teaching Tycho your words" in str(refused["problem"])


# --- The whole loop --------------------------------------------------------------------


def _playing(tmp_path: Path, *lines: str, brain: FakeBrain | None, speaker: FakeSpeaker) -> Rig:
    s = _school(tmp_path)
    return rig(
        *lines,
        keybinds=BINDS,
        brain=brain,
        speaker=speaker,
        matcher=s.matcher,
        teacher=s.learning.teacher,
        watch=s.learning.learner.observe,
    )


def test_words_the_brain_had_to_work_out_are_instant_after_learn_that(tmp_path: Path) -> None:
    brain = FakeBrain(RunActions(("v_set_mining_mode",), say="Mining mode."))
    speaker = FakeSpeaker()

    async def scenario() -> Rig:
        r = _playing(tmp_path, "miny mode", "learn that", "miny mode", brain=brain, speaker=speaker)
        for _ in range(3):
            r.say()
            await r.session.idle()
        await r.session.close()
        return r

    r = run(scenario)
    slow, learned, fast = r.results
    assert (slow.by_brain, slow.commands, slow.status) == (True, ("mining_mode",), "done")
    assert (learned.commands, learned.status, learned.pressed) == ((LEARN,), "done", ())
    assert (fast.by_brain, fast.commands, fast.status) == (False, ("mining_mode",), "done")
    assert len(brain.asked) == 1  # the second "miny mode" never reached the brain
    assert "brain" not in fast.timings
    assert any(
        line.startswith("Learned. Miny mode now means mining mode.") for line in speaker.spoken
    )
    assert [entry["commands"] for entry in r.actions.entries] == [
        ["mining_mode"],
        [LEARN],
        ["mining_mode"],
    ]


def test_teaching_by_voice_needs_no_brain_and_presses_nothing(tmp_path: Path) -> None:
    speaker = FakeSpeaker()

    async def scenario() -> Rig:
        r = _playing(
            tmp_path,
            "When I say wheels out, landing gear.",
            "wheels out",
            brain=None,
            speaker=speaker,
        )
        r.say()
        await r.session.idle()
        assert r.pressed() == []  # teaching pressed nothing
        r.say()
        await r.session.idle()
        await r.session.close()
        return r

    r = run(scenario)
    taught_, pressed = r.results
    assert (taught_.commands, taught_.status) == ((LEARN,), "done")
    assert (pressed.commands, pressed.status) == (("landing_gear",), "done")
    assert pressed.pressed == ("v_toggle_landing_system",)
    assert r.feedback.played[0] == "done" or speaker.spoken  # it answered, one way or the other


def test_what_tycho_says_about_learning_isnt_part_of_the_talk(tmp_path: Path) -> None:
    """The brain's next request doesn't get "couldn't: done" for a phrase it never saw."""
    brain = FakeBrain(Reply("Hello."))

    async def scenario() -> Rig:
        r = _playing(
            tmp_path,
            "When I say wheels out, landing gear.",
            "hello there",
            brain=brain,
            speaker=FakeSpeaker(),
        )
        for _ in range(2):
            r.say()
            await r.session.idle()
        await r.session.close()
        return r

    run(scenario)
    assert brain.asked[0].recent == ()
