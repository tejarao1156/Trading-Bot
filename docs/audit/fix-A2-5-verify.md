# Independent verification: fix group A2-5 (commit bd0c281)

Verifier: independent, did not write the fix. Worktree detached at
`bd0c2816fdf87bd9e0f90d1ffa399ab0909a8a53`. Claimed target:
`BLIND-RUN-A-2026-09-22.json` survivors[43]. That finding: `PostgresMirror` has
no bound on a statement after the dial, and `_mirror_ledger` runs it inline on
the trading loop, so a silent peer holds the loop.

Diff: `src/tbot/storage/postgres.py` (+99/-6) and a new
`tests/test_postgres_mirror_statement_bound.py` (258 lines). No other file changed.

Location of this file: the harness refused a write to the shared checkout's
`docs/audit/`, because this agent is isolated in its worktree. The notes are
therefore at the worktree copy of that path. This file is the worktree's only
untracked file.

## Verdict: SAFE TO MERGE (0 blocking items, 3 non-blocking notes)

## 1. Lint and full suite (run, not read)

- `ruff check src tests scripts`: **All checks passed**, rc=0.
- Full suite, `pytest -q -p no:randomly --junitxml`, counted from the XML:
  **tests=3902, failures=0, errors=0, skipped=9**, 239s. There are 3,902
  `<testcase>` elements. The three new tests ran and passed (1.01s, 1.01s, 4.95s).
- The tests import the worktree's `src`. The replay asserted
  `tbot.storage.postgres.__file__` is under the worktree, and mutating the
  worktree file changed the test outcomes (section 2), which shows the tests
  exercised that file.

## 2. Mutation proof of every added test

I scripted each mutation into `src/tbot/storage/postgres.py`, ran all 3 new
tests, then restored the pristine copy. `git status` was clean afterwards.

| mutant | what it reinstates | t1 never_answers | t2 not_redialled | t3 slow_not_severed |
|---|---|---|---|---|
| M1 no timer: `_execute` is bare `cur.execute` (**the defect**) | the survivor | **FAIL** | **FAIL** | pass |
| M2 no hold-off after a cut | redial inside the cycle | pass | **FAIL** | pass |
| M3 timer fires after the statement finished (done check and cancel removed) | requirement zero broken | pass | pass | **FAIL** |
| M4 dead link re-probed in `mirror_local` | reason overwritten | **FAIL** | pass | pass |
| M5 `_key_for` asks the unique probe after the columns probe failed | reason overwritten | **FAIL** | pass | pass |
| M6 original exception re-raised, not `TimeoutError` | panel shows the wrong reason | **FAIL** | pass | pass |
| M7 `_insert` / `_insert_many` call `cur.execute` directly (probes still bounded) | write path unbounded | pass | pass | pass |

- **Genuine guards: 3 of 3.** t1 fails with the defect itself. t2 fails only
  when the breaker trip is removed. t3 is the requirement-zero direction and
  fails only when a finished statement is cut.
- **Decorative: 0.**
- **Coverage gap (non-blocking), M7.** No test covers the bound on the
  steady-state write path. With M7 applied, the 3 new tests pass and so do all
  104 tests matching `mirror or postgres or config_table or config_sync`
  (junitxml: 104 tests, 0 failures). This path matters because the column and
  unique probes are cached per connection. On a healthy link, the statements
  that run every cycle are `_insert_many` (via `_copy_table` / `_send`) and
  `_insert` (via `drain` / `write`), not the probes. I checked the fixed code
  directly against the same silent fake server with a 1s bound:
  - fixed: `write()` returned in 1.01s, queued 1 row, `last_error="statement
    exceeded 1s; connection cut"`, connected=False. `_insert_many` raised
    `TimeoutError` at 1.01s.
  - M7: both calls were STILL BLOCKED at 8s.

  The code is right, but nothing fails the build if someone later bypasses
  `_execute` on an insert. Recommended follow-up: a test such as
  `test_a_mirror_insert_the_server_never_answers_does_not_hang_the_loop`.

## 3. Call path from `tbot.app:main` to the fixed code

- **Loop:** `main` (app.py:4702) → `build()` (4846) → `_serve` / `_run_loop`
  (4884/4886) → `_supervised` → `Supervisor.supervise` → `Application.run` (1241)
  → `run_once` (952, inside `try/except Exception` at 1260-1269) →
  `_record_history` (1063, inside its own `try/except`) → `_mirror_ledger`
  (1432). Then `mirror.mirror_local` (1835) → `_ensure_schema` / `_key_for` →
  `_query` → **`_execute`**, and `_copy_table` → `_send` → `_insert_many` →
  **`_execute`**. After that, `mirror.drain` (1840) → `_insert` → **`_execute`**.
  `_mirror_ledger` wraps both calls in `except Exception`.
