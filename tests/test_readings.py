"""The game's own local feed around a press (#689), tried against a made-up feed.

Its readings stay on the PC: they may skip a press, pick the done or not-done sound and
put a card on the Tile, and nothing Tycho says or sends may change with them.
"""

from dataclasses import replace

from tests.fakes.fake_brain import FakeBrain
from tests.fakes.fake_display import FakeDisplay
from tests.fakes.fake_readout import FakeReadout
from tests.fakes.fake_speaker import FakeSpeaker
from tests.test_runtime import DOORS_TOGGLE, Rig, rig, run
from tycho.brain import Reply
from tycho.readings import Reading, Shows, fresh
from tycho.runtime import Result


def _play(readout: FakeReadout | None, *lines: str, brain: FakeBrain | None = None) -> Rig:
    async def scenario() -> Rig:
        r = rig(
            *lines,
            keybinds=DOORS_TOGGLE,
            speaker=FakeSpeaker(),
            display=FakeDisplay(),
            readout=readout,
            brain=brain,
        )
        if readout is not None:
            readout.pressed = lambda: bool(r.keys.events)
        for _ in lines:
            r.say()
            await r.session.idle()
        await r.session.close()
        return r

    return run(scenario)


def _cards(r: Rig) -> list[tuple[str, ...]]:
    display = r.session._display  # pyright: ignore[reportPrivateUsage]
    assert isinstance(display, FakeDisplay)
    return [card.body for card in display.shown if card.label == "From the game"]


def test_only_a_fresh_reading_counts() -> None:
    readings = {"doors": Reading("open", 10.0)}
    assert fresh(readings, "doors", 10.5) == "open"
    assert fresh(readings, "doors", 11.0) is None  # a second old: may be out of date
    assert fresh(readings, "gear", 10.5) is None
    assert Shows("doors", "open").line(already=True) == "Doors already open"


def test_doors_already_open_press_nothing() -> None:
    r = _play(FakeReadout({"doors": "closed"}), "open the doors")
    assert r.keys.events  # closed: pressed
    r = _play(FakeReadout({"doors": "open"}), "open the doors")
    assert r.keys.events == []
    assert r.results[0].status == "done"
    assert r.feedback.played == ["done"]
    assert _cards(r) == [("Doors already open",)]


def test_an_old_reading_never_skips_a_press() -> None:
    r = _play(FakeReadout({"doors": "open"}, age=5.0), "open the doors")
    assert r.keys.events


def test_the_feed_shows_the_toggle_worked() -> None:
    """Before the feed (#29) Tycho said it couldn't see which way the doors went."""
    r = _play(FakeReadout({"doors": "closed"}, then={"doors": "open"}), "open the doors")
    assert r.keys.events
    assert r.feedback.played == ["done"]
    assert _cards(r) == [("Doors open",)]
    spoken = r.session._speaker  # pyright: ignore[reportPrivateUsage]
    assert isinstance(spoken, FakeSpeaker)
    assert spoken.spoken == []  # nothing about it goes to the cloud voice


def test_the_feed_shows_the_toggle_did_not_work() -> None:
    r = _play(FakeReadout({"doors": "closed"}, then={"doors": "closed"}), "open the doors")
    assert r.keys.events
    assert r.feedback.played == ["not_done"]
    assert _cards(r) == [("Doors open: not seen yet",)]


def test_without_a_feed_the_toggle_line_stays() -> None:
    r = _play(None, "open the doors")
    assert r.results[0].say == "Toggled Open/Close Doors. I can't see which way it went."


def test_a_feed_that_isnt_reading_is_no_feed() -> None:
    """A wrong passphrase, the feed off in the game, or on foot: no not-done sound after a
    press that worked, just Tycho as it is without a feed (#803)."""
    without = _play(None, "open the doors")
    # A ship whose frame has lights but no doors is no feed for the doors either (#805).
    on_lights = FakeReadout({"lights": "on"})
    for readout in (FakeReadout({}), FakeReadout({"doors": "closed"}, age=5.0), on_lights):
        r = _play(readout, "open the doors")
        assert r.keys.events
        assert r.feedback.played == without.feedback.played  # never not-done
        assert r.results[0].say == "Toggled Open/Close Doors. I can't see which way it went."
        assert _cards(r) == []


def _shared(r: Rig) -> list[Result]:
    return [replace(x, timings={}, total_ms=0.0, keydown_ms=None) for x in r.results]


def test_nothing_sent_changes_with_what_the_feed_shows() -> None:
    """The game's terms keep its feed on the PC: the results passed on (the talk so far
    and history) and the brain's next request are the same whatever the feed said."""
    played: list[tuple[list[Result], list[object], list[str]]] = []
    for readout in (
        FakeReadout({"doors": "open"}),  # already open: no press
        FakeReadout({"doors": "closed"}, then={"doors": "open"}),  # worked
        FakeReadout({"doors": "closed"}, then={"doors": "closed"}),  # didn't
    ):
        brain = FakeBrain(Reply("Nothing new."))
        r = _play(readout, "open the doors", "what did you just do", brain=brain)
        speaker = r.session._speaker  # pyright: ignore[reportPrivateUsage]
        assert isinstance(speaker, FakeSpeaker)
        played.append((_shared(r), [a.recent for a in brain.asked], speaker.spoken))
    assert played[0] == played[1] == played[2]
    results, recent, _ = played[0]
    first = results[0]
    assert first.watched
    assert first.status == "done"
    assert not first.seen
    assert not first.pressed
    assert "did doors_open" in str(recent)
