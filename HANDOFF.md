# HANDOFF: LONG-TERM-PROFIT-FLOOR (builder, 24 Nov 2026)

Branch `ll/p24-profit-floor` from `c349e90f`. Commits (oldest first): `0035e617` tests first (red), `95077fca` the build, `5cbd23c8`
the two hunk patches, and the commit that adds this file. Worktree `~/tbot-wt/p24-profit-floor`. No merge, no push, no restart, no
setting, no CLAUDE.md edit, no request to Webull, no read of a credential file or of the live ledger.

## 1. What changed

One rung (7a) in `long_term_exits.decide`, after the same-day rung and before the final hold, so it can only turn a HOLD into a sale.
An ARMED lot (a fresh printed bid has been at or above +10% of the price paid) is sold at the first later fresh printed bid at or
below the price paid (level 0.0). Reason `long_term_profit_floor` (not `long_term_floor`): not must-fill, not in either re-buy cool-off
set. Fresh printed bid only (the very `fresh_printed_bid` and 30 s bound `decide` uses), `EDGE_TOLERANCE` at both edges. New keyword
`floor_peak` on `decide` (`None` is inert: every other caller is unchanged). The engine keeps the memory (`Engine._profit_floor_peaks`,
key `(venue, contract, fill time)` like `_loser_peaks`), updated only from fresh printed bids, only for a `long_term` lot, only while the
switch is exactly `True` and the profile exactly `paper`; pruned with the other two memories; **lost and NOT re-derived at a restart**
(INFO line once for a lot opened before the process started; the boot line says it). Three keys with bounds, a strict level-below-arm
relation, `LONG_TERM_PROFIT_FLOOR_PINNED` (prod off at every door), `LONG_TERM_PROFIT_FLOOR_ROLLBACK` (kept by `standing_rollback_rows`),
a boot line, a Switches text. `DEFAULTS["long_term_stop_fraction"]` stays 0.20 (the 15% is the settings row).

Readers (brief section 5): the parameter-candidate exit test passes `floor_peak` (context field, filled from the lot's snapshot in
`app.py`); the lot's exit snapshot carries `floor_peak`; the exit look (`exit_detail`) carries `| profit floor: armed (...)` or `not armed (...)`
AFTER the unchanged HOLD head; the manual-Sell verdict line reads the memory read-only; `interpret.long_term_profile_for` says the floor is
off (a replay has no memory); `long_term_decide_fn` passes none; the council rulebook text; the trade book gets clause V13 (ranked beside
V1 to V3); the page labels the reason and `/api/positions` serves `profit_floor_enabled`, `profit_floor_arm_price`, `profit_floor_price`
(the lot row draws them); `docs/long-term.md` section 4c; `rules/seed/NOTES.md` says the control differs from the live strategy twice.

## 2. Files

Source: `src/tbot/paper_trading/risk/long_term_exits.py`, `src/tbot/paper_trading/compute/long_term.py`, `src/tbot/engine.py`,
`src/tbot/app.py`, `src/tbot/config.py`, `src/tbot/storage/config_table.py`, `src/tbot/learning/parameter_candidates.py`,
`src/tbot/learning/long_term_profit_floor_boot.py` (new), `src/tbot/shadow_learning/rules/interpret.py`, `src/tbot/web/api.py`,
`src/tbot/web/static/index.html`, `src/tbot/llm/strategy_rulebooks.py`, `src/tbot/research/trade_book.py`, docstrings only in
`src/tbot/research/intraday_exit_replay.py` and `src/tbot/research/practice_splits.py`. Docs: `docs/long-term.md`, `rules/seed/NOTES.md`.
Hunks: `hunks/engine-py-profit-floor.patch`, `hunks/app-py-profit-floor.patch` (both `git diff c349e90f`; `git apply --check` clean against
a plain export of `c349e90f`). New tests: `tests/test_long_term_profit_floor_decide.py`, `_engine.py`, `_config.py`, `_dependencies.py`.

## 3. Tests (names after the mistake; the lists are the files above) and results

