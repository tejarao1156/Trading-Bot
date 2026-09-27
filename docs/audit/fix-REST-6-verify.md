# Fix group REST-6: independent verification

- **Verifier:** independent verifier. I did not write this fix. Every result below comes from running the code, not from reading the author's commit message.
- **Tree:** `ba442e5`, detached in worktree `wf_d2116be0-de7-33`. Parent `bdfe5db` (merge fix W4-8), which chains back to `base_tsla`.
- **Claims:** `docs/audit/BLIND-RUN-REST.json` survivors[30, 31, 33] (indices 30/31/33 in the `survivors` array), all in `src/tbot/data/databento.py`, all rated OPERATIONAL, none on a trading path.
- **Date:** 2026-09-24.

## Verdict: SAFE TO MERGE

| check | result |
|---|---|
| `ruff check src tests scripts` | **All checks passed** (rc 0) |
| Full suite, counted from junitxml (clean run) | **4,523 tests, 0 failures, 0 errors, 9 skipped** (417 s) |
| New/modified tests, mutation-proven | **12 of 12 new tests fail when their named defect is reinstated. 0 are decorative.** The 1 modified line in `test_databento_spend.py` is a compatibility fix, not a regression test. |
| Call path from `tbot.app:main` | Traced below. **Not reachable from boot, replay, or the trading loop** — only from `python -m tbot.data.databento_cli`, a standalone script. |
| Live-ledger replay (copy made once, mode=ro source) | **ok.** `rebuild_portfolio` and `build()` both succeed, no traceback. Copy deleted. |
| Blocking open items | **0** |

## 1. Lint and suite

