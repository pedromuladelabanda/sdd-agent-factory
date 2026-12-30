"""verify-green-for-head accepts only git_guard / implement events.

All data is synthetic: temporary repos and events files. The real state/events.jsonl is never written.
AC-3 and AC-6 are controls that pass before and after the fix.
"""
import json
import re
from pathlib import Path

import pytest

import git_guard
from test_git_guard import ITEM, REPO, checks, clone, git, good_events  # noqa: F401  (clone is a fixture)

ROOT = Path(__file__).resolve().parents[1]
CHECK = "verify-green-for-head"


def verify_event(head, result="green", agent="git_guard", phase="implement"):
    """A data.kind verify event; agent or phase None leaves the key out."""
    event = {"repo": "demo", "item": ITEM, "status": "done",
             "data": {"kind": "verify", "head": head, "result": result}}
    if agent is not None:
        event["agent"] = agent
    if phase is not None:
        event["phase"] = phase
    return event


def head_of(work):
    return git(work, "rev-parse", "HEAD")


def verify_passes(work, tmp_path, verify_events):
    """Run the checks with certification and go-ahead events plus the given verify events."""
    others = good_events(work)[1:]
    result = checks(work, tmp_path, events=[*verify_events, *others])
    assert result["certified"]["ok"] and result["go-ahead"]["ok"], "setup: the other evidence must be accepted"
    return result[CHECK]["ok"]


def test_ac1_tc1_green_from_another_agent_is_refused(clone, tmp_path):
    forged = verify_event(head_of(clone), agent="developer")
    assert verify_passes(clone, tmp_path, [forged]) is False


def test_ac2_tc1_git_guard_green_with_another_phase_is_refused(clone, tmp_path):
    forged = verify_event(head_of(clone), phase="verify")
    assert verify_passes(clone, tmp_path, [forged]) is False


@pytest.mark.parametrize("missing", ["agent", "phase"])
def test_ac2_tc2_green_without_agent_or_phase_is_refused(clone, tmp_path, missing):
    forged = verify_event(head_of(clone), **{missing: None})
    assert verify_passes(clone, tmp_path, [forged]) is False


def test_ac3_tc1_event_written_by_record_verify_passes(clone, tmp_path, monkeypatch):
    log = tmp_path / "events.jsonl"
    monkeypatch.setenv("FACTORY_EVENTS", str(log))
    assert git_guard.record_verify(REPO, ITEM, clone, timeout=60) == 0
    written = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(written) == 1
    assert verify_passes(clone, tmp_path, written) is True


@pytest.mark.parametrize("other", [{"agent": "developer"}, {"phase": "verify"}], ids=["agent", "phase"])
def test_ac4_tc1_forged_red_does_not_shadow_a_genuine_green(clone, tmp_path, other):
    head = head_of(clone)
    events = [verify_event(head), verify_event(head, result="red", **other)]
    assert verify_passes(clone, tmp_path, events) is True


@pytest.mark.parametrize("other", [{"agent": "developer"}, {"phase": "verify"}], ids=["agent", "phase"])
def test_ac5_tc1_forged_green_does_not_override_a_genuine_red(clone, tmp_path, other):
    head = head_of(clone)
    events = [verify_event(head, result="red"), verify_event(head, **other)]
    assert verify_passes(clone, tmp_path, events) is False


@pytest.mark.parametrize("case", ["latest-is-red", "green-for-older-head"])
def test_ac6_tc1_genuine_events_keep_the_latest_and_head_rules(clone, tmp_path, case):
    head = head_of(clone)
    if case == "latest-is-red":
        events = [verify_event(head), verify_event(head, result="red")]
    else:
        events = [verify_event("0" * 40)]
    assert verify_passes(clone, tmp_path, events) is False


def test_ac7_tc1_protocol_states_the_accepted_agent_and_phase():
    text = (ROOT / "factory" / "protocol.md").read_text(encoding="utf-8")
    paragraphs = [p for p in text.split("\n\n") if "record-verify" in p]
    assert len(paragraphs) == 1, "expected one paragraph about the record-verify event"
    paragraph = paragraphs[0].replace("`", "")
    assert re.search(r"\bagent git_guard\b", paragraph), "the accepted agent is not stated"
    assert re.search(r"\bphase implement\b", paragraph), "the accepted phase is not stated"
