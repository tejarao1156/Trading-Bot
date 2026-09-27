# A3 recheck, survivors[79], checker 2 of 2

Finding: BLIND-RUN-A-2026-09-22.json survivors[79], compute-decide, opening_drive `lab_budget` built from declared capital vs R2 on live float equity.
Worktree HEAD: 617604c.

## Verdict: does NOT reproduce on HEAD

`lab_budget(config)` itself is unchanged: it still reads only the declared capital and is still $125 at the defaults. But nothing sizes off it alone any more.

- `src/tbot/compute/opening_drive.py:451` adds `drive_budget(config, live_cap)`, which is `min(lab_budget, live_cap * opening_drive_max_cost_fraction)`. Because `lab_budget` is the first argument to `min`, a NaN `live_cap` falls back to `lab_budget`.
- `select_contract(..., budget=)` at :837-838 applies `min(lab_budget(config), budget)` before ranking, so the budget can only tighten.
- `src/tbot/app.py:2657` (`_opening_drive_intents`) now passes `budget = drive_budget(config, affordable_cap(config, state.portfolio, state.marks))`. The same budget is also used as `max_cost` in `entry_limit` at :2729.

## Probe (temporary, deleted)

I wrote `tests/test_probe_recheck_79_2.py`, now deleted. It has two tests.
1. Selection level, at float equity of 450, 400, 300, 250 and 201. The book has a $120 contract, which is inside the $125 lab budget and above every R2 cap in that range, plus a $25 contract. Without a budget, `select_contract` picks the dear one. With `drive_budget(config, affordable_cap(...))` it never picks the dear one, and anything it does pick is at or below the R2 cap (equity x 0.25).
2. Through the real proposer (`_make_proposer`, real Cboe fixture, `_drive` helper), at $400 and $300 float: the intent is None or `limit*100 <= equity*0.25`, and a None comes with a budget-named error.

Result on HEAD: 7 passed, together with the 11 tests in the guard file (18 in total).

Mutation: I reverted `app.py:2657` to `budget = drive_budget(config)`, which equals `lab_budget` and is the defect as reported. Both proposer probes failed at 400 and 300. The guard tests `test_a_drawn_down_float_picked_the_drive_contract_r2_would_refuse` and `test_a_drawn_down_float_handed_the_lab_the_desks_whole_live_cap` also failed. After restoring the file, everything was green. That shows the defect was real and that the current line closes it.

A second mutation, `min(lab_budget, affordable_cap)` to reproduce bc09501, was malformed and raised a TypeError, so it proves nothing and I discarded it. Why this matters: that composition would already satisfy the R2 bound at $400 ($100 <= $100), so bc09501 alone closes the finding as worded. 0f4cf72 then tightened it to the lab fraction ($50).

I did not verify against a pre-fix checkout. The isolation guard refused a detached worktree at bc09501^, so the evidence that the defect existed is the mutation above, not a historical run.

## Closing commits (git log -S)

- bc09501 (2026-09-22 22:48 -0500), "The drive chose a contract under its budget and offered over it". This first bound the drive by `min(lab_budget, affordable_cap)` through `select_contract(budget=)`, which closes the finding.
- 0f4cf72 (2026-09-23 01:15 -0500), "The drive ranked on the recorded ask and gave the lab the desk's live cap". This added `drive_budget` (the lab fraction of the live cap) and the offered-price constraint. It is the code now on HEAD.
- Both are ancestors of HEAD, and both land after the blind run's evidence date.

## Guarding tests

Guard file: `tests/test_the_drive_chose_under_its_budget_and_offered_over_it.py`
- `test_a_drawn_down_float_picked_the_drive_contract_r2_would_refuse` is the direct guard. It runs the real proposer at a $400 float and was mutation-confirmed above.
- `test_a_drawn_down_float_handed_the_lab_the_desks_whole_live_cap` was also mutation-confirmed above.
- `test_a_drawn_down_float_still_buys_the_contract_its_lab_fraction_affords` covers the no-silent-refusal direction.
- `test_the_drive_budget_takes_the_lab_fraction_of_the_live_cap_too` and `test_the_drive_budget_argument_can_only_tighten_the_lab_budget` cover the arithmetic and the NaN/inf fallback.

## Residual note (not the finding)

The name `lab_budget` still describes a declared-capital number, and it is still exported. Its only callers are `drive_budget` and `select_contract`'s `min`, and both can only tighten it. The live bot, the .env and the database were not touched.
