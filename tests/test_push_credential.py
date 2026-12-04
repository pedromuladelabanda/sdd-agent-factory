import base64
import os
import subprocess

import pytest

import git_guard
import push_credential as pc

TOKEN = "ghp_" + "a" * 36
POSIX = os.name != "nt"


def write_token(tmp_path, text=TOKEN + "\n", mode=0o600):
    f = tmp_path / "cred" / "push-token"
    f.parent.mkdir(exist_ok=True)
    f.write_text(text, encoding="utf-8")
    if POSIX:
        f.chmod(mode)
    return f


def test_loads_a_clean_token_and_repr_hides_it(tmp_path):
    cred = pc.load_credential(str(write_token(tmp_path)))
    assert cred.token == TOKEN
    assert TOKEN not in repr(cred)
    assert cred.permissions_verified is POSIX


@pytest.mark.parametrize("text", ["", "   \n", "two words", "a\nb", "x" * 600])
def test_rejects_malformed_token_files(tmp_path, text):
    with pytest.raises(pc.CredentialError) as exc:
        pc.load_credential(str(write_token(tmp_path, text)))
    assert TOKEN not in str(exc.value)


def test_rejects_relative_and_missing_paths(tmp_path):
    with pytest.raises(pc.CredentialError):
        pc.load_credential("push-token")
    with pytest.raises(pc.CredentialError):
        pc.load_credential(str(tmp_path / "nope"))


def test_rejects_a_file_inside_a_forbidden_root(tmp_path):
    f = write_token(tmp_path)
    with pytest.raises(pc.CredentialError, match="outside"):
        pc.load_credential(str(f), forbidden_roots=[tmp_path])


@pytest.mark.skipif(not POSIX, reason="POSIX permission bits")
@pytest.mark.parametrize("mode", [0o640, 0o604, 0o644, 0o660])
def test_rejects_group_or_world_readable(tmp_path, mode):
    with pytest.raises(pc.CredentialError, match="chmod 600"):
        pc.load_credential(str(write_token(tmp_path, mode=mode)))


@pytest.mark.skipif(not POSIX, reason="symlinks and O_NOFOLLOW")
def test_rejects_a_symlink(tmp_path):
    real = write_token(tmp_path)
    link = tmp_path / "link"
    link.symlink_to(real)
    with pytest.raises(pc.CredentialError):
        pc.load_credential(str(link))


@pytest.mark.parametrize("url", [
    "https://github.com/example-owner/example-service.git",
    "https://GitHub.com/example-owner/example-service",
    "https://github.com:443/example-owner/example-service",
])
def test_allows_https_github(url):
    pc.check_remote(url)


@pytest.mark.parametrize("url", [
    "git@github.com:example-owner/example-service.git",
    "ssh://git@github.com/example-owner/example-service.git",
    "http://github.com/example-owner/example-service",
    "https://evil.example/example-owner/example-service",
    "https://github.com.evil.example/x/y",
    "https://user:pw@github.com/x/y",
    "https://github.com:8443/x/y",
    "/tmp/local/repo",
    "",
])
def test_refuses_other_remotes(url):
    with pytest.raises(pc.CredentialError):
        pc.check_remote(url)


def test_env_drops_ambient_identity_and_injection():
    base = {"PATH": "/usr/bin", "gh_token": "other", "GITHUB_TOKEN": "other", "GIT_ASKPASS": "/x", "SSH_AUTH_SOCK": "/s",
            "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "url.x.insteadOf", "GIT_CONFIG_VALUE_0": "y", "HOME": "/home/a"}
    env = pc.git_push_env(base, pc.Credential(TOKEN, True))
    for key in ("gh_token", "GITHUB_TOKEN", "GIT_ASKPASS", "SSH_AUTH_SOCK"):
        assert key not in env
    assert env["GIT_CONFIG_COUNT"] == "2" and env["GIT_CONFIG_KEY_0"] == "credential.helper"
    assert env["GIT_CONFIG_VALUE_0"] == ""
    assert env["GIT_CONFIG_KEY_1"] == "http.extraheader"
    header = base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode()
    assert env["GIT_CONFIG_VALUE_1"] == f"Authorization: Basic {header}"
    assert "url.x.insteadOf" not in env.values() and env["PATH"] == "/usr/bin"
    assert env["GIT_TERMINAL_PROMPT"] == "0" and env["GIT_CONFIG_GLOBAL"] == os.devnull


def test_gh_env_uses_only_the_file_token():
    env = pc.gh_env({"GH_TOKEN": "other", "GITHUB_TOKEN": "other", "PATH": "/bin"}, pc.Credential(TOKEN, True))
    assert env["GH_TOKEN"] == TOKEN and "GITHUB_TOKEN" not in env


def test_scrub_removes_token_and_header_form():
    cred = pc.Credential(TOKEN, True)
    header = base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode()
    out = cred.scrub(f"fatal: {TOKEN} bad; Authorization: Basic {header}")
    assert TOKEN not in out and header not in out


def test_guard_is_unchanged_without_a_credential(monkeypatch, tmp_path):
    monkeypatch.delenv(pc.CREDENTIAL_ENV, raising=False)
    assert git_guard.configured_credential(tmp_path) is None


def test_guard_refuses_a_bad_credential_file(monkeypatch, tmp_path):
    monkeypatch.setenv(pc.CREDENTIAL_ENV, str(tmp_path / "missing"))
    with pytest.raises(pc.CredentialError):
        git_guard.configured_credential(tmp_path / "work")


def test_guarded_push_uses_the_token_and_refuses_non_https(monkeypatch, tmp_path):
    calls = []

    def fake_git(workdir, *args):
        return subprocess.CompletedProcess(args, 0, stdout=URL[0] + "\n", stderr="")

    def fake_run(argv, cwd, **kw):
        calls.append((argv, kw.get("env")))
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    URL = ["https://github.com/example-owner/example-service.git"]
    monkeypatch.setattr(git_guard, "git", fake_git)
    monkeypatch.setattr(git_guard, "run_tool", fake_run)
    monkeypatch.setattr(git_guard, "tool_path", lambda name, workdir: "/usr/bin/" + name)
    monkeypatch.setattr(git_guard, "tool_env", lambda workdir: {"PATH": "/usr/bin", "GH_TOKEN": "ambient"})
    cred = pc.Credential(TOKEN, True)

    git_guard.guarded_push(tmp_path, "feature/x", cred)
    argv, env = calls[0]
    assert argv[1:] == ["push", "-u", "origin", "feature/x:feature/x"]
    assert "GH_TOKEN" not in env and "Authorization: Basic" in env["GIT_CONFIG_VALUE_1"]

    URL[0] = "git@github.com:example-owner/example-service.git"
    with pytest.raises(pc.CredentialError):
        git_guard.guarded_push(tmp_path, "feature/x", cred)
    assert len(calls) == 1, "no push is started for a non-https remote"
