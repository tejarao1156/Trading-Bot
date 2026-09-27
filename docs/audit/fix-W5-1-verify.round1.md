# Fix W5-1: independent verification

- **Commit verified:** `d88db16`, checked out detached in the verifier's own worktree (`wf_dab13733-e67-17`).
- **Parent:** `1940b0b`, which is an ancestor of `base_tsla`.
- **Scope:**
  - Two commits: `ae9b0cc`, then the review fix `d88db16`.
  - 21 files: 5 in `src`, 16 in `tests`.
- **Claims:** survivors 0-3, 5-12, 16-41, 44, 46-48, 50-59, 61-63, 65 and 66 of `docs/audit/BLIND-RUN-BCD-W5.json`.
- **Verifier:** I did not write this change, and I did not use the author's report as evidence.

> **Where this file is.** The orchestrator asked for this file at `<main checkout>/docs/audit/fix-W5-1-verify.md`. The worktree isolation refused that write, so it is at the same relative path inside the verifier's worktree instead.

## Verdict: NOT SAFE TO MERGE

The code, the suite and the tests are all sound. The reason is that step 4, the live-ledger replay, did not complete:

- My replay harness failed on an import after it had made the one permitted ledger copy.
- I then tried to replay against the live ledger opened read-only in place. The permission system denied that.

The change touches code that runs at boot inside `build()`, namely `LearningLoop.load` -> `restate_path_performance`. It also changes the per-cycle news write in `news_store._CLUSTER_SQL`. That boot path has not been replayed on a production ledger.

| Check | Result |
|---|---|
| `ruff check src tests scripts` | **clean** ("All checks passed!") |
| Full suite, counted from `--junitxml` | **4404 tests, 0 failures, 0 errors, 12 skipped**, in 607 s |
| New test functions | 120 |
| Mutation-proven | **120 of 120** (96 regression guards, 21 other-direction guards, 3 strict xfails) |
| Decorative tests (pass both ways) | **0** (one test has one weak assertion; see 2.4) |
| Call path from `tbot.app:main` | traced (section 3) |
| Boot replay on a ledger copy | **failed: not completed.** The verifier's harness broke, not the code (section 4) |
| Blocking items open | **1**: the boot and ledger replay is still unproven |

## 1. Lint and full suite

- **Lint:** `ruff check src tests scripts` printed "All checks passed!".
- **Suite command:** `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`, run in the worktree.
- **Counts:** parsed from the junit XML, never from the summary line.
  - `tests=4404 failures=0 errors=0 skipped=12`.
  - The 12 skips are the 9 baseline skips plus this change's 3 strict xfails.
- **Commit message:** `ae9b0cc` says 4398. `d88db16` then added 6 review tests, so 4404 is consistent.

## 2. Mutation testing, run by me

### 2.1 Method

- **Where:** every mutation ran in a scratch copy of `src` and `tests`, never in the worktree, so the full suite could run at the same time.
- **Driver:** it made each edit by exact string replacement and refused the edit if the match count was wrong. It ran all 15 new or changed test files, about 156 tests, and read each test's outcome from junit XML. Then it restored the files.
- **Restore check:** afterwards, `diff -rq` showed the scratch copy identical to the worktree.
- **Count:** 146 mutations in total, in three kinds:
  1. **Defect reinstated.** The pre-fix code was put back, hunk by hunk. There were 117 of these across two rounds.
  2. **Over-fix.** The fix was pushed too far, to prove each "other direction" (requirement-zero) test actually refuses a degradation. There were 23 of these.
  3. **The three NOT-FIXED fixes applied.** This proves the strict xfails and the author's claim that outside tests pin the defective values.

  The last three of the 146 were a check on the loosened read-only lock (section 2.5).

### 2.2 Results by test

Every one of the 120 new test functions failed under at least one mutation.

**Regression guards: 96.** Each fails when its defect is reinstated. Examples, with the mutation that made each one fail:

