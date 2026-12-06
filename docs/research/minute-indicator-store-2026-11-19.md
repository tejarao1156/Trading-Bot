# Store the minute-by-minute indicator values: what we keep, what we miss, and a design (research report)

Written Thu 19 Nov 2026, read from `date` at 12:36 ET to 12:50 ET (market hours). Read-only research. No code, setting, test or row was changed. Only this file was written.

**Your words (19 Nov, about 12:21 ET, speech to text):** "Can you do a research on storing all the minute-to-minute data for MACD, RSI, these values? ... I want minute to minute to be stored at 10:31. These are the values. 10:32. These are the values ... using this data, maybe you can have a graphs ... and you can send all this data to strategies like post market close, so that you understand how the market is going ... [evaluate] what we have currently and how we can enhance this."

What I ran (all read-only, none heavy): SQLite queries with `mode=ro` and `query_only=1` on `~/.trading-bot/tbot.sqlite3`; reads of the bar files, `held_watch`, `market_detail`, `macd_rsi_watch`; `grep -a` on `logs/tbot.err.log`; one small script in the scratchpad that loads the repo's own pure indicator functions by file path (no `tbot` package import, no network, no database written). The script took under one second. No request to the bot, no request to any vendor.

Short sentences. "Measured" means measured on this laptop's own files today. "Not verified" means I did not see it happen.

---

## 0. The answer in 12 lines

| # | Answer |
|---|---|
| 1 | **The raw material is stored every minute and is complete.** TSLA 1-minute bars: 390 of 390 minutes for each of 39 session files (28 Sep to 19 Nov), 16.1 MB in all. Each bar carries its source, `final_at` and a content hash. |
| 2 | **The indicator values are NOT stored every minute.** RSI, MACD, ADX are kept for each 5-minute bar, only inside the MACD/RSI window (66 rows a day, `macd_rsi_bar`). At the other minutes nothing is kept. |
| 3 | **Most values the strategies read are only logged, or kept only when a trade row exists.** The chart gate, trend-strength and open-basis lines are in the log file (295 chart-gate lines on 18 Nov). The raw readings in `shadow_decision_features`, `signal_desk_decision_features` and `long_term_decision_features` exist only on a cycle with a candidate (386, 414 and 497 rows in all). The cycles where nothing fired, which a tuner must see, have no row. |
| 4 | **The bar-derived numbers can be recomputed.** I rebuilt the 12:20 ET bar of today from the stored 1-minute bars with the repo's own functions: RSI 47.2533, MACD -2.33682, signal -2.18260, histogram -0.15422, ADX 38.260. All five equal the stored `macd_rsi_bar` row. The recompute costs under 10 ms. |
| 5 | **But three kinds of value cannot be recomputed**, so they must be stored live: (a) what each strategy decided and why (gate states); (b) book data (IV, GEX, chain age): the chain gave a usable reading in only 2% to 98% of session minutes, by day; (c) the health of the minute (capability level, cycle time, impaired sources). |
| 6 | **A stored name needs its definition.** Today the same bar has two ADX values: 38.26 (MACD/RSI, gap-adjusted) and 28.77 (chart gate and trend-strength, raw). I reproduced both. A column called `adx` without a definition is a trap. |
| 7 | **Design:** one write-once record per Eastern market minute, a JSON line in `~/.trading-bot/minute_features/TSLA-<ET date>.jsonl`. About 2 KB a row, 0.76 MB a session, about 200 MB a year (0.14% of the 144 GB free). No schema change, no table, no new vendor request. |
| 8 | **Do not add a table to `schema.sql`.** Each new table adds to the Postgres reconnect, which already uses 18 of its 21 seconds (`storage/postgres.py:255-285`). A JSONL file has the precedents (`bars`, `held_watch`, `market_detail`). |
| 9 | **Read side:** a read-only endpoint and graph frames that reuse the page's chart helpers; the end-of-day review and the council read the same file. Fix at the same time: the council's `market_summary` draws TSLA's high and low from the chain, and it is wrong (section 3.4). |
| 10 | **Item 28 (seconds-level tape) is a different thing.** It adds new vendor traffic inside the minute. This record adds none. Do both, in this order: minute record first (no operator budget decision), stock tape slice 1 next, the 5-second sampler only with your word. |
| 11 | **Earliest sensible build:** Friday 20 Nov evening, after the close. Tonight's `app.py` group (G-loop: N2, N3, N13) is full. First live rows: Monday 23 Nov. Back-fill of the 22 live sessions can run the same night. |
| 12 | **Not claimed:** more data is not an edge. MACD/RSI on TSLA has a measured null (section 7.5). One minute of RSI on 5-minute bars is the same number for five minutes. |

---

## 1. Inventory: what is stored today

### 1.1 Stores, one line each

Sizes and counts are measured today. "Cycle" means one run of the loop (about 60 s).

