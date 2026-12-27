"""An advisor pack may name its game's window, only so Tycho can look at it when asked
(ADR 18's amendment of 13 December 2026): it still never presses or plots a route."""

import shutil
from pathlib import Path

import pytest

from tests.fakes.fake_pack import ADVISOR, REGISTRY
from tycho.packs import PackError, load_pack


def _advisor(tmp_path: Path, extra: str) -> Path:
    folder = tmp_path / "fake-advisor"
    shutil.copytree(Path(str(ADVISOR)), folder)
    toml = folder / "pack.toml"
    text = toml.read_text(encoding="utf-8")
    toml.write_text(text.replace("\n[parts]", f"\n{extra}\n\n[parts]", 1), encoding="utf-8")
    return folder


def test_an_advisor_pack_may_name_a_window_to_look_at(tmp_path: Path) -> None:
    folder = _advisor(tmp_path, 'window = "FakeAdvisor.exe"\nlook = ["take a look"]')
    pack = load_pack(folder, built_in=False, registry=REGISTRY)
    assert (pack.window, pack.look) == ("FakeAdvisor.exe", ("take a look",))
    assert pack.safety.keys_off


def test_an_advisor_pack_still_can_t_plot_a_route(tmp_path: Path) -> None:
    folder = _advisor(tmp_path, 'window = "FakeAdvisor.exe"\n\n[route]\nsay = ["go to"]')
    with pytest.raises(PackError, match="route"):
        load_pack(folder, built_in=False, registry=REGISTRY)
