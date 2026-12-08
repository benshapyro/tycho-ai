import pytest

from tycho.commands import Command, CommandMatcher, Defer, Match, resolve
from tycho.keybinds import Action, Keybinds, KeyInput
from tycho.packs import STAR_CITIZEN, built_in

SC = built_in(STAR_CITIZEN)

MATCHER = CommandMatcher.default(pack=SC)


def _ids(text: str) -> str:
    result = MATCHER.match(text)
    return "brain" if isinstance(result, Defer) else "+".join(c.id for c in result.commands)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Wordings that aren't in commands.toml, but should still work.
        ("Okay, lights off please.", "lights_off"),
        ("could you close the doors", "doors_close"),
        ("Shields the front.", "shields_front"),
        ("hey tycho gear down", "landing_gear_down"),
        ("Lower the landing gear now.", "landing_gear_down"),
        ("open the doors then lights on", "doors_open+lights_on"),
        ("flight ready and request landing", "flight_ready+request_landing"),
        ("unlock the target", "target_unlock"),
        ("Space mode.", "scm_mode"),
        ("get us clearance to leave", "request_departure"),
        ("target whoever's shooting at us", "target_attacker"),
        ("Full throttle!", "throttle_max"),
        ("cut the throttle", "throttle_min"),
        ("Enter the remote turret two.", "remote_turret_2"),  # #356
        ("leave the remote turrets", "remote_turret_exit"),
        ("Shut all the doors, please.", "doors_close"),  # #567
        ("Third person, please.", "third_person"),  # #744
        ("Third person view, please.", "third_person"),
    ],
)
def test_matches_unseen_wordings(text: str, expected: str) -> None:
    assert _ids(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "get us ready to leave and call the tower",  # one part isn't a known command
        "do that again",
        "lights of",  # a mishearing that could mean on or off
        "what's the nearest refinery",
        "set a route to microTech",
        "",
    ],
)
def test_defers_what_it_cannot_be_sure_of(text: str) -> None:
    assert _ids(text) == "brain"


@pytest.mark.parametrize(
    ("text", "never"),
    [
        ("lights off", "lights_on"),
        ("shields to back", "shields_front"),
        ("gear up", "landing_gear_down"),
        ("power off", "power_on"),
        ("lock the doors", "doors_unlock"),
        ("unlock target", "doors_unlock"),
        ("unlock the doors", "target_unlock"),
        ("full throttle", "throttle_min"),
        ("max throttle", "throttle_min"),
        ("cut throttle", "throttle_max"),
        ("min throttle", "throttle_max"),
        ("space mode", "nav_mode"),
        ("engines off", "engines_on"),
        ("lock gimbals", "gimbals_unlock"),
        ("unlock gimbals", "gimbals_lock"),
        ("gimbal lock", "gimbals_toggle"),  # a toggle could unlock them
        ("closed doors", "doors_open"),
        ("enter remote turret", "remote_turret_exit"),
        ("exit remote turret", "remote_turret_1"),
        ("enter remote turret three", "remote_turret_2"),
    ],
)
def test_never_flips_meaning(text: str, never: str) -> None:
    assert never not in _ids(text).split("+")


@pytest.mark.parametrize(
    "text",
    [
        "don't target the nearest hostile",
        "dont request landing permission",
        "do not open the doors",
        "no, lights on",
        "never mind, gear down",
        "cancel landing gear",
        "stop, eject",
    ],
)
def test_negations_always_defer(text: str) -> None:
    result = MATCHER.match(text)
    assert isinstance(result, Defer)
    assert result.reason == "negation"


def test_a_close_runner_up_below_the_threshold_still_makes_it_ambiguous() -> None:
    matcher = CommandMatcher(
        [
            Command("a", ("open hangar alpha",), ("x",)),
            Command("b", ("open hangar beta",), ("y",)),
        ],
        threshold=0.85,
        margin=0.3,
    )
    # "alphb" scores 0.93 against alpha and 0.67 against beta: beta is below the
    # threshold, but within the margin, so the winner isn't trusted.
    result = matcher.match("open hangar alphb")
    assert isinstance(result, Defer)
    assert result.reason == "ambiguous"


def test_a_runner_up_outside_the_margin_does_not_block_the_winner() -> None:
    matcher = CommandMatcher(
        [
            Command("a", ("open hangar alpha",), ("x",)),
            Command("b", ("open hangar beta",), ("y",)),
        ],
        threshold=0.85,
        margin=0.2,
    )
    result = matcher.match("open hangar alphb")
    assert isinstance(result, Match)
    assert result.commands[0].id == "a"


