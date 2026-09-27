# Three investigations, after the refuters: 2026-09-24

This combines three read-only investigations: **venue** (does the book match Webull), **recording** (why the option book has holes) and **identity** (which code ran, and is the loop alive). Two independent refuters attacked each one. This document keeps only what survived them.

- **Severity** is the refuters' corrected label. Where the two refuters disagreed, the lower label is kept unless a traced decision justifies the higher one.
- **refuter-found** marks an item neither investigator reported.
- **synthesis-checked** marks an item I re-verified myself, read-only, while writing this. The evidence is given with it.
- **UNVERIFIED** means nobody checked it.

Code references are to HEAD `bea9100` unless stated. No file was changed except this one, no order was placed, and the ledger was opened `mode=ro`.

---

## 1. Venue: does the ledger match Webull?

### Verified answer

**Fills: yes, exactly. Cash: no, it is $0.48 off, because the ledger models Webull's fees instead of reading them.**

- All 48 Webull fills since 9/15 match the venue on quantity, side, contract, price and fill time to the millisecond. So do the 40 fills from 9/18 to 9/24.
- Both sides are flat.
- The venue cash of 999,999.11 equals $1,000,000 + $2.00 net premium − $2.89 venue fees.

The "never settled" order `d38037d2` never reached Webull. No fill was missed on either side, and its cash effect is $0. Two refuters confirmed this independently, one with its own read-only sandbox calls.

**Close PID row P23** (`docs/audit/PID-end-to-end.md:239`, "MONEY candidate, UNVERIFIED"). The evidence now says **NONE**. This document does not edit the PID doc.

### Verified findings

