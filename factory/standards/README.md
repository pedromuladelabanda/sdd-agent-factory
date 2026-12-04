# Standards

DRAFT, step 6 of the factory definition. The rules that planners, developers and reviewers apply to every work item: architecture, security, UX/UI and code quality. They are layered because repos use different languages and work in different ways: Python is not reviewed like Java.

## 1. The three layers

| Layer | Where | Scope |
|---|---|---|
| **L0 Core** | `core/architecture.md`, `core/security.md`, `core/ux-ui.md`, `core/code-quality.md` | Language-agnostic rules for every repo |
| **L1 Stack profile** | `stacks/python.md`, `java.md`, `typescript.md`, `csharp-unity.md`, `infra-shell.md` | Work model, tooling, idioms and pitfalls of one language or stack |
| **L2 Repo** | the repo's own `CLAUDE.md`, `AGENTS.md`, constitution, ADRs, architecture docs, `project-context.md` | Rules of that product |

### Precedence

1. **L2 beats L1 beats L0**, because the factory never overrides a repo's rules (constitution, section 5).
2. **Exception: security.** If an L2 rule contradicts an `SEC-*` rule, the agent does not pick one: it records the conflict in `state/escalations.md` and the owner decides.
3. A rule can be relaxed for a repo only by a recorded decision (`state/decisions.md`), never by an agent on its own.

## 2. Rule format

Every rule has an id, a severity and a check type:

- **Severity:** `B` blocker, `M` major, `m` minor. B and M make a reviewer BLOCK; m is listed and does not block (same scale as the finding format in `team.md`).
- **Check:** `tool` (a configured tool decides, no judgement), `review` (a reviewer decides), `plan` (decided in the plan and verified by the architect post-check).
- Findings cite the rule id, for example `ARCH-04`, `SEC-03`, `PY-07`.

## 3. Mechanical first, judgement second

- Formatting, lint, type checks, tests, dependency audit and secret scan run as part of the verify step. A reviewer does not spend effort on what a tool already checks; a tool failure is a blocker by itself (`CODE-08`).
- If a repo lacks a tool the profile recommends, the rule falls back to `review` and the gap is reported in a "standards gap report" (section 6). The factory never adds linters or config to a repo silently; it proposes a `chore` work item.

## 4. Scope of a review: changed code only

Reviewers judge the diff. Pre-existing violations are not fixed inside an unrelated item (`CODE-07`, matching example-service's "surgical changes" rule); they are listed as tech-debt proposals for the owner.

## 5. Who applies what

| Standard | Plan section | Reviewer |
|---|---|---|
| `ARCH-*` | 4, 5.1 | architect (plan and post-check), code-reviewer |
| `SEC-*` | 5.2 | security-reviewer |
| `UX-*` | 5.3 | ux-reviewer |
| `CODE-*` and stack rules | 7, 11 | code-reviewer, developer self-check before handing off |
| Test rules | 6 | qa-engineer (see `tdd.md`) |

## 6. Resolving which standards apply to a work item

1. Start from the registry `stack` tags of the repo (a monorepo may map to several profiles), or its explicit `standards` list when present.
2. Narrow by the extensions of the files the plan says will change. Each changed file is judged by its own profile (a Java change in example-service gets `java`, the Outlook add-in gets `typescript` and the UX rules, a workflow file gets `infra-shell`).
3. The orchestrator writes the resolved list, plus the L2 documents to read, into the dossier ("Standards applied") so every agent works from the same list.

Tag to profile mapping (proposed):

| Registry tag | Profile |
|---|---|
| `python`, `fastapi`, `sqlalchemy` | python |
| `java-21`, `maven` | java |
| `typescript`, `pnpm`, `hono`, `cloudflare-workers`, `expo`, `frontend`, `outlook-addin` | typescript |
| `unity`, `csharp`, `dotnet` | csharp-unity |
| `bash`, `github-actions`, `opentofu`, powershell scripts | infra-shell |

`UX-*` applies to any item with user-visible change, regardless of profile.

### Registry additions (proposed)

```
standards: [core, typescript]        # optional; default derived from `stack`
design_reference: "docs/DESIGN.md"   # optional; path to design system or UX guidance, else "existing UI"
```

`/factory-onboard` also produces a **standards gap report** per repo: which recommended tools (formatter, linter, type checker, test runner, dependency audit, secret scan, architecture tests) exist, which do not, and the proposed `chore` items. The owner decides which become work items.

## 7. How the stacks differ (why there are profiles)

| Dimension | Python | Java | TypeScript | C# / Unity | Shell / YAML / IaC |
|---|---|---|---|---|---|
| Types | dynamic, opt-in hints | static, compile-time | static but erased, `strict` needed | static, nullable refs opt-in | none |
| What catches mistakes | tests and linters at runtime | compiler first, then tests | compiler plus runtime validation at boundaries | compiler, plus play-mode behaviour | linters, dry runs |
| Dependencies | virtualenv plus lockfile | Maven modules, BOMs | pnpm workspaces, lockfile | Unity packages, NuGet | pinned versions and SHAs |
| Typical structure | scripts and packages, `src/` layout | layered, DI-managed, multi-module | monorepo packages, hexagonal where declared | scene plus components, assembly definitions | scripts and declarative files |
| Test style | pytest fixtures, parametrised | JUnit 5, slow integration separated | Vitest, in-process API tests | EditMode fast, PlayMode slow | bats or dry-run checks |
| Review emphasis | typing discipline, mutability, async blocking | layering, transactions, nullability, equality | `any`, unvalidated input, platform APIs | per-frame allocations, lifecycle, `.meta` files | quoting, idempotence, least privilege |
| Verify command shape | lint plus types plus pytest | `mvn verify` | typecheck plus lint plus test | batch-mode tests, analyzers, mutation | syntax check plus lint |

## 8. Changing the standards

Standards change only through a retro finding or a the owner decision, recorded in `state/decisions.md`. The `docs-writer` applies approved changes. Each rule keeps its id forever (retired ids are not reused), so old findings stay readable.
