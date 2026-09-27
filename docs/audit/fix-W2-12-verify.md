# Fix W2-12: independent verification

**Commit under test:** `1acbe76`, detached in the verifier's own worktree. It contains two commits on top of `1940b0b`:

- `9fec7ec`: the fix.
- `1acbe76`: the review fix.

**Scope:** survivors 47, 48 and 49 in `docs/audit/BLIND-RUN-BCD-W2.json`. All three are in `src/tbot/data/rates.py`.

**Files changed:** `src/tbot/data/rates.py`, plus four new test files. No existing test file was modified.

## Verdict: SAFE TO MERGE

| check | result |
|---|---|
| `ruff check src tests scripts` | `All checks passed!`, exit 0 |
| Full suite, counted from junit XML | tests=4302, failures=0, errors=0, skipped=9, time 255.0 s. No testcase has a failure or error child. |
| New tests | 23 functions, 25 instances. Two functions are parametrized `[empty]` and `[html]`. |
| Mutation-proven | **23 of 23 functions** (all 25 instances) |
| Decorative | **0** |
| Call path from `tbot.app:main` | traced (section 3) |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **ok / ok**. Cash $957.75, 0 open. |
| New `raise` statements | none |
| Live Treasury run | ok (section 5) |
| Blocking findings open | 0 |

## 1. Lint and full suite

- **Lint:** `ruff check src tests scripts` passed with exit 0.
- **Suite command:** `pytest -q -p no:randomly -p no:cacheprovider --junitxml=...` over the whole tree.
- **Result:** junit reported `tests=4302 failures=0 errors=0 skipped=9`.

## 2. Mutation proof

**Method:**

1. Copy `src/`, `pyproject.toml`, `tests/conftest.py` and the four new test files into a scratch directory inside the worktree.
2. Apply one textual mutation to `rates.py`.
3. Run each named test on its own.
4. Record the exit code and the first `E` line.
5. Restore the file.

**Controls:**

- The baseline run with no mutation passed all 23 functions.
- A byte comparison after the last mutation confirmed that the original was restored.
- Every mutation made its tests fail, which shows the tests imported the mutated copy.

