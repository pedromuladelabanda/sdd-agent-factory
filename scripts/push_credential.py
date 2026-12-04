#!/usr/bin/env python3
"""Push credential that only the guard reads (opt-in, factory/gitflow.md section 9).

Without this, the guard pushes with whatever credentials the agent's own user already has, so the guard is a policy
and not a lock: an agent could run `git push` itself. With FACTORY_PUSH_CREDENTIAL_FILE set, the guard:
  - reads a token from that file (never from the environment, never from argv);
  - drops every ambient credential from the child environment (GH_TOKEN, askpass, ssh agent, GIT_CONFIG_*, the
    user's global git config) so the pushing identity is the file's token and nothing else;
  - sends the token only to an https remote on an allowed host, as a request header held in the child's environment;
  - scrubs the token from anything it prints.

What this does NOT do: it cannot hide the file from the account that runs the agent. The file must be readable only
by another account (a service user, or a sandbox the agent cannot enter). On POSIX the guard checks owner and mode;
on Windows it cannot read ACLs, so permissions_verified is False and the isolation is yours to set up.
"""
import base64
import os
import stat
from collections.abc import Iterable, Mapping
from pathlib import Path
from urllib.parse import urlsplit

CREDENTIAL_ENV = "FACTORY_PUSH_CREDENTIAL_FILE"
ALLOWED_HOSTS = frozenset({"github.com"})
MAX_FILE_BYTES = 4096
MAX_TOKEN_CHARS = 500
# Variables that could carry another identity or change how git authenticates. Compared upper-cased.
AMBIENT = frozenset({
    "GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "GH_HOST",
    "GIT_ASKPASS", "SSH_ASKPASS", "SSH_AUTH_SOCK", "GIT_SSH", "GIT_SSH_COMMAND", "GIT_EXEC_PATH",
    "GIT_TEMPLATE_DIR", "GIT_PROXY_COMMAND", "GCM_CREDENTIAL_STORE", "XDG_CONFIG_HOME", "GH_CONFIG_DIR",
})


class CredentialError(RuntimeError):
    """The credential is missing, unsafe or aimed at a host it must not reach. Never carries the token."""


class Credential:
    """The token and whether its file permissions could be verified. repr never shows the token."""

    def __init__(self, token: str, permissions_verified: bool):
        self._token = token
        self.permissions_verified = permissions_verified

    def __repr__(self) -> str:
        return f"Credential(permissions_verified={self.permissions_verified})"

    @property
    def token(self) -> str:
        return self._token

    def scrub(self, text: str) -> str:
        """Remove the token, and its header form, from text the guard is about to print or log."""
        header = base64.b64encode(f"x-access-token:{self._token}".encode()).decode()
        return text.replace(header, "***").replace(self._token, "***")


def load_credential(path: str, forbidden_roots: Iterable[Path] = ()) -> Credential:
    """Read the token file or raise CredentialError. forbidden_roots: folders the file must not live under."""
    if not path or not os.path.isabs(path):
        raise CredentialError("the credential file must be an absolute path")
    resolved = Path(path).resolve()
    for root in forbidden_roots:
        try:
            resolved.relative_to(Path(root).resolve())
        except ValueError:
            continue
        raise CredentialError("the credential file must live outside the working copy and the guard folders")
    posix = os.name != "nt"
    flags = os.O_RDONLY | (getattr(os, "O_NOFOLLOW", 0) if posix else 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        raise CredentialError("the credential file cannot be opened") from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise CredentialError("the credential file must be a regular file")
        if info.st_size == 0 or info.st_size > MAX_FILE_BYTES:
            raise CredentialError("the credential file is empty or too large")
        if posix:
            if info.st_uid != os.geteuid():
                raise CredentialError("the credential file must belong to the user running the guard")
            if info.st_mode & 0o077:
                raise CredentialError("the credential file must not be readable by group or others (chmod 600)")
        raw = os.read(fd, MAX_FILE_BYTES + 1)
    finally:
        os.close(fd)
    token = raw.decode("utf-8", errors="replace").strip()
    if not token or len(token) > MAX_TOKEN_CHARS or any(ch.isspace() or ord(ch) < 32 for ch in token):
        raise CredentialError("the credential file must hold one token on one line")
    return Credential(token, permissions_verified=posix)


def check_remote(url: str) -> None:
    """The token goes only to https://<allowed host>/..., with no user info in the URL."""
    parts = urlsplit(url.strip())
    if parts.scheme != "https":
        raise CredentialError("the push remote must be an https URL when a push credential is configured")
    if parts.username is not None or parts.password is not None:
        raise CredentialError("the push remote URL must not carry user info")
    if (parts.hostname or "").lower() not in ALLOWED_HOSTS or parts.port not in (None, 443):
        raise CredentialError("the push remote host is not on the allowed list")


def clean_env(base: Mapping[str, str]) -> dict[str, str]:
    """base without ambient credentials and without any GIT_CONFIG_* injection."""
    return {k: v for k, v in base.items() if k.upper() not in AMBIENT and not k.upper().startswith("GIT_CONFIG")}


def git_push_env(base: Mapping[str, str], cred: Credential) -> dict[str, str]:
    """Environment for git push: ambient identity gone, the token sent as a header, no prompts, no user git config."""
    env = clean_env(base)
    header = base64.b64encode(f"x-access-token:{cred.token}".encode()).decode()
    env.update({
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": "credential.helper",
        "GIT_CONFIG_VALUE_0": "",
        "GIT_CONFIG_KEY_1": "http.extraheader",
        "GIT_CONFIG_VALUE_1": f"Authorization: Basic {header}",
    })
    return env


def gh_env(base: Mapping[str, str], cred: Credential) -> dict[str, str]:
    """Environment for gh: the token as GH_TOKEN and nothing else ambient."""
    env = clean_env(base)
    env.update({"GH_TOKEN": cred.token, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"})
    return env
