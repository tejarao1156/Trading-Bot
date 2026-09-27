# REST3-3 — independent verification

- **Commit verified:** `3b4d63b` (group range `bea9100..3b4d63b`: `e48321a` + `3b4d63b`). The worktree was a detached checkout of that commit.
- **Survivors claimed:** 20, 22, 23, 34, 35, 36, 37, 39, 74, 76, 77, 86 in `BLIND-RUN-REST3.json`.
- **Verifier:** independent. I ran the code and did not rely on the author's report. Every number below was measured in this session, 2026-09-25.
- **Where this note is:** the worktree sandbox refused a write to the shared checkout's `docs/audit/`, so this note is in the verifier worktree at `.claude/worktrees/wf_06f5cc81-c86-13/docs/audit/fix-REST3-3-verify.md` and is not committed. Copy it to the shared `docs/audit/` if wanted.

## Verdict

| check | result |
|---|---|
| `ruff check src tests scripts` | clean (exit 0) |
| Full suite, counted from `--junitxml` | **5,940 testcases, 0 failures, 0 errors, 11 skipped** (6 skip, 5 xfail). Took 331 s. |
| New tests that fail with their defect reinstated | **22 of 22.** That is 21 ordinary tests, plus one strict-xfail test that turns into a failure when the gap it records gets wired. |
| Decorative tests (pass with the defect reinstated) | **0** |
| Call path from `tbot.app:main` | traced (§3). Two fixes do nothing live because their writer is missing (N1, N4). |
| Live-ledger replay on one `mode=ro` copy | **ok.** `rebuild_portfolio` and `build()` both give cash 934.5101 with 0 open positions. The live `/api/account` shows 934.5100552, so they agree to the cent. The copy has been deleted. |
| New `raise` statements in `src/` | none (checked with grep over the diff) |
| Blocking findings | 0 |
| **safe_to_merge** | **yes.** The non-blocking findings in §6 still need follow-up. N2 and N3 are the ones that matter. |

## 1. Lint and suite

- `.venv/bin/python -m ruff check src tests scripts` printed "All checks passed!" and exited 0.
- I ran `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=…` from the worktree. `pyproject.toml` sets `pythonpath = ["src", "."]`, so the worktree's own `src/tbot` is the one imported.
- I parsed the XML:
  - 5,940 `<testcase>` elements: 5,929 passed, 6 `pytest.skip`, 5 `pytest.xfail`, 0 failure, 0 error.
  - The suite header agrees: tests=5940, failures=0, errors=0, skipped=11, time=331.1 s.
- The new file `tests/test_rest3_dashboard_reads.py` ran 21 passing tests and 1 xfail (`test_the_live_chain_router_is_never_given_a_tradeable_band`, which matches its stated reason).
- The author's commit message claims "5940 tests, 0 failures, 0 errors, 11 skipped". My run confirms it.

## 2. Mutation testing (kill matrix)

**Method.**
- For each mutant I made one exact-string edit. The target string had to occur exactly once, or at an explicit occurrence index for repeated call sites.
- I then ran only the named test or tests, with JUnit XML per run.
- Each file was restored byte-for-byte in a `finally` block and compared against the original.
- After the whole matrix, the new file passed again (21 pass, 1 xfail), and `git status --porcelain` was empty.

