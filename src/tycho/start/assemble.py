"""The session, wired the way ``tycho run`` wires it for the chosen game: the pack, its
keybinds, the speech model, the commands. Out of ``app.py`` (#398)."""

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from tycho import paths
from tycho.callouts import turned_on
from tycho.commands import CommandFileError, CommandMatcher
from tycho.games import find_install, load_keys
from tycho.keybinds import Keybinds
from tycho.packs import GameKeys, GamePack, as_run, built_in
from tycho.ptt.binding import Binding
from tycho.ptt.conflicts import conflict_warnings
from tycho.ptt.devices import input_sources
from tycho.ptt.monitor import PushToTalk
from tycho.settings import Settings
from tycho.situation import Situation
from tycho.stt import PARAKEET_V2, PARAKEET_V2_INT8, ModelError, ModelStore, speech_models
from tycho.stt.choice import device_choice, device_name, gpu_hint

if TYPE_CHECKING:
    from tycho.address import Address
    from tycho.audio.source import AudioSource
    from tycho.brain.lookups import Lookup
    from tycho.input import FocusCheck, KeySender, Presser
    from tycho.learning import Learning
    from tycho.runtime import (
        ActionLog,
        Brain,
        Camera,
        Display,
        Feedback,
        GameState,
        Result,
        Session,
        Speaker,
        Transcriber,
    )
    from tycho.runtime.callouts import Callouts
    from tycho.runtime.look import Eyes
    from tycho.runtime.mapports import Clicker, ScreenReader
    from tycho.runtime.plotting import FailedRoute, Plotter
    from tycho.runtime.ports import Teacher
    from tycho.runtime.switching import GameSwitch
    from tycho.stt.parakeet import ParakeetTranscriber

log = logging.getLogger("tycho")


def game_pack(current: Settings) -> GamePack:
    """The game the settings pick (ADR 18), as the player's ``key_actions`` runs it (#191),
    named in the log with its version, its mode and the hash of its briefing, so a bug
    report or a score says which pack it came from."""
    from tycho.brain.briefing import instructions_hash

    pack = as_run(built_in(current.game), key_actions=current.key_actions)
    log.info(
        "Game: %s, pack %s, key actions %s (briefing %s)",
        pack.name,
        pack.version,
        "off" if pack.safety.keys_off else "on",
        instructions_hash(pack),
    )
    return pack


def load_keybinds(current: Settings, bindings: Sequence[Binding]) -> GameKeys:
    install = find_install(current)
    store = load_keys(install)
    log.info("Keybinds: %d actions from %s", len(store.keybinds), install.folder)
    for binding in bindings:
        for warning in conflict_warnings(binding, store):
            log.warning("%s", warning)
    return store


def load_transcriber(
    current: Settings, doing: Callable[[str], None] | None = None
) -> ParakeetTranscriber:
    """``doing`` hears what's happening, for the star of a Tycho with no terminal."""
    from tycho.stt.parakeet import ParakeetTranscriber

    choice = device_choice(current)
    store = ModelStore(paths.models_dir())
    for spec in speech_models(choice.device):
        try:
            store.ensure(spec, download_progress(doing=doing))
        except ModelError as e:
            # Upgraded offline (#480): the full model is here, so start on it, on the
            # processor, and fetch the 8-bit copy at a later start.
            if spec != PARAKEET_V2_INT8 or not store.ready(PARAKEET_V2):
                raise
            log.warning("%s Using the full speech model until then.", e)
    if doing is not None:
        doing("Loading the speech model")
    log.info("Speech recognition on the %s: %s", device_name(choice.device), choice.reason)
    started = time.monotonic()
    transcriber = ParakeetTranscriber.load(store.folder(PARAKEET_V2), choice.device)
    log.info("Speech model ready in %.1f s", time.monotonic() - started)
    wanted = current.transcription_device == "gpu"
    if transcriber.device == "cpu" and wanted and (hint := gpu_hint()):
        log.info("%s", hint)
    return transcriber


class SpeechModel:
    """The speech model, loaded at the first start and kept for every start after it in
    the same Tycho: a game switch (#481) or a restart from the window (#295). Loading it
    took 13.7 to 15.9 s of a 16.8 s start on the maintainer's PC (26 and 27 Nov 2026), and
    a restart used to pay it again. It loads again only when ``transcription_device``
    changes; the transcriber handles a graphics card that fails mid-session itself."""

    def __init__(
        self, load: Callable[[Settings, Callable[[str], None] | None], Transcriber] | None = None
    ) -> None:
        self._load = load or load_transcriber
        self._kept: tuple[str, Transcriber] | None = None

    def get(self, current: Settings, doing: Callable[[str], None] | None = None) -> Transcriber:
        setting = current.transcription_device
        if self._kept is not None and self._kept[0] == setting:
            log.info("Speech model kept from the last start")
            return self._kept[1]
        self._kept = None  # let go of the old one first: two copies never sit in memory
        transcriber = self._load(current, doing)
        self._kept = (setting, transcriber)
        return transcriber


