# MACD/RSI pages and the SPY/QQQ watcher

Written for the operator in Simplified Technical English. One topic per sentence. Code names, numbers and file names stay as they are.

## 1. What this is

This feature adds one page for each symbol: TSLA, SPY and QQQ. Each page is a tab in the dashboard. The tabs are "TSLA MACD/RSI", "SPY MACD/RSI" and "QQQ MACD/RSI". Each page shows the live RSI, MACD and ADX, today's signals, the trades, and the pre-market look.

The operator asked for this on 19 Oct 2026. His words:

- "for each Tesla uh, QQQ and that, just create a page with these things. And what all trades they are doing, just like the Tesla doing"
- "just have a basic ... main logic and use it for all the different things ... tweak it for each stock"
- "In a market opens, start from the pre-market, do an analysis on MACD, RSI, and what need to be buying"
- "Things should be real-time data."

There is one rule for all symbols. It is `tbot.compute.macd_rsi` (the core). Each symbol has its own profile of numbers. The profile for SPY and QQQ equals the profile for TSLA until a per-symbol value says otherwise.

## 2. What is NOT claimed

This is a paper experiment. It is not a measured edge.

- On 8 years of TSLA 1-minute bars, 0 of 12 pre-registered forms of the rule made money. Nine lost money with intervals wholly below zero. The evidence is in `docs/audit/research/macd-rsi-2026-10-18.md`.
- A research note of 19 Oct 2026 tested the rule on SPY and QQQ (2018 to 2026, modelled costs). It found that no form survives. The note is `docs/audit/research/macd-rsi-spy-qqq-2026-10-19.md`. This work did not re-derive its numbers.
- The note finds no evidence for a per-symbol profile. For this reason SPY and QQQ use the TSLA profile.
- The operator decided to run the rule. That is a decision, not a finding.
- Every page and every payload says so. The test `test_the_page_called_the_rule_profitable` holds this.
- A tally under 30 sessions shows the word INSUFFICIENT and shows no average. The tally is a count, not a finding.

## 3. What each symbol does

| Symbol | Trades? | What the page shows |
|---|---|---|
| TSLA | Yes, on the paper account, through the normal path (proposer, risk rules, engine). The core builds that path. | The strategy's own reading, signals and bar rows (from `macd_rsi_bar`), real paper fills from the ledger, the pre-market look, and the learned profile (section 5). |
| SPY | No. Record only. A shadow trade has no order. | Live reading, signals, shadow trades graded on the underlying, pre-market look. |
| QQQ | No. Record only. | The same as SPY. |

SPY and QQQ options are not traded. The option chain for SPY costs 193 to 247 requests a minute. The window is 48 requests in 60 seconds. For this reason a shadow trade has no option price. The field `option_estimate` is `None` and the row says why.

## 4. The shadow trade

A shadow trade is a row in a file. It is never an order.

1. The core says CALL or PUT on a closed 5-minute bar. The watcher records a `shadow_signal`.
2. The entry is the open of the 1-minute bar that follows the signal bar. The watcher never uses the signal bar itself. The test `test_a_shadow_trade_filled_on_its_signal_bar` holds this.
3. The watcher writes the entry only after that minute is final.
4. The exit decision uses a closed 1-minute bar. The fill is the next minute's open. This is pessimistic on purpose.
5. The exit rules apply in this order: flatten, stop, target, indicator exit.
6. The flatten is 20 minutes before the bell: 15:40 on a full day and 12:40 on a 13:00 close.
7. The stop and the target are in basis points of the underlying. The default is 15 bp for each. These numbers are model choices. They are not fitted to data.
8. The indicator exit sells only a trade that is in profit. The watcher reads it only on a 5-minute boundary.
9. The watcher also grades each trade at 30 and 60 minutes with no exit rule. These grades have no tuning.
10. The watcher keeps the best and worst excursion of each trade. Any other stop and target can be graded again later.

The watcher mirrors the three entry caps of the core: one position at a time, a daily cap on entries, and a cool-off after a sale. The watcher settles open trades before it resolves a pending signal. For this reason a sale decided earlier never blocks the next entry.

## 5. The learned profile for TSLA (shadow only)

