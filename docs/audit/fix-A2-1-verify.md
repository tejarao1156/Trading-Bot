# Fix A2-1: independent verification

Verifier: an independent agent. It did not write this fix. Run on 2026-09-23 (04:0x-04:30 CDT).
Commit under test: `52233d5` (detached). Branch: `4dc7d6e` -> `ae0fe13` -> `52233d5`.
Claims to fix: survivors 22, 24 and 29 in `docs/audit/BLIND-RUN-A-2026-09-22.json`.

Note on location: the harness would not let this agent write to the shared checkout's `docs/audit/`, so this file sits at the same relative path inside the verifier's worktree (`.claude/worktrees/wf_b82cd86a-f33-60/docs/audit/fix-A2-1-verify.md`). It is the only file in that worktree that differs from 52233d5.

## Verdict

**SAFE TO MERGE.** No check failed and nothing blocking is open. Two non-blocking notes are in section 7.

| check | result |
|---|---|
| `ruff check src tests scripts` at 52233d5 | All checks passed |
| Full suite at 52233d5 (counted from the junit XML) | **3924 tests, 0 failures, 0 errors, 9 skipped** (8 need the network or the ledger, 1 xfail explained in 5.3) |
| Full suite on the clean merge of base_tsla and 52233d5 (tree `50e3883`, not committed) | **4082 tests, 0 failures, 0 errors, 9 skipped**. Ruff clean |
| Tests added | 19 test functions (25 items with parameters). **19 of 19 mutation-proven, 0 decorative** |
| Call path from `tbot.app:main` | Traced, section 3. All three fixes are on the live cycle path. None is on a boot or replay path |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **OK / OK.** Cash 957.7500342, realised -40.00, reserve 110.0308972. Matches live `/api/account` to the cent |

## 1. What changed (`git diff base_tsla...52233d5`)

- `src/tbot/broker/base.py`
  - **#29.** `PlacedOrder.leaves_quantity` now counts, for each leg, the unsigned contracts that traded. It divides by the leg's ratio, takes the minimum across legs, and clamps the result to `[0, quantity]`. `filled_quantity` keeps its sign on purpose, and its docstring now says so.
  - **#22.** `resting_sell_on` also counts a row when `_contract_unknown(row, want)` is true. The expiry parser moved out of `_leg_occ` into `_expiry_date`. That function reads ISO, unpadded ISO, compact `YYYYMMDD`, and any of those followed by a time after `T` or a space. It returns `None` for a slash date, an epoch or an impossible date; it never guesses.
  - **#24.** `protection_from_rows` now takes stop, limit and quantity from `_numbers_of(row, state)`. That function reads only the lineage of the record whose own status set the state: its ancestors, the record, and descendants still in that state. When two sibling lineages disagree on a price, the price is `None`. When there are two lineages, the size is `None`. `order_records` is re-expressed through `_records_with_parents` and still walks the same records in the same order.
- Tests:
  - `tests/test_a_partially_filled_sell_reported_more_left_than_it_was_sent_for.py` is new, with 6 tests.
  - Sections 6 and 7 were appended to `tests/test_the_venue_nests_the_order_one_level_below_the_row.py`, with 13 test functions (19 items).

## 2. Suite and lint (numbers from junit XML, not from a summary line)

- The interpreter was `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`.
- A probe test confirmed that `tbot.broker.base` was imported from **this worktree's** `src`, because `pyproject` sets `pythonpath = ["src", "."]`. The same probe confirmed the merged-tree run imported the merged tree's `src`.
- At 52233d5: tests=3924, failures=0, errors=0, skipped=9.
- Merged with the current base_tsla via `git merge-tree --write-tree`, which gave no conflicts. The tree was extracted with `git archive` and run in place: tests=4082, failures=0, errors=0, skipped=9. This matters because base_tsla changed `simulator.py` (sizes are now capped per ratio, and NaN sizes are treated as unknown) since the branch point, and the new #29 tests drive `SimulatedBroker`. They pass on the merge as well.
- `ruff check src tests scripts` is clean at 52233d5 and on the merged tree.

## 3. Call path from `tbot.app:main`

`main` (app.py:4702) -> `build()` (app.py:3647, engine at :4603) -> `run_once` / `_run_loop` / `_serve` -> `Application` cycle -> `engine.tick` (app.py:1055; engine.py:761)

- **#22 `resting_sell_on`, which now also uses `_contract_unknown` and `_leg_occ`/`_expiry_date`.** It is reached two ways:
  - `tick` -> `_maintain_protection` (engine.py:1094, inside try/except) -> `_maintain_one` (:2953, inside try/except) -> `broker.protect` (:2814) -> `WebullBroker.protect` -> `resting_sell_on` (webull.py:1889). A True here refuses the protective placement.
  - `tick` -> `_run_exits` (:1973) -> `_nothing_else_rests` (:3146) -> `_resting_on_contract` (:3159, inside try/except, with `None` meaning "wait") -> `WebullBroker.resting_sell_on_contract` (webull.py:2057) -> `resting_sell_on` (:2080). A True here holds the exit for one cycle, with a stated reason.
  - The simulator has no `resting_sell_on_contract`, so for the simulator the exit proceeds exactly as before.
