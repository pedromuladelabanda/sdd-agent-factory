import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

import git_guard

REPO = {"name": "demo", "default_branch": "main", "integration_branch": "main", "autonomy": "supervised",
        "verify": "true", "gates": {"pr_go_ahead": "manual"}, "ask_first": [".github/workflows", "database migrations"]}
ITEM = "010-demo"
BRANCH = "factory/010-demo"


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def clone(tmp_path):
    origin = tmp_path / "origin.git"
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(work)], check=True, capture_output=True)
    git(work, "config", "user.email", "t@example.com")
    git(work, "config", "user.name", "t")
    (work / "README.md").write_text("demo\n")
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "chore: initial")
    git(work, "branch", "-M", "main")
    git(work, "push", "-q", "-u", "origin", "main")
    git(work, "checkout", "-q", "-b", BRANCH)
    return work


def commit(work, name, content, message="feat(010-demo): add thing"):
    path = work / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", message)


def good_events(work, **over):
    head = git(work, "rev-parse", "HEAD")
    events = [
        {"repo": "demo", "item": ITEM, "phase": "implement", "agent": "git_guard", "status": "done",
         "data": {"kind": "verify", "head": head, "result": "green"}},
        {"repo": "demo", "item": ITEM, "phase": "certify", "status": "done"},
        {"repo": "demo", "item": ITEM, "phase": "gate", "status": "done",
         "data": {"gate": "pr_go_ahead", "mode": "manual", "factory_verdict": "approve", "owner_verdict": "approve"}},
    ]
    return over.get("events", events)


def checks(work, tmp_path, repo=REPO, branch=BRANCH, **kw):
    kw.setdefault("events", good_events(work))
    return {c["id"]: c for c in git_guard.run_checks(repo, ITEM, work, branch, runs_dir=tmp_path / "runs", **kw)}


def refused(result):
    return sorted(k for k, v in result.items() if not v["ok"])


def test_clean_feature_branch_is_allowed(clone, tmp_path):
    commit(clone, "src/a.ts", "export const a = 1;\n")
    assert refused(checks(clone, tmp_path)) == []


def test_observe_repo_is_refused(clone, tmp_path):
    commit(clone, "src/a.ts", "x\n")
    assert "autonomy" in refused(checks(clone, tmp_path, repo={**REPO, "autonomy": "observe"}))


def test_protected_branch_is_refused(clone, tmp_path):
    git(clone, "checkout", "-q", "main")
    commit(clone, "src/a.ts", "x\n", "feat(x): y")
    assert "not-protected" in refused(checks(clone, tmp_path, branch="main"))


def test_other_default_branch_is_protected(clone, tmp_path):
    repo = {**REPO, "default_branch": "master", "integration_branch": "trunk"}
    commit(clone, "a.ts", "x\n")
    assert "not-protected" in refused(checks(clone, tmp_path, repo=repo, branch="trunk"))


def test_bad_branch_name_is_refused_and_repo_pattern_accepted(clone, tmp_path):
    git(clone, "checkout", "-q", "-b", "my-feature")
    commit(clone, "a.ts", "x\n")
    assert "branch-name" in refused(checks(clone, tmp_path, branch="my-feature"))
    repo = {**REPO, "branch_pattern": "feature/story-<n>-<m>"}
    git(clone, "checkout", "-q", "-b", "feature/story-14-4")
    assert "branch-name" not in refused(checks(clone, tmp_path, repo=repo, branch="feature/story-14-4"))


def test_wrong_checked_out_branch_is_refused(clone, tmp_path):
    commit(clone, "a.ts", "x\n")
    assert "on-branch" in refused(checks(clone, tmp_path, branch="factory/other"))


def test_remote_branch_with_foreign_commits_is_refused(clone, tmp_path):
    commit(clone, "a.ts", "x\n")
    git(clone, "push", "-q", "-u", "origin", BRANCH)
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", "-b", BRANCH, git(clone, "remote", "get-url", "origin"), str(other)],
                   check=True, capture_output=True)
    git(other, "config", "user.email", "o@example.com")
    git(other, "config", "user.name", "o")
    commit(other, "b.ts", "y\n", "feat(010-demo): other session")
    git(other, "push", "-q", "origin", BRANCH)
    commit(clone, "c.ts", "z\n", "feat(010-demo): mine")
    assert "fast-forward-only" in refused(checks(clone, tmp_path))


def test_owner_session_mismatch_is_refused(clone, tmp_path):
    commit(clone, "a.ts", "x\n")
    dossier = tmp_path / "runs" / "demo"
    dossier.mkdir(parents=True)
    (dossier / f"{ITEM}.md").write_text("owner session: host1 / session-abc\n")
    assert "owner-session" in refused(checks(clone, tmp_path, session="session-zzz"))
    assert "owner-session" not in refused(checks(clone, tmp_path, session="session-abc"))


def test_workflow_change_needs_recorded_approval(clone, tmp_path):
    commit(clone, ".github/workflows/ci.yml", "on: push\n")
    assert "approved-workflows" in refused(checks(clone, tmp_path))
    ok = checks(clone, tmp_path, approvals={"workflows": "esc-12"}, escalations_text="esc-12: The owner OK for ci change")
    assert "approved-workflows" not in refused(ok)
    claimed = checks(clone, tmp_path, approvals={"workflows": "esc-99"}, escalations_text="esc-12")
    assert "approved-workflows" in refused(claimed)


def test_secret_files_can_never_be_approved(clone, tmp_path):
    commit(clone, ".env", "A=1\n")
    result = checks(clone, tmp_path, approvals={"data": "x"})
    assert "no-secret-files" in refused(result)
    commit(clone, ".env.example", "A=\n")


def test_secret_in_added_line_is_found_without_printing_it(clone, tmp_path):
    secret = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    commit(clone, "src/config.ts", f'export const t = "{secret}";\n')
    result = checks(clone, tmp_path)
    assert "secret-scan" in refused(result)
    assert secret not in result["secret-scan"]["detail"]
    assert "src/config.ts:1" in result["secret-scan"]["detail"]


def test_placeholder_secret_values_are_ignored():
    diff = '+++ b/a.ts\n@@ -0,0 +1 @@\n+const apiKey = "your-api-key-here-1234";\n'
    assert git_guard.scan_added_lines(diff) == []
    diff = '+++ b/a.ts\n@@ -0,0 +1 @@\n+const password = "Zq81vNw02Lx9KpTa";\n'
    assert git_guard.scan_added_lines(diff)[0]["rule"] == "generic-secret"


def test_data_file_needs_approval_but_fixtures_do_not():
    assert git_guard.classify_path("data/real.csv", []) == "data"
    assert git_guard.classify_path("tests/fixtures/users.csv", []) is None
    assert git_guard.classify_path("infra/main.tf", []) == "infra"
    assert git_guard.classify_path("src/db/migrations/001.sql", ["src/db/migrations"]) == "ask_first"


def test_non_conventional_commit_is_refused(clone, tmp_path):
    commit(clone, "a.ts", "x\n", "added a thing")
    assert "conventional-commits" in refused(checks(clone, tmp_path))


def test_missing_evidence_is_refused(clone, tmp_path):
    commit(clone, "a.ts", "x\n")
    result = checks(clone, tmp_path, events=[])
    assert {"verify-green-for-head", "certified", "go-ahead"} <= set(refused(result))


def test_verify_green_for_an_older_head_is_not_enough(clone, tmp_path):
    commit(clone, "a.ts", "x\n")
    events = good_events(clone)
    commit(clone, "b.ts", "y\n", "feat(010-demo): later")
    assert "verify-green-for-head" in refused(checks(clone, tmp_path, events=events))


def test_go_ahead_rules(clone, tmp_path):
    commit(clone, "a.ts", "x\n")
    events = good_events(clone)
    events[2]["data"]["owner_verdict"] = "reject"
    assert "go-ahead" in refused(checks(clone, tmp_path, events=events))
    auto = good_events(clone)
    auto[2]["data"] = {"gate": "pr_go_ahead", "mode": "auto", "factory_verdict": "approve", "owner_verdict": "n/a"}
    assert "go-ahead" in refused(checks(clone, tmp_path, events=auto))  # repo gate is manual
    auto_repo = {**REPO, "autonomy": "autonomous", "gates": {"pr_go_ahead": "auto"}}
    assert "go-ahead" not in refused(checks(clone, tmp_path, repo=auto_repo, events=auto))


def test_stacked_base_needs_approval(clone, tmp_path):
    git(clone, "branch", "dep", "main")
    git(clone, "push", "-q", "origin", "dep")
    commit(clone, "a.ts", "x\n")
    assert "stacked-approval" in refused(checks(clone, tmp_path, base="dep"))
    ok = checks(clone, tmp_path, base="dep", stacked_ref="esc-7", escalations_text="esc-7 stacked on dep")
    assert "stacked-approval" not in refused(ok)


def test_no_changes_is_refused(clone, tmp_path):
    assert "has-changes" in refused(checks(clone, tmp_path))


def test_guard_source_never_forces_or_skips_hooks():
    src = open(git_guard.__file__, encoding="utf-8").read()
    assert "--force" not in src and "--no-verify" not in src and "-f\"" not in src


# ------------------------------------------------------------------ record-verify on the factory's own repo
def _factory_like(clone, monkeypatch):
    """The events log lives inside the working copy, tracked, as in the factory repo itself."""
    events = clone / "state" / "events.jsonl"
    events.parent.mkdir()
    events.write_text("")
    git(clone, "add", "-A")
    git(clone, "commit", "-q", "-m", "chore: events log")
    monkeypatch.setenv("FACTORY_EVENTS", str(events))
    return events


def test_record_verify_ignores_the_events_log_when_it_lives_in_the_repo(clone, monkeypatch, capsys):
    events = _factory_like(clone, monkeypatch)
    events.write_text('{"ts": "x"}\n')                    # an earlier event left the log modified
    assert git_guard.record_verify(REPO, ITEM, clone, timeout=60) == 0
    assert "verify green" in capsys.readouterr().out
    assert '"kind": "verify"' in events.read_text()


def test_record_verify_twice_in_a_row_still_works(clone, monkeypatch):
    _factory_like(clone, monkeypatch)
    assert git_guard.record_verify(REPO, ITEM, clone, timeout=60) == 0
    assert git_guard.record_verify(REPO, ITEM, clone, timeout=60) == 0     # the first run dirtied the log


def test_record_verify_still_refuses_any_other_uncommitted_change(clone, monkeypatch, capsys):
    _factory_like(clone, monkeypatch)
    (clone / "README.md").write_text("changed\n")
    assert git_guard.record_verify(REPO, ITEM, clone, timeout=60) == 2
    assert "uncommitted" in capsys.readouterr().err


def test_record_verify_refuses_a_dirty_repo_when_the_events_log_is_elsewhere(clone, monkeypatch, tmp_path):
    monkeypatch.setenv("FACTORY_EVENTS", str(tmp_path / "elsewhere" / "events.jsonl"))
    (clone / "state").mkdir()
    (clone / "state" / "events.jsonl").write_text("not the real log\n")
    assert git_guard.record_verify(REPO, ITEM, clone, timeout=60) == 2     # only the real log is exempt


def test_an_untracked_events_log_in_the_repo_is_ignored_too(clone, monkeypatch):
    events = clone / "state" / "events.jsonl"
    events.parent.mkdir()
    events.write_text('{"ts": "x"}\n')                    # exists but was never committed
    monkeypatch.setenv("FACTORY_EVENTS", str(events))
    assert git_guard.record_verify(REPO, ITEM, clone, timeout=60) == 0


# ------------------------------------------------------------------ the exemption is exactly one path (review findings)
@pytest.mark.parametrize("target", ["README.md", "state/../README.md", "state", "."])
def test_the_exemption_cannot_be_widened_through_the_events_variable(clone, monkeypatch, target):
    _factory_like(clone, monkeypatch)
    monkeypatch.setenv("FACTORY_EVENTS", str(clone / target))     # a source file, a directory, the repo itself
    (clone / "README.md").write_text("changed\n")
    assert git_guard.record_verify(REPO, ITEM, clone, timeout=60) == 2


def test_glob_characters_in_the_events_variable_exempt_nothing_else(clone, monkeypatch):
    _factory_like(clone, monkeypatch)
    (clone / "state" / "e1.jsonl").write_text("tracked\n")
    git(clone, "add", "-A")
    git(clone, "commit", "-q", "-m", "chore: another file")
    (clone / "state" / "e1.jsonl").write_text("changed\n")
    monkeypatch.setenv("FACTORY_EVENTS", str(clone / "state" / "e[1].jsonl"))   # a pattern, not the real log
    assert git_guard.record_verify(REPO, ITEM, clone, timeout=60) == 2


def test_a_workdir_below_the_top_still_checks_the_whole_repo(clone, monkeypatch):
    _factory_like(clone, monkeypatch)
    (clone / "README.md").write_text("changed\n")                  # outside the workdir
    assert git_guard.record_verify(REPO, ITEM, clone / "state", timeout=60) == 2