| # | defect reinstated | test(s) | result |
|---|---|---|---|
| M1 | Survivor 47: no fallback to the previous year's file (`picked = []`) | `test_a_new_year_start_reads_last_year_s_final_curve_not_the_default`, `test_the_explicit_year_the_loop_passes_also_falls_back`, `test_a_repeated_early_january_refresh_of_the_same_curve_is_not_a_failure` | all FAIL |
| M2 | Survivor 48: any tenor makes a curve (no bill-segment requirement) | `test_a_newest_row_with_only_long_tenors_does_not_price_a_week_at_30_years` ("4.60% at 0.019y"), `test_a_file_with_no_bill_tenor_at_all_is_not_a_curve` | both FAIL |
| M3 | Survivor 48: no plausibility band | `test_a_unit_change_to_basis_points_is_not_read_as_380_percent` ("380.00%"), `test_a_file_entirely_in_basis_points_leaves_the_stated_default` | both FAIL |
| M4 | Survivor 48: file order instead of date order | `test_an_oldest_first_file_still_loads_the_newest_curve` | FAIL |
| M5 | Survivor 49: the original gate, calendar date only on `curves[0]` | `test_an_evening_curve_is_not_read_by_the_morning_before_it_was_published`, `test_with_no_earlier_row_the_morning_gets_the_stated_default_and_why` | both FAIL |
| M5b | Gate kept, but no step back to the previous row | `test_an_evening_curve_is_not_read_...` (it gets the default instead of 09-21) | FAIL |
| M6 | `fetched_at` ignored, so only the posting hour counts | `test_a_curve_already_in_hand_is_available_from_the_moment_it_was_held` | FAIL |
| M6b | Posting hour one minute late (requirement zero) | `test_the_close_itself_may_read_that_day_s_curve` | FAIL |
| M7 | Review defect: fallback taken unconditionally | `test_an_empty_mid_year_200_does_not_evict_the_curve_already_held[empty,html]`, `test_a_bad_200_at_a_mid_year_start_keeps_the_fifteen_minute_retry[empty,html]`, `test_an_empty_early_january_200_does_not_evict_the_new_year_s_first_curve` | all 5 instances FAIL |
| M7a | Age check in `_usable_fallback` removed | `test_a_bad_200_at_a_mid_year_start_keeps_the_fifteen_minute_retry` | FAIL |
| M7b | Held-curve check removed | `test_an_empty_early_january_200_does_not_evict_...` | FAIL |
| M7c | `newest < held` changed to `<=` (requirement zero) | `test_a_repeated_early_january_refresh_...` | FAIL |
| M8 | Gate compared before `market_date` rejects a naive instant | `test_the_publication_gate_compared_a_naive_instant_before_it_was_refused` (TypeError) | FAIL |
| M9 | A host failure also falls back to the previous year | `test_a_host_failure_is_not_retried_against_last_year` (2 calls, not 1) | FAIL |
| M10 | The previous year is always fetched | `test_a_published_new_year_file_is_read_without_asking_for_last_year` | FAIL |
| M11 | Band excludes negatives (requirement zero) | `test_a_negative_or_zero_front_rate_is_plausible_and_kept` | FAIL |
| M12 | Bill bound of 0.5 years (requirement zero) | `test_a_row_carrying_only_the_one_year_bill_still_loads` | FAIL |
| M13 | Band too tight (requirement zero) | `test_the_published_file_s_real_shape_loads_exactly_as_before` | FAIL |
| M14 | Gate refuses the same evening and the next morning (requirement zero) | `test_the_same_evening_live_price_keeps_the_curve_it_holds`, `test_the_next_morning_reads_yesterday_s_curve_as_before` | both FAIL |

**Result:** all 23 functions are mutation-proven and none is decorative. The requirement-zero direction is proven for these cases:

- The real file shape still loads.
- Negative and zero bill rates are kept.
- A row with only the one-year bill still loads.
- The close can read that day's curve.
- A price the same evening reads the curve just fetched.
- The next morning reads the previous day's curve.
- A repeated early-January fallback still succeeds.

## 3. Call path and upstream/downstream

### Writer

- **Path:** `tbot.app:main` → `build()` (app.py:4923) → `_run_loop` / `_serve` → `Application.run` → `run_once` (app.py:954) → `refresh_rates(now=at)` (app.py:963, inside try/except) → `get_rates().ensure_fresh`.
- **Throttle:** `_claim_attempt` allows at most two attempts per Eastern date. While no curve is loaded, it retries every 15 minutes.
- **Thread:** the refresh runs on a daemon thread, via `run()` in `refresh()`. `refresh()` calls `_fetch_rows`, then `_pick_curves`, then `_usable_fallback`.
- **Exceptions:** everything inside `run()` sits under `except Exception`.

### Readers

- `nasdaq_chain.rate_at` → `rate_basis(..., now=priced_at)`. Here `priced_at` is the time from `quotes_struck_at(ingest_ts)`.
- `repricer.build_surface` → `rate_basis(t, now=snap.snapshot_ts)`.
- `repricer.reprice`: uses `rate_basis(t, now=at)` only when the surface carries no `solved_rates` for that expiry.
- `gex`, `parity` and `yahoo_chain`, through `current_rate`.

### Where the result is visible

- Per snapshot: `solved_rate_source` on the option-book parquet rows (option_book.py:370/422).
- On every repriced quote: `RateBasis.describe()`.

### Across a restart

- The curve is held in memory only. A restart refetches it, and `_fetched_at` becomes the new fetch time.
- A curve fetched after 16:00 on day D is available from 16:00 on D. That matches its publication hour.

### Per venue

Not applicable. The rate does not depend on the venue.

### Raise audit

