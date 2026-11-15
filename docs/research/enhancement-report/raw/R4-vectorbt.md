# R4 report: polakowo/vectorbt (open-source edition) against our backtest and validation code

Date of work: Sunday 15 Nov 2026 (markets closed). Agent R4. Report only. No profit is promised.
Tags: [V] verified (file:line at the stated SHA, URL and date, or query and result). [NV] not verified. Tiers: T1 measured in our own data or code. T2 primary source. T3 secondary source. T4 reasoning or own arithmetic.
Short names. VBT = polakowo/vectorbt at commit 9ac1b697166b00911def494cf95937274218aa54. OUR = our repo (HEAD da48a282 plus the uncommitted working tree).

## 1 Scope, method, commit SHA read, clone size

| Item | Fact |
|---|---|
| Repo | https://github.com/polakowo/vectorbt. The operator typed "polakowa/vectordb"; both typed names return 404 (research.md, 14 Nov). I read the real project. |
| Commit read | 9ac1b697166b00911def494cf95937274218aa54, dated 2026-11-11T18:29:20+01:00, "chore(release): consolidate tests and include shared test helpers". Version 1.2.1 (`vectorbt/_version.py:4`) [V]. |
| Size and clone | GitHub API size 760,289 KB (about 742 MiB), read 2026-11-15, unauthenticated [V]. Over 400 MB, so I used `--depth 1 --filter=blob:limit=2m --sparse` and checked out `vectorbt/` only (`docs/` holds files of 5 to 13 MB; my first try with `docs` and `tests` was stopped). On disk: 112 MB with `.git` (du). |
| Source read | 95 Python files, about 63,000 lines (wc). Whole or in the named parts: `_settings.py`, `_engine.py`, `portfolio/` (`nb.py`, `base.py`, `enums.py`, `trades.py`), `returns/`, `generic/` (`splitters.py`, `ranges.py`, parts of `nb.py` and `accessors.py`), `indicators/`, `labels/`, `signals/accessors.py` (shift), `pyproject.toml`, `LICENSE.md`, `README.md`. Two raw files at the same SHA: the CI workflow and `tests/test_returns.py`. |
| Web | GitHub API and PyPI JSON for numba, llvmlite, vectorbt, vectorbt-rust, all 2026-11-15, neutral User-Agent [V]. One secondary page (cited by VBT for the deflated Sharpe) returned a bot challenge. I did not bypass it. |
| Safety | I installed, imported, built and ran nothing from VBT. `python3 -I` ran plain arithmetic only. |
| Our side | CLAUDE.md (all). LEDGER lines 1-86, rows M3 and W2, and a keyword scan of lines 87-231. research.md (VBT section and summary). Stage-1 I4, X4, X2, I2 in full; I3 lines 1-260; X3 and I1 by grep. Our `trials.py`, `metrics.py`, `backtest.py`, `replay_tier.py`, `ExitLadder`, `compute/indicators.py`, the Lab's N, the app wiring, and `~/.trading-bot/trials.json` (read only). |

## 2 What the repo really is

VBT is a numba-compiled toolkit that runs many strategy variants at once on price series. Its axes are time by column. A column is an asset or a parameter set. The engine fills one order per column per bar and models cash, position, fees, slippage and stops. It has no market calendar, option, spread, contract or expiry. The README calls it the "open-source community edition" of a paid product, VectorBT PRO. The code points to PRO for the features we would need most: contract multipliers (`portfolio/base.py:67`, `README.md:213-215`), purged and embargoed cross-validation (`generic/splitters.py:8-12`), MAE, MFE and edge ratio (`portfolio/trades.py:21-24`) and safe multi-timeframe alignment (`generic/accessors.py:652-655`) [V].

### 2.1 Module map (verified against the code)

| Path | Role | Note |
|---|---|---|
| `_settings.py` (697 lines), `_engine.py` (370) | All defaults; numba or Rust per call (`engine="auto"`, `_settings.py:116`) | The defaults are the trap (section 6). |
| `portfolio/nb.py` (7,035) | Kernels: `buy_nb`, `sell_nb`, `execute_order_nb`, `simulate_from_orders_nb`, `simulate_from_signal_func_nb`, `simulate_nb`, trade builders | The core. |
| `portfolio/base.py` (5,785), `trades.py`, `orders.py`, `logs.py` | `Portfolio.from_orders`, `from_signals`, `from_holding`, `from_random_signals`, `from_order_func`; order, trade and log records; win rate, profit factor, expectancy, SQN | No MAE or MFE. |
| `returns/` (1,567 + 874) | Sharpe, Sortino, Calmar, Omega, drawdown, deflated Sharpe | Annualised by `year_freq / freq`. |
| `generic/splitters.py` (275), `ranges.py`, `drawdowns.py` | Range, rolling and expanding splitters; range and drawdown records | No purge, no embargo. |
| `indicators/` (3,970 + 819) | `IndicatorFactory` and 8 indicators: MA, MSTD, BBANDS, RSI, STOCH, MACD, ATR, OBV | Non-standard defaults. |
| `labels/` (184 + 338), `signals/` | Nine look-ahead label generators; signal helpers and random generators | Hindsight by design; `fshift` is positional. |
| `data/`, `messaging/` | Downloaders (`YFData`, `BinanceData`, `CCXTData`, `AlpacaData`, `GBMData`); Telegram helper | Not for us (robots and terms rule). |

Absent from all 95 files: options, strikes, expiries, Greeks, exchange calendar, regime or volatility models (grep, section 3) [V].

### 2.2 README and docstring claims against the code

| Claim | Code finding |
|---|---|
| "Run thousands of trading ideas before others finish one" (repo description) | True for speed. Nothing counts the ideas. The README sweep (`README.md:238-262`) draws a heat map of 10,000 window pairs. Its call is `from_signals(price, entries, exits, size=np.inf, fees=0.001, freq="1D")`: no shift, no slippage, same-bar close fill, all-in size [V]. |
| `portfolio/base.py:194`: the order-function mode is "event-driven ... less risk of exposure to the look-ahead bias" | Only for `from_order_func`. The callback still gets the whole `close` array, and I found no bound check (`try_order_nb` indexes it by row, `nb.py:1155-1161`) [V code; T4 on the absent guard]. |
| `base.py:2312-2315`: "shift your signals by one tick forward" | A hint. The default fills the same bar at the close (`nb.py:2591-2593`). |
| `enums.py:322-325`: execute ordinary signals at the close when stops are used, "Otherwise, you're looking into the future" | Their own note says a next-open fill plus stops is look-ahead. This limits our settings (3.9a). |
| Python 3.11 to 3.14 | CI covers 3.11 to 3.14 on 3 systems, but the test workflow (`tests.yml`, the only one I read) triggers only on pull requests and manual dispatch. Last result [NV]. |
| Licence: Apache 2.0 with Commons Clause | "Sell" covers hosting or consulting for a product whose value comes substantially from the Software. Private paper research is outside it; a sold bot service is not (not legal advice). The `vectorbt-rust` wheel has the same licence on PyPI ("Apache-2.0 WITH Commons-Clause-1.0") [V], which closes the 14 Nov "licence unchecked" item. |

