# Independent verification: fix group W3-25

Commit verified: `1f202eb` "W3-25: a malformed catalogue entry can no longer
crash every boot", checked out detached in an isolated worktree
(`.claude/worktrees/wf_5aa504c8-5ba-48`), parent `603f2e7`.

Claims to fix `docs/audit/BLIND-RUN-BCD-W3.json` `survivors[71]`
(`unit: llm-agents`, `index: 13`, `severity: MONEY`): a malformed OpenRouter
`/models` entry (a dict inside `supported_parameters`, or a non-list
`output_modalities`) raised `TypeError`/`AttributeError` out of
`parse_free_models`, escaping `fetch_free_models` (documented "Never raises"),
`ModelCatalog.refresh`, `_build_agents` and `build()`, all unguarded, killing
the process at every boot.

Files touched: `src/tbot/llm/catalog.py` (+17/-3), `tests/test_llm_catalog_malformed_entry.py` (new, 122 lines, 7 test cases / 4 test functions, 3 parametrized).

## 1. ruff and full suite (real numbers, not summary lines)

- `ruff check src tests scripts` -> **All checks passed!** (clean tree, run twice: once before mutation testing, once confirmed clean after restore).
- Full suite, `pytest -q -p no:randomly --junitxml=...`, counted from the
  junitxml (not the `-q` dot summary):
  - **tests: 4597, failures: 0, errors: 0, skipped: 9**
  - Exit code 0.

## 2. Mutation-proving every test the fix added

`tests/test_llm_catalog_malformed_entry.py` has 4 test functions (3
parametrized into 7 total cases). I reinstated each of the three pieces of
the defect the commit message names, one at a time, with the other two left
fixed, ran only this test file, confirmed the expected tests failed with the
exact original exception, then restored via `Edit` back to the identical
diff (`git diff --stat src/tbot/llm/catalog.py` empty after each restore,
and empty at the end).

- **Mutation A** -- `params = set(entry.get("supported_parameters") or [])`
  (the original unguarded `set()`): killed
  `test_an_unhashable_or_scalar_catalogue_field_...[unhashable parameter]`,
  `[scalar parameters]`,
  `test_one_malformed_entry_took_down_the_whole_roster_including_the_good_ones`,
  `test_fetch_free_models_documented_never_raises_but_raised_typeerror`.
  Failure was the exact `TypeError: unhashable type: 'dict'` the commit
  describes.
- **Mutation B** -- `if outputs is not None and list(outputs) != ["text"]:`
  (the original unguarded `list()`): killed
  `test_an_unhashable_or_scalar_catalogue_field_...[scalar output modalities]`
  and `test_one_malformed_entry_took_down_the_whole_roster_including_the_good_ones`.
  Failure was `TypeError: 'int' object is not iterable`.
- **Mutation C** -- `except (httpx.HTTPError, ValueError) as exc:` (dropping
  `TypeError, AttributeError`): killed
  `test_a_parse_defect_escaped_fetch_free_models_instead_of_returning_none`
  and
  `test_a_malformed_catalogue_crashed_the_boot_refresh_instead_of_keeping_the_seed`.

Every one of the 7 test cases was killed by at least one mutation. **0 of 7
are decorative.** With the fix restored, all 7 pass again (verified: `.......`
[100%], full file re-run clean, `git diff` on the file empty).

## 3. Call path traced from `tbot.app:main` to the fixed code

- `main()` (app.py:5071) -> `app = build()` at **app.py:5215**, not inside any
  `try/except`. A raise here propagates out of `main()`.
- `build()` (app.py:3978) -> `_build_agents(config)` at **app.py:4832**, not
  guarded.
- `_build_agents()` (app.py:2307) -> `ModelCatalog(...)` then
  `catalog.refresh(dt.datetime.now(dt.UTC))` at **app.py:2337-2338**, not
  guarded.
- `ModelCatalog.refresh()` (catalog.py:186) -> `fetch_free_models(...)` at
  **catalog.py:198**, whose `try/except` is the fix's second half.
- `fetch_free_models()` (catalog.py:119) -> `parse_free_models(resp.json())`
  at **catalog.py:138**, inside the `try` block -- the fix's first half.

Confirmed by grep that `ModelCatalog(` is constructed in exactly one
production call site (`app.py:2336`); the only other constructions are in
`tests/test_llm_catalog.py` and the new test file. So this is the only path
that reaches the fixed code, and it is unguarded end to end before the fix --
the commit's "no raise added, two removed" claim checks out: before the fix,
a malformed payload raises out of `main()` uncaught; after, `refresh()`
returns `False`, `last_error = "catalogue unreachable"`, the seed roster
stands.

Not on the replay path: grepped `ModelCatalog|fetch_free_models|parse_free_models|_build_agents`
across `src/tbot/` -- no hits outside `app.py` (the one call site) and
`llm/catalog.py`/`llm/router.py` (comment only). `rebuild_portfolio` (in
`storage/trades.py`) and `build()`'s ledger-replay steps do not touch the LLM
catalog at all.

## 4. Live-ledger replay

Copied `~/.trading-bot/tbot.sqlite3` **once**, read-only source
(`sqlite3.connect("file:...?mode=ro", uri=True)` -> `.backup()` into a
scratch copy under the session scratchpad, never opened the live file in any
other mode), replayed against this worktree's `src`:

1. `connect()` + `migrate()` the copy, then `rebuild_portfolio(conn, 1000.0)`
   directly: **ok** -- `cash=957.75, open_positions=0`. No raise.
2. `app.build(env)` against the copy (`TBOT_SQLITE_PATH` pointed at the copy,
   `TBOT_ALLOW_WEBULL` unset, no `OPENROUTER_API_KEY` so `_build_agents`
   takes its early "no api key" return and never calls the network): **ok**
   -- `Application` built, `StrandedBookBroker` (expected: no venue armed in
   this replay, so the desk correctly halts rather than trading -- this is
   the existing "DESK HALTED AT BOOT" safety behavior, not a symptom of this
   fix), `open_positions=0`, `cash=957.75`, matching step 1.

Both steps completed without exception. Report: **ok**.

The ledger copy, its replay data directory and the scratch scripts were
deleted after the run (`rm -rf` the scratch subfolder); `git status
--porcelain --ignored` in the worktree shows nothing (checked before and
after; only ignored `__pycache__`/`.pytest_cache`/`.ruff_cache` appeared
during the run and were removed).

## Verdict

- ruff: clean.
- Full suite: 4597 tests, 0 failures, 0 errors (9 pre-existing skips,
  unrelated to this change).
- All 7 of the fix's own test cases are mutation-proven; none are
  decorative.
- Call path traced end to end: the fix sits on the one and only path from
  `main()` -> `build()` -> `_build_agents()` -> `ModelCatalog.refresh()` ->
  `fetch_free_models()` -> `parse_free_models()`, and that path is not shared
  with `rebuild_portfolio` or any replay code.
- Ledger replay (`rebuild_portfolio` then `build()`) against a live copy of
  the ledger: ok, both steps.

**safe_to_merge: true**
