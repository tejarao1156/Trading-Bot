# R1: microsoft/qlib, source-level study against our TSLA options bot

Date: Sun 15 Nov 2026 (market closed). Agent R1, stage 2. Read-only. No profit is promised. Tags: [V] verified (file:line at the SHA, or query and result), [NV] not verified. Tiers: T1 measured in our data, T2 primary source, T3 secondary, T4 reasoning or own arithmetic.
Short names: **Q:** means microsoft/qlib at commit 5435523 (path relative to the clone root). **T:** means our repo root (working tree on 15 Nov, 71 files uncommitted per stage 1).

## 1 Scope, method, commit SHA read, clone size

| Item | Value |
|---|---|
| Target | https://github.com/microsoft/qlib (MIT licence, API `license.spdx_id` MIT) [V] |
| Commit read | `54355232463878d2eebb91fe0ee5fa7fa1f5976c`, dated 2026-10-08 18:15:27 +0800, "fix(security): constrain config-driven code execution (#2340)" [V `git log -1`] |
| API facts | `size` 18,503 KB, default branch `main`, `pushed_at` 2026-11-04T22:48:24Z, 50,290 stars, 512 open issues and PRs. Unauthenticated GET, 15 Nov 2026 [V] |
| Clone | One shallow clone, `--depth 1 --filter=blob:limit=2m`, 15 MB on disk (`du -sh`). Under the 400 MB limit, so no sparse mode [V] |
| What I read | Whole: `qlib/backtest/exchange.py`, `qlib/contrib/data/loader.py`, `qlib/data/pit.py`. By line range: `position.py` 150-565, `signal_strategy.py` 1-300 and 360-420, `evaluate.py` 1-95, `gen.py` 100-300, `manager.py` 1-60 and 130-382, `update.py` 120-319, `account.py` 150-330, `executor.py`, `record_temp.py`, `ops.py` (Rolling, Ref), `processor.py`, `data.py` 746-832, `contrib/rolling/base.py`, `contrib/meta/data_selection/dataset.py`, `simulator_simple.py`, the PIT and Yahoo collectors. Absence claims (no option concept, no crash code) rest on `grep` over the whole `qlib/` tree, not on reading every file |
| What I did not do | I did not run, import or install qlib. I did not run our scripts, tests or the bot. All qlib behaviour below is read from source, not observed [NV for runtime effects] |
| Our side | Read, Grep, `ls`, `wc`, `sqlite3 -readonly` on `~/.trading-bot/tbot.sqlite3`. Arithmetic with `python3 -I` on numbers I typed (numpy, scipy). No file was written in the repo |
| Stage 1 and 14 Nov scan | I read CLAUDE.md sections 1-8 and Working practice, the LEDGER, `docs/research/research.md`, and I4, X3, X4 in full. I grepped I1 for storage and as-of facts |
| Licence use | MIT. I quote at most 10 lines and mostly paraphrase. If we copy code later, keep the notice (`kronos_vendor` is our precedent) |

## 2 What the repo really is

qlib is a research platform for **cross-sectional stock forecasting on fixed-frequency panels** (many instruments, one value per instrument per bar). It is not an options engine. The package has 57,118 lines of Python in `qlib/` and 50 test files [V `wc`, `find`].

### 2.1 Module map (verified)

| Path | Lines | What it does, from the code | Note |
|---|---|---|---|
| `qlib/data/` (`data.py`, `ops.py`, `cache.py`, `dataset/`, `storage/`, `pit.py`) | 9,039 | Calendar, instrument spans, expression engine (`Ref`, `Mean`, `Std` ...), disk caches, handler and processors, PIT reader | One `.bin` file per (instrument, field): float32, first value is the start index (`storage/file_storage.py:310`) |
| `qlib/backtest/` | 5,660 | `Exchange` (prices, costs, limits), `Account`, `Position`, `SimulatorExecutor`, `NestedExecutor`, orders | `Order` has no price and no status field (`backtest/decision.py:53-75`) |
| `qlib/contrib/strategy/` | 2,048 | `TopkDropoutStrategy`, `WeightStrategyBase`, `EnhancedIndexingStrategy`, TWAP and SBB execution rules, an optimiser | Signal read one step back (`signal_strategy.py:141`) |
| `qlib/contrib/model/` | 12,151 | 35 files: LightGBM, XGBoost, CatBoost, linear, about 25 neural nets | Model zoo. Not relevant at our sample size |
| `qlib/contrib/evaluate.py`, `eva/alpha.py`, `workflow/record_temp.py` | n/a | `risk_analysis`, `calc_ic`, `SigAnaRecord`, `PortAnaRecord` | IC is per date across instruments |
| `qlib/workflow/` (`task/gen.py`, `online/manager.py`, `online/update.py`, `online/strategy.py`) | 5,411 | MLflow-backed recorders, rolling task generator, online manager with `history`, prediction updater | Rolling retrain lives here |
| `qlib/contrib/rolling/`, `qlib/contrib/meta/` | 735 + 826 | Rolling driver (`base.py`), DDG-DA meta-learning for data reweighting | DDG-DA needs `step x hist_step_n` bars of history (`meta/data_selection/dataset.py:389-393`) |
| `qlib/rl/` | 6,206 | Order-execution reinforcement learning on 1-minute ticks | Splits one parent order over a day. No spread, no impact (`rl/order_execution/simulator_simple.py:283-294`) |
| `qlib/model/` | 1,902 | Base classes, ensembles (`RollingEnsemble`), risk models | |

### 2.2 README claims against code

| README claim | Code check | Result |
|---|---|---|
| Point-in-Time database | `data/pit.py`, `LocalPITProvider` (`data/data.py:746-832`) | True, but only quarterly or annual statements. Field names must end `_q` or `_a` (`data.py:781-783`) [V] |
| Nested decision execution | `backtest/executor.py` `NestedExecutor` | True for day, 30-minute, 5-minute stock execution [V] |
| "full ML pipeline ... risk modeling, portfolio optimization, order execution" | `model/riskmodel`, `contrib/strategy/optimizer`, `rl/order_execution` | Present. All are stock-portfolio code [V] |
| Adapting to market dynamics | DDG-DA in `contrib/meta` | Present. It reweights training data. It does not detect crashes. `grep -i` for crash, regime, turbulence, vix, stop-loss, hedge finds no file in `qlib/` [V] |
| Options support | grep for strike, expiry, expiration, spread, greeks: 0 files. `multiplier` appears once, in an unrelated RL config (`rl/contrib/naive_config_parser.py:99`) | **No option concept exists** [V] |
| Project state | `pyproject.toml`: "Development Status :: 3 - Alpha"; core deps `mlflow<3.13`, `redis`, `pymongo`, `cvxpy`, `gym`, `jupyter`; README line 233 says the official data set is "disabled temporarily" | Matches 14 Nov scan [V] |

