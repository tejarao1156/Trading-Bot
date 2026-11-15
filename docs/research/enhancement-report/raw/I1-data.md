# I1 - What data we store and what we lack

Agent: I1 (data inventory and gaps). Written Sun 15 Nov 2026, 01:10 ET (market closed). Read-only research. No repo file was changed. Tags: [V] verified (file:line, URL + date, or query + result). [NV] not verified. Evidence tiers: T1 measured in our own data, T2 primary source, T3 secondary source, T4 reasoning only.

## 1 Scope and method

I read these documents in full: CLAUDE.md (all 1,218 lines), docs/audit/research/LEDGER-what-has-been-tried.md (all 230 lines), docs/TEJAS-REVIEW.md, docs/STRATEGY-DATA-MAXIMAL-CAPTURE-PLAN-2026-11-13.md, scripts/dead_tables_baseline.txt. I read the first 470 lines of docs/WIRING-LEDGER.md. That file is dated 20 Sep 2026 and is stale for data questions. I read the first 100 lines of docs/research/research.md (its baseline of what the app has, and our rules) and the headings of the rest; it covers five open-source repos, not our stores. I also read one finding group of docs/research/supabase-free-tier-as-system-of-record-for-a-real-time-tsla-.md.

I found and read two earlier data notes that the task did not name: docs/audit/research/data-storage-completeness-2026-11-09.md and docs/audit/research/data-capture-enhancement-audit-2026-11-11.md. I checked each of their claims against the live stores. Section 4 gives the result.

What I queried (all read-only):

| Source | Method | Count |
|---|---|---|
| Live ledger ~/.trading-bot/tbot.sqlite3 (262 MB, WAL) | `sqlite3 -readonly`, and python -I with `mode=ro` | 57 tables, 2 views, every table counted |
| Parquet option book | pyarrow metadata and column reads | 44 date partitions, 382 files, 6,368,571 rows |
| bars/, held_watch/, market_detail/, macd_rsi_watch/ | line and key counts | 83 bar files |
| lab_events.jsonl | full parse | 57,473 lines, 29 books |
| llm.sqlite3 and three other LLM sqlite files, mirror_queue.db | counts | 5 files |
| logs/tbot.err.log (209 MB, 1.6M lines) | dated `grep -c` | 12 sessions |
| Source: schema.sql, option_book.py, bar_book.py, postgres.py, webull_quotes.py, config.py, app.py | read and grep | - |
| Webull docs, Cboe quote endpoint | `curl` with neutral User-Agent, 15 Nov 2026 | 1 page, 8 quote calls |

The path to the ledger needs a warning. The task brief says the ledger is `ledger.sqlite3`. That file is 0 bytes (ls, 8 Nov). The real ledger is `tbot.sqlite3` [V config.py:3841-3848]. A second 0-byte `tbot.sqlite3` sits in the repo root, and a 0-byte `tbot.db` sits in the data folder [V ls].

What I did not do: I did not query Postgres. I did not run any repo script. I did not test any vendor beyond the Webull docs and the Cboe free quote endpoint. One stray file exists: my first `curl -o` call wrote a 194-byte error body to `/tmp/ignore_resp_18974` by mistake. I left it in place (rule: no deletes). The caller may remove it.

## 2 Findings

### 2.1 What we store (inventory)

**F1 [V] Store map.** The data folder holds 25 GB. The disk has 35 GiB free (92% used) [V `du`, `df`, 15 Nov]. Most of the 25 GB is the vendor cache, not our own record.

| Store | Size | Content | Span | Mirrored to Postgres? |
|---|---|---|---|---|
| tbot.sqlite3 (ledger) | 262 MB | 57 tables (F2). News tables are about 200 MB of it [V `dbstat`] | 13 Sep to 15 Nov | 14 tables only (F13) |
| parquet/option_book | 201 MB | 44 columns per contract per minute (F4) | 16 Sep to 13 Nov, 44 partitions | no |
| bars/ | 32 MB | 1-minute bars as JSONL: TSLA 35 files, SPY 24, QQQ 24 | TSLA 28 Sep to 13 Nov; SPY and QQQ 13 Oct to 13 Nov | no |
| lab_events.jsonl | 28.8 MB | Strategy Lab journal: 57,473 lines, 29 books | 14 Sep to 13 Nov | no |
| held_watch/ | 6.2 MB | 5-second quotes with sizes, only while a lot is held; 8,583 lines | 23 Oct to 12 Nov, 9 files | no |
| market_detail/ | 2.5 MB | GEX by strike, top flow contracts, near-money chain table per cycle | 9 Nov to 13 Nov, 5 files | no |
| macd_rsi_watch/ | 4.6 MB | record-only MACD/RSI watch of TSLA, SPY, QQQ | 19 Oct to 13 Nov | no |
| databento_cache/ | 22 GB | OPRA cbbo-1m, definitions, XNAS.ITCH ohlcv-1m. 98 .bin files (15.7 GB) and 62 .csv copies (7.6 GB) [V `ls`] | 2018 to Oct 2026 | no |
| backups/ plus root copies | about 3 GB | manual pre-merge copies of the ledger | newest 11 Nov | no |
| llm.sqlite3 and 3 sibling files | under 0.2 MB | Jev views and call accounting | 9 Nov to 14 Nov | no |
| JSON state files | about 0.5 MB | lessons.json (83 lessons), calibration, trials, boards, nightly markers, event_study.json | event_study as_of 3 Oct | no |
| logs/tbot.err.log | 209 MB | the only record of per-cycle chain coverage, timeouts and request counts | 14 Sep to now, never rotated | no |

**F2 [V] The 57 ledger tables.** schema.sql declares 57 tables and the live ledger holds the same 57 [V `comm` of both lists]. Counts were taken from 01:00 to 01:10 ET and live tables keep growing (for example `news_item` 169,046 at first count and 169,049 at the last). Two views (`long_term_fills`, `long_term_trades`) are created elsewhere. Dates are UTC, first to last, all 2026. W is the writer module. R is the reader found by grep of `FROM`/`JOIN`; a dash means no reader in src/.

