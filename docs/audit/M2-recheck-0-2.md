# M2 survivor 0: recheck by checker 2 of 2

HEAD checked: 617604ca7b2e3c1569552bc7ba48577fe8270bc8 (worktree wf_abd40cb4-5f3-2)
Finding: BLIND-RUN-BCD-M2.json survivors[0] (engine-3, exit idempotency key reused by a second round trip, MONEY)
Planner claim (plan:M2): not reproducible, fixed by 5f55621.

The requested path was docs/audit/M2-recheck-0-2.md in the shared checkout. The worktree isolation refused writes there, so this note is the worktree copy at the same relative path.

## Verdict

**The finding does not reproduce on HEAD.** It was closed by **5f55621**, which is an ancestor of HEAD. The planner is right about the commit. It left out a second guard that the same commit added.

## What 5f55621 changed (engine.py)

1. `_idempotency_key(..., round_trip=pos.opened_at)` at the exit call site (engine.py:2193-2194). The key now ends with `|{opened_at in UTC}`, so a new round trip gets a new key (engine.py:4308-4309).
2. The `already_held` backstop in `_run_exits` (engine.py:~2205-2226). If the broker returns an order and every one of its fills is already in the book, the engine treats it as a non-fill. It retires the key, counts it through `_count_the_non_fill` with the fills stripped, and logs "NOT SENT ... the position is still open". It does not log "[closed]".

`git log -S` confirms both lines were introduced by 5f55621 and nothing else.

## Probe (written, run, then deleted)

`tests/test_probe_m2_recheck_0_2.py` reproduced the original evidence as closely as I could. It used `tests.test_protection_engine` helpers (PlainVenue, `book()`, `engine_with`, protective switch off) and a quote at bid 0.59. Tick 1 closes the position. I then re-held one lot with `pf.apply_fill(fill_key="re")` and ticked again 30 minutes later at the same quote. The probe fails if the exit line says "[closed]" while the book still holds the position. I ran it in two variants:

- **Realistic re-buy** (`filled_at` = NOW+29m): passed. r2 was `[closed]`, the book was flat, and two distinct exit submits went through.
- **Adversarial re-buy with the same `filled_at` as the first opening** (the same `opened_at`, so the key collides): passed. The line said `NOT SENT: the venue returned an order this book already holds ...` and `_attempts` advanced to 1, so the next cycle gets a fresh key. The exit was not falsely reported as closed.

## Mutation checks (engine.py restored afterwards with `git checkout --`; worktree clean)

- **M1: `round_trip` suffix removed.** The existing test `test_a_second_round_trip_reused_the_first_exits_key` FAILS (one distinct key instead of two). My probe still passed because the backstop reported NOT SENT.
- **M1 + M2: backstop forced off as well** (`already_held = False`). My probe FAILS with "exit line ... [closed] ... book holds [('TSLA260918C00380000', 1)]". That is exactly the original defect, so the probe can detect it.
- **M3: backstop off, `round_trip` intact.** The existing test `test_an_exit_that_booked_nothing_was_reported_closed` FAILS.

## Existing guards

`tests/test_a_second_round_trip_reused_the_first_exits_key.py` passes on HEAD (6 tests):

- `test_a_second_round_trip_reused_the_first_exits_key`: guards the key.
- `test_an_exit_that_booked_nothing_was_reported_closed`: guards the backstop.
- `test_the_exit_key_is_the_same_after_a_restart`: guards replay stability of the key.
- `test_a_zone_spelled_differently_on_replay_changed_the_exit_key`: guards replay stability of the key.

## Residual (not MONEY, not reproduced as a defect)

The entry key (engine.py:1310) still has no position identity. On a filled entry, a re-entry in the same session at the same size and limit collides with it, so the broker hands back the old order and no new buy is placed. This is a missed entry, not a missed exit, and no order or money is at risk. The finding's own triage noted the docstring already treats this as dedupe. I did not probe it further.