## 3 Comparison with our code, area by area

"Better", "equal" and "worse" mean for our job: a TSLA single-leg options bot on a paper account with 30-observation floors. VBT is a general tool. Evidence tier for every row is T1 (code read) unless marked.

| Area | Their mechanism (path:line) | Our counterpart | Difference | Verdict |
|---|---|---|---|---|
| 3.1 Buy | A boolean `entries` array plus a price array. `signals_to_size_nb` (`nb.py:1780-1870`), `buy_nb` cash arithmetic (`nb.py:94-233`). No contract pick, no cost gate. | `select_contract` (`compute/contract_selection.py:752-913`, per I2); 21 rules (`risk/rules.py`); `Backtester._fill` (`backtest.py:127-137`) | VBT assumes the asset is known. Our hard part is the pick: one of about 5,000. Defaults give all-cash, fractional size (`_settings.py:386, 394`). | Worse |
| 3.2 Sell | `sl_stop`, `tp_stop`, `sl_trail` and two adjust callbacks (`nb.py:2626-2648`). Stops use bar open, low and high; a gap fills at the open (`get_stop_price_nb`, `nb.py:1883-1911`). Default fill "StopLimit": the stop price, no slippage (`_settings.py:404`; `nb.py:1648-1649`). | 14-rung `should_exit` (`risk/exits.py`, I3 F1) driven by `ExitLadder.observe` (`intraday_exit_replay.py:558`). The stop reads the sellable bid. | Four VBT facts hurt a pessimistic replay. (1) A stop is first tested on the bar after entry (`nb.py:2620`; `enums.py:320`). (2) The stop reference is the close of the entry bar, not the fill (`_settings.py:403`; `nb.py:2918-2926`). (3) The default stop fill has no cost. (4) A firing stop cancels the signal on that bar, so a next-open fill plus stops is look-ahead by their own note (`enums.py:322-325`). `ExitLadder` decides on one observation, fills on the next, and never manages a lot on its own fill observation. | Worse |
| 3.3 Predict | 8 indicators (`indicators/basic.py`), `IndicatorFactory`, 9 look-ahead label generators (`labels/`). No model. | `compute/indicators.py:77-167` (Wilder RSI, EMA MACD, warm-up None); HAR, Kronos, Jev, signal readings (I2 F11) | VBT's RSI and MACD defaults are different rules (4.1, checks 3 and 4). `LEXLB` forces a last extremum at the final bar (`labels/nb.py:160-163`). Two copies of each indicator would drift. | Worse |
| 3.4 Crash and regime | None. A grep of all 95 files for regime, GARCH, HMM, volatility forecast, turbulence, crash, VIX and implied vol returns nothing [V]. | Shock detector (record only), capability ladder, kill switch (I3 F24, F26) | The only crash-relevant VBT facts are negative: stops fill at the stop price, and a gap is priced at the open only if an open array is supplied. | No counterpart |
| 3.5 Option spreads | Columns can share cash (`cash_sharing`) and run in a call sequence. Nothing links two legs: no net price, no atomic fill. Docstring: "If one order is rejected, it still may execute next orders and possibly leave them without required funds" (`base.py:1778-1779`). | Simulator prices multi-leg intents with a signed net and per-leg partials (`simulator.py:45-75, 278-348`, per X2 F9, not re-opened). The broker adapter refuses multi-leg orders (X2 F5). | VBT cannot model a vertical or a condor as one trade. | Worse |
| 3.6 Self-learning | No loop. `deflated_sharpe_ratio` (`returns/accessors.py:665-698`); `from_random_signals` (`base.py:3198-3306`); cross-validation is PRO (`README.md:267-272`). | `TrialRegistry`, `deflated_sharpe`, `minimum_backtest_length` (`trials.py:55-293`), readiness, `replay_tier`, the tuner | The DSR formula is equal (4.1, check 2). VBT counts the columns of the object you call it on. Ours counts every configuration ever recorded and never resets. VBT has a null generator that we lack as a function. | Ours better on counting, worse on tooling (R4-2, R4-3) |

### 3.7 Backtesting

| Question | VBT | OUR (`research/backtest.py`, `ExitLadder`, `replay_tier.py`) | Better? |
|---|---|---|---|
| Unit of work | Array of bars per column; vector kernels | One snapshot or one minute at a time, in order (`backtest.py:157-165`) | Different. See 3.9d. |
| Fill price | An input array. Default: close of the same bar (`nb.py:2591-2593`). `-inf` means this bar's open or the previous close (`nb.py:2594-2601`). | Derived from the quote: buy at the ask, sell at the bid, on the next snapshot (`backtest.py:182-255`, `_fill`) | Ours |
| Next-bar rule | A hint only (`base.py:2312-2315`) | Structural: `LookAheadError` on out-of-order data; `<=` check so two snapshots at one instant cannot fill each other (`backtest.py:159-165`) | Ours |
| Fees | Defaults 0 (`_settings.py:388-389`). One fraction of value plus one fixed amount per order (`nb.py:170-171, 333`). | `round_trip_fees` per contract schedule (`backtest.py:240-243`) | Ours |
| Slippage | One fraction of price per order, array allowed (`nb.py:112, 255`). Default 0. | Half the quoted spread each side, with a stress multiplier (`backtest.py:127-137`) | Ours |
| Size | Fractional by default; `np.inf` means all cash | One contract; cap and cash checks (`backtest.py:203-212`) | Ours |
| Expiry | None. A position past expiry has no price (NaN). A close order with a NaN price is ignored (`nb.py:402-403`). The final equity forward-fills and back-fills the last close (`base.py:4199-4202`). | `_settle`: intrinsic value at the expiration moment, or zero if no spot was seen (`backtest.py:278-309`) | Ours |
| Open positions at the end | Counted as open trades; the docs warn that results mix open and closed (`trades.py:15-17`) | Counted, and the result is marked INSUFFICIENT (`backtest.py:263-275`) | Ours |
| Mixed data sources | No concept | Refused (`backtest.py:312-322`) | Ours |
| Speed | Very high. Thousands of columns | One strategy at a time | VBT, but speed is not our limit (3.9d) |
| Stats | Sharpe, Sortino, Calmar, Omega, drawdown, SQN | `compute_metrics` with a 30 floor, Wilson and bootstrap intervals (`metrics.py:132-200`) | Ours on honesty, VBT on breadth |

