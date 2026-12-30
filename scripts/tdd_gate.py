#!/usr/bin/env python3
"""TDD gate (factory/tdd.md sections 5 and 6): is a test run red for the right reason, green, and unaltered?

Usage:
  tdd_gate.py red       --repo R --acs AC-1,AC-2 (--run | --input FILE) [--workdir W] [--format F] [--test-files ...]
  tdd_gate.py green     --repo R --acs AC-1,AC-2 (--run | --input FILE) [--workdir W] [--baseline-skipped N]
                        [--red-commit SHA] [--test-files ...]
  tdd_gate.py immutable --workdir W --red-commit SHA [--test-paths ...]
Add `--repo R --item SLUG --event` to log a `test` event with the verdict. The JSON report goes to stdout
(and to --out). Exit 0 = PASS, 1 = FAIL, 2 = usage error.

Result classes per AC test (tdd.md section 6): ASSERTION_FAILED, COMPILE_OR_IMPORT_ERROR, RUNTIME_ERROR_UNRELATED,
TIMEOUT, PASSED, NO_ASSERTIONS, plus SKIPPED (never allowed) and MISSING (an AC with no test at all).
Red is accepted only when every AC test is ASSERTION_FAILED. Test output is never printed, only classes and names.
"""
import argparse
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from fnmatch import fnmatch
from pathlib import Path

CLASSES = ["ASSERTION_FAILED", "COMPILE_OR_IMPORT_ERROR", "RUNTIME_ERROR_UNRELATED", "TIMEOUT", "PASSED",
           "NO_ASSERTIONS", "SKIPPED", "MISSING"]

COMPILE_RE = re.compile(
    r"SyntaxError|IndentationError|ImportError|ModuleNotFoundError|Cannot find module|cannot find symbol|"
    r"error CS\d{4}|error TS\d{4}|\bTS\d{4}\b|NameError|package .* does not exist|COMPILATION ERROR|"
    r"compilation failed|is not defined|Failed to resolve import|Cannot resolve symbol|undefined reference|"
    r"No such file or directory|not a constructor|is not a function", re.IGNORECASE)
TIMEOUT_RE = re.compile(r"timed? ?out|TimeoutError|exceeded.*timeout|deadline exceeded", re.IGNORECASE)
ASSERT_RE = re.compile(r"AssertionError|AssertionFailedError|assert\w*\(|expected .* (to|but)|Expected|"
                       r"Assert\.|ComparisonFailure|toBe|toEqual|should", re.IGNORECASE)
ASSERT_TOKENS = re.compile(r"\bassert\w*\b|\bexpect\s*\(|\bAssert\.|\.should\b|\bverify\s*\(|\bensure\s*\(|"
                           r"\bt\.(Error|Fatal|Fail)|\bshouldBe\b|\bassertThat\b|\brequire\.")
TEST_DECL = re.compile(r"^\s*(def\s+test|async\s+def\s+test|(it|test)(\.\w+)?\s*\(|@Test\b|\[Test\]|\[Fact\]|"
                       r"\[TestCase|func\s+Test|@pytest\.mark)")
TEST_FILE_RE = re.compile(r"(^|/)(tests?|__tests__|spec)(/|$)|[._-](test|spec)\.|Tests?\.[A-Za-z]+$|(^|/)test_[^/]*$",
                          re.IGNORECASE)


def ac_pattern(ac: str) -> re.Pattern:
    n = re.sub(r"\D", "", ac)
    return re.compile(rf"(?<![A-Za-z0-9])AC[-_ ]?{n}(?!\d)", re.IGNORECASE)


def classify_failure(kind: str, text: str) -> str:
    """kind is 'failure' (assertion by JUnit convention) or 'error' (an exception)."""
    if COMPILE_RE.search(text):
        return "COMPILE_OR_IMPORT_ERROR"
    if TIMEOUT_RE.search(text):
        return "TIMEOUT"
    if kind == "failure" or ASSERT_RE.search(text):
        return "ASSERTION_FAILED"
    return "RUNTIME_ERROR_UNRELATED"


# ---------------------------------------------------------------- result parsers: each returns a list of
# {"name": str, "status": passed|failed|error|skipped, "text": str}

