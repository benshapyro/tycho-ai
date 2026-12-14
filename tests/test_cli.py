import json
import logging
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Literal

import numpy as np
import pytest

from tycho import brain_choice, cli, doctor, logs, settings, updates
from tycho.audio import source
from tycho.cli import commands
from tycho.findings import Finding
from tycho.games.star_citizen import checks
from tycho.input import code_for
from tycho.keybinds import Action, Keybinds, KeyInput
from tycho.packs import STAR_CITIZEN, built_in
from tycho.ptt.binding import Binding, DeviceKind
from tycho.ptt.conflicts import conflicts, game_code
from tycho.start import assemble
from tycho.start import bind as start_bind
from tycho.start import run as start_run
from tycho.start import serve as serving
from tycho.voice import choice as voice_choice

SC = built_in(STAR_CITIZEN)

# --- Logging never leaks a key -------------------------------------------------------

FAKE_KEY = "sk-ant-api03-" + "x" * 40


@pytest.mark.parametrize(
    "line",
    [
        f"calling Anthropic with {FAKE_KEY}",
        "headers={'x-api-key': 'abcdef1234567890'}",
        "Authorization: Bearer abcdefghijklmnopqrstu",
        "elevenlabs api_key=sk_0123456789abcdef0123456789abcdef",
        "csk-abcdefghijklmnopqrstuvwxyz012345 rejected",
    ],
)
def test_keys_are_redacted(line: str) -> None:
    out = logs.redact(line)
    assert "[redacted]" in out
    for secret in ("x" * 40, "abcdef1234567890", "abcdefghijklmnopqrstu", "0123456789abcdef0123"):
        assert secret not in out


def test_a_registered_key_is_redacted_whatever_its_shape() -> None:
    logs.register_secret("plainlookingvalue42")
    assert logs.redact("the key plainlookingvalue42 failed") == "the key [redacted] failed"


def test_ordinary_lines_are_untouched() -> None:
    line = "#3 landing_gear done in 312 ms (transcribe 240, correct 4, match 0, gate 0, press 62)"
    assert logs.redact(line) == line


def test_the_log_file_is_json_lines_with_tracebacks_redacted(tmp_path: Path) -> None:
    path = logs.setup(folder=tmp_path)
    log = logging.getLogger("tycho.test")
    try:
        raise RuntimeError(f"bad key {FAKE_KEY}")
    except RuntimeError:
        log.exception("request failed")
    log.info("Keybinds: %d actions", 6012)
    for handler in logging.getLogger("tycho").handlers:
        handler.flush()
        handler.close()
    text = path.read_text("utf-8")
    assert "x" * 40 not in text
    entries = [json.loads(line) for line in text.splitlines()]
    assert entries[0]["level"] == "ERROR"
    assert "RuntimeError" in entries[0]["error"]
    assert entries[1]["message"] == "Keybinds: 6012 actions"
    logging.getLogger("tycho").handlers.clear()


def test_console_only_lines_never_reach_the_log_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Tycho's reply with no voice: the player reads it, but it isn't kept unless
    # they keep transcripts.
    path = logs.setup(folder=tmp_path)
    log = logging.getLogger("tycho.test")
    log.info("Tycho: Try the Prospector.", extra=logs.CONSOLE_ONLY)
    log.info("kept")
    for handler in logging.getLogger("tycho").handlers:
        handler.flush()
        handler.close()
    assert "Try the Prospector" in capsys.readouterr().err
    assert [json.loads(line)["message"] for line in path.read_text("utf-8").splitlines()] == [
        "kept"
    ]
    logging.getLogger("tycho").handlers.clear()


# --- Push-to-talk conflicts --------------------------------------------------------------


def _action(name: str, *keys: str) -> Action:
    inputs = tuple(k for k in (KeyInput.parse(t) for t in keys) if k is not None)
    return Action(name=name, actionmap="m", label=name, inputs=inputs)


KEYBINDS = Keybinds(
    [
        _action("v_toggle_landing_system", "n"),
        _action("v_ping", "mouse5"),
        _action("v_lock_target", "lctrl+mouse5"),  # needs Ctrl too, so no conflict
        _action("v_unbound"),
    ]
)


