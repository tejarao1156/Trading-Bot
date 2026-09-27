# Verify: EXV-1 round 2 (`8b7506d`, containing `17df14c`, on base_tsla `0ed9b7d`)

Independent verifier. I did not write this code. Every claim below comes from a command I ran in worktree
`wf_57d439c2-f87-2`, detached at `8b7506dc215572c0cd5678d786998ef9f8cf41db`. `git merge-base HEAD base_tsla` is
`0ed9b7d`, which equals `base_tsla`, so the candidate is a clean descendant. The round-1 notes are kept verbatim
below this section.

## Verdict: SAFE TO MERGE. 0 blocking, 6 non-blocking items carried forward

| check | result |
|---|---|
| `ruff check src tests scripts` | **clean** ("All checks passed!") |
| Full suite (`pytest -q -p no:randomly --junitxml`, counted from the XML) | **6185 tests, 0 failures, 0 errors, 10 skipped**, 272 s |
| Tests added or changed by EXV-1 | **34**: 33 in six `tests/test_exv1_*.py` files, plus 1 in `tests/test_broker_registry.py` |
| Mutation-proven | **34 of 34**, across 42 mutations (§2) |
| Decorative | **0**. Round 1's decorative test is now proven |
| Switch OFF equals today | **yes**. Every payload and every fill is byte-identical to base_tsla's `webull.py` and `base.py` (§3) |
| Webull DATA keys to any order call | **no path** (§4) |
| Ledger replay on one `mode=ro` copy | **ok**: `rebuild_portfolio` gave cash 99934.51 on a 100000 start, and `build()` returned `Application` with "replayed 50 fills: cash $934.51, 0 open". The copy was deleted (§5) |
| Round-2 orders (`fix-EXV-1-round2-required.md`) | B1, B2, N2, N3 and N1 (the small part) are all cleared and mutation-proven |

## 1. Lint and full suite

- `ruff check src tests scripts`: All checks passed.
- Full suite, run in the foreground from the worktree. `pyproject` sets `pythonpath = ["src", "."]`, so pytest
  imports the worktree's `src`.
- **Pitfall I hit, and how I handled it.** A plain `python -c` from the worktree imports the **main checkout's**
  `src` through the editable install. My first switch-off probe was therefore invalid, because it compared the main
  checkout with itself. I discarded it and re-ran every probe with `PYTHONPATH=src:.`. I then checked
  `tbot.broker.webull.__file__`: it printed the worktree path, and `hasattr(_venue_itemised_fee)` was True on the
  candidate and False on base.
- XML totals: tests=6185, failures=0, errors=0, skipped=10.

## 2. Mutation testing

- **Harness.** `mutate.py` (scratchpad) does the following for each mutation:
  - edits `src/tbot/broker/webull.py` or `registry.py` on an anchor that must match exactly;
  - runs **each** named test on its own;
  - restores the file byte for byte.
- **Baseline.** The full suite was green before any mutation.
- **Afterwards.** `git status` was clean after every run.

