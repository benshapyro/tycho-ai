# Learning the player's words (#51, part 1) — handover 2026-12-13 22:00 UTC

- Project / branch: Tycho / `claude/project-thread-n2t6ct`, PR #770 (one commit on `main` 5db1750, plus this note)
- Person: Ben, the maintainer, who decides ADR changes, releases and anything public
- Others mentioned: none
- Tool: Claude Code (a cloud thread in Ben's Claude project for Tycho)
- Models: Claude Fable 5.2; no helper agents
- Versions: handbook "Last changed" unknown; skills: learning-loop handover (version unknown)

Ben asked this thread to explore the repo, list 8 to 10 ideas, pick the one or two with the most leverage and build it end to end. The pick: Tycho notices wordings it took the slow way to understand and offers to make them instant, and can be taught a phrase by voice.

## Next

State:
- The feature is built and in PR #770, open, not merged — verified: `gh api repos/benshapyro/tycho-ai/pulls/770`.
- ADR 14's amendment "learning the player's words" is **proposed**, at the end of `docs/adr/0014-the-brain-voice-and-sequences.md`. The PR can't merge until Ben approves its text — stated: project rules (ADR changes are Ben's).
- Cloud checks on the commit: `ruff format` and `ruff check` clean on `src tests tools`; pyright clean on every changed file (the 80 errors left are the Windows-only `winrt` imports in `src/tycho/eyes/` and two spike tools, the same without this change); `pytest --ignore=tests/test_microphone.py` 3,807 passed, 22 failed, and those 22 are Windows-only and fail on `main` in the cloud too — verified: run 13 Dec, with the repo's `.venv`.
- The free replay says no wrong press: `uv run python tools/bench/learning_report.py` prints "428 eval cases; 27 ask for one command the slow way today. Learned 11 ... Wrong presses after learning: 0" — verified: run 13 Dec. `tests/test_learning_eval.py` holds it.
- On Ben's two saved sessions (26 and 27 November, `--log`), the learner offers exactly three phrases: "binding mode" and "miny mode" for mining mode, "cross landing" for request landing — verified: same tool, the two logs in the project's shared files.
- Windows CI and the Claude review had started and not finished when this note was written — unknown: check the PR.
- No paid brain eval was run — inferred: nothing under `src/tycho/brain/` changed, and the briefing and tools are byte for byte the same.
- Nobody has tried it by ear in the game — verified: Ben's PC wasn't connected to this thread.
- The other 1.2 work (PR #764, game switching) wasn't touched; both PRs change `start/run.py` and `start/assemble.py`, so whichever merges second will need `main` merged in — inferred: from the coordinator's file list for #764.

First step: read the review on #770, fix only blocking findings in one push, and file the rest as one `from-review` issue on milestone 1.1.

Don't redo: the rule book's tightening (see What went wrong), the screenshots (in the project's shared files, folder `learning/`), the upgrade fixture for `learning.toml`.

Read first: `src/tycho/learning/rules.py` (its docstring is the rule list), the amendment in ADR 14, `tools/bench/README.md`'s last section.

Outside the project: three screenshots and Ben's two play logs are in the project's shared files, not the repo (the logs hold what he said).

AI next steps:
1. Drive #770 to green; ask the project's coordinator for a merge turn once Ben has approved the amendment, then mark the amendment accepted with the date and his words, as #762 did.
2. After it merges, tick nothing on #51: it stays open for self-healing and the PC check. Note on #51 what part 1 shipped.
3. When Ben's PC is on and he isn't playing, run the by-ear check below with a build from `main`.

Person's next steps (Ben; the AI does not do these). Next session: ask whether each is done.
1. Approve or change the amendment's text (a decision card is in the project thread).
2. On the PC, in the game: say "miny mode" (Claude works it out), then "learn that", then "miny mode" again and see that it's instant; then "when I say wheels out, gear down" and "wheels out"; then "unlearn that".

## Why

- Changed: a new `src/tycho/learning/` package (rules, lessons, book, teaching, declined), a hook in the session before routing, the window's Tycho noticed card, a phrase change applying at once, the matcher's word lists moved to `commands/phrases.py`, a free replay tool and its test, docs and the proposed amendment.
- Decided (this thread, for Ben to confirm with the amendment): offers are never spoken and never applied without a yes; nothing is learned for confirm-grade, travel or `named` commands; no new setting (`settings.py` is at 500 lines, and a setting grows the brain's settings tool, which is what tipped the eval in #756); teaching is decided by code, not a brain tool, so it needs no key and can't be talked into anything.
- Tried and dropped: a rule refusing any phrase that wraps a known phrase in more words ("computer, lights on"). It blocked good lessons ("turn on cruise control") and caught nothing the five-word cap and the news check didn't.

## What went wrong

Previous note: none for this topic (the newest note in the folder is from 19 November, about 0.8).

- Corrections from the person: none; Ben was away for the whole build.
- Took more than one try: the rule book. The first version passed 51 unit tests and would still have offered "like I said, lower the gear", "they're shooting at us, flares" and "switch to" (a cut-off request).
- Worked well: replaying Ben's real logs before designing. They gave the numbers (2.8 s against 0.25 s) and the three real phrases the tests are built on.
- Cost more than it should: the report's first "instant afterwards" count (28) was wrong. It compared command objects, which change when a phrase is added, so cases that were already instant counted as new. The right number was 21, then 11 after the rules tightened.

### Lesson: unit tests of each rule didn't show what the rules let through
- What happened: every rule had a passing test, and the rule book still let whole sentences become instant commands. Only playing all 428 eval cases through it showed that, and the trick cases (written for the brain) were the ones that exposed it.
- Lesson: for anything that decides what gets pressed, run the whole eval set through it and read the list of what it accepted, before trusting per-rule tests.
- Applies when: a new gate, matcher or rule book. Doesn't apply to code that can't cause a press.
- Caught by: the replay tool, by reading its output rather than its total.
- Severity: serious (it would have made wrong offers, one yes away from a wrong instant press).
- Belongs in: a test, and it now is one: `tests/test_learning_eval.py`.
- Seen before: none in this folder; the same shape as the trick-phrase lesson in the rebuild retrospective.
