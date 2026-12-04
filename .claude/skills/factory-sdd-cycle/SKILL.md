---
name: factory-sdd-cycle
description: The spec-driven, test-first development cycle of the factory for one work item, in the simple or complex flow, adapted to the target repo's own method (BMad, Spec Kit or none). Use when starting or resuming a work item.
---

# SDD cycle

Read `factory/constitution.md` section 1 for the phases and gates, `factory/flows.md` for the two flows, and `factory/tdd.md` for the test-first rule. Order: **spec, (plan), tests red, implement green, review, certify, release, learn.** The AC tests are written before the code and are immutable afterwards.

Adapt the artifacts to the repo's `sdd` value:

| `sdd` | Specify | Plan and tasks (complex flow) | Tests and implement |
|---|---|---|---|
| `bmad` | story via the repo's `bmad-*` skills (for example bmad-create-epics-and-stories, bmad-spec), with the factory spec template's AC and trace | architect's plan in the story file | tests red first, then slices; update sprint-status and story Status together |
| `speckit` | `speckit-specify`, `speckit-clarify` | `speckit-plan`, `speckit-tasks`, `speckit-analyze` | tests red first, then `speckit-implement` per slice |
| `none` or `unknown` | `docs/specs/<slug>.md` from `templates/spec.md` | plan section in the same file, from `templates/plan.md` | tests red first, then slices |

The canonical spec and plan stay in the dossier `state/runs/<repo>/<slug>.md`; the repo's own artifact mirrors them in its method. The repo's rules win over the factory's templates.

## Resume rule
Read the dossier and the last events for the item. Continue at the first phase without a `done` event, but first check the item's status: `waiting-owner` (a gate or question is open), `blocked-spec` (needs the owner), `stalled` or `rate-limited`. Do not skip a gate that has no recorded decision (`factory-gate` skill).

## Rules of thumb
- Keep each phase's output small and linked from the dossier. Log one event per phase transition with `python3 scripts/log_event.py`.
- Simple flow: mini-spec, no separate plan, no architect post-check. If anything makes it bigger than classified, reclassify to complex and restart at the spec keeping the work done.
- The guard scripts `plan_lint.py`, `tdd_gate.py` and `git_guard.py` are the checks of record: run them, paste the verdict in the dossier, and never bypass a refusal.