## 3 Comparison with our code, area by area

Verdict words: "ours better", "equal", "qlib better", or "not comparable". "Q:" paths are at 5435523. "T:" paths are in our tree.

### 3.1 Buy (signal to order, choice, size, price)

| Item | qlib mechanism | Our counterpart | Difference | Verdict |
|---|---|---|---|---|
| Signal lag | `Q:qlib/contrib/strategy/signal_strategy.py:141` reads the signal of step t-1 (`shift=1`; `Q:qlib/backtest/utils.py:129` subtracts the shift from the calendar index). It is a convention. No test or assertion names look-ahead (grep of `Q:tests/` for leak, look-ahead, future: only unrelated hits) [V] | `T:src/tbot/research/backtest.py:161-164` raises `LookAheadError` on an equal timestamp. Orders decided on one snapshot fill only on the next (`backtest.py:182-258`). `T:src/tbot/compute/indicators.py:170` `shift_for_execution` with tests | Ours is enforced. qlib depends on each strategy author | ours better |
| Rank then filter | `only_tradable=False` is the default (`signal_strategy.py:88`). The strategy ranks first and the exchange rejects later | CLAUDE.md "Rank only what you can buy". `cost_gate` runs before ranking | qlib has the defect our rule names | ours better |
| Size | `value = cash * risk_degree / len(buy)` (`signal_strategy.py:265`), `risk_degree` 0.95 (`:31`). The open cost is left out of sizing, by a comment (`:267-269`). The model picks names. Code sets size | Caps, budget, cost gate (CLAUDE.md section 4) | Rule (f) holds for `TopkDropout`. It does **not** hold for `EnhancedIndexingStrategy`, which passes the score to an optimiser as expected return (`signal_strategy.py:509-510`) [V] | equal for TopkDropout |
| Price paid | One field for both sides, or a (buy, sell) pair (`exchange.py:157-162`). Default field is `close` for all regions (`config.py:318-330`). Examples use `deal_price: close` | Ask on the next observation (`backtest.py:127-137`) | qlib has no bid and ask in its model. Ours is pessimistic by rule | ours better |
| What qlib has that we lack | A measured score for a ranking: per-date rank correlation (`Q:qlib/contrib/eva/alpha.py:160-183`) | Nothing. grep of `T:src` for rank IC, spearman: no hit [V] | See R1-6 | qlib better (idea only) |

### 3.2 Sell (exit, hold, turnover)

| Item | qlib mechanism | Our counterpart | Difference | Verdict |
|---|---|---|---|---|
| Exit rule | A stock leaves when it drops out of the top-k: `n_drop` worst by score (`signal_strategy.py:84,201-206`). No stop, no target, no give-back. grep for stop-loss in `qlib/`: 0 files [V] | `ExitLadder` (`T:src/tbot/research/intraday_exit_replay.py:507-547`) drives the live `should_exit` (`T:src/tbot/risk/exits.py:2096`). Stop is measured on `sellable_mark` (`exits.py:3061`), a price the position can be sold at | Exits are where our replays are most developed (LEDGER T03: 13 exits tested, all negative) | ours better |
| Sell price | Sell field of the pair. If it is NaN or at most 1e-8, the code uses `close` (`exchange.py:510-514`) | Bid on the next observation; no price is carried forward (`intraday_exit_replay.py:536-537`) | A zero bid in qlib becomes the last print. That is optimistic for a seller | ours better |
| Stale price while held | If the stock has no price in a step, the held price is kept (`Q:qlib/backtest/account.py:242-245`, `continue`) | "Nothing is ever carried forward" (`intraday_exit_replay.py:536-537`) | qlib values a dead or expired contract at its last price | ours better |

### 3.3 Predict (features, labels, models, scores)

| Item | qlib mechanism | Our counterpart | Difference | Verdict |
|---|---|---|---|---|
| Features | `Alpha158DL`: 9 K-bar, 4 price ratios, 29 rolling operators x windows 5, 10, 20, 30, 60 = 158 (`Q:qlib/contrib/data/loader.py:51-286`). I counted the operators from source: ROC, MA, STD, BETA, RSQR, RESI, MAX, MIN, QTLU, QTLD, RANK, RSV, IMAX, IMIN, IMXD, CORR, CORD, CNTP, CNTN, CNTD, SUMP, SUMN, SUMD, VMA, VSTD, WVMA, VSUMP, VSUMN, VSUMD [V] | 5 live signals (`T:src/tbot/shadow_learning/compute/signal_desk.py:100-106`), `compute/forecast.py` (24 features), HAR-RV in W3 | Same information set: OHLCV only. Our tests on 13 features (AUC 0.511-0.520, LEDGER W3 T-D) and 24 features (accuracy 0.5019 against base 0.5051, `compute/forecast.py` docstring, from X3 F4, not re-read) found nothing | equal (both OHLCV) |
| Label | `Ref($close,-2)/Ref($close,-1)-1` (`Q:qlib/contrib/data/handler.py:90,152`). The docs give the reason: China A-shares can be bought on T+1 and sold on T+2 (`Q:docs/component/data.rst:488`) [V] | W3 outcome is on the fill-side bar; its mutation test kills "a feature reading the fill-side bar" (`prediction-trials-2026-10-16.md` line 106) | The label starts one bar after the signal bar. Our rule says the same. The qlib reason is a settlement rule, not a look-ahead guard | equal |
| Label and fill must match | The label is close-to-close. It matches the backtest only because every example sets `deal_price: close`. Nothing enforces it | Replay P&L uses ask in, bid out | A mismatch in qlib is silent | ours better |
| Score statistic | `calc_ic`: per-date Pearson and Spearman across instruments (`eva/alpha.py:177-183`). `ICIR = mean/std` (`record_temp.py:273,333`). No count, no interval, no floor | `compute_metrics` has Wilson, bootstrap, floor 30 (`T:src/tbot/research/metrics.py:132-200`) | qlib IC needs many instruments per date. With one instrument each date has one row and the correlation is undefined | not comparable |
| Normalisation | Default label processor is `CSZScoreNorm` per date (`Q:qlib/contrib/data/handler.py:36-39`; `processor.py:300-323`). Feature processors that learn statistics fit only on `fit_start_time..fit_end_time` (`processor.py:231-237`) | Not used | With one instrument, `zscore` divides by a NaN standard deviation (`qlib/utils/data.py:35-36`; pandas `std` of one value is NaN). The label would be NaN [reasoned from code, not run] | n/a |