### 3.8 Data

| Their mechanism | Our counterpart | Difference | Verdict |
|---|---|---|---|
| Pandas arrays close, open, high, low. Frequency from the index or an argument (`array_wrapper.py:437-451`). Naive datetimes get the local zone (`_settings.py:143`; `utils/datetime_.py:129`). NaN allowed. No provenance. | Provenance letters R, Q, T, M on every `TradeResult`; the weakest tier wins (`metrics.py:45, 149-150`). Mixed sources refused (`backtest.py:312-322`). Tiers O and W apart (I4 F6). | VBT has no place for where a price came from. Our rule 1 calls a naive timestamp an error. We could feed it 1,730,015 one-minute Nasdaq-print rows over 2,019 dates (I4 F6) and 35 recorded sessions. No option data fits its arrays (3.9c). | Worse |

### 3.9 Answers to the four special questions

#### (a) Could VBT run only as an offline screen for the pre-registered underlying studies?

Short answer: it could run, with about 15 settings set by hand. It would add almost nothing. Reasons come first.

1. Of the six studies X3 names, VBT fits one. PR-A audits 71 live windows. PR-B and PR-D need option returns. PR-C is a variance forecast comparison. PR-F is a rank correlation of option-implied predictors. Only PR-E is a signal-plus-hold study on the 8-year tape [V, X3 lines 168-173].
2. PR-E has 3 hold times. VBT's strength is thousands of columns. Three columns do not need it.
3. `research/replay_tier.py` already does this job and is stricter than VBT. It hashes the registered hypothesis, counts K in an append-only log, refuses to run an unregistered hypothesis, takes one observation per session, fills at the next open, uses closes only for price-watching exits, applies Holm, keeps a hold-out, and returns INSUFFICIENT below 30 windows over 15 sessions (`replay_tier.py:1-110`) [V]. VBT has none of that.
4. VBT lists 18 required packages (`pyproject.toml` dependencies: numpy, pandas, scipy, matplotlib, plotly, nbformat, ipywidgets, anywidget, numba, dill, tqdm, dateparser, imageio, scikit-learn, schedule, requests, pytz, mypy_extensions), and numba brings llvmlite [V]. This is heavier than the 14 Nov note said.

If we ran it anyway, these are the exact settings. Each line says which default it replaces.

| Setting | Value | Replaces this default | Source |
|---|---|---|---|
| `close` | Timezone-aware Eastern minute bars. Regular session only. NaN where no print. No fill. | n/a | rule 1, rule 2 |
| `entries`, `exits` | Boolean arrays computed from bars up to t, then shifted one bar inside each session. No entry on the last bar of a session. | Shift is a hint only. `fshift` is positional and crosses sessions. | `base.py:2312-2315`; `signals/accessors.py:252` |
| `price` | The open array of the fill bar, passed explicitly. | `np.inf` = same-bar close | `nb.py:2591-2593`; `base.py` (`price = np.inf` default in `from_signals`) |
| `open`, `high`, `low` | Real OHLC, only if stops are registered. | NaN becomes close | `base.py:2217-2228` |
| `fees` and `slippage` | Split the registered round-trip cost, per side, so that fees plus slippage equals half the cost each side. | 0 and 0 | `_settings.py:388,390` |
| `fixed_fees` | The per-order fixed cost, if the study has one. | 0 | `_settings.py:389` |
| `size`, `size_type` | Explicit fixed size. | `np.inf` = all cash | `_settings.py:386-387` |
| `size_granularity` | 1 | NaN = fractional | `_settings.py:394` |
| `allow_partial` | False | True | `_settings.py:396`; `nb.py:209-210` |
| `init_cash` | Explicit | 100 | `_settings.py:385` |
| `accumulate` | False (keep) | n/a | `_settings.py:399` |
| `sl_stop`, `tp_stop` | NaN. If a study registers a stop: use close fills on the shifted signal, `stop_exit_price="stopmarket"`, `stop_entry_price="fillprice"`. | `stoplimit` with zero slippage; reference = bar close | `_settings.py:403-404`; `nb.py:1638-1652, 2918-2926`; `enums.py:317-325` |
| `ffill_val_price` | False | True | `_settings.py:419` |
| `fillna_close` (constructor keyword) | False | True: `close.ffill().bfill()` | `_settings.py:429`; `base.py:4199-4202` |
| `freq` | Explicit | Inferred or error | `array_wrapper.py:437-451`; `returns/accessors.py:279-289` |
| `engine` | `"numba"` | `"auto"` may pick Rust if installed | `_settings.py:116`; `_engine.py` `resolve_engine` |
| `seed`, `log` | Fixed seed. `log=True`. | None, False | `_settings.py` |
| What to read out | Order and trade records only. Then use OUR `compute_metrics`. Do not read `pf.stats()` Sharpe, Sortino or Calmar. | n/a | section 4 |

Compatibility facts I can verify [V unless marked]:

| Fact | Value |
|---|---|
| VBT 1.2.1 pins | `requires-python >=3.11,<3.15`; `numpy>=2.4.6`; `pandas>=3.0.3,<4.0`; `numba>=0.66` (`pyproject.toml`) |
| Our lock (`uv.lock`) | numpy 2.5.3 (line 1235), pandas 3.0.6 (line 1475), scipy 1.18.1 (line 2010). Python floor 3.12 (`pyproject.toml:5`). |
| numba in our lock | Absent. A grep for `numba` and `llvmlite` in `uv.lock` found no package entry. |
| Newest numba (PyPI, 2026-11-15) | 0.68.1 (uploaded 2026-10-27). It requires `numpy<2.6,>=1.22` and `llvmlite<0.51,>=0.50.0dev0`. numpy 2.5.3 satisfies this. |
| Consequence for our lock | A universal lock resolves all extras together. A numba extra would cap numpy below 2.6 for the whole project [T4: reasoning about uv behaviour, not run]. Keep VBT out of `pyproject.toml` and `uv.lock`. Use a separate virtual environment. |
| Actual run on Python 3.12, numpy 2.5.3, pandas 3.0.6 | [NV]. Only package metadata says it should work. VBT's CI includes 3.12 but triggers on pull requests only. |
| Rust wheel | `vectorbt-rust` 1.2.1 on PyPI, requires numpy>=2.4.6, licence Apache-2.0 WITH Commons-Clause-1.0 [V]. Not installed by default. Results between engines [NV]. Pin `engine="numba"`. |

