# DESIGN: S5 (evidence that survives a freeze, and which code ran) and FG-VENUE (true order size at Webull)

Architect's decisions, 2026-09-24 21:20 ET. Sources: `docs/audit/INVESTIGATIONS-2026-09-24.md` (every item there
survived two refuters), PID rows P5, P21 and P22, and release gates 3, 6 and 7. The usual rules apply: tests first,
named after the mistake and mutation-proven; two adversarial reviews; an independent verifier; one merge at a time.

---

## G-S5. One group owns `app.py` for S5 (FG-REC and FG-ID together)

**Starts after** REST pass 2 group 1 and REST pass 3 groups 1 and 3 merge (they hold `app.py` and
`storage/history.py`), and after exits v2 EX-D merges (it holds `schema.sql`).

**Files:**
- `src/tbot/storage/option_book.py`
- `src/tbot/storage/history.py`
- `src/tbot/storage/schema.sql` (additive columns only)
- `src/tbot/app.py`: `_record_history` at about :1546-1573, the boot lines at about :5980 and :6062, `--status`
  at about :386, and the per-cycle site at about :1395
- new `src/tbot/storage/bar_book.py`
- new `src/tbot/ops/build_info.py`
- new `src/tbot/storage/heartbeat_log.py`

### Recording (FG-REC)

1. **Partition by when the bot saw it.** The option book is partitioned by `market_date(snap.ingest_ts)`. The
   `market_date` column keeps the vendor's session.
2. **A new cycle writes a new file.** The part name is `snapshot_key + digest(ingest_ts)`. A true re-run of the
   same cycle still collides and dedupes, and `load_option_book`'s keep-newest dedup keeps reads unchanged.
   **Check compaction** (`_compact_if_due`, `_sweep_older_sessions`) against the new name pattern before merge,
   and prove it with `test_compaction_merged_two_cycles_that_share_a_vendor_stamp`.
3. **A stale row says so.** Add a nullable `beyond_ceiling` column, set when the row's age exceeds the 1200 s
   ceiling that `chain_router` and R9 use, so learning can exclude it (CLAUDE.md §5: an outage is not a market
   condition).
4. **Decision on `chain_summary` and `gex_levels`: option (b).** Keep the upsert on `snapshot_key`, and add
   `first_seen`, `last_seen` and `cycles_seen`, so a frozen vendor stamp shows as one row seen N times over H
   hours, never as one silent row. Do **not** change `chain_snapshot_key`; other tables join on it. Per-cycle
   evidence is already kept by the option book after items 1 and 2, so a second per-cycle table would duplicate it.
5. **Record the bars the money paths trade on.** `bar_book.py` writes the 5-minute and daily bars the Opening
   Drive and regime read. Key: `(symbol, interval, bar_ts)`. Partition: Eastern market date. Only closed bars;
   a forming bar is never stored as closed. It is called from `_record_history`, wrapped so it can never stop a
   cycle.

### Identity and liveness (FG-ID)

6. **`build_info.py` says which code runs.** It runs local `git rev-parse --short HEAD` and
   `git status --porcelain` with a timeout. On any failure it returns `sha="unknown"`, and it never raises. There
   is no network call.
7. **Both boot lines and `--status` show it.** They carry the SHA and a `+dirty` flag.
8. **`heartbeat` is written every cycle,** upserted on the natural key `component`. The row carries **venue,
   armed, level, elapsed_s, sha and dirty**. A row that only says "ok" does not close the gap (investigation I3).
9. **`capability_event` is inserted only when the level changes.** It carries the level, the reason and the SHA.
10. **Neither write can stop a cycle.** Follow the `_record_refusals` pattern. Nothing in the trading path reads
    either table.

