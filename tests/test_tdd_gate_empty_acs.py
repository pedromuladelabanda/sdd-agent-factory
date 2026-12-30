"""The TDD gate refuses an --acs value that names no acceptance criterion.

With no criterion there is nothing to check, so a PASS would be empty evidence. All data is synthetic.
"""
import json
import sys

import pytest

import factory_common
import tdd_gate

NO_AC = "no valid AC id in --acs\n"
REPO = {"name": "demo", "tdd": {"report_format": "junit", "test_command": "unused"}}


def junit(passing):
    inner = "" if passing else '<failure message="expected 1 to equal 2"/>'
    return f'<testsuite><testcase name="AC-13 sample">{inner}</testcase></testsuite>'


@pytest.fixture
def gate(tmp_path, monkeypatch, capsys):
    """Run tdd_gate.main in process. Returns (exit code, stdout, stderr, events file)."""
    events = tmp_path / "events.jsonl"
    monkeypatch.setenv("FACTORY_EVENTS", str(events))
    monkeypatch.setattr(factory_common, "load_repo", lambda name: REPO)
    monkeypatch.setattr(factory_common, "repo_workdir", lambda repo, workdir=None: tmp_path)

    def call(mode, acs, *extra):
        if not extra:
            results = tmp_path / "results.xml"
            results.write_text(junit(passing=mode == "green"), encoding="utf-8")
            extra = ("--input", str(results))
        monkeypatch.setattr(sys, "argv", ["tdd_gate.py", mode, "--repo", "demo", "--item", "001-x", "--acs", acs,
                                          "--event", *extra])
        with pytest.raises(SystemExit) as stop:
            tdd_gate.main()
        out, err = capsys.readouterr()
        return stop.value.code, out, err, events

    return call


@pytest.mark.parametrize("acs", ["", ",", " , , ", "abc,AC-"], ids=["empty", "comma", "blanks", "no-digit"])
@pytest.mark.parametrize("mode", ["red", "green"])
def test_ac1_a_list_with_no_id_is_refused_and_leaves_no_event(gate, mode, acs):
    code, out, err, events = gate(mode, acs)
    assert (code, out, err) == (2, "", NO_AC)
    assert not events.exists()


@pytest.mark.parametrize("acs", ["AC-13,AC-", "AC-,AC-13"])
def test_ac2_an_entry_without_a_digit_next_to_a_valid_id_is_refused(gate, acs):
    code, out, err, _ = gate("green", acs)
    assert (code, out, err) == (2, "", NO_AC)


def test_ac3_refusal_comes_before_the_test_command_starts(gate, monkeypatch):
    started = []
    monkeypatch.setattr(tdd_gate, "run_command", lambda *a: started.append(a) or junit(passing=False))
    assert gate("red", "AC-13", "--run")[0] == 0
    assert len(started) == 1
    code, _, err, _ = gate("red", ",", "--run")
    assert (code, err, len(started)) == (2, NO_AC, 1)


@pytest.mark.parametrize("mode", ["red", "green"])
def test_ac4_empty_entries_next_to_a_valid_id_change_nothing(gate, mode):
    plain, padded = gate(mode, "AC-13"), gate(mode, "AC-13,,")
    assert len(plain[3].read_text(encoding="utf-8").splitlines()) == 2  # control: accepted calls do log
    assert plain[0] == padded[0] == 0
    assert json.loads(padded[1]) == json.loads(plain[1])
