#!/usr/bin/env python3
"""Validate registry/repos.yaml. Exit 1 with a list of errors.

Every repo is validated after the registry `defaults` block is merged into it (the repo wins).
"""
import copy
import sys
from pathlib import Path

import yaml

from headless_policy import check_allow_patterns

ROOT = Path(__file__).resolve().parent.parent
AUTONOMY = {"observe", "supervised", "autonomous"}
SDD = {"bmad", "speckit", "none", "unknown"}
REQUIRED = ["name", "default_branch", "integration_branch", "sdd", "autonomy", "stack", "verify"]

GATE_KEYS = ["classification", "spec_simple", "spec_complex", "plan", "pr_go_ahead", "merge_integration"]
GATE_STATES = {"manual", "shadow", "auto"}
MERGE_STRATEGIES = {"merge", "squash", "rebase"}
SLACK_VISIBILITY = {"summary_only", "full"}
NOTIFY_CHANNELS = {"slack", "telegram"}
MONITORING_TRANSPORTS = {"github-issue", "slack", "webhook", "none"}
MONITORING_AUTO_START = {"diagnosis", "candidate"}
STANDARDS_DIR = ROOT / "factory" / "standards"
TDD_KEYS = {"test_command", "ac_test_command", "report_format", "ac_tag_convention", "ignore_markers", "report_path"}
TDD_REPORT_FORMATS = {"junit", "tap", "json", "text"}


