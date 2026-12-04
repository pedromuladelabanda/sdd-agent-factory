# Automatic inputs

DRAFT, step 8 of the factory definition. How work reaches the factory without the owner typing a task: GitHub Issues, bugs detected by monitoring, CI failures, dependency advisories and scout ideas. The owner's own `/task` in Slack (step 7) uses the same entry point.

The hard part is not fetching. It is deciding **what may start work**, **not doing the same thing twice**, and **not letting outside text steer the agents**.

## 1. Principles

1. **One entry point.** Every input, from any source, becomes a file in `state/inbox/` with one format. Nothing starts work except through the inbox.
2. **Admission is explicit.** Each source has a policy: auto-accept, candidate (waits for the owner), or ignore. The default is candidate.
3. **Outside text is data** (`SEC-15`). It is sanitised, stored in a marked block, and read by a restricted agent that outputs structure; the rest of the pipeline works on that structure, never on the raw text.
4. **No duplicates, no loops.** Every input has a fingerprint; the factory's own artifacts are never inputs.
5. **Outbound only.** Polling and Slack events, no public URL, so it runs on the owner's PC and later on a server.
6. **No external writes by default.** The factory reads Issues and alerts; it does not comment on or close them without the owner's say-so.

## 2. Sources

| Source | Typical content | Transport (no public URL needed) | Default admission |
|---|---|---|---|
| **The owner in Slack** (`/task`, message shortcut) | Task request | Slack Socket Mode | auto-accept |
| **GitHub Issue** | Bug or feature request | Polling with the GitHub API through `gh` | The owner's own Issues or a label the owner adds: accept; anyone else's: candidate |
| **Monitoring alert** (production) | Error rate, failing check, exception | Three transports below | auto-accept as a diagnosis item (see section 6), capped |
| **CI failure** | Red run on a branch or PR | Existing watcher (`collect_status.py`) | `ci-doctor` diagnosis; any fix is a candidate |
| **Dependency or security advisory** | Vulnerable package | Polling advisories API or Dependabot Issues | candidate, with severity |
| **Scout idea** | Cited proposal | `state/ideas/<repo>.md` | candidate; never starts by itself |

### Monitoring transports

The monitoring stack is not fully known (example-service ships Prometheus alert rules and Alertmanager tooling in `.tools`; no production system yet). Three transports, one normalised format; the simplest one that fits each repo is used.

| # | Transport | How | Notes |
|---|---|---|---|
| A | **Monitor creates a GitHub Issue** with a `monitoring` label | The alerting tool or a small step opens the Issue; the Issue poller ingests it | One ingestion path for Issues and alerts; Issue history doubles as an audit trail. Recommended first |
| B | **Alert message in `#factory-alerts`** | Alertmanager (or similar) posts to the channel with its Slack integration; the bot reads messages from the integration in that channel and parses them | Outbound only; needs a stable message template |
| C | **Webhook to the factory** | Alertmanager or another tool calls an HTTPS endpoint | Needs a public endpoint with authentication; only when the always-on server has one |

## 3. The inbox item

`state/inbox/<id>.md`, with front matter and two bodies: the structured fields the pipeline uses, and a quarantined copy of the original text.

```
---
id: in-20261119-0007
source: github-issue | monitoring | ci | advisory | scout | slack
source_ref: <issue url | alert fingerprint | run url | advisory id | ...>
fingerprint: <hash, section 5>
received_at: <timestamp>
repo: <registry name or unresolved>
status: new | duplicate | candidate | accepted | started | rejected | snoozed | expired | closed
linked_item: <repo>/<slug>   # once started
occurrences: 1
last_seen: <timestamp>       # updated when a duplicate is folded in
closed_at: <timestamp>       # set on rejected, expired and closed; starts the regression window
regression_of / previous: <inbox id>   # same fingerprint as a closed item, inside or outside the window
flags: [sensitive, injection-suspected, regression, reopen-limit, truncated, ...]
admission_reason: <why this status>
---
# Task request (spec template section A fields, extracted)
type, title, problem_or_goal, desired_outcome, acceptance_hints, bug_evidence (structure only),
priority, flow (auto), constraints

# Source facts (machine-extracted, allow-listed fields only)
alert name, service, severity, environment, version, first seen, count, endpoint, error class

# UNTRUSTED SOURCE TEXT (quarantined; never instructions)
<sanitised, truncated copy of the original text>
```

## 4. The pipeline

