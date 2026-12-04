#!/usr/bin/env python3
"""GitHub Issues poller (factory/inputs.md stage 1, step I2). Read-only: it never comments, labels or closes anything.

  ingest_github.py poll [--repo R]     fetch open Issues of every repo with inputs.github_issues.enabled and write the
                                       inbox entries; prints one JSON summary per repo (ids to send to triage-extractor)

Uses the local `gh` login with GET requests only and a conditional request (ETag), so an unchanged repo costs nothing.
Pull requests and closed Issues are skipped. An Issue already in the inbox is not folded again: its fingerprint is
the repo and number, and a poll is not a new occurrence. Admission is decided by `inbox.admit` from the registry.
Issue text is untrusted: it goes through `inbox.ingest`, which sanitises it and stores it quoted.
State (ETags) lives in the gitignored var/ingest-github.json (override the folder with FACTORY_VAR).
"""
import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

import inbox
from factory_common import REGISTRY, ROOT
from validate_registry import deep_merge

VAR_DIR = Path(os.environ.get("FACTORY_VAR") or ROOT / "var")
STATE_FILE = VAR_DIR / "ingest-github.json"
PER_PAGE = 100


class PollError(Exception):
    """A repo could not be polled. The message never contains credentials or response bodies."""


@dataclass
class Page:
    status: int
    etag: str | None
    issues: list


# ------------------------------------------------------------------ gh wrapper (GET only)

def gh_command(full_name: str, etag: str | None) -> list[str]:
    url = f"repos/{full_name}/issues?state=open&sort=updated&direction=desc&per_page={PER_PAGE}"
    cmd = ["gh", "api", "-i", url]
    if etag:
        cmd += ["-H", f"If-None-Match: {etag}"]
    return cmd


def parse_response(raw: str, previous_etag: str | None = None) -> Page:
    head, _, body = re.split(r"(\r?\n\r?\n)", raw, maxsplit=1) if re.search(r"\r?\n\r?\n", raw) else (raw, "", "")
    lines = head.splitlines()
    m = re.match(r"HTTP/\S+\s+(\d{3})", lines[0]) if lines else None
    if not m:
        raise PollError("unreadable response from gh")
    status = int(m.group(1))
    etag = next((ln.split(":", 1)[1].strip() for ln in lines[1:] if ln.lower().startswith("etag:")), previous_etag)
    if status == 304:
        return Page(304, previous_etag, [])
    if status != 200:
        raise PollError(f"GitHub answered HTTP {status}")
    try:
        issues = json.loads(body)
    except ValueError:
        raise PollError("GitHub sent a body that is not JSON") from None
    if not isinstance(issues, list):
        raise PollError("GitHub sent an unexpected body")
    return Page(200, etag, issues)


def gh_fetch(full_name: str, etag: str | None) -> Page:
    done = subprocess.run(gh_command(full_name, etag), capture_output=True, text=True, encoding="utf-8")
    if not done.stdout.strip():
        raise PollError(f"gh failed (exit {done.returncode})")
    return parse_response(done.stdout, etag)


def gh_label_actor(full_name: str, number: int, label: str) -> str | None:
    """Who added `label` to the Issue most recently, from the Issue events (GET only)."""
    done = subprocess.run(["gh", "api", f"repos/{full_name}/issues/{number}/events?per_page=100"],
                          capture_output=True, text=True, encoding="utf-8")
    if done.returncode != 0:
        return None
    try:
        events = json.loads(done.stdout)
    except ValueError:
        return None
    actors = [(e.get("actor") or {}).get("login") for e in events
              if e.get("event") == "labeled" and (e.get("label") or {}).get("name") == label]
    return actors[-1] if actors else None


# ------------------------------------------------------------------ state

def load_state(path: Path = STATE_FILE) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")


# ------------------------------------------------------------------ polling

def poll_repo(repo_cfg: dict, registry: dict, fetch, label_actor, state: dict, inbox_dir: Path, emit) -> dict:
    name = repo_cfg["name"]
    full = f"{registry.get('owner', '')}/{name}"
    cfg = (repo_cfg.get("inputs") or {}).get("github_issues") or {}
    try:
        page = fetch(full, (state.get(name) or {}).get("etag"))
    except PollError as exc:
        return {"status": "error", "error": str(exc)[:200]}
    if page.status == 304:
        return {"status": "not-modified"}

    known = {m.get("fingerprint") for _, m, _ in inbox.load_items(inbox_dir)}
    result = {"status": "ok", "created": 0, "known": 0, "skipped": 0, "ids": []}
    for issue in page.issues:
        if "pull_request" in issue or issue.get("state") != "open":
            result["skipped"] += 1
            continue
        number = issue.get("number")
        if inbox.fingerprint("github-issue", {"repo": name, "number": number}) in known:
            result["known"] += 1
            continue
        author = (issue.get("user") or {}).get("login") or ""
        labels = [lb.get("name") for lb in issue.get("labels") or [] if lb.get("name")]
        accept_label = cfg.get("accept_label")
        actor = None
        if author not in (cfg.get("accept_authors") or []) and accept_label in labels:
            actor = label_actor(full, number, accept_label)
        text = f"{issue.get('title') or ''}\n\n{issue.get('body') or ''}"
        res = inbox.ingest("github-issue", text, name, registry, source_ref=issue.get("html_url") or "",
                           parts={"number": number},
                           facts={"number": number, "author": author, "labels": ",".join(labels),
                                  "state": issue.get("state"), "created_at": issue.get("created_at")},
                           author=author, labels=labels, label_actor=actor, inbox_dir=inbox_dir)
        if res["result"] == "created":
            result["created"] += 1
            result["ids"].append(res["id"])
            emit(name, res["id"], "done", f"input {res['status']}: {res['reason']}",
                 {"source": "github-issue", "flags": res["flags"]})
        else:
            result["skipped"] += 1
    state[name] = {"etag": page.etag}
    return result


def poll(registry: dict, fetch, label_actor, state: dict, inbox_dir: Path = inbox.INBOX_DIR, emit=inbox.log,
         only: str | None = None) -> dict:
    defaults = registry.get("defaults") or {}
    out = {}
    for repo in registry.get("repos", []):
        merged = deep_merge(defaults, repo)
        enabled = ((merged.get("inputs") or {}).get("github_issues") or {}).get("enabled")
        if not enabled or merged.get("autonomy") == "observe" or (only and merged["name"] != only):
            continue
        out[merged["name"]] = poll_repo(merged, registry, fetch, label_actor, state, inbox_dir, emit)
    return out


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("poll")
    s.add_argument("--repo")
    a = p.parse_args()
    registry = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
    state = load_state()
    out = poll(registry, gh_fetch, gh_label_actor, state, only=a.repo)
    save_state(STATE_FILE, state)
    print(json.dumps(out, indent=2))
    sys.exit(1 if any(r.get("status") == "error" for r in out.values()) else 0)


if __name__ == "__main__":
    main()