| # | defect reinstated | named test(s) | result |
|---|---|---|---|
| M1 | `_gex_row`: `gamma_profile(snap, asof)` with no clock | `test_gex_history_flip_used_whole_calendar_days_not_the_snapshot_clock` | killed |
| M2 | `/api/market`: `gamma_profile(..., points=15)` with no clock | `test_api_market_flip_used_whole_calendar_days_not_the_snapshot_clock` | killed |
| M3 | the `interval_flow` branch is never taken | `test_api_market_served_the_cumulative_approximation_with_a_pairable_prior_cycle` | killed |
| M3b | `publish_cycle` never stores `prior_snapshot` | same | killed |
| M4 | fallback labelled `"interval"` | `test_api_market_falls_back_to_cumulative_flow_with_no_pairable_prior_cycle` | killed |
| M4b | `prior is not None` guard dropped | same | killed |
| M5 | `/api/confidence` `assess_data(snap)` (default band) | `test_api_confidence_scored_default_band_not_the_configured_one` | killed |
| M6 | `ChainRouter.fetch` `assess_data(snap)` | `test_chain_router_scored_default_band_not_the_configured_one` | killed |
| M7 | `app.py` `build()` given `tradeable_band=TradeableBand.from_config(config)` | `test_the_live_chain_router_is_never_given_a_tradeable_band` (strict xfail) | turns into XPASS(strict) and fails, as designed |
| M8 | `_break_even_for`: `rules = ExitRules()` | `test_break_even_ignored_the_engines_published_exit_rules`, `test_week_panel_threads_the_engines_exit_rules_through_break_even` | both killed |
| M9 | `_week_row`: `_break_even_for(r, quote)` | `test_week_panel_threads_…` | killed. This is the test the review had found decorative; it now guards. |
| M9b | `_buy_context`: `"exit_rules": ExitRules()` | `test_week_panel_threads_…` | killed |
| M10 | `buy_condition` text reverted to "buys when … LEARNED rate beats …" | `test_potential_buy_condition_no_longer_claims_an_unenforced_rule` | killed |
| M11 | `/api/signals` reads `getattr(state.view, "reading")` | `test_api_signals_reports_a_view_was_formed_when_candidates_existed` | killed |
| M11b | `reading = candidates` (0 counted as a reading) | `test_api_signals_had_reading_was_always_false_with_no_candidates` | killed |
| M12 | `_binding_factor_note` reads `state.view.best_confidence` | `test_binding_factor_note_reads_the_cycles_own_top_confidence` | killed |
| M13 | `_webull_trades`: `read_round_trips(...) or ([], [])` | `test_api_webull_reported_available_on_an_unreadable_ledger` | killed |
| M14 | `/api/pnl`: same swallow | `test_api_pnl_reported_available_on_an_unreadable_ledger` | killed |
| M15 | `/api/trades`: same swallow | `test_api_trades_reported_available_on_an_unreadable_ledger` | killed |
| M16 | `_realised_by_venue`: same swallow | `test_api_account_realised_by_venue_is_none_on_an_unreadable_ledger` | killed |
| M17 | `/api/closed`: same swallow | `test_api_closed_falls_through_to_the_book_on_an_unreadable_ledger` | killed. This is the test the review had found decorative; it now guards. |
| M18 | `broker_balance_account` served unmasked | `test_webull_account_identifier_served_in_full_over_the_public_tunnel` | killed |
| M19 | `"learned": str(s.band) in learned` | `test_confidence_bands_badged_learned_with_zero_real_adjustments` | killed |
| M20 | `band_for` compares against `spec.floor` | `test_band_for_ignored_a_learned_floor_that_moved_the_boundary`, `test_explain_threads_the_learned_floor_into_its_band` | both killed |
| M21 | `explain`: `band_for(confidence)` | `test_explain_threads_the_learned_floor_into_its_band` | killed |

The `or ([], [])` mutant in M13-M17 is exactly `load_round_trips`'s behaviour, so it reinstates the pre-fix defect at that single call site.

**Tally.**
- 22 of 22 new tests fail with their named defect and pass once it is restored.
- 0 are decorative.

### Probes of call sites the fix changed that no new test names

I ran U1-U6 against the new file. U1-U5 were then run together against the **full suite**.

| probe | new file | full suite (U1-U5 applied together) |
|---|---|---|
| U1 `/api/news` `assess_data` band= reverted | 0 failures | **5,940 tests, 0 failures, 0 errors** |
| U2 `/api/watchlist` `assess_data` band= reverted | 0 failures | (same run) |
| U3 `/api/blockers` `assess_data` band= reverted | 0 failures | (same run) |
| U4 `/api/news` `explain(learned=…)` dropped | 0 failures | (same run) |
| U5 `/api/watchlist` `explain(learned=…)` dropped | 0 failures | (same run) |
| U6 `_binding_factor_note` `_threshold_in_force` fallback dropped | 1 failure (`test_binding_factor_note_…`) | not needed |

So five of the call-site changes have no guard anywhere in the suite. See N2.

## 3. Call path from `tbot.app:main`

