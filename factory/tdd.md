# TDD and the definition of "green"

DRAFT, step 3 of the factory definition. Applies to both flows. The spec's acceptance criteria (AC) and the plan's test table are the input; tests written from them are the contract that the implementation must satisfy.

## 1. Principles

1. **Tests come from the AC, not from the code.** Each AC (Given/When/Then) becomes one or more automated tests before any implementation exists.
2. **Red first, for the right reason.** A test must be seen failing because the behaviour is missing, not because of a typo, a missing import or a timeout.
3. **Separate hands.** The `qa-engineer` writes the AC tests; the `developer` makes them pass. This stops tests being shaped to fit the code.
4. **The AC tests are the contract.** The developer cannot edit, skip or delete them. A wrong test is a spec or plan problem and goes back through the main session.
5. **Green means proven, not claimed.** It is a set of automated checks (section 5), with real output in the dossier.

## 2. Where it sits in the flows

| Flow | Tests written (red) | Implementation (green) |
|---|---|---|
| Simple | phase 2, right after the mini-spec is approved | phase 3 |
| Complex | phase 3 (test design), after the plan is approved | phase 4, slice by slice |

The constitution still lists Implement before Test; it must be reordered when the roles are reworked (step 5). Until then this document wins for new work items.

## 3. Who does what

| Role | Responsibility |
|---|---|
| spec-writer | AC and test case seeds (TC) in the spec |
| architect | Test plan in the plan (section 6 of the plan template): AC -> TC -> level -> file |
| qa-engineer (before) | Writes the failing tests from the test plan; minimal stubs so tests compile; proves red; commits tests alone |
| developer | For each slice: minimum code to green, refactor, verify command, commit. May add extra unit tests for internals, never touches AC tests |
| qa-engineer (after) | Test review: do the tests assert behaviour, are edge cases and negative paths covered, any gaps against the spec; may add tests, never removes |
| code-reviewer | Reviews tests like code: readability, no brittle mocks, no assertion-free tests |
| main session | Runs the gate script, records events, routes blocks |

## 4. The cycle, per slice

1. **Red.** The qa-engineer writes the AC tests for the slice and the minimum stubs (empty signatures, no logic) so they compile. Runs them. Every new test must fail with an assertion failure showing the missing behaviour.
2. **Red check.** The gate script classifies each failure (section 6). Any test that passes already, errors for a wrong reason, or has no assertion blocks the slice.
3. **Commit the tests alone**: message prefix `test(<slug>):`. This commit is the evidence of red, and the baseline for the immutability check.
4. **Green.** The developer writes the minimum code to pass. No behaviour beyond the AC.
5. **Refactor.** With everything green, improve structure without changing behaviour and without touching tests. Re-run.
6. **Verify.** The repo's verify command in full (not just the new tests).
7. **Commit** the implementation: message prefix `feat|fix|refactor(<slug>):`. One slice, one reviewable commit pair (tests, then code).

Bug fixes: the first test reproduces the bug and must fail in the red check; the fix makes it pass; it stays as a regression test.

## 5. Definition of "green"

A slice is green and the work item is "all green" only when ALL of these hold, shown with command output:

1. Every AC test passes (checked by AC id, not by "the suite passes").
2. The repo's full verify command passes (build, type check, lint, whole test suite).
3. No test is skipped, ignored, disabled or focused (`.only`, `@Disabled`, `[Ignore]`, `xit`, `skip`) among the AC tests, and the overall skipped count did not grow.
4. No AC test was deleted, weakened or changed after the red commit (diff of test files since the red commit shows additions only).
5. Every AC maps to a passing test in the traceability table (`planned -> red -> green`).
6. No new flakiness: a test that fails then passes on rerun counts as failed, goes to `ci-doctor`, and is not accepted as green.
7. Repo-specific quality gates pass where they exist (for example mutation with 0 survivors in example-game).
8. CI is green where it applies to the repo (some repos run it manually once per epic; then the local verify command is the evidence).

Coverage numbers are not a gate in this version. We measure the trend first and decide a threshold with data.

## 6. "Red for the right reason", checked by a script

`scripts/tdd_gate.py` runs the AC tests (or reads a results file) and reports per test:

| Class | Meaning | Allowed at red? |
|---|---|---|
| ASSERTION_FAILED | The test ran and an assertion failed | **Yes** |
| COMPILE_OR_IMPORT_ERROR | Stub missing, wrong name, syntax | No: fix the test or stub |
| RUNTIME_ERROR_UNRELATED | Setup, config or environment failure | No |
| TIMEOUT | Hung or too slow | No |
| PASSED | Already passes | No: the AC may already hold (tell the architect), or the test asserts nothing |
| NO_ASSERTIONS | Test body has no assertion | No |