| Survivor | Mutation (pre-fix code restored) | Named test that failed |
|---|---|---|
| 0 | unrecorded venue read as simulator | `test_a_position_of_unrecorded_venue_was_shown_as_confirmed_and_alarm_free` |
| 0 | stranded list without unrecorded positions | `test_an_unknown_venue_position_is_counted_among_the_stranded_in_a_halt` |
| 0 | `elif rows` headline | `test_a_book_held_only_by_the_simulator_is_not_confirmed_resting_at_a_venue` |
| 1 | tenor floor 0 / mid vs cap / unmarked cap / no peers | the four named `_blockers_panel_measured_a_contract_the_desk_never_buys` tests, one each |
| 2 | `max_cost_per_contract` budget; mid-based affordability | `test_the_forward_table_offered_a_contract_over_the_live_cap` |
| 3 | `volume > 0` in the affordable filter; lean "even" | `test_unpublished_volume_was_ranked_as_nobody_traded_it`, `test_a_put_call_box_with_no_measured_volume_leaned_even` |
| 5 | field and reader re-added | `test_trigger_outcomes_was_declared_read_and_written_by_nothing` |
| 6 | old single-peak upsert SQL | both `raw_news_peak` tests |
| 7 | `capped_by_level = False` | `test_a_story_capped_at_zero_by_the_level_was_said_to_clear_the_bar` |
| 9 | constant liveness / protection bounds | `test_a_slower_configured_cycle_was_reported_as_a_dead_bot`, `test_the_protection_reading_age_scales_with_a_slower_cycle` |
| 10 | hand-written Postgres LIVE row; lab never DOWN; lab due on any new chain | 3 Postgres tests, 3 lab-DOWN tests, `test_a_lab_declining_new_chains_after_the_close_was_called_down`, `test_a_lab_idle_on_a_carried_forward_chain_is_not_called_down` |
| 11 | six property reads instead of `book` | `test_the_mandate_mixed_figures_from_either_side_of_a_fill` |
| 12 | early return on a no-chain cycle | `test_a_torn_news_read_went_unflagged_on_a_cycle_that_fetched_no_chain` |
| 16 | "Nothing writes it" restored; writer names removed | both docstring tests |
| 26 | whole-label `in SIMULATED_VENUES` | `test_a_cross_venue_round_trip_was_split_out_as_a_real_venue` |
| 29 | no `ran`/`why`; page `notRun` disabled; element id renamed | 3 restatement tests |
| 32/50/51 | news always polled; chart value always numeric; chart read `"up"`; data factor 0.0 | one named test each |
| 33/48 | `tradeable` / `stale` on the assumed age | one named test each (API and page) |
| 38 | `_last_bar` removed from forecast / regime | `test_a_forecast_and_a_chart_read_carried_no_age` (+ page tests) |
| 39 | fallback not converted to ET | `test_the_no_ledger_closed_list_changed_zone_with_the_ledger` |
| 44 | `_signals_current = True`; `_buy_context` ignores it; endpoint ignores it | `test_last_cycles_signals_were_served_as_this_cycles`, `test_a_stale_signal_does_not_paint_a_contract_buying` |
| 46/47 | `elif unheld` removed; old banner; old disarmed headline | one named test each |
| 52 | `act_threshold=None`; `ACT_THRESHOLD / others`; no config / hold hours | the watchlist-bar tests |
| 53/54/55 | no extra rows; no `universe`; no cache; no `write_lock` | one named test each |
| 56 | single-quote gap; `live` input; `underlying_last_ts` | both freshness tests |
| 57/58/59 | no pro-rating; no `limit_known` branch; volume/OI stand-in 0; filter drops unknown | one named test each |
| 61/62/66 | `False` / `1.0` before any cycle; unbounded `limit` | the `unknown_was_served...` tests (8 parametrised endpoints for 66) |
| page 17-41 | each page hunk reverted | the named page test (node harness) |
| 19 (review) | old bootstrap `refresh();setInterval(refresh,5000)`; 8 s timeout; watchdog off | overlap, watchdog, "slow is not unreachable" and "slow is not frozen" tests |

**Other-direction guards: 21.** Each passes with the defect and fails only on an over-fix. This is the requirement-zero half. For example:

- `test_a_simulator_position_is_still_not_an_alarm` fails when every venue is read as unrecorded.
- `test_the_page_limits_are_still_accepted` fails when `le=5`.
- `test_a_lab_that_runs_every_cycle_is_still_live` fails when the lab is always DOWN.
- `test_an_enabled_halt_still_reads_not_halted` fails when `disabled=true`.
- `test_the_default_bar_is_unchanged_for_callers_that_pass_none` fails when the default bar is 0.40.
- `test_a_contract_inside_the_cap_is_still_offered` fails when the affordability test is 10x too strict.

