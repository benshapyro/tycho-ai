"""The repository's own guards: CI's secret scan, the pull request template, and the
release skill's rollback step. Read as text, like the installer's checks: CI runs them."""

import re
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CI = REPO / ".github" / "workflows" / "ci.yml"
GITLEAKS = REPO / ".gitleaks.toml"
TEMPLATE = REPO / ".github" / "pull_request_template.md"
RELEASE = REPO / ".claude" / "skills" / "release" / "SKILL.md"


def test_ci_scans_every_commit_for_secrets_with_a_pinned_gitleaks() -> None:
    ci = CI.read_text("utf-8")
    assert "fetch-depth: 0" in ci, "the scan needs the branch's whole history"
    version = re.search(r'\$version = "(\d+\.\d+\.\d+)"', ci)
    sha256 = re.search(r'\$sha256 = "([0-9a-f]{64})"', ci)
    assert version, "gitleaks is pinned by version"
    assert sha256, "and by its download's SHA-256"
    assert "Get-FileHash" in ci, "the download is checked before it runs"
    assert "-ne $sha256" in ci
    assert re.search(r"gitleaks\.exe\"\)? git .*--exit-code 1", ci), "a finding fails the check"


def test_the_secret_scan_keeps_gitleaks_rules_and_allows_fakes_only_by_value() -> None:
    config = tomllib.loads(GITLEAKS.read_text("utf-8"))
    assert config["extend"]["useDefault"] is True
    for allow in config.get("allowlists", []):
        # A path or rule allowlist would let a real key in a test through.
        assert set(allow) <= {"description", "regexes"}, allow
        for pattern in allow["regexes"]:
            assert pattern.startswith("^"), pattern
            assert pattern.endswith("$"), pattern


def test_the_pr_template_asks_for_done_proof_and_who_checked() -> None:
    headings = re.findall(r"^## (.+)$", TEMPLATE.read_text("utf-8"), re.M)
    for wanted in ("What done means", "Proof it works", "Who checked it"):
        assert wanted in headings


def test_every_release_says_how_to_roll_back() -> None:
    skill = RELEASE.read_text("utf-8")
    assert "**How to roll back**" in skill, "the release notes carry a rollback line"
    assert re.search(r"^## \d+\. If the release goes wrong: roll back$", skill, re.M)
    assert "gh release edit v<previous> --latest" in skill