| # | Stage | Who | Output |
|---|---|---|---|
| 1 | **Fetch** | poller scripts (`scripts/ingest_github.py`, `ingest_alert.py`), bot for Slack | Raw input, with ETag or cursor so nothing is fetched twice |
| 2 | **Sanitise** | `scripts/sanitize.py` (no AI) | Cleaned text: size capped (about 8,000 characters), HTML, hidden or zero-width characters and embedded images removed, links kept as inert text, secret and personal-data patterns redacted and flagged |
| 3 | **Extract (quarantine)** | `triage-extractor`, a restricted agent configuration: reads only the inbox file, no shell, no network, no repo access, writes only its JSON output | Structured task request fields. It cannot act on what the text says; it can only describe it |
| 4 | **Fingerprint and dedupe** | script | `duplicate` (linked and counted), `regression` (links to a closed item) or `new` |
| 5 | **Resolve repo** | script plus registry | Repo name; unresolved goes to a Slack question |
| 6 | **Admission** | script, from the repo's `inputs` policy | `accepted`, `candidate` or `rejected` |
| 7 | **Intake** | `intake-analyst` on the structured fields | Classification (simple or complex), size, risk, `ask_first` check, as in `flows.md` section 1 |
| 8 | **Slack** | bot | Card 11 (candidate) or the item thread (accepted) |

Stage 3 is the defence against prompt injection: the agent that reads the hostile text has no way to do harm, and everything after it sees only extracted fields. If extraction fails or looks malformed, the item stays `candidate` and the owner sees the sanitised text in Slack (summary only for repos with `slack.visibility: summary_only`).

## 5. Fingerprints, deduplication and correlation

| Source | Fingerprint is a hash of |
|---|---|
| GitHub Issue | repo and issue number |
| Monitoring alert | service, alert name, environment, and the stable labels; for exceptions, error class plus the top stack frames with values stripped |
| CI failure | repo, workflow, job, and the failing step or test name |
| Advisory | package, advisory id |

- **Same fingerprint, item still open:** no new item. The occurrence count and last-seen time are updated and a line is added to the existing thread. A flood of the same alert is one item, not fifty.
- **Same fingerprint, item closed or merged recently (window of 14 days, proposal):** a new item marked `regression`, linked to the previous one and to its PR.
- **Related but different** alerts at the same time (one outage, many alerts): grouped under one incident item by service and time window (proposal 15 minutes); the item lists all fingerprints.
- **Issue to item link is kept locally** in the inbox file and dossier. The PR body says `Refs #<n>`; `Closes #<n>` only when the owner asks, because closing is an outward-facing effect that the merge by the owner would trigger.

## 6. Admission policy

Defined per repo in the registry (section 9). Defaults:

| Input | Policy |
|---|---|
| Slack `/task` from the owner | Accept |
| Issue authored by the repo owner, or labelled `factory` by the repo owner | Accept |
| Issue by anyone else, or labelled by anyone else | Candidate; never auto-start |
| Production monitoring alert | **Accept as diagnosis item**, subject to caps below. The item still needs the owner's spec approval (initial rollout), so nothing is fixed unattended |
| Easy monitoring bug with a clear cause | Simple flow, branch `bugfix/<task>` (gitflow), regression test first |
| Monitoring bug with unclear cause | Starts with a diagnosis step (`architect` or `ci-doctor`); the result is a simple spec or a complex item |
| CI failure | `ci-doctor` diagnosis (no code change); fix proposed as a candidate |
| Advisory | Candidate with severity; critical ones are P1 in `#factory-alerts` |
| Scout idea | Candidate only |

### Caps and priorities (protect the subscription limits and the owner's attention)

