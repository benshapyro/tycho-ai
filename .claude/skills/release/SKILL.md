---
name: release
description: Publish a new Tycho version. Bumps the version in a PR, takes the installer CI built from main, checks it, drafts the GitHub release with notes and a SHA-256, and publishes once the maintainer agrees. Use when working in the Tycho repository and asked to release, ship, tag or publish a version, or to make an installer available to players.
---

# Release Tycho

Players get Tycho from GitHub Releases. The `tycho-setup` skill installs the latest one, and Tycho's update check compares against it. Nothing is published without the maintainer's explicit OK: a published release reaches every player who runs the update check.

## 1. Choose the version

- **Which number:** while Tycho is 0.x, raise the second number for new features (0.3.0 to 0.4.0) and the third for fixes only (0.3.0 to 0.3.1). Ask the maintainer if it's unclear.
- **The only place it's written** is `pyproject.toml`; `tycho --version` reads it from the package metadata.
- **Check what's already out:** `gh release list` and `git tag --list`.

## 2. Bump it in a PR

```
git checkout main && git pull
git checkout -b release/<version>
uv version <version> --no-sync      # updates pyproject.toml and uv.lock
```

In the same PR, move everything under **Unreleased** in `CHANGELOG.md` to a new `## [<version>] - <YYYY-MM-DD>` section, leave **Unreleased** empty, and update the compare links at the bottom.

Also in the same PR, keep this version's player files for the upgrade tests (#612): `uv run python tools/upgrades/make_fixtures.py --this <version>` writes them with the code being released. `tests/test_upgrades.py` fails without them, since every version in the changelog needs its folder.

Commit (`chore(release): <version>`), push, open a PR, wait for CI and the Claude review, and merge when the maintainer says so.

## 3. Take the installer CI built from main

The **Build** workflow (`.github/workflows/build.yml`) builds `TychoSetup-<version>.exe` on every push to `main`. Before it builds the installer, it smoke-tests the frozen app and checks the third-party notices.

```
gh run list --branch main --workflow build.yml --limit 1      # wait for success on the merge commit
gh run download <run id> -n tycho-installer -D <empty folder>
sha256sum <folder>/TychoSetup-<version>.exe
```

The file name must carry the new version. Use the installer from the merge commit's own run: its commit is the one the tag will point to.

**Once Tycho is signed** (the `SIGNPATH_ORGANIZATION_ID` variable is set: `gh variable list`), take a signed installer instead: start Build by hand on `main` with signing, while `main` is still at the merge commit, and ask the maintainer to approve its two requests in SignPath (the programs, then the installer). Download that run's `tycho-installer`, and check `Get-AuthenticodeSignature` says `Valid` before hashing it. See `docs/code-signing.md`.

```
gh workflow run build.yml --ref main -f sign=true
```

## 4. Draft the release

Start from the version's section in `CHANGELOG.md`: it lists what changed, in players' words, with links. If something merged since the last release is missing from it, add it there too. The notes then expand it for a reader who has never heard of Tycho.

Write the notes for players, not developers. Assume the reader has never heard of Tycho and isn't technical: plain words, short sections, and a concrete example for each change (what you say, and what Tycho does). Explain any term (the Tile, push-to-talk) the first time it appears.

- what's new since the last release, by what a player notices, most noticeable first; fixes and work behind the scenes go last, in a line or two;
- how to install (link the README's Install section; SmartScreen's **More info**, then **Run anyway**, while the installer is unsigned);
- a **Code signing policy** line linking the README's [Code signing policy](https://github.com/benshapyro/tycho-ai#code-signing-policy) (SignPath Foundation asks that the term appears on each release page);
- known limits;
- **How to roll back** (step 6): the previous version's release page, and any player file it can't read once this version has written it, with what to do about it. Say "nothing to undo" when that's so;
- the SHA-256 line, `SHA-256 of \`TychoSetup-<version>.exe\`: \`<hash>\``, which the `tycho-setup` skill checks against;
- the unofficial-fan-project notice from `NOTICE`.

Also, in the release PR, move anything this release ships from the README's **Coming** list to **Works today**, and add new plans to **Coming** with their issue links.

Before the release PR, check the open issues labelled `from-review` (`gh issue list --label from-review`): the Medium and Low review findings left when their PR merged (`docs/review-severity.md`). Fix every Medium, or ask the maintainer which may wait for the next release; Lows may wait or be closed.

`git log --oneline <last tag>..main` lists what changed, to check the changelog against. Then create the release as a draft:

```
gh release create v<version> <folder>/TychoSetup-<version>.exe --draft --target <merge commit sha> --title "Tycho <version>" --notes-file notes.md
```

Before you ask, check what the previous version makes of this version's files, so the rollback line is true. On the PC, in a worktree of the previous tag, put this version's fixtures in place of its `main` folder and run its upgrade tests:

```
git worktree add --detach ../tycho-previous v<previous>
rm -r ../tycho-previous/tests/fixtures/upgrades/main
cp -r tests/fixtures/upgrades/<version> ../tycho-previous/tests/fixtures/upgrades/main
cd ../tycho-previous && uv sync --no-group gpu && uv run pytest tests/test_upgrades.py -k main
```

A test that fails names a file the previous version can't read. An unknown setting is only ignored; a `version` above its `CURRENT_VERSION`, or a value it doesn't know, stops it starting until the player fixes that line. Put each one in the rollback line, then `git worktree remove ../tycho-previous`.

Give the maintainer the draft's link, and ask whether to publish. The ask says how to roll back, in the same words as the notes.

## 5. Publish, and check

Only when the maintainer agrees:

```
gh release edit <draft tag from the link> --draft=false --latest
git fetch --tags && git rev-parse v<version>     # the tag is on the merge commit
uv run python -c "from tycho import updates; print(updates.latest_release())"
```

The last line must print the new version: that's what installed copies of Tycho will see.

## 6. If the release goes wrong: roll back

Only when the maintainer decides to. Two parts: stop offering the bad version, and help players who already have it.

```
gh release edit v<previous> --latest          # the update check now sees the previous version
gh release edit v<version> --draft=true        # hides the bad one; its tag stays
```

Tycho's update check only offers a version newer than the running one, so a player already on the bad version isn't moved back by this. They download `TychoSetup-<previous>.exe` from the previous release's page and run it: it installs over the bad version (same app id), and keys, settings and other player files stay where they are. Tell them anything from the rollback line (above) that they need to fix by hand.

Then fix forward: the fix goes out as a new, higher version (a third-number bump), never by reusing the bad version's number. Delete the bad draft and its tag only once the fixed version is out, and only with the maintainer's OK.
