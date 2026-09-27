# W1 survivor 3 (E1-9): re-check, checker 1 of 2

**Finding:** One venue order discovered in two deltas counts as two trades
toward `max_trades_per_day`. Severity OPERATIONAL, in the restrictive direction.
The original evidence was probe P3: one engine, `venue.extra` 1-of-2 then
2-of-2, printing `qty 2.0 entries_by_day {2026-09-03: 2}`.

**Planner claim:** fixed on HEAD because `_charge_discovered_entry` now takes
`count_trade`, and the discovery path passes `count_trade=first_booking`.

**Verdict: it does NOT reproduce on HEAD (bdfe5db). It is closed and guarded.**

## Code on HEAD

- `src/tbot/engine.py:1552-1556`: `first_booking = not any(portfolio.booked_under(f"{base}:{i}") ...)`.
  It is computed before this cycle books anything. The code then calls
  `_charge_discovered_entry(pending, now, count_trade=first_booking)`.
- `src/tbot/engine.py:1781-1805` passes `count_trade` through to `_charge_entry`.
- `src/tbot/engine.py:4480-4494` increments `_entries_by_day` only `if count_trade`.
  Spend is still charged on every delta, which is correct.

## Probes run on HEAD

These were temporary tests in `tests/`, deleted afterwards.

| probe | result on HEAD |
|---|---|
| Exact trigger: foreign order 1-of-2, then 2-of-2 (same engine) | `qty 2 entries_by_day {2026-09-03: 1}`: PASS |
| One order that grows 1 -> 2 -> 3, then the same cumulative is reported again | `qty 3 entries {..: 1}`: PASS |
| Order A grows 1->2 and a separate order B arrives in the same cycle | `qty 3 entries {..: 2}`: PASS (it counts per order, not less) |
| Own-placed order: submit qty 2, the simulator partially fills 1 and the cancel succeeds, then the venue is scripted to report 2-of-2 | entries stay 1: the trade count is right (see the side note) |

The trade count is also memory-only (`_entries_by_day`). It is not rebuilt from
the ledger, so no restart variant can recount the growth. On a restart the day
becomes "unmeasured" through `_observe_day`.

## Mutation check

I reverted line 1556 to `count_trade=True`, which reinstates the defect:

- `tests/test_discovery_counts_whole_orders.py::test_one_venue_order_that_grows_is_one_trade_not_two` FAILS (`{2026-09-03: 2}`).
- My exact-trigger probe printed `qty 2 entries_by_day {2026-09-03: 2}`. That is
  the original finding's output, except the quantity is now an int.

After I restored the line, the guard file passes 3/3 and `git status` is clean
apart from this notes file.

## Closing commit and guard

- **Fixed by:** `134b174` ("Exits that went out twice, the wrong way, or not at
  all, and said nothing", 2026-09-23, fix group A3-1, BLIND-RUN-A survivor 9).
  It is an ancestor of HEAD. The parent `134b174^` has no `count_trade` in
  `engine.py`.
- **Guarding test:** `tests/test_discovery_counts_whole_orders.py::test_one_venue_order_that_grows_is_one_trade_not_two`.
  The mutation test shows it fails when the defect is put back. A companion
  test, `test_two_different_venue_orders_are_still_two_trades`, guards against
  over-correction.

## Side observation: a different defect, NOT verified as reachable

This is outside E1-9. Take an order *this process placed* (`discovered=False`,
base = our own idempotency key). The submit path books its partial fill under
the unqualified key `{key}:0` (`Portfolio.apply_order`). `_unbooked_deltas`
treats an unqualified key as "the whole cumulative is booked"
(engine.py:1591-1597). So if the venue later reports that same order grown to
2-of-2, the delta is 0 and the book stays at 1.

My probe showed this: book 1 after the venue reported 2/2. However, the
simulator's cancel of the remainder *succeeded* in that probe, so a 2/2 report
contradicts the venue's own state there. The real path would need a cancel that
times out and a remainder that fills later. I did not reproduce that path, and
it may be handled elsewhere. It is worth one targeted look: its direction is
book < venue, which leaves an unmanaged contract. It is not evidence against
closing E1-9.
