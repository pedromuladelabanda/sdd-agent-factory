#!/usr/bin/env python3
"""Git guard: the only way the factory pushes a branch or opens a PR (factory/gitflow.md section 9).

Usage:
  git_guard.py record-verify --repo R --item SLUG [--workdir W]      run the registry verify command, log the result for HEAD
  git_guard.py check --repo R --item SLUG --branch B [options]        run every check, change nothing
  git_guard.py push  --repo R --item SLUG --branch B [options]        check, then push the branch (never forced)
  git_guard.py pr    --repo R --item SLUG --branch B --title T --body-file F [options]   check, push, open the PR

Options: --workdir W  --base BRANCH  --session ID  --stacked-ref REF  --approve CLASS=REF (repeatable)
CLASS is workflows, infra, data or ask_first; REF must already appear in state/escalations.md or the event log.
Secrets are never printed: a finding shows the file, line and rule only. Exit 0 ALLOW, 1 REFUSE, 2 usage error.
The guard never merges, never pushes to a protected branch, never uses force.
"""
import argparse
import hashlib
import json
import ntpath
import os
import posixpath
import re
import shutil
import stat
import subprocess
import sys
from collections.abc import Mapping
from fnmatch import fnmatch
from pathlib import Path
from uuid import uuid4

from factory_common import EVENTS, ROOT, emit_event, load_repo, read_events, repo_workdir
from push_credential import CREDENTIAL_ENV, CredentialError, check_remote, gh_env, git_push_env, load_credential
from registry_policy import InvalidRegistry, registry_entry, release_policy

ALWAYS_PROTECTED = {"develop", "staging", "main", "master"}
CONVENTIONAL = re.compile(r"^(feat|fix|refactor|test|docs|chore|ci|perf)(\([^)]+\))?!?: \S.{0,70}$")
SLUG = r"[a-z0-9][a-z0-9-]*"
APPROVABLE = {"workflows", "infra", "data", "ask_first"}

INFRA_GLOBS = ["infra/*", "terraform/*", "tofu/*", "*.tf", "*.tfvars", ".oci/*", "deploy/*", "helm/*", "k8s/*"]
SECRET_FILE_GLOBS = [".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "id_rsa*",
                     "id_ed25519*", "credentials*.json", "service-account*.json", "*.secret", "secrets.*",
                     "local-secrets/*"]
SECRET_FILE_OK = {".env.example", ".env.sample", ".env.template"}
DATA_EXT = {".csv", ".xlsx", ".xls", ".sqlite", ".sqlite3", ".db", ".dump", ".parquet", ".bak"}
FIXTURE_DIR = re.compile(r"(^|/)(fixtures?|__fixtures__|testdata|test-data|mocks?)(/|$)", re.IGNORECASE)

