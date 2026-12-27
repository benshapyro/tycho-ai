"""Tycho is for Star Citizen only (ADR 20): it no longer switches games by itself (#481
was removed), so a pack can't name programs to switch to, and there's no setting for it."""

import shutil
from pathlib import Path

import pytest

from tests.fakes.fake_pack import ADVISOR, REGISTRY
from tycho.packs import PackError, load_pack
from tycho.settings import Settings


def test_a_pack_naming_programs_to_switch_to_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "fake-advisor"
    shutil.copytree(Path(str(ADVISOR)), folder)
    toml = folder / "pack.toml"
    text = toml.read_text(encoding="utf-8")
    toml.write_text(text.replace("\n[parts]", '\nprograms = ["Other.exe"]\n\n[parts]', 1))
    with pytest.raises(PackError, match="programs"):
        load_pack(folder, built_in=False, registry=REGISTRY)


def test_there_is_no_switch_games_setting() -> None:
    assert "switch_games" not in Settings.model_fields