Verdict on (a): possible, with the settings above, in a separate environment. Value: near zero, except as an independent check (R4-6).

#### (b) What would a correct parameter-sweep protocol look like with our trial counter?

Principle: a cheap sweep is dangerous because the number of cells is large and nobody counts them. The fix is to count first, judge the best cell against the best of many nulls, and confirm once on sealed data. This is the M3 recipe (LEDGER row M3: 1,152 cells, one-session purge, CSCV PBO, reality check, planted-edge and planted-null canaries, an independent re-implementation). It worked as a method: reality check p 0.52, PBO 0.10, nothing shown. The code is gone (section 7, item 7).

| Step | Rule | Our part |
|---|---|---|
| 0 | Write the question, one metric and the hold-out cut before any data is read. Hold-out = whole sessions, opened once. | `replay_tier` registry and `holdout_cutoff` |
| 1 | Write the grid (axes and values) into a per-family registry file. K rises by the full grid size G at once, before the run. Abandoned cells count. | `TrialRegistry`, needs `record_many` and a family key (R4-2) |
| 2 | The unit is the session. One observation per session per cell. A cell with fewer than 30 independent windows over 15 sessions is INSUFFICIENT and cannot be the winner. | `replay_tier` floors |
| 3 | Costs are charged inside the engine in every cell. No zero-cost "look". | fees rule, section 4 of CLAUDE.md |
| 4 | Run on TRAIN sessions only. Keep the full cells-by-sessions P&L matrix, not just the best cell. | new output |
| 5 | Build at least 1,000 nulls that keep the session structure (sign-flip or time-permute within session; one window per session; same costs). Run the same grid on each. Record the best cell of each null. The observed best must beat the 95th percentile of those maxima. Check the null machine with a planted edge and a planted null. | M3 canaries; VBT `from_random_signals` is not session-aware |
| 6 | Report PBO on the matrix as a rank-stability note (X4: it tests rank persistence, not edge). Report DSR with N = G plus all earlier cells of the family, and variance = the larger of the cross-cell variance and the sampling variance. | `trials.py` |
| 7 | Open the hold-out once, for one frozen winner. Same sign, at least half the size, 30 windows over 15 sessions. Otherwise INSUFFICIENT. | `replay_tier` rule |
| 8 | Label the tier `replay_underlying`. The strongest verdict is "candidate for a shadow arm". | `replay_tier` verdicts |
| 9 | Any change to the grid, costs, window or code is a new family. Log a manifest: grid hash, data hash, code and library versions, seeds, N before and after. | new |
| 10 | State the minimum detectable edge per cell before running: MDE about 2.8 x sd / sqrt(n) (X4). If it is larger than any plausible edge, do not run. | X4 F9 |

Why this blocks a faked edge: the cell count is paid before the run (step 1). The best cell is compared with the best of nulls, which handles correlated neighbours (step 5). The winner meets sealed data once (step 7). Re-runs cost K (step 9). Tier of this protocol: T4 reasoning built on T1 (M3) and T2 via X4 (Harvey and Liu); the count of 1,000 nulls is my choice, not a source value.

What it cannot block: an operator who deletes lines from the registry, or who starts a new registry file. `replay_tier.py:1-110` states the same limit. A hash chain (each line holds the hash of the previous line) would make deletion visible [T4].

#### (c) Does the open-source edition model contract multipliers, expiry or per-contract fees?

No. Proof, all [V] at the SHA:
- A grep of every `*.py` under `vectorbt/` for multiplier, per-contract, contract size, expiry, expiration, strike, Greeks and Black-Scholes returns only documentation links to PRO pages (`portfolio/base.py:67`, `README.md:213-215`) and the English word "options". No code path.
- The order record has 7 fields: id, col, idx, size, price, fees, side (`portfolio/enums.py`, `order_dt`). The trade record has 14 fields; none is a multiplier, contract id or expiry (`trade_dt`, `enums.py:1799-1816`).
- Fees are one fraction of order value plus one fixed amount per order: `req_fees = req_cash * fees + fixed_fees` (`nb.py:171`) and `fees_paid = acq_cash * fees + fixed_fees` (`nb.py:333`). There is no per-contract rate and no tier or minimum.
- Trade P&L is `size * exit_price - size * entry_price - entry_fees - exit_fees` (`nb.py:5742-5747`). It has no factor of 100.

Workarounds and their limits [T4]: multiply the option price by 100 and use size in contracts. P&L and the proportional fee then scale correctly. A `fixed_fees` of $0.65 is right only for a 1-lot order, because it is per order. Expiry has no workaround: after the last quote the price is NaN, a forced close order is ignored (`nb.py:402-403`), and the position stays open and is valued at the last close carried forward. Our `Backtester._settle` handles this case (`backtest.py:278-309`).

#### (d) What does VBT teach about vectorised versus event-driven design for our own end-to-end backtest (I4 section 3A)?

| Point | Lesson |
|---|---|
| Axis mismatch | VBT's axes are time by asset. For options the real unit is the trade: at time t the bot picks one contract out of about 5,000 and follows its path. A vector engine can only hold a pick as one column per trade. At that point it is a replay, which is what `option_book_replay` already does. |
| Point-in-time | In an array engine the future sits in memory. The engine cannot stop a callback from reading it (3.2 and section 2.2). Our `Backtester` hands the strategy one snapshot at a time and raises `LookAheadError` on disorder. Keep that. |
| Fill price | In VBT the user supplies the fill price. Every mistake in that array is silent. In ours the fill is derived from the quote (ask in, bid out). Keep derivation. |
| One copy of the decision | VBT callbacks must be numba-compiled. They cannot call our `should_exit`. A VBT strategy is therefore a second implementation. `ExitLadder`'s docstring and the `backtest.py` docstring both name this the "two-copies defect". |
| Where speed matters | Our limit is the count of independent sessions (13 dense real-time sessions, I4 3A), not run time. One place speed does help: the null distribution in step 5 above. That is a cheap, underlying-tier computation. |
| Memory | A full-tape sweep of 8,640 cells needs 1,730,015 x 8,640 = 14.9 GB per boolean array [T4 arithmetic]. The host has 16 GiB RAM (sysctl). VBT would need chunking. |
| Hybrid recipe | (1) Vector pre-filter of signal bars on the underlying. (2) Event loop for contract pick, fill, ladder and fees. (3) A differential test: on a few trades, the event engine and a plain vector oracle must agree on net P&L to the cent. |
| Order log | VBT writes a log row per order attempt: state before, request, state after, result, status (filled, ignored, rejected) and one of 14 reason codes (`enums.py:500-532`, log fields at `enums.py:1828-1867`). Our shadow rows have UNKNOWN outcomes with no reason (X4-12: 63 + 47). The log shape is worth copying as an idea (R4-5). |