- `main` (app.py:5621) calls `build()` (app.py:4312), which:
  - constructs `ChainRouter(...)` (app.py:5129) **without `tradeable_band=`**, so `ChainRouter.fetch` calls `assess_data(snap, band=None)`. That is `DEFAULT_BAND`, which is inert live. The strict xfail records this (N1).
  - constructs `DashboardState(...)` (5344), then sets `dashboard.conn = conn` (5372) and `dashboard.calibration = learning.calibration` (5589).
  - never sets `dashboard.exit_rules` (grep: no writer anywhere in `src/`). N4.
- `main` then goes through `_serve` to `create_app(app.dashboard)` (app.py:6038), which serves the changed handlers:
  - `/api/market`: flip with `now=`, plus `interval_flow`/`kind`.
  - `/api/confidence`, `/api/news`, `/api/blockers`: `band=`. The badge fix and `learned=`.
  - `/api/potential` and `/api/contracts`: `_buy_context` and `_week_row` into `_break_even_for(rules)`. Also `_learned_block` for `buy_condition`. The commit names `/api/watchlist` for week rows. The routes that actually call `_week_row` are `/api/potential` (api.py:4690) and `/api/contracts` (5241).
  - `/api/signals`: `candidates`/`top_confidence`.
  - `/api/pnl`, `/api/trades`, `/api/closed`, `/api/webull` (`_webull_trades`, `_masked_account`), `/api/account` (`_realised_by_venue`): all now use `read_round_trips`.
- The per-cycle writers:
  - `TradingLoop.run_once` (app.py:1072) calls `dashboard.publish_cycle` (1239), which now also sets `prior_snapshot`. It is in memory only and `None` after a restart, so the first cycle serves `kind: "cumulative"`.
  - `run_once` also calls `_record_history` (1184, wrapped in `try/except`), which calls `record_snapshot`. Inside that, `_gex_row` is wrapped in its own `try/except` (history.py:221-224). The new `now=` cannot reach the cycle.
- **Readers in the page:**
  - `index.html` renders the `/api/webull` `broker_balance_account` (line 1724) and `/api/confidence` bands.
  - It reads **no** `mk.flow` and **no** `gex.flip` from `/api/market`. The only `mk.*` fields read are `age_*`, `stale`, `spot`, `realtime_*`, `shock` and `gex.by_strike`. So the `/api/market` halves of compute-market#6 and #15 (and the new `flow.kind`) have no reader on the page. N5.
  - The history half (`gex_levels.zero_gamma_level`) is written every cycle.

## 4. Live-ledger replay

- **Copy.** I copied the live ledger once, with `sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True).backup(...)`, into `<worktree>/replay_ledger/tbot.sqlite3` (163,897,344 bytes).
- **Environment.** It ran under `env -i HOME=… PATH=/usr/bin:/bin PYTHONPATH=src:.`, and the script asserted that `tbot` was imported from the worktree. The worktree has `.env.example` only, no `.env`.
- **`rebuild_portfolio(connect(copy), 1000.0)`:** ok. Cash **934.5101**, 0 open positions.
- **`tbot.app.build({"TBOT_DATA_DIR": copy_dir, "TBOT_DRY_RUN": "1"})`:** ok. Cash **934.5101**, 0 open.
  - It logged the expected ERRORs: "replay skipped 3 cross-venue fill(s)" and "DESK HALTED AT BOOT" (a simulator adapter on a webull ledger).
  - It did not raise.
- **Live comparison.** The read-only live `/api/account` reports cash 934.5100552, a match to the cent.
- **Changed endpoints served from the replayed `build()` dashboard** (TestClient, no network): all returned HTTP 200.
  - `/api/pnl` available=True
  - `/api/trades` available=True, count 25
  - `/api/closed` 20 rows
  - `/api/webull` trades_available=True
  - `/api/account` realised_by_venue list[2]
  - `/api/confidence` learned=[]
  - `/api/signals`, `/api/market`, `/api/potential`, `/api/watchlist`, `/api/news` and `/api/blockers`: 200 (no snapshot at boot)
- **Copy deleted** (`rm -rf <worktree>/replay_ledger`, and I confirmed it was gone).

## 5. Measured live, read-only

- **critic#5.**
  - The running bot (base code) serves `/api/webull.broker_balance_account` as a 26-character identifier. I measured its length and did not print it.
  - With this fix, only the last 4 characters are served.
  - The page only displays the field; nothing compares against it (`index.html:1724`).