**Strict xfails: 3.** Each one turns into a failure when its fix is applied:

- **Survivor 63.** With `connected=None`, the xfail fails, and so does `tests/test_webull_panel.py::test_a_venue_nobody_has_checked_reads_as_connected`.
- **Survivor 8.** With `capital - committed - elsewhere`, the xfail fails, and so does `tests/test_webull_panel.py::test_a_simulator_position_is_counted_against_the_webull_mandate`.
- **Survivor 1, delta band.** Applying R4's band in `_blocker_flow` makes the xfail fail. It also fails three tests in `test_watchlist.py` and `test_the_blockers_panel_names_the_source_list_not_the_story.py`.

**The author's reason for leaving these three open is confirmed by running it:** in each case, tests outside this group pin the defective value.

### 2.3 Mutations that no test caught

Nine mutations survived. Three are equivalent mutants and six are unguarded fragments of the fix.

**Equivalent mutants.** These change no behaviour, so no test could catch them:

- **`s3_busiest_known`, `s3_pc_known`.** A source that does not publish volume carries a stand-in volume of 0. `volume > 0` therefore already excludes those rows.
- **`p19_guard`.** `tick()` schedules itself only after the previous refresh ends, and the 1 s interval calls only `watchRefresh`. The `if(refreshing) return` line is defensive only.
- **`od_uncapped_clears`.** When a story is not capped, `acted` equals `combined`.

**Unguarded fragments.** These are real and not tested. All are reporting or display only; none is on the trading path.

- **Survivor 2, put/call box.** `_put_call_summary`'s `affordable` count on the ask, rather than the mid, has no test.
- **Survivor 39, datetime sort.** Sorting the no-ledger `/api/closed` fallback on datetimes has no test. After conversion to ET, the ISO strings sort the same way except inside the DST fall-back hour.
- **Survivor 59, `/api/market`.** Serving `None` for unpublished volume and open interest in `/api/market` `flow.top` has no test. `/api/contracts` is tested.
- **Survivor 24, page.** Removing the per-leg "vs limit" residual from the page fails nothing (see 2.4).
- **Survivor 53, page.** The page sentence "Counted N of M contracts" has no test. The API's `universe` key is tested.

### 2.4 One weak assertion

`test_a_leg_residual_is_drawn_and_an_unknown_touch_is_not_a_zero` asserts `"$10" in out` for the limit residual. The trade's own net of 10 renders as `$10.00`, so that assertion also passes when the residual is not drawn. The test still guards the touch half (survivor 65) and fails when that is reverted, so I do not count it as decorative.

### 2.5 The one loosened existing guard

`test_protection_panel.py` lock 3 now allows `fetch(p,{signal})`. I checked that it still refuses writes. It fails when the page's fetch gains `method:'POST'`, when it gains `body:'x'`, and when a second fetch with another init is added.

## 3. Call path from `tbot.app:main`

- **Boot.**
  1. `main` (app.py:4779) calls `build()` (4923).
  2. `build` (3724) sets `dashboard.spot_rotation` (4567) and `dashboard.lab` (4603).
  3. It then calls `learning.load()` (4734), which reaches `LearningLoop.load` (loop.py:1447).
  4. That calls `restate_path_performance()` (1554). This is where the new `ran`/`why` fields are set. Nothing in it can raise: the `except` branch records the reason and returns.
- **Serve.**
  1. `_serve` (5064) starts the `tbot-loop` thread.
  2. That thread runs `supervisor.supervise`, which calls `run_once` (1263).
  3. Alongside it, `uvicorn.run(create_app(app.dashboard))` serves every changed endpoint.
- **Cycle.** `TradingLoop.run_once` (954) runs these steps in order:
  1. `dashboard.venue_status = status`, before the tick.
  2. `engine.tick`. Inside it, the proposer's `state.signals = signals` (3536) is the only writer of `signals`.
  3. `_record_history`, which calls `_record_news` (1431), then `news_store.record_cycle` (1701), which runs the new `_CLUSTER_SQL`. The same step writes `dashboard.mirror_status` (1851).
  4. `_run_lab` (1089).
  5. `_learn`.
  6. `dashboard.publish_cycle(...)` (1120), which takes the new signals-identity and lab-due witnesses.
  7. `dashboard.protection`.

  Steps 3 to 7 each sit in their own `try/except`.
