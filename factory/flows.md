# Work flows

DRAFT, step 1 of the factory definition. Two flows share the same phases (see `constitution.md`) but differ in how many gates need the owner.

## 1. Classification

The `intake-analyst` proposes a flow; the owner confirms it in Slack (one click) until we trust the classifier. The owner can force a flow when creating the task.

A work item is **simple** only if ALL of these hold:

- Type is `bug`, `chore`, `docs`, or a small `feature`/`issue`.
- Touches few files (target: at most ~5 files, ~150 changed lines), inside one module.
- No change to architecture, public API/contracts, data model or migrations.
- No security, auth, secrets, billing, legal or infra impact.
- No new UX/UI behavior (copy or style fixes that follow existing patterns are fine).
- The acceptance criteria can be stated in 1-5 lines without open questions.
- Not in the repo's `ask_first` list.

Anything else is **complex**. When in doubt, complex.

### By input type

| Input | Default flow | Notes |
|---|---|---|
| Monitoring-detected bug, clear cause, easy fix | simple | Regression test that reproduces the bug is mandatory |
| Monitoring-detected bug, unclear cause | complex (starts with a diagnosis step) | `ci-doctor` or architect investigates first |
| GitHub Issue | classified by the checklist above | Issue body is mapped to the spec template |
| Task created by the owner in Slack | classified by the checklist above | The owner may force the flow |
| Scout / retro proposal | complex until the owner promotes it | Never starts by itself |

## 2. Simple flow ("fast lane")

Goal: reach a green PR with human input only at spec/AC approval and the final go-ahead (initial rollout). Gates are removed later, per section 7.

| # | Phase | Who | Human gate |
|---|---|---|---|
| 0 | Intake + classify | intake-analyst | none (the owner is only notified of the classification) |
| 1 | Mini-spec: goal + AC (Given/When/Then) + test cases, generated from the owner's free text | spec-writer | **The owner approves spec + AC** (initial rollout; see section 7) |
| 2 | Tests first (red) | qa-engineer | none |
| 3 | Implement until green, refactor | developer | none |
| 4 | Verify locally with the repo's verify command | developer | none |
| 5 | Review: code-reviewer + security-reviewer | independent agents | none |
| 6 | Certify | scrum-master | none |
| 7 | Open PR (per autonomy level) | release-manager | The owner's go-ahead while `supervised` |

Escalation to the complex flow: if the developer or any reviewer finds the change is bigger than classified (touches architecture, security, contracts, more files than the threshold), STOP, mark the item `reclassified: complex`, and restart from phase 1 of the complex flow keeping the work done.

## 3. Complex flow ("full lane")

Goal: same green PR, but the owner shapes the spec and plan before code exists.

| # | Phase | Who | Human gate |
|---|---|---|---|
| 0 | Intake + classify | intake-analyst | The owner confirms flow |
| 1 | Full spec from the template, open questions listed | spec-writer | **The owner approves spec + AC** |
| 2 | Plan: design, risks, files, slices; architecture / security / UX notes | architect | **The owner approves plan** (may be skipped for low-risk repos later) |
| 3 | Test design: every AC -> test cases -> failing tests | qa-engineer | none |
| 4 | Implement slice by slice, TDD | developer | none; blocked questions go to Slack |
| 5 | Architect post-check | architect | none |
| 6 | Review: code-reviewer + security-reviewer (+ UX review if UI) | independent agents | none |
| 6b | Second opinion (Codex), when enabled for the repo | external model | none; main session triages |
| 7 | Certify | scrum-master | none |
| 8 | Open PR | release-manager | The owner's go-ahead while `supervised` |
| 9 | Learn | docs-writer | none |

Max two review loops, then escalate (unchanged from the constitution).

## 4. What a "ready PR" means (both flows)

- Every acceptance criterion maps to at least one automated test, and the PR body shows that mapping.
- The tests were written before the implementation (red first) and are now green.
- The repo's verify command passes locally; CI is green where it applies.
- code-reviewer and security-reviewer returned PASS; scrum-master returned CERTIFIED.
- No file outside the spec's scope changed without a stated reason.

The factory never merges. Merging stays with the owner until a later, explicit decision (see `autonomy.md`).

## 5. Blocking and human interaction

A blocked item moves to status `blocked`, records the question in `state/escalations.md` and notifies the owner. The owner's answer re-enters the item at the phase that raised the block. The channel (Slack first, Telegram as fallback) is defined in the Slack step.

## 6. Portability constraints (apply to every later step)

- The orchestration runs from Python and bash scripts; no PowerShell-only code, no hard-coded Windows paths.
- Configuration comes from environment variables or the registry, never from the machine layout. Repo clones resolve through `local_clone` in the registry.
- Everything is meant to be packaged (container) so the whole stack can be rebuilt on another host and OS.
- Starts on a workstation; target is an always-on server.

## 7. Removing human gates in the simple flow

Gates are removed one at a time, never together, and only by the owner's recorded decision. Order of candidates: (1) spec/AC approval, (2) PR go-ahead (still no merge).

