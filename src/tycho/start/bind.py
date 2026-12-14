"""Choosing the push-to-talk buttons in a terminal: ``tycho bind``. Out of ``run.py``
(#481), which asks for one when none is chosen."""

from tycho import settings
from tycho.ptt import sticks
from tycho.ptt.binding import Binding
from tycho.ptt.devices import describe, input_sources
from tycho.settings import Settings


def bind_command(current: Settings, *, second: bool = False) -> Settings | None:
    """Choose the push-to-talk button, or with ``second`` another one held the same way
    (#621). The other button, pressed out of habit, is never taken (#629), as in the app."""
    from tycho.ptt import windows as win
    from tycho.ptt.monitor import capture_binding

    ignore = {win.LEFT_MOUSE}
    other = None
    if not second and current.push_to_talk_2:
        # The same answer as the app's (#629): the second isn't taken as the first.
        other = Binding.parse(current.push_to_talk_2)
        ignore.add(other)
    if second:
        first = current.push_to_talk_binding
        if first is None:
            print("Choose your first push-to-talk button before a second: run `tycho bind`.")
            return None
        ignore.add(first)
        other = first
        print("Press the second button you want to hold while talking, say one on your")
        print(f"joystick. {describe(first)} stays your push-to-talk too.")
    else:
        print("Press the button you want to hold while talking: a keyboard key, a mouse")
        print("button (not left click) or a joystick button. A mouse side button works well.")
        if other is not None:  # #634: say it's skipped, or pressing it seems unheard
            print(f"{describe(other)} is your second push-to-talk button, so it doesn't count")
            print("here: run `tycho bind --remove-second` first to make it your first.")
    sources = input_sources(None)
    found = capture_binding(sources, ignore=frozenset(ignore), timeout=30)
    if found is None:
        print("No button pressed within 30 seconds; nothing changed.")
        return None
    name = "push_to_talk_2" if second else "push_to_talk"
    updated = current.model_copy(update={name: str(found)})
    path = settings.save(updated)
    which = "Your second push-to-talk button" if second else "Push-to-talk"
    print(f"{which} is now {describe(found)}. Saved to {path}")
    if note := sticks.swap_note(found):  # a twin stick can take its place (#623)
        print(note)
    return updated


def remove_second_command(current: Settings) -> int:
    """Back to one push-to-talk button."""
    if current.push_to_talk_2 is None:
        print("You have one push-to-talk button already; nothing changed.")
        return 0
    path = settings.save(current.model_copy(update={"push_to_talk_2": None}))
    print(f"Removed your second push-to-talk button. Saved to {path}")
    return 0
