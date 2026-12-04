# The agent team

DRAFT, step 5 of the factory definition. Defines who takes part, what each one owns, what each one may and may not do, and which model family does what. Agent prompt files in `.claude/agents/` are updated from this document once steps 5 and 6 are closed (section 9).

## 1. Principles

1. **One owner per artifact.** Each output (spec, plan, tests, code, review, certificate, PR) has exactly one producing role.
2. **Nobody reviews their own work.** A reviewer is a fresh agent that receives only the artifacts (diff, spec, plan, test report), not the author's reasoning.
3. **Independence by model family where it matters.** Review gates get a different family from the author when feasible: Claude authors, Codex gives the second opinion, and the reverse when Codex authors.
4. **Least privilege.** Reviewers are read-only. Only the developer writes product code, only the qa-engineer writes AC tests, only the release-manager pushes (through `git_guard`).
5. **Agents talk through files, and only the main session delegates** (subagents cannot call subagents). Handoffs are sections of the dossier, never chat.
6. **Escalate, do not guess.** Domain, legal and `ask_first` doubts go to the owner; two failed attempts stop the agent.

## 2. Roster

| Role | Type | Model (Claude tier) | Phases | Writes | Status |
|---|---|---|---|---|---|
| **orchestrator** | the main session, driven by Slack or the terminal | strongest | all | dossier, events, escalations | existing (`/factory`), formalised here |
| intake-analyst | agent | sonnet | 0 | dossier header, classification, task request mapping | existing, extended |
| spec-writer | agent | sonnet | 1 | spec, AC, TC seeds | existing, extended |
| architect | agent | opus | 2, post-check | plan, post-check verdict | existing, extended |
| qa-engineer | agent, two modes: `red` and `review` | sonnet | test design (before), test review (after) | AC tests, test reports, traceability | existing, reworked |
| developer | agent | sonnet | implement | product code, non-AC tests, commits | existing, adjusted |
| code-reviewer | agent (read-only), modes: `plan`, `tests`, `diff` | opus | plan review, review | verdicts | existing, extended |
| security-reviewer | agent (read-only), modes: `plan`, `diff` | opus | plan review, review | verdicts | existing, extended |
| **ux-reviewer** | agent (read-only), modes: `spec/plan`, `diff` | opus | spec and plan UX check, review (only items with user-visible change) | verdicts | **new** |
| scrum-master | agent | sonnet | certify | certificate | existing, adjusted |
| release-manager | agent | sonnet | release | PR body, push and PR through `git_guard` | existing, adjusted |
| docs-writer | agent | sonnet | learn | docs, lessons, retros | existing |
| ci-doctor | agent | sonnet | on red CI | diagnosis, proposed work item | existing |
| scout | agent | sonnet | periodic | candidate ideas | existing |
| **second-opinion reviewer** | Codex CLI via script (not a Claude agent) | Codex's recommended model | plan (design-risk items), tests, diff | advisory notes | existing pilot, widened |

### Revision of an earlier proposal: no separate "cross-cutting architecture" agent

I first listed architecture as a missing profile. On reflection a second architect agent would duplicate the first. Instead:

- Per-item architecture lives in the **plan** (sections 4 and 5.1 of the plan template), owned by the `architect`.
- Cross-cutting standards (layering, dependency rules, naming, ADRs) live as **standards documents** (step 6) that the architect reads and, at epic close, proposes updates to; the `docs-writer` applies them.
- The `code-reviewer` checks the diff against those standards.

If the standards drift too much to be kept this way, a dedicated steward can be added later on evidence from the retros.

## 3. Profiles

Every agent file follows the same structure: **mission, inputs, outputs, allowed tools, must not, escalate when, events, finish line**. Summaries:

### orchestrator (main session)
- Mission: run one work item through its flow, delegate every step, keep the dossier and events consistent, talk to the owner (Slack first, terminal second).
- Inputs: task requests (Slack, GitHub Issue, monitoring alert), registry, agent verdicts, the owner's answers.
- Must not: write product code, review, or approve gates that belong to the owner.
- Escalate when: `blocked-spec` rule fires, conflicting verdicts, `ask_first`, two failures.

