# EX-A (G-A rules), round 3: independent verification

Verifier, 2026-09-24 night. I checked out commit `4aa72c9` detached, in the worktree `.claude/worktrees/wf_b3704260-200-2`.
- Its merge-base with `base_tsla` is `45d27a4`.
- `base_tsla` has since moved to `2c4384c`. That branch has not touched any file in this group since `45d27a4`. `git merge-tree --write-tree base_tsla 4aa72c9` merges **cleanly** (exit 0).
- The diff against the merge-base touches exactly these files:
  - `src/tbot/risk/exits.py` (+835/-2);
  - `tests/test_exits.py` (+33: two existing tests extended);
  - three new files, `tests/test_exits_v2_trail.py` (19 tests), `tests/test_exits_v2_trend.py` (16) and `tests/test_exits_v2_switch_off.py` (6).
- Sources: the design is `docs/audit/DESIGN-exits-v2.md` §1.3, §2, §3 and §7 G-A. The round-3 requirements are `docs/audit/fix-EX-A-round3-required.md`.
- The round-2 verifier's notes that stood at this path are kept unchanged in the appendix. The round-1 notes are in their appendix.

## VERDICT: SAFE TO MERGE. 0 blocking findings are open.

All six round-3 items are implemented and mutation-proven: N2, N1, n1, n2, n3 and n4. Both round-2 blockers are cleared, and each was measured in a run, not read from the author's report:
- N1: the whole-process probe now gives identical results on base and head.
- N2: the verifier's own N=10 case now fires.

| check | result |
|---|---|
| `ruff check src tests scripts` | **clean**: "All checks passed!", exit 0 |
| full suite (`--junitxml`, `-p no:randomly -p no:cacheprovider`, worktree) | **6076 tests, 0 failures, 0 errors, 10 skipped** (308 s), exit 0. Counted from the testcase elements; 41 are `test_exits_v2_*` |
| mutation proof | **48 mutants. 43 of 43 new or extended tests fail on their defect. 0 decorative.** 47 of the 48 mutants were killed. The survivor is an extra variant I added (see §2); it is not a decorative test |
| switch-off equivalence (`should_exit`) | base `45d27a4` against head `4aa72c9`, **60,000 random inputs**: as an old caller, **0 mismatches** (reason, detail and urgency, including identical raises); every v2 argument supplied with the switches off, **0 mismatches**; switches ON, **0 new exceptions** (TRAIL 7,020 and TREND 901, so both are reachable) |
| switch-off equivalence (whole process, the N1 probe) | **identical on base and head**: nothing latched before dotenv; `.env` commission 0.65 reaches the fee model; `import tbot.app` succeeds with a NaN commission |
| call path from `tbot.app:main` | no caller passes a v2 argument; no new function has a caller in `src/` or `scripts/`; nothing was added that references Webull, TradeClient, place, cancel or replace |
| ledger replay on a copy | **ok**: `rebuild_portfolio` gives cash $934.5101, 0 open; `build()` ok with dry_run True, cash $934.5101, 0 open, `trailing_enabled=False`, `trend_mode=off`. Live `/api/account` shows cash 934.5100552 and `/api/positions` returns `[]`, so they match to the cent. The copy is deleted |

## 1. Lint and suite (run, not read)

- `.venv/bin/python -m ruff check src tests scripts` printed `All checks passed!`.
- The full suite ran from the worktree as `-q -p no:randomly -p no:cacheprovider --junitxml=<scratch>/full.xml` and exited 0.
  - The junit root reads tests=6076, failures=0, errors=0, skipped=10, time 308.2 s.
  - Iterating the testcase elements independently gives 6076, with no failure or error nodes.
- Other agents' suites were running at the same time. No test failed, and I resumed no process.
- The worktree's `src` is what ran: `pyproject` puts `src` first on `pythonpath`, and a probe asserted that `tbot.risk.exits.__file__` is under the worktree.

## 2. Mutation proof

**Method.**
1. Copy `src`, `tests` and `pyproject.toml` into a scratch directory.
2. For each mutant, write the defect into the copy's `exits.py` with an exact, unique-anchor replacement, and run only the named tests with `-rA`.
3. Record each test's outcome, then restore the file.

Every targeted test passed on the pristine copy before the run. Afterwards the restored copy's sha1 (`5ed95793…`) equalled the worktree file's.

| mutant (defect reinstated) | named test(s) | result |
|---|---|---|
| **N2: level pinned to the FIRST edge (the round-2 code)** | test_an_early_wobble_blinded_the_trend_exit_for_the_rest_of_the_position | FAIL |
| B2: verdict only when the newest bar is itself an edge (round 1) | test_the_trend_exit_withdrew_while_the_close_was_still_below_the_level | FAIL |
| verdict never withdraws | test_trend_withdraws_once_the_state_recovers | FAIL |
| **N1: `default_factory` fee read at construction (round 2)** | test_importing_the_exit_rules_latched_the_commission_before_dotenv, test_a_nan_commission_stopped_the_bot_from_importing | FAIL, FAIL |
| N1: a fee-resolution failure propagates (`except Exception` narrowed) | test_a_nan_commission_stopped_the_bot_from_importing | FAIL |
| **n1: TREND priced on `fire_price` (mid fallback)** | test_the_trend_exit_priced_the_sale_at_a_mid_nobody_bid | FAIL |
| **n2: fee keyed on `dt.date.today()`** | test_the_trend_fee_used_the_host_date_not_the_market_date | FAIL |
| n2 variant: fee keyed on the **UTC** date of `now` | same | **PASS (survives)**, see n-a |
| **n3: `TrendVerdict` accepts a naive `bar_ts`** | test_a_naive_trend_bar_stamp_raised_inside_should_exit | FAIL |
| **n4: HWM gap taken with `abs()`** | test_an_out_of_order_reading_raised_the_high_water_mark | FAIL |
| switch defaults flipped (trailing on / trend act), 2 mutants | test_the_switches_default_off | FAIL, FAIL |
| a v2 branch turns an old caller's HOLD into TIME | test_an_old_caller_with_no_v2_arguments_still_gets_a_hold | FAIL |
| a v2 early return above TARGET/STOP | test_an_old_caller_still_gets_target, test_an_old_caller_still_gets_stop | FAIL, FAIL |
| `trailing_enabled` ignored | test_a_trail_stop_supplied_with_the_switch_off_changed_nothing, test_trail_only_fires_when_the_switch_is_on | FAIL, FAIL |
| `trend_mode` ignored | test_a_trend_verdict_supplied_with_the_mode_off_changed_nothing | FAIL |
| shadow mode acts | test_shadow_mode_never_fires_the_exit | FAIL |
| k = 1.5 / `sqrt(h)` dropped | test_the_design_worked_example_matches | FAIL / FAIL |
| the 30 s quote-age gate removed | test_a_trailing_stop_was_lowered_on_a_stale_quote | FAIL |
| HWM ignores both ages / only the current age / a missing age counts as fresh | test_a_trail_ratcheted_on_a_phantom_high…, test_two_identical_stale_prints… | FAIL (each) |
| HWM accepts naive stamps | test_a_naive_stamp_moved_the_high_water_mark | FAIL |
| HWM takes max rather than min / a single reading counts | test_a_one_cycle_bid_flash_pulled_the_stop_up | FAIL / FAIL |
| 2×spread floor dropped | test_the_trail_sat_inside_the_spread | FAIL |
| 30-sample floor dropped | test_a_trail_was_sized_on_a_volatility_from_eleven_bars | FAIL |
| delta None → 0 | test_an_unknown_delta_became_a_zero_width_trail | FAIL |
| one_sided None treated as two-sided / one_sided ignored | test_a_trail_ratcheted_from_a_one_sided_quote | FAIL / FAIL |
| spread freeze removed / spread measured against the HWM | test_a_trail_was_sized_on_a_spread_above_the_freeze_threshold / test_a_wide_spread_did_not_freeze…_against_the_high | FAIL / FAIL |
| breakeven activation removed | test_a_trail_armed_before_it_could_lock_in_breakeven | FAIL |
| marketable band missing (`fire_price <= trail_stop`) | test_a_desired_stop_above_the_bid_was_sent_instead_of_exiting | FAIL |
| band 10 ticks wide | test_trail_never_fires_above_its_stop, test_a_desired_stop_above_the_bid… | FAIL, FAIL |
| TRAIL checked before STOP | test_stop_still_takes_precedence_over_trail_when_both_could_fire | FAIL |
| TRAIL firing gated on freshness (a `quote_age_s` param / a differently named param) | test_a_stale_trail_quote_stopped_the_trail_exit_from_firing | FAIL / FAIL |
| bar-closed (T+60 s) check dropped | test_a_trend_exit_fired_on_a_bar_that_had_not_closed | FAIL |
| TREND regardless of profit | test_a_trend_exit_sold_a_losing_position_as_a_loss_cut | FAIL |
| gross rather than net of fees | test_a_trend_exit_fired_on_a_gross_profit_that_was_a_net_loss_after_fees | FAIL |
| default fee = 46.0 (spread counted twice) | test_the_trend_profit_check_counted_the_spread_twice | FAIL |
| Donchian reads pre-entry bars / should_exit drops `bar_ts >= opened_at` | test_a_cross_before_the_entry_was_read_as_a_new_trend_signal | FAIL / FAIL |
| call/put sides swapped | test_donchian_call_fires…, test_donchian_put_uses_the_opposite_edge | FAIL, FAIL |
| TRAIL unreachable / TREND unreachable | test_every_exit_reason_can_actually_fire, test_every_exit_reason_still_fires_with_a_sellable_price_supplied | FAIL ×2 / FAIL ×2 |

