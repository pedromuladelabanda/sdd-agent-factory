#!/usr/bin/env python3
"""Cross-provider second-opinion review of a feature branch (phase 6b, advisory).

Usage: python3 scripts/second_opinion.py <repo> <slug> [--base BRANCH] [--spec FILE]

Runs the Codex CLI (OpenAI) over the branch diff and writes the result to
state/runs/<repo>/<slug>.second-opinion.md. It never replaces the Claude gate
(code-reviewer + security-reviewer); it only adds findings a different model family may catch.

Safety by design:
- Opt-in per repo: registry/repos.yaml must carry a `second_opinion` block.
- Egress is limited to the diff (and the optional spec file). Codex runs in an EMPTY temp
  directory with a read-only sandbox, so it cannot read the repo, .env files or secrets.
- Refuses oversized diffs instead of truncating silently.
"""
import argparse
import hashlib
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
MAX_DIFF_CHARS = 300_000

PROMPT = """You are an independent code reviewer. Another model already reviewed this change; your job is to find what it may have missed.
You only have the diff below (and optionally the spec). You cannot read the repository.

Review for: correctness bugs and unhandled edge cases; conformance with the spec's acceptance criteria;
tests that do not really cover the change; unrequested scope; security problems (secrets, injection, auth,
unsafe dependencies, data exposure).

Rules:
- Report only findings you can justify from the diff. Do not speculate about code you cannot see.
- Each finding: severity (high/medium/low), file:line, the failure scenario in one or two sentences.
- End with exactly one line: VERDICT: PASS or VERDICT: BLOCK.
- BLOCK only for a high-severity finding you are confident about.
"""


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("repo")
    p.add_argument("slug")
    p.add_argument("--base", help="base branch (default: repo integration_branch)")
    p.add_argument("--spec", help="optional spec file to include")
    a = p.parse_args()

    data = yaml.safe_load((ROOT / "registry" / "repos.yaml").read_text(encoding="utf-8"))
    repo = next((r for r in data["repos"] if r["name"] == a.repo), None)
    if repo is None:
        print(f"unknown repo: {a.repo}")
        return 2
    cfg = repo.get("second_opinion")
    if not cfg:
        print(f"{a.repo} has no 'second_opinion' block in the registry (opt-in); refusing")
        return 2
    # With a ChatGPT-account login Codex rejects explicit model names (checked 2026-11-19, CLI 0.166.0)
    # and picks its recommended model. `model` is only passed when the registry sets it (API-key use).
    model = cfg.get("model")
    clone = (ROOT / repo["local_clone"]).resolve()
    base = a.base or repo["integration_branch"]

    diff = subprocess.run(
        ["git", "-C", str(clone), "diff", f"{base}...HEAD"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if diff.returncode != 0:
        print(f"git diff failed: {diff.stderr.strip()}")
        return 2
    if not diff.stdout.strip():
        print("empty diff; nothing to review")
        return 2
    if len(diff.stdout) > MAX_DIFF_CHARS:
        print(f"diff is {len(diff.stdout)} chars (limit {MAX_DIFF_CHARS}); split the review, not sending")
        return 2

    parts = [PROMPT]
    if a.spec:
        parts += ["\n## Spec\n", Path(a.spec).read_text(encoding="utf-8")]
    parts += ["\n## Diff\n", diff.stdout]
    prompt = "".join(parts)

    out_dir = ROOT / "state" / "runs" / a.repo
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"{a.slug}.second-opinion.md"

    with tempfile.TemporaryDirectory() as tmp:
        last = Path(tmp) / "last-message.txt"
        work = Path(tmp) / "empty"
        work.mkdir()
        proc = subprocess.run(
            ["codex", "exec", *(["-m", model] if model else []), "-s", "read-only",
             "--skip-git-repo-check", "--ephemeral", "--ignore-rules",
             "-C", str(work), "-o", str(last), "-"],
            input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if proc.returncode != 0 or not last.exists():
            print(f"codex failed (exit {proc.returncode}): {proc.stderr.strip()[-500:]}")
            return 1
        answer = last.read_text(encoding="utf-8").strip()

    verdict = "UNKNOWN"
    for line in reversed(answer.splitlines()):
        if line.strip().upper().startswith("VERDICT:"):
            verdict = line.split(":", 1)[1].strip().upper()
            break

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    digest = hashlib.sha256(diff.stdout.encode("utf-8")).hexdigest()[:12]
    out_file.write_text(
        f"# Second opinion: {a.repo} / {a.slug}\n\n"
        f"- Provider: OpenAI via Codex CLI, model `{model or 'Codex default (ChatGPT account)'}`\n"
        f"- When: {stamp}\n"
        f"- Diff: `{base}...HEAD`, {len(diff.stdout)} chars, sha256 {digest}\n"
        f"- Scope: advisory; does not replace the Claude gate\n\n"
        f"{answer}\n",
        encoding="utf-8",
    )
    print(f"{verdict}\t{out_file}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
