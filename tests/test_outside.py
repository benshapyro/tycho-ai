"""A settings or commands file changed outside the running Tycho (#196, ADR 5): taken up
within seconds, except what would loosen a safeguard."""

import asyncio
import logging
from collections.abc import Callable
from pathlib import Path

import pytest

from tycho import paths, settings
from tycho.commands import CommandMatcher, Match
from tycho.packs import STAR_CITIZEN, built_in
from tycho.start.outside import Outside, Tracked

SC = built_in(STAR_CITIZEN)


class Running:
    """A running Tycho, as far as outside changes go: its live callbacks and matcher."""

    def __init__(self, *, live: tuple[str, ...] = ("feedback_volume", "tile", "confirm_seconds")):
        self.started = settings.load()
        self.calls: list[tuple[str, object]] = []
        self.live = Tracked({name: self._applier(name) for name in live})
        self.matcher = CommandMatcher.default(paths.commands_file(SC.id), pack=SC)
        self.outside = Outside(self.started, self.live, self.matcher, SC)

    def _applier(self, name: str) -> Callable[[object], None]:
        return lambda value: self.calls.append((name, value))

    def look(self) -> list[str]:
        return asyncio.run(self.outside.look())

    def hears(self, words: str) -> str | None:
        found = self.matcher.match(words)
        return found.commands[0].id if isinstance(found, Match) else None


def _write(file: Path, text: str) -> None:
    """A change by someone else: the file's size or time always differs afterwards."""
    file.parent.mkdir(parents=True, exist_ok=True)
    before = file.stat().st_mtime_ns if file.exists() else 0
    file.write_text(text, "utf-8")
    if file.stat().st_mtime_ns == before:  # a coarse clock
        import os

        os.utime(file, ns=(before + 1_000_000, before + 1_000_000))


def test_nothing_changed_means_nothing_is_done() -> None:
    tycho = Running()
    assert tycho.look() == []
    assert tycho.look() == []
    assert tycho.calls == []


def test_a_setting_that_applies_now_reaches_the_running_tycho() -> None:
    tycho = Running()
    tycho.look()
    settings.update({"feedback_volume": 0.2, "tile": False})  # tycho settings set, or an edit
    assert sorted(tycho.look()) == ["feedback_volume", "tile"]
    assert sorted(tycho.calls) == [("feedback_volume", 0.2), ("tile", False)]
    assert tycho.look() == []  # once
    assert len(tycho.calls) == 2


def test_a_change_made_while_tycho_was_starting_is_not_missed() -> None:
    tycho = Running()
    settings.update({"feedback_volume": 0.9})  # before the first look
    assert tycho.look() == ["feedback_volume"]


def test_tychos_own_change_is_not_applied_twice() -> None:
    # Voice and the window apply through the same callbacks, then save: the file
    # changes, but the session already has the value.
    tycho = Running()
    tycho.look()
    tycho.live["feedback_volume"](0.3)
    settings.update({"feedback_volume": 0.3})
    assert tycho.look() == []
    assert tycho.calls == [("feedback_volume", 0.3)]
    settings.update({"feedback_volume": 0.6})  # then someone else changes it
    assert tycho.look() == ["feedback_volume"]
    assert tycho.calls[-1] == ("feedback_volume", 0.6)


def test_a_setting_for_the_next_start_waits_and_the_log_says_so(
    caplog: pytest.LogCaptureFixture,
) -> None:
    tycho = Running()
    tycho.look()
    with caplog.at_level(logging.INFO, logger="tycho"):
        settings.update({"brain_seconds": 4.0, "voice_volume": 0.1})
        assert tycho.look() == []
    assert tycho.calls == []
    assert "brain_seconds changed in the settings file; it applies when Tycho restarts" in (
        caplog.text
    )
    assert "voice_volume changed" in caplog.text  # "now", but nothing here can apply it


