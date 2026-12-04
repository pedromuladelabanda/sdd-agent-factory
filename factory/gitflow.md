# Gitflow strategy

DRAFT, step 4 of the factory definition. Applies to every repo the factory works on, on top of each repo's own `CLAUDE.md`/`AGENTS.md`, which win on any conflict. The factory never overrides a repo's rules.

## 1. Principles

1. **One work item = one branch = one PR.** A bigger item is split into several work items (decided in the plan), each with its own branch.
2. **Short-lived branches from the integration branch.** The model is trunk-based with feature branches, not a heavy GitFlow with release branches. Each repo already declares `integration_branch` (`main`, `master` or `develop`); the factory uses that and never forces its own.
3. **`develop`, `staging` and `main` are protected branches, always.** Nobody on the factory pushes to them, and the only way code reaches them is a PR. The factory never merges, until the owner decides otherwise (see section 10). The factory's guard also treats each repo's registry `integration_branch` and `default_branch` as protected (for example `master` in example-game, treated like `main`).
4. **History is never rewritten once a branch is published.** No force push. Sync by merging the integration branch in.
5. **Every commit is traceable** to a work item and, when it implements behaviour, to AC ids.

## 2. Branches

| Kind | Name | Created from | Notes |
|---|---|---|---|
| Factory work item | `factory/<slug>` (slug is `NNN-short-name`) | tip of `integration_branch`, freshly fetched | Default |
| Repo with its own convention | the repo's `branch_pattern` (for example example-game `feature/story-<n>-<m>`) | same | Registry field `branch_pattern` overrides the default |
| Production bug found by monitoring | `bugfix/<task>` (task is the slug, `NNN-short-name`) | the production branch (`main`) | Only for bugs detected by monitoring once the repo is in production; see "Production bugfixes" below |
| Stacked (depends on an unmerged item) | `factory/<slug>` | the dependency's branch | Allowed only with the owner's OK; the PR is marked `stacked on #<n>` and its base is the dependency's branch until that merges |

- Lowercase, hyphens, ASCII, no spaces; the slug equals the spec folder or story file name when the repo has one.
- Before creating a branch, check no branch or open PR already exists for the slug. If one does, resume it instead of creating another.
- Hotfixes and monitoring-detected bugs follow the same rules and the same gates; urgency only changes priority, never skips a gate.

### Protected branches, promotion and production bugfixes