### 3.4 Crash and regime

| Item | qlib | Ours | Verdict |
|---|---|---|---|
| Crash detection | None. grep for crash, regime, turbulence, vix, hedge, circuit: 0 files in `qlib/` [V] | `T:src/tbot/compute/regime.py`, `shock.py`, R-rules (see X1 for the content) | ours better (qlib has nothing) |
| Drift handling | DDG-DA reweights training data by a learned time weight (`Q:qlib/contrib/meta/data_selection/model.py:25-35`). It needs `step x hist_step_n` bars of history (`dataset.py:389-393`: error "history ... not long enough") | None | Not usable: we hold 8 weeks. At `step` 20 and `hist_step_n` 10 it needs 200 bars before the first task [V] |

### 3.5 Option spreads

| Item | qlib | Ours | Verdict |
|---|---|---|---|
| Multi-leg position | Long-only. A sale is clipped to the held amount (`exchange.py:901-909`). `Position._sell_stock` raises if the amount goes below -1e-5 (`position.py:367-374`). Source TODO: "make the trading shortable" (`exchange.py:900`) [V] | `Backtester` is single-leg per symbol: `Signal(occ_symbol, action)` (`backtest.py:59-64`); `OpenPosition` keyed by symbol. Spread arms exist as shadow rows (`vrp_shadow.py`) | **Neither engine models a spread.** Ours has the option facts to add legs. qlib cannot hold a short leg |

### 3.6 Self-learning

| Item | qlib | Ours | Difference | Verdict |
|---|---|---|---|---|
| Retrain cadence | `RollingGen`: expanding or sliding train, fixed test block `step` (default 40), new task per block (`Q:qlib/workflow/task/gen.py:142-203`). `OnlineManager.routine` retrains, switches the online model and records `history[cur_time][strategy]` (`manager.py:178,218`) | W3 harness: monthly HAR refit, yearly ML refit, purge h+1, one-session embargo (`prediction-trials-2026-10-16.md` line 35). **The code is not in the repo** (section 7, S2) | Same pattern. W3 is stricter. qlib is reproducible because it is a package | equal on design |
| Leak guard | `trunc_days` truncates train and valid before the test start. **Default is `None`, which means no purge** (`gen.py:153,293-294`). `contrib/rolling/base.py:198` sets `horizon + 1`. The shipped examples call `RollingGen(step=..., rtype=...)` with no `trunc_days` (`Q:examples/model_rolling/task_manager_rolling.py:52`, `examples/online_srv/rolling_online_management.py:62`) [V] | Purge required in W3 and killed by mutation test | qlib's default leaks | ours better |
| Sample floor | None. `risk_analysis`, `SigAnaRecord`, rolling retrain all run on any n | 30 independent windows (CLAUDE.md section 5; `metrics.py:33`) | | ours better |
| Multiple testing | None. A run reports each model alone and does not count how many were tried | `TrialRegistry` N=86 for the Lab only (`trials.py:144`; I4-8) | Weak in both. Ours counts, qlib does not | ours better |
| Update rule for stored predictions | `PredUpdater` drops the old range and keeps the newest copy (`update.py:282-287`, `keep="last"`) | Versioned journals with `first_seen`; earliest final version used (`flip_shadow.py:340-418`) | qlib overwrites its own history | ours better |
| Model scope | Learns models on hundreds of instruments x years | Learns thresholds on 5-80 trades | Not comparable | not comparable |

### 3.7 Backtesting

| Item | qlib | Ours | Verdict |
|---|---|---|---|
| Missing price | Fallback to `close` when the deal price is None, NaN or at most 1e-8, with a WARNING log (`exchange.py:510-514`) [V] | `Backtester._fill` returns `None` when no two-sided quote exists; the skip is counted (`backtest.py:127-137,198-200`) | ours better |
| Price inside a multi-bar window | Last non-NaN value in the window (`Q:qlib/backtest/high_performance_ds.py:197-202`; pandas path `utils/resam.py:225`, `ffill`) | One observation, no carry | ours better |
| Cost shape | `max(trade_val x ratio, min_cost)` (`exchange.py:948`). One `open_cost`, `close_cost`, `min_cost` per exchange. Defaults 0.0015, 0.0025, 5.0 (`exchange.py:48-51`) | Per-contract OCC, ORF, TAF (sell only), SEC on notional (sell only), commission, venue fee, dated schedules (`T:src/tbot/broker/fees.py:152-160,253-298`) | ours better. See hand-check 4.2 |
| Report | `return` column is gross: `(earning + cost) / last value` (`account.py:283`). Net needs `return - cost` (`record_temp.py:514-518`) | `TradeResult.pnl` is net; `gross_pnl`, `friction`, `fees` beside it (`metrics.py:36-50`) | ours better |
| Expiry | None. A held stock with no data keeps its last price (`account.py:242-245`) | `_settle` books intrinsic value at the expiry moment, zero if no spot was seen (`backtest.py:278-309`) | ours better |
| Source mixing | None | `_ordered` refuses mixed sources (`backtest.py:312-322`) | ours better |
| Metrics | `risk_analysis`: annual scalers 238 (day) and 240x238 (minute) (`evaluate.py:48-56`). No risk-free rate, additive drawdown (`evaluate.py:69`) | `compute_metrics`, Sharpe per trade x sqrt(252), `ddof=0` (`metrics.py:180-181`) | Both have a flaw. See 4.1 and S1 |
| Reproducibility | MLflow recorder per task: config, predictions, report | W3 scratch code is outside the repo (section 7, S2) | qlib better |

### 3.8 Data

| Item | qlib | Ours | Verdict |
|---|---|---|---|
| Store | One float32 `.bin` per (instrument, field), fixed calendar (`storage/file_storage.py:310`). Float32 is exact for integers only up to 16,777,216 (hand-check 4.5) | Parquet option book (6.37M rows), SQLite ledger, JSONL bar journal with `first_seen` and `content_hash` | Different shapes. Ours fits irregular chain snapshots. qlib needs a fixed calendar | ours better for options |
| Point in time | PIT reader for quarterly or annual statements only (`data.py:781-783`). Day-granular. See 4.4 | `lessons_asof` (instants, naive refused: `T:src/tbot/learning/reflection.py:331-356`), `BookQuote.effective_at = ingest_ts - data_age_s` (`option_book_replay.py:492`), bar journal readers (two copies) | Ours is finer in time. qlib has the cleaner record layout | equal |
| Missing values | Rolling operators use `min_periods=1`: a 60-bar feature may use 1 bar (`Q:qlib/data/ops.py:752`; the line that would blank the warm-up is commented out, `:753`) | Indicators return `None` before warm-up (`T:src/tbot/compute/indicators.py:15,77-110`) | ours better |
| Adjusted prices | Yahoo collector multiplies by `adjclose/close` and divides by the first-day close (`scripts/data_collector/yahoo/collector.py:459-471,492-508`). Levels depend on the download date | Raw prints. Split nights flagged `SPLIT_NIGHT` (`T:src/tbot/research/event_study.py:49-51,201`). W3 found the older scan missed two (note section 8) | equal (both need care) |
| Fields we lack | `$vwap`, bid and ask sizes for stocks | No `vwap` in bars (`bars/*.jsonl` fields: o, h, l, c, v). Databento `ohlcv-1m` has none | Alpha158's VWAP0 cannot be built |

