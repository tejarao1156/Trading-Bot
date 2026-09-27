# EXV-1, round 2: what must be cleared (orchestrator)

Start from commit `cb2082d`. Read `docs/audit/fix-EXV-1-verify.md` in full. Keep the 25 tests it proved genuine.
Clear all of the following. N2 is made **required**: it changes a money-path safety default.

1. **B1: read the fee the venue actually sends.** Webull itemises fees as `orders[i].fees = [{"type":…, "actual_value": "0.02"}, …]`.
   The measured bytes are in `tests/test_the_venue_nests_the_order_one_level_below_the_row.py` `LIVE_FILLED_BUY`, read
   read-only on 2026-09-21.
   - Sum `actual_value` over `rec["fees"]` for every record in `order_records(row)`.
   - An empty list `[]` (unfilled, or no fees stated) falls back to the model. A stated list is the venue's number.
   - Carry the basis on the fill: add an optional `fee_basis` (`"venue_recorded"` or `"modelled"`) to `Fill` in
     `broker/base.py`, default `None` meaning today's behaviour. A venue number and a modelled number are never
     blended unlabelled.
   - The log line must be true on every path.
   - Rebuild `test_venue_row_fees_are_booked_not_modelled` on the `LIVE_FILLED_BUY` shape, plus a sell whose rows sum
     to $0.08. The test must fail if the reader looks at an invented `"fee"` field.
   - Add `test_the_fee_reader_was_proven_only_on_a_shape_the_venue_never_sends`.
2. **B2: meter the exit path.** Add a count-only `record(...)` (never a gate) before `place_order` (webull.py:~1868),
   `_cancel_and_confirm`'s `cancel_order` (~1923), `_poll`'s `get_order_detail` (~1998) and `health()`'s
   `list_order_open` (~3536). Test: `test_an_exit_round_trip_left_the_budget_undercounted`. One `submit` round trip
   must move `used_fraction` for place, detail and cancel.
3. **N2 (required): "Order not present" means finished only for an order that was never accepted.**
   - `lot_is_clear` takes the set of accepted generations from its caller, and applies 417-means-TERMINAL only to
     generations **not** in that set.
   - `reprice_protection(confirm_by_detail=True)` maps a 417 right after a replace to **UNKNOWN**, never TERMINAL,
     because TERMINAL licenses a new place.
   - Tests:
     - `test_a_not_present_reply_after_a_replace_licensed_a_second_sell`
     - `test_a_never_accepted_generation_still_clears_on_not_present`
4. **N3.** `test_a_genuine_second_epoch_within_todays_session_still_parses` must fail under M5b, M5c and M5d, or be
   removed if its property is covered elsewhere (say where).
5. **N1, small part only.** Move `load_config(env)` in `registry._webull_sandbox` inside the local `try`, and name
   the refusal reason. **Do not touch app.py.** Wiring `app._live_broker` (app.py:306) to the true-leg switch and the
   budget goes to G-F. Say so in the commit message.

Files: `src/tbot/broker/webull.py`, `src/tbot/broker/registry.py` and `src/tbot/broker/base.py` (the `fee_basis` field
only). Then:
- ruff;
- the full suite, counted from junit;
- the byte-for-byte switch-off payload proof, re-run;
- every mutation re-proven.
