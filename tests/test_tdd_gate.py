import subprocess

import tdd_gate

JUNIT_RED = """<testsuite>
  <testcase classname="export" name="AC-1 empty list exports header only">
    <failure type="AssertionError" message="expected 0 to equal 1">trace</failure>
  </testcase>
  <testcase classname="export" name="AC-2 full list exports rows">
    <failure type="AssertionError" message="expected [] to equal [1]">trace</failure>
  </testcase>
</testsuite>"""


def load_junit(xml):
    return tdd_gate.parse_junit(xml)


def test_red_passes_when_every_ac_fails_on_an_assertion():
    report = tdd_gate.evaluate("red", ["AC-1", "AC-2"], load_junit(JUNIT_RED))
    assert report["verdict"] == "PASS", report["blockers"]


def test_red_blocks_on_import_error():
    xml = """<testsuite><testcase name="AC-1 x"><error type="ModuleNotFoundError"
        message="No module named exporter"/></testcase></testsuite>"""
    report = tdd_gate.evaluate("red", ["AC-1"], load_junit(xml))
    assert report["verdict"] == "FAIL"
    assert report["acs"]["AC-1"]["tests"][0]["class"] == "COMPILE_OR_IMPORT_ERROR"


def test_red_blocks_on_unrelated_runtime_error_and_timeout():
    xml = """<testsuite>
      <testcase name="AC-1 a"><error type="ConnectionError" message="db refused"/></testcase>
      <testcase name="AC-2 b"><error message="Test timed out after 5000ms"/></testcase></testsuite>"""
    acs = tdd_gate.evaluate("red", ["AC-1", "AC-2"], load_junit(xml))["acs"]
    assert acs["AC-1"]["tests"][0]["class"] == "RUNTIME_ERROR_UNRELATED"
    assert acs["AC-2"]["tests"][0]["class"] == "TIMEOUT"


def test_red_blocks_when_test_already_passes():
    xml = '<testsuite><testcase name="AC-1 x"/></testsuite>'
    report = tdd_gate.evaluate("red", ["AC-1"], load_junit(xml))
    assert report["verdict"] == "FAIL"
    assert report["acs"]["AC-1"]["tests"][0]["class"] == "PASSED"


def test_missing_ac_blocks():
    report = tdd_gate.evaluate("red", ["AC-1", "AC-3"], load_junit(JUNIT_RED))
    assert report["acs"]["AC-3"]["tests"][0]["class"] == "MISSING"
    assert report["verdict"] == "FAIL"


def test_ac_tag_does_not_match_a_longer_id():
    xml = """<testsuite><testcase name="AC-10 other"><failure message="expected 1"/></testcase></testsuite>"""
    report = tdd_gate.evaluate("red", ["AC-1"], load_junit(xml))
    assert report["acs"]["AC-1"]["tests"][0]["class"] == "MISSING"


def test_skipped_test_is_never_allowed():
    xml = '<testsuite><testcase name="AC-1 x"><skipped/></testcase></testsuite>'
    for mode in ("red", "green"):
        report = tdd_gate.evaluate(mode, ["AC-1"], load_junit(xml))
        assert report["acs"]["AC-1"]["tests"][0]["class"] == "SKIPPED"
        assert report["verdict"] == "FAIL"


def test_green_passes_and_checks_skipped_growth():
    xml = '<testsuite><testcase name="AC-1 x"/><testcase name="other"><skipped/></testcase></testsuite>'
    assert tdd_gate.evaluate("green", ["AC-1"], load_junit(xml), baseline_skipped=1)["verdict"] == "PASS"
    grown = tdd_gate.evaluate("green", ["AC-1"], load_junit(xml), baseline_skipped=0)
    assert grown["verdict"] == "FAIL" and "skipped tests grew" in grown["blockers"][0]