@pytest.mark.parametrize(
    "phrase",
    ["gear and lights", "please gear down", "gear down now", "don't eject", ""],
)
def test_phrases_that_could_never_match_are_rejected(phrase: str) -> None:
    with pytest.raises(ValueError, match="can never match"):
        CommandMatcher([Command("x", (phrase,), ("a",))])


def test_near_misses_with_opposite_words_do_not_match() -> None:
    matcher = CommandMatcher([Command("on", ("lights on",), ("v_lights_on",))])
    assert isinstance(matcher.match("lights off"), Defer)


def test_ambiguous_near_matches_are_deferred() -> None:
    matcher = CommandMatcher(
        [
            Command("a", ("open hangar alpha",), ("x",)),
            Command("b", ("open hangar alphb",), ("y",)),
        ]
    )
    result = matcher.match("open hangar alphc")
    assert isinstance(result, Defer)
    assert result.reason == "ambiguous"


def test_duplicate_phrases_are_rejected() -> None:
    with pytest.raises(ValueError, match="both"):
        CommandMatcher([Command("a", ("gear",), ("x",)), Command("b", ("Gear!",), ("y",))])


def test_eject_needs_confirmation() -> None:
    result = MATCHER.match("eject")
    assert isinstance(result, Match)
    assert result.commands[0].confirm


def test_every_command_action_name_is_plausible() -> None:
    for command in MATCHER.commands:
        assert bool(command.actions) != command.is_sequence, command.id
        assert all(a == a.strip() and " " not in a for a in command.actions), command.id


def _action(name: str, key: str | None) -> Action:
    inputs = () if key is None else (KeyInput(key),)
    return Action(name=name, actionmap="m", label=name, inputs=inputs)


def test_resolve_prefers_the_specific_action() -> None:
    command = Command("doors_open", ("open the doors",), ("v_open_all_doors", "v_toggle_all_doors"))
    keybinds = Keybinds([_action("v_open_all_doors", "o"), _action("v_toggle_all_doors", "t")])
    resolved = resolve(command, keybinds)
    assert resolved.action is not None
    assert resolved.action.name == "v_open_all_doors"
    assert not resolved.fallback


def test_resolve_falls_back_to_the_toggle_and_says_so() -> None:
    command = Command("doors_open", ("open the doors",), ("v_open_all_doors", "v_toggle_all_doors"))
    keybinds = Keybinds([_action("v_open_all_doors", None), _action("v_toggle_all_doors", "t")])
    resolved = resolve(command, keybinds)
    assert resolved.action is not None
    assert resolved.action.name == "v_toggle_all_doors"
    assert resolved.fallback


def test_resolve_reports_no_key() -> None:
    command = Command("shields_front", ("shields to front",), ("v_shield_raise_level_forward",))
    assert (
        resolve(command, Keybinds([_action("v_shield_raise_level_forward", None)])).action is None
    )


def test_no_two_commands_are_confusable() -> None:
    """A fuzzy match could cross between phrases this close, so none may exist."""
    from tycho.commands.matcher import _MEANING_WORDS  # pyright: ignore[reportPrivateUsage]
    from tycho.text import normalize, similarity

    phrases = [(tuple(normalize(p)), c.id) for c in MATCHER.commands for p in c.say]
    close = [
        f"{' '.join(a)!r} [{ca}] vs {' '.join(b)!r} [{cb}]"
        for i, (a, ca) in enumerate(phrases)
        for b, cb in phrases[i + 1 :]
        if ca != cb
        and _MEANING_WORDS.intersection(a) == _MEANING_WORDS.intersection(b)
        and similarity("".join(a), "".join(b)) >= 0.85
    ]
    assert not close, close


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("go coupled", "decoupled_off"),  # the lexicon once "corrected" this to decoupled
        ("go decoupled", "decoupled_on"),
        ("min power to engines", "min_power_engines"),  # one letter from max
        ("max power to engines", "max_power_engines"),
        ("disable cruise control", "cruise_off"),  # 85% like "enable cruise control"
        ("enable cruise control", "cruise_on"),
        ("option two", "option_2"),
        ("option for", "brain"),  # a number misheard is never guessed
        ("request loading", "brain"),  # not a landing request
        ("request docking", "request_docking"),  # was wrongly a landing request
        # Heard in play on 0.6.0 (#358): both went to the brain, five times slower.
        ("Open hangers.", "request_departure"),  # the lexicon makes it hangars
        ("Closed doors.", "doors_close"),
        ("closed door", "doors_close"),
        ("the doors are closed", "brain"),  # a remark, not a request
        ("unlocked doors", "brain"),  # never close doors for a word like closed
        ("close the hangar", "brain"),  # not the request that opens it
        ("get in the remote turret", "brain"),  # was "get out of the remote turret"
        ("enter remote turret four", "brain"),  # there are three
        ("exit remote turret one", "brain"),  # a number on the way out isn't guessed
        ("remote turret", "brain"),  # too little to act on
    ],
)
def test_opposites_and_neighbours_never_cross(text: str, expected: str) -> None:
    from tycho.lexicon import Lexicon

    assert _ids(Lexicon.default(pack=SC).correct(text).text) == expected