def deep_merge(base: dict, over: dict) -> dict:
    """Return base with over merged in; dicts merge recursively, everything else is replaced."""
    out = copy.deepcopy(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def known_standards() -> set[str]:
    names = {"core"} if (STANDARDS_DIR / "core").is_dir() else set()
    stacks = STANDARDS_DIR / "stacks"
    if stacks.is_dir():
        names |= {p.stem for p in stacks.glob("*.md")}
    return names


def check_gates(name: str, repo: dict, errors: list[str]) -> None:
    gates = repo.get("gates") or {}
    for key in gates:
        if key not in GATE_KEYS:
            errors.append(f"{name}: unknown gate '{key}' (allowed: {GATE_KEYS})")
    for key in GATE_KEYS:
        state = gates.get(key)
        if state not in GATE_STATES:
            errors.append(f"{name}: gates.{key} must be one of {sorted(GATE_STATES)}")
    autonomy = repo.get("autonomy")
    if autonomy == "observe":
        for key in GATE_KEYS:
            if gates.get(key) != "manual":
                errors.append(f"{name}: observe repos must keep every gate 'manual' (gates.{key})")
    # pr_go_ahead is the gate the autonomy level has always meant.
    if autonomy == "autonomous" and gates.get("pr_go_ahead") != "auto":
        errors.append(f"{name}: autonomy 'autonomous' requires gates.pr_go_ahead: auto")
    if autonomy == "supervised" and gates.get("pr_go_ahead") == "auto":
        errors.append(f"{name}: gates.pr_go_ahead 'auto' requires autonomy 'autonomous'")
    # Ladder order (factory/autonomy.md section 2): merge needs the earlier gates already automatic.
    if gates.get("merge_integration") == "auto":
        for need in ("spec_simple", "pr_go_ahead"):
            if gates.get(need) != "auto":
                errors.append(f"{name}: gates.merge_integration 'auto' requires gates.{need}: auto")
    for key in ("spec_complex", "plan"):
        if gates.get(key) == "auto" and gates.get("merge_integration") != "auto":
            errors.append(f"{name}: gates.{key} 'auto' requires gates.merge_integration: auto (autonomy tier order)")
    sample = repo.get("audit_sample")
    if not isinstance(sample, (int, float)) or isinstance(sample, bool) or not 0 <= sample <= 1:
        errors.append(f"{name}: audit_sample must be a number between 0 and 1")


def check_go_ahead_required(name: str, repo: dict, errors: list[str]) -> None:
    """go_ahead_required: true means the PR go-ahead must come from the owner, never automatically."""
    if "go_ahead_required" not in repo:
        return
    value = repo["go_ahead_required"]
    if not isinstance(value, bool):
        errors.append(f"{name}: go_ahead_required must be true or false")
        return
    gates = repo.get("gates") or {}
    if value is True and gates.get("pr_go_ahead") == "auto":
        errors.append(f"{name}: go_ahead_required true is incompatible with gates.pr_go_ahead: auto")


def check_inputs(name: str, repo: dict, errors: list[str]) -> None:
    inputs = repo.get("inputs") or {}
    gi = inputs.get("github_issues") or {}
    if not isinstance(gi.get("enabled"), bool):
        errors.append(f"{name}: inputs.github_issues.enabled must be true or false")
    if gi.get("enabled") and repo.get("autonomy") == "observe":
        errors.append(f"{name}: inputs.github_issues cannot be enabled on observe repos")
    poll = gi.get("poll_seconds")
    if not isinstance(poll, int) or isinstance(poll, bool) or poll < 60:
        errors.append(f"{name}: inputs.github_issues.poll_seconds must be an integer of at least 60")
    if not isinstance(gi.get("accept_authors"), list) or not gi.get("accept_authors"):
        errors.append(f"{name}: inputs.github_issues.accept_authors must be a non-empty list")
    mon = inputs.get("monitoring") or {}
    if mon.get("transport") not in MONITORING_TRANSPORTS:
        errors.append(f"{name}: inputs.monitoring.transport must be one of {sorted(MONITORING_TRANSPORTS)}")
    if mon.get("auto_start") not in MONITORING_AUTO_START:
        errors.append(f"{name}: inputs.monitoring.auto_start must be one of {sorted(MONITORING_AUTO_START)}")
    cap = mon.get("max_auto_per_day")
    if cap is not None and (not isinstance(cap, int) or isinstance(cap, bool) or cap < 1):
        errors.append(f"{name}: inputs.monitoring.max_auto_per_day must be null or an integer of at least 1")
    if mon.get("transport") != "none" and repo.get("autonomy") == "observe":
        errors.append(f"{name}: monitoring inputs are not allowed on observe repos")
    if repo.get("production") is not True and repo.get("production") is not False:
        errors.append(f"{name}: production must be true or false")
    if repo.get("production") is True and mon.get("transport") == "none":
        errors.append(f"{name}: a repo in production needs inputs.monitoring.transport (not 'none')")
    adv = inputs.get("advisories") or {}
    if adv.get("policy") != "candidate":
        errors.append(f"{name}: inputs.advisories.policy must be 'candidate' (advisories never auto-start)")


def check_tdd(name: str, repo: dict, errors: list[str]) -> None:
    tdd = repo.get("tdd")
    if tdd is None:
        return
    if not isinstance(tdd, dict):
        errors.append(f"{name}: tdd must be a mapping")
        return
    for key in tdd:
        if key not in TDD_KEYS:
            errors.append(f"{name}: unknown tdd key '{key}' (allowed: {sorted(TDD_KEYS)})")
    if not tdd.get("test_command"):
        errors.append(f"{name}: tdd.test_command is required when a tdd block is present")
    if tdd.get("report_format") not in TDD_REPORT_FORMATS:
        errors.append(f"{name}: tdd.report_format must be one of {sorted(TDD_REPORT_FORMATS)}")
    markers = tdd.get("ignore_markers", [])
    if not isinstance(markers, list):
        errors.append(f"{name}: tdd.ignore_markers must be a list")


def check_headless(name: str, repo: dict, errors: list[str]) -> None:
    """headless_allow: Bash patterns an unattended agent may run in this repo (scripts/headless_policy.py)."""
    if "headless_allow" not in repo:
        return
    if repo.get("autonomy") == "observe":
        errors.append(f"{name}: headless_allow not allowed on observe repos")
    errors.extend(f"{name}: {e}" for e in check_allow_patterns(repo["headless_allow"]))


def check_notify(name: str, repo: dict, errors: list[str]) -> None:
    notify = repo.get("notify")
    channels = notify if isinstance(notify, list) else [notify]
    if not channels or any(c not in NOTIFY_CHANNELS for c in channels):
        errors.append(f"{name}: notify must be one of {sorted(NOTIFY_CHANNELS)} or a list of them")


def check_standards(name: str, repo: dict, known: set[str], errors: list[str]) -> None:
    standards = repo.get("standards")
    if not isinstance(standards, list) or not standards:
        errors.append(f"{name}: standards must be a non-empty list")
        return
    if "core" not in standards:
        errors.append(f"{name}: standards must include 'core'")
    for std in standards:
        if std not in known:
            errors.append(f"{name}: unknown standard '{std}' (known: {sorted(known)})")


def main() -> int:
    data = yaml.safe_load((ROOT / "registry" / "repos.yaml").read_text(encoding="utf-8"))
    defaults = data.get("defaults") or {}
    known = known_standards()
    errors: list[str] = []
    names = set()
    if "go_ahead_required" in defaults:
        errors.append("defaults: go_ahead_required must be set per repo, never in defaults")
    for raw in data.get("repos", []):
        name = raw.get("name", "<no name>")
        repo = deep_merge(defaults, raw)
        for key in REQUIRED:
            if key not in repo:
                errors.append(f"{name}: missing '{key}'")
        if name in names:
            errors.append(f"{name}: duplicate")
        names.add(name)
        if repo.get("autonomy") not in AUTONOMY:
            errors.append(f"{name}: autonomy must be one of {sorted(AUTONOMY)}")
        if repo.get("sdd") not in SDD:
            errors.append(f"{name}: sdd must be one of {sorted(SDD)}")
        if repo.get("autonomy") in {"supervised", "autonomous"} and not repo.get("ask_first"):
            errors.append(f"{name}: working repos need an 'ask_first' list")
        if repo.get("autonomy") == "autonomous" and not repo.get("instructions"):
            errors.append(f"{name}: autonomous repos must list 'instructions' agents read first")
        so = repo.get("second_opinion")
        if so is not None:
            if so.get("provider") != "codex":
                errors.append(f"{name}: second_opinion.provider must be 'codex'")
            if repo.get("autonomy") == "observe":
                errors.append(f"{name}: second_opinion not allowed on observe repos")
        if repo.get("merge_strategy") not in MERGE_STRATEGIES:
            errors.append(f"{name}: merge_strategy must be one of {sorted(MERGE_STRATEGIES)}")
        if (repo.get("slack") or {}).get("visibility") not in SLACK_VISIBILITY:
            errors.append(f"{name}: slack.visibility must be one of {sorted(SLACK_VISIBILITY)}")
        check_standards(name, repo, known, errors)
        check_gates(name, repo, errors)
        check_go_ahead_required(name, repo, errors)
        check_inputs(name, repo, errors)
        check_tdd(name, repo, errors)
        check_notify(name, repo, errors)
        check_headless(name, repo, errors)
    if errors:
        print("\n".join(errors))
        return 1
    print(f"registry ok: {len(names)} repos")
    return 0


if __name__ == "__main__":
    sys.exit(main())
