# Game switching (#481) and the Slay the Spire 2 coach (#642, part 1) — handover 2026-12-14 00:50 UTC

- Project / branch: Tycho / `claude/project-thread-kghond`; PR #764 (merged, 8d014d7) and PR #772 (merged, f3dc809)
- Person: Ben, the maintainer, who decides ADR changes, releases and anything public
- Others mentioned: none
- Tool: Claude Code (a cloud thread in Ben's Claude project for Tycho)
- Models: Claude Opus 5.5; no helper agents
- Versions: skills: learning-loop handover (version unknown)

Part 3 of the approved 1.1/1.2 plan: Tycho switches to the game in front by itself, then a Slay the Spire 2 coach that presses nothing. Both ship in 1.2 (milestone 14).

## Next

State:
- Both PRs merged with Windows CI green; both ADR 18 amendments accepted by Ben (13 and 14 Dec) — verified: `gh api repos/benshapyro/tycho-ai/pulls/772`.
- Slay the Spire 2 eval (`--pack slay-the-spire-2 --no-web`, Haiku): 25-26 of 26 on Claude-direct and OpenRouter, 0 wrong presses, about $0.005 a run — verified: run 13 Dec. The "walk me through how to plan my path" case sometimes answers without a Tile card — verified: flips between runs.
- Review follow-ups open on 1.2: #767 (a switch can open Tycho's window over the game), #768 (a game picked in Settings is switched back a few seconds later), #769 (save off the event loop, tray wiring tests, unused constant), #773 (StS2 route test, ducking line in CHANGELOG, doctor docstring) — verified: filed 13-14 Dec.
- WoW: Forever has no `programs`: its program name is unknown (Battle.net starts it with `launch WoWF`) — unknown: needs the PC.
- Nobody has switched games by ear on the PC — verified: no PC in this thread.

First step: #768 and #767, the two a player would notice; then #769 and #773.

Read first: the two "Amendment" sections at the end of `docs/adr/0018-game-packs.md`, `src/tycho/runtime/switching.py`, `src/tycho/packs/slay-the-spire-2/pack.toml`.

AI next steps:
1. Fix #767 #768 #769 #773 in one PR, with tests.
2. Part 2 of #642 on the PC: capture real lines from `%APPDATA%\SlayTheSpire2\...\current_run.save`, `history\*.run` and the game's `godot.log`, then build a reader that never reads the seed. Needs ADR 18's amendment to name the files (Ben).
3. On the PC: confirm WoW: Forever's program name and add it to that pack's `programs`; switch between two games once before a release.

Person's next steps (Ben; the AI does not do these). Next session: ask whether each is done.
1. When convenient, start Slay the Spire 2 on the PC with Tycho running, so a thread can capture the save and log lines for part 2.