def load_commands(pack: GamePack) -> CommandMatcher:
    """The game's built-in commands plus the player's own file for that game. A broken
    file is reported and skipped, so a typo never stops Tycho starting."""
    try:
        matcher = CommandMatcher.default(paths.commands_file(pack.id), pack=pack)
    except CommandFileError as e:
        log.warning("Your commands file can't be used, so only the built-in ones are: %s", e)
        return CommandMatcher.default(pack=pack)
    for warning in matcher.warnings:
        log.warning("Your commands file: %s", warning)
    return matcher


def learning_for(
    pack: GamePack, matcher: CommandMatcher, display: Display | None, *, spoken: bool
) -> Learning | None:
    """Learning the player's own words for ``pack``'s commands (#51), around the
    session's ``matcher``; None for a game Tycho presses nothing in. What they accept
    goes into their commands file, by the Commands page's own checked write."""
    from tycho import learning
    from tycho.desktop.commands import Commands

    file = paths.commands_file(pack.id)
    editor = Commands(file, lambda: None, pack)
    declined = paths.learning_file(pack.id)
    return learning.start(matcher, pack, editor, file, declined, display=display, spoken=spoken)


def build_session(
    current: Settings,
    bindings: Sequence[Binding],
    store: GameKeys | None,
    transcriber: Transcriber,
    *,
    audio: AudioSource,
    sender: KeySender,
    focus: FocusCheck,
    feedback: Feedback,
    game_state: GameState | None = None,
    action_log: ActionLog | None = None,
    make_brain: Callable[[CommandMatcher, Sequence[Lookup]], Brain | None] | None = None,
    speaker: Speaker | None = None,
    on_result: Callable[[Result], None] | None = None,
    address: Address | None = None,
    display: Display | None = None,
    camera: Camera | None = None,
    reader: ScreenReader | None = None,
    clicker: Clicker | None = None,
    scan_reader: ScreenReader | None = None,
    record: FailedRoute | None = None,
    push_to_talk: PushToTalk | None = None,
    pack: GamePack,
    matcher: CommandMatcher | None = None,
    teacher: Teacher | None = None,
) -> Session:
    """The talking loop, wired the way ``tycho run`` wires it, for ``pack``'s game: its
    commands, words and safety lists, which say whether key actions are off (#191).
    ``store`` is None for a pack with no keybinds part. ``camera``: the game window's,
    for a pack that can look (its ``look`` phrases, #31). ``reader``, ``clicker``: the
    game window's words and clicks, for a pack that plots routes (its ``[route]``, #588);
    ``make_brain`` gets the route's look-up, if the pack gives the brain one (#647).
    ``scan_reader``: the game window's words, for a pack whose scan table names look
    phrases (``signatures.toml``, #691).
    ``record``: told when a route fails on the map (``TYCHO_ROUTE_RECORD``).
    ``push_to_talk``: the buttons' listener, if the caller keeps it to change them while
    Tycho runs (#646); otherwise one for ``bindings``. ``matcher``: the commands, if the
    caller loaded them to share (``learning_for``); ``teacher``: teaching by voice (#51)."""
    from tycho.input import Presser
    from tycho.lexicon import Lexicon
    from tycho.runtime import Session

    if game_state is None:
        game_state = game_state_for(pack, store)
    matcher = matcher or load_commands(pack)
    keybinds = (lambda: store.keybinds) if store is not None else lambda: NO_KEYBINDS
    presser = Presser(sender, focus, game=pack.name)
    called = (lambda: address.name) if address is not None else (lambda: "")
    plotter = plotter_for(pack, game_state, reader, clicker, keybinds, presser, called, record)
    if plotter is not None and make_brain is not None:  # an unknown place goes to the brain
        plotter = replace(plotter, brain=True)
    tool = plotter.tool if plotter is not None and not pack.safety.keys_off else None
    extra = [tool] if tool is not None else []  # keys off: the brain explains the map
    return Session(
        audio=audio,
        push_to_talk=push_to_talk or PushToTalk(bindings, input_sources(*bindings)),
        transcriber=transcriber,
        lexicon=Lexicon.default(pack),
        matcher=matcher,
        keybinds=keybinds,
        presser=presser,
        feedback=feedback,
        game_state=game_state,
        action_log=action_log,
        brain=make_brain(matcher, extra) if make_brain is not None else None,
        speaker=speaker,
        brain_seconds=current.brain_seconds,
        search_seconds=_search_seconds(current.web_search_open)[0],
        search_limit=_search_seconds(current.web_search_open)[1],
        confirm_seconds=current.confirm_seconds,
        log_transcripts=current.keep_transcripts,
        on_result=on_result,
        address=called,
        display=display,
        safety_lists=pack.safety,
        eyes=eyes_for(pack, camera, scan_reader),
        looking=current.look_at_screen is True,
        plotter=plotter,
        teacher=teacher,
    )