def parse_junit(content: str) -> list[dict]:
    root = ET.fromstring(content)
    tests = []
    for case in root.iter("testcase"):
        name = " ".join(filter(None, [case.get("classname"), case.get("name")]))
        status, text = "passed", ""
        for child in case:
            if child.tag in ("failure", "error"):
                status = "failed" if child.tag == "failure" else "error"
                text = " ".join(filter(None, [child.get("type"), child.get("message"), child.text]))[:2000]
            elif child.tag == "skipped":
                status = "skipped"
        tests.append({"name": name, "status": status, "text": text})
    return tests


def parse_json(content: str) -> list[dict]:
    data = json.loads(content)
    tests = []
    if isinstance(data, dict) and "testResults" in data:  # vitest / jest
        for file in data["testResults"]:
            for t in file.get("assertionResults", []):
                st = {"passed": "passed", "failed": "failed", "pending": "skipped", "skipped": "skipped",
                      "todo": "skipped"}.get(t.get("status"), "error")
                tests.append({"name": t.get("fullName") or t.get("title", ""), "status": st,
                              "text": " ".join(t.get("failureMessages") or [])[:2000]})
            if not file.get("assertionResults") and file.get("status") == "failed":
                tests.append({"name": file.get("name", "suite"), "status": "error",
                              "text": (file.get("message") or "")[:2000]})
        return tests
    items = data.get("tests") if isinstance(data, dict) else data
    for t in items or []:
        st = t.get("status", "error")
        tests.append({"name": t.get("name", ""), "status": {"fail": "failed", "pass": "passed"}.get(st, st),
                      "text": str(t.get("message", ""))[:2000]})
    return tests


def parse_tap(content: str) -> list[dict]:
    tests, current = [], None
    for ln in content.splitlines():
        m = re.match(r"^(not ok|ok)\s+\d+\s*-?\s*(.*)$", ln)
        if m:
            name = m.group(2)
            skipped = re.search(r"#\s*(skip|todo)", name, re.IGNORECASE)
            current = {"name": re.sub(r"\s*#.*$", "", name), "text": "",
                       "status": "skipped" if skipped else ("passed" if m.group(1) == "ok" else "failed")}
            tests.append(current)
        elif current is not None and ln.startswith((" ", "#")):
            current["text"] += " " + ln.strip()
    return tests


def parse_text(content: str) -> list[dict]:
    """pytest -v lines and dotnet test lines. Low confidence on the failure reason (no per-test message)."""
    tests = []
    for ln in content.splitlines():
        m = re.match(r"^\S+::(\S.*?)\s+(PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\b", ln)
        if m:
            tests.append({"name": m.group(1), "text": "", "status": {"PASSED": "passed", "XPASS": "passed",
                          "FAILED": "failed", "ERROR": "error"}.get(m.group(2), "skipped")})
            continue
        m = re.match(r"^\s*(Passed|Failed|Skipped)\s+(\S.*?)(\s+\[[^\]]*\])?$", ln)
        if m:
            tests.append({"name": m.group(2), "text": "", "status": m.group(1).lower()})
    if not tests and COMPILE_RE.search(content):
        tests.append({"name": "(build)", "status": "error", "text": COMPILE_RE.search(content).group(0)})
    # A failing test in text output: look for a compile error in the whole output to avoid a false red.
    if any(t["status"] in ("failed", "error") for t in tests) and COMPILE_RE.search(content):
        for t in tests:
            if t["status"] in ("failed", "error") and not t["text"]:
                t["text"] = COMPILE_RE.search(content).group(0)
    return tests


PARSERS = {"junit": parse_junit, "json": parse_json, "tap": parse_tap, "text": parse_text}


def parse_results(fmt: str, content: str) -> list[dict]:
    return PARSERS[fmt](content)


def classify_test(t: dict) -> str:
    if t["status"] == "passed":
        return "PASSED"
    if t["status"] == "skipped":
        return "SKIPPED"
    return classify_failure("failure" if t["status"] == "failed" else "error", t.get("text", ""))


# ---------------------------------------------------------------- static checks on test files