## 4 Correctness audit of qlib code we might copy

Five hand-checks. Arithmetic is `python3 -I`, numpy and scipy, on numbers typed from the cited lines. Nothing from the repo was imported.

### 4.1 `risk_analysis` annualisation and drawdown (`Q:qlib/contrib/evaluate.py:48-84`)

| Check | Number | Result |
|---|---|---|
| Daily scaler | `NORM_FREQ_DAY: 238` (`:52`). A US year has 252 sessions. Per-day mean 0.0004, sd 0.01 gives IR 0.6171 with 238 and 0.6350 with 252 | qlib understates IR by 2.8% (ratio 0.9718) |
| Minute scaler | `240 * 238 = 57,120` (`:51`). US: 390 x 252 = 98,280 | IR understated by 23.8% (ratio 0.7624). The 240-minute day is the China session |
| Drawdown | Sum mode is `(cumsum - cummax(cumsum)).min()` (`:69`). Returns [+0.5, -0.1, -0.1, -0.1]: sum mode gives -0.300. Equity 1.5 to 1.0935 gives -0.271 | qlib's figure is in units of start capital. Ours (`metrics.py:67-77`) is a fraction of the peak. Not comparable |
| Risk-free | `IR = mean / std * sqrt(N)` (`:84`) on `return - bench - cost` | It is an information ratio. It is not our Sharpe |
| Our own Sharpe | `metrics.py:180-181`: per-trade mean over `pstdev` times `sqrt(252)`. With stage 1's inputs (n 35, mean -11.66, sd 24.10) it prints -7.68. Real `opening_drive` trips are 35 in 10 sessions, 3.5 a session (X4 F8). If trades are independent the scale is `sqrt(252 x 3.5) = 29.70`, not 15.87. `ddof=0` adds a factor `sqrt(35/34) = 1.0146` | Ours is mis-scaled and biased. Same as research.md note 6 and X4-6 [T4] |

Verdict: do not copy the scalers or the drawdown. Fix our own Sharpe (R1-7).

### 4.2 Cost formula (`Q:qlib/backtest/exchange.py:948`, `trade_cost = max(trade_val * cost_ratio, min_cost)`)

Our buy fee is $0.0575 a contract: OCC 0.025 + ORF 0.0125 + venue 0.02 (`T:src/tbot/broker/fees.py:82,175-181`). Fit a qlib ratio so a $1.42 premium ($142 notional) costs $0.0575. The ratio is 4.049e-4. Then:

| Premium | Notional | qlib cost | Our cost | qlib / ours |
|---|---|---|---|---|
| $0.20 | $20 | $0.0081 | $0.0575 | 0.14 |
| $1.42 | $142 | $0.0575 | $0.0575 | 1.00 |
| $10.00 | $1,000 | $0.4049 | $0.0575 | 7.04 |

Use `min_cost = 0.0575` and ratio 0 instead. The cost is per order, not per contract: 3 lots cost $0.0575 in qlib and $0.1725 in ours (67% low). 10 lots: $0.0575 against $0.575. Sell side needs a per-contract TAF and a per-notional SEC fee on sells only (`fees.py:157-161`). qlib has one `close_cost` ratio and one floor. It cannot hold both shapes. Verdict: the shape is wrong for options in both ways [V code, T4 arithmetic].

### 4.3 IC and rank IC (`Q:qlib/contrib/eva/alpha.py:160-183`)

| Check | Result |
|---|---|
| Definition | Per date, `corr(pred, label)` and Spearman across the instruments of that date. Then `ICIR = mean(ic) / std(ic)` (`record_temp.py:273,333`). No count, no interval, no floor |
| Toy case, 5 names: pred [0.3, 0.1, 0.5, 0.2, 0.9], label [0.2, 0.05, 0.4, -0.1, 0.3] | Pearson 0.696, Spearman 0.800. Fisher standard error `1/sqrt(n-3)` = 0.707 at n=5. A 5-name IC says nothing |
| One instrument | One row per date, so the correlation is undefined (NaN) [reasoned from pandas behaviour, not run]. `calc_ic` is useless for TSLA direction |
| Dependence | `ICIR` treats dates as independent. For a chain, snapshots 60 s apart share one underlying move. The independent unit is the session |

### 4.4 Point-in-time read (`Q:qlib/utils/__init__.py:112-176`, `Q:qlib/data/data.py:798`)

Use the doc's own rows (`Q:docs/advanced/PIT.rst`): period 200704 was published 20080301 at 0.3479 and revised 20080313 to 0.395989.

| Query date | Code path | Value |
|---|---|---|
| 20080312 | Chain stops at the first record with `date > cur_date_int` (`__init__.py:171-172`). Second record 20080313 > 20080312 | 0.3479 |
| 20080313 | `date > cur` is false for 20080313, so the revision counts | 0.395989 |

So the read is **day-inclusive**. `cur_time_int` is built from year, month and day only (`data.py:798`). A revision released after the close on the 13th is visible to a signal at the close of the 13th. Our `lessons_asof` records the same mistake and its fix: "compared `resolved_at.date()` at day granularity" (`T:src/tbot/learning/reflection.py:340-343`). The reader also needs a quarter or year field (`data.py:781-783`). The collector fills a missing publication date with period end + 45 days (quarterly) or + 90 (annual) (`Q:scripts/data_collector/pit/collector.py:230`): an invented date, not `None` [V code; how many rows are affected: NV].

### 4.5 Label alignment and storage precision