- **PR targets are only `develop`, `staging` or `main`** (or the repo's equivalent integration branch from the registry when it has none of these names, such as `master`). Feature, fix, chore and docs PRs target the repo's integration branch: `develop` where it exists, otherwise `main`.
- **Promotion** (`develop` -> `staging` -> `main`) is done with PRs too. For now only the owner opens and merges promotion PRs; the factory does not.
- **Production bugfixes** (`bugfix/<task>`): when a monitoring tool reports a bug in production and the fix is easy, it goes through the simple flow with the same gates. Proposal, to be confirmed by the owner: the branch is cut from `main`, the PR targets `main`, and the fix is then carried to `staging` and `develop` by a follow-up PR (or a merge the owner performs) so it is not lost. Until the repo is actually in production, monitoring bugs use the normal branch naming and the integration branch.
- **GitHub branch protection** on `develop`, `staging` and `main` (require a PR, no direct push, no force push, no deletion) is configured by the owner in each repo; the factory only checks the setting and reports when it is missing. A checklist per repo is kept in `state/`.

## 3. Working copies and ownership

- Each work item runs in its own **git worktree** of the repo's `local_clone` (path derived from the registry, never hard-coded), so the main clone stays clean and items can run in parallel.
- **One owner session per branch.** The dossier and events record which session owns the branch (host, session id). Before any commit or push, the agent runs `git fetch` and checks the remote branch has no commits it does not know. If it does, stop and ask the main session; do not overwrite or auto-merge a branch another session wrote to. (Lesson from example-app#28, where a cloud session and a local session both touched the same PR branch.)
- Cloud and local sessions share state through the pushed branch and the dossier only.

## 4. Commits

- **Conventional Commits** in English: `type(scope): summary`. Types: `feat`, `fix`, `refactor`, `test`, `docs`, `chore`, `ci`, `perf`. Scope is the slug or the story id of the repo (for example `feat(010-partner-with): ...`, `fix(14.4): ...`). Where the repo's history uses another scope style, follow the repo.
- **Order per slice** (see `tdd.md`): a `test(<scope>):` commit with the failing tests alone, then the `feat|fix|refactor(<scope>):` commit that makes them pass. A refactor-only change is its own commit.
- One slice is one reviewable commit pair, small enough to revert alone, leaving the repo green.
- Subject at most 72 characters, imperative, no trailing period. Body explains why, not what; lists the AC ids implemented (`AC: AC-1, AC-2`) and the work item (`Work-Item: <repo>/<slug>`).
- The attribution line required by the session is added as the last trailer.
- Messages are written to a file and passed with `git commit -F <file>` (shell hazard: backticks are executed inside quotes).
- Never commit secrets, real or sample real data, generated artefacts the repo ignores, or unrelated formatting churn. Run the secret scan before each push (section 9).
- No `--no-verify`, no skipping hooks, no `--amend` on commits already pushed.

## 5. Keeping the branch current

- Before opening the PR, and again whenever the integration branch moves and the PR is stale: `git fetch`, merge the integration branch into the feature branch (merge commit, no rebase of published work), re-run the repo verify command, push.
- Trivial conflicts inside the item's own files may be resolved by the developer. A conflict that touches behaviour outside the spec, or any doubt, is escalated and not guessed.
- Rebase is allowed only on a local branch that has never been pushed.
- If a PR sits idle for more than seven days (proposal), the factory syncs it, re-verifies and notifies the owner; it does not close it.

## 6. Push policy by autonomy level

| Autonomy | Local commits | Push of the feature branch | Open PR |
|---|---|---|---|
| `observe` | none | none | none |
| `supervised` | yes, through all gates | only after the owner's go-ahead | only after the owner's go-ahead |
| `autonomous` | yes | after CERTIFIED | after CERTIFIED, then notify the owner |

In every level: push only the feature branch, never integration or default, never with force, and never changes to `.github/workflows`, infra, billing or secrets without the owner's explicit OK (escalated before the work, not only before the push).

## 7. Pull requests

- **When:** only after local verification green, code-reviewer and security-reviewer PASS, scrum-master CERTIFIED, and (for `supervised`) the owner's go-ahead. See `flows.md` section 4 for the "ready PR" definition.
- **Base:** the repo's `integration_branch` (or the dependency branch for a stacked PR).
- **Title:** Conventional Commit style, `type(scope): summary`, matching the work item.
- **Body:** composed by `factory-pr`, mirroring the repo's PR template headings. Must contain: summary and link to the spec, flow (simple or complex), the FR -> AC -> TC -> test table with green status, the verification command output, reviewer verdicts (code, security, plan review when complex), triaged second-opinion findings when it ran, risks and rollback, manual-AC evidence, and the migration or `ask_first` notes if any. Ends with the attribution line the session requires.
- **Size:** simple-flow PRs follow the classification threshold (about 5 files, 150 lines). Complex PRs that grow past about 500 changed lines are split unless the owner agrees.
- **Labels:** `factory`, `flow:simple|complex`, and the work-item type. Created only if the repo already has them; the factory does not change repo labels or settings.
- **Reviewer:** the owner.
- **Draft vs ready:** opened ready only when everything above holds. If CI is red when the PR opens or later, the PR is converted to draft only by the owner; the factory leaves a comment and runs `ci-doctor`.

## 8. After the PR is open

- The factory watches CI (`collect_status.py`). A red run starts `ci-doctor`; its fix is a new commit on the same branch, never a force push.
- Review comments from the owner or bots are handled as new commits that cite the comment; replies are drafted by the factory and posted only if the owner approves (or per autonomy level).
- A review change that alters scope or AC goes back to the spec phase (section 8 of `flows.md`, including the repeated-send-back rule).
- The PR's state is mirrored to Slack in the item's thread.

## 9. Automated guard

`scripts/git_guard.py` is the only way the factory pushes (`check`, `push`, `pr`, plus `record-verify`, which runs the registry verify command and logs the result for the current HEAD). `record-verify` needs a clean working copy of the whole repo, whatever the workdir. The only path it ignores is `state/events.jsonl` of the factory's own repo (logging the verify would otherwise dirty it), matched literally from the repo top; `FACTORY_EVENTS` cannot widen it, and any other value exempts nothing. A failing `git status` is refused, not read as clean. It refuses to proceed if any of these hold:

- the target branch is the repo's `integration_branch` or `default_branch`;
- the push is a force push or rewrites commits already on the remote;
- the branch name does not match the default or the repo's `branch_pattern`;
- the branch is owned by another session (section 3);
- the diff touches `.github/workflows`, infra paths, or secret-like files without a recorded the owner approval;
- the secret scan finds a key, token or credential-like string, or real data files;
- the verify command was not recorded as green for the current HEAD;
- the autonomy level does not allow a push, or the owner's go-ahead is missing.

Implementation notes (B1):

- Besides the list above it checks that the working copy is on the branch, that every commit is a Conventional Commit, that the scrum-master `certify` event is `done`, and, for a PR, a Conventional Commit title and a non-empty body file.
- The go-ahead is read from the event log: the last `pr_go_ahead` gate event of the item must be `owner_verdict: approve`, or `mode: auto` with `factory_verdict: approve` when the repo's gate is `auto`. Record it with the `factory-gate` skill.
- Approvals for workflows, infra, data files and the repo's `ask_first` paths are passed as `--approve CLASS=REF`; the REF must already appear in `state/escalations.md` or the event log. Secret-like files and secret-like strings can never be approved: The owner handles those by hand.
- Findings never print the secret itself, only file, line and rule. Data files under `fixtures`, `testdata` or `mocks` directories are treated as synthetic.
- Stacked PRs (a base other than the integration branch) need `--stacked-ref` pointing at a recorded approval.

### Push credential only the guard can read (optional)

By default the guard pushes with the credentials of the account it runs under. The agent runs under the same account, so the guard is a policy: nothing but the deny list stops the agent from calling `git push` itself. To make it a lock:

1. Create a fine-grained token with push access to the factory's target repos only (no workflow, admin or merge rights).
2. Store it in a file owned by an account the agent does not run as, outside every working copy, mode 600.
3. Run the guard under that account (a service user, or a sandbox the agent cannot enter) with `FACTORY_PUSH_CREDENTIAL_FILE=<absolute path>`.

With the variable set, the guard refuses a file that is not a regular file owned by its user, is group or world readable (POSIX), or lives inside the working copy. It strips `GH_TOKEN`, `GITHUB_TOKEN`, askpass, the ssh agent, `GIT_CONFIG_*` and the user's git config from the child process, pushes only to an `https://github.com` remote, and scrubs the token from anything it prints. On Windows it cannot read ACLs, so the isolation must come from a separate Windows account.

Limits: this narrows what the agent can do by itself, it does not make the box safe. An agent that can run commands as the guard's account, or read its process environment, still gets the token. Without the variable the behaviour is unchanged.

It logs every decision as an event. Git hooks inside target repos are not used because the factory does not add files to repos it does not own.

## 10. Merging and cleanup

- **The factory never merges.** the owner merges, in GitHub. The merge strategy follows example-service's criterion: a **merge commit** that preserves the slice commits ("Merge pull request #n"), not squash and not rebase. It is recorded per repo in the registry as `merge_strategy` (default `merge`); an exception such as the squash used once in example-ci#3 is the owner's call at merge time and is not the factory's default.
- When `collect_status.py` sees the PR merged, the factory marks the work item `merged`, removes its local worktree and local branch, and starts the learn phase. Deleting the remote branch is left to the GitHub "delete branch on merge" setting or to the owner; changing repo settings needs his OK.
- Merge by the factory is a future, explicit decision based on the measurements in `flows.md` section 7, recorded in `state/decisions.md`; it would start with the simple flow on repos with green CI and branch protection.

## 11. Releases, tags and versions

Out of scope for now. The factory creates no tags, releases or version bumps unless the spec says so and the repo's own rules define how. The owner decides when to extend this.

## 12. Registry additions (proposed)

New or clarified optional fields per repo, set by `/factory-onboard` and confirmed by the owner:

```
branch_pattern: "factory/<slug>"      # exists today for example-game; default is factory/<slug>
merge_strategy: merge                 # default, example-service criterion; squash | rebase only by explicit decision
commit_style: conventional            # or a short description of the repo's own style
pr_template: ".github/pull_request_template.md"   # path, or none
```

`scripts/validate_registry.py` validates them.

## 13. Per-repo notes (from the registry; confirm at onboarding)

| Repo | Integration branch | Notes |
|---|---|---|
| example-service | `develop` (`main` is stale per its CLAUDE.md); a `staging` branch exists | Branches follow its own prefixes (`feat/`, `fix/`, `chore/`, `docs/`, `story/`); merge commits; its native `/pm` team and rules come first; CI is manual once per epic |
| example-app | `main` | No `develop`; feature branch plus PR to `main`; Conventional Commits already in use |
| example-ci | `main` | Every change is workflow-level, so `ask_first` always applies |
| example-game | `master` | `branch_pattern: feature/story-<n>-<m>`; mutation with 0 survivors before every push |
| example-scraper | `master` | Scraper and credential changes are `ask_first` |
| example-sandbox, example-rules | n/a | `observe`: no branches until their autonomy is raised |

## 14. Changing this document

Rules here are changed only by a recorded decision of the owner in `state/decisions.md`. Repo-specific exceptions live in that repo's registry entry, not here.