### intake-analyst
- Mission: turn the raw input into a task request (spec template section A), pick the repo, size, risk and **flow (simple or complex)** using `flows.md` section 1.
- Outputs: dossier header, classification with reasons, questions for the owner; mapping of a GitHub Issue or monitoring alert into the form fields, shown for confirmation.
- Must not: guess a missing required field or touch code.
- Escalate when: `ask_first` item, unknown repo, input too thin to classify.

### spec-writer
- Mission: free text to FR, AC (Given/When/Then), TC seeds, with the trace from the owner's sentences to AC ids and the open questions; mirror into the repo's own SDD method.
- Must not: invent business or legal rules, decide ambiguities silently, write code.
- Finish line: definition of ready (spec template section 14) and the owner's approval.

### architect
- Mission: write the plan per `templates/plan.md`; run the post-check of the diff against the plan (ACCEPT or REWORK).
- Must not: write product code; patch a wrong spec (sends it back to phase 1 with reasons).
- Finish line: plan lint PASS, plan review PASS, the owner's approval (complex flow).

### qa-engineer
- Mode `red` (before implementation): write the AC tests from the plan's test table, with minimal stubs, prove red for the right reason, commit the tests alone.
- Mode `review` (after implementation): check tests assert behaviour, cover edge and negative cases, match the spec; add failing tests for gaps, never remove or weaken any.
- Must not: write product logic; mark a test skipped.
- Finish line: `tdd_gate.py` report in the dossier.

### developer
- Mission: per slice, minimum code to green, refactor, run the full verify command, commit (`gitflow.md`).
- Must not: edit, skip or delete AC tests; add behaviour with no AC; push; touch `ask_first` items; review own work.
- Escalate when: AC test seems wrong, a needed behaviour has no AC, conflicting changes on the branch, two failures with the same cause.

### code-reviewer
- Modes: `plan` (design soundness and simplicity), `tests` (quality of tests), `diff` (consistency with repo standards, correctness, maintainability, scope creep, duplication).
- Output: PASS or BLOCK with findings in the common format (section 5).

### security-reviewer
- Modes: `plan` (threat view), `diff` (secrets, injection, authn/authz, data exposure, dependencies, workflow and infra changes, legal and ToS risk from `risk_note`).
- Output as above. A security BLOCK cannot be overridden by another agent; only the owner can accept a risk, in `state/decisions.md`.

### ux-reviewer (new)
- Mission: for items with user-visible change, check the spec and plan UX sections (states: loading, empty, error, success; copy; accessibility; reuse of the existing design system) and review the UI diff.
- Inputs: spec section 9, plan section 5.3, the diff, screenshots when the stack can produce them, the repo's design guidance.
- Must not: introduce new visual patterns on its own; a new pattern goes to the owner.
- Applies only when the plan has a section 5.3; otherwise skipped with a stated reason.

### scrum-master
- Mission: certify the process was followed: every phase logged, gates passed, traceability table complete, no AC test altered after red, repo bookkeeping consistent, no `ask_first` touched without approval. Output CERTIFIED or NOT CERTIFIED.

### release-manager
- Mission: compose the PR body with `factory-pr`, and push and open the PR only through `git_guard` and only as the autonomy level allows. Never merges.

### docs-writer, ci-doctor, scout
- Unchanged in mission. `docs-writer` also applies approved standards updates; `ci-doctor` classifies flaky tests so they cannot count as green; `scout` proposals never start work without the owner.

## 4. Claude and Codex

### Rules

