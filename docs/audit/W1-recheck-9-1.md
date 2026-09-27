# W1 survivor 9 recheck (checker 1 of 2)

**Finding:** BLIND-RUN-BCD-W1.json, survivors[9] (unit engine-3, index 1, final severity OPERATIONAL, triage severity MONEY).
The standing-sell path (`_maintain_protection` -> `_maintain_one` -> `_place_protection` -> `broker.protect`, and `reprice_protection`) never consulted `_venue_refusal`. With the switch armed and the book stamped at another venue, the bot could place a SELL_TO_CLOSE at a venue that does not hold the lot, in the same cycle the interlock reported "No order for this contract is submitted".

**Planner's claim:** fixed on HEAD. `_place_protection` and `_maintain_one` return early before `reprice_protection` when `_venue_refusal(occ)` is not None.

**Verdict: does not reproduce on HEAD (bdfe5db). The fix is guarded by tests.**

## What HEAD does

- `src/tbot/engine.py:3047`: `_place_protection` returns with a `NO STANDING SELL ... a standing sell goes only to the venue that holds the lot` error when `_venue_refusal(occ)` is not None. The check comes after the short-book check and before the id, venue read and `broker.protect` (3099). Both callers go through this method: `_arm_protection` (2965) and `_maintain_one` in the NONE/TERMINAL branch.
- `src/tbot/engine.py:3312`: `_maintain_one` checks `_venue_refusal(occ)` again right before `broker.reprice_protection` (3320). On a mismatch it returns and leaves the resting order where it is.
- `grep -rn '\.protect(\|reprice_protection(' src/` finds only those two call sites (3099 and 3320). Both are gated. No other route places or amends a standing sell.
- The broker passed in is `self.broker`, returned by `_protective_venue` (2714-2747). `_venue_refusal` reads `self.broker.venue`, so both checks look at the same venue.

## Closing commit

`134b174067aad8f3a7aca27911b941c835ca5a57`, "Exits that went out twice, the wrong way, or not at all, and said nothing" (fix group A3-1, BLIND-RUN-A 2026-09-22 survivors 2-10 and 35; this finding is BLIND-RUN-A survivor 5). `git log -S` places both gate strings and the guard test's name in this commit. `git show 134b174` adds both `if self._venue_refusal(occ) is not None:` lines. The commit is an ancestor of HEAD.

## Guarding tests (existing)

`tests/test_standing_sell_interlocks.py`:
- `test_a_standing_sell_is_never_placed_at_a_venue_that_does_not_hold_the_lot` guards the place gate.
- `test_a_standing_sell_is_never_ratcheted_at_a_venue_that_does_not_hold_the_lot` guards the reprice gate.
- The positive controls `test_a_standing_sell_is_still_placed_where_the_lot_is_held` and `..._still_ratcheted_...` show the gate refuses only a mismatch.

## What I ran

1. I wrote a probe, `tests/test_probe_w1_s9_recheck1.py`, and deleted it after the run. Its four tests all use a book stamped `simulator` and a `StandingSellVenue` broker at `fake-venue` with the switch armed:
   - the finding's exact trigger run for three consecutive ticks, asserting no `protect` in `broker.log`, no resting sells, and nothing published as protected;
   - a stop-loss mark (0.32 against 1.20 entry), so the exit fires and is refused as cross-venue, asserting no protect or reprice follows it;
   - `_place_protection` called directly with `standing=None` (the `_arm_protection` route);
   - a resting stop at 0.40 with a mark of 1.50, asserting no reprice.
2. On HEAD: the 4 probe tests and the 8 tests in `test_standing_sell_interlocks.py` all passed (12 passed).
3. Mutation test, with `if self._venue_refusal(occ) is not None:` replaced by `if False:` and the file restored afterwards (confirmed byte-identical, worktree clean):
   - **Place gate removed:** 3 place probes failed, and so did `test_a_standing_sell_is_never_placed_at_a_venue_that_does_not_hold_the_lot`.
   - **Reprice gate removed:** the reprice probe failed, and so did `test_a_standing_sell_is_never_ratcheted_at_a_venue_that_does_not_hold_the_lot`.
   - **Both removed:** all 6 corresponding tests failed.
   Each gate has its own named test that fails when that gate alone is removed.

## Residual notes (not this finding)

- `venues_disagree` (`src/tbot/risk/portfolio.py:96`) treats an absent or `unknown` venue, and a legacy `webull+simulator` label, as agreeing. So a lot with unknown provenance can still get a standing sell at the current broker. This is a documented design choice (so a lot replayed from a ledger written before venues were recorded can still be sold), not the reported defect, which needs two distinct known venues.
- The live bot's protective switch was reported off (`armed: false`) in the test module's docstring. I did not re-read it live for this check.
- Not verified: how Webull answers a SELL_TO_CLOSE with no position. It no longer matters for this finding, because the order is never sent.