New: 22 (decide) + 23 (engine) + 28 (config) + 18 (dependencies) = 91 tests, all pass (`decide` file is slow, about 60 s: two grids of 12,096 inputs and integer-cent sweeps).
Existing files run on the final tree (PYTHONPATH=src, `tbot.__file__` inside the worktree), in four batches:

| batch | what | result |
|---|---|---|
| A | every `test_long_term*`, `test_parameter_candidates*`, `test_engine_long_term*`, `test_a_bid_at*`, `test_a_mark_at*`, `test_positions_panel*`, trade book, rulebooks, `test_rule_interpreter`, seed notes, floor-ride, decision parity, `test_p21*`, `test_config*` (109 files) | 1,797 passed; 7 failed, 5 errors: see below |
| B | every `*rollback*`, `*cannot_reach*`, `*boundary*`, `*import*`, `*segregat*`, `test_night_21_nov_claude_md_entries`, `test_nothing_reads*` (33 files) | 553 passed, 2 skipped |
| C | `test_exit*`, `test_eod_review*`, `test_rule_*`, held read, manual close, switches, page render and lock tests, `test_od_arms*` (129 files) | 3,233 passed, 1 failed (fixed, below) |
| D | the other files that name `long_term_lot`, `last_exit_look`, `LongTermProfile`, `profile_from_config`, `_SWITCH_WHAT`, rulebooks, trade book (35 files) | 951 passed |

The failures and what was done:
* `test_long_term_council_proposal_endpoints.py` (5 failed, 5 errors): **pre-existing, not this build.** Identical on a plain export of
  `c349e90f` (5 failed, 5 errors, run in the scratchpad): the test guard refuses a `sqlite3.connect` of `~/.trading-bot/mirror_queue.db`.
* `test_long_term_entry_read.py::test_the_engine_priced_nothing_from_the_proposers_module`: the engine may not name
  `paper_trading.compute.long_term` (G2 M4 lesson). Fixed in the build: `long_term_exits.profit_floor_profile(config)` (a lazy import there,
  as `decide` has) and the engine calls that.
* `test_manual_close_engine_short_circuit.py::test_the_control_a_long_term_lot_really_is_routed...`: compared the whole exit look to the
  fake decision's text; the look now carries the floor sentence after ` | `. Changed to compare the head.
* My own `test_a_replay_decision_sold_on_the_floor` (a source scan that my docstring tripped): rewritten as an AST check of the call.

