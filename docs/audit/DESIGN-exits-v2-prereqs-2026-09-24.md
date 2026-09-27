# DESIGN: what must be true before exits v2 G-C wires the adapter (2026-09-24 21:40 ET)

Sources:
- the EX-B verifier (`docs/audit/fix-EX-B-verify.md` §6: N1-N6);
- the EX-D verifier (`docs/audit/fix-EX-D-verify.md` §6: N1-N5);
- `docs/audit/DESIGN-S5-and-venue-2026-09-24.md` (G-VENUE-1 and G-VENUE-2);
- `docs/audit/INVESTIGATIONS-2026-09-24.md` §1.

This document supersedes G-VENUE-1 and G-VENUE-2 in the S5 design wherever they differ. **Requirement zero:** with every
switch in its default, the bot behaves exactly as today, and a test proves it.

---

## EXV-1: the adapter. Files `src/tbot/broker/webull.py` and `src/tbot/broker/registry.py`

### 1. True order size, behind a switch that stays OFF (G-VENUE-1 items 1 and 2)

- New config key `webull_true_leg_quantity`, default **False**. When True, the leg carries
  `str(intent.quantity * leg.ratio)` with the order-level quantity kept equal, and the protective stop's leg carries
  the whole held quantity instead of `"1"`.
- **Why OFF.** Webull sizing an option order from the leg is inferred from 8 of 8 orders, not proven. If the venue
  multiplied order quantity by leg quantity, a 3-lot sell would become 9, which is a naked short. The switch arms
  only after the **operator** places one 2-lot paper order by hand and sees total_quantity 2. No agent places an
  order.
