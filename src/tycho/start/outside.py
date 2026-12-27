"""Changes made outside the running Tycho (#196; ADR 5: the file is "reloaded when it
changes").

The settings file and the player's commands file can change while Tycho runs: by
``tycho settings set`` or ``tycho phrases add`` from the player's agent (``cli.window``),
or by the player's own edit. Every few seconds the running Tycho looks at both, and a
changed one is read on a thread and taken up on the voice loop:

- A setting that applies ``now`` changes the running session, through the same live
  callbacks voice and the window use. One the session already has (the change was
  Tycho's own) is left alone: ``Tracked`` remembers what each callback last applied.
- A safeguard or a privacy choice going up or on (``spoken_settings.loosens``) waits for
  the next start. Nothing outside Tycho loosens a session that's running.
- Every other setting applies at the next start, as it always did. The log says so.
- The commands file's phrases are heard from the next request (``CommandMatcher.take``).

A file that can't be used changes nothing: the log says why, and Tycho goes on as it
was. So does one that's gone, empty or still being written. It presses nothing and says
nothing; it only changes what the next request finds.
"""

import asyncio
import logging
from collections.abc import Callable, Iterator, Mapping, MutableMapping
from pathlib import Path

from tycho import paths, settings
from tycho.commands import CommandFileError, CommandMatcher
from tycho.packs import GamePack
from tycho.settings import Settings, SettingsError
from tycho.spoken_settings import loosens

log = logging.getLogger("tycho")

LOOK_SECONDS = 2.0
"""How often to look for a change: the file's time and size, nothing more."""
BUTTONS = ("push_to_talk", "push_to_talk_2")
"""Applied together, as the window does: the session listens to both (#646)."""

type Apply = Callable[[object], None]
type Stamp = tuple[int, int] | None


class Tracked(MutableMapping[str, Apply]):
    """The live callbacks (``spoken_settings.Live``), remembering the value each one last
    applied: what the running session has, whoever changed it."""

    def __init__(self, first: Mapping[str, Apply] | None = None) -> None:
        self._callbacks: dict[str, Apply] = {}
        self.applied: dict[str, object] = {}
        for name, apply in (first or {}).items():
            self[name] = apply

    def __setitem__(self, name: str, apply: Apply) -> None:
        def remembering(value: object) -> None:
            apply(value)
            self.applied[name] = value

        self._callbacks[name] = remembering

    def __getitem__(self, name: str) -> Apply:
        return self._callbacks[name]

    def __delitem__(self, name: str) -> None:
        del self._callbacks[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self._callbacks)

    def __len__(self) -> int:
        return len(self._callbacks)


