# Stack profile: Python

Applies to registry tags `python`, `fastapi`, `sqlalchemy` (example-scraper today). The repo's own tool config wins; tools below are defaults to recommend when the repo has none. Core rules still apply.

## Work model

- **Dynamic language: the compiler will not catch you.** Types are opt-in, so discipline replaces the compiler: type hints on every new or changed public function, and a type checker run on the changed modules.
- **Environment:** isolated virtual environment, dependencies declared and locked (`pyproject.toml` plus a lockfile, or pinned `requirements`). Never install into the system interpreter; verify commands run inside the environment.
- **Structure:** `src/` layout or a clear package; scripts are thin entry points that call importable functions, so they can be tested.
- **Tests:** pytest, fixtures and parametrisation; tests are plain functions; async code with the repo's async test plugin. Behaviour is checked at runtime, so tests carry more of the safety net than in Java.
- **Async vs sync:** do not mix. Blocking calls inside `async` code are blockers.

## Default verify shape

`ruff check` and `ruff format --check`, `mypy` or `pyright` on changed packages, `pytest`, `pip-audit`, secret scan. Use the repo's `verify` command from the registry when it differs.

## Rules

| Id | Rule | Sev | Check |
|---|---|---|---|
| PY-01 | New or changed public functions have type hints; the type checker passes on changed modules; `Any` and `type: ignore` carry a reason | M | tool |
| PY-02 | No mutable default arguments; no module-level mutable state used as a cache or global without a reason | M | tool, review |
| PY-03 | No bare `except:` or broad `except Exception` that swallows; re-raise or handle the specific error, keep the cause (`raise ... from`) | M | tool, review |
| PY-04 | Datetimes are timezone-aware (UTC); no naive `datetime.now()` for stored or compared values; money uses `Decimal` | M | review |
| PY-05 | No `subprocess` with `shell=True` and interpolated input; no `eval`/`exec`; no `pickle` or unsafe `yaml.load` on untrusted data | B | tool |
| PY-06 | SQL through the ORM or parameter binding only; sessions and transactions have a clear scope and are always closed | B | review |
| PY-07 | HTTP clients (httpx, requests) set timeouts, verify TLS, and bound retries; responses are validated before use | M | review |
| PY-08 | External data is validated with a schema (for example Pydantic) at the boundary, not trusted as dicts | M | review |
| PY-09 | No blocking I/O or `time.sleep` inside `async` functions; browser automation (Playwright) uses explicit waits, not fixed sleeps | M | review |
| PY-10 | Context managers (`with`) for files, connections and sessions; no resource left to garbage collection | M | review |
| PY-11 | No import-time side effects (network, file writes, heavy computation); entry points guarded with `if __name__ == "__main__"` | m | review |
| PY-12 | Use `pathlib` and the standard library for paths and files; no hard-coded separators or absolute paths | m | review |
| PY-13 | Logging via `logging` (not `print`) in application code, with levels and no secrets | m | review |
| PY-14 | New dependencies pinned in the lockfile, and `pip-audit` clean | M | tool |
| PY-15 | Tests: fixtures over globals; no real network or time (inject or freeze); parametrise cases instead of loops in a test | M | review |

## Review emphasis

Typing discipline, mutability and shared state, error handling breadth, async correctness, validation at boundaries, and that scraping or external-account code respects the repo's `ask_first` and `risk_note`.
