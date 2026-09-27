# W1 survivors[3] recheck, checker 2 of 2

**Finding:** BLIND-RUN-BCD-W1.json survivors[3], E1-9 (engine-1, index 8), rated OPERATIONAL.
"One venue order discovered in two deltas counts as two trades toward max_trades_per_day."
The original evidence was probe P3: one engine, with `venue.extra` switched from 1 of 2 to
2 of 2, printed `qty 2.0 entries_by_day {2026-09-03: 2}`.

**Planner's claim:** fixed on HEAD, because the discovery path now passes
`count_trade=first_booking`.

**Verdict: the defect does not reproduce on HEAD (bdfe5db). It is closed and a test guards it.**

## Code on HEAD

- `src/tbot/engine.py:1552-1556`. Before any delta is booked, `_book_discovered` computes
  `first_booking = not any(self.portfolio.booked_under(f"{base}:{i}") for i in range(len(order.fills)))`.
  It then calls `_charge_discovered_entry(pending, now, count_trade=first_booking)`.
- `engine.py:1781-1805`. `_charge_discovered_entry` passes `count_trade` through to `_charge_entry`.
- `engine.py:4480-4497`. `_charge_entry` adds 1 to `_entries_by_day` only when `count_trade` is set.
  It still charges `_spend_by_day` on every delta. That is correct, because spend is per contract.

## Closing commit

`134b174`, "Exits that went out twice, the wrong way, or not at all, and said nothing". This is
fix group A3-1, which covers BLIND-RUN-A 2026-09-22 survivor 9, the same defect found in the
earlier run. It was merged in `1940b0b`, and `git merge-base --is-ancestor 134b174 HEAD` confirms
the commit is on HEAD. `git log -S first_booking` and `git log -S count_trade` on `engine.py` both
return only this commit. The commit also added the guard test file.

## Guard test

`tests/test_discovery_counts_whole_orders.py::test_one_venue_order_that_grows_is_one_trade_not_two`
reproduces the audit's scenario exactly: one engine and one ScriptedVenue, with `extra` moving from
1 of 2 to 2 of 2. It asserts qty 2, `_entries_by_day == 1` and spend 284.0.
`test_two_different_venue_orders_are_still_two_trades` in the same file guards against
over-correcting.

**Mutation check (I ran it).** I changed `count_trade=first_booking` back to `count_trade=True` at
engine.py:1556. The named guard test failed. I restored the file with `git checkout` and it passed.
After the restore, `test_discovery_counts_whole_orders.py` and `test_venue_discovery.py` pass
(33 tests together with my probes).

## Probes I wrote to try to reproduce it on HEAD (in a temp file, since deleted)

| probe | result on HEAD | with the defect put back |
|---|---|---|
| The exact finding: one engine, 1 then 2 | qty 2, entries {09-03: 1}. PASS | FAIL |
| Three growths of one order, 1 then 2 then 3 | qty 3, entries 1, spend 426. PASS | FAIL |
| One cycle where order A grows and order B is new | entries 2. PASS | FAIL |
| Restart between deltas (ledger, `rebuild_portfolio`, second engine) | qty 2, entries {}, day marked unmeasured. No double count. PASS | not run |

## Side observation (outside E1-9, not verified live)

I also wrote a probe for an order *this process* submitted. The submit path books its partial fill
under the unqualified `{idempotency_key}:0` (`Portfolio.apply_order`, portfolio.py:824). When
reconcile later reports the same order, not discovered, at cumulative 2, `_unbooked_deltas` reads
the tail `""` as "booked = full cumulative" (engine.py ~1590). The delta comes out as 0, so the
remainder is never booked: the book held 1 while the venue reported 2.

This makes the trade count *lower*, not higher, so it is not E1-9. It sits in the same family as
BLIND-RUN-A's unqualified-key findings (the `{base}:0` / full-cumulative reading) and
BLIND-RUN-BCD-M1. I did not check whether the live submit path can actually leave a remainder
resting after its cancel. It needs its own triage and should not be counted as a reopening of this
finding.
