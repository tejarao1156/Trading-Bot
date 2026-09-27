# Fix A3-3: independent verification

- **Commit verified:** `c3bfecd7879397e99f572321c2082209150c7091`. Its parent is `617604c`, which was `base_tsla` at launch.
- **What it claims:** fixes for survivors 28, 30, 31 and 32 in `docs/audit/BLIND-RUN-A-2026-09-22.json`.
- **Files it changes:**
  - `src/tbot/broker/fees.py`
  - `src/tbot/broker/simulator.py`
  - one new test file, `tests/test_the_simulator_filled_against_sizes_and_charged_costs_it_never_saw.py`
- **Verifier:** independent. I did not write the fix and did not read the author's report. Everything below was measured by running the code.
- **Where this file lives:** the harness refused a write to the shared checkout's `docs/audit/`, so these notes are in this worktree's `docs/audit/fix-A3-3-verify.md`. They are the only file in the worktree that is not part of the commit.

## Verdict

| check | result |
|---|---|
| `ruff check src tests scripts` | All checks passed |
| full suite (junitxml) | 3960 tests, 0 failures, 0 errors, 9 skipped |
| new tests proven by mutation | 13 of 13 test functions. All 25 cases fail under at least one mutation. |
| decorative tests | 0 |
| call path from `tbot.app:main` | Traced. The fixed code is reached on the simulator venue, and through `schedule_for` on the Webull venue. |
| live-ledger replay (`rebuild_portfolio`, then `build()`) | **ok** |
| blocking findings open | 0 |
| **safe to merge** | **yes** |

## 1. ruff and the full suite

- **ruff:** `.venv/bin/ruff check src tests scripts` printed "All checks passed!".
- **Suite command:** run from the worktree with HEAD detached at `c3bfecd`: `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider tests --junitxml=<scratch>/v_a3_3/full.xml`.
- **Suite result:** the junitxml `testsuite` element reports tests=3960, failures=0, errors=0, skipped=9, time 240.6 s.
- **Own count:** 3960 `<testcase>` elements, none with a failure or error element. 25 of them come from the new file.

**Which code the suite ran.** A plain `python -c "import tbot"` resolves to the main checkout's editable install. That checkout is at `617604c` and still defines `SimulatedBroker.set_clock`. pytest's `pythonpath = ["src", "."]` puts the worktree's `src` first. The new test `test_an_uncalled_fee_estimator_priced_an_unknown_mid_as_zero` asserts that `set_clock` is absent, and it passed in the suite. So the suite exercised the worktree's code.

## 2. Mutation proof of every new test

### How it was run

- **Sandbox:** an isolated copy of `src`, `tests` and `pyproject.toml` in my scratch directory. The worktree was never edited.
- **Script:** `mutate.py`. For each mutation it rewrote `simulator.py` and/or `fees.py` in the copy, ran only the new test file with its own junitxml, and restored both files in a `finally`.
- **Controls:**
  - M0, with no mutation, passed 25/25.
  - M1, a full revert of both files to `617604c`, failed 21/25.

  Together these prove the copy was the code under test.

### Results