Existing pinned tests changed, each with its reason in a comment: `tests/test_long_term_same_day.py` (the enum set gains `PROFIT_FLOOR`),
`tests/test_rule_interpreter.py` (a rule's profile equals the live one except the floor, which is off), `tests/test_review_trade_book.py`
(`CLAUSE_IDS` V1 to V13 and the priority tuple), `tests/test_manual_close_engine_short_circuit.py` (above).
`ruff check .` at the root: clean. `scripts/validate_requirements.py --dead`: exit 0. Not run: the full suite (by instruction).

## 4. Mutation check (defect put back in a copy of the source, the named tests run, source restored; 45 mutants, 45 caught)

The table lists the mutant and the named tests that failed (full lists in the scratchpad `mutants2.out`, `mutants3.out`, `mutants4.out`).

| mutant | tests that fail |
|---|---|
| floor overrides the stop's label | `test_a_bid_through_the_stop_was_labelled_a_floor_sale`, `test_the_floor_changed_a_sale_that_already_had_its_own_label`, `..._kept_their_labels_for_an_armed_lot_through_the_engine` |
| floor ahead of the same-day sale | `test_a_same_day_sale_inside_the_flatten_window_was_labelled_a_floor_sale` (and `_through_the_engine`), the grid test |
| arm edge without the tolerance / floor edge without it | `test_a_bid_at_exactly_the_arm_edge_did_not_arm_the_lot` / `test_a_bid_at_exactly_the_floor_level_missed_the_floor` |
| every lot counts as armed | `test_a_lot_that_never_reached_the_arm_was_sold_by_the_floor` (and `_through_the_engine`), the arm-edge test |
| main bid ignores its age | `test_the_floor_sold_off_a_stale_or_modelled_bid[kw1]`, `[kw3]` |
| peak raised by a stale bid | `test_a_stale_quote_armed_a_lot`, `test_a_stale_held_history_quote_armed_a_lot`, `test_the_peak_was_raised_by_a_stale_or_modelled_bid` |
| switch ignored in `decide` | `test_the_floor_off_returned_a_different_verdict_than_before_the_floor_existed` |
| unknown peak read as armed | `test_the_floor_ran_with_no_peak`, the grid test, `test_a_floor_state_was_kept_with_the_switch_off` |
| floor in the profit cool-off sets / in the engine's union | `test_the_floor_was_filed_as_a_profit_sale`, `test_the_floor_reason_was_filed_as_a_profit_sale`, `test_a_floor_sale_was_bought_back_in_the_same_tick` |
| floor a must-fill reason | `test_a_floor_sale_went_out_as_a_must_fill_offer`, `test_the_floor_reason_was_not_a_member_of_the_shared_enum_or_a_must_fill_reason` |
| reason named `long_term_floor` | `test_a_lot_up_ten_percent_and_back_at_its_price_paid_was_held`, `test_the_loop_filed_a_break_even_sale_as_a_profit_sale`, the engine tests |
| reason without the `long_term_` prefix | `test_the_floor_exit_was_not_attributed_to_long_term_by_the_ledger_view`, `test_every_long_term_exit_reason_is_one_the_view_attributes` |
| memory kept with the switch off / second lock without the profile | `test_a_floor_state_was_kept_with_the_switch_off`, `test_the_prod_profile_floor_second_lock_read_the_wrong_key` |
| memory never pruned | `test_a_reopened_contract_inherited_the_peak` |
| restart invents an armed lot | `test_a_restart_invented_an_armed_lot` |
| engine hands the memory a stale age / does not pass the peak | `test_a_lot_armed_by_a_held_read_was_not_armed`, `test_a_lot_up_ten_percent_and_back_at_its_price_paid_was_held_through_the_engine` |
| manual verdict line writes the memory / ignores it | `test_a_manual_sell_cycle_wrote_the_floor_memory` / `test_a_manual_sell_read_the_floor_as_its_decision` |
| look text before the hold head | `test_the_hold_text_changed_for_a_lot_the_floor_did_not_touch` |
| an order site added | `test_the_floor_build_added_an_order_site` |
| snapshot without the peak / candidate without it / app context without it | `test_the_snapshot_did_not_carry_the_floor_peak` / `test_the_candidate_test_ignored_the_floor_the_live_lot_ran` / `test_the_app_built_the_candidate_context_without_the_floor_peak` |
| replay hands `decide` a memory | `test_a_replay_decision_sold_on_the_floor` |
| rule profile keeps the floor on | `test_a_rule_profile_ran_the_floor_in_the_replay` |
| boot report never called | `test_the_boot_never_reported_the_floor`, `test_the_boot_log_said_nothing_about_the_profit_floor` |
| frozen config without the key reads ON | `test_a_frozen_config_from_before_the_floor_turned_it_on` |
| level at or above the arm accepted / relation removed | `test_an_arm_at_or_below_the_level_was_accepted` |
| prod pin removed | `test_a_prod_profile_ran_the_floor[...]`, `test_a_real_money_venues_credentials_ran_the_floor` |
| rollback row not kept | `test_the_floor_rollback_row_was_deleted_by_the_remedy_the_sync_tool_prints` |
| settings bound of the arm differs | `test_the_floor_ranges_differ_between_the_three_doors` |
| switch text removed | `test_a_served_switch_had_no_description` |
| V13 ranked last / page label / rulebook / positions payload | `test_the_floor_clause_was_dropped_by_the_cap_before_a_cost_clause` / `test_the_floor_reason_had_no_label_on_the_page` / `test_the_rulebook_text_omitted_the_floor` / `test_the_positions_payload_named_no_floor_trigger` |

One mutant survived the first run (the manual-Sell verdict line writing the memory): the first version of the test used a bid under the
stored peak. `test_a_manual_sell_cycle_wrote_the_floor_memory` (a higher bid in the manual cycle) was added and then caught it.

## 5. Order sites

`broker.submit(` and `OrderIntent(` (text counts, `tests/test_long_term_profit_floor_engine.py`): engine.py 3 and 2 before, 3 and 2
after; app.py 0 and 4 before, 0 and 4 after. The floor sale is a decision of `decide` that goes into the existing SELL leg, the same
`exit_limit` (3 ticks under the printed bid; the tick above $3 is a nickel), the same retry and release checks.

## 6. Bot-loaded, settings keys, boot line

Bot-loaded: yes (engine, app, config, exits, page, api). The sidecar loads none of it. Restart needed; the 06:00 restart loads what is on
disk. New keys `long_term_profit_floor_enabled` (True), `long_term_profit_floor_arm` (0.10), `long_term_profit_floor_level` (0.0): no stale
settings row can exist, nothing to clear. The numbers are read once at boot like the stop. Every frozen-config hash moves (three new
DEFAULTS keys; the pins of the opening-drive arms need their pin step again before registration; the stored fixture keeps those tests green).

Boot line (INFO, once per start, after the gate-first line):
`long_term profit floor: ON. A long_term lot is armed once a fresh printed bid has been at or above +10% of the price paid. An armed lot is
sold at the first later fresh printed bid at or below +0% of the price paid (break-even). It is not a give-back from the peak, it is not a
must-fill offer and it is not a profit sale. It only turns a hold into a sale: the target, stop and same-day sale are unchanged and keep
their own labels. The engine arms a lot only off a fresh printed bid. A restart forgets which lots were armed and does not work it out
again: a lot is armed again by the next fresh printed bid at the arm level. Paper only: a prod profile keeps it off. To stop it, set
long_term_profit_floor_enabled to false and restart. Values and sources: long_term_profit_floor_enabled=True [default],
long_term_profit_floor_arm=0.1 [default], long_term_profit_floor_level=0.0 [default]`
Go-live check: that line, no ERROR, and `/api/positions` for a `long_term` lot shows `profit_floor_arm_price` and `profit_floor_price`.

## 7. Revert order tried on a scratch clone

`git revert --no-commit 5cbd23c8 95077fca 0035e617` (newest first; with the commit that adds this file first of all) on a clone of the branch:
clean, and `git diff c349e90f` is empty afterwards. The settings-row rollback needs no revert: `long_term_profit_floor_enabled` false, restart.

## 8. Findings against the brief (stop and read)

1. **The loss cool-off does not hold a floor sale AT break-even.** Brief section 4.1 says it holds the contract ("a floor sale realises at
   most the price paid and pays fees"). `Portfolio.closed_at_a_loss_since` reads `last_round_trip`, the GROSS result (fill prices, no fees),
   and a sale filled exactly at the price paid is 0.0, which is not below zero. A floor sale below the price paid (lot 17 of 23 Nov, sold at
   7.10 on 7.25) is held; a sale at exactly the price paid (lot 18, 8.60 on 8.60) is not, and the picker may buy the contract back at its ask
   in the next cycle (one more spread, about $25 to $35, no edge). I built the brief's design (the floor is in neither cool-off set, and adding
   it to `COOLOFF_AFTER_PROFIT` would also stop the in-cycle retry under the price paid) and pinned both facts in
   `test_a_floor_sale_was_bought_back_in_the_same_tick` and `test_a_floor_sale_at_exactly_the_price_paid_was_held_by_the_loss_cooloff_a_known_limit`.
   A re-buy hold for the floor needs the operator's word and a change to shared risk code. Not built.
2. The brief says to pass `floor_peak` in both `decide` calls of `parameter_candidates` (lines 883 and 946). Line 883 resolves
   HYPOTHETICAL entry-candidate lots (another contract, another price paid, no recorded bid path): the real lot's peak would be wrong
   there. Only the exit candidate (946) gets it; a structural test pins both.
3. `fresh_printed_bid` returns `sellable` when `printed_bid` is `None` (it only rejects a printed bid that is present and not a price).
   The floor mirrors it exactly (the memory is tested equal to `fresh_printed_bid` over a grid). From the engine a missing printed bid
   comes with no sellable (`sellable_mark` is `None` without a quote), so this is not reachable there.
4. Open choice 5 taken as the brief says: `arm` above `long_term_take_profit_fraction` is allowed and inert; no relation for it.
5. Follow-ups NOT built (the brief lists them as not blocking): `long_term_same_day_boot.py` text, an excursion line in `eod_review`, a
   label on S10 of the review (a docstring says "without the profit floor"; `replay_exit` has no floor).
6. The brief's line numbers differ by a few lines; no behaviour differs.

## 9. Draft CLAUDE.md entry (not edited in; dated pointers still to be added at LONG-TERM, LONG-TERM-SAME-DAY, W2-MONEY, HELD-WATCH-ACT,
LONG-TERM-ENTRY-READ, LONG-TERM-STOP-15, PAPER-LOSS-HALTS-OFF; his words to be copied from the transcript by the integrator)