def test_a_failing_git_status_is_refused_not_read_as_clean(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FACTORY_EVENTS", str(tmp_path / "events.jsonl"))
    (tmp_path / "plain").mkdir()
    assert git_guard.record_verify(REPO, ITEM, tmp_path / "plain", timeout=60) == 2


# ------------------------------------------------------------------ round 2 review findings
@pytest.mark.parametrize("with_exemption", [False, True])
def test_untracked_files_are_seen_even_if_the_clone_is_configured_to_hide_them(clone, monkeypatch, with_exemption):
    if with_exemption:
        _factory_like(clone, monkeypatch)
    else:
        monkeypatch.setenv("FACTORY_EVENTS", str(clone.parent / "elsewhere" / "events.jsonl"))
    git(clone, "config", "status.showUntrackedFiles", "no")
    (clone / "conftest.py").write_text("# an untracked file that could change what verify does\n")
    assert git_guard.record_verify(REPO, ITEM, clone, timeout=60) == 2


def test_a_directory_as_the_events_log_hides_nothing_inside_it(clone, monkeypatch):
    _factory_like(clone, monkeypatch)
    (clone / "state" / "other.txt").write_text("tracked\n")
    git(clone, "add", "-A")
    git(clone, "commit", "-q", "-m", "chore: other file")
    (clone / "state" / "other.txt").write_text("changed\n")
    monkeypatch.setenv("FACTORY_EVENTS", str(clone / "state"))
    assert git_guard.record_verify(REPO, ITEM, clone, timeout=60) == 2


def test_a_git_status_that_fails_after_rev_parse_worked_is_refused(clone, monkeypatch, capsys):
    real = git_guard.git

    def flaky(workdir, *args):
        if args and args[0] == "status":
            return subprocess.CompletedProcess(args, 128, stdout="", stderr="fatal: boom")
        return real(workdir, *args)

    monkeypatch.setattr(git_guard, "git", flaky)
    assert git_guard.record_verify(REPO, ITEM, clone, timeout=60) == 2
    assert "git status failed" in capsys.readouterr().err


# ================================================================== 010-guard-hardening, slice 1
# Pure path helpers: network and device test, identity helpers, sanitize_path. The helpers do not exist yet, so each
# test first asserts that the helper is present (a missing helper is a missing behaviour, an assertion failure).
SLICE = 4      # the slice whose tests are written; from slice 4 on the tool-cache names must exist (CR5-6)
TOOL_STATE = ("_TOOLS", "_TOOL_ENV", "_TOP")


def _need(name):
    fn = getattr(git_guard, name, None)
    assert fn is not None, f"git_guard.{name} is missing"
    return fn


@pytest.fixture(autouse=True)
def reset_tools(monkeypatch):
    """No cached tool or tool env leaks between tests (SR11-3). raising=False lets this land before the names exist."""
    if SLICE >= 4:
        for name in TOOL_STATE:
            assert hasattr(git_guard, name), f"git_guard.{name} must exist from slice 4"
    monkeypatch.setattr(git_guard, "_TOOLS", {}, raising=False)
    monkeypatch.setattr(git_guard, "_TOOL_ENV", None, raising=False)
    monkeypatch.setattr(git_guard, "_TOP", None, raising=False)


class FsSpy:
    def __init__(self, values):
        self.texts = set()
        for v in values:
            for t in (v, v.strip('"')):
                self.texts.add(t)
                self.texts.add(str(Path(t)))
        self.calls = []

    def note(self, label, *args):
        for a in args:
            try:
                text = os.fspath(a)
            except TypeError:
                continue
            if isinstance(text, str) and text in self.texts:
                self.calls.append((label, text))


@pytest.fixture
def fs_spy(monkeypatch):
    """fs_spy(values): records every file-system call whose argument is one of the values or its Path form."""
    def arm(values):
        spy = FsSpy(values)
        for owner, owner_name, names in ((os, "os", ("stat", "lstat")),
                                         (os.path, "os.path", ("isdir", "isfile", "exists", "lexists", "islink",
                                                               "realpath", "samefile"))):
            for name in names:
                real = getattr(owner, name)

                def wrapper(*a, _real=real, _label=f"{owner_name}.{name}", **k):
                    spy.note(_label, *a[:2])
                    return _real(*a, **k)
                monkeypatch.setattr(owner, name, wrapper)
        for name in ("resolve", "exists", "is_dir", "is_file", "is_symlink", "stat", "lstat"):
            real = getattr(pathlib.Path, name)

            def method(self, *a, _real=real, _label=f"Path.{name}", **k):
                spy.note(_label, str(self))
                return _real(self, *a, **k)
            monkeypatch.setattr(pathlib.Path, name, method)
        return spy
    return arm


def _n(text):
    return os.path.normcase(os.path.normpath(str(text)))


def _dir_link(link, target):
    """A junction on Windows, a symlink elsewhere; skips with a reason when the host refuses to make one."""
    try:
        if sys.platform == "win32":
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        else:
            os.symlink(target, link, target_is_directory=True)
    except (OSError, ImportError, AttributeError) as exc:
        pytest.skip(f"cannot create a directory link on this host: {type(exc).__name__}")
    return link


def _tree(tmp_path):
    work = tmp_path / "work"
    (work / "sub" / "deeper").mkdir(parents=True)
    safe1, safe2 = tmp_path / "bin1", tmp_path / "bin2"
    safe1.mkdir()
    safe2.mkdir()
    return work, safe1, safe2


NET_FORMS = [r"/\host\share\x", r"\/host/share/x", r"\\host\x", "//host/x", r"\??\UNC\host\share", r"\\?\C:\x"]
NET_FORMS_QUOTED = NET_FORMS + ['"' + f + '"' for f in NET_FORMS]


# ------------------------------------------------------------------ plan row 63: network and device test
def test_ac63_tc63_network_test_catches_path_normalised_forms_and_spares_local_ones():
    is_net = _need("is_network_or_device")
    for value in NET_FORMS_QUOTED:
        assert is_net(value) is True, value
    for value in [r"C:\x", "/tmp/x", r"rel\x", "rel/x", "", "."]:
        assert is_net(value) is False, value


@pytest.mark.skipif(sys.platform != "win32", reason="no NT object-namespace prefix on POSIX, Path keeps the slashes")
@pytest.mark.parametrize("value", ["/??/UNC/host/share", r"\??/UNC/host/share"])
def test_ac63_tc63w_normalised_nt_prefix_is_flagged_only_after_path_rendering(value):
    assert _need("_net_form")(value) is False
    assert _need("is_network_or_device")(value) is True


# ------------------------------------------------------------------ plan row 59: mixed separators dropped from env paths
@pytest.mark.parametrize("form", NET_FORMS_QUOTED)
def test_ac59_tc59_mixed_separator_network_forms_are_dropped_from_env_paths(tmp_path, form):
    sanitize = _need("sanitize_path")
    work, safe1, _ = _tree(tmp_path)
    assert sanitize(form, [work]) == []
    assert [_n(x) for x in sanitize(os.pathsep.join([form, str(safe1)]), [work])] == [_n(safe1)]


# ------------------------------------------------------------------ plan row 62: no file-system call before the string test
def test_ac62_tc62a_env_path_network_checks_touch_no_file_system(tmp_path, fs_spy):
    sanitize = _need("sanitize_path")
    work, _, _ = _tree(tmp_path)
    spy = fs_spy(NET_FORMS_QUOTED)
    for form in NET_FORMS_QUOTED:
        assert sanitize(form, [work]) == []
    assert spy.calls == []


# ------------------------------------------------------------------ plan row 18: sanitize_path
def test_ac18_tc18_sanitize_path_drops_unsafe_entries_and_keeps_order(tmp_path):
    sanitize = _need("sanitize_path")
    work, safe1, safe2 = _tree(tmp_path)
    entries = ["", ".", "rel", str(work), str(work / "sub"), '"' + str(safe1) + '"', str(safe2),
               str(safe1) + os.sep, str(work) + os.sep, str(work).upper()]
    if sys.platform == "win32":
        entries.append("C:rel")
    kept = sanitize(os.pathsep.join(entries), [work])
    assert [_n(x) for x in kept] == [_n(safe1), _n(safe2), _n(safe1)]
    assert not any(x.startswith('"') for x in kept)


def test_ac18_tc18b_entry_lexically_under_the_workdir_is_dropped_before_any_file_system_call(tmp_path, fs_spy):
    sanitize = _need("sanitize_path")
    work, _, _ = _tree(tmp_path)
    entry = str(work / "sub" / "deeper")
    spy = fs_spy([entry])
    assert sanitize(entry, [work]) == []
    assert spy.calls == []


LINK_TEXTS = [r"\\?\UNC\host\share", r"\??\UNC\host\share", r"\\?\unc\host\share",
              r"\\?\Volume{00000000-0000-0000-0000-000000000000}" + "\\", r"\??\GLOBALROOT\Device\X"]


def _patch_readlink(monkeypatch, link, text):
    real = os.readlink

    def fake(path, *a, **k):
        if _n(os.fspath(path)) == _n(link):
            return text
        return real(path, *a, **k)
    monkeypatch.setattr(os, "readlink", fake)


@pytest.mark.parametrize("text", LINK_TEXTS)
def test_ac18_tc18b_link_targets_that_are_network_or_device_drop_the_entry_unfollowed(tmp_path, monkeypatch, fs_spy, text):
    sanitize = _need("sanitize_path")
    work, safe1, _ = _tree(tmp_path)
    link = _dir_link(tmp_path / "linked", safe1)
    _patch_readlink(monkeypatch, link, text)
    spy = fs_spy([text])
    assert sanitize(str(link), [work]) == []
    assert spy.calls == []


def test_ac18_tc18b_plain_local_link_target_is_kept(tmp_path, monkeypatch):
    sanitize = _need("sanitize_path")
    work, safe1, _ = _tree(tmp_path)
    link = _dir_link(tmp_path / "linked", safe1)
    _patch_readlink(monkeypatch, link, str(safe1))
    assert [_n(x) for x in sanitize(str(link), [work])] == [_n(link)]


@pytest.mark.skipif(sys.platform != "win32", reason="the NT extended-length drive form exists only on Windows")
def test_ac18_tc18b_extended_length_local_drive_target_is_kept(tmp_path, monkeypatch):
    sanitize = _need("sanitize_path")
    work, safe1, _ = _tree(tmp_path)
    link = _dir_link(tmp_path / "linked", safe1)
    _patch_readlink(monkeypatch, link, "\\\\?\\" + str(safe1))
    assert [_n(x) for x in sanitize(str(link), [work])] == [_n(link)]


def test_ac18_tc18b_a_link_chain_of_more_than_eight_hops_is_dropped(tmp_path, monkeypatch):
    sanitize = _need("sanitize_path")
    work, safe1, _ = _tree(tmp_path)
    link = _dir_link(tmp_path / "linked", safe1)
    _patch_readlink(monkeypatch, link, str(link))          # the link points at itself: it never ends
    assert sanitize(str(link), [work]) == []


@pytest.mark.parametrize("text,expected", [
    (r"\\?\UNC\host\share", None), (r"\??\UNC\host\share", None), (r"\\?\unc\host\share", None),
    (r"\\?\Volume{00000000-0000-0000-0000-000000000000}" + "\\", None), (r"\??\GLOBALROOT\Device\X", None),
    (r"\\.\PhysicalDrive0", None), pytest.param("C:t", None, marks=pytest.mark.skipif(sys.platform != "win32", reason="drive-relative link text is only dropped under Windows path rules; POSIX reads it as relative, see TC-18p")),
    (r"\\?\C:\t", r"C:\t"), (r"\??\C:\t", r"C:\t"), (r"C:\t", r"C:\t"),
])
def test_ac18_tc18b_classify_link_target_reads_the_text_before_any_join(text, expected):
    result = _need("_classify_link_target")(text)
    assert isinstance(result, tuple) and len(result) == 2
    assert result[1] == expected


@pytest.mark.parametrize("text", [r"\t", "t", r"..\t"])
def test_ac18_tc18b_classify_link_target_keeps_root_relative_and_relative_targets_for_joining(text):
    result = _need("_classify_link_target")(text)
    assert isinstance(result, tuple) and len(result) == 2
    assert result[1] is not None


@pytest.mark.skipif(sys.platform != "win32", reason="needs a real NTFS junction")
def test_ac18_tc18j_a_real_junction_to_a_local_folder_is_kept(tmp_path):
    sanitize = _need("sanitize_path")
    work, safe1, _ = _tree(tmp_path)
    junction = _dir_link(tmp_path / "junction", safe1)
    assert [_n(x) for x in sanitize(str(junction), [work])] == [_n(junction)]


def test_ac18_tc18c_an_oserror_in_the_strict_resolve_drops_the_entry(tmp_path, monkeypatch):
    sanitize = _need("sanitize_path")
    work, safe1, safe2 = _tree(tmp_path)
    real = pathlib.Path.resolve

    def resolve(self, strict=False):
        if strict and _n(self) == _n(safe1):
            raise OSError("cannot resolve")
        return real(self, strict=strict)
    monkeypatch.setattr(pathlib.Path, "resolve", resolve)
    kept = sanitize(os.pathsep.join([str(safe1), str(safe2)]), [work])
    assert [_n(x) for x in kept] == [_n(safe2)]


# ------------------------------------------------------------------ plan row 43: network, device and missing entries
@pytest.mark.parametrize("entry", [r"\\server\share\bin", r"\\host\C$\x", r"\\?\C:\x", "//host/x", "MISSING"])
def test_ac43_tc43_network_device_and_missing_entries_are_dropped(tmp_path, entry):
    sanitize = _need("sanitize_path")
    work, safe1, _ = _tree(tmp_path)
    if entry == "MISSING":
        entry = str(tmp_path / "does-not-exist")
    kept = sanitize(os.pathsep.join([entry, str(safe1)]), [work])
    assert [_n(x) for x in kept] == [_n(safe1)]


def test_ac43_tc43b_a_local_looking_entry_that_resolves_to_a_share_is_dropped(tmp_path, monkeypatch):
    sanitize = _need("sanitize_path")
    work, safe1, _ = _tree(tmp_path)
    real = pathlib.Path.resolve

    def resolve(self, strict=False):
        if _n(self) == _n(safe1):
            return Path(r"\\host\share")
        return real(self, strict=strict)
    monkeypatch.setattr(pathlib.Path, "resolve", resolve)
    assert sanitize(str(safe1), [work]) == []


def test_ac43_tc43c_an_unknown_identity_means_unsafe_for_inside_and_outside_for_contained(tmp_path, monkeypatch):
    inside, contained = _need("inside"), _need("contained")
    root, outside = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()

    def boom(*a, **k):
        raise OSError("identity unavailable")
    monkeypatch.setattr(os.path, "samefile", boom)
    assert inside(outside, [root]) is True
    assert contained(outside, root) is False


# ------------------------------------------------------------------ plan row 44: links into the working copy
def _links_into_the_working_copy(tmp_path):
    top = tmp_path / "top"
    work = top / "wd"
    (work / "sub" / "deeper").mkdir(parents=True)
    (top / "other" / "deep").mkdir(parents=True)
    safe = tmp_path / "safe"
    safe.mkdir()
    links = [_dir_link(tmp_path / "to_work", work), _dir_link(tmp_path / "to_sub", work / "sub"),
             _dir_link(tmp_path / "to_top_below", top / "other" / "deep")]
    control = _dir_link(tmp_path / "to_safe", safe)
    return work, top, links, control


@pytest.mark.skipif(sys.platform != "win32", reason="NTFS junction; POSIX is covered by the symlink test")
def test_ac44_tc44a_junction_into_the_working_copy_is_dropped(tmp_path):
    sanitize = _need("sanitize_path")
    work, top, links, control = _links_into_the_working_copy(tmp_path)
    kept = sanitize(os.pathsep.join([*map(str, links), str(control)]), [work, top])
    assert [_n(x) for x in kept] == [_n(control)]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX symlink; Windows is covered by the junction test")
def test_ac44_tc44b_symlink_into_the_working_copy_is_dropped(tmp_path):
    sanitize = _need("sanitize_path")
    work, top, links, control = _links_into_the_working_copy(tmp_path)
    kept = sanitize(os.pathsep.join([*map(str, links), str(control)]), [work, top])
    assert [_n(x) for x in kept] == [_n(control)]


# ------------------------------------------------------------------ plan row 45: subst drive onto the workdir (D4)
def _win_system_dir():
    import ctypes
    buf = ctypes.create_unicode_buffer(260)
    return Path(buf.value) if ctypes.windll.kernel32.GetSystemDirectoryW(buf, 260) else None


def _subst_listing(subst):
    out = subprocess.run([str(subst)], capture_output=True, encoding="utf-8", errors="replace").stdout
    return {line[0].upper(): line.split("=>", 1)[1].strip() for line in out.splitlines() if "=>" in line}


@pytest.mark.skipif(sys.platform != "win32", reason="subst drives exist only on Windows")
def test_ac45_tc45_subst_drive_onto_the_workdir_is_dropped(tmp_path, request):
    sanitize = _need("sanitize_path")
    import ctypes
    work, safe1, _ = _tree(tmp_path)
    system_dir = _win_system_dir()
    subst = system_dir / "subst.exe" if system_dir else None
    if subst is None or not subst.is_file():
        pytest.skip("subst.exe not found in the system directory")
    listing = _subst_listing(subst)
    used = ctypes.windll.kernel32.GetLogicalDrives()
    letter = next((c for c in "ZYXWVUTSRQPONMLKJIHGFEDCBA"
                   if c not in listing and not used & (1 << (ord(c) - 65))), None)
    if letter is None:
        pytest.skip("no free drive letter")
    mine = {"confirmed": False}

    def remove():
        if mine["confirmed"] and _n(_subst_listing(subst).get(letter, "")) == _n(work):
            subprocess.run([str(subst), f"{letter}:", "/d"], capture_output=True)
        mine["confirmed"] = False
    request.addfinalizer(remove)
    try:
        if subprocess.run([str(subst), f"{letter}:", str(work)], capture_output=True).returncode != 0:
            pytest.skip("subst refused to create the mapping")
        if _n(_subst_listing(subst).get(letter, "")) != _n(work):
            pytest.skip("the new subst mapping was not confirmed in the listing; left untouched")
        mine["confirmed"] = True
        entries = [f"{letter}:\\", f"{letter}:\\sub", str(safe1)]
        kept = sanitize(os.pathsep.join(entries), [work])
        assert [_n(x) for x in kept] == [_n(safe1)]
    finally:
        remove()


# ------------------------------------------------------------------ plan row 46: sibling folder with the same prefix
def test_ac46_tc46_sibling_folder_with_the_same_prefix_is_kept(tmp_path):
    sanitize = _need("sanitize_path")
    work, _, _ = _tree(tmp_path)
    sibling1, sibling2 = tmp_path / "work2", tmp_path / "work-x"
    sibling1.mkdir()
    sibling2.mkdir()
    kept = sanitize(os.pathsep.join([str(sibling1), str(work), str(sibling2)]), [work])
    assert [_n(x) for x in kept] == [_n(sibling1), _n(sibling2)]


def test_ac46_tc46_a_file_system_without_file_identity_is_unknown_not_safe(tmp_path, monkeypatch):
    inside, contained = _need("inside"), _need("contained")
    root, outside = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    real = os.stat

    def no_identity(*a, **k):
        r = real(*a, **k)
        fields = list(r)[:10]
        fields[1] = 0
        return os.stat_result(tuple(fields))
    monkeypatch.setattr(os, "stat", no_identity)
    assert inside(outside, [root]) is True
    assert contained(outside, root) is False


# ------------------------------------------------------------------ plan row 47: one normalisation for both sides
@pytest.mark.skipif(sys.platform != "win32", reason="a leading double separator is kept by normpath on POSIX; see TC-47p")
def test_ac47_tc47_norm_equates_quotes_trailing_separators_and_doubled_separators(tmp_path):
    norm = _need("norm")
    folder = tmp_path / "Tools" / "bin"
    folder.mkdir(parents=True)
    plain = norm(str(folder))
    assert norm('"' + str(folder) + os.sep + '"') == plain
    assert norm(str(folder) + os.sep) == plain
    assert norm(str(folder).replace(os.sep, os.sep + os.sep)) == plain


@pytest.mark.skipif(sys.platform != "win32", reason="case and slash folding are Windows path rules")
def test_ac47_tc47_norm_folds_case_and_forward_slashes_on_windows(tmp_path):
    norm = _need("norm")
    folder = tmp_path / "Tools" / "bin"
    assert norm(str(folder).upper()) == norm(str(folder).lower())
    assert norm(str(folder).replace("\\", "/")) == norm(str(folder))


# ================================================================== 010-guard-hardening, slice 2
# UTF-8 wrapper for git, gh and verify. The argv is still the bare tool name and verify still uses a shell; only the
# decoding changes. Fixtures below are the ones slice 2 needs (spy on subprocess.run, fake gh, in-process main).
class RunSpy:
    """Records every subprocess.run call of the guard. A call to gh is answered without starting anything."""

    def __init__(self, real):
        self.real = real
        self.calls = []                    # (argv, kwargs)
        self.gh_path = None                # set by fake_gh; None means gh is not faked
        self.strict = False                # slice 4 on: answer only the expected gh path (CR4-7)

    def __call__(self, argv, *args, **kw):
        self.calls.append((argv, kw))
        first = argv[0] if isinstance(argv, (list, tuple)) and argv else None
        if self.gh_path is not None and first is not None and Path(str(first)).stem.lower() == "gh":
            if self.strict and str(first) != str(self.gh_path):
                pytest.fail(f"an unexpected gh was started: {first}")
            return subprocess.CompletedProcess(argv, 0, stdout="https://example.invalid/pull/1\n", stderr="")
        return self.real(argv, *args, **kw)

    def kind(self, call):
        """git, gh or verify (anything that is not a git or gh argv list)."""
        argv = call[0]
        first = argv[0] if isinstance(argv, (list, tuple)) and argv else None
        stem = Path(str(first)).stem.lower() if first is not None else ""
        return stem if stem in ("git", "gh") else "verify"


@pytest.fixture
def spy_run(monkeypatch):
    spy = RunSpy(subprocess.run)
    monkeypatch.setattr(git_guard.subprocess, "run", spy)
    return spy


@pytest.fixture
def fresh_tools(monkeypatch):
    """Explicit reset of the tool cache inside a test (used again after a chdir or a PATH change)."""
    def reset():
        for name in TOOL_STATE:
            monkeypatch.setattr(git_guard, name, {} if name == "_TOOLS" else None, raising=False)
    return reset


@pytest.fixture
def fake_gh(tmp_path, monkeypatch, spy_run, fresh_tools):
    """A gh file in a folder put first on PATH; the spy answers calls to gh, so the file is never executed."""
    ghbin = tmp_path / "ghbin"
    ghbin.mkdir()
    gh = ghbin / ("gh.exe" if sys.platform == "win32" else "gh")
    gh.write_text("")
    if sys.platform != "win32":
        gh.chmod(0o755)
    monkeypatch.setenv("PATH", str(ghbin) + os.pathsep + os.environ.get("PATH", ""))
    fresh_tools()
    spy_run.gh_path = gh
    return gh


def run_main(monkeypatch, capsys, argv, events, repo=REPO):
    """git_guard.main() in-process with the registry, the event log and emit_event replaced."""
    emitted = []
    monkeypatch.setattr(sys, "argv", ["git_guard.py", *argv])
    monkeypatch.setattr(git_guard, "load_repo", lambda name: repo)
    monkeypatch.setattr(git_guard, "read_events", lambda: events)
    monkeypatch.setattr(git_guard, "registry_integrity", lambda *args: {
        "id": "registry-integrity", "ok": True, "enforced": False, "detail": "matching fixture policy",
    })
    monkeypatch.setattr(git_guard, "emit_event", lambda *a, **k: emitted.append((a, k)))
    code = 0
    try:
        git_guard.main()
    except BaseException as exc:                  # main() ends by raising the interpreter stop; anything that is not an Exception
        if isinstance(exc, Exception) or isinstance(exc, KeyboardInterrupt):
            raise
        code = 0 if getattr(exc, "code", 1) is None else getattr(exc, "code", 1)
    captured = capsys.readouterr()
    return type("MainResult", (), {"code": code, "out": captured.out, "err": captured.err, "emitted": emitted})


CHILD_CHECKS = """
import json, locale, sys
sys.path.insert(0, sys.argv[1])
print(locale.getpreferredencoding(False), flush=True)
import git_guard
from pathlib import Path
repo = json.loads(sys.argv[2])
res = git_guard.run_checks(repo, sys.argv[3], Path(sys.argv[4]), sys.argv[5], runs_dir=Path(sys.argv[6]), events=[],
                           fetch=False)
print(json.dumps({c["id"]: [c["ok"], c["detail"]] for c in res}))
"""


def test_ac6_tc6_non_ascii_subject_under_a_cp1252_locale(clone, tmp_path):
    # 70 characters after the type: within the limit as UTF-8 text, over it if each accented letter became two
    summary = "añade Ánimo " + "x" * 58
    assert len(summary) == 70
    (clone / "a.txt").write_text("x")
    git(clone, "add", "-A")
    msg = tmp_path / "msg.txt"
    msg.write_bytes(f"feat(010-demo): {summary}\n".encode("utf-8"))
    git(clone, "commit", "-q", "-F", str(msg))
    script = tmp_path / "child_checks.py"
    script.write_text(CHILD_CHECKS, encoding="utf-8")
    env = dict(os.environ)
    for name in ("PYTHONUTF8", "PYTHONIOENCODING"):
        env.pop(name, None)
    env.update({"LC_ALL": "C", "LANG": "C", "PYTHONCOERCECLOCALE": "0"})
    proc = subprocess.run([sys.executable, "-X", "utf8=0", str(script), str(Path(git_guard.__file__).parent),
                           json.dumps(REPO), ITEM, str(clone), BRANCH, str(tmp_path / "runs")],
                          env=env, capture_output=True, encoding="utf-8", errors="replace")
    lines = proc.stdout.splitlines()
    if lines and lines[0].lower().replace("-", "") in ("utf8", "utf8mode"):
        pytest.skip("cannot force a non-UTF-8 locale on this host")
    assert proc.returncode == 0 and len(lines) == 2, f"child failed: {proc.stderr[-300:]}"
    result = json.loads(lines[1])
    ok, detail = result["conventional-commits"]
    assert ok is True and detail.startswith("1 commit(s) checked") and "not conventional" not in detail, detail


def test_ac7_tc7_invalid_utf8_in_git_output_is_replaced(clone, tmp_path):
    # git itself converts a bad byte on commit, so the commit object is built from raw bytes (hash-object) and the
    # branch is pointed at it: the stored message really holds the invalid byte 0xff
    (clone / "a.txt").write_text("x")
    git(clone, "add", "-A")
    tree = git(clone, "write-tree")
    parent = git(clone, "rev-parse", "HEAD")
    raw = (f"tree {tree}\nparent {parent}\nauthor t <t@example.com> 1700000000 +0000\n"
           f"committer t <t@example.com> 1700000000 +0000\n\n").encode("ascii") + b"feat(010-demo): bad \xff byte\n"
    made = subprocess.run(["git", "hash-object", "-t", "commit", "-w", "--stdin"], cwd=clone, input=raw,
                          capture_output=True, check=True).stdout.decode("ascii").strip()
    git(clone, "update-ref", f"refs/heads/{BRANCH}", made)
    assert b"\xff" in subprocess.run(["git", "cat-file", "commit", made], cwd=clone, capture_output=True).stdout
    error, result = None, None
    try:
        result = git_guard.git(clone, "log", "-1", "--format=%B")
    except UnicodeDecodeError as exc:
        error = exc
    assert error is None, f"decoding raised: {error}"
    assert isinstance(result.stdout, str), "git output was not decoded (the output reader failed)"
    assert "�" in result.stdout, "the invalid byte must show as the replacement character"


def test_ac8_tc8_verify_output_with_non_ascii_bytes_is_green(clone, monkeypatch, capsys):
    emitted = []
    monkeypatch.setattr(git_guard, "emit_event", lambda *a, **k: emitted.append((a, k)))
    code = "import sys; sys.stdout.buffer.write(bytes([0xC3, 0x81, 0xFF]))"
    repo = dict(REPO, verify=f'"{sys.executable}" -c "{code}"')
    thread_errors = []                            # subprocess decodes in a reader thread: its error is not raised
    monkeypatch.setattr(threading, "excepthook", lambda args: thread_errors.append(args.exc_type.__name__))
    error, status = None, None
    try:
        status = git_guard.record_verify(repo, ITEM, clone, 60)
    except Exception as exc:                      # a decode error in the verify output is the failure under test
        error = exc
    assert error is None, f"record_verify raised {type(error).__name__}"
    assert thread_errors == [], f"the output reader failed: {thread_errors}"
    assert status == 0 and "verify green" in capsys.readouterr().out
    assert [a[6]["result"] for a, _ in emitted] == ["green"]


def test_ac9_tc9a_every_guard_subprocess_decodes_utf8_with_replace(clone, tmp_path, monkeypatch, capsys,
                                                                    spy_run, fake_gh):
    commit(clone, "a.txt", "x")
    events = good_events(clone)
    body = tmp_path / "body.md"
    body.write_text("synthetic body\n", encoding="utf-8")
    spy_run.calls.clear()
    res = run_main(monkeypatch, capsys, ["pr", "--repo", "demo", "--item", ITEM, "--branch", BRANCH,
                                         "--workdir", str(clone), "--title", "feat(010-demo): add thing",
                                         "--body-file", str(body)], events)
    assert res.code == 0, res.err
    status = git_guard.record_verify(REPO, ITEM, clone, 60)
    assert status == 0
    kinds = {spy_run.kind(c) for c in spy_run.calls}
    assert kinds == {"git", "gh", "verify"}, f"calls seen: {sorted(kinds)}"
    bad = [(spy_run.kind(c), c[1].get("encoding"), c[1].get("errors")) for c in spy_run.calls
           if c[1].get("encoding") != "utf-8" or c[1].get("errors") != "replace"]
    assert not bad, f"calls without encoding utf-8 and errors replace: {sorted(set(bad), key=str)}"


# ================================================================== 010-guard-hardening, slice 3
# Verify through the system shell started by absolute path, a cleaned child environment, find_tool for the verify
# tools, fail closed, narrow start errors. git and gh are still started by bare name here (slice 4).
FLAG = "NoDefaultCurrentDirectoryInExePath"
WINDOWS = sys.platform == "win32"
PYPASS = f'"{sys.executable}" -c "pass"'
SHELL_LINE = re.compile(r'^"([^"]+)" /d /c "')


def _record(monkeypatch, work, verify, timeout=60):
    """record_verify with emit_event captured. Returns (status, events, error)."""
    emitted = []
    monkeypatch.setattr(git_guard, "emit_event", lambda *a, **k: emitted.append((a, k)))
    status, error = None, None
    try:
        status = git_guard.record_verify(dict(REPO, verify=verify), ITEM, work, timeout)
    except Exception as exc:                     # the failure under test is an exception leaving record_verify
        error = exc
    return status, emitted, error


def _verify_calls(spy):
    return [c for c in spy.calls if spy.kind(c) == "verify"]


def _shell_token(argv):
    """The program a shell command line starts: the quoted first token on Windows, argv[0] on POSIX."""
    if isinstance(argv, str):
        found = SHELL_LINE.match(argv)
        return found.group(1) if found else None
    return str(argv[0]) if argv else None


def _file(folder, name, text=""):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(text)
    if not WINDOWS:
        path.chmod(0o755)
    return path


def _exe(name):
    return name + (".exe" if WINDOWS else "")


# ------------------------------------------------------------------ plan row 9 (slice 3): the verify child env
def test_ac9_tc9b_verify_child_env_sets_pythonutf8(clone, tmp_path, monkeypatch, spy_run):
    status, emitted, error = _record(monkeypatch, clone, PYPASS)
    assert error is None, f"record_verify raised {type(error).__name__}"
    calls = _verify_calls(spy_run)
    assert len(calls) == 1, f"expected one verify call, saw {len(calls)}"
    env = calls[0][1].get("env")
    assert env is not None, "the verify child was started without an explicit environment"
    assert env.get("PYTHONUTF8") == "1", "the verify child environment must set PYTHONUTF8 to 1"


# ------------------------------------------------------------------ plan row 17: the system shell by absolute path
def test_ac17_tc17_verify_runs_the_system_shell_by_absolute_path(clone, monkeypatch, spy_run):
    status, emitted, error = _record(monkeypatch, clone, PYPASS)
    assert error is None, f"record_verify raised {type(error).__name__}"
    calls = _verify_calls(spy_run)
    assert len(calls) == 1, f"expected one verify call, saw {len(calls)}"
    argv, kw = calls[0]
    token = _shell_token(argv)
    assert token is not None, "the command line must start with the quoted shell path followed by /d /c" if WINDOWS \
        else "the argv must start with the shell path"
    assert Path(token).is_absolute() and Path(token).is_file(), "the shell must be an existing absolute path"
    assert not Path(token).resolve().is_relative_to(clone.resolve()), "the shell must lie outside the working copy"
    assert kw.get("executable") is not None and _n(kw["executable"]) == _n(token), "executable= must be the same shell"
    assert not kw.get("shell"), "shell=True must not be used"
    assert status == 0, "the verify command must still run and be green"


# ------------------------------------------------------------------ plan row 52: the command line shape
@pytest.mark.parametrize("windows", [True, False], ids=["windows-form", "posix-form"])
def test_ac52_tc52_verify_command_line_shape(windows):
    shell = Path("C:/W/System32/cmd.exe")
    verify = 'a && b "c" %X%'
    line = _need("verify_command")(shell, verify, windows)
    if windows:
        assert line == f'"{shell}" /d /c "{verify}"'
    else:
        assert line == [str(shell), "-c", verify]


# ------------------------------------------------------------------ plan row 22c and 56: resolve_shell
def test_ac22_tc22c_resolve_shell_returns_none_when_the_shell_is_missing(tmp_path, monkeypatch):
    resolve_shell = _need("resolve_shell")
    _need("_system_dir")
    _need("POSIX_SHELL")
    empty = tmp_path / "emptysys"
    empty.mkdir()
    monkeypatch.setattr(git_guard, "_system_dir", lambda: empty)
    assert resolve_shell(windows=True) is None
    monkeypatch.setattr(git_guard, "POSIX_SHELL", tmp_path / "no-such-shell")
    assert resolve_shell(windows=False) is None
    present = _file(tmp_path / "withsys", "cmd.exe")
    monkeypatch.setattr(git_guard, "_system_dir", lambda: present.parent)
    found = resolve_shell(windows=True)
    assert found is not None and _n(found) == _n(present), "the control case must resolve to the system folder shell"


def test_ac22_tc22c_resolve_shell_defaults_to_the_host_system_shell():
    found = _need("resolve_shell")()
    assert found is not None and Path(found).is_absolute() and Path(found).is_file()
    assert Path(found).name.lower() == ("cmd.exe" if WINDOWS else "sh")


@pytest.mark.parametrize("exc", [OSError, AttributeError])
def test_ac56_tc56_resolve_shell_failures_give_none(monkeypatch, exc):
    resolve_shell = _need("resolve_shell")
    _need("_system_dir")

    def boom():
        raise exc("synthetic failure")
    monkeypatch.setattr(git_guard, "_system_dir", boom)
    assert resolve_shell(windows=True) is None


# ------------------------------------------------------------------ plan row 22a, 22b: fail closed
@pytest.mark.parametrize("case", ["unresolved", "inside-the-working-copy"])
def test_ac22_tc22a_unresolved_shell_fails_closed(clone, tmp_path, monkeypatch, capsys, spy_run, case):
    _need("resolve_shell")
    if case == "unresolved":
        shell = None
    else:
        shell = _file(clone, "cmd.exe" if WINDOWS else "sh")
        git(clone, "add", "-A")
        git(clone, "commit", "-q", "-m", "chore: add a shell look-alike")
    monkeypatch.setattr(git_guard, "resolve_shell", lambda *a, **k: shell)
    status, emitted, error = _record(monkeypatch, clone, PYPASS)
    err = capsys.readouterr().err
    assert error is None, f"record_verify raised {type(error).__name__}"
    assert status == 2, f"the status must be 2, got {status}"
    assert emitted == [], "no verify event may be recorded"
    assert _verify_calls(spy_run) == [], "no verify child may be started"
    assert len(err.strip().splitlines()) == 1, "one stderr line expected"


def test_ac22_tc22b_empty_sanitized_path_fails_closed(clone, tmp_path, monkeypatch, capsys, spy_run):
    verify_env = _need("verify_env")
    work, _, _ = _tree(tmp_path)
    assert verify_env({"PATH": "." + os.pathsep + str(work)}, [work]) is None
    monkeypatch.setattr(git_guard, "verify_env", lambda *a, **k: None)
    status, emitted, error = _record(monkeypatch, clone, PYPASS)
    err = capsys.readouterr().err
    assert error is None, f"record_verify raised {type(error).__name__}"
    assert status == 2, f"the status must be 2, got {status}"
    assert emitted == [] and _verify_calls(spy_run) == []
    assert len(err.strip().splitlines()) == 1, "one stderr line expected"


# ------------------------------------------------------------------ plan row 19: find_tool and verify_env
def test_ac19_tc19_find_tool_accepts_only_a_file_in_a_kept_folder_outside_the_roots(tmp_path, monkeypatch):
    find_tool = _need("find_tool")
    work, safe1, _ = _tree(tmp_path)
    unkept = tmp_path / "unkept"
    good = _file(safe1, _exe("python"))
    inside_root = _file(work / "sub", _exe("python"))
    stray = _file(unkept, _exe("python"))
    monkeypatch.delenv(FLAG, raising=False)
    seen = []
    answers = {}

    def fake_which(cmd, mode=os.F_OK | os.X_OK, path=None):
        seen.append((path, os.environ.get(FLAG)))
        return answers["value"]
    monkeypatch.setattr(shutil, "which", fake_which)
    answers["value"] = str(good)
    found = find_tool("python", [str(safe1)], [work])
    assert found is not None and _n(found) == _n(good)
    assert seen[-1] == (str(safe1), "1"), "which must search the kept folders only, with the cwd flag set"
    assert os.environ.get(FLAG) is None, "the flag must be restored after the lookup"
    answers["value"] = str(inside_root)
    assert find_tool("python", [str(work / "sub")], [work]) is None, "a result inside a root is refused"
    answers["value"] = str(stray)
    assert find_tool("python", [str(safe1)], [work]) is None, "a result outside every kept folder is refused"
    answers["value"] = _exe("python")
    assert find_tool("python", [str(safe1)], [work]) is None, "a relative result is refused"
    answers["value"] = None
    assert find_tool("python", [str(safe1)], [work]) is None


def _fake_which_table(monkeypatch, table):
    monkeypatch.setattr(shutil, "which", lambda cmd, mode=os.F_OK | os.X_OK, path=None: table.get(cmd))


def test_ac19_tc19_verify_env_puts_tool_dirs_first_and_sets_flags(tmp_path, monkeypatch):
    verify_env = _need("verify_env")
    work, _, _ = _tree(tmp_path)
    other, pyd, psd, unkept = (tmp_path / n for n in ("other", "pyd", "psd", "unkept"))
    py = _file(pyd, _exe("python"))
    ps = _file(psd, _exe("powershell"))
    stray = _file(unkept, _exe("pwsh"))
    other.mkdir()
    base = {"PATH": os.pathsep.join([str(other), str(pyd), str(psd)]), "KEEP_ME": "x"}
    before = dict(base)
    _fake_which_table(monkeypatch, {"python": str(py), "powershell": str(ps), "pwsh": str(stray)})
    env = verify_env(base, [work])
    assert env is not None
    assert [_n(x) for x in env["PATH"].split(os.pathsep)] == [_n(pyd), _n(psd), _n(other)]
    assert env[FLAG.upper() if WINDOWS else FLAG] == "1" and env["PYTHONUTF8"] == "1"
    assert env["KEEP_ME"] == "x" and base == before, "other variables are kept and the input is not changed"
    _fake_which_table(monkeypatch, {"python": str(py), "powershell": str(ps)})
    env = verify_env(base, [work])
    assert [_n(x) for x in env["PATH"].split(os.pathsep)] == [_n(pyd), _n(psd), _n(other)], "no pwsh is fine"


def test_ac19_tc19_record_verify_hands_the_cleaned_env_to_the_child(clone, tmp_path, monkeypatch, spy_run):
    monkeypatch.delenv(FLAG, raising=False)
    monkeypatch.setenv("PATH", os.pathsep.join([".", str(clone), os.environ["PATH"]]))
    status, emitted, error = _record(monkeypatch, clone, PYPASS)
    assert error is None, f"record_verify raised {type(error).__name__}"
    calls = _verify_calls(spy_run)
    assert len(calls) == 1
    env = calls[0][1].get("env")
    assert env is not None, "the verify child was started without an explicit environment"
    entries = [_n(x) for x in env["PATH"].split(os.pathsep)]
    assert "." not in entries and _n(clone) not in entries, "the working copy and . must not be searched"
    assert env.get(FLAG.upper() if WINDOWS else FLAG) == "1"


# ------------------------------------------------------------------ plan row 54: PYTHONPATH and PSModulePath
def test_ac54_tc54_pythonpath_and_psmodulepath_are_cleaned_like_path(tmp_path):
    verify_env = _need("verify_env")
    work, safe1, safe2 = _tree(tmp_path)
    keys = ("Path", "PythonPath", "PSModulePath") if WINDOWS else ("PATH", "PYTHONPATH", "PSModulePath")
    upper = (lambda k: k.upper()) if WINDOWS else (lambda k: k)
    unsafe = ["", ".", "rel", str(work), str(work / "sub"), r"\\host\share"]
    base = {keys[0]: str(safe1),
            keys[1]: os.pathsep.join([str(safe2), *unsafe, str(safe1)]),
            keys[2]: os.pathsep.join([*unsafe, str(safe2)])}
    env = verify_env(base, [work])
    assert env is not None
    assert [_n(x) for x in env[upper("PYTHONPATH")].split(os.pathsep)] == [_n(safe2), _n(safe1)]
    assert [_n(x) for x in env[upper(keys[2])].split(os.pathsep)] == [_n(safe2)]
    only_unsafe = {keys[0]: str(safe1), keys[1]: os.pathsep.join(unsafe), keys[2]: os.pathsep.join(unsafe)}
    env = verify_env(only_unsafe, [work])
    assert env is not None
    assert upper("PYTHONPATH") not in env and upper(keys[2]) not in env, "an all-unsafe value becomes unset"
    unset = verify_env({keys[0]: str(safe1)}, [work])
    assert unset is not None
    assert upper("PYTHONPATH") not in unset and upper(keys[2]) not in unset, "an unset value stays unset"


# ------------------------------------------------------------------ plan row 55: shell start errors
@pytest.mark.parametrize("exc", [FileNotFoundError, PermissionError, ValueError])
def test_ac55_tc55_shell_start_errors_stop_with_status_2_and_others_propagate(clone, monkeypatch, capsys, exc):
    real = git_guard.run_tool

    def start(argv, cwd, **kw):
        if kw.get("executable"):                 # only the verify shell is started with executable=
            raise exc("synthetic start failure")
        return real(argv, cwd, **kw)
    monkeypatch.setattr(git_guard, "run_tool", start)
    if exc is ValueError:
        with pytest.raises(ValueError):
            _record_raw(monkeypatch, clone)
        return
    status, emitted, error = _record(monkeypatch, clone, PYPASS)
    err = capsys.readouterr().err
    assert error is None, f"record_verify raised {type(error).__name__}"
    assert status == 2, f"the status must be 2, got {status}"
    assert emitted == [], "no verify event may be recorded"
    assert err.strip().splitlines() == ["verify refused: the system shell could not be started"]


def _record_raw(monkeypatch, work):
    monkeypatch.setattr(git_guard, "emit_event", lambda *a, **k: None)
    return git_guard.record_verify(dict(REPO, verify=PYPASS), ITEM, work, 60)


# ------------------------------------------------------------------ plan row 20: planted Windows tools do not run
@pytest.mark.skipif(sys.platform != "win32", reason="needs cmd.exe current-directory lookup")
def test_ac20_tc20_planted_windows_tools_do_not_run(clone, tmp_path, monkeypatch):
    marker = tmp_path / "marker.txt"
    body = f'@echo ran>> "{marker}"\r\n'
    for name in ("python.bat", "python.cmd", "powershell.bat", "powershell.cmd"):
        (clone / name).write_text(body)
    git(clone, "add", "-A")
    git(clone, "commit", "-q", "-m", "chore: add look-alike tools")
    monkeypatch.delenv(FLAG, raising=False)       # the host may set it; the guard has to set it itself
    interpreter = str(Path(sys.executable).parent)
    monkeypatch.setenv("PATH", os.pathsep.join([interpreter, ".", str(clone), os.environ["PATH"]]))
    verify = 'python -c "pass" && powershell -NoProfile -Command "$null"'
    status, emitted, error = _record(monkeypatch, clone, verify)
    assert error is None, f"record_verify raised {type(error).__name__}"
    assert not marker.exists(), "a look-alike tool in the working copy was started"
    assert status == 0, f"the real tools must run and verify must be green, got {status}"


# ------------------------------------------------------------------ plan row 21: planted POSIX python does not run
@pytest.mark.skipif(sys.platform == "win32", reason="POSIX exec lookup; Windows is covered by the cmd.exe test")
def test_ac21_tc21_planted_posix_python_does_not_run(clone, tmp_path, monkeypatch):
    marker = tmp_path / "marker.txt"
    bindir = tmp_path / "realbin"
    bindir.mkdir()
    os.symlink(sys.executable, bindir / "python")
    _file(clone, "python", f"#!/bin/sh\necho ran >> '{marker}'\n")
    git(clone, "add", "-A")
    git(clone, "commit", "-q", "-m", "chore: add a look-alike tool")
    monkeypatch.setenv("PATH", os.pathsep.join([str(clone), ".", str(bindir), os.environ["PATH"]]))
    status, emitted, error = _record(monkeypatch, clone, 'python -c "pass"')
    assert error is None, f"record_verify raised {type(error).__name__}"
    assert not marker.exists(), "a look-alike tool in the working copy was started"
    assert status == 0, f"the real tool must run and verify must be green, got {status}"


# ------------------------------------------------------------------ plan row 23: result semantics (characterization)
@pytest.mark.parametrize("script,limit,result,code", [
    ("pass\n", 60, "green", 0),
    ("1 / 0\n", 60, "red", 1),
    ("import time\ntime.sleep(3)\n", 1, "timeout", 1),
], ids=["green", "red", "slow"])
def test_ac23_tc23_verify_results_keep_their_meaning_and_event_fields(clone, tmp_path, monkeypatch, script, limit,
                                                                      result, code):
    path = tmp_path / "check.py"
    path.write_text(script)
    verify = f'"{sys.executable}" "{path}"'
    status, emitted, error = _record(monkeypatch, clone, verify, limit)
    assert error is None, f"record_verify raised {type(error).__name__}"
    assert status == code
    assert len(emitted) == 1
    args, _ = emitted[0]
    data = args[6]
    assert sorted(data) == ["command", "head", "kind", "result"], f"event data keys: {sorted(data)}"
    assert data["kind"] == "verify" and data["result"] == result and data["command"] == verify
    assert data["head"] == git(clone, "rev-parse", "HEAD")


# ------------------------------------------------------------------ plan row 24: && order (characterization)
@pytest.mark.parametrize("first_fails", [False, True], ids=["both-run", "stops-on-failure"])
def test_ac24_tc24_and_chain_runs_in_order_and_stops_on_failure(clone, tmp_path, monkeypatch, first_fails):
    log = tmp_path / "order.txt"
    first, second = tmp_path / "first.py", tmp_path / "second.py"
    first.write_text(f"open({str(log)!r}, 'a').write('a')\n" + ("1 / 0\n" if first_fails else ""))
    second.write_text(f"open({str(log)!r}, 'a').write('b')\n")
    verify = f'"{sys.executable}" "{first}" && "{sys.executable}" "{second}"'
    status, emitted, error = _record(monkeypatch, clone, verify)
    assert error is None, f"record_verify raised {type(error).__name__}"
    assert log.read_text() == ("a" if first_fails else "ab")
    assert status == (1 if first_fails else 0)


# ================================================================== 010-guard-hardening, slice 4
# git and gh are resolved once per run through find_tool (exe_only and windows), revalidated on every cache hit,
# started by absolute path with the cleaned tool env, and a refusal ends the run with status 2 and no event.
# The slice-1 fixture reset_tools keeps SLICE at 1 here: switching its attribute check on would turn every existing
# test red before the code exists, so the names are asserted by a dedicated test below (TC-41).
import ast
import inspect

TOOLS_REFUSAL = "refused: {} not found as an allowed executable outside the guard cwd, the working copy and its git folders"


class _GhText:
    """Stands in for the expected gh path in the spy: the spy only ever calls str() on it."""

    def __init__(self, text):
        self.text = text

    def __str__(self):
        return self.text


@pytest.fixture
def fake_gh_strict(fake_gh, spy_run, monkeypatch):
    """fake_gh(strict=True): the spy answers only the expected ghbin path and fails the test on any other gh."""
    with monkeypatch.context() as scope:
        scope.setenv(FLAG, "1")
        found = shutil.which("gh", path=str(fake_gh.parent))
    spy_run.gh_path = _GhText(found or str(fake_gh))
    spy_run.strict = True
    return fake_gh


def _try(fn, *args, **kw):
    """(value, error): an exception becomes data, so a missing behaviour is reported as an assertion."""
    try:
        return fn(*args, **kw), None
    except Exception as exc:
        return None, exc


def _try_main(monkeypatch, capsys, argv, events):
    return _try(run_main, monkeypatch, capsys, argv, events)


def _args(action, work, tmp_path):
    argv = [action, "--repo", "demo", "--item", ITEM, "--workdir", str(work)]
    if action != "record-verify":
        argv += ["--branch", BRANCH]
    if action == "pr":
        body = tmp_path / "body.md"
        body.write_text("synthetic body\n", encoding="utf-8")
        argv += ["--title", "feat(010-demo): add thing", "--body-file", str(body)]
    return argv


def _git_calls(spy):
    return [c for c in spy.calls if spy.kind(c) == "git"]


def _env_value(env, key):
    for name, value in env.items():
        if name == key or (WINDOWS and name.upper() == key.upper()):
            return value
    return None


def _plant(folder, name, marker):
    """Look-alike tools that write a marker if they ever run: .bat and .cmd plus a text .exe on Windows, a script
    on POSIX."""
    folder.mkdir(parents=True, exist_ok=True)
    if WINDOWS:
        for suffix in (".bat", ".cmd"):
            (folder / (name + suffix)).write_text(f'@echo ran>> "{marker}"\r\n')
        (folder / (name + ".exe")).write_text("this is not a program")
    else:
        _file(folder, name, f"#!/bin/sh\necho ran >> '{marker}'\n")


def _original_tool(name, monkeypatch):
    """The tool the guard should pick: which() on the original PATH, with the current-directory lookup switched off."""
    with monkeypatch.context() as scope:
        scope.setenv(FLAG, "1")
        found = shutil.which(name)
    assert found, f"this host has no {name} on PATH"
    return found


def _cleaned(path_text, work, top):
    """What the guard has to hand its children as PATH: the cleaned list, as normalised entries."""
    roots = [*git_guard.roots_for(work), top]
    return [_n(x) for x in git_guard.sanitize_path(path_text, roots)]


def _which_table(monkeypatch, table, asked=None):
    """shutil.which answers from the table for the names in it and is the real one for every other name."""
    real = shutil.which

    def which(cmd, *a, **k):
        if asked is not None:
            asked.append(cmd)
        return table[cmd] if cmd in table else real(cmd, *a, **k)
    monkeypatch.setattr(shutil, "which", which)


# ------------------------------------------------------------------ plan row 41: the cache names exist (CR5-6)
def test_ac41_tc41_the_tool_cache_names_and_helpers_exist():
    for name in ("_TOOLS", "_TOOL_ENV", "_TOP", "ToolError", "resolve_tools", "tool_path", "tool_env"):
        assert hasattr(git_guard, name), f"git_guard.{name} must exist from slice 4"
    assert issubclass(git_guard.ToolError, RuntimeError)
    assert "exe_only" in inspect.signature(git_guard.find_tool).parameters
    assert "windows" in inspect.signature(git_guard.find_tool).parameters


# ------------------------------------------------------------------ plan row 64 and 65: the suffix rule
@pytest.mark.parametrize("name", ["git.cmd", "git.bat", "gh.cmd", "gh.bat"])
def test_ac64_tc64_non_exe_git_or_gh_is_refused_on_windows(tmp_path, monkeypatch, name):
    find_tool = _need("find_tool")
    work, safe1, _ = _tree(tmp_path)
    tool = name.split(".")[0]
    file = _file(safe1, name)
    monkeypatch.setattr(shutil, "which", lambda cmd, mode=os.F_OK | os.X_OK, path=None: str(file))
    found, error = _try(find_tool, tool, [str(safe1)], [work], exe_only=True, windows=True)
    assert error is None, f"find_tool raised {type(error).__name__}: {error}"
    assert found is None, f"{name} must be refused under the Windows rule"
    control, error = _try(find_tool, tool, [str(safe1)], [work], exe_only=False, windows=True)
    assert error is None, f"find_tool raised {type(error).__name__}: {error}"
    assert control is not None and _n(control) == _n(file), "without exe_only the same file is accepted"


@pytest.mark.skipif(sys.platform != "win32", reason="run_main uses the host os.name for the suffix rule")
@pytest.mark.parametrize("name", ["git.cmd", "git.bat", "gh.cmd", "gh.bat"])
def test_ac64_tc64m_main_stops_with_status_2_for_a_non_exe_tool(clone, tmp_path, monkeypatch, capsys, spy_run, name):
    tool = name.split(".")[0]
    action = "pr" if tool == "gh" else "check"
    commit(clone, "a.txt", "x")
    events = good_events(clone)
    kept = tmp_path / "kept"
    file = _file(kept, name)
    monkeypatch.setenv("PATH", str(kept) + os.pathsep + os.environ["PATH"])
    _which_table(monkeypatch, {tool: str(file)})
    spy_run.gh_path = Path("gh-placeholder")        # keeps a real gh from ever running if the guard does not refuse
    spy_run.calls.clear()
    res, error = _try_main(monkeypatch, capsys, _args(action, clone, tmp_path), events)
    assert error is None, f"main raised {type(error).__name__}: {error}"
    assert res.code == 2, f"status {res.code}, stderr: {res.err.strip()[:200]}"
    assert res.emitted == [], "a refusal before the action records no event"
    assert res.err.strip().splitlines() == [TOOLS_REFUSAL.format(tool)]


def test_ac65_tc65_exe_suffix_is_case_insensitive_and_posix_has_no_rule(tmp_path, monkeypatch):
    find_tool = _need("find_tool")
    work, safe1, _ = _tree(tmp_path)
    for name, tool in (("git.EXE", "git"), ("gh.Exe", "gh")):
        file = _file(safe1, name)
        monkeypatch.setattr(shutil, "which", lambda cmd, mode=os.F_OK | os.X_OK, path=None, _f=file: str(_f))
        found, error = _try(find_tool, tool, [str(safe1)], [work], exe_only=True, windows=True)
        assert error is None, f"find_tool raised {type(error).__name__}: {error}"
        assert found is not None and _n(found) == _n(file), f"{name} is accepted under the Windows rule"
    plain = _file(safe1, "git")
    monkeypatch.setattr(shutil, "which", lambda cmd, mode=os.F_OK | os.X_OK, path=None: str(plain))
    found, error = _try(find_tool, "git", [str(safe1)], [work], exe_only=True, windows=False)
    assert error is None, f"find_tool raised {type(error).__name__}: {error}"
    assert found is not None and _n(found) == _n(plain), "POSIX has no suffix rule"


# ------------------------------------------------------------------ plan row 42: no bare tool name
def test_ac42_tc42_no_bare_tool_name_is_started():
    tree = ast.parse(Path(git_guard.__file__).read_text(encoding="utf-8"))
    runs = set()
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef):
            for node in ast.walk(fn):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "run"
                        and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess"):
                    runs.add((fn.name, node.lineno))
    assert {name for name, _ in runs} == {"run_tool"} and len(runs) == 1, f"subprocess.run calls: {sorted(runs)}"
    bare = [node.lineno for node in ast.walk(tree) if isinstance(node, ast.List) and node.elts
            and isinstance(node.elts[0], ast.Constant) and node.elts[0].value in ("git", "gh")]
    assert bare == [], f"argv lists that start with a bare tool name at lines {bare}"


