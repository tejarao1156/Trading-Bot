# Fix REST2-1: independent verification

- **Commit verified:** `a09ad017963f8820be28445deb8ab528d4f63f06`. It was checked out detached in a verifier worktree. It merges base `0137184` (base_tsla) with the fix branch.
- **Survivors it claims to fix:** 98, 99, 101, 102 and 104 in `BLIND-RUN-REST2.json`. The fix also claims its own round-2 items N1, N2, N4 and B1.
- **Verdict: SAFE TO MERGE.** Nothing blocks the merge. Three items remain open and do not block it (section 6).
- **Where this file lives.** The shared checkout path could not be written from the isolated worktree, so this file is at `<worktree>/docs/audit/fix-REST2-1-verify.md`.

| check | result |
|---|---|
| `ruff check src tests scripts` | All checks passed |
| Full suite, counted from the junit XML | **tests=5931, failures=0, errors=0, skipped=10**, exit 0, 357 s |
| Import path | A probe test printed `tbot.__file__` = `<worktree>/src/tbot/__init__.py`. Pytest `pythonpath = ["src", "."]` resolves to the worktree |
| Added tests, mutation-proven | **13 of 13** fail with their defect reinstated and pass once it is restored. **0 decorative** |
| Changed existing test (`test_standing_sell_interlocks`) | Also fails under the survivor-99 mutation |
| Ledger replay on one `mode=ro` copy | **ok**. `rebuild_portfolio` gives cash 934.5101 with 0 open. `build()` is ok with the same cash and 0 open. Live `/api/account` reads cash 934.5100552 with 0 open. **Matches to the cent.** The copy is deleted |
| Call path from `tbot.app:main` | Traced for every changed function (section 3) |

---

## 1. What changed (`git diff base_tsla...HEAD`)

17 files changed: 1,012 lines added and 67 removed.

**Source files**
- `broker/base.py` adds `booked_delta`. It is the one convention for "what a growing cumulative still owes".
- `risk/portfolio.py`: `apply_order` now books only the delta, under the key `"{key}:{i}:{cumulative:g}"`.
- `storage/trades.py`: `record_order` writes that same qualified key and only the delta quantity. It reads the ledger's own existing keys to do so.
- `engine.py`:
  - The exit gate also asks `unsettled_legs()` about the SELL side (`_sell_leg_unresolved`).
  - `_place_protection` refuses while `_exit_outcome_unknown` holds the contract.
  - `_mark_the_unsellable` now marks only longs.
  - `_term_structure` returns the full curve as well.
  - `_rule_context` passes `iv_curve`.
  - The exit `already_held` check and the entry charge now use `booked_under` (a prefix match).
- `risk/rules.py`:
  - `RuleContext.iv_curve` is added.
  - R10 first tests the candidate's own expiry against what is priced behind it, then falls back to the old front/baseline test.
  - A leg-less intent now fails R10 instead of raising.

**Tests**
- 5 new test files, 13 new tests.
- 7 existing tests changed:
  - 5 only for the new key shape `:0` → `:0:1` or for the 3-tuple from `_term_structure`.
  - `test_standing_sell_interlocks`: its premise ("the maintain stage re-placed the standing sell") is inverted to "nothing is re-armed". The release-ordering assertion is removed because nothing is re-armed any more.

## 2. Mutation proof

The harness did three things for each mutation:
- It applied one exact-match textual mutation and asserted that the pattern matched exactly once.
- It ran the named test(s) clean, mutated and restored, counting results from junit.
- It restored the file from memory afterwards.

"t/f" below means tests run / failures.

