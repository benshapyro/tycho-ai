"""Switching games by itself (#481, ADR 18's amendment of 13 December 2026): each pack
names its game's programs; another known game in front for a few seconds, while Tycho
is idle, saves the game and starts Tycho again for it, which then says so once."""

# pyright: reportPrivateUsage=false

import asyncio
import contextlib
import shutil
from pathlib import Path
from typing import Any

import pytest

from tests.fakes.fake_pack import ADVISOR, REGISTRY, advisor_pack, fake_pack
from tycho import cli, settings
from tycho.packs import STAR_CITIZEN, PackError, built_in, installed, load_pack
from tycho.runtime import console, switching
from tycho.runtime.switching import HOLD_SECONDS, GameSwitch, known_programs
from tycho.settings import Settings
from tycho.start import run as start_run
from tycho.start.serve import serve

GAMES = {"starcitizen.exe": "star-citizen", "fakeadvisor.exe": "fake-advisor"}


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


class Watch:
    """A ``GameSwitch`` on Star Citizen, with everything it calls recorded."""

    def __init__(self, *, busy: bool = False, **options: Any) -> None:
        self.clock = Clock()
        self.busy = busy
        self.saved: list[str] = []
        self.said: list[str] = []
        self.restarts = 0
        self.switch = GameSwitch(
            GAMES,
            "star-citizen",
            front=lambda: "",
            busy=lambda: self.busy,
            say=self._say,
            save=self.saved.append,
            clock=self.clock,
            **options,
        )
        self.switch.restart = self._restart

    def _say(self, line: str) -> bool:
        self.said.append(line)
        return True

    def _restart(self) -> bool:
        self.restarts += 1
        return True

    def look(self, program: str, after: float = 1.0) -> str | None:
        self.clock.now += after
        return self.switch.step(program)

    def hold(self, program: str, seconds: float) -> str | None:
        """``program`` in front for ``seconds``, looked at once a second."""
        switched = self.look(program, 0.0)
        for _ in range(int(seconds)):
            switched = self.look(program) or switched
        return switched


# --- When it switches -------------------------------------------------------------------


def test_another_game_in_front_for_five_seconds_switches_to_it() -> None:
    watch = Watch()
    assert watch.hold("FakeAdvisor.exe", HOLD_SECONDS - 1) is None  # not yet
    assert watch.saved == []
    assert watch.restarts == 0
    assert watch.look("FakeAdvisor.exe") == "fake-advisor"
    assert watch.saved == ["fake-advisor"]  # saved first: the restart reads the settings
    assert watch.restarts == 1
    assert watch.switch.switched == "fake-advisor"
    assert watch.look("StarCitizen.exe") is None  # once: the restart is on its way
    assert watch.restarts == 1


def test_program_names_are_matched_in_any_case() -> None:
    assert Watch().hold("FAKEADVISOR.EXE", HOLD_SECONDS) == "fake-advisor"


def test_a_moment_away_starts_the_count_again() -> None:
    watch = Watch()
    watch.hold("FakeAdvisor.exe", HOLD_SECONDS - 1)
    watch.look("Discord.exe")  # alt-tabbed away: no game in front
    assert watch.hold("FakeAdvisor.exe", HOLD_SECONDS - 1) is None
    assert watch.look("FakeAdvisor.exe") == "fake-advisor"


def test_the_game_tycho_is_on_or_a_program_that_s_no_game_never_switches() -> None:
    watch = Watch()
    assert watch.hold("StarCitizen.exe", 60) is None
    assert watch.hold("Discord.exe", 60) is None
    assert watch.hold("", 60) is None  # nothing in front, or Windows didn't say
    assert watch.saved == []
    assert watch.restarts == 0


def test_it_never_switches_while_tycho_is_busy_and_waits_until_it_isn_t() -> None:
    # Busy is a request, a confirmation, a sequence, Tycho speaking, or paused.
    watch = Watch(busy=True)
    assert watch.hold("FakeAdvisor.exe", 30) is None
    assert watch.saved == []
    watch.busy = False
    assert watch.look("FakeAdvisor.exe") == "fake-advisor"


def test_turned_off_it_never_switches_and_turned_on_it_starts_counting_afresh() -> None:
    watch = Watch(on=False)
    assert watch.hold("FakeAdvisor.exe", 30) is None
    watch.switch.turn_on(True)
    assert watch.hold("FakeAdvisor.exe", HOLD_SECONDS - 1) is None
    assert watch.look("FakeAdvisor.exe") == "fake-advisor"
    watch = Watch()
    watch.switch.turn_on(False)
    assert watch.hold("FakeAdvisor.exe", 30) is None