| # | Finding | Evidence | Severity |
|---|---|---|---|
| V1 | `d38037d2` never existed at Webull. It was a BUY of 1 TSLA260925C00395000 at a $1.22 limit, with key `entry\|2026-09-21\|…\|1.22#0`. No fill happened and the cash effect is $0. | sha256 of the key reproduces the id (derivation at webull.py:815). `get_order_detail` returns HTTP 417 "Order not present". The id is in none of the 120 windowed history rows, and the open book is empty. The ledger has 0 order_events rows and 0 fill rows. err.log:424463 (14:16:55 ET, cancel read timeout 2.0 s), 424464 (14:17:00, "could not be settled"), 424574 (14:17:45, 417). | NONE |
| V2 | The "one repeating id" premise was wrong. Three ids were involved: `d38037d2` (103 lines), `ccb1f0c8` (142) and `234bf99` (1). | `grep 'never settled' \| uniq -c` gives 103, 142 and 1, 246 lines in total. The boundary lines are 424569, 435587, 472121, 477160 and 320899. | COSMETIC |
| V3 | Every fill matches the venue, and both sides are flat. | A join of all 120 venue rows to `fill` (venue='webull') found 0 differences. Net premium is +$114.00 for 9/18+ and +$2.00 overall, the same on both sides. `get_account_position` returns []. `total_cash_balance` is 999999.11. **synthesis-checked:** `SELECT round(sum(fees),4),count(*) FROM fill WHERE venue='webull'` returns (2.4105, 48). | NONE |
| V4 | Ledger fees are modelled at $2.41 against the venue's itemised $2.89. Ledger cash is $0.48 too high overall, $0.31 of it in 9/18+. The adapter comment saying no row carries a fee is false. | Venue `fees` arrays: 24 BUY rows at $0.05, 23 SELL at $0.07 and **1 SELL at $0.08 (refuter-found)**, total $2.89. The comment is at webull.py:1834-1838 ("have never returned one"); synthesis-checked on HEAD. The consumers are reporting and cost statistics (broker/base.py:234, storage/roundtrips.py:760, research/metrics.py:159/190, risk/portfolio.py:786-823). No decision flips on it. | **LOW / REPORTING** (report said MONEY; both refuters lowered it). It still breaks the CLAUDE.md §5 provenance rule, because modelled fees are presented as booked ones. |
| V5 | Every multi-contract order reaches Webull as one contract. The leg carries `leg.ratio` (1), and the venue sizes the order from the leg. The book stays right because fills come from `filled_quantity`, but an N-lot exit takes N orders. | 8 of 8 multi-lot orders show venue `total_quantity` '1' where the ledger payload says 3/2/2/2/3/2/2/2. All 120 venue rows are qty 1. webull.py:1356 has `"quantity": str(leg.ratio)`, and :1456 has the order-level `str(intent.quantity)`; synthesis-checked. On 9/24, `ec65771b` filled 1 @0.87 at 19:42:01Z. The second contract took four more orders and filled @0.78 at 19:46:01Z. | OPERATIONAL. The $9 counterfactual is UNVERIFIED. |
| V6 | The standing protective sell has the same flaw: its leg quantity is hard-coded to "1". On 9/21 a 2-lot position was protected for one contract only. | err.log:408309 (2026-09-21 11:40:15 ET) says "2 contracts". The venue row `ec2fb9bc` is STOP_LOSS_LIMIT, total_quantity 1. webull.py:2404 has `"legs": [{**contract, "side": "SELL", "quantity": "1"}]`; synthesis-checked. The switch is off: `protective_orders_enabled false` in config_cache.json:35, and config.py:460 defaults it to False. | **SAFETY, latent** while the switch is off |
| V7 | Four venue orders have no `order_events` row: the standing sells `8eba7630`, `ec2fb9bc` and `2ed13b15`, and the lost entry `ccb1f0c8`. None filled. | The set difference of venue ids minus ledger ids returns exactly these four. The counts are 85+4=89 (9/18+), which matches "the venue reports 89 order(s)" at err.log:537062. | **REPORTING** (report said OPERATIONAL; refuter 2 lowered it because nothing filled and no decision reads it) |
| V8 | On HEAD the exact "never settled" string cannot recur. It survives only in the docstring at webull.py:2855. A `ccb1f0c8`-type id clears on reconcile. A `d38037d2`-type id, which the venue never saw, is still held for the life of the process: it warns every 10 reconciles and blocks entries on that contract and side. | `UNSETTLED_ABSENT_CONFIRMATIONS=3` at :366, `UNSETTLED_REPEAT_EVERY=10` at :390, env name at **:407** (report said :408); all synthesis-checked. The switch appears 0 times in .env and 0 in the plist. `unsettled_legs` is read at engine.py:3665. | OPERATIONAL. It is a conservative block that can miss entries, and loses no money. |
| V9 (refuter-found) | **The live process runs HEAD's behaviour for these paths.** The pid started 15:08 CDT on 9/24. webull.py has changed since then only in f52cf8a (18:28 CDT), and that commit touches no leg-quantity, unsettled or fee lines. engine.py has no commit after 12:16 CDT. | Refuter 2: git log and `git diff f52cf8a^..bea9100`. | NONE. This closes the report's "which commit is live" gap for these paths only. |
| V10 (refuter-found) | **9/21, historical, traced money path.** Standing sells whose status read UNKNOWN blocked every exit for more than 4 hours. Six TSLA260925 calls (C402.5 x1, C400 x2, C397.5 x3) were held overnight past the session-end flatten, and sold on 9/22 for $5.04/sh in total. | 571 lines of "the standing sell is still resting at the venue (unknown); the exit waits a cycle", all on 9/21, from err.log:409200 (11:49:19 ET) to 435591 (15:59:55 ET, a session_end exit blocked). **synthesis-checked:** `grep -c` returns 571. The modelled counterfactual from cboe_delayed bids (15-min delayed, **not a fill**) is $5.55, about $51 better. Whether that was achievable is UNVERIFIED. The likely cause is the pre-fix row parser (`_legs_from_row` docstring: "returned [] for all 71"), UNVERIFIED as the root cause. | **MONEY (historical)**. It cannot recur while `protective_orders_enabled` is false. Whether it can recur once exits v2 arms resting stops is UNVERIFIED. |
| V11 (refuter-found) | On 9/21 the engine kept adding to TSLA260925C00397500 (fills 31 and 32, at 17:11Z @0.85 and 18:21Z @1.02) while that position had one contract of protection and its exits were suppressed. | Ledger fills 31 and 32, together with V6 and V10. | SAFETY (historical; latent while the switch is off) |
| V12 (refuter-found) | **The live bot logs false safety every reconcile.** Since 9/22 it has said "webull reports a resting STOP_LOSS_LIMIT under 2ed13b15/ec2fb9bc/8eba7630". The venue has all three as CANCELLED. The code logs "resting" for any protective-shaped row without checking its status, and the comment says this is the line that tells an operator "the position was not naked overnight". | webull.py:3115-3122; synthesis-checked, no status test. **synthesis-checked:** `grep -c` returns 3,411 lines (the refuter's 1107+1149+1155), the last at err.log:537061 (2026-09-24 16:00:04 ET). | REPORTING. It breaks CLAUDE.md §7: stale must look stale. |
| V13 (refuter-found) | Reconcile's history read covers only part of the book: 89 rows with no pagination key, against 120 in the windowed 2-page read. engine.py says the read is "first page only" and is "skipped on a short budget". A fill older than that page cannot be found by reconcile. | The report's own measurement, plus the engine.py comment above :3665. | OPERATIONAL. The book matches today, and no missed fill has been traced. |
| V14 (refuter-found) | No keys leaked into the SDK logs. Each `WEBULL_*KEY*/SECRET` value from .env appears 0 times in all 7 `webull_trade_sdk.log*` files, and .gitignore:27 covers them. | Refuter 2's count. What wrote those files (newest Sep 22 16:47) is UNVERIFIED. | NONE |
| V15 (synthesis-checked) | **Exits v2 inherits V5 and V6.** Its design assumes the protective STOP_LOSS_LIMIT carries "the whole held quantity" and replaces "quantity up to held" (DESIGN-exits-v2.md:37, :69). The EX-B worktree still sends the leg quantity as the ratio and as "1". | `.claude/worktrees/wf_7acb717d-7fd-2/src/tbot/broker/webull.py:1497` `"quantity": str(leg.ratio)` and `:2793` `"legs": [{…"quantity": "1"}]`. | **SAFETY, latent.** Exits v2 cannot pass acceptance A1-A9 for any position above one lot until V5/V6 are fixed. |

### Refuted, and why

- **"Fee drift is MONEY."** Both refuters rejected this. The venue charged its own fees whatever the ledger said, and no traced decision flips on $0.01-0.03 a fill. The finding is now LOW/REPORTING (V4).
- **"The id was only released when the same decision was re-sent, and those ids never were."** This is wrong for `d38037d2`. It *was* re-sent under the same key at err.log:424585 (14:17:53) and 424691 (14:18:49): "refusing to place a second order for this decision". The pre-fix `_settle_unknown` could not settle an order the venue called "not present". The claim holds for `ccb1f0c8`, whose next entries used new keys at limits 0.98 and 0.97. The pre-fix line citations were also off: the ERROR is at about 2437-2440, not 2277-2280. The corrected severity is REPORTING, since no blocked trade was traced.
- **The 234bf99 evidence.** err.log:329361 is a cancel refusal (`OPENAPI_ORDER_CAN_NOT_BE_CANCEL`), not the settle; the "ORDERS 1" line is 329362. The claim "HEAD settles it on the first reconcile after the fill" is overstated, because the reconcile history read can be skipped (V13). The fact of the historical 49m37s gap stands, at severity NONE.
- **"The place call also hit the 2.0 s timeout" (V1).** No log line shows the place failing, so this is UNVERIFIED. It does not change the conclusion.
- **"Every sell is $0.07."** One sell was $0.08, which closes the $2.88 against $2.89 arithmetic that refuter 2 flagged.

### UNVERIFIED

- That Webull sizes an order from the leg rather than the order-level quantity. This is inferred from 8 of 8 orders, and no test order was placed.
- The $9 (V5) and $51 (V10) counterfactuals. Both depend on book depth or on delayed quotes.
- Whether replay or any other reader rebuilds positions from the `order_events` payload `quantity`, which is wrong on 8 rows.
- Why the `d38037d2` lines stop at 15:59:54 ET. It looks like the end of the session or a restart; the next "Postgres mirror connected" is at err.log:440875, 18:51:20 ET.
- Venue orders before 2026-09-14.
- The $1,000,000 starting balance. It comes from the webull.py:1254 docstring, though the arithmetic closes to the cent.
- Whether the V10 exit-block can recur on HEAD with protective orders on.

### Proposed fix group FG-VENUE

**Files:**
- `src/tbot/broker/webull.py`: the leg payload at :1356, the protective payload at :2404, the fee read at :1834-1847, the "resting" log at :3115-3122, and the absent-id path at :366/:407.
- `src/tbot/storage/trades.py`: `record_order` at :284, for the standing-sell and lost-order rows.
- The caller that places standing sells. Its location is UNVERIFIED; it is probably in engine.py.

**Change:**
1. Send the real size on the leg: `str(intent.quantity * leg.ratio)` and `str(int(quantity))`, with the order-level quantity kept equal. Before anything is armed, the **operator** confirms with one 2-lot paper order that the venue records `total_quantity` 2. An agent does not place that order.
2. Book the venue's itemised per-row `fees` (from `actual_value`) under a new `venue_recorded` fee basis, keep the model only as the fallback, and correct the docstring.
3. Write standing sells, and orders lost at place time, to `order_events`.
4. Say "resting" only for a row whose status is live. Otherwise log it as cancelled or filled at WARNING.
5. **Operator's call, because it changes a safety default:** whether a `d38037d2`-type id should clear after 3 conclusive reads plus a detail 417 "Order not present".

**Tests, named after the mistake:**
- `test_leg_quantity_carries_the_whole_order_size`
- `test_protective_sell_covers_the_whole_position`
- `test_venue_row_fees_are_booked_not_modelled` (it must include the $0.08 row, so a flat per-side constant fails)
- `test_every_venue_order_has_an_order_event`
- `test_a_cancelled_standing_sell_was_logged_as_resting`
- `test_an_order_the_venue_never_saw_blocked_its_leg_for_the_whole_process` (only if the operator approves item 5)

**Must merge first:**
- **REST pass 2** (`wf_4ee7c5cd-fcc`), which edits webull.py, engine.py and storage/trades.py.
- **Exits v2 EX-B** (`wf_7acb717d-7fd-2/7/8`), which edits webull.py and broker/base.py.
- **Exits v2 EX-D** (`wf_7acb717d-7fd-3/11`), which edits storage/trades.py and schema.sql.

The better route is to hand items 1 and 4 to exits v2 as a follow-on to EX-B, before G-C/G-F. Its one-resting-sell-per-lot design (V15) depends on them.

---

## 2. Recording: why the option book has holes

### Verified answer

The recorder did write every cycle. **The history was then destroyed.** Both the file name and the date partition come from the vendor's own `snapshot_ts`.

- `cboe_delayed` stopped advancing its stamp from **2026-09-22 23:42:33 ET** (`cboe_delayed@2026-09-23T03:42:33+00:00`) to **2026-09-24 13:41:26 ET**, about 38 hours.
- Throughout that window every cycle's write hit the same file path and overwrote it (`os.replace`), and it was filed under `date=2026-09-22`.
- As a result there is no `date=2026-09-23` partition, and `date=2026-09-24` starts at 13:41:26 ET.
- The same collapse hit **sqlite `chain_summary` and `gex_levels`** (refuter-found). Three stores lost the same window from one root cause.

The 5-minute stockanalysis bars the Opening Drive and the regime read trade on are never persisted anywhere.

### Verified findings

| # | Finding | Evidence | Severity |
|---|---|---|---|
| R1 | `OptionBookRecorder.record()` has no staleness gate. The file name comes from `snapshot_key`, which for a stamped source is `f"{source}@{snapshot_ts}"` with no quantisation. The partition is `market_date(snap.snapshot_ts)`. So while the vendor stamp is frozen, each cycle overwrites the last and files it under the stale date. | option_book.py:555 (record) and :591 `_day_dir(self.root, asof) / _part_name(rows[0]["snapshot_key"])`; option_book.py:308 (`_part_name`, "a pure function of the snapshot key"); app.py:1566 `asof = market_date(snap.snapshot_ts)` into :1573. All synthesis-checked. db.py:224-274 (`chain_snapshot_key`). **synthesis-checked:** the partitions are `date=2026-09-16 … 22, 24`, with no 23. | OPERATIONAL |
| R2 | The freeze window is 2026-09-23T03:42:33Z to 2026-09-24T17:41:26Z, about 38.2 h. A single row was overwritten in place for all of it. | Parquet `date=2026-09-22/book-0003-37858d9e3bccca73.parquet`: key `…03:42:33Z`, `recorded_at` 2026-09-24T17:41:36.882Z, `data_age_s` 137,638.46. The first fresh key is `…2026-09-24T17:41:26+00:00`. The recovery is logged at err.log:531986 (13:42:38 ET, "cboe_delayed dead -> healthy"). | OPERATIONAL |
| R3 (refuter-found) | **The same collapse hit sqlite `chain_summary` and `gex_levels`,** through their `ON CONFLICT(snapshot_key) DO UPDATE` upserts. Aggregate rows for about 638 cycles (spot, atm_iv, put/call OI, GEX) were folded into one row each. The proposed fix only patched option_book.py. | history.py:66-73 (`_CHAIN_SUMMARY_SQL`) and :84-89 (`_GEX_SQL`); synthesis-checked. **synthesis-checked (ro):** `chain_summary` for that key has `recorded_at` 2026-09-24T17:41:36.565Z and `data_age_s` 137638. `gex_levels` has `recorded_at` 17:41:36.881Z. There is exactly **1** `cboe_delayed` row with `snapshot_ts` in the freeze window. The Postgres mirror is UNVERIFIED but is expected to match. | OPERATIONAL |
| R4 | This is a coverage gap, not a design choice. The idempotency promise covers re-running *one* cycle, and no test covers a vendor stamp that repeats across distinct cycles. Replay infers degradation only indirectly, from `degraded_gap_s` (180 s, `_DEGRADED_CYCLE_MULTIPLE=3.0` at option_book_replay.py:337). No row carries a stale flag. | option_book.py:32-40 docstring. There are 73 tests in tests/test_option_book.py, and none mentions frozen, freeze, repeat or vendor. | OPERATIONAL (test-coverage gap) |
| R5 | The 5-minute bars are never persisted. They live only in `bar_cache`, a local dict in `build()`, and in `dashboard.intraday`. | app.py:4509, :4543, :4547, :4599. A grep of all of src/ for BarRecorder, record_bars or intraday-recording finds nothing. `~/.trading-bot/parquet/` holds only `option_book/`, and no sqlite table has "bar" in its name. | OPERATIONAL |
| R6 (refuter-found) | The live risk path did not trade on the frozen book. No ORDERS line exists for 2026-09-23 in err.log, and L2 refused opening ("critical source down: cboe_delayed (confirmed 2x)" at 13:41:36 ET on 9/24). | Refuter 2's grep. | NONE. This bounds R1-R3 to research and backtest integrity, not money. |

### Refuted, and why

- **"`chain 4612` held for 1,028 consecutive cycles from 2026-09-22 09:30:41 ET, which proves the freeze."** Both refuters refuted this. `chain N` is `len(snapshot.quotes)` (engine.py:950): the listed-contract inventory, which is stable across a session by construction. It is **not a staleness signal**, and should not be reused as one.
  - On 9/22, `chain_summary` and parquet show 327 distinct keys advancing every 1-2 minutes (07:13Z to 23:59Z), while the log read `chain 4612`.
  - The real onset is about 14 h later than claimed. Counting from the true onset gives 639 cycles, not 1,028.
  - The mechanism and the lost 9/23 stand. The timeline in the report does not.
- **"Postgres or chain_summary might share the defect" was left as UNVERIFIED.** It was checkable, and it does share it (R3).

### UNVERIFIED

- **Why `cboe_delayed` froze.** It may be the vendor, or a fetcher or parser that stopped re-parsing a changed body.
- **Whether the health-reporting fix now marks a frozen feed DEGRADED/DEAD.** The fix is `test_a_live_stock_print_kept_a_frozen_option_feed_healthy`, near app.py:5280-5294. Its test was not run.
- **Whether the Postgres mirror shows the same single-row collapse.** Postgres was not reached.
- **How compaction behaves if the fix changes the `_part_name` pattern.** Compaction (`_compact_if_due` / `_sweep_older_sessions`) consumes that same pattern. This must be checked before merging the fix.
- **How many overwrites actually happened in the window.** About 638 is inferred from the log.
- **The live process's effective `option_book_*` config.** Only the defaults in config.py were read.
- **Whether `learning/shadow.py` excludes the degraded window by some other path.**

### Proposed fix group FG-REC (fold into the scheduled S5 group)

This is PID row P21/V6. It is already scheduled as **S5** (`PID-end-to-end.md:204, :237, :382`), with acceptance test `test_a_degraded_session_left_no_book_to_replay`. Build it as part of S5, not as a new group.

**Files:**
- `src/tbot/storage/option_book.py`
- `src/tbot/storage/history.py`
- `src/tbot/storage/schema.sql`, if a per-cycle observation table is chosen
- `src/tbot/app.py`: the `_record_history` call site at :1546-1573
- A **new** file `src/tbot/storage/bar_book.py`, so that `data/bars.py` stays untouched

**Change:**
1. Partition the option book by `market_date(snap.ingest_ts)`. Keep the `market_date` *column* as the vendor's session.
2. Make the part name `snapshot_key + digest(ingest_ts)`, so that:
   - a genuinely new cycle writes a new file;
   - a true re-run of one cycle still collides and dedupes;
   - `load_option_book`'s keep-newest dedup (option_book.py:946-949) keeps reads unchanged.
3. Add a nullable `stale` / `beyond_ceiling` column, set against the 1200 s ceiling used by chain_router.py:443 and R9.
4. For `chain_summary` and `gex_levels`, stop an unchanged vendor stamp from erasing distinct cycles. Either:
   - (a) add a per-cycle observation row keyed on `(snapshot_key, ingest_ts)`; or
   - (b) keep the upsert, but record `first_seen`, `last_seen` and `cycles_seen`, so the freeze is visible instead of silent.

   Winston decides between (a) and (b). **Do not change `chain_snapshot_key` itself.** Other tables join on it.
5. Add a bar recorder keyed on `(symbol, interval, bar_ts)` and partitioned by the Eastern market date. Call it from `_record_history` using `self.dashboard.intraday`, wrapped so that it can never stop a cycle.

**Tests, named after the mistake:**
- `test_a_frozen_vendor_stamp_erased_every_intervening_cycle`
- `test_a_degraded_session_left_no_book_to_replay` (the S5 acceptance test)
- `test_the_partition_used_the_vendors_frozen_stamp_not_the_ingest_day`
- `test_a_stale_row_was_not_flagged_for_learning_to_exclude`
- `test_a_frozen_stamp_collapsed_chain_summary_and_gex_to_one_row`
- `test_the_five_minute_bars_the_opening_drive_traded_on_were_never_recorded`
- `test_compaction_merged_two_cycles_that_share_a_vendor_stamp` (guards the compaction question above)

**Must merge first:**
- **REST pass 3** group `wf_e7b007d6-6e4-4`, which edits `storage/history.py`, `data/chain_router.py` and `web/api.py`.
- **REST pass 3** group `wf_e7b007d6-6e4-2`, which edits `app.py`.
- **REST pass 2** (`wf_4ee7c5cd-fcc`), which edits `app.py`.
- **Exits v2 EX-D** (`wf_7acb717d-7fd-3/11`), which edits `schema.sql`. This only matters if option 4(a) is chosen.

`option_book.py` is not held by any running build: none of the worktrees' diffs touch it. It was fixed once already this cycle, in storage-books#7 (commit 1a67da1ba), so there is precedent for editing it.

---

## 3. Identity: which code ran, and is the loop alive

### Verified answer

**No SHA is logged, anywhere.** Both boot lines lack it: app.py:5980 "resuming after a previous run…" and app.py:6062 "command centre on…" (synthesis-checked). This is release **gate 7**, currently FAIL.

**`heartbeat` and `capability_event` have 0 rows and no writer.** Synthesis-checked `mode=ro`: (0,) and (0,). The process's real signals of being alive are `Watchdog.beat()`, which lives in memory only, and the Checkpoint JSON file. Both run at app.py:1395-1396, and neither reaches the ledger. **This work is already scheduled as S5.** The investigator did not know that.

### Verified findings

| # | Finding | Evidence | Severity |
|---|---|---|---|
| I1 | The git SHA is never logged, at boot or anywhere else. | A grep of src/tbot for `git rev-parse\|GIT_SHA\|git_sha\|commit_hash\|__version__\|build_info\|describe_build` finds 0 hits. More than 15 restarts in err.log from 9/18 to 9/25 carry no SHA. HEAD is bea9100 with 228 dirty entries. tbot is an editable install, and `/usr/bin/git` 2.50.1 is present. | **OPERATIONAL, and it blocks the release** (gate 7; PID P22/V7) |
| I2 | `heartbeat` and `capability_event` have 0 rows and no INSERT or UPDATE anywhere. By contrast, `source_health_event` has 742 rows through its working `record_source_health` writer, which rules out a WAL-visibility false negative. | schema.sql:452-458 and :484-489. shadow.py:574 ("`heartbeat` or `capability_event` carries none today"). health_log.py:86 and :170, app.py:1626. supervisor.py:86-92 and :119-161; app.py:1013-1030. | **SAFETY for venue identity; OPERATIONAL for loop-aliveness alone.** PID P5 (`PID-end-to-end.md:221`) grades "armed venue not recorded" as SAFETY. |
| I3 (refuter-found) | **The investigator's proposed heartbeat would not close the gap.** It writes `component='loop', status='ok'`, with no venue, armed state, level, elapsed_s or SHA. Gate 7 and S5 require all of those every cycle. Built as proposed, it would make the row count greater than 0 and still fail the gate. That is the CLAUDE.md "built, tested, and doesn't close the gap" defect. | PID-end-to-end.md:160 (N7), :205 (V7), :221 (P5), :377. | SAFETY (a design defect in the proposal) |
| I4 (refuter-found) | A precedent for this test already exists. `tests/test_the_observability_tables_had_no_writer.py` covers `market_session` and `source_health`, including "reached from run_once", "a real cycle fills both tables", "never stops a cycle" and "nothing in the trading path reads it". There is no `tests/test_health_log.py`. | synthesis-checked: `grep -n '^def test_'` finds tests at lines 60-813, among them :409, :438, :479 and :565. | NONE (resolves the report's open item) |
| I5 (refuter-found) | None of the worktrees contains a heartbeat or capability_event writer. `DESIGN-followups-2026-09-24.md` does not propose one either. | Refuter 1 scanned the worktrees and the doc. | NONE |

### Refuted, and why

Nothing in the facts was refuted. The investigator's claims were correct and were reproduced by two refuters. Two things were corrected:

- **Severity.** Venue identity is SAFETY, per PID P5. The SHA gap blocks the release, per gate 7.
- **Scope.** It was presented as a fresh proposal. It duplicates the scheduled S5 group, and a separate app.py writer would collide with S5 on the same file.

### UNVERIFIED

- Whether config.py or engine.py need changes. Neither refuter read them in full.
- In-flight, unwritten edits by running agents to app.py:1395-1396 or to the boot lines. Only the on-disk worktrees were checked.
- **The cheaper stopgap.** It would put the SHA in the per-cycle Checkpoint JSON (app.py:1013-1030), with no new table. It was raised by refuter 2 and has been neither evaluated nor rejected.

### Proposed fix group FG-ID (this is S5; build it as S5)

**Files:**
- A **new** `src/tbot/ops/build_info.py`, which runs local `git rev-parse --short HEAD` and `status --porcelain` with a timeout. On any failure it returns the sentinel `sha=unknown` and never raises.
- A **new** `src/tbot/storage/heartbeat_log.py`
- `src/tbot/app.py`: the boot lines at :5980 and :6062, the `--status` block near :386, and the per-cycle site at :1395-1396

**Change:**
- Log the SHA plus a `+dirty` flag in both boot lines and in `--status`.
- Upsert `heartbeat` every cycle on the natural key `component`, with **venue, armed, level, elapsed_s and SHA**.
- Insert into `capability_event` only when the level changes.
- Wrap both writes so that neither can stop a cycle, following the pattern of `_record_refusals` at app.py:1417-1485.

**Tests, named after the mistake:**
- `test_the_boot_line_did_not_say_which_code_ran`
- `test_a_dirty_checkout_booted_without_a_dirty_flag`
- `test_git_absent_failed_boot`
- `test_heartbeat_had_no_writer_and_stayed_empty`
- `test_the_heartbeat_did_not_say_which_venue_was_armed`
- `test_two_restarts_duplicated_the_heartbeat_row`
- `test_an_unchanged_level_flooded_capability_event`
- `test_the_heartbeat_writers_are_reached_from_run_once`
- `test_nothing_in_the_trading_path_reads_the_heartbeat`

**Must merge first:** REST pass 2 (`wf_4ee7c5cd-fcc`) and REST pass 3 `wf_e7b007d6-6e4-2`. Both edit `app.py`.

**Sequencing:** give FG-REC and FG-ID to **one** S5 group. They share `app.py`, and CLAUDE.md allows one owner per shared file.

---

## Merge order implied by the above

1. **REST pass 2** frees app.py, webull.py, engine.py and storage/trades.py.
2. **REST pass 3** frees app.py and storage/history.py.
3. **Exits v2 EX-B and EX-D** free webull.py, base.py, trades.py and schema.sql.
4. **FG-VENUE** items 1 and 4, handed to exits v2 before G-C/G-F. Then the operator places one 2-lot paper order to confirm the sizing.
5. **S5** (FG-REC + FG-ID).
6. **FG-VENUE** items 2, 3 and 5.

Item 5 of FG-VENUE is the operator's decision.