- **#24 `protection_from_rows` -> `_numbers_of`.** It is reached through `_maintain_one` / `_protection_reading` -> `broker.protection_state` (engine.py:2574, :2614) -> `WebullBroker.protection_state` -> `protection_from_rows` (webull.py:2114). It is also reached through `reprice_protection` (engine.py:3027) -> webull.py:2312. The reading is published to `engine.protection[occ]`, which the dashboard shows. The ratchet gate reads `stop_price` and the replace reads `quantity`.
- **#29 `leaves_quantity`.** `tick` -> submit -> `_cancel_remainder` (engine.py:1325 and :2164) -> the `log.warning` at :2351. That log line is the only reader in `src` and `scripts`. `filled_quantity` is unchanged, and its readers (webull.py:2772, :3016) already take `abs()`.

**Boot and replay.**
- A grep of `build()` (app.py:3647-4702), `rebuild_portfolio` (storage/trades.py:575), every `reconcile()` and `web/api.py` finds no call into `resting_sell_on`, `protection_from_rows`, `_numbers_of` or `leaves_quantity`. The one hit in `api.py` is a comment.
- None of the new code raises. `_expiry_date` catches the `ValueError` from `dt.date`. `_contract_unknown` only does set arithmetic. `_numbers_of` reads indices it has already built, and `min(..., default=0)` covers an intent with no legs. Both call sites are wrapped in the engine's per-stage try/except regardless.
- The pre-existing `raise ValueError` for a blank contract or coid is unchanged.

**Upstream and downstream.**
- *Writer:* the rows come from `WebullBroker._read_open_rows` (`list_order_open`). It is called inside `protect`, `resting_sell_on_contract` and `protection_state` on every cycle that holds a position.
- *Reader:* `engine.protection[occ]`, shown on the dashboard, plus the protect and exit gates. `leaves_quantity` appears only in the cycle log.
- *Restart:* nothing new is persisted. Every value is recomputed from the venue's rows on the next cycle.
- *Venue:* `protection_from_rows(..., venue=self.venue)` carries the venue on the reading. The simulator never reaches #22.

## 4. Mutation proofs

Method:
- A script rewrote `src/tbot/broker/base.py` for each mutation, ran both test modules (53 items) with junit XML, and parsed each testcase's result.
- It then restored the file byte for byte, and asserted the restore.
- The clean run had 0 failures of 53.

| mutation (defect reinstated) | named tests that failed |
|---|---|
| **#29 original defect**: `intent.quantity - filled_quantity` | **all 6** #29 tests |
| `quantity + filled_quantity`, the obvious wrong repair | 5: spread, ratio, combo, buy/sell symmetry, overfill |
| ratio division removed | `test_a_ratio_leg_was_counted_in_contracts_not_in_units_of_the_order` |
| clamp removed | `test_an_overfilled_order_reported_less_than_nothing_left_or_more_than_it_was_sent_for` |
| `max` instead of `min` across legs | ratio, `test_a_combo_with_one_leg_short_of_the_other_was_counted_as_filled` |
| `abs()` dropped | all 6 |
| **#22 original defect**: old skip line plus old `split("-")` parser | 12 items: all 3 of `..._expiry_the_parser_could_not_spell...`, all 5 of `..._could_not_rebuild...`, `..._orders_field_that_is_not_a_list...`, `..._unpadded_expiry_was_rebuilt...`, `..._unreadable_sell_on_another_underlying...`, `..._a_stock_sell_on_the_same_underlying...` |
| old skip line only | 8 items: the 5 `could_not_rebuild`, `orders_not_a_list`, `another_underlying`, `stock_sell` |
| old parser only | the 3 `could_not_spell`, `could_not_rebuild[2026-02-30]`, `unpadded_expiry` |
| root narrowing removed (requirement zero) | `test_an_unreadable_sell_on_another_underlying_blocked_this_one` |
| instrument-type exclusion removed (requirement zero) | `test_a_stock_sell_on_the_same_underlying_blocked_every_option_exit` |
| a fully read contract no longer rules a row out | `test_the_live_book_still_claims_only_its_own_contracts`, the 3 `could_not_spell`, and the pre-existing `test_a_sell_on_a_contract_the_book_does_not_hold_is_not_claimed` |
| an unknown contract counts as a sell before the side is read | `test_an_unreadable_buy_was_read_as_a_sell_on_the_lot` |
| an unknown contract counts as a sell before the state filter | `test_an_unreadable_finished_sell_was_read_as_one_still_resting` |
| `09/25/2026` guessed as MM/DD | `could_not_rebuild[09/25/2026]`, `unpadded_expiry` |
| **#24 original defect**: `number_of_row` from the first record | `test_a_dead_sub_orders_prices_were_published_as_the_working_ones`, `test_the_numbers_of_a_filled_reading_came_from_the_record_that_filled`, `test_two_working_sub_orders_that_disagree_published_one_of_them` |
| lineage without ancestors | `test_a_status_on_the_leg_lost_the_prices_on_the_order_above_it`, plus the pre-existing `test_the_top_level_stopped_winning_once_the_reader_descended` |
| first sibling wins (no agreement check) | `test_two_working_sub_orders_that_disagree_published_one_of_them` |
| size still published across two lineages | `test_two_working_sub_orders_that_disagree_published_one_of_them` |
| descendant filter drops the `effective[i] is state` condition | **none** (see 7.2) |

