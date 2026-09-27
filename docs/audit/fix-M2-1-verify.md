# Fix M2-1: independent verification

**Where this file is.** It is written in the verifier's worktree (`.claude/worktrees/wf_daa95512-382-1/docs/audit/`). The harness isolates this agent and refused a write to the shared checkout's `docs/audit/fix-M2-1-verify.md`. That shared path already holds an untracked file of the same name from an earlier run, and this file is not it.

## Summary

- **Commit verified:** `ceab1e3` (detached). It is a merge of `e980756` onto `211a8db`.
  - `211a8db` is the merge-base with `base_tsla`.
  - `base_tsla` has since moved to `1940b0b`, so this merge would not be a fast-forward.
- **Claimed target:** survivors[2] in `docs/audit/BLIND-RUN-BCD-M2.json`. That entry is unit `storage-config-mirror`, rated MONEY. A mirror statement with no deadline can block the trading loop in `recv`.
- **Files changed:** two.
  - `src/tbot/storage/postgres.py`: +204 / -5
  - `tests/test_postgres_mirror_statement_deadline.py`: new, 8 tests

**What the diff adds, on top of the `_execute` timer that A2-5 already merged:**
- TCP keepalive options at `connect` (20 s idle, 5 s interval, 3 probes).
- `_bound_statements`. It wraps `Connection.wait` with a total `timeout` of 1.5 x `statement_timeout_s`. This bounds the statements that bypass `_execute`: `config_table._from_postgres`, `purge_excluded` and `config_sync.clear_rows`.
- `_abandon`. It closes the connection and backs the breaker off exponentially.
- A byte bound on mirror batches: `_batches`, `MAX_STATEMENT_BYTES` = 512 KiB.
- `_query` returns `None` on a closed connection.

| check | result |
|---|---|
| `ruff check src tests scripts` | All checks passed (exit 0) |
| Full suite, run 1, counted from junit | **4,183 tests, 0 failures, 0 errors, 9 skipped** (171.6 s) |
| Full suite, run 2 | 4,183 / **1 failure** / 0 / 9 (344.0 s, load average about 31). The failure is a wall-clock microbenchmark in an unrelated file (see 1.1). |
| Full suite, run 3 | **4,183 / 0 / 0 / 9** (459.5 s, load average about 30) |
| Added tests that fail with their defect reinstated | **8 of 8** |
| Decorative added tests | **0** |
| Call path from `tbot.app:main` | Traced (section 3) |
| Live-ledger replay | `rebuild_portfolio` **ok**; `build()` **ok** |
| New raises traced to every caller | Done. Every caller catches `Exception` (section 3.3). |
| Blocking items open | **0** |
| **safe_to_merge** | **true** |

## 1. Lint and suite

- Ruff: `All checks passed!`, exit 0.
- Command: `pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`, run from the worktree.
- Counts come from `<testsuite>` in the junit file, not from the summary line.
  - Run 1: `tests="4183" failures="0" errors="0" skipped="9"`
  - Run 3: `tests="4183" failures="0" errors="0" skipped="9"`

### 1.1 The single failure in run 2

- **Test:** `tests/test_an_unknown_greek_is_not_a_confident_zero.py::test_the_solved_book_is_not_slower_for_carrying_a_vega`.
- **Assertion:** `vega costs 2.34x gamma over 1963 rows`. It is a wall-clock timing ratio.
- **Why it is not this diff:**
  - The file is not touched by the diff. `git diff --name-only HEAD~1 HEAD` lists only `postgres.py` and the new test.
  - Many agents were running at the same time, and the load average was about 31.
  - The test passed 3 of 3 times in isolation, and it passed in runs 1 and 3.
- **Classification:** a load-sensitive flake. It is recorded here, not dismissed.

## 2. Mutation proof of the added tests

**Method:**
- Each mutation was applied to a scratch copy of `src/` and `pyproject.toml`, together with the test file and `conftest.py`. The copy lived in a private scratch directory.
- Pytest's `pythonpath = ["src", "."]` was confirmed to import the copy: `tbot.__file__` pointed into it.
- The whole new test file was run against each mutation, and outcomes were read from junit.
- The worktree `src/` was never edited.

**Baselines:**
- With the fixed source, all 8 pass.
- With the pre-fix `postgres.py` (from `211a8db`), 3 fail and 5 pass:
  - settings-read: blocked more than 10 s
  - batch-too-large: ImportError, because the constant did not exist yet
  - keepalive: `7800 <= 60`