The study `docs/audit/research/macd-rsi-learned-2026-10-18.md` learned one TSLA CALL profile. The watcher records it beside the live profile. It is named `learned_15m`. It places no order.

| Item | Value |
|---|---|
| Bars | 15 minutes, built from closed 1-minute bars |
| Entry | RSI(14) at or under 20, MACD histogram under zero (no turn is needed), ADX(14) at or over 20 |
| Signal window | The core's own window |
| Exit | RSI(14) crosses back above 50, or the shadow target, or 2 hours, or the flatten |
| Stop | None. The study had none. The record keeps the worst excursion. |
| Bars source | The application's own TSLA bar book. The profile adds no request. |
| Label on the page | "Learned profile, shadow only. Out of sample 2020 to 2025: +16.3 bp a trade (135 trades, interval -17.2 to +57.3, so it spans zero). It loses since 2023 (-38 bp)." |

Two facts matter here.

- The default RSI warm-up of the repository is 180 bars. That is sized for 5-minute bars. On 15-minute bars it needs seven sessions, and the bar book holds five. For this reason the learned profile uses 70 bars. On 400 random walks the RSI error is median 0.18, 95th percentile 0.61 and worst 1.06 points at 61 bars. It is worst 0.30 points at 78 bars. The test `test_the_learned_warmup_was_not_measured` repeats the measurement.
- The shadow target of 15 bp is much smaller than the rebound that RSI needs to reach 50. For this reason the target usually sells first, and the RSI exit and the 2-hour limit rarely fire. The study's exit set without a target can be graded again from the best excursion and from the 30 and 60 minute grades.

## 6. The pre-market look

The look starts at 08:00 ET on a trading day. It covers TSLA, SPY and QQQ.

- The first step of the day asks for the regular-session history: 1,200 minutes, `trading_sessions` not set. The watcher keeps it in memory.
- Every later step, 5 minutes apart, asks for the last 400 minutes with `trading_sessions` set to `PRE,RTH`.
- The two requests are separate. One request of 1,200 minutes would hold fewer previous-session bars as the pre-market minutes pile up. At 09:25 it would hold only 875 regular minutes, and the indicators need 181 five-minute bars.
- The watcher computes RSI, MACD and ADX on the last closed 5-minute bar of the previous session. It uses regular-session bars only, because the rule reads only those bars.
- It shows the pre-market bars as context. These bars do not enter RSI, MACD or ADX. The page says so.
- If the venue serves no pre-market bar, the page says so in plain words. It does not show a flat pre-market.
- The watcher ignores any bar that has not yet ended. The test `test_the_premarket_block_used_a_bar_from_the_future` holds this.
- The watcher computes nothing from a feed that declares a delay. The page says "not computed".
- The watcher records the look once a day for each symbol. It records the last look before the open, from 09:20 ET.
- The look states what the rule would look for at the open. It states conditions and distances. It does not predict a direction.

## 7. The request budget

The watcher uses the same Webull data client as the TSLA bars path. It uses no second HTTP client and no new host.

