"""Where Tycho keeps its files. The only module that decides file locations (ADR 11).

- Settings roam with the Windows profile: %APPDATA%\\tycho
- Caches, models and logs stay on this PC: %LOCALAPPDATA%\\tycho

TYCHO_CONFIG_DIR and TYCHO_DATA_DIR override them (tests, portable installs);
TYCHO_MODELS overrides the models folder alone (large downloads on another drive).
"""

import os
from pathlib import Path

APP = "tycho"


def config_dir() -> Path:
    if custom := os.environ.get("TYCHO_CONFIG_DIR"):
        return Path(custom)
    return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / APP


def data_dir() -> Path:
    if custom := os.environ.get("TYCHO_DATA_DIR"):
        return Path(custom)
    return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / APP


def settings_file() -> Path:
    return config_dir() / "settings.toml"


STAR_CITIZEN = "star-citizen"
"""The first game pack, whose player files stay where they were before packs."""


def pack_dir(pack: str) -> Path:
    """Where the player's own files for a game pack live (ADR 18). Star Citizen's stay
    in the config folder itself, so nobody's phrases or fleet move."""
    return config_dir() if pack == STAR_CITIZEN else config_dir() / "packs" / pack


def commands_file(pack: str) -> Path:
    """The player's own commands and sequences, added to the game's built-in ones (ADR 14)."""
    return pack_dir(pack) / "commands.toml"


def learning_file(pack: str) -> Path:
    """The phrases Tycho offered to learn and the player turned down (#51), beside
    their commands: nothing else about how they talk is kept."""
    return pack_dir(pack) / "learning.toml"


def fleet_file(pack: str) -> Path:
    """The player's ships (ADR 15), kept by Tycho and editable by hand."""
    return pack_dir(pack) / "fleet.toml"


def memory_file() -> Path:
    """The notes the player asked Tycho to remember in every game (ADR 8, #483)."""
    return config_dir() / "memory.toml"


def blueprints_file(pack: str) -> Path:
    """The blueprints the player owns in one game (ADR 8's third amendment, #598): under
    ``packs`` beside that game's notes."""
    return config_dir() / "packs" / pack / "blueprints.toml"


def game_memory_file(pack: str) -> Path:
    """The notes for one game. Under ``packs`` for every game, Star Citizen too, so it
    never shares a name with the every-game file."""
    return config_dir() / "packs" / pack / "memory.toml"


def cache_dir() -> Path:
    return data_dir() / "cache"


def updates_dir() -> Path:
    """The newest Tycho installer, downloaded by Download and install (#299)."""
    return data_dir() / "updates"


def models_dir() -> Path:
    if custom := os.environ.get("TYCHO_MODELS"):
        return Path(custom)
    return data_dir() / "models"


def knowledge_dir() -> Path:
    """Look-up data downloaded on this PC, such as the ship data (ADR 15)."""
    return data_dir() / "knowledge"


def cuda_dir() -> Path:
    """NVIDIA's CUDA libraries, downloaded by ``tycho gpu install``."""
    return data_dir() / "cuda"


def voice_dir() -> Path:
    """Spoken lines kept as audio, such as the filler while a search runs."""
    return data_dir() / "voice"


def ducked_file() -> Path:
    """The game's own volume while Tycho has it turned down (#570), so a start after a
    crash mid-line can put it back."""
    return data_dir() / "ducked.json"


def logs_dir() -> Path:
    return data_dir() / "logs"


def tile_cards_dir() -> Path:
    """The Tile's cards as they were drawn, only with ``TYCHO_TILE_RECORD`` on: a review
    tool (``tile.record``). On this PC only, beside the logs."""
    return logs_dir() / "tile-cards"


def route_frames_dir() -> Path:
    """Pictures of the map when a route failed on it, only with ``TYCHO_ROUTE_RECORD`` on:
    a review tool (``eyes.record``, ADR 14's amendment of 25 Nov 2026). On this PC only."""
    return logs_dir() / "route-frames"


def history_dir() -> Path:
    """Past conversations, one file per play session, only with ``keep_history`` on
    (ADR 14, #484). On this PC only: never the roaming config folder."""
    return data_dir() / "history"


def crash_reports_dir() -> Path:
    """Crash reports waiting to be sent, only while the player has said yes (#199)."""
    return data_dir() / "crash_reports"


def rsi_launcher_logs() -> Path:
    """The RSI Launcher's own logs, which name the folder the game is installed in. Read
    only; Tycho never writes there."""
    return (
        Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        / "rsilauncher"
        / "logs"
    )
