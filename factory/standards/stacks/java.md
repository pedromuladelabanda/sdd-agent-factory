# Stack profile: Java

Applies to registry tags `java-21`, `maven` (example-service backend and connector today). The repo's own build, tool config and architecture docs win; tools below are defaults to recommend when the repo has none. Core rules still apply. Framework specifics (Spring, Quarkus or other) are read from the repo, not assumed.

## Work model

- **The compiler is the first reviewer.** Compile warnings are treated as findings; the design leans on types, immutability and explicit contracts rather than on runtime checks.
- **Build:** Maven, often multi-module. A change in a module must build with its dependents; verify runs from the root, not only inside one module. Versions are managed in the parent or BOM, not scattered.
- **Structure:** layered or hexagonal, with dependency injection managing wiring. Architecture rules are enforced by architecture tests where the repo has them. Package-by-feature or context boundaries come from the repo's architecture docs (for example a context map).
- **Java 21:** prefer records for data carriers, sealed types and pattern matching where they simplify, virtual threads only if the repo has adopted them.
- **Tests:** JUnit 5 with AssertJ and Mockito (or the repo's choices). Fast unit tests are separated from slow integration tests (containers, k3d); the verify command says which run by default. Integration tests need an AC that requires them.
- **Persistence and migrations:** schema changes go through the repo's migration tool (for example Flyway), versioned and never edited after merge.

## Default verify shape

`mvn verify` from the root (compile, unit and integration tests as configured), formatter check (Spotless or Checkstyle), static analysis (SpotBugs or Error Prone), dependency vulnerability audit, secret scan. Use the repo's `verify` command from the registry when it differs (example-service uses `scripts/ci-local.ps1`).

## Rules

| Id | Rule | Sev | Check |
|---|---|---|---|
| JAVA-01 | Layering respected: controllers and adapters hold no business rules; domain code has no framework or persistence imports; enforced by architecture tests when present | B | tool, review |
| JAVA-02 | Nullability is explicit: no returning `null` for collections; `Optional` only as a return type, never as a field or parameter; annotations or contracts as the repo uses | M | review |
| JAVA-03 | Prefer immutability: records or final fields for value objects; no exposing internal mutable collections | M | review |
| JAVA-04 | `equals` and `hashCode` consistent, and only on stable fields; never on mutable or lazy entity state | M | review |
| JAVA-05 | Transactions: boundaries at the service layer, declared explicitly, no I/O to external systems inside a long transaction without a reason; read-only transactions marked | M | review |
| JAVA-06 | Persistence: no N+1 or unintended lazy loading at the API layer; queries parameterised and paginated; entities not exposed directly through the API | M | review |
| JAVA-07 | Exceptions: no catching `Exception` or `Throwable` broadly; checked versus unchecked follows the repo policy; the cause is preserved; no exceptions for control flow | M | tool, review |
| JAVA-08 | Resources through try-with-resources; executors and threads are managed, named and shut down | M | review |
| JAVA-09 | Concurrency: shared state guarded or immutable; no blocking calls on request threads that should not block; `static` mutable state is a finding | M | review |
| JAVA-10 | Dates and time: `java.time` only, with an injected `Clock` for testable time; zones explicit; money in `BigDecimal` with a scale and rounding mode | M | review |
| JAVA-11 | Streams stay readable; no side effects inside `map` or `filter`; prefer loops when clearer | m | review |
| JAVA-12 | Dependency injection by constructor; no field injection in new code unless the repo does; no service locators | m | review |
| JAVA-13 | Validation at the boundary (bean validation or equivalent); no unvalidated input reaching the domain | B | review |
| JAVA-14 | Logging with a facade and parameterised messages; no string concatenation in log calls; no sensitive data | m | tool, review |
| JAVA-15 | New dependency declared once in the dependency management section; audit clean; no snapshot versions | M | tool |
| JAVA-16 | Tests: one behaviour per test, AC id in the name, no `@Disabled`, no `Thread.sleep`, slow tests tagged and separated | M | tool, review |
| JAVA-17 | Migrations are new versioned files, backward compatible with the running version, never modified after merge | B | review |
| JAVA-18 | No reflection or serialization of untrusted types; no native Java deserialization of external input | B | review |

## Review emphasis

Layering and context boundaries, transaction scope, persistence behaviour, nullability and immutability, equality contracts, time and money handling, and test speed separation.
