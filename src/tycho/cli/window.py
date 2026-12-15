"""``tycho settings`` and ``tycho phrases`` (#196): what Tycho's window does, from the
command line, so the player's agent has tools and not a file to hand-edit.

Every change goes through the window's own bridge (``desktop.bridge``): the same schema,
the same checks, the same words when something isn't allowed. Nothing here writes a file
itself.

One rule more than the window has. The window's controls are the player's own hands; a
command may be an agent's. So a safeguard or a privacy choice only goes down or off
here, as by voice (``spoken_settings.loosens``): turning one up or on stays with the
player, in the window. Push-to-talk needs the button pressed: ``tycho bind``.

A running Tycho takes up what changed within a few seconds (``start.outside``), so the
answer says whether it applies now or at the next start. ``--json`` gives the same
answer as one JSON document on stdout, for an agent.
"""

import io
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, cast

from tycho import settings
from tycho.desktop.setup import SetupPC, WindowsPC
from tycho.runtime import instance
from tycho.settings import Settings

BUTTONS = ("push_to_talk", "push_to_talk_2")
"""Chosen by pressing the button, so never from words: ``tycho bind``."""
ON = frozenset({"on", "true", "yes", "1"})
OFF = frozenset({"off", "false", "no", "0"})
UP_TO_YOU = (
    "{label} only goes down or off from the command line, as by voice: {raising} is the "
    "player's own choice, made in Tycho's window (Settings)."
)
NOT_ASKED = (
    "Tycho hasn't asked the player about {label} yet, and the answer is theirs to give: in "
    "Tycho's window, where setup asks."
)
PICKED_UP = "Tycho is running and takes it up within a few seconds."
AT_START = "It applies when Tycho starts."
AFTER_RESTART = (
    "Tycho is running, and this one applies after a restart: Quit on Tycho's tray icon, "
    "then start it again."
)

NONE_FOUND = "No command has all of those words. Try fewer, or other words for it."

type Answer = dict[str, object]


def settings_command(
    action: str,
    name: str | None,
    value: Sequence[str] = (),
    *,
    as_json: bool = False,
    path: Path | None = None,
    pc: SetupPC | None = None,
    running: Callable[[], bool] = instance.running,
) -> int:
    """``tycho settings get [name]`` and ``tycho settings set <name> <value>``."""
    pc = pc or WindowsPC()
    if action == "get":
        return _say(_get(name, path, pc), as_json, _settings_text)
    if name is None or not value:
        problem = "Give the setting and its new value: tycho settings set <name> <value>"
        return _say(_no(problem), as_json)
    return _say(_set(name, " ".join(value), path, pc, running), as_json, _changed_text)


def phrases_command(
    action: str,
    words: Sequence[str],
    *,
    as_json: bool = False,
    path: Path | None = None,
    pc: SetupPC | None = None,
    running: Callable[[], bool] = instance.running,
) -> int:
    """``tycho phrases list [words]``, ``add <command> <phrase>`` and ``remove``."""
    bridge = _bridge(path, pc or WindowsPC())
    if action == "list":
        return _say(_listed(bridge.commands(), words), as_json, _phrases_text)
    if len(words) < 2:
        problem = f"Give the command and the phrase: tycho phrases {action} <command> <phrase>"
        return _say(_no(problem), as_json)
    command, phrase = words[0], " ".join(words[1:])
    change = bridge.add_phrase if action == "add" else bridge.remove_phrase
    answer = change(command, phrase)
    if answer.get("ok") is True:
        answer |= {"command": command, "phrase": phrase.strip().lower(), "action": action}
        answer |= _when("now", running())
    return _say(answer, as_json, _phrase_text)


# --- settings --------------------------------------------------------------------------


def _get(name: str | None, path: Path | None, pc: SetupPC) -> Answer:
    shown = cast("dict[str, Any]", _bridge(path, pc).settings())
    rows: list[Answer] = []
    for group in shown["groups"]:
        for row in group["rows"]:
            rows.append({**row, "group": group["name"], "command": _by_command(row["name"])})
    if name is None:
        return {"ok": True, "settings": rows}
    if name not in Settings.model_fields or name == "version":
        return _no(f"{name!r} isn't a setting. See them all with: tycho settings get")
    found = [row for row in rows if row["name"] == name]
    if not found:  # the window leaves it out too (a folder for a game with none to read)
        return _no(f"{name} isn't used with the game that's chosen now.")
    return {"ok": True, "settings": found}


