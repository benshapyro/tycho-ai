# Review severity

How bad is a review finding? This page decides what must be fixed before a PR merges and what waits. The Claude review ([workflow](../.github/workflows/claude-code-review.yml)), agents and the maintainer all use it.

**Only High blocks a merge.** Medium and Low go into **one** GitHub issue per PR, labelled `from-review`, on the current milestone. A trivial Low may be dropped instead.

When a finding fits two levels, pick the higher. When you can't show it going wrong with concrete steps, it isn't a finding.

## High: fix in the PR, before merging

A player would be hurt by it on a normal day, or Tycho breaks a promise in [SECURITY.md](../SECURITY.md) or [PRIVACY.md](../PRIVACY.md).

- **A wrong key press.** Tycho presses a key the player didn't ask for, or a safety rule in `safety.toml` (confirm, refuse, the `named` list) stops holding. Examples: the laser switch that fired the mining laser, and the brain pressing the module for "switch the beam" ([#648](https://github.com/benshapyro/tycho-ai/issues/648)); "open the doors for the crew" also unlocking them about 1 time in 15 ([#658](https://github.com/benshapyro/tycho-ai/issues/658)). A key left held down counts too.
- **A key or secret leak.** An API key, token or the player's words reach a file, a log, a crash report, a page or a provider they shouldn't. A local server listening beyond `127.0.0.1` or without its token.
- **A crash or a dead normal path.** Tycho won't start, the brain can't answer, push-to-talk stops working, or a common command stops doing anything. Example: the brain refused on `main` because the tool grammar grew too large ([#638](https://github.com/benshapyro/tycho-ai/issues/638)).
- **Lost player data.** A player's own file (settings, phrases, fleet, notes, blueprints, history) fails to load after an update, or is written over or deleted ([#612](https://github.com/benshapyro/tycho-ai/issues/612)).
- **A privacy or licence break.** Something is sent when the player said no (crash reports, looking at the screen), or code or data comes in under a licence Tycho can't ship (GPL, non-commercial). The one approved exception is RSI's telemetry schema, under RSI's Star Citizen-only, free-only terms (#689).
- **A hard rule in AGENTS.md broken** in a way that leads to one of the above. Quote the rule.

## Medium: one `from-review` issue, cleared before the next release

Real, but rare, or a player can get round it.

- A wrong answer or a stuck state on an unusual path. Example: auto-switch undoing a game picked in Settings ([#768](https://github.com/benshapyro/tycho-ai/issues/768)).
- A risk of a wrong press that only shows under future changes, with no wrong press today. Example: "launch missiles" could tip to the quantum drive when tool descriptions grow ([#756](https://github.com/benshapyro/tycho-ai/issues/756)). If the eval already shows a wrong press, it's High.
- Blocking work on the event loop, a race or a lost write that is short or rare. Example: teaching a phrase writes `commands.toml` on the event loop ([#771](https://github.com/benshapyro/tycho-ai/issues/771)).
- A test that doesn't test what it claims, for safety, keys or player files.

## Low: a line in the same issue, or dropped

- Wording a player rarely sees, a misleading docstring or comment, an unused constant.
- Tidying, naming, small duplication. (Style and formatting are ruff's and pyright's job, not the review's.)
- A weak test for code that isn't about safety, keys or player files.
- Rare setups Tycho doesn't support yet.

Drop a Low when fixing it would take longer than reading the issue.

## How a finding is handled

1. **High:** an inline review comment on the line. Fix it in the PR, all of a review's fixes in one push. An unresolved thread blocks the merge.
2. **Medium and Low:** listed in the review's summary, not inline. After the PR merges, put them all in one issue titled `From review of #<PR>: ...`, labelled `from-review`, on the current milestone, Medium first.
3. A thread may be resolved only once it is fixed (link the commit) or filed (link the issue).
4. Before a release, every open Medium is fixed or the maintainer agrees it can wait. Lows can wait or be closed.
