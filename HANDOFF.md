# HANDOFF: ARMS-WHILE-REFUSED (feature F8), built 24 Nov 2026

Branch `ll/p24-drive-arms-refused`, from `c349e90f`. Brief: `docs/audit/research/drive-arms-record-while-refused-2026-11-24.md`
(ends `confident: yes`). Style: ASD-STE100. Bot-loaded: **yes** (`app.py` and `config.py`; a bot restart loads it).

## 1. What changed

The opening drive's three test arms (`opening_drive_arm_N0`, `_L1`, `_L2`, LEARN-RICH-SHADOW 2) were staged by `_stage_arms`,
which sits below the confidence gate's `return []`. The drive has been refused on every fire since 29 Oct, so the arms recorded
nothing (21 rows, the last on 29 Oct). Now:

1. `_stage_arms_for_refusal(state, *, reading, snapshot, result, config, confidence, asof, view, surface)` (new, `app.py`, next
   to `_stage_confidence_refusal`). It rebuilds the four inputs the way the main path does (`vols`, `budget` from `drive_budget`
   on `affordable_cap` and the float in force, `held`, `cooled`), prices on `snapshot.ingest_ts` (the main path's clock; brief Q2),
   passes `drive_occ` = the contract the what-if row names (or `None` when the what-if staged nothing), and calls `_stage_arms`.
   The whole body is in one `try`; a fault logs one warning and costs only the arms.
2. One call in the refusal branch of `_opening_drive_intents`, right after `_stage_confidence_refusal(...)` and before `return []`.
   `_stage_arms` is still called exactly once in that function (the existing AST pin `select_contract < _stage_arms < drive_funnel` holds).
3. One docstring sentence in `_stage_arms`.
4. `SHADOW_ARMS_ROLLBACK = {"shadow_arms_enabled": False}` in `config.py` (in `__all__` and in `standing_rollback_rows`): brief Q4,
   default yes. A bare `config_sync --apply` no longer deletes the rollback row.

Defaults taken from the brief: Q1 the wrapper also stages when `shadow_confidence_refusal_enabled` is false (then `drive_occ` is `None`);
Q2 `snapshot.ingest_ts`; Q4 yes. Q3 (a CLAUDE.md line about the series gap) is in the draft entry below.

Nothing else moved: `earned_confidence`, DRIVE-LOCK, the tier gate, `opening_drive_earn_back_override`, `result.errors`, the chip, `return []`,
`learning/shadow.py`, `storage/shadow.py`, the schema. No new order site (`broker.submit(` 0 and `OrderIntent(` 4 in `app.py`, as before).
`scripts/validate_requirements.py --dead` exits 0.

## 2. Where the code disagreed with the brief (stop-and-say, said plainly)

The brief section 5 says `tests/test_drive_next_best.py` "must still pass unedited" and lists `app.py` only. Three source pins in
existing tests count readers, callers and the digest of `_opening_drive_intents`, so the wrapper (which calls `held_contracts` and
`drive_budget`, as the brief's design says it must) turned them red. I edited each pin, with its reason in the file, the way every
earlier record-only reader did (the 4th and 5th reader of the held set; the third caller of `drive_budget`):

| file | pin | old | new |
|---|---|---|---|
| `tests/test_drive_next_best.py::test_the_held_set_was_read_from_a_different_book_than_r2s` | readers of `held_contracts` in `app.py` | 5 | 6 (adds `_stage_arms_for_refusal`) |
| `tests/test_friday_mode_capital.py::test_the_live_call_sites_gave_the_drive_no_float` | callers of `drive_budget` | 3 | 4 |
| `tests/test_macd_rsi_wiring.py::test_the_existing_proposers_were_edited_by_the_macd_rsi_build` | sha256 of `_opening_drive_intents` | `a14c65cd...` | `77de7127b51ff0d78f41cb49344d5f5e54a89ee10ed906f9395c6a4362514ee6` |

The AST pin in `tests/test_learn_arms_shadow.py` (line 679 onward) and every other test of that file are unedited and green.
**For the integrator:** the digest depends on the exact text of `_opening_drive_intents`. If another builder also edits that function,
recompute it after the join (`inspect.getsource` then sha256, as the test does). `config.py` is also touched (about 17 lines).

## 3. Files

- `src/tbot/app.py` (wrapper, one call, one docstring sentence): `hunks/app-py-drive-arms.patch` (`git diff c349e90f -- src/tbot/app.py`, regenerated in the fix round, 129 lines;
  `git apply --check` is clean on `c349e90f`; later heads may need the context lines moved).
- `src/tbot/config.py` (`SHADOW_ARMS_ROLLBACK`).
- `src/tbot/research/eod_review.py` (fix round: 3 lines, `strategy_samples` leaves the arm rows out; not bot-loaded): `hunks/eod-review-drive-arms.patch`.
- `tests/test_the_drive_arms_stayed_silent_while_the_confidence_gate_refused.py` (new; 21 tests after the fix round).
- `tests/test_the_daily_review_counted_arm_rows_as_the_drives_practice_trade.py` (new, fix round, 5 tests).
- `tests/test_drive_next_best.py`, `tests/test_friday_mode_capital.py`, `tests/test_macd_rsi_wiring.py` (the three pins), `tests/test_daily_review_money_sample.py` (one assertion, fix round).
- `hunks/app-py-drive-arms.patch`, `hunks/eod-review-drive-arms.patch`, `HANDOFF.md`.

## 4. Tests (names after the mistake) and results

New file, 19 tests at the first build (21 after the fix round: the persistent-fault test runs at two fault points and one test of the log key was added), all pass on the head. Before the build (base code, tests only) 13 of the then 14 failed (the 14th, the one about the
earn-back override, guards the main path and passes at base by design).

1. `test_a_confidence_refused_drive_staged_no_arms` (real proposer; arms staged, rows written by the real recorder, `risk_allowed` False, refused confidence on the row)
2. `test_a_confidence_refused_drive_staged_no_arms_through_the_application` (`Application.run_once`, drive chain)
3. `test_the_arms_were_staged_every_refused_cycle_not_once_per_session_and_direction` (five refused fires, one look; the other direction its own look)
4. `test_a_restart_in_a_refused_session_wrote_the_arms_twice` (a second built application on the same data folder)
5. `test_the_refusal_branch_still_returned_no_intent_after_the_arms_were_staged` (intents, errors, chip equal: arms on, arms off, staging forced to raise)
6. `test_a_fault_while_staging_the_arms_in_the_refusal_branch_raised_out_of_the_proposer` (five fault points)
7. `test_a_malformed_call_raised_out_of_the_refusal_arms_wrapper`
8. `test_the_refusal_branch_arms_were_priced_on_another_clock_than_the_main_path` (every `reprice` inside `arm_picks` carries `snapshot.ingest_ts`; the two clocks are 15 minutes apart in the fixture)
9. `test_a_refused_cycles_arms_differed_from_the_arms_the_main_path_stages` (same contracts and limits as a cycle where the drive acts)
10. `test_the_drive_lock_or_the_tier_gate_moved_when_the_arms_were_staged` (`run_once`, act mode, arms on and off: orders, drive errors, `earned_confidence`, `compute_eligibility`)
11. `test_the_arms_were_staged_twice_when_the_drive_was_allowed_to_act` (earn-back override: `_stage_arms` called once)
12. `test_the_arms_of_a_refused_cycle_lost_the_contract_the_drive_would_have_taken` (`drive_occ`, `confidence`, budget)
13. `test_the_refusal_arms_named_a_contract_the_book_holds_or_the_engine_refuses` (held book, cool-off list, `drive_budget`)
14. `test_the_arms_waited_for_a_switch_that_is_not_theirs` (the arms' switch stops them; the what-if switch does not)
15. `test_the_arms_in_the_refusal_branch_were_a_second_path_to_an_order` (AST: no order names in the wrapper; order-site counts; one `_stage_arms` in the drive; wrapper after the what-if and before `return []`)
16. `test_the_arms_wrapper_read_the_drive_lock_or_the_tier_gate` (AST: no lock, calibration, tier, earn-back names)
17. `test_the_wrapper_lived_inside_the_refusal_branch_and_never_ahead_of_the_gate`
18. `test_an_arm_row_of_a_refused_drive_was_counted_as_the_drives_own_trade` (every row resolved as a win; `graded_by_signal` and `compute_eligibility` of `opening_drive` equal with and without the arms)
19. `test_the_arms_rollback_row_was_deleted_by_the_remedy_the_sync_tool_prints` (`config_sync --apply` keeps `shadow_arms_enabled=False`)

Regression on the head (no `-q`), 149 files: every file that names `_stage_arms`, `shadow_arm`, `ARM_SIGNALS`, `confidence_refus`, the drive, the drive-lock
and earn-back tests, every `*cannot_reach*`, `*boundary*`, `*import*` guard, `test_config*.py`, the desk shadow-bar and what-if tests, and the
pin files above: **2299 passed, 3 skipped, 2 xfailed, 0 failed** (653 s). `ruff check src tests/<touched>`: clean. Not run: the full suite.
Note: an earlier run (before the pins were updated) showed exactly the three pin failures above and nothing else.

## 5. Proof that each named test fails with the defect put back

Harness: scratchpad `drivearms-mut/mutate.py` (copies the file aside, edits the text, runs the new test file, copies the file back;
no `git stash`). Last run on the final head: the worktree was clean afterwards.

| mutant (the defect put back) | tests that failed |
|---|---|
| M1 the call removed (the original mistake) | 15 of 19: 1, 2, 3, 4, 5, 6, 8, 9, 10, 12, 13, 14, 15, 17, 18 (7, 11, 16, 19 test other things) |
| M2 priced on `result.at` | 8 |
| M3 no `try` (a fault escapes) | 6, 7 |
| M4 wrapper before the what-if | 12, 13, 15, 17 |
| M5 the once-per-session key cleared | 3 |
| M6 wrapper reads `earned_confidence` | 16 |
| M7 wrapper names `OrderIntent` | 15 |
| M8 wrapper appends a cycle error | 5 |
| M9 wrapper needs the what-if switch | 12, 14 |
| M10 wrapper also called when the drive acts | 11, 17 |
| M11b both slot guards of the table key removed | 4 |
| M12 `drive_occ` always `None` | 12 |
| M13 budget times 100 | 13 |
| M14 rollback row not kept | 19 |
| M16 confidence passed as 0.0 | 1, 12 |
| M17 `held=None` | 13 |
| M18 `cooled={}` | 13 |

Every one of the 19 tests failed under at least one mutant. Two mutants survive and are equivalent: M11 (only `_claim_arm_slot` returns
True: `record_arm_batch` checks `arm_slot_taken` first, so the second guard holds) and M15 (the wrapper's own `shadow_arms_enabled` check
removed: `_stage_arms` checks the same key, so the wrapper's check is a cheap early exit before the budget is computed).

## 6. Revert order tried on a scratch clone

`git revert --no-commit` of every commit that `git rev-list --no-merges c349e90f..HEAD` lists, newest first (the build commit `63b2154c`, the pin
commit `49e4df7e`, the first hand-off `51b385a5`, the fix-round code commit `db09af1a`, and the fix-round hand-off commit that carries this text). Tried
on a scratch clone of the head that carries this file: clean, no conflict, and the tree equals `c349e90f` afterwards. The commits are not independent
(the fix round edits lines of the build commit; the pins sit on the wrapper): revert them all or none. A row-only rollback needs no revert: set
`shadow_arms_enabled` false and restart. On a join head that has other changes to `_opening_drive_intents`, revert this change first and recompute the digest
of `tests/test_macd_rsi_wiring.py` after the join. The fix round's review change (`eod_review.py`) is not bot-loaded: it needs no restart, and
`git revert --no-commit db09af1a` alone takes it out together with the fault-log change (the hunk files are copies, not part of any revert).

## 6b. Fix round 1 (24 Nov 2026, after `scratchpad/review-F8/REVIEW.md`: MERGE AFTER FIXES, 0 blocking)

- **SHOULD-FIX 1 (finding 1).** The daily review read an arm row as one of the drive's what-if rows: `eod_review.strategy_samples` (via
  `rule_review.window_practice`, `DayPractice.traded`) counted it, so a drive day with only arm rows read "traded (what-if), +$60". Rule 4's
  "no trade: why, then loosen" branch was skipped on that day, a pending loosening step was judged `worked`, and the day's blended figure carried an
  arm's dollars. Fix: `strategy_samples` leaves `ARM_SIGNALS` out (3 lines in `src/tbot/research/eod_review.py`: one import name, one comment, one filter on
  `rows`; it covers the counts, the windows and `excluded_rows`). Only the arms: the rich-lifted row (a different counterfactual, older, in
  `EXPERIMENT_SIGNALS` of the money sample) still counts in the first verdict, as before; the desk's mirror rows too. New file
  `tests/test_the_daily_review_counted_arm_rows_as_the_drives_practice_trade.py` (5 tests, the reviewer's cases A to D; 4 fail without the fix, the
  fifth guards that other signals still count). One older pin moves with its reason: `tests/test_daily_review_money_sample.py::
  test_an_experiment_arm_counted_as_the_drives_trade` pinned "the first verdict counts them: unchanged" at (3, 70.0); it now pins (2, 30.0) (the arm row is out,
  the rich-lifted row is in). The money sample is unchanged. **For the integrator:** three other branches edit `eod_review.py` tonight; the hunk is
  `hunks/eod-review-drive-arms.patch` (21 lines).
- **NOTE 3 (persistent fault).** `_stage_arms` marks a look done only on success, so a fault that repeats logged a warning with a traceback on every refused
  cycle (about 230 a day). New `_log_arms_fault(where, message)` (`app.py`): the first fault per place (`stage_arms`, `stage_arms_for_refusal`) keeps its traceback; later
  ones are one line an hour (`ARMS_FAULT_LOG_EVERY_S` 3600, `time.monotonic`) with the count since the last line and the last error, no traceback. Process memory only. It also
  quiets the main path's own use of `_stage_arms` (the same `except`). Tests: `test_a_persistent_fault_in_the_arms_logged_a_traceback_on_every_refused_cycle`
  (two fault points), `test_one_fault_of_the_arms_hid_another_with_a_different_cause`. `_opening_drive_intents` is not changed: the digest pin is the same.
- **NOTE (figure).** "227 of 249" is gone from the docstring of `_stage_arms_for_refusal` and from the draft entry below; they say 235 refused cycles in session on 23 Nov (the
  review's count on the ledger copy: distinct cycles with the refusal text between 09:30 and 16:00 ET). I did not re-count it.
- NOTES 2, 4, 5, 6, 7 are taken into the draft entry below (section 8).
- Mutants of the fix round (harness `drivearms-mut`): M19 filter removed: 4 review tests fail; M20 log on every fault: 2 fail; M21 first fault without traceback: 2 fail;
  M22 one log key for both places: 1 fails (`test_one_fault_of_the_arms_hid_another_with_a_different_cause`).
- Regression after the fix, no `-q`, 160 files (the 149 of the first batch plus every test file that names `eod_review`, `rule_review`, `window_practice`,
  `strategy_samples`, `trade_book`, `practice_splits`, `promotion_freeze` or the daily-review scripts): 3058 passed, 1 failed, 3 skipped, 2 xfailed. The one failure was
  `test_an_experiment_arm_counted_as_the_drives_trade` (above, fixed; 16 passed in that file). `ruff check` clean on every touched file; `scripts/validate_requirements.py --dead` exit 0.

## 7. Cost and what a reader sees

Per refused cycle, after the first success of a session and direction: the wrapper computes `drive_budget`, `held_contracts`, `cooled` and calls
`_stage_arms`, which returns at once. This is on top of `_stage_confidence_refusal`, which already runs `select_contract` on every refused
cycle. The brief measured `arm_picks` at 0.9 ms (460 quotes) and 1.5 ms (4,720 quotes), 86 ms for the first call of a cold process. I did not
re-measure on the live host. A page and the end-of-day review now show arm rows again for the first time since 29 Oct; the arms block of the page exists.
Rows: at most 6 a day (3 arms x 2 directions), under `shadow_arms_max_rows_per_day` (6).

## 8. Draft CLAUDE.md entry (section 5, after the DRIVE-ARMS entry; not applied: I did not edit CLAUDE.md)

- **The opening drive's arms (N0, L1, L2) record while the confidence gate refuses the drive (ARMS-WHILE-REFUSED, 24 Nov 2026); shadow rows only; not
  locked to paper in code.** It amends LEARN-RICH-SHADOW 2 (14 Oct 2026, the arms; `config.py` and `tests/test_learn_arms_shadow.py` hold its text) and
  stands beside DRIVE-LOCK and DRIVE-EARN-BACK, which it does not touch. It is not DRIVE-ARMS (22 Nov): those are the rule-loop files
  `opening_drive@adx20` and `@inverse`, which nothing here registers or runs.

  **The operator's words (Eastern time, copied from the session transcript by the reviewer of 24 Nov 2026).** 24 Nov 2026, 03:04:26 ET (08:04:26Z): "Maybe let's
  have the stop loss of 15%, not 20%. And one more thing, I asked you depending upon the yesterday's trades it was not working right. I asked what all enhancement
  the rules or strategies will be doing. I'm good with what all you suggested. I want to know about those as well. And can you add these to the build plan? Friday 20,
  that particular file. Build plan 2026 11:20 evening build file." It answers the list of 03:02 ET ("Reply with the item numbers you approve, for example 'approve 1-4, 5-11,
  15' or 'all'"), whose item 8 reads "The opening drive's test variants record even while the drive itself is blocked (they have recorded nothing since 29 Oct)". **Readings,
  said plainly.** (1) He named no item number, and in the same message he changed item 1 (15%, not 10 or 20). "I'm good with what all you suggested" is read as approval of
  the whole list, item 8 included: a reading, not his word about item 8. (2) "Test variants" is the assistant's wording for the three arms of LEARN-RICH-SHADOW 2 (a reading
  that it means them, not the rule-loop arms). (3) "Record even while blocked" is read as: stage the arms on the cycle the drive fires, also when the confidence gate
  refuses it; shadow rows only; never an order.

  **The mistake.** `shadow_arm_session` holds 21 rows (7 session-directions in 6 sessions, 16 to 29 Oct); the last is dated 29 Oct 2026. Since 29 Oct the drive's
  earned confidence is under the acting bar, and `_opening_drive_intents` refuses every fire at the confidence gate, stages the what-if row and returns `[]`
  before `_stage_arms`, which sits below the gate. Thirteen refused fires in 10 sessions (10 to 23 Nov) left no arm row; on 23 Nov the gate refused 235 cycles in session (the review's count on the ledger copy). The arms exist to measure what the friction ceiling hides; they recorded only while the drive was allowed to act.

  **What changes.** `_stage_arms_for_refusal` (`src/tbot/app.py`), called in the gate's refusal branch right after `_stage_confidence_refusal` and before the
  unchanged `return []`. It rebuilds `vols`, `budget` (`drive_budget` on the cap R2 sizes off and the float in force), `held` and `cooled` as the main path
  does, prices on the main path's clock (`snapshot.ingest_ts`; the refusal what-if uses `result.at`), hands `_stage_arms` the contract the what-if row names as
  `drive_occ` (`None` when the what-if staged nothing), and calls it. Once per Eastern session and direction (`state.arm_sessions_done`; the table key makes a
  restart write once). The recorder, the ceiling (`shadow_arms_max_rows_per_day` 6), the grading and every reader are unedited. The wrapper has its own name,
  so the AST pin `select_contract < _stage_arms < drive_funnel` still holds. When `opening_drive_earn_back_override` lets the drive act, the main path
  stages the arms as before and the wrapper is not called. The wrapper stages arms whether or not `shadow_confidence_refusal_enabled` is on (two independent
  keys). One standing rollback row, `SHADOW_ARMS_ROLLBACK` (`shadow_arms_enabled` false), is kept by a bare `config_sync --apply`.

  **What does not change.** The cycle returns no intent, as before. `earned_confidence`, the drive lock, the tier gate (`_tier_blocks_submission`), the
  earn-back override, `result.errors` and the chip are not read or moved (a differential test through `Application.run_once`; an AST test that the wrapper names none
  of them). It builds no `OrderIntent` and calls no broker (`broker.submit(` 0 and `OrderIntent(` 4 in `app.py`, as before). A fault in the wrapper or in `arm_picks` costs only the arms: the first one per place is logged with its traceback, later ones
  once an hour with a count (`_log_arms_fault`). Three existing source pins follow the new reader by design, each with its reason in the file: the readers of `held_contracts`
  in `app.py` (5 to 6), the callers of `drive_budget` (3 to 4) and the sha256 of `_opening_drive_intents` (`tests/test_macd_rsi_wiring.py`).

  **What a reader will see.** Arm rows for refused sessions, `risk_allowed` False, the refused confidence, the lifted stages named in `refusing_rule`. The arm
  signals are in `COUNTERFACTUAL_SIGNALS`, so they never count as the drive's own record, feed `tier_promotion`, the tuner or shadow auto-promotion, or make
  `/api/shadow` look fresh (`test_an_arm_row_of_a_refused_drive_was_counted_as_the_drives_own_trade`). The daily review's first verdict (`eod_review.strategy_samples`,
  `DayPractice.traded`) used to count an arm row as one of the drive's what-if rows; the fix round leaves the arm rows out there as the money sample always did
  (`tests/test_the_daily_review_counted_arm_rows_as_the_drives_practice_trade.py`). **This amends DR-MONEY's "Not claimed":** "the first verdict still counts the mirror and the
  arms in `DayPractice.traded`" is true for the desk's mirror rows only; the arms are out. The rich-lifted row still counts there. **A gap, said plainly:** the arm series has no row from 30 Oct
  to the go-live day, and the drive's what-if record has none for the 7 sessions of 30 Oct to 9 Nov (it was built on 9 Nov), so those fires are unknown.

  **Not claimed.** Any edge. n = 7 per arm in the old record (N0 +$62, L1 +$97, L2 -$27; far under 30). The floor is 30 independent session-directions; at about
  1.3 a session that is about 23 sessions (about 28 Dec 2026, an inference). That the drive's refusal is wrong: DRIVE-LOCK and DRIVE-EARN-BACK stand. That the arms
  recover what 30 Oct to 9 Nov would have shown. **`DRIVE` in a row's `same_as`** means "the contract the drive's what-if row names", which is not always the drive's pick
  (the what-if prices with `entry_limit(..., max_cost=budget)`, the main path's `_offer` prices uncapped; `_stage_confidence_refusal` calls itself "a reasonable, not exact, stand-in").
  **A look can be spent with no row** (older, not changed here): `_stage_arms` calls a look taken as soon as `arm_picks` is not `None`, even with no pick; a first fire at 09:31 on a
  book where no quote is quoted since the open yet spends that session-direction, and with the drive refused every day that is the only chance a day gets. What a refused-drive arm measures: the contract each arm WOULD take had the drive been allowed to act, with the cost
  gate, the spread rule and the rich skip lifted; the drive was refused, so none would have been bought. The row measures the contracts, not the drive's skill. That the cost on the
  live host is small: the figures are the brief's (0.9 to 1.5 ms a look), not re-measured.

  **Not locked to paper in code, said plainly.** `shadow_arms_enabled` has no profile pin (it did not before). The wrapper builds no intent and sends nothing, so it
  places no order on any profile; a prod profile runs it exactly as `_stage_arms` already ran.

  **Rollback.** One row to SET, not clear: `shadow_arms_enabled` false (or `TBOT_SHADOW_ARMS_ENABLED=false`), then a restart; `SHADOW_ARMS_ROLLBACK` keeps it
  through a bare `config_sync --apply`. It stops the arms in both branches. Rows already written stay and are graded. By commit: `git revert --no-commit` of the build commits, newest first (the order of section 6 of the hand-off, tried on a scratch clone). Nothing to clear at deployment (the key is old; its value is the default). **Go-live check:** restart outside 09:30 to 16:00 ET with the book flat; after
  the first refused fire with a priceable book, `SELECT market_date, signal, right, occ_symbol FROM shadow_arm_session` holds a row of that day and
  `shadow_prediction` holds up to three rows of `opening_drive_arm_*`.

  Files: `src/tbot/app.py`, `src/tbot/config.py`, `src/tbot/research/eod_review.py` (three lines; the review is not bot-loaded). Tests: `tests/test_the_drive_arms_stayed_silent_while_the_confidence_gate_refused.py` (21),
  `tests/test_the_daily_review_counted_arm_rows_as_the_drives_practice_trade.py` (5), and the pins `tests/test_drive_next_best.py`, `tests/test_friday_mode_capital.py`,
  `tests/test_macd_rsi_wiring.py`, `tests/test_daily_review_money_sample.py`. Tests named after the mistake: the first eight and
  `test_the_arms_were_staged_twice_when_the_drive_was_allowed_to_act`, `test_a_refused_cycles_arms_differed_from_the_arms_the_main_path_stages`,
  `test_the_arms_in_the_refusal_branch_were_a_second_path_to_an_order`, `test_an_arm_row_of_a_refused_drive_was_counted_as_the_drives_own_trade`,
  `test_the_arms_rollback_row_was_deleted_by_the_remedy_the_sync_tool_prints`.

  **For the join (not for the entry):** the hunks are copies of what the branch already holds (merging the branch is enough; applying them on the branch head fails);
  `HANDOFF.md` is removed at the join as the other items' were; the digest of `_opening_drive_intents` needs recomputing if another item edits that function.

  The research brief `docs/audit/research/drive-arms-record-while-refused-2026-11-24.md` is local only (`docs/audit/` is git-ignored); by Working practice it is deleted once the task has merged.