| mut | defect reinstated | named test(s), each FAILED alone |
|---|---|---|
| M1 | the leg carries `leg.ratio` even when armed | `test_leg_quantity_carries_the_whole_order_size` |
| M2 | the protective leg is always "1" even when armed | `test_protective_sell_covers_the_whole_position` |
| M3, M3a, M3b | entry and protective, entry only, or protective only, sized while OFF | `test_the_true_leg_quantity_switch_changed_orders_while_off` |
| M4 | every protective row is logged "resting" at INFO | `test_a_cancelled_standing_sell_was_logged_as_resting` |
| M4p | no row is logged resting | `test_a_working_standing_sell_is_still_logged_as_resting` |
| M5 | the legacy (pre-`\|g`) id is not scanned | `test_a_stop_placed_by_the_old_code_was_read_as_a_strangers_order` |
| M5p | the generation readings are dropped | `test_the_new_gen0_id_still_wins_when_only_it_is_resting` |
| M6 | a 417 is never read as absence | `test_a_burned_generation_left_the_lot_never_clear`, `test_a_never_accepted_generation_still_clears_on_not_present` |
| M7 | `accepted_generations` is ignored | `test_a_not_present_reply_after_a_replace_licensed_a_second_sell` |
| M7p | any supplied set is treated as all-accepted | `test_a_never_accepted_generation_still_clears_on_not_present` |
| M8 | the bare "not present" substring | `test_an_unrelated_not_present_message_was_not_read_as_order_absence` |
| M8p | every detail failure reads TERMINAL | `test_a_generation_that_could_not_be_read_still_blocks_the_lot` |
| M9 | two working sells are adopted quietly | `test_adoption_hid_two_resting_sells_on_one_lot` |
| M9p | one working sell is treated as a FAULT | `test_one_resting_generation_is_still_adopted_quietly` |
| M10 | the ratchet replace is not budget-gated | `test_a_ratchet_replace_ignored_the_budget` |
| M10p | the ratchet replace is always refused | `test_a_ratchet_replace_still_reaches_the_venue_under_budget` (+ the one above) |
| M11 | detail is counted only after a success (the original) | `test_a_429_was_not_counted_against_the_budget` |
| M12, M12b | the protective place, or `cancel_protective`, is gated by the budget | `test_the_budget_refused_an_exit` |
| M12c | reconcile's open-list read is gated by the budget | `test_the_budget_refused_reconciles_open_list_read` |
| M13a, M13b, M13c | `submit`'s place, `_poll`'s detail, or the submit cancel is unmetered (round-1 B2) | `test_an_exit_round_trip_left_the_budget_undercounted` (each alone) |
| M14 | `health()`'s open-list read is unmetered | `test_healths_own_open_list_read_is_metered` |
| M15 | the replace read-back is not marked accepted | `test_a_replace_confirmations_not_present_reply_was_read_as_unknown_not_terminal` |
| M16a | `adopt_protection` is ungated while disarmed | `test_a_disarmed_adapter_made_a_venue_call_from_a_new_method` |
| M16c | `lot_is_clear` is gated at the top while disarmed | same |
| M16d | `protective_order_detail` is gated while disarmed | same |
| M17 | `protect` is ungated while disarmed | `test_placing_and_amending_stay_gated_while_disarmed` |
| M18 | no 2100 ceiling (the year-2286 fill is accepted) | `test_a_millisecond_epoch_dated_a_fill_in_the_year_2286` |
| M18p | the ceiling is too tight (2026-01-01) | `test_an_ordinary_millisecond_fill_time_still_parses`, `test_a_genuine_second_epoch_within_todays_session_still_parses` |
| M19 | the venue fee is never read | `..._booked_not_modelled`, `..._sum_to_eight_cents`, `..._zero_venue_fee_is_booked_as_zero...` |
| M19b | only the first `fees` entry is read | `..._sum_to_eight_cents`, `..._booked_not_modelled` |
| M20 | the venue fee is added to the modelled fee | `..._never_blended_with_the_modelled_figure`, `..._booked_not_modelled` |
| M21 | a stated $0 is read as absent | `test_a_zero_venue_fee_is_booked_as_zero_not_modelled` |
| M22 | the invented top-level `"fee"` is read (the round-1 defect) | `test_the_fee_reader_was_proven_only_on_a_shape_the_venue_never_sends` |
| M23 | an empty `fees` list is read as a stated $0 | `test_a_row_with_no_stated_fee_still_falls_back_to_the_model` |
| M23b | the `fee_basis` label is not stamped | `test_venue_row_fees_are_booked_not_modelled` |
| M24 | the whole-env `load_config` `ConfigError` is uncaught in the registry | `test_an_unrelated_malformed_config_variable_refused_the_venue_with_a_named_reason` |

**One mutation survived: M16b.** It gates only the per-generation detail loop in `lot_is_clear`, *after* path 1, while
disarmed.
- **Why it survives.** The disarmed test's fake open-list shows a resting row, so path 1 returns False before the loop
  runs.
- **Why the test is not decorative.** The same test fails under M16c, which gates the method at the top, and under
  M16d, which gates `protective_order_detail`. The read-while-disarmed decision is pinned at method level.
- **The gap.** The loop itself is not exercised while disarmed. This is a minor coverage gap (N6).

## 3. Design conformance, and switch OFF equals today

Against `DESIGN-exits-v2-prereqs-2026-09-24.md` §EXV-1 and `fix-EXV-1-round2-required.md`:

| # | item | status |
|---|---|---|
| 1 | True leg quantity behind `webull_true_leg_quantity`, default OFF | **Delivered in the adapter, OFF.** It is read by the unwired registry only. The live wiring was deliberately deferred to G-F by the round-2 orders (N5) |
| 2 | "Resting" only for a live row | **Delivered.** Log only |
| 3 | Fill epoch | **Delivered.** It reproduces on base: M18 makes the 2286 test fail. The ceiling is absolute (2100-01-01) |
| 4 | Venue-recorded fees under `venue_recorded`, with a labelled `modelled` fallback | **Delivered at the adapter.** The code sums `orders[i].fees[*].actual_value` over every `order_records(row)`, stamps `Fill.fee_basis`, keeps the log line true on both paths, and corrects the `webull.py` docstring. The label is not persisted downstream (N2) |
| 5 | Legacy-id adoption, and the `protect` docstring corrected | **Delivered** |
| 6 | A burned generation never blocks a lot | **Delivered with an `accepted_generations` set.** A 417 on an accepted generation reads UNKNOWN, and on the replace read-back it reads UNKNOWN. The default `None` is treated as the empty set (N1) |
| 7 | Two working sells surface as FAULT | **Delivered as an ERROR "FAULT" line listing every id, returning UNKNOWN.** No new `ProtectionState` was added, as in round 1 |
| 8 | The budget meters every endpoint, counts failures, and never refuses a mandatory call | **Delivered.** See the list below |
| 9 | Switch-off silence proven in the suite | **Delivered.** `lot_is_clear` and `protective_order_detail` are read-only and allowed while disarmed, by stated decision |

