# W1 survivors[9] recheck (checker 2 of 2)

**Finding** (BLIND-RUN-BCD-W1.json, survivors[9], engine-3 index 1): `_maintain_protection`,
`_maintain_one`, `_place_protection` -> `broker.protect` and `reprice_protection` never
consult `_venue_refusal`. The result is that a standing SELL_TO_CLOSE is placed or amended at a venue
that does not hold the lot. The interlock's report for the same cycle says "No order for this contract is submitted."

**Planner claim:** fixed on HEAD. `_place_protection` (engine.py:3047) and `_maintain_one` return early before
`reprice_protection` (engine.py:3312) when `_venue_refusal(occ)` is not None.

## Verdict: does NOT reproduce on HEAD (bdfe5db). Closed, and guarded by tests.

### What I checked
- HEAD has exactly two callers of the protective submit methods in `src/`: `broker.protect` at
  engine.py:3099 and `broker.reprice_protection` at engine.py:3320. Both come after a
  `_venue_refusal(occ)` gate: engine.py:3047 in `_place_protection`, and engine.py:3312 in the
  WORKING/ratchet branch of `_maintain_one`. `_arm_protection` reaches `protect` only through
  `_place_protection`, so the finding's requested gate at the top of `_arm_protection` is covered as well.
- Before the fix (`134b174^`), `_venue_refusal(` was called only at the entry (1345), the interlock (1853) and
  the exit (2158). That matches the finding's evidence, so the defect was real.
- **Closing commit:** `134b174` "Exits that went out twice, the wrong way, or not at all, and said nothing"
  (fix group A3-1, BLIND-RUN-A 2026-09-22 survivor 5, which is the same defect). `git log -S` on both gate
  comments points only to this commit. It is an ancestor of HEAD.

### Probe (written, run, then deleted)
`tests/test_probe_w1_9_recheck2.py` had 3 tests. The book lot was stamped `simulator`, the broker was the
`fake-venue` `StandingSellVenue`, and protection was armed:
1. The maintain placement path over 3 ticks: no `protect` call, no sell resting, and `eng.protection` does not show the contract as protected.
2. The reprice path (resting stop 0.40, mark 1.60, so the rules want a ratchet): no `reprice` call and no `protect` call.
3. `_arm_protection` called directly with a fill on the mismatched lot: no `protect` call, and a `NO STANDING SELL` error is recorded.

Results:
- HEAD: all 3 probes pass, plus the 8 tests in `tests/test_standing_sell_interlocks.py` (11 passed).
- Mutation 1 (engine.py:3047 gate replaced with `if False:`): probes 1 and 3 fail, and
  `test_a_standing_sell_is_never_placed_at_a_venue_that_does_not_hold_the_lot` fails.
- Mutation 2 (engine.py:3312 gate replaced with `if False:`): probe 2 fails, and
  `test_a_standing_sell_is_never_ratcheted_at_a_venue_that_does_not_hold_the_lot` fails.
- engine.py was restored with `git checkout` after each mutation, and the probe file was deleted.

### Guarding tests (existing)
- `tests/test_standing_sell_interlocks.py::test_a_standing_sell_is_never_placed_at_a_venue_that_does_not_hold_the_lot`
- `tests/test_standing_sell_interlocks.py::test_a_standing_sell_is_never_ratcheted_at_a_venue_that_does_not_hold_the_lot`
- Counter-tests showing the gate refuses only a mismatch: `test_a_standing_sell_is_still_placed_where_the_lot_is_held`
  and `test_a_standing_sell_is_still_ratcheted_where_the_lot_is_held`.

### Residual notes (not part of this finding)
- No existing test drives the `_arm_protection` path with a mismatched lot. It shares the gate in
  `_place_protection`, and mutation 1 was caught by the placement test, so the path is guarded indirectly.
  A mismatch on that path also needs a lot stamped at another venue that this broker's fill adds to, and
  `Portfolio.apply_fill` refuses that fill.
- `release_protection` (a cancel) has no venue gate. A cancel is not a sell, and the finding did not raise it.
  I did not assess it.
- Not verified live: the protective switch is off on the live bot, and no order was placed or previewed.
- The notes were written in this checker's worktree because the tool blocked the main-checkout path.