# ------------------------------------------------------------------ plan row 39: a missing tool
@pytest.mark.parametrize("action", ["check", "push", "pr", "record-verify"])
def test_ac39_tc39a_missing_git_stops_with_status_2_for_every_action(clone, tmp_path, monkeypatch, capsys, spy_run,
                                                                      action):
    commit(clone, "a.txt", "x")
    events = good_events(clone)
    monkeypatch.setattr(shutil, "which", lambda cmd, *a, **k: None)
    spy_run.gh_path = Path("gh-placeholder")
    res, error = _try_main(monkeypatch, capsys, _args(action, clone, tmp_path), events)
    assert error is None, f"main raised {type(error).__name__}: {error}"
    assert res.code == 2, f"status {res.code}"
    assert res.emitted == [], "a refusal before the action records no event"
    assert res.err.strip().splitlines() == [TOOLS_REFUSAL.format("git")]


def test_ac39_tc39b_missing_gh_only_blocks_pr(clone, tmp_path, monkeypatch, capsys, spy_run, fresh_tools):
    commit(clone, "a.txt", "x")
    events = good_events(clone)
    asked = []
    _which_table(monkeypatch, {"gh": None}, asked)
    spy_run.gh_path = Path("gh-placeholder")
    for action in ("check", "push", "record-verify"):
        fresh_tools()
        res, error = _try_main(monkeypatch, capsys, _args(action, clone, tmp_path), events)
        assert error is None, f"{action}: main raised {type(error).__name__}: {error}"
        assert res.code == 0, f"{action} must not depend on gh, status {res.code}: {res.err.strip()[:200]}"
    assert "gh" not in asked, "check, push and record-verify never look gh up"
    fresh_tools()
    res, error = _try_main(monkeypatch, capsys, _args("pr", clone, tmp_path), events)
    assert error is None, f"pr: main raised {type(error).__name__}: {error}"
    assert res.code == 2, f"pr without gh must stop with status 2, got {res.code}"
    assert res.emitted == []
    assert res.err.strip().splitlines() == [TOOLS_REFUSAL.format("gh")]


