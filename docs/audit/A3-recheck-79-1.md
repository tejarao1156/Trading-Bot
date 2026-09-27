# A3 recheck — survivors[79], checker 1 of 2

HEAD checked: 617604ca7b2e3c1569552bc7ba48577fe8270bc8 (worktree wf_b115311a-62f-3).
This file was written to the worktree because the isolation guard refused the
shared-checkout path.

## Finding (as recorded)
`lab_budget(config)` in `src/tbot/compute/opening_drive.py` is built from declared
`capital`, so on a drawn-down float ($200 < equity < $500) it stays $125 while
`affordable_cap` / R2 fall to equity x 0.25. `select_contract` would pick a contract
in the $101-$125 band that R2 then refuses, with no cheaper fallback.

## What HEAD does
- `lab_budget` itself is unchanged (still declared capital), but it no longer
  acts as the drive's only budget.
- `drive_budget(config, live_cap)` (opening_drive.py:451-477) returns
  `min(lab_budget, live_cap * opening_drive_max_cost_fraction)`.
- `app.py` `_opening_drive_intents` (~line 2657) passes
  `drive_budget(config, affordable_cap(config, state.portfolio, state.marks))` into
  `select_contract(..., budget=budget, offered=_offered)`. `select_contract`
  (opening_drive.py:837) applies `min(lab_budget, budget)` BEFORE ranking, so the
  hard constraint comes first and a cheaper contract that fits is still chosen.
- The same budget binds the offered limit, not only the recorded ask.

## Probe (temporary, deleted)
File `tests/test_probe_a3_79_tmp.py`:
1. Live path: the real proposer (`_drive` helper from
   `tests/test_the_drive_chose_under_its_budget_and_offered_over_it.py`) at float
   equity 210 / 300 / 400 / 499, with the delta floor dropped to 0.02 so more contracts
   qualify. Asserts that any intent has limit*100 <= affordable_cap, and also
   <= 0.5*affordable_cap.
   Result: 210/300/400 -> no intent (nothing fits the $26-$50 lab share);
   499 -> TSLA260911C00440000 at $0.56 = $56 <= $62.4 <= $124.75. PASS.
2. Unit test: a $110 call (delta 0.45) next to a $70 call (delta 0.20). At $400 float
   (live cap $100), select_contract does not return the $110 call. At $600 float it
   returns the $70 call, which shows the cheaper fallback works. PASS.
   (Side observation: a $45 contract was rejected by a separate gate even with no
   budget, so the $400 case could not show a positive fallback with this synthetic
   pair. That gate has nothing to do with this finding.)

Mutation: I replaced the app.py budget line with `drive_budget(config)` (declared
capital only, the pre-fix behaviour). All 4 live-path probe cases then FAIL, as do
the existing tests
`test_a_drawn_down_float_picked_the_drive_contract_r2_would_refuse` and
`test_a_drawn_down_float_handed_the_lab_the_desks_whole_live_cap`. After restoring
app.py the worktree is clean (`git status` empty).

## Verdict: does NOT reproduce on HEAD

Closing commit: bc095010295771b773548d9369cd7f5ad4d984e7 (2026-09-22 22:48, "The drive
chose a contract under its budget and offered over it"). It introduced
`budget = min(lab_budget(config), affordable_cap(...))` in the app and the
`budget=` parameter on `select_contract`. That already keeps selection within the R2 cap.
Refined by 0f4cf72432b0a3c29c2492387d6c956615d2fb0f (2026-09-23 01:31,
`drive_budget`, which applies the lab fraction to the live cap as well). Both are
ancestors of HEAD.

Guard tests (both in tests/test_the_drive_chose_under_its_budget_and_offered_over_it.py,
and both fail under the mutant):
- `test_a_drawn_down_float_picked_the_drive_contract_r2_would_refuse` (primary; added in bc09501)
- `test_a_drawn_down_float_handed_the_lab_the_desks_whole_live_cap` (added in 0f4cf72)
Unit-level: `test_a_drawn_down_float_still_buys_the_contract_its_lab_fraction_affords`,
`test_the_drive_budget_takes_the_lab_fraction_of_the_live_cap_too`.

Not verified: I did not run the full suite or ruff, because I made no source change.
