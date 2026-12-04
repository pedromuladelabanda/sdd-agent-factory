# Spec template

DRAFT. Two layers:

1. **Task request** (section A): what the owner, a GitHub Issue or a monitoring alert provides. Short. This is the form behind the Slack `/task` command.
2. **Spec** (section B): written by the `spec-writer` from the request. This is the source of truth for plan, tests and code. It is then mirrored into the target repo's own SDD method (Spec Kit `spec.md` for every repo; a BMad story only while that repo has not migrated yet, see `registry/repos.yaml`); the factory never replaces a repo's method on its own. The canonical copy lives in the dossier `state/runs/<repo>/<slug>.md`.

Legend: **S** = required in the simple flow (a line is enough), **C** = complex flow, **C+** = complex only. Never leave a section empty: write `N/A: <reason>`.

---

# A. Task request (input)

| Field | Required | Notes |
|---|---|---|
| `repo` | yes | Name from `registry/repos.yaml` |
| `type` | yes | `feature` \| `bug` \| `chore` \| `docs` \| `refactor` \| `spike` |
| `title` | yes | One line, imperative |
| `source` | yes | `owner` \| `github-issue:<url>` \| `monitoring:<alert id or url>` \| `scout` |
| `problem_or_goal` | yes | What is wrong or wanted, and why it matters. Not the solution |
| `desired_outcome` | yes | What will be true when done, in the user's words |
| `acceptance_hints` | no | Free text, in the owner's own words: any "it must...", examples, edge cases. The form never asks for Given/When/Then. The spec-writer transforms it into AC (see rule below) |
| `context_links` | no | Issues, PRs, logs, designs, docs |
| `bug_evidence` | bug only | Steps to reproduce, expected vs actual, error text, first seen, environment. Structure only, never raw real data |
| `priority` | no | `low` \| `normal` \| `high` \| `urgent` (default normal) |
| `flow` | no | `auto` (default) \| `simple` \| `complex`. The owner may force it |
| `constraints` | no | Deadlines, things not to touch, required approach |

**Free text to AC.** The spec-writer derives the FRs and AC from `problem_or_goal`, `desired_outcome` and `acceptance_hints`:
- Each statement becomes one or more FR and AC in Given/When/Then; vague wording is turned into an observable check or a question.
- It adds the negative and edge ACs the text did not mention, and marks them `suggested` so the owner can drop them.
- It shows a trace "your sentence -> AC ids" so the owner can verify nothing was lost or invented. Anything it had to assume becomes a `[NEEDS CLARIFICATION]` with a recommended answer; it never decides silently.
- The owner reviews the generated AC in Slack and answers approve, edit or reject (see approval in section 14).

Rules: if a required field is missing, the intake-analyst asks the owner in the Slack thread; it never invents the answer. A GitHub Issue or alert is mapped to these fields and the mapping is shown for confirmation.

---

# B. Spec (written by spec-writer)

## 0. Header (S, C)
- Slug (`NNN-short-name`), repo, flow, type, source link, spec version, status (`draft | approved | superseded`), author, date.

## 1. Summary (S, C)
- Problem or goal, desired outcome, and who benefits (user, role, system), in at most five lines.

## 2. Scope (S, C)
- **In scope**: bullet list.
- **Out of scope**: bullet list. Anything tempting but excluded goes here explicitly.
- Non-goals that prevent scope creep (C).

## 3. Users, scenarios and context (C)
- Actors and the main user stories: "As a <role> I want <capability> so that <benefit>".
- Preconditions, current behaviour (for bugs and refactors), links to relevant code or docs.

## 4. Functional requirements (S: short, C: full)
- Numbered `FR-1, FR-2...`, each one a single testable statement using "must".
- Each FR is covered by at least one AC.

## 5. Acceptance criteria (S, C) — the core of the spec
Format: Given / When / Then, one behaviour per AC, observable and testable without interpretation.

```
AC-1 [FR-1] [priority: must|should]
  Given <precondition / state>
  When  <action or event>
  Then  <observable result>
  And   <additional observable result>
  Level: unit | integration | e2e | contract | manual (manual needs a stated reason)
```

