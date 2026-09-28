# G-VENUE-2 review response — BLOCKING finding cleared by evidence, no code change

HEAD checked: 4bfc7fb25c7d873e1108160588ef93f2b3859290 (worktree
wf_98ae16a7-fbc-4), `src/tbot/broker/webull.py` and `src/tbot/storage/trades.py`
unchanged from that commit -- `git status --porcelain --ignored` shows nothing
but caches both before and after this response.

## Finding (as recorded)

> **BLOCKING** -- the build commit is not green.
> Evidence: author-reported suite `{"tests":6717,"failures":1,"errors":0,"ruff_clean":true}`.
> Failure scenario: `safe_merge` refuses a red suite.

## What the commit itself already said

4bfc7fb's own message reported the same shape: "full suite 6717 tests/0
errors/1 load-flake (passes alone, unrelated to this change)". That claim is
the hypothesis under test here, not evidence on its own (CLAUDE.md's "the
report is a hypothesis; the verifier's run is the evidence").

## Re-run, this session

Two independent full-suite runs against the unmodified `4bfc7fb` tree
(`.venv/bin/python -m pytest -q -p no:randomly --junitxml=...`), back to back,
while several other build groups' suites were running concurrently on this
machine (the likely source of a load-flake):

| run | tests | failures | errors | skipped |
|---|---|---|---|---|
| 1 | 6717 | 0 | 0 | 12 |
| 2 | 6717 | 0 | 0 | 12 |

Both exited 0. Neither reproduced the reported single failure. `ruff check src
tests` is clean (repo-root `ruff check .` reports 33 pre-existing errors, all
in `docs/research/scripts/*.py` and the tracked root `test_selfcheck.py`,
none of them in this build group's files and none newly introduced --
confirmed by diffing against the parent commit 309f58c, where the same 33
errors are already present in the same files).

**Verdict: does NOT reproduce on this HEAD.** Consistent with a single
timing-bound flake under the concurrent load this machine was carrying at the
time of the original report (CLAUDE.md: "a timing-bound test that fails only
under load: re-run it alone and report both"), not a defect in G-VENUE-2's
own files. No source change was made or is warranted; `webull.py` and
`trades.py` are byte-identical to 4bfc7fb.

## Mutation proofs re-run this session

All six tests in `tests/test_g_venue_2_fees_and_order_events.py`, each
reinstating the exact defect its docstring names, run alone
(`pytest -q -p no:randomly tests/test_g_venue_2_fees_and_order_events.py`),
confirmed to fail under the mutant and pass once restored
(`git checkout -- <file>` after each; `git status` clean between mutations):

1. `test_venue_row_fees_are_booked_not_modelled` -- forced
   `venue_fee = None` in `WebullBroker._fills_from_row` (webull.py), reinstating
   the flat-per-side-model V4 bug. FAILED
   (`0.05750000000000001 == 0.05 ± 5.0e-08` on the buy row) under the mutant,
   PASSED restored.
2. `test_a_row_that_states_no_fee_still_falls_back_to_the_model_labelled` --
   changed `_venue_itemised_fee`'s `return total if stated else None` to
   `return total` (webull.py), reinstating "unknown is not zero" for an empty
   `fees` array. FAILED (`0.0 == 0.0575... ± 5.8e-08`) under the mutant,
   PASSED restored.
3. `test_reconcile_reported_a_standing_sell_that_never_filled` -- added
   `if described is not None and not described.fills: continue` before the
   existing branch in `WebullBroker.reconcile` (webull.py), reinstating a
   fills-gated reconcile loop. FAILED (`assert 0 == 1`) under the mutant,
   PASSED restored.
4. `test_reconcile_reported_a_lost_entry_that_never_filled` -- same mutant as
   (3), same file. FAILED (`assert 0 == 1`) under the mutant, PASSED restored.
5. `test_every_venue_order_has_an_order_event` -- added
   `if not order.fills: return False` at the top of `record_order`
   (trades.py), reinstating a fills-gated writer. FAILED
   (`assert record_order(...)` -> `False`) under the mutant, PASSED restored.
6. `test_a_working_standing_sell_also_gets_an_order_event` -- same mutant as
   (5), same file. FAILED under the mutant, PASSED restored.

After each mutation the file was restored with `git checkout -- <path>` and
`git status --porcelain --ignored` confirmed clean (caches only) before the
next mutation.

## Not re-verified in this response

- The live-ledger replay 4bfc7fb reported ($930.7900551999999 against
  `/api/account`) was not repeated here: it needs a fresh mode=ro copy of the
  live ledger, and no code changed that this build group owns, so the earlier
  replay still applies unchanged.
