# 20. Tycho is for Star Citizen only

Date: 2026-12-27 · Status: proposed (the maintainer agreed to the direction on 27 December 2026; this text waits for his approval). Supersedes ADR 18's goal of serving more than one game and its two amendments of 13 December 2026 (switching games by itself, and Slay the Spire 2). Amends [ADR 8](0008-packs-and-connections.md), [ADR 15](0015-knowledge.md) and [ADR 18](0018-game-packs.md).

## Context

Star Citizen Alpha 5.0 (live 18 December 2026) ships an official SDK with a local telemetry feed: the game itself can tell Tycho "gear down", the fuel level or the ship's state, on the player's PC, through an interface RSI designates for tools like Tycho ([#689](https://github.com/benshapyro/tycho-ai/issues/689)). That is better than anything the game's log gives today.

The SDK's licence (section 1) allows its materials and adaptations "only for Star Citizen": use "in another title ... or in a general-purpose product needs RSI's prior written permission". Section 2 keeps the tools and every feature free (donations allowed, no fees, ads, sponsors or paid features). Tycho today has three games: Star Citizen, World of Warcraft: Forever (released since 0.7) and the Slay the Spire 2 coach (merged for 1.2, not released), with automatic switching between them (merged, not released).

Asking RSI for permission for a multi-game Tycho could take months and might be refused. Star Citizen is where nearly all of Tycho's work and value is.

## Decision

**Tycho is a Star Citizen app, and free.**

- **One game ships.** World of Warcraft: Forever, the Slay the Spire 2 coach and automatic game switching come out before 1.1 ships. Setup and Settings no longer ask which game.
- **The other games' work is kept, not deleted.** Today's `main` (commit `a3d0e5c`), with its full history, is kept in a private archive repository, `benshapyro/tycho-games`. It is frozen. If one of those games comes back, it does so as a separate app with its own name, which never contains anything from RSI's SDK.
- **The pack format stays as plumbing.** Star Citizen's words, commands, safety lists, Tile kinds and facts stay a pack (ADR 18): data Tycho validates and never runs. The test packs in `tests/packs/` stay, so the core keeps no Star Citizen assumptions it doesn't need. Advisor mode stays: it is what Star Citizen becomes with key actions off. ADR 19's rule that every function takes its pack stays for now.
- **No packs from outside.** Tycho loads only packs that ship inside it, as today. Downloadable packs ([#482](https://github.com/benshapyro/tycho-ai/issues/482)) are dropped: they would make Tycho a general-purpose product.
- **RSI's code stays in one corner.** Anything built from the SDK (the .proto files and what's generated from them, the telemetry reader) lives only in `src/tycho/games/star_citizen/`, with RSI's licence and notices beside it, and the core never imports it except through `tycho.games`, as ADR 19 already requires.
- **Free while Tycho uses the SDK.** No paid plan, paid feature, advertising or sponsorship. Donations only as the licence allows them: the recipient named, RSI said not to collect or endorse them, and nothing extra for donors. Players bring their own Claude and ElevenLabs keys, as today.
- **The disclaimer says what RSI asks.** Tycho is independent, and neither endorsed nor supported by RSI or Cloud Imperium Games.

**Players who chose another game.** A `settings.toml` that names `wow-forever` (or its old id `world-of-warcraft`) still loads: Tycho treats it as no game chosen, keeps every other setting, and opens setup on its first step with one line saying World of Warcraft: Forever isn't in Tycho from 1.1, and that Tycho 1.0 still has it. Their notes and history stay on disk, untouched. The release notes say so first.

**What doesn't change.** Live game data still stays on the player's PC unless RSI's documentation permits a transfer and the player turns it on (licence section 5): this ADR doesn't let telemetry reach the cloud brain. Accepting RSI's terms, and asking RSI anything, stay the maintainer's.

## Consequences

- Tycho stops being "a voice co-pilot for games" and becomes "a voice co-pilot for Star Citizen", in the README and everywhere else.
- Players of World of Warcraft: Forever lose it on updating to 1.1. Going back means reinstalling 1.0.0 and picking it again.
- `packs/wow-forever/`, `packs/slay-the-spire-2/`, `runtime/switching.py`, the packs' `programs`, the `switch_games` setting and the game choice in setup and Settings are removed, in separate pull requests. The `Game` setting keeps only `star-citizen`.
- Issues closed: [#642](https://github.com/benshapyro/tycho-ai/issues/642), [#773](https://github.com/benshapyro/tycho-ai/issues/773) (Slay the Spire 2), [#481](https://github.com/benshapyro/tycho-ai/issues/481), [#767](https://github.com/benshapyro/tycho-ai/issues/767), [#768](https://github.com/benshapyro/tycho-ai/issues/768), [#769](https://github.com/benshapyro/tycho-ai/issues/769) (switching), #482 (downloadable packs) and [#198](https://github.com/benshapyro/tycho-ai/issues/198) (a Mac version: Star Citizen doesn't run on the Mac).
- ADR 8: the "game pack" layer is Star Citizen's own data. ADR 15: the line about World of Warcraft's web search no longer applies. ADR 18: its two December amendments are superseded; the pack format, the safety rules for packs and the hardened app stand.
- Using the SDK at all waits on the maintainer accepting RSI's terms (#689).