| Check | Number | Result |
|---|---|---|
| Label `Ref($close,-2)/Ref($close,-1)-1` | Closes on d, d+1, d+2, d+3: 100, 101, 103, 102. Label at d = 103/101 - 1 = 1.98%. The plain next-bar return is 101/100 - 1 = 1.00% | Signal at d is read at step d+1 (`signal_strategy.py:141`), bought at close(d+1) = 101, sold at close(d+2) = 103. Realised 1.98% equals the label. Correct. It holds only while `deal_price: close`. Set `open` and the label and the fill differ, with no warning |
| Purge length | `horizon` is typed by hand (`contrib/rolling/base.py:97` asserts it cannot be read from the dataset). Truncation is `min(align(tp), test_idx - days)` (`workflow/task/utils.py:228`). The doc says `days` = 3 for this label (`utils.py:217-219`) | The arithmetic is right. The input is not checked against the label |
| float32 bins | 405.37 stored as 405.369995 (error 4.9e-6). 16,777,217 stored as 16,777,216. 123,456,789 stored as 123,456,792 | Price error is harmless. Cumulative volume above 2^24 is not exact (`file_storage.py:310`) |

### 4.6 Verified correct as written (safe to use as a design reference)

- Spearman IC definition (`alpha.py:179`).
- Purge arithmetic in `TimeAdjuster.truncate` (`utils.py:228`) and the overlap mask in meta tasks (`meta/data_selection/dataset.py:375-384`).
- PIT revision chain: latest record with date at or before the query (`utils/__init__.py:164-176`), with the day-granularity caveat.
- Cash accounting on a buy: `cash -= trade_val + cost` (`position.py:350`).

## 5 Enhancement points for us

Prefix R1-. Tiers: T1 our data, T2 primary source, T3 secondary, T4 reasoning. Table 5A says what and why. Table 5B says how, and what guards it.

### 5A What, evidence, why, verdict

| ID | Area | What | Evidence (tier and source) | Why it matters | Verdict |
|---|---|---|---|---|---|
| R1-1 | Data, Backtesting | One as-of reader for recorded journals (bars, settings, calendars). The key is a full-instant `known_at`. Unknown gives `None`. Merge the two bar-journal copies | T1: `flip_shadow.py:340-418` and `entry_arms.py:1745-1772` are near copies [V]. I1-3: no settings history. T2: qlib `pit.py`, `utils/__init__.py:112-176` | Replays must see what was true then. Two copies drift: the defect this repo names. The setting in force is unknown today | DO |
| R1-2 | Backtesting, Predict | Any new label on chain data is the replay's own net P&L from the first fill observation. Never a mid-to-mid return | T2: `docs/component/data.rst:488`, `handler.py:90`. T1: W3 mutation test covers the tape tier only | In qlib, label and fill agree by habit. A new option study could break the same link silently | DO (a rule in the pre-registration template) |
| R1-3 | Backtesting | Rebuild a purged, embargoed walk-forward helper in `src/`. Purge length is a required argument | T1: W3 harness files not found (section 7, S2). T2: `gen.py:153` default `None`; `base.py:97` hand-typed horizon | LEDGER W3 verdicts rest on code nobody can re-run. The final tape year is sealed or marked not clean (LEDGER T01, M3, M5). Forward data is the only clean hold-out | DO if a first caller is named (forward W3 T-A re-run). Else SKIP |
| R1-4 | Self-learning | Rolling refit for costs, fills, volatility: expanding train, monthly test block, purge, a model card per refit, `model_in_force(t)` | T2: `gen.py:142-203`, `manager.py:178,218`. T1: counts in 5C(a) | Gives X4-8 a safe way to serve a refit | STUDY. Volatility now. Costs and fills in about 9 weeks |
| R1-5 | Predict | Pre-registered test: Alpha158 "state" subset (price-only range and volatility) against HAR for the next-60-minute range. Not direction | T2: `loader.py`. T1: W3 T-A (HAR p 0.0008), T-D (AUC 0.511-0.520). LEDGER N4, T08: size is priced | Only size has evidence. Its link to dollars is unmeasured | STUDY, low. Direction use: SKIP |
| R1-6 | Buy, Predict | Cross-sectional rank IC over the chain. Score each affordable contract ex ante. Grade net P&L of the next fill. Unit is the session | T2: qlib IC definition (`alpha.py:177-183`). T4 for the use | Removes the underlying move. It tests contract choice alone | STUDY |
| R1-7 | Backtesting | Session-level P&L series. Sharpe on sessions, `ddof=1`, no per-trade annualisation | T1: `metrics.py:180-181`. T4: 4.1 | Same as X4-6. qlib cross-check shows the unit error | DO (duplicate of X4-6) |
| R1-8 | Backtesting, Data | Adopt qlib as engine or `.bin` store | T2: 5C(c) | Cannot hold a short leg, a multiplier, an expiry or our fee shape | SKIP |
| R1-9 | Self-learning | qlib RL, DDG-DA, TRA, the model zoo | T2: `dataset.py:389-393`; 3.4 | Needs 100s of rolling tasks. We have 8 weeks | SKIP |
| R1-10 | Backtesting | Partial fills from displayed size (`volume_threshold` with quote size) | T4 | One lot is far below displayed size [NV: size null rate not measured] | SKIP |
| R1-11 | Crash, regime | Borrow a crash or regime idea from qlib | T2: grep, 0 files | Nothing exists. Use X1 | SKIP |

### 5B How, guard test, rollback

