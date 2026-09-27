# Independent verification: fix group W2-10 (commit ce524e8)

Verifier: independent. I did not write this fix. I checked out `ce524e8` detached in my own worktree and ran everything below myself. I read the commit message only to learn what it claims. None of its claims are taken as evidence here.

Where this file lives: the harness refused a write to the shared checkout path (`<repo>/docs/audit/fix-W2-10-verify.md`) because this agent is isolated in its worktree. It was written to the worktree copy instead: `<repo>/.claude/worktrees/wf_a18a8356-52b-45/docs/audit/fix-W2-10-verify.md`.

Claim: fixes survivors 41 and 50 of `docs/audit/BLIND-RUN-BCD-W2.json`, both in `src/tbot/data/quote_overlay.py`.
- **Survivor 41:** a greek set solved against a different market was borrowed.
- **Survivor 50:** out-of-domain greeks and open interest were recorded as vendor measurements.

## Verdict

| check | result |
|---|---|
| `ruff check src tests scripts` | **clean** ("All checks passed!", exit 0) |
| Full suite, counted with junitxml | **4293 tests, 0 failures, 0 errors, 9 skipped**. The file holds 4293 `<testcase>` elements and pytest exited 0. |
| New tests | 16 items in 8 functions, all in `tests/test_the_overlay_took_numbers_no_market_could_have_produced.py` |
| New tests mutation-proven | **16 of 16** |
| Decorative tests | **0** |
| Call path from `tbot.app:main` | traced (section 3) |
| Boot replay on a one-time copy of the live ledger | **ok**: `rebuild_portfolio` ok, then `build()` ok |
| Blocking issues open | **0** |
| **safe_to_merge** | **true** |

Base note: the commit's parent is `1940b0b`, not the current `base_tsla` tip (`32fa71d`). The diff against its parent touches exactly two files:
- `src/tbot/data/quote_overlay.py`: +94/-14
- the new test file: +217

## What changed (read from the diff)

1. **Survivor 41: the market check now runs before the greeks.**
   - The `same_market` judgement moved above the greek branch. The `mismatch` counting is unchanged.
   - The greek branch now needs `quote.iv <= 0 and not _different_market(quote, ov)`.
   - `_different_market` refuses when the vendor *showed* a finite price on either side that differs from the book's by more than `SAME_PRICE_TOLERANCE` (0.005).
   - Sizes and the stamp still use the stricter `_same_market` test, unchanged.
2. **Survivor 50: out-of-domain values are refused.**
   - `Overlay.greek_set` returns `None` when `iv <= 0`, `gamma < 0` or `|delta| > 1`.
   - A negative vega is dropped on its own, as though it had not been sent.
   - `apply_overlay` refuses a call with delta < 0 and a put with delta > 0 (`_delta_fits_right`).
   - Open interest goes through `_open_interest`, which accepts only finite, non-negative whole numbers. Zero is kept.

## 1. Lint and full suite

- **Lint.** `.venv/bin/python -m ruff check src tests scripts` printed `All checks passed!`.
- **Suite.** `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=...` ran over the whole tree.
  - The testsuite element reports tests=4293, failures=0, errors=0, skipped=9, in 346.9 s.
  - 4293 `<testcase>` elements. 16 are from the new file, and all 16 passed.
- **Pre-existing overlay tests.** I also ran `tests/test_measured_staleness_and_the_greek_gap.py` on its own against the fixed module: 27 passed.
  - This includes `test_greeks_are_filled_as_one_set_or_not_at_all`, `test_a_stamp_from_a_vendor_quoting_a_different_market_is_not_borrowed` and `test_the_greek_set_branch_is_documented_as_having_no_live_traffic`.
  - `tests/test_the_quote_overlay_is_reached_from_the_cycle.py` passed in the full run.
- **Environment note.** During my runs, pytest processes on this machine (mine and those of concurrent agents) were repeatedly put into the stopped state (`T`) by something outside my process tree.
  - I resumed only my own process groups, with `kill -CONT`.
  - No test failed or was skipped because of it. The junitxml counts are from one pytest invocation that exited 0.

## 2. Mutation proof: reinstate each defect, run the named test, restore

I used a scripted harness. For each mutant it rewrote the one source line, ran the named test ids in a fresh pytest process, and restored the original text in a `finally`. `git status` was clean afterwards.

### A. The whole pre-fix module (`git show HEAD~1:src/tbot/data/quote_overlay.py`) against all 16 new tests

- **12 FAIL.** These are every refusal test:
  - `test_a_greek_set_solved_against_a_different_market_is_not_borrowed`
  - `test_a_single_disagreeing_side_is_enough_to_refuse_the_greek_set`
  - `test_a_vendor_greek_outside_its_domain_is_not_recorded_as_a_measurement` [iv -0.5, gamma -3, delta 7, delta -1.2, call delta -0.4]
  - `test_a_put_delta_must_be_a_put_delta`
  - `test_a_negative_vega_is_dropped_without_refusing_the_set`
  - `test_a_negative_or_fractional_open_interest_is_not_recorded_as_a_count` [-3.5, -1.0, 3.5]
