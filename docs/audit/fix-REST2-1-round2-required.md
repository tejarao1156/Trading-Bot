# REST2-1, round 2: what must be cleared (orchestrator, 2026-09-24 21:10 ET)

Read the refusing verifier's notes in full first: `docs/audit/fix-REST2-1-verify.round1.md` (the same file as `fix-REST2-1-verify.md`). This round must clear
**all** of the following. Its §5 lists N1, N2 and N4 as non-blocking; they are made **required** here, because this
group is on the money path (portfolio booking). A fix that swaps a latent under-booking for a latent over-booking
is not done.

1. **B1 (blocking): the decorative test.** Give `test_r10_still_allows_a_calm_expiry_beside_a_kinked_front` a curve
   with at least two expiries behind Friday, so the new own-expiry branch judges it. Re-run the mutation
   (`if own_kink >= threshold` becomes `if True`) and watch the test fail.
2. **N1: re-applying one order after a restart doubles the quantity.** `apply_order` and `record_order` must treat
   an existing pre-fix bare key `"{key}:{i}"` as already booked. All 53 live ledger rows carry that shape.
   Test: `test_a_bare_key_ledger_was_booked_twice_after_a_restart`. It replays a bare-key ledger, then re-applies
   and re-records the same order. The quantity and the fill count must not change.
3. **N2: `apply_order` books cumulative quantity instead of the change.** The same order applied at 1 of 2 and then
   at 2 of 2 must hold 2, not 3. Test: `test_a_cumulative_fill_was_booked_twice_under_a_qualified_key`.
4. **N4: a leg-less intent can now raise inside `evaluate`.** `r10_event_guard` must refuse cleanly with a rule
   code, never raise. A cycle never raises. Test: `test_an_intent_with_no_legs_raised_inside_r10`.
5. **N5.** Bring the commit onto current `base_tsla` (`bea9100` or later), and run the **full** suite on the result,
   not only the affected files.

Each test is named after the mistake and mutation-proven. Then ruff and the full suite, counted from junit.