What item 8 meters, and what it never refuses:
- **Metered:** `submit`'s place, `_poll`'s detail, the submit cancel, `health`'s open-list, reconcile's open-list,
  `_read_open_rows`, protective place, replace and cancel, and detail counted before the call resolves.
- **Never refused:** place, cancel, reconcile and health. Only the ratchet replace is gated.

**Switch OFF, byte for byte.** `payload_dump.py` (with `PYTHONPATH=src:.`) records every payload and fill with no new
keyword passed:
- `submit` BUY and SELL at 1 and 3 lots;
- `protect` at 1 and 3 lots, with protective armed and `true_leg_quantity` at its default.

I ran it on the candidate, then with base_tsla's `webull.py` and `base.py` swapped in, then restored them with
`git checkout`. The outputs were **IDENTICAL**, `cmp`-equal with sha1 `7bcf9f73...`. With the switch off, the leg
carries `"1"` and the order-level quantity is `"3"`.

**Behaviour that changes with every switch at its default, as the design intends:**
- **Fees.** A fill whose row itemises `fees` is now booked at the venue's sum, not the model. On the live-captured
  `LIVE_FILLED_BUY` a 1-lot buy books **$0.05 (venue_recorded)** instead of **$0.0575 (modelled)**. The design's
  $0.08 sell compares with $0.0637 modelled at $1.41. That is cents per contract. It does not touch historical rows.
- **Budget counting.** It only counts. `allow()` is consulted only on the protective paths, and live
  `/api/protection` reports `armed:false`, so nothing is refused live.
- **The 2100 fill-date ceiling** and **the resting log line**.

## 4. Call path from `tbot.app:main`, and the DATA credentials

- `main` calls `build`, which calls `Engine(broker=... or _live_broker(os.environ, armed=_WEBULL_ARMED_AT_START,
  protective=...) or _desk_broker(...))`.
- `_live_broker` (app.py:258-315) builds `WebullBroker(**webull_credentials(env), protective_orders_enabled=...)`.
  `webull_credentials` reads only `WEBULL_APP_KEY_PAPER`, `WEBULL_APP_SECRET_PAPER` and `WEBULL_ACCOUNT_ID_PAPER`.
- `tbot.broker.registry` is imported by nothing in `src`. The only mention is a docstring in
  `data/webull_quotes.py:219`. So the registry edits are inert on the live path.
- `place_order`, `cancel_order` and `replace_order` appear only in `broker/webull.py`. In
  `data/webull_quotes.py`, `TradeClient` appears only in docstrings that state it is never imported.
- EXV-1's diff touches only `broker/base.py`, `broker/registry.py`, `broker/webull.py` and tests.
- **No path runs from Webull DATA keys to any order call.**

## 5. Ledger replay: ok

- **The copy.** `~/.trading-bot/tbot.sqlite3` was opened **once** as `file:...?mode=ro` and copied with the sqlite
  backup API into the worktree (164,364,288 bytes). The later runs reused that copy and did not copy again.
- **Environment.** The shell had 0 `TBOT_*` and 0 `WEBULL_*` variables, and the worktree had no `.env`. The script
  asserted that `tbot.__file__` is in the worktree and that `_WEBULL_ARMED_AT_START` is False.
- **Ledger contents.** 53 rows: 48 webull and 5 simulator. Fees sum to $2.8655.
- **`rebuild_portfolio(conn, 100000.0)`: ok.** Cash was 99934.51, which is -65.49 net and the same as round 1's
  934.51 on a 1000 start.
- **`build({"TBOT_DRY_RUN": "true", "TBOT_DATA_DIR": ..., "TBOT_SQLITE_PATH": copy})`: ok.** It returned `Application`
  with broker `StrandedBookBroker` and logged "replayed 50 fills from the ledger: cash $934.51, 0 open".
  - It also logged the two known, pre-existing ERROR lines: 3 cross-venue simulator fills skipped, and DESK HALTED AT
    BOOT because no venue was armed.
  - Nothing raised, and `close()` ran.
- **Cleanup.** The copy was deleted. `build()` also wrote `lessons.json` and `lessons.json.bak` into the cwd despite
  `TBOT_DATA_DIR`. That is pre-existing behaviour and not EXV-1; I deleted both.
- **Live bot.** A read-only `/api/status` returned `live:true` and `run_state:live`. I did not touch it.

## 6. Findings (none blocking)

### N1 (money-path default; for the Opus design owner, and a must-fix in G-C). `lot_is_clear(accepted_generations=None)` fails open

- **What the code does.** `None` is treated as the empty set, so with the default **every** generation's 417 "Order
  not present" reads TERMINAL.
