#!/usr/bin/env python3
"""Append one event to state/events.jsonl (see factory/protocol.md)."""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from registry_policy import check_automatic_go_ahead

PHASES = [
    "intake", "specify", "plan", "implement", "test", "review", "certify", "release", "learn", "escalate",
    "inbox",   # ingestion of an automatic input (factory/inputs.md)
    "gate",    # a human or automatic gate decision (factory/autonomy.md)
    "slack",   # a chat interaction by the owner
]
STATUSES = ["started", "done", "blocked", "failed", "skipped"]
GATES = ["classification", "spec_simple", "spec_complex", "plan", "pr_go_ahead", "merge_integration"]
GATE_MODES = ["manual", "shadow", "auto"]
LOG = Path(os.environ.get("FACTORY_EVENTS") or Path(__file__).resolve().parent.parent / "state" / "events.jsonl")


def parse_data(raw: str) -> dict:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        sys.exit(f"--data must be a JSON object: {exc}")
    if not isinstance(data, dict):
        sys.exit("--data must be a JSON object")
    return data


def check_gate(data: dict) -> None:
    if data.get("gate") not in GATES:
        sys.exit(f"gate events need data.gate in {GATES}")
    if data.get("mode") not in GATE_MODES:
        sys.exit(f"gate events need data.mode in {GATE_MODES}")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--repo", required=True)
    p.add_argument("--item", required=True)
    p.add_argument("--phase", required=True, choices=PHASES)
    p.add_argument("--agent", required=True)
    p.add_argument("--status", required=True, choices=STATUSES)
    p.add_argument("--msg", default="")
    p.add_argument("--ref", default="")
    p.add_argument("--data", default="", help="optional JSON object with structured details (gate decisions, Slack actions)")
    a = p.parse_args()
    event = {
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "repo": a.repo, "item": a.item, "phase": a.phase,
        "agent": a.agent, "status": a.status, "msg": a.msg,
    }
    if a.ref:
        event["ref"] = a.ref
    if a.data:
        event["data"] = parse_data(a.data)
    if a.phase == "gate":
        check_gate(event.get("data", {}))
        try:
            check_automatic_go_ahead(a.repo, event["data"]["gate"], event["data"]["mode"])
        except ValueError as exc:
            sys.exit(str(exc))
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")
    print("logged")


if __name__ == "__main__":
    main()