| Item | Value |
|---|---|
| Bars requests per symbol per cycle | At most 1 |
| Symbols in session | SPY and QQQ: at most 2 requests a cycle. TSLA: 0 (the learned profile reads the application's own tape). |
| Pre-market requests | 1 per symbol per 300 seconds, and 1 history request per symbol per day |
| Venue category for SPY and QQQ | `US_ETF` (measured on 5 Oct: HTTP 200, `delay_minutes` 0) |
| TSLA chain scan | 27, 31 and 33 option requests (p50, p90, max) of a window of 48 |
| Minimum free room in the chain window | 12 requests |
| Own ledger | `shadow_bars.json`, cap 6 in 60 seconds |

The watcher yields when any of these is true:

1. The TSLA chain is in a breaker.
2. The TSLA bars reader is in a breaker.
3. The chain window has fewer than 12 free requests. The held-position watch uses up to 12.
4. The watcher's own ledger shows 6 sends in 60 seconds.

A yield is a recorded skip with the reason. The watcher never waits and never retries. The watcher never writes to the chain ledger (`option_snapshot.json`). The test `test_the_watcher_took_the_request_window_from_the_tsla_chain` holds this.

The watcher has its own bars breaker. A 429 for SPY opens only that breaker. The TSLA bars breaker stays closed. The test `test_a_watcher_429_opened_the_tsla_breaker` holds this.

The test `test_the_request_budget_is_one_per_symbol_per_cycle` measures the budget over a run of cycles.

## 8. Files and the four-point sync

| Value | Writer and cycle | Reader | Across a restart | Which symbol or venue |
|---|---|---|---|---|
| SPY and QQQ 1-minute bars | `WebullBarBook` built by `tbot.data.watch_bars`, once a cycle, after the tick | The watcher, and the bar book seed | `bars/webull-<SYMBOL>-<date>.jsonl` seeds the book at boot | One file for each symbol. The TSLA file is `bars/webull-<date>.jsonl`. |
| Cycle, bar, signal, shadow open, exit, grade, pre-market rows | `MacdRsiWatcher.run_cycle` in `tbot.research.macd_rsi_watcher`, called by `Application._run_macd_rsi_watcher` | `GET /api/watch_macd_rsi` and the three tabs | `macd_rsi_watch/<SYMBOL>-<date>.jsonl`. The watcher rebuilds its state from the file. Keys are natural, so no row is written twice. | The symbol is in the file name and in every row. A row has a `profile`: `base` or `learned_15m`. |
| Latest reading | The same call, replacing `macd_rsi_watch/<SYMBOL>-latest.json` | The same endpoint | The next cycle replaces it | The same |
| TSLA page: reading, signals, bar rows | The core, `Application._record_macd_rsi` (`macd_rsi_bar` and the published state) | `_macd_rsi_tsla_view`, asked for TSLA only | The core's table is on disk | TSLA only |
| TSLA page: real paper fills | The engine, in the ledger | `_macd_rsi_fills`, on the private read-only connection, filtered by `carried_by == "macd_rsi"` | The ledger is on disk | TSLA only |
| Config keys (section 10) | `tbot.config.DEFAULTS`, the settings table, `TBOT_` lines | `watcher_allowed`, `params_from_config`, `profile_for` | Read at every start | SPY and QQQ have their own six dials |

## 9. Staleness

The page shows one of these states for each symbol.

| State | Meaning |
|---|---|
| LIVE | A final 1-minute bar and a watcher cycle are both recent. For TSLA: the core's reading is recent and its newest closed bar is under 600 seconds old. |
| STALE | The newest final bar is older than 240 seconds, or the watcher has been silent for 3 cycles, or the bars are not real time. |
| PRE-MARKET | Before the open. The pre-market look is shown. The look is STALE after 3 steps of 5 minutes without a refresh. |
| CLOSED | The market is closed. The page shows the last session. |
| NO DATA | The watcher wrote nothing for this symbol. This is not zero. |

The age of the newest bar decides LIVE or STALE. The age of the cycle does not decide it. The test `test_a_stale_spy_bar_was_shown_as_live` holds this.

## 10. Configuration, switch, rollback and pins

| Key | Default | Bounds | Meaning |
|---|---|---|---|
| `macd_rsi_watch_enabled` | true | switch | The master switch of the watcher. Prod pins it to false. |
| `macd_rsi_watch_target_bp` | 15 | 5 to 100 | Shadow target, in bp of the underlying |
| `macd_rsi_watch_stop_bp` | 15 | 5 to 100 | Shadow stop, in bp of the underlying |
| `macd_rsi_watch_cooloff_min` | 15 | 0 to 120 | Minutes after a sale before the next entry |
| `macd_rsi_spy_<dial>`, `macd_rsi_qqq_<dial>` | 0 | 0 to the top of the TSLA dial | Six dials each: `rsi_low`, `rsi_high`, `rsi_exit`, `adx_flat`, `first_signal_min`, `last_signal_min`. 0 means "the same as TSLA". |

- A per-symbol value other than 0 must lie inside the range of the TSLA dial. Otherwise the watcher ignores it and logs one ERROR.
- A prod profile or any real-money credential turns the watcher off. A row or a `TBOT_` line cannot turn it on. The test `test_the_watcher_ran_with_real_money_credentials` holds this for the watcher. The test `test_the_watcher_was_not_pinned_off_with_real_money_credentials` holds this for the configuration at all three doors.
- To roll back, set `macd_rsi_watch_enabled` to false. Then restart. No deploy is needed.
- A bare `config_sync --apply` leaves that row. The test `test_a_watch_rollback_row_was_cleared_by_a_bare_config_sync` holds this.
- All 16 keys are new. No old settings row can outrank them. Nothing needs a clear by name.
- The Switches page describes the switch in plain words.

## 11. Deployment order and restart

1. Merge the core (`worktree-macd-rsi`) first, or merge this branch, which contains it.
2. Clear no settings row. All keys are new.
3. Make sure the Webull data reader is armed on the host (`TBOT_WEBULL_QUOTES` or the bars switch). Without a reader the boot logs a WARNING and the watcher stays off.
4. Make sure `TBOT_WEBULL_BARS=on`. The learned profile reads the TSLA bar book. The value `shadow` also builds the watcher. The value `off` (the default) means no bars request from any part of the bot, so the watcher stays off. The boot line says so.
5. Start the new process. The watcher records only, so a start while a lot is open is safe.
6. Read the boot line `macd_rsi watcher: ON, record only`. If it says OFF, the line names the reason.
7. Open the three tabs at 08:00 ET. The pre-market look should appear within 6 minutes.
8. After a restart the watcher rebuilds its state from the day's file. The pre-market history is asked for again: one extra request for each symbol.

The merge rules of the repository still apply. Nothing merges between 09:30 and 16:00 ET.

## 12. Tests and mutants

Each test below fails when the defect returns. A mutant is a one-line change that brings the defect back. The harness ran every mutant on a copy of the tree. The results are in the build report.

| Test | Mutant |
|---|---|
| `test_a_spy_bar_was_written_into_the_tsla_bar_file` | `source_for` returns `webull` for every symbol |
| `test_the_watcher_took_the_request_window_from_the_tsla_chain` | `RequestGate.sent` also records in the chain ledger; or the room check is removed |
| `test_a_watcher_429_opened_the_tsla_breaker` | `shadow_bars_fetch` records its failure on the TSLA bars breaker |
| `test_a_spy_bar_request_asked_the_stock_category` | `shadow_bars_fetch` sends the `US_STOCK` category |
| `test_a_shadow_trade_sent_an_order` | The watcher imports `tbot.broker` |
| `test_a_shadow_trade_filled_on_its_signal_bar` | The entry uses the signal bar |
| `test_the_premarket_block_used_a_bar_from_the_future` | The future-bar filter is removed |
| `test_a_stale_spy_bar_was_shown_as_live` | The state uses the cycle age and not the bar age |
| `test_the_spy_page_showed_tsla_trades` | The SPY payload reads the TSLA file or asks the TSLA ledger view |
| `test_a_watcher_exception_escaped_the_cycle` | The `except Exception` in the cycle becomes `except KeyError` |
| `test_the_watcher_ran_with_real_money_credentials` | The real-money check is removed |
| `test_the_page_called_the_rule_profitable` | The experiment line loses its caveat or calls the rule profitable |
| `test_the_watcher_was_built_and_never_called` | The call in `run_once` becomes `pass` |
| `test_the_watcher_ran_with_the_bar_switch_off` | The bar-switch check in `_build_macd_rsi_watcher` is removed |
| `test_the_watcher_was_built_on_a_reader_without_its_lane` | The reader-lane check in `_build_macd_rsi_watcher` is removed |
| `test_the_learned_exit_stopped_a_trade_the_study_never_stopped` | The learned profile gets a stop |
| `test_the_tsla_page_showed_a_fill_the_strategy_did_not_open` | The strategy filter on the TSLA fills is removed |

## 13. What is NOT verified

- No test ran against the live venue. SPY and QQQ bars through this code path are not verified live. The 5 Oct probe measured the venue answer for `US_ETF` only.
- The pre-market request with `trading_sessions` set to `PRE,RTH` follows the 5 Oct probe. The probe asked with count 200. This code asks with count 400. This is not verified live.
- The real-browser dashboard tests were skipped on this host. The stub routes serve the new endpoint, but a real browser did not draw the tabs.
- The load of the live bot with the watcher on is not measured.
- The shadow stop and target of 15 bp are not fitted. No result from them is a finding.
- The core's head can still change. This branch contains the core at commit a452444.