| # | Store | Writer (function, cycle) | Grain | Fields | Size and rows | Date range | Retention |
|---|---|---|---|---|---|---|---|
| 1 | **TSLA bar book** `~/.trading-bot/bars/webull-<ET date>.jsonl` | `BarBook._append` (`storage/bar_book.py:253`), called from `WebullBarBook.refresh` (`data/webull_bars.py:287`) once per in-session cycle | **1 minute** (OHLCV); derived 3m, 5m, 10m; one `serve` line per cycle | `version`: o,h,l,c,v, `bar_ts`, `content_hash`, `first_seen`, endpoint, `delay_minutes`. `final`: `final_at`, `confirmed_by`. `aggregate`: derived bars, `served_at`. `serve`: newest final bar per interval, count, withheld, request result | 39 files, 16.1 MB. 505-513 KB a full day. Every file has 390 distinct minutes (30 on 28 Sep) | 28 Sep to 19 Nov | None. Never deleted |
| 2 | Option book `~/.trading-bot/parquet/option_book/date=<d>/*.parquet` | `storage/option_book.py`, from `_record_history` once per cycle | Per contract, per cycle, in a research band (delta 0.02-0.70, dte up to the cap) | bid, ask, sizes, iv, delta, gamma, theta, vega, provenance flags, the stock print | 213 MB, 48 date folders. 7.0 MB on a full day. **0.3-1.0 MB on 10-17 Nov** (chain refused) | 16 Sep to 19 Nov | Compacted every 30 snapshots. The last file is flushed only at the next start (07:33:41 on 19 Nov; item 30 note M5) |
| 3 | `chain_summary` and `gex_levels` (SQLite) | `history.record_snapshot` (`storage/history.py:202`) from `_record_history` (`app.py:1864`) | One row per chain snapshot | `spot`, `atm_iv`, `contracts_seen/usable`, `put_call_oi_ratio`, `data_age_s`. GEX: `total_gex`, `call_gex`, `put_gex`, `zero_gamma_level`, walls, `oi_asof` | 14,493 rows each (2.4 + 2.5 MB). `webull_chain`: 7,229 rows | 13 Sep to 19 Nov | None |
| 4 | `macd_rsi_bar` (SQLite) | `Application._record_macd_rsi` (`app.py:2148`, called at `:1885`) -> `record_bar` (`shadow_learning/storage/macd_rsi.py:96`) | **5-minute bar**, only the bars the rule may read (window 09:35-15:00) | rsi, macd, signal, hist, hist_prev, adx (gap-adjusted), close, n_bars, holes, move_pct, move_mult, status, reason, outcome, later grades | 1,152 rows, 0.39 MB. 66 rows on a normal day (77 on 18 Nov: window changed, not verified) | 19 Oct to 19 Nov, 21 days | None |
| 5 | `signal_desk_decision_features` | `propose_signal_desk` -> `_decision_feature_row` (`signal_desk.py:400`) | One row per directional reading per cycle. **Only cycles with a reading** | chart rsi, macd line/signal/hist, momentum, extension, just_crossed, bars_used, gamma regime/flip, net_gex, confidence, reasons | 414 rows: 164 on 18 Nov (82 cycles of about 390), 248 on 19 Nov so far | 16 Nov to 19 Nov | None |
| 6 | `long_term_decision_features` | long_term candidate path | One row per **candidate** cycle | direction, dte, delta, cost, spread, fires, volume, OI, why, quote ages | 497 rows (281 on 18 Nov) | 10 Nov to 19 Nov | None |
| 7 | `shadow_prediction`, `shadow_decision_features`, `shadow_prediction_context` | `record_shadow_candidate` (`storage/shadow.py`) | One row per **prediction** | `od_*` (move, open, last, chart hist/ema/rsi, ADX raw), `mr_*` (rsi, rsi_prev, macd, signal, hist, hist_prev, hist_prev2, adx, move_pct, reason, bar_ts, age_s, holes) | 1,563 / 386 / 1,009 rows | 17 Sep (features: 10 Nov) to 19 Nov | None |
| 8 | `long_term_prediction` | long_term recorder | Per prediction, with grades | contract, price, quote, outcome | 1,122 rows | 28 Oct to 19 Nov | None |
| 9 | `signal_reading` | `shadow` recorder | One row per reading and horizon | direction, confidence, `spot_at`, `spot_source`, grade | 3,707 rows. **164 on 18 Nov**, 250 on 19 Nov so far | 18 Sep to 19 Nov | None |
| 10 | `position_price_snapshot` | `Engine._record_position_price_snapshot` (`_run_exits`) | Per cycle, per held lot | bid, ask, mark, quote age | 3,390 rows | 29 Oct to 19 Nov | None |
| 11 | `capability_event` | engine ladder, **on change only** | Event | level L0-L4, reason | 1,603 rows (38 today). Flips between "impaired: globe_newswire" and "... webull_chain" many times a day | 4 Oct to 19 Nov | None |
| 12 | `host_gap`, `source_health_event`, `rejection` | cadence monitor, health log, refusals | Event | gap evidence; source status; refusal text | 34; 2.1 MB; 44,395 rows | various | None |
| 13 | `news_item`, `news_cluster` | news stage | Per item, per cluster | cluster r/c/d components and `confidence` | 177,938 rows (103 MB); 22,639 clusters | to 19 Nov | None |
| 14 | `market_detail` `~/.trading-bot/market_detail/<date>.jsonl` | `MarketDetailLog.record` from `_record_history` | One line per cycle, **including pre-market** (07:31) | GEX by strike, flow leaders, near-the-money chain rows, spot | 9 files, 7.0 MB (2.2 MB on 18 Nov) | 9 Nov to 19 Nov | None |
| 15 | Held watch `~/.trading-bot/held_watch/<date>.jsonl` | `Application._watch_tick`, `storage/held_watch.py` | **5 s**, only while a lot is held | held-contract bid/ask/sizes/vendor stamp; TSLA print, bid, ask | 10 files, 7.8 MB. 12 of 19 sessions | 23 Oct to 18 Nov | None |
| 16 | `macd_rsi_watch/<SYM>-<date>.jsonl` | `MacdRsiWatcher` (`storage/watch_log.py`) | Per cycle, per bar | `cycle`, `bar` (rsi, hist, adx on the `learned_15m` profile = **15-minute bars**), shadow trades | 66 files, 5.9 MB. TSLA 15-30 rows a day. SPY and QQQ files go away with N13 | 19 Oct to 19 Nov | None |
| 17 | **Log file** `logs/tbot.err.log` | `log.info` lines | Text, per cycle | `chart_gate:`, `trend_strength:`, `open_basis:`, `webull_bars_agree:`, `webull_bars:`, cycle summary (level, news counts, candidates, exits, rejected rules) | **One 229 MB file, no rotation.** `chart_gate` and `trend_strength`: 295 lines on 18 Nov, 133 on 19 Nov so far. `open_basis`: 326 and 140 | Sep to now | None. Text format. Not a data store |
| 18 | Strategy state files `opening_drive.json`, `macd_rsi.json`, `long_term.json` | fire logs | Per fire | what fired, when | small | | |

### 1.2 What is NOT stored anywhere (measured or traced)

| Missing | Evidence |
|---|---|
| Any indicator value at the minutes between 5-minute bars, and at any time outside 09:35-15:00 | `macd_rsi_bar` has 66 rows a day; no other table has RSI per minute |
| The opening drive's move from the open **at each minute** (the number it compares with 0.15%) | Only in `open_basis` log lines, and in `shadow_decision_features.od_move` on a prediction row |
| The chart gate's verdict and numbers on cycles where the move did not clear | The chart is asked only when `abs(move) >= threshold` (`opening_drive.py:1338`), and `_log_chart_verdict` runs only when `reading.chart` exists (`app.py:6555-6557`). 2 lines on 17 Nov, 295 on 18 Nov |
| Both ADX values and their definition | Section 3.2 |
| VWAP, session range position, realised volatility, `move_mult` at every minute | `compute_bar_features` (`rules/features.py:157`) computes them for the rule loop on demand. Nothing writes them |
| Per-minute capability level | `capability_event` holds changes only. A minute needs an as-of lookup. `decision.capability_level` has 121 rows |
| Per-cycle timing and truncation (`result.elapsed_s`, `truncated`) | In the log line and in memory (`/api/cycles` reads `state.view.cycles`, lost at restart) |
| The vendor stock print with its receive time | Option book has `underlying_last` only; `held_watch` has no receive time (finer-TSLA brief, section 1) |
| News strength per minute | `news_cluster.confidence` per cluster exists. The per-cycle top value is only in the cycle summary and the log (`news 561/368`) |
| Flow | `flow_interval` has 0 rows and no writer. Flow leaders are in `market_detail` per cycle |
| A sub-minute TSLA path | Item 28. Only 5 s ticks on days a lot is held |

### 1.3 Findings about the bar book that matter for this work