**Tests:**
- `test_a_frozen_vendor_stamp_erased_every_intervening_cycle`
- `test_a_degraded_session_left_no_book_to_replay`
- `test_the_partition_used_the_vendors_frozen_stamp_not_the_ingest_day`
- `test_a_stale_row_was_not_flagged_for_learning_to_exclude`
- `test_a_frozen_stamp_collapsed_chain_summary_and_gex_to_one_row`
- `test_the_five_minute_bars_the_opening_drive_traded_on_were_never_recorded`
- `test_a_forming_bar_was_recorded_as_closed`
- `test_compaction_merged_two_cycles_that_share_a_vendor_stamp`
- `test_the_boot_line_did_not_say_which_code_ran`
- `test_a_dirty_checkout_booted_without_a_dirty_flag`
- `test_git_absent_failed_boot`
- `test_heartbeat_had_no_writer_and_stayed_empty`
- `test_the_heartbeat_did_not_say_which_venue_was_armed`
- `test_two_restarts_duplicated_the_heartbeat_row`
- `test_an_unchanged_level_flooded_capability_event`
- `test_the_heartbeat_writers_are_reached_from_run_once`
- `test_nothing_in_the_trading_path_reads_the_heartbeat`

The precedent to follow is `tests/test_the_observability_tables_had_no_writer.py`.

---

## G-VENUE-1. The order size Webull receives (FG-VENUE items 1 and 4). Exits v2 needs this before G-C

**Starts after** exits v2 EX-B merges (it holds `broker/webull.py`). It must merge **before** exits v2 G-C, because
the one-resting-sell-per-lot design assumes the stop covers the whole held quantity (investigation V15).

**File:** `src/tbot/broker/webull.py`.

1. **The leg carries the real size.** It sends `str(intent.quantity * leg.ratio)`, and the order-level quantity
   stays equal. Measured: 8 of 8 multi-lot orders reached the venue as quantity 1 (V5).
2. **The protective stop covers the whole held quantity,** not the hard-coded `"1"` (V6).
3. **"Resting" is only said of a live row.** The reconcile log calls a protective row "resting" only when its
   status is live, and otherwise logs it as cancelled or filled at WARNING. The live bot has logged three
   cancelled stops as resting 3,411 times since 9/22 (V12; CLAUDE.md §7).
4. **The fill-epoch side finding.** A venue fill epoch in 1e10-1e11 is read as seconds. Verify it first; fix it
   only if it reproduces, with `test_a_millisecond_epoch_dated_a_fill_in_the_year_2286`.

**Tests:**
- `test_leg_quantity_carries_the_whole_order_size`
- `test_protective_sell_covers_the_whole_position`
- `test_a_cancelled_standing_sell_was_logged_as_resting`

**Arming precondition, for the operator only.** Which field Webull sizes an option order from is inferred from
8 of 8 orders, not proven. Before exits v2 arms protection for any position above one lot, **the operator** places
one 2-lot paper order by hand and confirms that the venue shows total_quantity 2. No agent places an order.

## G-VENUE-2. Fees and order records (FG-VENUE items 2 and 3). After G-VENUE-1 and EX-D

**Files:** `src/tbot/broker/webull.py` and `src/tbot/storage/trades.py`.

- **Book the venue's own fees.** Use the itemised per-row `fees` under a `venue_recorded` fee basis, keep the model
  only as a labelled fallback, and correct the docstring that says no row carries a fee. Ledger cash is $0.48 high
  today (V4); this is release gate 3's "to the cent".
- **Write every order to `order_events`,** including standing sells and orders lost at place time (V7).

**Tests:**
- `test_venue_row_fees_are_booked_not_modelled` (it must include the $0.08 row)
- `test_every_venue_order_has_an_order_event`

## For the operator

- **Whether a never-seen order id clears.** An order the venue never saw now blocks its contract and side for the
  life of the process (V8). Should it clear after 3 conclusive reads plus a detail 417 "Order not present"? This
  changes a safety default, so it is the operator's decision. Until then the conservative block stays, and it
  loses no money.
- **The 2-lot paper order** described above, before multi-lot protection is armed.