| mutation | what it reinstates | cases failing | which tests fail |
|---|---|---|---|
| M0 control | nothing | 0/25 | none |
| M1 | both files reverted to the parent (all four defects) | 21/25 | every defect test (see the note below) |
| M28a | the old `_available_size` line: NaN/inf becomes unlimited, ratio ignored | 4 | `nan_or_infinite_quote_size...[nan]`, `[inf]`; both ratio-two tests |
| M28b | only the `math.isfinite` guard removed | 2 | `nan_or_infinite_quote_size...[nan]`, `[inf]` |
| M30 | the cap ignores `leg.ratio` | 2 | `a_ratio_two_leg_filled_twice_the_displayed_size`; `...unknown_size_is_not_filled_on_an_assumed_single_contract` |
| M30b | ratio applied to the real size but not the assumed size | 1 | `...unknown_size_is_not_filled_on_an_assumed_single_contract` |
| M31a | `_cost` refuses negatives only, so NaN/inf pass | 7 | commission [nan, inf]; venue fee [nan, inf]; `set_commission...` [nan, inf]; `nan_commission_in_config` |
| M31b | `_cost` accepts anything | 10 | every commission, venue-fee and `set_commission` case; `nan_commission_in_config` |
| M31c | constructor cost check removed | 6 | commission [-1, nan, inf, -inf]; venue fee [nan, inf] |
| M31d | constructor `partial_fill_ratio` check removed | 6 | all six `partial_fill_ratio_above_one...` cases |
| M31d2 | only the `<= 1.0` upper bound removed | 2 | `partial_fill_ratio_above_one...` [2.0], [1.5] |
| M31e | `qty = min(qty, intent.quantity)` removed | 1 | `a_partial_fill_never_fills_more_than_the_order_asked_for` |
| M31f | `set_commission_per_contract` reverted to a negative-only check | 3 | `set_commission...` [nan, inf]; `nan_commission_in_config` |
| M31g | explicit `commission` in `schedule_for` unchecked | 4 | commission [-1, nan, inf, -inf] |
| M31h | `venue_fee` in `schedule_for` reverted to a negative-only check | 2 | venue fee [nan, inf] |
| M32 | `expected_round_trip_fees` and `set_clock` put back | 1 | `an_uncalled_fee_estimator_priced_an_unknown_mid_as_zero` |
| Z1 | over-restrict: `_cost` refuses 0.0 | 7 | includes `every_cost_and_ratio_a_real_caller_passes_is_still_accepted`, `finite_or_absent...`, `ratio_one...` (the default config commission is 0.0, so every fill would raise) |
| Z2 | over-restrict: `partial_fill_ratio` must be < 1 | 1 | `every_cost_and_ratio_a_real_caller_passes_is_still_accepted` |
| Z3 | over-restrict: ratio-1 cap halved | 4 | `finite_or_absent_quote_size_still_caps_exactly_as_before`, `ratio_one_leg_is_capped_exactly_as_it_always_was`, the NaN/inf pair |
| Z4 | over-restrict: constructor refuses a zero cost | 1 | `every_cost_and_ratio_a_real_caller_passes_is_still_accepted` |
| Z5 | over-restrict: qty cap off by one | 3 | `finite_or_absent...`, `ratio_one...`, `partial_fill_never_fills_more...` |

**Note on M1.** Four cases pass under the full revert, and each is expected to pass on the old code:

- `test_a_finite_or_absent_quote_size_still_caps_exactly_as_before`
- `test_a_ratio_one_leg_is_capped_exactly_as_it_always_was`
- `test_every_cost_and_ratio_a_real_caller_passes_is_still_accepted`
- `test_set_commission_per_contract_accepted_nan_because_nan_is_not_below_zero[-1.0]`

The first three check the requirement-zero direction: nothing production does is refused or changed. Each of them fails under an over-restricting mutation (Z1, Z2 and Z3/Z4/Z5 respectively).

The `[-1.0]` case pins the negative refusal that existed before this fix, and it fails under M31b.

### Count

| | count |
|---|---|
| test functions added | 13 (25 parametrised cases) |
| guard the defect they are named after (fail when it is reinstated) | 10 functions |
| guard requirement zero (fail when the guard over-restricts) | 3 functions |
| decorative (pass both ways) | **0** |

## 3. Call path from `tbot.app:main`

**Simulator venue:**

1. `main` (app.py:4779) runs `app = build()` (app.py:4923).
2. `build()` calls `_desk_broker(...)` (app.py:4687), which constructs `SimulatedBroker(corrected_marks=...)` (app.py:784 or :793). The constructor validation runs here, on the default costs and ratio.
3. `_run_loop` (app.py:5057) drives the `Application` cycle, which calls `self.engine.tick(at)` (app.py:1057).
4. The engine calls `self.broker.submit(intent, key)` at engine.py:1358 for entries and :2200 for exits.
5. `SimulatedBroker.submit` then runs, in order:
   - `_available_size` (simulator.py:307), where fixes 28 and 30 live.
   - The qty cap after a partial fill (fix 31).
   - `schedule_for(market_date(ts), commission=self.commission_per_contract, venue_fee=self.venue_fee_per_contract)` (simulator.py:329).
6. `schedule_for` calls `commission_per_contract()`, which calls `set_commission_per_contract`, which calls `_cost` (fix 31).

**Lab:** `Application._run_lab` (app.py:1089/1336) reaches `book.broker.submit` through `research/lab.py:2299/2692`. The books are built with `SimulatedBroker()` (lab.py:1653), and the path from there is the same as step 5.

**Webull venue (the live process):**

1. `engine.tick` calls `self.broker.reconcile()` (engine.py:1018, inside a `try`) or `submit`.
2. That reaches `_placed_from_row` (webull.py:1620), then `_fills_from_row`.
3. `_fills_from_row` calls `schedule_for(..., commission=self.commission_per_contract, venue_fee=self.venue_fee_per_contract)` (webull.py:1709), which reaches `_cost`.

**Other callers of `schedule_for`:**

- `web/api.py:3362`, in `_fee_basis_now`, which catches every exception.
- `research/intraday_exit_replay.py:1119` and `:1815`.