| Table | Rows | First to last | W | R |
|---|---|---|---|---|
| option_contract | 111 | 09-14 to 11-13 | storage/trades | app, api, roundtrips |
| order_events | 288 | 09-14 to 11-12 | trades | roundtrips, app |
| fill | 163 | 09-14 to 11-12 | trades | roundtrips, app, learning |
| decision | 114, all `buy` | 09-14 to 11-12 | trades | none in src/ |
| rejection | 39,144 | 09-14 to 11-14 | trades | api, shadow |
| account_snapshot | 48,766 | 09-20 to 11-15 | trades | trades |
| trade_postmortem | 80 | 09-14 to 11-12 | postmortem | postmortem, db |
| capital_event | 2 | 10-14 to 11-03 | capital CLI | capital, app |
| position_price_snapshot | 2,319 | 10-29 to 11-12 | engine | none, by test |
| post_exit_price_trace | 399 | 11-10 to 11-12 | post_exit_trace | post_exit_trace |
| exit_shadow | 136 | 10-05 to 11-12 | exit_shadow | exit_shadow |
| market_session | 38 | 09-21 to 11-13 | sessions | sessions |
| chain_summary | 13,908 | 09-13 to 11-13 | history | app, jev_inputs |
| gex_levels | 13,908 | 09-13 to 11-13 | history | premarket_call, db |
| news_item | 169,046 | 09-18 to 11-15 | news_store | jev_inputs |
| news_cluster | 21,266 | 07-27 (2017) to 11-15 | news_store | jev_inputs, api |
| news_cluster_member | 123,459 | - | news_store | jev_inputs |
| source_health | 25 | 09-20 to 11-15 | health_log | health_log |
| source_health_event | 6,952 | 09-19 to 11-15 | health_log | health_log |
| capability_event | 1,387 | 10-04 to 11-14 | health_log | health_log |
| heartbeat | 1 | 11-15 | host_gap | host_gap |
| host_gap | 29 | 10-19 to 11-09 | host_gap | host_gap |
| schema_version | 13 | 09-14 to 11-13 | db | db |
| databento_spend | 125 | 09-17 to 10-29 | databento CLI | databento_cli |
| shadow_prediction | 1,243 | 09-17 to 11-13 | shadow | api, shadow |
| shadow_prediction_context | 690 | 10-16 to 11-13 | shadow | shadow |
| shadow_decision_features | 66 | 11-10 to 11-13 | shadow | shadow |
| shadow_arm_session | 21 | 10-16 to 10-29 | shadow | shadow |
| vrp_shadow_structure | 56 | 11-09 to 11-15 | vrp_shadow | vrp_shadow |
| signal_reading | 3,293 | 09-18 to 11-12 | signal_reading | signal_reading |
| macd_rsi_bar | 908 | 10-19 to 11-13 | macd_rsi | macd_rsi, api |
| long_term_prediction | 699 | 10-28 to 11-13 | shadow | tier_promotion, daily_review_inputs (named in their docstrings; no literal `FROM` hit) |
| long_term_decision_features | 74 | 11-10 to 11-13 | shadow | none |
| long_term_sizing_overlay | 249 | 11-09 to 11-13 | shadow | none |
| long_term_giveback_shadow | 5 | 11-09 to 11-12 | own module | own module |
| long_term_trend_shadow | 3 | 11-12 | own module | own module |
| strategy_parameter_proposal | 9 | 11-12 to 11-13 | parameter_tuner | parameter_tuner |

**F3 [V] 20 tables hold 0 rows** (query: `count(*)` per table, 15 Nov). Eight have no writer anywhere and match scripts/dead_tables_baseline.txt: `flow_interval`, `strategy`, `strategy_version`, `position`, `reflection`, `source_reliability`, `model_call`, `quota_ledger`. Twelve have a writer that has never fired:

| Empty table | Why, from code |
|---|---|
| signal_desk_decision_features | Built 13 Nov (schema v19). No signal_desk reading exists after 12 Nov: `signal_reading` has no row on 10 Nov or 13 Nov. The new write path has never run live. |
| shadow_sizing_overlay | Only long_term used the overlay. Its 214 rows moved to `long_term_sizing_overlay` on 11 Nov [shadow.py:1428]. |
| premarket_volume_flag | The provider is `None` on every boot. No live pre-market volume feed exists [app.py:3843-3865]. |
| premarket_call | `premarket_recorder_enabled` is False [config.py:2123]. |
| strategy_parameter_candidate, strategy_parameter_version, strategy_parameter_auto_promotion | No proposal ever reached `proposed` status. All 9 proposals say `insufficient`. |
| signal_reading_hold, reading_prior_verdict, model_proposed_book | Writers are built and never called [dead_tables_baseline.txt:55-57]. |
| manual_close_request, long_term_proposal_resolution | Operator-action tables. No action yet. |

**F4 [V] The parquet option book.** One snapshot per 60-second cycle. A row is one contract in a band: abs(delta) 0.02 to 0.70 and DTE up to the configured limit (default 60 [option_book.py:174]; config 105 [config.py:1963]; observed maximum 73 on 3 Nov). The schema has 44 columns [option_book.py:193-302]. Compression is zstd. Files merge every 30 cycles [option_book.py:179]. One full session writes 7.0 to 7.7 MB and 216,000 to 244,000 rows, about 31.6 bytes per row [V `du` and metadata, 28 Oct, 29 Oct, 5 Nov]. Partition names are Eastern market dates; four are weekend partitions (19, 20, 26, 27 Sep).

Rows by source tier [V]: webull_chain 3,910,494; nasdaq_chain 1,543,782 (modelled greeks, `greeks_source=solved`); cboe_delayed 914,295 (15-minute delay). The tier changed twice. Nasdaq and Cboe ran until 25 Sep. The Webull chain carries every cycle from 28 Sep. Tiers must never be pooled (CLAUDE.md section 5). The ledger's `chain_summary` shows the same change by day.

On Webull rows these fields are filled on 100% of rows: bid, ask, bid_size, ask_size, last, volume, open_interest, iv, delta, gamma, theta, vega, quoted_at, quote_age_s (28 Sep to 13 Nov). On the Nasdaq tier (17 Sep sample) sizes were filled on 13.5% of rows and `quoted_at` on 0%. Quote sizes are therefore already stored for in-band contracts since 28 Sep.

**F5 [V] Coverage by day is the main data-quality fact.** Count of in-session (09:30 to 16:00 ET) `webull_chain` snapshots per trading day, 28 Sep to 13 Nov, 35 days. A full session is 390. Source: `chain_summary`, cross-checked with parquet.

| Coverage | Days | Which |
|---|---|---|
| 90% or more (351+) | 11 | 28, 29, 30 Sep; 1, 5, 8, 13, 14, 19, 28, 29 Oct |
| 50% to 90% | 6 | 7 Oct; 2, 4, 5, 6, 9 Nov |
| 10% to 50% | 6 | 9, 22, 23 Oct; 3, 11, 12 Nov |
| under 10% (fewer than 39) | 12 | 2, 6, 12, 15, 16, 20, 21, 26, 27, 30 Oct; 10 and 13 Nov |

The total is 6,462 snapshots, which equals 16.6 full sessions or 47.3% of the 13,650 possible. The last four sessions hold 30, 81, 71 and 32 snapshots (10 to 13 Nov). Parquet rows per snapshot fell from about 600 to about 300 on those days. The wing band abs(delta) 0.02 to 0.06 held 1,564 rows on 12 Nov and 795 on 13 Nov, against 43,000 to 67,000 on full days [V]. Two causes:

1. Host sleep. `host_gap` logged 29 gaps and 42.2 in-session hours lost between 19 Oct and 9 Nov [V query]. One gap was 65.4 hours (19 Oct 19:36 to 22 Oct 13:00 ET).
2. Webull read timeouts. The log shows `read timeout=3.0` errors and the line "hot coverage 43% (120/278) below the 90% floor ... refusing the cycle" on 12 Nov 10:31 ET. Chain refusals per day: 6 on 28 Oct, 166 on 29 Oct, 253 on 3 Nov, 484 on 10 Nov, 459 on 11 Nov, 464 on 12 Nov, 361 on 13 Nov [V `grep -c` of the log by date]. The refusal is a trading-safety rule and stays. The root cause of the timeouts is not known [NV].

