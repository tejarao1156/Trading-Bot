# FU-2, round 2: what must be cleared (orchestrator)

Read the refusing verifier's notes in full: `docs/audit/fix-FU-2-verify.md`. Clear **all** of B1 and N1-N4.
The non-blocking items are required here: each is small, and each is a guard that passes when it should not.

1. **B1.** The tradeable-coverage figure must have a reader. Add `tradeable %d/%d` to the builder's per-cycle
   `webull_chain: hot ... warm ...` log line. Test:
   `test_the_tradeable_coverage_figure_was_computed_and_read_by_nobody` (caplog). Mutation-prove it by removing
   the field from the log.
2. **N1.** `tradeable` and `tradeable_answered` start as `None`, not `0`, on a cycle that did not compute them.
   Unknown is not zero. The log line prints them as unknown. Test:
   `test_a_refused_cycle_reported_zero_tradeable_instead_of_unknown`.
3. **N2.** Extend the F2.2 test, or add `test_the_preview_message_named_the_legacy_trading_variables`, so that
   reverting the `webull_preview.py` message fails a test.
4. **N3.** Anchor the script scan on `Path(__file__).resolve().parents[1] / "scripts"` and assert that at least one
   file was scanned. Test: `test_the_script_scan_passed_with_nothing_scanned`.
5. **N4.** Correct the docstring and commit-message prose about `_tradeable_band`'s reachability. The path is live
   through `_learn_deltas`.

Then ruff and the full suite, counted from junit, with every mutation re-proven.