- **What it did before EXV-1.** A 417 read UNKNOWN and blocked the lot.
- **Why this is not blocking today:**
  - nothing calls `lot_is_clear` (no reference in `engine.py` or `app.py`);
  - path 1 (a fresh open-list read showing nothing resting) must also agree before the lot is called clear;
  - the only measured 417 is for an id the venue never held (`tests/test_unsettled_ghost_clears.py`);
  - the phrase match is narrow (M8 is proven).
- **What G-C must do.**
  - Pass `accepted_generations` built from `order_events`, and add a test that omitting it cannot clear a lot.
  - Preferably make `None` mean "unknown: fail closed", so the rule reads UNKNOWN for every generation, and require
    callers to pass the set.
- The replace read-back path is already safe: it passes `generation_accepted=True`, proven by M15.

### N2 (provenance, reporting only; for the storage/fees/api owners). `Fill.fee_basis` has no reader downstream

- **Nothing persists or reads the label.**
  - The `fill` table has no basis column, and nothing in `storage/` reads `fee_basis`.
  - After merge, new Webull fills book venue-itemised fees, while every older row holds modelled fees. The ledger
    cannot say which is which. That is the "unlabelled blend" the design forbids, now at the storage layer and not
    the adapter.
- **What still claims otherwise.**
  - `/api/account`'s `fee_basis` panel (`web/api.py:_fee_basis_now`) still says the fee is "INFERRED ... rather than
    read per fill".
  - `broker/fees.py`'s `FeeBasis` docstring says a venue-read basis is "deliberately not defined".
  - `broker/fees.py`'s `MEASURED_VENUE_FEE_PER_CONTRACT` docstring says "No response this system receives carries a
    per-fill fee".
  - All three contradict `webull.py` now.
- **Scope.** This is out of EXV-1's file scope: the round-2 orders allowed `base.py` for the field only. It is cents
  of money, so it is not blocking. It must be tracked, with a test that a persisted fill keeps its basis
  (`test_the_fee_basis_was_dropped_at_the_ledger`).

### N3 (latent cost understatement). `venue_recorded` replaces the whole model, configured commission included

- **The shape.** The venue carries commission in a separate `orders[i].commission` object, which is `{}` on the live
  row. That object is not read.
- **The effect.** On a row with `fees`, `broker.fees`' `commission_per_contract` is dropped entirely.
- **Today.** The schedule shows `commission_per_contract=0.0`, so there is no effect.
- **If an operator configures a commission.** Booked costs would be understated, which is the optimistic direction.
- **Fix.** Read the venue's `commission` object, or refuse `venue_recorded` when a nonzero commission is configured
  and the venue states none.

### N4 (log volume). One INFO line per filled row per reconcile

- **Measured on the candidate:** 20 filled `LIVE_FILLED_BUY` history rows gave 20 "booked at $0.0500 ...
  venue-recorded" INFO lines per `reconcile()`, and 60 over 3 reconciles.
- **Live exposure.** The live process logs at INFO, and reconcile reads history each cycle.
- **Fix.** Lower the level to DEBUG on the reconcile path, or log once per coid.

### N5 (carried forward to G-F, as the round-2 orders directed). The true-leg switch is not on the live constructor

- **The gap.** `app._live_broker` (app.py:306) passes neither `true_leg_quantity` nor the explicit budget. When G-F
  adds `webull_true_leg_quantity` to `config.DEFAULTS`, arming it will not reach the live adapter. That is the
  2026-09-21 protective-switch shape.
- **What G-F must do.** Wire it, and add a test that arming the config key changes the live-path payload.
- **Why it is not a defect today.** The switch is required to stay OFF until the operator's hand 2-lot check.

### N6 (minor coverage gap)

M16b survives (§2). If the design owner wants the disarmed read-only behaviour pinned for the per-generation loop,
add a case where path 1 is clear.

### Also noted

`broker/base.py` is edited outside the design's two named files. The round-2 orders sanctioned this for the additive
`fee_basis: str | None = None` field only, and the diff contains only that field and its docstring.

## 7. Housekeeping

- **The ledger copy was deleted** (`zz_ledger.sqlite3`, plus `zz_data/`).
- **Temporary files deleted:**
  - the probe scripts `zz_dump.py` and `zz_replay.py`, with their JSON outputs;
  - `exv1-full.xml`;
  - the `lessons.json` pair;
  - `.pytest_cache`, `.ruff_cache` and every `__pycache__`.
- **The worktree is clean.** `git status --porcelain --ignored` in it is empty, and `HEAD` is still `8b7506d`.
- **Source files.** Every mutated or swapped source file was restored with `git checkout` or a byte-exact rewrite,
  and confirmed clean.
- **No venue contact.** I placed, cancelled, amended and previewed nothing. All venue interaction went through test
  fakes. The only network calls were read-only curls to `127.0.0.1:8787/api/{protection,status}`.