## 4 Correctness audit of VBT code we might copy

Method: I read the formula in VBT, compared it with our code or a primary rule, and ran the arithmetic by hand with `python3 -I` on typed numbers. I did not run VBT. Where I rebuilt a VBT kernel by hand, I say so.

### 4.1 Seven hand checks

| # | Formula (VBT location) | Our location | Numbers | Result |
|---|---|---|---|---|
| 1 Sharpe and annualisation | `mean / std(ddof=1) * sqrt(ann_factor)` (`returns/nb.py:425-442`). `ann_factor = year_freq / freq` (`returns/accessors.py:279-289`). Default `year_freq` is "365 days" (`_settings.py:320`). | `mean / pstdev * sqrt(252)` per trade (`research/metrics.py:180-181`) | I2's 56 opening_drive trips: mean -10.90, sd 28.45. Ours: -6.137. VBT at 1 day and default: -7.320. VBT with 252: -6.082. Ratio sqrt(365/252) = 1.2035. One-minute bars: VBT default ann_factor 525,600; an equity year has 390 x 252 = 98,280. The Sharpe is inflated by sqrt(525,600 / 98,280) = 2.313. | VBT default is wrong for an equity calendar. Ours is wrong in a different way: per-trade returns are not daily returns (research.md note 6; X4-6). Copy neither. |
| 2 Deflated Sharpe | `Phi((SR - SR0) * sqrt(T-1) / sqrt(1 - g3*SR + (g4-1)/4 * SR^2))`, with `SR0 = sqrt(V) * ((1-g) * Phi^-1(1-1/N) + g * Phi^-1(1-1/(N*e)))` (`returns/metrics.py:11-38`) | Same form (`research/trials.py:55-75, 115-141`) | E[max of N normals]: N=10 gives 1.5746 (our docstring anchor 1.57); N=86: 2.4771; N=344: 2.9383; N=1,034: 3.2646; N=8,640: 3.8248. SR=0.30 per period, T=30, N=86. Ours (V = Lo sampling variance 0.0360, SR0 = 0.470): DSR 0.185. VBT style with a cross-column SD of 0.19: 0.184. With SD 0.10: 0.609. With 0.05: 0.823. With 0.02: 0.907. Ours at N=344: 0.087. | The formula is right and equals ours. VBT's default inputs are the weak part (section 4.2). X4 quoted 3.27 and 3.83 for the last two E[max] values. My exact arithmetic gives 3.26 and 3.82. The gap is 0.01. I did not trace it. |
| 3 RSI(14) | Default `ewm=False` (`indicators/basic.py:369`): rolling simple mean of up-moves and down-moves (`indicators/nb.py:145-156, 173`). With `ewm=True` alpha is 2/(span+1) (`generic/nb.py:952-953`). | Wilder smoothing, alpha 1/period, warm-up values None (`compute/indicators.py:77-112`) | A typed series of 20 closes. Index 14: Wilder 70.46, VBT default 70.46, VBT ewm 64.35. Index 15: 66.25, 70.02, 56.48. Index 17: 69.35, 80.57, 64.79. Index 19: 57.92, 59.81, 44.18. | VBT's RSI is neither Wilder's nor ours in either mode. "RSI >= 70" fires at index 17 in VBT default and not in ours. [T4: I rebuilt the kernels by hand.] |
| 4 MACD | Defaults `macd_ewm=False`, `signal_ewm=False` (`indicators/basic.py:589-590`): SMA(12) minus SMA(26), signal SMA(9) (`indicators/nb.py:235-252`) | EMA seeded with an SMA (`compute/indicators.py:135-167`) | Series 100 + 5 sin(t/3) + 0.05 t, t = 0..79. The histogram sign differs on 23 of the 47 bars where both exist. Cross-ups: ours at bars 39, 57, 76. VBT default at bars 43, 62. | Same name, different rule. A VBT study of the `macd_rsi` rule would test another rule. |
| 5 Max drawdown from returns | `cum = 100 * prod(1 + r)`; peak = expanding max from the first cum value (`returns/nb.py:212-216`, `76-86`) | Seeds the start equity as the first peak (`research/metrics.py:67-77`) | Returns -10%, +5%, -5%. VBT: -5.00%. From the start equity 100 the true value is 10.225%. | VBT under-reports a loss that begins on bar 0. The portfolio-level figure reads the value series from its first bar (`portfolio/base.py:4298-4310`; `generic/nb.py:1937-1940`), so it has the same hole when bar 0 already loses [T4: code reading]. Ours is correct. |
| 6 Fill and fee arithmetic | Buy price x (1 + s). Sell price x (1 - s) (`nb.py:112, 255`). P&L = size x (exit - entry) - fees (`nb.py:5742-5747`). | Ask in, bid out (`backtest.py:127-137`) | Bid 1.46, ask 1.54, mid 1.50. s = 0.04 / 1.50 = 0.026667. Price x 100 = 150.00. Buy fill 154.00 (= ask x 100). Sell fill 146.00 (= bid x 100). With $0.06 fixed per leg: P&L = 146.00 - 154.00 - 0.06 - 0.06 = -8.12. A 25% stop referenced to the fill price and filled as StopLimit sells at exactly 154.00 x 0.75 = 115.50 (the default reference is the entry bar close, not 154.00). | Arithmetic is equal to ours, if the user builds the slippage array. The default stop fill has no cost. |
| 7 Expectancy | `win_rate x avg_win - loss_rate x abs(avg_loss)` (`portfolio/trades.py:654-678`) | `statistics.fmean(pnls)` (`metrics.py:193`) | Trades +12, -50, -50, +12, -12: 0.4 x 12 - 0.6 x 37.333 = -17.60. Mean = -17.60. | Equal. No gain. |

### 4.2 Other findings