**Genuine: 43 (41 new plus 2 extended). Decorative: 0.**

## 3. Design conformance and switch-off

### Round-3 required items

| item | status | evidence |
|---|---|---|
| N2: the most recent edge sets the level; the verdict withdraws on recovery and re-arms on any later edge | **done** | Walk-forward state machine (exits.py `donchian_trend_verdict`). The verifier's own N=10 case (11×400, 399, 401, 410…475, 470…445) now gives `fired=True`, "adverse edge at 450.0000 … still holding". A put that recovers and then makes a fresh edge re-arms (probe). The B2 test is still green. Killed by 3 mutants |
| N1: no config read in a dataclass default; the fee is resolved lazily, only in the TREND act branch; a raise withholds TREND | **done** | The field is `float \| None = None`, with no `default_factory`. See the whole-process probe below |
| n1: with `sellable` None, TREND is withheld | **done** | Probe: entry 2.00, mid 2.10, bid None, act mode gives HOLD |
| n2: fee trade date = `market_date(now)` | **done** | Spy under `freeze_time("2027-06-01")` sees 2026-09-24 |
| n3: `TrendVerdict` refuses a naive `bar_ts` with `ValueError` | **done** | `__post_init__` → `_require_aware` |
| n4: out-of-order readings freeze the HWM | **done** | `gap < 0 → prior_hwm`. The same timestamp (gap 0) still pairs, at min |

**Whole-process switch-off probe (the N1 probe, as round 3 required).**
- Setup: `env -i` (only HOME and PATH), and a scratch cwd whose `.env` holds `TBOT_COMMISSION_PER_CONTRACT=0.65`.
- Steps: `import tbot.app`, then read `fees._commission_per_contract`, then `load_dotenv()` as `build()` does, then read the commission the model prices at.
- The same probe ran with `=nan`.
- Base is `git archive 45d27a4 src`; head is the worktree `src`. `exits.__file__` was asserted for each.

| | base 45d27a4 | head 4aa72c9 |
|---|---|---|
| latched before dotenv (0.65 `.env`) | None | **None** |
| commission after dotenv | 0.65 | **0.65** |
| `round_trip_fees(1, 1, $1.00, 2026-09-24)` | $1.4204 | **$1.4204** |
| `should_exit` default (HOLD case) | hold | **hold** |
| NaN `.env`: `import tbot.app` | ok | **ok** |
| NaN `.env`: commission after dotenv | ValueError, raised where it is priced (pre-existing, by design) | **the same ValueError** |
| NaN `.env`: `should_exit` default | hold | **hold** |

Also measured in-process: after `import tbot.app` in the worktree, `fees._commission_per_contract` is `None`. Round 2 latched 0.0 here.

### Design sections checked against the code

- §2.2 is implemented exactly:
  - `D = max(k·|Δ|·S·σ_1m·√15, 2·spread, 0.10·HWM)`, with k=2.0 (the worked example gives $0.556).
  - The trail is active only when `HWM − D ≥ entry`.
  - `stop = max(base, last confirmed, trail)`, rounded **up** to the tick.
- §2.3: the HWM moves only on the lesser of two readings. Both must be fresh (≤30 s) and ≤90 s apart; an unknown age counts as stale. It never goes down.
- §2.5, pure-input freezes: unstamped or >30 s quote, one-sided (unknown counts as one-sided), spread/mid > 5%, delta absent, fewer than 30 σ samples, non-finite inputs. The other freezes belong to G-C: `missed_bars ≥ 2`, protective state not WORKING, and budget.
- §1.3 and §2.3 firing: TRAIL fires when `stop ≥ bid − 1 tick`, compared in integer cents, with **no** freshness gate (F11). The sweep at bid 2.35 gives:

  | stop | 2.32 | 2.33 | 2.34 | 2.35 | 2.36 |
  |---|---|---|---|---|---|
  | decision | HOLD | HOLD | TRAIL | TRAIL | TRAIL |

  `round()` is monotone, so the integer-cent comparison can never withhold a true breach (`bid ≤ stop`).
- §3.1 and §3.3:
  - The bar must be at least `trend_bar_interval_s` (60 s) old and at or after `opened_at`.
  - Profit-only and fee-netted: `(sellable − avg_cost)·100·qty − fees > 0`.
  - The fee is either what the caller supplied, or `sell_fees(1, 0)` from fees.py at the Eastern market date: $0.0608 per contract today at the 0.0 commission default.
- §3.4 precedence is expired, UNPRICEABLE, DTE floor, SESSION_END, TARGET, STOP, TRAIL, TREND, THETA, TIME (read in code, and mutation-proven for STOP before TRAIL).
- §6: `trailing_enabled=False` and `trend_mode="off"` by default, and `should_exit` re-checks both independently of its arguments.
- §7 G-A: all 12 named tests from the design exist, and each is mutation-proven.