Two more classes exist in the report and always block: `SKIPPED` (a skipped or ignored AC test) and `MISSING` (an AC with no test at all). An AC is matched to tests by the tag `AC-<n>` in the test name; `AC-1` never matches `AC-10`. An `--acs` list that is empty, or has an entry without a number, is refused with exit code 2 before any test runs: there is no report and no event.

Per-stack parsing is configured in the registry (section 8): `junit`, vitest or jest `json`, `tap`, and `text` (pytest verbose and dotnet lines). The `text` parser has no per-test message, so it can only tell a build error from a failure; prefer junit where the stack supports it. When the test command writes its report to a file, set the optional registry key `tdd.report_path` (relative to the working copy).

Commands: `tdd_gate.py red` and `green` take `--run` (execute `tdd.test_command`, or `--command` for repos whose tests need several commands) or `--input <results file>`, plus `--test-files` to scan for the registry `ignore_markers` and for AC tests without assertions (a line-based heuristic, so a reviewer still reads the tests). `green` also takes `--baseline-skipped N` and `--red-commit SHA`. `tdd_gate.py immutable` checks that the test files of the red commit were only added to afterwards: no deleted or renamed file, no removed or changed line. The script emits a JSON report for the dossier and, with `--event`, an event (`phase: test`, `status: done|blocked`).

## 7. Test levels and acceptance tests

- Every AC has an **acceptance test**: it exercises the behaviour from outside (public API, UI component, CLI), asserts the observable Then, and does not depend on implementation details.
- Use the lowest level that can still prove the AC end to end for that behaviour; add unit tests for internal logic. Heavier levels (e2e, k3d, Docker, device) only when the AC needs them, in line with the rule not to start heavy stacks without need.
- Test data is synthetic. Never real or sample real data.
- Every test carries its AC and TC ids in the name or an annotation, so a script can build the traceability table. Convention proposed: test name contains `AC-<n>` (and `TC-<n>` when there are several), for example `AC-3 empty list exports header only`.
- ACs marked `manual` in the spec (visual checks, device behaviour) are not TDD-able. They need a stated reason and evidence (screenshot or log) attached to the PR, and a human check.

### Stacks (to confirm per repo at onboarding; do not assume)

| Repo | Likely framework (verify in the repo) | Notes |
|---|---|---|
| example-app | Vitest (verify command already runs `pnpm test`) | API via the Hono app in-process; Expo and UI to be confirmed |
| example-service | Java 21 + Maven, with frontend and add-in tests | Heavy stacks (k3d) only when the AC needs them; verify through `scripts/ci-local.ps1` |
| example-game | Unity test runner (NUnit) | Mutation (Stryker) with 0 survivors is mandatory before push |
| example-ci | Shell | `bash -n` and available lint; behaviour tests to be defined; workflow changes are `ask_first` |

## 8. Registry additions (proposed)

New optional fields per repo in `registry/repos.yaml`, filled by `/factory-onboard`:

```
tdd:
  test_command: "<command that runs tests and prints results>"
  ac_test_command: "<command that runs only tests matching an AC id>"
  report_format: junit | tap | json | text   # how tdd_gate.py parses results
  ac_tag_convention: "AC-<n> in the test name"
  ignore_markers: [".only", "xit"]           # skip/focus markers to forbid
```

`scripts/validate_registry.py` is extended to check them. Repos without `tdd` stay on the plain verify command and are flagged as "TDD gate unavailable".

## 9. When strict TDD does not apply

Recorded in the plan, never decided silently by the developer:

- `docs` and pure `chore` without behaviour: verified by the verify command and a diff check; no new tests required.
- `spike`: output is knowledge, not shipped code; any code produced is discarded or rewritten under TDD.
- Config, CI or infra: `ask_first` territory; the plan states the verification instead.
- Pure UI appearance: manual AC with evidence, plus component tests for logic.

## 10. Blocks and escalation

- A test that cannot be made to fail for the right reason after two attempts: stop and escalate (two failed attempts rule).
- The developer believes an AC test is wrong: stop, report to the main session, which sends it to the architect or back to the spec. The developer does not edit it.
- The implementation needs behaviour no AC covers: the developer stops and asks for an AC; it is not added silently.
- Tests green but a reviewer finds a missing case: the qa-engineer adds a failing test first, then the developer fixes it.
- Alerts go to Slack in the item's thread; the channel is defined in the Slack step.

## 11. Evidence and events

Each slice logs `test` events (red proven, tests committed) and `implement` events (green, verify passed) with the report path. The PR body carries the final traceability table (FR -> AC -> TC -> test file -> green) built by script from the test names.
