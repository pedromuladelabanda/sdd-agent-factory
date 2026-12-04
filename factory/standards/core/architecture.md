# Core standard: architecture

Severity B/M/m. Check: tool, review, plan. See `../README.md`. The repo's own architecture rules (constitution, ADRs, `ARCHITECTURE.md`) always come first.

| Id | Rule | Sev | Check |
|---|---|---|---|
| ARCH-01 | The change respects the architecture the repo declares (constitution, ADRs, architecture docs, context map). A violation needs a documented exception approved by the owner in the plan | B | plan, review |
| ARCH-02 | Dependency direction is preserved: domain or core code does not import infrastructure, frameworks, UI or platform APIs. Use the repo's architecture tests or import rules when configured | B | tool if configured, else review |
| ARCH-03 | Modules or bounded contexts talk only through their public interface. A new crossing between contexts is named in the plan and justified | M | plan, review |
| ARCH-04 | Public contracts (HTTP API, events, DTOs, CLI flags, config keys, file formats) stay backward compatible or are versioned. A breaking change is explicit in the plan and approved by the owner | B | plan, review |
| ARCH-05 | Data changes: migrations are backward compatible (expand, then contract), idempotent, have a stated rollback, and lose no data. Running one against a live database is `ask_first` | B | plan, review |
| ARCH-06 | Simplest design that satisfies the spec. No speculative abstraction, no interface with one implementation without a reason, no configuration nobody asked for | M | review |
| ARCH-07 | Reuse before adding: search for an existing helper or pattern; follow the neighbouring code's structure | M | review |
| ARCH-08 | A new dependency is justified in the plan (need, alternatives considered, license, maintenance, size), pinned, and the lockfile is updated | M | plan, tool |
| ARCH-09 | Configuration and secrets come from environment or config, not from code. No hard-coded hosts, ports, absolute paths or OS-specific assumptions (the stack must be movable to another host and OS) | M | review |
| ARCH-10 | A failure strategy exists: errors surface and are handled at the right layer, none swallowed; timeouts on every outbound call; retries only on idempotent operations | M | review |
| ARCH-11 | Jobs, handlers and retried operations are idempotent; shared state is protected; ordering assumptions are explicit | M | review |
| ARCH-12 | Observability: structured logs with a correlation id, no secrets or personal data; a new critical path has a way to detect failure (log, metric or alert) | M | review |
| ARCH-13 | Designed for testing: behaviour can be tested without heavy infrastructure; time, randomness and external systems are injectable | M | review |
| ARCH-14 | Significant, costly-to-reverse decisions are recorded in the repo's decision log (ADR or equivalent) | m | review |
| ARCH-15 | No unbounded queries, loops, caches or memory growth on hot paths; no N+1 access patterns | M | review |
| ARCH-16 | The change stays inside the plan's boundaries (files, modules, contracts). Anything outside is a plan deviation, accepted or reworked at the architect post-check | M | plan |
| ARCH-17 | Cross-platform or multi-runtime code (shared packages) uses no API exclusive to one runtime unless the repo's rules allow it | M | review |