def test_a_game_that_didn_t_start_this_run_isn_t_switched_to_again() -> None:
    watch = Watch(skip=frozenset({"fake-advisor"}))
    assert watch.hold("FakeAdvisor.exe", 30) is None
    assert watch.saved == []


def test_without_a_way_to_restart_nothing_is_saved() -> None:
    # No tray (a terminal `tycho run`): saving the game would change it with nothing
    # to start it, so it never switches.
    watch = Watch()
    watch.switch.restart = None
    assert watch.hold("FakeAdvisor.exe", 30) is None
    assert watch.saved == []


def test_a_game_it_can_t_save_stops_the_watch_and_keeps_the_game() -> None:
    def broken(_game: str) -> None:
        raise settings.SettingsError("settings.toml has a problem")

    watch = Watch()
    watch.switch._save = broken
    assert watch.hold("FakeAdvisor.exe", 30) is None
    assert watch.restarts == 0
    assert not watch.switch.on


def test_it_notes_whether_tycho_s_window_was_open() -> None:
    watch = Watch()
    watch.switch.window_open = lambda: True
    watch.hold("FakeAdvisor.exe", HOLD_SECONDS)
    assert watch.switch.reopen


def test_after_a_switch_tycho_says_so_once_when_it_s_idle() -> None:
    watch = Watch(busy=True, arrived="Switched to Fake Advisor.")
    watch.look("")
    assert watch.said == []  # not over the player
    watch.busy = False
    watch.look("")
    watch.look("")
    assert watch.said == ["Switched to Fake Advisor."]


def test_the_watch_runs_on_the_voice_loop_until_it_switches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(switching, "STEP_SECONDS", 0.0)
    fronts = iter(["Discord.exe", "Oops"] + ["FakeAdvisor.exe"] * 10)

    def front() -> str:
        watch.clock.now += 1.0  # a second between looks
        program = next(fronts)
        if program == "Oops":
            raise OSError("Windows didn't say")  # logged; the watch goes on
        return program

    watch = Watch()
    watch.switch._front = front
    asyncio.run(asyncio.wait_for(watch.switch.run(), 5))
    assert watch.switch.switched == "fake-advisor"