- **Boot:** `build()` (3667-3676) → `mirror.connect()` → `apply_schema` →
  **`_execute`** per statement, then `_add_missing_columns` → **`_execute`**,
  then `settings.seed`.
- **New raise:** `TimeoutError`, raised only inside `_execute` and only in place
  of an exception already leaving `cur.execute`. Every caller catches it:
  `apply_schema`, `_add_missing_columns`, `_query`, `write`→`_insert`,
  `drain`→`_insert`, and `_send`→`_insert_many`, all with `except Exception`.
  `mirror_local` only reaches it through these. `rebuild_portfolio`
  (storage/trades.py:575) never touches the mirror. No replay path calls
  `_execute`.
- **Still unbounded (pre-existing, outside this diff, disclosed in the commit):**
  - `config_table.purge_excluded` (line 664), `config_table._from_postgres`
    (761) and `config_sync` (203) call `mirror._conn.cursor()` directly.
  - I confirmed they are called from `build()` / `settings.seed` /
    `settings.load` and from the config_sync CLI, and not from the loop.
  - After a boot-time cut the connection is closed, so these fail fast (see
    section 4).

## 4. Ledger replay (live ledger copied once from a `mode=ro` connection, then deleted)

- Copy: `sqlite3.connect('file:~/.trading-bot/tbot.sqlite3?mode=ro')`, then
  `.backup()` into `<worktree>/.replay_a25/`. 120 MB. Deleted afterwards.
- **Mode "blocked"** (every socket connect refused, no SUPABASE_DB_URL):
  - `rebuild_portfolio`: **ok**. 49 fills, cash 957.75, 0 open. 3 cross-venue
    fills skipped with the existing ERROR, which is pre-existing behaviour.
  - `build()`: **ok** in 0.1s, broker `StrandedBookBroker` (Webull is not armed
    in this environment, which is the expected boot halt), cash 957.75, 0 open.
    0 network attempts.
- **Mode "silent"** (SUPABASE_DB_URL points at a local fake Postgres that
  completes the handshake and never answers; only that port may be dialled):
  - `rebuild_portfolio`: ok.
  - `build()`: **ok, returned in 10.1s**. That is exactly one 10s statement
    bound: the first schema statement was cut and the rest failed fast on the
    closed link.
  - After boot: mirror connected=False, `retry_in_s≈60`.
  - A following `_mirror_ledger()` returned in 0.0s, held off with no redial:
    accepts=1, queries=1.
  - Before this fix, the same boot would block on the first schema statement
    with no bound.
- Live book, read-only `GET /api/account`: cash 957.7500342, `/api/positions`
  `[]`. **The replay matches to the cent.**
- **boot_replay_on_ledger_copy: ok**

## 5. Upstream and downstream

- **Writer:** the loop's `_record_history` → `_mirror_ledger`, every cycle, plus
  `build()` at boot.
- **Reader:** `status()` (`last_error`, `connected`, `retry_in_s`), published by
  the loop to `/api/resilience`. I did not change or test the panel wiring.
- **Restart:** the hold-off lives in memory and starts clear. The ledger cursor is
  on disk. Writes are idempotent on their natural keys.
- **Venue:** none. The mirror does not depend on the venue.

## Non-blocking notes

1. **Test gap M7** (above). Recommended regression test on the insert/drain path.
2. **Boot-time reason on the panel is vaguer than the loop-time one.**
   - After a cut in `apply_schema` at boot, the remaining schema statements each
     log `mirror schema statement failed: the connection is closed` at ERROR.
     Around 23 lines appear, and I saw 7 of them in the tail.
   - `_add_missing_columns` then overwrites `last_error` with
     `probe: OperationalError: the connection is closed`, where the loop path
     would show "statement exceeded 10s".
   - `build()` then logs "Postgres mirror connected", because the return value
     of `apply_schema` is ignored. That wording is pre-existing.
   - This affects reporting only: no decision reads it, and nothing hangs or
     raises.
3. **Measured against a local fake server only.** I did not measure against the
   live Supabase. The author's measurement over TLS (a `pg_sleep` cut at 1.00s)
   is claimed and was not re-run here. A statement that is legitimately slower
   than 10s would be cut, followed by a 60s hold-off. That costs the mirror's
   lag, not trading, and no such statement was observed.

## Hygiene

- No order placed, cancelled, amended or previewed.
- The live bot was not touched; only read-only curls were used.
- No `.env` or plist was edited.
- The ledger copy was deleted.
- My scratch scripts were deleted.
- Apart from this notes file, the worktree's `git status --porcelain --ignored`
  is empty at bd0c281.