- **New raises.** The diff adds no `raise`. Every new path in `publish_cycle` uses `getattr` or an identity comparison. `gap_against` (data/spot.py:405) is a pure read of cached readings, and the endpoint wraps it in `try`.
- **Removed field.** `DashboardState.trigger_outcomes` had no remaining reader in `src` or `scripts`.

## 4. Live-ledger replay: failed, not completed

1. **The copy.** I copied `~/.trading-bot/tbot.sqlite3` once, from a `mode=ro` URI, via `sqlite3.backup`, into `<worktree>/vtmp/data/`. The copy was 124,051,456 bytes.
   - Before touching it, the harness blocked the network in-process, stripped `TBOT_*` and venue variables, and replaced `load_dotenv` with a no-op.
   - It asserted that `tbot` was imported from the worktree `src`.
   - `_WEBULL_ARMED_AT_START` was False.
2. **The failure.** The harness then failed on its own import: `from tbot.storage import connect`, where the function actually lives in `tbot.storage.db`. This was before `rebuild_portfolio` or `build()` ran.
   - Its `finally` block deleted the copy, and it reported `copy removed: True`.
   - **The failure is in my harness, not in the code under test.**
3. **No second copy.** The one-copy rule stopped me making another. My second attempt opened the live ledger `mode=ro` in place, with no copy, and routed `build()` to that connection with `migrate` stubbed. The permission classifier denied it as a production read, and I did not try to get around that.
4. **So `rebuild_portfolio` and `build()` were NOT exercised on a production ledger for this change.**
   - The boot path this change touches is `restate_path_performance`, whose report dict gained two keys and whose `except` gained two assignments.
   - The suite exercises it, but no production ledger has been replayed through it.
   - The new upsert SQL was not run against the real `news_cluster` table either. Its idempotence and two-peak behaviour are proven only by the tests.
5. **To close this item.** Run one replay on a fresh one-time copy with a corrected harness:
   - `from tbot.storage.db import connect`
   - `rebuild_portfolio(conn, 1000.0)`
   - `build({TBOT_DATA_DIR: copy dir, TBOT_DRY_RUN: true})`
   - then GET the changed endpoints

   Earlier verifiers recorded cash as $957.75 with 0 open positions. The live `/api/account` is the cross-check.

## 5. Upstream and downstream, as checked

| Direction | What was checked |
|---|---|
| **Writers** | `run_once`, once per cycle: `venue_status`, `publish_cycle` with the new witnesses, `protection` and `mirror_status`. `record_cycle`, per cycle, for the news peaks. `LearningLoop.load`, at boot, for the restatement. |
| **Readers** | The page's render functions, now driven by `tick()` every 5 s, one refresh at a time. Each new served key has a reader in the page; for example, `test_every_freshness_key_has_a_reader_or_a_stated_reason` and `test_every_leg_field_webull_serves_has_a_reader_in_the_page` fail when a reader is removed. |
| **Restart** | The signals, lab and watch-cache witnesses are memory only. They start as unknown (None / 0 / empty), which keeps the pre-fix behaviour until the first publish. The news peaks persist on disk. The restatement is recomputed at each boot. |
| **Venue** | The protection rows, stranded list and mandate are per venue. An unrecorded venue is no longer read as the simulator. Compound venue labels are split into their parts. |

## 6. Not verified

- The live-ledger replay (section 4).
- The page in a real browser. It was checked only through the node harness in `tests/page_harness.py`.
- The latency of `_learned_block` under `write_lock` on the live ledger. It follows the same pattern as the two existing dashboard readers that take the lock, but its hold time was not measured.

## 7. Cleanup

- **Scratch files deleted:** the scratch mutation copy, the junit XMLs and the harness scripts.
- **Worktree cleaned:** `__pycache__` directories and `.ruff_cache` removed.
- **Result:** `git status --porcelain --ignored` in the worktree shows only this notes file.
- **Nothing else changed:** no branch was moved, nothing was committed, and the live bot was not touched.
