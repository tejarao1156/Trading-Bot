# Fix REST2-1: independent verification

- **Commit verified:** `6b07aa0` (on top of `e604503`, based on `20b69fe`).
- **Claims to fix:** BLIND-RUN-REST2 survivors 98, 99, 101, 102 and 104.
- **Verifier:** an independent verifier (Opus). I did not write this code. Every number below comes from a run in worktree `wf_4ee7c5cd-fcc-6`, checked out detached at `6b07aa0`.
- **Date:** 2026-09-24, after the close (about 19:40 to 20:10 ET). Load average was about 14 to 17, from sibling agents.
- **Where this file is:** the worktree isolation refused a write to the shared checkout's `docs/audit/`, so this file sits at the same relative path inside the verifier's worktree.

## Verdict: NOT SAFE TO MERGE (one blocking item)

| check | result |
|---|---|
| `ruff check src tests scripts` | **clean** ("All checks passed!") |
| Full suite, counted from `--junitxml` (`-p no:randomly`) | **5864 tests, 0 failures, 0 errors, 10 skipped.** This matches the commit message's first-run figure. |
| New tests, mutation-tested | **10 added. 9 guard. 1 is decorative** (B1) |
| Pre-existing tests the review-fix commit cites as mutation-proven | **3 of 3 confirmed** to fail with their defect put back |
| Call path from `tbot.app:main` to each fix | **traced**. All five fixes are on the live path (§3) |
| Ledger replay on one `mode=ro` copy | **ok.** Cash **934.5101**, 0 open, the same on base `20b69fe` source and on head. Live `/api/account` reports cash 934.5100552. The copy is deleted. |
| Merge tree against `base_tsla` (`bea9100`) | `git merge-tree` is clean, and no `src` file overlaps. The 24 affected test files on the simulated merge tree: **565 tests, 0 failures, 0 errors, 1 skipped** |
| Blocking items open | **1** (B1) |

---

## 1. Lint and full suite

- Ran `.venv/bin/python -m ruff check src tests scripts`. Result: `All checks passed!`
- Ran `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=…` on the worktree. pytest's `pythonpath = ["src", "."]` puts the worktree's `src` ahead of the editable install, which points at the main checkout.
- Counted from the XML: **5864** testcases, **0** `<failure>`, **0** `<error>`, **10** `<skipped>` (the skips include the xfails).

## 2. Mutation testing

I did this on a copy of `src` and `tests` in the scratch directory, never on the worktree, so the full-suite run could not be disturbed. `PYTHONDONTWRITEBYTECODE=1` rules out stale `.pyc` files.

For each case: the baseline passed, I put the defect back, I ran the named test, and then I restored the code. The whole set passed again after the restore.

| mutant (defect put back) | test | with the defect |
|---|---|---|
| 98: the gate clears on `resting is False` alone (the register is ignored) | `test_a_second_exit_is_never_sent_beside_a_lost_exit_that_actually_filled` | **FAIL** (guards) |
| 99: `_maintain_one` ignores `_exit_outcome_unknown` (`if occ in …` becomes `if False`) | `test_a_standing_sell_is_not_armed_beside_an_exit_whose_outcome_is_unknown` | **FAIL** (guards) |
| 99: the same mutant | `test_a_failed_exit_submit_does_not_lock_out_every_later_exit_while_a_standing_sell_is_armed` (rewritten) | **FAIL** (guards) |
| 99, other direction: `_maintain_one` always refuses (`if True`) | `test_the_standing_sell_arms_again_once_the_exit_resolves` | **FAIL** (guards) |
| 101: bare `"{key}:{i}"` in both `apply_order` and `record_order` | `test_a_remainder_the_submit_path_booked_partial_is_not_lost_to_a_later_reconcile` | **FAIL** (guards) |
| 101: the same mutant | `test_the_same_cumulative_reported_twice_through_apply_order_still_books_once` | pass. It is a counter-direction test (next row) |
| 101, idempotency: the `apply_order` key made non-deterministic (`…:{id(order)}`) | `test_the_same_cumulative_reported_twice_through_apply_order_still_books_once` | **FAIL** (guards idempotency) |
| review fix: `record_order` bare while `apply_order` is qualified | `tests/test_portfolio.py::test_replay_is_pure_and_reproducible` | **FAIL** (confirmed) |
| review fix: `apply_order` called even when `already_held` | `tests/test_a_second_round_trip_reused_the_first_exits_key.py::test_an_exit_that_booked_nothing_was_reported_closed` | **FAIL** (confirmed) |
| 102: the `and p.quantity > 0` filter removed | `test_a_stranded_short_is_not_marked_at_zero` | **FAIL** (guards) |
| 102, other direction: nothing is ever marked | `test_a_stranded_long_is_still_marked_at_zero_beside_a_short` | **FAIL** (guards) |
| 104: `curve = None` (no own-expiry test) | `test_r10_rejects_a_buyable_expiry_kinked_behind_an_unbuyable_front` | **FAIL** (guards) |
| 104, other direction: the own-expiry branch refuses **every** candidate (`if own_kink >= threshold` becomes `if True`) | `test_r10_still_allows_a_calm_expiry_beside_a_kinked_front` | **pass. DECORATIVE** (B1) |
| 104: the fallback's one-day window removed (`if front <= ctx.asof + 1 day` becomes `if False`) | `test_r10_still_rejects_the_original_one_day_case` | **FAIL** (guards) |

