# State protocol

Agents never talk to each other directly. The main session (the orchestrator, `/factory` or the Slack runner) delegates, and agents communicate through files. Slack is a view and an input channel on top of these files, never the source of truth.

## Files

| File | Written by | Purpose |
|---|---|---|
| `registry/repos.yaml` | The owner, `/factory-onboard` | Which repos exist and how to work on each (see the field comments at its top) |
| `state/status.json` | `scripts/collect_status.py` | Snapshot per repo: open PRs, last CI runs, branches, work items. Gitignored |
| `state/events.jsonl` | `scripts/log_event.py` | Append-only timeline; one JSON object per line |
| `state/inbox/<id>.md` | ingestion scripts, the Slack bot | One entry per automatic or manual input, before it becomes a work item (`inputs.md`) |
| `state/runs/<repo>/<slug>.md` | phase owners | Dossier of a work item |
| `state/runs/<repo>/<slug>.slack.json` | the Slack bot | Channel and thread ids of the item and its open cards (id, type, artifact version, status), so a restarted bot reconnects and a stale or repeated click is refused |
| `state/runs/<repo>/<slug>.step.json` | the agent that ran a headless step (`/factory-step`) | Result of one step: `card`, `continue`, `done` or `blocked`. The runner validates it strictly, acts on it and deletes it. Gitignored |
| `state/runs/<repo>/<slug>.second-opinion.md` | `scripts/second_opinion.py` | Advisory findings from the other model family |
| `state/escalations.md` | anyone | Questions only the owner can answer |
| `state/decisions.md` | main session | Dated decisions and why |
| `state/lessons.md` | `docs-writer` | Retro findings that change how agents work |
| `state/ideas/<repo>.md` | `scout` | Candidate ideas with evidence |
| `state/standards-gap/<repo>.md` | `/factory-onboard` | Which recommended quality tools a repo lacks |
| `var/` | bot and runner | Runtime only (the SQLite job queue `queue.sqlite`, locks, logs, poller ETags). Gitignored, rebuildable from the dossiers |

## Event schema (`state/events.jsonl`)

```json
{"ts":"2026-11-19T15:00:00Z","repo":"example-app","item":"010-sync","phase":"implement","agent":"developer","status":"started|done|blocked|failed|skipped","msg":"short text","ref":"branch or PR url (optional)","data":{}}
```

`phase` is one of: `intake`, `specify`, `plan`, `implement`, `test`, `review`, `certify`, `release`, `learn`, `escalate`, plus three cross-cutting ones:

- `inbox`: an input was received, sanitised, deduplicated, admitted or rejected. `item` is the inbox id until a work item exists.
- `gate`: a gate decision (human or automatic).
- `slack`: an interaction by the owner in Slack (command, button, modal).

The guard writes the result of `record-verify` as an event with agent `git_guard`, phase `implement` and `data.kind` `verify`. `git_guard.py` accepts only events with all three values as evidence that verification ran and ignores every other event. The log is not tamper-proof: a process that can write to it can still forge the agent name.

`status: skipped` records a step that was skipped on purpose; the reason goes in `msg` (for example `ux-reviewer` skipped because the plan has no UI section).

`data` is optional structured detail. It is required for `gate` events.

### Gate event (`phase: gate`)

```json
{"phase":"gate","agent":"orchestrator","status":"done","data":{
  "gate":"spec_simple","mode":"manual|shadow|auto",
  "factory_verdict":"approve|reject|n/a","owner_verdict":"approve|edit|reject|n/a",
  "edit_class":"none|cosmetic|material","artifact_version":"spec v2",
  "eligible":true,"reasons":["size within threshold","no ask_first area"]}}
```

`gate` is one of `classification`, `spec_simple`, `spec_complex`, `plan`, `pr_go_ahead`, `merge_integration`. These events feed `scripts/autonomy_report.py` (`autonomy.md` section 4). `edit_class` is chosen by the owner when he edits; only `material` edits and rejections count as misses.

### Slack event (`phase: slack`)

`data` carries `user`, `action` (command, button or modal name), `artifact_version` of the card acted on, and `outcome` (`applied`, `refused-stale`, `ignored-duplicate`).

## Work item slug

`NNN-short-name`, lowercase, hyphens. Same slug as the repo's own spec folder or story file when it has one. Branch names follow `gitflow.md`: `factory/<slug>`, the repo's `branch_pattern`, or `bugfix/<slug>` for a production bug found by monitoring.

## Work item status

Recorded in the dossier header and updated with each event.

| Status | Meaning |
|---|---|
| `new` | Dossier created, not started |
| `running` | An agent or script is working on it |
| `waiting-owner` | A card is open (approval, question, escalation); the item is parked and uses no runner capacity |
| `blocked-spec` | The spec was sent back repeatedly; only the owner's answer unblocks it |
| `stalled` | A run died or timed out; needs retry or cancel |
| `rate-limited` | Waiting for subscription or provider limits |
| `ready` | CERTIFIED and waiting for release |
| `pr-open` | PR open, waiting for the owner or CI |
| `merged` | PR merged; local worktree and branch to clean up, learn phase pending |
| `done` | Learn phase finished |
| `cancelled` | Cancelled by the owner; branches kept |

## Inbox entry status

`new`, `duplicate`, `candidate`, `accepted`, `started`, `rejected`, `snoozed`, `expired`, `closed` (details and the front matter in `inputs.md` section 3). `closed` means the linked work item was merged or abandoned; it starts the regression window. `inbox.py` is the only writer of these files.

## Dossier layout (`state/runs/<repo>/<slug>.md`)

One section per artifact, appended in order, each by its owner:

1. **Header:** slug, repo, flow, status, source and inbox id, branch, owner session (host and session id, for the one-owner-per-branch rule), slack thread, standards applied (resolved list), second-opinion setting.
2. **Task request and classification** (`intake-analyst`).
3. **Spec** (`spec-writer`): FR, AC, test case seeds, trace from the owner's sentences to AC ids, open questions, version, approval.
4. **Plan** (`architect`): per `templates/plan.md`, plan lint result, plan review verdicts, approval and change log.
5. **Test report** (`qa-engineer`): `tdd_gate` output for red, test commit reference, traceability table.
6. **Implementation log** (`developer`): per slice, commits, verify command output.
7. **Post-check** (`architect`): ACCEPT or REWORK.
8. **Reviews:** each reviewer's verdict with findings in the common format; second opinion triage; qa-engineer review.
9. **Certification** (`scrum-master`).
10. **Release:** PR body path, PR link, go-ahead record.
11. **Gate record:** the gate decisions of the item, mirroring the events.
12. **Learn:** lessons and docs updated.

## Message hygiene

- Prose that goes into commits, PR bodies and docs is written to a file with Write or Edit, never through shell quoting (the Bash tool runs backticks even inside quotes).
- Slack receives summaries, AC text, verdicts, status and links, never secrets, real data or full diffs; see each repo's `slack.visibility`.