Rules:
- Every AC has an id, links to an FR, and states the test level it expects.
- Include negative and edge ACs, not only the happy path: invalid input, empty states, permission denied, dependency failure, boundaries (C; S at least one if the change handles input).
- Bugs: AC-1 is always the reproduction: Given the failing state, When the steps run, Then the correct behaviour holds. It must fail before the fix (S, C).
- No vague words ("fast", "user-friendly", "robust") without a number or an observable check.
- An AC that cannot be automated is marked `manual` with the reason and the evidence the human will provide.

## 6. Test case seeds (S: short, C: full)
The spec-writer lists the test cases each AC implies; the architect refines them in the plan's test plan and the qa-engineer turns them into failing tests.

| TC id | AC | Case (inputs -> expected) | Type (happy / negative / edge / regression) |
|---|---|---|---|

- Every AC has at least one TC. Test data is synthetic; never real or sample real data.

## 7. Non-functional requirements (C; S only items that apply)
- Performance (numbers), reliability, scalability limits.
- Accessibility, i18n, browser or device support.
- Observability: what must be logged or measured.
- Compatibility: backward compatibility, feature flags, rollout.

## 8. Security and privacy (C; S if the change touches input, auth or data)
- Data handled and its sensitivity; who may do what; validation of untrusted input.
- Secrets, personal or legal data, retention.
- Threats the spec expects to be covered; anything legally or domain-wise doubtful goes to Open questions, never guessed.

## 9. UX and UI (C+, only when user-visible)
- Affected screens and flows, with states: loading, empty, error, success.
- Reused components and patterns; new patterns need the owner's OK.
- Copy, accessibility, responsive behaviour; links to mockups.

## 10. Data and contracts (C)
- Entities, fields and API or event contracts touched, at the level of "what", not "how". The architect designs the how.

## 11. Dependencies, risks and assumptions (C)
- External systems, other work items, assumptions, known risks.
- `ask_first` items from the registry that this work touches (workflows, infra, secrets, billing, live migrations, real data). If any applies, the item escalates before planning.

## 12. Open questions (S, C)
- Each marked `[NEEDS CLARIFICATION]` with the spec-writer's recommended answer. Phase 1 cannot close while any remain unanswered.

## 13. Traceability (S, C)
- Table filled progressively through the work item:

  | FR | AC | TC | Test file | Status (planned / red / green) |
  |---|---|---|---|---|

- The PR body reproduces this table (via `factory-pr`).

## 14. Definition of ready (checked by spec-writer before leaving phase 1)
- [ ] Every required header field filled; slug and flow set.
- [ ] Scope in and out written.
- [ ] Every FR has an AC; every AC has Given/When/Then, a level and at least one TC.
- [ ] Bugs: reproduction AC present.
- [ ] Negative and edge cases covered.
- [ ] No vague wording; no unresolved `[NEEDS CLARIFICATION]`.
- [ ] Security, UX and NFR sections filled or marked N/A with reason.
- [ ] Spec and AC approved by the owner, in BOTH flows (initial rollout). The simple flow may drop this gate only after the automation criteria in `factory/flows.md` section 7 are met and the owner records the decision in `state/decisions.md`.

## 15. Change log (C)
- Changes after approval: date, what, why. A change to scope or AC after plan approval sends the item back through the plan.

---

# C. Simple-flow mini-spec (what S means in practice)

A mini-spec is sections 0, 1, 2 (in/out), 4 (one to three FRs), 5 (one to five ACs), 6, 12 and 13, plus the 14 checklist. Roughly a screen of text. Example shape:

```
Title: Fix empty-list crash in export
Type: bug   Flow: simple
Summary: Export throws when the list is empty; it should produce an empty file.
In scope: export of an empty list. Out of scope: export format changes.
FR-1: Exporting an empty list must produce a valid, empty file.
AC-1 [FR-1]: Given an empty list, When the user exports, Then no error is raised and the file has the header only. Level: unit
TC-1 [AC-1] regression: empty list -> header-only file
Open questions: none
```
