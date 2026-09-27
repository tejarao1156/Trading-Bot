# M2 recheck, checker 1 of 2: survivors[1] (webull-2, index 0)

Source: `docs/audit/BLIND-RUN-BCD-M2.json` survivors[1]. The planner (plan:M2) says it no
longer reproduces, fixed by 72d229d and 245adee. I checked that claim myself and did not
take it on trust.

(These notes are written in the checker's worktree because the harness refused writes
to the shared checkout. The path the task asked for was
`<repo>/docs/audit/M2-recheck-1-1.md`.)

## Verdict

**It does not reproduce on HEAD (617604c).** The planner's claim holds.

## What I did

1. Read `_settle_unknown` on HEAD (`src/tbot/broker/webull.py` ~1480-1528). A terminal
   answer now goes one of two ways:
   - `coid in self._discovered_with_fills`: `_recover(... _reconciled_key(coid),
     discovered=True)` followed by `return self._recovered_answer(key, coid)`. This is the
     guard the finding asked for.
   - otherwise: `_record(order)`, and the engine books it once.
   `_discovered_with_fills` is written in `reconcile` (~2596-2600) when a row for an id in
   `_unsettled` comes back from `_describe_foreign` with fills. That is exactly the
   precondition in the finding. It is cleared in `_forget_unsettled`.
2. Probe test `tests/test_probe_m2_recheck_1_1.py` (since deleted), run with
   `PYTHONPATH=src` so it imported the worktree's source. Note that the venv's editable
   install points at the main checkout's `src`, so this matters. The probe uses the
   fixtures the finding used (`tests/test_unsettled_ghost_clears.py`): a qty-2 lost order,
   reconcile sees PARTIAL_FILLED 1/2, then the same decision is re-submitted and the
   poll reads FILLED 2/2. That is the finding's exact trigger. The existing guard test
   uses CANCELLED 1/2 instead.
   - HEAD: submit refused the re-submit (returned None). Book 1.0 after submit, then
     2.0 and 2.0 on the next reconciles. `_seen_fills` held only `venue-fill|webull|<coid>:0:1`
     and `:0:2`. No second placement. **PASS.**
3. Mutation: I replaced `if coid not in self._discovered_with_fills:` with `if True:`,
   which puts back the old always-`_record` behaviour.
   - Probe: book held **3.0**, then 3.0 and 3.0 after reconcile. `_seen_fills` =
     `['entry|...#0:0', 'venue-fill|webull|<coid>:0:1']`. This matches the finding's
     evidence number for number. **FAIL**, as it should with the defect back in.
   - `tests/test_settle_unknown_booked_twice.py::test_a_lost_order_settled_by_a_resubmit_was_booked_twice`
     **FAILS** under the mutation (held 2.0 against 1). The existing test really guards
     the defect.
   - The source was restored with `git checkout -- src/tbot/broker/webull.py`, and
     `git status` is clean apart from the probe, which is now deleted.
4. With the source restored: the probe, `test_settle_unknown_booked_twice.py` and
   `test_unsettled_ghost_clears.py` gave 32 passed.

## Closing commits

- `72d229d` "A lost order settled by a re-submit was booked twice" (2026-09-22 22:36 -0500).
  This commit closed the double booking: it sent every terminal answer from
  `_settle_unknown` through `_recover`.
- `245adee` (22:51) refined the routing through `_discovered_with_fills`, so that an
  unseen fill is not lost. The double-booking guard is kept.
- Both are ancestors of HEAD (`git merge-base --is-ancestor`).

## Guarding test

`tests/test_settle_unknown_booked_twice.py::test_a_lost_order_settled_by_a_resubmit_was_booked_twice`.
It failed under the mutation, so the mutation check confirms it.

## Side observation (not this finding, not severity-rated)

This concerns under-booking, not double booking. I have not verified whether it
matters in production. The same probe with history *never* listing the order after
the re-submit (the open book is empty, and `_details` alone says FILLED 2/2) left the
book at **1.0** against 2 executed, and it stayed at 1.0 through two more reconciles.
The `_recover` route leaves the remainder to a later reconcile. `reconcile` only emits
rows it reads, and history is first-page-only, skippable and fallible, so the second
contract can go unbooked. This is the direction 245adee fixed for the *no fill seen*
case. It still applies to the *partial fill seen* case. I did not check whether some
other positions-level reconciliation corrects it. It is worth a separate look.