- Tests:
  - `test_leg_quantity_carries_the_whole_order_size` (switch on);
  - `test_protective_sell_covers_the_whole_position` (switch on);
  - `test_the_true_leg_quantity_switch_changed_orders_while_off` (off gives today's payload byte for byte).
- The config key itself is added by exits v2 G-F, which owns `config.py`. Until then, read it through the existing
  config accessor with the default False, and state that in a comment.

### 2. "Resting" is said only of a live row (G-VENUE-1 item 3)

Reconcile logs a protective row as resting only when its status is live. Otherwise it logs it as cancelled or filled
at WARNING. Test: `test_a_cancelled_standing_sell_was_logged_as_resting`. This is a log change only.

### 3. Fill epoch (G-VENUE-1 item 4)

Verify first. A venue fill epoch in 1e10-1e11 read as seconds would date a fill in the year 2286. Fix only if it
reproduces, with `test_a_millisecond_epoch_dated_a_fill_in_the_year_2286`.

### 4. Venue-recorded fees (G-VENUE-2, the adapter half)

- Book the venue's itemised per-row `fees` under fee basis `venue_recorded`.
- Keep the model only as a labelled fallback (`modelled`) when a row carries no fee, and never blend the two
  unlabelled.
- Correct the docstring that says no row carries a fee.
- Do not rewrite historical fills.
- Test: `test_venue_row_fees_are_booked_not_modelled`, including the $0.08 row.

### 5. EX-B N1: the gen-0 id changed

- Correct `protect`'s docstring.
- `adopt_protection` must also recognise an order under the legacy (pre-`|g`) id, so an order placed by old code
  is never read as foreign.
- Test: `test_a_stop_placed_by_the_old_code_was_read_as_a_strangers_order`.

### 6. EX-B N2: a burned generation must not block the lot forever

- `lot_is_clear` takes the explicit set of generations that were **sent**, from `order_events` accepted or created,
  or it treats a not-found detail for a generation never accepted as not live.
- It never answers "not clear" for ever because of a number that was only burned.
- Test: `test_a_burned_generation_left_the_lot_never_clear`.

### 7. EX-B N3: two sells on one lot are never hidden

- `adopt_protection` reports every WORKING generation.
- Two or more working sells on one lot come back as FAULT with the list, never as one quiet adoption.
- Test: `test_adoption_hid_two_resting_sells_on_one_lot`.

### 8. EX-B N4: the venue budget

- Meter **every** endpoint: open-list, detail, place, replace and cancel.
- Count a failed call, 429 included, against the budget.
- Pass `protective_venue_budget_limit_60s` from `registry.py`.
- Delete or read `_last_open_rows_at`.
- **Mandatory calls are never refused by the budget.** An exit's place and cancel, and reconcile's reads, are
  counted but always sent. Only optional calls (a ratchet replace) are refused at 70% or more of an endpoint.
- Tests:
  - `test_a_ratchet_replace_ignored_the_budget`;
  - `test_a_429_was_not_counted_against_the_budget`;
  - `test_the_budget_refused_an_exit`, which must never happen.

### 9. EX-B N5 and N6: prove the switch-off silence in the suite

- Add `test_a_disarmed_adapter_made_a_venue_call_from_a_new_method`. It covers `adopt_protection`, `lot_is_clear`,
  `cancel_protective`, `last_open_rows` and `protective_order_detail`.
- Either gate `lot_is_clear` by the switch, or state in a test that its reads are read-only and allowed while
  disarmed.

**Money path:** the verdict is Opus.

---

## EXV-2: storage readers and the missing `exit_shadow` owner

**Files:**
- new `src/tbot/storage/exit_shadow.py`
- `src/tbot/storage/postgres.py`
- the module that defines `_decision_of_order` (ledger_join)

**NOT `storage/trades.py`.** REST pass 2 round 2 is editing it (the booking fix), so the trades.py reader below
moves to G-C.

1. **EX-D N1.** `ledger_join._decision_of_order` skips protective rows, so there is no false "two idempotency keys"
   WARNING and no wrong key mapping.
   - Test: `test_a_protective_event_was_logged_as_a_key_disagreement`.
   - The `roundtrips.order_details` display spelling (`limit`/`qty`) belongs to REST pass 3 group 3, which owns
     `roundtrips.py`. It is recorded for after that group merges; do not touch that file.
2. **EX-D N2: `exit_shadow` gets an owner.** `exit_shadow.py` provides:
   - write (idempotent on its natural key);
   - resolve;
   - count of resolved rows, which the `act` gate needs at 30.

   Also:
   - add `exit_shadow` to the Postgres mirror list (`_Mirrored`);
   - the reader that returns the last confirmed stop, limit, qty and HWM from protective rows (§1.8 step 1) lives in
     trades.py, so it **moves to G-C**.

   Nothing calls these until G-C. Say so in the module docstring, with a test that G-C must extend.
   - Tests:
     - `test_exit_shadow_had_no_writer`;
     - `test_exit_shadow_was_not_mirrored`.
3. **EX-D N3** (trades.py docstring): **moves to G-C** with the other trades.py work.
4. **EX-D N4.** The schema comment on the `exit_trend_mode` default is wrong. Correct it only if `schema.sql` is
   free: it is, after EX-D.

**Not money path**: no file here books a trade.

---

## Still owned elsewhere, recorded so nothing is lost

- **Writing standing sells and place-time-lost orders to `order_events`** (G-VENUE-2 item 3) needs the engine's
  `on_order` path, so it goes to **G-C**.
- **Wiring `record_protective_event` and `next_protective_generation`,** and the write-before-place ordering (EX-D
  N5), go to **G-C** as well.
- **The last-confirmed-stop reader and the `record_protective_event` docstring** (EX-D N2 and N3, in `trades.py`) go
  to **G-C**, after REST pass 2 group 1 merges.
- **`webull_true_leg_quantity` in `config.py`** goes to **G-F**.

---

## EXV-3 (before G-F wires `stock_bars`): close the last "never raises" holes in the bar reader

Source: the EX-E round-4 verifier (`docs/audit/fix-EX-E-verify.md` §6 V1-V3). EX-E itself was merged safe.

**File:** `src/tbot/data/webull_quotes.py`, plus a call-site guard in `src/tbot/data/bars.py` only if `bars.py` is free.

1. **V1.** Drop any bar whose stamp is not within a sane window of `now`: no earlier than 10 sessions back, and no
   later than now plus 1 minute. Also catch `OverflowError` and `ValueError` from the per-row session check and from
   `closed_only`, treating the row as unreadable. `stock_bars` never raises. Test:
   `test_an_implausible_bar_stamp_escaped_the_reader`, fuzzed over the verifier's three cases.
2. **V2.** A non-finite volume reads `nan`, consistent with N3. Test: `test_an_infinite_volume_was_kept_as_a_number`.
3. **V3.** The fixture docstring says "byte-for-byte" but the file has an extra trailing newline. Say "verbatim
   content" instead.

**G-F must call `stock_bars` inside its stage guard regardless.**

---

## EXV-4: carried forward from the EXV-1 round-2 verifier (`docs/audit/fix-EXV-1-verify.md` §6), after today

EXV-1 itself was verified safe and merged: switch-off payloads are byte-identical to base, and 34/34 tests are
mutation-proven. These are required before G-C and G-F are called done.

1. **N1 (architect's decision: fail closed).** `lot_is_clear(accepted_generations=None)` must read **UNKNOWN** for
   every generation. `None` means "unknown", never "empty". G-C passes the set built from `order_events`. Tests:
   - `test_omitting_the_accepted_generations_cleared_a_lot`;
   - G-C's `test_a_burned_generation_left_the_lot_never_clear`, still green.

   File: `broker/webull.py`, owned by G-C's follow-on or an EXV-4 group.
2. **N2 (provenance).** Persist `Fill.fee_basis` in the ledger: an additive column plus the writer in
   `storage/trades.py`. Show it on `/api/account` per fill. Correct the three docstrings that still say no response
   carries a per-fill fee (`broker/fees.py` `FeeBasis`, `MEASURED_VENUE_FEE_PER_CONTRACT`, and `web/api.py`
   `_fee_basis_now`). Test: `test_the_fee_basis_was_dropped_at_the_ledger`.
3. **N3.** Read the venue's `orders[i].commission` object. If a nonzero commission is configured and the venue
   states none, refuse `venue_recorded` and book the model with its label. Test:
   `test_a_configured_commission_was_dropped_by_the_venue_fee`.
4. **N4.** The reconcile path logs a venue-recorded fee once per client order id, or at DEBUG; never one INFO line
   per filled history row per cycle. Test: `test_every_reconcile_relogged_every_historical_fee`.
5. **N5.** Goes to G-F (already recorded): wire `webull_true_leg_quantity` and the explicit budget into
   `app._live_broker`, with a test that arming the config key changes the live payload.
