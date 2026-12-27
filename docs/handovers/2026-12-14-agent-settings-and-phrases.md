# Settings and phrases for the player's agent (#196, steps 1 to 3) — handover 2026-12-14 00:21 UTC

- Project / branch: Tycho / `claude/project-thread-n2t6ct`, PR #774 (on `main` 8d014d7, which has #764's game switching merged in)
- Person: Ben, the maintainer, who decides ADR changes, releases and anything public
- Others mentioned: none
- Tool: Claude Code (a cloud thread in Ben's Claude project for Tycho)
- Models: Claude Fable 5.2; no helper agents
- Versions: handbook "Last changed" unknown; skills: learning-loop handover (version unknown)

Replaces `2026-12-13-learning-the-players-words.md` for this thread: PR #770 merged (c570282) after Ben approved ADR 14's amendment, and its review leftovers are #771. Ben then asked "what about making tycho an actual agent-native product?". This thread answered with three meanings, recommended finishing #196 first, and built its first three steps while a decision card on the order was still open.

## Next

State:
- `tycho settings get|set` and `tycho phrases list|add|remove` are built and in PR #774, open, not merged — verified: `gh api repos/benshapyro/tycho-ai/pulls/774`.
- A running Tycho takes up a `settings.toml` or `commands.toml` changed outside it within about 2 s (`src/tycho/start/outside.py`) — verified in the cloud by `tests/test_outside.py`, which drives the real `serve` loop with a fake session. Not tried on a PC with the game.
- Cloud checks on the commit: `ruff format` and `ruff check` clean on `src tests tools`; pyright clean on every changed file; `pytest --ignore=tests/test_microphone.py` 3,910 passed, 22 failed, the same 22 Windows-only tests that fail on `main` in the cloud — verified: run 14 Dec with the repo's `.venv`, after merging `main`.
- `runtime.instance.running()` (is a Tycho running: `OpenMutexW`) has one test that runs only on Windows; Windows CI passed on 00502c8 — verified: the commit's check runs (`check`, `installer`, `claude-review` all success).
- The Claude review found nothing blocking. Three of its four notes are fixed in this PR (the refusal no longer names `settings.toml`; `--json` survives a name outside the console's code page; a file caught empty or part way through a save changes nothing); the fourth is filed as #775 (`from-review`, 1.1) — verified: the PR's comments.
- No ADR is changed. The watcher is ADR 5's own third way in ("reloaded when it changes") — inferred: from ADR 5's text; Ben hasn't been asked to confirm that reading.
- No paid brain eval was run — inferred: nothing under `src/tycho/brain/` changed.
- Step 4 of #196, an MCP server, is not started — verified: nothing in the repo listens on a port.
- Ben's decision card "Make Tycho agent-native: which step should I build first?" was unanswered when this note was written — stated: the project thread.

First step: check CI on the PR's head, then ask the project's coordinator for a merge turn.

Don't redo: the choice to call the window's `Bridge` from the commands instead of writing a second set of checks; the skills' wording (`tests/test_agent_skills.py` runs every `tycho settings set` they show).

Read first: the docstrings of `src/tycho/cli/window.py` and `src/tycho/start/outside.py`, then issue #196.

AI next steps:
1. Drive #774 to green and merge on the coordinator's turn.
2. After the merge, tick steps 1 to 3 on #196 and leave it open for step 4. Add to #771 that the commands are a third writer of `commands.toml`.
3. For step 4, draft the ADR text first (a local MCP server: 127.0.0.1, a token, which tools, and that it presses nothing on its own) and bring it to Ben. Build nothing before he approves it.

Person's next steps (Ben; the AI does not do these). Next session: ask whether each is done.
1. Say whether the command line should keep the stricter rule (a safeguard or privacy choice only goes down or off there), or follow the window exactly. It is one check in `cli/window.py`.
2. Answer the agent-native card, or say in words what to build after #196's step 3.
3. On the PC, with Tycho running: run `tycho settings set voice_volume 40%` in a terminal and hear the next line quieter; run `tycho phrases add landing_gear wheels out`, then say "wheels out".

## Why

- Changed: two new command groups in `src/tycho/cli/window.py`; `start/outside.py` with `Tracked` (the live callbacks, remembering what each last applied) and `Outside` (the watcher), run beside the session by `serve`; `runtime.instance.running`; `spoken_settings.loosens`; both player skills; the changelog, README, guide and the map in AGENTS.md.
- Decided (this thread, for Ben to confirm): the command line is stricter than the window for `lower_only` settings and for setup's three unasked questions, because the window is the player's hands and a command may be an agent's; the running Tycho never applies a raised safeguard from a changed file, it waits for a start; push-to-talk still needs `tycho bind`.
- Decided: polling the files' time and size every 2 s, not a new channel between the two programs. ADR 5 already says the file is reloaded, it also covers hand edits, and it adds nothing that listens.
- Tried and dropped: reloading the commands file on the voice loop with `Phrasebook.reload`. It parses on the loop (#771 already notes that for teaching), so the watcher loads on a thread and only swaps on the loop.

## What went wrong

Previous note: accurate. Its open items closed as it said (the review's one real finding fixed in 2018051, the rest filed as #771).

- Corrections from the person: none.
- Took more than one try: the skills. The first wording named `tycho settings` bare in prose, which `tests/test_agent_skills.py` rightly failed as a command that doesn't parse; renumbering the setup skill's steps to fit a new section broke its own cross-references, so the section went unnumbered at the end.
- Worked well: reading the bridge's docstring before designing. Its line "its controls are the player's own hands, not a sentence that might have been misheard" is what showed the issue's "same checks as the window" would hand an agent more than voice gets.
- Cost more than it should: #764 merged minutes after #774 opened, so the PR sat conflicted with no CI and no review until `main` was merged in and the PR toggled to draft and back. Also, after #770 merged, a force push of the reset branch failed with "stale info" because the remote branch had been deleted on merge. `git remote prune origin` and a plain push fixed it.

### Lesson: "the same checks as the window" is not the same trust
- What happened: #196 asks that the commands use the window's checks. The window lets the player turn safeguards on because the hand on the switch is theirs. The same call from a command line would have let an agent switch on key actions or screen looking, which the setup skill forbids in words only.
- Lesson: when one way in is reused for a new caller, ask who is at the controls, not only which checks run. Where the new caller is less trusted, give it the strictest existing rule (here, voice's) until the maintainer says otherwise.
- Applies when: adding an agent or API way in to something that has a GUI. Doesn't apply to read-only commands.
- Caught by: reading `desktop/bridge/__init__.py` and the setup skill's privacy rule before writing the commands.
- Severity: serious (it could have loosened a safeguard), caught before the PR, so nothing to act on now.
- Belongs in: a test, and it has them: `test_a_safeguard_only_goes_down_or_off` and `test_a_question_setup_has_not_asked_is_never_answered_for_the_player` in `tests/test_cli_window.py`.
- Seen before: none in this folder.