### Switch-off, `should_exit` level

Base `exits.py` (from `45d27a4`) and head were loaded side by side and run on 60,000 seeded random inputs:
- 12 dates, including a weekend-adjacent day, the Nov 27 half day and Dec 24;
- stamps from −60 to +460 minutes around the open;
- expiries from −1 to +14 days;
- marks and bids that are None, NaN, 0 or negative;
- NaN entry prices, NaN theta, three OCC forms, and a `trend` value.

| run | result |
|---|---|
| old caller | **0 mismatches** |
| with `trail_stop`, `trend_verdict`, `qty` and `exit_fees` supplied, switches off | **0 mismatches** |
| switches ON | **0 new raises** where base returned |

## 4. Call path and credential isolation

- **Call path.** `tbot.app:main` (app.py:5621) → `build` (app.py:4312) → `Engine`.
  - `should_exit` is called at engine.py:2304, research/lab.py:2254 and research/intraday_exit_replay.py:571. **None of them passes** `trail_stop`, `trend_verdict`, `qty` or `exit_fees`.
  - None of these has a caller in `src/`: `trail_distance`, `desired_stop`, `update_high_water_mark`, `donchian_trend_verdict`, `TrendVerdict`, `ExitReason.TRAIL/TREND`.
  - This is expected under §7, because G-C wires them. Under CLAUDE.md it is **not yet a feature**, and the G-C gate must trace it.
- **What can raise.**
  - `TrendVerdict(naive)` and `update_high_water_mark(naive)` raise `ValueError`. Neither has a caller, so boot, replay and the live cycle cannot reach either.
  - In act mode, the fee resolution inside `should_exit` is wrapped in `except Exception`, and TREND is withheld on any failure.
  - With the switches off, no branch of new code runs except one pure expression (`fire_price`).
- **Imports.**
  - The module-level import added is `tbot.compute.timeto.market_date`. Its only import is `tbot.market_calendar`.
  - `import tbot.risk.exits` loads only `tbot.compute.timeto`, `tbot.config`, `tbot.market_calendar` and itself: no Webull module of any kind.
  - The lazy imports are `tbot.broker.fees.schedule_for`, which is pure and imports only `tbot.config`, and `tbot.compute.repricer.round_to_tick`.
- **Credentials.**
  - `grep` finds no `webull.trade`, `TradeClient` or `tbot.broker.webull` import in `src/tbot/data`, `risk` or `compute`. `webull_quotes.py` mentions TradeClient only in docstrings.
  - The diff touches no broker or data file. **No path from Webull DATA credentials to any order call** is introduced.

## 5. Ledger replay

- **Copy.**
  - The live ledger was opened **once** as `file:~/.trading-bot/tbot.sqlite3?mode=ro`.
  - It was copied with the sqlite backup API into `<worktree>/.verify_ledger_copy/tbot.sqlite3` (160,964,608 bytes).
- **Environment.**
  - The host env has no `TBOT_*` or `WEBULL_*` names (asserted).
  - The cwd was the copy dir, with no `.env` (asserted). The worktree also has no `.env`.
  - `exits.__file__` was asserted to be under the worktree.
- **`rebuild_portfolio(connect(copy), 1000.0)`:** cash **$934.5101**, 0 open.
- **`build({"TBOT_DATA_DIR": copy, "TBOT_DRY_RUN": "1"})`:** ok. The app logged "replayed 50 fills from the ledger: cash $934.51, 0 open". The engine had `exit_rules.trailing_enabled=False` and `trend_mode=off`.
- **Pre-existing boot lines.** Two ERROR lines were logged, and neither raised; both predate this diff, as rounds 1 and 2 also saw:
  - the 3 known cross-venue simulator fills were refused;
  - "DESK HALTED AT BOOT", because no venue is armed in a replay.
- **Live comparison.** Read-only `/api/account` gives cash 934.5100552, and `/api/positions` gives `[]`. **REPLAY OK, matching to the cent.**
- **Cleanup.** The copy directory was deleted, including the files `build()` wrote beside it.

## 6. Findings

### Blocking: none

### Non-blocking

