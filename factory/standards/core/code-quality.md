# Core standard: code quality

Applied by the developer as a self-check and by the `code-reviewer` on the diff. Consistency with the repo comes before personal preference. See `../README.md`.

| Id | Rule | Sev | Check |
|---|---|---|---|
| CODE-01 | Names reveal intent and follow the neighbouring code's conventions | M | review |
| CODE-02 | Units do one thing. Soft triggers for a closer look, unless the repo's tool config sets limits: function over about 40 lines, file over about 400, more than 4 parameters, nesting deeper than 3 | m | review, tool |
| CODE-03 | No copy-paste duplication; extract on the third occurrence or when the meaning is the same, not before | m | review |
| CODE-04 | Comments explain why, not what; no commented-out code; no TODO without a reference to an issue or work item | m | review |
| CODE-05 | Errors are never swallowed; catch the specific failure, keep the cause, do not use errors for normal control flow | M | review |
| CODE-06 | The change adds no dead code and leaves no orphans it created (unused imports, variables, functions) | m | tool, review |
| CODE-07 | **Surgical diff.** Every changed line traces to the spec. No drive-by refactors, renames or formatting. Pre-existing problems are reported as tech-debt proposals, not fixed here | M | review |
| CODE-08 | Formatter, linter, type check and the full test suite pass through the repo's verify command. A tool failure blocks without further judgement | B | tool |
| CODE-09 | Types and nullability are explicit as the language allows; no escape hatches (`any`, unchecked casts, blanket suppressions) without a comment explaining why | M | tool, review |
| CODE-10 | No magic numbers or strings: named constants or configuration | m | review |
| CODE-11 | Resources are released on every path (files, connections, handles, subscriptions, listeners, timers) | M | review |
| CODE-12 | Time, units, locale and money are explicit: instants in UTC, time zones named, currency in exact decimal types (never binary floats), calendar and deadline arithmetic through the repo's own utilities and tested at boundaries | M | review |
| CODE-13 | Logging at the right level, with context, without secrets or personal data | M | review |
| CODE-14 | Public APIs are documented in the style the repo already uses | m | review |
| CODE-15 | Shared mutable state is guarded; no blocking calls in async paths; thread or task safety is documented where it matters | M | review |
| CODE-16 | Tests are deterministic and independent: no sleeps, no network, no order dependence, no real data; they assert behaviour, not implementation | M | review |
| CODE-17 | New code does not add complexity beyond what the spec needs (cyclomatic complexity above about 10 triggers a closer look) | m | tool, review |
| CODE-18 | Commits follow `gitflow.md`: Conventional Commits, slice per commit pair, AC ids in the body | m | review |
| CODE-19 | Public behaviour changes come with updated docs and changelog entries when the repo keeps them | m | review |
| CODE-20 | Generated or vendored files are not hand-edited; build outputs are not committed unless the repo does | M | review |

## How the code-reviewer uses this

1. Run or read the verify output first (`CODE-08`); stop at a tool failure.
2. Compare the diff with the plan and the AC (`ARCH-16`, `CODE-07`).
3. Apply the stack profile rules, then the rules above, then the repo's own rules.
4. Report findings in the common format, each citing its rule id; minors and nits never block.
5. Review the tests like code (`CODE-16`, `tdd.md`).
