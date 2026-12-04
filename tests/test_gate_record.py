import json

import pytest

import gate_record as gr


class Emitter:
    def __init__(self):
        self.calls = []

    def __call__(self, repo, item, phase, agent, status, msg, data=None, ref=None):
        self.calls.append(dict(repo=repo, item=item, phase=phase, agent=agent, status=status, msg=msg, data=data))


def record(tmp_path, **kw):
    args = dict(repo="example-app", item="012-export", gate="spec_simple", mode="manual", owner_verdict="approve",
                artifact_version="spec v2", runs_dir=tmp_path, emit=Emitter())
    args.update(kw)
    return gr.record_gate(**args), args["emit"]


def dossier(tmp_path, text="# 012-export\n\n## Spec\nbody\n"):
    folder = tmp_path / "example-app"
    folder.mkdir(exist_ok=True)
    path = folder / "012-export.md"
    path.write_text(text, encoding="utf-8")
    return path


def test_emits_a_gate_event_with_the_protocol_fields(tmp_path):
    result, emit = record(tmp_path, factory_verdict="approve", eligible=True, reasons=["size within threshold"])
    event = emit.calls[0]
    assert event["phase"] == "gate" and event["status"] == "done" and event["repo"] == "example-app"
    assert event["data"] == {"gate": "spec_simple", "mode": "manual", "factory_verdict": "approve",
                             "owner_verdict": "approve", "edit_class": "none", "artifact_version": "spec v2",
                             "eligible": True, "reasons": ["size within threshold"]}
    assert result["recorded"] is True


def test_a_real_event_passes_log_event_validation(tmp_path, monkeypatch):
    events = tmp_path / "events.jsonl"
    monkeypatch.setenv("FACTORY_EVENTS", str(events))
    from factory_common import emit_event
    gr.record_gate("example-app", "012-export", "plan", "manual", "reject", artifact_version="plan v1",
                   runs_dir=tmp_path, emit=emit_event)
    line = json.loads(events.read_text(encoding="utf-8").splitlines()[-1])
    assert line["phase"] == "gate" and line["data"]["owner_verdict"] == "reject"


def test_appends_a_line_to_a_new_gate_record_section_of_the_dossier(tmp_path):
    path = dossier(tmp_path)
    result, _ = record(tmp_path)
    text = path.read_text(encoding="utf-8")
    assert "## Gate record" in text and "spec_simple" in text and "approve" in text and result["dossier"] is True
    assert text.startswith("# 012-export") and "## Spec\nbody" in text       # nothing else was touched


def test_a_second_decision_is_appended_to_the_same_section(tmp_path):
    path = dossier(tmp_path)
    record(tmp_path)
    record(tmp_path, gate="plan", artifact_version="plan v1")
    text = path.read_text(encoding="utf-8")
    assert text.count("## Gate record") == 1 and "plan" in text.split("## Gate record")[1]


def test_the_line_goes_inside_the_gate_record_section_even_when_another_section_follows(tmp_path):
    path = dossier(tmp_path, "# x\n\n## Gate record\n- old line\n\n## Learn\nlessons\n")
    record(tmp_path)
    head, _, tail = path.read_text(encoding="utf-8").partition("## Learn")
    assert "spec_simple" in head and "spec_simple" not in tail and "lessons" in tail
    assert head.index("- old line") < head.index("spec_simple")


def test_crlf_dossiers_keep_their_line_endings(tmp_path):
    path = dossier(tmp_path, "# x\r\n\r\n## Spec\r\nbody\r\n")
    record(tmp_path)
    raw = path.read_bytes().decode("utf-8")
    assert "\r\n" in raw and "\n" not in raw.replace("\r\n", "")


def test_a_decision_with_no_dossier_still_logs_the_event(tmp_path):
    result, emit = record(tmp_path)
    assert result["dossier"] is False and len(emit.calls) == 1