**F6 [V] Quote freshness differs by delta bucket.** Median `quote_age_s` on 29 Oct: 183 s for abs(delta) 0.02 to 0.06, and 5 to 6 s for abs(delta) above 0.06. On 5 Nov: 303 s and 9 s. The 90th percentile over all rows is 302 to 786 s. The wings are warm, not live (refreshed about every 5 minutes). A study of tail pricing sees stale wing quotes.

**F7 [V] Duplicate rows exist in raw parquet.** On 13 Nov: 15,043 rows, 14,771 distinct (snapshot_key, occ_symbol), so 272 duplicates (1.8%). The other three days I tested had none. The module says the loader de-duplicates [option_book.py:32-38]. Any reader that bypasses `load_option_book` double counts.

**F8 [V] Bars.** TSLA 1-minute bars: 390 bars on every session from 29 Sep to 13 Nov, regular hours only (09:30 to 15:59). They are complete even on 20 and 21 Oct, when the host slept, because the bar feed backfills. SPY and QQQ 1-minute bars exist for 23 full sessions from 14 Oct, written for the MACD/RSI watch [V watch_bars.py:60, macd_rsi_watch.py:89]. No pre-market or after-hours bar is stored. The pre-market recorder is off [config.py:2123].

**F9 [V] Strategy Lab.** 57,473 journal lines: 55,056 `beat`, 758 `reject`, 547 `open`, 547 `close`, 310 `stuck`, 255 `skip`. 29 books appear. 23 have trades. Six have none (F_macd, F_macd_inv, G_neggamma, G_neggamma_inv, J_rsimacd_loose, J_rsimacd_loose_inv). Closed trades per book run from 9 to 68. Four books have 30 or more closes (E_meanrev 65, E_meanrev_inv 68, A_short 37, C_middle 30). Those closes are not independent (overlapping windows). An `open` line holds: spot, live_spot, entry, limit, spread, fees, friction, theo, delta, dte, confidence, trigger, carried_by, gates. A `close` line adds exit, net, reason, held_hours. A `reject` line holds only book, codes, confidence and contract.

**F10 [V] Other record-only stores.** `held_watch` ticks every 5 s while a real lot is held, with bid, ask, sizes, quote time, mark and spot bid/ask. `market_detail` stores, per cycle, GEX call/put/net by strike (24 strikes in the first line), the top flow contracts (9 in the first line: volume, open interest, premium, unusual flag) and a near-money chain table (12 rows in the first line), from 9 Nov. It follows the same chain gaps (236 lines on 9 Nov, 39 on 10 Nov).

**F11 [V] Vendor history.** `databento_spend` holds 125 rows, settled USD 32.03 [V sum]. 49 OPRA cbbo-1m purchases settled: 30 single historic sessions (2018 to 2024, including 3 Mar 2020, 19 Mar 2020 and 5 Aug 2024, which the 16 Oct note N5 names as stress episodes) and 19 recent purchases (24 Aug to 9 Oct 2026). Cost: USD 24.50 for 15.34 GB, about USD 1.60 per GB [V]. A recent single session is 220 to 232 MB for USD 0.28 to 0.36. Nine reservations stay in state RESERVED (USD 3.19) after failed requests. The ledger note of 16 Oct says "the held sessions contain no stress episode" and "all held data is TSLA". Both are stale: the 30 historic sessions include stress days, and SPY/QQQ underlying data was bought (XNAS.ITCH, 20 settled rows).

**F12 [V] LLM stores.** The Jev sidecar runs: PID 64787 (`scripts/llm_shadow.py --serve`) started 14 Nov 21:01, and `llm.sqlite3` holds 5 `jev_view` rows (9 to 13 Nov): 4 answered (1 resolved UP, 3 unresolved with reason ENTRY_GAP) and 1 missed on 13 Nov (the call was refused). The comment in dead_tables_baseline.txt ("nothing starts the sidecar on this host") is therefore stale. Prompts and replies are stored as SHA-256 hashes and character counts, not as text, in `llm_call`. The council boards are JSON files; two of them were last written on 9 Nov.

**F13 [V] Mirror and backups.** Postgres mirrors 14 ledger tables [postgres.py:400-458]: option_contract, strategy, strategy_version, order_events, fill, capital_event, decision, rejection, exit_shadow, premarket_call, trade_postmortem, account_snapshot, chain_summary, gex_levels. The mirror is current: `mirror_queue.db` has 0 pending, 0 dead letters, and cursors at the table heads. Not mirrored: shadow_prediction and every other learning table, `long_term_*`, `signal_reading`, `macd_rsi_bar`, news, the parquet book, bars, lab_events, held_watch, market_detail. I found no code that schedules a ledger backup (grep of src/ and scripts/ for `VACUUM INTO` and `.backup(` finds only a temporary analysis copy in research_daily.py). The newest backup is a manual copy of 11 Nov (`tbot.sqlite3.bak-pre-lt-split-20261111T210706`). A loss of this one Mac disk loses the whole option book, all bars, the Lab journal, and all shadow evidence since the 11 Nov copy. The research notes are also outside git: `docs/audit/` is git-ignored [V `git check-ignore`, .gitignore:71].

**F14 [V] Adding a ledger table has a cost.** The Postgres reconnect applies every `CREATE` in schema.sql, even for local-only tables. The reconnect used 18.02 s of a 19 s stage budget after one new table on 13 Nov, and the budget was widened to 21 s [postgres.py:255-290]. New high-volume capture should go to a separate local file or Parquet, not to schema.sql.

### 2.2 What is recorded at the moment of decision

**F15 [V] Per strategy, as of 15 Nov 2026.** `trade_postmortem` holds 80 round trips: opening_drive 63 (one on the simulator), long_term 12, mean_reversion (signal_desk) 4, macd_rsi 1.

| Strategy | Recorded at the decision | Not recorded |
|---|---|---|
| opening_drive (shadow only since 29 Oct) | `shadow_prediction`: entry bid, ask, mid, 4 greeks, iv, spot, spot source, confidence, quantity, `risk_allowed`, `refusing_rule`, 1-hour result. `shadow_prediction_context`: rich premium, band, limit basis (690 rows). `shadow_decision_features`: move, session open, last, MACD histogram, EMA, RSI, close, bars, ADX, bar age, quote age, in-window flag, `why` text. Real entries carry the prose `decision.rationale`. | The feature table holds 66 rows, all of signal `opening_drive_confidence_refused`, 10 to 13 Nov. The 62 real trades of Sep to Oct have no structured features (capture began 7 to 10 Nov). No dial values in force. No bid/ask sizes in the row (they sit in the parquet book, joined by time). No gamma regime, news cluster, VIX or SPY. |
| macd_rsi | `macd_rsi_bar`: for every 5-minute bar, rsi, macd, signal, hist, hist_prev, adx, close, n_bars, holes, move_pct, status, side, reason, and a 30-minute and 60-minute graded outcome (underlying move, option bid). | Only 11 of 908 bars carry a signal (`side` not null) over 17 recorded days; 1 was filled. Bars before 19 Oct do not exist. The 5-minute bar table has no option greeks. |
| long_term (real paper orders) | `long_term_prediction` (699 rows: quote, greeks, iv, spot, rank, refusing rule). `long_term_decision_features` (74 rows). 12 real trips with greeks in and out and a P&L split in `trade_postmortem`. Exit reason and printed bid in `order_events.payload_json`. | `why`, `quote_age_s` and `underlying_age_s` are filled on 4 of 74 rows (the build is from 13 Nov). Rank 2 candidates: 14 of 699 rows. `confidence` is NULL on all 699 rows. No count of survivors of the DTE/delta/cost filters. |
| signal_desk | `signal_reading`: 3,293 rows, 5 tags and their inverted twins, graded against the spot move at `horizon_min`. | `signal_desk_decision_features` has 0 rows. No raw RSI/MACD/GEX value per signal exists for any past day. |
| Strategy Lab | See F9. | No greeks beyond delta, no iv, no sizes, no indicator values, no path, no refused-candidate result. |

