#!/usr/bin/env python3
"""Plan lint: a mechanical check of a plan against factory/templates/plan.md (flows.md step 2.3).

Usage:
  plan_lint.py DOSSIER_OR_PLAN.md [--flow simple|complex] [--spec SPEC.md] [--json]
              [--repo R --item SLUG]   (log a plan event with the verdict)

The input is a dossier (state/runs/<repo>/<slug>.md, with "Spec" and "Plan" sections) or a standalone plan file.
Checks, no AI involved:
  * every section required for the flow is present and not empty (N/A needs a reason);
  * no template placeholder is left (TODO, TBD, <...>);
  * every acceptance criterion of the spec has a row in the test plan with a test case and a file,
    or a stated reason ("none: <reason>" or "manual: <reason>");
  * every slice names its tests (AC ids), its files and a "done when";
  * every AC is covered by at least one slice;
  * no unresolved question in section 2 (a BLOCKER stops the plan).
Exit codes: 0 PASS, 1 gaps found, 2 usage error.
"""
import argparse
import json
import re
import sys
from pathlib import Path

SIMPLE_SECTIONS = {0, 1, 2, 4, 6, 7, 8, 9, 11, 13}
COMPLEX_SECTIONS = set(range(15))
NUMBERED = re.compile(r"^(#{2,6})\s+(\d{1,2})\.\s+(.*)$")
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
PLACEHOLDER = re.compile(r"\b(TODO|TBD|FIXME)\b|^[-*\s]*<[^<>\n]{1,80}>[\s.]*$|N/A:?\s*<", re.IGNORECASE)
EMPTY_CELLS = {"", "-", "--", "n/a", "tbd", "todo", "?", "..."}
AC_DEF = re.compile(r"^\s*(?:[-*]\s*)?\**(AC-\d+)\**(?=[\s\[:])")
AC_ID = re.compile(r"\bAC-\d+\b")