| mutation (defect reinstated) | tests that FAIL |
|---|---|
| no keepalive options at connect | `test_a_silent_connection_is_found_by_keepalive_not_the_two_hour_default` (`7800s (idle 7200 + 75 x 8)`) |
| `_bound_statements` never installed | `test_a_settings_read_on_the_mirror_connection_that_never_answers_hangs_boot` (still blocked after 10 s) |
| backstop passed as `interval` rather than `timeout` (psycopg 3.1 semantics) | same settings-read test (still blocked after 10 s) |
| backstop keeps the connection instead of closing it | settings-read test (`a connection left mid-reply was kept`) |
| `_abandon` does not record its reason | settings-read test (`'no answer' in ''`) |
| batches split by row count only, as before the fix | `test_a_batch_too_large_for_the_deadline_is_cut_off_every_cycle_for_ever` (`2548 KiB statement went on the wire`) |
| no statement deadline at all (`_execute` untimed, no backstop) | `test_a_mirror_statement_that_never_answers_cannot_hold_the_trading_loop`, `test_a_stalled_mirror_is_not_redialled_in_the_same_cycle`, `test_a_queued_row_whose_replay_never_answers_stays_queued`, and the settings-read test (each blocked for 10 s) |
| no hold-off after a cut (`_execute` and `_abandon` do not set `_retry_at`) | `test_a_stalled_mirror_is_not_redialled_in_the_same_cycle` (`drain waited 0.5s`) |
| backstop factor 0.1, too tight (requirement zero) | `test_a_statement_answered_inside_the_deadline_is_not_cut_off` (`an answered write was queued`), plus test 1 and batch-too-large |
| `_execute` deadline x0.05, too tight (requirement zero) | `..._answered_inside_the_deadline_is_not_cut_off`, batch-too-large |
| byte bound 64 KiB, too tight (requirement zero) | `test_a_batch_as_wide_as_the_live_ledger_still_goes_as_one_statement` (`5 statements of [58, 58, 58, 58, 8] KiB`) |
| `_query` closed-connection check removed | **none**. This change is unguarded (see 5.2). |

- **Genuine guards: 8 of 8. Decorative: 0.**
- The two requirement-zero tests fail when the guard is made too tight. So the guards are tested in both directions.

**Note on tests 1 to 3:**
- They pass on the pre-fix source, because the A2-5 `_execute` timer already guards them.
- They fail when that deadline is removed, so they are genuine guards. But they guard A2-5's defect rather than a line of this diff.
- They largely duplicate two tests in `tests/test_postgres_mirror_statement_bound.py` (A2-5):
  - `test_a_mirror_query_the_server_never_answers_does_not_hang_the_loop`
  - `test_a_severed_mirror_is_not_redialled_in_the_same_cycle`

## 3. Call path from `tbot.app:main`

### 3.1 Boot

1. `main` (app.py:4779) calls `app = build()` (app.py:4923).
2. `build` (app.py:3724) constructs `PostgresMirror(queue_path=...)` (3744).
3. It then calls `mirror.connect()` (3748). This sets the **keepalives** and calls **`_bound_statements(self._conn)`**.
4. It then calls `apply_schema` (through `_execute`) and `settings.seed` (config_table:634, which calls `purge_excluded` directly on `mirror._conn`, bounded by the **backstop**).
5. Next is `apply_overlay(config, settings.load(config))`. This calls `ConfigTable._from_postgres` (config_table.py:761), which executes directly on `mirror._conn` and is bounded by the **backstop**.
6. The same bound applies to `config_sync.clear_rows` (config_sync.py:203), reached from `config_sync` line 265 (its own `PostgresMirror`) and line 307.

### 3.2 Loop

1. `main` calls `_run_loop` or `_serve` (app.py:4957-4963).
2. `Supervisor` calls `run()`, which calls `Application.run` (1243), which calls `run_once` (954).
3. `run_once` calls `engine.tick`, then `_record_history` (1065, inside a `try`).
4. `_record_history` calls `_mirror_ledger` (1434).
5. `_mirror_ledger` calls `mirror.mirror_local(self.conn)` (1837). That goes through `_send`, which calls **`_batches`** and then `_insert_many` / `_execute`. `_mirror_ledger` also calls `mirror.drain(limit=200)` (1842). Both calls are inside `except Exception`.

