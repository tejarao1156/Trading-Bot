# R2: AI4Finance-Foundation/FinRL against our TSLA options bot

Date of work: Sun 15 Nov 2026 (markets closed). Agent R2, stage 2. Report only. No file in our repo was changed. No FinRL code was run, imported, installed or built. No profit is promised.

Tags: [V] verified (file:line at the stated commit, URL fetched on 2026-11-15, or a query with its result). [NV] not verified. Evidence tiers: T1 measured in our own data (n and dates given). T2 primary source or paper. T3 secondary source. T4 reasoning or arithmetic only.

## 1 Scope, method, commit SHA read, clone size

| Item | Value |
|---|---|
| Target | https://github.com/AI4Finance-Foundation/FinRL |
| Commit read | `7e98df461cbc7772f16a545a2f13b521e5d0b8f4`, branch master, merge of PR #1467, dated 2026-10-25 21:49 +0800 [V, `git rev-parse HEAD`] |
| Our repo | `da48a2823e77a151a386f44a17305706ddc875fb` (14 Nov 21:09 ET) [V] |
| Size | API field `size` = 84,571 KB (under the 400 MB limit). Shallow clone on disk: 33 MB, 214 files [V, `du -sh`] |
| Clone path | `S/repos/finrl` (S = the stage-1 scratchpad `er` folder) |
| Licence | MIT [V, API]. The README adds a trademark notice for the FinRL name [V, README tail]. |
| Python files read in whole | `env_stocktrading.py`, `env_stocktrading_np.py`, `env_portfolio.py`, `env_portfolio_optimization.py`, `preprocessors.py`, `models.py` (SB3 agents and ensemble), `tune_sb3.py`, `main.py`, `trade.py`, `test.py`, `config.py`, `dow.py`, `yahoodownloader.py`, `env_stock_papertrading.py`. In part: `plot.py` (first 200 lines), `hyperparams_opt.py`, `processor_yahoofinance.py`, `processor_alpaca.py`, `paper_trading/alpaca.py`, `env_stocktrading_stoploss.py`, `env_stocktrading_cashpenalty.py`, `fundamental_stock_trading.py`, `ensemble_stock_trading.py`, the three 2026 example scripts, the unit tests, and three notebooks (ensemble, NeurIPS2018 data and backtest). |
| Stage-1 reports | Read in full: X4. Read the findings and gap rows: X1, I3, I2, X3. Grepped: I4, X5. Also read CLAUDE.md sections 3 to 5, the LEDGER, and `docs/research/research.md` (the FinRL section). |
| Own measurements | Read-only `python -I` with numpy, pandas and scipy on our own TSLA 1-minute tape (`~/.trading-bot/databento_cache`, two OHLCV files, 2,014 regular sessions, 2018-09-04 to 2026-09-16). Nothing was written. No repo code was imported. |
| External sources | arXiv 1706.10059 (ar5iv HTML), arXiv 2511.12120 (HTML, the ICAIF 2020 ensemble paper), Cboe VIX history CSV, GitHub API and raw README files of two sibling repos. Neutral user agent. No name, email or account id was sent. |

Two process notes. First, before I re-read rule 3 I let `curl -o` save the ar5iv page of arXiv 1706.10059 as `S/ext/ar5iv-1706.10059.html` (415 KB, untrusted text, never executed). I may not delete it. Please remove that folder. After that I piped all downloads into `python -I` and saved nothing. Second, the WebFetch tool saved two PDF bodies by itself under `~/.claude/projects/.../tool-results/`. I did not open them.

Static reading only: where I say "this crashes" I read the code. I did not run it.

Rule numbers. "Rule n" means the nine project rules in the brief: 1 unknown data is None, never zero; 2 signals fire on a bar close and fill on the next bar; 3 fees always charged and fills pessimistic; 4 point-in-time data only; 5 nothing adapts below 30 independent observations; 6 a model proposes and code computes; 7 recorded and modelled data are never blended; 8 the dashboard is read-only; 9 a prod profile stays pinned conservative. "CLAUDE.md §n" means a section of CLAUDE.md.

## 2 What the repo really is

### 2.1 Module map (verified against the tree)

| Path | What it holds | Lines | Note |
|---|---|---|---|
| `finrl/meta/env_stock_trading/env_stocktrading.py` | The main Gym env `StockTradingEnv` (pandas frame, many stocks, share-count actions) | 599 | Used by the ensemble and the 2026 scripts |
| `.../env_stocktrading_np.py` | A second `StockTradingEnv` (numpy arrays) | 174 | Used by `main.py`, `train.py`, `test.py`. Fills one bar later than the first |
| `.../env_stocktrading_stoploss.py`, `_cashpenalty.py`, `env_nas100_wrds.py`, `env_stock_papertrading.py` | Variants and the live Alpaca loop | 484, 413, 242, 412 | Old `gym` API in two of them |
| `finrl/meta/env_portfolio_allocation/env_portfolio.py` | Weight env (softmax weights, covariance state) | 267 | Cost and turbulence arguments unused (section 4) |
| `finrl/meta/env_portfolio_optimization/env_portfolio_optimization.py` | Weight env with a commission model | 657 | Default fee 0. Fee formula differs from its source paper (section 4) |
| `finrl/meta/preprocessor/preprocessors.py` | `data_split`, `FeatureEngineer`, `calculate_turbulence` | 347 | The turbulence code is here, copied in two processors |
| `finrl/agents/stablebaselines3/models.py` | `DRLAgent`, `DRLEnsembleAgent` | 735 | The ensemble is here |
| `.../hyperparams_opt.py`, `tune_sb3.py` | Optuna search | 687, 203 | Tunes on the test env (section 4) |
| `finrl/meta/data_processors/` | Alpaca, CCXT, EODHD, FXMacroData, JoinQuant, QuantConnect (28 lines), Sinopac, WRDS, Yahoo | 9 files | `DataProcessor` wires only 4 of them [V `data_processor.py:18-43`] |
| `finrl/plot.py` | `backtest_stats` through `pyfolio.timeseries.perf_stats` | 363 | `positions=None, transactions=None` [V `plot.py:40-45`] |
| `finrl/meta/paper_trading/alpaca.py`, `common.py`, `env_stock_papertrading.py` | Alpaca paper loops (two copies) | 474, 841, 412 | Market orders only |
| `finrl/applications/` | `stock_trading/` has 4 scripts. `cryptocurrency_trading`, `high_frequency_trading`, `portfolio_allocation` hold an empty `__init__.py` only [V `wc -l` = 0] | | The README lists them as applications |
| `unit_tests/` | 18 test files | | None runs the ensemble. None tests `calculate_turbulence` values |

### 2.2 README claims against code