| Finding | Evidence | Meaning |
|---|---|---|
| 22 of the 39 TSLA files were written live (median `final_at` within 60 s of the bar's end). 17 were filled in later (median lag from 8 minutes to 2.9 days) | `final_at` minus bar end, per file (script run today). Live: 5, 7, 8, 13, 14, 19, 28, 29 Oct and 2-19 Nov | A replay that uses `final_at` is "as seen" only on the live days. The other 17 are history |
| On live days a minute becomes final 28-45 s (p50) and 54-63 s (p90) after it ends | 13 live days, 2-18 Nov | The 10:31 reading can use the bar that ended at 10:31:00 only at the cycle after about 10:31:35 |
| The `serve` line gives provenance per cycle already (newest final bar, count, withheld, request result) | 383 `serve` lines on 18 Nov | The bar side of provenance exists. The new record can point to it instead of copying all of it |

---

## 2. Which values the strategies read at decision time, and whether each is kept

"Cycle" = every 60 s. "5m" = the newest **closed** 5-minute bar. A 5-minute value is one number for five minutes (section 4.3).

| Value | Strategy and function that reads it | Computed from | Kept per minute? |
|---|---|---|---|
| **RSI(14) 5m** | macd_rsi: `read_five` (`shadow_learning/compute/macd_rsi.py:423`, call at `:456`). Chart gate (opening_drive): `chart_agreement` (`opening_drive.py:522`). signal_desk: `view.chart` (`read_regime`, `compute/regime.py:234`) via `mean_reversion`, `conviction`, `macd_cross` (`lab_signals.py:117,226,284`) | Closed 5m bars, gap-adjusted | **Per 5-minute bar** in window only (`macd_rsi_bar`). Chart-gate RSI: log only, or `od_rsi` on a prediction. Desk RSI: `signal_desk_decision_features`, cycles with a reading only |
| **MACD line, signal, histogram, prev, prev2** | macd_rsi `read_five` (`:457`). Chart gate (hist, prev). signal_desk (`view.chart`) | Same | `macd_rsi_bar` keeps line, signal, hist, prev. **`hist_prev2` is not in `macd_rsi_bar`**; it is in `mr_hist_prev2` on a prediction row only |
| **ADX(14), gap-adjusted** | macd_rsi `read_five` (`:458`); the flat filter | Closed 5m bars, gap-adjusted | `macd_rsi_bar.adx` |
| **ADX(14), raw** | opening_drive `trend_strength_reading` (`opening_drive.py:700`), record-only | Closed 5m bars, **not** gap-adjusted | Log line `trend_strength:`; `od_adx` on a prediction row |
| **EMA(n)** (n = `chart_gate_ema_period`) | Chart gate term (b) | Closed 5m bars | Log line (`ema=`), `od_ema` on a prediction row |
| **Momentum, extension, just_crossed** | signal_desk readings; `Regime` | Same | `signal_desk_decision_features`, cycles with a reading |
| **Move from the official open** | opening_drive `read_drive` (`:1157`; `official_open_price` `:1038`; `latest_print` `:1073`). long_term `read_direction` (`paper_trading/compute/long_term.py:283`) | Open of the 09:30 1-minute bar, newest closed 1-minute close | **No.** `open_basis` log lines; `od_move` / `lt` `why` text on a row |
| VWAP gap, session range position | Not read by a live strategy. Rule loop features only (`rules/features.py:157`) | Closed 1-minute bars of the session | No |
| **Realised volatility, hourly sigma** | `MarketView.realised_vol`, `sigma_hourly` (`compute/marketview.py:373`, `:148`, `:167`). Used by signal_desk scoring and sizing | Daily closes and the view | No (only a sizing overlay row on a trade) |
| **Spot** | All. Chain `spot`; bar close; `spot:` line (stockanalysis, "uncorroborated") | Chain snapshot, bars, a second source | `chain_summary.spot` when a chain came back; `signal_reading.spot_at`; bars. The `spot:` source line is logged only |
| **IV, delta** | long_term `pick_contract` (`long_term.py:427`); opening_drive and macd_rsi pick; GEX and surface | Option book | **ATM IV per chain snapshot** (`chain_summary.atm_iv`). Per contract in the Parquet book. Picked contract's IV/delta on a prediction row |
| **GEX** (total, zero gamma, walls, regime) | signal_desk (`view.gamma`), `negative_gamma`, `momentum_wall_avoid` | Chain, T-1 open interest | `gex_levels` per chain snapshot. `oi_asof` kept |
| **Flow, unusual contracts** | `_flow_factor` in conviction; `MarketView.unusual` | Chain interval volume | `market_detail` (leaders per cycle). Not as a scalar |
| **News strength, cluster, `carried_by`** | `view.reading`, `view.cluster`; signal_desk `carried_by` | News clusters | `news_cluster.confidence` per cluster; `carried_by` on desk rows |
| **Capability level** | The engine ladder (`engine.py:1928`); `may_open`, confidence ceiling | Source health | Changes only (`capability_event`) |
| **Bar age, chain age, quote age** | `STALE_BAR_PERIODS`, `latest_print` max age, R9 | Clocks | Bars: `serve` lines. Chain: `data_age_s`. Others: ages on a trade row only |
| **Gate states** (`in_window`, `fires`, `veto` terms a/b/c, `flat-ignored`, `blocked_re-fire`, `no contract`) | Each proposer | Rules | `macd_rsi_bar.status/outcome` (5m). Others: log lines, or `od_why` text on a prediction |

Reading of the table: only the 5-minute MACD/RSI row is a per-bar record. Everything else is either on a candidate row, or in a log, or not kept.

**The tuner's stated gap** (CLAUDE.md section 5, TRADE-LEARNING-LOOP: the tuner lacks "the raw feature reading at the moment each trade fired") is **partly closed**. RAW-FEATURE-CAPTURE (7 Nov) and MAXIMAL-CAPTURE (13 Nov) store the raw reading for a row that exists. They do not store the reading on a cycle with no row. A threshold tuner needs both: where the value sat when the rule fired, and where it sat when the rule did not.

---

## 3. Can the missing per-minute values be recomputed later from the stored bars?

### 3.1 Yes for the bar-derived numbers (measured)

I took the stored 1-minute bars of 12-19 Nov (final versions), built 5-minute bars from them, removed the overnight gaps as `BarSeries.gap_adjusted` does (`data/bars.py:140`), and ran the repo's own `rsi`, `macd` (`compute/indicators.py`) and `adx` (`macd_rsi.py:278`) at the close of the 12:20 ET bar of today.

| Value | Recomputed from stored 1-minute bars | Stored in `macd_rsi_bar` (12:20 ET row) | Log line |
|---|---|---|---|
| RSI(14) | 47.2533 | 47.2533 | `rsi=47.3` |
| MACD line | -2.33682 | -2.33682 | |
| MACD signal | -2.18260 | -2.18260 | |
| MACD histogram | -0.15422 | -0.15422 | `hist=-0.1542` |
| ADX, gap-adjusted | **38.260** | 38.260 | |
| ADX, raw | **28.772** | (not stored) | `trend_strength: adx=28.8` |

| Cost of the recompute (pure Python, this laptop, load 2.6) | Time |
|---|---|
| RSI, MACD and ADX on 347 five-minute bars | 0.7 ms |
| RSI and MACD on 1,950 one-minute bars | 1.9 ms |
| Aggregate six sessions of 1-minute bars to 5-minute (my simple version; the repo's `aggregate_bars` is not timed) | 4.7 ms |

Limits of this test: **one bar**, one day. I did not run the whole session. I did not run the repo's `compute_bar_features` (`rules/features.py:157`); I used the same primitives. Not verified: that every minute of every live day agrees.

The rule loop already depends on this property. `BarTape` (`rules/features.py:64`) serves each bar from its `final_at`, and `compute_bar_features` rebuilds `rsi5`, `macd_hist5`, `adx5`, `momentum_regime`, `move_from_open_pct`, `session_range_pos` and `vwap_gap_pct` point in time.

### 3.2 So why store them? Five reasons

| # | Reason | Evidence |
|---|---|---|
| 1 | **Definition.** The same bar has two ADX values, 38.26 and 28.77, by two definitions that share the name "ADX(14)". A stored value must say which. `adx5` in the rule loop is the 38.26 kind. `od_adx` in `shadow_decision_features` is the 28.77 kind | Table in 3.1; `opening_drive.py:700-752` (raw) against `macd_rsi.py:454-458` (gap-adjusted) |
| 2 | **What the strategy actually saw.** The recompute uses today's code and today's settings. The bar set, the stale and gap refusals, and the thresholds in force at that minute are not in the bars. `RSI_WARMUP` changed once (250 to 180; `indicators.py:29-52`). Nine shadow settings changed at 14:19-14:22 on 18 Nov. `gap_adjusted` is anchored on the newest bar, so every older value of the series shifts as the series grows | CLAUDE.md section 5: results carry provenance |
| 3 | **A drift detector.** If the live value and the replay value ever differ, one of them is wrong. Only a stored live value can show that | New test, section 7.2 |
| 4 | **Cheap.** About 2 KB a row (section 4.4). The recompute can also fill the 22 live sessions back | |
| 5 | **The records of things that cannot be recomputed share the row.** A minute with RSI and its gate state side by side is what you asked to read ("10:31, these are the values") | Your words |

### 3.3 No for these (they must be written live)

| Not recomputable | Why |
|---|---|
| Gate states and reasons of the four strategies | They are decisions of the running code, with the settings of that moment |
| IV, GEX, chain age, `atm_iv`, contracts usable | The chain at that second is gone. Coverage of the chain in session minutes, by day (measured): **28 Oct 98%, 2 Nov 78%, 3 Nov 35%, 6 Nov 51%, 10 Nov 8%, 13 Nov 8%, 16 Nov 10%, 17 Nov 2%, 18 Nov 89%, 19 Nov 145 of about 180 minutes so far.** The bars were complete on all of these days |
| Capability level, impaired sources, cycle time, truncation | Not in the bars. `capability_event` has changes only |
| The vendor stock print and its stamp | Not in the bars; the scan keeps it for one cycle |
| News strength at the minute | The clusters are stored. The exact "top confidence this cycle" is not |

### 3.4 A live example of the cost of not storing it: the council's market summary

`param_council.build_prompt(market_summary=...)` (`llm/param_council.py:600-641`) takes TSLA's open, high, low and close from `ReviewInputsDoor.price_action` (`llm/daily_review_inputs.py:783`). That reads `chain_summary.spot`: only cycles where a chain came back, and it includes pre-market rows. Compared with the stored 1-minute bars:

| Day | Bars: open / high / low / close | Chain spot: rows, first, min, max, last |
|---|---|---|
| 13 Nov | 401.94 / 404.40 / **385.83** / 390.22 | 47 rows, 401.26, **388.17**, 403.66, 389.89 |
| 17 Nov | 382.28 / **382.84** / **374.15** / 380.11 | **18 rows**, 380.83, **378.35**, **381.44**, 379.93 |
| 18 Nov | 385.19 / 389.27 / **378.36** / 383.72 | 367 rows, 383.37, 378.69, **387.55**, 383.81 |

On 17 Nov the council was told a day range of 378.35-381.44. The true range was 374.15-382.84. This is a data-honesty defect (CLAUDE.md section 2: sparse source as complete). A minute record or the bar book fixes it (section 5.3).

---

## 4. Design: one minute-by-minute feature record

### 4.1 Where it lives, and why

| Option | For | Against | Choice |
|---|---|---|---|
| A. New table in `schema.sql` | Queryable | Postgres reconnect applies every `CREATE`: it measured 18.02 s against a 21 s budget at 13 Nov, 2.98 s of room (`storage/postgres.py:255-285`). A new table also needs a migration, the writer-reachability guard, the mirror list, and takes the shared `write_lock()`, the lock that is suspect rank 1 for the 18 Nov stalls (`loop-after-tick-budget-2026-11-19.md` section 2.3) | No |
| B. Separate SQLite file | Queryable, no `write_lock` | One more database; the guard test knows only declared own-databases (`test_every_table_the_schema_creates_has_a_writer_the_bot_reaches.py`, `OWN_DATABASES`); needs its own backup path | Later, only if a query need appears |
| **C. JSONL day file** `<data_dir>/minute_features/TSLA-<ET date>.jsonl` | Same pattern as the bar book, held watch, market detail, watch log: Eastern date in the file name, append-only, torn-line tolerant, idempotent by reading the file back, never raises, no lock shared with the ledger, no Postgres, no migration. A day is about 780 KB, so a reader parses it in tens of milliseconds | No SQL. Not in the DB backups (`backups/` holds only SQLite copies; no file backup of the JSONL stores found, not verified) | **Yes** |

Model to copy: `storage/held_watch.py` (240 lines) and `storage/bar_book.py:190-279`.

### 4.2 The row: one per Eastern market minute

**Key:** `(sym, min)`. `min` is the cycle clock floored to the Eastern minute, from the exchange calendar (`session_for`), never from a literal time. The row for `10:31` holds what the bot computed in the cycle that ran at `10:31:xx`, from bars final by then. That bar is stamped `10:30` (covers 10:30:00-10:31:00). The row says so in `b1.ts`. The write is **first writer wins**; a second cycle in the same minute is counted in `dup` and writes nothing. A minute with no cycle has **no row**. A reader never fills it.

**Never stored:** a forming bar; a model's output (Jev, council); a forward return or any outcome (the grading tables keep those; a record that holds later facts leaks the future); an account id or balance.

| Block | Fields (short names) | Source object, already in memory in the cycle | NULL when |
|---|---|---|---|
| `v`, `code` | schema version; feature-definition version `mf1` plus the git revision | constants | never |
| `clock` | `cycle_at` (aware, ET), `ts_ms`, `tick_s`, `trunc`, `gap_s` (since the last cycle start), `dup` | `result.at`, `result.elapsed_s`, `result.truncated` (`engine.py:602-603`) | |
| `b1` newest final 1-minute bar | `ts`, o,h,l,c,v, `age_s`, `final_at`, `hash`, `src`, `endpoint`, `delay`, `withheld`, `n` | `bar_stage.trading_series("1m", at)` and the book's `serve` data | no final bar |
| `b5` newest closed 5-minute bar | `ts`, `closes_at`, `age_s`, o,h,l,c, `n`, `holes`, **`new`** (true only in the minute this bar first appears) | `dashboard.intraday` / the same series `read_five` used | stale, gap, no bars (status says which) |
| `i5` MACD/RSI reading | `state`, rsi, rsi_prev, macd, sig, hist, hist_prev, hist_prev2, **`adx_adj`**, move_pct, move_mult; `def`: `"gap-adjusted"` | `Decision.reading` (`BarReading`) held in `rt.cycle` or from `_macd_rsi_read` | `state` is not `ok`: all indicators NULL, `state` and `why` kept |
| `i5` chart | **`adx_raw`**, `ema`, `ema_n`, `mom`, `ext`, `cross`, `bars_used` | `TrendStrengthReading` and `ChartVerdict` (held on the drive's reading, `dashboard.opening_drive`, set every cycle at `app.py:6547`); `view.chart` (`Regime`). The drive reads the chart only when its move cleared, so on other minutes `adx_raw` and `ema` are NULL unless the recorder asks for them itself (an extra pure call on the same closed bars, under 1 ms) | chart unreadable or not asked |
| `s` session | `open` (official), `move_pct`, `hi`, `lo`, `pos`, `vwap`, `vwap_gap_pct`, `mod` (minute of day), `rv`, `sig_h` | closed 1-minute bars of the session; `view.realised_vol`, `view.sigma_hourly` | before the open bar; no volume |
| `px` | vendor print, source, vendor stamp, **receive time**, `bar_vs_print_bp` | chain snapshot / stock print (exact accessor to confirm in the build brief) | none read |
| `bk` book | `key` (the `snapshot_key`, a join to `chain_summary` and `gex_levels`), `age_s`, `seen`, `usable`, `atm_iv`, `gex`, `zg`, call and put wall, regime, `oi_asof` | `engine.last_snapshot`, `view.gamma` | chain refused or stale (then `key` NULL) |
| `nw` | items, clusters, top confidence, `carried_by`, top `cluster_id` | `result`, `view.cluster`, `view.carried_by` | no cluster |
| `st` strategies | per strategy: `od` (in window, fires, move, chart state, failed terms, mode, re-fire block), `mr` (status, side, slot, in window, outcome), `lt` (direction, move, why), `sd` (views, best tag, confidence, actable) | the proposers' cycle records | strategy off or not reached (the reason is stored, never a default "hold") |
| `q` quality | `lvl` (capability), `impaired`, `usable` (bool), `why` (list: `no_chain`, `bar_stale`, `level_below_L3`, `truncated_cycle`, `degraded_window`) | `result.level`, ladder reason | |
| `x1` (phase 3) | 1-minute RSI(14), MACD line/signal/hist, `n`. Not read by any strategy | closed 1-minute bars | warming |

Rules for every number: finite or NULL (`allow_nan=False`, a NaN becomes `null`, as `bar_book._num` does); full float precision for indicators (size is not the limit); times are aware ISO strings with the Eastern offset plus `ts_ms`.

### 4.3 The honest meaning of "minute to minute" for RSI and MACD

The strategies read **5-minute** bars. The 5-minute RSI at 10:31, 10:32, 10:33 and 10:34 is the same number as at 10:30. In the log, `chart_gate` printed `hist=-0.1542 rsi=47.3` at 12:26, 12:27, 12:28 and 12:29 with `closed_age_s` rising 85, 145, 205, 265. A row that repeats the value without an age reads like fresh data. So `b5.age_s` and `b5.new` are mandatory fields, and a graph must draw this value as a **step line**.

If you want an RSI that really moves each minute, it must be computed on **1-minute** bars. That is a different indicator. No strategy reads it. It is block `x1`, phase 3, labelled "not read by any strategy". The 15-minute `learned_15m` profile of the TSLA watcher is a third timeframe (`macd_rsi_watch`), also not minute-by-minute.

### 4.4 Size

| Item | Value | Basis |
|---|---|---|
| Draft row, compact JSON, real values from 12:26 ET today | **2,005 bytes** | built and measured in the scratchpad |
| Per session (390 rows) | 0.76 MB | |
| Per year (252 sessions) | about 197 MB | 0.14% of the 144 GB free (`df`, today) |
| With the seconds tape of item 28 (5 s: about 2 MB a session) | under 3 MB a day together | finer-TSLA brief, section 2.2 |
| DB size today for scale | `tbot.sqlite3` 275 MB; `news_item` alone 103 MB | `dbstat` |

### 4.5 Where it is written in the cycle, and its cost

| Question | Answer |
|---|---|
| Where | In `run_once` (`app.py`), after `_record_macd_rsi` (call at `:1885`). The macd decision `rt.cycle` is cleared by `_record_macd_rsi` (`app.py:2161-2162`, `rt.cycle = None`), so that function must stash the cycle it used (`self._last_macd_cycle`), or the new step runs first and does not clear it. A test pins this (section 7.2). The drive's reading is already on `dashboard.opening_drive` (`app.py:6547`) and does not need a stash. |
| What it reads | Objects the cycle already built: `result`, `dashboard.market_view`, `dashboard.intraday`, `engine.last_snapshot`, `bar_stage`, the stash. **No request. No new compute beyond about 10 ms** for session features and the optional 1-minute block (timing in 3.1). When `dashboard` is `None` (a headless build) the blocks that need it are NULL with a reason |
| Disk | One `open(path, "ab")` and one write of about 2 KB, as `BarBook._append` does. No `write_lock()`. No SQLite. No fsync (same as the bar book). Not measured in the live loop |
| Loop risk | The 18 Nov missed cycles stalled 44-70 s **before the last line of `_record_history`**, in a step that takes the shared write lock or the connection (suspect rank 1; cause not proven; `loop-after-tick-budget-2026-11-19.md` section 2.2). A JSONL append takes neither. It cannot join that stall, but it can wait behind it, because it runs on the same thread. That is acceptable: the row says `gap_s` |
| Budget class for N3 | **Always run** (class A): it is about 1 ms, and a skipped minute cannot be rebuilt for the blocks in 3.3. N3's step timer (N2) names its time on every late cycle |
| Never raises | Whole step in its own `try`, like every record-only step (`app.py:1884-1887`). A fault is counted in `write_failures` and shown in `/api/health` |

---

## 5. The read side

### 5.1 Graphs on the dashboard (read-only)

| Item | Plan | Evidence |
|---|---|---|
| Endpoint | `GET /api/minute_features`. No required parameter: it serves **today**, or the last session when the market is closed. Reader module `web/minute_view.py`, modeled on `web/macd_rsi_watch_view.py`. It reads the file, caches by file modification time, and carries `as_of`, `age_s`, `live_state` (`LIVE`, `STALE`, `CLOSED`, `NO DATA`) judged on the **newest bar's age**, not on the writer's last cycle | `macd_rsi_watch_view.py` header; test `test_a_stale_spy_bar_was_shown_as_live` |
| Classification | Add the route to `API_NAMESPACE` (bucket `DATA`) | `web/api_namespace.py`; `test_every_api_route_answers_at_its_old_path_and_its_namespaced_path.py` fails the build otherwise |
| Reader in the page | A `get("/api/minute_features")` call site in `index.html` | `tests/test_dashboard_render.py:677` `test_every_endpoint_the_api_serves_has_a_reader_in_the_page` |
| Chart helpers to reuse | `chLine` (`index.html:7011`), `chBars` (`:7047`), `chPrice` (`:7122`, gap-aware, markers), `chFrame` (`:7237`, as-of and stale marker), `chDomain`, `chN` (null is a gap, never zero). Rules in the file header at `:6900-6921` | The Graphs tab already draws "TSLA five-minute closes today" from `/api/intraday` (in memory only, lost at restart) |
| Frames | (1) TSLA price with strategy fire markers; (2) RSI(14) 5m as a **step line** with the 30 and 70 lines; (3) MACD histogram bars with zero; (4) ADX, two lines named "gap-adjusted" and "raw", with the 20 line; (5) move from open with the 0.15% band; (6) a quality strip: usable and unusable minutes, with the reason | |
| Today the page shows RSI and MACD only as a table of the last closed bars (`index.html:594-609`) | | |
| **No control** | The page may not have a button, select, input or a link that is not a tab (`tests/test_no_control_exists_anywhere_on_the_page.py`). So **no day picker**. The page shows today and the session before. Other days: a script reads the files | The lock allows exactly 4 pinned controls and one `hashchange` listener |
| Other guards to pass | `scripts/validate_requirements.py` write-route lock (no write route is added); `tests/test_a_dashboard_panel_was_added_and_the_browser_check_never_looked_at_it.py` (browser check covers the new frames); the page's XSS scanner in `test_dashboard_render.py` (a reason text is rendered with `esc`) | |
| CPU | The page polls every 5 s. The reader parses once per file change (one new line a minute), not per request. Item N9 is researching dashboard CPU | `dashboard-alerts-missed-cycles-2026-11-19.md` C5 |

### 5.2 After the close: the end-of-day review and the learning loop

| Reader | What it does with the record | Rule that must hold |
|---|---|---|
| **`scripts/eod_review.py` / `research/eod_review.py`** | (a) `day_quality` (`:392`) reads `q.usable` and `q.why` for each minute, so the page and the review share one definition of a usable minute; today it counts minutes with a book snapshot from Parquet (`snapshot_minute_set` `:264`), and the last Parquet file is flushed only at the next start. (b) A new section, "The tape of the day", written by plain code: RSI(5m) low and high with times; histogram zero-crossings with times; share of minutes with ADX under 20 and over 25 (both definitions named); move from open at 30-minute steps; minutes where the drive was armed, fired, or blocked by the chart veto; a per-minute "why not" count for each strategy; near misses (RSI within 3 points of 30 or 70). (c) `causal_triggers` (`:948`) and `load_macd_bars` (`:619`) can use the row as a cross-check | A degraded minute stays out of every count (CLAUDE.md section 5). Independent count, not row count (`independent_rows`): 390 minute rows are not 390 observations. A day under half usable gives facts and no line (existing rule, `:392-410`) |
| **Rule loop** (`shadow_learning/rules/features.py`) | Keeps recomputing features from `BarTape` point in time. The record is a **check**, not an input: the nightly compares `rsi5`, `macd_hist5`, `adx5` with the stored live values and prints the count of minutes that differ. It adds what bars cannot give (book, gate states, quality) as-seen | Point in time (section 5). Replay rows never mix with live rows: back-filled rows go to `minute_features_replay/` and carry `origin: "replay"` (tiers are never blended) |
| **Parameter tuner / item 30 (auto shadow tuning)** | The entry-side knobs (`macd_rsi_rsi_low`, `macd_rsi_adx_flat`, `opening_drive_move_threshold`) need the reading on **non-fires**. The record gives it for every minute. This is a data prerequisite, not a method; `propose_nudge` still has no measured-target method | The floor of 20 to propose and 30 to promote stands. Section 5 |
| **LLM council** (`param_council.build_prompt`, `llm/param_council.py:600-641`; context built at `llm/shadow.py:1457`) | Replace the chain-based `price_action` with a plain-code text built from the minute file and the bar book: OHLC from 1-minute bars, RSI(5m) low/high with times, count of histogram crossings, share of minutes ADX over 25. The sidecar may not import `tbot.storage` or `tbot.compute` (`tests/test_model_layer_import_boundary.py`). So: a small read-only `MinuteDoor` in `tbot/llm/`, with the field names mirrored and a parity test, the way `daily_review_inputs.py` does for SQLite | **Section 3 of CLAUDE.md:** the model receives text numbers computed by code and returns a closed enum plus a reason. It has no field for a price, size or threshold (`tests/test_param_council_cannot_originate_a_value.py`). The existing `leaks_account_state` check stays on the send path |

### 5.3 Evidence that the read side is needed

Section 3.4: the council's day range was wrong on 3 of 3 days tested. The fix does not depend on the new record: `price_action` can read the bar book today. It is listed as phase 2 item P2-1.

---

## 6. Item 28 (store finer TSLA movement, 5-second tape) and this record

| | **Minute record (this report)** | **STOCK-TAPE (item 28; brief `docs/audit/research/finer-tsla-storage-2026-11-18.md`)** |
|---|---|---|
| Question it answers | What did each strategy read and decide at each minute, with what data health? | What did TSLA's price do **inside** the minute? |
| Grain | 1 row per Eastern minute | Slice 1: each print the bot already receives. Slice 2: a snapshot every 5 s (12 requests a minute) |
| New vendor traffic | **None** | Slice 1: none. Slice 2: 12 a minute on the stock endpoint, own lane and breaker |
| Needs your budget word | No (record-only, bot-loaded) | Slice 2: **yes** (request budget) |
| Disk | about 0.76 MB a session | about 2 MB a session at 5 s |
| Bot-loaded, needs a restart | Yes | Yes |
| Files | `storage/minute_record.py`, `compute/minute_features.py`, `web/minute_view.py`, `app.py` | `storage/stock_tape.py`, `data/stock_tape_sampler.py`, `data/stock_tape_read.py`, `webull_quotes.py`, `app.py` |
| Fixes in passing | Two ADX names; the council's wrong range; usable-minute definition | The held watch's missing receive time and dropped fields |

**Relation.** They are two layers on one clock. The minute record can later carry a summary of the tape per minute (intra-minute range, prints counted, a `tape_ok` flag) **computed by code from the tape's reader** (`window`, `minute_path`). The tape does not need the minute record to exist. The minute record does not need the tape.

**Do both. Order:**

1. Minute record (this report). No budget decision. Lowest risk.
2. STOCK-TAPE slice 1 (store every print already received, with receive time and the dropped fields). Zero new requests. It corrects the stock print block `px`.
3. STOCK-TAPE slice 2 (5 s sampler) only after you give the request-budget word and after one day of the first two is checked.

Both need edits in `app.py`. One group owns `app.py` in a build (file-disjointness rule). So they go in **separate** builds, or in one build owned by one group.

---

## 7. Recommendation, phased

### 7.1 Phases

| Phase | What | Bot-loaded? | Needs your word? | When |
|---|---|---|---|---|
| **P0** | This report. Nothing else | No | Read it; answer D1-D4 below | now |
| **P1a** | **MINUTE-RECORD v1, live, record-only.** Blocks `clock`, `b1`, `b5`, `i5` (both ADX), `s`, `px`, `bk`, `nw`, `st`, `q`. Write-once JSONL. A boot line and a `/api/health` row. A switch `minute_record_mode` (`record` or `off`) and a rollback row | **Yes** | **Yes** (bot-loaded; merge after the close, restart while flat) | Build Fri 20 Nov after 16:05. First live rows Mon 23 Nov. Tonight is possible only if added to G-loop's brief; **not recommended**: that group already owns N2, N3, N13 in `app.py` |
| **P1b** | **Back-fill script** `scripts/minute_backfill.py`: for the 22 live sessions, writes the bar-derived blocks (`b1`, `b5`, `i5`, `s`) from the bar book point in time (`BarTape`, `compute_bar_features`) into `minute_features_replay/`, `origin: "replay"`. Prints a coverage table | No | No (script, run after the close) | Same night as P1a |
| **P2** | **Read side.** (P2-1) council `MinuteDoor` and the `price_action` fix; (P2-2) `/api/minute_features` and the graph frames; (P2-3) `eod_review` "tape of the day" and shared `usable` | P2-2: page only (the dashboard process). P2-1: the sidecar restarts. P2-3: script | Page and sidecar changes: your word | Following build night |
| **P3** | Block `x1` (1-minute RSI/MACD, labelled "not read by any strategy"); the nightly live-versus-replay drift check; a 15-minute block if wanted; per-lot excursion (max gain and loss while held) from `position_price_snapshot` and the held watch | Yes | Yes | After 5 sessions of P1a |
| **P4** | STOCK-TAPE slice 1, then slice 2 (item 28) | Yes | Slice 2: budget word | Separate builds, section 6 |

**What to store first, in order** (reason: what cannot be rebuilt comes first):

1. `st` gate states and reasons, `q` quality, `bk` book (IV, GEX, ages), `px` print, `nw` news. Cannot be rebuilt.
2. `i5` the 5-minute readings as the strategies computed them, with both ADX definitions and `b5.age_s`/`new`. Can be rebuilt, but the as-seen value is the drift check.
3. `s` session features, `rv`. Rebuildable. Cheap.
4. `x1` and anything else. Rebuildable. Not read by a strategy.

### 7.2 Files and tests, each named after the mistake

New files (P1a): `src/tbot/storage/minute_record.py`, `src/tbot/compute/minute_features.py` (pure: objects in, dict out), `src/tbot/config.py` (`minute_record_mode`), `src/tbot/app.py` (one step and one boot line; one owner). P2: `src/tbot/web/minute_view.py`, `src/tbot/web/api.py`, `src/tbot/web/api_namespace.py`, `src/tbot/web/static/index.html`, `src/tbot/llm/minute_inputs.py`, `src/tbot/llm/daily_review_inputs.py`, `src/tbot/research/eod_review.py`.

| # | Test (named after the mistake) | Guards |
|---|---|---|
| 1 | `test_a_minute_row_was_keyed_by_the_utc_date` | Eastern date in the file name and the key; 21:34 ET case |
| 2 | `test_a_minute_row_carried_a_naive_timestamp` | every stamp aware |
| 3 | `test_an_absent_indicator_was_stored_as_zero` | NULL, never 0; NaN to `null` |
| 4 | `test_a_forming_bar_was_stored_as_the_closed_bar` | `b1`/`b5` closed bars only; `age_s` never negative |
| 5 | `test_the_stored_rsi_disagreed_with_a_recompute_from_the_bar_book` | live row equals `compute_bar_features` replay at several instants (the drift detector) |
| 6 | `test_two_adx_definitions_shared_one_column_name` | `adx_adj` and `adx_raw` both present; `def` stored |
| 7 | `test_a_carried_five_minute_value_looked_like_a_fresh_minute_reading` | `b5.new` is true only in the first minute of a bar; `age_s` rises |
| 8 | `test_a_second_cycle_in_one_minute_wrote_a_second_row` | first writer wins; `dup` counted |
| 9 | `test_a_restart_wrote_the_minute_twice` | read-back of the day file; `new` flag recovered from the last line |
| 10 | `test_a_missed_minute_was_filled_forward_by_the_reader` | the reader returns a gap, never a copy of the last row |
| 11 | `test_a_minute_row_was_written_outside_the_exchange_session` | session from the calendar: 3 Jul 2026 closed, 13:00 early close, holidays |
| 12 | `test_the_minute_record_delayed_the_cycle` | step time bound with a slow-disk stand-in; the step is in N3's always-run class |
| 13 | `test_a_write_fault_in_the_minute_record_raised_into_the_cycle` | never raises; `write_failures` counted |
| 14 | `test_the_minute_recorder_waited_on_the_shared_write_lock` | no import of `write_lock` or the ledger connection |
| 15 | `test_the_minute_step_consumed_the_macd_cycle_the_recorder_needed` | `rt.cycle` ordering (section 4.5) |
| 16 | `test_nothing_in_the_trading_path_reads_the_minute_record` | like the held-watch guard |
| 17 | `test_the_minute_record_carries_a_field_a_model_wrote` | model boundary: no Jev or council field; no outcome field |
| 18 | `test_a_headless_build_wrote_a_default_instead_of_null` | `dashboard is None`: blocks NULL with a reason |
| 19 | `test_the_replay_rows_were_mixed_with_live_rows` | separate directory and `origin` |
| 20 | `test_the_minute_graph_drew_a_gap_as_zero` | page: null is a gap (`chN`) |
| 21 | `test_a_stale_minute_page_looked_current` | `live_state` from the bar's age |
| 22 | `test_the_council_market_summary_read_the_chain_spot_instead_of_the_bars` | P2-1: range equals the bar book's |
| 23 | `test_the_minute_endpoint_has_no_reader_in_the_page` | extends `test_every_endpoint_the_api_serves_has_a_reader_in_the_page` |
| 24 | `test_a_usable_minute_meant_one_thing_on_the_page_and_another_in_the_review` | one `usable` definition |

The four things of CLAUDE.md "upstream and downstream in sync": **writer** `_record_minute`, once per in-session cycle; **reader** the endpoint, the page, `eod_review`, the council door, the drift check (P2 must ship with P1a, or P1a's only reader is the back-fill comparison script, which is a reader; say so in the build brief); **restart** the day file is the state; **venue** TSLA only, the symbol is in the file name.

### 7.3 Risks

| # | Risk | Mitigation |
|---|---|---|
| R1 | A new step on the loop thread delays a cycle (18 Nov stalls) | JSONL append only, no shared lock, always-run class, N2 timer names it, measure on the first day |
| R2 | Definition drift: indicator code or a setting changes and old rows no longer mean the same | `code` field; test 5; `def` strings |
| R3 | Nobody reads it ("built, tested and never called") | P2 and the drift check in the same plan; test 23 |
| R4 | JSONL is not in any backup; disk loss loses it | Copy `minute_features/` with the nightly backup (to be added; not verified how the DB backups run) |
| R5 | `app.py` edit collides with G-loop tonight | Build Friday, or give it to G-loop's brief; one owner |
| R6 | 390 rows a day look like 390 observations | The review reports independent counts; floors stay |
| R7 | The page invites a day picker (a control) | Not allowed (lock test); today and the previous session only |
| R8 | A stale writer after a restart or a hung cycle looks current | `live_state` judged on bar age |
| R9 | `MarketView` is not published on some cycles (desk did not propose; `_run_lab` rebuilds it, `app.py:2880`) | Read it the way `_run_lab` does; NULL with a reason otherwise |

### 7.4 Questions for you

| # | Question | My default |
|---|---|---|
| D1 | Build P1a on Friday evening (first rows Monday), or add it tonight to the G-loop build (first rows Friday)? | Friday |
| D2 | Record outside 09:30-16:00 (pre-market from 04:00)? The strategies do not act there | No, regular session only, from the calendar |
| D3 | Run the recorder on a prod profile too? It touches nothing that can reach an order | Yes (record-only); say no if you want a paper-only pin like most switches |
| D4 | Add 1-minute RSI/MACD (block `x1`) even though no strategy reads it? | Yes, in P3, clearly labelled |

### 7.5 Not claimed

| # | Not claimed |
|---|---|
| 1 | **Storing more data does not create an edge.** The repository's own measurements are null: MACD/RSI on TSLA 5-minute bars, +0.58 bp at 30 minutes (t +0.25), and a "sell on reversal" exit worse than a plain hold (`macd_rsi.py` header, from `entry-timing.md`); one rule of 42 survived, which chance predicts (`docs/research/indicator-edge-measured.md`). This record lets you see and test, not win |
| 2 | **Per-minute readings are noisy and not independent.** The 5-minute RSI is one value for five minutes; Wilder smoothing carries about 14-28 bars of memory; adjacent minutes share almost all their data. At best about 78 independent 5-minute observations a day. The 30-observation floor still applies |
| 3 | **A graph of the values is a description, not a finding.** A pattern seen on a graph is a hypothesis |
| 4 | **The recompute match is tested on one bar** (12:20 ET today), not on every minute or every day. The drift test in P1a is the real check |
| 5 | **Not measured:** the write cost inside the live loop (I timed only the indicator math); the exact accessor for the vendor stock print in the cycle; whether the stock print is the consolidated tape; the CPU effect of the new graph frames; how the DB backups run and whether the data directory is backed up |
| 6 | **The 17 non-live bar files are not "as seen".** A replay on them uses `final_at` from the back-fill time |
| 7 | The 2,005-byte row is a draft built from today's values. The real row will differ by tens of percent |
| 8 | I did not read the full-session behaviour of `aggregate_bars`; my aggregation was a simple copy of its rule (five whole minutes present, aligned to 09:30) |

---

## 8. Sources

| Item | Where |
|---|---|
| Live DB (read-only) | `~/.trading-bot/tbot.sqlite3` (275 MB, WAL). `sqlite_master`, `dbstat`, per-table counts and ranges |
| Bar book | `~/.trading-bot/bars/webull-2026-*.jsonl` (39 files); `src/tbot/storage/bar_book.py:1-279`; `src/tbot/data/webull_bars.py:1-120, 287, 508` |
| Indicators | `src/tbot/compute/indicators.py:1-180`; `src/tbot/shadow_learning/compute/macd_rsi.py:262-340, 399-640`; `src/tbot/compute/regime.py:234-330`; `src/tbot/data/bars.py:140-205` |
| Opening drive | `src/tbot/shadow_learning/compute/opening_drive.py:356-440, 522-560, 678-752, 1038-1160, 1295-1400`; `src/tbot/app.py:4973-5012, 6170-6225` |
| Other strategies | `src/tbot/paper_trading/compute/long_term.py:283`; `src/tbot/shadow_learning/compute/signal_desk.py:158, 400-440`; `src/tbot/compute/marketview.py:373-470`; `src/tbot/shadow_learning/research/lab_signals.py:117-330` |
| Cycle | `src/tbot/app.py:1780-1930, 2148-2300, 2844-2900, 3191, 7156-7232`; `docs/research/dashboard-alerts-missed-cycles-2026-11-19.md` section 1.3; `docs/audit/research/loop-after-tick-budget-2026-11-19.md` sections 2-3 |
| Rule loop and review | `src/tbot/shadow_learning/rules/features.py:1-310`; `src/tbot/shadow_learning/rules/vocabulary.py:100-218`; `src/tbot/research/eod_review.py:1-90, 220-420, 619-650, 791-850, 948-995`; `docs/research/auto-shadow-tuning-item30-2026-11-19.md` |
| Council | `src/tbot/llm/param_council.py:600-641`; `src/tbot/llm/shadow.py:1440-1480`; `src/tbot/llm/daily_review_inputs.py:264-285, 775-830` |
| Dashboard | `src/tbot/web/static/index.html:594-609, 6900-7260, 7505-7590`; `src/tbot/web/api.py:12571, 12816`; `src/tbot/web/macd_rsi_watch_view.py:1-40`; `src/tbot/web/api_namespace.py`; `tests/test_dashboard_render.py:677`; `tests/test_no_control_exists_anywhere_on_the_page.py` |
| Storage precedents | `src/tbot/storage/held_watch.py:1-60`; `src/tbot/storage/market_detail_log.py:1-90`; `src/tbot/storage/watch_log.py:1-60`; `src/tbot/storage/option_book.py:1-110`; `src/tbot/storage/postgres.py:255-285` |
| Item 28 | `docs/audit/research/finer-tsla-storage-2026-11-18.md`; `docs/PLAN-2026-11-18-EVENING-BUILD.md` row 28 |
| Plans | `docs/PLAN-2026-11-19-EVENING-BUILD.md` (N2, N3, N13); `docs/PLAN-2026-11-19-REMOVE-SPY-QQQ-PYTH.md` |
| Scratch scripts (not in the repo) | `/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/recompute_check.py`, `.../sample_row.py` |