@pytest.mark.parametrize(
    ("name", "lower", "higher"),
    [("confirm_seconds", 3.0, 12.0), ("look_at_screen", False, True)],
)
def test_nothing_outside_tycho_loosens_a_running_session(
    name: str, lower: object, higher: object, caplog: pytest.LogCaptureFixture
) -> None:
    settings.update({"look_at_screen": False})
    tycho = Running(live=("confirm_seconds", "look_at_screen"))
    tycho.look()
    with caplog.at_level(logging.INFO, logger="tycho"):
        settings.update({name: higher})
        assert tycho.look() == []
    assert tycho.calls == []
    assert f"{name} went up or on" in caplog.text
    if lower != getattr(tycho.started, name):  # down or off is applied at once
        settings.update({name: lower})
        assert tycho.look() == [name]
        assert tycho.calls == [(name, lower)]


def test_a_yes_never_asked_for_is_not_switched_on_under_a_running_session() -> None:
    assert settings.load().look_at_screen is None  # setup hasn't asked
    tycho = Running(live=("look_at_screen",))
    tycho.look()
    settings.update({"look_at_screen": True})
    assert tycho.look() == []
    assert tycho.calls == []


def test_push_to_talk_changed_by_tycho_bind_is_listened_to_at_once() -> None:
    settings.update({"push_to_talk": "mouse:0x06"})
    tycho = Running(live=("push_to_talk",))
    tycho.look()
    settings.update({"push_to_talk_2": "keyboard:0x70"})  # tycho bind --second
    assert tycho.look() == ["push_to_talk"]
    assert tycho.calls == [("push_to_talk", ("mouse:0x06", "keyboard:0x70"))]
    tycho.live["push_to_talk"](("mouse:0x05", None))  # then chosen again in the window
    settings.update({"push_to_talk": "mouse:0x05", "push_to_talk_2": None})
    assert tycho.look() == []


def test_a_settings_file_that_cannot_be_used_changes_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    tycho = Running()
    tycho.look()
    _write(paths.settings_file(), "feedback_volume = 7\n")
    assert tycho.look() == []
    assert tycho.calls == []
    assert "can't be used; nothing changed" in caplog.text
    _write(paths.settings_file(), "feedback_volume = 0.7\n")  # fixed
    assert tycho.look() == ["feedback_volume"]


def test_a_callback_that_fails_does_not_stop_the_others() -> None:
    tycho = Running()

    def broken(_value: object) -> None:
        raise RuntimeError("no sound device")

    tycho.live["feedback_volume"] = broken
    tycho.look()
    settings.update({"feedback_volume": 0.1, "tile": False})
    assert tycho.look() == ["tile"]


def test_a_phrase_added_outside_is_heard_without_a_restart() -> None:
    from tests.fakes.fake_setup_pc import FakeSetupPC
    from tycho.cli.window import phrases_command

    tycho = Running()
    tycho.look()
    assert tycho.hears("wheels out") is None
    assert phrases_command("add", ["landing_gear", "wheels", "out"], pc=FakeSetupPC()) == 0
    assert tycho.look() == ["phrases"]
    assert tycho.hears("wheels out") == "landing_gear"
    assert tycho.look() == []
    assert phrases_command("remove", ["landing_gear", "wheels", "out"], pc=FakeSetupPC()) == 0
    assert tycho.look() == ["phrases"]
    assert tycho.hears("wheels out") is None


def test_a_commands_file_that_cannot_be_used_keeps_the_phrases_tycho_had(
    caplog: pytest.LogCaptureFixture,
) -> None:
    file = paths.commands_file(SC.id)
    _write(file, '[[phrases]]\ncommand = "landing_gear"\nsay = ["wheels out"]\n')
    tycho = Running()
    tycho.look()
    _write(file, "[[phrases]\n")
    assert tycho.look() == []
    assert tycho.hears("wheels out") == "landing_gear"
    assert "your phrases stay as they were" in caplog.text