def test_a_mouse_button_bound_in_game_is_a_conflict() -> None:
    code = game_code(Binding(DeviceKind.MOUSE, 0x06), lambda vk: (0, False))
    assert code is not None
    assert code == code_for("mouse5")
    assert [a.name for a in conflicts(code, KEYBINDS)] == ["v_ping"]


def test_a_keyboard_key_is_compared_by_scan_code() -> None:
    n = code_for("n")
    code = game_code(Binding(DeviceKind.KEYBOARD, 0x4E), lambda vk: (n.value, False))
    assert code is not None
    assert [a.name for a in conflicts(code, KEYBINDS)] == ["v_toggle_landing_system"]


def test_a_free_button_has_no_conflict() -> None:
    code = game_code(Binding(DeviceKind.MOUSE, 0x05), lambda vk: (0, False))
    assert code is not None
    assert conflicts(code, KEYBINDS) == []


def test_joystick_push_to_talk_is_not_compared() -> None:
    assert game_code(Binding(DeviceKind.JOYSTICK, 3, "guid"), lambda vk: (0, False)) is None


# --- The command line ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("peak", "level", "words"),
    [
        (0.0, "fail", "muted"),
        (0.03, "warn", "quiet"),
        (0.4, "ok", "level good"),
        (1.0, "warn", "clipping"),
    ],
)
def test_microphone_level(peak: float, level: str, words: str) -> None:
    clip = np.zeros(1000, dtype=np.float32)
    clip[10] = peak
    finding = doctor.microphone_level("Headset", clip)
    assert finding.level == level
    assert words in finding.detail


@pytest.mark.parametrize(
    ("setting", "device"), [(None, None), ("", None), ("3", 3), ("Arctis", "Arctis")]
)
def test_microphone_setting(setting: str | None, device: int | str | None) -> None:
    assert source.microphone_device(setting) == device


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    import importlib.metadata

    with pytest.raises(SystemExit):
        cli.main(["--version"])
    # The version is written once, in pyproject.toml, and read back from the package.
    assert capsys.readouterr().out.strip() == f"Tycho {importlib.metadata.version('tycho-ai')}"


def test_a_broken_settings_file_stops_with_its_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("TYCHO_CONFIG_DIR", str(tmp_path))
    (tmp_path / "settings.toml").write_text("feedback_volume = 9\n", encoding="utf-8")
    assert cli.main(["check", "--quick"]) == 2
    assert "feedback_volume" in capsys.readouterr().err


def test_a_broken_commands_file_never_stops_tycho_starting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("TYCHO_CONFIG_DIR", str(tmp_path))
    (tmp_path / "commands.toml").write_text("[[sequence]\n", "utf-8")
    with caplog.at_level(logging.WARNING, logger="tycho"):
        matcher = assemble.load_commands(pack=SC)
    assert matcher.get("startup") is not None  # the built-in commands still load
    assert "commands file can't be used" in caplog.text


