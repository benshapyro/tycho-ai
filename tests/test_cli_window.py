"""``tycho settings`` and ``tycho phrases`` (#196): the window's own checks, from the
command line, and the one rule more: a safeguard only goes down or off there."""

import json
import sys
import time
from typing import Any

import pytest

from tests.fakes.fake_setup_pc import FakeSetupPC
from tycho import cli, paths, settings
from tycho.cli.window import phrases_command, settings_command
from tycho.commands import CommandMatcher, Match
from tycho.packs import STAR_CITIZEN, built_in
from tycho.settings import Settings

SC = built_in(STAR_CITIZEN)


def _json(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    return json.loads(capsys.readouterr().out)


def _set(name: str, *value: str, running: bool = False, pc: FakeSetupPC | None = None) -> int:
    return settings_command(
        "set", name, value, as_json=True, pc=pc or FakeSetupPC(), running=lambda: running
    )


# --- tycho settings get ----------------------------------------------------------------


def test_get_lists_every_setting_the_window_shows(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["settings", "get", "--json"]) == 0
    rows = {row["name"]: row for row in _json(capsys)["settings"]}
    assert "version" not in rows
    assert set(rows) == set(Settings.model_fields) - {"version"}
    volume = rows["feedback_volume"]
    assert volume["value"] == Settings().feedback_volume
    assert (volume["minimum"], volume["maximum"], volume["group"]) == (0.0, 1.0, "Voice")
    assert rows["tile_corner"]["choices"] == [
        "top right",
        "top left",
        "bottom right",
        "bottom left",
    ]


def test_get_says_what_a_command_may_do_with_each(capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["settings", "get", "--json"])
    by = {row["name"]: row["command"] for row in _json(capsys)["settings"]}
    assert by["feedback_volume"] == "yes"
    assert by["key_actions"] == by["look_at_screen"] == by["confirm_seconds"] == "lower_only"
    assert (by["push_to_talk"], by["push_to_talk_2"]) == ("tycho bind", "tycho bind --second")


def test_get_one_setting_in_plain_words(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["settings", "get", "confirm_seconds"]) == 0
    said = capsys.readouterr().out
    assert said.startswith("confirm_seconds = 5.0\n")
    assert "only goes down or off" in said


def test_get_an_unknown_setting_is_a_plain_no(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["settings", "get", "volume"]) == 1
    assert "'volume' isn't a setting" in capsys.readouterr().out


# --- tycho settings set ----------------------------------------------------------------


def test_set_saves_through_the_schema(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["settings", "set", "feedback_volume", "40%", "--json"]) == 0
    answer = _json(capsys)
    assert answer["ok"] is True
    assert answer["changed"] is True
    assert (answer["label"], answer["value"]) == ("Sound volume", 0.4)
    assert (answer["applies"], answer["running"]) == ("start", False)
    assert settings.load().feedback_volume == 0.4


def test_set_keeps_what_else_is_in_the_file() -> None:
    file = paths.settings_file()
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text('call_me = "Ace"\nfrom_a_newer_tycho = 3\n', "utf-8")
    assert _set("tile_corner", "bottom", "left") == 0
    assert settings.load().call_me == "Ace"
    assert settings.load().tile_corner == "bottom left"
    assert "from_a_newer_tycho = 3" in file.read_text("utf-8")


@pytest.mark.parametrize(
    ("name", "value", "problem"),
    [
        ("feedback_volume", "7", "less than or equal to 1"),
        ("feedback_volume", "loud", "is a number"),
        ("tile_corner", "middle", "'top right', 'top left'"),
        ("duck_game", "maybe", "say on or off"),
        ("volume", "1", "isn't a setting"),
        ("version", "9", "isn't a setting"),
    ],
)
def test_set_refuses_what_the_window_refuses(
    name: str, value: str, problem: str, capsys: pytest.CaptureFixture[str]
) -> None:
    before = settings.load()
    assert _set(name, value) == 1
    answer = _json(capsys)
    assert not answer["ok"]
    assert problem in answer["problem"]
    assert settings.load() == before


@pytest.mark.parametrize(
    ("name", "lower", "higher"),
    [
        ("key_actions", "off", "on"),
        ("web_search", "off", "on"),
        ("memory", "off", "on"),
        ("check_for_updates", "off", "on"),
        ("keep_transcripts", "off", "on"),
        ("confirm_seconds", "3", "30"),
    ],
)
def test_a_safeguard_only_goes_down_or_off(
    name: str, lower: str, higher: str, capsys: pytest.CaptureFixture[str]
) -> None:
    # The window's controls are the player's own hands; a command may be an agent's.
    assert _set(name, lower) == 0
    capsys.readouterr()
    lowered = getattr(settings.load(), name)
    assert _set(name, higher) == 1
    answer = _json(capsys)
    assert answer["needs_player"] is True
    assert "only goes down or off" in answer["problem"]
    assert "window" in answer["problem"]
    assert "settings.toml" not in answer["problem"]  # never an invitation to edit the file
    assert getattr(settings.load(), name) == lowered


@pytest.mark.parametrize("name", ["crash_reports", "look_at_screen", "keep_history"])
@pytest.mark.parametrize("answered", ["on", "off"])
def test_a_question_setup_has_not_asked_is_never_answered_for_the_player(
    name: str, answered: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert getattr(settings.load(), name) is None
    assert _set(name, answered) == 1
    answer = _json(capsys)
    assert answer["needs_player"] is True
    assert "hasn't asked" in answer["problem"]
    assert getattr(settings.load(), name) is None


def test_a_yes_the_player_gave_can_be_taken_back_but_not_given_again(
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings.update({"look_at_screen": True})
    assert _set("look_at_screen", "off") == 0
    assert settings.load().look_at_screen is False
    assert _set("look_at_screen", "on") == 1
    assert settings.load().look_at_screen is False


@pytest.mark.parametrize("name", ["push_to_talk", "push_to_talk_2"])
def test_push_to_talk_needs_the_button_pressed(
    name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _set(name, "mouse:0x06") == 1
    assert "tycho bind" in _json(capsys)["problem"]
    assert getattr(settings.load(), name) is None


def test_the_microphone_is_one_that_is_connected(capsys: pytest.CaptureFixture[str]) -> None:
    assert _set("microphone", "desk") == 0
    assert _json(capsys)["value"] == "Desk mic, MME"
    assert settings.load().microphone == "Desk mic, MME"
    assert _set("microphone", "mme") == 1  # two have it
    assert _json(capsys)["devices"] == ["Headset, MME", "Desk mic, MME"]
    assert _set("microphone", "webcam") == 1
    assert settings.load().microphone == "Desk mic, MME"
    assert _set("microphone", "default") == 0
    assert settings.load().microphone is None


def test_the_game_folder_is_checked_as_the_window_checks_it(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _set("game_root", r"D:\Games\StarCitizen\LIVE") == 0
    assert str(settings.load().game_root) == r"D:\Games\StarCitizen\LIVE"
    assert _set("game_root", r"D:\Elsewhere") == 1
    assert "can't find Star Citizen LIVE" in capsys.readouterr().out
    assert str(settings.load().game_root) == r"D:\Games\StarCitizen\LIVE"


@pytest.mark.parametrize(
    ("name", "value", "running", "applies"),
    [
        ("feedback_volume", "0.2", True, "now"),
        ("feedback_volume", "0.2", False, "start"),
        ("brain_provider", "openrouter", True, "restart"),
        ("brain_provider", "openrouter", False, "start"),
    ],
)
def test_the_answer_says_when_the_change_is_felt(
    name: str, value: str, running: bool, applies: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _set(name, value, running=running) == 0
    answer = _json(capsys)
    assert (answer["applies"], answer["running"]) == (applies, running)


def test_set_in_plain_words(capsys: pytest.CaptureFixture[str]) -> None:
    pc = FakeSetupPC()
    assert settings_command("set", "tile", ["off"], pc=pc, running=lambda: True) == 0
    assert capsys.readouterr().out == (
        "Show the Tile: off. Tycho is running and takes it up within a few seconds.\n"
    )
    assert settings_command("set", "tile", ["off"], pc=pc) == 0
    assert capsys.readouterr().out == "Show the Tile is already off.\n"
    assert cli.main(["settings", "set", "tile"]) == 1
    assert "tycho settings set <name> <value>" in capsys.readouterr().out


# --- tycho phrases ---------------------------------------------------------------------


def _phrases(action: str, *words: str, running: bool = False) -> int:
    return phrases_command(action, words, as_json=True, pc=FakeSetupPC(), running=lambda: running)


def _heard(words: str) -> str | None:
    found = CommandMatcher.default(paths.commands_file(SC.id), pack=SC).match(words)
    return found.commands[0].id if isinstance(found, Match) else None


def test_list_finds_commands_by_their_words(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["phrases", "list", "landing", "gear", "--json"]) == 0
    answer = _json(capsys)
    ids = [row["id"] for row in answer["rows"]]
    assert "landing_gear" in ids
    assert {"landing_gear_up", "landing_gear_down"} <= set(ids)
    assert "quantum_drive" not in ids
    assert answer["file"] == str(paths.commands_file(SC.id))
    assert cli.main(["phrases", "list", "zzzz"]) == 1
    assert "No command has all of those words" in capsys.readouterr().out


def test_add_writes_the_phrase_as_the_commands_page_does(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _heard("wheels out") is None
    assert cli.main(["phrases", "add", "landing_gear", "Wheels", "out", "--json"]) == 0
    answer = _json(capsys)
    assert (answer["command"], answer["phrase"]) == ("landing_gear", "wheels out")
    assert (answer["applies"], answer["running"]) == ("start", False)
    assert _heard("wheels out") == "landing_gear"
    text = paths.commands_file(SC.id).read_text("utf-8")
    assert "[[phrases]]" in text
    assert "[[command]]" not in text  # the built-in command isn't copied (#134)


@pytest.mark.parametrize(
    ("words", "problem"),
    [
        (("landing_gear", "confirm"), "one of Tycho's own words"),
        (("landing_gear", "gear"), "already one of its phrases"),
        (("no_such_command", "wheels", "out"), "no command called"),
        (("landing_gear",), "Give the command and the phrase"),
        (("landing_gear", "x" * 61), "Keep it under 60"),
    ],
)
def test_add_refuses_what_the_commands_page_refuses(
    words: tuple[str, ...], problem: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _phrases("add", *words) == 1
    assert problem in _json(capsys)["problem"]
    assert not paths.commands_file(SC.id).exists()


def test_add_says_whose_phrase_it_was(capsys: pytest.CaptureFixture[str]) -> None:
    assert phrases_command("add", ["landing_gear", "gear", "down"], pc=FakeSetupPC()) == 0
    said = capsys.readouterr().out
    assert "Added: say “gear down” for landing gear." in said
    assert "It was landing gear down's; it's this command's now." in said


def test_remove_takes_only_the_players_own_phrase(capsys: pytest.CaptureFixture[str]) -> None:
    assert _phrases("add", "landing_gear", "wheels", "out") == 0
    assert _phrases("remove", "landing_gear", "gear") == 1  # a built-in one stays
    capsys.readouterr()
    assert _phrases("remove", "landing_gear", "wheels", "out", running=True) == 0
    answer = _json(capsys)
    assert (answer["action"], answer["applies"]) == ("remove", "now")
    assert _heard("wheels out") is None
    assert _heard("gear") == "landing_gear"


def test_a_broken_commands_file_is_never_written_over(capsys: pytest.CaptureFixture[str]) -> None:
    file = paths.commands_file(SC.id)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("[[command]\nmine = true\n", "utf-8")
    assert _phrases("add", "landing_gear", "wheels", "out") == 1
    assert "mistake" in _json(capsys)["problem"]
    assert file.read_text("utf-8") == "[[command]\nmine = true\n"


def test_the_file_is_the_chosen_games_own(capsys: pytest.CaptureFixture[str]) -> None:
    settings.update({"game": "wow-forever"})
    assert cli.main(["phrases", "list", "--json"]) == 1  # Tycho presses nothing there
    answer = _json(capsys)
    assert answer["file"] == str(paths.commands_file("wow-forever"))
    assert "doesn't press keys" in answer["problem"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' named mutex")
def test_a_running_tycho_is_seen_without_stopping_one_starting() -> None:
    from tycho.runtime.instance import SingleInstance, running

    name = rf"Local\tycho-ai-test-{time.monotonic_ns()}"
    assert not running(name)
    with SingleInstance(name):
        assert running(name)
        assert running(name)  # looking takes nothing: it's still the one Tycho
    assert not running(name)
    with SingleInstance(name):  # and looking never held it
        pass


def test_with_no_windows_to_ask_no_tycho_is_running(monkeypatch: pytest.MonkeyPatch) -> None:
    from tycho.runtime import instance

    monkeypatch.setattr(sys, "platform", "linux")
    assert instance.running() is False


def test_a_name_outside_the_consoles_code_page_does_not_crash_a_piped_run() -> None:
    import contextlib
    import io

    settings.update({"call_me": "Łukasz"})
    for as_json in (True, False):
        raw = io.BytesIO()
        piped = io.TextIOWrapper(raw, encoding="cp1252")  # as Windows pipes it
        with contextlib.redirect_stdout(piped):
            code = settings_command("get", "call_me", as_json=as_json, pc=FakeSetupPC())
        piped.flush()
        said = raw.getvalue().decode("cp1252")
        assert code == 0
        if as_json:
            assert json.loads(said)["settings"][0]["value"] == "Łukasz"
        else:
            assert "call_me = ?ukasz" in said