def test_a_file_that_changes_again_while_it_is_read_is_read_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Tycho learns a phrase (it writes the file, and its matcher takes it) while the
    # older file is being read on a thread: the older one must not be put back.
    file = paths.commands_file(SC.id)
    tycho = Running()
    tycho.look()
    _write(file, '[[phrases]]\ncommand = "landing_gear"\nsay = ["wheels out"]\n')
    real = CommandMatcher.default
    learned = '[[phrases]]\ncommand = "landing_gear"\nsay = ["wheels out", "feet down"]\n'

    def slow(*args: object, **kwargs: object) -> CommandMatcher:
        fresh = real(*args, **kwargs)  # pyright: ignore[reportArgumentType]
        monkeypatch.setattr(CommandMatcher, "default", real)
        _write(file, learned)
        return fresh

    monkeypatch.setattr(CommandMatcher, "default", slow)
    assert tycho.look() == []
    assert tycho.look() == ["phrases"]
    assert tycho.hears("feet down") == "landing_gear"


def test_tracked_is_the_live_callbacks_and_what_each_last_applied() -> None:
    seen: list[object] = []
    live = Tracked({"tile": seen.append})
    live["tile_quiet"] = seen.append
    assert sorted(live) == ["tile", "tile_quiet"]
    assert live.applied == {}
    live["tile"](False)
    assert seen == [False]
    assert live.applied == {"tile": False}
    assert live.get("voice") is None

    def fails(_value: object) -> None:
        raise ValueError

    live["tile"] = fails
    with pytest.raises(ValueError):  # noqa: PT011 - any failure
        live["tile"](True)
    assert live.applied == {"tile": False}  # not applied, so not remembered


def test_serve_looks_beside_the_session_and_stops_with_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import contextlib

    from tycho.runtime import console
    from tycho.start import outside as outside_module
    from tycho.start.serve import serve

    def no_guard(*_args: object, **_kwargs: object) -> contextlib.nullcontext[None]:
        return contextlib.nullcontext()

    monkeypatch.setattr(console, "CloseGuard", no_guard)
    monkeypatch.setattr(outside_module, "LOOK_SECONDS", 0.01)
    tycho = Running()

    class Session:
        def warm_brain(self) -> None: ...

        async def run(self, stop: asyncio.Event) -> None:
            await asyncio.sleep(0.05)
            settings.update({"feedback_volume": 0.15})
            await asyncio.sleep(0.2)

    asyncio.run(serve(Session(), None, outside=tycho.outside))  # pyright: ignore[reportArgumentType]
    assert tycho.calls == [("feedback_volume", 0.15)]


def test_a_file_caught_part_way_through_a_save_changes_nothing() -> None:
    # Some editors empty the file, then write it. Read then, it's all defaults: looking
    # and history would go off, and coming back on counts as loosening, so they'd stay
    # off for the whole session.
    settings.update({"look_at_screen": True, "feedback_volume": 0.4})
    tycho = Running(live=("look_at_screen", "feedback_volume"))
    tycho.look()
    file = paths.settings_file()
    whole = file.read_text("utf-8")
    _write(file, "")
    assert tycho.look() == []
    file.unlink()
    assert tycho.look() == []
    _write(file, whole.replace("feedback_volume = 0.4", "feedback_volume = 0.5"))
    assert tycho.look() == ["feedback_volume"]
    assert tycho.calls == [("feedback_volume", 0.5)]  # looking was never switched off


def test_a_settings_file_that_changes_while_it_is_read_is_read_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tycho = Running()
    tycho.look()
    settings.update({"feedback_volume": 0.2})
    real = settings.load

    def slow(path: Path | None = None) -> settings.Settings:
        read = real(path)
        monkeypatch.setattr(settings, "load", real)
        settings.update({"feedback_volume": 0.3})  # saved again before the read is used
        return read

    monkeypatch.setattr(settings, "load", slow)
    assert tycho.look() == []
    assert tycho.look() == ["feedback_volume"]
    assert tycho.calls == [("feedback_volume", 0.3)]