def scan_test_files(paths: list[Path], acs: list[str], markers: list[str]) -> dict:
    """Find AC tests without assertions and forbidden skip/focus markers. Heuristic, line based."""
    no_assert: dict[str, list[str]] = {}
    marker_hits: list[dict] = []
    for path in paths:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for i, ln in enumerate(lines):
            for marker in markers:
                if marker and marker in ln:
                    marker_hits.append({"file": str(path), "line": i + 1, "marker": marker})
        decls = [i for i, ln in enumerate(lines) if TEST_DECL.match(ln)]
        for idx, start in enumerate(decls):
            end = decls[idx + 1] if idx + 1 < len(decls) else len(lines)
            header = "\n".join(lines[max(0, start - 2):start + 1])
            block = "\n".join(lines[start:end])
            for ac in acs:
                if ac_pattern(ac).search(header) and not ASSERT_TOKENS.search(block):
                    no_assert.setdefault(ac, []).append(f"{path.name}:{start + 1}")
    return {"no_assertions": no_assert, "marker_hits": marker_hits}


# ---------------------------------------------------------------- gate logic

def evaluate(mode: str, acs: list[str], tests: list[dict], scan: dict | None = None,
             baseline_skipped: int | None = None) -> dict:
    per_ac: dict[str, dict] = {}
    for ac in acs:
        pat = ac_pattern(ac)
        entries = []
        for t in tests:
            if pat.search(t["name"]):
                cls = classify_test(t)
                entries.append({"name": t["name"], "class": cls})
        if not entries:
            entries = [{"name": "(no test found for this AC)", "class": "MISSING"}]
        if scan and ac in scan["no_assertions"]:
            for e in entries:
                if e["class"] == "PASSED":
                    e["class"] = "NO_ASSERTIONS"
            if all(e["class"] != "NO_ASSERTIONS" for e in entries):
                entries.append({"name": ", ".join(scan["no_assertions"][ac]), "class": "NO_ASSERTIONS"})
        per_ac[ac] = {"tests": entries}

    blockers: list[str] = []
    allowed = "ASSERTION_FAILED" if mode == "red" else "PASSED"
    for ac, info in per_ac.items():
        for e in info["tests"]:
            if e["class"] != allowed:
                why = "red must fail on an assertion" if mode == "red" else "an AC test must pass"
                blockers.append(f"{ac}: {e['class']} ({e['name']}) - {why}")
    if scan and scan["marker_hits"]:
        for hit in scan["marker_hits"]:
            blockers.append(f"forbidden marker {hit['marker']} at {Path(hit['file']).name}:{hit['line']}")
    total_skipped = sum(1 for t in tests if t["status"] == "skipped")
    if mode == "green" and baseline_skipped is not None and total_skipped > baseline_skipped:
        blockers.append(f"skipped tests grew from {baseline_skipped} to {total_skipped}")
    return {"mode": mode, "acs": per_ac, "skipped_total": total_skipped,
            "blockers": blockers, "verdict": "FAIL" if blockers else "PASS"}


