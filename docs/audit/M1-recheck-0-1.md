# M1 recheck: survivors[0] (E1-5), checker 1 of 2

Finding: `docs/audit/BLIND-RUN-BCD-M1.json` survivors[0], id E1-5 (engine-1, index 4, MONEY).
Planner claim under test: "no longer reproduces; fixed by 5f55621".

(This file was written in the checker's worktree
`.claude/worktrees/wf_b115311a-62f-1/docs/audit/`, because the harness refused the
shared-checkout path for this isolated agent.)

## Verdict

Does not reproduce on HEAD (617604c). Closed by **5f55621**, which is an ancestor of HEAD
(`git merge-base --is-ancestor 5f55621 HEAD` succeeded). The planner's claim holds up.

## What HEAD does

- `src/tbot/engine.py` `_book_discovered` (about lines 1486-1500): builds `fill_keys[i] = "{base}:{i}:{cum}"`
  only for legs the book actually applied, then calls `self._record(_as_booked(order, base, fills, fill_keys))`.
  `_as_booked` returns an `engine.DiscoveredBooking` (a `PlacedOrder` subclass that carries `fill_keys`).
- `src/tbot/storage/trades.py` `record_order` (about lines 269-276): `booked_as = getattr(order, "fill_keys", None)`.
  When it is present, each fill is written under the exact key the book used, and legs set to `None` are skipped.
  Other orders still use `"{idempotency_key}:{i}"`.
- `rebuild_portfolio` replays the stored key as it is, so the rebuilt book gets the same keys as the live book.
- `app.py` wiring checked (about lines 4606-4628): `_on_order` calls `record_order(conn, order, ...)`, and
  `_known_order_key` calls `order_key_for`. The fix is on the live path. It is not only in a test harness.

## Probe (written, run and deleted)

The temporary file `tests/test_probe_m1_recheck_0_1.py` is now deleted. It used the real `Engine.tick`, `Portfolio`, a sqlite ledger
(`connect`/`migrate`), `record_order`, `order_key_for` and `rebuild_portfolio`, with
`tests.test_venue_discovery` fixtures (`ScriptedVenue`, `foreign_order`). It had two tests:

1. `test_finding_trigger_one_then_two_then_restart` follows the finding's exact trigger. The venue reports
   cumulative 1, then cumulative 2, in one process. The process restarts through `rebuild_portfolio`, and the venue reports 2 again.
   On HEAD the output was: `live book qty: 2.0`, ledger keys `...:0:1` and `...:0:2`, `rebuilt qty: 2`,
   `after restart+reconcile qty: 2`. The test PASSED.
2. `test_three_step_cumulative_with_restarts_between` covers cumulative 1, then a restart, then 2, then 3, then another restart,
   then 3 reported twice more. On HEAD the book and the rebuild both held 3, the rebuilt cash matched the live cash, and the ledger summed to 3.
   The test PASSED.

## Mutation check (the defect put back, then reverted)

In `record_order` I replaced `booked_as = getattr(order, "fill_keys", None)` with `booked_as = None`,
which is the old behaviour of writing to the unqualified `{base}:{i}` key:
- Probe 1 FAILED with `live book qty: 2.0`, ledger keys `['...:0']`, `rebuilt qty: 1`. These are the
  numbers the finding's evidence reports.
- Probe 2 FAILED.
- The existing tests `test_a_discovered_remainder_reaches_the_ledger_under_the_key_the_book_used` and
  `test_a_discovered_remainder_survives_a_restart` both FAILED.
I then reverted the file with `git checkout -- src/tbot/storage/trades.py`, and the worktree source is clean.

## Closing commit

`git log -S 'booked_as = getattr(order, "fill_keys", None)' -- src/tbot/storage/trades.py` returns only 5f55621.
`git log -S 'class DiscoveredBooking' -- src/tbot/engine.py` also returns only 5f55621, and so does the commit that added the guarding test.

## Existing guard

`tests/test_a_discovered_remainder_reached_the_ledger_under_another_key.py`, which has 4 tests. All pass on HEAD.
The two tests named above fail when the defect is put back, so the guard has been mutation-verified.

## Not verified

- I did not run this against the live Webull venue. I did not touch the live bot, and I opened no DB.
- I did not run the full suite. I ran only the probe and the guarding test file.