| Topic | Finding | Evidence |
|---|---|---|
| DSR trial count | `nb_trials` defaults to the number of columns of the object you call it on. `var_sharpe` defaults to `np.var` across those columns. One column gives NaN. Calling it on the top 10 of a 1,000-column sweep gives N=10 and a small variance, so the winner looks good. Earlier sweeps are never counted. | `returns/accessors.py:685-688` [V] |
| DSR tests | The reference test re-writes the same formula. It checks the code against itself, not against a paper. | `tests/test_returns.py:515-531` [V] |
| Shift and resample | `fshift` is positional: a last-bar signal lands on the next session's first bar. `resample_apply` stamps each value at the start of its group; safe alignment is PRO, so reindexing a 5-minute value to 1-minute bars leaks the bar's close into its first minute. | `generic/nb.py:333-340`; `signals/accessors.py:252`; `generic/accessors.py:637-694` [V]. The label default is pandas behaviour [NV]. |
| NaN handling | NaN size or price: order ignored, never filled at zero. Price at or below zero, or not finite: error. Good, and it matches "unknown is not zero". | `nb.py:400-403, 416-417` [V] |
| Stale prices | `ffill_val_price=True` carries the last valuation price into decisions (`nb.py:1489-1490`). The final equity uses `close.ffill().bfill()` (`base.py:4199-4202`), switched by `fillna_close`. The `bfill` cannot leak a future price into a held position because `ffill` runs first, but a missing quote is valued at a stale one. | [V] |
| Splitters | Sets are contiguous with no gap (`generic/splitters.py:95-103`). The rolling splitter yields every window at stride 1 unless `n` is given (`220-221`); `n` picks by `linspace` (`231-237`) and can still overlap. No purge, no embargo. | [V] |
| Smaller traps | `pf.trades` mixes closed and open trades (`trades.py:15-17`). A closed range ends at the exclusive index (`generic/ranges.py:9-14`). `engine="auto"` picks Rust if installed, so two machines can run two engines [equality NV]. MAE, MFE and edge ratio exist only as a PRO link (`trades.py:21-24`). | [V] |

### 4.3 Stage-1 claims I re-checked

- Confirmed: our Sharpe is `mean / pstdev * sqrt(252)` per trade (`metrics.py:180-181`); `Backtester` has no caller outside tests, and a test fails the build if one appears (`tests/test_run_option_backtest_script.py:124-144`); VBT defaults give same-bar fills and zero fees; DSR `nb_trials` defaults to the columns of that run; `src` holds no CSCV or purge code (the only `purge` hit is `config_table.purge_excluded`).
- Half right: research.md says `ffill_val_price` carries the price forward for valuation. The output switch is `fillna_close` (table above).
- Not found: "the docs say the splitters do not prevent leakage". The source has no purge or embargo, and points to PRO for both. The effect is the same.
- Not material: X4 gives E[max] 3.27 and 3.83 at N = 1,034 and 8,640. My exact values are 3.26 and 3.82.

## 5 Enhancement points for us

Plain result first. VBT gives us no new capability. It gives three ideas, one warning list and one finding about our own code. R4-2 to R4-5 are the useful rows.

