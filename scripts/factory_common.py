"""Helpers shared by the factory guard scripts (plan_lint, tdd_gate, git_guard)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import yaml

from validate_registry import deep_merge

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = ROOT / "registry" / "repos.yaml"
EVENTS = Path(os.environ.get("FACTORY_EVENTS") or ROOT / "state" / "events.jsonl")
LOG_EVENT = ROOT / "scripts" / "log_event.py"


def load_repo(name: str, registry: Path = REGISTRY) -> dict:
    """Return the registry entry for `name` with the registry defaults merged in."""
    data = yaml.safe_load(registry.read_text(encoding="utf-8"))
    defaults = data.get("defaults") or {}
    for repo in data.get("repos", []):
        if repo.get("name") == name:
            return deep_merge(defaults, repo)
    sys.exit(f"repo '{name}' is not in the registry")


def repo_workdir(repo: dict, explicit: str | None) -> Path:
    """The working copy to inspect: --workdir, else the registry local_clone (relative to the factory root)."""
    if explicit:
        return Path(explicit).resolve()
    clone = repo.get("local_clone")
    if not clone:
        sys.exit(f"{repo.get('name')}: no local_clone in the registry; pass --workdir")
    return (ROOT / clone).resolve()


def read_events(path: Path = EVENTS) -> list[dict]:
    if not path.exists():
        return []
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return events


def emit_event(repo: str, item: str, phase: str, agent: str, status: str, msg: str,
               data: dict | None = None, ref: str | None = None) -> None:
    """Append an event through log_event.py so the schema stays validated in one place."""
    cmd = [sys.executable, str(LOG_EVENT), "--repo", repo, "--item", item, "--phase", phase,
           "--agent", agent, "--status", status, "--msg", msg]
    if ref:
        cmd += ["--ref", ref]
    if data:
        cmd += ["--data", json.dumps(data)]
    subprocess.run(cmd, check=True, capture_output=True, text=True)


def run(cmd: list[str], cwd: Path | None = None, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=check)
