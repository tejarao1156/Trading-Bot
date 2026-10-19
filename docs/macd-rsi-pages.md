# MACD/RSI pages and the SPY/QQQ watcher

Written for the operator in Simplified Technical English. One topic per sentence. Code names, numbers and file names stay as they are.

## 1. What this is

This feature adds one page for each symbol: TSLA, SPY and QQQ. The pages are tabs in the dashboard (the MACD/RSI tab). Each page shows the live RSI, MACD and ADX, today's signals, the trades, and the pre-market look.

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
| TSLA | Yes, on the paper account, through the normal path (proposer, risk rules, engine). The core builds that path. | Live reading, signals, real paper fills from the ledger, pre-market look. |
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

The watcher mirrors the three entry caps of the core: one position at a time, a daily cap on entries, and a cool-off after a sale.

## 5. The pre-market look

The look starts at 08:00 ET on a trading day. It covers TSLA, SPY and QQQ.

- The watcher asks the venue for bars with `trading_sessions` set to `PRE,RTH`. It asks once every 5 minutes for each symbol.
- It computes RSI, MACD and ADX on the last closed 5-minute bar of the previous session. It uses regular-session bars only, because the rule reads only those bars.
- It shows the pre-market bars as context. These bars do not enter RSI, MACD or ADX. The page says so.
- If the venue serves no pre-market bar, the page says so in plain words. It does not show a flat pre-market.
- The watcher ignores any bar that has not yet ended. The test `test_the_premarket_block_used_a_bar_from_the_future` holds this.
- The watcher computes nothing from a feed that declares a delay. The page says "not computed".
- The watcher records the look once a day for each symbol. It records the last look before the open, from 09:20 ET.
- The look states what the rule would look for at the open. It states conditions and distances. It does not predict a direction.

## 6. The request budget

The watcher uses the same Webull data client as the TSLA bars path. It uses no second HTTP client and no new host.

| Item | Value |
|---|---|
| Bars requests per symbol per cycle | At most 1 |
| Symbols in session | SPY and QQQ: at most 2 requests a cycle |
| Pre-market requests | 1 per symbol per 300 seconds |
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

## 7. Files and the four-point sync

| Value | Writer and cycle | Reader | Across a restart | Which symbol or venue |
|---|---|---|---|---|
| SPY and QQQ 1-minute bars | `WebullBarBook` in `tbot.data.watch_bars`, once a cycle, after the tick | The watcher, and the bar book seed | `bars/webull-<SYMBOL>-<date>.jsonl` seeds the book at boot | One file for each symbol. The TSLA file is `bars/webull-<date>.jsonl`. |
| Cycle, bar, signal, shadow open, exit, grade, pre-market rows | `MacdRsiWatcher.run_cycle` in `tbot.research.macd_rsi_watcher` | `GET /api/watch_macd_rsi` and the MACD/RSI tab | `macd_rsi_watch/<SYMBOL>-<date>.jsonl`. The watcher rebuilds its state from the file. Keys are natural, so no row is written twice. | The symbol is in the file name and in every row. |
| Latest reading | The same call, replacing `macd_rsi_watch/<SYMBOL>-latest.json` | The same endpoint | The next cycle replaces it | The same |
| Shadow dials (`target_bp`, `stop_bp`, `cooloff_min`) | Config (Phase 2 keys, see section 10) | The watcher | Read at every start | Applied to SPY and QQQ |

## 8. Staleness

The page shows one of these states for each symbol.

| State | Meaning |
|---|---|
| LIVE | A final 1-minute bar and a watcher cycle are both recent. |
| STALE | The newest final bar is older than 240 seconds, or the watcher has been silent for 3 cycles, or the bars are not real time. |
| PRE-MARKET | Before the open. The pre-market look is shown. |
| CLOSED | The market is closed. The page shows the last session. |
| NO DATA | The watcher wrote nothing for this symbol. This is not zero. |

The age of the newest bar decides LIVE or STALE. The age of the cycle does not decide it. The test `test_a_stale_spy_bar_was_shown_as_live` holds this.

## 9. Switch, rollback and pins

- The switch is `macd_rsi_watch_enabled`. The paper default is true.
- A prod profile or any real-money venue credential turns the watcher off. A row or a `TBOT_` line cannot turn it on. The test `test_the_watcher_ran_with_real_money_credentials` holds this.
- To roll back, set `macd_rsi_watch_enabled` to false. Then restart. No deploy is needed.
- A bare `config_sync --apply` must not clear this row.

## 10. Phase 2: what the core must land first

The core builder owns `app.py`, `config.py` and `config_table.py` until it commits. Phase 1 does not touch these files. Phase 2 does these steps:

1. Rebase on the core head.
2. Check the core entry point against `evaluate_bars(one_minute, profile, now)`.
3. Add the watcher keys with bounds and prod pins.
4. Add one guarded call in the cycle, after the tick and after the TSLA exits.
5. Attach the TSLA ledger view to the TSLA page.
6. Update this document.

Until step 4 is done, nothing calls `MacdRsiWatcher`. The watcher is built and tested but not yet a feature.

## 11. Tests and mutants

Each test below fails when the defect returns. A mutant is a one-line change that brings the defect back.

| Test | Mutant |
|---|---|
| `test_a_spy_bar_was_written_into_the_tsla_bar_file` | `source_for` returns `webull` for every symbol |
| `test_the_watcher_took_the_request_window_from_the_tsla_chain` | `RequestGate.sent` also records in the chain ledger; or the room check is removed |
| `test_a_watcher_429_opened_the_tsla_breaker` | `shadow_bars_fetch` records its failure on the TSLA bars breaker |
| `test_a_spy_bar_request_asked_the_stock_category` | `shadow_bars_fetch` sends the `US_STOCK` category |
| `test_a_shadow_trade_sent_an_order` | The watcher imports `tbot.broker` |
| `test_a_shadow_trade_filled_on_its_signal_bar` | The entry uses the signal bar's close |
| `test_the_premarket_block_used_a_bar_from_the_future` | The future-bar filter is removed |
| `test_a_stale_spy_bar_was_shown_as_live` | The state uses the cycle age and not the bar age |
| `test_the_spy_page_showed_tsla_trades` | The SPY payload reads the TSLA file or asks the TSLA ledger view |
| `test_a_watcher_exception_escaped_the_cycle` | The `except Exception` in the cycle becomes `except KeyError` |
| `test_the_watcher_ran_with_real_money_credentials` | The real-money check is removed |
| `test_the_page_called_the_rule_profitable` | The experiment line is removed from the payload |

## 12. What is NOT verified

- No test ran against the live venue. SPY and QQQ bars through this code path are not verified live. The 5 Oct probe measured the venue answer for `US_ETF` only.
- The real core (`tbot.compute.macd_rsi`) is not in the Phase 1 base. The tests use a local fake with the same names.
- The load of the live bot with the watcher on is not measured.
- The shadow stop and target of 15 bp are not fitted. No result from them is a finding.