| ID | Area | What | Evidence | Why it matters | Integration design (file and function; data; guard test; rollback) | Rules touched | Prior work | Effort | Risk | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| R4-1 | Backtest | Keep VBT out of `pyproject.toml`, `uv.lock` and the trading host. | T1: 3.2, 3.7, 4.1. T4: a numba extra caps numpy below 2.6 in a universal lock. | Defaults fake edges. 18 required packages. | No code. Guard `test_a_research_library_never_enters_the_core_dependencies` (reads `pyproject.toml`). Rollback: delete the line. | next-bar fills; fees; tiers apart | research.md (SKIP) | S | none | SKIP |
| R4-2 | Self-learning, Backtest | Harden `TrialRegistry` before any sweep: `record_many`, a family key, one file per family, a read-only program roll-up. | T1: `trials.py:175-219` saves the whole file on every `record`; `274-293` rewrites it from memory, last writer wins; `160-162` loads once. The Lab reads one N for all rows (`lab.py:2266-2270`; `app.py:11065, 11098`). The bot calls `record` only at boot (`lab.py:2260`). T4: 547 bytes per row (47,019 bytes / 86 rows), so 8,640 single records write 20.4 GB; 1,034 write 293 MB. | A big sweep takes hours of disk writes. In the shared file it raises the Lab's bar at the next boot (z 3.43 at N=86 per X4 F14, rising with N). A stale sweep process can overwrite rows the bot writes at a restart. X4-4 and I4-8 did not name these. | `research/trials.py`: `record_many(configs, now, family)` with one atomic save; a `family` field (old rows read as "lab"); `n_for(family)`; per-family path. `Lab.n_trials` keeps the "lab" family. Roll-up reads all family files, never writes. Guards: `test_a_batch_of_8640_cells_is_one_write_not_8640`; `test_two_processes_cannot_erase_each_others_trials`; `test_a_research_sweep_does_not_raise_the_labs_bar`; `test_the_program_count_is_the_sum_of_every_family_file`. Rollback: revert; old files must load. | honest search count; learning integrity | X4-4, I4-8, LEDGER W2 | M | A wrong family label changes Lab verdict text; the "lab" default limits it | DO (before any sweep above about 100 cells) |
| R4-3 | Backtest, Self-learning | Rebuild a reusable offline sweep harness from the M3 recipe: purge, session-block nulls, null-max reality check, PBO, planted-edge and planted-null canaries. | T1: already tested once, in LEDGER M3 (1,152 cells; reality check p 0.52; PBO 0.10; DSR 0.000 for the real rule and for a planted edge). Its code folder is gone (`ls` finds no such directory; `find` by file name under `/private/tmp` and `~/Documents`, depth 8, finds nothing). `src` and `scripts` hold no CSCV, reality-check or purge code. | We built a correct sweep once and lost the tool. VBT does not supply it (cross-validation is PRO). | New offline module beside `research/replay_tier.py`. Input: a cells-by-sessions P&L matrix and the family registry (R4-2). Data: the 8-year tape (have). Guards: `test_a_planted_null_is_not_called_an_edge`; `test_a_planted_edge_is_found`; `test_the_best_cell_is_judged_against_the_best_of_the_nulls`; `test_a_cell_below_thirty_windows_cannot_win`; an import-wall test like the replay tier's. Rollback: delete the module. | floor 30; point-in-time; honest count | M3, W2, X4-4, X4 F16 | L | A tool nobody uses: M1 to M6 are closed and no sweep is planned | STUDY (first decide whether a sweep above 50 cells is planned) |
| R4-4 | Self-learning, Backtest | Write the 10-step sweep protocol (3.9b) into the research rules. Add a hash chain to the append-only registry log. | T1: M3; T09b canary (zero-centred bootstrap passed a null 7.7% to 46% of the time, per I4 3A). T2 via X4: Harvey and Liu 2015 (X4 read it; I did not). | Stops a cheap sweep from faking an edge, and says what it cannot stop. | One page of text under `docs/audit/research/`. `replay_tier` already enforces steps 0, 2, 7, 8. Hash chain: each line holds the hash of the previous line [T4]. Guard `test_a_deleted_registry_line_is_detected`. Rollback: delete the text. | section 5 of CLAUDE.md | `replay_tier` docstring (admits no chain) | S | none | DO |
| R4-5 | Backtest, Data | Give every simulated order attempt a status and a reason from a closed list; keep request and state before and after. | T1 for the VBT model: 3 statuses, 14 reason codes (`enums.py:500-532`), a 38-field log record (`enums.py:1828-1867`). T1 for our need: X4-12 counts 63 + 47 UNKNOWN shadow rows with no reason; `Backtester.note_skip` counts skips as free strings (`backtest.py:96-97`). | Every non-fill becomes countable. "Unknown" stays apart from "refused for a stated reason". | `research/backtest.py`: enum instead of strings. `learning/shadow.py` `resolve_due`: a `reason_code` column. Design inside I4-11. Guards: `test_every_unfilled_order_has_a_reason_from_the_closed_list`; `test_an_unknown_outcome_is_never_stored_without_a_reason`. Rollback: the column is additive. | unknown is None; recorded and modelled apart | X4-12 | S to M | additive schema change | DO (inside I4-11, X4-12) |
| R4-6 | Backtest | One independent differential check of `replay_tier` on one frozen hypothesis (PR-E) with a plain numpy vector oracle. VBT in a separate venv is optional. | T4. T1 precedent: the `intraday_exit_replay.py` docstring (a second pairing gave 11 trips; the ledger gave 13); LEDGER R3 and M3 (independent re-implementations matched). | A second engine finds accounting mistakes that review misses. The value is the principle, not the library. | One-off note, no repo code. Compare net basis points per session to the cent. Settings: 3.9a. | fees; next-bar fills; point-in-time | M3 re-implementation | S | licence only if VBT is used | STUDY (low) |
| R4-7 | Backtest | Six design constraints for the end-to-end backtest (I4 3A): the trade is the vector unit; the event loop owns point-in-time; the fill comes from the quote; one copy of the ladder; vector code only for pre-filters and nulls; a differential test. | T1: 3.9d. | Keeps the build from becoming a second engine that drifts. | Add to the I4-11 design note. Guards: `test_the_replay_hands_the_strategy_one_observation_at_a_time` (the `LookAheadError` test exists); `test_a_vector_prefilter_never_reads_a_bar_after_the_decision_bar`. | next-bar fills; point-in-time | I4-11, `option_book_replay` docstring | S | none | DO (inside I4-11) |
| R4-8 | Backtest, Data | Shift signals inside each session and flag carried minutes in any vector step. | T1: `compute/indicators.py:170-179` is positional, tests only, no production caller (grep). VBT `fshift` is the same. | A last-bar signal must not fill the next morning. | Only if a vector pre-filter is built: group by `tbot.compute.timeto.market_date`. Guard `test_a_signal_on_the_last_bar_of_a_session_is_never_filled_the_next_morning`. | next-bar fills; time rules | `replay_tier` (session by construction) | S | none | DO (conditional) |
| R4-9 | Backtest | Do not adopt VBT's annualised Sharpe, Sortino or Calmar, or its returns-based drawdown. | T1: 4.1 checks 1 and 5. | A 365-day year; 2.31 times too high on minute bars; start capital missing from the first peak. | None. X4-6 already asks us to drop our own per-trade annualised Sharpe. | honesty (CLAUDE.md section 8) | X4-6 | n/a | none | SKIP (adoption) |
| R4-10 | Backtest, Sell | Do not wait for MAE, MFE or edge ratio from VBT. They are PRO-only. | T1: `portfolio/trades.py:21-24`; grep of 95 files. | Our data exists (`position_price_snapshot`, 2,319 rows, I1 F19). | None. Owners: I4-14, X3-14, I1-5. | none | I4-14, X3-14 | n/a | none | SKIP (as a source) |

Ideas VBT shares with our code already: a random-entry null (our T02 random-time buyer, on option books); a rejected-order log (our `rejection` table, 39,144 rows, I2); trailing stops (our trail and give-back rungs). I found no VBT idea that is both new to us and worth more than R4-5.

## 6 Gaps and defects in the repo that we must avoid

Defaults that fake an edge (settings to override are in the 3.9a table):
- Fill at the close of the signal bar (`nb.py:2591-2593`).
- Fees, fixed fees and slippage all 0 (`_settings.py:388-390`).
- `size=np.inf`, `size_granularity=NaN`, `init_cash=100`: all cash, fractional units (`_settings.py:385-386, 394`).
- Stop exit "StopLimit": the stop price, no cost (`_settings.py:404`). Stop reference is the entry bar's close and no stop test on the entry bar (`nb.py:2620, 2918-2926`).
- `fillna_close=True`: a missing quote is valued at the last one (`base.py:4199-4202`).
- `year_freq="365 days"` (`_settings.py:320`). RSI and MACD use simple means (`basic.py:369, 589-590`). Drawdown without the starting peak (`returns/nb.py:212-216`).
- `engine="auto"` (`_settings.py:116`). Naive timestamps get the local zone (`_settings.py:143`).

Missing guards:
- No sample-size floor in any metric. The docs print statistics for 10 trades (`portfolio/base.py:665`). A grep for min sample, insufficient and too few finds nothing relevant [V].
- No multiple-testing ledger. The README sweep picks from a heat map (`README.md:238-262`).
- No purge, no embargo, no safe resampling. All three are PRO.
- No tier or provenance on any price.

Packaging and licence:
- 18 required packages, and a numpy cap below 2.6 through numba.
- Features we need sit behind a paid tier, and the free edition could change.
- Commons Clause: fine for private research, a risk if the bot becomes a sold service. Do not copy VBT source into our repo. Re-derive formulas from papers. The repo already keeps a `NOTICE` for ported code (CLAUDE.md, STRATEGY-SPACE entry).

## 7 Side findings about OUR code

