# Autonomy ladder

DRAFT, step 9 of the factory definition. How human gates are removed, one at a time, on evidence, and how they come back when something goes wrong. The goal is a factory that earns trust, not one that assumes it.

Raising autonomy is always the owner's decision, recorded in `state/decisions.md` (constitution, section 2). The factory measures and recommends; it never promotes itself.

## 1. Principles

1. **Per gate, per flow, per repo.** Trust is not global. A repo can auto-approve classification and still need the owner for plans.
2. **Evidence before relaxation.** Every relaxation needs a measured sample, not a feeling.
3. **Shadow first.** A gate is run silently in parallel before it is removed, so evidence accumulates with no risk.
4. **Stay audited after relaxing.** A sample of auto-passed items is still reviewed by the owner.
5. **Demotion is automatic and immediate; promotion is slow and human.**
6. **Some things never relax** without a separate, explicit decision (section 9).
7. **Repo readiness comes first.** A repo with weak verification does not graduate however good the agents look.

## 2. Inventory of human gates

| Id | Gate | Today | Flow |
|---|---|---|---|
| G1 | Confirm classification (simple or complex) | Owner | both |
| G2 | Approve spec and AC | Owner | simple |
| G3 | Approve spec and AC | Owner | complex |
| G4 | Approve plan | Owner | complex |
| G5 | Go-ahead to push and open the PR | The owner (`supervised`) | both |
| G6 | Merge a PR into the integration branch (`develop`, or `main` where there is no `develop`) | Owner | both |
| G7 | Promotion `develop` to `staging` to `main` | Owner | both |
| G8 | Escalations: `ask_first`, legal doubt, conflicting verdicts, two failures | Owner | both |

G8 never relaxes. G7 is outside this ladder (section 9). G1 to G6 can graduate.

### Order of candidates (cheapest and safest first)

1. **G1** classification: wrong classification is caught by later gates.
2. **G2** spec approval, simple flow: small, reversible, still followed by review and the owner's PR check.
3. **G5** PR go-ahead: the PR itself is still reviewed and merged by the owner.
4. **G6** merge into the integration branch, simple flow only: the first gate that changes what lands.
5. **G3 and G4**, complex flow: last, and possibly never by design.

## 3. States of a gate

For each repo, flow and gate:

| State | Meaning |
|---|---|
| `manual` | The owner decides, as today |
| `shadow` | The owner still decides; the factory records the decision it would have made, and the two are compared |
| `auto` | The factory decides when the item is eligible (section 5); otherwise it falls back to manual. The owner audits a sample (section 6) |

Transitions: `manual` to `shadow` and `shadow` to `auto` by the owner's decision; any state to `manual` by demotion or by the owner. There is no direct `manual` to `auto`.

### Registry (proposed)

`autonomy` keeps its constitution meaning (`observe`, `supervised`, `autonomous`) as the headline level. The `gates` block states the detail:

```
autonomy: supervised
gates:
  classification: manual        # G1: manual | shadow | auto
  spec_simple: manual           # G2
  spec_complex: manual          # G3
  plan: manual                  # G4
  pr_go_ahead: manual           # G5
  merge_integration: manual     # G6
audit_sample: 0.2               # share of auto-passed items the owner still reviews
```

Mapping of existing levels: `supervised` means `pr_go_ahead: manual` or `shadow`; `autonomous` means `pr_go_ahead: auto` (the factory pushes the branch and opens the PR after CERTIFIED). example-service's own `CLAUDE.md` lets its `/pm` team push without asking, but that rule covers only that team, which never goes through the factory registry or `git_guard`. Since 2026-11-27 the registry has it as `supervised` with `pr_go_ahead: manual`, and since 2026-11-28 (item 009 merged) with `pr_go_ahead: shadow` (the owner's decisions, `state/decisions.md`). The owner still approves every PR, matching principle VII of its constitution.

Per-repo flag `go_ahead_required` (optional boolean, absent means false, never allowed in `defaults`): set it to true when the repo's own constitution requires the owner's explicit go-ahead for every PR. A flagged repo can never validly be `autonomous`: `autonomous` needs `pr_go_ahead: auto`, and `go_ahead_required: true` together with `auto` is rejected by `scripts/validate_registry.py`. A promotion therefore has to remove the field explicitly, in a diff the owner sees. Adding or removing the field is the owner's decision (`ask_first`, autonomy levels and gates). The guard still refuses the automatic go-ahead of a flagged repo if the validator was not run, and the refusal survives a reviewed and merged registry change that promotes the tier or flips the gate without removing the flag. Residuals: `scripts/log_event.py` and the gate recorder still accept `mode auto` for a flagged repo (item 012); the guard trusts the local working-tree registry and the local events log (registry integrity against `origin/<integration>` goes to item 012), and a `owner_verdict` of `approve` remains forgeable until item 012. No repo has the field yet; setting it on example-service is item 011b.

## 4. What is measured

Every gate decision is an event in `events.jsonl` (new `gate` event type, `protocol.md` update later):