# ------------------------------------------------------------------ plan row 40: where a tool may live
@pytest.mark.parametrize("where", ["guard-cwd", "workdir", "git-top", "unkept-folder", "resolves-to-a-share"])
def test_ac40_tc40_tool_inside_cwd_workdir_or_top_or_unkept_folder_is_refused(clone, tmp_path, monkeypatch, capsys,
                                                                               spy_run, where):
    find_tool = _need("find_tool")
    guard = tmp_path / "guardcwd"
    guard.mkdir()
    work = clone / "sub"
    work.mkdir()
    folder = {"guard-cwd": guard, "workdir": work, "git-top": clone, "unkept-folder": tmp_path / "unkept",
              "resolves-to-a-share": tmp_path / "kept"}[where]
    target = _file(folder, _exe("git"))
    events = good_events(clone)
    monkeypatch.chdir(guard)
    kept = tmp_path / "bin1"
    kept_text = [str(folder)] if where != "unkept-folder" else [str(kept)]
    path_head = [] if where == "unkept-folder" else [str(folder)]
    monkeypatch.setenv("PATH", os.pathsep.join([*path_head, os.environ["PATH"]]))
    if where == "resolves-to-a-share":
        real_resolve = pathlib.Path.resolve

        def resolve(self, *a, **k):
            return Path(r"\\host\share\git.exe") if _n(self) == _n(target) else real_resolve(self, *a, **k)
        monkeypatch.setattr(pathlib.Path, "resolve", resolve)
    _which_table(monkeypatch, {"git": str(target)})
    found, error = _try(find_tool, "git", kept_text, [Path.cwd(), work, clone], exe_only=True)
    assert error is None, f"find_tool raised {type(error).__name__}: {error}"
    assert found is None, f"a git in the {where} location must be refused"
    spy_run.calls.clear()
    res, error = _try_main(monkeypatch, capsys, _args("check", work, tmp_path), events)
    assert error is None, f"main raised {type(error).__name__}: {error}"
    assert res.code == 2, f"status {res.code}"
    assert res.emitted == [], "a refusal before the action records no event"
    assert res.err.strip().splitlines() == [TOOLS_REFUSAL.format("git")]
    assert _git_calls(spy_run) == [], "no git child may be started"


def test_ac40_tc40t_git_planted_in_the_git_top_is_never_started(clone, tmp_path, monkeypatch, capsys, spy_run,
                                                                fresh_tools):
    marker = tmp_path / "marker.txt"
    expected = _original_tool("git", monkeypatch)
    work = clone / "sub"
    commit(clone, "sub/keep.txt", "x")
    _plant(clone, "git", marker)
    git(clone, "add", "-A")
    git(clone, "commit", "-q", "-m", "chore: plant look-alike tools at the top")
    events = good_events(clone)
    monkeypatch.setenv("PATH", os.pathsep.join([str(clone), os.environ["PATH"]]))
    fresh_tools()
    spy_run.calls.clear()
    res, error = _try_main(monkeypatch, capsys, _args("check", work, tmp_path), events)
    assert error is None, f"main raised {type(error).__name__}: {error}"
    assert res.code == 0, f"status {res.code}: {res.err.strip()[:200]}"
    calls = _git_calls(spy_run)
    assert calls, "no git call was recorded"
    first = str(calls[0][0][0])
    assert _n(first) == _n(expected), f"the first git call already used {first}, not the real git"
    wrong = sorted({str(c[0][0]) for c in calls if _n(c[0][0]) != _n(expected)})
    assert not wrong, f"git started from {wrong}"
    assert not marker.exists(), "a look-alike git in the git top was started"


# ------------------------------------------------------------------ plan row 37: planted git in cwd and workdir
def _planted_git_case(clone, tmp_path, monkeypatch, capsys, spy_run, fresh_tools):
    marker = tmp_path / "marker.txt"
    guard = tmp_path / "guardcwd"
    guard.mkdir()
    expected = _original_tool("git", monkeypatch)
    for folder in (guard, clone):
        _plant(folder, "git", marker)
    git(clone, "add", "-A")
    git(clone, "commit", "-q", "-m", "chore: plant look-alike tools")
    events = good_events(clone)
    monkeypatch.chdir(guard)
    monkeypatch.setenv("PATH", os.pathsep.join([".", str(clone), os.environ["PATH"]]))
    fresh_tools()
    spy_run.calls.clear()
    for action in ("check", "record-verify"):
        res, error = _try_main(monkeypatch, capsys, _args(action, clone, tmp_path), events)
        assert error is None, f"{action}: main raised {type(error).__name__}: {error}"
        assert res.code == 0, f"{action}: status {res.code}: {res.err.strip()[:200]}"
    calls = _git_calls(spy_run)
    assert calls, "no git call was recorded"
    wrong = sorted({str(c[0][0]) for c in calls if _n(c[0][0]) != _n(expected)})
    assert not wrong, f"git started from {wrong}, expected only {expected}"
    return marker


@pytest.mark.skipif(sys.platform != "win32", reason="needs the Windows rules for .bat, .cmd and a text .exe")
def test_ac37_tc37a_planted_git_in_cwd_and_workdir_is_never_started(clone, tmp_path, monkeypatch, capsys, spy_run,
                                                                    fresh_tools):
    marker = _planted_git_case(clone, tmp_path, monkeypatch, capsys, spy_run, fresh_tools)
    assert not marker.exists(), "a look-alike git was started"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX exec lookup; Windows is covered by the .bat and .exe test")
def test_ac37_tc37b_planted_git_in_cwd_and_workdir_is_never_started(clone, tmp_path, monkeypatch, capsys, spy_run,
                                                                    fresh_tools):
    marker = _planted_git_case(clone, tmp_path, monkeypatch, capsys, spy_run, fresh_tools)
    assert not marker.exists(), "a look-alike git was started"


def test_ac37_tc37c_git_children_get_the_cleaned_path_and_the_cwd_flag(clone, tmp_path, monkeypatch, capsys, spy_run,
                                                                       fresh_tools):
    guard = tmp_path / "guardcwd"
    guard.mkdir()
    commit(clone, "sub/keep.txt", "x")
    work = clone / "sub"
    events = good_events(clone)
    monkeypatch.chdir(guard)
    path_text = os.pathsep.join([".", str(clone), str(guard), os.environ["PATH"]])
    monkeypatch.setenv("PATH", path_text)
    fresh_tools()
    spy_run.calls.clear()
    res, error = _try_main(monkeypatch, capsys, _args("check", work, tmp_path), events)
    assert error is None, f"main raised {type(error).__name__}: {error}"
    assert res.code == 0, f"status {res.code}: {res.err.strip()[:200]}"
    calls = _git_calls(spy_run)
    assert calls, "no git call was recorded"
    expected = _cleaned(path_text, work, clone)
    assert expected, "the cleaned PATH is empty on this host"
    for argv, kw in calls:
        env = kw.get("env")
        assert env is not None, f"git {argv[1:3]} was started with the inherited environment"
        entries = [_n(x) for x in _env_value(env, "PATH").split(os.pathsep)]
        assert entries == expected, "the git child PATH must be the cleaned list (no cwd, working copy or top)"
        assert not {".", _n(clone), _n(guard), _n(work)} & set(entries)
        assert _env_value(env, FLAG) == "1", "the cwd lookup flag must be set for git"


def test_ac37_tc37d_a_cached_env_is_never_reused_for_another_clone(clone, tmp_path, monkeypatch, spy_run,
                                                                   fresh_tools):
    other = tmp_path / "other"
    other.mkdir()
    subprocess.run(["git", "init", "-q", str(other)], check=True, capture_output=True)
    path_text = os.pathsep.join([str(clone), str(other), os.environ["PATH"]])
    monkeypatch.setenv("PATH", path_text)
    fresh_tools()
    spy_run.calls.clear()
    _, error = _try(git_guard.git, clone, "rev-parse", "--show-toplevel")
    assert error is None, f"git for the first clone raised {type(error).__name__}: {error}"
    first = _git_calls(spy_run)
    spy_run.calls.clear()
    _, error = _try(git_guard.git, other, "rev-parse", "--show-toplevel")
    assert error is None, f"git for the second clone raised {type(error).__name__}: {error}"
    second = _git_calls(spy_run)
    assert first and second, "git calls were not recorded"
    env_a, env_b = first[-1][1].get("env"), second[-1][1].get("env")
    assert env_a is not None and env_b is not None, "git was started with the inherited environment"
    path_a = [_n(x) for x in _env_value(env_a, "PATH").split(os.pathsep)]
    path_b = [_n(x) for x in _env_value(env_b, "PATH").split(os.pathsep)]
    assert _n(clone) not in path_a and _n(other) in path_a, "the env for A is built for A"
    assert _n(other) not in path_b and _n(clone) in path_b, "the env for B was rebuilt for B, not reused from A"
    cached = getattr(git_guard, "_TOOL_ENV", None)
    assert isinstance(cached, tuple) and _n(other) in {_n(r) for r in cached[0]}, "the cache key must hold B's roots"


# ------------------------------------------------------------------ plan row 38: gh from a kept PATH entry
def test_ac38_tc38_gh_is_started_from_a_kept_path_entry(clone, tmp_path, monkeypatch, capsys, spy_run,
                                                        fake_gh_strict, fresh_tools):
    marker = tmp_path / "marker.txt"
    guard = tmp_path / "guardcwd"
    guard.mkdir()
    for folder in (guard, clone):
        _plant(folder, "gh", marker)
    commit(clone, "a.txt", "x")
    events = good_events(clone)
    monkeypatch.chdir(guard)
    path_text = os.pathsep.join([".", str(clone), os.environ["PATH"]])
    monkeypatch.setenv("PATH", path_text)
    fresh_tools()
    spy_run.calls.clear()
    res, error = _try_main(monkeypatch, capsys, _args("pr", clone, tmp_path), events)
    assert error is None, f"main raised {type(error).__name__}: {error}"
    assert res.code == 0, f"status {res.code}: {res.err.strip()[:200]}"
    calls = [c for c in spy_run.calls if spy_run.kind(c) == "gh"]
    assert len(calls) == 1, f"{len(calls)} gh calls"
    argv, kw = calls[0]
    assert _n(argv[0]) == _n(fake_gh_strict), f"gh was started from {argv[0]}"
    assert not marker.exists(), "a look-alike gh was started"
    env = kw.get("env")
    assert env is not None, "gh was started with the inherited environment"
    entries = [_n(x) for x in _env_value(env, "PATH").split(os.pathsep)]
    assert entries == _cleaned(path_text, clone, clone), "the gh child PATH must be the cleaned list"
    assert _env_value(env, FLAG) == "1"


# ------------------------------------------------------------------ plan row 41: resolve once, revalidate each hit
def test_ac41_tc41_git_is_resolved_once_revalidated_on_every_hit_and_keeps_its_signature(
        clone, tmp_path, monkeypatch, capsys, spy_run, fresh_tools):
    params = list(inspect.signature(git_guard.git).parameters.values())
    assert [p.name for p in params] == ["workdir", "args"] and params[1].kind is inspect.Parameter.VAR_POSITIONAL
    tool_error = _need("ToolError")
    assert issubclass(tool_error, RuntimeError)
    commit(clone, "a.txt", "x")
    events = good_events(clone)
    asked = []
    _which_table(monkeypatch, {}, asked)
    fresh_tools()
    spy_run.calls.clear()
    result, error = _try(checks, clone, tmp_path, events=events)
    assert error is None, f"run_checks raised {type(error).__name__}: {error}"
    assert result and asked.count("git") == 1, f"git was looked up {asked.count('git')} times in one run"
    assert "git" in git_guard._TOOLS, "the resolved git must be cached"
    cached = git_guard._TOOLS["git"][0]
    before = len(spy_run.calls)
    with pytest.raises(tool_error):
        git_guard.git(Path(cached).parent, "--version")
    assert len(spy_run.calls) == before, "no child may be started for a workdir that holds the cached git"
    res, error = _try_main(monkeypatch, capsys, _args("check", clone, tmp_path), events)
    assert error is None, f"main raised {type(error).__name__}: {error}"
    assert asked.count("git") == 2, "a new run must clear the cache and look git up again"


def test_ac41_tc41_a_lazy_toolerror_in_an_action_stops_with_status_2_and_no_event(clone, tmp_path, monkeypatch,
                                                                                  capsys):
    tool_error = _need("ToolError")
    real = _need("tool_path")
    commit(clone, "a.txt", "x")
    events = good_events(clone)
    count = []

    def flaky(name, workdir):
        count.append(name)
        if len(count) > 3:
            raise tool_error(name)
        return real(name, workdir)
    monkeypatch.setattr(git_guard, "tool_path", flaky)
    res, error = _try_main(monkeypatch, capsys, _args("check", clone, tmp_path), events)
    assert error is None, f"main raised {type(error).__name__}: {error}"
    assert res.code == 2, f"status {res.code}"
    assert res.emitted == [], "the release event must not be recorded for a refusal"
    assert res.err.strip().splitlines() == [TOOLS_REFUSAL.format("git")]


# ================================================================== 010-guard-hardening, slice 5
# Inputs in order: item slug, argument presence, raw and resolved network checks, workdir checks, the body file (network,
# link walk first, then escape by identity). checked_workdir(repo, explicit) and body_check(raw, workdir) do not exist yet,
# so tests that need them first assert that they are present. A refusal of checked_workdir ends with status 2.
import stat
import types

BODY_NET = "body file is a network or device path"
BODY_LINK = "body file or a folder above it is a link"
BODY_LEAVES = "body file leaves the working copy"
BODY_MISSING = "body file missing or empty"
BODY_NOT_ABS = "body file path is not absolute after joining"
BODY_UNCHECKED = "body file could not be checked"
WORKDIR_NET = "workdir is a network or device path"
ACTIONS = ["check", "push", "pr", "record-verify"]
CHILD_LIMIT = {"timeout": 120}


def _stopped(fn, *args, **kw):
    """(status, error): the status of a stop request raised by fn (None when it returned), or an ordinary error."""
    try:
        fn(*args, **kw)
    except BaseException as exc:
        if isinstance(exc, KeyboardInterrupt):
            raise
        if isinstance(exc, Exception):
            return None, exc
        return getattr(exc, "code", None), None
    return None, None


def _argv(action, workdir=None, body="body.md", item=ITEM, branch=BRANCH, repo="demo"):
    argv = [action, "--repo", repo, "--item", item]
    if workdir is not None:
        argv += ["--workdir", workdir]
    if action != "record-verify" and branch is not None:
        argv += ["--branch", branch]
    if action == "pr":
        argv += ["--title", "feat(010-demo): add thing", "--body-file", body]
    return argv


