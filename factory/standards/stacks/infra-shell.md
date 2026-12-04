# Stack profile: shell, CI workflows and infrastructure as code

Applies to registry tags `bash`, `github-actions`, `opentofu`, and to PowerShell scripts, YAML and deploy manifests anywhere (example-ci, example-service's `deploy/`, `scripts/` and OpenTofu, the factory's own scripts). **Almost all of this is `ask_first` territory:** changes to `.github/workflows`, cloud infrastructure, runners, billing or secrets are escalated to the owner before any work. The rules below say how to do it well once approved, and how to review it.

## Work model

- **No compiler, little safety net.** A script fails at runtime, often in someone else's environment. Safety comes from strict modes, linters, dry runs and idempotence.
- **Idempotent and re-runnable.** Running a script or an apply twice must be safe; anything destructive is explicit and confirmed.
- **Portable.** The stack must be movable to another host and operating system. Prefer POSIX shell or Python for orchestration; PowerShell scripts that are Windows-specific are marked as such and have a portable equivalent planned where the factory depends on them.
- **Declarative over imperative** for infrastructure; changes are planned before applied. `tofu apply` is never run without the owner's explicit OK; `plan` output is attached to the item.
- **Verification** is syntax checks, linters and dry runs; real execution against live systems is out of scope for agents.

## Default verify shape

`bash -n` and `shellcheck` on shell scripts; PSScriptAnalyzer on PowerShell; `yamllint` and `actionlint` on workflows; `tofu fmt -check` and `tofu validate` on OpenTofu; secret scan. Use the repo's `verify` command from the registry (example-ci: `bash -n runner/setup-wsl-runner.sh; yamllint .github/workflows`).

## Rules

| Id | Rule | Sev | Check |
|---|---|---|---|
| IAC-01 | Changes to workflows, infrastructure, runners, billing or secrets are `ask_first`: stop and escalate before the work | B | review |
| IAC-02 | Shell scripts start with strict mode (`set -euo pipefail` for bash), quote every expansion, and pass shellcheck | M | tool |
| IAC-03 | No `eval`, no building commands from untrusted strings, no `curl \| sh` | B | tool, review |
| IAC-04 | Temporary files through `mktemp`, cleaned up with a `trap`; no predictable `/tmp` names | M | review |
| IAC-05 | No hard-coded absolute paths, user names or host names; paths from arguments, environment or the registry | M | review |
| IAC-06 | Scripts are idempotent; destructive steps need an explicit flag; a `--dry-run` exists for anything that changes state | M | review |
| IAC-07 | Exit codes are meaningful; errors go to stderr; failures are not hidden by an unconditional "or true" fallback without a comment | M | review |
| IAC-08 | Workflows declare minimal `permissions:`; third-party actions pinned by commit SHA; no secrets in logs; no untrusted code executed with secrets (`pull_request_target`); self-hosted runners treated as untrusted by default | B | review, tool |
| IAC-09 | Workflow inputs and expressions are not interpolated into shell directly (script injection); pass them through environment variables | B | tool, review |
| IAC-10 | IaC: resources least-privilege, encrypted at rest, no public exposure by default, tagged; state and secrets never in git | B | review |
| IAC-11 | IaC changes carry a `plan` output; no `apply` by an agent; changes that destroy or replace resources are called out in the plan | B | review |
| IAC-12 | Versions pinned (tool versions, images by digest, provider versions) so runs are reproducible | M | review |
| IAC-13 | Cost impact of new resources or runner minutes is stated in the plan (billing is `ask_first`) | M | plan |
| IAC-14 | PowerShell: `Set-StrictMode`, `$ErrorActionPreference = 'Stop'`, no `Invoke-Expression`, approved verbs; Windows-only scripts are flagged for portability | M | tool, review |
| IAC-15 | Scripts that touch secrets read them from the environment or a secret store, never print them, and never write them to files in the repo | B | review |
| IAC-16 | Tests where feasible: `bats` or equivalent for logic, a dry-run check for state changes | m | review |

## Review emphasis

Quoting and injection, idempotence, least privilege, pinned versions, secret handling, and portability of anything the factory itself depends on.