```
{ ts, repo, item, flow, gate, mode: manual|shadow|auto, factory_verdict: approve|reject|n/a,
  owner_verdict: approve|edit|reject|n/a, edit_class: none|cosmetic|material,
  artifact_version, eligible: true|false, reasons: [...] }
```

- **Material edit:** changes the meaning, scope or AC of what was proposed, or rejects it. **Cosmetic edit:** wording, order, formatting. Only material edits and rejections count as misses. The edit class is set by the owner with one click when he edits (a modal field), with the factory's guess as default.
- **Escaped defect:** a defect traced to an item after the gate passed, within the observation window: a revert of the factory's PR, a hotfix that references the item, a bug Issue linked to it, a monitoring alert correlated with its merge, a security finding after review, a change request from the owner on the PR for something a gate should have caught. Attribution is recorded by the owner or the retro, never guessed by the factory.

| Metric | Used for |
|---|---|
| First-pass agreement per gate (shadow vs the owner, or auto vs audit) | promotion evidence |
| Material misses, with rate and Wilson or rule-of-three bound | promotion evidence |
| Escaped defects per item | promotion evidence and demotion |
| Review loops per item, reviewer BLOCK reasons | eligibility and agent tuning |
| CI first-pass green, flaky tests caught | repo readiness |
| Reviewer misses: Codex or the owner found a real issue the Claude reviewers passed | review gate quality |
| Time to approve, queue wait | operations only, never a promotion criterion |

## 5. Eligibility: even in `auto`, only some items pass

An item passes an automatic gate only if **all** hold; otherwise the gate is manual for that item and the owner is asked:

- Simple flow, within the size threshold, no reclassification during the run.
- No `ask_first` area, no workflows, infra, billing, secrets, migrations, dependency changes, or security-sensitive paths.
- No new UX pattern (`UX-01`) and no breaking contract (`ARCH-04`).
- Spec: no open `[NEEDS CLARIFICATION]`, no flagged assumption, every FR traced to AC.
- Review: PASS from all blocking reviewers with at most one BLOCK loop; no unresolved major finding; Codex second opinion, where enabled, raised nothing that held.
- Verification: verify command green for the current HEAD; CI green where it applies; `tdd_gate` and the immutability check clean.
- Source is trusted for that gate (for example inputs from the quarantine pipeline are never auto-merged while they are `sensitive`).

Each automatic decision lists its eligibility reasons in the event and in Slack.

## 6. Evidence required to promote

The count is of **eligible items passing through the gate in `shadow`**, with no material miss and no escaped defect attributable to the gate. A miss resets the counter to zero (strict and simple; the owner may waive with a recorded reason).

Why the numbers are what they are: with zero misses in n items, the true miss rate is below `3 / n` with 95% confidence (rule of three). So 20 items proves only "below about 14%", 30 proves "below about 10%", 60 proves "below about 5%". The earlier proposal of 20 items at 95% (`flows.md` section 7) proved far less than it appeared to, so it is replaced by this table, subject to the owner's confirmation.

| Tier | Gates | Evidence in `shadow` | Minimum time | Also required |
|---|---|---|---|---|
| 1 | G1, G2, G5 | **30 eligible items**, 0 material misses and 0 attributable escaped defects (miss rate below about 10%) | 3 weeks | Repo readiness (section 7) |
| 2 | G6, simple flow | **60 eligible items**, same bar (below about 5%), and G2 and G5 already `auto` for at least 4 weeks with the sample audit clean | 6 weeks | Merge preconditions (section 8) |
| 3 | G3, G4, complex flow | **60 eligible items**, same bar | none before Tier 2 has run 3 months | The owner's explicit decision; expected to stay manual for risky work by design |

After promotion to `auto`:

- **Sample audit:** the owner still reviews `audit_sample` of auto-passed items (start at 20%, 1 in 5), shown as a Slack card after the fact with Approve, Material issue. Once 40 audited items are clean the sample may drop to 10%, and never below 5% without a decision.
- **Observation window:** an escaped defect can be attributed for **30 days** after an item's merge or PR.
- **Slower start:** the first 10 `auto` items in a repo are audited at 100%.

## 7. Repo readiness (prerequisite for any relaxation in that repo)

A repo graduates only if its verification can be trusted. Checked by script from the standards gap report and the registry:

- Verify command is deterministic and passes on a clean checkout.
- CI runs on pull requests, or the owner has recorded why local verification is the evidence (example-service's manual-per-epic CI needs that decision for Tier 2).
- Tests exist and AC traceability is complete on recent items; flaky rate low.
- Linter or equivalent, dependency audit and secret scan present (the "not found" items in `state/standards-gap/<repo>.md` that the owner marked as required).
- Architecture rules enforced by a tool where the repo declares them.
- Branch protection active on `develop`, `staging` and `main` (checked, configured by the owner).
- Standards resolved and listed in the dossier for each item.

## 8. Extra preconditions for G6 (the factory merges)

Merging is the first action the factory takes that cannot be unseen by others. In addition to Tier 2 evidence:

1. Only into the **integration branch**, never `staging` or `main` (promotion stays G7), and only the simple flow.
2. Merge method is the repo's `merge_strategy` (merge commit); done through the GitHub merge capability with a **dedicated token** limited to that purpose, separate from the push token and from the ingestion token.
3. **Required checks green** on the PR and branch protection satisfied; the merge uses the platform's own protections rather than bypassing them.
4. A **rollback path exists and has been rehearsed**: the factory can prepare a revert PR for any auto-merged item with one command.
5. **Merge window:** by default Slack gives the owner a short window (proposal 30 minutes) to veto an eligible item before it merges; the window is removed later by decision.
6. **Kill switches:** `/factory pause`, and setting the gate back to `manual`, take effect immediately, including cancelling pending merges.
7. Post-merge: the factory watches CI and, once monitoring exists, alerts on the integration branch for the observation window; a red run or a correlated alert triggers demotion (section 10).

## 9. What never relaxes without a separate explicit decision

- G7: promotion to `staging` and `main`.
- Anything in `ask_first`: workflows, cloud infrastructure and `tofu apply`, billing, secrets, live migrations, real data, binary assets and project settings where a repo lists them.
- Legal or domain interpretation; business rules (they come only from the repo's own documents).
- A security-reviewer BLOCK: only the owner accepts a risk.
- Raising a repo from `observe`, and changing `autonomy` or `gates` values themselves.
- Pushing to or force-pushing a protected branch; rewriting published history.
- Escalations (G8).
- Any exception to the hard rules in `CLAUDE.md`.

## 10. Demotion

Automatic and immediate to `manual` for the affected repo, flow and gate (and for dependent gates: if G2 is demoted, G6 is too), with a Slack alert and a recorded event, on any of:

| Trigger | Scope |
|---|---|
| Escaped defect attributed to an auto-passed item | that gate; and all gates above it |
| Revert of a factory PR, or a post-merge red CI on the integration branch | G6 and above |
| Sample audit finds a material issue | that gate |
| Two material misses in the last 10 audited items | that gate |
| Security finding after merge, or a secret in a push | the repo to `supervised` at most; investigation first |
| Hard-rule violation by an agent (push to protected branch, skipped gate, edit of AC tests) | the repo to `supervised`, all gates `manual`, retro required |
| Provider or tool failure that weakens a gate (for example Codex check unavailable where the gate depends on it) | that gate, until restored |
| `git_guard`, `tdd_gate` or reviewer configuration changed | gates in that repo return to `shadow` for the re-evidence count |

After a demotion: a retro finding is required, the counter resets, and re-promotion starts again at `shadow`. A repeated demotion of the same gate (two in 90 days) doubles its evidence requirement.

## 11. Autonomy review: how the owner decides

- `scripts/autonomy_report.py` (to be written) produces, per repo, flow and gate: counts, eligible items, shadow agreement, material misses, escaped defects, audit results, the rule-of-three bound, readiness status and a recommendation.
- It runs **monthly** and whenever a tier threshold is reached, and posts a Slack card with the numbers and buttons: Move to shadow, Promote to auto, Keep, Demote.
- The owner's choice is recorded in `state/decisions.md` and applied to the registry by the owner (registry edits are his). The report shows the evidence behind each recommendation, including the sample sizes, so a thin sample is visible as thin.
- Items that matter most are shown first: a gate that is ready, and any gate whose numbers are deteriorating.

## 12. Later pilots that follow this process

- **Codex as developer** (decided to follow step 9): a pilot on selected simple items in a repo with mature verification. The Claude reviewers stay blocking, all gates stay `manual`, and outcomes (review loops, BLOCKs, escaped defects, time) are compared with Claude-developed items. It graduates, if ever, by this same ladder.
- **Second opinion as a blocking gate:** a Codex check is promoted from advisory to blocking only with evidence, using the "reviewer misses" metric.
- **Monitoring-driven bugs:** auto-accepted as diagnosis items today; any relaxation of their spec approval follows Tier 1 and is measured separately because their risk profile differs.

## 13. Honest limits of this model

- Counts are small and items are not independent; the rule of three is a floor on caution, not a guarantee.
- "Attributable escaped defect" depends on the owner or the retro noticing; defects nobody notices are invisible. The audit sample and later monitoring are the mitigation.
- Items that are eligible are, by construction, the easy ones; high agreement on them says nothing about hard items, which stay manual.
- Provider usage limits may slow evidence gathering; time minimums are a floor, not a target.
- Thresholds, sample fractions and windows are proposals for the owner to confirm or change.

## 14. Changes to apply elsewhere

- `constitution.md`: the gate inventory, shadow and auto states, eligibility, demotion rules and the never-relax list.
- `protocol.md`: the `gate` event type and fields.
- `registry/repos.yaml` and `validate_registry.py`: the `gates` and `audit_sample` fields; all `manual` by default.
- `scripts/`: `autonomy_report.py`; gate event logging in the bot and runner; a revert-PR helper before any G6 work.
- Slack: audit card, autonomy review card, edit-class field in edit modals, merge window card.
- `flows.md` section 7 now points here; its earlier numbers are superseded.