- The diff adds no `raise`.
- The only raising path is the existing naive-timestamp `ValueError` from `market_date` inside `basis_for`. It is unchanged, and M8 proves its order.
- `_pick_curves` also catches `TypeError` on a missing or None `Date`.
- Neither `rebuild_portfolio` nor `build()` touches `rates.py`. I confirmed this with grep over `build()`, and the replay in section 4 confirms it by running.

## 4. Live-ledger replay

1. **Copy.** I copied `~/.trading-bot/tbot.sqlite3` **once** into the worktree, using `sqlite3.connect("file:...?mode=ro", uri=True).backup(...)`. The copy was 130,531,328 bytes.
2. **Import check.** The script asserted that `tbot.__file__` resolves under this worktree's `src/`.
3. **`rebuild_portfolio(connect(copy), 1000.0)`:** it returned. Cash was 957.7500342. **Result: ok.**
4. **`build({TBOT_DATA_DIR: <copy dir>, TBOT_DRY_RUN: true, TBOT_RATES_AUTOREFRESH: false})`:**
   - It returned an `Application`.
   - It logged `replayed 46 fills from the ledger: cash $957.75, 0 open`.
   - It logged the designed boot guard, `DESK HALTED AT BOOT`, because this worktree has no Webull credentials. That guard predates this change.
   - The log contained no traceback.
   - **Result: ok.**
5. **Cleanup.** The copy and its directory were deleted.

## 5. Live run against the Treasury

I made three read-only GETs to home.treasury.gov, whose robots.txt is `Allow: /`.

**`TreasuryRates().refresh()`:**

- It returned True with `as_of 2026-09-22`.
- It held two curves, dated 2026-09-22 and 2026-09-21, with 14 tenors each.
- `basis_for` gave these rates, all labelled measured:

  | tenor | rate |
  |---|---|
  | 1 week | 3.97% |
  | 1 month | 3.97% |
  | 3 months | 4.16% |
  | 1 year | 4.43% |

- `basis_for` at 09:35 ET today read the 09-22 curve. That is correct, because the 09-22 curve was posted on the 22nd.

**`refresh(year=2027)`:**

- The unpublished 2027 file answered with no usable row.
- The previous-year fallback loaded the 2026-09-22 curve and labelled it measured.
- This exercised survivor 47's path live.

## 6. Non-blocking observations

1. **One branch has no dedicated test.** In `_usable_fallback`, the undated-fallback branch (`picked[0][0] is None` → `[]`) is not exercised by any test. If it were deleted, an undated previous-year file would raise `TypeError` inside `refresh`. The `except Exception` in `ensure_fresh.run` would catch that, so a cycle would not raise. It would only log a spurious exception.
2. **A live behaviour change.** A snapshot whose `priced_at` falls before 16:00 on D, priced after the bot fetched D's curve late that afternoon, now solves at the D-1 curve instead of D's. That is the intended point-in-time behaviour, and it is still labelled measured. `solved_rates` keeps solve and reprice on one number, so no mismatch is introduced, and the rate source is not a trade gate anywhere in `src/`.
3. **`-p no:randomly` does nothing here.** `pytest-randomly` is not installed, so the flag is a no-op. Order independence was not measured beyond the fixed-order run.
4. **Not checked against the live bot.** No `curl` was made to the live bot's API. The change is inside the rates module and was exercised live directly (section 5).

## 7. Hygiene

- No order was placed, cancelled, amended or previewed.
- The live bot was not touched.
- `.env` and plists were not touched.
- The live ledger was opened only with `mode=ro`, once.
- All scratch files were deleted: the mutation copy, the ledger copy, the scripts, the junit XML and logs, `.ruff_cache` and `__pycache__`.
- After cleanup, `git status --porcelain --ignored` in the worktree shows only this notes file.
- The notes are written to the worktree copy of `docs/audit/fix-W2-12-verify.md`, because this agent is refused writes to the shared checkout.