- **4 PASS.** These are the requirement-zero controls, which pre-fix code also satisfies:
  - `test_legitimate_greeks_at_the_edge_of_their_domain_are_still_taken`
  - `test_a_genuine_open_interest_including_zero_is_still_filled` [0.0, 1.0, 3270.0]

  These four are proven by the over-strict mutants in section C.

### B. Single-guard mutants

| mutant (defect reinstated) | named test result |
|---|---|
| greek branch ignores the market (`if quote.iv <= 0:`) | different-market test **FAILS**; single-side test **FAILS** |
| `_different_market` checks only the bid | single-side test **FAILS** |
| `_different_market` checks only the ask | single-side test **FAILS** |
| `iv <= 0` accepted | [garbage0 iv=-0.5] **FAILS** |
| `gamma < 0` accepted | [garbage1 gamma=-3] **FAILS** |
| `abs(delta) > 1` removed | [garbage2 delta=7] **FAILS**. [garbage3 delta=-1.2 on a call] passes, because the sign guard still refuses it. |
| delta-sign-vs-right check removed | [garbage4 call delta -0.4] **FAILS**; put-delta test **FAILS** |
| negative vega recorded | negative-vega test **FAILS** |
| negative vega refuses the whole set (over-strict) | negative-vega test **FAILS** |
| negative OI accepted | [-1.0] **FAILS**. [-3.5] passes, because it is also fractional. |
| fractional OI accepted | [3.5] **FAILS** |
| OI back to `_finite` only (pre-fix) | [-3.5], [-1.0], [3.5] all **FAIL** |

### C. Over-strict mutants: requirement zero, where a guard must not refuse a legitimate value

| mutant | control that catches it |
|---|---|
| OI zero refused (`oi <= 0`) | genuine-OI [0.0] **FAILS** |
| `abs(delta) >= 1` | edge-of-domain test **FAILS** |
| positive theta refused | edge-of-domain test **FAILS** |
| greek branch disabled entirely | different-market, edge-of-domain, put-delta and negative-vega tests all **FAIL** |
| zero tolerance on the greek market check | different-market test **FAILS** (its "1.4 vs 1.424" control) |
| OI gated on `same_market` | different-market test **FAILS** (it asserts OI still fills) |

### Count

- **Mutation-proven: 16/16.** Each item fails on at least one reinstated defect:
  - the 12 refusal items fail on the pre-fix module;
  - the 4 control items fail on an over-strict mutant.
- **Decorative: 0.**

### Non-blocking test-coverage notes

- **Lower delta bound on puts is not pinned.** The mutant `got["delta"] > 1` (upper bound only, no lower bound) **survives all 16 tests**.
  - The code under test is correct: it uses `abs`.
  - On a call, a delta below -1 is also caught by the sign guard. No test sends a **put** a delta below -1, so the lower half of the `|delta| <= 1` bound is not guarded independently.
  - A one-line parametrised case, put with `delta=-1.2`, would close this.
- **[garbage3] and OI [-3.5] are redundant.** Each is caught by two guards, so neither isolates a single guard. Both still fail on the pre-fix module, so they are not decorative.

## 3. Call path from `tbot.app:main`, and upstream and downstream

- **Entry point:** `pyproject.toml` `[project.scripts] tbot = "tbot.app:main"`.
- **Path to the fixed code:**
  1. `app.main` (app.py:4779) calls `app = build()` (app.py:4923).
  2. `build` (app.py:3724) defines `get_chain` (app.py:4450) and passes it as `fetch_chain=get_chain` (app.py:4703) to the `Engine`.
  3. `Application.run` (app.py:1243), through app.py:1057, calls `self.engine.tick(at)`.
  4. `Engine.tick` (engine.py:860) calls `self.fetch_chain(now)` at engine.py:891, inside `try/except` that records the error.
  5. `get_chain` calls `_measure_quotes(selection.snapshot)` (app.py:4533).
  6. `_measure_quotes` calls `apply_quote_overlay(snap, measured_quotes.overlays(symbols), asked=symbols)` (app.py:4420), inside `try/except Exception`, which logs and returns the router's own snapshot.
  7. That call reaches `tbot.data.quote_overlay.apply_overlay`, which is the fixed code.
- **Other callers.** A grep of src and scripts finds only `scripts/measure_quote_overlay_effect.py` (lines 294, 354, 356) and tests. There is no boot, `rebuild_portfolio` or ledger-replay caller.
- **Raise audit.** The fix adds no raise.
  - `_open_interest` calls `float.is_integer()` only on the float `_finite` returns.
  - `_delta_fits_right` and `_different_market` do only arithmetic and comparisons.
  - `_different_market` subtracts `quote.bid`/`quote.ask` exactly as `_same_market` already did for every overlaid row before the fix, so it adds no new exception surface.
  - The only live caller is wrapped twice, at app.py:4420 and engine.py:891.
