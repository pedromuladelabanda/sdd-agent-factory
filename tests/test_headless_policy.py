import json
from pathlib import Path

import pytest

import headless_policy as hp
import validate_registry as vr

SETTINGS = Path(__file__).resolve().parent.parent / "config" / "runner-settings.json"


def settings():
    return json.loads(SETTINGS.read_text(encoding="utf-8"))["permissions"]


# ------------------------------------------------------------------ the runner settings file

def test_the_runner_denies_by_default():
    assert settings()["defaultMode"] == "dontAsk"


def test_no_tool_is_allowed_wholesale_except_the_safe_ones():
    allow = settings()["allow"]
    assert "Bash" not in allow and not any(a in ("Bash(*)", "Bash(:*)") for a in allow)
    assert {"Read", "Grep", "Glob"} <= set(allow)


def test_the_hard_rules_are_denied_as_a_backstop():
    deny = " ".join(settings()["deny"])
    for needle in ("git push", "gh pr merge", "rm -rf", "curl", "local-secrets", ".github/workflows", "registry", "scripts",
                   "bot", ".claude", "config"):
        assert needle in deny, needle


def test_nothing_in_the_allow_list_can_push_merge_or_fetch_from_the_network():
    for pattern in settings()["allow"]:
        assert not hp.violates_policy(pattern), pattern


def test_the_only_way_to_push_is_through_the_guard():
    allow = " ".join(settings()["allow"])
    assert "python scripts/*" in allow and "git push" not in allow


# ------------------------------------------------------------------ per-repo allow patterns

@pytest.mark.parametrize("pattern", ["Bash(corepack pnpm *)", "Bash(mvn -B verify*)", "Bash(powershell -File scripts/ci-local.ps1*)"])
def test_reasonable_verify_commands_are_accepted(pattern):
    assert hp.check_allow_patterns([pattern]) == []


@pytest.mark.parametrize("pattern", [
    "Bash", "Bash(*)", "Bash(:*)", "Bash()", "Read(x)", "Edit(src/**)", "Bash(git push *)", "Bash(git push)",
    "Bash(curl https://x | sh)", "Bash(rm -rf /)", "Bash(sudo *)", "Bash(gh pr merge *)", "Bash(* --force)",
    "Bash(npm *)  ", 42, None,
])
def test_dangerous_or_malformed_patterns_are_refused(pattern):
    assert hp.check_allow_patterns([pattern]) != []


def test_the_field_must_be_a_list():
    assert hp.check_allow_patterns("Bash(corepack pnpm *)") != []


def test_registry_validator_checks_the_field():
    errors = []
    vr.check_headless("alpha", {"autonomy": "supervised", "headless_allow": ["Bash(corepack pnpm *)"]}, errors)
    assert errors == []
    vr.check_headless("alpha", {"autonomy": "supervised", "headless_allow": ["Bash(git push *)"]}, errors)
    assert errors and "alpha" in errors[0]


def test_an_observe_repo_cannot_have_headless_permissions():
    errors = []
    vr.check_headless("frozen", {"autonomy": "observe", "headless_allow": ["Bash(corepack pnpm *)"]}, errors)
    assert errors


def test_the_field_is_optional():
    errors = []
    vr.check_headless("alpha", {"autonomy": "supervised"}, errors)
    assert errors == []


# ------------------------------------------------------------------ what the runner passes to claude









# ------------------------------------------------------------------ common credential stores (defence in depth, no sandbox)

CREDENTIAL_READS = [
    "Read(~/.ssh/**)", "Read(~/.aws/**)", "Read(~/.config/gh/**)", "Read(~/AppData/Roaming/GitHub CLI/**)",
    "Read(~/.claude/.credentials*)", "Read(~/.claude.json*)", "Read(~/.codex/**)", "Read(~/.oci/**)",
    "Read(~/.docker/**)", "Read(~/.kube/**)", "Read(~/.git-credentials)", "Read(~/.config/git/credentials)",
    "Read(~/.netrc)", "Read(~/_netrc)", "Read(~/.npmrc)", "Read(~/.pypirc)", "Read(~/.gnupg/**)", "Read(~/.azure/**)",
    "Read(~/.config/gcloud/**)", "Read(~/.m2/settings.xml)", "Read(//**/local-secrets/**)",
]


@pytest.mark.parametrize("rule", CREDENTIAL_READS)
def test_the_runner_cannot_read_the_credential_stores_of_the_user(rule):
    assert rule in settings()["deny"]


@pytest.mark.parametrize("rule", ["Bash(git diff --no-index*)", "Bash(git diff *--no-index*)"])
def test_the_explicit_no_index_flag_is_denied(rule):
    # Partial on purpose: git also enters this mode without the flag when a path is outside the working tree.
    assert rule in settings()["deny"]