**F16 [V] long_term shadow evidence is graded on the wrong horizon.** All 699 `long_term_prediction` rows have `hold_hours` 1.0 and a median 1.00 h from cycle to exit (min 0.17, max 1.24) [V query, 28 Oct to 13 Nov]. The same holds for `shadow_prediction` (median 1.00 h, max 2.01 h). The real long_term design holds 14 to 90 DTE contracts for days to weeks, with a 15% target and a 20% stop. So the 699 rows measure a 1-hour outcome the strategy does not trade. Only the 12 real trips match the design. CLAUDE.md says 30 independent observations are the floor (section 5).

**F17 [V] No history of settings.** The `bot_config` table has one row per key and no history column [config_table.py:985-992]. `config_cache.json` is overwritten. grep for `config_history`, `settings_history` and `config_audit` in src/ finds nothing. `strategy_parameter_version` has 0 rows. Settings changed often in this project (Friday mode, CAP-REVERT, PROFIT-TURN, decay horizon). The ledger cannot say which cap, threshold or hold limit was in force for a given decision.

**F18 [V] Orders have one event each.** All 288 `order_events` rows have `seq` 0. Types: filled 163, cancelled 124, accepted 1. The table allows `created`, `submitted`, `partially_filled` and more [schema.sql:268-270], but live code writes none of them for ordinary orders. Submit time, acknowledgement time, time to fill and re-quote count are not stored as fields. Some payloads carry `requoted` and `retry_in_cycle`. Fill quality is partly stored: 158 of 163 fills have `touch_price`, `touch_residual` and `touch_gap_s`; `limit_residual` is stored.

**F19 [V] Hold-path and post-exit stores exist. The rules text says they do not.** `position_price_snapshot` (2,319 rows, real lots only, from 29 Oct) and `post_exit_price_trace` (399 rows, from 10 Nov) record the path of real lots. A test, `test_nothing_reads_the_position_price_snapshot`, forbids any reader [position_price_snapshot.py docstring]. CLAUDE.md section 5 (TRADE-LEARNING-LOOP) says the maximum favourable and adverse excursion "is not stored either". That is stale for real lots. It stays true for shadow candidates, which have no path rows; their path can be rebuilt from the parquet book for in-band contracts when the book exists (F5). No MAE or MFE value is computed or stored anywhere except the MACD/RSI watch (`mfe_bp`, `mae_bp` in macd_rsi_watch.py:513-534).

**F20 [V] Writer and reader sync.**

- `decision` (114 rows, all `buy`, none `sell`, `hold` or `review`) has no reader in src/. `strategy_version_id` is NULL on all 114 rows. Documented action values are "BUY | SELL | HOLD | REVIEW" [schema.sql:241].
- `long_term_decision_features` and `long_term_sizing_overlay` have no reader. `position_price_snapshot` has no reader, by test.
- The baseline file text for the LLM tables is stale (F12). The line for `promotion_verdict` names a table that does not exist in the ledger (created on first call only).
- `shadow_decision_features` and `signal_desk_decision_features` have readers only for display and for the tuner. Nothing joins them to outcomes by key. `shadow_prediction` has no `decision_id`. Joins use `occ_symbol` plus a time window.
- The parquet columns `iv_known` and `greeks_solved_at` have no reader in src/ (WIRING-LEDGER E4, 20 Sep; not rechecked).
- Rollup tables (daily or weekly per strategy) do not exist [V grep of schema.sql for rollup/scoreboard/win_rate]. Each learning module recomputes from raw rows.

**F21 [V] A research arm writes at midnight.** `vrp_shadow_structure` has 56 rows: 8 structures on each of 7 days. Every batch opens at 05:00 UTC (00:00 ET; the 9 Nov batch at 07:40 UTC), before any session. The batches for Sat 14 Nov and Sun 15 Nov carry a weekend `market_date`. Results: FLATTEN 32 rows, UNRESOLVABLE 24 rows (the 9, 11 and 13 Nov batches). None was priced from a live session book. The 56 rows are not usable evidence.

### 2.3 Data we already receive and discard, and sources not yet used

**F22 [V] Webull option snapshot fields we drop.** The Webull reference page lists these response fields [V curl of developer.webull.com/apis/docs/reference/option-snapshot.md, 15 Nov 2026; robots.txt returns 404, so no rule is published]: instrument_id, symbol, price, open, high, low, pre_close, volume, change, change_ratio, close, strike_price, gamma, delta, rho, theta, vega, imp_vol, open_interest, bid, ask, ask_size, bid_size, deal_amount. The parser reads bid, ask, sizes, price or close, volume, open interest, imp_vol, delta, gamma, theta, vega, quote_time and last_trade_time [webull_quotes.py:1368-1399]. Dropped: open, high, low, pre_close, change, change_ratio, rho, deal_amount, instrument_id. The stock snapshot parser keeps price, bid, ask, quote time, open and last-trade time [webull_quotes.py:2678-2683]. It drops bid size, ask size and the other stock fields. Of the kept fields only `spot` and `underlying_last` reach the book; bid and ask are stored only while a lot is held (`held_watch`). The listing cache `webull_listing.json` (4,976 contracts, 22 expiries to Jan 2029, fetched 15 Nov 05:34 UTC) is overwritten daily; no listing history exists.

**F23 [V] A free delayed feed offers the VIX family and iv30, and we store none of it.** `cdn.cboe.com/api/global/delayed_quotes/quotes/<symbol>.json` answered HTTP 200 on 15 Nov 2026 for ^VIX (19.3), ^VVIX (101.53), ^VIX9D (17.82), ^VIX3M (20.62), SPY, QQQ, XLK and TSLA. The TSLA reply has bid, ask, sizes, volume and `iv30` (45.026), with last trade 13 Nov 15:59:59. Response size is 483 bytes for ^VIX. The repo already calls this host for the Cboe chain. grep for `iv30` and `VIX` in src/ finds no hit [V]. The host serves no robots.txt (HTTP 403, 15 Nov). Terms of use for automated storage are not verified [NV]. The feed is delayed (the SPY timestamp read 16:00:00 on the prior Friday); the delay must be stored as age.