def test_serve_runs_the_watch_beside_the_session(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_guard(*_args: object, **_kwargs: object) -> contextlib.nullcontext[None]:
        return contextlib.nullcontext()

    monkeypatch.setattr(console, "CloseGuard", no_guard)

    class Session:
        async def run(self, stop: asyncio.Event) -> None:
            await asyncio.sleep(0.05)

    class Switch:
        ran = False

        async def run(self) -> None:
            Switch.ran = True
            await asyncio.Event().wait()  # cancelled when the session ends

    asyncio.run(serve(Session(), None, switch=Switch()))  # type: ignore[arg-type]
    assert Switch.ran


# --- Which programs are which game --------------------------------------------------------


def test_a_pack_with_key_actions_has_its_window_as_its_first_program() -> None:
    assert built_in(STAR_CITIZEN).programs == ("StarCitizen.exe",)
    assert fake_pack().programs == ("FakeGame.exe",)


def test_an_advisor_pack_names_its_programs_without_a_window() -> None:
    pack = advisor_pack()
    assert pack.window is None  # it still can't press, look or plot
    assert pack.programs == ("FakeAdvisor.exe",)


def _advisor(tmp_path: Path, programs: str) -> Path:
    folder = tmp_path / "fake-advisor"
    shutil.copytree(Path(str(ADVISOR)), folder)
    toml = folder / "pack.toml"
    text = toml.read_text(encoding="utf-8")
    toml.write_text(text.replace('programs = ["FakeAdvisor.exe"]', programs), encoding="utf-8")
    return folder


@pytest.mark.parametrize(
    "programs",
    [
        'programs = ["C:\\\\Games\\\\Fake.exe"]',  # a path, not a name
        'programs = ["Fake"]',
        'programs = [""]',
        'programs = "Fake.exe"',
    ],
)
def test_programs_must_be_program_names(tmp_path: Path, programs: str) -> None:
    with pytest.raises(PackError, match="programs"):
        load_pack(_advisor(tmp_path, programs), built_in=False, registry=REGISTRY)


def test_a_program_named_twice_counts_once(tmp_path: Path) -> None:
    folder = _advisor(tmp_path, 'programs = ["Fake.exe", "FAKE.EXE", "Fake Launcher.exe"]')
    pack = load_pack(folder, built_in=False, registry=REGISTRY)
    assert pack.programs == ("Fake.exe", "Fake Launcher.exe")


def test_no_two_built_in_games_share_a_program() -> None:
    seen: dict[str, str] = {}
    for game in installed():
        for program in built_in(game).programs:
            assert seen.setdefault(program.lower(), game) == game, program


def test_a_program_two_packs_name_belongs_to_the_first() -> None:
    games = known_programs({"one": ("Game.exe",), "two": ("GAME.exe", "Two.exe")})
    assert games == {"game.exe": "one", "two.exe": "two"}


# --- The setting ---------------------------------------------------------------------------


def test_switching_is_on_by_default_and_never_changes_by_voice() -> None:
    assert Settings().switch_games is True
    assert settings.rule("switch_games")["voice"] == "no"  # nothing said changes the game


def test_an_old_settings_file_switches(tmp_path: Path) -> None:
    path = tmp_path / "settings.toml"
    path.write_text('game = "star-citizen"\n', encoding="utf-8")
    assert settings.load(path).switch_games is True


# --- Starting again for the new game -------------------------------------------------------


@pytest.fixture
def saved(monkeypatch: pytest.MonkeyPatch) -> dict[str, Settings]:
    now = {"settings": Settings()}

    def load(*_: object) -> Settings:
        return now["settings"]

    def no_update_check(_current: Settings) -> None:
        return None

    monkeypatch.setattr(cli.settings, "load", load)
    monkeypatch.setattr(start_run, "start_update_check", no_update_check)
    return now


def test_a_switch_starts_tycho_again_for_the_new_game_which_says_so(
    saved: dict[str, Settings], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    starts: list[tuple[str, bool, str]] = []
    answers = [start_run.SWITCHED, 0]

    def start(current: Settings, **options: Any) -> int:
        starts.append((current.game, bool(options["reopen"]), options["arrived"]))
        if answers[0] == start_run.SWITCHED:
            saved["settings"] = Settings(game="wow-forever")  # as the watch saved it
        return answers.pop(0)

    monkeypatch.setattr(start_run, "_start", start)
    assert start_run._run(Settings(), tmp_path / "log", window=False) == 0
    assert starts == [
        ("star-citizen", False, ""),
        # The window was closed, so it stays closed; Tycho says where it is, once.
        ("wow-forever", False, "Switched to World of Warcraft: Forever."),
    ]


def test_a_switch_with_tycho_s_window_open_opens_it_again(
    saved: dict[str, Settings], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reopened: list[bool] = []
    answers = [start_run.SWITCHED_OPEN, 0]

    def start(current: Settings, **options: Any) -> int:
        reopened.append(bool(options["reopen"]))
        return answers.pop(0)

    monkeypatch.setattr(start_run, "_start", start)
    start_run._run(Settings(), tmp_path / "log", window=False)
    assert reopened == [False, True]


def test_a_game_picked_in_the_window_isn_t_announced(
    saved: dict[str, Settings], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    arrived: list[str] = []
    answers = [start_run.RESTART, 0]

    def start(current: Settings, **options: Any) -> int:
        arrived.append(options["arrived"])
        saved["settings"] = Settings(game="wow-forever")
        return answers.pop(0)

    monkeypatch.setattr(start_run, "_start", start)
    start_run._run(Settings(), tmp_path / "log", window=False)
    assert arrived == ["", ""]  # the player picked it: they know


def test_a_game_switched_to_that_won_t_start_is_skipped_from_then_on(
    saved: dict[str, Settings], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    starts: list[tuple[str, frozenset[str], str]] = []
    answers = [start_run.SWITCHED, "fail", 0]

    def start(current: Settings, **options: Any) -> int:
        starts.append((current.game, options["skip"], options["arrived"]))
        answer = answers.pop(0)
        if answer == start_run.SWITCHED:
            saved["settings"] = Settings(game="wow-forever")
        if answer == "fail":
            raise FileNotFoundError("its folder isn't there")
        return int(answer)

    def update(changes: dict[str, object], *_: object) -> None:
        saved["settings"] = Settings(**changes)  # type: ignore[arg-type]

    monkeypatch.setattr(cli.settings, "update", update)
    monkeypatch.setattr(start_run, "_start", start)
    assert start_run._run(Settings(), tmp_path / "log", window=False) == 0
    games = [game for game, _, _ in starts]
    assert games == ["star-citizen", "wow-forever", "star-citizen"]
    # Back on Star Citizen, it won't switch to the game that failed until Tycho starts
    # afresh, or it would try again every few seconds; and it doesn't say "Switched".
    assert starts[-1][1] == frozenset({"wow-forever"})
    assert starts[-1][2] == ""