- **Writer.**
  - `WebullQuotes.overlays` produces the overlays through `overlay_from_snapshot` (webull_quotes.py:394).
  - It runs once per trading cycle inside `_measure_quotes`, over the `measured_quote_candidates` sample, within `QUOTE_OVERLAY_BUDGET_S` = 5.0 s.
  - It is armed only by `TBOT_WEBULL_QUOTES`, via `from_env`.
- **Readers.** They consume the returned snapshot in the same cycle:
  - the engine: `usable_for_repricing` (chain.py:829) and `usable_for_gex`;
  - `DataAccuracy.greeks_from_overlay` (confidence.py:310), served at web/api.py:5136 and rendered at index.html:2858 as "Greeks filled";
  - the option-book recorder's `field_sources`;
  - the log line `quote overlay: ...`.
- **Restart.** The module persists nothing. It is pure and re-applied every cycle. Replay does not call it.
- **Venue.** The module is venue-agnostic. `field_sources` names `webull_quotes` on every filled field, and no decision in it depends on the trading venue.
- **Live traffic.** The module docstring records zero live traffic on the greek-set branch, measured 2026-09-19. The open-interest change is the only part on a path that has measured fills.
  - Webull's OI arrives as whole numbers, so no legitimate figure is refused.
  - A published zero is still taken; the [0.0] control proves it.

## 4. Boot replay on a one-time copy of the live ledger

1. **Copy.** I copied the ledger once, using `sqlite3.backup` from `file:~/.trading-bot/tbot.sqlite3?mode=ro`, into `<worktree>/vtmp/ledger/tbot.sqlite3` (123,170,816 bytes).
2. **Isolation.**
   - Non-unix sockets and DNS were blocked in-process.
   - `TBOT_*`, venue and API-key environment variables were stripped.
   - The working directory was one with no `.env`, and `load_dotenv` was stubbed in `app` and `storage.postgres`.
   - I asserted that `tbot` was imported from the worktree `src`, and that `_WEBULL_ARMED_AT_START` was False.
3. **`rebuild_portfolio(connect(copy), 1000.0)`: ok.** It used the production `tbot.storage.db.connect`, so it had the `sqlite3.Row` factory. It returned a `Portfolio` with cash 957.7500341999998.
   - My harness printed `len(positions)`=14. `build()` below logs "0 open", so that dict evidently keeps flat entries. I did not investigate further, and it is unrelated to this fix.
4. **`build({TBOT_DATA_DIR: copy dir, TBOT_DRY_RUN: "true"})`: ok.** It returned an `Application` and logged:
   - "replayed 46 fills from the ledger: cash $957.75, 0 open";
   - the already-known refusal of 3 cross-venue simulator fills;
   - the designed "DESK HALTED AT BOOT" guard, which is expected for an unarmed Webull ledger.
5. **Cross-check.** A read-only `curl http://127.0.0.1:8787/api/account` returned cash 957.7500341999998 and realised_pnl -40.00. This matches the replay.
6. **Cleanup.** The script removed the copy directory in a `finally` and confirmed it was gone (`copy removed: True`).

The fix touches no ledger, storage or boot code, and nothing on the boot path imports `apply_overlay`. A replay result of ok is expected.

## 5. Non-blocking observations (not merge blockers)

- **`scripts/measure_quote_overlay_effect.py` builds put overlays the new guard refuses.**
  - `_best_case_overlay` (line 147) sends `delta=q.delta or 0.30`. On an `iv <= 0` row, Nasdaq sets `delta` to 0.0, so a **put** gets +0.30, which `_delta_fits_right` now refuses.
  - The script's printed "best case" greek-branch reach therefore undercounts puts.
  - This affects reporting only. The measured reach is already 0 of 20 asked.
- **Webull's put-delta sign convention is not verified.** The only captured Webull row (`tests/test_webull_quotes.py`) is a call.
  - If Webull published unsigned put deltas, every put greek-set fill would be refused.
  - That outcome equals the no-overlay baseline (`iv=0`, `iv_known=False`), and before the fix those rows would have carried a positive delta on a put. It is not a degradation below baseline.
- **A time-lagged vendor loses greeks on rows where prices differ.** The Nasdaq book is assumed 900 s delayed, so a vendor quoting a later market will now have its greeks refused whenever prices differ by more than 0.005. This is the stated intent of survivor 41. The refused row is left exactly as the chosen source produced it.

## 6. Not verified

- The fix was not observed on live traffic. The source is disarmed and the greek branch has no measured live reach.
- I did not render the dashboard.

## 7. Housekeeping

- I deleted everything I created in the worktree: the mutation and replay harnesses, the junitxml, the ledger copy, `__pycache__` and `.ruff_cache`.
- The only file left is this notes file.
- HEAD is still detached at `ce524e8`.
- Nothing was committed, merged, rebased or pushed.
- The live bot was touched only by read-only curl. No order was placed, cancelled, amended or previewed.