**F24 [V] Request budget for a bigger book.** Webull allows 20 symbols per snapshot call and 60 calls per 60 s per endpoint [V: docs/audit/webull-api-terms.md section 1, fetched 24 Sep; docs/audit/webull-data-capabilities.md]. A full sweep of the 4,976 listed contracts takes 249 calls, which is 4.15 minutes of one endpoint's whole budget. The bot already reads about 279 hot and 60 warm contracts (18 calls in 10.7 s on 12 Nov 10:30). CLAUDE.md section 2 states that no margin is left under the 60-call ceiling and that a 429 stops the chain reader for 900 s. The stock tick, option tick and stock depth endpoints are documented [V llms.txt, 15 Nov]. Their history depth, entitlement and size are not tested [NV].

**F25 [V] News stores titles only, and 53% of the rows repeat a stored title.** `news_item` holds 169,049 rows and 80,171 distinct `title_hash` values (13.7 MB of titles; no body, no summary). `bing_news` is 83,860 rows with 1,088 distinct hashes: 98.7% duplicates. The 9 Nov note named this defect; it is not fixed. Lags: stocktwits median 0.8 min, pr_newswire 2.6 min, bing_news 41 hours (backfilled dates).

**F26 [V] Calendars are outside the store.** Earnings, deliveries, FOMC and BLS calendars are CSV files in `docs/audit/research/` (359 rows) and code constants. That folder is git-ignored. No table has an event id, so a decision cannot be sliced by distance to an event. `event_study.json` has `as_of` 3 Oct 2026 and no producer.

**F27 [V] The one earnings event in the record was not captured.** The 16 Oct plan N2 named 21 Oct 15:30 to 22 Oct 10:45 ET as the irreplaceable window. The host slept from 19 Oct 19:36 to 22 Oct 13:00 ET (`host_gap`). The ledger holds 0 chain snapshots on 20 and 21 Oct and 69 on 22 Oct (13:02 to 14:15 ET). The OPRA fallback named in N2 (about USD 0.60 to 0.70 plus definitions) was not bought: no `databento_spend` row covers 21 or 22 Oct. TSLA 1-minute bars for 20, 21 and 22 Oct exist (backfilled). No option price exists for the print.

**F28 [V] Dashboard and doc drift.** The capture plan's Tier 2 and 3 items (`market_cycle_snapshot`, a rejected-candidates table, `outcome_link`, the cross-strategy view) do not exist in src/ [V grep]. WIRING-LEDGER.md is dated 20 Sep and describes blocks A to E only. LEDGER F2 said event_study was 13 days stale; it is now 43 days.

**F29 [V] Thin book days leave shadow rows unresolved.** 63 of 1,243 `shadow_prediction` rows resolved `UNKNOWN` (no snapshot near the exit instant). They fall on 6, 9, 16 and 22 Oct and 11 and 13 Nov, all thin days. 22 Oct holds 46 of them. The resolver reads the recorded book [learning/shadow.py:38, 113-144]. Also, 36 `LOSS` rows share one exit snapshot (30 Sep 19:40 UTC) and 21 share another (22 Oct 18:15 UTC). Rows are not independent observations.

### 2.4 Candidate data: what it would help, how to capture, bytes, source, cost, terms risk

Bytes per day are measured where marked T1 and are arithmetic where marked T4. Terms of service are unverified unless stated. I did not study vendors in depth (another agent covers that).

| Candidate | Decision it would help | State today and how to capture | Bytes per day | Source and cost | Terms risk |
|---|---|---|---|---|---|
| Quote sizes (option) | Cost gate, fill model, passive-fill study | Already stored for in-band contracts since 28 Sep (100% filled) [V]. Gap: out-of-band contracts; sub-minute | 0 extra (T1) | Webull chain, entitlement already in use | Storage terms not found in primary docs [NV] |
| Trade prints | Aggressor side, flow, passive fills | Not stored. Book has `last`, `last_trade_at`, cumulative volume. Capture by Webull tick endpoint (documented, untested) or OPRA | Unknown [NV] | Webull or Databento; Databento history costs USD 0.28 to 0.36 a session for cbbo-1m (T1) | Unverified |
| OPRA tick data | Passive-fill and spread study (N3) | Bought only as cbbo-1m: 30 historic and 19 recent purchases | 220 to 232 MB raw per session at cbbo-1m (T1); tick level unknown [NV] | Databento, about USD 1.60 per GB for cbbo-1m (T1) | Vendor terms unverified (LEDGER N1) |
| Full IV surface | Vol regime, crash and spread work | Per-contract vendor IV is stored in band each minute when the book is healthy. Fitted surface is not stored; build it offline. Tails and far wings: see I1-11 | 0 for the fit; about 4 MB for a 15-minute full sweep (T4) | Webull | As above |
| Open-interest history | Gamma levels, flow vs OI | Stored on every parquet row. OI is T-1 by clearing. The vintage date exists only in `gex_levels.oi_asof` | 0 extra | Webull | As above |
| SPY, QQQ bars | Context | Stored, 23 sessions | 0.46 to 0.51 MB per symbol (T1) | Webull | As above |
| VIX, VVIX, VIX9D, VIX3M, iv30 (TSLA, SPY, QQQ), sector ETFs (XLK answered) | Vol regime, context | Not stored. One call per symbol per cycle to `cdn.cboe.com` | About 0.2 MB per symbol per day raw (T4: 483 B x 390) | Free, delayed 15 min; no robots file (HTTP 403) | Unverified [NV] |
| Futures (/ES) | Overnight context | Not found on the free endpoints I tried [NV]. Webull overview names futures data; entitlement not tested | Unknown | Unknown | Unknown |
| Earnings and macro calendars | Event slicing, R17 | 359-row CSVs exist, outside the store (F26) | About 0 | Public sources, dates already sourced | Low |
| News text | Text features, Jev | Titles only (F25). Add RSS summary | About 0.7 MB (T4: 1,380 items x 500 B) | Free | Copyright and feed terms unverified |
| Order-book depth | Passive fills | Webull sandbox refused depth above 1 (24 Sep probe); one-device limit in docs | - | - | - |
| Borrow data | none for a long-option buyer | Skip (T4) | - | - | - |
| Our order latency and fill quality | Real-money readiness | Fill quality stored (158 of 163 with touch). Add lifecycle events | Under 50 KB (T4: about 5 orders a day) | Own broker | None |
| Underlying bid, ask, size | Spread and gap context | Bid and ask are parsed and not stored; sizes are dropped at parse. Store bid and ask; add sizes to the parser | About 16 KB (T4: 390 x 40 B) | Webull, already fetched | As above |
| Pre-market and after-hours bars | Opening-drive gap input | Not stored; recorder off | About 0.2 MB per symbol (T4: 07:00 to 09:30 is 150 min x 1.3 KB per bar line) | Webull | As above |

## 3 Enhancement points and gaps

Priority order, from my reading: I1-1, I1-10, I1-3, I1-18, I1-2, I1-4, I1-9, I1-7. Nothing here promises a profit.