def split_rows(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def table_rows(lines: list[str]) -> tuple[list[str], list[list[str]]]:
    """Return (lowercased header cells, data rows) of the first Markdown table in `lines`."""
    rows = [split_rows(ln) for ln in lines if ln.strip().startswith("|")]
    rows = [r for r in rows if not all(re.fullmatch(r":?-{2,}:?", c) for c in r if c)]
    if not rows:
        return [], []
    return [c.lower() for c in rows[0]], rows[1:]


def find_col(header: list[str], *words: str) -> int | None:
    for i, cell in enumerate(header):
        if any(w in cell for w in words):
            return i
    return None


def is_blank_cell(cell: str) -> bool:
    return cell.strip().strip("`*_ ").lower() in EMPTY_CELLS or bool(re.fullmatch(r"<[^<>]*>", cell.strip()))


def named_region(lines: list[str], name: str) -> list[str] | None:
    """Lines under a heading called `name` (optionally numbered), until the next heading of the same or higher level."""
    for i, ln in enumerate(lines):
        m = HEADING.match(ln)
        if m and re.fullmatch(rf"(\d+\.\s*)?{name}\b.*", m.group(2).strip(), re.IGNORECASE):
            level = len(m.group(1))
            end = len(lines)
            for j in range(i + 1, len(lines)):
                n = HEADING.match(lines[j])
                if n and len(n.group(1)) <= level:
                    end = j
                    break
            return lines[i + 1:end]
    return None


def numbered_sections(lines: list[str]) -> dict[int, list[str]]:
    sections: dict[int, list[str]] = {}
    current = None
    for ln in lines:
        m = NUMBERED.match(ln)
        if m:
            current = int(m.group(2))
            sections.setdefault(current, [])
            continue
        if current is not None:
            sections[current].append(ln)
    return sections


def content_lines(body: list[str]) -> list[str]:
    out = []
    in_comment = False
    for ln in body:
        s = ln.strip()
        if s.startswith("<!--"):
            in_comment = "-->" not in s
            continue
        if in_comment:
            in_comment = "-->" not in s
            continue
        if s and not re.fullmatch(r"[-*_]{3,}", s):
            out.append(s)
    return out


def detect_flow(text: str) -> str | None:
    m = re.search(r"(?im)^[\s>*_-]*\**flow\**\s*[:=]\s*\**\s*(simple|complex)", text)
    return m.group(1).lower() if m else None


def spec_acs(spec_lines: list[str]) -> list[str]:
    seen: list[str] = []
    for ln in spec_lines:
        m = AC_DEF.match(ln)
        if m and m.group(1) not in seen:
            seen.append(m.group(1))
    return seen


def lint(text: str, flow: str | None = None, spec_text: str | None = None) -> dict:
    lines = text.splitlines()
    flow = flow or detect_flow(text)
    gaps: list[str] = []
    if flow not in ("simple", "complex"):
        return {"verdict": "ERROR", "flow": flow, "gaps": ["flow not given and not found (use --flow)"]}

    plan_lines = named_region(lines, "Plan")
    if plan_lines is None:
        plan_lines = lines  # standalone plan file
    sections = numbered_sections(plan_lines)
    required = SIMPLE_SECTIONS if flow == "simple" else COMPLEX_SECTIONS

    for n in sorted(required):
        if n not in sections:
            gaps.append(f"section {n} is missing")
            continue
        body = content_lines(sections[n])
        if not body:
            gaps.append(f"section {n} is empty (write 'N/A: <reason>' if it does not apply)")
            continue
        first = body[0].lstrip("-* ").strip()
        if re.fullmatch(r"N/A:?", first, re.IGNORECASE):
            gaps.append(f"section {n} says N/A without a reason")
        for ln in body:
            if PLACEHOLDER.search(ln):
                gaps.append(f"section {n} still has a placeholder: {ln[:70]}")
                break

    # ACs come from the spec (separate file, or a "Spec" region of the dossier).
    if spec_text is not None:
        acs = spec_acs(spec_text.splitlines())
    else:
        region = named_region(lines, "Spec")
        acs = spec_acs(region) if region is not None else []
    if not acs:
        gaps.append("no acceptance criteria found in the spec (cannot check the test plan)")

    # Section 6: one row per AC with a test case and a file, or a stated reason.
    covered_rows: dict[str, bool] = {}
    if 6 in sections:
        header, rows = table_rows(sections[6])
        c_ac, c_tc, c_file = find_col(header, "ac"), find_col(header, "test"), find_col(header, "where", "file")
        if c_ac is None or c_tc is None or c_file is None:
            gaps.append("section 6 has no traceability table with columns AC id, Test case, Where (file)")
        else:
            for row in rows:
                if len(row) <= max(c_ac, c_tc, c_file):
                    continue
                for ac in AC_ID.findall(row[c_ac]):
                    tc, where = row[c_tc], row[c_file]
                    reason = re.match(r"\s*(none|manual)\s*:\s*\S+", tc, re.IGNORECASE)
                    ok = reason or (not is_blank_cell(tc) and not is_blank_cell(where))
                    covered_rows[ac] = covered_rows.get(ac, False) or bool(ok)
            for ac in acs:
                if ac not in covered_rows:
                    gaps.append(f"{ac} has no row in the test plan (section 6)")
                elif not covered_rows[ac]:
                    gaps.append(f"{ac} has a row without test case or file in section 6 (or give 'none: <reason>')")

    # Section 7: every slice names tests, files and a done-when; every AC is in some slice.
    if 7 in sections:
        header, rows = table_rows(sections[7])
        c_tests, c_files, c_done = find_col(header, "test"), find_col(header, "file"), find_col(header, "done")
        c_slice = find_col(header, "slice")
        if None in (c_tests, c_files, c_done):
            gaps.append("section 7 has no slice table with columns Tests first, Files to touch, Done when")
        elif not rows:
            gaps.append("section 7 lists no slices")
        else:
            in_slices: set[str] = set()
            for idx, row in enumerate(rows, 1):
                if len(row) <= max(c_tests, c_files, c_done):
                    gaps.append(f"slice row {idx} is incomplete")
                    continue
                label = row[c_slice] if c_slice is not None and c_slice < len(row) and row[c_slice] else f"row {idx}"
                in_slices.update(AC_ID.findall(row[c_tests]))
                if is_blank_cell(row[c_tests]):
                    gaps.append(f"slice '{label}' names no tests first")
                if is_blank_cell(row[c_files]):
                    gaps.append(f"slice '{label}' names no files to touch")
                if is_blank_cell(row[c_done]):
                    gaps.append(f"slice '{label}' has no 'done when'")
            for ac in acs:
                if ac not in in_slices and not re.search(rf"{ac}\b[^\n]*\b(none|manual)\s*:", "\n".join(sections[6])):
                    gaps.append(f"{ac} is not covered by any slice (section 7)")

    # Section 2: unresolved questions.
    if 2 in sections:
        for ln in content_lines(sections[2]):
            if re.match(r"[-*]\s*\[\s\]", ln):
                if re.search(r"BLOCKER", ln):
                    gaps.append(f"BLOCKER in section 2, the plan stops here: {ln[:70]}")
                else:
                    gaps.append(f"unresolved question in section 2 (mark it [x] answered or BLOCKER): {ln[:70]}")

    return {"verdict": "FAIL" if gaps else "PASS", "flow": flow, "acs": acs, "gaps": gaps}


def main() -> None:
    p = argparse.ArgumentParser(description="Lint a plan against the factory plan template.")
    p.add_argument("file")
    p.add_argument("--flow", choices=["simple", "complex"])
    p.add_argument("--spec", help="spec file, when the ACs are not inside the dossier")
    p.add_argument("--json", action="store_true")
    p.add_argument("--repo")
    p.add_argument("--item")
    a = p.parse_args()
    path = Path(a.file)
    if not path.is_file():
        print(f"file not found: {path}", file=sys.stderr)
        sys.exit(2)
    spec_text = Path(a.spec).read_text(encoding="utf-8") if a.spec else None
    report = lint(path.read_text(encoding="utf-8"), a.flow, spec_text)
    if report["verdict"] == "ERROR":
        print(report["gaps"][0], file=sys.stderr)
        sys.exit(2)
    if a.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"plan lint {report['verdict']} ({report['flow']} flow, {len(report['acs'])} AC)")
        for gap in report["gaps"]:
            print(f"  - {gap}")
    if a.repo and a.item:
        from factory_common import emit_event
        emit_event(a.repo, a.item, "plan", "plan_lint", "done" if report["verdict"] == "PASS" else "blocked",
                   f"plan lint {report['verdict']}: {len(report['gaps'])} gap(s)", {"kind": "plan_lint", "gaps": report["gaps"]})
    sys.exit(0 if report["verdict"] == "PASS" else 1)


if __name__ == "__main__":
    main()