def _by_command(name: str) -> str:
    """What ``tycho settings set`` may do with it: "yes", "lower_only" (down or off
    only), or the command that chooses it instead."""
    if name in BUTTONS:
        return "tycho bind --second" if name == "push_to_talk_2" else "tycho bind"
    return "lower_only" if settings.rule(name)["voice"] == "lower_only" else "yes"


def _set(
    name: str, text: str, path: Path | None, pc: SetupPC, running: Callable[[], bool]
) -> Answer:
    from tycho.desktop.bridge.state import setting_label
    from tycho.spoken_settings import loosens

    if name not in Settings.model_fields or name == "version":
        return _no(f"{name!r} isn't a setting. See them all with: tycho settings get")
    label, rule = setting_label(name), settings.rule(name)
    if name in BUTTONS:
        return _no(f"{label} needs the button pressed, so no command can choose it for you: "
                   f"{rule.get('how', '')}.")  # fmt: skip
    if name == "microphone":
        answer = _microphone(text, path, pc)
    elif name == "game_root":
        answer = _bridge(path, pc, folder=text).choose_game_folder()
    else:
        try:
            value = _value(name, text)
        except ValueError as e:
            return _no(str(e))
        before = getattr(settings.load(path), name)
        if before is None and isinstance(value, bool):  # a yes or no they haven't given
            return {**_no(NOT_ASKED.format(label=label)), "needs_player": True}
        if loosens(name, before, value):
            raising = "turning it on" if isinstance(value, bool) else "raising it"
            # The window only: naming the file here would invite the edit this refuses.
            problem = UP_TO_YOU.format(label=label, raising=raising)
            return {**_no(problem), "needs_player": True}
        answer = _bridge(path, pc).set(name, value)
    if answer.get("ok") is not True:
        return answer
    now = getattr(settings.load(path), name)
    answer |= {"name": name, "label": label, "value": now if _plain(now) else str(now)}
    return answer | _when(rule["applies"], running())


def _microphone(text: str, path: Path | None, pc: SetupPC) -> Answer:
    """A microphone by its name or part of it; empty, or "default", for Windows' own."""
    wanted = "" if text.strip().lower() in ("", "default") else text.strip()
    devices = pc.microphones()
    close = [d for d in devices if wanted.lower() in d.lower()] if wanted else [""]
    if wanted in devices:
        close = [wanted]
    if len(close) != 1:
        which = "More than one microphone has" if close else "No connected microphone has"
        listed = "; ".join(close or devices) or "none"
        return {**_no(f"{which} {wanted!r} in its name. Connected: {listed}"), "devices": devices}
    return _bridge(path, pc).set_microphone(close[0])


def _value(name: str, text: str) -> object:
    """The words typed for ``name``, as its kind of value. ``ValueError`` in plain words."""
    kind: object = Settings.model_fields[name].annotation
    said = text.strip()
    if kind is bool or kind == bool | None:  # None: not asked yet
        if said.lower() not in ON | OFF:
            raise ValueError(f"{name} is on or off: say on or off, not {text!r}.")
        return said.lower() in ON
    if kind is float:
        try:
            return float(said.removesuffix("%")) / (100 if said.endswith("%") else 1)
        except ValueError:
            raise ValueError(f"{name} is a number, and {text!r} isn't one.") from None
    return said


def _when(applies: str, is_running: bool) -> Answer:
    """When a saved change is felt: "now" (a running Tycho takes it up), "restart" (one
    is running, and this needs it started again) or "start" (none is running)."""
    if not is_running:
        return {"applies": "start", "running": False}
    return {"applies": "now" if applies == "now" else "restart", "running": True}


# --- phrases ---------------------------------------------------------------------------