| # | defect reinstated | test | clean | mutated | restored |
|---|---|---|---|---|---|
| M98 | exit gate clears on `resting is False` alone | `test_a_second_exit_is_never_sent_beside_a_lost_exit_that_actually_filled` | 1/0 | **1/1** | 1/0 |
| M98b | the unresolved register never lifts (`_sell_leg_unresolved` always True) | same test (its final "resumes once settled" assert) | 1/0 | **1/1** | 1/0 |
| M99 | the `_exit_outcome_unknown` refusal is dropped from `_place_protection` | `test_a_standing_sell_is_not_armed_beside_an_exit_whose_outcome_is_unknown` and `test_a_failed_exit_submit_does_not_lock_out_every_later_exit_while_a_standing_sell_is_armed` | 2/0 | **2/2** | 2/0 |
| M99b | the protection guard never lifts (`if True:`) | `test_the_standing_sell_arms_again_once_the_exit_resolves` | 1/0 | **1/1** | 1/0 |
| M102 | the `p.quantity > 0` filter is removed | `test_a_stranded_short_is_not_marked_at_zero` and `test_a_stranded_long_is_still_marked_at_zero_beside_a_short` | 2/0 | **2/2** | 2/0 |
| M102b | the sign is inverted (`p.quantity < 0`) | `test_a_stranded_long_is_still_marked_at_zero_beside_a_short` | 1/0 | **1/1** | 1/0 |
| M104 | the own-expiry curve test is disabled | `test_r10_rejects_a_buyable_expiry_kinked_behind_an_unbuyable_front` | 1/0 | **1/1** | 1/0 |
| M104b | the own-expiry test always refuses | `test_r10_still_allows_a_calm_expiry_beside_a_kinked_front` | 1/0 | **1/1** | 1/0 |
| M104c | the fallback one-day refusal is removed | `test_r10_still_rejects_the_original_one_day_case` | 1/0 | **1/1** | 1/0 |
| M104d | the leg-less guard is removed (`min()` of an empty sequence) | `test_an_intent_with_no_legs_raised_inside_r10` | 1/0 | **1/1** | 1/0 |
| M101 | `apply_order` goes back to the bare `"{key}:{i}"` and applies the raw fill | `test_a_remainder_the_submit_path_booked_partial_is_not_lost_to_a_later_reconcile` | 1/0 | **1/1** | 1/0 |
| M101b | the key is qualified by a sequence number, not by the cumulative | `test_the_same_cumulative_reported_twice_through_apply_order_still_books_once` | 1/0 | **1/1** | 1/0 |
| N1a | `booked_delta`'s bare-key branch ignores the bare key | `test_a_bare_key_ledger_was_booked_twice_after_a_restart` | 1/0 | **1/1** | 1/0 |
| N1b | `record_order` ignores the ledger's existing keys | same test | 1/0 | **1/1** | 1/0 |
| N2a | `apply_order` applies the raw cumulative instead of the delta | `test_a_cumulative_fill_was_booked_twice_under_a_qualified_key` | 1/0 | **1/1** | 1/0 |

**Wiring of the curve into the engine.** The mutation deletes `iv_curve=curve` from `_rule_context`. Under it the full suite gives 5931 tests with 1 failure, `test_no_rule_context_producer_leaves_a_rule_unable_to_evaluate`. So the engine really does hand the curve to R10, and that is guarded.

**Two code paths that no test guards.** Each was mutated in a copy of the tree and then the **full** suite was run, 5,931 tests each time:
- **`record_order` writes the raw cumulative instead of the delta** (`write_qty = fill.quantity`). The result was 0 failures. A direct probe measured the effect:
  - At this commit: `record_order` at 1-of-2, then at 2-of-2, then 2-of-2 again, writes 2 rows, and replay gives **qty 2**.
  - With the defect reinstated, replay gives **qty 3**.
  - This is the ledger half of round-2 item N2, and it sits on the boot replay path. The code at this commit is correct. No test catches it if it regresses. See N-A.
- **The exit path's `if not already_held:` guard is removed**, so `apply_order` is always called. The result was 0 failures.
  - The code comment says `test_an_exit_that_booked_nothing_was_reported_closed` catches this. It does not: it passes with the guard removed.
  - I traced why. `apply_order` itself now deduplicates through `booked_under(base)` and `booked_delta`. That treats a bare key as the whole cumulative, so re-applying an order that is already booked adds nothing. The guard is redundant and the comment's premise is out of date.
  - This is not a money defect. See N-B.