def test_the_players_commands_file_is_used(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TYCHO_CONFIG_DIR", str(tmp_path))
    (tmp_path / "commands.toml").write_text(
        '[[sequence]]\nid = "wake"\nsay = ["wake up"]\nsteps = ["flight_ready"]\n', "utf-8"
    )
    assert assemble.load_commands(pack=SC).get("wake") is not None


def test_an_unknown_setting_is_a_note_not_a_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # A setting from a newer Tycho sharing the file (or a typo) mustn't stop this one.
    monkeypatch.setenv("TYCHO_CONFIG_DIR", str(tmp_path))
    (tmp_path / "settings.toml").write_text("from_the_future = true\n", encoding="utf-8")

    def gpu(action: str, device: str = "auto") -> int:
        return 0

    monkeypatch.setattr(cli, "gpu_command", gpu)
    assert cli.main(["gpu", "status"]) == 0
    assert "from_the_future in settings.toml isn't a setting" in capsys.readouterr().err
    findings = doctor.checks(settings.load(), quick=True)
    first, second = next(findings), next(findings)
    assert first.what == second.what == "Settings"
    assert second.level == "warn"
    assert "from_the_future" in second.detail


def test_a_commands_file_with_a_byte_order_mark_is_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # PowerShell 5.1's Set-Content -Encoding utf8 always writes one.
    monkeypatch.setenv("TYCHO_CONFIG_DIR", str(tmp_path))
    text = '[[sequence]]\nid = "wake"\nsay = ["wake up"]\nsteps = ["flight_ready"]\n'
    (tmp_path / "commands.toml").write_text(text, "utf-8-sig")
    assert assemble.load_commands(pack=SC).get("wake") is not None


def test_check_warns_about_broken_player_files_without_failing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # run starts anyway with either file broken, so check mustn't say it can't.
    monkeypatch.setenv("TYCHO_CONFIG_DIR", str(tmp_path))
    (tmp_path / "commands.toml").write_text("[[sequence]\n", "utf-8")
    (tmp_path / "fleet.toml").write_text("ships = [ not toml", "utf-8")
    seen: dict[str, Finding] = {}
    for finding in doctor.checks(settings.load(), quick=True):
        seen[finding.what] = finding
        if finding.what == "Your fleet":
            break
    assert seen["Your commands"].level == "warn"
    assert seen["Your fleet"].level == "warn"
    assert "won't change it" in seen["Your fleet"].detail


@pytest.mark.parametrize("allowed", [True, False])
def test_check_for_updates_false_never_asks_github(
    monkeypatch: pytest.MonkeyPatch, allowed: bool
) -> None:
    # The documented opt-out had no test (audit, 2026-11-03).
    asked: list[str] = []

    def announce(current: str) -> None:
        asked.append("run")

    def finding() -> Finding:
        asked.append("check")
        return Finding("ok", "Updates", "stub")

    def focus(game: str, window: str) -> Finding:
        return Finding("ok", "Focus", "stub")

    monkeypatch.setattr(updates, "announce_in_background", announce)
    monkeypatch.setattr(doctor, "update_finding", finding)
    monkeypatch.setattr(doctor, "focus_finding", focus)
    current = settings.Settings(check_for_updates=allowed)
    start_run.start_update_check(current)
    checked = [f.what for f in doctor.live_checks(current, built_in(STAR_CITIZEN))]
    assert asked == (["run", "check"] if allowed else [])
    assert checked == (["Updates", "Focus"] if allowed else ["Focus"])


def test_tycho_credits_names_the_sources_and_says_its_unofficial(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # ADR 15's credits screen, and CIG's fankit disclaimer (audit, 2026-11-03).
    assert cli.main(["credits"]) == 0
    out = capsys.readouterr().out
    for expected in ("api.star-citizen.wiki", "UEX Corp", "starcitizen.tools", "CC-BY-4.0"):
        assert expected in out
    assert "not affiliated with the" in out


@pytest.mark.parametrize(
    ("setting", "device", "driver", "hint", "level", "says"),
    [
        ("gpu", "gpu", 617, None, "ok", "graphics card"),
        ("gpu", "cpu", None, None, "ok", "no NVIDIA card"),  # nothing to do about it
        ("gpu", "cpu", 617, "Run: tycho gpu install", "warn", "tycho gpu install"),
        ("gpu", "cpu", 617, None, "warn", "short of memory"),  # a card, but it failed
        # Auto means the processor on purpose (#188): no nudge towards the card.
        ("auto", "cpu", 617, "Run: tycho gpu install", "ok", "processor"),
    ],
)
def test_check_says_how_to_move_speech_to_the_graphics_card(
    monkeypatch: pytest.MonkeyPatch,
    setting: Literal["auto", "gpu"],
    device: Literal["gpu", "cpu"],
    driver: int | None,
    hint: str | None,
    level: str,
    says: str,
) -> None:
    import tycho.stt
    from tycho.stt import DeviceChoice

    def choice(current: settings.Settings) -> DeviceChoice:
        return DeviceChoice(device, "short of memory")

    monkeypatch.setattr(doctor, "device_choice", choice)
    monkeypatch.setattr(doctor, "gpu_hint", lambda: hint)
    monkeypatch.setattr(tycho.stt, "nvidia_driver", lambda: driver)
    finding = doctor.speech_finding(settings.Settings(transcription_device=setting))
    assert finding.level == level
    assert says in finding.detail


def test_check_json_is_one_document_with_a_fix_for_each_problem(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # For agents setting Tycho up: no reading of the printed text (agent setup, 2026-11-04).
    monkeypatch.setattr(checks, "find_install", _no_game)
    assert cli.main(["check", "--quick", "--json"]) == 1  # no button, no game: not ready
    document = json.loads(capsys.readouterr().out)
    assert document["ready"] is False
    by_what = {f["what"]: f for f in document["findings"]}
    assert by_what["Push-to-talk"]["level"] == "fail"
    assert by_what["Push-to-talk"]["fix"].endswith("tycho bind")
    assert by_what["Brain"]["fix"].endswith("tycho key set anthropic")
    assert "game_root" in by_what["Star Citizen"]["fix"]
    assert by_what["Settings"]["fix"] is None


def _no_game(current: settings.Settings) -> object:
    raise FileNotFoundError("Star Citizen isn't installed in any folder Tycho knows")


def test_tycho_model_status_and_download(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tycho.stt import ModelStore

    monkeypatch.setattr(commands.paths, "models_dir", lambda: Path("nowhere-yet"))
    assert cli.main(["model", "status"]) == 1
    assert "tycho model download" in capsys.readouterr().out
    fetched: list[str] = []

    def ensure(self: ModelStore, spec: object, progress: object = None) -> Path:
        fetched.append("ensure")
        return Path("nowhere-yet")

    monkeypatch.setattr(ModelStore, "ensure", ensure)
    assert cli.main(["model", "download"]) == 0
    assert fetched == ["ensure"]
    assert "Done." in capsys.readouterr().out


def test_tycho_actions_finds_names_by_label_and_by_what_players_say(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # For writing commands.toml with an agent: the game's names, and Tycho's own phrases.
    scm = Action(
        name="v_master_mode_set_scm",
        actionmap="spaceship_movement",
        label="Set Master Mode to SCM",
        inputs=tuple(k for k in [KeyInput.parse("ralt+v")] if k is not None),
    )
    gear = _action("v_toggle_landing_system")
    store = SimpleNamespace(keybinds=Keybinds([scm, gear]))

    def install(current: settings.Settings) -> object:
        return object()

    def load(found: object) -> SimpleNamespace:
        return store

    monkeypatch.setattr(commands, "find_install", install)
    monkeypatch.setattr(commands, "load_keys", load)
    assert cli.main(["actions", "master", "mode"]) == 0
    out = capsys.readouterr().out
    assert "v_master_mode_set_scm  |  Set Master Mode to SCM  |  ralt+v" in out
    assert cli.main(["actions", "gear", "down"]) == 0  # no label says "gear"
    assert "landing_gear_down: v_deploy_landing_system" in capsys.readouterr().out
    assert cli.main(["actions", "zzqq"]) == 1


def test_actions_for_an_advisor_game_says_there_are_none(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """#338: with World of Warcraft: Forever chosen, it read Star Citizen's keybinds."""

    def install(current: settings.Settings) -> object:
        raise AssertionError("an advisor game has no keybinds to find")

    monkeypatch.setattr(commands, "find_install", install)
    monkeypatch.setattr(settings, "load", lambda: settings.Settings(game="wow-forever"))
    assert cli.main(["actions", "jump"]) == 1
    assert "World of Warcraft: Forever has no actions" in capsys.readouterr().out


def test_a_keybind_change_warms_the_brain_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """#60: ``_refresh_keybinds`` never asked for a warm-up, so the first request after a
    rebind was about 3 s cold. Only a change asks."""
    import asyncio

    monkeypatch.setattr(serving, "KEYBIND_REFRESH_SECONDS", 0.0)
    changes = iter([False, True, False])
    store = SimpleNamespace(refresh=lambda: next(changes, False), last_error=None)
    warmed: list[bool] = []

    async def scenario() -> None:
        changed = asyncio.Event()

        def warm() -> None:
            warmed.append(True)
            changed.set()

        refresher = asyncio.create_task(
            serving._refresh_keybinds(store, warm)  # pyright: ignore[reportPrivateUsage, reportArgumentType]
        )
        await changed.wait()
        await asyncio.sleep(0.01)  # the third read, unchanged, asks for nothing
        refresher.cancel()

    asyncio.run(asyncio.wait_for(scenario(), 5))
    assert warmed == [True]


def test_a_run_of_rebinds_warms_the_brain_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """#352: the game writes the file once per rebind, and each change warmed the brain."""
    import asyncio

    monkeypatch.setattr(serving, "KEYBIND_REFRESH_SECONDS", 0.0)
    changes = iter([True, True, True, False])
    reads: list[bool] = []
    enough: asyncio.Event | None = None

    def refresh() -> bool:
        reads.append(True)
        if len(reads) >= 8 and enough is not None:
            enough.set()
        return next(changes, False)

    store = SimpleNamespace(refresh=refresh, last_error=None)
    warmed: list[bool] = []

    async def scenario() -> None:
        nonlocal enough
        enough = asyncio.Event()
        refresher = asyncio.create_task(
            serving._refresh_keybinds(store, lambda: warmed.append(True))  # pyright: ignore[reportPrivateUsage, reportArgumentType]
        )
        await enough.wait()
        refresher.cancel()

    with caplog.at_level("INFO", logger="tycho"):
        asyncio.run(asyncio.wait_for(scenario(), 5))
    assert warmed == [True]
    assert caplog.text.count("Keybinds changed in game") == 1


# --- The voice (#242) ------------------------------------------------------------------


def _voice_check(monkeypatch: pytest.MonkeyPatch, availability: str, reason: str = "") -> list[str]:
    from tycho.voice import voices

    asked: list[str] = []

    def check(key: str, voice: voices.Voice) -> voices.Checked:
        asked.append(voice.id)
        return voices.Checked(availability, reason)  # pyright: ignore[reportArgumentType]

    monkeypatch.setattr(voice_choice, "elevenlabs_key", lambda: "sk_test")
    monkeypatch.setattr(doctor, "elevenlabs_key", lambda: "sk_test")
    monkeypatch.setattr(voices, "check", check)
    monkeypatch.setattr(voice_choice, "voice_now", None)
    return asked


def test_a_missing_voice_falls_back_to_george_on_flash_before_the_first_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from tycho.voice import voices
    from tycho.voice.elevenlabs import ElevenLabsSpeaker

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    asked = _voice_check(monkeypatch, "missing", "The Ship's Mind isn't available to your key")
    told: list[str] = []
    with caplog.at_level(logging.INFO, logger="tycho"):
        speaker = voice_choice.load_speaker(
            settings.Settings(voice="The Ship's Mind"), on_fallback=told.append
        )
    assert asked == [voices.SHIPS_MIND]
    assert isinstance(speaker, ElevenLabsSpeaker)
    assert speaker.voice == voices.DEFAULT
    assert "George on Flash v2.5" in caplog.text
    (said,) = told
    assert "George on Flash v2.5" in said
    # The window's status shows what the running Tycho chose, without asking again.
    finding = doctor.voice_finding(settings.Settings(voice="The Ship's Mind"), quick=True)
    assert finding.level == "warn"
    assert asked == [voices.SHIPS_MIND]


def test_the_start_log_names_the_voice_actually_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from tycho.voice.elevenlabs import ElevenLabsSpeaker

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    _voice_check(monkeypatch, "available")
    told: list[str] = []
    with caplog.at_level(logging.INFO, logger="tycho"):
        speaker = voice_choice.load_speaker(
            settings.Settings(voice="Sarah"), on_fallback=told.append
        )
    assert isinstance(speaker, ElevenLabsSpeaker)
    assert speaker.voice.name == "Sarah"
    assert "Voice: ElevenLabs, Sarah on v4 Turbo" in caplog.text
    assert "Ship's Mind" not in caplog.text
    assert told == []


def test_a_voice_that_couldnt_be_checked_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A key allowed only text-to-speech can't read voices; the first line still falls back.
    from tycho.voice.elevenlabs import ElevenLabsSpeaker

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    _voice_check(monkeypatch, "unknown", "your key isn't allowed to read voices")
    speaker = voice_choice.load_speaker(settings.Settings(voice="The Ship's Mind"))
    assert isinstance(speaker, ElevenLabsSpeaker)
    assert speaker.voice.name == "The Ship's Mind"


@pytest.mark.parametrize(
    ("availability", "level", "words"),
    [
        ("available", "ok", "ElevenLabs, George on Flash v2.5"),
        ("missing", "warn", "so Tycho speaks as George on Flash v2.5"),
    ],
)
def test_tycho_check_names_the_voice_and_warns_if_its_missing(
    monkeypatch: pytest.MonkeyPatch, availability: str, level: str, words: str
) -> None:
    asked = _voice_check(monkeypatch, availability, "The Ship's Mind isn't available to your key")
    voice = "George" if availability == "available" else "The Ship's Mind"
    finding = doctor.voice_finding(settings.Settings(voice=voice), quick=False)
    assert (finding.what, finding.level) == ("Voice", level)
    assert words in finding.detail
    assert len(asked) == 1
    # The quick checks (the window's) never ask ElevenLabs.
    quick = doctor.voice_finding(settings.Settings(voice=voice), quick=True)
    assert quick.level == "ok"
    assert len(asked) == 1


def test_a_stored_voice_key_with_a_hidden_character_is_no_key_not_a_failed_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # httpx2 encodes headers when the client is built: a zero-width space pasted with an
    # older key stopped Tycho starting (#246, the #247 review).
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    def stored(name: str) -> str:
        return "sk_" + "a" * 30 + "\u200b"

    monkeypatch.setattr(cli.credentials, "get", stored)
    doing: list[str] = []
    with caplog.at_level(logging.WARNING, logger="tycho"):
        assert voice_choice.load_speaker(settings.Settings(), doing=doing.append) is None
    assert "invisible" in caplog.text
    assert doing == []  # nothing to check, so the starting star doesn't say so


def test_the_starting_star_says_when_the_voice_is_being_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    _voice_check(monkeypatch, "available")
    doing: list[str] = []
    assert voice_choice.load_speaker(settings.Settings(), doing=doing.append) is not None
    assert doing == ["Checking your voice"]
    assert voice_choice.load_speaker(settings.Settings(voice_volume=0), doing=doing.append) is None
    assert doing == ["Checking your voice"]


def test_a_stored_anthropic_key_with_a_hidden_character_is_no_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Stored before `tycho key set` refused such a key, it went on to the SDK, which can't
    # put it in a header (#248, from the #247 review). Now it counts as no key, with a warning.
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    def stored(name: str) -> str:
        return "sk-ant-api03-" + "a" * 30 + "\u200b"

    monkeypatch.setattr(cli.credentials, "get", stored)
    with caplog.at_level(logging.WARNING, logger="tycho"):
        assert brain_choice.anthropic_key() is None
    assert "Anthropic key has a character keys don't have" in caplog.text
    assert "tycho key set anthropic" in caplog.text
    monkeypatch.setattr(checks, "find_install", _no_game)
    cli.main(["check", "--quick", "--json"])
    brain = {f["what"]: f for f in json.loads(capsys.readouterr().out)["findings"]}["Brain"]
    assert brain["level"] == "warn"


@pytest.mark.parametrize(
    ("name", "key", "what"),
    [
        ("anthropic", "sk-ant-api03-" + "a" * 30 + "\u200b", "Brain"),
        ("elevenlabs", "sk_" + "a" * 30 + "\u200b", "Voice"),
    ],
)
def test_tycho_check_says_a_stored_key_is_unusable_not_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    name: str,
    key: str,
    what: str,
) -> None:
    # "no Anthropic key" sent the player looking for a key that was there: the fix is to
    # store it again (#250).
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    def stored(asked: str) -> str | None:
        return key if asked == name else None

    monkeypatch.setattr(cli.credentials, "get", stored)
    monkeypatch.setattr(checks, "find_install", _no_game)
    cli.main(["check", "--quick", "--json"])
    finding = {f["what"]: f for f in json.loads(capsys.readouterr().out)["findings"]}[what]
    assert finding["level"] == "warn"
    assert "stored but unusable" in finding["detail"]
    assert "no " + ("Anthropic" if name == "anthropic" else "ElevenLabs") not in finding["detail"]
    assert f"key set {name}" in finding["fix"]


def test_check_reads_no_fleet_for_a_game_without_one(monkeypatch: pytest.MonkeyPatch) -> None:
    # #413, as #339: World of Warcraft: Forever names no fleet, so no fleet file is read.
    def never(_pack: object) -> Iterator[Finding]:
        raise AssertionError("a fleet check for a game without a fleet")

    monkeypatch.setattr(doctor, "fleet_findings", never)
    findings = list(doctor.checks(settings.Settings(game="wow-forever"), quick=True, ask=False))
    assert findings


def test_bind_second_adds_a_stick_button_and_remove_second_takes_it_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#621: `tycho bind --second` keeps the first button and doesn't take it as the second."""
    from tycho.ptt import monitor

    monkeypatch.setenv("TYCHO_CONFIG_DIR", str(tmp_path))
    settings.save(settings.Settings(push_to_talk="mouse:0x06"))
    stick = Binding(DeviceKind.JOYSTICK, 2, "vkb-l")
    ignored: list[frozenset[Binding]] = []

    def capture(sources: object, *, ignore: frozenset[Binding], timeout: float) -> Binding:
        ignored.append(ignore)
        return stick

    def no_sources(*bindings: Binding | None) -> list[object]:
        return []

    monkeypatch.setattr(start_bind, "input_sources", no_sources)
    monkeypatch.setattr(monitor, "capture_binding", capture)
    assert cli.main(["bind", "--second"]) == 0
    assert Binding.parse("mouse:0x06") in ignored[0]
    assert settings.load().push_to_talk == "mouse:0x06"
    assert settings.load().push_to_talk_2 == str(stick)
    assert "second push-to-talk button is now joystick button 3" in capsys.readouterr().out
    assert cli.main(["bind", "--remove-second"]) == 0
    assert settings.load().push_to_talk_2 is None


def test_check_gives_each_push_to_talk_button_its_own_conflict_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#629: a mouse button that's free in game was hidden behind the stick button's
    "not checked yet". A stick button is checked too now (#622)."""

    def game(*_args: object, **_kwargs: object) -> Iterator[Finding]:
        yield from ()
        return SimpleNamespace()  # a store: conflict_warnings is a stand-in below

    def free(_binding: Binding, _store: object) -> list[str]:
        return []

    monkeypatch.setattr(doctor, "game_findings", game)
    monkeypatch.setattr(doctor, "conflict_warnings", free)
    both = settings.Settings(push_to_talk="mouse:0x06", push_to_talk_2="joystick:vkb-l:3")
    lines = [
        f.detail
        for f in doctor.checks(both, quick=True, ask=False)
        if f.what == "Push-to-talk conflict"
    ]
    assert lines == [
        "Mouse side (forward): not bound to anything in game",
        "joystick button 4: not bound to anything in game",
    ]


def test_bind_doesnt_take_the_second_button_as_the_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#629: `tycho bind` and the app agree: the other push-to-talk button, pressed out of
    habit, is never taken, so the two can't end up the same."""
    from tycho.ptt import monitor

    monkeypatch.setenv("TYCHO_CONFIG_DIR", str(tmp_path))
    stick = "joystick:vkb-l:3"
    settings.save(settings.Settings(push_to_talk="mouse:0x06", push_to_talk_2=stick))
    ignored: list[frozenset[Binding]] = []

    def capture(sources: object, *, ignore: frozenset[Binding], timeout: float) -> Binding:
        ignored.append(ignore)
        return Binding.parse("mouse:0x05")

    def no_sources(*bindings: Binding | None) -> list[object]:
        return []

    monkeypatch.setattr(start_bind, "input_sources", no_sources)
    monkeypatch.setattr(monitor, "capture_binding", capture)
    assert cli.main(["bind"]) == 0
    assert Binding.parse(stick) in ignored[0]
    assert "joystick button 4 is your second push-to-talk button" in capsys.readouterr().out
    assert settings.load().push_to_talk == "mouse:0x05"
    assert settings.load().push_to_talk_2 == stick


@pytest.mark.parametrize("keys", [True, False])
def test_check_says_when_there_are_too_many_sequences_to_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, keys: bool
) -> None:
    # #640: past brain.tools.NAMES_BUDGET, run_sequence stops listing the names.
    monkeypatch.setenv("TYCHO_CONFIG_DIR", str(tmp_path))
    one = (
        '[[sequence]]\nid = "my_own_sequence_{n}"\nsay = ["my own {n}"]\nsteps = ["flight_ready"]\n'
    )
    (tmp_path / "commands.toml").write_text("".join(one.format(n=n) for n in range(60)), "utf-8")
    details: list[str] = []
    current = settings.load().model_copy(update={"key_actions": keys})
    for finding in doctor.checks(current, quick=True):
        if finding.what == "Your commands":
            details.append(finding.detail)
        elif details:
            break
    # With key actions off the brain gets no run_sequence, so there's nothing to say (#702).
    assert (doctor.TOO_MANY_SEQUENCES in details) is keys
