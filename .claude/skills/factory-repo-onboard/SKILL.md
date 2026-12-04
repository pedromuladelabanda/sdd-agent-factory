---
name: factory-repo-onboard
description: Add or refresh a repository in registry/repos.yaml by reading its own rules, stack, SDD method, CI and verify command, and produce its standards gap report. Use when a new repo should join the factory or a repo's setup changed.
---

# Onboard a repository

1. Confirm the repo is attached to the session (GitHub MCP tools work on it) and cloned. If not, ask the owner to attach it; do not work around a denied attach.
2. Read, in order: `CLAUDE.md`, `AGENTS.md`, `README.md`, `.github/workflows/*`, `_bmad-output/project-context.md`, `.specify/memory/constitution.md`, architecture and ADR documents, package and build files. Never print secrets or raw sample data.
3. Determine and record in `registry/repos.yaml` (the comments at its top explain each field; every repo inherits the `defaults` block, so set only what differs):
   - `default_branch`, `integration_branch` (check `git branch -a`; if a `CLAUDE.md` names one, use it), `branch_pattern` if the repo has its own, `merge_strategy` only if it is not `merge`, `pr_template` if present
   - `sdd`: `bmad` (has `_bmad`), `speckit` (has `.specify`), or `none`
   - `stack`, `verify` (the real command, validated by running it once if cheap), `ci`
   - `ask_first`: everything its docs say needs the owner's approval
   - `native_team` if it ships agents or commands of its own
   - `standards`: `core` plus the profiles that apply (`python`, `java`, `typescript`, `csharp-unity`, `infra-shell`), by the mapping in `factory/standards/README.md` section 6
   - `design_reference`: a design or UX document if one exists, a game design document for games, or `existing UI`; omit it for repos without a user interface
   - `tdd`: `test_command`, `report_format` (junit, tap, json or text), `ac_tag_convention`, `ignore_markers`; omit the block if the repo has no tests yet (the TDD gate is then unavailable, and say so)
   - `slack.visibility`: `summary_only` when the repo holds client, legal or personal data or has legal risk; otherwise leave the default
   - `autonomy: observe` for a new repo, and **every gate `manual`** (the defaults). Raising either is the owner's decision
4. Write the **standards gap report** to `state/standards-gap/<repo>.md` (format of the existing reports there): which recommended tools exist (formatter, linter, type checker, test runner, dependency audit, secret scan, architecture tests, CI on pull requests, branch protection) and which are missing, with the standards each affects and a proposed `chore` item. Say how you checked (read-only inspection of config files, no tool run) so "not found" is not mistaken for "absent".
5. Check whether `develop`, `staging` and `main` are protected on GitHub and report the answer; do not change repo settings.
6. Run `python3 scripts/validate_registry.py` and fix errors.
7. Append the decision to `state/decisions.md` and log an event (`phase: intake`).