| ID | Integration design (no code) | Guard test, named after the mistake | Rollback | Rules touched | Prior work | Effort | Risk |
|---|---|---|---|---|---|---|---|
| R1-1 | New `src/tbot/storage/asof.py`, one function `asof_read(rows, known_at, t)`. First callers: the two bar-journal readers. Next: an append-only settings-change row, then `config_asof(t)`. Data: `first_seen`, `final_at`, settings changes | `test_an_asof_read_never_sees_a_row_first_seen_after_the_decision_instant`. `test_a_naive_instant_is_refused`. `test_an_unknown_known_at_is_none_not_a_guessed_date` (the qlib +45 day mistake). `test_both_bar_journal_callers_use_the_one_reader` | Keep old readers until outputs are byte-equal on the 35 recorded sessions. Revert = restore them | Point-in-time. Unknown is None. Aware timestamps | `lessons_asof` (`reflection.py:331`), `BookQuote.effective_at`, I4-13, I1-3 | S, M with settings | Research-only refactor. Check no live module imports it |
| R1-2 | A shared label function in `src/tbot/research/` that reuses the `Backtester` fill rules. One line in every pre-registration: "outcome = net P&L from the first fill observation". Data: option book | `test_a_label_never_starts_on_the_signal_observation`. `test_a_mid_to_mid_label_is_refused` | Offline. Delete the function | Signal on close, fill next. Fees always. Pessimistic fills. Tiers apart | W3 mutants; `ExitLadder` | S | Low |
| R1-3 | New `src/tbot/research/walkforward.py`. Function takes session ids, refit dates, the end time of each label, `purge`, `embargo`. No defaults. Data: tape (to 16 Sep 2025 only) and forward sessions | `test_a_training_row_whose_label_ends_after_the_refit_is_dropped`. `test_a_call_without_purge_is_refused`. `test_the_sealed_year_mask_cannot_be_removed`. Plus W3's six mutants | Delete the module. Nothing imports it before a consumer exists | Point-in-time. Floor 30. Sealed hold-out | W3 design. `replay_tier.py`. `kronos_replay.py` | M | A harness that copies a bug gives false confidence. Mutants guard it |
| R1-4 | Append-only `model_card` file under `~/.trading-bot/` (id, aware `fit_at`, train window, purge, session count, tier, code SHA, config hash, next-window error). `model_in_force(kind, t)`. First consumer: HAR input for the one volatility judgement (X3-4, record-only) | `test_a_replay_at_t_never_uses_a_model_fitted_after_t`. `test_a_refit_on_fewer_than_30_sessions_is_labelled_insufficient` | Record-only. Delete the file | Nothing adapts below 30. Model proposes, code computes. Cost gate never loosened (X4) | X4-8. W3 refits. `calibration.json` | M | Low while record-only |
| R1-5 | Pre-registration in 5C(b). Offline. Data: tape tier T | `test_a_window_longer_than_the_bars_since_the_open_gives_none`. `test_volume_features_are_never_applied_across_tiers` | Offline | Point-in-time. Floor 30. Tiers apart. Trial count K grows | W3 T-A. M1-M6 | M | Adds trials. Expect a null |
| R1-6 | Offline script over the recorded book. Candidate set = contracts that pass the cost gate. Scores fixed before any outcome: friction share, delta-band distance, theta share. One IC per snapshot. Thin with `independent_rows`. Session-block bootstrap. Data: 33 real-time weekdays, 13 dense | `test_an_ic_over_overlapping_snapshots_counts_one_window_not_many`. `test_a_snapshot_with_under_20_contracts_gives_no_ic` | Offline | Rank only what you can buy. Floor 30. Fees always. Next-observation fill | LEDGER T04 (240 cells, none positive). `select_contract` | S-M | Likely null. Each score adds a trial |
| R1-7 | `TradeResult` gains a nullable `session`. `compute_metrics` builds a per-session series. Sharpe is `None` below 30 sessions. No `sqrt(252)` on per-trade numbers | `test_a_per_trade_sharpe_is_not_scaled_as_if_one_trade_a_day` | Revert the commit | Floor 30. Honesty | research.md note 6; X4-6 | S | Changes printed verdict text |

### 5C Answers to the four special questions

**(a) Does rolling retrain fit "learn costs, fills and volatility where data are plentiful"?** The protocol fits. The code and its defaults do not.

| Transfers | Does not transfer |
|---|---|
| Expanding train, fixed test block, one model per block (`gen.py:142-203`). A task file per block. A record of which model was online when (`manager.py:178,218`). Stitched out-of-sample series as the only scored series (`ensemble.py:65-87`). Statistics fitted on the train window only (`processor.py:231-237`) | `trunc_days` defaults to `None`. The examples leave it out. Horizon is typed by hand (`base.py:97`). `PredUpdater` overwrites history (`update.py:282-287`). No floor. No trial count. The unit is date x instrument rows, not sessions |

Data check [V, `sqlite3 -readonly`, 15 Nov]: 158 Webull fills, 155 with `touch_residual`, on 25 distinct dates. Stage 1: book has 33 real-time weekdays, 13 dense, 17 with the middle tier (I4 F6). A refit claim needs 30 train and 30 test sessions: 60. At 17 usable, 43 more dense sessions are needed: about 9 weeks at full uptime (T4). Volatility has the tape (1,753 kept sessions to 16 Sep 2025, W3). The tape final year (to 16 Sep 2026) is sealed or marked not clean (LEDGER T01, M3, M5). Nothing exists after 16 Sep 2026. The 35 recorded Webull sessions are a different volume tier. Use them only as a labelled cross-tier check, as W3 T-E did.

**(b) Which part of Alpha158 is valid for one underlying at our horizons?** I counted 158 features: 9 K-bar, 4 price ratios, 145 rolling (29 operators x 5 windows) [V `loader.py`].

| Part | Valid for us? | Reason |
|---|---|---|
| Cross-sectional processors, rank IC across names | No | One instrument. Undefined (4.3, 3.3) |
| `VWAP0` | No | Our bars and the tape have no vwap |
| Volume group (VMA, VSTD, WVMA, VSUMP, VSUMN, VSUMD) and CORR, CORD: 40 features | Not across tiers | Tape volume is Nasdaq prints, a fraction of consolidated volume (signal-scan results line 173). Training on one tier and applying on another blends tiers |
| 60-bar windows at 09:35 | No | They cross the overnight gap. qlib would fill with 1 to 5 bars (`ops.py:752`). Ours must be `None` |
| Direction use of the other trend groups (SUMx is RSI-like, ROC and MA trend, RANK and RSV stochastic, IMAX Aroon) | Closed | T01 (0 of 11), W3 T-D (13 features, AUC 0.511-0.520), M1-M6 (0 survivors). I did not test the Aroon or regression groups one by one. By formula they are transforms of the same bars [T4] |
| **State group**: KLEN, STD, MAX, MIN, QTLU, QTLD. 26 features (1+5+5+5+5+5), price-only | Yes, as regressors for size | Size is the only forecastable target (W3 T-A) |

Pre-registered test for the state group (R1-5). Nothing is run until the text is hashed.

| Item | Setting |
|---|---|
| Question | Do the state features add to HAR for the next-60-minute log range? |
| Data | Tape tier T, 2018-09-04 to 2025-09-16. Final year stays sealed (LEDGER T01) |
| Decision clocks | The five hourly clocks of W3 T-D. Windows 5, 10, 20, 30, 60 minutes. A window with too few bars since the open is `None` |
| Label | Log of (high - low) over the 60 bars that start at the bar after the clock bar (next-bar rule) |
| Baseline | W3's HAR plus an intraday factor, and a constant |
| Model | Ridge, one fixed 4-cell grid. Refit monthly. Purge 61 bars, one-session embargo |
| Statistic | QLIKE difference. Stationary bootstrap by session. Holm over 2 comparisons. Add 2 to program K |
| Unit and floor | Session. About 1,170 evaluation sessions. Floor 30 holds |
| Stop rule | No Holm pass: close the family. A pass opens only the question of dollars (X3 PR-C). It is not a trade rule |
| Expected result | A null. Options already price size (realised over implied 0.29-0.31 across terciles, X3 F5) |