@pytest.mark.parametrize("bad", [
    dict(gate="merge_everything"), dict(mode="auto-ish"), dict(owner_verdict="maybe"),
    dict(factory_verdict="sure"), dict(edit_class="huge"),
    dict(owner_verdict="edit"),                         # an edit must say how big it was
    dict(owner_verdict="approve", edit_class="material"),   # only an edit has an edit class
])
def test_invalid_decisions_are_refused_and_nothing_is_logged(tmp_path, bad):
    emit = Emitter()
    with pytest.raises(ValueError):
        record(tmp_path, emit=emit, **bad)
    assert emit.calls == []


def test_an_edit_records_its_class(tmp_path):
    _, emit = record(tmp_path, owner_verdict="edit", edit_class="material")
    assert emit.calls[0]["data"]["edit_class"] == "material"


@pytest.mark.parametrize("repo,item", [("../x", "012-export"), ("example-app", "../../etc/passwd"),
                                       ("example-app", "Bad Slug"), ("", "012-export")])
def test_paths_cannot_escape_the_runs_folder(tmp_path, repo, item):
    with pytest.raises(ValueError):
        record(tmp_path, repo=repo, item=item)


def test_append_to_section_creates_and_extends_any_section(tmp_path):
    path = dossier(tmp_path)
    assert gr.append_to_section(path, "## Answers from the owner", "- first") is True
    assert gr.append_to_section(path, "## Answers from the owner", "- second") is True
    text = path.read_text(encoding="utf-8")
    assert text.count("## Answers from the owner") == 1 and text.index("- first") < text.index("- second")


def test_append_to_section_on_a_missing_file_does_nothing(tmp_path):
    assert gr.append_to_section(tmp_path / "nope.md", "## X", "- y") is False
    assert not (tmp_path / "nope.md").exists()


def test_append_decision_adds_a_dated_entry_without_touching_the_rest(tmp_path):
    path = tmp_path / "decisions.md"
    path.write_text("# Decisions\n\n## 2026-11-18 Old\n- kept\n", encoding="utf-8")
    gr.append_decision("Allow the CI fix", ["Approved by the owner via Slack", "Item example-app/012-export"], path=path)
    text = path.read_text(encoding="utf-8")
    assert "## 2026-11-18 Old\n- kept" in text and "Allow the CI fix" in text
    assert text.rstrip().endswith("- Item example-app/012-export")

@pytest.mark.parametrize("policy,allowed", [
    ("repos: [{name: example-app}]", True),
    ("repos: [{name: example-app, go_ahead_required: false}]", True),
    ("repos: [{name: example-app, go_ahead_required: true}]", False),
    ("repos: [{name: example-app, go_ahead_required: 0}]", False),
    ("repos: [{name: example-app, go_ahead_required: null}]", False),
    ("repos: [{name: another-repo}]", True),
    ("repos: [", False),
    ("repos: [{name: example-app, gates: {pr_go_ahead: 1}}]", False),
    ("repos: [{name: example-app, go_ahead_required: true, go_ahead_required: false}]", False),
])
def test_012b_recorder_applies_auto_policy_before_writing(tmp_path, monkeypatch, policy, allowed):
    import factory_common
    registry = tmp_path / "policy.yaml"
    registry.write_text(policy, encoding="utf-8")
    monkeypatch.setattr(factory_common, "REGISTRY", registry)
    path = dossier(tmp_path)
    before = path.read_bytes()
    emit = Emitter()
    if allowed:
        result, _ = record(tmp_path, gate="pr_go_ahead", mode="auto", emit=emit)
        assert result["recorded"]
        assert len(emit.calls) == 1
    else:
        with pytest.raises(ValueError, match="automatic pr_go_ahead"):
            record(tmp_path, gate="pr_go_ahead", mode="auto", emit=emit)
        assert emit.calls == []
        assert path.read_bytes() == before


@pytest.mark.parametrize("gate,mode", [("pr_go_ahead", "manual"), ("pr_go_ahead", "shadow"), ("plan", "auto")])
def test_012b_other_decisions_keep_recording(tmp_path, monkeypatch, gate, mode):
    import factory_common
    monkeypatch.setattr(factory_common, "REGISTRY", tmp_path / "missing.yaml")
    result, emit = record(tmp_path, gate=gate, mode=mode)
    assert result["recorded"] and len(emit.calls) == 1