Harsh notes.

1. More data is not an edge. The ledger shows that every data-based predictor tested so far failed (section 4). A new feed such as VIX has no measured value for this bot. I1-7 is cheap, so it is worth recording. Do not expect it to change a result.
2. The effort went to capture breadth while capture quality fell. The 13 Nov build added columns and tables. In the same week the book kept 8 to 21% of its snapshots. Fix I1-1 first.
3. The Webull-era book has 11 sessions at 90% coverage or better. Sessions are not independent observations. No book-based test can reach the 30-observation floor from 11 sessions.
4. Two evidence sets measure the wrong thing: long_term at 1 hour (I1-4) and the vrp arm at midnight (I1-20). A learning loop must not read them as they stand.
5. Not worth doing now: Level-2 depth (I1-14), contract-level OHLC and rho (I1-12), borrow data.

Design constraint for all rows: a new ledger table costs Postgres reconnect time (F14). New high-volume capture should use a local Parquet or JSONL file, not schema.sql.

| ID | What is missing or could improve | Evidence tier and source | Why it matters | How to close (no code) | Data needed | Rules touched | Prior work | Effort | Risk | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| I1-1 | The option book covers 16.6 full-session equivalents in 35 sessions (47.3%). 12 sessions hold under 10% of snapshots. The last 4 hold 8 to 21%. Causes: host sleep (42.2 in-session hours lost) and Webull read timeouts (484 chain refusals on 10 Nov, 6 on 28 Oct). | T1: `chain_summary`, 28 Sep to 13 Nov, n=35 days; `host_gap` n=29; log counts by date (F5) | Every shadow grade, postmortem and replay reads this book. Thin days give UNKNOWN results and empty paths. | (a) Operator: keep the Mac awake and on power in session; add a morning check of snapshots in the first 30 minutes. (b) Find the timeout cause: log per-request latency and status per endpoint and caller. (c) Study a recorder-only partial book with a coverage field when the trading path refuses a cycle. Keep the trading refusal as it is. | Per-cycle request table: calls, latency, status, coverage % | CLAUDE.md section 2 "a source that answers is not usable"; never blend tiers; unknown is None; Webull ceiling (no extra calls); cycle never raises | Host sleep known (LEDGER T11, 16 Oct); `host_gap` built after. Timeout cause: no note found [NV] | S for (a)(b); M for (c) | (c) sits next to the chain builder, which the money path uses | DO (a)(b); STUDY (c) |
| I1-2 | No option price exists for the 21 Oct 2026 earnings print. The OPRA fallback in plan N2 was not bought. | T1: 0 snapshots on 20 and 21 Oct; `databento_spend` has no row for 21 or 22 Oct; host asleep 65.4 h | Earnings is the one scheduled event whose option-price effect plan N2 set out to measure. R17 and the event study rest on it. | Operator approves a small OPRA cbbo-1m plus definitions purchase for 21 and 22 Oct. Get the free price quote first. Store as its own tier. Write a pre-event checklist for the next print (date not verified here). | OPRA cbbo-1m, 2 sessions; cost per recent session USD 0.28 to 0.36 [V ledger] | Tiers never blended; point-in-time; vendor terms unverified | N1, N2 (16 Oct). A later purchase of 30 historic single sessions exists (28 Oct ET); I did not match those dates to earnings dates [NV] | S | USD under 1; terms unverified | DO |
| I1-3 | No history of settings. `bot_config` has one row per key; the cache is overwritten. The ledger cannot say which cap, threshold or hold limit was in force for a decision. | T1: config_table.py:985-992; grep finds no history table; `strategy_parameter_version` 0 rows (F17) | Outcomes cannot be tied to dials. Any later tuning compares trades made under different settings. | Append one row per settings change, and one effective-settings hash per day, to a local file. Add a nullable `config_hash` to new decision rows. | Effective config at each cycle start | Unknown is None; point-in-time; local disk primary | Boot log prints the values (text only) | S | Low (write only) | DO |
| I1-4 | long_term shadow rows are graded at 1 hour (n=699, median 1.00 h, max 1.24 h). The strategy holds days to weeks. Only 12 real trips match its design. | T1: `long_term_prediction`, 28 Oct to 13 Nov (F16) | The tuner and council read an outcome the strategy never trades. A learning loop built on it learns the wrong thing. | Record forward marks of each candidate at fixed trading-day marks (1, 2, 3, 5, 10, 20) and at target or stop hit, from the recorded book. Label the horizon. Keep the 1-hour grade as a separate label. | Daily marks of candidate contracts; needs book coverage (I1-1) and the contract to stay in band (DTE up to 105, 0.02 to 0.70 delta) | Reflections resolve only after the full window; independent windows; shadow only | LEDGER: no multi-week replay possible from held data (long-term strategy note) | M | Low | DO (capture only; no adapting) |
| I1-5 | No MAE or MFE for shadow candidates and Lab trades. Real lots have paths (2,319 rows) that a test forbids any module to read. | T1: F19; parameter_tuner.py:68-90 | Exit-side knobs cannot be measured without the path (the tuner says so). | Rebuild paths offline from the recorded book for in-band contracts and write a computed table. For real lots, the operator decides whether to lift the "nothing reads it" test. | Book rows by contract and time; real-lot snapshots | Code computes; recorded vs modelled never blended; degraded periods excluded | wk-dynamic-exit-replay (13 Oct, OPRA); `exit_shadow` | M | Thin-book days give empty paths | STUDY |
| I1-6 | Order lifecycle is one event per order. Submit time, acknowledgement, time to fill and re-quote count are not fields. | T1: 288 events, all `seq` 0 (F18) | Real-money readiness needs measured latency and fill quality. Passive-fill questions cannot be answered from the ledger. | Write the lifecycle events the table already allows, with broker timestamps, in the existing poll loop. Compute latency in the report. | Broker timestamps per order | Idempotent natural keys; limit orders only; no model sets a price | N3 (16 Oct): ledger "cannot say anything about passive fills"; T06 (touch fields) | M | Touches order recording on the money path | STUDY |
| I1-7 | No market context beside any decision. SPY and QQQ 1-minute bars exist (23 sessions) but are not joined. VIX, VVIX, VIX9D, VIX3M and iv30 are not stored. `market_cycle_snapshot` (plan Tier 2) was never built. | T1: grep of src/ for `iv30` and `VIX` is empty; T2: Cboe endpoint answered 15 Nov 2026 (F23) | A decision cannot be sliced by index move, vol regime or event distance. This is also the cheapest way to give Lab books context. | One local row per cycle: TSLA spot, bid, ask, sizes; SPY, QQQ last; the four VIX-family values; iv30 for TSLA, SPY, QQQ; GEX regime; minutes to next event. Store the 15-minute delay as `age_s` and name the tier. | About 8 small calls per cycle to cdn.cboe.com; about 1.5 MB per day raw (T4: 8 x 483 B x 390) | Tiers never blended; aware timestamps; per-host timeout and breaker; terms of service (section 8) | M6 (19 Oct): QQQ and SPY context added nothing for TSLA MACD/RSI (0 of 8, Wald p 0.71). VIX, earnings and order flow were "not tested" | S to M | Terms unverified; delayed data may be mistaken for live | DO capture, expect little |
| I1-8 | No shared key from decision to shadow prediction to fill to postmortem to event. `decision.strategy_version_id` is NULL on 114 of 114 rows. Joins use `occ_symbol` and a time window. | T1: F20; T3: 9 Nov note item 3 | Two candidates on one contract in one window cannot be told apart. | Add a nullable `decision_key` to new rows, in a local file or as a column, and fill it at the write site. Weigh the mirror reconnect cost (21 s budget). | One key per decision | Idempotent natural keys; mirror budget | 9 Nov and 11 Nov notes rank it; not built | M | Schema change | STUDY |
| I1-9 | Store hygiene. `bing_news` has 83,860 rows and 1,088 distinct titles. 30,528 of 39,144 `rejection` rows are `NO_CANDIDATE`. `account_snapshot` writes every cycle, closed hours included. The 209 MB log is never rotated. Stray 0-byte `ledger.sqlite3`, `tbot.db`, repo-root `tbot.sqlite3`. 7.6 GB of CSV copies in the Databento cache. 9 RESERVED spend rows. | T1: F2, F11, F25 | Counts are inflated. Any naive news or rejection count misleads a human or a model. News is 200 of 262 MB. | Key bing rows on the unwrapped target URL. Archive duplicates with a dated, reversible step and the operator's go. Rotate the log. List stray files for the operator. | None | Idempotent writes; no bulk delete without explicit go; data honesty | 9 Nov note named the bing defect; not fixed | S | Low | DO |
| I1-10 | No scheduled backup. Newest ledger copy is 11 Nov. Postgres holds 14 core tables only. The book, bars, Lab journal and all shadow evidence live on one disk. `docs/audit/` is git-ignored. | T1: F13; .gitignore:71 | One disk failure ends the project's evidence. | Nightly SQLite online backup of the ledger. Nightly copy of parquet, bars, lab_events, held_watch, market_detail, llm to a second disk or a private store. Weekly restore test. Back up `docs/audit/research`. Do not move the learning tables to the Postgres mirror without checking the free-tier size limit (a 2 Sep note, citing the vendor price page, gives 500 MB with read-only mode above it [T3, not rechecked]; the news tables alone are about 200 MB). | About 15 MB per day of new data (T4: parquet 7.3, bars 1.4, ledger about 4, Lab 0.7, market_detail and held_watch about 2) | Local disk is primary; no secret or identity in a backup | 16 Oct F2: no scheduled backup (still true) | S | Low | DO |
| I1-11 | The book skips abs(delta) below 0.02 and above 0.70. Wings from 0.02 to 0.06 are quoted about every 5 minutes (median age 183 to 303 s) and almost vanish on thin days. No far-OTM put price is kept for crash studies. | T1: F4, F6; T2: 20 symbols per call, 60 per 60 s (Webull docs) | Crash-put and spread work need the tails and both legs. | After I1-1, study a sweep of all 4,976 listed contracts every 15 minutes: 249 calls per sweep, about 6,474 calls a day, about 16.6 a minute, 28% of one endpoint budget; about 4 MB a day (T4). Or study a thin tail ladder per expiry. | Full-listing quotes at 15-minute cadence | Webull ceiling has "no margin left" (section 2); 900 s breaker | D1 design (SPY/QQQ request math); P2 FEC-0 | M | A 429 stops the chain reader for 900 s | STUDY |
| I1-12 | Fields received and dropped: contract open, high, low, pre_close, change, change_ratio, rho, deal_amount; underlying bid and ask (parsed, not stored) and underlying sizes (dropped at parse). | T2: Webull reference 15 Nov 2026 vs webull_quotes.py:1368-1399 (F22) | The underlying quote is free and tiny. Contract day-OHLC and rho change no decision. | Store underlying bid and ask per cycle, and add sizes to the parser (about 16 KB a day, T4), inside the I1-7 row. Skip the contract fields. | Already fetched | Unknown is None | None | S | Low | DO (underlying only); SKIP (rest) |
| I1-13 | No trade prints and no OPRA tick data. The book has `last`, `last_trade_at` and cumulative `volume` per minute. | T1: F4; T3: LEDGER T05, N3 | Needed for aggressor side and passive-fill models. | Only buy or record ticks when a frozen test names them. N3 already described the test (OPRA trades or tbbo on 33 sessions). | OPRA tbbo or trades; Webull tick endpoints (not tested) | Recorded vs modelled never blended; vendor terms | T05: 10 flow predictors, none survived Holm (8 sessions); N3: sign of passive-fill gain not determined | M | Cost and bytes unknown [NV] | STUDY |
| I1-14 | No order-book depth for TSLA shares or options. | T2: sandbox answered 417 "depth not more than 1" (probe 24 Sep); docs say one device may use LV1/LV2 at a time | The strategies buy one lot of options. Depth gives no measured gain here. | Do nothing. | - | - | W6: no Level 2 in this bot | - | - | SKIP |
| I1-15 | News is title only (13.7 MB). No summary or body. | T1: F25 | A model or rule cannot read text that was never kept. | Study storing the RSS summary field for distinct items only (about 1,380 items a day; about 0.7 MB a day, T4). Check each feed's terms first. | RSS summaries | Terms of service (section 8); every prompt is public (section 3) | News-to-trade not tested as a signal [NV] | S | Copyright and terms | STUDY |
| I1-16 | Calendars live in git-ignored CSVs and code. No decision carries an event id or minutes-to-event. | T1: F26 | R17 and event studies need event-sliced data. | Copy the 359-row calendar to a versioned data folder. Store `event_id` and minutes-to-event on every decision and book snapshot. | Calendar CSVs (exist) | Point-in-time | Oct 3 event-calendar wave | S | Low | DO |
| I1-17 | No pre-market or after-hours underlying data. The pre-market recorder is off. Bars start at 09:30. After-hours price is a log line only. | T1: config.py:2123; F8; N2 note | The opening drive acts at the open. Gap and pre-market range are untested inputs. | Study storing extended-hours 1-minute bars if the vendor tags them (`trading_session` exists in the parser). | Extended-hours bars | Point-in-time | Pre-market call n=0 of 30 | S | Low | STUDY |
| I1-18 | The 13 Nov capture build has not been seen working live. `signal_desk_decision_features` 0 rows; `shadow_decision_features` 66 rows, none from a fired signal; `why` set on 4 of 74 long_term rows. | T1: F3, F15 | CLAUDE.md: run code on live data before believing it works. | On the first session day after close, list rows written per table per day against expected. Keep a daily "capture audit" line. | Row counts per table per day | Working practice (live run) | 13 Nov plan says "0 rows, expected, market closed" | S | Low | DO |
| I1-19 | Shadow results share exit snapshots. 36 rows resolved from one snapshot (30 Sep 19:40 UTC). Independence is recomputed every time. | T1: `exit_source` counts | The 30-observation floor counts independent windows, not rows. | Store a `window_key` (resolving snapshot id) on each resolved row. | Key per resolved row | Nothing adapts below 30 independent observations | `independent_rows` exists in code | S | Low | STUDY |
| I1-20 | `vrp_shadow_structure` opens at 00:00 ET and on weekends. 56 rows, none priced from a session book. | T1: F21 | The arm produces no usable evidence. | Open in session from a live book, or stop writing. | None | Point-in-time; unknown is None; market date Eastern | S4 arm, 8 Nov | S | Low | DO |
| I1-21 | Rule text and baseline comments are stale: MAE/MFE "not stored"; "sidecar not started"; "all held data is TSLA"; WIRING-LEDGER of 20 Sep; wrong ledger file name in the brief. | T1: F11, F12, F19, F28 | A reader acts on a false statement. | Correct the notes with dated edits. | None | CLAUDE.md honesty (section 8) | - | S | None | DO |

