# Independent verification: fix group REST3-4 (lab-core survivors 40-50)

Verifier: independent session, did not write the fix. Commit verified:
`c95802ce392f7425f30ed6f6b1296b3a42ac3505` ("Fix REST3-4 round 2: clear
review-REST3-4.json's BLOCKING and decorative-test findings"), a descendant of
`4dbb6f0` ("Fix REST3-4 (lab-core survivors 40-50)"), both on top of merged
base `bea9100` (Merge fix WB-4).

Scope claimed: `docs/audit/BLIND-RUN-REST3.json`, `survivors[40..50]` (0-based
array indices). I recomputed those indices directly from the file rather than
trusting the fix's own framing. They are:

    40 lab-core#0   41 lab-core#1   42 lab-core#3   43 lab-core#4
    44 lab-core#5   45 lab-core#6   46 lab-core#7   47 lab-core#10
    48 lab-core#11  49 lab-core#12  50 lab-core#13

All eleven are in `src/tbot/research/lab.py` (Strategy Lab). File-disjoint
from every other in-flight group: `git diff --stat bea9100 c95802c` touches
only `src/tbot/research/lab.py`, `tests/test_rest3_lab_core.py` (new file),
and `tests/test_an_exit_priced_off_a_stale_bid_rested_above_the_market.py`
(one test rewritten in round 2).

## 1. ruff + full suite (real numbers, not the report's)

    .venv/bin/python -m ruff check src tests scripts
    -> All checks passed!

    .venv/bin/python -m pytest -q -p no:randomly --junitxml=...
    -> <testsuite errors="0" failures="0" skipped="10" tests="5935" .../>

5,935 tests, 0 failures, 0 errors, 10 skipped, exit code 0. This matches the
build commit's own round-2 claim of 5,935/0/0 (that round's report of "2
failures in test_instance_lock.py, load flake, re-run alone all pass" did not
reproduce for me at all -- my run was clean end to end, consistent with it
having been a genuine concurrent-load flake on their machine that night, not a
regression: those two tests aren't touched by this diff and the whole file
passed for me).

## 2. Mutation-proof, every added/changed test, run by hand

For each of the 11 defects I reinstated the exact defect in
`src/tbot/research/lab.py` in place (never touched the test file), ran only
the relevant test(s) with the targeted defect live, confirmed RED, then
reverted with `Edit` back to the original text and confirmed `git diff
--stat` showed nothing (byte-identical restore) before moving to the next.
19 tests in `tests/test_rest3_lab_core.py` plus the rewritten test in
`tests/test_an_exit_priced_off_a_stale_bid_rested_above_the_market.py`.