def check_immutable(workdir: Path, red_commit: str, test_paths: list[str] | None) -> dict:
    """Test files of the red commit must only grow after it: no deleted lines, no deleted or renamed files."""
    def git(*args: str) -> str:
        r = subprocess.run(["git", *args], cwd=workdir, capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit(f"git {' '.join(args)} failed: {r.stderr.strip()[:200]}")
        return r.stdout

    if test_paths:
        files = [p.replace("\\", "/") for p in test_paths]
    else:
        changed = git("diff-tree", "--root", "--no-commit-id", "--name-only", "-r", red_commit).split()
        files = [f for f in changed if TEST_FILE_RE.search(f)]
    blockers = []
    if not files:
        blockers.append("no test files identified in the red commit (pass --test-paths)")
    status = git("diff", "--name-status", "-M", f"{red_commit}..HEAD", "--", *files) if files else ""
    for ln in status.splitlines():
        code, _, rest = ln.partition("\t")
        if code.startswith(("D", "R")):
            blockers.append(f"test file {'deleted' if code.startswith('D') else 'renamed'}: {rest}")
    numstat = git("diff", "--numstat", f"{red_commit}..HEAD", "--", *files) if files else ""
    for ln in numstat.splitlines():
        added, deleted, name = (ln.split("\t") + ["", "", ""])[:3]
        if deleted.isdigit() and int(deleted) > 0:
            blockers.append(f"{deleted} line(s) removed or changed in {name} after the red commit")
    return {"mode": "immutable", "red_commit": red_commit, "files": files, "blockers": blockers,
            "verdict": "FAIL" if blockers else "PASS"}


def run_command(command: str, workdir: Path, timeout: int) -> str:
    try:
        r = subprocess.run(command, cwd=workdir, shell=True, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or b"")
        out = out.decode("utf-8", "replace") if isinstance(out, bytes) else out
        return out + "\nTimeoutError: test command exceeded the timeout"
    return (r.stdout or "") + "\n" + (r.stderr or "")


def main() -> None:
    p = argparse.ArgumentParser(description="TDD gate: red for the right reason, green, immutable tests.")
    p.add_argument("mode", choices=["red", "green", "immutable"])
    p.add_argument("--repo")
    p.add_argument("--item")
    p.add_argument("--acs", help="comma separated AC ids, e.g. AC-1,AC-2")
    p.add_argument("--run", action="store_true", help="run tdd.test_command (or --command) in the workdir")
    p.add_argument("--command")
    p.add_argument("--timeout", type=int, default=900)
    p.add_argument("--input", help="a results file (junit xml, json, tap or text) instead of running the tests")
    p.add_argument("--format", choices=sorted(PARSERS))
    p.add_argument("--workdir")
    p.add_argument("--test-files", nargs="*", default=[], help="test files to scan for markers and missing assertions")
    p.add_argument("--baseline-skipped", type=int)
    p.add_argument("--red-commit")
    p.add_argument("--test-paths", nargs="*")
    p.add_argument("--out")
    p.add_argument("--event", action="store_true")
    a = p.parse_args()

    if a.mode == "immutable":
        if not (a.workdir and a.red_commit):
            p.error("immutable needs --workdir and --red-commit")
        report = check_immutable(Path(a.workdir).resolve(), a.red_commit, a.test_paths)
    else:
        if not (a.repo and a.acs is not None):
            p.error(f"{a.mode} needs --repo and --acs")
        acs = [x.strip() for x in a.acs.split(",") if x.strip()]
        if not acs or not all(re.search(r"\d", ac) for ac in acs):  # an id without a number would match any AC test
            print("no valid AC id in --acs", file=sys.stderr)
            sys.exit(2)
        from factory_common import load_repo, repo_workdir
        repo = load_repo(a.repo)
        tdd = repo.get("tdd")
        if not tdd:
            print(f"{a.repo}: TDD gate unavailable (no tdd block in the registry)", file=sys.stderr)
            sys.exit(2)
        workdir = repo_workdir(repo, a.workdir)
        fmt = a.format or tdd["report_format"]
        if a.input:
            content = Path(a.input).read_text(encoding="utf-8", errors="replace")
        elif a.run:
            output = run_command(a.command or tdd["test_command"], workdir, a.timeout)
            report_path = tdd.get("report_path")
            content = (workdir / report_path).read_text(encoding="utf-8", errors="replace") if report_path else output
        else:
            p.error("give --run or --input")
        try:
            tests = parse_results(fmt, content)
        except (ET.ParseError, json.JSONDecodeError) as exc:
            print(f"could not parse the {fmt} results: {exc}", file=sys.stderr)
            sys.exit(2)
        files = [Path(f) if Path(f).is_absolute() else workdir / f for f in a.test_files]
        scan = scan_test_files(files, acs, tdd.get("ignore_markers", [])) if files else None
        report = evaluate(a.mode, acs, tests, scan, a.baseline_skipped)
        if a.mode == "green" and a.red_commit:
            imm = check_immutable(workdir, a.red_commit, a.test_paths)
            report["immutable"] = imm
            report["blockers"] += imm["blockers"]
            report["verdict"] = "FAIL" if report["blockers"] else "PASS"
        report["repo"] = a.repo

    text = json.dumps(report, indent=2)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print(text)
    if a.event and a.repo and a.item:
        from factory_common import emit_event
        phase_status = "done" if report["verdict"] == "PASS" else "blocked"
        emit_event(a.repo, a.item, "test" if a.mode == "red" else "implement", "tdd_gate", phase_status,
                   f"tdd gate {a.mode}: {report['verdict']}", {"kind": "tdd_gate", "mode": a.mode,
                                                                "blockers": report["blockers"]})
    sys.exit(0 if report["verdict"] == "PASS" else 1)


if __name__ == "__main__":
    main()