def eyes_for(
    pack: GamePack, camera: Camera | None, scan_reader: ScreenReader | None
) -> Eyes | None:
    """What the session looks with: the pack's look phrases and its camera (#31), and its
    scan phrases with a reader, if it has both (#691). None for a pack that can't look."""
    from tycho.runtime.look import Eyes

    if camera is None or not pack.look:
        return None
    scans = pack.signatures.look if pack.signatures is not None and scan_reader else ()
    reader = scan_reader if scans else None
    return Eyes((*pack.look, *scans), camera, scans, reader)


def plotter_for(
    pack: GamePack,
    game_state: GameState | None,
    reader: ScreenReader | None,
    clicker: Clicker | None,
    keybinds: Callable[[], Keybinds],
    presser: Presser,
    address: Callable[[], str] = lambda: "",
    record: FailedRoute | None = None,
) -> Plotter | None:
    """Plotting a route on the game's map (#588), for a pack with a ``[route]`` table
    whose game state reads the log lines the flow needs."""
    from tycho.games import BUILT_IN
    from tycho.runtime.mapports import RouteLog
    from tycho.runtime.plotting import Plotter, RouteTool

    route = pack.route
    if route is None or reader is None or clicker is None or not isinstance(game_state, RouteLog):
        return None
    places = BUILT_IN.places[route.places]()
    tool = RouteTool(route.tool) if route.tool else None
    safety = pack.safety
    return Plotter(
        route,
        places,
        reader,
        clicker,
        game_state,
        keybinds,
        safety,
        presser,
        tool,
        address=address,
        record=record,
        system=lambda: system_of(game_state.situation()),
    )


SYSTEM = "system"
"""The kind of "now" a game state gives the player's star system under (Star Citizen's
``loglines.SYSTEM``, #656)."""


def system_of(situation: Situation) -> str | None:
    """The star system the game's log says the player is in, if it says (#656, #682)."""
    return next((now.name for now in situation.now if now.kind == SYSTEM and now.name), None)


def game_state_for(pack: GamePack, store: GameKeys | None) -> GameState | None:
    """The pack's game-state part (Star Citizen's Game.log), if it names one."""
    from tycho.games import BUILT_IN

    if store is None or pack.parts.game_state is None:
        return None
    return BUILT_IN.game_state[pack.parts.game_state](store.install.folder)


def watch_for_callouts(
    current: Settings, pack: GamePack, game_state: GameState | None, session: Session
) -> Callouts | None:
    """Speaking up (#4): the stage that watches the log for the kinds the player turned
    on, if the pack offers any and has a log to watch."""
    from tycho.runtime.callouts import Callouts

    if game_state is None or not pack.callouts:
        return None
    on = turned_on(current.callouts)
    return Callouts(game_state, pack.callouts, on, busy=session.busy, say=session.call_out)


def watch_for_games(
    current: Settings,
    pack: GamePack,
    session: Session,
    front: Callable[[], str],
    *,
    skip: frozenset[str] = frozenset(),
    arrived: str = "",
) -> GameSwitch:
    """Switching games by itself (#481): every game pack's programs, watched with
    ``front``, the name of the program in front. ``skip``: games that didn't start this
    run. ``arrived``: said once, as Tycho starts after switching."""
    from tycho import settings
    from tycho.packs import PackError, installed
    from tycho.runtime.switching import GameSwitch, known_programs

    programs: dict[str, tuple[str, ...]] = {}
    for game in installed():
        try:
            programs[game] = built_in(game).programs
        except PackError:
            log.exception("Game pack %s didn't load", game)
    return GameSwitch(
        known_programs(programs),
        pack.id,
        front=front,
        busy=session.busy,
        say=session.call_out,
        save=lambda game: settings.update({"game": game}),
        on=current.switch_games,
        skip=skip,
        arrived=arrived,
    )


def _search_seconds(open_web: bool) -> tuple[float, float]:
    """How long the brain has once a search starts, and the request's limit. The
    open-web fallback (#354) searches twice and reads pages: it gets longer."""
    from tycho.runtime import asking

    if open_web:
        return asking.OPEN_SEARCH_SECONDS, asking.OPEN_SEARCH_LIMIT
    return asking.SEARCH_SECONDS, asking.SEARCH_LIMIT


NO_KEYBINDS = Keybinds([])
"""A pack with no keybinds part's keys (an advisor, #191): none."""


def download_progress(
    what: str = "the speech model", doing: Callable[[str], None] | None = None
) -> Callable[[str, int, int], None]:
    """One line per file, updated in place, ending when the file is complete; and, with
    ``doing``, the same for the star's tooltip."""
    shown: dict[str, int] = {}

    def show(name: str, done: int, total: int) -> None:
        percent = 100 * done // total if total else 0
        if shown.get(name) == percent:
            return
        shown[name] = percent
        size = f"{done / 1e9:.2f} of {total / 1e9:.2f} GB" if total > 1e8 else ""
        end = "\n" if done >= total else ""
        line = f"  Downloading {what}: {name} {percent:3d}% {size}"
        print("\r" + line, end=end, flush=True)  # \r: overwrite the line in place
        if doing is not None and total > 1e8:  # the big file is the wait
            doing(f"Getting {what} ({total / 1e9:.1f} GB, once): {percent}%")

    return show
