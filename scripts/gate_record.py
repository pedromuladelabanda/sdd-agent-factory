"""Record a gate decision (factory/protocol.md, factory/autonomy.md section 4) the same way from the terminal and Slack.

record_gate() validates the decision, emits the `gate` event through log_event.py and appends a line to the
"Gate record" section of the item's dossier. It never records a decision by itself: callers pass what the owner decided.
"""
import re
from datetime import datetime, timezone
from pathlib import Path

from factory_common import ROOT, emit_event
from log_event import GATE_MODES, GATES
from registry_policy import check_automatic_go_ahead

RUNS_DIR = ROOT / "state" / "runs"
OWNER_VERDICTS = ("approve", "edit", "reject", "n/a")
FACTORY_VERDICTS = ("approve", "reject", "n/a")
EDIT_CLASSES = ("none", "cosmetic", "material")
SECTION = "## Gate record"
REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _check(value: str, allowed, label: str) -> None:
    if value not in allowed:
        raise ValueError(f"{label} must be one of {list(allowed)}")


def dossier_path(repo: str, item: str, runs_dir: Path = RUNS_DIR) -> Path:
    """The dossier of a work item. Repo and slug are validated so a name can never leave the runs folder."""
    if not REPO_RE.match(repo or "") or ".." in repo:
        raise ValueError("invalid repo name")
    if not SLUG_RE.match(item or ""):
        raise ValueError("invalid work item slug")
    return runs_dir / repo / f"{item}.md"


def record_gate(repo: str, item: str, gate: str, mode: str, owner_verdict: str, *, factory_verdict: str = "n/a",
                edit_class: str = "none", artifact_version: str = "", eligible: bool = True, reasons=(),
                runs_dir: Path = RUNS_DIR, emit=emit_event) -> dict:
    path = dossier_path(repo, item, runs_dir)
    _check(gate, GATES, "gate")
    _check(mode, GATE_MODES, "mode")
    _check(owner_verdict, OWNER_VERDICTS, "owner_verdict")
    _check(factory_verdict, FACTORY_VERDICTS, "factory_verdict")
    _check(edit_class, EDIT_CLASSES, "edit_class")
    if owner_verdict == "edit" and edit_class == "none":
        raise ValueError("an edit must be classified as cosmetic or material")
    if owner_verdict != "edit" and edit_class != "none":
        raise ValueError("only an edit has an edit class")
    check_automatic_go_ahead(repo, gate, mode)

    data = {"gate": gate, "mode": mode, "factory_verdict": factory_verdict, "owner_verdict": owner_verdict,
            "edit_class": edit_class, "artifact_version": artifact_version, "eligible": bool(eligible),
            "reasons": list(reasons)}
    emit(repo, item, "gate", "orchestrator", "done", f"{gate}: {owner_verdict}", data)

    extra = f", edit {edit_class}" if owner_verdict == "edit" else ""
    line = f"- {_stamp()} {gate} ({mode}): The owner {owner_verdict}{extra}, factory {factory_verdict}" \
           f"{', ' + artifact_version if artifact_version else ''}"
    return {"recorded": True, "dossier": append_to_section(path, SECTION, line)}


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def append_to_section(path: Path, section: str, line: str) -> bool:
    """Add a line at the end of `section` (a '## ...' heading) of a markdown file, creating the section at the end of
    the file when absent. Other sections and the file's line endings are left alone. False if the file is missing."""
    if not path.exists():
        return False
    raw = path.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in raw else "\n"
    lines = raw.replace("\r\n", "\n").split("\n")
    if section in lines:
        start = lines.index(section) + 1
        end = next((i for i in range(start, len(lines)) if lines[i].startswith("## ")), len(lines))
        while end > start and not lines[end - 1].strip():      # insert after the last non-blank line of the section
            end -= 1
        lines.insert(end, line)
    else:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ["", section, line, ""]
    text = "\n".join(lines)
    if not text.endswith("\n"):
        text += "\n"
    path.write_bytes(text.replace("\n", newline).encode("utf-8"))
    return True


def append_decision(title: str, bullets: list[str], path: Path = ROOT / "state" / "decisions.md") -> None:
    """Add a dated entry to state/decisions.md (the owner's decisions and why), the way the existing entries are written."""
    raw = path.read_bytes().decode("utf-8") if path.exists() else "# Decisions\n"
    newline = "\r\n" if "\r\n" in raw else "\n"
    body = raw.replace("\r\n", "\n").rstrip("\n")
    entry = [f"## {_stamp()[:10]} {title}"] + [f"- {b}" for b in bullets]
    path.write_bytes((body + "\n\n" + "\n".join(entry) + "\n").replace("\n", newline).encode("utf-8"))
