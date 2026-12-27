"""Games an older Tycho had (ADR 20: Tycho is for Star Citizen only). A settings file
that chose one still loads, as Star Citizen, and setup opens once to say so."""

from pathlib import Path

from tycho import paths
from tycho.settings_toml import read_toml

RETIRED_GAMES = {
    "wow-forever": "World of Warcraft: Forever",
    "world-of-warcraft": "World of Warcraft: Forever",  # its id before #349
}
"""Each game's id in ``settings.toml``, and its name."""
RETIRED = (
    "Tycho is for Star Citizen only from 1.1, so {name} isn't in it any more. To keep "
    "using it, install Tycho 1.0.0 again from its GitHub release."
)
"""What setup says to a player whose settings chose a game Tycho no longer has."""


def retired_game(path: Path | None = None) -> str | None:
    """The name of the game the settings file chose that Tycho no longer has, until a
    save writes Star Citizen over it; None for any other file, or none, or one Tycho
    can't read (``settings.load`` says why)."""
    try:
        data = read_toml(path or paths.settings_file())
    except ValueError:
        return None
    chosen = (data or {}).get("game")
    return RETIRED_GAMES.get(chosen) if isinstance(chosen, str) else None
