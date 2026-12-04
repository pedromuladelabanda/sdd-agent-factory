"""Validator tests of work item 011-guard-go-ahead-required (slice 2: AC-11 to AC-16).

The tests build a synthetic registry under tmp_path, point validate_registry.ROOT at it with
monkeypatch, and run vr.main(). Names are test_g011_acN_tcN_...; every run for this item selects
them with -k g011 (item 010 also has test_acN_ names). Refusal cases come first.
Slice 3 (below the banner at the end) adds the docs and log_event pins (AC-17, AC-19).
"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

import validate_registry as vr

REAL_REGISTRY = Path(__file__).resolve().parent.parent / "registry" / "repos.yaml"
REPO_ROOT = REAL_REGISTRY.parent.parent
REAL_EVENTS = REPO_ROOT / "state" / "events.jsonl"
AUTONOMY_DOC = REPO_ROOT / "factory" / "autonomy.md"
LOG_EVENT = REPO_ROOT / "scripts" / "log_event.py"
FIELD = "go_ahead_required"
_ABSENT = object()


def _repo(**over):
    """A synthetic valid supervised repo entry; keyword values replace or add keys."""
    repo = {
        "name": "demo-011",
        "default_branch": "main",
        "integration_branch": "main",
        "sdd": "speckit",
        "autonomy": "supervised",
        "stack": ["python"],
        "verify": "python -m pytest",
        "ask_first": ["secrets"],
        "standards": ["core"],
        "notify": "telegram",
    }
    repo.update(over)
    return repo


def _autonomous(**over):
    gates = {"pr_go_ahead": "auto"}
    return _repo(autonomy="autonomous", instructions=["CLAUDE.md"], gates=gates, **over)


def _registry(tmp_path, monkeypatch, repo, defaults_extra=None):
    """Write a synthetic registry, point the validator at it, run it; return (code, output lines)."""
    real = yaml.safe_load(REAL_REGISTRY.read_text(encoding="utf-8"))
    defaults = dict(real["defaults"])
    defaults.update(defaults_extra or {})
    folder = tmp_path / "registry"
    folder.mkdir()
    doc = {"version": 2, "owner": "demo", "defaults": defaults, "repos": [repo]}
    (folder / "repos.yaml").write_text(yaml.safe_dump(doc), encoding="utf-8")
    monkeypatch.setattr(vr, "ROOT", tmp_path)
    return doc


def _run(capsys):
    code = vr.main()
    return code, capsys.readouterr().out.splitlines()


# ------------------------------------------------------------------ refusals first

def test_g011_ac11_tc11_true_with_auto_is_rejected(tmp_path, monkeypatch, capsys):
    _registry(tmp_path, monkeypatch, _autonomous(go_ahead_required=True))
    code, lines = _run(capsys)
    named = [ln for ln in lines if "demo-011" in ln and FIELD in ln]
    assert code == 1, lines
    assert named, lines


@pytest.mark.parametrize(
    "value",
    ["true", 1, None, ["x"]],
    ids=["string-true", "one", "null-value", "list-value"],
)
def test_g011_ac12_tc12_non_boolean_values_are_rejected(tmp_path, monkeypatch, capsys, value):
    _registry(tmp_path, monkeypatch, _repo(go_ahead_required=value))
    code, lines = _run(capsys)
    named = [ln for ln in lines if "demo-011" in ln and FIELD in ln]
    assert code == 1, lines
    assert named, lines


@pytest.mark.parametrize("value", [True, False], ids=["defaults-true", "defaults-false"])
def test_g011_ac15_tc15_field_in_defaults_is_rejected(tmp_path, monkeypatch, capsys, value):
    _registry(tmp_path, monkeypatch, _repo(), defaults_extra={FIELD: value})
    code, lines = _run(capsys)
    named = [ln for ln in lines if ln.startswith("defaults:") and FIELD in ln]
    assert code == 1, lines
    assert named, lines


# ------------------------------------------------------------------ characterization and control

def test_g011_ac14_tc14a_synthetic_registry_is_valid_without_the_field(tmp_path, monkeypatch, capsys):
    _registry(tmp_path, monkeypatch, _repo())
    code, lines = _run(capsys)
    assert code == 0, lines
    assert lines == ["registry ok: 1 repos"]


@pytest.mark.parametrize("value", [_ABSENT, False], ids=["absent", "false"])
def test_g011_ac14_tc14b_absent_or_false_is_accepted_with_auto(tmp_path, monkeypatch, capsys, value):
    extra = {} if value is _ABSENT else {FIELD: value}
    _registry(tmp_path, monkeypatch, _autonomous(**extra))
    code, lines = _run(capsys)
    assert code == 0, lines
    assert lines == ["registry ok: 1 repos"]


@pytest.mark.parametrize("gate", ["manual", "shadow"])
def test_g011_ac13_tc13_true_is_accepted_with_manual_or_shadow(tmp_path, monkeypatch, capsys, gate):
    _registry(tmp_path, monkeypatch, _repo(gates={"pr_go_ahead": gate}, go_ahead_required=True))
    code, lines = _run(capsys)
    assert code == 0, lines
    assert lines == ["registry ok: 1 repos"]


def test_g011_ac13_tc13_true_is_accepted_on_an_observe_repo(tmp_path, monkeypatch, capsys):
    repo = _repo(autonomy="observe", go_ahead_required=True)
    del repo["ask_first"]
    _registry(tmp_path, monkeypatch, repo)
    code, lines = _run(capsys)
    assert code == 0, lines
    assert lines == ["registry ok: 1 repos"]


@pytest.mark.parametrize("repo", [{"autonomy": "supervised"}], ids=["no-gates"])
def test_g011_ac13_tc13_true_is_accepted_without_a_gates_block(repo):
    errors: list[str] = []
    entry = _repo(go_ahead_required=True, **repo)
    assert "gates" not in entry
    vr.check_go_ahead_required("demo-011", entry, errors)
    assert errors == []


def test_g011_ac16_tc16_real_registry_validates_and_sets_no_field(capsys):
    code = vr.main()
    lines = capsys.readouterr().out.splitlines()
    data = yaml.safe_load(REAL_REGISTRY.read_text(encoding="utf-8"))
    holders = [r.get("name") for r in data["repos"] if FIELD in r]
    assert code == 0, lines
    assert holders == []
    assert FIELD not in (data.get("defaults") or {})


# ------------------------------------------------------------------ slice 3: docs and boundary pins
# Item 011-guard-go-ahead-required, slice 3. TC-17 is red until the docs are written. TC-19 is a plain
# regression pin: log_event.py knows no registry flag (item 012 owns any change to it). Child processes
# get an explicit env with FACTORY_EVENTS under tmp_path; the real state/events.jsonl must not change.

def _digest(path):
    data = path.read_bytes()
    return len(data), hashlib.sha256(data).hexdigest()


def test_g011_ac17_tc17_autonomy_doc_section_3_names_the_field():
    text = AUTONOMY_DOC.read_text(encoding="utf-8")
    start = text.index("## 3.")
    end = text.index("## 4.")
    section = text[start:end]
    assert FIELD in section
    assert "the owner" in section
    assert "012" in section


def test_g011_ac17_tc17_registry_header_lists_the_field_above_version():
    text = REAL_REGISTRY.read_text(encoding="utf-8")
    header = text[: text.index("\nversion:")]
    header_lines = [ln for ln in header.splitlines() if FIELD in ln]
    assert header_lines, "header has no line for the field"
    assert all(ln.lstrip().startswith("#") for ln in header_lines)


def test_g011_ac19_tc19_log_event_still_accepts_auto_mode(tmp_path):
    log = tmp_path / "events.jsonl"
    env = dict(os.environ)
    env["FACTORY_EVENTS"] = str(log)
    env["PYTHONUTF8"] = "1"
    data = json.dumps({"gate": "pr_go_ahead", "mode": "auto", "factory_verdict": "approve"})
    before = _digest(REAL_EVENTS)
    proc = subprocess.run(
        [sys.executable, str(LOG_EVENT), "--repo", "demo-011", "--item", "011-demo",
         "--phase", "gate", "--agent", "orchestrator", "--status", "done", "--data", data],
        env=env, cwd=str(tmp_path), capture_output=True, text=True,
    )
    after = _digest(REAL_EVENTS)
    lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    event = json.loads(lines[0]) if lines else {}
    assert proc.returncode == 0, proc.stderr
    assert len(lines) == 1
    assert event.get("data", {}).get("mode") == "auto"
    assert event.get("repo") == "demo-011"
    assert after == before

@pytest.mark.parametrize("policy,allowed", [
    ("repos: [{name: demo-011}]", True),
    ("repos: [{name: demo-011, go_ahead_required: false}]", True),
    ("repos: [{name: demo-011, go_ahead_required: true}]", False),
    ("repos: [{name: demo-011, go_ahead_required: 0}]", False),
    ("repos: [{name: demo-011, go_ahead_required: null}]", False),
    ("repos: [{name: another-repo}]", True),
    ("repos: [", False),
    ("repos: [{name: demo-011, gates: {pr_go_ahead: 1}}]", False),
    ("repos: [{name: demo-011, go_ahead_required: true, go_ahead_required: false}]", False),
])
def test_012b_cli_applies_auto_policy_before_writing(tmp_path, monkeypatch, policy, allowed):
    import factory_common
    import log_event
    registry = tmp_path / "policy.yaml"
    registry.write_text(policy, encoding="utf-8")
    log = tmp_path / "events.jsonl"
    monkeypatch.setattr(factory_common, "REGISTRY", registry)
    monkeypatch.setattr(log_event, "LOG", log)
    data = json.dumps({"gate": "pr_go_ahead", "mode": "auto", "factory_verdict": "approve"})
    monkeypatch.setattr(sys, "argv", [str(LOG_EVENT), "--repo", "demo-011", "--item", "011-demo",
                                    "--phase", "gate", "--agent", "orchestrator", "--status", "done", "--data", data])
    if allowed:
        log_event.main()
        assert len(log.read_text(encoding="utf-8").splitlines()) == 1
    else:
        with pytest.raises(SystemExit, match="automatic pr_go_ahead"):
            log_event.main()
        assert not log.exists()