| README claim | What the code shows | Tag |
|---|---|---|
| 14 or 15 data sources in a table (Akshare, Baostock, IEXCloud, RiceQuant, Tushare and others) | `DataProcessor` accepts `alpaca`, `wrds`, `yahoofinance`, `fxmacrodata`. Any other name raises "NOT supported yet" [V `data_processor.py:18-43`]. The README's own comparison table calls these "14 manually-wired processors". | [V] |
| `applications/` lists crypto, high-frequency and portfolio allocation | Three empty packages | [V] |
| `agents/` lists elegantrl, rllib, stablebaseline3 | The tree also holds `fasttd3` and `portfolio_optimization`. It lacks nothing the README says, but the README is stale. | [V] |
| "Risk Management: Gym environment constraints only" and "Backtesting: custom hand-rolled evaluation loops" (the FinRL column of the README's own FinRL-X table) | Matches the code. The maintainers say it themselves. | [V] |
| The README prints no performance number | True. The committed ensemble notebook has no final result either: `df_summary` prints "Empty DataFrame", and the run output stops inside the fourth window [V notebook cells 29 and 30]. The out-of-sample claims live in the paper (section 3.9). | [V] |
| "FinRL-X" is the production successor | The README says so and points to `FinRL-Trading` (section 3.10). | [V] |

### 2.3 What it is, in one paragraph

A teaching and research toolkit for daily-bar equity RL. It trains share-count policies (A2C, PPO, DDPG, TD3, SAC, plus TQC and CrossQ since 14 Sep 2026) on a basket of liquid stocks, adds eight stockstats indicators and a "turbulence" number, and compares the policy with the DJIA and a mean-variance basket. It has no options code at all: a grep for strike, expiry, implied volatility, greeks and put/call finds only `timedelta` and an advantage-estimate variable named `delta` [V]. It has no spread, slippage, size-at-touch or fee schedule. The only cost input is one percent of traded value (0.001 in every script) [V `2026_2_train.py:36`].

## 3 Comparison with our code, area by area

FinRL commit `7e98df4`. File names without a folder are in `finrl/meta/env_stock_trading/` or `finrl/meta/preprocessor/` or `finrl/agents/stablebaselines3/` as in section 2.1.

### 3.1 Buy

| Question | Answer |
|---|---|
| Their mechanism | The policy outputs one number per stock in [-1, 1]. The env multiplies by `hmax` (shares, default 100) and truncates to int (`env_stocktrading.py:310-313`). Buy orders run in order of size; each buys `min(affordable, action)` shares at the close of the decision bar plus `buy_cost_pct` (`:181-208`, price read at `:185-196`). The docstring says `hmax` is "maximum cash"; the code uses shares (`:24` against `:310`). Nothing refuses a trade because friction is large. |
| Our counterpart | Every entry passes the friction gate `risk/cost_gate.py:200` (`cost_gate`), `risk/rules.py:557` (`r7_friction_budget`) and `:350` (`r3_liquidity_gate`), and the Strategy Lab uses the same fill model (`shadow_learning/research/lab_gates.py:105`, `NEVER_LOOSENED`). Backtests fill at the next bar's open (`research/option_backtest.py:372`; `compute/indicators.py:170`, `shift_for_execution`). |
| The difference | They size and time a buy with a neural network and charge one percent. We use rules and charge spread plus fees, and we refuse a trade when friction beats the target. |
| Better, equal or worse | Ours is better on the rules that matter here (fill timing, friction, unknown data). FinRL has no buy idea we lack. |
| Evidence | [V] code on both sides. The unit test confirms the fill price: after `reset()`, `step(-ones)` leaves cash equal to the value at the decision bar's close (`unit_tests/environments/test_stocktrading.py:93-94`). |

### 3.2 Sell

| Question | Answer |
|---|---|
| Their mechanism | A negative action sells `min(|action|, holdings)` shares at the same close, minus `sell_cost_pct` (`env_stocktrading.py:115-145`). There is no stop and no target in the main env. One variant forces a sale when price falls below `stoploss_penalty x average buy price` (default 0.9) and adds reward penalties (`env_stocktrading_stoploss.py:27-35, 45, 100-101`). The turbulence rule is in section 3.4. |
| Our counterpart | The exit ladder in `risk/exits.py` (quick-profit, give-back, trend cut, 25% stop, time limit), and `paper_trading/risk/long_term_exits.py` (15% target, 20% stop, sells only off a fresh printed bid, X1 F9). Exit rules were tested on our own entries: all 13 variants negative (LEDGER T03). |
| The difference | Their exit is whatever the policy learned. Ours is a fixed ladder with measured behaviour. |
| Better, equal or worse | Ours is better in discipline. Neither side has an edge on exits. |
| Evidence | [V] code. T1 LEDGER T03 and `wk-dynamic-exit-replay`. FinRL's stop-loss env has no evidence file in the repo [V, grep]. |

### 3.3 Predict

| Question | Answer |
|---|---|
| Their mechanism | No forecast target exists. The state is cash, close, shares and eight stockstats indicators per stock (`2026_2_train.py:33`, `INDICATORS` at `config.py:21-30`). VIX and turbulence are columns in the frame but are not in the state of the pandas env, because only `tech_indicator_list` is read (`env_stocktrading.py:432-453`). The numpy env does put a sigmoid-scaled turbulence value and a flag into the state (`env_stocktrading_np.py:154-167`). |
| Our counterpart | Graded signal readings (`storage/signal_reading`), the Lab's `SIGNALS` registry (`shadow_learning/research/lab_signals.py:495`), HAR-RV volatility forecasts that beat baselines in the walk-forward tests (X4 F18, Holm p 0.0008, 1,173 sessions). |
| The difference | They learn a policy end to end and never state a forecast. We state forecasts and grade them. |
| Better, equal or worse | Not comparable. The direction question is closed on our data: 0 of 11 cheap signals survive Holm on 1,173 sessions (LEDGER T01), the ML next-hour direction models excluded a cost-covering edge on 5,763 decisions (W3 T-D), walk-forward learned RSI/MACD values had deflated Sharpe 0.000 (M3). |
| Evidence | [V] code. T1 ledger rows as quoted in X4 F18. |

### 3.4 Crash and regime

| Question | Answer |
|---|---|
| Their mechanism | `calculate_turbulence` (`preprocessors.py:295-347`): simple daily returns of all tickers; for day i from 252, mean and sample covariance of the 252 returns before day i; `d = (r_i - mean) Sigma^+ (r_i - mean)'` with `np.linalg.pinv`; no division by the number of assets. The first 252 values are 0 (`:306`). A non-positive or NaN result becomes 0, and the first two positive values are also set to 0 (`:331-339`). The env liquidates everything at the same close when `d >= threshold` and blocks buys until `d` falls (`env_stocktrading.py:148-177, 211-218, 319-321`). The threshold is the 99th percentile of in-sample `d` in the ensemble (`models.py:587-589`; section 4) and a constant elsewhere (D20 in section 4.2). |
| Our counterpart | `compute/shock.py:105-150` (`read_shock`): a fixed 2% move over 10 minutes on the spot trail, needs 3 points and a trail newer than 120 s. It is record-only: `app.py:3756-3769` appends the reading to `signal_readings` and sets a dashboard chip. No rule reads it [V grep, X1 F2]. Event guards R10 (`rules.py:783`) and R17 (`rules.py:1150`). |
| The difference | They use a cross-asset, volatility-normalised, daily, point-in-time statistic and they act on it. We use an intraday fixed-percent trigger and do not act on it. |
| Better, equal or worse | Their statistic is better built than our trigger in one way: it is normalised. It is worse in two ways: it is daily and it acts on the same close that produced it. For one name it adds nothing (below). |
| Evidence | See 3.4.1 and 3.4.2. |

#### 3.4.1 Is the turbulence index computable for one name?

Yes, but it is only a squared z-score. With one asset the 1x1 covariance is the sample variance, so `d = (r - mean)^2 / var`. I checked the FinRL recipe against a direct Mahalanobis solve: for two assets both give 18.8313 on a test vector, and for one asset the recipe gives 10.6619, equal to z squared [T4, arithmetic with numpy]. The paper defines the same quantity without a 1/n term (arXiv 2511.12120, eq. 3, "turbulence_t = (y_t - mu) Sigma^-1 (y_t - mu)'"; the 1/n form is attributed by a secondary source to Kinlaw and Turkington [T3]). So FinRL's numbers are n times larger than a 1/n-normalised version, and a threshold from one basket does not move to another. The Kritzman-Li idea (magnitude surprise plus correlation surprise) needs at least two assets. With one asset there is no correlation part.

#### 3.4.2 Own measurement on TSLA, with FinRL's exact recipe [T1]

Data: our 1-minute tape, 2,014 sessions, last regular-session print as the close, the two split nights removed (ratios 0.225 on 2020-08-31 and 0.332 on 2022-08-25). `d` is defined from session 253 on: n = 1,762 sessions, 2019-09 to 2026-09-16. I did not remove earnings days. The tape is Nasdaq prints, not the official close.

| Result | Number |
|---|---|
| Share of sessions with `d` at or above 4 / 9 / 16 | 5.45% / 1.82% / 0.62%. A normal law gives 4.55% / 0.27% / 0.0063%. |
| All 32 sessions with `d >= 9` | Each is a move of 7% or more. The `d >= 9` rule needs a move of 3 trailing standard deviations: 8.3% at the minimum, 11.8% median, 16.9% at the maximum. |
| Big days it catches | Of 134 days with 7% or more, 32 are flagged (24%). In 2022: 3 of 28. In 2020: 13 of 45. The normalised rule goes quiet in volatile years. |
| Top days by `d` | 2024-10-24 (+22.0%), 2020-02-03 (+20.0%), 2019-10-24 (+17.5%), 2026-07-23 (-14.6%), 2020-02-05 (-17.3%), 2025-04-09 (+22.8%), 2024-04-29 (+15.4%), 2020-03-16 (-18.7%). At least 2026-07-23 follows the 2026-07-22 after-close earnings print named in X1 F14. Most are single-name news days, not market stress (see also X1 F21). |
| Persistence | After a `d >= 9` session, the next session is also flagged 3 times in 32 (9%). Lag-1 correlation of `d` is 0.104; of absolute return 0.111. A gate that stays flat "while `d` is high" stays flat for about one session. |
| Lead for a big day (target: any 7% day in the next 5 sessions, same as X1) | `d >= 9`: 32 flags, 21 episodes, precision 59.4% against a base of 29.2% (lift 2.03), recall 3.7%. Controls on the same target: TSLA 10-day volatility above its 250-day 80th percentile, lift 1.46, recall 30.4%; a 7% day in the last 3 sessions, lift 1.54. After the first 750 sessions (out of sample, base 23.9%): `d >= 9` 12 flags, 10 episodes, lift 1.74; the 99th-percentile-of-in-sample rule (`d >= 14.76`) 7 flags, 5 episodes, lift 1.79. All episode counts are under the floor of 30. |
| What a FinRL-style sale would have cost | Sell at the next open after a flag and look 5 sessions ahead. After `d >= 9` (25 flags at least 5 sessions apart): mean +3.47%, sd 11.54%, t 1.50. After down-day flags only (12): +2.97%, t 0.75. The unconditional 5-session mean from the next open is +0.76% (n = 1,754). The sign is a rebound, not a loss avoided. n is below 30 and t is below 2: no conclusion, no support. |

X1's VIX results give lifts of 1.96 to 2.74 on a similar target (X1 section 2.3), also with episodes under 30 (X1 F22). The single-name turbulence gives no extra information beyond "today was a very big day", and it knows that only after the close.

#### 3.4.3 Against our shock detector and X1's tail statistics

| Item | Our shock detector | FinRL N=1 turbulence |
|---|---|---|
| Horizon | 10 minutes (`shock.py:60`) | 1 day |
| Normalised | No. Fixed 2% (`shock.py:70`, `:146`) | Yes, 252-day trailing standard deviation |
| Share of sessions flagged | 24.3% of 2,014 sessions; 8.5% in 2026, 44.3% in 2020 (X1 F23) | 1.82% of 1,762 (`d >= 9`) |
| Acts on the flag | No (record-only) | Yes: liquidate and block buys |
| Knows before the damage | No | No. It needs the close that carries the move |
| Fill after the flag | n/a | Same close in FinRL. Next open in ours (rule 2). |

X1 F13: 311 of 2,011 daily moves are 5% or more, 146 are 7% or more, 55 are 10% or more, daily sd 3.97%. My 134 and 50 are the post-warm-up subset. The data agree.

Verdict for the area: FinRL's rule does not improve on ours for TSLA. A volatility-normalised intraday statistic is already in X1-6 (Lee-Mykland form), which is the better version of the same idea.

### 3.5 Option spreads

FinRL has nothing here. No env, processor or agent handles an option leg, a chain, a spread or a margin rule [V, section 2.3 grep]. The portfolio envs hold cash plus stocks, not paired legs. Our side: the live path cannot place a spread (I2-9) and R1 refuses a spread under $2,000 of equity (`risk/rules.py:107-117`). Nothing to compare. Verdict: not applicable. The stage-1 reports X2 and I2 stay the reference.

### 3.6 Self-learning

| Question | Answer |
|---|---|
| Their mechanism | Offline training only. The ensemble retrains five (now seven) agents every quarter on all earlier data, scores each on the next 63 days, picks the highest Sharpe and trades it for the next 63 days (`models.py:527-704`; paper arXiv 2511.12120 section V). Optuna tuning scores trials on the test env (`tune_sb3.py:138-158`). No promotion floor, no human step, no record of whether the pick beat the others. |
| Our counterpart | `learning/shadow.py:1341` (`independent_rows`), `research/strategy.py:151` (`eliminate`), `research/trials.py:55-145` (expected-maximum and deflated Sharpe), the nightly tuner that proposes only, and `shadow_learning/learning/shadow_auto_promotion.py:194` (`MIN_INDEPENDENT_TRADES = 5`, default on for paper at `config.py:2332`, off for prod at `config.py:3158`). |
| The difference | FinRL's time order is clean: validation data end before the trade window starts. Its statistics are weak: argmax of 5 noisy numbers, no null arm, no multiplicity. Our statistics are stronger and our 5-trade gate is the weak spot (X4 F10). |
| Better, equal or worse | Ours is better in governance and counting. FinRL's temporal design is a pattern worth keeping in mind. See question (c) in section 3.11. |
| Evidence | [V] code. T4 arithmetic in section 3.11. T1 X4 F10 for our gate. |

### 3.7 Backtesting

| Question | Answer |
|---|---|
| Their mechanism | A daily-bar env. Decision and fill share one close in the pandas envs (`env_stocktrading.py:185-196, 310-349`), one bar later in the numpy env (`env_stocktrading_np.py:111-134`), and the paper states "orders can be rapidly executed at the close price" (arXiv 2511.12120, section III-B). Cost is a percent of value. Metrics come from pyfolio with no positions or transactions (`plot.py:38-47`). Baselines are the DJIA and mean-variance. No purge, no embargo, no deflation, no seeds report. |
| Our counterpart | `research/option_backtest.py:352` (`run_backtest`: signal on a bar's close, fill at the next open, cost gate, fee 0.08 per contract, modelled spreads), `research/option_book_replay.py`, `research/replay_tier.py` (pre-registered, Holm, sealed hold-out), `research/metrics.py:132`. |
| Better, equal or worse | Ours is better on every point of fill, fee, spread, multiplicity and sealing. FinRL is worse by design for options, and it is also worse for stocks (section 4). |
| Evidence | [V] code. The repo's own README calls its evaluation "custom hand-rolled" (section 2.2). |

### 3.8 Data

| Question | Answer |
|---|---|
| Their mechanism | Yahoo or Alpaca daily or minute bars, dividend-adjusted by scaling open, high, low and close with `adjcp / close` (`yahoodownloader.py:104-111`). Missing bars are forward-filled with volume 0 (`processor_yahoofinance.py:350-361`), the first bar is back-filled from the first valid close (`:320-332`), and later steps call `ffill().bfill()` (`preprocessors.py:172-181`; `processor_yahoofinance.py:507`). Examples then set remaining gaps to 0 (`2026_1_data.py:98`). Yahoo history is scraped with a headless browser (`processor_yahoofinance.py:76-91`). |
| Our counterpart | `compute/indicators.py:60-100`: warm-up values are `None` (RSI and MACD for 180 bars, with a convergence table in the comment), never a number. Option book parquet (44 dates), fills, postmortems (X4, I1). Rules in CLAUDE.md section 2 (unknown is not zero). |
| Better, equal or worse | Ours is better. FinRL's first-row indicators are artefacts: the data notebook's first row shows MACD 0.0, RSI 100.0, CCI 66.7, DX 100.0 [V `Stock_NeurIPS2018_1_Data.ipynb` cell 25 output]. Those values go into the policy's state as real data. |
| Evidence | [V] code and notebook output. |

The one data idea worth noting is the point-in-time membership mask in `meta/preprocessor/dow.py:73-110` and its fail-closed check: prices missing for an active member stop data preparation with an error (`2026_1_data.py:82-89`). That matches our rule 2. We have one name, so there is nothing to copy.

### 3.9 The repo's own out-of-sample claims, judged against our rules

| Claim | Window and universe | Baselines | Result | Judgement under our rules |
|---|---|---|---|---|
| ICAIF 2020 ensemble paper, arXiv 2511.12120 (posted 15 Nov 2025; ICAIF 2020). Code: `models.py` `DRLEnsembleAgent` | Train 2009-01-01 to 2015-09-30, validation 2015-10 to 2015-12, trade 2016-01-04 to 2020-05-08. Universe: Dow Jones 30 members at 2016-01-01. 18 trading windows (17 quarters and one two-month stub) [V, paper text and Table I] | DJIA, min-variance | Sharpe 1.30, annual return 13.0%, vol 9.7%, max drawdown -9.7%. DJIA 0.47 and min-variance 0.45. PPO 1.10, A2C 1.12, DDPG 0.87 [V, Table II, cross-checked in the raw text] | 18 windows against our floor of 30. About 1,094 daily returns: iid standard error of the Sharpe is 0.48, 95% interval 0.36 to 2.24, t 2.70 [T4 arithmetic]. The gap to PPO and A2C (0.18 to 0.20) is under half one standard error. The paper reports no seed, no search count and no deflation (I grepped the whole HTML text for seed, random, bias, survivor, hindsight and look-ahead: no hit). The best of N zero-skill strategies would show 0.76 at N = 10 and 1.21 at N = 100 over 4.34 years [T4]. N is not stated, so the claim cannot be deflated. Costs are 0.1% of value, fills "at the close price", no spread. The paper also says the agent keeps training during the trading stage; the repo's ensemble code does not (section 4). |
| NeurIPS2018 backtest notebook | 2020-07-01 to 2021-10-27 (336 rows). 29 tickers from `DOW_30_TICKER`, the list as of the notebook, applied to 2009-2021 | Mean-variance, DJIA | A2C 1,844,267; mean-variance 1,534,916; DJIA 1,379,083 from 1,000,000 [V cell 41 output]. Only A2C is switched on in the notebook. | One agent, one seed, one window of about 15 months, in a strong market. The universe is a later roster (hindsight). The turbulence gate is a VIX threshold of 70 (next row). Not usable as evidence. |
| 2026 tutorial (`examples/FinRL_StockTrading_2026_*.py`, `config.py:10-17`) | Train 2014-01-06 to 2025-12-31; trade 2026-01-01 to 2026-03-20 (about 11 weeks). Point-in-time Dow membership (`dow.py`) | Equal-weight Dow basket, DJIA | The script prints account values and draws a plot. It computes no Sharpe. No number is committed. | One window. No metric. The turbulence gate is `turbulence_threshold=70, risk_indicator_col="vix"` (`3_Backtest.py:69-71`). A VIX close at or above 70 occurred on 11 of 9,316 days (1990-01-02 to 2026-11-13: Oct-Nov 2008 and 12-19 Mar 2020 only). The highest VIX close from 2026-01-01 to 2026-03-20 was 29.49 [V, Cboe CSV, fetched 2026-11-15]. So the gate cannot fire in its own demo. |
| Committed ensemble notebook | Train 2010-01-01 to 2021-10-01, test 2021-10-01 to 2023-03-01 | DJIA (cells present, no output) | Run output stops inside window 4. `df_summary` is empty. Cells 33 to 41 have no output [V]. | No result exists. Validation Sharpe is negative for every agent in windows 2 and 3, and for the four agents that finished in window 4 (section 3.11 c). |
| FinRL-X README (`FinRL-Trading`) | Backtest Jan 2018 to Oct 2025; paper trading Oct 2025 to Mar 2026 on Alpaca | QQQ, SPY | Backtest Sharpe 0.93 (rolling) and 1.10 (adaptive rotation) against QQQ 0.81 and SPY 0.72. Paper trading: +19.76% and Sharpe 1.96 against SPY -2.51% and QQQ -4.79% [V, README] | The paper-trading window is about 6 months: one path, fills at a paper venue, no spread model stated. Whether the rules were frozen before Oct 2025 is not stated [NV]. Stocks and ETFs only. |

Summary: FinRL's published out-of-sample evidence is one 4.3-year path with 18 windows, plus tutorials with one window each. Under our rules (30 independent windows, deflated Sharpe, costs from fills) none of it can be read as evidence for our bot. It was never about options.

### 3.10 Siblings

| Repo | What it adds | Options? | Can we judge it? |
|---|---|---|---|
| FinRL-Meta (`AI4Finance-Foundation/FinRL-Meta`). API 2026-11-15: 170,997 KB, pushed 2026-10-12, 1,964 stars, MIT, 81 open issues and PRs [V] | The README calls it the "market environment and benchmark layer": a data layer and an environment layer for RL, with a DataOps pipeline and many data sources. | None. The README has 0 mentions of "option" and 0 of "derivative" [V]. The 14 Nov scan's claim of an options environment rests on a 2021 issue comment and stays unverified. | No. I read the README only, not the code. Nothing in it is about options, so there is nothing to judge for us. |
| FinRL-X / FinRL-Trading (`AI4Finance-Foundation/FinRL-Trading`). 218,941 KB, pushed 2026-09-18, 3,942 stars, Apache-2.0, 53 open issues and PRs [V] | A weight-centric stack: selection, allocation, timing, risk overlay as `w_t = R(T(A(S(X))))`. A `bt`-based backtest with transaction costs. Alpaca execution with pre-trade checks. Strategies: equal weight, mean-variance, DRL allocator, KAMA timing, a rolling NASDAQ-100 selection, and an adaptive rotation with a VIX trend and a "3-day shock" risk-off. | None. The only "option" hits are "Option A / Option B" install steps [V]. | Partly. It is newer and more honest about structure, and its own README says "strict no-lookahead semantics" and "walk-forward-safe". I did not clone it and did not read its code, so those two claims are [NV]. Its results table is a stock-and-ETF path (section 3.9). |

### 3.11 Special questions

#### (a) Could an RL policy be a hypothesis proposer under CLAUDE.md section 3?

Not as built. A FinRL policy's native output is a share count per stock (`env_stocktrading.py:310-313`). CLAUDE.md section 3 says "a model has no field in which to express a price, size, limit or contract" [V CLAUDE.md:87-96]. The 6 Nov 2026 override lets a model write a Strategy Lab book's rules through `BookProposal`, which has no price or size field (`shadow_learning/learning/model_proposed_books.py:78-96`). That override names language models and book rules, not trained policies [V CLAUDE.md:97-146]. So even the label route needs the operator's own word.

The only design that can comply:

| Step | Design | Why it complies |
|---|---|---|
| 1 | The policy runs offline, from a frozen file with a stored hash, trained only on data before a pre-registered cut. It never runs in `tbot.engine`. | Section 3: code computes results; a model proposes. |
| 2 | Code maps the policy's output to one of three labels per bar close: UP, DOWN, NONE. The map uses the sign of the action and a dead zone. The magnitude is dropped. | No size or price crosses the boundary. A parse failure gives NONE and a REVIEW note, never a trade. |
| 3 | The label is registered in `LAB_ONLY_SIGNALS` (`lab_signals.py:519`), never in `SIGNALS` (`lab_signals.py:495`). | `SIGNALS` keys also become live-desk sub-signals [V, `lab_signals.py:508-512`]. A mistake here would put a policy on the live desk; `tests/test_strategy_rulebooks.py:190-195` pins the live set. |
| 4 | Only Lab books with `origin="model"` read it. They use the Lab's simulator, the fee table and `NEVER_LOOSENED` (`lab_gates.py:105`). | Same fills and fees as every book. |
| 5 | An AST import-closure test, like `tests/test_model_proposed_books_cannot_reach_the_live_desk.py`, covers the new module. | The existing pattern. |
| 6 | Each (algorithm, seed, window) is a trial in `TrialRegistry`. Grade with 30 independent windows over 15 sessions and the deflated Sharpe. | Rule 5 (30 observations) and deflation by trial count. |

What it costs:

| Cost | Size |
|---|---|
| Dependencies | torch, stable-baselines3 and gymnasium in a sidecar environment. The 14 Nov scan notes that `setup.py` pulls the whole `requirements.txt` and breaks "torch optional" [V research.md:259]. |
| Training data | One stock, 2,014 sessions. The data notebook for the NeurIPS example had 83,897 training rows and 9,715 trade rows over 29 stocks [V]. Ours is 2.2% of that row count. |
| Independent windows | See (d): 19 non-overlapping 63-session windows at most, with the final year sealed. The floor is 30. |
| Trial count | 5 algorithms x 19 windows = 95 trials: the zero-skill best z is 2.51. With 3 seeds, 285 trials: 2.88 [T4, our `expected_max_sharpe_from_noise` formula]. |
| Horizon mismatch | Our books hold 0.5 to 4 hours. A daily-bar policy grades on days. Training on 1-minute bars gives 1.73 million bars but still 2,014 independent days. |
| Prior | LEDGER T01 (0 of 11 signals, adjusted p 1.000), W3 T-D (ML next-hour direction excluded), M3 (walk-forward learned values, deflated Sharpe 0.000). An RL label is a direction model on the same tape with more freedom and more seed noise [T4]. |

Verdict: SKIP (R2-5). If the operator still wants it, build it only as the shadow label above, pre-registered, with a stated stop rule.

#### (b) The turbulence index as a crash gate

Answered in 3.4: computable for one name, but it reduces to z squared; every flagged TSLA session was a 7%+ move; flags last about one session (9% next-day repeat); the sell-then-look-ahead check shows a rebound, not a loss avoided (t 1.50, n 25); the lift is no better than simple controls. Against our detector: theirs is normalised and rare (1.82% of sessions), ours is fixed and common (24.3%). Neither leads a move. Verdict: SKIP as a gate (R2-1).

#### (c) What the ensemble-by-validation-Sharpe idea teaches about our 5-trade auto-promotion

Facts from FinRL:

| Fact | Source |
|---|---|
| The pick is `np.argmax` of the validation Sharpes (`models.py:682-686`). There is no cash arm and no minimum. | [V] |
| The paper's own Table I shows winners with negative validation Sharpe, for example A2C at -0.15 for 2020/01 to 2020/03, and the paper trades it anyway | [V, paper text] |
| In the committed notebook, window 1: PPO wins with 0.300 (agents 0.088 to 0.300). Windows 2 and 3: every agent is negative (best -0.107 and -0.160). Window 4 was cut off after four of five agents; those four are all negative (best -0.062) | [V, notebook cell 29 output] |
| The printed number is `(4**0.5) x mean / std` of daily returns (`models.py:317-321`), so it is 2 times the daily Sharpe. One standard error of a 63-day estimate is 0.252 in those units. | [V code; T4 arithmetic] |
| The best of 5 zero-skill agents is expected at 1.164 standard errors, which is 0.293 in those units. Window 1's winner was 0.300. | [T4, Monte Carlo and exact table] |
| Differences between agents in windows 1, 2 and 3: 0.212, 0.126 and 0.124, all under one standard error of one estimate. Agents trade the same stocks, so their errors are correlated and the error of a difference is smaller than that. | [T4] |

A simulation with true annual Sharpe values 0.5, 0.4, 0.3, 0.2 and 0.0 for the five agents, 63 days of data and 200,000 draws gives:

| Correlation of the agents' estimation errors | P(pick the truly best) | True annual Sharpe of the pick | Validation Sharpe of the pick (annualised) |
|---|---|---|---|
| 0.0 | 0.23 | 0.30 | 2.61 |
| 0.5 | 0.25 | 0.31 | 1.94 |
| 0.9 | 0.31 | 0.34 | 1.05 |

The average true Sharpe of the five is 0.28. So the pick beats a random pick by 0.02 to 0.06 of true Sharpe, while it shows 1.05 to 2.61 on the screen [T4, own simulation, seed 1; assumptions mine]. If all five have zero skill, the winner still shows 2.33 on screen at correlation 0.

Lessons for our gate (`shadow_auto_promotion.py:194`, `MIN_INDEPENDENT_TRADES = 5`):

| Lesson | Applies to us |
|---|---|
| FinRL's time order is right: the selection window ends before the trade window starts, and the chosen model is never scored on its selection data. Ours is forward in time too. | Keep. Not a gap. |
| FinRL's selection has the fault that our gate has in a milder form: it has no null and no count of candidates. Ours has a null (mean above 0, profit factor 1.2, bootstrap lower bound above 0) but no count of candidates graded the same night. | Gap. |
| X4 F10: at n = 5 the gate's false KEEP is 3.1% to 7.6% per candidate under a zero-mean payoff. With K candidates graded in one night the chance of at least one false KEEP is 9% to 21% at K = 3 and 15% to 33% at K = 5 [T4 arithmetic on X4's rates, treating candidates as independent]. | The gate should count K. |
| FinRL's 63 daily returns are more numbers than our 5 trades, but daily returns of one held portfolio carry little more independent information about edge. The comparison shows that "more rows" is not the same as "more evidence". | Same lesson as `independent_rows`. |
| FinRL always picks someone. Our gate may pick no one. Keep that. | Keep. |

Recommendation: R2-3 in section 5, merged with X4-1.

#### (d) Which FinRL components are valid for our data size? Proof with n

| Component | What it needs | Our n | Valid? |
|---|---|---|---|
| DRL training (A2C, PPO, DDPG, TD3, SAC, TQC, CrossQ) | The repo's tutorial scales: 83,897 train rows over 29 stocks | 2,014 daily rows for one stock (2.2% of the 93,612 rows). 44 option-book dates. 163 fills, 80 round trips (X4). | No. Section 3.11 (a). |
| Ensemble selection by validation Sharpe | 18 windows of 63 days in the paper | 54 independent windows for all shadow signals pooled; 5 to 40 per stream (X4 F1) | No. Simulation above. |
| Walk-forward with 63-session windows for any single-name learner | 30 windows of 63 plus a training block of 504 = 2,394 sessions (9.5 years) | 2,014 sessions. With the final year sealed (251 sessions, 2025-09-17 to 2026-09-16 per LEDGER T01), 1,763 are free. That gives 19 windows with a 504-session training block, 23 with 252, 15 with 756 [T4, counts from the tape]. | No. Below 30 at every setting. |
| Hyperparameter search (Optuna, default 30 trials) | A search set apart from the test set | The repo scores trials on the test env. Each trial is a trial for the deflated Sharpe. | No. |
| Turbulence statistic | 252 sessions of warm-up, then enough episodes | 1,762 sessions defined; 21 to 25 independent flag episodes at `d >= 9` | Computable. Not valid as a gate (below 30; no lift over controls). It adds no information for one name. |
| pyfolio daily tear sheet | Many daily returns | The bot trades on 24 sessions in our record (X4: 80 round trips, 24 sessions). A daily-return tear sheet on 24 days is noise. `compute_metrics` is per trade already. | No. |
| Portfolio envs, trf fee model | Several assets with weights | One name, options | Not applicable. |
| Point-in-time membership mask and fail-closed price check | A basket | One name | Not applicable. The principle is already our rule 2. |
| Yahoo scraping with headless Chrome | n/a | We have our own feeds | No. A scraping and terms risk. |

Answer: no FinRL component is valid for our data size as a model or a gate. The turbulence statistic is computable and can be described, and the tests in section 4 show how the repo's own pieces fail.

## 4 Correctness audit of the repo's own code that we might copy

### 4.1 Hand-checked formulas

**Check 1. Commission "remainder factor" in `PortfolioOptimizationEnv` (`env_portfolio_optimization.py:321-333`). Result: the code differs from its source paper. [V, T2]**

The source is Jiang, Xu and Liang, arXiv 1706.10059, equation 14 (ar5iv HTML, fetched 2026-11-15, LaTeX read from the page): `mu_t = 1/(1 - c_p w_{t,0}) [ 1 - c_p w'_{t,0} - (c_s + c_p - c_s c_p) sum_i (w'_{t,i} - mu_t w_{t,i})^+ ]`. Here `w'` is the evolved weight vector before rebalancing and `w` is the new target. The numerator uses `w'_{t,0}`. The FinRL code uses `weights[0]` (the new target) in the numerator and `last_weights` (the evolved vector) only in the sum (`:326-331`). I iterated both fixed points with c = 0.25%, the rate the paper used on Poloniex:

| Case (cash, stock A, stock B) | mu by the paper | mu by FinRL | FinRL minus paper |
|---|---|---|---|
| [0,.5,.5] to [.2,.4,.4] (raise 20% cash) | 0.999499 | 0.998997 | -5.0 bp (charges double) |
| [.2,.4,.4] to [0,.5,.5] (spend the cash) | 0.999500 | 1.000000 | +5.0 bp (charges nothing) |
| [1,0,0] to [0,.5,.5] (all cash into stocks) | 0.997500 | 1.000000 | +25.0 bp (a free buy) |
| [0,.5,.5] to [1,0,0] (all stocks into cash) | 0.997500 | 0.994994 | -25.1 bp (charges double) |
| [0,1,0] to [0,0,1] (swap, no cash) | 0.995006 | 0.995006 | 0.0 |

So buying with cash is free and selling to cash costs twice the stated rate. Any result from this env with a cash leg is biased. The default fee is 0 anyway (`:82`). No unit test covers this env. Do not copy it.

**Check 2. Turbulence against its definition. Result: the recipe is the squared Mahalanobis distance, with several data problems. [V]**

The paper's equation 3 (arXiv 2511.12120, LaTeX read from the HTML): `(y_t - mu) Sigma^-1 (y_t - mu)'`, with `mu` and `Sigma` taken from "historical returns" and no 1/n. The code matches it (`preprocessors.py:322-330`), with a 252-row window that ends the day before day i (`:312-315`), so the estimation window is point in time. I re-ran the recipe on random data: for two assets the pinv recipe and a direct linear solve both give 18.8313; for one asset the recipe gives 10.6619 and z squared gives 10.6619 [T4]. Problems: zeros for the first 252 days (`:306`); NaN or non-positive becomes 0 (`:331-339`); the first two positive values are also forced to 0 (`:333-337`) although the 252-day warm-up has already passed; the env also starts every episode with `turbulence = 0` (`env_stocktrading.py:93, 416`), so day 0 is never gated whatever the data say. With 300 assets and 252 observations the sample covariance has rank 251, so `pinv` silently hides a rank-deficient matrix [T4, numpy]. The original Kritzman-Li statistic used the full sample for `mu` and `Sigma` according to a secondary source [T3]; FinRL's trailing window is the correct point-in-time choice.

**Check 3. Sharpe annualisation in the ensemble (`models.py:317-321`). Result: the number is 2 times the daily Sharpe, not an annual Sharpe. [V]**

`(4**0.5) * mean / std` of daily returns. An annual Sharpe from daily returns uses `sqrt(252) = 15.87`. The ratio is 7.94. Ranking inside one window is unchanged because the factor is the same for every agent, so the selection is not harmed. A reader who puts the printed "validation Sharpe 0.30" next to the paper's "Sharpe 1.30" compares numbers in different units. The env's training print and pyfolio use `sqrt(252)` (`env_stocktrading.py:254-258`; `plot.py:40`). The training-episode Sharpe the env prints (0.73 to 1.01 in the notebook) is in-sample.

**Check 4. Our own `expected_max_sharpe_from_noise` (`research/trials.py:55-76`) against the exact expected maximum of N standard normals. Result: sound, slightly conservative. [T4, scipy quadrature]**

| N | Our formula | Exact | Difference |
|---|---|---|---|
| 2 | 0.5198 | 0.5642 | -7.9% |
| 3 | 0.8528 | 0.8463 | +0.8% |
| 5 | 1.1926 | 1.1630 | +2.5% |
| 10 | 1.5746 | 1.5388 | +2.3% |
| 23 | 1.9615 | 1.9292 | +1.7% |
| 86 | 2.4771 | 2.4532 | +1.0% |
| 1,034 | 3.2646 | 3.2510 | +0.4% |
| 8,640 | 3.8248 | 3.8155 | +0.2% |

The code uses the Bailey and Lopez de Prado approximation (its docstring). For N of 3 and more it errs on the cautious side by at most 2.5%. At N = 2 it understates by 7.9%. The gate in practice sits at N of 86 and more, so there is nothing to fix. The deflated-Sharpe z formula in `deflated_sharpe` (`:115-142`) has the standard symbols; the primary text of that paper was not read by X4 or by me [NV].

**Check 5. Standard error of a Sharpe estimate. [T4]**

For daily data the variance of the daily Sharpe is `(1 + SR_d^2/2) / n`. At n = 63 and SR near 0 the daily standard error is 0.126, which is 2.00 annualised. The paper's 4.34-year Sharpe of 1.30 has a standard error of 0.48 (n about 1,094 days). A first attempt of mine used the annual-frequency form of the formula and gave 0.65; I caught the unit slip and recomputed.

### 4.2 Look-ahead, same-bar fills, NaN handling, off-by-one, annualisation

| ID | Defect | File and line (commit `7e98df4`) | Our rule | Size |
|---|---|---|---|---|
| D1 | Same-bar fill. The state at day t holds close(t) and indicators from it. The trade fills at close(t). A test pins it. | `env_stocktrading.py:185-196, 310-343`; `unit_tests/environments/test_stocktrading.py:93-94`; paper section III-B | 2 (next bar) | High |
| D2 | Two envs, two timing rules. The numpy env increments the day first and fills at the next close. Reward then credits the position one step later. | `env_stocktrading_np.py:108-134, 143` | 2 | Medium |
| D3 | The turbulence value for day t uses return(t) and acts at close(t). | `preprocessors.py:310-315`; `env_stocktrading.py:350-355` | 2 | High |
| D4 | Unknown becomes zero: 252 leading zeros, NaN to 0, two forced zeros, day-0 turbulence 0. | `preprocessors.py:306, 331-339`; `env_stocktrading.py:93, 416` | 1 (None, not zero) | Medium |
| D5 | Back-fill. `ffill().bfill()` fills the start of every series from future values. The Yahoo cleaner back-fills row 0 from the first valid close. EODHD does `ffill().bfill()` on OHLCV. | `preprocessors.py:172-181`; `processor_yahoofinance.py:320-332, 507`; `processor_eodhd.py:393-403` | 4 (point in time) | High |
| D6 | The worst one. Compustat ratios are stamped with `datadate` (the fiscal quarter end) and then back-filled to every earlier day. Each day sees ratios from the next quarter end, which the market learns later [NV: the repo does not state the release lag; `datadate` is the fiscal-period end by the usual Compustat meaning; the report-date column is not loaded]. `bfill(axis="rows")` also runs across ticker boundaries after the sort by (tic, date). | `fundamental_stock_trading.py:101, 302-306` | 4 | Severe |
| D7 | Zero as a missing marker in features: `fillna(0)` and `replace(inf, 0)` in the examples; `fillna(1)` for missing price relatives in the weight env. The env guards `price > 0` but the policy still sees 0 as data. | `2026_1_data.py:98`; `fundamental_stock_trading.py:291-292, 317-318`; `env_portfolio_optimization.py:630` | 1 | Medium |
| D8 | Adjusted prices. Open, high, low and close are all scaled by `adjcp / close`. The level of an old price depends on later dividends, which changes price-level indicators such as MACD. | `yahoodownloader.py:104-111` | 4 | Low to medium |
| D9 | The ensemble cannot run at HEAD. `MODELS` has 7 keys since commit `3828df6e` (2026-09-14) but `kwargs` has 5. `kwargs[model_name]` raises `KeyError('tqc')` after the first five models have trained. The example script also passes 4 arguments to a method that needs 6. No test runs the ensemble. | `models.py:34-42, 497-503, 641-646`; `ensemble_stock_trading.py:120-122` | CLAUDE.md §8 (honesty) | High for anyone who tries to reproduce |
| D10 | Dead and wrong code in the threshold rule. The adaptive 90th-percentile logic is overwritten by a fixed 99th percentile of in-sample turbulence. The "63 days" look-back slices 63 rows, which is about 2 days of 30 stocks. | `models.py:552-562, 568-590` | CLAUDE.md §8 | Low (dead code) |
| D11 | Stochastic validation and trading. `model.predict` is called without `deterministic=True` in the ensemble (`:366, 408`) while `DRLAgent.DRL_prediction` sets it (`:178, 189`). `seed` defaults to None (`:128, 251`). SB3's default for `deterministic` is False [NV, not re-read]. Validation Sharpe then carries sampling noise on top of data noise. | `models.py:366, 408` | CLAUDE.md §8 | Medium |
| D12 | The paper and the code differ. The paper says the agent keeps training during the trading stage; the code only predicts. The printed message "Best Model Retraining" labels a block that is commented out. The model that trades never sees the validation window. | arXiv 2511.12120 section VI-A; `models.py:407-409, 659-679` | CLAUDE.md §8 | Medium |
| D13 | Selection has no floor. `np.argmax` picks a negative-Sharpe agent; `np.argmax([0.1, nan, 0.3])` returns index 1, so a NaN Sharpe wins [V, numpy]. | `models.py:682-686, 310-321` | 5 | Medium |
| D14 | Tuning on the test set. The Optuna objective trains, then scores on `env_trade`, and `backtest` reports on `env_trade` again. Default 30 trials. `hyperparams_opt.py` imports `utils.linear_schedule`, which is not in the repo, so the module cannot import. | `tune_sb3.py:90, 138-158, 190-192`; `hyperparams_opt.py:11` | 5 | High |
| D15 | Weight env ignores its cost and turbulence arguments. Reward is the portfolio level, not a return. | `env_portfolio.py:89, 114, 184-197` | 3 (fees always charged) | High |
| D16 | Fee formula bug (Check 1). | `env_portfolio_optimization.py:326-331` | 3 | High for that env |
| D17 | Off-by-one at the tail. The producer loop stops before `len(unique_trade_date)`; consumers loop to `len + 1`. The last (up to 62) days of a test period are never traded. When `len - 126` is a multiple of 63 the consumers ask for a file that was never written. | `models.py:527-531`; `ensemble_stock_trading.py:131-135`; notebook cell 33 | CLAUDE.md §8 | Low |
| D18 | Hindsight universe. The tutorials and notebooks apply `DOW_30_TICKER`, the 2026 roster (NVDA, AMZN and SHW were added in 2024 per `dow.py:59-61`), to 2009-2025 training. The 2026 script fixes this with `dow.py`; older notebooks and `stock_trading.py` do not. | `config_tickers.py:7-38`; `dow.py:50-62` | 4 | Medium |
| D19 | Paper trading: market orders only, no limit and no slippage guard (`submitOrder`, `"market", "day"`); the CLI path `trade.py:3` uses `env_stock_papertrading.py`, whose order failures are dropped (`respSO` is never read), while the patched `paper_trading/alpaca.py` only prints a warning (`reportFailedOrders`, `:405-430`). The patched module's own test file says `paper_trading/common.py` "cannot be imported". The "1D" interval sleeps 86,400 s between decisions. | `env_stock_papertrading.py:339-374`; `alpaca.py:405-430`; `unit_tests/paper_trading/test_alpaca_orders.py:1-14` | CLAUDE.md §6 (failure handling) | High if run live |
| D20 | Gate thresholds differ for the same word. Ensemble: 99th percentile of in-sample Mahalanobis `d` (201.74 in the notebook for Dow-30). 2026 demo: VIX at or above 70. numpy env: `> 99` on a VIXY ETF price (default). Alpaca loops: `>= 30` on a VIXY price. The two env files also disagree on `>=` and `>`. | `models.py:587-589`; `3_Backtest.py:69-71`; `env_stocktrading_np.py:14, 32`; `env_stock_papertrading.py:31, 303` | CLAUDE.md §8 | Medium |
| D21 | Mismatched APIs: `DRLAgent.DRL_prediction_load_from_file` reads `environment.price_ary` and `.stocks`, which only the numpy env has, and unpacks 4 values from a 5-value gymnasium step. `finrl/test.py` `__main__` passes the pandas env where `env(config=...)` is needed. | `models.py:208-239`; `test.py:85-105` | CLAUDE.md §8 | Low |
| D22 | Docstring says `hmax` is cash; the code treats it as shares. Reward is dollars of portfolio change times `reward_scaling`, not a risk-adjusted measure. | `env_stocktrading.py:24, 310, 379-381` | CLAUDE.md §8 | Low |
| D23 | Scraping Yahoo with a headless browser and `ChromeDriverManager().install()` at run time. | `processor_yahoofinance.py:76-91` | CLAUDE.md §2 (sources) | Low to us |

### 4.3 What is done well (so the verdict is fair)

| Item | Where |
|---|---|
| Time order of the ensemble: train ends where validation starts, validation ends where trading starts, and the traded model is the one validated. | `models.py:594-600, 620-626, 682-704` |
| The 252-row window of the turbulence estimate ends the day before the day scored. | `preprocessors.py:312-315` |
| The 2026 data script stops with an error when an active index member has no price, and it tracks membership by date. | `2026_1_data.py:82-89`; `dow.py:73-110` |
| `DRLAgent.DRL_prediction` fixes `deterministic=True`. | `models.py:178` |
| Env unit tests cover missing prices, inactive members and holdings. | `unit_tests/environments/test_env_stocktrading.py:72-123` |
| The README is honest about the limits of the original package (hand-rolled evaluation, env-level risk controls only). | README FinRL-X table |

## 5 Enhancement points for us

Prefix R2. Most verdicts are SKIP, because FinRL has little we lack. Each card has the columns the brief asks for, written as rows. "Rules touched" names CLAUDE.md sections and the numbered rules in the brief. Nothing here promises profit.

### R2-1 Do not build a turbulence-style gate or flag for TSLA

| Column | Entry |
|---|---|
| Area | Crash and regime |
| What | Do not add a Mahalanobis or z-score "turbulence" gate (single name or FinRL style) that blocks buys or forces a sale. |
| Evidence tier and source | T1: own run on 1,762 sessions (2019-09 to 2026-09-16), 32 flags, 21 to 25 independent episodes (section 3.4.2). T2: the formula is the paper's eq. 3 (arXiv 2511.12120). X1 F19 to F22 for the VIX comparison. |
| Why it matters | Every `d >= 9` flag was a 7%+ day; the flag repeats the next session 9% of the time; a sale at the next open would have forgone a mean +3.47% over 5 sessions (t 1.50, n 25; not significant); the lift (2.03) is no better than a simple control (1.46 to 1.54). The statistic needs the close that holds the move, so it cannot protect that close. |
| Integration design | None. If someone insists on a record-only value, `research/research_daily.py` is the place, never `engine.py`. Data: the existing tape. |
| Guard test (named after the mistake) | `test_no_risk_rule_reads_a_same_close_statistic` (an AST check that no rule in `risk/rules.py` imports a function that reads the decision bar's own close as its newest input). Optional. |
| Rollback | n/a |
| Rules touched | Rule 2 (next-bar fill), rule 5 (30 observations), rule 9 (a live gate would need a prod pin). |
| Prior work | X1-3 (stop buys in stress: STUDY), LEDGER M5 (0 of 10 regime cells), M6 (0 of 8), X1 F20 to F22. This adds: the single-name version is already tested. Suggest a LEDGER row: "FinRL N=1 turbulence on the TSLA tape: no lift over controls, 21-25 episodes, SKIP." |
| Effort / risk | none / none |
| Verdict | SKIP (already tested here) |

### R2-2 Basket turbulence as one record-only column in X1-1's stress row

| Column | Entry |
|---|---|
| Area | Crash and regime, Data |
| What | After X1-1 exists, add a basket turbulence value (TSLA with SPY and QQQ, trailing 252 sessions, divided by the number of assets) as one extra record-only field. |
| Evidence tier and source | T3: Kritzman-Li describe magnitude plus correlation surprise and persistence (secondary sources only; paper behind a paywall). T1: no TSLA evidence. It would add one hypothesis to the count. |
| Why it matters | It is the only part of FinRL's idea that needs more than one asset and so is not just a return filter. It might help a later regime tag. VIX and VIX/VIX3M (X1-1) are free and already show lift near 2, so the extra value is unknown and probably small. |
| Integration design | Offline first, in `research/research_daily.py` (the 14 Nov scan's option B). Inputs: daily closes of TSLA (tape) and of SPY and QQQ from a licensed daily source (I found no SPY or QQQ OHLCV file in `databento_cache`, only the two TSLA files; the M4 purchase is described as kept in scratch; only 24 recorded sessions exist per X1 F6). The value is `None` until 252 sessions exist and uses prior-close returns only. |
| Guard test | `test_a_turbulence_value_is_none_until_its_window_is_full` and `test_a_turbulence_value_uses_returns_before_the_decision_day`. |
| Rollback | Delete the column. It feeds nothing. |
| Rules touched | Rule 1 (None, not zero), rule 4 (point in time), rule 7 (tiers apart), rule 8 (dashboard read-only). |
| Prior work | X1-1, X1-6. |
| Effort / risk | S / low. Licence of the daily source is [NV]. |
| Verdict | STUDY, low priority, only after X1-1 |

### R2-3 Make the 5-trade auto-promotion count its candidates

| Column | Entry |
|---|---|
| Area | Self-learning |
| What | The gate in `shadow_learning/learning/shadow_auto_promotion.py` judges each candidate alone. Add the number K of candidates graded in the same run to the threshold (Sidak or Holm over K), and log each promotion with its K and with the next-window outcome. |
| Evidence tier and source | T1: X4 F10 (false KEEP at n = 5: 3.1% to 7.6% per candidate; 13% to 21% with peeking). T4: with K candidates the chance of at least one false KEEP is 9% to 21% at K = 3 and 15% to 33% at K = 5 (treats candidates as independent). T2/T4: the FinRL ensemble shows the same fault in a purer form (section 3.11 c). |
| Why it matters | A false promotion writes a settings row with no human and resets the evidence clock (X4 F11). The gate is dormant today (X4-1: 0 candidates, 0 promotions), so now is the cheap time to fix it. |
| Integration design | `shadow_auto_promotion.py`, the per-candidate verdict call near `:517` (`MIN_INDEPENDENT_TRADES` at `:194`): pass K, widen the bootstrap bound to `1 - alpha/K`. Data: none new. Merge with X4-1 option A (queue at 5, promote at 30 windows, paired win over the incumbent). |
| Guard test | `test_five_candidates_graded_the_same_night_do_not_each_get_the_one_candidate_bar`. Also `test_a_promotion_records_how_many_candidates_were_graded_with_it`. |
| Rollback | Revert the change, or set `shadow_auto_promotion_enabled` false (`config.py:2332`). Prod stays pinned off (`config.py:3158`). |
| Rules touched | Rule 5 (30 observations; the 5 is a dated operator override of 9 Nov that this change only tightens). Rule 6 (code decides). Rule 9 (prod stays pinned off). |
| Prior work | X4-1, X4-10. New here: the K count and the numbers from the FinRL selection. |
| Effort / risk | S / low (it only blocks more). Ask the operator before touching his dated override. |
| Verdict | DO, with X4-1 |

### R2-4 Selector audit record: the pick and the next window

| Column | Entry |
|---|---|
| Area | Self-learning |
| What | Whenever any code ranks books or candidates (the Lab leaderboard, the nightly tuner), store the pick, its selection-window metric, and the outcome of the next window, next to a random pick and the average of all. |
| Evidence tier and source | T4: section 3.11 (c) simulation (pick beats random by 0.02 to 0.06 true Sharpe while it shows 1.05 to 2.61). FinRL never measured whether its pick beats a random pick. |
| Why it matters | It is the only direct test of "does choosing by recent performance help". 20 of 23 books lose (X4 F6), so today there is little to measure. |
| Integration design | A record-only table written by the Lab's nightly pass (`shadow_learning/research/lab.py` leaderboard). Data: existing per-book daily P&L. |
| Guard test | `test_a_selection_is_scored_only_on_the_window_after_it_was_made`. |
| Rollback | Drop the table. |
| Rules touched | Rule 5; CLAUDE.md §5 (no adaptation below 30). |
| Prior work | X4-10 (shadow Hedge weights, STUDY), X4-4. |
| Effort / risk | S / none |
| Verdict | STUDY (only after any book shows a positive shrunk mean) |

### R2-5 An RL policy as a shadow direction label

| Column | Entry |
|---|---|
| Area | Predict |
| What | Train an RL policy on TSLA bars and register its UP, DOWN or NONE label as a Lab-only signal. |
| Evidence tier and source | T1: LEDGER T01, W3 T-D, M3. T4: section 3.11 (a), (d): 19 windows at most, 95 to 285 trials, 2.2% of FinRL's own tutorial rows. |
| Why it matters | A direction model on the same tape, with more freedom and more seed noise, and no prior sign of an edge. |
| Integration design | Only the six-step design in 3.11 (a): sidecar, frozen hashed file, label map, `LAB_ONLY_SIGNALS`, `origin="model"`, import-closure test, trial registration. |
| Guard test | The exact-set test `tests/test_strategy_rulebooks.py:190-195` already pins `LIVE_SIGNALS`. New: `test_the_label_module_cannot_reach_the_live_desk` (import closure) and `test_an_rl_label_carries_no_size` (the label type has no numeric field). |
| Rollback | Remove the registry entry. |
| Rules touched | Rule 6 (CLAUDE.md §3), rules 4, 5 and 7, rule 9 (prod pin: off). |
| Prior work | SHADOW-LLM-OVERRIDE (books, not signals). |
| Effort / risk | L / medium (a dependency stack and a trial budget) |
| Verdict | SKIP |

### R2-6 A warm-up guard for every new rolling statistic

| Column | Entry |
|---|---|
| Area | Data |
| What | When X1-1 and X1-6 add rolling values (volatility percentile, z-scores, VIX ratios), each returns `None` until its window is full, and a test pins that. |
| Evidence tier and source | T2/T1: FinRL returns 0 for 252 days and 100 for the first RSI, then feeds it to a policy (D4, D7; notebook cell 25 output). Our `indicators.py:60-100` already does it right. |
| Why it matters | The mistake is easy to reintroduce in a new feature. Cheap to guard. |
| Integration design | Tests beside `tests/test_indicators.py`, applied to each new function in `compute/`. |
| Guard test | `test_a_rolling_value_is_none_until_its_window_is_full_not_zero` |
| Rollback | n/a |
| Rules touched | Rule 1 (None, not zero); CLAUDE.md §2. |
| Prior work | X1-1. |
| Effort / risk | S / none |
| Verdict | DO (as part of X1-1) |

### R2-7 and R2-8 Refused items

| ID | Item | Evidence | Rules | Verdict |
|---|---|---|---|---|
| R2-7 | A hyperparameter search in FinRL's style (Optuna TPE, default 30 trials, scored on a test set) | T1: `tune_sb3.py:138-158, 190-192` (D14); X4-14 says no Bayesian optimisation on the same 40 sessions. It picks the best of 30 on the data it then reports. | Rule 5; CLAUDE.md §5 | SKIP |
| R2-8 | `finrl`, pyfolio or its envs as our engine or dependency | T1/T2: sections 3.7 and 4. Decision and fill share one close, cost is a percent of value, one of its formulas differs from its source paper, one env ignores its cost argument, and the ensemble cannot run at HEAD. Our `run_backtest`, `option_book_replay` and `compute_metrics` are stricter on every rule. | Rules 2, 3, 4 | SKIP |

## 6 Gaps and defects in the repo that we must avoid

Distilled from section 4.2 (IDs D1 to D23). Each line is a rule for our own code.

| Avoid | From | Our protection today |
|---|---|---|
| Deciding on bar t's close and filling at bar t's close | D1, D3 | `shift_for_execution` (`indicators.py:170`); next-bar open in `option_backtest.py:372`. Keep a test per new backtest. |
| Two environments with two timing rules in one repo | D2 | One engine path. Keep it. |
| Zero as the value for "not yet known" (warm-up, NaN, first row) | D4, D7 | `None` in `indicators.py`. Add R2-6. |
| Back-fill, or fiscal-period stamps used as public dates | D5, D6 | CLAUDE.md section 2 (point-in-time). Check any future fundamentals or earnings feed for the release date. |
| Scoring a model on the data that chose its settings | D14 | No Optuna. Hold-out sealed (T01). |
| Picking the maximum of K noisy numbers with no null arm and no K | D13, section 3.11 (c) | `eliminate` has a null; K is missing (R2-3). |
| A cost or risk argument that the code accepts and never uses | D15 | Fee table and `NEVER_LOOSENED`. Grep new envs for unused parameters. |
| A published formula re-typed with one term changed | D16 | Hand-check against the primary source with numbers (section 4.1). |
| A headline gate that cannot fire in its own demo (VIX 70 in a window that peaked at 29.49) | 3.9 | State the largest value the gate saw in the window beside every gate result. |
| One word, many thresholds, no series named | D20 | Name the series and the unit in the setting. |
| Tests that only read the shape of the source | D19 | Our tests are named after the mistake and run the code. |
| A code path that has never run in CI | D9 | The ensemble broke on 14 Sep and nothing noticed. Any "learning" path of ours needs a smoke test that runs it end to end. |
| Reporting a result with no windows, no seed count and no search count | 3.9 | Rule 5 and `TrialRegistry`. |

## 7 Side findings about OUR code

| # | Finding | Where | Tag |
|---|---|---|---|
| S1 | The 5-trade floor is live on paper: `MIN_INDEPENDENT_TRADES = 5`, `shadow_auto_promotion_enabled` default True, pinned False on prod. Re-checked here; matches X4 F10. | `shadow_learning/learning/shadow_auto_promotion.py:194`; `config.py:2332, 3158` | [V] |
| S2 | `SIGNALS` has a hidden second use: its keys become the live desk's sub-signals. The docstring says so. Any future model-computed label added to `SIGNALS` would reach the live desk. The hazard is guarded: `tests/test_strategy_rulebooks.py:190-195` pins `LIVE_SIGNALS` to five names, and `tests/test_momentum_wall_avoid_signal.py:97-102` keeps one lab-only rule out. The safe registry is `LAB_ONLY_SIGNALS`. | `shadow_learning/research/lab_signals.py:495-533` | [V] |
| S3 | The shock trigger is a fixed 2% over 10 minutes and fires on 24.3% of sessions (X1 F23). The only normalised variant I measured (daily, FinRL form) fires on 1.82% of sessions and goes quiet in volatile years (3 of 28 big days in 2022). That is a point for X1-6's intraday normalised form, not for the daily one. | `compute/shock.py:60, 70, 146` | [V] |
| S4 | `expected_max_sharpe_from_noise` understates by 7.9% at N = 2 and overstates by 0.2% to 2.5% for N from 3 to 8,640. Immaterial. | `research/trials.py:55-76` | [V, T4] |
| S5 | Positive: warm-up values are `None`, with a measured convergence table (RSI warm-up 180 bars). FinRL does the opposite. | `compute/indicators.py:36-100` | [V] |
| S6 | Positive: the backtest says "signal on a bar's close, fill at the next bar's open" and carries the cost gate. | `research/option_backtest.py:372-396` | [V] |

## 8 Does my evidence agree with the 14 Nov first-scan verdict?

The first scan (`docs/research/research.md`, section 2) said SKIP, high confidence on fit. **I agree with SKIP.** My source-level evidence is stronger than the scan's and it adds four corrections.

| First-scan statement | My finding |
|---|---|
| "FinRL fills on the same bar at the close" (rule b, point 2) | True for the pandas envs (`env_stocktrading.py`, `env_portfolio.py`, `env_portfolio_optimization.py`). **Not true for the numpy env** used by `main.py` and `train.py`: it fills one bar later (`env_stocktrading_np.py:111-134`). The paper states the same-close assumption outright (arXiv 2511.12120, section III-B). |
| "The only reusable item is the turbulence-index idea" and option B "re-code the turbulence formula as a TSLA-only regime feature" | **I disagree.** For one name it is z squared. On our tape every flagged day is a 7%+ move, the flag lasts about a session, and there is no lift over simple controls (section 3.4.2). It is also a same-close statistic. SKIP, not "weak but possible". The multi-asset version stays a low-priority STUDY (R2-2). |
| "The agent did not read `hyperparams_opt.py`, so no claim" | Read now. The tuner scores on the test env, and `hyperparams_opt.py` cannot import (`utils.linear_schedule` is missing) (D14). |
| "Whether `clean_data` fills missing values forward" (NOT VERIFIED) | Yes, it forward-fills with volume 0 and back-fills the first row from the first valid close (`processor_yahoofinance.py:320-361`). Other cleaners back-fill whole frames (D5). Worse, `fundamental_stock_trading.py:306` back-fills fiscal-quarter-end ratios into earlier days (D6). |
| "Point-in-time: partly met. The trailing window excludes the current day" | Right for the turbulence estimation window. The same code then acts on the current day's own return at the same close, and the data layer back-fills (D3, D5, D6). Partly is generous. |
| "`calculate_turbulence` starts with `[0] * 252`" (rule a) | Confirmed, with three more zeros (NaN to 0, two forced zeros, day-0 turbulence 0) (D4). |
| "(f) The agent's output is the share count" | Confirmed (`env_stocktrading.py:310-313`). The portfolio envs output weights, which is also a size. I add the only compliant label design (3.11 a). |
| "The README prints no performance numbers" and "FinRL has no options support" | Both confirmed. The committed ensemble notebook has no final result either (section 3.9). |
| The scan did not read the ensemble | It cannot run at HEAD since 2026-09-14 (D9), has no null arm and no K (3.11 c), and its paper says the agent trains while trading while the code does not (D12). |
| Health: last commit 2026-10-25; the release is 8 months old | The clone reads the same HEAD. The TQC and CrossQ commit of 2026-09-14 broke the ensemble and nothing in the tests runs the ensemble. Installs on Python 3.12: still not verified. |

Net: the scan's fit verdict stands. Its one positive (the turbulence idea) does not survive a test on our data.

## 9 NOT VERIFIED

1. I did not run, import or install any FinRL code (rule 1). All "crashes", "cannot import" and "KeyError" claims (D9, D14, D19, D21) come from reading the code and the repo's own test docstring.
2. The full text of Kritzman and Li (2010) is behind a paywall. The definition comes from FinRL's paper (eq. 3), a secondary blog (the 1/n form, attributed to Kinlaw and Turkington) and abstracts [T3].
3. Stable-Baselines3's default `deterministic=False` in `predict` is from memory; I did not read SB3 source. The repo's own `DRLAgent.DRL_prediction` sets `deterministic=True` explicitly, which fits.
4. `pandas .cov()` uses n minus 1. My re-run used `np.cov` (also n minus 1), so it is not an independent check of that detail.
5. The ICAIF paper numbers came through a summarising fetch and were then cross-checked against the raw HTML text with `grep` (Table II values, the 18 windows, the close-price assumption, eq. 3, the continued-training sentence). The Table I validation Sharpe values were read from the text in part only.
6. The paper's "Dow 30 at 2016-01-01" survivorship effect on the 2016-2020 result was not quantified.
7. My TSLA runs use Nasdaq prints as closes and did not remove earnings days; two split nights were removed by a ratio rule. Flag counts are below the floor of 30, so no run is a finding.
8. Cboe's terms of use were not read (X1 F39 says the same).
9. FinRL-Meta and FinRL-X: README and API metadata only. Their code and their "no look-ahead" claims were not read. FinRL-Meta's options claim in issue #110 was not opened.
10. I did not check whether the FinRL ensemble in the paper used the 0.99 quantile; the paper gives no value (D10).
11. I did not measure FinRL on our option data (it cannot take options). The comparison of areas is by reading.
12. FRED was unreachable from this host (connection error); I used the Cboe CSV for VIX.

## 10 Sources

| Source | URL | Used for |
|---|---|---|
| FinRL repository, commit `7e98df4`, MIT | https://github.com/AI4Finance-Foundation/FinRL | All code facts (shallow clone; API 2026-11-15) |
| Jiang, Xu, Liang, "A Deep Reinforcement Learning Framework for the Financial Portfolio Management Problem", arXiv 1706.10059 (ar5iv HTML) | https://ar5iv.labs.arxiv.org/html/1706.10059 | Equation 14, c = 0.25%, zero-slippage assumption (fetched 2026-11-15) |
| Yang, Liu, Zhong, Walid, "Deep Reinforcement Learning for Automated Stock Trading: An Ensemble Strategy", arXiv 2511.12120 (HTML) | https://arxiv.org/html/2511.12120v1 | Windows, universe, Table II, eq. 3, close-price assumption, 0.1% cost, continued training (fetched 2026-11-15) |
| Cboe VIX history (daily CSV) | https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv | Days with VIX close at or above 70; 2026 window maximum (fetched 2026-11-15; robots.txt answered 403, so no robots file; terms [NV]) |
| Kritzman, Li, FAJ 66(5) 2010 (abstract only) | https://rpc.cfainstitute.org/research/financial-analysts-journal/2010/skulls-financial-turbulence-and-risk-management | Existence and abstract; full text paywalled |
| Turbulence index summary (secondary) | https://portfoliooptimizer.io/blog/the-turbulence-index-measuring-financial-risk/ | The 1/n form and the full-sample note [T3] |
| FinRL-Meta README, API | https://raw.githubusercontent.com/AI4Finance-Foundation/FinRL-Meta/master/README.md ; https://api.github.com/repos/AI4Finance-Foundation/FinRL-Meta | Sibling summary |
| FinRL-Trading README, API | https://raw.githubusercontent.com/AI4Finance-Foundation/FinRL-Trading/master/README.md ; https://api.github.com/repos/AI4Finance-Foundation/FinRL-Trading | Sibling summary, results tables |
| GitHub API commits for `models.py` and the ensemble notebook | https://api.github.com/repos/AI4Finance-Foundation/FinRL/commits | Dating the TQC/CrossQ change (3828df6e, 2026-09-14) |
| Not reachable or refused | SSRN abstract 3690996 (HTTP 403); FRED CSV (no connection); the original ICAIF code repo name (404) | Not used |

Our own files read: `CLAUDE.md` (sections 3 to 5), `docs/audit/research/LEDGER-what-has-been-tried.md`, `docs/research/research.md`, stage-1 reports X4, X1, I3, I2, X3, and the source files named in sections 3 and 7. Data: `~/.trading-bot/databento_cache` (two OHLCV files) and `~/.trading-bot/event_study.json` (keys only), read-only.