**Count:** 13 added tests. **13 guard, 0 decorative.**

## 3. Call path from `tbot.app:main`

The top of the path:
- `main` (app.py:5621) → `build()` (4312) → `_serve` or `_run_loop` → `Application.run` (1362) → `run_once` (1072) → `self.engine.tick(at)` (1176) → `Engine.tick` (engine.py:883).

`Engine.tick` then reaches each changed function as follows:
- **Survivor 102:** `tick` → `_mark_the_unsellable` (966) → the `p.quantity > 0` filter.
- **Discovery:** `tick` → `_book_discovered` (1169) → `_unbooked_deltas`, which now reads the qualified key `apply_order` writes (survivor 101). → `_record` → `on_order` (2770) → `app._on_order` (5415) → `record_order` (5423) → `booked_delta` on the ledger.
- **Entries:**
  - `tick` → `_term_structure` (1390), which now returns the curve → `_rule_context(term=…)` (1434) with `iv_curve` → `evaluate` → `r10_event_guard` (survivor 104).
  - The submit path: `broker.submit` → `portfolio.apply_order` (1530) → `booked_delta`. Then `_record` → `record_order`.
  - The entry charge and `_not_this_cycles_order` use `booked_under`.
- **Exits:** `tick` → `_run_exits` (1226) → the gate at 2449–2467, which calls `_sell_leg_unresolved` → `WebullBroker.unsettled_legs` (survivor 98). `already_held` and `apply_order` are at 2509–2526.
- **Protection:** `tick` → `_maintain_protection` (1262) → `_maintain_one` (3409) → `_place_protection` (3449) → the `_exit_outcome_unknown` refusal (3186, survivor 99). The same function is reached at entry through `_arm_protection` (3135).
- **Boot and replay:** `build` → `rebuild_portfolio` (app.py:5487). It still applies stored keys and quantities as they are, through `apply_fill`. Nothing in the replay path calls `apply_order`, `booked_delta` or `record_order`.

**New raises.** The fix adds none:
- `booked_delta` catches a `ValueError` on an unparseable tail.
- `_sell_leg_unresolved` catches every exception and returns True, meaning "still unresolved".
- R10's leg-less path returns a FAIL verdict instead of raising.

**The four "in sync" questions**
- **Writer:** `unsettled_legs` is written by `WebullBroker.submit` when an outcome is lost. It is cleared by `reconcile`, which runs at the start of every cycle, and it is bounded to the current session.
- **Reader:** the exit gate and the protection stage read it. Both block with a line in `result.errors`.
- **Restart:** `_exit_outcome_unknown` and `_unsettled` live in memory only. Across a restart the repository's "reconcile with the venue first" rule applies, and nothing here changes that.
- **Which venue:** `unsettled_legs` is asked of `self.broker`. A broker without the method, such as the simulator, returns False.

## 4. Ledger replay

- **The copy.** `~/.trading-bot/tbot.sqlite3` was opened **once**, as `file:…?mode=ro`, and copied with the sqlite backup API (158,904,320 bytes) to `<worktree>/replay_ledger/`. Imports were confirmed to come from the worktree's `src`, with a relative `PYTHONPATH=src`. The worktree has no `.env`, and the shell had no `TBOT_*` or `WEBULL_*` variables.
- **`rebuild_portfolio(connect(copy), 1000.0)`:** cash **934.5101**, 0 open. All 53 fill rows carry the pre-qualifier bare key shape.
- **`build({"TBOT_DATA_DIR": copy, "TBOT_DRY_RUN": "1"})`:** **ok**, with the same cash and 0 open. It logged the known boot ERRORs (3 cross-venue simulator fills skipped, and the desk halted at boot because no venue is armed). It did not raise.
- **Extra check for the fix's key-shape change.** After the replay, every one of the 53 recorded fills was presented again as its own order:
  - 50 were held in the book at boot and 3 had been refused as cross-venue.
  - Re-presented to `Portfolio.apply_order`: **0 re-applied**, cash unchanged at 934.5101.
  - Asked of `record_order`'s `booked_delta` ledger query: **0 new rows**.
  - So a restart over the live, all-bare-key ledger does not double-book under the new qualified keys.
