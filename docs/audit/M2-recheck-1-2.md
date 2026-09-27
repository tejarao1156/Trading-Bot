# M2 recheck: survivors[1], checker 2 of 2

(This file was written in the checker's worktree
`.claude/worktrees/wf_abd40cb4-5f3-4/docs/audit/M2-recheck-1-2.md`. The isolation guard refused a
write to the shared-checkout path.)

Finding: `docs/audit/BLIND-RUN-BCD-M2.json` survivors[1] (unit webull-2, MONEY, non-idempotent-write).
It claims `_settle_unknown` filed a lost order with `_record`. That happens after reconcile has already
booked a partial fill under `venue-fill|webull|<coid>`. The fill was then booked twice, and the book
held 3 contracts against 2 executed.

Planner claim (plan:M2, agent afffc580a87dd48c2): fixed by 72d229d and 245adee. Guarded by
`tests/test_settle_unknown_booked_twice.py`.

## Verdict: the finding does NOT reproduce on HEAD (617604c)

### What HEAD does
- `src/tbot/broker/webull.py` `_settle_unknown` (around line 1521): a terminal answer goes to `_record`
  only when `coid not in self._discovered_with_fills`. Otherwise it goes to
  `_recover(coid, key, replace(order, idempotency_key=_reconciled_key(coid), discovered=True, ...))`
  and then to `_recovered_answer(key, coid)`. `_recovered_answer` raises `BrokerError` when the order has
  fills. This is the guard the finding proposed.
- `reconcile()` (around line 2596) adds the coid to `_discovered_with_fills` in one case: the id is
  still in `_unsettled` and `_describe_foreign` returned it with fills. That is the finding's trigger
  (PARTIAL_FILLED while unsettled).
- `_forget_unsettled` clears `_discovered_with_fills`, so the set cannot outlive the register entry.

### Probe (written, run, then deleted)
The probe was `tests/test_probe_m2_recheck_1_2.py`, built on the `tests/test_unsettled_ghost_clears.py`
fixtures: the real `Engine._book_discovered` over a real `Portfolio`, and `submit` followed by
`apply_order`, as the engine does. It reproduces the finding's exact scenario, which the existing test
does not. The existing test uses CANCELLED 1/2. The finding uses FILLED 2/2.
1. Lose a quantity-2 order.
2. Reconcile sees PARTIAL_FILLED 1/2, and the book holds 1.
3. The same decision is re-submitted. The poll returns FILLED 2/2.
4. `apply_order` runs.
5. Two more reconciles run with history listing FILLED 2/2.

A variant ran the PARTIAL_FILLED reconcile twice before the re-submit.

HEAD result: both probes pass. The re-submit is refused (BrokerError) and the book holds 1.0.
The next reconciles show 2.0 and 2.0. `_seen_fills` holds only `venue-fill|webull|<coid>:0:1` and
`:0:2`. No second placement happened, and `KEY_2X` is not in `_by_key`.

Mutation: I reinstated the defect by making `_settle_unknown` always call `_record` (`if True:`).
Both probes then FAIL with "book 3.0 after resubmit, venue 2" and reconciles of 3.0 and 3.0. These are
the finding's own numbers. The existing test
`tests/test_settle_unknown_booked_twice.py::test_a_lost_order_settled_by_a_resubmit_was_booked_twice`
also fails under the mutation, with the book at 2.0 against 1. I restored the file with
`git checkout -- src/tbot/broker/webull.py`, and `git status` is clean apart from the probe, which I then
deleted.

### Commits
- `72d229d` "A lost order settled by a re-submit was booked twice". It first routed `_settle_unknown`'s
  terminal answers through `_recover`, and this is the commit that closed the finding. Before it,
  `72d229d^` `_settle_unknown` called `_record` at two sites.
- `245adee` narrowed that routing to `_discovered_with_fills` ids. This gives the current form, which
  still closes the finding. `git log -S _discovered_with_fills` names only 245adee.
- Both commits are ancestors of HEAD 617604c.

### Guarding test
`tests/test_settle_unknown_booked_twice.py::test_a_lost_order_settled_by_a_resubmit_was_booked_twice`.
It passes on HEAD and fails with the defect reinstated (checked above).
Gap: it covers the CANCELLED 1/2 variant and not the finding's FILLED 2/2 variant. Both fail under the
same mutation, so the existing test does guard the mechanism.

### Residual, separate from this finding (not a double booking)
The re-submit reads FILLED 2/2 after the 1/2 partial was discovered, and then order history does not
list the order. On HEAD the book stays at 1.0 against 2 at the venue: `reconcile` returned [1.0, 1.0]
in the probe. The second contract reaches the book only when history later lists the order. This is
the under-booking direction that 245adee's own message describes for the undiscovered case. It is not
survivors[1]'s over-booking, and I have not assessed its severity.