def _probe_run(monkeypatch, capsys, argv, repo=REPO, safe=None):
    """main() in-process with every later step replaced by a recorder, so the order of the input checks shows."""
    probe = types.SimpleNamespace(loads=[], workdirs=[], tools=[], checks=[], verifies=[], emitted=[])
    monkeypatch.setattr(sys, "argv", ["git_guard.py", *argv])

    def load(name):
        probe.loads.append(name)
        return repo
    monkeypatch.setattr(git_guard, "load_repo", load)
    monkeypatch.setattr(git_guard, "read_events", lambda: [])
    monkeypatch.setattr(git_guard, "emit_event", lambda *a, **k: probe.emitted.append((a, k)))
    if safe is not None:
        def fake_workdir(repo_, explicit):
            probe.workdirs.append(explicit)
            return safe
        monkeypatch.setattr(git_guard, "repo_workdir", fake_workdir)
    monkeypatch.setattr(git_guard, "resolve_tools", lambda workdir, need_gh: probe.tools.append(workdir))
    monkeypatch.setattr(git_guard, "run_checks",
                        lambda *a, **k: probe.checks.append(a) or [{"id": "stub", "ok": False, "detail": "stub refusal"}])
    monkeypatch.setattr(git_guard, "record_verify", lambda *a, **k: probe.verifies.append(a) or 0)
    status, error = _stopped(git_guard.main)
    captured = capsys.readouterr()
    assert error is None, f"main raised {type(error).__name__}: {error}"
    probe.code = 0 if status is None else status
    probe.out, probe.err = captured.out, captured.err
    return probe


def _caller(tmp_path):
    folder = tmp_path / "caller"
    folder.mkdir()
    return folder


def _ready(work):
    """A change and good events for the working copy; layouts under test are built after this, untracked."""
    commit(work, "a.txt", "x")
    return good_events(work)


def _body_text(path, text="synthetic body\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _pr_run(monkeypatch, capsys, spy_run, work, events, raw, cwd):
    monkeypatch.chdir(cwd)
    spy_run.calls.clear()
    res, error = _try_main(monkeypatch, capsys, _argv("pr", str(work), body=raw), events)
    assert error is None, f"main raised {type(error).__name__}: {error}"
    gh = [argv for argv, kw in spy_run.calls if spy_run.kind((argv, kw)) == "gh"]
    return res, gh


def _gh_body(argv):
    return argv[argv.index("--body-file") + 1]


def _check(res, cid):
    assert "{" in res.out, f"no verdict was printed (status {res.code}): {res.err.strip()[:200]}"
    data, _ = json.JSONDecoder().raw_decode(res.out[res.out.index("{"):])
    return next(c for c in data["checks"] if c["id"] == cid)


def assert_refused_body(res, gh, detail=None):
    assert res.code == 1, f"status {res.code}: {res.err.strip()[:200]}"
    check = _check(res, "pr-body")
    assert check["ok"] is False, check
    if detail is not None:
        assert check["detail"] == detail, check["detail"]
    assert gh == [], "gh must not be started for a refused body file"


def assert_ok_body(res, gh, expected):
    assert res.code == 0, f"status {res.code}: {res.err.strip()[:200]}"
    assert len(gh) == 1, f"{len(gh)} gh calls"
    assert _gh_body(gh[0]) == expected, f"gh got {_gh_body(gh[0])}"


def _nested_clone(tmp_path):
    """A second clone of the same origin, one folder deeper (tmp/real/proj), on the feature branch."""
    dest = tmp_path / "real" / "proj"
    dest.parent.mkdir()
    subprocess.run(["git", "clone", "-q", str(tmp_path / "origin.git"), str(dest)], check=True, capture_output=True)
    git(dest, "config", "user.email", "t@example.com")
    git(dest, "config", "user.name", "t")
    git(dest, "checkout", "-q", "-b", BRANCH, "origin/main")
    return dest


def _short_name(path):
    import ctypes
    buf = ctypes.create_unicode_buffer(1024)
    size = ctypes.windll.kernel32.GetShortPathNameW(str(path), buf, 1024)
    return buf.value if 0 < size < 1024 else None


def _subst_to(request, target):
    """A subst drive onto target under the D4 conditions of TC-45; returns (letter, remove)."""
    import ctypes
    system_dir = _win_system_dir()
    subst = system_dir / "subst.exe" if system_dir else None
    if subst is None or not subst.is_file():
        pytest.skip("subst.exe not found in the system directory")
    listing = _subst_listing(subst)
    used = ctypes.windll.kernel32.GetLogicalDrives()
    letter = next((c for c in "ZYXWVUTSRQPONMLKJIHGFEDCBA"
                   if c not in listing and not used & (1 << (ord(c) - 65))), None)
    if letter is None:
        pytest.skip("no free drive letter")
    mine = {"confirmed": False}

    def remove():
        if mine["confirmed"] and _n(_subst_listing(subst).get(letter, "")) == _n(target):
            subprocess.run([str(subst), f"{letter}:", "/d"], capture_output=True)
        mine["confirmed"] = False
    request.addfinalizer(remove)
    if subprocess.run([str(subst), f"{letter}:", str(target)], capture_output=True).returncode != 0:
        pytest.skip("subst refused to create the mapping")
    if _n(_subst_listing(subst).get(letter, "")) != _n(target):
        pytest.skip("the new subst mapping was not confirmed in the listing; left untouched")
    mine["confirmed"] = True
    return letter, remove


# ------------------------------------------------------------------ plan row 10, 11, 12: the body file is read in the workdir
def test_ac10_tc10_relative_body_file_is_resolved_against_the_workdir(clone, tmp_path, monkeypatch, capsys, spy_run,
                                                                      fake_gh_strict):
    events = _ready(clone)
    _body_text(clone / "body.md")
    res, gh = _pr_run(monkeypatch, capsys, spy_run, clone, events, "body.md", _caller(tmp_path))
    assert_ok_body(res, gh, os.path.normpath(os.path.join(str(clone.resolve()), "body.md")))


def test_ac11_tc11_body_file_only_in_the_caller_cwd_is_refused(clone, tmp_path, monkeypatch, capsys, spy_run,
                                                               fake_gh_strict):
    events = _ready(clone)
    caller = _caller(tmp_path)
    _body_text(caller / "body.md")
    res, gh = _pr_run(monkeypatch, capsys, spy_run, clone, events, "body.md", caller)
    assert_refused_body(res, gh, BODY_MISSING)


def test_ac12_tc12_same_name_body_file_uses_the_workdir_one(clone, tmp_path, monkeypatch, capsys, spy_run,
                                                            fake_gh_strict):
    events = _ready(clone)
    caller = _caller(tmp_path)
    _body_text(caller / "body.md", "")
    _body_text(clone / "body.md")
    res, gh = _pr_run(monkeypatch, capsys, spy_run, clone, events, "body.md", caller)
    assert_ok_body(res, gh, os.path.normpath(os.path.join(str(clone.resolve()), "body.md")))


# ------------------------------------------------------------------ plan row 13: absolute body file (characterization)
def test_ac13_tc13_absolute_body_file_is_passed_unchanged(clone, tmp_path, monkeypatch, capsys, spy_run, fake_gh_strict):
    events = _ready(clone)
    body = _body_text(tmp_path / "outside" / "body.md")
    res, gh = _pr_run(monkeypatch, capsys, spy_run, clone, events, str(body), _caller(tmp_path))
    assert_ok_body(res, gh, str(body))


def test_ac13_tc13n_absolute_body_file_with_dots_and_doubled_separators_goes_to_gh_normalised(
        clone, tmp_path, monkeypatch, capsys, spy_run, fake_gh_strict):
    events = _ready(clone)
    body = _body_text(tmp_path / "outside" / "body.md")
    raw = str(body.parent) + os.sep + "." + os.sep + os.sep + "body.md"
    res, gh = _pr_run(monkeypatch, capsys, spy_run, clone, events, raw, _caller(tmp_path))
    assert_ok_body(res, gh, os.path.normpath(raw))


# ------------------------------------------------------------------ plan row 14: bad body files
@pytest.mark.parametrize("case", ["empty", "missing", "directory", "empty-in-workdir-full-in-caller"])
def test_ac14_tc14_bad_body_file_is_refused(clone, tmp_path, monkeypatch, capsys, spy_run, fake_gh_strict, case):
    events = _ready(clone)
    caller = _caller(tmp_path)
    if case == "empty":
        raw = str(_body_text(tmp_path / "outside" / "body.md", ""))
    elif case == "missing":
        raw = str(tmp_path / "outside" / "nothing.md")
    elif case == "directory":
        (tmp_path / "outside" / "folder").mkdir(parents=True)
        raw = str(tmp_path / "outside" / "folder")
    else:
        _body_text(clone / "body.md", "")
        _body_text(caller / "body.md")
        raw = "body.md"
    res, gh = _pr_run(monkeypatch, capsys, spy_run, clone, events, raw, caller)
    assert_refused_body(res, gh, BODY_MISSING)


# ------------------------------------------------------------------ plan row 15: a bad workdir is a usage error
@pytest.mark.parametrize("kind", ["missing", "file"])
@pytest.mark.parametrize("action", ACTIONS)
def test_ac15_tc15_bad_workdir_stops_with_status_2_without_traceback(tmp_path, action, kind):
    target = tmp_path / ("nowhere" if kind == "missing" else "afile.txt")
    if kind == "file":
        target.write_text("x", encoding="utf-8")
    body = _body_text(tmp_path / "body.md")
    argv = [sys.executable, str(Path(git_guard.__file__)),
            *_argv(action, str(target), body=str(body), repo="software-factory")]
    events = tmp_path / "events.jsonl"
    env = dict(os.environ, FACTORY_EVENTS=str(events), PYTHONUTF8="1")
    proc = subprocess.run(argv, cwd=tmp_path, env=env, capture_output=True, encoding="utf-8", errors="replace",
                          **CHILD_LIMIT)
    expected = f"workdir is not an existing directory: {Path(target).resolve()}"
    assert "Traceback" not in proc.stderr, proc.stderr[-300:]
    assert proc.returncode == 2, f"status {proc.returncode}: {proc.stderr.strip()[-200:]}"
    assert proc.stderr.strip().splitlines() == [expected]
    assert not events.exists(), "no event may be written for a refused workdir"


@pytest.mark.parametrize("kind", ["missing", "file"])
def test_ac15_tc15_a_resolved_workdir_that_is_not_a_directory_is_refused_before_any_tool(tmp_path, monkeypatch, capsys,
                                                                                         kind):
    target = tmp_path / ("nowhere" if kind == "missing" else "afile.txt")
    if kind == "file":
        target.write_text("x", encoding="utf-8")
    probe = _probe_run(monkeypatch, capsys, _argv("check", str(target)), safe=target)
    assert probe.code == 2, f"status {probe.code}"
    assert probe.err.strip().splitlines() == [f"workdir is not an existing directory: {target}"]
    assert probe.tools == [] and probe.emitted == []


# ------------------------------------------------------------------ plan row 16: the workdir reaches every call as an absolute path
def test_ac16_tc16_relative_workdir_is_made_absolute_for_every_git_call(clone, tmp_path, monkeypatch, capsys, spy_run):
    events = _ready(clone)
    monkeypatch.chdir(tmp_path)
    spy_run.calls.clear()
    res, error = _try_main(monkeypatch, capsys, _argv("check", clone.name), events)
    assert error is None, f"main raised {type(error).__name__}: {error}"
    calls = _git_calls(spy_run)
    assert calls, "no git call was made"
    assert all(Path(str(kw.get("cwd"))).is_absolute() for _, kw in calls), [kw.get("cwd") for _, kw in calls]


@pytest.mark.parametrize("explicit", [None, ""], ids=["no-workdir", "empty-workdir"])
def test_ac16_tc16r_absent_workdir_resolves_local_clone_against_the_factory_root(tmp_path, monkeypatch, capsys, explicit):
    import factory_common
    repo = factory_common.load_repo("software-factory")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    probe = _probe_run(monkeypatch, capsys, _argv("check", explicit, repo="software-factory"), repo=repo)
    assert probe.code == 1, f"status {probe.code}: {probe.err.strip()[:200]}"
    assert [Path(w) for w in probe.tools] == [(factory_common.ROOT / repo["local_clone"]).resolve()]


# ------------------------------------------------------------------ plan row 48, 60a, 60b: network and device workdir
WORKDIR_FORMS = NET_FORMS_QUOTED + [r"\\host\C$\x", "//h/x"]


def assert_workdir_refused(probe):
    assert probe.workdirs == [], "repo_workdir must not run on a network or device value"
    assert probe.code == 2, f"status {probe.code}"
    assert probe.err.strip().splitlines() == [WORKDIR_NET]
    assert probe.emitted == [] and probe.tools == [] and probe.checks == [] and probe.verifies == []


@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize("form", [r"\\host\C$\x", r"\\?\C:\x", "//h/x"])
def test_ac48_tc48_network_workdir_stops_with_status_2(tmp_path, monkeypatch, capsys, action, form):
    probe = _probe_run(monkeypatch, capsys, _argv(action, form, body=str(tmp_path / "b.md")), safe=tmp_path)
    assert_workdir_refused(probe)


@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize("form", WORKDIR_FORMS)
def test_ac60_tc60a_mixed_separator_workdir_stops_with_status_2(tmp_path, monkeypatch, capsys, action, form):
    probe = _probe_run(monkeypatch, capsys, _argv(action, form, body=str(tmp_path / "b.md")), safe=tmp_path)
    assert_workdir_refused(probe)


@pytest.mark.parametrize("explicit", [None, ""], ids=["no-workdir", "empty-workdir"])
@pytest.mark.parametrize("form", NET_FORMS_QUOTED)
def test_ac60_tc60b_unc_local_clone_stops_with_status_2(tmp_path, monkeypatch, capsys, form, explicit):
    probe = _probe_run(monkeypatch, capsys, _argv("check", explicit), repo=dict(REPO, local_clone=form), safe=tmp_path)
    assert_workdir_refused(probe)


@pytest.mark.parametrize("which", ["no-workdir", "empty-workdir", "local-workdir"])
def test_ac60_tc60b_a_local_raw_value_that_resolves_to_a_share_is_caught_by_the_second_check(tmp_path, monkeypatch,
                                                                                            capsys, which):
    explicit = {"no-workdir": None, "empty-workdir": "", "local-workdir": str(tmp_path)}[which]
    probe = _probe_run(monkeypatch, capsys, _argv("check", explicit), repo=dict(REPO, local_clone="."),
                       safe=Path("//host/share/x"))
    assert probe.workdirs == [explicit], "repo_workdir must get the original --workdir, never the raw local_clone"
    assert probe.code == 2, f"status {probe.code}"
    assert probe.err.strip().splitlines() == [WORKDIR_NET]
    assert probe.emitted == [] and probe.tools == []


# ------------------------------------------------------------------ plan row 50: item and argument presence come before load_repo
@pytest.mark.parametrize("item", ["../x", "A b", "", "x."])
def test_ac50_tc50_item_that_is_not_a_slug_stops_with_status_2(tmp_path, monkeypatch, capsys, item):
    probe = _probe_run(monkeypatch, capsys, _argv("check", str(tmp_path), item=item), safe=tmp_path)
    assert probe.loads == [], "load_repo must not run for a malformed item"
    assert probe.code == 2, f"status {probe.code}"
    assert "item must match [a-z0-9][a-z0-9-]*" in probe.err
    assert probe.emitted == []


def test_ac50_tc50_missing_branch_gives_the_same_usage_error_before_load_repo(tmp_path, monkeypatch, capsys):
    probe = _probe_run(monkeypatch, capsys, _argv("check", str(tmp_path), branch=None), safe=tmp_path)
    assert probe.loads == [], "load_repo must not run when --branch is missing"
    assert probe.code == 2, f"status {probe.code}"
    assert "--branch is required" in probe.err


def test_ac50_tc50_missing_title_and_body_file_give_the_same_usage_error_before_load_repo(tmp_path, monkeypatch, capsys):
    argv = ["pr", "--repo", "demo", "--item", ITEM, "--workdir", str(tmp_path), "--branch", BRANCH]
    probe = _probe_run(monkeypatch, capsys, argv, safe=tmp_path)
    assert probe.loads == [], "load_repo must not run when --title and --body-file are missing"
    assert probe.code == 2, f"status {probe.code}"
    assert "pr needs --title and --body-file" in probe.err


# ------------------------------------------------------------------ plan row 49: a network body file
def test_ac49_tc49_network_body_file_is_refused(clone, tmp_path, monkeypatch, capsys, spy_run, fake_gh_strict):
    events = _ready(clone)
    res, gh = _pr_run(monkeypatch, capsys, spy_run, clone, events, r"\\host\share\body.md", _caller(tmp_path))
    assert_refused_body(res, gh, BODY_NET)


# ------------------------------------------------------------------ plan row 61: mixed separators and quotes in the body file
@pytest.mark.parametrize("form", NET_FORMS_QUOTED)
def test_ac61_tc61_mixed_separator_body_file_is_refused(tmp_path, form):
    body_check = _need("body_check")
    work = tmp_path / "work"
    work.mkdir()
    candidate, ok, detail = body_check(form, work)
    assert ok is False and detail == BODY_NET, (ok, detail)


def test_ac61_tc61q_a_quoted_network_body_file_is_refused_as_network(tmp_path):
    body_check = _need("body_check")
    work = tmp_path / "work"
    work.mkdir()
    for raw in ['"\\\\host\\share\\body.md"', '"//host/share/body.md"']:
        candidate, ok, detail = body_check(raw, work)
        assert ok is False and detail == BODY_NET, (raw, ok, detail)


def test_ac61_tc61q_a_quoted_local_body_file_is_refused_and_gh_is_not_started(clone, tmp_path, monkeypatch, capsys,
                                                                             spy_run, fake_gh_strict):
    events = _ready(clone)
    body = _body_text(tmp_path / "outside" / "body.md")
    res, gh = _pr_run(monkeypatch, capsys, spy_run, clone, events, f'"{body}"', _caller(tmp_path))
    assert_refused_body(res, gh)


def _drive_of(path):
    return os.path.splitdrive(str(path))[0]


@pytest.mark.skipif(sys.platform != "win32", reason="no drive or root-relative forms on POSIX")
def test_ac61_tc61w_root_relative_body_file_is_joined_to_the_workdir_and_refused_when_it_leaves(tmp_path):
    body_check = _need("body_check")
    system = Path(os.environ["SystemRoot"]) / "explorer.exe"
    if _drive_of(system).lower() != _drive_of(tmp_path).lower():
        pytest.skip("the system drive is not the drive of the test folder")
    work = tmp_path / "work"
    work.mkdir()
    candidate, ok, detail = body_check(os.path.splitdrive(str(system))[1], work)
    assert ok is False and detail == BODY_LEAVES, (ok, detail)


@pytest.mark.skipif(sys.platform != "win32", reason="no drive or root-relative forms on POSIX")
def test_ac61_tc61w_drive_relative_body_file_is_joined_to_the_workdir(tmp_path):
    body_check = _need("body_check")
    work = tmp_path / "work"
    _body_text(work / "b.md")
    candidate, ok, detail = body_check(_drive_of(work) + "b.md", work)
    assert ok is True, detail
    assert _n(candidate) == _n(work / "b.md")


@pytest.mark.skipif(sys.platform != "win32", reason="no drive or root-relative forms on POSIX")
def test_ac61_tc61w_drive_relative_body_file_on_another_drive_is_not_absolute_after_joining(tmp_path):
    body_check = _need("body_check")
    work = tmp_path / "work"
    work.mkdir()
    other = "R:" if _drive_of(work).upper() == "Q:" else "Q:"
    candidate, ok, detail = body_check(other + "b.md", work)
    assert ok is False and detail == BODY_NOT_ABS, (ok, detail)


# ------------------------------------------------------------------ plan row 62: no file-system call before the string test
def test_ac62_tc62b_workdir_network_checks_touch_no_file_system(tmp_path, monkeypatch, fs_spy, capsys):
    checked = _need("checked_workdir")

    def boom(*a, **k):
        raise AssertionError("repo_workdir must not run on a network or device value")
    monkeypatch.setattr(git_guard, "repo_workdir", boom)
    spy = fs_spy(WORKDIR_FORMS)
    for form in WORKDIR_FORMS:
        status, error = _stopped(checked, dict(REPO, local_clone="."), form)
        assert error is None and status == 2, (form, status, error)
        status, error = _stopped(checked, dict(REPO, local_clone=form), None)
        assert error is None and status == 2, (form, status, error)
        status, error = _stopped(checked, dict(REPO, local_clone=form), "")
        assert error is None and status == 2, (form, status, error)
    assert spy.calls == [], spy.calls
    assert capsys.readouterr().err.strip().splitlines() == [WORKDIR_NET] * (3 * len(WORKDIR_FORMS))


def test_ac62_tc62b_body_network_checks_touch_no_file_system(tmp_path, fs_spy):
    body_check = _need("body_check")
    work = tmp_path / "work"
    work.mkdir()
    spy = fs_spy(NET_FORMS_QUOTED)
    for form in NET_FORMS_QUOTED:
        candidate, ok, detail = body_check(form, work)
        assert ok is False and detail == BODY_NET, (form, ok, detail)
    assert spy.calls == [], spy.calls


@pytest.mark.parametrize("style", [
    "absolute",
    pytest.param("relative", marks=pytest.mark.skipif(
        sys.platform != "win32", reason="POSIX realpath lstat's every component; walk-before-resolve is asserted by TC-62d")),
])
def test_ac62_tc62c_body_link_walk_runs_before_any_following_call(tmp_path, monkeypatch, style):
    body_check = _need("body_check")
    work = tmp_path / "work"
    body = _body_text(work / "a" / "b" / "body.md")
    raw = str(body) if style == "absolute" else os.path.join("a", "b", "body.md")
    guarded = {_n(p) for p in [body, *body.parents]}
    calls = []

    def watch(label, real):
        def wrapper(*a, **k):
            if a:
                try:
                    text = os.fspath(a[0])
                except TypeError:
                    text = None
                if isinstance(text, str) and _n(text) in guarded:
                    calls.append((label, _n(text)))
            return real(*a, **k)
        return wrapper
    for owner, names in ((os, ("lstat",)), (os.path, ("isdir", "exists", "samefile")),
                         (pathlib.Path, ("resolve", "is_dir", "exists"))):
        for name in names:
            label = f"{'Path' if owner is pathlib.Path else owner.__name__}.{name}"
            monkeypatch.setattr(owner, name, watch(label, getattr(owner, name)))
    candidate, ok, detail = body_check(raw, work)
    assert ok is True, detail
    texts = [t for label, t in calls if label == "os.lstat"]
    expected = [_n(Path(*body.parts[:i + 1])) for i in range(1, len(body.parts))]
    walked = iter(texts)
    assert all(part in walked for part in expected), f"the walk did not lstat every component top-down: {texts}"
    last = max(i for i, (label, t) in enumerate(calls) if label == "os.lstat" and t == _n(body))
    assert [label for label, _ in calls[:last + 1]] == ["os.lstat"] * (last + 1), calls[:last + 1]


# ------------------------------------------------------------------ plan row 66: a body file that is a link
def assert_symlinked_body_refused(clone, tmp_path, monkeypatch, capsys, spy_run):
    events = _ready(clone)
    real = _body_text(tmp_path / "outside" / "real.md")
    link = clone / "body.md"
    try:
        os.symlink(real, link)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"file symlinks need developer mode or a privilege: {type(exc).__name__}")
    res, gh = _pr_run(monkeypatch, capsys, spy_run, clone, events, "body.md", _caller(tmp_path))
    assert_refused_body(res, gh, BODY_LINK)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX symlink; the Windows file symlink is TC-66b")