def test_green_fails_when_an_ac_test_still_fails():
    report = tdd_gate.evaluate("green", ["AC-1", "AC-2"], load_junit(JUNIT_RED))
    assert report["verdict"] == "FAIL"


def test_parse_vitest_json():
    content = ('{"testResults":[{"assertionResults":[{"fullName":"AC-1 works","status":"failed",'
               '"failureMessages":["AssertionError: expected 1 to be 2"]},'
               '{"fullName":"AC-2 works","status":"passed"}]}]}')
    tests = tdd_gate.parse_json(content)
    assert [tdd_gate.classify_test(t) for t in tests] == ["ASSERTION_FAILED", "PASSED"]


def test_parse_tap():
    content = "ok 1 - AC-1 fine\nnot ok 2 - AC-2 bad\n  ---\n  message: expected 1 to equal 2\n  ...\n"
    tests = tdd_gate.parse_tap(content)
    assert [tdd_gate.classify_test(t) for t in tests] == ["PASSED", "ASSERTION_FAILED"]


def test_parse_text_pytest_verbose_and_build_error():
    content = "tests/test_x.py::test_AC_1_works FAILED\ntests/test_x.py::test_AC_2 PASSED\n"
    tests = tdd_gate.parse_text(content)
    assert [t["status"] for t in tests] == ["failed", "passed"]
    only_build_error = "ImportError: cannot import name exporter\n"
    assert tdd_gate.classify_test(tdd_gate.parse_text(only_build_error)[0]) == "COMPILE_OR_IMPORT_ERROR"


def test_scan_finds_test_without_assertions_and_forbidden_markers(tmp_path):
    f = tmp_path / "export.test.ts"
    f.write_text(
        "it('AC-1 empty list', () => {\n  run();\n});\n"
        "it.only('AC-2 rows', () => {\n  expect(run()).toEqual(1);\n});\n", encoding="utf-8")
    scan = tdd_gate.scan_test_files([f], ["AC-1", "AC-2"], [".only", "xit"])
    assert "AC-1" in scan["no_assertions"] and "AC-2" not in scan["no_assertions"]
    assert scan["marker_hits"][0]["marker"] == ".only"
    xml = """<testsuite><testcase name="AC-1 empty list"/><testcase name="AC-2 rows"/></testsuite>"""
    report = tdd_gate.evaluate("green", ["AC-1", "AC-2"], load_junit(xml), scan)
    assert report["acs"]["AC-1"]["tests"][0]["class"] == "NO_ASSERTIONS"
    assert any("forbidden marker" in b for b in report["blockers"])


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def make_repo(tmp_path):
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "user.name", "t")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "export.test.ts").write_text("it('AC-1', () => {\n  expect(1).toBe(1);\n});\n")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "test(x): red tests")
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True).stdout.strip()


def test_immutable_allows_additions_only(tmp_path):
    red = make_repo(tmp_path)
    with open(tmp_path / "tests" / "export.test.ts", "a") as fh:
        fh.write("it('AC-2', () => {\n  expect(2).toBe(2);\n});\n")
    (tmp_path / "src.ts").write_text("export const x = 1;\n")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "feat(x): code")
    assert tdd_gate.check_immutable(tmp_path, red, None)["verdict"] == "PASS"


def test_immutable_blocks_weakened_and_deleted_tests(tmp_path):
    red = make_repo(tmp_path)
    (tmp_path / "tests" / "export.test.ts").write_text("it('AC-1', () => {\n  expect(1).toBeTruthy();\n});\n")
    git(tmp_path, "commit", "-q", "-am", "weaken")
    report = tdd_gate.check_immutable(tmp_path, red, None)
    assert report["verdict"] == "FAIL" and "removed or changed" in report["blockers"][0]
    git(tmp_path, "rm", "-q", "tests/export.test.ts")
    git(tmp_path, "commit", "-q", "-m", "delete")
    assert any("deleted" in b for b in tdd_gate.check_immutable(tmp_path, red, None)["blockers"])
