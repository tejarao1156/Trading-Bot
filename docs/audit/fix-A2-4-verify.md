# Fix group A2-4: independent verification

- **Commit under test:** `9ac378e` ("A dead chain kept holding positions on a trend nobody had measured"). Its parent is `4dc7d6e`.
- **Claims to fix:** survivors 37, 38 and 40 in `docs/audit/BLIND-RUN-A-2026-09-22.json`.
- **Files changed:** `src/tbot/risk/exits.py`, `tests/test_trend_aware_hold.py` and the new file `tests/test_naive_exit_clock_is_refused.py`.
- **Verified on:** 2026-09-23, in a detached worktree at `9ac378e`. I did not write this change, and every claim below comes from code I ran.
- **Where this file is.** The requested path was the main checkout's `docs/audit/fix-A2-4-verify.md`. This agent is isolated to its worktree and the harness refused a write there, so the file is in the worktree at the same relative path: `.claude/worktrees/wf_b82cd86a-f33-46/docs/audit/fix-A2-4-verify.md`.

## Verdict

| check | result |
|---|---|
| `ruff check src tests scripts` | clean ("All checks passed!", rc=0) |
| Full suite (junitxml, HEAD confirmed as `9ac378e`) | **3905 tests, 0 failures, 0 errors, 9 skipped** (191.8 s). This matches the author's claim. |
| Added or renamed tests that are mutation-proven | **7 of 7** |
| Decorative tests | **0** |
| Call path from `tbot.app:main` | traced and reached (§3) |
| Live-ledger replay through `build()` | **OK**. `build()` ran its own `rebuild_portfolio`, which replayed 46 fills to cash $957.75 with 0 open, the same as the live `/api/account`. My separate standalone `rebuild_portfolio` call failed because of a bug in my own harness, not in the code (§4). |
| Every caller of the new `raise` | traced. No boot, rebuild or ledger-replay path reaches it (§3). |
| safe_to_merge | **true**, with 0 blocking items open |

## 1. Lint and suite

**Import path.** Bare `.venv/bin/python` imports `tbot` from the **main checkout's** editable install, not from this worktree. Pytest is different: its `pythonpath = ["src", "."]` puts the worktree's `src` first. I confirmed that with a probe test, which printed `.../wf_b82cd86a-f33-46/src/tbot/risk/exits.py`. For the replay I set `PYTHONPATH=src:.` and asserted that `tbot.__file__` was under the worktree.

**Suite command:** `-m pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`

- The counts come from the XML, not the summary line. There were 3905 `testcase` elements: failures=0, errors=0, skipped=9.

**Shared scratchpad.** Sibling verifiers share the session scratchpad and use the same file names (`full.log`, `runfull.sh`, `mut/`). My first suite run's log was overwritten and my runner script was deleted by a sibling. I stopped that run and redid the suite and all mutations in a private subdirectory, `scratchpad/vA24_9ac378e/`. The numbers above are from that clean run only.

## 2. Mutation proof

**Setup:**
- Mutations were applied to a scratch copy of `src/` and `tests/`, so the running suite was not touched.
- Each mutation ran against both changed test files (25 tests), with junitxml. The copy was restored and checked byte-for-byte after each one.
- Baseline: 25 tests, 0 failed.

**The genuine parent code.** I checked out `4dc7d6e:src/tbot/risk/exits.py` into the copy and ran the same 25 tests. Four failed:
- `test_the_hold_detail_does_not_promise_a_step_that_never_binds`
- `test_a_trail_nobody_fed_this_cycle_does_not_extend_a_hold`
- `test_should_exit_refuses_a_naive_clock_before_any_rule_reads_it`
- `test_too_late_to_open_refuses_a_naive_clock`

The other three new tests passed on the parent, and they should. They are the "must not degrade" direction, so they hold on both the old and the new behaviour.

