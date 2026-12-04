import plan_lint

SPEC = """## Spec
flow: simple

AC-1 [FR-1]: Given an empty list, When the user exports, Then the file has the header only.
AC-2 [FR-1]: Given a list, When the user exports, Then every row is written.
"""


def section(n, title, body):
    return f"### {n}. {title}\n{body}\n"


def plan(overrides=None, drop=()):
    bodies = {
        0: "Slice 010, repo example-app, flow: simple",
        1: "Goal: export lists.",
        2: "- [x] Format? CSV, answered.",
        4: "Reuse the exporter.",
        6: "| AC id | Test case(s) | Level | Where (file) | Notes |\n|---|---|---|---|---|\n"
           "| AC-1 | TC-1 empty list | unit | src/export.test.ts | none |\n"
           "| AC-2 | TC-2 full list | unit | src/export.test.ts | none |",
        7: "| # | Slice | Tests first (AC ids) | Files to touch | Depends on | Done when |\n|---|---|---|---|---|---|\n"
           "| 1 | exporter | AC-1, AC-2 | src/export.ts | none | tests green |",
        8: "Do not touch the API. About 2 files.",
        9: "Low risk.",
        11: "pnpm test",
        13: "All ACs green.",
    }
    bodies.update(overrides or {})
    out = SPEC + "\n## Plan\n"
    for n, body in sorted(bodies.items()):
        if n not in drop:
            out += section(n, f"Section {n}", body)
    return out


def test_complete_simple_plan_passes():
    report = plan_lint.lint(plan())
    assert report["verdict"] == "PASS", report["gaps"]
    assert report["acs"] == ["AC-1", "AC-2"]


def test_missing_required_section_fails():
    report = plan_lint.lint(plan(drop=(9,)))
    assert any("section 9 is missing" in g for g in report["gaps"])


def test_empty_section_fails_and_na_needs_reason():
    assert any("section 4 is empty" in g for g in plan_lint.lint(plan({4: ""}))["gaps"])
    assert any("N/A without a reason" in g for g in plan_lint.lint(plan({9: "N/A"}))["gaps"])
    assert plan_lint.lint(plan({9: "N/A: one-line change"}))["verdict"] == "PASS"


def test_placeholder_left_in_section_fails():
    report = plan_lint.lint(plan({1: "TODO write the goal"}))
    assert any("placeholder" in g for g in report["gaps"])


def test_ac_without_test_row_fails():
    body = ("| AC id | Test case(s) | Level | Where (file) |\n|---|---|---|---|\n"
            "| AC-1 | TC-1 | unit | src/a.test.ts |")
    report = plan_lint.lint(plan({6: body}))
    assert any("AC-2 has no row" in g for g in report["gaps"])


def test_ac_row_with_reason_is_accepted():
    body = ("| AC id | Test case(s) | Level | Where (file) |\n|---|---|---|---|\n"
            "| AC-1 | TC-1 | unit | src/a.test.ts |\n"
            "| AC-2 | manual: visual check, screenshot attached | manual | - |")
    slices = ("| # | Slice | Tests first | Files to touch | Depends on | Done when |\n|---|---|---|---|---|---|\n"
              "| 1 | s | AC-1 | src/a.ts | none | green |")
    assert plan_lint.lint(plan({6: body, 7: slices}))["verdict"] == "PASS"


def test_row_without_file_fails():
    body = ("| AC id | Test case(s) | Level | Where (file) |\n|---|---|---|---|\n"
            "| AC-1 | TC-1 | unit | |\n| AC-2 | TC-2 | unit | src/a.test.ts |")
    report = plan_lint.lint(plan({6: body}))
    assert any("AC-1 has a row without test case or file" in g for g in report["gaps"])


def test_slice_missing_done_when_and_files_fails():
    body = ("| # | Slice | Tests first | Files to touch | Depends on | Done when |\n|---|---|---|---|---|---|\n"
            "| 1 | exporter | AC-1, AC-2 | | none | |")
    gaps = plan_lint.lint(plan({7: body}))["gaps"]
    assert any("no files to touch" in g for g in gaps)
    assert any("no 'done when'" in g for g in gaps)


def test_ac_not_in_any_slice_fails():
    body = ("| # | Slice | Tests first | Files to touch | Depends on | Done when |\n|---|---|---|---|---|---|\n"
            "| 1 | exporter | AC-1 | src/export.ts | none | green |")
    assert any("AC-2 is not covered by any slice" in g for g in plan_lint.lint(plan({7: body}))["gaps"])


def test_open_question_and_blocker_fail():
    gaps = plan_lint.lint(plan({2: "- [ ] Which format?"}))["gaps"]
    assert any("unresolved question" in g for g in gaps)
    gaps = plan_lint.lint(plan({2: "- [ ] BLOCKER: needs a migration on live DB"}))["gaps"]
    assert any("BLOCKER" in g for g in gaps)


def test_complex_flow_requires_all_sections():
    report = plan_lint.lint(plan(), flow="complex")
    assert report["verdict"] == "FAIL"
    assert any("section 3 is missing" in g for g in report["gaps"])
    assert any("section 14 is missing" in g for g in report["gaps"])


def test_flow_must_be_known():
    assert plan_lint.lint("## Plan\n### 0. Header\nx\n")["verdict"] == "ERROR"


def test_spec_without_acs_is_a_gap():
    text = plan().replace("AC-1 [FR-1]", "criterion one").replace("AC-2 [FR-1]", "criterion two")
    assert any("no acceptance criteria" in g for g in plan_lint.lint(text)["gaps"])
