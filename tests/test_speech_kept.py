"""The speech model is loaded once and kept across restarts: a game switch (#481) or a
restart from the window (#295) used to load it again, 13.7-15.9 s of a 16.8 s start."""

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tycho.settings import Settings
from tycho.start import assemble
from tycho.start import run as start_run
from tycho.start.assemble import SpeechModel


def _counting() -> tuple[list[str], Callable[..., Any]]:
    loaded: list[str] = []

    def load(current: Settings, _doing: object = None) -> object:
        loaded.append(current.transcription_device)
        return SimpleNamespace(device="cpu", n=len(loaded))

    return loaded, load


def test_the_same_setting_keeps_the_loaded_model() -> None:
    loaded, load = _counting()
    speech = SpeechModel(load)
    first = speech.get(Settings(transcription_device="auto"))
    again = speech.get(Settings(transcription_device="auto", game="wow-forever"))
    assert again is first
    assert loaded == ["auto"]


def test_a_new_device_setting_loads_it_again() -> None:
    loaded, load = _counting()
    speech = SpeechModel(load)
    first = speech.get(Settings(transcription_device="auto"))
    second = speech.get(Settings(transcription_device="gpu"))
    assert second is not first
    assert loaded == ["auto", "gpu"]
    assert speech.get(Settings(transcription_device="gpu")) is second


def test_a_restart_keeps_the_speech_model(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    loaded, load = _counting()
    monkeypatch.setattr(assemble, "load_transcriber", load)

    def no_update_check(_current: Settings) -> None:
        pass

    monkeypatch.setattr(start_run, "start_update_check", no_update_check)
    got: list[object] = []

    def start(current: Settings, *, speech: SpeechModel, **_options: object) -> int:
        got.append(speech.get(current))
        return start_run.RESTART if len(got) < 3 else 0

    monkeypatch.setattr(start_run, "_start", start)
    log_file = tmp_path / "tycho.jsonl"
    assert start_run._run(Settings(), log_file, window=False) == 0  # pyright: ignore[reportPrivateUsage]
    assert len(got) == 3
    assert got[0] is got[1] is got[2]
    assert len(loaded) == 1  # loaded at the first start only