## 4 Already done or already refuted

Do not present these as new.

| Item | State | Evidence |
|---|---|---|
| Raw feature capture for opening_drive and macd_rsi (RAW-FEATURE-CAPTURE, 7 Nov) | Done. Live rows are few: 66 `shadow_decision_features` rows, none from a fired opening_drive signal | F15 |
| Tier A and B of the 13 Nov capture plan (long_term `why`, signal_desk table, od_* and mr_* additions, dashboard) | Merged (commits b9ccebbb, 0b2bcbbe, d8180b4c, 6ecea312). The signal_desk table has 0 rows | F3, F15 |
| Tier 2 and 3 of that plan (`market_cycle_snapshot`, rejected-candidates table, `outcome_link`, cross-strategy view) | Not built | F28 |
| Quote sizes, per-contract quote age, vendor greeks in the book | Done for Webull rows since 28 Sep | F4 |
| GEX by strike, flow leaders, chain table per cycle (9 Nov note gaps 1 and 2) | Done as JSONL since 9 Nov. The table `flow_interval` stays empty | F10 |
| Hold path of real lots, post-exit path | Done (`position_price_snapshot`, `post_exit_price_trace`); read by nothing, by test | F19 |
| Fill quality against the touch | Done (158 of 163 fills) | F18 |
| 5-second watch of held lots | Done | F10 |
| SPY and QQQ 1-minute bars | Done, 23 sessions | F8 |
| Historic OPRA sessions incl. named stress days | Bought on the evening of 28 Oct ET (30 single sessions, requested 02:12 to 03:34 UTC on 29 Oct) | F11 |
| Event calendars (Tesla, FOMC, BLS) | Researched 3 Oct, outside the store | F26 |
| bing_news duplicates | Named in the 9 Nov note; not fixed | F25 |
| Options-derived predictors (flow, put/call, skew, gamma walls, term structure) | Refuted: 0 of 10 survive Holm, 8 sessions (T05) | LEDGER |
| QQQ and SPY context for the TSLA MACD/RSI rule | Refuted: 0 of 8 survive; QQQ terms add nothing, Wald p 0.71 (M6). SPY and QQQ MACD/RSI themselves: 0 of 24 (M4) | LEDGER |
| Next-hour direction from 13 features incl. volatility | Excluded at a cost-covering size (W3 T-D) | LEDGER |
| HAR volatility forecast | Beats the baseline, but options already price it (W3 T-A) | LEDGER |
| Passive fills improve cost | Refuted on quote-only proxies: -$5.11 a trade (N3) | LEDGER |
| Cheap directional filters on the 8-year tape | Closed (T01) | LEDGER |
| Jev or MiMo as a decider | Closed until 30 or more graded answers beat a coin flip (T10) | LEDGER |
| Pre-market volume as a shock flag | Predicts that a move happens, not which way; no live feed; recorder off | schema.sql:1502-1510, F3 |