def _listed(shown: Mapping[str, object], words: Sequence[str]) -> Answer:
    wanted = [w.lower() for w in words]
    rows = [
        row
        for row in cast("list[dict[str, Any]]", shown["rows"])
        if all(w in _about(row) for w in wanted)
    ]
    if not rows:  # the file's own problem first; then a game with none; then the words
        why = shown["problem"] or (not wanted and shown["keys_off"]) or NONE_FOUND
        return {**shown, **_no(str(why)), "rows": []}
    return {**shown, "ok": True, "rows": rows}


def _about(row: Mapping[str, Any]) -> str:
    said = " ".join([*row["said"], *row["mine"]])
    return f"{row['id']} {row['id'].replace('_', ' ')} {row['label']} {said}".lower()


# --- saying it -------------------------------------------------------------------------


def _bridge(path: Path | None, pc: SetupPC, folder: str | None = None) -> Any:
    """The window's bridge with no window and no running Tycho behind it. ``folder``
    stands in for the folder dialog: the folder is the one named on the command line."""
    from tycho.desktop.bridge import Bridge

    return Bridge(settings_path=path, pc=pc, choose_folder=lambda: folder)


def _no(problem: str) -> Answer:
    return {"ok": False, "problem": problem}


def _plain(value: object) -> bool:
    return value is None or isinstance(value, bool | int | float | str)


def _say(answer: Answer, as_json: bool = False, text: Callable[[Answer], str] = str) -> int:
    """Print the answer; 0 if it's ok, 1 if not (nothing changed)."""
    ok = answer.get("ok") is True
    # A name outside the console's code page mustn't crash a piped run (#574): the JSON
    # is plain ASCII, and the plain words lose only that character.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")
    if as_json:
        print(json.dumps(answer, indent=2, default=str))
    else:
        print(text(answer) if ok else answer.get("problem", "That didn't work."))
    return 0 if ok else 1


def _shown(value: object) -> str:
    if isinstance(value, bool):
        return "on" if value else "off"
    return "(not set)" if value is None or value == "" else str(value)


def _settings_text(answer: Answer) -> str:
    rows = cast("list[dict[str, Any]]", answer["settings"])
    if len(rows) == 1:
        row = rows[0]
        lines = [
            f"{row['name']} = {_shown(row['value'])}",
            f"  {row['label']}: {row['description']}",
        ]
        if row.get("choices"):
            lines.append("  One of: " + ", ".join(row["choices"]))
        if "minimum" in row or "maximum" in row:
            lines.append(f"  From {row.get('minimum', 'any')} to {row.get('maximum', 'any')}")
        if row["command"] == "lower_only":
            lines.append("  From the command line it only goes down or off.")
        elif row["command"] != "yes":
            lines.append(f"  Chosen with: {row['command']}")
        return "\n".join(lines)
    lines, group = list[str](), ""
    for row in rows:
        if row["group"] != group:
            group = row["group"]
            lines.append(f"\n{group}")
        lines.append(f"  {row['name']} = {_shown(row['value'])}    ({row['label']})")
    return "\n".join(lines).lstrip("\n")


def _changed_text(answer: Answer) -> str:
    if answer.get("changed") is False:
        return f"{answer['label']} is already {_shown(answer['value'])}."
    return f"{answer['label']}: {_shown(answer['value'])}. {_when_text(answer)}"


def _when_text(answer: Answer) -> str:
    return {"now": PICKED_UP, "restart": AFTER_RESTART}.get(str(answer["applies"]), AT_START)


def _phrases_text(answer: Answer) -> str:
    rows = cast("list[dict[str, Any]]", answer["rows"])
    lines = [f"Your commands file can't be used: {answer['problem']}"] if answer["problem"] else []
    for row in rows:
        yours = f"  |  yours: {', '.join(row['mine'])}" if row["mine"] else ""
        lines.append(f"{row['id']}  |  {row['label']}  |  {', '.join(row['said'])}{yours}")
    return "\n".join(lines)


def _phrase_text(answer: Answer) -> str:
    name = str(answer["command"]).replace("_", " ")
    if answer["action"] == "remove":
        return f"Removed “{answer['phrase']}” from {name}. {_when_text(answer)}"
    took = answer.get("took_from")
    was = f" It was {str(took).replace('_', ' ')}'s; it's this command's now." if took else ""
    return f"Added: say “{answer['phrase']}” for {name}.{was} {_when_text(answer)}"