- **learning-core#7.**
  - The live `~/.trading-bot/calibration.json` holds `band_floors` exactly equal to the priors (strong 0.90, act 0.75, lean 0.60, watch 0.40, none 0.00).
  - The live `/api/confidence` (base code) badges all five bands `learned: true`. That confirms the defect is live.
  - The fix badges none of them in this state (M19 row).

## 6. Non-blocking findings

- **N1. compute-market#18 is only half closed, and that is correctly recorded now.**
  - The live `ChainRouter` is never given a band. `test_the_live_chain_router_is_never_given_a_tradeable_band` is a strict xfail, and I proved it flips to a failure once `build()` wires the band (M7).
  - The xfail reason says the four api.py call sites are guarded by "`test_api_confidence_scored_default_band_not_the_configured_one` and its siblings". **That is only true for `/api/confidence`.** See N2.
- **N2. Five changed call sites have no guard in the whole suite (measured).**
  - The call sites are the `band=` on `/api/news`, `/api/watchlist` and `/api/blockers`, and `learned=` on `/api/news` and `/api/watchlist`.
  - With all five reverted at once, the full suite still ran 5,940 tests with 0 failures and 0 errors.
  - The behaviour change is correct. It just is not pinned.
  - Recommendation: one endpoint-level test per call site, named after the mistake.
- **N3. learning-core#8 is fixed on the dashboard only, which opens a hidden gap between the page and the engine.**
  - The engine classifies its own readings through `compute/marketview.py:910` `explain(...)`, with no `learned=`, so it uses the frozen priors. `decision.py:579` consumes `reading.band`.
  - Nothing in `src/` except api.py ever passes `calibration.band_floors` to classification.
  - After this fix, `/api/news` (`band`, `action`) and `/api/watchlist` classify against learned floors, while the engine's decision still uses the priors.
  - The moment a calibration moves a band floor, which needs `MIN_BAND_SAMPLE` graded rows in a band, the page will show a band and action the engine did not apply. For example, 0.70 would show as "act" on the page and "lean" in the engine.
  - It has no effect today: live floors equal the priors (§5).
  - It is display-only, not a money path. It should still be settled before any floor moves, either by wiring `learned=` into the engine's own `explain`, or by keeping the page on the priors and labelling the learned floor separately.
  - Survivor 23 should be recorded as closed on the page only; the engine side is still open.
- **N4. The api-1#17 fix has no writer in live code.**
  - `DashboardState.exit_rules` is never assigned in `src/`, so `_buy_context` always carries `ExitRules()`.
  - Live numbers are identical to before, because the engine is built with the default `ExitRules`.
  - The commit discloses that the `app.py` line is out of scope. It needs the one-line `dashboard.exit_rules = engine.exit_rules` in `build()`.
- **N5. Two `/api/market` fields have no reader on the page.**
  - `/api/market` `gex.flip` and the `flow` block, including the new `flow.kind`, are not read by `index.html`.
  - The commit says the flip is "rendered on the page". It is not.
  - This gap is not new. The history half of compute-market#6 is the one that reaches a store every cycle.
- **N6. Zero shown for an absent news reading (measured).**
  - `CycleResult.top_confidence` defaults to 0.0 when a cycle had no news clusters.
  - With 0 clusters, `_binding_factor_note` now returns " -- the strongest news reading 0.00 against a 0.75 bar" (measured with a probe).
  - That shows an absent reading as a reading of zero. It should return "" (or "no news this cycle") when `cycle.clusters == 0`. Display-only.
- **N7. survivors[20] (data-chains#17) and [35] (compute-market#10) were not changed by this group.**
  - The reasons are recorded in the commit: app.py ownership, and already fixed respectively.
  - I did not independently re-verify that [35] was already fixed, beyond the full suite being green, which includes `test_a_forecast_and_a_chart_read_carried_no_age`.

## 7. Housekeeping

- The live bot was not touched. My only contact with it was read-only GETs to `/api/account`, `/api/webull` (length of one field only) and `/api/confidence`, plus a read-only JSON read of `~/.trading-bot/calibration.json`.
- The live ledger was opened once, `mode=ro`, for the backup.
- No order was placed, cancelled, amended or previewed. No `.env` or plist file was touched.
- No branch was moved, merged, rebased or pushed.
- The worktree is detached at `3b4d63b` with no tracked changes. Its ignored caches and all scratch files were deleted.
- This note is the only file I leave behind.