**Deleted methods:** `set_clock` and `expected_round_trip_fees` have no remaining reference in `src`, `scripts` or `tests`, apart from the new test's `not hasattr` check.

**Upstream and downstream:**

- **Writer:** `SimulatedBroker.submit` or `WebullBroker._fills_from_row`, on every engine cycle and every lab cycle.
- **Reader:** fills go to the ledger (`record_order`), then to `rebuild_portfolio` and the dashboard.
- **Restart:** nothing new is persisted. Stored fees are replayed as stored, and `rebuild_portfolio` never calls `schedule_for`.
- **Which venue is asking:** both.
  - The size and ratio change is simulator-only.
  - `_cost` applies to both venues. In production Webull passes `None` for both costs, so its commission comes from config.

**Every new raise, and every caller of it:**

- **Constructor `ValueError`.** No production caller passes `commission_per_contract=`, `venue_fee_per_contract=` or `partial_fill_ratio=`. I grepped `src` and `scripts`: app.py:784/793 and lab.py:1653 construct with defaults.
- **`_cost` in `set_commission_per_contract` and `schedule_for`.** It fires only when the configured commission is NaN, inf or negative. Negative already raised before this fix.
  - The live value is the default 0.0: `.env` has no COMMISSION key, and `launchctl getenv TBOT_COMMISSION_PER_CONTRACT` is empty.
  - Boot and replay never reach it, because nothing at boot prices a fee. I confirmed this by replaying with `TBOT_COMMISSION_PER_CONTRACT=nan` (section 4).
  - In-cycle callers are contained by the engine's `try` blocks at engine.py:1012/1356/2196 and by api.py's `_fee_basis_now`.

## 4. Live-ledger replay

- **Copy:** the ledger was copied **once** from `~/.trading-bot/tbot.sqlite3`, opened `mode=ro`, through the sqlite backup API, into `<worktree>/_replay_a3_3/tbot.sqlite3` (120,356,864 bytes).
- **Environment:**
  - cwd was the worktree, which has no `.env`.
  - `TBOT_DATA_DIR` pointed at the copy.
  - `TBOT_ALLOW_WEBULL` and the database URLs were unset.
  - I asserted that `tbot.broker.simulator` came from the worktree and that `sqlite_path` resolved to the copy.
- **Run 1, default config:**
  - `rebuild_portfolio` was **OK**: cash $957.75, 0 open lots. The 3 known cross-venue simulator fills were logged and skipped, not raised.
  - `build()` was **OK**: it returned an `Application` with cash $957.75.
  - The broker was `StrandedBookBroker`, with the expected "DESK HALTED AT BOOT" line, because no venue was armed in this process.
- **Run 2, same copy, `TBOT_COMMISSION_PER_CONTRACT=nan`:** `rebuild_portfolio` and `build()` were both OK, with the same cash. The one new raise path does not reach boot.
- **Extra run on the simulator path:** `build()` on an empty data directory constructed `SimulatedBroker` with every cost and ratio `None`, `respect_quote_size=True` and `assumed_size_when_unknown=1`. Run 1 also built the lab's 24 books. So the constructor validation ran on every production construction shape and refused none.
- **Result: ok.**
- **Cleanup:**
  - The copy directory was deleted.
  - The `__pycache__` and `.ruff_cache` directories my runs created were removed.
  - Before these notes were written, `git status --porcelain --ignored` in the worktree was empty. HEAD is still `c3bfecd`.

## Observations (not blocking)

1. **A bad configured commission now raises at the first fee.** A non-finite configured commission (`TBOT_COMMISSION_PER_CONTRACT=nan`) is now refused when the first fee is priced, instead of producing NaN fees.
   - On Webull that point is `_fills_from_row`, after the venue has answered. The raise surfaces as a recorded stage error, and reconcile rediscovers the order.
   - A negative configured commission already behaved this way before the fix.
   - The live configuration (0.0) cannot reach it.
2. **`WebullBroker` is not validated at construction.** Its constructor does not check `commission_per_contract` or `venue_fee_per_contract` the way `SimulatedBroker` now does. It is validated at fill time through `schedule_for`, and production passes neither.
3. **The live desk does not reach `SimulatedBroker` on this host.** The live process is armed for Webull, and the ledger replay boots a `StrandedBookBroker`. The size and ratio changes affect only the lab books and any unarmed restart.
   - For ratio 1, the only ratio production builds, `floor(size)` equals the old `int(min(...))` for every non-negative finite size. Z3 and the ratio-1 tests pin this.

No order was placed, cancelled, amended or previewed. The live bot, `.env` and the plist were not touched.