SECRET_RULES = [
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY")),
    ("github-token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})")),
    ("slack-token", re.compile(r"\bx(?:ox[baprs]|app)-[A-Za-z0-9-]{10,}")),
    ("anthropic-key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("openai-key", re.compile(r"\bsk-[A-Za-z0-9]{32,}\b")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("generic-secret", re.compile(r"""(?i)\b(?:api[_-]?key|secret|token|passw(?:or)?d)\b\s*[:=]\s*['"]([^'"\s]{12,})['"]""")),
]
PLACEHOLDER_VALUE = re.compile(r"(?i)example|changeme|xxxx|your[_-]|<|\$\{|process\.env|placeholder|dummy|fake")


# ---- path identity helpers (010-guard-hardening, slice 1): pure string tests first, file system only after them
_LINK_HOP_LIMIT = 8
_SEPARATORS = "\\/"
_EXTENDED_DRIVE = re.compile(r"^(?:\\\\\?\\|\\\?\?\\)([A-Za-z]:[\\/].*)$")


def _unquote(text: str) -> str:
    return text[1:-1] if len(text) >= 2 and text[0] == '"' and text[-1] == '"' else text


def _net_form(s: str) -> bool:
    """Pure: true for a network share or device form (two leading separators of any mix, or the NT prefix)."""
    s = _unquote(s)
    return (len(s) >= 2 and s[0] in _SEPARATORS and s[1] in _SEPARATORS) or s.startswith("\\??\\")


def is_network_or_device(value: str) -> bool:
    """Pure: the value as written, and as Path renders it, never touching the file system."""
    text = _unquote(value)
    return _net_form(text) or _net_form(str(Path(text)))


def norm(text: str) -> str:
    return os.path.normcase(os.path.normpath(_unquote(text)))


def _below(path: Path, root: Path) -> bool:
    """Identity test: true when path is root or under it. Raises OSError when the identity is unknown."""
    p = path.resolve()
    r = root.resolve()
    if p.is_relative_to(r):
        return True
    if os.stat(root).st_ino == 0:
        raise OSError("no file identity for the root")
    for q in [p, *p.parents]:
        if os.stat(q).st_ino == 0:
            raise OSError("no file identity for a compared path")
        if os.path.samefile(q, root):
            return True
    return False


def inside(path: Path, roots: list[Path]) -> bool:
    """Unknown means unsafe: an OSError gives true."""
    try:
        return any(_below(Path(path), Path(root)) for root in roots)
    except OSError:
        return True


def contained(path: Path, root: Path) -> bool:
    """Unknown means outside: an OSError gives false."""
    try:
        return _below(Path(path), Path(root))
    except OSError:
        return False


DOSSIER_DIRS = {"software-factory": "factory"}
_DOSSIER_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_RESERVED_DEVICES = frozenset({"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                               *(f"LPT{i}" for i in range(1, 10))})


def dossier_dir(name: str) -> Path:
    """Folder of a repo under state/runs. software-factory keeps its dossiers in factory; a name that is not one plain folder raises ValueError."""
    if not isinstance(name, str):
        raise ValueError("repo name is not a plain folder name")
    if name in DOSSIER_DIRS:
        return Path(DOSSIER_DIRS[name])
    if not _DOSSIER_NAME.fullmatch(name) or ".." in name or name.endswith("."):
        raise ValueError("repo name is not a plain folder name")
    if name.split(".")[0].upper() in _RESERVED_DEVICES:
        raise ValueError("repo name is a reserved device name")
    return Path(name)


def _classify_link_target(text: str) -> tuple[str, str | None]:
    """Read a link target text before any join. Returns (kind, path), path None when the target must be dropped."""
    low = text.lower()
    if low.startswith("\\\\?\\unc\\") or low.startswith("\\??\\unc\\"):
        return "network", None
    extended = _EXTENDED_DRIVE.match(text)
    if extended:
        return "absolute", extended.group(1)
    if low.startswith(("\\\\?\\", "\\??\\", "\\\\.\\")):
        return "device", None
    if is_network_or_device(text):
        return "network", None
    windows = os.name == "nt"
    drive, rest = (ntpath if windows else posixpath).splitdrive(text)
    if drive and rest[:1] in ("\\", "/"):
        return "absolute", text
    if drive:
        return "drive_relative", None
    if rest[:1] in ("\\", "/"):
        return "root_relative", text
    return "relative", text


def _is_symlink_or_junction(st: os.stat_result) -> bool:
    """A symlink or a Windows junction; the IO_REPARSE_* names exist only on Windows, so read them with a default."""
    tags = {getattr(stat, "IO_REPARSE_TAG_SYMLINK", None), getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", None)}
    tags.discard(None)
    return stat.S_ISLNK(st.st_mode) or getattr(st, "st_reparse_tag", 0) in tags


def _links_local(entry: str, hops: int = 0) -> bool:
    """Walk every component top-down with lstat; follow link targets by reading them, never by resolving them.
    False when a target is network, device, unreadable or the chain needs more than 8 hops."""
    parts = Path(entry).parts
    for i in range(1, len(parts)):
        cur = Path(*parts[:i + 1])
        try:
            st = os.lstat(cur)
        except OSError:
            return False
        if not _is_symlink_or_junction(st):
            continue
        hops += 1
        if hops > _LINK_HOP_LIMIT:
            return False
        try:
            text = os.readlink(cur)
        except OSError:
            return False
        kind, target = _classify_link_target(text)
        if target is None:
            return False
        if kind == "root_relative":
            target = cur.drive + target
        elif kind == "relative":
            target = str(cur.parent / target)
        if is_network_or_device(target):
            return False
        return _links_local(str(Path(target, *parts[i + 1:])), hops)
    return True


def sanitize_path(value: str, roots: list[Path]) -> list[str]:
    """Keep the entries of a PATH-like value that are safe to search; order kept, quotes removed."""
    kept = []
    for raw in value.split(os.pathsep):
        entry = _unquote(raw)
        if entry in ("", ".") or is_network_or_device(entry):
            continue
        if not Path(entry).is_absolute():
            continue
        if any(Path(norm(entry)).is_relative_to(Path(norm(str(root)))) for root in roots):
            continue
        if not _links_local(entry):
            continue
        try:
            if not Path(entry).is_dir() or _net_form(str(Path(entry).resolve(strict=True))):
                continue
        except OSError:
            continue
        if inside(Path(entry), roots):
            continue
        kept.append(entry)
    return kept


def git_ancestors(workdir: Path) -> list[Path]:
    return [p for p in [workdir, *workdir.parents] if (p / ".git").exists()]


def roots_for(workdir: Path) -> list[Path]:
    return [Path.cwd(), workdir, *git_ancestors(workdir)]


def env_copy(base: Mapping[str, str], windows: bool) -> dict[str, str]:
    """Copy of base. Windows variable names are case-insensitive, so there every key is upper-cased (later wins)."""
    return {(k.upper() if windows else k): v for k, v in base.items()}


# ---- verify tools, system shell and child environment (010-guard-hardening, slice 3)
NO_CWD_FLAG = "NoDefaultCurrentDirectoryInExePath"
POSIX_SHELL = Path("/bin/sh")
VERIFY_TOOLS = ("python", "powershell", "pwsh")


def find_tool(name: str, kept: list[str], roots: list[Path], exe_only: bool = False,
              windows: bool | None = None) -> str | None:
    """Look name up in the kept folders only, with the current-directory search switched off. Unknown means refused.
    With exe_only on Windows only a .exe is accepted (git.cmd and git.bat are refused)."""
    windows = os.name == "nt" if windows is None else windows
    previous = os.environ.get(NO_CWD_FLAG)
    os.environ[NO_CWD_FLAG] = "1"
    try:
        found = shutil.which(name, path=os.pathsep.join(kept))
    finally:
        if previous is None:
            os.environ.pop(NO_CWD_FLAG, None)
        else:
            os.environ[NO_CWD_FLAG] = previous
    if not found or not Path(found).is_absolute() or is_network_or_device(found):
        return None
    if exe_only and windows and Path(found).suffix.lower() != ".exe":
        return None
    try:
        if _net_form(str(Path(found).resolve(strict=True))):
            return None
        if inside(Path(found), roots):
            return None
    except OSError:
        return None
    folder = norm(os.path.dirname(found))
    return found if any(folder == norm(k) for k in kept) else None


def _system_dir() -> Path:
    import ctypes
    buf = ctypes.create_unicode_buffer(260)
    if not ctypes.windll.kernel32.GetSystemDirectoryW(buf, 260):
        raise OSError("GetSystemDirectoryW failed")
    return Path(buf.value)


def resolve_shell(windows: bool | None = None) -> Path | None:
    """The system shell by absolute path, never from the environment. None when it cannot be named."""
    windows = os.name == "nt" if windows is None else windows
    try:
        shell = _system_dir() / "cmd.exe" if windows else POSIX_SHELL
        return shell if shell.is_absolute() and shell.is_file() else None
    except (OSError, AttributeError):
        return None


def verify_command(shell: Path, verify: str, windows: bool) -> str | list[str]:
    return f'"{shell}" /d /c "{verify}"' if windows else [str(shell), "-c", verify]


def verify_env(base: Mapping[str, str], roots: list[Path]) -> dict[str, str] | None:
    """Cleaned environment for the verify child; None when no safe PATH entry is left."""
    windows = os.name == "nt"
    env = env_copy(base, windows)
    kept = sanitize_path(env.get("PATH", ""), roots)
    if not kept:
        return None
    first: list[str] = []
    for tool in VERIFY_TOOLS:
        found = find_tool(tool, kept, roots)
        if found and os.path.dirname(found) not in first:
            first.append(os.path.dirname(found))
    rest = [k for k in kept if norm(k) not in {norm(f) for f in first}]
    env["PATH"] = os.pathsep.join(first + rest)
    for key in ("PYTHONPATH", "PSMODULEPATH" if windows else "PSModulePath"):
        if key in env:
            cleaned = sanitize_path(env[key], roots)
            if cleaned:
                env[key] = os.pathsep.join(cleaned)
            else:
                del env[key]
    env[NO_CWD_FLAG.upper() if windows else NO_CWD_FLAG] = "1"
    env["PYTHONUTF8"] = "1"
    return env


def run_tool(argv: list[str] | str, cwd: Path, **kw) -> subprocess.CompletedProcess:
    """The only place the guard starts a child: output is decoded as UTF-8, bad bytes become U+FFFD."""
    return subprocess.run(argv, cwd=cwd, capture_output=True, encoding="utf-8", errors="replace", **kw)


# ---- git and gh by absolute path (010-guard-hardening, slice 4)
# Module state (one lookup per tool per run, library callers still get an absolute git): the resolved tools with the
# normed kept folders they came from, the cleaned child env keyed by the normed roots it was built for, the git top.
class ToolError(RuntimeError):
    """A tool could not be resolved or failed revalidation; args[0] is the tool name."""


_TOOLS: dict[str, tuple[str, frozenset[str]]] = {}
_TOOL_ENV: tuple[frozenset[str], dict[str, str]] | None = None
_TOP: Path | None = None
REFUSED_TOOL = "refused: {} not found as an allowed executable outside the guard cwd, the working copy and its git folders"


def _tool_roots(workdir: Path) -> list[Path]:
    return [*roots_for(workdir), *([_TOP] if _TOP is not None else [])]


def _revalidate(path: str, folders: frozenset[str], roots: list[Path], windows: bool) -> bool:
    if not Path(path).is_absolute() or is_network_or_device(path):
        return False
    try:
        if not Path(path).is_file() or _net_form(str(Path(path).resolve(strict=True))):
            return False
    except OSError:
        return False
    if norm(os.path.dirname(path)) not in folders or inside(Path(path), roots):
        return False
    return not (windows and Path(path).suffix.lower() != ".exe")


def tool_path(name: str, workdir: Path) -> str:
    """Absolute path of git or gh, resolved once per run and revalidated on every use. Raises ToolError."""
    roots = _tool_roots(workdir)
    windows = os.name == "nt"
    hit = _TOOLS.get(name)
    if hit is not None:
        if not _revalidate(hit[0], hit[1], roots, windows):
            raise ToolError(name)
        return hit[0]
    kept = sanitize_path(os.environ.get("PATH", ""), roots)
    found = find_tool(name, kept, roots, exe_only=True, windows=windows) if kept else None
    if found is None:
        raise ToolError(name)
    _TOOLS[name] = (found, frozenset(norm(k) for k in kept))
    return found


def tool_env(workdir: Path) -> dict[str, str]:
    """Environment for git and gh: the guard's own with a cleaned PATH and the cwd lookup switched off."""
    global _TOOL_ENV
    roots = _tool_roots(workdir)
    key = frozenset(norm(str(r)) for r in roots)
    if _TOOL_ENV is None or _TOOL_ENV[0] != key:
        windows = os.name == "nt"
        env = env_copy(os.environ, windows)
        env["PATH"] = os.pathsep.join(sanitize_path(env.get("PATH", ""), roots))
        env[NO_CWD_FLAG.upper() if windows else NO_CWD_FLAG] = "1"
        _TOOL_ENV = (key, env)
    return dict(_TOOL_ENV[1])


def resolve_tools(workdir: Path, need_gh: bool) -> Path | None:
    """Start of every run: forget the cache, resolve git, learn the git top, recheck git against it, resolve gh."""
    global _TOP, _TOOL_ENV
    _TOOLS.clear()
    _TOOL_ENV = None
    _TOP = None
    git_path = tool_path("git", workdir)
    top = git(workdir, "rev-parse", "--show-toplevel").stdout.strip()
    if top:
        _TOP = Path(top)
        if inside(Path(git_path), [*roots_for(workdir), _TOP]):
            raise ToolError("git")
        _TOOL_ENV = None
    if need_gh:
        tool_path("gh", workdir)
    return _TOP


def git(workdir: Path, *args: str) -> subprocess.CompletedProcess:
    return run_tool([tool_path("git", workdir), *args], workdir, env=tool_env(workdir))


def registry_integrity(repo: dict, factory_root: Path) -> dict:
    """Compare release policy with the factory integration branch fetched for this check."""
    ref = f"refs/factory-policy/{uuid4().hex}"
    policy_key = hashlib.sha256(repo["name"].encode("utf-8")).hexdigest()
    validated_ref = f"refs/factory-policy-validated/{policy_key}"
    result = {"id": "registry-integrity", "ok": False,
              "enforced": repo.get("go_ahead_required", False) is not False}
    git_path = tool_path("git", factory_root)
    env = tool_env(factory_root)
    try:
        # A cached policy can preserve an activation during an outage, never prove freshness.
        try:
            cached = run_tool(
                [git_path, "show", f"{validated_ref}:registry/repos.yaml"],
                factory_root, env=env, timeout=10,
            )
            if cached.returncode == 0:
                cached_entry = registry_entry(cached.stdout, repo["name"])
                if cached_entry and cached_entry.get("go_ahead_required", False) is not False:
                    result["enforced"] = True
        except (OSError, subprocess.TimeoutExpired, InvalidRegistry):
            pass
        fetched = run_tool(
            [git_path, "fetch", "--no-tags", "--refmap=", "origin", f"refs/heads/main:{ref}"],
            factory_root, env=env, timeout=60,
        )
        if fetched.returncode:
            return {**result, "detail": "fresh factory integration fetch failed"}
        reviewed = run_tool(
            [git_path, "show", f"{ref}:registry/repos.yaml"], factory_root, env=env, timeout=10,
        )
        if reviewed.returncode:
            return {**result, "detail": "reviewed factory registry is unavailable"}
        entry = registry_entry(reviewed.stdout, repo["name"])
        if entry is None:
            return {**result, "detail": "repository missing from reviewed factory registry"}
        result["enforced"] |= entry.get("go_ahead_required", False) is not False
        expected = release_policy(entry)
        saved = run_tool(
            [git_path, "update-ref", validated_ref, ref], factory_root, env=env, timeout=10,
        )
        if saved.returncode:
            return {**result, "detail": "could not retain validated factory policy"}
        current = release_policy(repo)
        result["enforced"] = current["go_ahead_required"] or expected["go_ahead_required"]
        changed = [key for key, value in current.items() if value != expected[key]]
        if changed:
            return {**result, "detail": "reviewed registry differs in " + ", ".join(changed)}
        return {**result, "ok": True, "detail": "gate policy matches fresh factory integration"}
    except InvalidRegistry as exc:
        return {**result, "detail": f"registry policy invalid: {exc}"}
    except (OSError, subprocess.TimeoutExpired):
        return {**result, "detail": "fresh factory policy check could not complete"}
    finally:
        try:
            run_tool([git_path, "update-ref", "-d", ref], factory_root, env=env, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            pass


def classify_path(path: str, ask_first_paths: list[str]) -> str | None:
    p = path.replace("\\", "/")
    name = p.rsplit("/", 1)[-1]
    if p.startswith(".github/workflows/") or p == ".github/workflows":
        return "workflows"
    if name not in SECRET_FILE_OK and any(fnmatch(p, g) or fnmatch(name, g) for g in SECRET_FILE_GLOBS):
        return "secret"
    if any(fnmatch(p, g) for g in INFRA_GLOBS):
        return "infra"
    if any(p == a.rstrip("/") or p.startswith(a.rstrip("/") + "/") for a in ask_first_paths):
        return "ask_first"
    suffix = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if suffix in DATA_EXT and not FIXTURE_DIR.search(p):
        return "data"
    return None


def ask_first_paths(repo: dict) -> list[str]:
    """Entries of ask_first that look like paths (no spaces, a slash or a leading dot). Prose entries are ignored."""
    out = []
    for entry in repo.get("ask_first") or []:
        if isinstance(entry, str) and " " not in entry and ("/" in entry or entry.startswith(".")):
            if entry.replace("\\", "/").rstrip("/") != ".github/workflows":
                out.append(entry.replace("\\", "/"))
    return out


def scan_added_lines(diff_text: str) -> list[dict]:
    """Find secret-like strings in the added lines of a unified diff. Never returns the matched text."""
    findings, current, line_no = [], "", 0
    for ln in diff_text.splitlines():
        if ln.startswith("+++ "):
            current = ln[4:].removeprefix("b/") if ln[4:] != "/dev/null" else ""
        elif ln.startswith("@@"):
            m = re.search(r"\+(\d+)", ln)
            line_no = int(m.group(1)) - 1 if m else 0
        elif ln.startswith("+") and not ln.startswith("+++"):
            line_no += 1
            text = ln[1:]
            for rule, rx in SECRET_RULES:
                m = rx.search(text)
                if not m:
                    continue
                if rule == "generic-secret" and PLACEHOLDER_VALUE.search(m.group(1)):
                    continue
                findings.append({"file": current, "line": line_no, "rule": rule})
                break
        elif ln.startswith(" "):
            line_no += 1
    return findings


def branch_allowed(branch: str, repo: dict) -> bool:
    patterns = [rf"factory/{SLUG}", rf"bugfix/{SLUG}"]
    custom = repo.get("branch_pattern")
    if custom:
        escaped = re.escape(custom)
        patterns.append(re.sub(r"\\?<[^>]+\\?>", r"[a-z0-9][a-z0-9._-]*", escaped))
    return any(re.fullmatch(p, branch) for p in patterns)


def last_event(events: list[dict], repo: str, item: str, pred) -> dict | None:
    found = None
    for ev in events:
        if ev.get("repo") == repo and ev.get("item") == item and pred(ev):
            found = ev
    return found


def go_ahead_ok(events: list[dict], repo: dict, item: str) -> tuple[bool, str]:
    ev = last_event(events, repo["name"], item,
                    lambda e: e.get("phase") == "gate" and (e.get("data") or {}).get("gate") == "pr_go_ahead")
    if not ev:
        return False, "no pr_go_ahead gate event recorded for this item"
    d = ev["data"]
    if d.get("owner_verdict") == "approve":
        return True, f"the owner approved (mode {d.get('mode')})"
    if repo.get("go_ahead_required", False) is not False:
        return False, (f"go-ahead refused: the repo sets go_ahead_required, so only the owner's explicit approval counts "
                       f"(owner_verdict={str(d.get('owner_verdict'))[:40]}, mode={str(d.get('mode'))[:40]})")
    if d.get("mode") == "auto" and d.get("factory_verdict") == "approve" and (repo.get("gates") or {}).get("pr_go_ahead") == "auto":
        return True, "automatic go-ahead (gate is auto and the factory approved)"
    return False, f"last pr_go_ahead decision is not an approval (owner_verdict={d.get('owner_verdict')}, mode={d.get('mode')})"


def run_checks(repo: dict, item: str, workdir: Path, branch: str, base: str | None = None, session: str | None = None,
               stacked_ref: str | None = None, approvals: dict[str, str] | None = None, events: list[dict] | None = None,
               runs_dir: Path | None = None, escalations_text: str = "", fetch: bool = True) -> list[dict]:
    """Return a list of {id, ok, detail}. The guard allows an action only when every check is ok."""
    events = events if events is not None else read_events()
    approvals = approvals or {}
    runs_dir = runs_dir or ROOT / "state" / "runs"
    checks: list[dict] = []

    def add(cid: str, ok: bool, detail: str) -> None:
        checks.append({"id": cid, "ok": ok, "detail": detail})

    name = repo["name"]
    integration = repo.get("integration_branch")
    protected = ALWAYS_PROTECTED | {integration, repo.get("default_branch")}

    # autonomy level
    autonomy = repo.get("autonomy")
    add("autonomy", autonomy in ("supervised", "autonomous"),
        f"autonomy is {autonomy}" if autonomy in ("supervised", "autonomous") else f"autonomy '{autonomy}' allows no push")

    # target branch
    add("not-protected", branch not in protected, f"branch '{branch}' " + ("is protected" if branch in protected else "is not protected"))
    add("branch-name", branch_allowed(branch, repo), f"branch name '{branch}' " + ("matches" if branch_allowed(branch, repo) else "does not match") + " factory/<slug>, bugfix/<slug> or the repo branch_pattern")
    current = git(workdir, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    add("on-branch", current == branch, f"working copy is on '{current}', expected '{branch}'")
    head = git(workdir, "rev-parse", "HEAD").stdout.strip()

    # remote state and ownership
    remote_note = "branch not on the remote yet"
    remote_ok = True
    if fetch:
        git(workdir, "fetch", "origin", "--quiet")
    remote_sha = git(workdir, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}").stdout.strip()
    if remote_sha:
        ff = git(workdir, "merge-base", "--is-ancestor", remote_sha, "HEAD").returncode == 0
        remote_ok = ff
        remote_note = "remote branch is an ancestor of HEAD (fast-forward push)" if ff else \
            "remote branch has commits this working copy does not have (another session wrote to it, or history was rewritten)"
    add("fast-forward-only", remote_ok, remote_note)

    owner_detail, owner_ok = "no owner session recorded in the dossier (warning)", True
    try:
        folder = dossier_dir(name)
    except ValueError:
        folder = None
        owner_detail, owner_ok = "repo name is not a plain folder name", False
    if folder is not None:
        dossier = runs_dir / folder / f"{item}.md"
        if not contained(dossier, runs_dir):
            owner_detail, owner_ok = "dossier path leaves the runs folder", False
        elif not dossier.is_file():
            owner_detail = f"dossier not found at {folder}/{item}.md (warning)"
        else:
            m = re.search(r"(?im)^[\s*_>-]*owner[ _]session\**\s*[:=]\s*(.+)$", dossier.read_text(encoding="utf-8"))
            if m and session:
                owner_ok = session in m.group(1)
                owner_detail = f"dossier owner '{m.group(1).strip()[:60]}' " + ("matches" if owner_ok else "differs from") + f" this session '{session}'"
            elif m:
                owner_detail = "owner session recorded; no --session given to compare"
    add("owner-session", owner_ok, owner_detail)

    # base, diff, commits
    base = base or integration
    stacked = base != integration
    if stacked:
        stacked_ok = bool(stacked_ref) and (stacked_ref in escalations_text or any(stacked_ref in json.dumps(e) for e in events))
        add("stacked-approval", stacked_ok, f"base '{base}' is not the integration branch; stacked PRs need a recorded approval (--stacked-ref)")
    base_ref = next((r for r in (f"origin/{base}", base) if git(workdir, "rev-parse", "--verify", "--quiet", r).returncode == 0), None)
    if not base_ref:
        add("base-resolves", False, f"cannot resolve base branch '{base}'")
        return checks
    files = [f for f in git(workdir, "diff", "--name-only", f"{base_ref}...HEAD").stdout.splitlines() if f]
    add("has-changes", bool(files), f"{len(files)} changed file(s) against {base_ref}")

    by_class: dict[str, list[str]] = {}
    for f in files:
        c = classify_path(f, ask_first_paths(repo))
        if c:
            by_class.setdefault(c, []).append(f)
    add("no-secret-files", "secret" not in by_class,
        "secret-like files in the diff: " + ", ".join(by_class.get("secret", [])) if "secret" in by_class else "no secret-like files")
    for cls in sorted(APPROVABLE):
        if cls in by_class:
            ref = approvals.get(cls)
            recorded = bool(ref) and (ref in escalations_text or any(ref in json.dumps(e) for e in events))
            add(f"approved-{cls}", recorded,
                f"diff touches {cls} paths ({', '.join(by_class[cls][:5])}); " +
                ("approval recorded" if recorded else "needs the owner's recorded approval (--approve " + cls + "=REF)"))
    findings = scan_added_lines(git(workdir, "diff", "-U0", "--no-color", f"{base_ref}...HEAD").stdout)
    add("secret-scan", not findings,
        "no secret-like strings in added lines" if not findings else
        "secret-like strings: " + "; ".join(f"{x['file']}:{x['line']} ({x['rule']})" for x in findings[:10]))
    subjects = git(workdir, "log", "--no-merges", "--format=%s", f"{base_ref}..HEAD").stdout.splitlines()
    bad = [s for s in subjects if not CONVENTIONAL.match(s)]
    add("conventional-commits", not bad, f"{len(subjects)} commit(s) checked" + (f"; not conventional: {bad[0][:60]}" if bad else ""))

    # evidence in the event log
    verify = last_event(events, name, item, lambda e: e.get("agent") == "git_guard" and e.get("phase") == "implement"
                        and (e.get("data") or {}).get("kind") == "verify")
    verified = bool(verify) and verify["data"].get("head") == head and verify["data"].get("result") == "green"
    add("verify-green-for-head", verified,
        "verify command recorded green for this HEAD" if verified else "no green verify recorded for the current HEAD (run record-verify)")
    certified = last_event(events, name, item, lambda e: e.get("phase") == "certify")
    add("certified", bool(certified) and certified.get("status") == "done",
        "scrum-master certification recorded" if certified and certified.get("status") == "done" else "no CERTIFIED event for this item")
    ok, detail = go_ahead_ok(events, repo, item)
    add("go-ahead", ok, detail)
    return checks


EVENTS_REL = "state/events.jsonl"


def exempt_events_log(top: Path) -> str | None:
    """The one path the clean check may ignore: the factory's own events log, and only when the configured log is
    exactly `state/events.jsonl` of this repo. FACTORY_EVENTS cannot widen it: any other value (a source file, a
    directory, the repo itself, a pattern) exempts nothing."""
    log = Path(os.environ.get("FACTORY_EVENTS") or EVENTS)
    canonical = top / EVENTS_REL
    try:
        resolved = log.resolve()
        same = resolved == canonical.resolve() and not resolved.is_dir()
    except OSError:
        return None
    return EVENTS_REL if same else None


def record_verify(repo: dict, item: str, workdir: Path, timeout: int) -> int:
    global _TOP, _TOOL_ENV
    head = git(workdir, "rev-parse", "HEAD").stdout.strip()
    top = git(workdir, "rev-parse", "--show-toplevel").stdout.strip()
    if not top:
        print("not a git working copy", file=sys.stderr)
        return 2
    _TOP = Path(top)
    try:
        tool_path("git", workdir)            # revalidated against roots + top (SR11-2)
    except ToolError as exc:
        print(REFUSED_TOOL.format(exc.args[0]), file=sys.stderr)
        return 2
    _TOOL_ENV = None
    # Recording a verify appends to the events log, which on the factory repo is inside the working copy. That one
    # file is exempt from the clean check (literal, anchored at the repo top); every other change still counts,
    # whatever the workdir.
    log = exempt_events_log(Path(top))
    # --untracked-files=all always: a clone configured with status.showUntrackedFiles=no must not hide a new file
    args = ["status", "--porcelain", "--untracked-files=all"]
    if log:
        args += ["--", ":(top)", f":(top,literal,exclude){log}"]
    status = git(workdir, *args)
    if status.returncode != 0:
        print(f"git status failed: {status.stderr.strip()[:200]}", file=sys.stderr)
        return 2
    dirty = status.stdout.strip()
    if dirty:
        print("working copy has uncommitted changes; commit first so the result belongs to a HEAD", file=sys.stderr)
        return 2
    windows = os.name == "nt"
    roots = [*roots_for(workdir), Path(top)]
    shell = resolve_shell()
    if shell is None or inside(shell, roots):
        print("verify refused: the system shell is not an allowed executable outside the working copy", file=sys.stderr)
        return 2
    env = verify_env(os.environ, roots)
    if env is None:
        print("verify refused: no safe PATH entry is left outside the working copy", file=sys.stderr)
        return 2
    try:
        r = run_tool(verify_command(shell, repo["verify"], windows), workdir, executable=str(shell), env=env,
                     timeout=timeout)
        result = "green" if r.returncode == 0 else "red"
    except subprocess.TimeoutExpired:
        result = "timeout"
    except (FileNotFoundError, PermissionError):
        print("verify refused: the system shell could not be started", file=sys.stderr)
        return 2
    emit_event(repo["name"], item, "implement", "git_guard", "done" if result == "green" else "failed",
               f"verify {result} for {head[:8]}", {"kind": "verify", "head": head, "result": result, "command": repo["verify"]})
    print(f"verify {result} for {head[:8]}")
    return 0 if result == "green" else 1


# ---- inputs: the workdir and the body file (010-guard-hardening, slice 5)
BODY_NET = "body file is a network or device path"
BODY_LINK = "body file or a folder above it is a link"
BODY_LEAVES = "body file leaves the working copy"
BODY_MISSING = "body file missing or empty"
BODY_UNCHECKED = "body file could not be checked"
BODY_NOT_ABS ="body file path is not absolute after joining"
WORKDIR_NET = "workdir is a network or device path"
WORKDIR_MISSING = "workdir is not an existing directory: {}"


def _stop(message: str) -> None:
    print(message, file=sys.stderr)
    sys.exit(2)


def checked_workdir(repo: dict, explicit: str | None) -> Path:
    """The working copy, or exit 2 with one fixed line. String tests come before any file-system call."""
    if is_network_or_device(explicit or repo.get("local_clone") or ""):
        _stop(WORKDIR_NET)
    workdir = repo_workdir(repo, explicit)
    if is_network_or_device(str(workdir)):
        _stop(WORKDIR_NET)
    if not workdir.is_dir():
        _stop(WORKDIR_MISSING.format(workdir))
    return workdir


def _is_any_reparse_point(st: os.stat_result) -> bool:
    """Any link or any Windows reparse point (cloud placeholders, dedup), a wider net than a symlink or junction."""
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & getattr(
        stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def body_check(raw: str, workdir: Path) -> tuple[Path, bool, str]:
    """Join the body file to the workdir, refuse network forms, walk every component with lstat, then check escape."""
    absolute = Path(raw).is_absolute()
    candidate = Path(os.path.normpath(raw if absolute else workdir / raw))
    if is_network_or_device(raw) or is_network_or_device(str(candidate)):
        return candidate, False, BODY_NET
    if not candidate.is_absolute():
        return candidate, False, BODY_NOT_ABS
    parts = candidate.parts
    for i in range(1, len(parts)):
        try:
            st = os.lstat(Path(*parts[:i + 1]))
        except (FileNotFoundError, NotADirectoryError):
            return candidate, False, BODY_MISSING
        except OSError:
            return candidate, False, BODY_UNCHECKED
        if _is_any_reparse_point(st):
            return candidate, False, BODY_LINK
    if not absolute and not contained(candidate, workdir):
        return candidate, False, BODY_LEAVES
    if not (candidate.is_file() and candidate.stat().st_size > 0):
        return candidate, False, BODY_MISSING
    return candidate, True, "body file present"


def parse_approvals(items: list[str]) -> dict[str, str]:
    out = {}
    for it in items or []:
        cls, _, ref = it.partition("=")
        if cls not in APPROVABLE or not ref:
            sys.exit(f"--approve needs CLASS=REF with CLASS in {sorted(APPROVABLE)}")
        out[cls] = ref
    return out


def main() -> None:
    p = argparse.ArgumentParser(description="Git guard for factory pushes and PRs.")
    p.add_argument("action", choices=["record-verify", "check", "push", "pr"])
    p.add_argument("--repo", required=True)
    p.add_argument("--item", required=True)
    p.add_argument("--branch")
    p.add_argument("--workdir")
    p.add_argument("--base")
    p.add_argument("--session")
    p.add_argument("--stacked-ref")
    p.add_argument("--approve", action="append", default=[])
    p.add_argument("--title")
    p.add_argument("--body-file")
    p.add_argument("--timeout", type=int, default=1800)
    a = p.parse_args()

    if not re.fullmatch(SLUG, a.item):
        p.error("item must match [a-z0-9][a-z0-9-]*")
    if a.action != "record-verify":
        if not a.branch:
            p.error("--branch is required")
        if a.action == "pr" and not (a.title and a.body_file):
            p.error("pr needs --title and --body-file")
    repo = load_repo(a.repo)
    workdir = checked_workdir(repo, a.workdir)
    try:
        resolve_tools(workdir, need_gh=a.action == "pr")
        run_action(a, repo, workdir)
    except ToolError as exc:
        print(REFUSED_TOOL.format(exc.args[0]), file=sys.stderr)
        sys.exit(2)


def configured_credential(workdir: Path):
    """The push credential when FACTORY_PUSH_CREDENTIAL_FILE is set, else None (legacy: the user's own credentials)."""
    path = os.environ.get(CREDENTIAL_ENV)
    if not path:
        return None
    cred = load_credential(path, forbidden_roots=roots_for(workdir))
    if not cred.permissions_verified:
        print("note: file permissions cannot be verified on this OS; isolate the credential with a separate account",
              file=sys.stderr)
    return cred


def guarded_push(workdir: Path, branch: str, cred):
    """git push of one branch. With a credential: https remote on an allowed host only, token as the only identity."""
    if cred is None:
        return git(workdir, "push", "-u", "origin", f"{branch}:{branch}")
    url = git(workdir, "remote", "get-url", "--push", "origin")
    if url.returncode != 0:
        raise CredentialError("the push remote could not be read")
    check_remote(url.stdout)
    return run_tool([tool_path("git", workdir), "push", "-u", "origin", f"{branch}:{branch}"], workdir,
                    env=git_push_env(tool_env(workdir), cred))


def run_action(a: argparse.Namespace, repo: dict, workdir: Path) -> None:
    if a.action == "record-verify":
        sys.exit(record_verify(repo, a.item, workdir, a.timeout))

    esc = ROOT / "state" / "escalations.md"
    integrity = registry_integrity(repo, ROOT)
    checks = run_checks(repo, a.item, workdir, a.branch, a.base, a.session, a.stacked_ref, parse_approvals(a.approve),
                        escalations_text=esc.read_text(encoding="utf-8") if esc.exists() else "")
    if not integrity["ok"] and (a.action == "check" or not integrity["enforced"]):
        integrity = {**integrity, "ok": True, "enforced": False, "detail": "report-only: " + integrity["detail"]}
    checks.append(integrity)
    if a.action == "pr":
        title_ok = bool(CONVENTIONAL.match(a.title))
        checks.append({"id": "pr-title", "ok": title_ok, "detail": "title is a Conventional Commit" if title_ok else "title must be 'type(scope): summary' (max 72)"})
        body, body_ok, body_detail = body_check(a.body_file, workdir)
        checks.append({"id": "pr-body", "ok": body_ok, "detail": body_detail})
    refused = [c for c in checks if not c["ok"]]
    verdict = "REFUSE" if refused else "ALLOW"
    print(json.dumps({"verdict": verdict, "action": a.action, "branch": a.branch, "checks": checks}, indent=2))

    result_msg = f"{a.action} {verdict}"
    if not refused and a.action in ("push", "pr"):
        try:
            cred = configured_credential(workdir)
            push = guarded_push(workdir, a.branch, cred)
        except CredentialError as exc:
            cred = None
            push = None
            result_msg = f"{a.action} refused: push credential"
            refused = [{"id": "push-credential", "ok": False, "detail": str(exc)}]
            print(f"refused: {exc}", file=sys.stderr)
        if push is not None and push.returncode != 0:
            result_msg = f"{a.action} push failed"
            err = cred.scrub(push.stderr) if cred else push.stderr
            refused = [{"id": "push", "ok": False, "detail": err.strip()[:200]}]
            print(err.strip()[:300], file=sys.stderr)
        elif push is not None and a.action == "pr":
            base = a.base or repo["integration_branch"]
            pr = run_tool([tool_path("gh", workdir), "pr", "create", "--base", base, "--head", a.branch,
                           "--title", a.title, "--body-file", str(body)], workdir,
                          env=gh_env(tool_env(workdir), cred) if cred else tool_env(workdir))
            if pr.returncode != 0:
                result_msg = "pr creation failed"
                err = cred.scrub(pr.stderr) if cred else pr.stderr
                refused = [{"id": "gh-pr-create", "ok": False, "detail": err.strip()[:200]}]
                print(err.strip()[:300], file=sys.stderr)
            else:
                print(pr.stdout.strip())
    emit_event(a.repo, a.item, "release", "git_guard", "blocked" if refused else "done", result_msg,
               {"kind": "git_guard", "action": a.action, "refused": [c["id"] for c in refused]}, ref=a.branch)
    sys.exit(1 if refused else 0)


if __name__ == "__main__":
    main()
