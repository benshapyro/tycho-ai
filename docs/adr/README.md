# Architecture decision records

Each record explains one decision: the context, what was decided, and what follows from it. New decisions take the next number. A decision that changes is amended or superseded, never silently edited.

| # | Decision | Status |
|---|---|---|
| [1](0001-build-from-scratch-in-python.md) | Build from scratch, in Python | Accepted |
| [2](0002-cascaded-voice-pipeline.md) | Cascaded voice pipeline, measured before committing | Accepted after the latency spike; providers superseded in part by 6 and 9 |
| [3](0003-staying-within-cig-rules.md) | Staying within CIG's rules | Accepted; amended 23 Nov 2026 (typing a place name into the star map); amended 23 Nov 2026 (clicking the search box); amended 24 Nov 2026 (the second click closes the search panel); amended 13 Dec 2026 (place names from the game's own map list) |
| [4](0004-built-for-every-player.md) | Built for every player, modular at the seams | Accepted; privacy amended 14 Nov 2026 (opt-in crash reports) |
| [5](0005-settings-one-schema-three-ways-in.md) | Settings: one schema, three ways in | Accepted |
| [6](0006-cloud-brain-local-ears.md) | Cloud brain, local ears | Accepted; amended by 9 |
| [7](0007-name-tycho.md) | The name: Tycho | Accepted |
| [8](0008-packs-and-connections.md) | Packs and connections | Accepted 23 Nov 2026; game packs settled by 18; player layer is memory; persona packs and connections left for after 1.0 |
| [9](0009-voice.md) | Tycho's voice | Accepted; defaults amended 8 Nov 2026 |
| [10](0010-interaction-modes-and-routing.md) | Interaction modes and routing | Accepted |
| [11](0011-runtime-architecture.md) | Runtime architecture | Accepted; roadmap amended by 14 |
| [12](0012-modes-before-shared-keys.md) | Keep the player's bindings; set the mode before a shared key | Accepted |
| [13](0013-spoken-confirmation-and-action-log.md) | Spoken confirmation and the action log | Accepted |
| [14](0014-the-brain-voice-and-sequences.md) | The brain, its voice, and sequences | Accepted; amended 22 Nov 2026 (looking when asked, speaking up); amended 23 Nov 2026 (keeping and searching history); amended 23 Nov 2026 (a local check before a press); amended 23 Nov 2026 (the check aims the click); amended 13 Dec 2026 (reading a scan's number); amended 13 Dec 2026 (learning the player's words) |
| [15](0015-knowledge.md) | Knowledge: look-ups, sources and the player's fleet | Accepted; amended after the source checks; amended 13 Dec 2026 (the local game library) |
| [16](0016-the-tile.md) | The Tile: a panel over the game, drawn by Tycho | Accepted; the HUD colours per ship still to check in game |
| [17](0017-the-app.md) | The app: one Tycho, a tray icon and a window | Accepted; amended 15 Nov 2026 (the window's second layout) |
| [18](0018-game-packs.md) | Game packs: data folders, built-in readers, and a hardened Windows app | Accepted; multi-game goal and the 13 Dec 2026 amendments superseded by 20 |
| [19](0019-code-layout.md) | Code layout: a thin entry point, game code behind its parts, and a size limit | Accepted |
| [20](0020-star-citizen-only.md) | Tycho is for Star Citizen only | Proposed |