- **n-a. The n2 test does not guard the UTC-date variant of the same mistake.**
  - `test_the_trend_fee_used_the_host_date_not_the_market_date` kills `dt.date.today()`.
  - A mutant that uses `now.astimezone(UTC).date()` survives, because the test's `NOW` is 11:00 ET, and there the ET and UTC dates agree.
  - The code is correct (`market_date(now)`). The gap is in the test.
  - The money effect would be under a cent, and only across a fee-schedule boundary near midnight.
  - Suggested: add a case at 21:00 ET, where the UTC date is already tomorrow (CLAUDE.md §1's own example). It must sit next to a schedule boundary for the test to see a difference.
- **n-b. The §2.4 ratchet step parameters are not `ExitRules` fields.**
  - §6 says "the numeric parameters (k, h, floors, **step, 120 s**, 30 s, N) are ExitRules fields … one definition shared by the lab, the replay and the desk".
  - `max(2 ticks, 0.25·D)` and the 120 s spacing are absent.
  - G-C does not own `exits.py` (§7). It will either hard-code them in engine.py, which makes a second copy, or need a G-A follow-up.
  - Settle this before G-C starts.
- **n-c. TR-EMA(f,s) is not implemented.** §3.2 pre-registers TR-EMA(5,20) and (9,21) as replay arms (§5). Only TR-DON exists. G-R needs it, or must record it as a gap in the pre-registration.
- **n-d. The default TREND fee is venue-agnostic.**
  - `schedule_for(date)` uses the host's configured venue fee.
  - CLAUDE.md "for anything per-venue, whether the consumer knows which venue is asking": G-C should pass `exit_fees` from the position's own venue rather than rely on the default.
- **n-e. Carried forward for G-C:**
  - the `missed_bars ≥ 2`, WORKING and budget freezes;
  - no TR-DON verdict for the first N minutes after entry, because the window uses only post-entry bars. That is conservative and documented.
- **n-f. Ownership.** `tests/test_exits.py` is edited, but §7 lists only `tests/test_exits_v2_*.py` for G-A. The edit is needed, because `test_every_exit_reason_can_actually_fire` asserts that every `ExitReason` has a case. No other group lists that file, so no merge conflict follows.

## 7. Housekeeping

- Nothing was committed, merged, rebased or pushed. The only branch movement was the detached checkout of `4aa72c9` in my own worktree.
- The live bot, `.env` and the plists were not touched. Access to the bot was read-only GETs. No paused process was resumed.
- The live ledger was opened once, `mode=ro`. Its copy was deleted.
- All mutation work happened in a scratch copy, never in the worktree. The worktree's generated `__pycache__` and `.ruff_cache` were removed, so `git status --porcelain --ignored` is empty.
- My scratch directory `scratchpad/exa/` is deleted.

---

# Appendix: round-2 verifier notes (commit `e6f0e50`), kept unchanged

# EX-A (G-A rules), round 2: independent verification

Verifier, 2026-09-24 night. The commit under test is `e6f0e50`, a detached checkout in the worktree
`.claude/worktrees/wf_689274ca-fa5-4`. Its merge-base with `base_tsla` is `0137184`. `base_tsla` has since moved to `aee1d6d`, which is not this branch's doing.
The design is `docs/audit/DESIGN-exits-v2.md` §1.3, §2, §3 and §7 G-A. The round-2 requirements are `docs/audit/fix-EX-A-round2-required.md`.
The diff against the merge-base touches:
- `src/tbot/risk/exits.py` (+690/-2)
- `tests/test_exits.py` (+33: two existing tests extended)
- `tests/test_exits_v2_trail.py` (18 tests), `tests/test_exits_v2_trend.py` (10 tests) and `tests/test_exits_v2_switch_off.py` (6 tests)

The round-1 verifier's notes that stood at this path are kept, unchanged, in the appendix at the end.

## VERDICT: NOT SAFE TO MERGE. 2 blocking findings are open.

All seven round-2 items (B1, B2, m1 to m5) are implemented, and each one is mutation-proven. The tests are all genuine: 40 mutants, and every
named test fails when its defect is put back. The random-input equivalence of `should_exit` holds, with 0 mismatches on 60,000 inputs.
Two new defects came in with the round-2 fixes:

- **N1 (Requirement Zero).** The m4 fix computes the TREND fee default in an `ExitRules` `default_factory`. That call latches the
  process-wide commission at **import time**. With every switch off, a `.env` commission is now silently ignored: the model priced $0.00 instead of
  $0.65 a contract. A NaN commission now stops `import tbot.app` outright. On the base commit the same NaN boots.
- **N2 (design §3.2/§3.3, pre-registered for G-R).** The B2 fix records the Donchian level at the **first** edge since entry. After the
  first recovery, TR-DON is blind for the rest of the position. A later breakdown in which every bar is a fresh 10-bar low reads
  `fired=False`. The round-1 code fired on this input, so round 2 regressed it.

| check | result |
|---|---|
| `ruff check src tests scripts` | **clean** ("All checks passed!") |
| full suite (`--junitxml`, `-p no:randomly -p no:cacheprovider`, worktree) | **6000 tests, 0 failures, 0 errors, 10 skipped** (398 s). 34 are in `tests/test_exits_v2_*`. Counted from the testcase elements, not from the summary line |
| mutation proof | **40 mutants. 36 of 36 new or extended tests fail on their defect. 0 decorative.** Baseline was green before, and green after the restore (sha1 of the restored copy = the worktree file) |
| switch-off equivalence (`should_exit`) | base `0137184` against head `e6f0e50`, **60,000 random inputs**: old-caller calls **0 mismatches**; every v2 argument supplied with the switches off **0 mismatches**; switches on, **0 new exceptions** |
| switch-off equivalence (whole process) | **FAILS**, see N1: an `ExitRules()` construction side effect that the should_exit equivalence cannot see |
| call path from `tbot.app:main` | no caller passes any v2 argument; no new function has a caller; no Webull, TradeClient, place, cancel or replace reference was added |
| ledger replay on a copy | **ok**: `rebuild_portfolio` cash $934.5101, 0 open; `build()` ok, dry_run, `trailing_enabled=False`, `trend_mode=off`. Live `/api/account` cash 934.5100552, `/api/positions` `[]`: matches to the cent. Copy deleted |

## 1. Lint and suite (run, not read)

- `.venv/bin/python -m ruff check src tests scripts` printed `All checks passed!` (exit 0).
- The full suite ran from the worktree with `-q -p no:randomly -p no:cacheprovider --junitxml=<unique scratch dir>/full.xml`, and exited 0.
  The junit root reads tests=6000, failures=0, errors=0, skipped=10. Counting the testcase elements independently gives 6000, with no failure or error nodes.
  34 testcases have a `test_exits_v2_` classname.
- Several other agents' suites were running at the same time, and bot_guard paused my mutation run (STAT=T) for several minutes. I waited
  and did not resume it. No timing-bound test failed.

## 2. Mutation proof

Method: a scratch copy of `src` and `tests` (the path is free of ':', because PYTHONPATH splits on ':'). Each defect is written into the copy's `exits.py`, only the named
tests are run, each test's junit result is recorded, and the file is restored. The 36 named tests were green before and green after the run. The restored file's sha1
equals the worktree's.

| mutant (defect reinstated) | named test(s) | result |
|---|---|---|
| M01 drop `sqrt(h)` | test_the_design_worked_example_matches | FAIL |
| M02 remove the 30 s quote-age gate (trail_distance) | test_a_trailing_stop_was_lowered_on_a_stale_quote | FAIL |
| **M03 B1: HWM ignores both quote ages** | test_a_trail_ratcheted_on_a_phantom_high_from_a_delayed_book, test_two_identical_stale_prints_moved_the_high_water_mark | FAIL, FAIL |
| M04 HWM checks only the *current* reading's age | test_a_trail_ratcheted_on_a_phantom_high_from_a_delayed_book | FAIL |
| M05 an unsupplied age is treated as fresh | test_two_identical_stale_prints_moved_the_high_water_mark | FAIL |
| **M06 m5: naive stamps accepted** | test_a_naive_stamp_moved_the_high_water_mark | FAIL |
| M07 HWM = current reading (no lesser-of-two) | test_a_one_cycle_bid_flash_pulled_the_stop_up | FAIL |
| M08 a single reading trusted when previous is None | test_a_one_cycle_bid_flash_pulled_the_stop_up | FAIL |
| M09 drop the 2×spread floor | test_the_trail_sat_inside_the_spread | FAIL |
| M10 drop the 30-sample floor | test_a_trail_was_sized_on_a_volatility_from_eleven_bars | FAIL |
| M11 delta None → 0 | test_an_unknown_delta_became_a_zero_width_trail | FAIL |
| M12 / M13 one_sided ignored / None treated as two-sided | test_a_trail_ratcheted_from_a_one_sided_quote | FAIL / FAIL |
| M14 drop the spread-fraction freeze | test_a_trail_was_sized_on_a_spread_above_the_freeze_threshold, test_a_wide_spread_did_not_freeze…_against_the_high | FAIL, FAIL |
| **M15 m3: spread fraction taken against the HWM** | test_a_wide_spread_did_not_freeze_the_trail_because_it_was_measured_against_the_high | FAIL |
| M16 drop the breakeven activation | test_a_trail_armed_before_it_could_lock_in_breakeven | FAIL |
| **M17 m2: round-1 `fire_price <= trail_stop`** | test_a_desired_stop_above_the_bid_was_sent_instead_of_exiting | FAIL |
| M18 m2: strict `>` at the one-tick boundary | same | FAIL |
| M19 m2: raw float compare (`2.35-0.01 != 2.34`) | same | FAIL |
| M20 TRAIL never fires | test_a_desired_stop…, test_a_stale_trail_quote…, test_every_exit_reason_can_actually_fire, test_every_exit_reason_still_fires_with_a_sellable_price_supplied | FAIL ×4 |
| M21 TRAIL fires up to 1.00 above its stop | test_trail_never_fires_above_its_stop | FAIL |
| M22 `trailing_enabled` ignored | test_trail_only_fires_when_the_switch_is_on, test_a_trail_stop_supplied_with_the_switch_off_changed_nothing | FAIL, FAIL |
| M23 TRAIL checked before STOP | test_stop_still_takes_precedence_over_trail_when_both_could_fire | FAIL |
| M24 a freshness parameter gates TRAIL firing | test_a_stale_trail_quote_stopped_the_trail_exit_from_firing | FAIL |
| M25 bar-closed (T+60 s) check dropped | test_a_trend_exit_fired_on_a_bar_that_had_not_closed | FAIL |
| M26 TREND fires regardless of profit | test_a_trend_exit_sold_a_losing_position_as_a_loss_cut, test_a_trend_exit_fired_on_a_gross_profit…fees | FAIL, FAIL |
| M27 breakeven counts as profit | test_a_trend_exit_sold_a_losing_position_as_a_loss_cut | FAIL |
| M28 gross rather than net / M29 a supplied `exit_fees` ignored | test_a_trend_exit_fired_on_a_gross_profit_that_was_a_net_loss_after_fees | FAIL / FAIL |
| **M30 m4: default fee = 46.0** | test_the_trend_profit_check_counted_the_spread_twice | FAIL |
| M31 Donchian reads pre-entry bars / M32 should_exit drops `bar_ts >= opened_at` | test_a_cross_before_the_entry_was_read_as_a_new_trend_signal | FAIL / FAIL |
| M33 call/put sides swapped | test_donchian_call_fires…, test_donchian_put_uses_the_opposite_edge | FAIL, FAIL |
| **M34 B2: the verdict only when the newest bar is itself a new N-bar low (round-1 code)** | test_the_trend_exit_withdrew_while_the_close_was_still_below_the_level | FAIL |
| M35 verdict latched (recovery ignored) | test_trend_withdraws_once_the_state_recovers | FAIL |
| M36 shadow mode acts | test_shadow_mode_never_fires_the_exit | FAIL |
| **M37 m1: `trend_mode` ignored entirely** | test_shadow_mode_never_fires_the_exit, **test_a_trend_verdict_supplied_with_the_mode_off_changed_nothing** | FAIL, **FAIL** (no longer decorative) |
| M38 TREND never fires | both `test_exits.py` extended tests, test_a_trend_verdict_supplied_with_the_mode_off_changed_nothing | FAIL ×3 |
| M39 switch defaults flipped on | test_the_switches_default_off | FAIL |
| M40 a v2 branch above TARGET with no switch | the three `test_an_old_caller_*` tests | FAIL ×3 |

**Genuine: 36 (34 new plus the 2 extended). Decorative: 0.** No test exists for N1 or N2 (see below). Those are gaps, not
decorations.

## 3. Design conformance and switch-off

### Round-2 required items

| item | status | evidence |
|---|---|---|
| B1: each HWM reading carries its age; two identical stale prints never move it | **done** | `update_high_water_mark(previous_quote_age_s, current_quote_age_s)`; unknown counts as stale; M03-M05 |
| B2: TR-DON persists while the close stays beyond the level | **done as worded, but see N2** | M34 |
| m1: decorative mode-off test | **done** | M37 now fails it |
| m2: §1.3 marketable stop exits (`stop >= bid - 1 tick`) | **done** in should_exit, compared in integer cents | M17-M19; sweep at bid 2.35: stop 2.33 HOLD, 2.34/2.35/2.36 TRAIL |
| m3: spread freeze against the mid; docstring corrected | **done** | M15 |
| m4: fee from fees.py; parameter kept | **done, but introduces N1** | M30; default = $0.0608/contract today |
| m5: naive stamp → documented `ValueError` | **done** (docstring says ValueError) | M06 |

### Switch-off, `should_exit` level

Base `exits.py` (from `0137184`) and head (`e6f0e50`) were loaded side by side and run on 60,000 random inputs. The inputs cover ET and UTC stamps over
60 days (weekends and holidays included), expiries from −2 to +20 days, None/NaN/0/negative/inf marks and bids, NaN/None theta, bad entry prices, four
OCC forms, and random base `ExitRules` fields.
- A. As an old caller: **0 mismatches** in reason, detail or urgency.
- B. The same input with `trail_stop`, `trend_verdict`, `qty` and `exit_fees` supplied, switches off: **0 mismatches**.
- C. Switches ON: **0 exceptions** where base returned. The reasons were spread across all of them (trail 2,817, trend 6,609).

(A first 2,000-input smoke run read the head file while the mutation harness was rewriting it, so it was discarded. The
reported run loads a pristine copy whose sha1 equals the worktree file's.)

### BLOCKING

**N1. The m4 default fee reads config and latches the commission at import time. The switch-off behaviour of the whole process changed.**
`trend_exit_fees_assumed: float = field(default_factory=_default_trend_exit_fee)` calls
`tbot.broker.fees.schedule_for(dt.date.today())`, which calls `commission_per_contract()`. On first use that calls `load_config()` on `os.environ`
and **sets the module-global commission**. `ExitRules()` is built at import time: `tbot/compute/watchlist.py:153`,
`horizon_hours: float = ExitRules().max_hold_hours`, is a class-attribute default. So `import tbot.app` now latches the commission
**before** `build()` calls `load_dotenv()` (app.py:4339).

Measured with scratch probes: same src, only `exits.py` differs, host env without the key, and a scratch cwd whose `.env` has
`TBOT_COMMISSION_PER_CONTRACT=0.65`:

| | base 0137184 | head e6f0e50 |
|---|---|---|
| commission latched before load_dotenv | None | **0.0** |
| commission the fee model prices at after load_dotenv | 0.65 | **0.0** |
| `round_trip_fees(1, 1, $1.00)` | $1.4204 | **$0.1204** |
| `TBOT_COMMISSION_PER_CONTRACT=nan`: `import tbot.app` | OK (refused later, where priced, as designed) | **ValueError at import: the bot cannot start** |
| same: `should_exit(rules=None)` | HOLD | **ValueError** |

This is the documented bug class in app.py:4330-4338: a `.env` TBOT_* key never reached the configuration. It also breaks the contract of
`test_a_nan_commission_fell_back_to_free_trading` ("never raises at boot"). The cost gate, the simulator and fee booking would all price a `.env`
commission at zero. **It does not affect the live bot today**: a key-only grep finds no `TBOT_COMMISSION_PER_CONTRACT` in `.env` or in the
`ai.wybe.tbot` plist, so both builds price at the 0.0 default. It is still a switch-off behaviour change, which Requirement Zero forbids. The suite and the
should_exit equivalence cannot see it: it is a side effect of construction, and `conftest.py` resets `_commission_per_contract` for each test.
Fix: keep no config read in a dataclass default. Make the field `float | None = None` and resolve the fee lazily, only
inside the TREND branch (`trend_mode == "act"` and `exit_fees is None`). If fee resolution raises, treat that as unknown and withhold TREND.
Suggested tests: `test_importing_the_exit_rules_latched_the_commission_before_dotenv` and
`test_a_nan_commission_stopped_the_bot_from_importing`.

**N2. TR-DON goes blind after its first recovery (§3.2/§3.3), and round 2 regressed a case round 1 handled.**
`donchian_trend_verdict` walks forward from entry and `break`s at the **first** edge. Every later bar is judged against that one level.
Measured (call, N=10):
- 11 bars flat at 400, then an edge at 399, which recovers to 401;
- a rally to 475;
- a breakdown 470 → 445, in which **every bar is a fresh 10-bar low** (the newest is 445, and the 10-bar low before it is 450).

The verdict is `fired=False`, "adverse edge at 400.0000 … recovered". Both §3.3 conditions hold on the newest bar: an adverse edge
since entry (the newest bar is itself one), and the adverse state still holds. Round-1 code returned `fired=True` here.
The cause is the round-2 instruction's wording ("record the Donchian level at the first adverse edge"), implemented literally.
This is the pre-registered rule G-R is about to measure and may only reject (§5). A rule that is blind after its first wobble is not TR-DON, and its
replay numbers would be about something else. Fix: use the **most recent** edge since entry, meaning the latest bar whose close broke its own
N-bar window, and fire while the newest close stays beyond that level. That keeps the B2 test green and fires in the case above.
Suggested test: `test_an_early_wobble_blinded_the_trend_exit_for_the_rest_of_the_position`.

### Non-blocking (recorded so G-C does not lose them)

- **n1. The TREND profit check falls back to the mid.** With `sellable=None`, `fire_price = mark`. Measured: entry 2.00, mid 2.10, bid unknown gives
  **TREND**, "+5% gross on the mark". §3.3 point 3 says sellable. Unknown is not zero, and an optional profit-only exit should withhold
  rather than price the sale at a mid nobody is bidding. The engine passes `sellable_mark(...)`, which is None when the quote is missing.
- **n2. `_default_trend_exit_fee` uses `dt.date.today()`**, the host date. The host is **CDT**, not Eastern (CLAUDE.md §1). The effect is
  negligible, since schedule rows change rarely, but it breaks the rule. N1's fix should take the trade date from the caller.
- **n3. A naive `TrendVerdict.bar_ts`** raises `TypeError` inside `should_exit` in act mode. With the switch off the check short-circuits first, so
  there is no raise. G-C must guard it, or G-A should refuse naive stamps in `TrendVerdict`.
- **n4. `update_high_water_mark` accepts out-of-order readings** because it takes the gap with `abs()`. A current reading 60 s *before* previous raised the HWM
  (2.0 → 2.5 on two fresh prints). Low impact.
- **n5. Carried from round 1, still G-C's:** the §2.4 minimum step and 120 s spacing; the `missed_bars ≥ 2`, WORKING and budget freezes; and m6 (no
  TR-DON verdict for the first N+1 minutes, which is conservative).

## 4. Call path and credential isolation

- `tbot.app:main` → `build` (app.py:4312) → `Engine`. `Engine.exit_rules` has `default_factory=ExitRules` (engine.py:583), which is a
  production construction and so reaches N1. `should_exit` is called at engine.py:2303, research/lab.py:2254 and
  research/intraday_exit_replay.py:571, and **none passes** `trail_stop`, `trend_verdict`, `qty` or `exit_fees`. `trail_distance`,
  `desired_stop`, `update_high_water_mark`, `donchian_trend_verdict`, `TrendVerdict`, `ExitReason.TRAIL/TREND`, `trailing_enabled`
  and `trend_mode` have **no caller** in `src/` or `scripts/`. That is expected under §7 (G-C wires them), and by CLAUDE.md it is not yet a feature.
- The only imports added are lazy: `tbot.broker.fees.schedule_for`, which is pure and whose only import is `tbot.config`, and `tbot.compute.repricer.round_to_tick`.
  The diff adds no broker adapter, no Webull or TradeClient reference, and no place, cancel, amend or preview. `tbot/data/webull_quotes.py` mentions TradeClient only
  in docstrings. The Webull DATA credential path is untouched, and **no path from Webull DATA credentials to an order call** is introduced.
- No code iterates `ExitReason`, so the two new members change no enumeration outside tests.

## 5. Ledger replay (live ledger opened `mode=ro`, copied with the sqlite backup API into `<worktree>/.verify_ledger_copy`)

- The host environment has no `TBOT_*` or `WEBULL_*` names (asserted), and the copy dir has no `.env`. `load_config(env)` pointed `sqlite_path` into
  the copy before anything opened it. `exits.__file__` was asserted to be the worktree's.
- **Disclosure:** the first copy was consumed by a bug in my own harness. I opened the copy without `row_factory=sqlite3.Row`, so
  `load_fills` raised. That copy was deleted, and **a second `mode=ro` copy** was taken for the reported run. The live file was read twice, never
  written.
- Copy: 159,571,968 bytes. `rebuild_portfolio(conn, 1000.0)` gave cash **$934.5101** and 0 open (the app's log: "replayed 50 fills … 0 open").
- `build({"TBOT_DATA_DIR": copy, "TBOT_DRY_RUN": "1"})` succeeded: dry_run True, cash $934.5101, engine `trailing_enabled=False`,
  `trend_mode=off`. Boot printed three cross-venue simulator fills refused and "DESK HALTED AT BOOT" (no venue armed in a replay). Round 1 saw the same;
  that behaviour predates this diff.
- Live read-only `/api/account` shows cash 934.5100552, and `/api/positions` returns `[]`: **matches to the cent. REPLAY OK. Copy deleted.**

## 6. Housekeeping

- Nothing was committed, merged, rebased or pushed. The live bot, `.env` and the plists were not touched. The `.env` and plist were read only by a grep for one key's
  name. Access to the bot was read-only GETs. No paused process was resumed.
- All mutation work happened in a scratch copy, never in the worktree. The worktree's generated `__pycache__` and `.ruff_cache` were removed.
  My scratch directory `scratchpad/exa-r2-verify/` is deleted.

---

# Appendix: round-1 verifier notes (commit `7304ddb`), kept unchanged

# EX-A (G-A rules) — independent verification

Verifier, 2026-09-24 evening. Commit under test: `7304ddb` (on top of `8c89d52`), merge-base with `base_tsla` = `bea9100`.
Design: `docs/audit/DESIGN-exits-v2.md` §2, §3, §7 G-A, D1-D5.
Diff vs merge-base: `src/tbot/risk/exits.py` (+539/-2), `tests/test_exits.py` (+33, two existing tests extended),
new `tests/test_exits_v2_trail.py` (15 tests), `tests/test_exits_v2_trend.py` (8), `tests/test_exits_v2_switch_off.py` (6).
(`git diff base_tsla..7304ddb` also shows controlled-replay deletions: that is `base_tsla` having moved on with CR-2a/CR-3, not this branch.)

Note on location: the harness refused a write to the shared checkout's `docs/audit/` from this isolated
worktree, so these notes are in the worktree's `docs/audit/fix-EX-A-verify.md`, untracked and not committed.

## VERDICT: NOT SAFE TO MERGE — 2 blocking findings open

Merging would **not** degrade the running app (Requirement Zero is proven below, including 60,000 randomized
cases with zero differences). It is marked not safe because two rules do not match their design section, and
these pure functions are the "one copy" (§2.6) that G-R and G-C are about to build on. One of them has a test
whose name claims the exact guard that is missing.

| check | result |
|---|---|
| ruff check src tests scripts | clean ("All checks passed!") |
| full suite (`--junitxml`, `-p no:randomly`) | **5947 tests, 0 failures, 0 errors, 10 skipped** (379.7 s). 29 of them are `tests/test_exits_v2_*` |
| mutation testing | 33 mutants. 28 of the 29 new test functions fail when their defect is put back. **1 is decorative.** The 2 extended tests in `test_exits.py` also fail |
| switch OFF gives the same behaviour | proven: old vs new `should_exit` on 60,000 random inputs, with and without v2 arguments passed → **0 mismatches** |
| call path from `tbot.app:main` | nothing calls any new function. Every existing `should_exit` caller passes no v2 argument. No broker or Webull import was added |
| ledger replay on a copy | **ok**: rebuild_portfolio cash $934.51, 0 open. build() ok, dry_run, `trailing_enabled=False`, `trend_mode=off`. The live `/api/account` also shows cash 934.51, 0 positions, to the cent. Copy deleted |

## 1. Lint and suite (run, not read)

- `.venv/bin/python -m ruff check src tests scripts` gave `All checks passed!`
- `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=…` was run from the worktree.
  The junit root gives tests=5947, failures=0, errors=0, skipped=10. The testcase elements were counted independently: 5947, with no failure or error nodes.
- I confirmed that pytest's `pythonpath=["src"]` loads the worktree `src`. The venv's editable install points at the main checkout. `exits.__file__` was
  checked in the replay and the probes, and the mutation run fails when the copy is mutated.

## 2. Mutation proof (defect reinstated in a scratch copy of src+tests, named test run, file restored; baseline green after)

| mutant (defect reinstated) | named test(s) | result |
|---|---|---|
| drop `sqrt(h)` | test_the_design_worked_example_matches | FAIL (genuine) |
| remove the 30 s quote-age gate | test_a_trailing_stop_was_lowered_on_a_stale_quote | FAIL |
| HWM = current reading (no pairing) | test_a_trail_ratcheted_on_a_phantom_high_from_a_delayed_book, test_a_one_cycle_bid_flash_pulled_the_stop_up | FAIL, FAIL |
| trust a single reading when `previous is None` | test_a_one_cycle_bid_flash_pulled_the_stop_up | FAIL |
| drop the 2×spread floor | test_the_trail_sat_inside_the_spread | FAIL |
| drop the 30-sample floor | test_a_trail_was_sized_on_a_volatility_from_eleven_bars | FAIL |
| delta None → 0 | test_an_unknown_delta_became_a_zero_width_trail | FAIL |
| ignore one_sided / treat None as two-sided | test_a_trail_ratcheted_from_a_one_sided_quote | FAIL / FAIL |
| drop the spread-fraction freeze | test_a_trail_was_sized_on_a_spread_above_the_freeze_threshold | FAIL |
| drop the breakeven activation | test_a_trail_armed_before_it_could_lock_in_breakeven | FAIL |
| TRAIL never fires | test_a_desired_stop_above_the_bid_was_sent_instead_of_exiting, test_a_stale_trail_quote_stopped_the_trail_exit_from_firing, test_every_exit_reason_can_actually_fire, test_every_exit_reason_still_fires_with_a_sellable_price_supplied | FAIL ×4 |
| TRAIL fires with `<` instead of `<=` | test_a_desired_stop_above_the_bid…, test_every_exit_reason_still_fires_with_a_sellable_price_supplied | **PASS ×2** (boundary unguarded, m2) |
| TRAIL fires 1.00 above its stop | test_trail_never_fires_above_its_stop | FAIL |
| ignore `trailing_enabled` | test_trail_only_fires_when_the_switch_is_on, test_a_trail_stop_supplied_with_the_switch_off_changed_nothing | FAIL, FAIL |
| TRAIL checked before STOP | test_stop_still_takes_precedence_over_trail_when_both_could_fire | FAIL |
| freshness parameter gating TRAIL firing | test_a_stale_trail_quote_stopped_the_trail_exit_from_firing | FAIL |
| drop the bar-closed (T+60 s) check | test_a_trend_exit_fired_on_a_bar_that_had_not_closed | FAIL |
| TREND fires regardless of profit | test_a_trend_exit_sold_a_losing_position_as_a_loss_cut | FAIL |
| gross not net / missing fee = 0 / fee not × qty / supplied fee ignored | test_a_trend_exit_fired_on_a_gross_profit_that_was_a_net_loss_after_fees | FAIL ×4 |
| Donchian uses pre-entry bars / should_exit drops `bar_ts >= opened_at` | test_a_cross_before_the_entry_was_read_as_a_new_trend_signal | FAIL / FAIL |
| call/put sides swapped | test_donchian_call_fires…, test_donchian_put_uses_the_opposite_edge | FAIL, FAIL |
| verdict latched (any edge since entry) | test_trend_withdraws_once_the_state_recovers | FAIL |
| shadow mode acts | test_shadow_mode_never_fires_the_exit | FAIL |
| ignore `trend_mode` entirely | test_shadow_mode_never_fires_the_exit / **test_a_trend_verdict_supplied_with_the_mode_off_changed_nothing** | FAIL / **PASS: decorative** |
| TREND never fires | the two extended `test_exits.py` tests | FAIL, FAIL |
| `trailing_enabled` default True / `trend_mode` default "act" | test_the_switches_default_off | FAIL |
| a v2 branch inserted above TARGET with no switch | test_an_old_caller_still_gets_target / _stop / _with_no_v2_arguments_still_gets_a_hold | FAIL ×3 |

**Decorative (1):** `test_a_trend_verdict_supplied_with_the_mode_off_changed_nothing`. Its verdict has
`bar_ts = NOW − 2 min` while `opened_at = NOW`, so the `bar_ts >= opened_at` guard blocks TREND before the
mode gate is ever reached. Removing the `trend_mode == "act"` check leaves the test green. Fix: set
`opened_at` before `bar_ts` (e.g. `NOW − 10 min`) and keep the position fee-net profitable, so that the mode gate
is the only thing withholding TREND.

## 3. Design conformance, and the switch-off proof

**Switch off.** `ExitRules()` defaults `trailing_enabled=False` and `trend_mode="off"`. The new `should_exit` parameters are
keyword-only with neutral defaults. An old-vs-new comparison (the `bea9100` exits.py loaded beside the new
one) was run on 60,000 random inputs: dates, expiries including expired, NaN/0/negative marks and bids, theta,
trend, occ. Each input was also run a third time with `trail_stop`, `trend_verdict`, `qty` and `exit_fees` supplied. **0
mismatches** in reason, detail or urgency, and no new exception anywhere. With the switches off, TRAIL and
TREND are unreachable. The precedence is STOP → TRAIL → TREND → THETA → TIME, as §3.4 requires.

### BLOCKING

**B1. The "phantom high from a delayed book" is not guarded (§2.3 "the lesser of the last two *fresh* sellables").**
`update_high_water_mark` takes no freshness input. A delayed book (900 s Cboe, F1) repeats the same stale
print every cycle, so two readings 60 s apart agree, and the high-water mark (HWM) takes the phantom value. Measured:
`previous=(t0, 3.50), current=(t0+60s, 3.50)` gives HWM **3.50**. Later, on the first *fresh* quote, `trail_distance`
unfreezes and `desired_stop(hwm=3.50, entry=2.00)` gives **2.95**. That is above a real bid of about $2.40, so
the in-process TRAIL sells at once: a sale caused by a phantom high. `trail_distance`'s quote-age gate does not help, because it
freezes only *sizing*. The polluted HWM survives the freeze and is used as soon as the gate opens.
The docstring says a phantom high "printed by a delayed book is discounted". The test named after this
mistake (`test_a_trail_ratcheted_on_a_phantom_high_from_a_delayed_book`) feeds a *single* flash only, so
it certifies a guard the code does not have. Fix: give `update_high_water_mark` the quote age of each reading, or require
both readings to be fresh against `trail_max_quote_age_s` and refuse otherwise. Add a test in which two identical stale
readings do not move the HWM.
Severity today: no money path, because nothing calls it and the switch is off. It becomes one the moment G-C wires it as documented.

**B2. The TR-DON verdict does not persist the way §3.3 points 1-2 specify.** The design has two conditions: an adverse **edge on a
closed bar since `opened_at`**, and the adverse **state** still holding on the newest bar ("the close is still below the
Donchian level … An unfilled trend exit therefore persists, and it withdraws when the trend recovers").
`donchian_trend_verdict` fires only when the *newest* bar is itself a new N-bar low. Measured: flat at 400
for 12 bars, then an edge at 390 fires. The next bar at 391, still 9 below the Donchian level, returns
`fired=False` ("no adverse edge on the newest closed bar"). An unfilled trend exit is therefore withdrawn after one bar
while the trend has not recovered. This is the pre-registered rule that G-R's replay is to measure, and
the replay "may only reject" it (§3.2, §5). Measuring a different rule than the one registered defeats that
step. `test_trend_withdraws_once_the_state_recovers` checks only a +50 recovery, so it cannot tell the two
semantics apart. Fix: record the Donchian level at the first edge since entry, and fire while the newest close stays beyond it.
Add a test for the next bar that is past the level but not a new low.
Severity today: no money path (shadow and off by default, no caller). It is a pre-registration defect for G-R.

### Minor (not blocking)

- **m1. Decorative test.** See §2.
- **m2. §1.3 "desired stop ≥ bid − 1 tick → exit, never send" is not implemented or tested in G-A.** `should_exit` fires
  only at `bid ≤ stop`. Measured: stop 2.34 against bid 2.35 gives HOLD. The mutation `<=`→`<` survives both TRAIL tests.
  G-C must either implement the marketable-stop rule or G-A must take the bid. The test that carries this name tests
  something else.
- **m3. The spread freeze is measured against the HWM, not against the mid, and the docstring's "conservative (larger)" claim is backwards.** The HWM is at or
  above the bid, so after a fall a larger denominator makes the fraction smaller. Measured: bid 1.50 / ask 1.62 (7.7% of mid) with HWM 3.00
  is **not** frozen. The practical impact is low (a stop sized off that HWM is far above the bid, so TRAIL fires anyway), but the stated
  rationale is wrong.
- **m4. `trend_exit_fees_assumed = 46.0`** comes from CLAUDE.md §4's $15-46 *bid-ask round-trip* figure, not from exit fees
  (fees.py:278, which the design names). The profit check already uses the bid, so the spread is counted twice. At 1 contract,
  TREND is unreachable before TARGET for any entry below $0.92 (it needs more than +92% at a $0.50 entry). This is conservative, since it only withholds
  an optional exit. G-C must pass real `exit_fees`.
- **m5. Naive datetimes.** `update_high_water_mark` silently accepts two naive stamps, and a naive/aware mix raises
  `TypeError`. CLAUDE.md §1 treats a naive stamp as an error, and "a cycle never raises" means G-C must wrap these calls.
- **m6.** The TR-DON window uses only bars since entry, so there is no verdict for the first N+1 minutes. The design allows the
  window to reach before entry as long as the edge bar is after it. This is conservative.
- **m7. Not in G-A, recorded so it is not lost:** the §2.4 minimum step (`max(2 ticks, 0.25·D)`, 120 s), the `missed_bars ≥ 2`
  freeze, and the WORKING and budget freezes all have to live in G-C.

## 4. Call path and credential isolation

- `tbot.app:main` → `build` (app.py:4312) → `Engine`. `should_exit` is called at engine.py:2303,
  research/lab.py:2254 and research/intraday_exit_replay.py:571. **None of them passes `trail_stop`, `trend_verdict`, `qty` or
  `exit_fees`.** The new names (`trail_distance`, `desired_stop`, `update_high_water_mark`,
  `donchian_trend_verdict`, `TrendVerdict`, `ExitReason.TRAIL/TREND`, `trailing_enabled`, `trend_mode`) have **no
  caller** in `src/`, `scripts/` or `research/`. That is expected under §7's sequence (G-A first, G-C wires). By CLAUDE.md's rule
  it is not yet a feature. G-C must trace it.
- `ExitRules` is not hashed or serialized anywhere that persists (the `StrategySpec.params_hash` asdict is a different
  class), so the new fields change no stored identity.
- exits.py imports only `tbot.config`, `tbot.market_calendar` and a lazy `tbot.compute.repricer.round_to_tick`. The diff
  adds no broker, Webull, TradeClient, place, cancel or replace reference. The Webull DATA path is untouched by this diff,
  and the full suite, including its existing credential-isolation tests, is green.

## 5. Ledger replay (live ledger opened `mode=ro`, copied ONCE via the sqlite backup API)

- No `TBOT_*` or `WEBULL_*` names are set in the host environment. There is no `.env` in the worktree cwd. `load_config` was asserted to point `sqlite_path` into the copy dir
  before anything opened.
- Copy: 158,650,368 bytes. `rebuild_portfolio(conn, 1000.0)` gave cash **$934.51**, 0 open.
- `build({"TBOT_DATA_DIR": copy, "TBOT_DRY_RUN": "1"})` succeeded: dry_run True, cash $934.51, 0 open, engine
  `exit_rules.trailing_enabled=False`, `trend_mode=off`. The pre-existing boot messages (3 cross-venue simulator fills
  refused; "DESK HALTED AT BOOT", because no venue is armed in the replay) are unchanged behaviour, not caused by this diff.
- The live bot's read-only `/api/account` reports cash 934.5100552 and `/api/positions` returns `[]`. That matches to the cent.
- **REPLAY OK.** The copy is deleted (`copy deleted: True`).

## 6. Housekeeping

- Nothing was committed, merged, rebased or pushed. The live bot, `.env` and the plists were not touched. The only access to the bot was read-only GETs.
- The mutation work ran in a scratch copy, never in the worktree. The worktree's generated `__pycache__`/`.ruff_cache` were removed.
- Process note: the scratchpad directory is **shared by several concurrent verifier agents**. My first suite run pointed
  `--junitxml` at `scratchpad/full.xml`, a path another agent (FU-2) was also using. I stopped it before it wrote,
  and reran into a unique subdirectory. Another agent overwrote my first `mutate.py` after my process had already loaded it,
  so my results come from my own harness. Future workflows should give each agent a unique scratch subdirectory.