**(c) Can qlib's backtest handle option facts? Proof from code.**

| Option fact | qlib code | Result |
|---|---|---|
| Multiplier 100 | No field. Position value is `amount x price` (`position.py:414`). Orders hold stock id, amount, direction and times, no price (`decision.py:53-62`) | Only by scaling the price field by 100 outside qlib |
| Expiry | grep for expir*, strike: 0 files. A held name with no data keeps its last price (`account.py:242-245`) | Not handled. An expired option stays on the books at its last price |
| Per-contract fees | `max(trade_val x ratio, min_cost)` (`exchange.py:948`) | Wrong shape, 4.2 |
| Bid and ask | A (buy, sell) field pair is allowed (`exchange.py:161-162`). A price at most 1e-8 is replaced by `close` (`:510-514`). Marks use `close` (`account.py:244`) | Works only if every bid is above zero. A zero bid becomes the last print |
| Short leg, spreads | Sale clipped to held amount (`exchange.py:901-909`). Negative amount raises (`position.py:367-374`) | **Impossible** |
| Irregular snapshots | Fixed calendar per frequency. One `.bin` per field | Needs a resample. The 60 s cadence is not exact |
| Assignment, exercise, margin | None | Not handled |

Answer: no for spreads, expiry and fees. For a single long leg it works only with outside fixes for all of the above. Our `Backtester` already does the single-leg facts. Neither engine does spreads (3.5).

**(d) The point-in-time database: what do we copy for "as of" reads?**

| Copy | Fix before copying | Do not copy |
|---|---|---|
| Row layout: known time, valid period, value, link to the next revision (`PIT.rst`). Read = last row known at or before t (`utils/__init__.py:164-176`). Refuse a bare read: a plain query raises unless wrapped in `P()` (`data.py:751-754`). Refuse future references (`pit.py:35`, `data.py:756`). Universe as (start, end) spans (`data.py:693-714`) | Day resolution to a full aware instant. Unknown time to `None`, not period + 45 days. Keep old versions: no overwrite (`update.py:282-287`) | Quarter-or-year only periods. The date-only file format. The file scan per call; "not multi-threading-safe" (`data.py:748`) |

Our journals already hold more than the qlib layout: a provisional versus final flag (`final_at`), tz-aware stamps, and the earliest final version (`flip_shadow.py:340-418`). The gap is reuse (R1-1) and settings history (I1-3).

## 6 Gaps and defects in the repo that we must avoid

All [V] from source at 5435523. "Status for us" says whether our code already avoids it.

| # | Defect | Where | Effect | Status for us |
|---|---|---|---|---|
| D1 | Missing, NaN or near-zero deal price becomes `close`, with a WARNING | `exchange.py:510-514` | A zero bid sells at the last print. Optimistic | Avoided (`backtest.py:127-137`) |
| D2 | Held name with no price keeps its last price. Window price = last non-NaN value | `account.py:242-245`; `high_performance_ds.py:197-202` | Dead or expired contract stays valued | Avoided |
| D3 | Rolling operators use `min_periods=1`. The blanking line is commented out | `ops.py:752-753` | A 60-bar feature can use 1 bar. Unknown looks known | Avoided (`indicators.py:15`) |
| D4 | `Ref(x, 0)` returns the first row of the loaded range. `Ref(x, -n)` returns the future. `DayLast` copies the day's last value to every bar | `ops.py:805-806,789`; `contrib/ops/high_freq.py:102-120` | Causality is by convention only. The intraday handler stays safe by wrapping `DayLast` in `Ref(..., 243)` (`highfreq_handler.py:51`) | Rule to copy: normalise by a constant fixed before the session |
| D5 | `trunc_days` defaults to `None` (no purge). Examples omit it. Horizon is typed by hand | `gen.py:153`; `examples/model_rolling/task_manager_rolling.py:52`; `base.py:97` | Training labels can reach into the test block | Make `purge` required (R1-3) |
| D6 | `Fillna` default 0. `ProcessInf` uses a per-date cross-sectional mean. `CSZScoreNorm` is per date | `processor.py:182,161-175,300-323` | Unknown becomes zero. With one instrument the label is NaN [reasoned] | Do not use |
| D7 | PIT is day-inclusive, quarter or year only, imputes a missing publication date (+45 or +90 days), not thread-safe | `data.py:748,781-783,798`; `collector.py:230` | Same-day leak. Invented date | Fix in R1-1 |
| D8 | `risk_analysis` year of 238 days. Minute scaler 240 x 238. Additive drawdown. No floor | `evaluate.py:48-84` | IR 3% to 24% low for US data. No sample gate | Do not copy |
| D9 | `return` is gross. Net needs `return - cost` | `account.py:283`; `record_temp.py:514-518` | A reader of `return` alone sees an untaxed number | Ours reports net first |
| D10 | Price limit uses the traded bar's own `$change`. Weights become amounts at the trade-date price. Author notes "some future information is used" | `exchange.py:289-291,620`; `order_generator.py:69` | A filter conditioned on the bar being traded | Rule: no eligibility test on the fill bar |
| D11 | `only_tradable=False` default | `signal_strategy.py:88` | Rank first, filter later | Avoided |
| D12 | Prediction updater drops old rows and keeps the newest. A FIXME warns that signals can be "contaminated by the offline models" | `update.py:282-287`; `manager.py:379` | History is rewritten | Our journals keep versions |
| D13 | Yahoo prices use today's `adjclose/close` and the first-day close; zero-volume rows become NaN | `yahoo/collector.py:408,459-471,492-508` | Absolute levels depend on download date | We use raw prints |
| D15 | `Order` has no price and no status. A rejected order shows as `deal_amount = 0` | `decision.py:74-75` | Rejections are hard to audit | Ours logs skips (`backtest.py:96-97`) |
| D16 | No test named after look-ahead. 50 `test_*.py` files | grep of `tests/` [V] | The one-step lag is not guarded | Ours has named tests |

## 7 Side findings about OUR code