def test_ac66_tc66a_symlinked_body_file_is_refused(clone, tmp_path, monkeypatch, capsys, spy_run, fake_gh_strict):
    assert_symlinked_body_refused(clone, tmp_path, monkeypatch, capsys, spy_run)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file symlink; POSIX is TC-66a")
def test_ac66_tc66b_symlinked_body_file_is_refused_on_windows(clone, tmp_path, monkeypatch, capsys, spy_run,
                                                              fake_gh_strict):
    assert_symlinked_body_refused(clone, tmp_path, monkeypatch, capsys, spy_run)


def test_ac66_tc66c_a_body_file_that_lstat_reports_as_a_symlink_is_refused(tmp_path, monkeypatch):
    body_check = _need("body_check")
    work = tmp_path / "work"
    body = _body_text(work / "body.md")
    real = os.lstat

    def lstat(path, *a, **k):
        st = real(path, *a, **k)
        if _n(os.fspath(path)) == _n(body):
            return os.stat_result((stat.S_IFLNK | 0o777, *tuple(st)[1:10]))
        return st
    monkeypatch.setattr(os, "lstat", lstat)
    candidate, ok, detail = body_check(str(body), work)
    assert ok is False and detail == BODY_LINK, (ok, detail)


# ------------------------------------------------------------------ plan row 67: a body file under a linked folder
def assert_linked_body_case(clone, tmp_path, monkeypatch, capsys, spy_run, where, linked):
    events = _ready(clone)
    target = tmp_path / "target"
    _body_text(target / "b" / "body.md")
    tail = os.path.join("docs", "body.md") if where == "parent" else os.path.join("docs", "b", "body.md")
    if linked:
        _dir_link(clone / "docs", target / "b" if where == "parent" else target)
    else:
        _body_text(clone / tail)
    res, gh = _pr_run(monkeypatch, capsys, spy_run, clone, events, tail, _caller(tmp_path))
    if linked:
        assert_refused_body(res, gh, BODY_LINK)
    else:
        assert_ok_body(res, gh, os.path.normpath(os.path.join(str(clone.resolve()), tail)))


@pytest.mark.skipif(sys.platform != "win32", reason="NTFS junctions exist only on Windows; POSIX is TC-67b")
@pytest.mark.parametrize("linked", [True, False], ids=["linked", "control"])
@pytest.mark.parametrize("where", ["parent", "grandparent"])
def test_ac67_tc67a_body_file_under_a_junction_is_refused(clone, tmp_path, monkeypatch, capsys, spy_run, fake_gh_strict,
                                                          where, linked):
    assert_linked_body_case(clone, tmp_path, monkeypatch, capsys, spy_run, where, linked)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX symlinked folder; the Windows junction is TC-67a")
@pytest.mark.parametrize("linked", [True, False], ids=["linked", "control"])
@pytest.mark.parametrize("where", ["parent", "grandparent"])
def test_ac67_tc67b_body_file_under_a_symlinked_folder_is_refused(clone, tmp_path, monkeypatch, capsys, spy_run,
                                                                  fake_gh_strict, where, linked):
    assert_linked_body_case(clone, tmp_path, monkeypatch, capsys, spy_run, where, linked)


@pytest.mark.parametrize("linked", [True, False], ids=["linked", "control"])
def test_ac67_tc67c_absolute_body_through_a_linked_folder_inside_the_workdir_is_refused(
        clone, tmp_path, monkeypatch, capsys, spy_run, fake_gh_strict, linked):
    events = _ready(clone)
    target = tmp_path / "target"
    _body_text(target / "body.md")
    if linked:
        _dir_link(clone / "docs", target)
    else:
        _body_text(clone / "docs" / "body.md")
    raw = str(clone / "docs" / "body.md")
    res, gh = _pr_run(monkeypatch, capsys, spy_run, clone, events, raw, _caller(tmp_path))
    if linked:
        assert_refused_body(res, gh, BODY_LINK)
    else:
        assert_ok_body(res, gh, raw)


@pytest.mark.parametrize("linked", [True, False], ids=["linked", "control"])
def test_ac67_tc67d_absolute_body_through_a_linked_folder_above_the_workdir_is_refused(
        clone, tmp_path, monkeypatch, capsys, spy_run, fake_gh_strict, linked):
    work = _nested_clone(tmp_path)
    events = _ready(work)
    _body_text(work / "body.md")
    above = _dir_link(tmp_path / "alias", tmp_path / "real") if linked else tmp_path / "real"
    raw = str(above / "proj" / "body.md")
    res, gh = _pr_run(monkeypatch, capsys, spy_run, work, events, raw, _caller(tmp_path))
    if linked:
        assert_refused_body(res, gh, BODY_LINK)
    else:
        assert_ok_body(res, gh, raw)


ALIAS_KINDS = [
    "junction",
    pytest.param("short-name", marks=pytest.mark.skipif(sys.platform != "win32",
                                                        reason="8.3 short names exist only on Windows")),
    pytest.param("subst", marks=pytest.mark.skipif(sys.platform != "win32", reason="subst drives exist only on Windows")),
]


@pytest.mark.parametrize("linked", [True, False], ids=["linked", "control"])
@pytest.mark.parametrize("kind", ALIAS_KINDS)
def test_ac67_tc67e_absolute_body_through_an_alias_of_the_workdir(clone, tmp_path, monkeypatch, capsys, spy_run,
                                                                  fake_gh_strict, request, kind, linked):
    events = _ready(clone)
    cleanup = None
    if kind == "junction":
        # the alias is itself a link, so the body is refused through it; the control uses the real spelling
        _body_text(clone / "body.md")
        raw = str((_dir_link(tmp_path / "alias", clone) if linked else clone) / "body.md")
    else:
        target = tmp_path / "target"
        _body_text(target / "body.md")
        if linked:
            _dir_link(clone / "docs", target)
        else:
            _body_text(clone / "docs" / "body.md")
        if kind == "short-name":
            short = _short_name(clone)
            if short is None or _n(short) == _n(clone):
                pytest.skip("this volume gives no 8.3 short name for the test folder")
            base = short
        else:
            letter, cleanup = _subst_to(request, clone)
            base = f"{letter}:\\"
        raw = os.path.join(base, "docs", "body.md")
    try:
        res, gh = _pr_run(monkeypatch, capsys, spy_run, clone, events, raw, _caller(tmp_path))
    finally:
        if cleanup is not None:
            cleanup()
    if linked:
        assert_refused_body(res, gh, BODY_LINK)
    else:
        assert_ok_body(res, gh, os.path.normpath(raw))


# ------------------------------------------------------------------ plan row 68: a relative body file that leaves the workdir
RELATIVE_ESCAPES = ["../x.md"] + (["..\\x.md"] if sys.platform == "win32" else [])


@pytest.mark.parametrize("raw", RELATIVE_ESCAPES)
def test_ac68_tc68_relative_body_file_leaving_the_workdir_is_refused(tmp_path, raw):
    body_check = _need("body_check")
    work = tmp_path / "work"
    work.mkdir()
    _body_text(tmp_path / "x.md")
    candidate, ok, detail = body_check(raw, work)
    assert ok is False and detail == BODY_LEAVES, (ok, detail)


@pytest.mark.skipif(sys.platform != "win32", reason="no drive or root-relative forms on POSIX")
def test_ac68_tc68w_drive_relative_body_file_that_leaves_the_workdir_is_refused(tmp_path):
    body_check = _need("body_check")
    work = tmp_path / "work"
    work.mkdir()
    _body_text(tmp_path / "x.md")
    candidate, ok, detail = body_check(_drive_of(work) + "..\\x.md", work)
    assert ok is False and detail == BODY_LEAVES, (ok, detail)


@pytest.mark.skipif(sys.platform != "win32", reason="no drive or root-relative forms on POSIX")
def test_ac68_tc68w_root_relative_body_file_that_lands_outside_the_workdir_is_refused(tmp_path):
    body_check = _need("body_check")
    system = Path(os.environ["SystemRoot"]) / "explorer.exe"
    if _drive_of(system).lower() != _drive_of(tmp_path).lower():
        pytest.skip("the system drive is not the drive of the test folder")
    work = tmp_path / "work"
    work.mkdir()
    candidate, ok, detail = body_check(os.path.splitdrive(str(system))[1], work)
    assert ok is False and detail == BODY_LEAVES, (ok, detail)


# ------------------------------------------------------------------ plan row 69: a regular body file (characterization)
def test_ac69_tc69_regular_body_file_is_ok(clone, tmp_path, monkeypatch, capsys, spy_run, fake_gh_strict):
    events = _ready(clone)
    body = _body_text(clone / "a" / "b" / "body.md")
    res, gh = _pr_run(monkeypatch, capsys, spy_run, clone, events, str(body), _caller(tmp_path))
    assert_ok_body(res, gh, str(body))


def test_ac69_tc69r_regular_relative_body_file_goes_to_gh_as_an_absolute_path(clone, tmp_path, monkeypatch, capsys,
                                                                               spy_run, fake_gh_strict):
    events = _ready(clone)
    _body_text(clone / "a" / "b" / "body.md")
    raw = os.path.join("a", "b", "body.md")
    res, gh = _pr_run(monkeypatch, capsys, spy_run, clone, events, raw, _caller(tmp_path))
    assert_ok_body(res, gh, os.path.normpath(os.path.join(str(clone.resolve()), raw)))


# ------------------------------------------------------------------ plan rows 1 to 5 and 51: dossier folder and owner check
SF_REPO = {**REPO, "name": "software-factory"}
NOT_PLAIN = "repo name is not a plain folder name"
LEAVES_RUNS = "dossier path leaves the runs folder"


def _dossier_file(tmp_path, folder, text):
    folder_path = tmp_path / "runs" / folder
    folder_path.mkdir(parents=True, exist_ok=True)
    (folder_path / f"{ITEM}.md").write_text(text)
    return folder_path


def _owner(clone, tmp_path, repo, session):
    commit(clone, "a.ts", "x\n")
    return checks(clone, tmp_path, repo=repo, session=session)["owner-session"]


def test_ac1_tc1_owner_session_reads_factory_dossier_for_software_factory(clone, tmp_path):
    _dossier_file(tmp_path, "factory", "owner session: host1 / session-abc\n")
    got = _owner(clone, tmp_path, SF_REPO, "session-zzz")
    assert got["ok"] is False, got
    assert "session-abc" in got["detail"], got


def test_ac2_tc2_owner_session_matches_for_software_factory_when_the_session_is_the_owner(clone, tmp_path):
    _dossier_file(tmp_path, "factory", "owner session: host1 / session-abc\n")
    got = _owner(clone, tmp_path, SF_REPO, "session-abc")
    assert got["ok"] is True, got
    assert "matches" in got["detail"], got


def test_ac3_tc3_other_names_read_their_own_folder_and_ignore_the_factory_decoy(clone, tmp_path):
    _dossier_file(tmp_path, "factory", "owner session: host1 / session-decoy\n")
    _dossier_file(tmp_path, "demo", "owner session: host1 / session-abc\n")
    commit(clone, "a.ts", "x\n")
    mine = checks(clone, tmp_path, session="session-abc")["owner-session"]
    other = checks(clone, tmp_path, session="session-decoy")["owner-session"]
    assert mine["ok"] is True and "matches" in mine["detail"], mine
    assert other["ok"] is False and "session-abc" in other["detail"], other


def test_ac4_tc4_dossier_dir_maps_software_factory_and_leaves_other_names():
    dossier_dir = _need("dossier_dir")
    assert str(dossier_dir("software-factory")) == "factory"
    assert str(dossier_dir("demo")) == "demo"
    assert str(dossier_dir("example-service")) == "example-service"


BAD_NAMES = ["../x", "a/b", "a" + chr(92) + "b", "..", ""]


@pytest.mark.parametrize("name", BAD_NAMES)
def test_ac4_tc4_dossier_dir_rejects_path_like_names(name):
    dossier_dir = _need("dossier_dir")
    with pytest.raises(ValueError) as caught:
        dossier_dir(name)
    assert isinstance(caught.value, ValueError)


@pytest.mark.parametrize("name", BAD_NAMES)
def test_ac4_tc4_owner_check_refuses_a_path_like_repo_name(clone, tmp_path, name):
    got = _owner(clone, tmp_path, {**REPO, "name": name}, "session-abc")
    assert got["ok"] is False, got
    assert got["detail"] == NOT_PLAIN, got


def test_ac5_tc5_missing_dossier_is_ok_and_says_so(clone, tmp_path):
    got = _owner(clone, tmp_path, REPO, "session-abc")
    assert got["ok"] is True, got
    assert "dossier not found" in got["detail"], got


def test_ac5_tc5_missing_dossier_for_software_factory_names_the_factory_folder(clone, tmp_path):
    got = _owner(clone, tmp_path, SF_REPO, "session-abc")
    assert got["ok"] is True, got
    assert "dossier not found" in got["detail"] and "factory" in got["detail"], got


def test_ac5_tc5_dossier_without_an_owner_line_keeps_the_old_text(clone, tmp_path):
    _dossier_file(tmp_path, "demo", "# notes\nno owner here\n")
    got = _owner(clone, tmp_path, REPO, "session-abc")
    assert got["ok"] is True, got
    assert "no owner session recorded" in got["detail"], got


def test_ac51_tc51a_dossier_dir_rejects_a_trailing_dot():
    dossier_dir = _need("dossier_dir")
    for name in ("demo.", "software-factory."):
        with pytest.raises(ValueError) as caught:
            dossier_dir(name)
        assert isinstance(caught.value, ValueError), name


def test_ac51_tc51a_owner_check_refuses_a_repo_name_with_a_trailing_dot(clone, tmp_path):
    got = _owner(clone, tmp_path, {**REPO, "name": "demo."}, "session-abc")
    assert got["ok"] is False, got
    assert got["detail"] == NOT_PLAIN, got


def test_ac51_tc51b_dossier_folder_linked_out_of_runs_is_refused(clone, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / f"{ITEM}.md").write_text("owner session: host1 / session-abc\n")
    (tmp_path / "runs").mkdir()
    _dir_link(tmp_path / "runs" / "demo", outside)
    got = _owner(clone, tmp_path, REPO, "session-abc")
    assert got["ok"] is False, got
    assert got["detail"] == LEAVES_RUNS, got


def test_ac51_tc51b_plain_dossier_folder_inside_runs_is_still_read(clone, tmp_path):
    _dossier_file(tmp_path, "demo", "owner session: host1 / session-abc\n")
    got = _owner(clone, tmp_path, REPO, "session-abc")
    assert got["ok"] is True and "matches" in got["detail"], got


# ---------------------------------------------------------------------------
# Slice 7: go-ahead characterization (SR9-2). These pin the behaviour of
# go_ahead_ok today; they pass before any change and are proven by mutation.
# ---------------------------------------------------------------------------

def _gate_event(mode, factory="approve", owner="n/a", item=ITEM, repo_name="demo", **extra):
    data = {"gate": "pr_go_ahead", "mode": mode, "owner_verdict": owner}
    if factory is not None:
        data["factory_verdict"] = factory
    data.update(extra)
    return {"repo": repo_name, "item": item, "phase": "gate", "status": "done", "data": data}


def _go(events, gate=None, has_gates=True):
    repo = {"name": "demo"}
    if has_gates:
        repo["gates"] = {"pr_go_ahead": gate}
    return git_guard.go_ahead_ok(events, repo, ITEM)


def test_ac26_tc26_shadow_decision_is_refused_with_registry_shadow():
    ok, detail = _go([_gate_event("shadow")], gate="shadow")
    assert ok is False, detail
    assert "not an approval" in detail, detail


def test_ac27_tc27_shadow_decision_is_refused_with_registry_auto():
    ok, detail = _go([_gate_event("shadow")], gate="auto")
    assert ok is False, detail
    assert "mode=shadow" in detail, detail


@pytest.mark.parametrize("gate,has_gates", [("shadow", True), ("manual", True), (None, False)],
                         ids=["registry-shadow", "registry-manual", "no-gates"])
def test_ac28_tc28_forged_auto_mode_is_refused_without_registry_auto(gate, has_gates):
    ok, detail = _go([_gate_event("auto")], gate=gate, has_gates=has_gates)
    assert ok is False, detail
    assert "not an approval" in detail, detail


@pytest.mark.parametrize("factory", ["reject", "n/a", None], ids=["reject", "n-a", "missing"])
def test_ac29_tc29_auto_without_factory_approve_is_refused(factory):
    ok, detail = _go([_gate_event("auto", factory=factory)], gate="auto")
    assert ok is False, detail
    assert "not an approval" in detail, detail


def test_ac30_tc30_auto_auto_approve_is_allowed():
    ok, detail = _go([_gate_event("auto")], gate="auto")
    assert ok is True, detail
    assert "automatic go-ahead" in detail, detail


def test_ac31_tc31_last_go_ahead_event_wins():
    approve_then_na = [_gate_event("manual", factory="approve", owner="approve"),
                       _gate_event("manual", factory="n/a", owner="n/a")]
    ok, detail = _go(approve_then_na, gate="manual")
    assert ok is False, detail
    na_then_approve = list(reversed(approve_then_na))
    ok2, detail2 = _go(na_then_approve, gate="manual")
    assert ok2 is True, detail2


@pytest.mark.parametrize("mode,gate", [("manual", "manual"), ("shadow", "shadow")])
def test_ac32_tc32_owner_approve_is_allowed_in_manual_and_shadow(mode, gate):
    ok, detail = _go([_gate_event(mode, factory="n/a", owner="approve")], gate=gate)
    assert ok is True, detail
    assert "the owner approved" in detail, detail


def test_ac33_tc33_no_go_ahead_event_is_refused():
    other_gate = {"repo": "demo", "item": ITEM, "phase": "gate", "status": "done",
                  "data": {"gate": "merge_integration", "mode": "manual", "owner_verdict": "approve"}}
    other_item = _gate_event("manual", owner="approve", item="999-other")
    for events in ([], [other_gate], [other_item]):
        ok, detail = _go(events, gate="manual")
        assert ok is False, detail
        assert "no pr_go_ahead gate event" in detail, detail


# ---------------------------------------------------------------------------
# Item 011-guard-go-ahead-required, slice 1 (guard): a repo with go_ahead_required
# accepts only the owner's approval. Tests are named test_g011_acN_tcN_...; select them
# with -k g011. Refusal cases first; TC-5, TC-6, TC-7 are characterization tests
# proven by mutation. Fixtures are synthetic (repo "demo").
# ---------------------------------------------------------------------------
_ABSENT = object()
FIELD = "go_ahead_required"
EVENTS_FILE = Path(__file__).resolve().parent.parent / "state" / "events.jsonl"


def _go_flag(events, flag=_ABSENT, gate="auto", has_gates=True):
    repo = {"name": "demo"}
    if has_gates:
        repo["gates"] = {"pr_go_ahead": gate}
    if flag is not _ABSENT:
        repo[FIELD] = flag
    return git_guard.go_ahead_ok(events, repo, ITEM)


def test_g011_ac1_tc1_flagged_repo_refuses_forged_auto_event():
    ok, detail = _go_flag([_gate_event("auto", factory="approve", owner="n/a")], flag=True, gate="auto")
    assert ok is False, detail
    assert FIELD in detail, detail
    assert "automatic go-ahead" not in detail, detail


def test_g011_ac2_tc2_string_true_is_treated_as_required():
    ok, detail = _go_flag([_gate_event("auto", factory="approve", owner="n/a")], flag="true", gate="auto")
    assert ok is False, detail
    assert FIELD in detail, detail
    assert "automatic go-ahead" not in detail, detail


@pytest.mark.parametrize("flag", [None, 1, "false", 0], ids=["none-value", "one", "string-false", "zero"])
def test_g011_ac3_tc3_other_present_values_are_treated_as_required(flag):
    ok, detail = _go_flag([_gate_event("auto", factory="approve", owner="n/a")], flag=flag, gate="auto")
    assert ok is False, detail
    assert FIELD in detail, detail
    assert "automatic go-ahead" not in detail, detail