- **A profit floor for `long_term`: an armed lot is sold back at its price paid (LONG-TERM-PROFIT-FLOOR, 24 Nov 2026), paper account
  only, and enforced.** One rung in `long_term_exits.decide` (7a, after the same-day sale and before the final hold), one memory in
  the engine, three keys. It only turns a HOLD into a sale. It amends LONG-TERM, LONG-TERM-SAME-DAY, W2-MONEY (EDGE_TOLERANCE),
  HELD-WATCH-ACT, LONG-TERM-ENTRY-READ, LONG-TERM-STOP-15 and PAPER-LOSS-HALTS-OFF (dated pointers at each).

  **The operator's words (Eastern time, 24 Nov 2026; to be copied from the session transcript by the integrator before the entry
  is committed, as every entry of this file is).** About 03:12 to 03:15 ET he asked that once a lot reaches about +10% the bot sell
  it if it falls back to break-even. The bot put the rule to him with its defaults (arm +10%, level 0%, the numbers he had asked
  for) and he answered about 03:14 ET: "I want these rules to be added". **Readings, said plainly.** (1) "these rules" is read as
  the floor as put to him, with the defaults the bot gave and he did not change: arm +10%, level 0% (break-even). That is a reading:
  his exact words were that one sentence. (2) "about +10%" is read as an arm at +10% of the price paid on a fresh printed bid. (3) "fall
  back to break-even" is read as the first fresh printed bid at or below the price paid, not as a give-back from the peak. (4) He
  named no restart behaviour, no label and no cool-off: those are the build's defaults, below.

  **What changes.** A lot is ARMED once a fresh printed bid (the very bid the target and the stop read: the lower of the sellable
  and the printed bid, 30 s) has been at or above +10% of the price paid (`long_term_profit_floor_arm`, 0.10; bounds 0.03 to 0.30).
  An armed lot is sold at the first LATER fresh printed bid at or below the price paid (`long_term_profit_floor_level`, 0.0; bounds 0.0
  to 0.10, and below the arm). Both edges compare to within `EDGE_TOLERANCE`, so a bid at exactly +10% arms (6.00 paid, 6.60) and a bid at
  exactly the level sells. The same bid that arms a lot cannot sell it in that cycle, because the level is below the arm. **It sits after
  every other rung**: a lot at its target, its stop, the event flatten, the max hold or the same-day sale keeps that label, price and
  timing, and a lot inside the flatten window is sold as `long_term_session_end` (a must-fill offer), never as a floor sale. Its reason
  is `long_term_profit_floor` (not `long_term_floor`, which the nightly loop's `floor_ride` rung already uses for a PROFIT sale; it
  starts with `long_term_`, so the ledger views find it). It is not a must-fill reason, not in either re-buy cool-off set and not a
  profit sale; the offer is the first concession (3 ticks under the printed bid). `Engine._profit_floor_peaks` keeps each lot's highest
  fresh printed bid, keyed by (venue, contract, fill time) like the loser cut's and the give-back's memories, and only while the switch
  is exactly `True` and the profile exactly `paper`; a held read arms a lot like a chain quote; a manual Sell bypasses `decide` and does
  not write the memory. **A restart forgets which lots were armed and does NOT work it out again**: a lot is armed again by the next
  fresh printed bid at the arm level (until then today's rules, never an extra sale). The recorded option book lacks the held-read
  bids (it misses exactly the two lots of 23 Nov) and a guard forbids a decision to read `position_price_snapshot`. The boot line says
  so. The exit look (`exit_detail`) carries one more sentence after ` | `: `profit floor: armed (peak $x, +y%); sells at a fresh
  printed bid of $z or less` or `not armed (...; arms at a fresh printed bid of $w)`; the HOLD head is byte for byte as before, so
  the page's "cannot be sold now" alert is untouched. `/api/positions` serves `profit_floor_enabled`, `profit_floor_arm_price` and
  `profit_floor_price` for a `long_term` lot and the lot row draws them; the page labels the reason. The parameter-candidate test passes
  the lot's `floor_peak` to its hypothetical `decide` (an entry candidate's hypothetical lot has no recorded path and gets none). The
  rule loop's replays and `interpret.long_term_profile_for` keep the floor off (no memory there: a replay of `long_term` is the
  strategy without its floor, and `long_term@base` now differs from the live strategy twice, stop and floor). Trade-book cards gain
  clause V13 (a sale by the profit floor, ranked beside V1 to V3). No order site was added: `broker.submit(` and `OrderIntent(` are
  3 and 2 in `engine.py` and 0 and 4 in `app.py`, as before (`tests/test_long_term_profit_floor_engine.py`).

  **The replay (hindsight; the research brief `docs/audit/research/long-term-profit-floor-2026-11-24.md`; before fees; cycle grain;
  under the 30-window floor).** Same-day era, 19 lots (19, 20 and 23 Nov): +$761 against +$1,071 (+$310) with the 20% stop, **+$381
  against +$606 (+$225) with the 15% stop**; two lots change (11 Dec 420C and 415C of 23 Nov), both in the same cycle at 10:50:08 ET:
  one independent event. 14 of 19 lots arm; 12 of those end at the target or the same-day sale without falling to the floor. **The earlier
  overnight era (4 to 16 Nov, 14 lots) says the opposite**: +$1,500 against +$1,160 (the same-day rule applied) because one lot (12 Nov
  `C410`) was sold at 0.00 and later ran to +60%. The arm at +10% sits 0.3 points under the peak of the lot that motivated it; at +12%
  neither lot of 23 Nov arms at the cycle grain. A floor sale lands typically 1% to 3.5% of the price paid UNDER the level (a one-bid-a-
  minute reader), 2.1% on the 23 Nov lot.

  **Not claimed.** Any edge. That the floor will change two lots in a week. That the replay is money: hindsight on recorded bids, before
  fees, no re-entry model. That a sale at the price paid is held by the loss cool-off: `closed_at_a_loss_since` reads the round trip's
  GROSS result, a fill exactly at the price paid is 0.0, so a floor sale AT break-even is not held and the contract may be bought back at
  its ask in the next cycle (a floor sale below the price paid is held). That the engine sees what the page or the operator saw at the 5 s
  grain. That a lot armed before a restart is still armed. That the page shows whether a lot is armed (it is in `exit_detail`).

  **Paper only, and enforced.** `LONG_TERM_PROFIT_FLOOR_PINNED` holds a prod profile (or any real-money venue's credentials) at False at
  every door (the environment, the settings table, `enforce_profile` called again), judged with `is not`; the engine checks the exact `True`
  and the exact `paper` profile again; the reader reads a configuration that lacks the key (a frozen rule from before) as OFF, and a level
  not below the arm, or a number out of range, as OFF with one ERROR. **Not locked to paper in code beyond those pins:** the constants
  (`EDGE_TOLERANCE`, the 30 s bound) are module constants. **Rollback needs no deploy and is one row to SET, not clear:**
  `long_term_profit_floor_enabled` false (`config_sync --set long_term_profit_floor_enabled=false`, dry run first; never a bare
  `--apply`: `standing_rollback_rows` keeps it), then a restart (or the next 06:00 restart). The three keys are new: no stale row to
  clear. **Deployment:** the bot loads it; restart while flat, outside 09:30 to 16:00 ET. The boot line starts `long_term profit floor: ON.`