| defect | mutation reinstated | test(s) | red? |
|---|---|---|---|
| LAB-CORE-0 | removed the `exit_rejected` journal-append block, restored bare `continue` | `test_a_rejected_lab_exit_left_no_journal_row_lab_core_0`, `test_a_rejected_lab_exit_journal_row_is_bucketed_not_per_minute` | both RED |
| LAB-CORE-1 | gated the EXPIRY-settlement branch with `if False and ...` (never taken) | `test_an_expired_unquoted_position_is_never_settled_lab_core_1` RED; companion `test_an_unpriceable_but_not_yet_expired_position_still_only_gets_stuck` stayed GREEN, confirming it is a legitimate non-discriminating companion, not a mislabelled mutation-proof | as claimed |
| LAB-CORE-3 | `"spread": self.exit_spread` -> `"spread": None` in `LabTrade.row()` | `test_replay_understates_friction_when_the_close_row_has_no_spread_lab_core_3` | RED ($5 replayed vs $10 live) |
| LAB-CORE-4 | `spent_today=self._spent_today(book, day)` -> `spent_today=None` | `test_spent_today_sums_todays_premium_not_mark_to_market_exposure_lab_core_4` | RED |
| LAB-CORE-5 | `trades_today=` reverted to the old `len(positions)`-keyed sum | `test_trades_today_counts_entries_not_distinct_contracts_lab_core_5` | RED (1 vs 2) |
| LAB-CORE-6a | `run_cycle`'s `marks` reverted from `view.marks[...].value` to raw `q.mid` | `test_run_cycle_marks_are_view_marks_not_the_raw_mid_lab_core_6` | RED |
| LAB-CORE-6b | removed `book.broker.corrected_marks = book.corrected_marks` in `LabBook.build` | `test_lab_exits_trigger_on_the_corrected_mark_not_the_raw_mid_lab_core_6`, `test_lab_simulated_broker_fills_no_better_than_the_corrected_mark_lab_core_6` | both RED |
| LAB-CORE-6c | removed `sellable=` at the `exit_limit` exit call site | `test_lab_exits_trigger_on_the_corrected_mark_not_the_raw_mid_lab_core_6` RED (fires on trigger but not the corrected stop). Separately confirmed the round-2 fix on the OTHER test this call site touches: reinstating `unfilled=1` there (the concession the desk uses but the lab never should) fails `test_the_strategy_lab_prices_its_exits_without_a_concession` in the PRIORM file exactly as the round-2 commit message claims; removing `sellable=` alone correctly leaves that test green (orthogonal property) | as claimed |
| LAB-CORE-7 | `metrics()`, `cleared_live_bar()`, `daily_returns()` each reverted from `taken_while_healthy()` to raw `self.trades`/`book.trades` (three separate edits, three separate reverts) | `test_metrics_excludes_trades_taken_while_degraded_lab_core_7` (5 vs 3), `test_cleared_live_bar_excludes_trades_taken_while_degraded_lab_core_7` (['H','D'] vs ['H']), `test_daily_returns_excludes_trades_taken_while_degraded_lab_core_7` (-9974.0 vs 25.0) | all three RED |
| LAB-CORE-10 | stuck-row key reverted to per-minute (`{at:%Y%m%dT%H%M}`) instead of `_example_key(at)` bucket | `test_a_stuck_position_writes_one_journal_row_a_bucket_not_a_minute_lab_core_10` | RED (3 rows vs 1) |
| LAB-CORE-11 | `trend=self.spot_trail.trend(at)` -> `trend=self.spot_trail.trend(at) and None` (the audit's own documented mutation) | `test_the_lab_hands_should_exit_the_real_trend_not_none_lab_core_11` | RED (position sold on the stopwatch instead of held) |
| LAB-CORE-12 | `_budget_for`'s last line `return max(float(cap), min(derived, float(desk_budget)))` -> `return min(derived, float(desk_budget))` (the audit's own documented mutation) | `test_budget_for_floors_at_the_per_contract_cap_even_under_a_lower_desk_budget_lab_core_12` | RED (500.0 vs 1000.0) |
| LAB-CORE-13 | `trial_key` reverted to reading `BookSpec.__dataclass_fields__[name].default` directly, bypassing `_IDENTITY_PINNED_DEFAULTS` | `test_trial_key_does_not_move_when_a_pinned_default_moves_lab_core_13` | RED (key unchanged when `BOOK_CAPITAL`'s field default is bumped) |

Every one of the 11 defects has a genuinely mutation-proving test: red on the
documented defect, green on restore. **Zero decorative tests found** among
those I could mutate in place. `test_an_unpriceable_but_not_yet_expired_...`
is explicitly a companion/negative-space test, not a claimed mutation-proof --
I verified it does NOT discriminate LAB-CORE-1 (stays green under that defect)
and does discriminate the different mistake it actually guards (settling on
ANY missing quote, not only an expired one) -- confirming the round-2 report's
own characterization rather than disproving it.

After every mutation cycle I confirmed `git diff --stat src/tbot/research/lab.py`
was empty before moving to the next defect, and the file is byte-identical to
the commit under test at the end of this pass (`git status --porcelain`
clean).

## 3. Call path trace, `tbot.app:main` -> the fixed code

    tbot.app:main (argv parsing, CLI)
      -> tbot.app.build(env=None, broker=None, quotes_source=None, read_only=False)   [src/tbot/app.py:4312]
           -> StrategyLab.build(config, journal_path=..., registry=trials, chart_cap=...)   [app.py:5398]
                -> StrategyLab.replay()   [lab.py:2146, called once at boot]
                     -> per-row try/except: LAB-CORE-3's `row.get("spread")` /
                        `exit_spread=row.get("spread")` in `_trade_from_row` read
                        with `.get`, never raises on an old row missing the key.
           -> Application(..., lab=lab, ...)
      -> Application.tick / run cycle loop
           -> try: self._run_lab(at)  except Exception: log.exception(...)   [app.py:1207-1210]
                -> Application._run_lab(now)   [app.py:1487]
                     -> self.lab.run_cycle(view, now=now,
                                            capability_level=self.engine.ladder.level)   [app.py:1543]
                          -> StrategyLab.run_cycle   [lab.py:2260]
                               marks = {sym: m.value for sym, m in view.marks.items()}   [LAB-CORE-6]
                               book._view = view   [LAB-CORE-6 wiring]
                               -> StrategyLab._run_exits(...)   [LAB-CORE-0,1,6,10]
                               -> StrategyLab._run_entries(...)
                               -> StrategyLab._account_state(...)   [LAB-CORE-4,5]

Readers, separately reached from `/api/lab` and the leaderboard/readiness
path (not the trading tick): `LabBook.metrics()`, `.cleared_live_bar()`,
`StrategyLab.daily_returns()` [LAB-CORE-7], `BookSpec.trial_key()` (called
once per book inside `StrategyLab.build`, read back by `TrialRegistry`,
disk-persisted at `trials.json`) [LAB-CORE-13].

**The call is live-wired, not orphaned.** `_run_lab` is called unconditionally
every cycle inside the same try/except-wrapped block as every other
non-trading stage (history, observability, refusals) -- consistent with
CLAUDE.md's "a cycle never raises."

**No new `raise` anywhere in the diff.** `grep -F "raise"` over
`git diff bea9100 c95802c -- src/tbot/research/lab.py` returns exactly one
hit, a comment ("a book that raises still has a beat to record"), not code.
I traced every caller of the changed functions (`run_cycle`, `_run_exits`,
`_account_state`, `metrics`, `cleared_live_bar`, `daily_returns`, `trial_key`,
`LabBook.build`) and none is newly capable of raising into `replay()` or
`build()`'s un-guarded boot path -- the exact shape of tonight's near-miss
warning. `replay()` itself remains wrapped in its pre-existing per-row
try/except and was not touched by this diff except for `_trade_from_row`'s
new `.get("spread")` read, which cannot raise on an absent key.

## 4. Live-ledger replay (boot path)

Copied the live ledger with a **read-only source, once**:

    sqlite3 "file:/Users/tejaraognadra/.trading-bot/tbot.sqlite3?mode=ro" \
        ".backup '<scratchpad>/replay_check/tbot_copy.sqlite3'"

(a `.backup` against a `mode=ro` connection, safe against the live WAL, never
opened for write against the real file). Then, against the copy only, with
`TBOT_DATA_DIR` pointed at a fresh empty temp dir and no Webull arming env
vars set (no venue call possible):

    STEP 1: rebuild_portfolio(conn, capital)
      -> ok: cash=934.51 open_positions=0

    STEP 2: tbot.app.build(read_only=True)
      -> ok: engine cash=934.51 open_positions=0 lab_books=24
             broker=StrandedBookBroker

Both steps completed with no exception. `build()` correctly identified that
the ledger's fills are stamped `webull` while no live venue is armed this
process, refused to let a simulator trade a Webull-venue book, and halted the
desk onto `StrandedBookBroker` -- exactly the documented 2026-09-22-incident
guard working as intended, not a defect. `StrategyLab.build()` inside the same
`build()` call replayed its own (empty, fresh-tempdir) journal with 0 rows --
confirms the LAB-CORE fixes' code paths execute cleanly at boot without
touching a single row of real lab history, since I did not copy the live lab
journal (only the sqlite ledger, per the instructions).

The ledger copy (both the temp `.sqlite3` and its `-shm`) and the whole
`replay_check` scratch directory were deleted immediately after this check
(`rm -rf`), confirmed gone. The live ledger at `~/.trading-bot/tbot.sqlite3`
was never opened for write; the process reading it used `mode=ro`.

## 5. Requirement zero -- can a guard here refuse a legitimate trade?

None of the eleven changes touch R-numbered risk rules or an order-submission
gate directly; they touch lab bookkeeping (journal rows, `trades_today`,
`spent_today`, `metrics`, `trial_key`) and the lab's own simulated-exit path.
The one exit-path behavioural change, LAB-CORE-6 (marks corrected, broker
`corrected_marks` wired, `sellable=` passed to `exit_limit`), makes the lab's
simulated fills *worse* (never better) than the recorded book, matching the
desk's own simulator -- confirmed directly by
`test_lab_simulated_broker_fills_no_better_than_the_corrected_mark_lab_core_6`
(mutation-proved above). This tightens the lab toward the desk's own
pessimistic-simulator rule (CLAUDE.md 4); it cannot refuse a live trade since
the lab's broker is the internal simulator, never the venue. LAB-CORE-4/5
(`spent_today`/`trades_today`) feed R16 inside the LAB only (`AccountState`
built in `_account_state`, consumed by `risk/rules.py`'s R16 for lab books),
not the desk's own `Engine._account_state`/`Engine.trades_today` -- those are
untouched by this diff, confirmed by `git diff --stat` showing only `lab.py`
changed.

## Result

- ruff: clean.
- Full suite: 5,935 tests, 0 failures, 0 errors, 10 skipped.
- 11/11 defects have genuine, hand-verified mutation-proving tests (19 tests
  in the new file + 1 rewritten test in the PRIORM file); 0 decorative tests
  found.
- Call path traced live from `tbot.app:main` through `build()`/`_run_lab`/
  `run_cycle` to every changed function; no new `raise` anywhere in the diff.
- Live-ledger replay (`rebuild_portfolio` + `build()`) against a read-only
  copy: **ok**, no exception, correct halt-on-venue-mismatch behavior
  preserved. Copy deleted.

**safe_to_merge = true**