### 3.3 New raises and their callers

- **What raises:** `bounded` raises psycopg `OperationalError` (`_no_answer`), or re-raises the underlying error.
- **Where it can surface:** only from psycopg calls on the mirror's own connection:
  - postgres.py:817, 853, 878, 940, 965, all inside `try/except Exception`, or in `write`/`_send`/`drain`, which catch it
  - config_table.py:664 and 761 (`except Exception`)
  - config_sync.py:203 (`except Exception`)
- `connect()` itself does not go through `Connection.wait` (psycopg dials with `_wait_conn`). `_bound_statements` raises nothing; an old psycopg only logs a warning and records an error.
- `_wire_bytes` and `_batches` are written not to raise: `str()` fallback, never an empty batch.
- **Replay and boot:** `rebuild_portfolio` (storage/trades.py:590) touches no mirror code. With no DSN, `build()` never dials. With a DSN, a silent Postgres now costs one bounded deadline at boot, where before it was an unbounded hang.

### 3.4 Upstream and downstream

- **Writer:** the trading loop's `_record_history`, every cycle (60 s), plus boot.
- **Reader of the outcome:** `mirror.status()`, published by `_mirror_ledger` to the dashboard: `connected`, `last_error` (`statement: no answer within ...` / `statement exceeded ...`), `retry_in_s`.
- **Across a restart:** `_stalls` and `_retry_at` are memory-only, and reset on a new process. The mirror cursors are on disk as before.
- **Venue:** not per-venue. The mirror is a single Supabase connection.

## 4. Live-ledger replay

1. **Copy.** `~/.trading-bot/tbot.sqlite3` was opened `mode=ro` and copied once into `<worktree>/replay-M21-data/` with `sqlite3.backup`, 122,257,408 bytes. The script asserted that `tbot.__file__` is under this worktree's `src/`.
2. **`rebuild_portfolio(copy, 1000.0)`: ok.**
   - 49 fill rows, cash $957.75, 0 open.
   - It logged the 3 known cross-venue simulator fills as refused, which is pre-existing.
3. **`build({TBOT_DATA_DIR: copy dir, TBOT_DRY_RUN: true})`, run from the worktree (no `.env`) with `SUPABASE_DB_URL=""`: ok.**
   - It returned an Application and logged `replayed 46 fills from the ledger: cash $957.75, 0 open`.
   - The broker was `StrandedBookBroker` (DESK HALTED AT BOOT), the designed guard with no venue credentials.
   - The mirror was disabled, so nothing was dialled.
4. **Cross-check.** A read-only `curl :8787/api/account` returned cash `957.7500341999998`, which matches the replay to the cent.
5. **Cleanup.** The copy directory was deleted.

**Not verified:** `build()` against a live or silent Postgres end to end. The settings-read test covers `ConfigTable.load` against a silent server directly.

## 5. Non-blocking observations

1. **The psycopg version floor.**
   - `pyproject.toml` requires `psycopg[binary]>=3.1`, and there is no lockfile.
   - In psycopg 3.1.20, `Connection.wait(self, gen, timeout=0.1)` treats `timeout` as the **poll interval**. I verified this in the upstream source at tag 3.1.20, `psycopg/psycopg/connection.py:967`.
   - The `inspect.signature` check in `_bound_statements` would therefore pass on 3.1, and the backstop would silently bound nothing. The `backstop_as_interval` mutation in section 2 reproduces that behaviour.
   - The installed version, which the live bot uses, is 3.3.6, where `timeout` is a total deadline. So this is latent, not live.
   - **Suggested fix:** raise the floor to `>=3.2`, or check for the `interval` parameter as well.
2. **Unguarded change.** No test fails when the `_query` closed-connection check is removed. Its effect is only which reason the panel shows.
3. **Duplication.** Tests 1 to 3 overlap A2-5's tests (section 2).
4. **Scratch-directory hygiene during this run.**
   - The session scratchpad is shared by concurrent agents. My first mutation batch was contaminated when another agent overwrote `scratchpad/mutate.py`, and the results were discarded.
   - All results above come from a rerun in a private subdirectory, `v-M21-daa95512`.
   - That other agent's script ran with my scratch copy as its working directory. It touched only that copy, which was later deleted.
   - My `rm -rf scratchpad/mut` removed a directory that I had created a minute earlier. By its listing it held only my files.
