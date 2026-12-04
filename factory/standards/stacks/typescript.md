# Stack profile: TypeScript

Applies to registry tags `typescript`, `pnpm`, `hono`, `cloudflare-workers`, `expo`, `frontend`, `outlook-addin` (example-app, and example-service's frontend and Outlook add-in). The repo's own constitution, tsconfig and lint config win. Core rules and, for interfaces, `UX-*` still apply.

## Work model

- **Types exist only at compile time.** Anything that arrives at runtime (HTTP bodies, storage, third-party APIs, environment) is `unknown` until validated by a runtime schema (for example Zod). Types without validation at the boundary give false confidence.
- **Strictness:** `strict` on; `any` and non-null assertions need a written reason; type assertions (`as`) are a finding unless narrowed first.
- **Monorepo:** pnpm workspaces. Packages respect the dependency direction the repo declares (for example a core package that is game-agnostic, with no runtime dependencies and no platform APIs). Cross-package imports go through the package's public entry, never into another package's internals.
- **Multiple runtimes:** shared code must run on every runtime the repo targets (Node, Cloudflare Workers, browser, React Native / Hermes). Node-only or DOM-only APIs do not belong in shared packages.
- **Tests:** Vitest. API code is tested in-process through the framework's request helper; domain code as plain functions. UI logic is tested as hooks or pure functions; visual behaviour needs manual acceptance criteria with evidence.
- **UI (React, Expo):** accessibility and platform differences are part of the change; list rendering and re-render cost are reviewed.

## Default verify shape

`pnpm install --frozen-lockfile`, `pnpm typecheck` (`tsc --noEmit` per package), lint (ESLint or Biome), `pnpm test`, `pnpm audit`, secret scan. Use the repo's `verify` command from the registry (example-app: install, typecheck, test).

## Rules

| Id | Rule | Sev | Check |
|---|---|---|---|
| TS-01 | `strict` mode; no new `any`, no `@ts-ignore` or `@ts-expect-error` without a reason and an issue; assertions only after narrowing | M | tool, review |
| TS-02 | External data enters as `unknown` and is parsed with a runtime schema before use; types are derived from the schema | B | review |
| TS-03 | No floating promises: every promise is awaited, returned or explicitly handled; no `async` functions passed where a sync callback is expected | M | tool |
| TS-04 | Domain and shared packages import nothing from adapters, frameworks, DOM, Node or platform APIs; dependency direction follows the repo's declared architecture | B | tool, review |
| TS-05 | Shared code runs on every target runtime (Workers, Node, browser, React Native); no runtime-exclusive API in it | M | review |
| TS-06 | Imports go through package public entry points; no deep imports into another package | M | tool |
| TS-07 | Equality with `===`; no implicit coercion; no `==null` tricks unless the repo does | m | tool |
| TS-08 | Dates: explicit timezone handling; no reliance on the local zone; no `Date` arithmetic by hand where a library or the repo's utilities exist | M | review |
| TS-09 | Errors are typed or discriminated results where the repo uses them; no throwing strings; `catch` variables are `unknown` and narrowed | M | tool, review |
| TS-10 | Prefer discriminated unions and `as const` objects over enums unless the repo uses enums; exhaustive checks on unions | m | review |
| TS-11 | React: hook rules respected (dependency arrays complete, no hooks in conditions), no state derived from props without reason, keys stable, long lists virtualised | M | tool, review |
| TS-12 | UI: accessibility props and roles present, text through the localisation layer, platform differences handled (iOS, Android, web) | M | review |
| TS-13 | API handlers: input validated, response shape typed, errors mapped to proper status codes, no leaking internals | M | review |
| TS-14 | Environment and bindings accessed through one validated config module, not read ad hoc | M | review |
| TS-15 | Dependencies: lockfile committed and updated; `pnpm audit` clean; no dependency added to a package that must have none | M | tool |
| TS-16 | Tests: Vitest, AC id in the name, no `.only` or `.skip`, no real network or clock, factories over shared mutable fixtures | M | tool, review |

## Review emphasis

Runtime validation at boundaries, package and runtime boundaries, async correctness, the use of `any` and assertions, UI states and accessibility, and rule or validation logic covered by tests for the valid case, each violation and edge cases when the repo's constitution demands it.
