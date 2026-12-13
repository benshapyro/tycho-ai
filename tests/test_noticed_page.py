"""What Tycho noticed, on the window's own page (#51): the real page in a browser over
the real bridge, the real learner and the player's real commands file."""

import tomllib
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Browser, expect

from tests.test_setup_page import (  # the page's harness, and its browser
    Setup,
    browser,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from tycho import learning, settings
from tycho.commands import CommandMatcher, Match
from tycho.desktop.commands import Commands
from tycho.desktop.noticed import NOT_NOW, Noticed
from tycho.keybinds import Action, Keybinds, KeyInput
from tycho.packs import STAR_CITIZEN, built_in
from tycho.runtime.messages import Result
from tycho.runtime.recent import Recent
from tycho.settings import Settings

SC = built_in(STAR_CITIZEN)


def _action(name: str, key: str, label: str) -> Action:
    return Action(name=name, actionmap="m", label=label, inputs=(KeyInput.parse(key),))  # type: ignore[arg-type]


KEYBINDS = Keybinds(
    [
        _action("v_set_mining_mode", "m", "Mining Mode"),
        _action("v_atc_request", "lalt+n", "Request Landing"),
        _action("v_toggle_landing_system", "n", "Landing System (Toggle)"),
    ]
)


class Window:
    """Tycho's window over a running Tycho that has noticed things."""

    def __init__(self, browser: Browser, folder: Path, *, busy: bool = False) -> None:  # noqa: F811
        self.file = folder / "commands.toml"
        self.matcher = CommandMatcher.default(self.file, pack=SC)
        editor = Commands(self.file, lambda: KEYBINDS, SC)
        made = learning.start(self.matcher, SC, editor, self.file, folder / "learning.toml")
        assert made is not None
        self.learning = made
        path = folder / "settings.toml"
        # The privacy questions answered, so the window opens on Home.
        asked = Settings(crash_reports=False, look_at_screen=False, keep_history=False)
        settings.save(asked, path)
        self.recent = Recent()
        # In the app the host runs the call on the voice loop and waits; here, at once.

        def on_loop(call: Callable[[], None]) -> bool:
            if not busy:
                call()
            return not busy

        self.setup = Setup(
            browser,
            path,
            first_run=False,
            recent=self.recent,
            listening=True,
            commands=editor,
            noticed=Noticed(made, on_loop),
        )
        self.page = self.setup.page

    def said(self, text: str, command: str, *, brain: bool = True, status: str = "done") -> None:
        pressed = ("v_x",) if status == "done" else ()
        result = Result(
            1,
            status,  # type: ignore[arg-type]
            text,
            text,
            pressed,
            commands=(command,) if command else (),
            by_brain=brain,
            total_ms=2225.0,
        )
        self.recent.add(result)
        self.learning.learner.observe(result)

    def what_to_say(self) -> None:
        self.page.locator("nav [data-view='commands']").click()
        expect(self.page.get_by_role("heading", name="What to say")).to_be_visible()

    def phrases(self) -> dict[str, list[str]]:
        if not self.file.exists():
            return {}
        return {
            p["command"]: p["say"]
            for p in tomllib.loads(self.file.read_text("utf-8")).get("phrases", [])
        }


@pytest.fixture
def window(browser: Browser, tmp_path: Path) -> Iterator[Window]:  # noqa: F811
    opened = Window(browser, tmp_path)
    yield opened
    opened.setup.close()


def test_with_nothing_noticed_the_page_is_as_it_was_but_says_phrases_work_at_once(
    window: Window,
) -> None:
    window.what_to_say()
    expect(window.page.locator("#noticed")).to_have_count(0)
    lede = window.page.locator(".lede")
    expect(lede).to_contain_text("and work at once")
    expect(lede).to_contain_text("Or teach Tycho by voice: “when I say your words, ")


def test_add_makes_a_noticed_phrase_the_commands_at_once(window: Window) -> None:
    window.said("Miny mode.", "mining_mode")
    window.said("Miny mode.", "mining_mode")
    window.said("Cross landing", "", brain=False, status="not_understood")
    window.said("Request landing.", "request_landing", brain=False)
    page = window.page

    # Home points at it; the list itself is on What to say.
    line = page.locator("#noticedLine")
    expect(line).to_contain_text("Tycho noticed 2 things you say that it could make instant.")
    line.get_by_role("button", name="See them").click()
    card = page.locator("#noticed")
    expect(card.get_by_role("heading", name="Tycho noticed")).to_be_visible()
    rows = card.locator(".lessons li")
    expect(rows).to_have_count(2)
    expect(rows.nth(0)).to_contain_text("“cross landing” for Request Landing")
    expect(rows.nth(0)).to_contain_text("Tycho missed this, then you said it another way.")
    expect(rows.nth(1)).to_contain_text("“miny mode” for Mining Mode")
    expect(rows.nth(1)).to_contain_text("Tycho had to think about it 2 times: about 2.2 s")
    assert window.phrases() == {}  # nothing is added by noticing

    rows.nth(1).get_by_role("button", name="Add").click()
    expect(page.locator("#toast")).to_contain_text("Added. “miny mode” is instant now.")
    expect(card.locator(".lessons li")).to_have_count(1)
    assert window.phrases() == {"mining_mode": ["miny mode"]}
    heard = window.matcher.match("miny mode")  # the running Tycho's own matcher
    assert isinstance(heard, Match)
    assert heard.commands[0].id == "mining_mode"
    # And it's in the table as one of the player's own phrases, to take away again.
    expect(page.locator("span.mine", has_text="miny mode")).to_be_visible()


def test_not_this_drops_an_offer_for_good(window: Window, tmp_path: Path) -> None:
    window.said("Miny mode.", "mining_mode")
    window.what_to_say()
    card = window.page.locator("#noticed")
    card.get_by_role("button", name="Not this").click()
    expect(window.page.locator("#toast")).to_contain_text("Tycho won't offer that one again.")
    expect(window.page.locator("#noticed")).to_have_count(0)
    assert window.phrases() == {}
    kept = tomllib.loads((tmp_path / "learning.toml").read_text("utf-8"))
    assert kept["declined"] == [{"phrase": "miny mode", "command": "mining_mode"}]
    window.said("Miny mode.", "mining_mode")
    assert window.learning.learner.lessons() == []


def test_a_phrase_typed_on_the_page_works_at_once_too(window: Window) -> None:
    window.what_to_say()
    page = window.page
    row = page.locator("tr", has_text="mining_mode")
    row.get_by_role("button", name="+ phrase").click()
    page.get_by_label("New phrase for Mining Mode").fill("dig time")
    page.get_by_label("New phrase for Mining Mode").press("Enter")
    expect(page.locator("#toast")).to_contain_text("Added. It works now.")
    assert isinstance(window.matcher.match("dig time"), Match)
    page.get_by_role("button", name="Remove dig time").click()
    expect(page.locator("#toast")).to_contain_text("Removed. It works now.")
    assert not isinstance(window.matcher.match("dig time"), Match)


def test_a_busy_tycho_says_so_and_adds_nothing(browser: Browser, tmp_path: Path) -> None:  # noqa: F811
    window = Window(browser, tmp_path, busy=True)
    window.said("Miny mode.", "mining_mode")
    window.what_to_say()
    window.page.locator("#noticed").get_by_role("button", name="Add").click()
    expect(window.page.locator("#toast")).to_contain_text(NOT_NOW)
    assert window.phrases() == {}
    window.setup.close()


def test_without_a_running_tycho_the_page_says_phrases_apply_at_the_next_start(
    browser: Browser,  # noqa: F811
    tmp_path: Path,
) -> None:
    path = tmp_path / "settings.toml"
    settings.save(Settings(), path)
    setup = Setup(browser, path, first_run=False)
    setup.page.locator("nav [data-view='commands']").click()
    expect(setup.page.locator(".lede")).to_contain_text("and apply when Tycho starts")
    assert setup.bridge.learn_phrase("mining_mode", "miny mode")["ok"] is False
    assert setup.bridge.decline_phrase("mining_mode", "miny mode")["ok"] is False
    setup.close()
