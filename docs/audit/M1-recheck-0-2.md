# M1 recheck: survivors[0], checker 2 of 2

Note: the task asked for this file in the shared checkout's `docs/audit/`. The worktree isolation refused writes there, so it lives in this worktree's `docs/audit/`.

Finding: BLIND-RUN-BCD-M1.json survivors[0] (E1-5, engine-1 index 4). A discovered order's growing cumulative is booked under `{base}:{i}:{cum}`, but the ledger writes it under `{base}:{i}`. The second row is dropped, the book is rebuilt at 1 against a venue holding 2, and the remainder is never exited.

Planner's claim: the defect no longer reproduces; commit 5f55621 fixed it. I treated the claim as a hypothesis and did not rely on it.

## Environment
- Worktree `.claude/worktrees/wf_b115311a-62f-2`, HEAD `617604c`.
- 5f55621 is an ancestor of HEAD (`git merge-base --is-ancestor`).
- No commit after 5f55621 touches `src/tbot/engine.py` or `src/tbot/storage/trades.py` (`git log 5f55621..HEAD -- ...` is empty).

## Code read on HEAD
- `engine.py` `_book_discovered` (around lines 1460-1500) books each pending delta under `f"{base}:{i}:{cum}"`. It then calls `self._record(_as_booked(order, base, fills, fill_keys))`, which is a `DiscoveredBooking` carrying the exact per-leg keys the book applied (`None` for a leg it did not apply).
- `storage/trades.py` `record_order` (lines 269-276) reads `fill_keys`. When they are present it writes each fill under that key and skips `None` legs. Without them it falls back to `{idempotency_key}:{i}`, so submit-path orders behave as before.
- `rebuild_portfolio` replays the stored key verbatim (line 631, `apply_fill(fill, fill_key=key)`).

## Probe (my own, independent of the existing test)
File `tests/test_zz_probe_m1_recheck_0_2.py` (deleted after the run). It uses a real sqlite ledger (`connect`/`migrate`), the real `Portfolio`, `record_order`, `order_key_for`, `rebuild_portfolio` and a real `Engine.tick` through the `test_venue_discovery` helpers.

1. `test_exact_trigger_1_then_2_same_process_then_restart_then_rediscover` follows the finding's trigger exactly: cumulative 1, then 2 in the same process, then a restart (rebuild), then rediscovery at 2. It asserts:
   - the live qty is 2;
   - no unqualified `{base}:0` row exists in the ledger;
   - the ledger key set equals the book key set;
   - the rebuilt qty is 2, with cash equal to the live book;
   - after restart plus reconcile, qty is still 2 and cash is unchanged.
2. `test_three_growing_cumulatives_with_a_restart_between_each` reports cumulatives 1, 2 and 3 with a rebuild before each. After every step both the book and the replay equal n. The ledger sums to 3. Repeated reports of 3 after a restart are no-ops: 3 rows, cash unchanged.

### On HEAD
Both probe tests and all 4 tests in `tests/test_a_discovered_remainder_reached_the_ledger_under_another_key.py` pass. The probe printed:
```
live qty 2.0 ledger keys [...:0:1, ...:0:2] book keys [...:0:1, ...:0:2]
rebuilt qty 2
after restart+reconcile qty 2
```

### Mutation (defect reinstated)
I changed `booked_as = getattr(order, "fill_keys", None)` to `booked_as = None` in `trades.py`, so the ledger writes `{base}:{i}` again. Four tests then FAIL:
- both of my probe tests;
- `test_a_discovered_remainder_reaches_the_ledger_under_the_key_the_book_used`;
- `test_a_discovered_remainder_survives_a_restart`.

The probe printed `ledger keys [...:0]` against `book keys [...:0:1, ...:0:2]`, which matches the finding's evidence. I restored the file with `git checkout`, deleted the probe, and the tracked tree is clean.

## Closing commit
`git log -S` for `booked_as = getattr(order, "fill_keys", None)` (trades.py), for `class DiscoveredBooking` (engine.py) and for the guard test's name all return only 5f55621.

## Verdict
The defect does not reproduce on HEAD. It was closed by 5f55621. It is guarded by `tests/test_a_discovered_remainder_reached_the_ledger_under_another_key.py`: the restart variant `test_a_discovered_remainder_survives_a_restart`, and the same-process variant `test_a_discovered_remainder_reaches_the_ledger_under_the_key_the_book_used`. Both were confirmed to fail with the defect reinstated.

## Out of scope, not verified
The commit message of 5f55621 itself flags a related open question, and I did not run it. An order this process submitted is booked by `Portfolio.apply_order` under the unqualified `{key}:{leg}`. `_unbooked_deltas` reads an unqualified key as the whole cumulative. So a remainder that fills after a failed cancel on our own order may still come out as delta 0. That is a different path from E1-5, which covers discovered orders only. It is recorded here as a lead, not a finding.