| # | Finding | File:line | Note |
|---|---|---|---|
| S1 | Sharpe is per trade x `sqrt(252)` with `pstdev`. Wrong unit and biased | `src/tbot/research/metrics.py:180-181` | 4.1. Same as research.md note 6 and X4-6. I re-checked the code and the arithmetic |
| S2 | **The W3 walk-forward harness cannot be found.** The note says its scratch is `.../bac5f3c9-.../scratchpad/predict_trials/` (`harlib.py`, `mllib.py`, `ptcommon.py`, `mutcheck.py`, `verify_independent.py`). `ls` of that path: "No such file or directory". `find` for `harlib.py`, `ptcommon.py`, `mutcheck.py` under `/private/tmp/claude-501` (depth 6) and `~/Documents/GitHub` (depth 8): no hit. `grep -i purge` and `embargo` in `src/` and `tests/`: no walk-forward code (hits are settings purges). `docs/audit/` is git-ignored (`.gitignore:71`, checked with `git check-ignore`) | `docs/audit/research/prediction-trials-2026-10-16.md:3,182` | Several LEDGER W3 verdicts cannot be re-run. The note may have a copy on another disk [NV] |
| S3 | Two bar-journal readers are near copies | `flip_shadow.py:340-418`, `entry_arms.py:1745-1772` | The "two-copies defect" the repo names. R1-1 |
| S4 | Two `holm_adjust` copies differ on `None`. One returns `None`; one returns 1.0 | `research/event_study.py:684-700`, `shadow_learning/research/flip_shadow.py:1081-1093` | Both conservative. Merge, and decide one rule for "test not run" |
| S5 | An unknown P&L counts as 0.0 in the eligibility average | `learning/tier_promotion.py:440` (`pnl_dollars if ... is not None else 0.0`) | Breaks "unknown is None". Graded rows are WIN or LOSS, so impact may be nil [NV: not measured] |
| S6 | `Backtester.run` has no caller outside its test (own docstring) | `research/backtest.py:21-36` | Known. The engine has the right option facts. It is single-leg |
| S7 | Stage-1 claims I re-checked and found right: `calibration.py:1005-1007` third-step rule; `tier_promotion.py:438` counts rows; `app.py:6478` break-even 0.70; 163 fills, 158 Webull; 13,908 `chain_summary` rows; `docs/audit/` ignored | as cited | Not re-checked: stage-1 Monte Carlo and window counts |

## 8 Does the evidence agree with the 14 Nov first-scan verdict?

The scan said: SKIP as a dependency; BORROW one idea, a rank-IC check and a signal-lag check for `metrics.py`.

| Point | My finding |
|---|---|
| SKIP as dependency | **Agree, with stronger proof.** Long-only `Position`, no multiplier, no expiry, ratio-plus-floor fees, stale marks, close fallback (5C(c)). I add: no short leg, so no spread |
| Borrow rank IC | **Disagree as stated.** `calc_ic` is per date across names (`alpha.py:177-183`). With one instrument it is undefined. The scan had not read `score_ic.py`. I read it: same per-date correlation, plot only. Rank IC helps only on a cross-section, and we have one: the chain (R1-6, STUDY) |
| Borrow a signal-lag check | **Disagree.** qlib has a convention (`shift=1`) and no check or test. Our `LookAheadError` (`backtest.py:161-164`) and `shift_for_execution` already enforce more. Nothing to borrow |
| "Replaces a missing price with the close" | Right. Add: also NaN and at most 1e-8, and it logs a WARNING. Not silent, but still imputed |
| "Fills at the current bar's close, not next bar's open" | Right as a default. The "current bar" is the bar after the signal bar. Rule (b) is met by convention at bar level. It is not enforced |
| "Model scores feed sizing" | Wrong for `TopkDropout` (equal weight). True for `EnhancedIndexingStrategy` (`signal_strategy.py:509-510`) |
| "PIT covers fundamentals only" | Right. Quarter or year only (`data.py:781-783`) |
| "No sample floor" | Right |
| Not verified then | Now read: `score_ic.py`; contents of the PIT reader; Alpha158 count (158 confirmed) |
| Missed by the scan, now found | Purge default `None`; `min_periods=1`; day-inclusive PIT with imputed dates; gross `return`; 238-day year; float32 bins; no look-ahead tests |
| Open from the scan | pandas 3 support and `pip install` on 3.12: [NV]. I did not install, by rule |

What is worth borrowing, in my judgement: the label convention as a rule (R1-2), the as-of read design with three fixes (R1-1), the purge-required lesson (R1-3), the refit-registry idea (R1-4), and the cross-sectional IC on the chain (R1-6). None needs qlib code.

## 9 NOT VERIFIED

| Item | Why open |
|---|---|
| Runtime behaviour of any qlib path | I did not run or import it, by rule. The NaN label under `CSZScoreNorm` for one instrument is reasoned from `zscore` and pandas `std` |
| `pip install pyqlib` on Python 3.12, pandas 3 support | Not installed, by rule. 14 Nov scan also left it open |
| qlib cache invalidation (`data/cache.py`), RL training, model files beyond `gbdt.py` and `linear.py` | Not read |
| Whether Webull 1-minute bars carry consolidated or Nasdaq-only volume | Only the tape's Nasdaq-only volume is documented. I did not measure Webull bars |
| How many PIT rows use the +45 and +90 day fill | Code shows the rule. Data not downloaded |
| Stage-1 Monte Carlo, window counts (24, 33, 5), 33 versus 34 OPRA sessions | Not re-derived |
| Whether the W3 harness exists on another disk | Searched two trees only |
| Whether `tier_promotion.py:440` ever sees a None P&L on a graded row | Not queried |
| Size null rate of `bid_size` and `ask_size` in the book | Not queried (parquet needs more than `python -I` arithmetic) |
| Release v0.9.8 restricted-unpickler claim | I saw `validate_trusted` and `restricted_pickle_load` exist (`utils/pickle_utils.py:17,202`). I did not test the behaviour |

## 10 Sources

Outside, fetched 15 Nov 2026 with the header `Mozilla/5.0 (compatible; research-check)`. No name, email or account id was sent:
- https://api.github.com/repos/microsoft/qlib (size, licence, branch, stars).
- https://github.com/microsoft/qlib, one shallow clone at `54355232463878d2eebb91fe0ee5fa7fa1f5976c`, kept in `.../scratchpad/er/repos/qlib` (read with Read and Grep only; nothing run).

qlib files cited: every `Q:` path in the tables above, plus `docs/component/data.rst`, `docs/advanced/PIT.rst`, `examples/{model_rolling,online_srv,nested_decision_execution}`, `pyproject.toml`, `README.md`. All at 5435523.

Our repo (prefix `/Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git/`, quote the path): `CLAUDE.md` sections 1-8 and Working practice; `docs/audit/research/LEDGER-what-has-been-tried.md`; `docs/research/research.md`; `docs/audit/research/{prediction-trials,signal-scan-results}-2026-10-16.md`; every `T:` path above. Data, read-only: `~/.trading-bot/tbot.sqlite3` (`fill`, `chain_summary`), `~/.trading-bot/bars/webull-2026-09-28.jsonl` (head). Stage-1 reports: I4, X3, X4 in full; I1 by grep.