- **Live `/api/account` (read-only GET):** cash 934.5100552, 0 open. This matches to the cent.
- **Deleted:** `replay_ledger/` (the copy, plus `mirror_queue.db`, `lessons.json` and `trials.json` that `build` wrote beside it), every probe and harness file, and `.ruff_cache`. Afterwards `git status --porcelain --ignored` in the worktree was empty, apart from this notes file.

## 5. Survivor 104 against real chains (requirement zero)

This checks whether R10 now refuses trades it should not.
- **Data:** all 3,817 stored snapshots in `~/.trading-bot/parquet/option_book`, 2026-09-16 to 09-24. I rebuilt the at-the-money curve per snapshot: standard TSLA quotes within 2% of spot, 0 to 45 DTE, median IV per expiry, which is how `assess_volatility` reads it. The front and baseline were built the way `_term_structure` builds them.
- **Rules compared:** the **real** head `r10_event_guard` and the base version, loaded from `git show base_tsla:src/tbot/risk/rules.py`. Each was run on every expiry with DTE ≥ 1.

| | count |
|---|---|
| judgements | 39,774 |
| refused by base R10 | 123 |
| refused by head R10 | 207 |
| refused by base only | **0** |
| refused by head only | **84** |

- **Where the 84 extra refusals fall:** all are on 2026-09-17.
  - 82 are the next day's (2026-09-18) expiry, at 1 DTE. For example, own IV 55.2% against 39.9%.
  - 1 is at 4 DTE and 1 at 15 DTE, both in the single 13:37:35Z snapshot.
- **Effect on recorded trades:** none. The ledger's entries on 09-17 bought the 09-21 expiry, at 13:53, 15:59 and 19:23 UTC. That expiry is refused by head only in the 13:37:35Z snapshot.
- **Why so many extra.** Code and documentation disagree, and this is not blocking (N-C). The docstring says the own-expiry test is "the same test, relocated". The code instead takes `statistics.median(sorted(behind)[:3])`, which is the three **lowest** IVs behind the candidate, not the next three expiries.
  - An earlier replication of the rule, with the baseline taken as the next three by expiry, refused 125. That is only 2 more than base.
  - So 82 of the 84 extra refusals come from choosing the lowest three. On 09-17 those refusals sit close to the threshold: kink 0.153 with the lowest three against 0.134 with the next three, and the threshold is 0.15.

## 6. Findings

### Blocking: none

### Open, not blocking
- **N-A. Test gap on the replay path.** `record_order` writing the delta rather than the raw cumulative has no guarding test.
  - Reinstating the defect leaves all 5,931 tests green, while replay turns a 1-of-2 then 2-of-2 order into qty 3.
  - Add one test, named after the mistake: record 1-of-2 then 2-of-2 on one key, `rebuild_portfolio`, and assert qty 2. It passes at this commit.
- **N-B. Out-of-date comment in engine.py around 2526–2551.**
  - The comment says `apply_order`'s dedup is an exact key match. It is not: it now uses the prefix via `booked_delta`.
  - It also says `test_an_exit_that_booked_nothing_was_reported_closed` catches removing the `already_held` guard. It does not.
  - The guard is harmless and redundant. Correct the comment, or drop the claim.
- **N-C. R10's baseline is the lowest three IVs behind the candidate, not the next three expiries.** It differs from its own docstring and from `_term_structure`'s `median(ivs[1:4])`.
  - Measured effect: 82 extra refusals out of 39,774 judgements, all 1-DTE on one day, and no recorded entry affected.
  - The owner should decide which baseline is intended and pin it with a two-way test.
- **Unchanged, noted only:** a same-key exit or entry reported again at a *larger* cumulative is still treated as "already held" on the exit path and the entry charge, because `booked_under` is a truthy prefix check. That is equivalent to base behaviour, not a regression. `WebullBroker.submit` returns only terminal orders.