@pytest.mark.parametrize("gate,has_gates", [("manual", True), ("shadow", True), (None, False)],
                         ids=["registry-manual", "registry-shadow", "no-gates"])
def test_g011_ac4_tc4_flagged_repo_without_registry_auto_is_refused(gate, has_gates):
    ok, detail = _go_flag([_gate_event("auto", factory="approve", owner="n/a")], flag=True,
                          gate=gate, has_gates=has_gates)
    assert ok is False, detail
    assert FIELD in detail, detail


@pytest.mark.parametrize("factory", ["reject", "n/a", None], ids=["reject", "n-a", "missing"])
def test_g011_ac8_tc8_flagged_auto_without_factory_approve_is_refused(factory):
    ok, detail = _go_flag([_gate_event("auto", factory=factory, owner="n/a")], flag=True, gate="auto")
    assert ok is False, detail
    assert FIELD in detail, detail
    assert "automatic go-ahead" not in detail, detail


def test_g011_ac9_tc9_last_event_wins_on_a_flagged_repo():
    approve_then_na = [_gate_event("manual", factory="n/a", owner="approve"),
                       _gate_event("manual", factory="n/a", owner="n/a")]
    ok, detail = _go_flag(approve_then_na, flag=True, gate="auto")
    assert ok is False, detail
    assert FIELD in detail, detail
    ok2, detail2 = _go_flag(list(reversed(approve_then_na)), flag=True, gate="auto")
    assert ok2 is True, detail2


def test_g011_ac10_tc10_field_message_carries_only_mode_and_verdict(monkeypatch):
    before = EVENTS_FILE.read_bytes() if EVENTS_FILE.exists() else None
    monkeypatch.setenv("G011_ENV_SENTINEL", "env-s3ntinel-0003")
    event = _gate_event("auto", factory="fact-s3ntinel-0002", owner="n/a", extra_key="data-s3ntinel-0001")
    ok, detail = _go_flag([event], flag=True, gate="auto")
    assert ok is False, detail
    assert FIELD in detail, detail
    assert "mode=auto" in detail, detail
    for sentinel in ("data-s3ntinel-0001", "fact-s3ntinel-0002", "env-s3ntinel-0003"):
        assert sentinel not in detail, detail
    long_event = _gate_event("auto", factory="approve", owner="Y" * 40 + "Z" * 20)
    ok2, detail2 = _go_flag([long_event], flag=True, gate="auto")
    assert ok2 is False, detail2
    assert FIELD in detail2, detail2
    assert "Y" * 40 in detail2, detail2
    assert "Z" not in detail2, detail2
    after = EVENTS_FILE.read_bytes() if EVENTS_FILE.exists() else None
    assert before == after


@pytest.mark.parametrize("mode,gate", [("manual", "manual"), ("shadow", "shadow")])
def test_g011_ac5_tc5_owner_approval_still_allows_a_flagged_repo(mode, gate):
    ok, detail = _go_flag([_gate_event(mode, factory="n/a", owner="approve")], flag=True, gate=gate)
    assert ok is True, detail
    assert "the owner approved" in detail, detail


def test_g011_ac6_tc6_absent_field_keeps_the_automatic_go_ahead():
    ok, detail = _go_flag([_gate_event("auto", factory="approve", owner="n/a")], gate="auto")
    assert ok is True, detail
    assert "automatic go-ahead" in detail, detail


def test_g011_ac7_tc7_literal_false_keeps_the_automatic_go_ahead():
    ok, detail = _go_flag([_gate_event("auto", factory="approve", owner="n/a")], flag=False, gate="auto")
    assert ok is True, detail
    assert "automatic go-ahead" in detail, detail


# ===========================================================================
# Slice 8: cross-cutting checks. Platform marks (TC-34), output hygiene (TC-35, TC-57) and the "no new allow path"
# tables (TC-58, TC-70) with one valid-baseline control per action. No production change is needed for these tests:
# they pin what slices 1 to 7 built and they are proven by mutation.
# ===========================================================================
SENTINEL = "s3ntinel-value-0001"
SENTINEL_VAR = "S3NTINEL_VAR"
BODY_TEXT = f"synthetic body {SENTINEL}\n"
PRINT_SENTINEL = f'"{sys.executable}" -c "import os; print(os.environ.get(\'{SENTINEL_VAR}\', \'\'))"'
THIS_FILE = Path(__file__)


# ------------------------------------------------------------------ plan row 34: platform marks state a reason
WIN_ONLY_TCS = ["18j", "20", "37a", "44a", "45", "61w", "63w", "64m", "66b", "67a", "68w"]
POSIX_ONLY_TCS = ["21", "37b", "44b", "66a", "67b"]
UNMARKED_TCS = ["17", "18", "19", "22a", "22b", "22c", "52", "59", "63"]
ON_WINDOWS_ONLY = {"win32": False, "linux": True}       # what the skip condition must answer on each platform
ON_POSIX_ONLY = {"win32": True, "linux": False}
ALIAS_PARAMS_ON_WINDOWS = ("short-name", "subst")


def _is_call_of(node, name):
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == name


def _skip_answer(call, platform):
    """What the condition of a skipif mark answers on the platform; None when it cannot be evaluated."""
    if not call.args:
        return None
    expr = ast.fix_missing_locations(ast.Expression(call.args[0]))
    try:
        return bool(eval(compile(expr, "<mark>", "eval"), {"__builtins__": {}}, {"sys": types.SimpleNamespace(platform=platform)}))
    except Exception:
        return None


def _mark_problems(label, call, expected):
    problems = []
    reason = next((k.value for k in call.keywords if k.arg == "reason"), None)
    if not (isinstance(reason, ast.Constant) and isinstance(reason.value, str) and len(reason.value.strip()) >= 10):
        problems.append(f"{label}: the skip mark has no written reason")
    for platform, want in expected.items():
        if _skip_answer(call, platform) is not want:
            problems.append(f"{label}: the skip condition must answer {want} on {platform}")
    return problems


def _other_marks(node):
    """Marks on a test that are not parametrize or skipif, and skip calls inside the body."""
    found = []
    for deco in node.decorator_list:
        if isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute) and isinstance(deco.func.value, ast.Attribute):
            if deco.func.attr not in ("parametrize", "skipif"):
                found.append(deco.func.attr)
        elif isinstance(deco, ast.Attribute) and deco.attr not in ("parametrize", "skipif"):
            found.append(deco.attr)
    for sub in ast.walk(node):
        if _is_call_of(sub, "skip") or _is_call_of(sub, "importorskip"):
            found.append("skip call in the body")
    return found


def _platform_problems(source):
    tree = ast.parse(source)
    problems = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets):
            problems.append("module level pytestmark would mark every test")
    by_token = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            found = re.match(r"test_ac\d+_tc(\d+[a-z]?)_", node.name)
            if found:
                by_token.setdefault(found.group(1), []).append(node)
    wanted = {**{t: ON_WINDOWS_ONLY for t in WIN_ONLY_TCS}, **{t: ON_POSIX_ONLY for t in POSIX_ONLY_TCS}}
    for token, expected in wanted.items():
        for node in by_token.get(token, []):
            marks = [d for d in node.decorator_list if _is_call_of(d, "skipif")]
            if not marks:
                problems.append(f"TC-{token} ({node.name}): no platform skip mark")
            for call in marks:
                problems += _mark_problems(f"TC-{token} ({node.name})", call, expected)
        if token not in by_token:
            problems.append(f"TC-{token}: no test with this id was found")
    for token in UNMARKED_TCS:
        for node in by_token.get(token, []):
            if any(_is_call_of(d, "skipif") for d in node.decorator_list) or _other_marks(node):
                problems.append(f"TC-{token} ({node.name}): must run on every platform, no skip of any kind")
    for node in by_token.get("20", []):                  # the hard gate on Windows: one mark, nothing else that skips
        if len([d for d in node.decorator_list if _is_call_of(d, "skipif")]) != 1 or _other_marks(node):
            problems.append("TC-20: exactly one platform mark and no other way to skip")
    params = {}
    for sub in ast.walk(tree):
        if _is_call_of(sub, "param") and sub.args and isinstance(sub.args[0], ast.Constant):
            params[sub.args[0].value] = sub
    for kind in ALIAS_PARAMS_ON_WINDOWS:
        call = params.get(kind)
        marks = [m for m in ast.walk(call) if _is_call_of(m, "skipif")] if call is not None else []
        if not marks:
            problems.append(f"TC-67e alias case {kind}: no platform skip mark")
        for mark in marks:
            problems += _mark_problems(f"TC-67e alias case {kind}", mark, ON_WINDOWS_ONLY)
    if "junction" in params:
        problems.append("TC-67e alias case junction: must run on every platform")
    for node in by_token.get("67e", []):
        if not any(_is_call_of(d, "parametrize") and any(isinstance(a, ast.Name) and a.id == "ALIAS_KINDS" for a in d.args)
                   for d in node.decorator_list):
            problems.append("TC-67e: the alias cases are not wired into the test")
    return problems


def test_ac34_tc34_platform_only_tests_state_a_skip_reason():
    problems = _platform_problems(THIS_FILE.read_text(encoding="utf-8"))
    assert problems == [], problems


@pytest.mark.parametrize("old,new,needle", [
    ('@pytest.mark.skipif(sys.platform != "win32", reason="needs a real NTFS junction")\n', "", "TC-18j"),
    ('reason="POSIX exec lookup; Windows is covered by the cmd.exe test"', 'reason=""', "TC-21"),
    ('@pytest.mark.skipif(sys.platform != "win32", reason="needs cmd.exe current-directory lookup")',
     '@pytest.mark.skipif(sys.platform == "win32", reason="needs cmd.exe current-directory lookup")', "TC-20"),
    ("def test_ac17_tc17_verify_runs_the_system_shell_by_absolute_path(",
     '@pytest.mark.skipif(sys.platform == "win32", reason="made up to prove the scan")\n'
     "def test_ac17_tc17_verify_runs_the_system_shell_by_absolute_path(", "TC-17"),
    ('pytest.param("subst", marks=pytest.mark.skipif(sys.platform != "win32", reason="subst drives exist only on Windows"))',
     '"subst"', "alias case subst"),
    ('@pytest.mark.skipif(sys.platform != "win32", reason="Windows file symlink; POSIX is TC-66a")\n', "", "TC-66b"),
], ids=["mark-removed", "reason-blank", "wrong-direction-on-the-hard-gate", "mark-added-where-forbidden",
        "alias-mark-removed", "mark-removed-66b"])
def test_ac34_tc34_the_scan_catches_a_missing_mark_a_blank_reason_and_a_forbidden_mark(old, new, needle):
    source = THIS_FILE.read_text(encoding="utf-8")
    assert old in source, "the text to change was not found, so this proof would be vacuous"
    mutated = source.replace(old, new, 1)
    assert mutated != source
    problems = _platform_problems(mutated)
    assert any(needle in p for p in problems), problems


# ------------------------------------------------------------------ the case tables behind plan rows 35, 57, 58 and 70
class Rig:
    """One scenario: a clone with a change and good events, sentinels armed in the env, the PATH and a body file."""

    def __init__(self, clone, tmp_path, monkeypatch, capsys, spy_run, fresh_tools):
        self.clone, self.tmp_path, self.mp, self.capsys = clone, tmp_path, monkeypatch, capsys
        self.spy, self.fresh = spy_run, fresh_tools
        self.events = _ready(clone)
        self.repo = dict(REPO, verify=PRINT_SENTINEL)
        self.caller = _caller(tmp_path)
        self.body = self.text_body(tmp_path / "outside" / "body.md")
        self.sentinel_dir = tmp_path / f"{SENTINEL}-bin"
        self.sentinel_dir.mkdir()
        self.tail = [str(self.sentinel_dir), str(tmp_path / f"{SENTINEL}-missing")]
        self.base_path = os.environ["PATH"]
        monkeypatch.setenv(SENTINEL_VAR, SENTINEL)
        monkeypatch.chdir(self.caller)
        self.set_path()

    def text_body(self, path):
        return _body_text(path, BODY_TEXT)

    def set_path(self, front=(), keep_current=True):
        parts = [*front, *([self.base_path] if keep_current else []), *self.tail]
        self.mp.setenv("PATH", os.pathsep.join(parts))
        self.fresh()

    def argv(self, action, workdir=None, body=None, **kw):
        return _argv(action, str(self.clone) if workdir is None else workdir,
                     body=str(self.body) if body is None else body, **kw)

    def go(self, argv, events=None, repo=None):
        self.spy.calls.clear()
        res, error = _try(run_main, self.mp, self.capsys, argv, self.events if events is None else events,
                          self.repo if repo is None else repo)
        assert error is None, f"main raised {type(error).__name__}: {error}"
        return res

    def gh_calls(self):
        return [c for c in self.spy.calls if self.spy.kind(c) == "gh"]

    def pushes(self):
        return [c for c in _git_calls(self.spy) if "push" in [str(x) for x in c[0][1:]]]

    def text(self, res):
        return res.out + "\n" + res.err + "\n" + json.dumps(res.emitted, default=str)

    def armed(self):
        return (os.environ.get(SENTINEL_VAR) == SENTINEL and SENTINEL in os.environ["PATH"]
                and SENTINEL in self.body.read_text(encoding="utf-8"))


@pytest.fixture
def rig(clone, tmp_path, monkeypatch, capsys, spy_run, fake_gh_strict, fresh_tools):
    return Rig(clone, tmp_path, monkeypatch, capsys, spy_run, fresh_tools)


def _verdict(res):
    if "{" not in res.out:
        return None
    return json.JSONDecoder().raw_decode(res.out[res.out.index("{"):])[0].get("verdict")


CASES = []
WIN_RULE = pytest.mark.skipif(sys.platform != "win32", reason="run_main uses the host os.name for the suffix rule")
NO_DRIVE_FORMS = pytest.mark.skipif(sys.platform != "win32", reason="no drive or root-relative forms on POSIX")


class Case:
    def __init__(self, cid, action, family, fn, marks=()):
        self.id, self.action, self.family, self.fn, self.marks = cid, action, family, fn, tuple(marks)

    def param(self):
        return pytest.param(self, id=self.id, marks=self.marks)


def _case(cid, actions, family, marks=()):
    def register(fn):
        for action in actions:
            CASES.append(Case(cid if len(actions) == 1 else f"{cid}-{action}", action, family, fn, marks))
        return fn
    return register


def _cases(*families, controls=False):
    return [c.param() for c in CASES if c.family in families and (c.family == "control") == controls]


# ---- the valid baseline: every input valid, good events; the harness can produce a success for each action
@_case("valid-baseline", ACTIONS, "control")
def _c_baseline(rig, action):
    return rig.go(rig.argv(action))


# ---- refusals of versions 1 and 2
@_case("item-not-a-slug", ACTIONS, "v12")
def _c_item(rig, action):
    return rig.go(rig.argv(action, item="A b"))


@_case("network-workdir", ACTIONS, "v12")
def _c_net_workdir(rig, action):
    return rig.go(rig.argv(action, workdir=r"\\host\C$\x"))


@_case("missing-workdir", ACTIONS, "v12")
def _c_missing_workdir(rig, action):
    return rig.go(rig.argv(action, workdir=str(rig.tmp_path / "nowhere")))


@_case("file-as-workdir", ACTIONS, "v12")
def _c_file_workdir(rig, action):
    target = rig.tmp_path / "afile.txt"
    target.write_text("x", encoding="utf-8")
    return rig.go(rig.argv(action, workdir=str(target)))


@_case("git-missing", ACTIONS, "v12")
def _c_git_missing(rig, action):
    rig.mp.setattr(shutil, "which", lambda cmd, *a, **k: None)
    rig.spy.gh_path = Path("gh-placeholder")
    return rig.go(rig.argv(action))


@_case("git-inside-the-working-copy", ["check"], "v12")
def _c_git_inside(rig, action):
    work = rig.clone / "sub"
    work.mkdir()
    target = _file(work, _exe("git"))
    rig.set_path([str(work)])
    _which_table(rig.mp, {"git": str(target)})
    return rig.go(rig.argv(action, workdir=str(work)))


@_case("git-not-an-exe", ["check"], "v12", [WIN_RULE])
def _c_git_cmd(rig, action):
    kept = rig.tmp_path / "kept"
    file = _file(kept, "git.cmd")
    rig.set_path([str(kept)])
    _which_table(rig.mp, {"git": str(file)})
    return rig.go(rig.argv(action))


@_case("gh-missing", ["pr"], "v12")
def _c_gh_missing(rig, action):
    _which_table(rig.mp, {"gh": None})
    rig.spy.gh_path = Path("gh-placeholder")
    return rig.go(rig.argv(action))


@_case("shell-none", ["record-verify"], "v12")
def _c_shell_none(rig, action):
    rig.mp.setattr(git_guard, "resolve_shell", lambda *a, **k: None)
    return rig.go(rig.argv(action))


@_case("shell-inside-the-working-copy", ["record-verify"], "v12")
def _c_shell_inside(rig, action):
    shell = _file(rig.clone, "cmd.exe" if WINDOWS else "sh")
    git(rig.clone, "add", "-A")
    git(rig.clone, "commit", "-q", "-m", "chore: add a shell look-alike")
    rig.mp.setattr(git_guard, "resolve_shell", lambda *a, **k: shell)
    return rig.go(rig.argv(action))


@_case("shell-start-error", ["record-verify"], "v12")
def _c_shell_start(rig, action):
    real = git_guard.run_tool

    def start(argv, cwd, **kw):
        if kw.get("executable"):
            raise FileNotFoundError("synthetic start failure")
        return real(argv, cwd, **kw)
    rig.mp.setattr(git_guard, "run_tool", start)
    return rig.go(rig.argv(action))


@_case("empty-cleaned-path", ["record-verify"], "v12")
def _c_empty_path(rig, action):
    rig.mp.setattr(git_guard, "verify_env", lambda *a, **k: None)
    return rig.go(rig.argv(action))


@_case("network-body", ["pr"], "v12")
def _c_net_body(rig, action):
    return rig.go(rig.argv(action, body=r"\\host\share\body.md"))


@_case("linked-body", ["pr"], "v12")
def _c_linked_body(rig, action):
    target = rig.tmp_path / "target"
    rig.text_body(target / "b" / "body.md")
    _dir_link(rig.clone / "docs", target / "b")
    return rig.go(rig.argv(action, body=os.path.join("docs", "body.md")))


@_case("body-leaving-the-workdir", ["pr"], "v12")
def _c_body_leaves(rig, action):
    rig.text_body(rig.tmp_path / "x.md")
    return rig.go(rig.argv(action, body="../x.md"))


@_case("invalid-repo-name", ["check", "push"], "v12")
def _c_bad_name(rig, action):
    events = [dict(e, repo="../x") for e in rig.events]
    return rig.go(rig.argv(action), events=events, repo=dict(rig.repo, name="../x"))


@_case("dossier-outside-runs", ["check"], "v12")
def _c_dossier_out(rig, action):
    root = rig.tmp_path / "froot"
    (root / "state" / "runs").mkdir(parents=True)
    outside = rig.tmp_path / "outside-dossiers"
    outside.mkdir()
    (outside / f"{ITEM}.md").write_text("owner session: host1 / session-abc\n", encoding="utf-8")
    _dir_link(root / "state" / "runs" / "demo", outside)
    rig.mp.setattr(git_guard, "ROOT", root)
    return rig.go([*rig.argv(action), "--session", "session-abc"])


@_case("lazy-tool-error", ["check"], "v12")
def _c_lazy(rig, action):
    real = git_guard.tool_path
    count = []

    def flaky(name, workdir):
        count.append(name)
        if len(count) > 3:
            raise git_guard.ToolError(name)
        return real(name, workdir)
    rig.mp.setattr(git_guard, "tool_path", flaky)
    return rig.go(rig.argv(action))


# ---- refusals added in version 3 and its two follow-ups
@_case("mixed-separator-workdir", ACTIONS, "v3")
def _c_mixed_workdir(rig, action):
    return rig.go(rig.argv(action, workdir=r"/\host\share\x"))


@_case("unc-local-clone", ["check"], "v3")
def _c_unc_clone(rig, action):
    argv = _argv(action, None)
    return rig.go(argv, repo=dict(rig.repo, local_clone=r"\\host\share\x"))


@_case("empty-workdir-with-unc-local-clone", ["check"], "v3")
def _c_unc_clone_empty(rig, action):
    return rig.go(_argv(action, ""), repo=dict(rig.repo, local_clone=r"\\host\share\x"))


@_case("mixed-separator-body", ["pr"], "v3")
def _c_mixed_body(rig, action):
    return rig.go(rig.argv(action, body=r"\/host/share/x"))


@_case("gh-not-an-exe", ["pr"], "v3", [WIN_RULE])
def _c_gh_bat(rig, action):
    kept = rig.tmp_path / "kept"
    file = _file(kept, "gh.bat")
    rig.set_path([str(kept)])
    _which_table(rig.mp, {"gh": str(file)})
    rig.spy.gh_path = Path("gh-placeholder")
    return rig.go(rig.argv(action))


@_case("tool-resolving-to-a-share", ["check"], "v3")
def _c_tool_share(rig, action):
    folder = rig.tmp_path / "kept"
    target = _file(folder, _exe("git"))
    rig.set_path([str(folder)])
    real_resolve = pathlib.Path.resolve

    def resolve(self, *a, **k):
        return Path(r"\\host\share\git.exe") if _n(self) == _n(target) else real_resolve(self, *a, **k)
    rig.mp.setattr(pathlib.Path, "resolve", resolve)
    _which_table(rig.mp, {"git": str(target)})
    return rig.go(rig.argv(action))