| mutation | tests that FAIL |
|---|---|
| 37 original defect: staleness check removed from `SpotTrail.trend` | a_trail_nobody_fed_this_cycle_does_not_extend_a_hold |
| 37: `STALE_AFTER_S` tightened to 30 s | one_missed_fetch_does_not_cost_a_working_position_its_hold (+2 existing trail tests) |
| 37: `STALE_AFTER_S` tightened to 59 s | one_missed_fetch_does_not_cost_a_working_position_its_hold (+2 existing) |
| 37: `STALE_AFTER_S` loosened to 900 s (the window) | a_trail_nobody_fed_this_cycle_does_not_extend_a_hold |
| 37: age measured from the oldest reading | both new trail tests (+2 existing) |
| 38 original defect: field + step allowance + "extended to" detail | the_hold_detail_does_not_promise_a_step_that_never_binds |
| 38: only the dead field reinstated | the_hold_detail_does_not_promise_a_step_that_never_binds |
| 38: only the step formula and "extended to" detail reinstated | the_hold_detail_does_not_promise_a_step_that_never_binds |
| 38: a real one-step grant (`M + 0.5`, not re-earned up to the ceiling) | the_extension_is_re_earned_every_cycle_up_to_the_ceiling |
| 38: ceiling made inclusive (`<=`) | the_extension_is_re_earned_every_cycle_up_to_the_ceiling |
| 38: trend ignored past the limit | the_extension_is_re_earned_every_cycle_up_to_the_ceiling, a_trail_nobody_fed... (+3 existing) |
| 40 original defect: no guard in `should_exit` | should_exit_refuses_a_naive_clock_before_any_rule_reads_it |
| 40 original defect: no guard in `too_late_to_open` | too_late_to_open_refuses_a_naive_clock |
| 40: `should_exit` guard moved after the EXPIRY step | should_exit_refuses_a_naive_clock_before_any_rule_reads_it (it is position-sensitive) |
| 40: guard over-refuses (anything not UTC) | an_aware_clock_decides_exactly_as_before (+12 others) |
| 40: guard refuses every clock | an_aware_clock_decides_exactly_as_before (+12 others) |

**Per-test count:** each of the 7 named tests fails under at least one mutation that reinstates the defect or breaks the opposite direction. That gives **7 genuine and 0 decorative**.

**One note on how to read this.** `test_the_extension_is_re_earned_every_cycle_up_to_the_ceiling` passes on the original step formula. That is by design: survivor 38 was a formula that behaved identically to the ceiling, so no behavioural test can tell them apart. The field and detail test (`..._does_not_promise_a_step_...`) is what catches the reinstated defect. The re-earned test guards the behaviour that has to be preserved: the ceiling edge, the favourable trend and the absence of a single-step grant. Three different mutations each fail it.

## 3. Call path and every caller of the new raise

**Main trading loop:**
- `tbot.app:main` (the `[project.scripts] tbot`) → `Supervisor(run=...)` → `Application.run` → `run_once` (`at = now or datetime.now(UTC)`, app.py:953) → `Engine.tick(at)` (app.py:1055).
- In `tick`, `market_date(now)` (engine.py:772) raises on a naive stamp before either exit function is reached.
- From there:
  - `too_late_to_open(now, ...)` (engine.py:1198)
  - `_run_exits` (engine.py:1059) → `should_exit(..., trend=self.spot_trail.trend(now))` (engine.py:2038/2059), inside the per-position `try` at engine.py:2023.

**Trail writer:**
- engine.py:831 notes the trail only when `snapshot is not None and fetched_chain`, on the same `now` it is read on.
- In session, `_chain_due` (engine.py:4106) is always True.
- So a successful fetch leaves the newest reading 0 s old, and the 120 s guard can bind only after a missed fetch.

**Lab:**
- `run_once` → `_run_lab` (app.py:1087) → `StrategyLab.run_cycle` → notes on `at` (lab.py:2176) → `_run_exits` → `should_exit(trend=self.spot_trail.trend(at))` (lab.py:2279).
- `_run_lab` returns early unless the snapshot is new, so the lab's note is always 0 s old when read.
- `too_late_to_open` (lab.py:2397) is reached with the app's aware `now`, inside the per-book `try`.

**Research replays:**
- `option_book_replay` notes and reads the trail on the same `at` (lines 1032 and 1072), so the guard can never bind there.
- `intraday_exit_replay` notes only when a spot close exists for that minute (line 1233) and reads every minute (line 1237). The guard binds there only after 3 or more consecutive minutes with no underlying close. Both replays stamp aware UTC.