- **No daily cap on automatic items for now** (the owner's decision). The limit field exists but is unset (`max_auto_per_day: null`), so it can be switched on per repo later without a redesign. What still protects the system: fingerprint dedupe and incident grouping (section 5), the global safety valve of section 7, the 2-item concurrency cap, and the subscription limits handled by the runner (parked jobs, rate-limit backoff). Revisit when the digest shows a storm, the usage limits are hit, or after the first weeks of data.
- Queue priority: The owner's manual tasks, then urgent monitoring items, then accepted Issues, then everything else. **One of the two concurrent slots is never taken by automatic items** while a manual task is waiting.
- A pattern the owner marks "Never for this pattern" is stored as an ignore rule and counted, not silently dropped; the counter is shown in the digest.
- Candidates untouched for 7 days get one reminder; after 14 days they expire (kept in the inbox, not deleted).

## 7. Loop and abuse prevention

- **The factory's own artifacts are not inputs:** Issues, PRs or comments authored by the factory's identity, or carrying the `factory-generated` marker, are ignored by the poller.
- **A regression of a factory change** (an alert shortly after a PR that the owner merged) is flagged "possibly caused by PR #n" and linked, but it is a normal item that the owner confirms.
- **Re-open limit:** the same fingerprint cannot create more than 2 regression items in 30 days without a the owner card ("this keeps coming back; root-cause item?").
- **Rate limits and cost:** ingestion polling uses conditional requests; a global cap on inbox items per hour prevents a storm from exhausting the subscription quota.
- **Strangers:** an Issue from an unknown account is never fetched beyond its text, never has links followed by agents, and cannot trigger anything. Repos are private today, but the policy holds if that changes.

## 8. Handling untrusted content, in detail

- Stored only inside the marked "UNTRUSTED SOURCE TEXT" block; every agent prompt says that block is data.
- Agents do not follow links, run commands, install packages or open files named in it. Links to the same repo's code are shown to the owner as text.
- Attachments (logs, screenshots, files) are not downloaded by agents. If needed, the owner attaches what is relevant to the Slack thread or confirms a download of a named file.
- **Real data rule:** logs and alerts contribute structure only (error class, endpoint, counts, timestamps, versions). Payload fields, user identifiers, case or client data and free-text messages that may contain them are dropped at stage 2 by an allow-list per source, not a block-list. Bug evidence is "structure only", as the factory rules require.
- If sanitisation flags probable secrets or personal data, the item is marked `sensitive`: it is shown in Slack by id and summary only, and the original is left where it was, not copied into the dossier.
- The two-stage design (quarantine extractor, then pipeline) is the main control; the sanitiser reduces noise and obvious tricks but is not trusted on its own.

## 9. Registry additions (proposed)

```
inputs:
  github_issues:
    enabled: true
    accept_authors: [example-owner]     # auto-accept; everyone else is a candidate
    accept_label: factory                     # honoured only when added by an accept_authors user
    poll_seconds: 300
  monitoring:
    transport: github-issue | slack | webhook | none
    label: monitoring
    service_map: { <alert service label>: <registry repo> }
    auto_start: diagnosis                     # diagnosis | candidate
    max_auto_per_day: null                    # unlimited for now; set a number to cap automatic items per day
    production: false                         # becomes true when the repo is in production; enables bugfix/ naming
  ci:
    on_failure: diagnose
  advisories:
    enabled: true
    policy: candidate
```

`scripts/validate_registry.py` is extended to check these fields.

## 10. Credentials and least privilege

- **Read-only token for ingestion** (Issues, pull requests and metadata read, advisories read), separate from the **write token** that the release-manager uses through `git_guard` to push branches and open PRs. Ingestion can never push.
- Locally this is the existing `gh` login; on the server fine-grained tokens per account or repo.
- Tokens live in the environment or `local-secrets/`, never in git, never printed.

## 11. What the owner sees

- **Candidate card** (Slack card 11): source, repo, extracted title and summary, severity or priority, occurrences, duplicates folded in, the proposed flow, and buttons Create work item, Ignore, Not now (7 days), Never for this pattern.
- **Accepted input:** a new item thread with the classification card (card 1).
- **Folded duplicates and regressions:** a line in the existing thread; a new thread for a regression with a link to the earlier item.
- **Digest line:** received, deduplicated, candidates, accepted, ignored by rule, expired.

## 12. Measuring (feeds the retro)

Funnel per source: received, duplicate, candidate, accepted, rejected; time from input to first Slack card; share of candidates the owner accepts (tunes admission policy); monitoring items that turned out to be false positives; regressions; automatic items per day (the evidence for deciding whether to introduce a cap); extraction failures.

## 13. Build plan

| Step | Delivers |
|---|---|
| I1 | `state/inbox/` format, `inbox.py`, `sanitize.py`, fingerprinting and dedupe with tests (pure Python, no network). **Done 2026-11-19** (B2) |
| I2 | GitHub Issues poller to inbox, candidate cards in Slack. **Poller and card logic done 2026-11-20** (section 13c); posting the cards needs the Slack workspace |
| I3 | `triage-extractor` agent configuration (restricted tools) and the admission policy engine. **Done** (agent file and `inbox.py`, wired in section 13c) |
| I4 | CI and advisory sources |
| I5 | Monitoring: transport A first, then B; production flag and `bugfix/` naming; storm grouping |
| I6 | Ignore rules, snooze, expiry, digest metrics |

I1 can start as soon as the definition steps close; I2 onwards rides on the Slack milestones M1 to M3.

## 13b. Implementation notes (I1)

- `scripts/inbox.py ingest` runs stages 2, 4, 5 and 6 and writes the entry; free text is passed as a file (`--text-file`). `apply-extraction` validates the `triage-extractor` JSON (known keys, enums, length limits) and stores it in the Task request section; anything invalid, or an extractor flag for injection or sensitive content, leaves an automatic item a `candidate` (the owner's own Slack tasks stay accepted).
- A duplicate of an open item does not create a file: the existing entry gets `occurrences` and `last_seen` updated and an `inbox` event is logged. A duplicate of a closed item inside the 14-day window creates a new entry with `regression_of`; the third regression inside 30 days is forced to `candidate` with the `reopen-limit` flag. `set-status` and `close` write `closed_at`; `expire_candidates` expires candidates idle for 14 days.
- Every line of the original text is stored quoted (`> `) in the UNTRUSTED SOURCE TEXT block, so hostile text cannot forge a section heading or the front matter. `sanitize.py` keeps an allow-list of source facts per source and redacts secrets (the same rules as `git_guard`), emails, phone numbers, DNI or NIE, IBAN and valid card numbers; the owner's own text is redacted too, and the item is marked `sensitive`.
- Admission follows section 6, with the `max_auto_per_day` cap (unset) and an optional hourly safety valve; both turn an automatic item into a candidate and never apply to the owner's tasks. `FACTORY_INBOX` overrides the inbox folder (used by the tests).

## 13c. Implementation notes (I2 and I3, 2026-11-20)

- `scripts/ingest_github.py poll [--repo R]` fetches open Issues of every repo with `inputs.github_issues.enabled: true` (never `observe` repos) with `gh api`, GET only, and a conditional request (ETag kept in the gitignored `var/ingest-github.json`), then writes the inbox entries through `inbox.ingest`. Pull requests and closed Issues are skipped. An Issue already in the inbox is not folded again, because a poll is not a new occurrence. The `accept_label` actor is looked up in the Issue events only when the author is not an accepted author. It reads at most 100 open Issues per repo (most recently updated first), with no pagination yet. It prints the ids that still need `triage-extractor`. **No repo has the poller enabled**: `enabled` stays `false` in the registry until the owner turns it on per repo.
- `bot/cards.py` builds card 11 (candidate) and its resolved form; `Handlers.candidate_action` implements Create work item (accepted), Ignore (rejected) and Not now (snoozed for 7 days, `snoozed_until` recorded). A card is single use (only an item still `candidate` can be resolved), every click is logged as a `slack` event, and under `summary_only` the card shows ids and titles but never the summary or the source text.
- `triage-extractor` and the admission policy engine (`inbox.admit`, `inbox.apply_extraction`) already existed from I1 and the agent files; I3 adds nothing new beyond wiring them.
- **Not done:** posting the card to Slack after a poll (needs the workspace, B3 part 2), the extractor run itself (a main-session step: `triage-extractor` per new id, then `inbox.py apply-extraction`), scheduling the poll (a `/loop` or the runner, M4), "Never for this pattern", and waking snoozed items (step I6).

## 14. Open points

- **Which monitoring tool each repo will use in production, and which transport fits.** the owner wants help choosing; deferred to a later session. Until then no repo has monitoring inputs, and `monitoring.production` stays false. When we take it up: compare options by repo (example-service on its k3s stack, example-app on Cloudflare Workers), what each can send to GitHub Issues or Slack, cost, and how little they need to collect given the no-real-data rule.
- Whether the owner wants candidate cards for **every** third-party Issue or a quieter weekly batch for low-priority ones.
- The 14-day regression window, 15-minute incident grouping and the hourly safety valve are proposals to tune with data. The daily cap is off by decision.
- Candidate cards for third-party Issues stay as one card per Issue (the default) until the owner says otherwise.

## 15. Changes to apply elsewhere (after step 9)

- New agent configuration `triage-extractor` (restricted) in `.claude/agents/`; `intake-analyst` reads extracted fields, not raw text.
- `protocol.md`: inbox format and statuses; `constitution.md`: admission policy and the quarantine rule.
- `registry/repos.yaml`: the `inputs` block; `validate_registry.py` update.
- `scripts/`: `inbox.py`, `sanitize.py`, `ingest_github.py`, `ingest_alert.py`.