## 5 NOT VERIFIED

- The cause of the Webull read timeouts (3.0 s read timeout). I counted them; I did not find the cause.
- Whether Webull's terms permit long-term storage of quotes for our own research. The documents I found list backtesting pipelines as a use case and give no storage rule (docs/audit/webull-api-terms.md section 2, fetched 24 Sep). The private application agreement was not read.
- Cboe terms for automated use of the delayed quote endpoint. robots.txt on `cdn.cboe.com` returned HTTP 403, not a rule.
- Webull tick, depth and futures endpoints: history depth, entitlement, bytes. Not called.
- Bytes per day for trade prints and OPRA tick data.
- Postgres contents. I read the mirror queue and the code, not the remote tables. The free-tier size limit (500 MB, read-only above it) comes from the 2 Sep note docs/research/supabase-free-tier-as-system-of-record-for-a-real-time-tsla-.md; I did not recheck the vendor page.
- Whether `signal_desk_decision_features` and the other 13 Nov columns work on a live session. Markets were closed.
- The next Tesla earnings date.
- WIRING-LEDGER.md after line 470, and the repo reports in docs/research/research.md after line 100: not read.
- The 16 Oct Databento terms of service: vendor text was not rechecked.
- The claim in I1-20 that the arm should open in session is a design judgement (T4); the code's intent for the 00:00 batch was not traced.
- Disclosure: one stray 194-byte file, `/tmp/ignore_resp_18974`, was created by my first `curl -o`. I did not delete it.

## 6 Sources

Files (all in the repo root unless a path starts with ~): CLAUDE.md; docs/audit/research/LEDGER-what-has-been-tried.md; docs/TEJAS-REVIEW.md; docs/STRATEGY-DATA-MAXIMAL-CAPTURE-PLAN-2026-11-13.md; docs/WIRING-LEDGER.md; docs/audit/research/data-storage-completeness-2026-11-09.md; docs/audit/research/data-capture-enhancement-audit-2026-11-11.md; docs/audit/webull-api-terms.md; docs/audit/webull-data-capabilities.md; scripts/dead_tables_baseline.txt; src/tbot/storage/schema.sql; option_book.py; bar_book.py; postgres.py; market_detail_log.py; position_price_snapshot.py; config_table.py; src/tbot/data/webull_quotes.py; src/tbot/learning/parameter_tuner.py; src/tbot/config.py; src/tbot/app.py.

Live stores, read 15 Nov 2026 01:00 to 01:15 ET: ~/.trading-bot/tbot.sqlite3 (read-only), parquet/option_book (pyarrow), bars/, held_watch/, market_detail/, lab_events.jsonl, llm.sqlite3, mirror_queue.db, databento_cache/ (names and sizes), logs/tbot.err.log.

Web, fetched 15 Nov 2026 with `User-Agent: Mozilla/5.0 (compatible; research-check)`:
- https://developer.webull.com/robots.txt (HTTP 404, no rules)
- https://developer.webull.com/apis/docs/reference/option-snapshot.md (response field list)
- https://developer.webull.com/apis/llms.txt (list of market-data endpoints)
- https://cdn.cboe.com/robots.txt (HTTP 403)
- https://cdn.cboe.com/api/global/delayed_quotes/quotes/_VIX.json, _VVIX, _VIX9D, _VIX3M, SPY, QQQ, XLK, TSLA (HTTP 200)
- https://www.cboe.com/robots.txt (disallows /book/ and volume reports only)