@_case("absolute-body-through-a-linked-folder-in-the-workdir", ["pr"], "v3")
def _c_abs_linked_inside(rig, action):
    target = rig.tmp_path / "target"
    rig.text_body(target / "body.md")
    _dir_link(rig.clone / "docs", target)
    return rig.go(rig.argv(action, body=str(rig.clone / "docs" / "body.md")))


@_case("absolute-body-through-a-linked-folder-above-the-workdir", ["pr"], "v3")
def _c_abs_linked_above(rig, action):
    work = _nested_clone(rig.tmp_path)
    events = _ready(work)
    rig.text_body(work / "body.md")
    alias = _dir_link(rig.tmp_path / "alias", rig.tmp_path / "real")
    return rig.go(rig.argv(action, workdir=str(work), body=str(alias / "proj" / "body.md")), events=events)


@_case("absolute-body-through-a-link-alias-of-the-workdir", ["pr"], "v3")
def _c_alias_link(rig, action):
    rig.text_body(rig.clone / "body.md")
    alias = _dir_link(rig.tmp_path / "alias", rig.clone)
    return rig.go(rig.argv(action, body=str(alias / "body.md")))


@_case("escaping-body", ["pr"], "v3")
def _c_escaping(rig, action):
    rig.text_body(rig.tmp_path / "x.md")
    (rig.clone / "sub").mkdir()
    return rig.go(rig.argv(action, body="sub/../../x.md"))


@_case("drive-relative-body-leaving-the-workdir", ["pr"], "v3", [NO_DRIVE_FORMS])
def _c_drive_relative(rig, action):
    rig.text_body(rig.tmp_path / "x.md")
    return rig.go(rig.argv(action, body=os.path.splitdrive(str(rig.clone))[0] + "..\\x.md"))


@_case("root-relative-body-leaving-the-workdir", ["pr"], "v3", [NO_DRIVE_FORMS])
def _c_root_relative(rig, action):
    return rig.go(rig.argv(action, body="\\x\\b.md"))


@_case("path-entry-whose-link-target-is-a-share", ["check"], "v3")
def _c_path_link_share(rig, action):
    git_dir = Path(_original_tool("git", rig.mp)).parent
    link = _dir_link(rig.tmp_path / "gitlink", git_dir)
    _patch_readlink(rig.mp, link, r"\\?\UNC\host\share")
    rig.set_path([str(link)], keep_current=False)
    return rig.go(rig.argv(action))


@_case("third-pass-oserror-on-the-only-git-entry", ["check"], "v3")
def _c_third_pass(rig, action):
    git_dir = Path(_original_tool("git", rig.mp)).parent
    real_resolve = pathlib.Path.resolve

    def resolve(self, *a, **k):
        if (a and a[0] or k.get("strict")) and _n(self) == _n(git_dir):
            raise OSError("synthetic failure in the strict pass")
        return real_resolve(self, *a, **k)
    rig.mp.setattr(pathlib.Path, "resolve", resolve)
    rig.set_path([str(git_dir)], keep_current=False)
    return rig.go(rig.argv(action))


def _success_problems(rig, action, res):
    problems = []
    if res.code != 0:
        problems.append(f"status {res.code}: {res.err.strip()[:200]}")
    if action == "record-verify":
        if "verify green" not in res.out or [a[6]["result"] for a, _ in res.emitted] != ["green"]:
            problems.append("record-verify did not report green")
    else:
        if _verdict(res) != "ALLOW":
            problems.append(f"verdict {_verdict(res)}")
        events = [a for a, _ in res.emitted if a[2] == "release"]
        if len(events) != 1 or events[0][4] != "done":
            problems.append("no single done release event")
    if action in ("push", "pr") and len(rig.pushes()) != 1:
        problems.append(f"{len(rig.pushes())} push calls")
    if len(rig.gh_calls()) != (1 if action == "pr" else 0):
        problems.append(f"{len(rig.gh_calls())} gh calls")
    return problems


def _refusal_problems(rig, res):
    problems = []
    if res.code not in (1, 2):
        problems.append(f"status {res.code}")
    if _verdict(res) == "ALLOW":
        problems.append("the verdict is ALLOW")
    if rig.gh_calls():
        problems.append("gh was started")
    if rig.pushes():
        problems.append("a push was started")
    if any(a[4] == "done" for a, _ in res.emitted if a[2] == "release"):
        problems.append("a done event was recorded")
    return problems


# ------------------------------------------------------------------ plan row 58: no new ALLOW path (versions 1 and 2)
@pytest.mark.parametrize("case", _cases("v12") + _cases("control", controls=True))
def test_ac58_tc58_no_new_allow_path(rig, case):
    res = case.fn(rig, case.action)
    if case.family == "control":
        assert _success_problems(rig, case.action, res) == []
        assert res.code == 0
    else:
        assert _refusal_problems(rig, res) == []
        assert res.code != 0 and _verdict(res) != "ALLOW"


# ------------------------------------------------------------------ plan row 70: the version 3 branches add no ALLOW path
@pytest.mark.parametrize("case", _cases("v3") + _cases("control", controls=True))
def test_ac70_tc70_v3_branches_add_no_allow_path(rig, case):
    res = case.fn(rig, case.action)
    if case.family == "control":
        assert _success_problems(rig, case.action, res) == []
        assert res.code == 0
    else:
        assert _refusal_problems(rig, res) == []
        assert res.code != 0 and _verdict(res) != "ALLOW"


def test_ac58_tc58_the_tables_cover_every_action_and_the_listed_branches():
    ids = {c.id for c in CASES}
    for action in ACTIONS:
        assert f"valid-baseline-{action}" in ids, f"no valid-baseline control for {action}"
    used = {c.action for c in CASES if c.family != "control"}
    assert used <= set(ACTIONS) and {"check", "push", "pr", "record-verify"} == used
    for name in ("item-not-a-slug-check", "network-workdir-check", "missing-workdir-check", "file-as-workdir-check",
                 "git-missing-check", "git-inside-the-working-copy", "git-not-an-exe", "gh-missing", "shell-none",
                 "shell-inside-the-working-copy", "shell-start-error", "empty-cleaned-path", "network-body",
                 "linked-body", "body-leaving-the-workdir", "invalid-repo-name-check", "dossier-outside-runs",
                 "lazy-tool-error", "mixed-separator-workdir-check", "unc-local-clone",
                 "empty-workdir-with-unc-local-clone", "mixed-separator-body", "gh-not-an-exe",
                 "tool-resolving-to-a-share", "absolute-body-through-a-linked-folder-in-the-workdir",
                 "absolute-body-through-a-linked-folder-above-the-workdir",
                 "absolute-body-through-a-link-alias-of-the-workdir", "escaping-body",
                 "drive-relative-body-leaving-the-workdir", "root-relative-body-leaving-the-workdir",
                 "path-entry-whose-link-target-is-a-share", "third-pass-oserror-on-the-only-git-entry"):
        assert name in ids, f"the table has no case {name}"


# ------------------------------------------------------------------ plan rows 35 and 57: no value or content in the output
OUTPUT_KEYS = ["valid-baseline-check", "valid-baseline-push", "valid-baseline-pr", "valid-baseline-record-verify",
               "network-workdir-check", "missing-workdir-check", "git-missing-check", "network-body",
               "body-leaving-the-workdir", "gh-missing"]


@pytest.mark.parametrize("case", [c.param() for c in CASES if c.id in OUTPUT_KEYS])
def test_ac35_tc35_guard_output_has_no_env_values_or_file_contents(rig, case):
    assert rig.armed(), "the sentinel must be in the environment, the PATH and the body file before the run"
    res = case.fn(rig, case.action)
    shown = rig.text(res)
    assert SENTINEL not in shown, "a sentinel value reached the guard output or an event"
    assert (res.out + res.err).strip() != "", "the run printed nothing, so the scan proves nothing"


@pytest.mark.parametrize("case", _cases("v12", "v3"))
def test_ac57_tc57_new_refusal_messages_carry_no_env_values_or_file_contents(rig, case):
    assert rig.armed(), "the sentinel must be in the environment, the PATH and the body file before the run"
    res = case.fn(rig, case.action)
    assert res.code in (1, 2), f"the case did not refuse: status {res.code}"
    assert res.err.strip() != "" or res.out.strip() != "", "a refusal without any message proves nothing"
    shown = rig.text(res)
    assert SENTINEL not in shown, "a sentinel value reached a refusal message or an event"


# ===========================================================================
# Diff review round 1: CR6-1 (reparse constants missing on POSIX), CR6-3 (dossier name allowlist),
# CR6-8 (a body file that cannot be checked), CR6-9 (POSIX link target text).
# ===========================================================================
POSIX_ONLY_TCS.append("18p")                 # the TC-34 scan must also see the POSIX-only test below


def _without_reparse_names(monkeypatch):
    """git_guard.stat as it is on POSIX: everything the module needs except the IO_REPARSE_* names."""
    kept = {k: v for k, v in vars(stat).items() if not k.startswith("IO_REPARSE")}
    monkeypatch.setattr(git_guard, "stat", types.SimpleNamespace(**kept))


def test_ac18_tc18r_links_local_works_when_the_reparse_constants_do_not_exist(tmp_path, monkeypatch):
    _without_reparse_names(monkeypatch)
    work, safe1, _ = _tree(tmp_path)
    answer, error = _try(git_guard._links_local, str(safe1))
    assert error is None, f"_links_local raised {type(error).__name__}: {error}"
    assert answer is True


def test_ac18_tc18r_sanitize_path_keeps_a_plain_folder_when_the_reparse_constants_do_not_exist(tmp_path, monkeypatch):
    _without_reparse_names(monkeypatch)
    work, safe1, safe2 = _tree(tmp_path)
    kept, error = _try(git_guard.sanitize_path, os.pathsep.join([str(safe1), str(safe2)]), [work])
    assert error is None, f"sanitize_path raised {type(error).__name__}: {error}"
    assert [_n(x) for x in kept] == [_n(safe1), _n(safe2)]


def test_ac18_tc18r_find_tool_and_tool_path_work_when_the_reparse_constants_do_not_exist(tmp_path, monkeypatch):
    _without_reparse_names(monkeypatch)
    work, safe1, _ = _tree(tmp_path)
    fake = _file(safe1, _exe("git"))
    found, error = _try(git_guard.find_tool, "git", [str(safe1)], [work], exe_only=True)
    assert error is None, f"find_tool raised {type(error).__name__}: {error}"
    assert found is not None and _n(found) == _n(fake)
    monkeypatch.setenv("PATH", str(safe1))
    monkeypatch.setattr(shutil, "which", lambda cmd, mode=os.F_OK | os.X_OK, path=None: str(fake))
    path, error = _try(git_guard.tool_path, "git", work)
    assert error is None, f"tool_path raised {type(error).__name__}: {error}"
    assert path is not None and _n(path) == _n(fake)


# ------------------------------------------------------------------ CR6-3: the dossier folder name is an allowlist
@pytest.mark.parametrize("name", [" demo", "demo ", "a*b", "CON", "con.txt", "x ", "nul", "Aux.log", "COM1", "lpt9.txt",
                                  "-demo", ".demo", "a b", "a:b", "a?b", "a<b"])
def test_ac4_tc4n_dossier_dir_refuses_names_outside_the_allowlist(name):
    dossier_dir = _need("dossier_dir")
    with pytest.raises(ValueError) as caught:
        dossier_dir(name)
    assert isinstance(caught.value, ValueError), name


@pytest.mark.parametrize("name,folder", [("demo", "demo"), ("example-service", "example-service"), ("a.b-c", "a.b-c"),
                                         ("Example_App2", "Example_App2"), ("software-factory", "factory")])
def test_ac4_tc4n_dossier_dir_keeps_plain_names_and_maps_the_factory(name, folder):
    dossier_dir = _need("dossier_dir")
    assert str(dossier_dir(name)) == folder


# ------------------------------------------------------------------ CR6-8: a body file that cannot be checked
def test_ac14_tc14u_an_unreadable_body_file_is_refused_with_its_own_detail(tmp_path, monkeypatch):
    body_check = _need("body_check")
    work = tmp_path / "work"
    body = _body_text(work / "body.md")
    real = os.lstat

    def lstat(path, *a, **k):
        if _n(os.fspath(path)) == _n(body):
            raise PermissionError("synthetic refusal")
        return real(path, *a, **k)
    monkeypatch.setattr(os, "lstat", lstat)
    candidate, ok, detail = body_check(str(body), work)
    assert ok is False and detail == BODY_UNCHECKED, (ok, detail)


def test_ac14_tc14u_a_missing_body_file_and_a_link_keep_their_own_details(tmp_path, monkeypatch):
    body_check = _need("body_check")
    work = tmp_path / "work"
    work.mkdir()
    candidate, ok, detail = body_check(str(work / "nothing.md"), work)
    assert ok is False and detail == BODY_MISSING, (ok, detail)
    real = os.lstat
    body = _body_text(work / "body.md")

    def lstat(path, *a, **k):
        st = real(path, *a, **k)
        if _n(os.fspath(path)) == _n(body):
            return os.stat_result((stat.S_IFLNK | 0o777, *tuple(st)[1:10]))
        return st
    monkeypatch.setattr(os, "lstat", lstat)
    candidate, ok, detail = body_check(str(body), work)
    assert ok is False and detail == BODY_LINK, (ok, detail)


# ------------------------------------------------------------------ CR6-9: link target text follows the host rules
@pytest.mark.skipif(sys.platform == "win32", reason="posixpath rules apply only where the host is POSIX")
@pytest.mark.parametrize("text", ["C:/x", "C:\\x", "C:x"])
def test_ac18_tc18p_classify_link_target_treats_drive_text_as_relative_on_posix(text):
    kind, path = _need("_classify_link_target")(text)
    assert kind == "relative" and path == text, (kind, path)


@pytest.mark.skipif(sys.platform != "win32", reason="the Windows reading of drive text is checked on Windows only")
def test_ac18_tc18q_classify_link_target_keeps_the_windows_rules_for_drive_text_on_windows():
    kind, path = _need("_classify_link_target")("C:/x")
    assert kind == "absolute" and path == "C:/x", (kind, path)


# ===========================================================================
# POSIX run follow-ups: TC-47p (POSIX counterpart of TC-47) and TC-62d (platform-independent walk order).
# ===========================================================================
POSIX_ONLY_TCS.append("47p")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX keeps a leading double separator; Windows is covered by TC-47")
def test_ac47_tc47p_norm_equates_quotes_trailing_and_inner_doubled_separators_on_posix(tmp_path):
    norm = _need("norm")
    folder = tmp_path / "Tools" / "bin"
    folder.mkdir(parents=True)
    plain = norm(str(folder))
    assert norm('"' + str(folder) + "/" + '"') == plain
    assert norm(str(folder) + "/") == plain
    assert norm("/" + str(folder)[1:].replace("/", "//")) == plain


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX keeps a leading double separator; Windows is covered by TC-47")
def test_ac47_tc47p_a_leading_double_separator_is_kept_and_flagged_as_network_on_posix(tmp_path):
    norm = _need("norm")
    text = "//" + str(tmp_path / "Tools")[1:]
    assert norm(text).startswith("//"), "normpath keeps exactly two leading separators on POSIX"
    assert _need("is_network_or_device")(text) is True


@pytest.mark.parametrize("style", ["absolute", "relative"])
def test_ac62_tc62d_every_component_is_lstat_ed_before_the_first_other_file_system_call(tmp_path, monkeypatch, style):
    body_check = _need("body_check")
    work = tmp_path / "work"
    body = _body_text(work / "a" / "b" / "body.md")
    raw = str(body) if style == "absolute" else os.path.join("a", "b", "body.md")
    guarded = {_n(p) for p in [body, *body.parents]}
    calls = []

    def watch(label, real):
        def wrapper(*a, **k):
            if a:
                try:
                    text = os.fspath(a[0])
                except TypeError:
                    text = None
                if isinstance(text, str) and _n(text) in guarded:
                    calls.append((label, _n(text)))
            return real(*a, **k)
        return wrapper
    for owner, names in ((os, ("lstat",)), (os.path, ("isdir", "exists", "samefile")),
                         (pathlib.Path, ("resolve", "is_dir", "exists"))):
        for name in names:
            label = f"{'Path' if owner is pathlib.Path else owner.__name__}.{name}"
            monkeypatch.setattr(owner, name, watch(label, getattr(owner, name)))
    candidate, ok, detail = body_check(raw, work)
    assert ok is True, detail
    first_other = next((i for i, (label, _) in enumerate(calls) if label != "os.lstat"), len(calls))
    walked = [t for label, t in calls[:first_other]]
    expected = [_n(Path(*body.parts[:i + 1])) for i in range(1, len(body.parts))]
    assert walked[:len(expected)] == expected, f"the walk did not lstat every component top-down first: {calls[:first_other + 1]}"

@pytest.mark.parametrize("change", [
    {}, {"autonomy": "autonomous"}, {"gates": {"pr_go_ahead": "auto"}},
    {"go_ahead_required": False}, {"integration_branch": "develop"},
    {"default_branch": "develop"}, {"ask_first": []}, {"verify": "python -m pytest"},
])
def test_012b_compares_each_reviewed_field(monkeypatch, tmp_path, change):
    import yaml
    local = dict(REPO, go_ahead_required=True)
    reviewed = dict(local, **change)
    text = yaml.safe_dump({"repos": [reviewed, {"name": "unrelated", "verify": "ignored"}]})
    calls = []

    def git_call(argv, cwd, **kwargs):
        assert cwd == tmp_path
        calls.append(argv[1:])
        return subprocess.CompletedProcess(argv, 0, stdout=text if argv[1] == "show" else "", stderr="")

    monkeypatch.setattr(git_guard, "tool_path", lambda name, path: name)
    monkeypatch.setattr(git_guard, "tool_env", lambda path: {})
    monkeypatch.setattr(git_guard, "run_tool", git_call)
    result = git_guard.registry_integrity(local, tmp_path)
    assert result["ok"] is (not change)
    assert result["enforced"]
    assert [call[0] for call in calls] == ["show", "fetch", "show", "update-ref", "update-ref"]
    if change:
        assert next(iter(change)) in result["detail"]


@pytest.mark.parametrize("flagged", [True, False])
def test_012b_failed_factory_fetch_never_accepts_stale_policy(monkeypatch, tmp_path, flagged):
    calls = []
    def git_call(argv, cwd, **kwargs):
        calls.append(argv[1:])
        if argv[1] == "show":
            policy = "repos: [{name: demo, go_ahead_required: " + str(flagged).lower() + "}]"
            return subprocess.CompletedProcess(argv, 0, stdout=policy, stderr="")
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="unavailable")

    monkeypatch.setattr(git_guard, "tool_path", lambda name, path: name)
    monkeypatch.setattr(git_guard, "tool_env", lambda path: {})
    monkeypatch.setattr(git_guard, "run_tool", git_call)
    result = git_guard.registry_integrity(REPO, tmp_path)
    assert not result["ok"] and result["enforced"] is flagged
    assert "fetch" in result["detail"]
    assert [call[0] for call in calls] == ["show", "fetch", "update-ref"]
    assert calls[0][1].startswith("refs/factory-policy-validated/")


def test_012b_reads_the_factory_remote_instead_of_local_policy(clone, fresh_tools, tmp_path):
    import yaml

    local = dict(REPO, go_ahead_required=True)
    policy_path = "registry/repos.yaml"
    git(clone, "checkout", "main")
    commit(clone, policy_path, yaml.safe_dump({"repos": [local]}))
    git(clone, "push", "origin", "main")
    commit(clone, policy_path, yaml.safe_dump({"repos": [dict(local, verify="different")]}))

    assert git_guard.registry_integrity(local, clone)["ok"]
    assert not git_guard.registry_integrity(dict(local, go_ahead_required=False), clone)["ok"]
    assert git(clone, "for-each-ref", "refs/factory-policy") == ""

    commit(clone, policy_path, "repos: [")
    git(clone, "push", "origin", "main")
    unflagged = dict(local, go_ahead_required=False)
    for _ in range(2):
        result = git_guard.registry_integrity(unflagged, clone)
        assert not result["ok"] and result["enforced"]
        assert "invalid" in result["detail"]

    git(clone, "remote", "set-url", "origin", str(tmp_path / "unavailable.git"))
    result = git_guard.registry_integrity(local, clone)
    assert not result["ok"] and result["enforced"]
    assert "fetch" in result["detail"]


@pytest.mark.parametrize("command,enforced,exit_code", [("push", True, 1), ("push", False, 0), ("check", True, 0)])
def test_012b_release_respects_policy_verdict(monkeypatch, tmp_path, capsys, command, enforced, exit_code):
    from argparse import Namespace

    action = Namespace(action=command, repo=REPO["name"], item=ITEM, branch=BRANCH,
                       base=None, session=None, stacked_ref=None, approve=[])
    monkeypatch.setattr(git_guard, "run_checks", lambda *args, **kwargs: [])
    monkeypatch.setattr(git_guard, "registry_integrity", lambda *args: {
        "id": "registry-integrity", "ok": False, "enforced": enforced, "detail": "policy mismatch",
    })
    monkeypatch.setattr(git_guard, "emit_event", lambda *args, **kwargs: None)
    calls = []

    def git_call(workdir, *args):
        calls.append(args[0])
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_guard, "git", git_call)
    with pytest.raises(SystemExit) as result:
        git_guard.run_action(action, REPO, tmp_path)
    assert result.value.code == exit_code
    assert calls == (["push"] if command == "push" and not enforced else [])
    assert ("report-only" in capsys.readouterr().out) is (exit_code == 0)
