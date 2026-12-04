# Plan template

DRAFT. Written by the `architect` into the work item dossier (`state/runs/<repo>/<slug>.md`, section "Plan"), after the spec is approved and before any test or code exists.

Legend: **S** = required in the simple flow (one line is enough), **C** = required in the complex flow, **C+** = complex flow only. Never leave a section empty: write `N/A: <reason>`.

---

## 0. Header (S, C)
- Work item slug, repo, flow (simple | complex), spec link and spec version the plan answers to.
- Branch name (per gitflow), base branch, plan author, date, plan version.
- Status: `draft | approved by the owner | superseded`.

## 1. Understanding (S, C)
- Goal in one or two sentences, in the architect's own words, to prove the spec was understood.
- In scope / out of scope (copied from the spec; flag any mismatch).
- Assumptions made. Each assumption is either confirmed by evidence (cite file) or listed as an open question.

## 2. Open questions and blockers (S, C)
- Questions for the owner, each with the architect's recommended answer and what depends on it.
- Anything that triggers escalation by the constitution (`ask_first` item, legal doubt, infra, secrets, real data). If present, the plan stops here.

## 3. Current state (C)
- Relevant modules, entry points, data flow today, with file paths.
- Repo rules that apply (from its `CLAUDE.md` / `AGENTS.md` / architecture docs), quoted by reference, not copied.
- Existing code to reuse; existing patterns to follow. Prefer reuse over new abstractions.

## 4. Design (S: short, C: full)
- Chosen approach and why it is the simplest that satisfies the spec.
- Alternatives considered and why rejected (C+, at least one for any decision that is costly to reverse).
- Component and data-flow description; a small diagram only when it clarifies (C+).
- Public contracts touched: API endpoints, events, DTOs, CLI flags, config keys. For each: before, after, compatibility (breaking or not), versioning (C).
- Data model and migrations: schema changes, backfill, rollback of the migration, behaviour on live data (C). Migrations on live DB are `ask_first`.
- Error handling and failure modes: what fails, how it is detected, what the user sees (C).
- Performance and scalability: expected load, hot paths, complexity risks (C+).
- Observability: logs, metrics, alerts added or changed, so a monitoring-detected regression can be traced (C).

## 5. Quality attributes checklists (C; S only the items that apply)

### 5.1 Architecture
- Respects layer boundaries and dependency direction of the repo.
- No new dependency, or each new dependency justified (license, size, maintenance, alternatives).
- No speculative abstraction; no duplication of existing helpers.
- Consistent naming and structure with neighbouring code.

### 5.2 Security
- Trust boundaries and untrusted inputs identified; validation and encoding at each.
- Authentication and authorisation impact (who can call what).
- Secrets handling: none in git, none in logs.
- Data exposure and privacy (personal or legal data); retention.
- Dependency and supply-chain risk of any new package.
- Abuse cases: what a hostile or careless user could do with the new behaviour.
- Result: "needs security-reviewer focus on: ..." (list).

### 5.3 UX and UI (when the work item touches user-visible behaviour)
- Affected screens, flows and states: loading, empty, error, success, offline.
- Reuse of the existing design system and components; any new pattern needs the owner's OK.
- Copy and i18n, accessibility (keyboard, contrast, labels, screen reader), responsive behaviour.
- Link to mockups or the spec's UX section.

### 5.4 Compatibility and operations
- Backward compatibility, feature flags, rollout order, config or environment changes.
- Affects CI, build, deploy or infra? If so, `ask_first` applies.

## 6. Test plan (S: short, C: full). Drives TDD
- Traceability table, one row per acceptance criterion:

  | AC id | Test case(s) | Level (unit / integration / e2e / contract) | Where (file) | Notes (fixtures, mocks, data) |
  |---|---|---|---|---|

- Every AC has at least one row; an AC without a test needs a stated reason.
- Negative and edge cases beyond the ACs: invalid input, boundaries, permissions, concurrency, failure of dependencies (C).
- Bug fixes: the first test reproduces the bug and must fail before the fix (S, C).
- Regression risk: existing tests that may break or need to change, and why.
- Test data: synthetic only; never real or sample real data.
- Order of work: tests are written first and must be seen failing for the right reason (red) before implementation starts.

## 7. Slices and task list (S: one slice, C: ordered)
Each slice is one reviewable commit, small enough to revert alone, and leaves the repo green.

| # | Slice | Tests first (AC ids) | Files to touch | Depends on | Done when |
|---|---|---|---|---|---|

- Order slices so the riskiest or most uncertain comes first.
- Per slice: red test, minimal code to green, refactor, run the repo verify command, commit.
- Commit message convention follows the gitflow document.

## 8. Boundaries (S, C)
- Files and areas that MUST NOT change.
- Expected size: files and lines. If the real change will exceed the simple-flow threshold, the plan reclassifies the item to complex and says so.

## 9. Risks and mitigations (S: top 1-3, C: full table)

| Risk | Likelihood | Impact | Mitigation | Detection |
|---|---|---|---|---|

## 10. Rollback and recovery (C)
- How to undo the change (revert of the PR, flag off, migration down) and what data is affected.

## 11. Verification (S, C)
- The exact repo verify command and any extra commands (build, lint, mutation, e2e).
- Expected result per command. The developer must paste real output in the dossier, not a claim.

## 12. Review focus (C)
- What the code-reviewer should check hardest, and what the security-reviewer should check hardest.
- Points where the architect expects the post-check to compare the diff against this plan (contracts, boundaries, slice list).

## 13. Definition of done (S, C)
- All ACs have a passing test written first; verify command green; CI green where it applies.
- Plan deviations are either absent or recorded with a reason and accepted by the architect.
- Docs and changelog updates listed, if any.
- Reviews PASS, scrum-master CERTIFIED, PR body maps AC -> test.

## 14. Approval and change log (C)
- The owner's approval (who, when, channel) before phase 3 starts. In the simple flow no approval is needed.
- Plan changes after approval: date, what changed, why. A change that alters scope, contracts or AC sends the item back to the spec phase.
