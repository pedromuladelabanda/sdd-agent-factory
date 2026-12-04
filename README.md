# sdd-agent-factory

A control plane for running AI coding agents with **spec-driven, test-first discipline and hard guardrails**. The agents can do the work. They cannot push to a protected branch, merge, touch workflows or infrastructure, or act on text they found in an issue or a log.

It is extracted from a personal setup that orchestrates several private repositories. It is young, it has one author and no other users yet, and parts of it are opinionated (Claude Code, Spec Kit, a Windows-first guard that also runs on POSIX). Treat it as a worked example and a set of reusable parts, not a finished product.

## What is in it

**Guards written as code, not as prompts** (`scripts/`, about 685 tests)

| Script | What it enforces |
|---|---|
| `git_guard.py` | The only way an agent pushes a branch or opens a PR. Checks the branch name, protected branches, secrets in the diff, workflow and infrastructure changes, that verification ran on this exact commit, and the repo's `ask_first` list. Never forces, never merges. Secrets are never printed. |
| `push_credential.py` | Optional. With `FACTORY_PUSH_CREDENTIAL_FILE` set, the guard pushes with a token read from that file and strips every ambient credential from the child process. It only helps if the agent's account cannot read the file (see `factory/gitflow.md`). |
| `tdd_gate.py` | Red must be red for the right reason (an assertion failed, not an import error), green must be green with no skipped acceptance tests, and the tests must be unaltered since the red commit. |
| `plan_lint.py` | Mechanical check of a plan against the template: sections present, no placeholders, every acceptance criterion mapped to a test. |
| `headless_policy.py` + `config/runner-settings.json` | What an unattended agent may run. Push, merge, `rm -rf`, network tools and secret paths are denied. |
| `registry_policy.py`, `validate_registry.py` | Autonomy levels and gates per repo, validated. The factory measures and recommends; it never raises its own autonomy. |
| `gate_record.py`, `log_event.py` | Every gate decision and phase is an event in an append-only log, so autonomy can be raised on evidence. |

**Untrusted-input pipeline** (`scripts/inbox.py`, `ingest_github.py`, `sanitize.py`, `.claude/agents/triage-extractor.md`, `factory/inputs.md`)

Text from issues, alerts and logs is treated as data. It is sanitised, then read only by a quarantined extractor agent that has no shell, no network and no repository access, and that can only write a structured task request. Everything downstream works on that structure. The sanitiser is explicitly not trusted on its own; the quarantine is the main control.

**Process** (`factory/`, `.claude/`)

- A constitution, two flows (simple and complex), templates for spec and plan, TDD definition of green, gitflow, an autonomy ladder with shadow mode, and a standards set.
- 14 role agents (intake, spec, architect, developer, QA, code, security and UX reviewers, release, scrum-master, and more) and skills such as `factory-sdd-cycle`, `factory-gate`, `factory-pr`.
- Independence rule: no agent reviews its own work.

## Quick start

```bash
python -m pip install pytest pyyaml
python scripts/validate_registry.py
python -I -m pytest tests -q
```

Then edit `registry/repos.yaml` to list your own repositories, and `CLAUDE.md` to set the owner's language. Open the folder in Claude Code and use `/factory <request>`. Start every repo at `observe` or `supervised`.

## Not included

A Slack bot, a Telegram notifier, a dashboard and voice-note intake exist in the original setup and are left out here. The registry still accepts `notify: slack | telegram` as values, and `factory-escalate` and `release-manager` call "your notify command", which you provide. The guards expect the control-plane repo to be named `software-factory` in the registry.

## Limits you should know

- Guards reduce risk; they are not a sandbox. Run agents in a disposable environment with least-privilege tokens.
- The prompt-injection controls are layered mitigations, not a proof.
- Several documents were written for one owner's repos. Example repos replace them, and some wording may still show it.

## License

Apache-2.0, see `LICENSE`.