Per-test tally (functions):
- **15 fail on the reinstated original defect.** These are the 6 #29 tests, 6 #22 tests, and 3 #24 tests.
- **4 are requirement-zero guards in the other direction.** They pass on the original defect by design, and each fails on a named over-broad version of the fix:
  - `unreadable_buy` fails when the side check is skipped.
  - `unreadable_finished_sell` fails when the state filter is skipped.
  - `live_book_still_claims_only_its_own_contracts` fails when a fully read contract no longer rules a row out.
  - `status_on_leg_lost_the_prices` fails when ancestors are dropped from the lineage.
- **19/19 guard. 0 decorative.** The author's commit 52233d5 lists the same mutation classes. I re-ran them independently rather than relying on that list, and every class reproduced.

## 5. Other observations

1. **Replay.** Source `~/.trading-bot/tbot.sqlite3` was opened `?mode=ro` and copied **once** with the sqlite backup API into `<worktree>/.vtmp/replay_data/` (120,569,856 bytes).
   - Setup: `TBOT_DATA_DIR` pointed at the copy, and this was asserted against `sqlite_path`. `TBOT_ALLOW_WEBULL` and `OPENROUTER_API_KEY` were set but left empty. `app._WEBULL_ARMED_AT_START` was False. `socket.connect` was blocked. There is no `.env` in the worktree. `tbot.__file__` was asserted to be inside the worktree.
   - `rebuild_portfolio`: OK, with cash 957.7500341999998, realised -40.00000000000004 and reserve 110.0308971999998.
   - `build()`: OK. It logged "replayed 46 fills from the ledger: cash $957.75, 0 open". It also logged the two ERROR lines that earlier verifiers recorded: "replay skipped 3 cross-venue fill(s)" and "DESK HALTED AT BOOT", which is expected with the venue disarmed. Neither comes from this change.
   - A read-only `curl /api/account` returned cash 957.7500341999998, reserve 110.0308971999998 and realised_pnl -40.00000000000004, which agrees to the cent.
   - The build's writes (checkpoint, lessons, trials, mirror queue) went into the copy's directory. The copy was **deleted**.
2. **Live bot untouched.** There was no restart and no Webull call; the only request was read-only curl to `/api/account`. `.env` and the plist were not edited.
3. **Stale-marker check.** `tests/test_broker.py::test_filled_quantity_does_not_cancel_out_on_a_spread` is a non-strict xfail. Its marker asks whoever fixes `base.py` to delete it on XPASS. It still **xfails**, correctly: it asserts `filled_quantity == 1` on a 1x1 spread, and this fix deliberately keeps `filled_quantity` as the signed sum. Its `leaves_quantity == 0` half would now pass. The marker's reason text is partly out of date, because `leaves_quantity` no longer claims the whole order is working. Worth a one-line edit at some point; it is not a blocker.

## 6. Hygiene

- Every probe, the mutation harness, the junit XML, the merged-tree extract, the ledger copy, `__pycache__` and `.ruff_cache` were deleted.
- Before this notes file was written, `git status --porcelain --ignored` in the worktree printed nothing, and HEAD is `52233d5` detached.
- No branch was moved, merged, rebased or pushed. The only commit object created was the dangling tree from `merge-tree`, which nothing references.

## 7. Non-blocking notes (not refusals to merge)

1. **Fail-closed reach of #22 was not verified against a real row.** An open SELL row whose contract cannot be read and whose root matches (`TSLA`) now holds every TSLA exit, one cycle at a time, and refuses every TSLA protective placement for as long as it rests. This is the asymmetry the docstring promises, and it is bounded two ways:
   - The row must also be open and a SELL. Tests prove this in both directions.
   - An `instrument_type` of EQUITY/STOCK/ETF on any record rules the row out.

   The recorded live option rows carry `instrument_type: "OPTION"` at order level, and `test_the_live_book_still_claims_only_its_own_contracts` passes on them unmodified. What was **not verified**: the shape of a real Webull *equity* order row. If an operator's hand-placed TSLA share sell arrived with no `instrument_type` field and no option field at all, it would read as an unknown option contract on the TSLA root and hold option exits while it rests. The consequence is delayed exits with a stated reason, not a wrong order. Recording one real equity row would settle it.
2. **One sub-rule of `_numbers_of` has no test.** The docstring says descendants are read only if "no status word of their own has taken [them] out of that state". Removing that condition (`effective[i] is state`) fails no test in either module. This is an untested clause, not a decorative test. The case it covers is a child record with its own non-winning status that also holds a number its ancestors lack, and no recorded row has that shape.