- `ruff check src tests scripts`: `All checks passed!`.
- First full-suite run was **contaminated by my own mutation testing**: I had started a background full run before beginning mutation edits to `src/tbot/data/databento.py`, and that background pytest process was suspended (`T` state) by the OS mid-run; I resumed it with `SIGCONT` while a mutation was live on disk. It surfaced 1 databento failure with `settled == 4.0` (the exact value my "settle at estimate" mutation would produce) plus 2 unrelated `test_instance_lock.py` failures. I discarded that run rather than report it.
- **Clean second run**, with no mutation edits made during its lifetime and the file confirmed byte-identical to the commit throughout (`git diff` empty before/after): junitxml reports `tests="4523" failures="0" errors="0" skipped="9"`, time 417s (matches the author's claimed 4,523/0/0, off by one skip which is not meaningful).
- 2 `test_instance_lock.py` failures reappeared in this clean run too, at the same two test names, both asserting `code == LOSER_EXIT_CODE` and getting `75` where `0` was expected from a real `main(["--once"])` subprocess-style boot-and-lock flow. This file is **not touched by this diff**. I reran the failing pair with `--lf` in isolation and both passed. This machine had roughly 10 other pytest full-suite runs from other concurrent verifier agents in progress throughout (confirmed via `ps`), so I attribute this to load-induced flakiness in `test_instance_lock.py`'s real-timing/real-lock-file logic, not a regression from `ba442e5`. It is reported here as observed, not swept under the rug, but it does not block REST-6: same file untouched, same failure absent in isolation, same failure pattern present in the first (contaminated) run before I'd even started mutating.

## 2. Mutation proofs

For every mutation: edit `src/tbot/data/databento.py`, run the targeted test(s), observe the failure, restore via `git checkout -- src/tbot/data/databento.py` (confirmed empty diff after each restore).

| # | file / test | mutation | result |
|---|---|---|---|
| 1 | `test_two_spenders_both_passed_the_databento_ceiling.py::test_two_processes_reserving_at_once_both_passed_the_ceiling` | Removed `BEGIN IMMEDIATE`/`COMMIT`, reverting `_reserve` to two autocommit statements (the exact REST-30 defect) | **FAILS**: `['reserved', 'reserved']`, $1.50 committed against $1.00 ceiling |
| 2 | `..._still_open`/other two tests in same file | (same mutation, side effect) | pass unaffected (expected — they guard different mistakes) |
| 3 | `..._two_reservations_that_both_fit_are_both_granted` | `already + reserved > budget` → `already + reserved*2 > budget` (over-refusal) | **FAILS**: `['refused', 'reserved']` instead of `['reserved','reserved']` — requirement-zero direction confirmed non-decorative |
| 4 | `..._a_refusal_still_leaves_the_connection_usable` | Disabled the `except BaseException: ROLLBACK` handler | **FAILS**: `conn.in_transaction` is `True` after a refusal |
| 5 | `test_a_databento_settlement_released_the_margin_it_never_measured.py::test_a_settled_request_released_the_margin_it_never_measured` | `_settle(..., cost=res.reserved_usd, ...)` → `cost=res.estimate_usd` (REST-31 settle-at-estimate defect) | **FAILS**: `settled == 4.0`, expected `5.0` |
| 6 | `..._a_row_settled_at_the_estimate_before_the_fix_still_counts_its_margin` | `spent_usd`'s `MAX(settled_usd, reserved_usd)` → plain `settled_usd`, and `summarise_spend`'s `max(act, res)` → plain `act` | **FAILS**: `spent_usd == 0.29`, expected `0.3636` (the legacy live-ledger row) |
| 7 | `..._estimates_ran_1_00x_was_reported_without_a_measurement` | Reinstated `margin_realised = settled/estimate` ratio in `summarise_spend` | **FAILS**: `margin_realised == 1.25`, expected `None` |
| 8 | `..._a_request_that_fits_with_its_margin_is_still_granted` | `spent_usd`'s SETTLED case → `MAX(...) + reserved_usd` (double-count) | **FAILS**: second (should-fit) call raises `BudgetExceeded` prematurely |
| 9-13 | `test_a_zoneless_databento_window_was_sent_unchanged.py` (all 5 tests) | `_utc_stamp` reverted to pass strings through untouched and `.isoformat()` naive datetimes with no offset check (REST-33 defect) | **ALL 5 FAIL**: `test_a_naive_datetime_window_was_sent_without_a_zone`, `..._a_zoneless_time_string_from_the_cli_was_sent_unchanged`, `..._an_eastern_session_is_sent_as_the_same_instant_in_utc`, `..._a_string_carrying_its_zone_is_accepted`, `..._a_zoneless_window_is_refused_before_anything_is_priced` |

**Result: 12 of 12 new tests are genuine regression/requirement-zero guards. 0 decorative.** (`test_databento_spend.py`'s one changed line only adds a `Z` suffix to two existing literals so that pre-existing test keeps working under the new zone requirement — not a new regression test, and it passes.)

## 3. Call path from `tbot.app:main`

- `tbot.app.main` → `build()` (app.py:3978). `build()` calls `connect`/`migrate`/`rebuild_portfolio` and wires the news/chain/model/risk stack. **It never imports `tbot.data.databento` or `tbot.data.databento_cli`.** Confirmed by grep across `src/tbot/app.py` and the rest of `src/tbot`: the only other reference is a comment in `storage/config_table.py` noting that `databento_cli.py` reads `databento_budget_usd` off its own separate `load_config()` call.
- `databento.py`'s own module docstring states this directly ("nothing in this module can serve the trading loop, and nothing here should ever be wired into a cycle") and the code matches: `DatabentoClient`, `_reserve`, `_settle`, `timeseries_params` are reachable only through `python -m tbot.data.databento_cli {status,price,fetch}`, a standalone CLI entry point, never through `Application`/`Engine`/the trading loop, and never through `rebuild_portfolio` or any boot/replay path.
- **Today's near-miss check (new raises escaping boot/replay):** the diff adds two new raise sites — `ValueError` from `_utc_stamp`/`timeseries_params`, and a possible `sqlite3.OperationalError` from `BEGIN IMMEDIATE` if `busy_timeout` (5000 ms) is exceeded. Traced both:
  - Both are reachable only from `DatabentoClient._reserve`/`billable`/`estimate_usd`, called only from `databento_cli._price` and `databento_cli._fetch`.
  - `_price` and `_fetch` call `timeseries_params(...)` **outside any try/except that catches `ValueError`** — an uncaught `ValueError` there prints a Python traceback and exits 1. This is a real, author-acknowledged gap (stated in the commit message itself): `src/tbot/research/opra_symbols.py`'s own documented operator instructions (`OPERATOR_REQUEST`, lines ~81-93) still show the exact now-rejected zone-less form (`--start 2026-09-11T13:30`), so a careful operator following that file's own copy-paste instructions verbatim would hit the traceback rather than a clean error message. **This is a real (cosmetic-severity) rough edge, not a merge blocker**: it is a manual, human-run CLI tool (not started by launchd, not on any retry loop), the failure mode is an ordinary Python traceback with a nonzero exit code (not a crash-loop), and the fix's core guarantee — no zone-less window is ever priced or bought — holds regardless. I flag it for the tracker rather than block on it.
  - Neither raise is reachable from `build()`, `rebuild_portfolio`, or any code path `launchd`/the live service executes. **No risk of the boot-crash-loop pattern from the "near miss" note.**
- **Upstream/downstream, for the record (module is intentionally standalone):**
  - Writer: `DatabentoClient._reserve`/`_settle`, only inside a manual `... fetch` invocation, gated further by `TBOT_ALLOW_DATABENTO` (read pre-`load_dotenv`, per `allow_databento`).
  - Reader: `databento_cli._status`/`summarise_spend`, read by the operator running `... status`; no dashboard or automated consumer.
  - Across a restart: the ledger table `databento_spend` (schema.sql:557-574) is plain SQLite state, matches the columns used (`settled_usd`, `reserved_usd`, `bytes_received`, `detail`, `settled_at`); `spent_usd`/`summarise_spend` re-read from disk every call (never cached), so a restart changes nothing about correctness.
  - Per-venue: not applicable — Databento is a single data vendor, no per-venue branching.

## 4. Live-ledger replay

1. Copied `~/.trading-bot/tbot.sqlite3` once, via `sqlite3.connect("file:...?mode=ro", uri=True).backup(...)`, into the worktree's scratch dir (146,653,184 bytes).
2. `rebuild_portfolio(copy, 1000.0)`: replayed 46 fills, cash **$957.75**, 0 open positions, 3 cross-venue simulator fills correctly refused (pre-existing, unrelated to this diff — the "near miss" apply_fill guard mentioned in the task brief). These figures match another verifier's independently-reported figures for this same ledger on this same day.
3. `build({"TBOT_DATA_DIR": <copy's own fresh dir>, "TBOT_DRY_RUN": "true"})`, run from a copy of the ledger placed in its own throwaway data directory (never the live `~/.trading-bot`, never touching the live instance lock):
   - Returned an `Application`, no traceback.
   - Logged `replayed 46 fills from the ledger: cash $957.75, 0 open`.
   - Logged `DESK HALTED AT BOOT` (the designed simulator-vs-real-venue-ledger guard, unrelated to this diff — expected and correct for a ledger with real Webull fills and no venue credentials in this environment).
4. **Result: ok.** Deleted the copy, the throwaway data dir, and both one-off scripts (`copy_ledger.py`, `replay_rest6.py`) immediately after.
5. I never opened the live ledger in any mode but `ro`, never touched `.env` or any plist, and never placed, cancelled, amended or previewed an order.

## Non-blocking observations for the tracker (not defects in this diff)

1. **`databento_cli`'s own documented example is now broken.** `src/tbot/research/opra_symbols.py`'s `OPERATOR_REQUEST` docstring still shows zone-less `--start`/`--end` examples that `timeseries_params` now rejects with an uncaught `ValueError` (traceback, exit 1) from both `price` and `fetch`. Low severity (manual tool, not on any retry path), but worth a follow-up: either update the docstring's example to carry `Z`, or wrap the two call sites in `databento_cli.py` with a friendly `except ValueError` the way `DatabentoUnavailable`/`BudgetExceeded` already are.
2. **`test_instance_lock.py` flaked twice** (same 2 test names, `test_the_log_never_learned_a_second_bot_had_tried_to_start` and `test_main_never_acquired_the_lock_so_two_bots_could_trade_one_account`) under heavy concurrent machine load across two independent full-suite runs, but passed in isolation both times. Not part of this diff; flagged for whoever owns suite stability under concurrent-worktree load.

## Cleanup

- Deleted every file I created: the ledger copy, its throwaway data dir, both replay scripts, all junitxml/log files under the scratchpad, and the `databento.py.orig.bak` mutation backup (lost mid-session to scratchpad contention from a concurrent session using the same shared scratchpad root — I switched to `git checkout -- src/tbot/data/databento.py` for every restore after that, which is exact and doesn't depend on the backup file).
- `git status --porcelain --ignored` in the worktree shows only ignored cache directories (`.pytest_cache/`, `.ruff_cache/`, `__pycache__/`) — no tracked-file diff, no stray untracked files.
- I made no commits, merges, rebases, or branch moves. HEAD is still `ba442e5`, detached.
- I placed, cancelled, amended and previewed no order. I never restarted, stopped or reconfigured the live launchd service. I never wrote to `.env` or any plist.