class Outside:
    def __init__(
        self,
        started: Settings,
        live: Tracked,
        matcher: CommandMatcher,
        pack: GamePack,
        *,
        settings_file: Path | None = None,
        commands_file: Path | None = None,
    ) -> None:
        """``started``: the settings this Tycho started with. ``matcher``: the session's
        own, which takes the commands file's phrases when it changes."""
        self._started = self._seen = started
        self._live, self._matcher, self._pack = live, matcher, pack
        self._settings_file = settings_file or paths.settings_file()
        self._commands_file = commands_file or paths.commands_file(pack.id)
        self._stamps: dict[Path, Stamp] = {self._commands_file: _stamp(self._commands_file)}
        """Each file as last looked at. The commands file was read just before this
        (``matcher``); the settings were read long before, when Tycho began to start,
        so the first look reads them again: a change made meanwhile isn't missed."""

    async def run(self) -> None:
        """Look now and then, until cancelled. A failure is logged and the looking goes on."""
        while True:
            await asyncio.sleep(LOOK_SECONDS)
            try:
                await self.look()
            except Exception:
                log.exception("Couldn't look for changes to the settings or commands file")

    async def look(self) -> list[str]:
        """Take up what changed since the last look. The settings applied now, by name
        ("phrases" for the commands file), for the log and the tests."""
        taken: list[str] = []
        if await self._changed(self._settings_file):
            taken = await self._read()
        if await self._changed(self._commands_file) and await self._hear():
            taken.append("phrases")
        return taken

    async def _read(self) -> list[str]:
        """The settings file as it is now, taken up. A file that's gone, empty, or
        changing as it's read is someone part way through saving it: the defaults it
        would read as are nobody's choice (looking and history would go off for the
        whole session), so nothing changes, and the next look reads it again."""
        file = self._settings_file

        def load() -> tuple[Settings, Stamp]:
            return settings.load(file), _stamp(file)

        before = self._stamps.get(file)
        if before is None or before[1] == 0:
            return []
        try:
            now, after = await asyncio.to_thread(load)
        except SettingsError as e:
            log.warning("The settings file changed and can't be used; nothing changed: %s", e)
            return []
        if after != before:
            self._stamps.pop(file, None)  # look again
            return []
        return self._take(now)

    async def _changed(self, file: Path) -> bool:
        stamp = await asyncio.to_thread(_stamp, file)
        if file in self._stamps and self._stamps[file] == stamp:
            return False
        self._stamps[file] = stamp
        return True

    def _take(self, now: Settings) -> list[str]:
        before, self._seen = self._seen, now
        changed = [n for n in Settings.model_fields if getattr(now, n) != getattr(before, n)]
        taken: list[str] = []
        for name in changed:
            if name in BUTTONS or name == "version":
                continue
            value, has = getattr(now, name), self._has(name)
            if value == has:
                continue  # Tycho's own change, by voice or in the window: already in use
            apply = self._live.get(name) if settings.rule(name)["applies"] == "now" else None
            if apply is None:
                log.info("%s changed in the settings file; it applies when Tycho restarts", name)
            elif loosens(name, has, value):
                log.info(
                    "%s went up or on in the settings file; a running Tycho never loosens "
                    "that, so it applies when Tycho restarts",
                    name,
                )
            elif self._apply(name, apply, value):
                log.info("Setting changed outside Tycho: %s %r -> %r", name, has, value)
                taken.append(name)
        if any(name in BUTTONS for name in changed) and self._rebind(now):
            taken.append("push_to_talk")
        return taken

    def _has(self, name: str) -> object:
        """What the running session has for ``name``: what was last applied, else what
        it started with."""
        return self._live.applied.get(name, getattr(self._started, name))

    def _rebind(self, now: Settings) -> bool:
        buttons = (now.push_to_talk, now.push_to_talk_2)
        started = (self._started.push_to_talk, self._started.push_to_talk_2)
        apply = self._live.get("push_to_talk")
        if apply is None or buttons[0] is None:
            return False
        if buttons == self._live.applied.get("push_to_talk", started):
            return False
        return self._apply("push_to_talk", apply, buttons)

    def _apply(self, name: str, apply: Apply, value: object) -> bool:
        try:
            apply(value)
        except Exception:  # saved all the same: it applies at the next start
            log.exception("Couldn't apply %s from the settings file now", name)
            return False
        return True

    async def _hear(self) -> bool:
        """The commands file as it is now, loaded on a thread and taken on the loop. If
        it changed again while it was read, the next look takes that one instead: a
        phrase Tycho itself just learned is never put back to the file's older state."""
        file = self._commands_file

        def load() -> tuple[CommandMatcher, Stamp]:
            return CommandMatcher.default(file, pack=self._pack), _stamp(file)

        try:
            fresh, stamp = await asyncio.to_thread(load)
        except CommandFileError as e:
            log.warning(
                "Your commands file changed and can't be used, so your phrases stay as "
                "they were: %s",
                e,
            )
            return False
        if stamp != self._stamps.get(file):
            self._stamps.pop(file, None)  # look again
            return False
        self._matcher.take(fresh)
        log.info("Your commands file changed; Tycho hears your phrases as they are now")
        return True


def _stamp(file: Path) -> Stamp:
    try:
        stat = file.stat()
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size
