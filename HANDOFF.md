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

- `src/tbot/app.py` (wrapper, one call, one docstring sentence): `hunks/app-py-drive-arms.patch` (`git diff c349e90f -- src/tbot/app.py`, 80 lines;
  `git apply --check` is clean on `c349e90f`; later heads may need the context lines moved).
- `src/tbot/config.py` (`SHADOW_ARMS_ROLLBACK`).
- `tests/test_the_drive_arms_stayed_silent_while_the_confidence_gate_refused.py` (new, 19 tests).
- `tests/test_drive_next_best.py`, `tests/test_friday_mode_capital.py`, `tests/test_macd_rsi_wiring.py` (the three pins).
- `hunks/app-py-drive-arms.patch`, `HANDOFF.md`.

## 4. Tests (names after the mistake) and results

New file, 19 tests, all pass on the head. Before the build (base code, tests only) 13 of the then 14 failed (the 14th, the one about the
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

`git revert --no-commit` of every commit that `git rev-list --no-merges c349e90f..HEAD` lists, newest first (three commits: this hand-off and the
hunk, the pin-test commit `49e4df7e`, the build commit `63b2154c`). Tried on a scratch clone of the head that carries this file: clean, no
conflict, and the tree equals `c349e90f` afterwards (`git diff --stat c349e90f` empty). To take out only the code and keep the new tests out too,
the same list is the way: the two code commits are not independent of the pins in `49e4df7e`. A row-only rollback needs no revert: set
`shadow_arms_enabled` false and restart. On a join head that has other changes to `_opening_drive_intents`, revert this change first and recompute the digest
of `tests/test_macd_rsi_wiring.py` after the join.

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

  **The operator's words (Eastern time).** 24 Nov 2026, 03:04:26 ET: "I'm good with what all you suggested" (copied from the coordinator's hand-off, not
  checked against the session transcript by the builder; check it at the join). **Readings, said plainly.** (1) It is read as approval of the list the
  coordinator put to him on 24 Nov; this feature (F8) was on it; he named neither the feature nor a key. (2) "Test variants" is read as the three arms of
  LEARN-RICH-SHADOW 2, not the rule-loop arms. (3) "Record while refused" is read as: stage the arms on the cycle the drive fires, also when the confidence
  gate refuses it; shadow rows only; never an order.

  **The mistake.** `shadow_arm_session` holds 21 rows (7 session-directions in 6 sessions, 16 to 29 Oct); the last is dated 29 Oct 2026. Since 29 Oct the drive's
  earned confidence is under the acting bar, and `_opening_drive_intents` refuses every fire at the confidence gate, stages the what-if row and returns `[]`
  before `_stage_arms`, which sits below the gate. Thirteen refused fires in 10 sessions (10 to 23 Nov) left no arm row; on 23 Nov the gate refused 227 of 249
  usable cycles. The arms exist to measure what the friction ceiling hides; they recorded only while the drive was allowed to act.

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
  of them). It builds no `OrderIntent` and calls no broker (`broker.submit(` 0 and `OrderIntent(` 4 in `app.py`, as before). A fault in the wrapper logs one
  warning and costs only the arms. Three existing source pins follow the new reader by design, each with its reason in the file: the readers of `held_contracts`
  in `app.py` (5 to 6), the callers of `drive_budget` (3 to 4) and the sha256 of `_opening_drive_intents` (`tests/test_macd_rsi_wiring.py`).

  **What a reader will see.** Arm rows for refused sessions, `risk_allowed` False, the refused confidence, the lifted stages named in `refusing_rule`. The arm
  signals are in `COUNTERFACTUAL_SIGNALS`, so they never count as the drive's own record, feed `tier_promotion`, the tuner or shadow auto-promotion, or make
  `/api/shadow` look fresh (`test_an_arm_row_of_a_refused_drive_was_counted_as_the_drives_own_trade`). **A gap, said plainly:** the arm series has no row from 30 Oct
  to the go-live day, and the drive's what-if record has none for the 7 sessions of 30 Oct to 9 Nov (it was built on 9 Nov), so those fires are unknown.

  **Not claimed.** Any edge. n = 7 per arm in the old record (N0 +$62, L1 +$97, L2 -$27; far under 30). The floor is 30 independent session-directions; at about
  1.3 a session that is about 23 sessions (about 28 Dec 2026, an inference). That the drive's refusal is wrong: DRIVE-LOCK and DRIVE-EARN-BACK stand. That the arms
  recover what 30 Oct to 9 Nov would have shown. What a refused-drive arm measures: the contract each arm WOULD take had the drive been allowed to act, with the cost
  gate, the spread rule and the rich skip lifted; the drive was refused, so none would have been bought. The row measures the contracts, not the drive's skill. That the cost on the
  live host is small: the figures are the brief's (0.9 to 1.5 ms a look), not re-measured.

  **Not locked to paper in code, said plainly.** `shadow_arms_enabled` has no profile pin (it did not before). The wrapper builds no intent and sends nothing, so it
  places no order on any profile; a prod profile runs it exactly as `_stage_arms` already ran.

  **Rollback.** One row to SET, not clear: `shadow_arms_enabled` false (or `TBOT_SHADOW_ARMS_ENABLED=false`), then a restart; `SHADOW_ARMS_ROLLBACK` keeps it
  through a bare `config_sync --apply`. It stops the arms in both branches. Rows already written stay and are graded. By commit: `git revert --no-commit` of the build commits, newest first (the order of section 6 of the hand-off, tried on a scratch clone). Nothing to clear at deployment (the key is old; its value is the default). **Go-live check:** restart outside 09:30 to 16:00 ET with the book flat; after
  the first refused fire with a priceable book, `SELECT market_date, signal, right, occ_symbol FROM shadow_arm_session` holds a row of that day and
  `shadow_prediction` holds up to three rows of `opening_drive_arm_*`.

  Files: `src/tbot/app.py`, `src/tbot/config.py`. Tests: `tests/test_the_drive_arms_stayed_silent_while_the_confidence_gate_refused.py` (19), and the three pins
  `tests/test_drive_next_best.py`, `tests/test_friday_mode_capital.py`, `tests/test_macd_rsi_wiring.py`. Tests named after the mistake: the first eight and
  `test_the_arms_were_staged_twice_when_the_drive_was_allowed_to_act`, `test_a_refused_cycles_arms_differed_from_the_arms_the_main_path_stages`,
  `test_the_arms_in_the_refusal_branch_were_a_second_path_to_an_order`, `test_an_arm_row_of_a_refused_drive_was_counted_as_the_drives_own_trade`,
  `test_the_arms_rollback_row_was_deleted_by_the_remedy_the_sync_tool_prints`.

  The research brief `docs/audit/research/drive-arms-record-while-refused-2026-11-24.md` is local only (`docs/audit/` is git-ignored); by Working practice it is deleted once the task has merged.
