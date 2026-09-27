# REST2-1b: close the REST2-1 verifier's open items (orchestrator)

Source: `docs/audit/fix-REST2-1-verify.md` §6. REST2-1 is merged; this is a small follow-up on the same files.

1. **N-A (money path, test gap).** `record_order` writes the delta, not the raw cumulative, and nothing guards it:
   reinstating `write_qty = fill.quantity` leaves all 5,931 tests green, while replay turns 1-of-2 then 2-of-2 into
   qty 3. Add `test_the_ledger_booked_a_cumulative_fill_twice_on_replay`: `record_order` at 1-of-2, then 2-of-2,
   then 2-of-2 again on one key, then `rebuild_portfolio`, and assert qty 2. Mutation-prove it with that exact
   reinstatement.
2. **N-B.** Correct the comment in engine.py (around lines 2526-2551). `apply_order`'s dedup is the `booked_delta`
   prefix rule, not an exact key, and `test_an_exit_that_booked_nothing_was_reported_closed` does not guard removal
   of the `already_held` guard. Keep the guard (it is harmless) and say it is redundant, or remove it with a test
   that proves exits still book correctly. Do not leave a comment that claims a guard a test does not provide.
3. **N-C, architect's decision (2026-09-24).** R10's own-expiry baseline is the median of the **next three expiries
   behind the candidate, by expiry date**. That matches its own docstring ("the same test, relocated") and
   `_term_structure`'s `median(ivs[1:4])`. It is **not** the three lowest IVs, which biases the baseline down and
   produced 84 extra refusals on 9/17. Pin it with a two-way test:
   `test_r10_baselined_on_the_lowest_ivs_not_the_next_expiries`, which fails under both the lowest-three rule and a
   next-one rule. Re-run the verifier's real-chain comparison (all stored snapshots) and report the refusal counts
   against base.

Files: `src/tbot/engine.py` (comment only unless the guard is removed), `src/tbot/risk/rules.py`,
`src/tbot/storage/trades.py` (only if item 1 needs a code change; it should not), plus tests. Then ruff and the full
suite, counted from junit.