**Boot and rebuild:**
- `rebuild_portfolio`, `build()` and every other storage and ledger-replay path call neither `should_exit` nor `too_late_to_open`. I checked this with a grep of src and scripts.
- `build()` ran end to end on the live-ledger copy (§4).
- **No new raise is reachable at boot.**

**The removed field `hold_extension_hours`:**
- No reference remains in src, scripts or config, apart from the docstring that explains its removal.
- `ExitRules` is never built from a persisted dict. There is no `ExitRules(**...)`. The lab builds it with three explicit keywords.
- So a restart cannot hit a `TypeError` on a stale key.

**Upstream and downstream:**
- **Writer:** the engine tick, every 60 s cycle, on a real chain fetch. The lab on each new snapshot.
- **Reader:** `should_exit`'s TIME branch. The decision and detail go to `/api/positions` `exit_reason` and `exit_detail` (api.py:3736). On the page, index.html:2927 shows the detail as a tooltip, and "held on trend" keys on `exit_reason === "hold"`, not on the detail text. Nothing parses "extended to".
- **Restart:** the trail is in memory and starts empty, so `trend` is None and the 2 h limit applies. That is the shorter hold.
- **Venue:** not per-venue.

## 4. Live-ledger replay

**How the copy was made:**
- `~/.trading-bot/tbot.sqlite3` was opened `mode=ro` and copied **once** with the sqlite backup API: 120,393,728 bytes, into `<worktree>/.verify_a2_4_ledger/`.
- Settings: `TBOT_DATA_DIR` pointed at the copy, and `TBOT_ALLOW_WEBULL` and `OPENROUTER_API_KEY` were set to empty.
- `_WEBULL_ARMED_AT_START` was forced False, and `socket.connect` was blocked. No connect was attempted.
- The cwd was the worktree, so no `.env` was loaded.

**`build()`: OK.**
- It ran its own `rebuild_portfolio(conn, capital)` (app.py:4582) on the copy and logged "replayed 46 fills from the ledger: cash $957.75, 0 open".
- It then finished building and returned the Application. The only exception came afterwards, from my own print line (`open_positions` is a property and I called it).
- It logged the known "replay skipped 3 cross-venue fill(s)" and "DESK HALTED AT BOOT" lines. Both are pre-existing and expected with the venue disarmed, and neither comes from this change.
- **The book matches the live API:** `/api/account` reports cash 957.7500342 (read-only curl).

**My standalone `rebuild_portfolio` call failed, and the fault was my harness.** I opened the copy with a bare `sqlite3.connect` and no `Row` factory, so `load_fills` raised `TypeError: tuple indices must be integers` on `r["idempotency_key"]`. Production uses `tbot.storage.db.connect`, which sets the factory, and the call through `build()` above succeeded.

I did **not** re-copy the ledger to repeat the standalone call, because the rule is to copy it once. The rebuild that matters for boot, the one inside `build()`, ran on the copy and succeeded.

**The copy was deleted** immediately after the run.

## 5. Non-blocking notes for the operator

1. **`compute/shock.py read_shock`** reads the same trail's `_points` with no freshness check (app.py:1599), so it has the same stale-trail flaw. The author discloses this as out of scope. It is still open.
2. **`intraday_exit_replay` changes slightly.** Research replays now lose the trend, and so fall back to the plain 2 h TIME exit, whenever the underlying minute-close feed has a gap longer than 120 s. That is the conservative direction, but replay results over sparse spot data can shift compared with runs made before this commit.
3. **`STALE_AFTER_S = 120` is a constant.** It is not derived from `cycle_seconds` (60). With a slower configured cadence, a single missed fetch would already drop the trend. That is also the conservative direction, and the docstring says so.
4. **`_require_aware` is slightly stricter than `market_date`.** It also refuses a tzinfo whose `utcoffset()` is None. No live caller produces one.

## 6. Hygiene

- Deleted: the worktree ledger copy, `.pytest_cache`, `.ruff_cache`, every `__pycache__`, and my private scratch directory, which held the mutation copy, scripts, logs and junitxml.
- The worktree is at `9ac378e`. Its only untracked file is this notes file.
- No branch was moved, nothing was merged, and the live bot was not touched. The only contact with it was two read-only GETs.