**Count for the 10 tests this group added:** 9 genuinely guard, and 1 is decorative. The 3 pre-existing tests the review-fix commit cites were all confirmed to fail with their defect put back.

## 3. Call path from `tbot.app:main`

- `app.main` (app.py:5370) calls `build()` (app.py:5519). `build` constructs `Engine(broker=_live_broker(...))` at app.py:5264. That is `WebullBroker` (app.py:288), which exposes `unsettled_legs` (webull.py:3246). Its `on_order=_on_order` (app.py:5291) calls `record_order` (app.py:5173).
- `app.main.run()` (app.py:5710) calls `Application.run` (app.py:1330), which calls `run_once` (app.py:1356, 1042), which calls `engine.tick` (app.py:1144). Inside `Engine.tick` (engine.py:883):
  - `_mark_the_unsellable` (engine.py:966): **survivor 102**, the long-only filter.
  - `broker.reconcile()` (engine.py:1149), then `_book_discovered` (engine.py:1169): `_unbooked_deltas` reads the qualified keys.
  - `_run_exits` (engine.py:1226): **survivor 98**. The gate asks `_sell_leg_unresolved`, which calls `broker.unsettled_legs`. This is also where the review fix sits: `booked_under` decides `already_held`, and `apply_order` is skipped when it is true.
  - `_maintain_protection` (engine.py:1262), then `_maintain_one` (engine.py:3409): **survivor 99**, the early return while the exit's outcome is unknown. It is reachable only with `protective_orders_enabled` on; live `/api/protection` was reported unarmed.
  - Entries: `_term_structure` (engine.py:1390) returns `(front, baseline, curve)`, then `_rule_context` (engine.py:1434) sets `RuleContext.iv_curve`, then `evaluate`, then `r10_event_guard`: **survivor 104**.
  - Entries, continued: `apply_order` (engine.py:1530, qualified key: **survivor 101**), then `Engine._record`, then `_on_order`, then `record_order` (qualified key).
- Boot: `build` calls `rebuild_portfolio`, which replays the stored keys verbatim, whatever their shape.
- No new `raise` in `src`. `_sell_leg_unresolved` catches exceptions and answers "unresolved".
- The three-tuple change to `_term_structure` has one production unpacker (`_rule_context`), plus `tests/test_halts_book_exits.py`, which is updated. `lab.py`, `intraday_exit_replay.py` and `scripts/measure_quote_overlay_effect.py` build `RuleContext` without `iv_curve`, so they take the fallback.

## 4. Ledger replay: ok

- I copied the live ledger once: `sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True).backup(...)` into `<worktree>/replay_ledger/tbot.sqlite3` (157,515,776 bytes). I removed `TBOT_*` and `WEBULL_*` from the environment.
- There are 53 fill rows. **All 53 carry the pre-fix bare key shape** (`…#n:i`), and none is qualified yet.
- `rebuild_portfolio(conn, 1000.0)` on head gave **cash 934.5101, 0 open**. On base `20b69fe` source (read from `git archive`) it gave the same, **cash 934.5101, 0 open**.
- `tbot.app.build({"TBOT_DATA_DIR": copy_dir, "TBOT_DRY_RUN": "1"})` was **ok** on head and on base, both with cash 934.5101 and 0 open. It logged the two expected ERROR lines: 3 known cross-venue simulator fills were skipped, and the desk halted at boot because no venue was armed. Nothing raised.
- A read-only `curl /api/account` returned cash 934.5100552 and 0 open, which matches to the cent.
- **Copy deleted:** `rm -rf <worktree>/replay_ledger`. That included `mirror_queue.db`, `trials.json` and the `-shm`/`-wal` files that `build()` wrote beside it.

## 5. Findings

### Blocking

**B1. The new R10 own-expiry branch has no test showing it leaves a legitimate trade alone.**