| # | Finding | Where | Tier |
|---|---|---|---|
| 1 | `TrialRegistry.record` rewrites and fsyncs the whole file on every call. The file is rewritten from the in-memory copy, so a stale writer can erase another writer's rows. N is read by the Lab for all rows. | `research/trials.py:175-219, 274-293`; `shadow_learning/research/lab.py:2266-2270`; `app.py:11065, 11098` | T1 [V] |
| 2 | Per-record save volume grows as G squared: about 20.4 GB for 8,640 records. | arithmetic on 47,019 bytes / 86 rows | T4 |
| 3 | `shift_for_execution` is positional. It has tests and no production caller. A multi-session caller would carry a last-bar signal into the next morning. | `compute/indicators.py:170-179` | T1 [V] |
| 4 | Our Sharpe uses the population standard deviation and a per-trade sqrt(252). Both are known (research.md; X4-6). VBT's use of 365 shows the same family of error. | `research/metrics.py:180-181` | T1 [V] |
| 5 | The deflated-Sharpe gate passes only a very large edge at our sample. For DSR 0.95 the per-trade Sharpe must reach 0.91 at n=30 and N=86 (0.43 at n=100; 1.19 at N=1,034) [T4 arithmetic with the Lo variance]. In M3 the real rule scored 0.000, and so did a planted edge. It errs in the safe direction and cannot rank weak candidates. | LEDGER row M3; `trials.py:115-141` | T1 + T4 |
| 6 | `Backtester._settle` and the open-position handling are better than VBT's. No change needed. | `backtest.py:263-309` | T1 [V] |
| 7 | The M3 code folder is missing. The note names it. | LEDGER M3; `ls` | T1 [V] |

## 8 Does the evidence agree with the 14 Nov first-scan verdict?

The 14 Nov verdict: SKIP, medium confidence; "nothing we lack"; "`trials.py` is safer than its deflated Sharpe".

I agree with SKIP as a dependency. The source supports it more strongly than the note could show. I agree that `trials.py` is safer. I refine five points.

| Point | 14 Nov note | My finding |
|---|---|---|
| Why `trials.py` is safer | Its DSR "ignores earlier runs" | The two DSR formulas are the same. The safety is in counting every configuration and in using the sampling variance. The count is safer. Our registry is not yet safe for sweeps (R4-2). |
| "Nothing we lack" | True | One tool we lack is a reusable sweep harness. VBT does not fill that gap. It also gives a log-record model (R4-5). |
| Defaults | Same-bar fills and zero fees | Also: fractional all-cash size, stop fills with no cost, no stop test on the entry bar, stop reference at the bar close, 365-day year, SMA-based RSI and MACD, a drawdown without the starting peak (section 6). |
| Cost of the install | numba, llvmlite, plotly, scikit-learn, ipywidgets | 18 required packages. numba 0.68.1 requires numpy below 2.6 (PyPI). The Rust wheel carries the same Commons Clause licence (PyPI). |
| Use for the tuner | "A fast sweep could screen thresholds for `parameter_tuner`" | I disagree. The tuner's entry knobs rest on rules already tested with zero survivors (M1, M3, M4, M5, M6; I4-4). More speed adds trials, not evidence. |

Two corrections to the note: the `ffill_val_price` switch is not the one that fills the output equity (`fillna_close` is), and I found no sentence in the source saying "the splitters do not prevent leakage". The code lacks purge and embargo, which has the same effect.

## 9 NOT VERIFIED

1. I did not run VBT. Behaviour claims come from reading code. The RSI, MACD, drawdown, DSR and fill numbers are my own arithmetic on typed numbers, with VBT kernels rebuilt by hand.
2. Python 3.12 with numpy 2.5.3, pandas 3.0.6 and numba 0.68.1 together: only package metadata supports it. The CI last-run result is unknown.
3. The Rust engine source and its equality with numba (`rust/` not fetched). The pandas default label for `resample`. The uv behaviour for a numpy cap in a universal lock. The last two are reasoning.
4. VBT docs, tutorials, notebooks and the 109 open issues. Only two test and CI files were read, by raw fetch.
5. Primary text of Bailey and Lopez de Prado (DSR, MinBTL, PBO), White, Hansen, Romano and Wolf. I checked the DSR formula by agreement across VBT, our `trials.py` and the N=10 anchor (1.5746).
6. LEDGER lines 87-231 by keyword plus rows M3 and W2 only. X1, X3, X5 and I1 by grep. Facts from I3, X2 and I2 (multi-leg simulator, UNKNOWN shadow rows, ladder rungs) are taken from those reports.
7. Whether the M3 harness exists elsewhere on the host. I searched one path and one name pattern to depth 8.
8. The 14.9 GB array size assumes no chunking. VBT may chunk.
9. I used `python3 -I` once to edit my own report text, not only for arithmetic. No repo or VBT file was touched.

## 10 Sources

Our repo (quote the path): CLAUDE.md; `docs/audit/research/LEDGER-what-has-been-tried.md` (lines 1-86, rows M3 and W2); `docs/research/research.md`; `src/tbot/research/` (`trials.py`, `metrics.py`, `backtest.py`, `replay_tier.py`, `intraday_exit_replay.py` lines 1-80 and 480-720); `src/tbot/compute/indicators.py:60-179`; `src/tbot/shadow_learning/research/lab.py:2260-2285, 3278-3292`; `src/tbot/app.py:11060-11100`; `uv.lock`; `pyproject.toml`; `~/.trading-bot/trials.json` (read only). Stage-1 reports in `scratchpad/er/`: I4, X4, X2, I2, I3 (1-260), X3, I1.

VBT clone `scratchpad/er/repos/vectorbt/` at 9ac1b697166b00911def494cf95937274218aa54. Raw files at that SHA, fetched 2026-11-15: https://raw.githubusercontent.com/polakowo/vectorbt/9ac1b697166b00911def494cf95937274218aa54/.github/workflows/tests.yml and `.../tests/test_returns.py`.

Web, fetched 2026-11-15, User-Agent "Mozilla/5.0 (compatible; research-check)": https://api.github.com/repos/polakowo/vectorbt; https://pypi.org/pypi/numba/json, `.../llvmlite/json`, `.../vectorbt/json`, `.../vectorbt-rust/json`. Blocked, not bypassed: https://gmarti.gitlab.io/qfin/2018/05/30/deflated-sharpe-ratio.html.

Own arithmetic (`python3 -I`, typed numbers): Sharpe conventions, E[max] and DSR, RSI, MACD and drawdown toy series, option fill arithmetic, sweep array sizes, per-record save volume.