The full procedure, with the evidence thresholds, shadow mode, sample audits, demotion triggers and the list of gates that never relax, is in `autonomy.md`. The numbers first proposed here (20 items, 4 weeks, 95% approved unedited) are superseded: 20 items with no misses proves only a miss rate below about 14%, so `autonomy.md` asks for 30 items (Tier 1) and 60 items (Tier 2) with no material miss. The data comes from the events log (Slack approve, edit and reject actions are logged as `gate` events).

## 8. Phase 2 in detail: Plan (complex flow)

Output: the plan in the dossier, following `factory/templates/plan.md`. Input: the spec approved by the owner (phase 1 closed). Subagents cannot call each other, so the main session runs every step below and passes files between agents.

### Steps

| # | Step | Who | Output |
|---|---|---|---|
| 2.1 | Context load: read the repo's `CLAUDE.md`/`AGENTS.md`, architecture docs, and the code areas named in the spec | architect | Notes in the plan, sections 1 and 3 |
| 2.2 | Draft the plan: design, contracts, data, quality checklists, test plan, slices, risks, rollback | architect | Plan v1, status `draft` |
| 2.3 | Plan lint (script, no AI): every section present or `N/A: reason`; every AC has at least one test row; every slice names its tests, files and a "done when"; no unresolved questions unless flagged | `scripts/plan_lint.py` | PASS or list of gaps; gaps go back to 2.2 |
| 2.4 | Plan review, independent of the author: security-reviewer reads the plan (threat view of sections 4, 5.2 and 8); the code-reviewer reads it for design soundness and simplicity; a UX check is added when the plan has a section 5.3 | security-reviewer, code-reviewer (plan mode, read-only) | PASS or BLOCK with findings |
| 2.5 | Revise: architect resolves findings, or records why a finding is not applied. Max two loops, then escalate | architect | Plan v2 |
| 2.6 | Optional second opinion on the plan from the other model family (Codex), only for repos with `second_opinion` enabled and only for items with design risk | `scripts/second_opinion.py` (plan mode, to be added) | Advisory notes, triaged by the main session |
| 2.7 | Present to the owner in the Slack thread: summary card (goal, chosen design in 5 lines, contracts and data touched, slices, top risks, open questions with recommendations) plus a link to the full plan | main session | Message awaiting the owner |
| 2.8 | The owner decides: **approve**, **approve with edits** (free text, architect applies them and re-lints), **reject with comment** (back to 2.2), or **send back to spec** (scope or AC are wrong) | Owner | Plan status `approved by the owner` |
| 2.9 | Freeze: the approved plan version is recorded in the dossier and in `events.jsonl`; later changes follow section 14 of the template | main session | Gate passed |

### Rules

- The architect never writes product code. The plan names tests and slices; qa-engineer and developer execute them in later phases.
- A plan that discovers the spec is wrong or incomplete does not patch the spec itself; it sends the item back to phase 1 with the reason.
- Anything in the repo's `ask_first` list, or touching workflows, infra, secrets, billing, live migrations or real data, stops the plan at 2.2 and escalates to the owner before any further work.
- If the plan shows the item is larger than expected, it proposes splitting it into several work items, each with its own spec, instead of one oversized plan. The owner decides the split.
- If the design has two defensible options with real trade-offs, the plan presents both with a recommendation and the owner chooses at 2.8, instead of the architect deciding silently.
- Review findings and the owner's edits are kept in the dossier, so the retro can measure how often plans needed rework.

### Gate to leave the phase

Plan lint PASS, plan review PASS, no open `[NEEDS CLARIFICATION]`, and the owner's approval recorded. Then phase 3 (test design) starts from the plan's test table.

### Events

`phase: plan`, one event per step 2.1 to 2.9 (`started`/`done`/`blocked`). The owner's approve, edit and reject actions are logged with the plan version, so the approval rate can be measured later (section 7).

### Repeated spec send-backs

If the plan (or a later phase) sends the same spec back to phase 1 two times in a row, the factory stops the loop instead of trying again:

1. The item moves to status `blocked-spec`; no agent works on it.
2. A Slack alert in the item's thread asks for human intervention. It includes the reasons given each time the spec was sent back, what changed between versions, and the architect's view of the root cause (for example: unclear goal, missing domain knowledge, conflicting constraints, oversized scope).
3. The owner reviews the situation before the item returns to phase 1. His answer is one of: clarified input (a new or edited task request), split the item, change the approach, or cancel.
4. The returned item restarts at phase 1 with the owner's guidance attached to the dossier. The counter resets only after that human review.

The threshold of two consecutive send-backs is a proposal; the owner may change it. The same rule applies at later phases whenever an item is sent back to the spec.

### Approval policy (current and future)

the owner approves every plan in the complex flow. The recommendation is to keep this gate for the whole initial rollout and to review it with the same measurement as in section 7 (plans approved without edits, and plans that later caused rework or review loops). Relaxing it for low-risk repos is a later, recorded decision.