- `test_r10_still_allows_a_calm_expiry_beside_a_kinked_front` passes even when the new branch is mutated to refuse every candidate.
- The reason: its curve has only one expiry behind Friday (`NEXT_MON`), so `len(behind) < 2` skips the own-expiry test entirely. Friday then passes through the old fallback's window.
- So the direction the rules require for a guard that could refuse a legitimate trade (proof that it does not) has no test on the new code.
- Fix: add at least one more later expiry to that test's curve, for example `(dt.date(2026, 9, 30), 0.45)`, so that Friday is judged by the new branch. Then run the mutation again: `if own_kink >= threshold` becomes `if True` and must make the test fail.
- **Empirical mitigation (measured, not a substitute for the test).** I approximated `_term_structure` on the recorded option book (`~/.trading-bot/parquet`, read-only). That is 2,238,539 rows and 3,812 snapshots with at least two readings, from Nasdaq and Cboe. For each expiry I took the median `iv` of contracts within 2% of spot, at 0 to 45 DTE, without the `quotable()`/`is_standard` filters. Then I compared the old and new R10 on every snapshot and buyable expiry (DTE of 1 or more):
  - The pairs split as follows: both rules pass 39,512; both refuse 123; old passes and new refuses **84** (82 of them at DTE 1, and 83 of those snapshots on 2026-09-17); old refuses and new passes 0.
  - **All 23 real Webull entry fills with a snapshot in the preceding 30 minutes pass under both rules.** 2 fills had no snapshot. So the new branch would not have refused any trade this account actually made.

### Non-blocking, recorded (none traced to a live decision)

- **N1. Pre-fix ledger rows are not recognised by the new exact-match writers.** The review-fix commit says the two sides agree "by construction" across a restart. That holds only for rows written after the fix, and the live ledger's 53 rows are all bare-key rows. I ran a probe on a temporary database: `record_order` with the fill key rewritten to the pre-fix bare shape, then the same order again.
  - (a) After `rebuild_portfolio`, `apply_order(same order)` applied 1 and the quantity went **1 → 2**. On base it applied 0 and the quantity stayed 1. This is EC-86's own invariant ("replaying the same log into one portfolio twice changes nothing"), which `test_replay_is_pure_and_reproducible` checks only on a fresh ledger.
  - (b) `record_order(same order)` inserted a second fill row (`legacy-1:0` and `legacy-1:0:1`), and the next rebuild held quantity 2. On base: 1 row, quantity 1.
  - Reachability: the engine applies or records a previous process's order only if `broker.submit` hands one back. `WebullBroker` answers from in-memory registers (`_by_key`, `_recovered`, `_unsettled`), and those are empty after a restart. Engine keys also carry `market_date`, so only orders from the restart's own session could collide. The remaining route is the venue answering a re-placed duplicate client order id with the old filled order, which nobody has measured. A restart outside a session, with no further trading that session, cannot reach it.
  - `_unbooked_deltas`, `booked_under`, `_charge_the_entry` and `_not_this_cycles_order` all handle the bare shape correctly.
  - Suggested hardening, not required: have `apply_order` and `record_order` also treat an existing bare `"{key}:{i}"` as already booked. Add a test that replays a bare-key ledger and then re-applies and re-records the same order.
- **N2. `apply_order` books the cumulative quantity, not the change since the last booking, under a qualified key.** Probe: the same order applied at 1 of 2 and then at 2 of 2. Head gives quantity **3** (the venue holds 2). Base gives quantity 1. The fix swaps the latent under-booking of survivor 101 for a latent over-booking on this path.
  - Latent for the same reason survivor 101 was: `WebullBroker.submit` returns only terminal orders, and the exit path now skips `apply_order` when `already_held`. Reconcile books the change first, under the same `K:i:cumulative` key, so the two normally deduplicate.
- **N3. A contract can now stay unexited for the whole session.** Survivor 98 case (b) is an order that is CANCELLED with an unpriced fill and never settles. `unsettled_legs` keeps naming the contract for the rest of the session (the register is scoped to one session), so the exit is refused every cycle with an ERROR line. That is the conservative choice (the alternative was repeated SELL_TO_CLOSE orders on a sold lot), but the position is unexited until the next session or until someone steps in.
- **N4.** `r10_event_guard` now computes `min(leg.quote.expiry for leg in intent.legs)` first, so an intent with no legs would raise inside `evaluate`. Before, it returned ok when there was no term structure. No proposer builds a leg-less intent, and the candidate loop already walks `intent.legs` before `evaluate`.
- **N5.** The fix branch is based on `20b69fe`, not `base_tsla` (`bea9100`). The merge tree is clean. I did not run the full suite on the merged tree; I ran the 24 affected test files on it (565 tests, 0 failures, 0 errors, 1 skipped).

## 6. Cleanup

- I deleted the ledger copy, the probes, the in-worktree `.vtmp` copy, `.ruff_cache` and every `__pycache__` in the worktree. Before this file was written, `git status --porcelain --ignored` in the worktree was empty.
- This file is the only thing the verification leaves in the worktree.
- A sibling agent wiped the shared scratchpad during the run. My scratch artefacts went with it; the results above had already been captured from the runs.
- No order was placed, cancelled, amended or previewed. The live bot, `.env` and the plists were not touched. The only access to the live ledger was the one `mode=ro` backup.