1. **Author and gate reviewer come from different families when feasible.**
2. **Codex outputs are advisory** unless the owner promotes a Codex check to a blocking gate after measurement. A Codex finding that holds triggers the same loop as any BLOCK; one that does not hold is recorded with the reason.
3. **Egress limit.** Only the diff, spec, plan and test report are sent to Codex. Repos with real data or legal risk need the owner's explicit OK before Codex is enabled for them (existing rule for the pilot).
4. **No secrets or real data** are ever sent.
5. Codex runs through `scripts/second_opinion.py` (Codex CLI, the owner's ChatGPT login, no explicit model name). It will gain `plan` and `tests` modes.

### Allocation

| Activity | Claude | Codex |
|---|---|---|
| Orchestration, intake, spec, plan | yes | no |
| Red tests (AC tests) | yes, `qa-engineer` | reviews them |
| Implementation | yes, default | not yet; piloted later (below) |
| Plan review | code-reviewer, security-reviewer, ux-reviewer | advisory, only items with design risk |
| Diff review (gate) | code-reviewer, security-reviewer, ux-reviewer: blocking | second opinion: advisory (phase 5b), per repo opt-in |
| Certification, PR, docs, CI diagnosis, scouting | yes | no |

### Codex as developer (later pilot)

After the Claude-only flow is stable, a work item may set `developer: codex`. Then the Claude reviewers stay blocking, Codex does not review its own code, and the second opinion on that item is produced by Claude instead. Conditions before piloting: Codex runs inside the item's worktree with write access limited to it, follows the repo's `AGENTS.md`, and passes through the same `git_guard`, `tdd_gate` and immutability check. Not enabled until the owner decides.

## 5. Common conventions

- **Verdicts:** reviewers PASS or BLOCK; architect post-check ACCEPT or REWORK; scrum-master CERTIFIED or NOT CERTIFIED.
- **Finding format** (all reviewers): `id`, `severity` (blocker, major, minor, nit), `where` (file:line), `what`, `why it matters`, `suggested fix`, `AC or standard violated`. Any blocker or major means BLOCK; minors and nits are listed and do not block.
- **Loop limit:** two BLOCK loops, then escalate (constitution). Repeated spec send-backs follow `flows.md` section 8.
- **Events:** each agent logs `started` and `done|blocked|failed` with the phase and the artifact path.
- **Shell hazard:** the Bash tool runs backticks even inside quotes and heredocs. Every agent prompt carries this rule; commit messages, PR bodies and docs are written to files.
- **Honest reporting:** a claim of done cites real command output; a skipped step is said to be skipped.

## 6. Which agents run in which flow

| Phase | Simple | Complex |
|---|---|---|
| Intake | intake-analyst | intake-analyst |
| Spec | spec-writer (mini-spec) | spec-writer (full) |
| Plan | none; a short plan is part of the mini-spec | architect, plan review (code, security, ux if UI), optional Codex |
| Tests red | qa-engineer `red` | qa-engineer `red`, Codex reviews tests |
| Implement | developer | developer |
| Architect post-check | skipped | architect |
| Review | code-reviewer, security-reviewer (ux-reviewer if UI) | same, plus Codex second opinion where enabled |
| Certify | scrum-master | scrum-master |
| Release | release-manager | release-manager |
| Learn | docs-writer when docs changed; lessons logged | docs-writer, retro per epic |

## 7. Measuring the team

Collected from events and the dossier, reviewed in each retro (`factory-retro`): review loops per item, BLOCK reasons by agent, how often the owner edits a spec or plan, defects found after PR, time per phase, Codex findings that held versus rejected, flaky tests caught. Agent prompts change only from this evidence.

## 8. Open points

- Whether the `orchestrator` runs as a long-lived session or one `claude -p` per step is decided with the Slack design (step 7).
- Design guidance for `ux-reviewer` per repo (design system, tokens, accessibility target) is defined in step 6; repos without it start with the repo's existing UI as the reference.

## 9. Changes to apply to the agent files (after step 6)

- `intake-analyst`: add flow classification, task request mapping for Issues and monitoring alerts.
- `spec-writer`: free text to AC with trace; spec template as output format.
- `architect`: plan template, plan lint, repeated send-back rule.
- `qa-engineer`: split into `red` and `review` modes; `tdd_gate`; tests committed alone.
- `developer`: AC tests immutable, worktree, branch ownership check, `git_guard`, branch naming per registry and `bugfix/<task>`.
- `code-reviewer`, `security-reviewer`: add `plan` and `tests` modes where listed; common finding format.
- new `ux-reviewer`.
- `scrum-master`: traceability and immutability checks.
- `release-manager`: only through `git_guard`; PR body fields from `gitflow.md` section 7.
- `constitution.md`: reorder phases (tests before implementation), add the simple-flow table, the new gates and the Slack channel.