def test_setup_and_requirements_are_ones_the_gate_knows() -> None:
    from tycho import safety

    for command in CommandMatcher.default(pack=SC).commands:
        for name in command.setup:
            assert not safety.is_confirm_grade(name, lists=SC.safety), (command.id, name)
        for fact in command.requires:
            assert fact in safety.known_facts(lists=SC.safety), (command.id, fact)
        assert 0 <= command.settle_seconds <= 3, command.id
        assert set(command.accepted_risks) <= SC.safety.accepted_risks, command.id


def test_no_command_uses_a_reply_to_a_question_as_a_phrase() -> None:
    from tycho.commands.reserved import CANCEL_WORDS, CONFIRM_WORDS
    from tycho.runtime.routing import reply_to_question

    for command in CommandMatcher.default(pack=SC).commands:
        for phrase in command.say:
            assert phrase not in CONFIRM_WORDS | CANCEL_WORDS, (command.id, phrase)
    assert reply_to_question("Confirm.") == "confirm"
    assert reply_to_question("never mind") == "cancel"
    assert reply_to_question("confirm landing") is None  # whole utterances only


def test_phrases_too_far_off_in_length_are_never_compared(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A long question compared every phrase letter by letter: up to 40 ms (#58). A phrase
    # whose length alone keeps it below the threshold less the margin can't change the
    # result (checked on 3,363 requests against the old matcher), so it's skipped.
    from tycho.commands import matcher as module

    calls: list[str] = []
    real = module.similarity

    def counted(a: str, b: str) -> float:
        calls.append(b)
        return real(a, b)

    monkeypatch.setattr(module, "similarity", counted)
    matcher = CommandMatcher.default(pack=SC)
    result = matcher.match("can you tell me how the refining process works in star citizen")
    assert isinstance(result, Defer)
    assert len(calls) < 20  # of about 450 phrases


def test_no_command_uses_the_tiles_words_as_a_phrase() -> None:
    from tycho.commands.reserved import TILE_WORDS
    from tycho.runtime.routing import tile_command

    words = {phrase for phrases in TILE_WORDS.values() for phrase in phrases}
    for command in CommandMatcher.default(pack=SC).commands:
        for phrase in command.say:
            assert phrase not in words, (command.id, phrase)
    assert tile_command("Keep that up.") == "pin"
    assert tile_command("Clear the Tile") == "clear"
    assert tile_command("clear the target") is None  # whole utterances only
    # Ben's words for the Tile (#491).
    assert tile_command("Hide the tile.") == "clear"
    assert tile_command("Keep the tile there") == "pin"
    assert tile_command("Go back a card") == "again"
    assert tile_command("Show me the last tile") == "again"
    assert tile_command("Next card.") == "forward"


def test_no_command_uses_say_that_again_as_a_phrase() -> None:
    from tycho.commands.reserved import SAY_AGAIN_WORDS, TILE_WORDS
    from tycho.runtime.routing import is_say_again

    tile = {phrase for phrases in TILE_WORDS.values() for phrase in phrases}
    assert not SAY_AGAIN_WORDS & tile
    for command in CommandMatcher.default(pack=SC).commands:
        for phrase in command.say:
            assert phrase not in SAY_AGAIN_WORDS, (command.id, phrase)
    assert is_say_again("Say that again?")
    assert is_say_again("Come again.")
    assert not is_say_again("say that again slower")  # whole utterances only