- **No process control.** I did not stop, restart or resume any process, and I did not read or edit `.env` or any
  plist.
- **Round-1 notes.** This file previously held only the round-1 notes. They are preserved verbatim below.
- **My error: I deleted one file I did not create.** While cleaning the shared scratchpad, my `rm` list included
  `exv1-full.xml`. I had tried to write a junit file of that name there, but the write was refused, and I wrote mine
  inside the worktree instead.
  - **What was lost.** The scratchpad copy (872,514 bytes, dated 2026-09-24 21:14) was another agent's round-1 EXV-1
    junit output, and it is gone. I have no copy.
  - **What survives.** Its companion `exv1-full.log` is untouched.
  - **Why it matters little.** Nothing in this verdict depends on it: my own suite count is from my own run.
  - The other files I removed from the scratchpad were my own: `mutate.py`, `payload_dump.py`, a draft of these notes,
    and a backup of the round-1 notes.

---

# Round 1 notes (preserved verbatim)

# Verify: EXV-1 (the adapter): `cb2082d` on merge-base `0137184`

Independent verifier. I did not write this code. Every claim below comes from a command I ran in
worktree `wf_482d59ad-a76-9`, detached at `cb2082d`. I did not rely on the author's report.

(The requested path was `<repo>/docs/audit/fix-EXV-1-verify.md`. The worktree-isolation guard refused writes to the
shared checkout, so this file sits at the same relative path inside the verifier's worktree.)

## Verdict: NOT SAFE TO MERGE (2 blocking)

Neither blocker makes the running bot worse. I checked that four ways:
- With the switch OFF, every order payload is byte-identical to base.
- The replay matches live to the cent.
- Live `/api/protection` reports `armed:false`.
- The full suite is green.

The blockers are about the design itself. Two of the nine design items are not delivered on the live path, and one of
them writes a false statement into the log on every live fill.

| check | result |
|---|---|
| `ruff check src tests scripts` | **clean** ("All checks passed!") |
| Full suite (`--junitxml`, counted from the XML) | **5992 tests, 0 failures, 0 errors, 10 skipped**, 259 s |
| New tests | 26, in 6 files |
| Mutation-proven | **25 of 26** |
| Decorative | **1**: `test_a_genuine_second_epoch_within_todays_session_still_parses` |
| Switch OFF equals today | **yes**: every payload diffed byte for byte against base's `webull.py` (§3) |
| Webull DATA keys to any order call | **no path** (§4) |
| Ledger replay on one `mode=ro` copy | **ok**: cash 934.5101, 0 open, `build()` returned `Application`. Live `/api/account` shows cash 934.5100552, a match to the cent. The copy was deleted |
| Blocking findings | **2** (B1, B2) |

## 1. Lint and full suite

- `ruff check src tests scripts`: All checks passed.
- `pytest -q -p no:randomly --junitxml=...`, run from the worktree. `pyproject` puts `pythonpath=["src","."]` first, so
  the worktree's `src` is the one imported. I confirmed this separately: the new tests import symbols that exist only in
  this commit, and my probes printed the worktree path for `tbot.broker.webull.__file__`.
- XML totals: tests=5992, failures=0, errors=0, skipped=10. I counted 5992 `<testcase>` elements, and none had a
  failure or an error.

## 2. Mutation testing, all 26 new tests

The harness is `mutate.py` (scratchpad, now deleted). For each mutation it:
- edited `src/tbot/broker/webull.py`, with an anchor that had to match exactly once;
- ran all six `tests/test_exv1_*.py` files through junitxml;
- restored the file byte for byte, and asserted afterwards that it was unchanged.

The baseline was 26 of 26 passing.

| mut | defect reinstated | tests that FAILED |
|---|---|---|
| M1 | the leg carries `leg.ratio` even when armed | `test_leg_quantity_carries_the_whole_order_size` |
| M2 | the protective leg is always "1" even when armed | `test_protective_sell_covers_the_whole_position` |
| M3a | the entry leg carries the true size while OFF | `test_the_true_leg_quantity_switch_changed_orders_while_off` |
| M3b | the protective leg carries the whole quantity while OFF | `test_the_true_leg_quantity_switch_changed_orders_while_off` |
| M4a | every protective row is logged "resting" at INFO (the original) | `test_a_cancelled_standing_sell_was_logged_as_resting` |
| M4b | no row is ever logged resting | `test_a_working_standing_sell_is_still_logged_as_resting` |
| M5a | no far-future ceiling (the original) | `test_a_millisecond_epoch_dated_a_fill_in_the_year_2286` |
| M5b | a ceiling of 2000, so every real fill falls back | `test_an_ordinary_millisecond_fill_time_still_parses` only |
| M5c | every epoch is read as milliseconds | **none** |
| M5d | every numeric epoch falls back | `test_an_ordinary_millisecond...` only |
| M6a | the venue fee is ignored (the original) | `test_venue_row_fees_are_booked_not_modelled`, `..._zero_venue_fee...`, `..._never_blended...` |
| M6b | the venue fee is added to the modelled fee | the same three |
| M6c | a stated $0 is read as absent | `test_a_zero_venue_fee_is_booked_as_zero_not_modelled` |
| M6d | an absent fee is read as $0 | `test_a_row_with_no_stated_fee_still_falls_back_to_the_model` |
| M7a | the legacy id is not scanned (the original) | `test_a_stop_placed_by_the_old_code_was_read_as_a_strangers_order` |
| M7b | the generations are dropped from the scan | `test_the_new_gen0_id_still_wins...` (+2) |
| M8a | 417 "Order not present" reads as UNKNOWN (the original) | `test_a_burned_generation_left_the_lot_never_clear` |
| M8b | every detail failure reads as TERMINAL | `test_a_generation_that_could_not_be_read_still_blocks_the_lot`, `test_an_unrelated_not_present...` (+429 test) |
| M8c | the bare "not present" substring (the pre-review code) | `test_an_unrelated_not_present_message_was_not_read_as_order_absence` |
| M9a | two working sells are adopted quietly (the original) | `test_adoption_hid_two_resting_sells_on_one_lot` |
| M9b | one working sell is treated as a FAULT | `test_one_resting_generation_is_still_adopted_quietly` (+2) |
| M10a | the ratchet replace is not budget-gated (the original) | `test_a_ratchet_replace_ignored_the_budget` |
| M10b | the ratchet replace is always refused | `test_a_ratchet_replace_still_reaches_the_venue_under_budget` (+1) |
| M11 | detail is counted only after a success (the original) | `test_a_429_was_not_counted_against_the_budget` |
| M12a | the protective place is gated by the budget | `test_the_budget_refused_an_exit` |
| M12b | `cancel_protective` is gated by the budget | `test_the_budget_refused_an_exit` |
| M12c | reconcile's open-list read is gated by the budget | `test_the_budget_refused_reconciles_open_list_read` |
| M13a | `lot_is_clear` is gated by the switch | `test_a_disarmed_adapter_made_a_venue_call_from_a_new_method` |
| M13b | `adopt_protection` is ungated while disarmed | `test_a_disarmed_adapter_made_a_venue_call_from_a_new_method` |
| M13c | `protect` is ungated while disarmed | `test_placing_and_amending_stay_gated_while_disarmed` |

**Decorative: `test_a_genuine_second_epoch_within_todays_session_still_parses`.** It passed under M5b, M5c and M5d.
Its `fallback` is 2026-09-03 15:00 UTC, and its only assertion is that the date is 2026-09-03. The fallback has that
date too, so the test cannot tell a parsed fill from one that fell back. Fix: add `assert parsed != fallback`, or
compare to the exact instant.

**A caveat on the "genuine" fee tests (see B1).** `test_venue_row_fees_are_booked_not_modelled` is mutation-proven,
but only against a row shape the author invented (`"fee": "0.08"` at the top level). The venue does not send that
shape.

## 3. Design conformance (DESIGN-exits-v2-prereqs §EXV-1, items 1-9)

| # | item | status |
|---|---|---|
| 1 | True leg quantity behind `webull_true_leg_quantity`, default OFF | **Delivered in the adapter, OFF.** See N1: the switch has no reader on the live construction path |
| 2 | "Resting" only for a live row | **Delivered** (log only) |
| 3 | Fill epoch: verify, then fix | **Delivered.** `_filled_at("10000000000")` would have been 2286; now it falls back. The ceiling is absolute (2100-01-01) |
| 4 | Venue-recorded fees under a `venue_recorded` basis, modelled as a labelled fallback, never blended unlabelled | **NOT delivered: B1** |
| 5 | Legacy-id adoption + corrected `protect` docstring | **Delivered** |
| 6 | A burned generation never blocks a lot | **Delivered, with a deviation: N2** |
| 7 | Two working sells surface as FAULT with the list | **Partly delivered.** The return is `UNKNOWN` and the list goes to an ERROR log line tagged "FAULT"; there is no FAULT state. `ProtectionState` lives in `base.py`, which is out of this group's file scope, so this is a defensible reading. G-C must know that a FAULT and "could not read" look the same to a caller |
| 8 | The budget meters every endpoint, counts failures, never refuses a mandatory call | **Partly delivered: B2** |
| 9 | Switch-off silence proven in the suite | **Delivered** (`test_a_disarmed_adapter_made_a_venue_call_from_a_new_method` is mutation-proven both ways) |

### Switch OFF equals today, proven byte for byte

`payload_probe.py` recorded every payload the adapter sends in each of these cases, all with defaults (switch off):
- `submit` for quantities 1, 2 and 3, on BUY and SELL;
- `protect` for quantities 1, 2 and 5 (protective armed, `true_leg_quantity` at its default);
- the fills that `_fills_from_row` books from the live-captured `LIVE_FILLED_BUY` row.

I ran the probe against this commit's `webull.py`, then again with base `0137184`'s `webull.py` swapped in, and
restored the file (restoration asserted). The two outputs were **identical** (6198 bytes each). The other
default-path changes are:
- the fill-time ceiling, which touches only absurd dates;
- the resting log line;
- budget counting, which counts and never refuses on these paths;
- the protective-only paths, which the live bot does not run because `/api/protection` reports `armed:false`.

`_last_open_rows_at` had no reader left in `src`, `tests` or `scripts`.

## 4. Call path from `tbot.app:main`, and the DATA credentials

- The live broker is built by `app._live_broker` (app.py:258-315), called from app.py:5519 and web/api.py:2743. It
  calls `WebullBroker(**webull_credentials(env), protective_orders_enabled=protective)`, and `webull_credentials`
  reads only the `*_PAPER` names (webull.py:907-919).
- `tbot.broker.registry` is imported by **no module in `src` or `scripts`**, only by 3 tests. It is not on the live
  path (see N1).
- The data side is `data/webull_quotes.py` and `data/webull_chain.py`:
  - it imports only `webull.core.client.ApiClient` and `webull.data.data_client.DataClient`;
  - it reads only `WEBULL_DATA_APP_KEY` and `WEBULL_DATA_APP_SECRET`;
  - it never imports `webull.trade`, `TradeClient` or `tbot.broker.webull`.
- The only `place_order`, `cancel_order` and `replace_order` calls in `src` are inside `broker/webull.py`, and they go
  through `TradeClient(...).order_v3`, which is built from the PAPER credentials.
- **No path runs from Webull DATA keys to any order call.** EXV-1 does not touch data code.

## 5. Ledger replay: ok

- `~/.trading-bot/tbot.sqlite3` was opened once, as `file:...?mode=ro`, and copied with the backup API to
  `<worktree>/replay_ledger/tbot.sqlite3` (160,874,496 bytes).
- The shell had no `TBOT_*` or `WEBULL_*` variables, and the worktree had no `.env`.
- `rebuild_portfolio(connect(copy), 1000.0)` gave cash **934.5100552**, 15 position entries and **0 open**.
- `tbot.app.build({"TBOT_DATA_DIR": copy_dir, "TBOT_DRY_RUN": "1"})` returned **ok** (`Application`). It logged
  "replayed 50 fills from the ledger: cash $934.51, 0 open".
- It also logged the two known ERROR lines: 3 cross-venue fills skipped, and the desk halted at boot because no venue
  was armed. Nothing raised.
- Read-only curl of live `/api/account`: cash 934.5100551999999, a match to the cent. `/api/protection` reports
  `armed:false`, and `/api/positions` returns `[]`.
- `rm -rf <worktree>/replay_ledger` deleted the copy.

## 6. Findings

### B1 (blocking). Item 4 reads a fee field the venue does not send, then logs that the row carried none

- **The evidence already in this repo.**
  - `tests/test_the_venue_nests_the_order_one_level_below_the_row.py:137-165`, `LIVE_FILLED_BUY`, holds bytes measured
    read-only on the live paper account on 2026-09-21. It carries
    `orders[0].fees = [{"type":"REGULATORY_FEE","actual_value":"0.02"}, {"type":"CLEARING_FEE","actual_value":"0.03"}]`.
  - INVESTIGATIONS-2026-09-24 V4 and FG-VENUE item 2 say "venue `fees` arrays ... (from `actual_value`)".
  - BLIND-RUN-REST gives the guard snippet `rec.get('fees') ... f['actual_value']`.
- **What the code reads.** `_VENUE_FEE_FIELDS = ("fee","fees","transaction_fee",...)` is read with `_deep_number`,
  which calls `float(str(list))` on the `fees` array, fails, and returns `None`. The author's own docstring says the
  tuple was guessed ("could not re-open from this worktree; it should be checked ... before this ships").
- **Measured (`live_fee_probe.py`).** Fed `LIVE_FILLED_BUY`:
  - `_deep_number(row, _VENUE_FEE_FIELDS)` returns `None`;
  - the booked fee is **$0.0575 (modelled)**, against the venue's itemised **$0.05**;
  - the adapter logs `"booked at $0.0575 in fees, modelled from broker.fees -- the venue's own row carried none"`.
- **Why this blocks.**
  - Against the venue's real shape the feature does nothing. Its test passes only on an invented `"fee": "0.08"` row:
    CLAUDE.md §2's "the development fixture was good data".
  - The new INFO line tells the operator something false on **every** live fill.
  - The rewritten docstring claims the fee is now read.
  - No `venue_recorded` basis exists anywhere, and `Fill` has no basis field. If a row ever did match, a venue fee
    would go into the ledger under the account-level `fee_basis: venue_measured (INFERRED)` shown by `/api/account`.
    That is exactly the unlabelled blend the design forbids (§5 provenance).
- **Money impact: none.** On the live shape the booked number is unchanged from today. The error is in reporting and
  honesty, which is why it blocks "done" and not the running bot.
- **Fix.**
  - Sum `actual_value` over `rec["fees"]` for every record in `order_records(row)`.
  - Distinguish `[]` (unfilled or none stated, which falls back) from a stated list.
  - Carry a basis label with the fill, or, if `base.py` and `fees.py` are out of scope, at least make the log line
    true and record the basis gap for G-C.
  - Rebuild `test_venue_row_fees_are_booked_not_modelled` on the `LIVE_FILLED_BUY` shape, with a $0.08 sell row as
    `actual_value` entries.

### B2 (blocking). Item 8: an exit's place, cancel and poll are not metered

- **The design says:** "Meter **every** endpoint: open-list, detail, place, replace and cancel ... An exit's place and
  cancel, and reconcile's reads, are counted but always sent."
- **The code meters** only the protective surface: `protect` place, ratchet replace, the two protective cancels,
  `_read_open_rows`, reconcile's open read, and `_protective_order_detail_by_id`.
- **These `WebullBroker.submit` calls are not metered**, and they are the path every entry and **every exit** takes
  (engine.py:1504, 2474):
  - `place_order` (webull.py:1868);
  - `_cancel_and_confirm`'s `cancel_order` (:1923);
  - `_poll`'s `get_order_detail` (:1998), called repeatedly until terminal.
- **Also unmetered:** `health()`'s `list_order_open` (:3536).
- **Consequence.** The detail and open-list budgets undercount by every exit poll. The venue limit is per endpoint and
  per app key, and production is 2 calls per 2 s on detail. So an optional ratchet confirmation read is allowed while
  the real endpoint is already saturated by the exit's own poll: the starvation `_VenueBudget` exists to prevent.
- **Money impact today: none.** Protective orders are OFF live, so ratchets never run. It matters the day G-C arms
  them.
- **Fix:** add a `record(...)` before each of those four calls (count only, never gate), plus a test that one
  `submit` round trip moves `used_fraction("place")`, `("detail")` and `("cancel")`.

### N1 (non-blocking; for G-F and G-C). The true-leg switch and the explicit budget are wired only into a registry nothing calls

- `registry._webull_sandbox` now reads `webull_true_leg_quantity_enabled(load_config(env))` and passes the budget.
  That follows the design's instruction. But the live constructor is `app._live_broker` (app.py:306), which passes
  neither.
- So even after G-F adds the key to `config.DEFAULTS`, arming it will not reach the live adapter. That is a
  "built, tested, never called" trap for the operator's 2-lot check. G-F must also wire app.py:306, with a test that
  arming the config key changes the live-path payload.
- Smaller point: `load_config(env)` at registry.py:213 sits outside the local `try`. A malformed unrelated `TBOT_*`
  variable now makes venue selection fail. The outer `except Exception` in `select` catches it (logged, returns
  `None`), so "never raises" holds. It is a new refusal reason, though, and it is not named.

### N2 (non-blocking, money-path design deviation; for the Opus design owner before G-C). Item 6 dropped "for a generation never accepted"

- **The design allows:** "treats a not-found detail **for a generation never accepted** as not live".
- **The code does:** `_protective_order_detail_by_id` maps a 417 "Order not present" to **TERMINAL for any id**. The
  adapter has no view of `order_events`, so it cannot know whether the id was accepted.
- **What bounds the risk:**
  - `lot_is_clear` still requires a fresh path-1 open-list read to show nothing resting on the contract first;
  - the only measured 417 is for ids the venue never held;
  - the phrase match is narrow (M8c is proven);
  - nothing in `engine.py` calls `lot_is_clear` yet.
- **What widens it.** The same mapping also applies to `reprice_protection(confirm_by_detail=True)`. There, a 417
  right after a replace becomes a TERMINAL reading, which the engine stores in `self.protection[occ]`, and TERMINAL
  licenses `may_place`.
- INVESTIGATIONS FG-VENUE item 5 called the neighbouring question (clearing an id on a 417) "the operator's call,
  because it changes a safety default".
- **Recommendation:** G-C passes the accepted-generation set, or `lot_is_clear` applies the 417-means-TERMINAL rule
  only to generations with no accepted `order_events` row.

### N3 (non-blocking). One decorative test

See §2. `test_a_genuine_second_epoch_within_todays_session_still_parses` cannot fail.

## 7. Housekeeping

- The ledger copy was deleted.
- `webull.py` was restored and verified byte-identical after every mutation and after the base-swap probe.
- The worktree holds nothing but this notes file. The caches my runs created were removed.
- I placed, cancelled, amended and previewed nothing. No real venue was contacted: all venue interaction was through
  test fakes. The only network calls were read-only curls to `127.0.0.1:8787/api/*`.
- I did not stop, restart or resume any process.
