# Research: five open-source quant repos and our backtesting work

Started: 2026-11-14 23:54 ET. Research only. No code, settings or dependencies change.

Operator request: research five GitHub repos in detail and say how each can improve this app. The operator is about to do backtesting.

## Status (updated every 5 minutes)

Last update: 2026-11-14 23:57 ET (clock read at the final merge and spot-check)

| # | Item | Status | Updated (ET) | Next step |
|---|---|---|---|---|
| 1 | microsoft/qlib | Done. Verdict: SKIP as dependency, BORROW one idea | 23:57 | None |
| 2 | AI4Finance-Foundation/FinRL | Done. Verdict: SKIP | 23:57 | None |
| 3 | stefan-jansen/machine-learning-for-trading (name corrected) | Done. Verdict: BORROW IDEA | 23:57 | None |
| 4 | polakowo/vectorbt (name corrected) | Done. Verdict: SKIP | 23:57 | None |
| 5 | ranaroussi/quantstats | Done. Verdict: BORROW IDEA | 23:57 | None |
| 6 | Spot-check of repo facts | Done. 25 of 25 metadata facts and 4 of 4 name checks match | 23:57 | None |
| 7 | Summary and ranking | Done (see below) | 23:57 | Operator reads it |

## Names as typed and as read

| Typed by operator | Read as | Confirmed? |
|---|---|---|
| micospft/qlib | microsoft/qlib | Yes. VERIFIED, https://api.github.com/repos/microsoft/qlib, 2026-11-14 |
| AI4Finance-Foundation/FinRL | AI4Finance-Foundation/FinRL | Yes. VERIFIED, api.github.com, 2026-11-14 |
| stefan-jansen/machinelearning-for-trading | stefan-jansen/**machine-learning-for-trading** (a hyphen between "machine" and "learning"). The typed name returns HTTP 404. | Yes, as corrected. VERIFIED, api.github.com, 2026-11-14 |
| polakowa/vectordb | **polakowo/vectorbt** (author name ends in "o"). Neither `polakowa/vectordb` nor `polakowa/vectorbt` exists: both return HTTP 404. The account `polakowa` is a different user with one profile repo. The agent swapped openly. | Yes, as corrected. VERIFIED, api.github.com, 2026-11-14 |
| ranaroussi/qunatstats | ranaroussi/quantstats. The typed name returns HTTP 404. | Yes, as corrected. VERIFIED, api.github.com, 2026-11-14 |

## What this app already has (so we do not repeat it)

Source: repo files read on 2026-11-14.

- `src/tbot/research/backtest.py`: event-driven `Backtester`. Built and tested. No caller outside its test.
- `src/tbot/research/option_book_replay.py` and `intraday_exit_replay.py`: replay of recorded option quotes and the exit ladder.
- `src/tbot/research/metrics.py`, `readiness.py`, `trials.py` (`deflated_sharpe`): metrics, 30-trade floor, multiple-testing guard.
- `src/tbot/research/research_daily.py`: offline run that writes a JSON file. The dashboard reads it read-only.
- Strategy Lab (`src/tbot/shadow_learning/research/lab.py`): about 28 shadow books on live data. It does not replay past dates.
- Data on this machine: recorded TSLA option book (16 Sep to 13 Nov 2026), TSLA 1-minute bars (2018 to 2026, underlying only), trade ledger.
- Missing: an engine that backtests a whole strategy (entry and exit) on recorded data.

## Our rules any outside tool must respect

(a) Unknown data is None, not zero. (b) Signal fires on bar close, fill on the next bar. (c) Fees always charged, fills pessimistic. (d) Point-in-time data only. (e) Nothing adapts below 30 independent observations. (f) A model proposes, code computes, a model never sets a price or size. (g) Recorded and modelled data are never blended. (h) The dashboard is read-only.

## Summary and ranking

Written 2026-11-14 23:57 ET. No result here claims an edge or a profit.

### Verdicts, best first for our app

| Rank | Repo | Verdict | Confidence | One-line reason | What we could borrow |
|---|---|---|---|---|---|
| 1 | stefan-jansen/machine-learning-for-trading | BORROW IDEA | Medium | A book companion. Gives audit tools we lack. No options engine. | CSCV/PBO and BH-FDR for `trials.py`. MAE/MFE exit calibration. |
| 2 | ranaroussi/quantstats | BORROW IDEA | Medium | Reports on a returns series. No engine, no n-gate. Wrong-number history before v0.0.86. | Sortino, ulcer, CVaR and an autocorrelation-adjusted Sharpe, behind `MIN_SAMPLE`. |
| 3 | microsoft/qlib | SKIP as dependency. BORROW one idea | Medium | Stock-shaped data and costs. Heavy and slowing. | A rank-IC check and a signal-lag check for `metrics.py`. |
| 4 | polakowo/vectorbt | SKIP | Medium | No option model. Same-bar fills and zero fees by default. Needs numba. | Nothing we lack. `trials.py` is safer than its deflated Sharpe. |
| 5 | AI4Finance-Foundation/FinRL | SKIP | High on fit | No options. Same-bar fills. A model sets trade size, which breaks rule (f). | At most a turbulence-index regime label. Weak. |

### What the five reports show together

1. **None of the five can backtest TSLA options.** qlib, FinRL, vectorbt (open-source edition) and quantstats have no strike, expiry or chain model. The ML4T book has daily option-chain case studies (2017-2021), but its own engine does not model paired option legs. Whether TSLA is in that data: NOT VERIFIED. The gap named earlier stays ours: no engine that backtests a whole strategy on our recorded data. Our `Backtester`, `option_book_replay.py`, `ExitLadder`, `cost_gate` and fee table are the right base. These repos only give evaluation ideas.
2. **Most of them break our fill and fee rules by default.** FinRL fills on the same bar at the close. vectorbt defaults to same-bar fills and zero fees. qlib fills at the current bar's close and replaces a missing price with the close. The ML4T `ch16/01` template does fill at the next open, but it charges a flat fee and calls itself optimistic.
3. **Dependency weight is high for four of five.** qlib needs mlflow, redis, pymongo, cvxpy and more. FinRL needs ray, SB3, elegantrl, TA-lib and more. vectorbt needs numba. quantstats imports yfinance and matplotlib at import. The ML4T repo is not a library. Our lock has pandas 3.0.6 and numpy 2.5.3 (VERIFIED in `uv.lock`). qlib's pandas 3 support looks incomplete (PR #2402). Whether quantstats works with pandas 3.0.6: NOT VERIFIED.
4. **Our rule (f) rules out FinRL's core idea.** Its policy outputs the share count.
5. **Three ideas add something we lack.** A grep of `src/tbot` (re-run 2026-11-14 23:57 ET) found zero hits for CSCV, PBO, BH-FDR or Benjamini.
   - CSCV/PBO and BH-FDR: re-derive from the public papers. Target: `research/trials.py` and `metrics.py`. Effort S to M. Needs tests and a `MIN_SAMPLE` gate.
   - MAE/MFE exit calibration: `CLAUDE.md` (TRADE-LEARNING-LOOP) says exit-side tuning needs each position's maximum favourable and adverse excursion, and that it is not stored. A grep of `src/tbot/storage/schema.sql` for "excursion", "mfe" and "mae" returned no hits. The book gives a method. The missing piece is recording the data. That would be a code change, so it is not part of this research.
   - Extra risk metrics (Sortino, ulcer, CVaR): small, gated by `MIN_SAMPLE`. Quantstats' own CHANGELOG shows how easy it is to get these wrong, so every formula needs a test.
6. **A side observation on our own code.** Our Sharpe is `mean(pnls) / pstdev(pnls) * sqrt(252)` over per-trade P&L (`src/tbot/research/metrics.py` lines 180-181, re-checked by us). That assumes one trade a day and uses ddof=0. Worth a look before you trust a Sharpe from a backtest.

### What this means for the backtesting work

- Build the engine from our own parts. Do not adopt an outside engine.
- Use outside repos for evaluation only: overfitting checks (CSCV/PBO), false-discovery control (BH-FDR), and excursion-based exit study.
- Keep the data tiers apart. The ML4T option data is daily vendor data, a different tier from our recorded snapshots.
- Three questions are still open from before the research. They are in the conversation, not decided: what to backtest first, how to show results, and which data tiers count.

### Spot-check results (item 6)

Run 2026-11-14 23:57 ET, unauthenticated `api.github.com`, neutral user agent, no name, email or account id sent. The check covers repo metadata and our own files. It did **not** re-check the code-level claims (fill behaviour, NaN handling, defaults). Those keep the agents' own VERIFIED tags.

| Repo | Stars | Forks | Last push (UTC) | Licence | Open issues + PRs | Matches agent? |
|---|---|---|---|---|---|---|
| microsoft/qlib | 50,289 | 7,932 | 2026-11-04 22:48 | MIT | 512 | Yes |
| AI4Finance-Foundation/FinRL | 17,073 | 3,651 | 2026-11-03 00:22 | MIT | 327 | Yes |
| stefan-jansen/machine-learning-for-trading | 21,819 | 5,785 | 2026-11-13 01:57 | MIT (code) | 0 | Yes |
| polakowo/vectorbt | 9,851 | 1,304 | 2026-11-11 17:29 | NOASSERTION (Apache 2.0 + Commons Clause in LICENSE.md) | 127 | Yes |
| ranaroussi/quantstats | 7,871 | 1,297 | 2026-11-02 14:00 | Apache-2.0 | 33 | Yes |

Name checks (HTTP status): `polakowa/vectordb` 404, `polakowa/vectorbt` 404, `ranaroussi/qunatstats` 404, `stefan-jansen/machinelearning-for-trading` 404. All four typed names are wrong, as the agents found.

Other checks: `uv.lock` has numpy 2.5.3, pandas 3.0.6 and scipy 1.18.1. `src/tbot/research/metrics.py` lines 180-181 match the Sharpe form above.

### Process notes

- Five read-only agents ran in parallel on the Sonnet model. They used GitHub primary sources only, with a neutral user agent and no `gh` CLI.
- The FinRL agent saved one downloaded file (`env_stocktrading.py`) to the session scratch folder. That broke the "create no file" rule. The agent did not run it. I deleted it. Nothing in the repo changed.
- The unauthenticated GitHub API limit was nearly used up. Some agent checks stayed shallow. Each report lists what it could not check.
- Nothing was installed or run from any of the five repos. No code in this repo changed. Only this file was added.

## Repo reports

Each section was written by a research agent. All facts were fetched on 2026-11-14 from api.github.com or raw.githubusercontent.com. No name, email or account id was sent. No clone, install or code run. Claim: no edge and no profit.

### 1. microsoft/qlib

**Verdict: SKIP as a dependency. BORROW IDEA for one small piece (rank-IC and a signal-lag check). Confidence: medium.** The agent read the structure, docs and key files. It did not run the code.

#### What it is

VERIFIED: the repo exists at that exact name (https://api.github.com/repos/microsoft/qlib). Its PyPI package is `pyqlib`. It is an "AI-oriented Quant investment platform" for stock research. It covers data, model training, backtest, portfolio and online serving, with a daily and 1-minute design. Its data and models target stock markets, mainly China A-shares. The README links to a separate project, RD-Agent, for LLM-driven factor mining. Source: https://raw.githubusercontent.com/microsoft/qlib/main/README.md.

#### Health facts

| Fact | Value | Status and source |
|---|---|---|
| Stars / forks | 50,289 / 7,932 | VERIFIED, api.github.com/repos/microsoft/qlib, 2026-11-14 |
| Last commit on main | 2026-10-08 (PR #2340, a security fix) | VERIFIED, /commits, 2026-11-14 |
| Last push (any branch) | 2026-11-04 | VERIFIED, same repo API call |
| Latest release | v0.9.8, 2026-10-08. Notes say "security hardening requested by Microsoft". Source archives only. | VERIFIED, /releases/latest |
| Open issues / PRs | 313 issues, 199 PRs (512 total) | VERIFIED, search API and repo API |
| Oldest open PR | #1413, opened 2023-01-09 | VERIFIED, /pulls |
| Licence | MIT | VERIFIED, LICENSE file and API |
| Python versions | Classifiers list 3.8 to 3.12. CI runs 3.12 on Windows, Ubuntu and macOS. | VERIFIED, pyproject.toml and .github/workflows/test_qlib_from_pip.yml |
| Installs on 3.12? | Likely yes. CI files list 3.12. No passing run was seen. | PARTLY VERIFIED |
| Commit trend | 50 commits 2024-11-14 to 2025-11-14. 24 commits 2025-11-14 to now. | VERIFIED, /commits |
| Maintainer spread | 12 of those 24 commits came from one account. | VERIFIED |
| Release rhythm | v0.9.5 2024-05, v0.9.6 2024-12, v0.9.7 2025-08, v0.9.8 2026-10 | VERIFIED |

Contradictions in the sources:
- The README banner calls the artifact change "unreleased". Release v0.9.8 (2026-10-08) already includes it.
- The README says the official dataset is "disabled temporarily".

Summary: the project is alive but slowing. One or two people run it. Recent work is mostly security fixes, CI fixes and dependency pins.

#### Main features

All VERIFIED from the README and the file tree.
- Own binary `.bin` data store and an expression engine for features (example: `Ref($close, 60) / $close`).
- Many stock forecasting models: LightGBM, XGBoost, CatBoost, LSTM, GRU, Transformer, TCN, TabNet.
- Meta-learning and rolling retrain. A Point-in-Time (PIT) database for company financial reports.
- Backtest module (`qlib/backtest/`) with an `Exchange` class: cost ratios, trade unit, price-limit threshold, volume limit, nested multi-frequency execution.
- `risk_analysis()` in `qlib/contrib/evaluate.py`: mean, std, annualised return, information ratio, max drawdown.
- An RL framework (tianshou, torch), online serving, and `qrun` YAML workflows with MLflow tracking.

#### Data and asset support

- **Options: no.** A search of path names for "option", "greek", "implied", "deriv" and "futures" returned 0 hits. The README and docs do not mention options. The search of issue titles was cut off by a rate limit: NOT VERIFIED.
- **Intraday: yes.** `1min` data, US session 9:30 to 16:00 (`qlib/utils/time.py`). The model is one row per instrument per timestamp. It is stock-shaped: no strike, expiry, right, multiplier or chain snapshot.
- **Point-in-time:** fundamentals only (`docs/advanced/PIT.rst`). Not a fit for option chain snapshots.
- **Input format:** CSV or Parquet, one file per symbol with a date column. `scripts/dump_bin.py` converts it to `.bin`. Our 1-minute TSLA parquet could be converted. Our option chain cannot.

#### Fit with our app

| Area | Fit | Reason and our file |
|---|---|---|
| Backtesting engine | No | Fills are stock shares at a default price of "close". Costs are a proportion of trade value plus a flat `min_cost` of 5. No per-contract fee, spread, expiry or exercise. Replaces nothing in `src/tbot/research/backtest.py`. |
| Metrics and reporting | Partly | `risk_analysis` is simple. We already have `compute_metrics`, `wilson_interval`, bootstrap, `MIN_SAMPLE=30` and `deflated_sharpe` in `trials.py`. Qlib has no sample floor. One idea to borrow: a rank information coefficient (IC) check. `qlib/contrib/report/analysis_position/score_ic.py` exists but the agent did not read it. |
| Learning loop and tuning | No | Qlib retrains models by rolling windows. Our `learning/parameter_tuner.py` nudges single thresholds with a floor. The two designs conflict. |
| Signal or feature generation | Partly | The expression-engine idea could shape `research/strategy.py` features. Whether its stock feature sets transfer to one TSLA series: NOT VERIFIED. |
| ML model training | Partly | Models run cross-sectionally on stocks. We trade one underlying with about 6 weeks of option data. Torch is optional here. Loose fit with `kronos_replay.py` only. |
| Dashboard | No | Our dashboard is read-only and reads JSON from `research_daily.py`. |

The agent found no sign that this repo has used Qlib before.

#### Ways to use it

| Option | What we would do | Our files | Effort | Main risk |
|---|---|---|---|---|
| A) Dependency | Install `pyqlib`. Convert TSLA 1-minute bars to `.bin`. Train a stock-style model on the underlying. | New module under `research/`. `pyproject.toml`. | L | Heavy install. Its backtest cannot price options. Our rules block its fill model. |
| B) Copy idea or formula (MIT, keep the notice) | Borrow rank-IC and the "signal shifted by one step" idea. Add small functions to `metrics.py` with our `None` rules. | `research/metrics.py`, tests | S | Low. Keep the MIT notice if code is copied. Do not copy stock cost defaults. |
| C) Skip | Keep our own snapshot-driven `Backtester` and `ExitLadder`. | none | none | We build any IC metric ourselves. |

#### Risks and conflicts with our rules

| Rule | Result |
|---|---|
| (a) Unknown is None | **Conflict.** `get_deal_price` replaces a missing, NaN or zero price with the close. Silent imputation. |
| (b) Fill on next bar | Partly met. The strategy reads the signal one step back (`shift=1`, `signal_strategy.py`). The order fills at the current bar's "close", not the next bar's open. No ask-side rule. |
| (c) Fees, pessimistic fills | **Conflict.** Default costs are China stock values (0.0015 open, 0.0025 close). Impact cost defaults to 0.0. No option fees. |
| (d) Point-in-time | None found for price data. Training labels use future returns by design, so split with care. PIT covers fundamentals only. |
| (e) 30-observation floor | **Conflict.** No floor. Rolling retrain adapts without one. |
| (f) Model proposes, code computes | Partly at risk. RD-Agent (LLM writes factor code) is a separate repo; do not use it. Qlib's model scores feed sizing in its stock strategies, which breaks "a model never sets a size". |
| (g) Tiers not blended | None found. Qlib has no tier concept. We would add one. |
| (h) Dashboard read-only | None found. |

- **Dependency weight** (VERIFIED, `pyproject.toml`): core dependencies include mlflow<3.13, redis, pymongo, cvxpy, gym, jupyter, nbconvert, lightgbm, matplotlib, loguru, dill, fire, pydantic-settings and more. We list pandas, numpy, pyarrow, scipy and a few others. Building from source needs cython and numpy.
- **Version trouble:** open issue #2391 (2026-10-26): pyqlib 0.9.7 installs an unbounded mlflow, and `R.start()` then fails. Open PR #2402 fixes a pandas 3 NaN error. Pandas 3 support looks incomplete. Our `pyproject.toml` allows pandas>=2.2. Its `rl` extra pins numpy<2.
- **Security:** v0.9.8 changed artifact loading to a restricted unpickler. A `trusted=True` flag is now needed to reload saved models. The pickle risk existed before.
- **Licence risk:** low. MIT.

#### NOT VERIFIED

- Whether `pip install pyqlib` works on Python 3.12 today. CI files list 3.12. No passing run was seen. PyPI was not checked.
- Whether v0.9.8 is on PyPI. The release notes say to check PyPI separately.
- Whether issues about options exist (search API rate limited).
- Contents of `score_ic.py`. Whether the stock feature sets transfer to one TSLA series.
- Whether `gym` is deprecated. Numpy 2 and pandas 3 compatibility beyond the items above.
- Contributor count over time. Issue response times. Install size.

### 2. AI4Finance-Foundation/FinRL

**Verdict: SKIP. Confidence: high on the fit mismatch (the agent read the environment code directly), medium on the health numbers (API rate limit, some searches partial).**

Fetch date 2026-11-14 (the agent's clock read 2026-11-15 UTC). API = `api.github.com/repos/AI4Finance-Foundation/FinRL`. RAW = `raw.githubusercontent.com/AI4Finance-Foundation/FinRL/master`.

#### What it is

A deep reinforcement learning (DRL) toolkit for stock trading. It uses gym environments with Stable-Baselines3, ElegantRL and RLlib agents. Its README calls it "education, benchmarking, and research prototyping" (VERIFIED, RAW README.md). It sends production users to a sibling repo. Siblings: FinRL-Meta (market environments) and FinRL-Trading / FinRL-X (production stack; the README table says it uses the `bt` backtest library).

#### Health facts

| Fact | Value | Status and source |
|---|---|---|
| Stars / forks | 17,073 / 3,651 | VERIFIED, API. Re-checked by us 2026-11-14 23:57 ET. |
| Last commit on master | 2026-10-25 (merge of PR #1467). `pushed_at` is 2026-11-03, probably another branch. | VERIFIED, API `/branches/master`. The branch behind 11-03: NOT VERIFIED. |
| Latest release | v0.3.8, 2026-03-20. It is the only release listed. | VERIFIED, API `/releases` |
| Open issues / PRs | 287 issues, 40 PRs (327 total). Oldest open PR: 2021-02-18. | VERIFIED, API search. Total re-checked by us. |
| Licence | MIT, "Copyright (c) 2024 AI4Finance Foundation Inc." The README adds a trademark notice: the FinRL name and logo belong to FinRL LLC. | VERIFIED, RAW LICENSE and README. Licence re-checked by us. |
| Python versions | `setup.py` classifiers list 3.7 to 3.12. `python_requires` is ">=3.7". `pyproject.toml` says `^3.7`. **Installs on 3.12: NOT VERIFIED** (the agent may not install). | VERIFIED, RAW |
| CI | One nightly workflow runs pytest in a Docker image. No Python version matrix. | VERIFIED, RAW `.github/workflows/test.yml` |
| Activity trend | 37 commits since 2026-08-15. 46 since 2026-05-15. Mostly small fixes from outside contributors. Merges go through GitHub's web merge, so no maintainer can be named. No merge since 10-25. PR #1485 opened 2026-11-13. Since 2026-08-01: 9 issues opened, 8 closed. | VERIFIED, API |

#### Main features

- Pipeline: download data, add indicators, train agents, backtest, paper-trade. Agents: A2C, DDPG, PPO, TD3, SAC (via SB3), plus ElegantRL, RLlib and a "fasttd3" agent (VERIFIED, file tree and README).
- Environments: stock trading, portfolio allocation, portfolio optimisation, crypto (VERIFIED, file tree).
- Features (`finrl/meta/preprocessor/preprocessors.py`, `FeatureEngineer`): stockstats indicators, VIX and a "turbulence" index (VERIFIED, RAW).
- Reporting: `finrl/plot.py` uses pyfolio tear sheets (VERIFIED, RAW).
- Downloaders: Yahoo, Alpaca, WRDS, ccxt and others (VERIFIED, README table). Alpaca paper trading (`finrl/meta/paper_trading/alpaca.py`).

#### Data and asset support

| Question | Answer | Status |
|---|---|---|
| Options | **No.** No options environment or option data processor in the file tree. | VERIFIED, git tree |
| Options in issues | #110 (closed 2021) was answered by pointing to FinRL-Meta. #1394 ("derivative strategy gen?") is open with 0 comments. #1386 (a user-proposed SPY options tool) is open and not in the tree. | VERIFIED, API |
| Intraday | Downloaders list 1-minute sources. The 2026 tutorial and the main environment run on daily bars. | VERIFIED, README and example scripts |
| Point-in-time | Partly. Dow membership handling added Oct 2026. A trailing 252-day window is used for turbulence. | VERIFIED, commits and `calculate_turbulence` |
| Input format | A long pandas frame: `date, tic, open, high, low, close, volume` plus indicator columns. | VERIFIED, README and env code |

#### Fit with our app

| Area | Fit | Reason and our file |
|---|---|---|
| Backtesting engine | No | A daily-bar stock env with no chain, expiry or spread model. Our `research/backtest.py` `Backtester` and `option_book_replay.py` stay. |
| Metrics and reporting | No | pyfolio stats are weaker than our `compute_metrics`, `wilson_interval` and `deflated_sharpe` (`trials.py`). |
| Learning loop and tuning | No | The RL reward is the change in portfolio value. No 30-sample floor, no human promotion step. Our `parameter_tuner.py` proposes only. The agent did not read `hyperparams_opt.py`, so no claim about it. |
| Signal or feature generation | Partly (idea only) | The turbulence index is a Mahalanobis distance of returns against a 252-day covariance. It needs a basket, and TSLA is one name. It could feed `research_daily.py` as a regime label. |
| ML model training | No | SB3/ElegantRL need torch. We have about 6 weeks of chain snapshots. Far too little to train a policy. |
| Dashboard | No | None exists. It only draws matplotlib plots. |

#### Ways to use it

| Option | What we would do | Our files | Effort | Main risk |
|---|---|---|---|---|
| A) Dependency | Add `finrl`, run its environment on TSLA bars. | `pyproject.toml`, new research script | L | `setup.py` installs all of `requirements.txt`: ray, SB3[extra], sb3-contrib, elegantrl, TA-lib, swig, selenium, wrds, ccxt, sphinx, SQLAlchemy and more (VERIFIED, RAW). It breaks "torch optional". Two dependency lists exist and differ. Unproven on 3.12. |
| B) Copy the idea | Re-code the turbulence formula in numpy/pandas as a TSLA-only regime feature. Keep the MIT notice if code is copied. | `research/research_daily.py` | S | Weak evidence it helps. It adds one more tested hypothesis, which feeds `deflated_sharpe` trial counting. |
| C) Skip | Nothing. | none | none | We lose nothing that we lack today. |

#### Risks and conflicts with our rules

| Rule | Finding | Status |
|---|---|---|
| (a) None, not zero | **Conflict.** `calculate_turbulence` starts with `[0] * 252`. The tutorial baseline uses `fillna(0)`. The env skips a trade when price is not above 0. | VERIFIED, RAW |
| (b) Next-bar fill | **Conflict.** `step()` reads day t's close and indicators, trades at the same close (`state[index+1]`), then moves to day t+1. | VERIFIED, `env_stocktrading.py` |
| (c) Fees and pessimism | **Conflict.** Only a flat percent cost (tutorial: 0.001). No spread or slippage input in that file. No option fees. | VERIFIED |
| (d) Point-in-time | Partly met. The trailing window excludes the current day. The issue is the same-bar fill in (b). | VERIFIED |
| (e) 30 observations | **Conflict.** A policy trains on all data with no sample floor. | VERIFIED |
| (f) Model never sets price or size | **At risk, directly.** The agent's action output is the share count (`actions * hmax`). A policy sets size by design. It could only fit as an offline hypothesis proposer. | VERIFIED, env code |
| (g) Tiers never blended | **Conflict.** No provenance concept. | VERIFIED (absence in file tree) |
| (h) Read-only dashboard | None found. There is no dashboard. | VERIFIED |

Other risks: the default install is heavy. Licence risk is low (MIT), but the FinRL name is a trademark, so we must not use it for our own product. The release is 8 months old while master has moved. Pins like `importlib-metadata<=8.5.0` may clash with our environment.

#### What the repo's own materials show on results

- The 2026 tutorial trains on 2014-01-06 to 2025-12-31 and tests on 2026-01-01 to 2026-03-20 (`finrl/config.py`). That is one window of about 11 weeks on Dow 30 daily bars.
- It compares five agents against mean-variance optimisation and the DJIA index.
- The README prints no performance numbers (VERIFIED). The agent read only the first part of the arXiv:2011.09607 abstract and saw no profit figures.
- The 2026 backtest compares only against an equal-weight Dow basket and the DJIA. It shows no test of out-of-sample decay.
- The SingleStockTrading doc warns that too many training steps risks overfitting.
- No result in this repo is on options. Evidence for any edge is weak. None is claimed.

#### Verdict reasoning

FinRL has no options support, fills on the same bar and sets trade size from a model. It breaks our rules (b) and (f). The only reusable item is the turbulence-index idea. Our own `Backtester` and `compute_metrics` already do the rest better.

#### NOT VERIFIED

- Whether `pip install` works on Python 3.12, and the real install size.
- Which branch `pushed_at` 2026-11-03 refers to.
- Who the maintainers are and how fast they respond.
- The content of `hyperparams_opt.py`. Whether `clean_data` fills missing values forward.
- The full arXiv abstract and the numbers in the papers (only the first part of one abstract was read).
- The FinRL-Meta options environment (known only from a 2021 comment on issue #110).
- Full docs and tutorial results (a few docs files only).
- The pyfolio-reloaded licence.

### 3. stefan-jansen/machine-learning-for-trading

**Verdict: BORROW IDEA. Confidence: medium.** The agent verified metadata, the README, file lists and some notebook lines. It only sampled notebook internals and ran nothing.

Fetch date 2026-11-14 (agent's clock 2026-11-15 04:54 UTC), unauthenticated, from api.github.com and raw.githubusercontent.com.

#### What it is

The typed name `stefan-jansen/machinelearning-for-trading` returns HTTP 404 (VERIFIED). The real repo is **stefan-jansen/machine-learning-for-trading**. It is the code companion to the book "Machine Learning for Trading, 3rd Edition". It holds 27 chapter folders of Jupytext notebooks and 9 case studies (VERIFIED, README.md). **It is a book companion, not a library.** We judge it as a source of ideas and worked examples, not as a dependency.

Related repos: the same author runs the `ml4t` org (`ml4t/backtest`, `ml4t/diagnostic`, `ml4t/engineer`, `ml4t/live`, all MIT) and keeps `zipline-reloaded`, `pyfolio-reloaded` and `alphalens-reloaded` (VERIFIED, api.github.com/users/stefan-jansen/repos and /orgs/ml4t/repos).

#### Health facts

| Item | Value | Status and source |
|---|---|---|
| Stars / forks / watchers | 21,819 / 5,785 / 382 | VERIFIED, API. Stars and forks re-checked by us 2026-11-14 23:57 ET. |
| Last commit | 2026-11-13 01:57 UTC ("Fix generated research series and December workshop links"). Many recent commits are automated README refreshes from the Maven schedule. | VERIFIED, /commits. `pushed_at` re-checked by us. |
| Latest release | `v3.1.0-artifacts`, 2026-09-20. It ships pre-computed case-study artifacts, not code. Earlier: `v3.0.0-artifacts` (2026-07-24), alpha tags (June 2026), `2.0` (2021-02-27). | VERIFIED, /releases |
| Latest code tag `v3.0.0` | Date not checked | NOT VERIFIED |
| Open issues / PRs | 0 / 0 (336 issues in total, all closed) | VERIFIED. Open count re-checked by us. |
| Licence | Code is MIT. Book text is "© 2026 Stefan Jansen. All rights reserved". `data/equities/market/sp500/daily_bars.parquet` is © AlgoSeek. | VERIFIED, LICENSE and README.md. API licence re-checked by us. |
| Python (env files) | Main `pyproject.toml`: `>=3.14,<3.15`. The Docker `ml4t` image installs Python 3.14. `envs/py312/pyproject.toml`: `>=3.12,<3.13`, a side image for a few packages only. | VERIFIED, raw pyproject files |
| Activity trend | Dormant on `main` from 2023-03-05 to mid-June 2026. The 3rd-edition release came 2026-06-19. 194 commits from 2026-05-15 to 2026-08-15, and 608 from 2026-08-15 to now. One author dominates (1,081 contributions). | VERIFIED, /commits, /contributors, /releases |

The 2nd edition is on the `second-edition` branch. The README says the book has not launched yet. Launch status: NOT VERIFIED.

#### Contents map

Tags: BT backtesting, OPT options or volatility, ALPHA alpha factors or features, RISK risk metrics, ML ML for signals, RL reinforcement learning, EVAL strategy evaluation. All rows VERIFIED from README.md.

| Ch | Topic | Tags |
|---|---|---|
| 1 | Process is the edge, regime detection, evidence boundary | EVAL |
| 2-5 | Data universe, microstructure (ITCH, LOB), point-in-time SEC data, synthetic data | none |
| 6 | Research framework, cost model, walk-forward CV | EVAL |
| 7 | Labels (triple-barrier), IC, BH-FDR, DSR, MFE/MAE | ALPHA, EVAL |
| 8 | Price features, calendar and macro | ALPHA |
| 9 | GARCH, HMM, Kalman, HAR volatility | ALPHA, OPT (volatility) |
| 10 | Text features | none |
| 11-13 | Linear, GBM, deep time-series models | ML |
| 14-15 | Latent factors, causal ML | ALPHA, ML |
| 16 | Strategy simulation (vectorized vs event-driven), DSR, RAS | BT, EVAL |
| 17 | Portfolio construction (HRP, Kelly) | none |
| 18 | Transaction costs | BT |
| 19 | VaR/CVaR, exits, MAE/MFE sizing, deep hedging | RISK, RL-adjacent |
| 20 | Strategy synthesis | EVAL |
| 21 | RL: execution, market making, deep hedging | RL, OPT-adjacent |
| 22-24 | RAG, knowledge graphs, LLM agents | none |
| 25-26 | Live trading (IB, Alpaca), MLOps and drift | none |
| 27 | Conclusion | none |

Options appear only in two case studies: `case_studies/sp500_options` (short ATM straddles, daily) and `case_studies/sp500_equity_option_analytics` (IV features for equity selection).

#### Data and asset support

- **Options and IV: yes, but daily only.** AlgoSeek S&P 500 option chains with Greeks, 2017-2021, 634 symbols (VERIFIED, data/README.md). Whether TSLA is in it: NOT VERIFIED.
- **Intraday:** NASDAQ-100 minute bars cover 2020-2021 only (VERIFIED, data/README.md). No intraday option data.
- **Point-in-time:** The README states PIT handling for SEC data (Ch4) and for model-based features (Ch9). The commit log shows look-ahead bugs fixed along the way (see rule (d) below).
- **Cost:** AlgoSeek archives are free with no account (14.1 GB options zip, converted by script). The README says AlgoSeek keeps its rights. Redistribution terms: NOT VERIFIED.

#### Fit with our app

| Area | Fit | Reason and our target |
|---|---|---|
| Backtesting engine | No | The case-study README says the shared `ml4t-backtest` engine does not model paired option legs or daily option-premium MTM. Our `Backtester` (`research/backtest.py`) already enforces next-snapshot fills. Compare conventions only. |
| Metrics and reporting | Partly | We already have `deflated_sharpe`, `minimum_backtest_length`, `sharpe_estimate_variance` (`trials.py`), `wilson_interval` and `compute_metrics` (`metrics.py`). A grep of `src/tbot` found no CSCV/PBO and no BH-FDR (re-run by us 2026-11-14 23:57 ET: zero hits). `ch16/12_dsr_validation.py` has CSCV helpers (`cscv_sharpe_matrices`). `ch16` notebook 11 can cross-check `sharpe_estimate_variance`. |
| Learning loop and tuning | Partly | `ch07/04` and `ch19/03` calibrate take-profit and stop levels from MAE/MFE percentiles. This could inform `parameter_tuner.py` (`propose_nudge`) and `ExitLadder` in `intraday_exit_replay.py`. The 30-observation gate stays ours. |
| Signal or feature generation | Partly | The `sp500_options` features (VRP, IV surface, skew, term structure) are daily and cross-sectional. Our own ledger (T05, T08) already found no surviving options signal. |
| ML model training | No | Our sample is far too small. Rule (e) also blocks it. |
| Dashboard | No | Nothing to connect to (rule h). |

#### Ways to use it

- **A) Dependency: not applicable.** It is notebooks. The main env needs Python 3.14 and we run 3.12. We would not import it.
- **B) Copy an idea or formula.** Effort S to M. Code is MIT, so keep the notice. Book text is all rights reserved, so do not copy prose. The formulas are public (Bailey and López de Prado), so re-derive them. Files: `src/tbot/research/trials.py` and `metrics.py` for a CSCV/PBO helper or BH-FDR, and possibly `intraday_exit_replay.py` for MAE/MFE calibration. Main risk: re-implementing without tests, or importing the book's assumptions (daily data, flat fees).
- **C) Skip.** Effort zero. Risk: we miss CSCV/PBO and the MAE/MFE method.

Most useful notebooks (VERIFIED to exist, sampled only):
1. `16_strategy_simulation/12_dsr_validation.py`: DSR plus CSCV overfitting probability.
2. `16_strategy_simulation/11_sharpe_ratio_inference.py`: Sharpe standard error and the history a Sharpe needs.
3. `07_defining_the_learning_task/07_multiple_testing.py`: BH-FDR and HAC p-values (we use Holm).
4. `19_risk_management/03_position_sizing_mae_mfe.py` and `07_defining_the_learning_task/04_maximum_favorable_adverse_excursion.py`: TP/SL from excursion percentiles.
5. `case_studies/sp500_options/README.md` and `01_feasibility_analysis.py`: option cost as a share of premium. This echoes our ledger findings T04 and T06. `16_strategy_simulation/01_backtest_first_principles.py` is a next-open fill template.

#### Risks and conflicts with our rules

| Rule | Finding |
|---|---|
| (a) None, not zero | Not checked across notebooks (NOT VERIFIED). `ch16/01` uses `forward_fill` on missing prices (line 193, VERIFIED). Conflicts with (a) unless gated. |
| (b) No same-bar fills | `ch16/01` fills at the next open (VERIFIED). `ml4t/backtest` offers "same-bar or next-bar fills" as a setting, and its README shows same-bar close fills to match VectorBT (VERIFIED). The options case study sets `entry_time: friday_close` (VERIFIED, `config/setup.yaml`). That reads like a same-session fill. The exact entry-price timestamp: NOT VERIFIED. |
| (c) Fees, pessimistic fills | `ch16/01` uses a flat fee and says "no impact and no slippage ... optimistic" (line 906, VERIFIED). Not pessimistic enough for us. |
| (d) Point-in-time | The book stresses it, but look-ahead fixes exist: #378/#379 (Viterbi and regime look-ahead, 2026-07-17), #1161 (fundamentals dating, 2026-10-13), #1176 (yield-curve availability lag, 2026-10-31). All VERIFIED issue titles. Treat any borrowed code as unaudited. |
| (e) 30-observation floor | Not enforced. The options case study uses 2 CV folds (VERIFIED). We would add our `MIN_SAMPLE` gate to anything we copy. |
| (f) Model proposes, code computes | No conflict for the borrowed items. Ch22-24 use LLM agents. We would skip them. |
| (g) Tier blending | Their data are daily end-of-day vendor chains. That is a different tier from our recorded snapshots. Never merge them. |
| (h) Read-only dashboard | None found. |

Evidence is weak for our use. The sample strategy sells weekly ~30-day straddles on index constituents, held to expiry. That is not intraday long-premium TSLA. Their own README cites a paper saying no option anomaly survives realistic costs (VERIFIED). No edge or profit is claimed.

#### Verdict reasoning

The book offers a few audit tools we lack (CSCV/PBO, BH-FDR, MAE/MFE calibration). Its cost-versus-premium framing agrees with our ledger. It gives us no options engine, no intraday option data and no TSLA evidence.

#### NOT VERIFIED

- Whether TSLA is in the AlgoSeek options set, and its date coverage.
- AlgoSeek terms beyond the README statement.
- The exact entry-price timestamp in the options HTM backtest, and same-bar behaviour in any notebook beyond `ch16/01`.
- None-versus-zero handling across the notebooks.
- Whether the notebooks run on Python 3.12 (the main env pins 3.14).
- The `v3.0.0` tag date and the book's launch status.
- The correctness of any formula in the notebooks (not compared line by line with `trials.py`).
- The two commit-count windows before 2026-05-15 (the paginated API showed 0-1 commits; not listed).
- Whether the `ml4t` org libraries model options (the case-study README says its shared engine does not).
- The GitHub API rate limit was nearly used up, so some checks stayed shallow.

### 4. polakowo/vectorbt (open-source edition)

**Verdict: SKIP. Confidence: medium.** The facts about the code are verified. The agent did not run it. It did not check whether minute-bar studies work.

Tags: VERIFIED = checked at the cited URL on 2026-11-14 (the agent's system clock read 2026-11-15 04:54 UTC, which is 23:54 ET on 14 Nov). NOT VERIFIED = not checked. "Raw" = https://raw.githubusercontent.com/polakowo/vectorbt/master/. "API" = https://api.github.com/repos/polakowo/vectorbt.

#### Repo name check

- `polakowa/vectordb` returns HTTP 404 (API and web). `polakowa/vectorbt` also returns 404. VERIFIED.
- The account `polakowa` (id 100096025) is a different user. Its only public repo is the profile-config repo `polakowa/polakowa`. VERIFIED.
- The real project is `polakowo/vectorbt` (Oleg Polakow). The operator's spelling is a typo. The agent treated it as the intended repo and said so.

#### What it is

A Python toolkit for vectorised trading research. It is built on pandas, NumPy and Numba, with an optional Rust engine. It runs large parameter sweeps over spot-style price series (VERIFIED, Raw README.md). The README calls it the "open-source community edition" of the paid, closed VectorBT PRO (VERIFIED). The repo description is marketing ("unfair advantage"). It is not evidence of any edge.

#### Health facts

| Fact | Value | Status and source |
|---|---|---|
| Stars / forks | 9,851 / 1,304 | VERIFIED, API |
| Last push | 2026-11-11 17:29 UTC | VERIFIED, API |
| Latest release | v1.2.1, 2026-11-11 | VERIFIED, API/releases/latest |
| Release cadence | v0.28.4 2026-01-26; v0.28.5 2026-03-26; v1.0.0 2026-04-22; v1.1.0 2026-07-05; v1.1.1 2026-09-26; v1.1.2 2026-10-09; v1.2.0 2026-10-19; v1.2.1 2026-11-11 | VERIFIED, API/releases |
| Open issues / PRs | 109 issues, 18 PRs (the API figure of 127 is the sum) | VERIFIED, API/search/issues |
| Newest open issue | Created 2025-12-30 | VERIFIED, same search |
| Licence | "Apache 2.0 with Commons Clause" (Raw LICENSE.md). The GitHub API shows NOASSERTION. The README badge says "Fair Code". Two names for one licence. | VERIFIED |
| Python support | `requires-python >=3.11,<3.15`. CI matrix runs 3.11 to 3.14 on Linux, Windows, macOS. | VERIFIED, Raw pyproject.toml and .github/workflows/tests.yml |
| Dependency floors | numpy>=2.4.6, pandas>=3.0.3,<4, numba>=0.66, plus scipy, plotly, scikit-learn, ipywidgets, anywidget and others | VERIFIED, Raw pyproject.toml |
| Our lock | numpy 2.5.3, pandas 3.0.6, scipy 1.18.1. numba and llvmlite absent. | VERIFIED by agent in our `uv.lock`, and re-checked by us on 2026-11-14 (numpy, pandas, scipy lines) |
| Maintainer trend | Active. Commits on 2026-11-03, 11-07, 11-08, 11-09, 11-11. Many merged PRs come from outside contributors. | VERIFIED, API/commits |

Maintenance status (VERIFIED):
- The open-source repo is not in maintenance-only mode. It gets frequent fixes. v1.2.1 has mostly fixes and some performance work.
- New features go to PRO. The README says PRO adds "over 100 other features" with "new features added weekly".
- The upgrade page says PRO is a membership. Individual memberships cover non-commercial use only (https://vectorbt.dev/getting-started/upgrade/).
- Whether it installs and runs on our Python 3.12 setup: NOT VERIFIED. CI runs 3.12 and our lock already meets the numpy and pandas floors.

#### Main features (open-source only)

- `Portfolio.from_signals`, `from_orders`, `from_order_func`, `from_holding`, `from_random_signals` (VERIFIED, https://vectorbt.dev/getting-started/features/).
- Parameter grids by broadcasting, for example `MA.run_combs` over 10,000 window pairs (VERIFIED, README).
- Built-in indicators (MA, RSI, MACD, Bollinger, Stochastic) and `IndicatorFactory`. Optional TA-Lib and pandas-ta wrappers.
- Stats, trades, drawdowns and returns accessors: Sharpe, Sortino, Omega, Calmar, value-at-risk and a `deflated_sharpe_ratio` (VERIFIED, Raw returns/accessors.py).
- Basic range, rolling and expanding splitters. Walk-forward is a manual loop. The docs say the splitters do not prevent leakage (VERIFIED).
- Labels (`LEXLB`) that use future data (VERIFIED). Plotly charts. Telegram and scheduling helpers.
- PRO-only, so absent: limit orders, leverage, contract multipliers, stop ladders, a portfolio optimizer, built-in cross-validation (VERIFIED, upgrade page).

#### Data and asset support

- **Options: no.** No contracts, expiries, strikes or Greeks. No chain objects appear in the module list of 90+ source files (VERIFIED, API git tree). The docs do not mention options. The contract multiplier is PRO-only (README). This agrees with note 31 in `docs/research/backtesting-tsla-option-strategies-with-zero-paid-data.md`, which was weak evidence at the time and is now backed by the file list and the PRO feature list.
- **Minute data:** NOT VERIFIED. README and doc examples use daily bars.
- **Fees and slippage:** `fees` (a fraction), `fixed_fees` (a flat amount per order) and `slippage` (a fraction) exist (VERIFIED, Raw portfolio/base.py). Defaults are 0.0 for all three (VERIFIED, Raw _settings.py), so we would have to set them on every call. There is no per-contract fee. Order size is not per contract, so we would scale the option price by hand to fake the 100x multiplier (agent's inference).
- **Signal on close, fill on next bar:** no built-in switch. The docs shift signals by one bar by hand, or set the fill `price` to the next open. The default is same-bar fills (VERIFIED).
- **NaN:** an order with a NaN size or price is ignored and is not filled at zero (VERIFIED, Raw portfolio/nb.py `execute_order_nb`). `ffill_val_price=True` is the default (VERIFIED, Raw _settings.py). It carries the last known price forward for portfolio valuation. That is stale-price valuation. It conflicts with rule (a). Indicators leave NaN during warm-up.

#### Fit with our app

| Area | Fit | Reason and our file |
|---|---|---|
| Backtesting engine | No | Spot-style engine with no option model. Cannot replace `src/tbot/research/backtest.py` (`Backtester`, unwired), `option_book_replay.py` or `intraday_exit_replay.py` (`ExitLadder`). It could only run underlying-bar studies, and those are not option results (rule g). |
| Metrics and reporting | Partly | Has Sharpe, Sortino, Calmar and others. Our `metrics.py` (`compute_metrics`, `wilson_interval`, `MIN_SAMPLE=30`) is trade-level and already enforces the 30-sample rule. We gain little. |
| Learning loop and tuning | Partly | A fast sweep could screen thresholds on underlying bars for `learning/parameter_tuner.py` (`propose_nudge`). Cheap sweeps raise the multiple-testing risk. Its `deflated_sharpe_ratio` defaults `nb_trials` to the number of columns in that one run (VERIFIED, Raw returns/accessors.py), so it ignores earlier runs (agent's inference). Our `trials.py` (`deflated_sharpe`, `TrialRegistry`) logs all trials and is the safer tool. |
| Signal and feature generation | Partly | Its indicators duplicate `strategy.py`. Two copies of one indicator invite drift. |
| ML training | No | Only look-ahead labels (`LEXLB`), which break rule (d) if used live. |
| Dashboard | No | Plotly and Jupyter widgets. Our dashboard is read-only FastAPI. |

#### Ways to use it

| Option | What we would do | Our files | Effort | Main risk |
|---|---|---|---|---|
| A) Dependency | Add an optional extra (like the existing `webull` and `kronos` extras). Use it only in offline research scripts on TSLA 1-minute bars. | `pyproject.toml`, `uv.lock`, a new script under `research/` | M | Numba and llvmlite are new heavy dependencies. Floors are numpy>=2.4.6 and pandas>=3.0.3, while our `pyproject.toml` declares pandas>=2.2 and numpy>=1.26. The Commons Clause applies. Defaults charge no fees. |
| B) Copy the idea | Keep our own code. Borrow only the idea of a vectorised grid with a one-bar shift. The deflated-Sharpe formula is already ours (`trials.py`). | `research/` helper at most | S | Do not copy source code verbatim. Re-derive from the papers, to avoid licence entanglement. |
| C) Skip | Spend the time on option-chain replay with our own simulator. | none | none | We lose a fast sweep for underlying studies. |

#### Risks and conflicts with our rules

| Rule | Result |
|---|---|
| (a) Unknown is None | Partly in conflict. NaN orders are ignored (good). `ffill_val_price=True` carries stale prices forward. |
| (b) Fill on next bar | **Conflict.** Same-bar fills are the default. We must shift every signal by hand each time. |
| (c) Fees always charged | **Conflict by default.** Fee and slippage defaults are 0.0. Every call must set them. |
| (d) Point-in-time | Partial. The splitters and labels have no leakage guard. Misuse is easy. |
| (e) 30-observation floor | No built-in guard. A sweep on 6 weeks of data is far below this. |
| (f) Model never sets price or size | None found. |
| (g) Tiers not blended | **Conflict in practice.** Underlying-bar results would sit beside option results unless we label them. |
| (h) Dashboard read-only | None found. We would not use its plotting. |

- **Dependency weight:** Numba and its LLVM runtime (llvmlite), plus plotly, scikit-learn and ipywidgets. The optional Rust wheel `vectorbt-rust` has an unchecked licence (NOT VERIFIED).
- **Licence:** Apache-2.0 plus the Commons Clause bars selling a product or service whose value comes from the software. This is fine for a private paper bot. It is a risk if the bot is ever sold as a service. This is not legal advice.

#### Verdict reasoning

The open-source edition has no option model, no next-bar fill by default and no fees by default. Our bottleneck is about 6 weeks of chain data, not sweep speed. Fast sweeps raise the multiple-testing risk that `trials.py` already guards. Evidence for any edge: none claimed.

#### NOT VERIFIED

- Real install and run on Python 3.12. Whether numba>=0.66 works with numpy 2.5.3. No code was run.
- Behaviour on 1-minute bars. All doc examples are daily.
- Latest CI run status (pass or fail).
- Licence of the `vectorbt-rust` package.
- The body of the PRO terms and pricing. The upgrade page gives no prices.
- Whether the Commons Clause "Sell" test applies to our private use.
- Content of the 109 open issues. The agent saw only the titles of the six newest. They covered FX, plotting and leverage. None were about options.
- The README "Fair Code" badge against the LICENSE.md wording: recorded as a contradiction, not resolved.
- Whether v1.0.0 changed any API, and whether older docs still apply.
- Whether the "total profit" outputs in the README are reproducible. They are demos on crypto. No edge is claimed from them.

### 5. ranaroussi/quantstats

**Verdict: BORROW IDEA. Confidence: medium.** Evidence is strong on what the code does. It is weak on whether it installs cleanly with pandas 3.0.6 and numpy 2.5.3. Nothing here claims an edge.

Fetch date 2026-11-14 (agent's clock 2026-11-15 04:54 UTC). API = `api.github.com/repos/ranaroussi/quantstats`. RAW = `raw.githubusercontent.com/ranaroussi/quantstats/main`. The agent did not install or run the library.

#### What it is

The typed name `ranaroussi/qunatstats` returns 404, so it is a typo (VERIFIED). QuantStats is a Python library that takes a **returns series** and computes performance metrics, plots and an HTML tearsheet (README). It is not a backtesting engine. It has no fills, no fees and no data model.

#### Health facts

| Fact | Value | Tag, source |
|---|---|---|
| Stars / forks / watchers | 7,871 / 1,297 / 122 | VERIFIED, API. Stars and forks re-checked by us 2026-11-14 23:57 ET. |
| Last commit | 2026-11-02 (FUNDING.yml only). Last code commit 2026-09-27. | VERIFIED, API /commits. `pushed_at` re-checked by us (2026-11-02). |
| Latest release | v0.0.86, 2026-09-27 | VERIFIED, API /releases |
| Release trend | v0.0.82 to v0.0.86 in 2 days (26-27 Sep 2026). Before that, v0.0.81 on 2026-01-13. | VERIFIED, API /releases |
| Open issues / PRs | 8 issues, 25 PRs (33 total). Some PRs from 2026-10-14 are unmerged. | VERIFIED, API. Total re-checked by us. |
| Licence | Apache-2.0 | VERIFIED, API, LICENSE.txt. Re-checked by us. |
| Python | `requires-python >=3.10`. Classifiers 3.10 to 3.13. | VERIFIED, RAW/pyproject.toml |
| CI | Matrix: Py 3.10-3.13, pandas 2.0.3 / 2.2.3, numpy 1.26.4 / 2.1.3. A separate "latest" job on 3.13. Last main-branch CI run (2026-11-02): success. | VERIFIED, RAW/.github/workflows/test-compatibility.yml and API /actions |
| Our stack | Our `uv.lock`: pandas 3.0.6, numpy 2.5.3, scipy 1.18.1 (re-checked by us). quantstats pins only floors (pandas>=2.0, numpy>=1.24). | VERIFIED, local `uv.lock` |
| Install on 3.12 with pandas 3.0.6 / numpy 2.5.3 | Unknown. Issue #582 and PR #583 report pandas 3.1 matplotlib warnings. | NOT VERIFIED |
| Maintainer trend | One maintainer: 513 commits, then 18, 11 and 4 for the next three. Bursty. External PRs wait weeks. | VERIFIED, API /contributors |
| Data fetch | `yfinance>=0.2.40` is a hard dependency. `_compat.py` does `import yfinance` at package import. `utils.download_returns` and a string benchmark call Yahoo. | VERIFIED, RAW/pyproject.toml, RAW/quantstats/_compat.py |

**Quality signal.** The CHANGELOG for 0.0.82 to 0.0.86 (RAW/CHANGELOG.md) lists many fixes to reported numbers. Examples: the annual risk-free rate was charged on every period; rolling Sharpe used twice the correct risk-free rate; missing data was treated as 0; trade statistics were corrupted across DataFrame columns. Older versions gave wrong numbers. Pin >=0.0.86 at least.

#### Main features

All VERIFIED (README, `stats.py` function list, `reports.py`).
- About 70 `stats` functions: Sharpe, Sortino, adjusted and smart variants, Calmar, Omega, CAGR, VaR/CVaR, tail ratio, ulcer index, Kelly, risk of ruin, probabilistic Sharpe/Sortino, drawdown details, greeks vs a benchmark, rolling versions.
- About 17 plots, and `reports.html` for an HTML tearsheet with embedded SVG charts. The HTML template links to the favicon at qtpylib.io and to quantstats.io.
- Benchmark compare (string tickers use yfinance).
- `montecarlo`: `rng.permutation` of the return array (`_montecarlo.py`). A plain shuffle, not a block bootstrap.
- The README says full documentation is "coming soon".

#### Data and asset support

| Topic | Behaviour | Tag |
|---|---|---|
| Per-trade options P&L | None. It reads periodic returns. The README says win rate, payoff and profit factor count return periods, not trades. | VERIFIED, README |
| Price vs returns detection | A heuristic. Data with min>=0 and max>1 is treated as prices and passed through `pct_change`. A non-negative dollar P&L series would be silently converted. Issue #571 (open) concerns this. | VERIFIED, `utils._prepare_returns`, API /issues |
| NaN | Kept as NaN since 0.0.83. But `download_returns` still does `fillna(0)`. `_prepare_benchmark` does `fillna(0)` after reindex, using `bfill` on benchmark prices. | VERIFIED, `utils.py` |
| Small samples | No 30-point floor found. A grep of `stats.py` found only a `len(returns) < 2` check. Metrics print at any n, with no confidence intervals. | VERIFIED (grep) |
| Intraday | No special handling. The caller sets `periods` (default 252). | VERIFIED, `stats.sharpe` |
| Risk-free rate | Default 0.0 (flatters Sharpe). A scalar is de-annualised as (1+rf)^(1/periods)-1. A Series is allowed, but it is ffilled, then bfilled, then `fillna(0.0)`. | VERIFIED, `utils.to_excess_returns` |
| Annualisation | sqrt(periods). Sharpe uses ddof=1. | VERIFIED |

Unsound on small n (about 30 points or fewer; 6 weeks of data gives about 30 daily points at best):
- Annualised Sharpe, Sortino, Calmar and CAGR. A 6-week return is scaled to a year.
- Probabilistic Sharpe (PSR). It uses sample skew and kurtosis. Its benchmark Sharpe is 0, with no correction for number of trials.
- VaR, CVaR and tail ratio (a 5% tail of 30 points is 1 or 2 points).
- Kelly and risk of ruin.
- Win rate, payoff and consecutive-run counts (no interval).
- Monte Carlo. By code read (not run), permuting returns leaves the mean, the std and the compounded end value unchanged. Only the path and drawdown vary. So `montecarlo_sharpe` should be near-constant. NOT VERIFIED by execution.

#### Fit with our app

| Area | Fit | Reason and our file |
|---|---|---|
| Backtesting engine | No | No fills, fees or option model. Replaces nothing in `research/backtest.py` (unwired) or `option_book_replay.py`. |
| Metrics and reporting | Partly | See the comparison table below. Connects to `metrics.py` `compute_metrics` and `trials.py` `deflated_sharpe`. |
| Learning loop and tuning | No | Descriptive only. `learning/parameter_tuner.py` needs gating by n. |
| Signal or features | No | It has none. |
| ML training | No | It has none. |
| Dashboard / report file | Partly | Output is HTML, but `research_daily_report.py` reads JSON only. It would need a separate static file. |

Metrics comparison (VERIFIED by the agent reading `metrics.py`, `trials.py` and `stats.py`):

| They have, we lack | We have, they lack |
|---|---|
| Sortino, Calmar, Omega, ulcer, CVaR, tail ratio | `MIN_SAMPLE=30` floor, with None below it |
| Autocorrelation-penalised "smart" Sharpe | Wilson CI on win rate, bootstrap CI on expectancy |
| Rolling stats, drawdown-period table, HTML charts | N-trials counter, deflated Sharpe, expected-max noise Sharpe, minimum backtest length |
| PSR (benchmark 0, no trial count) | Provenance tiers (R/Q/T/M), cost_share, per-trade fees |

Observation on our own code, **re-checked by us 2026-11-14 23:57 ET** (`src/tbot/research/metrics.py` lines 180-181): our Sharpe is `mean(pnls) / pstdev(pnls) * sqrt(252)` over per-TRADE P&L. That assumes one trade a day, and it uses ddof=0. quantstats uses ddof=1 on periodic returns. This is an observation, not an audit.

#### Ways to use it

| Option | What we do | Files | Effort | Main risk |
|---|---|---|---|---|
| A) Dependency, offline report | Add an optional extra (like `kronos`). Build a daily-return series from the ledger (drop missing days, never fill 0). Write a static HTML file beside the research_daily JSON. | `pyproject.toml`, `uv.lock`, one new script, optionally a step in `research_daily.py` (not read in full) | M | Adds matplotlib, seaborn and yfinance to a lean stack. All metrics show with no n-gate. Wrong-number history. Could also be dev-only, as a cross-check for our formulas. |
| B) Borrow formulas | Write about 30 lines each for Sortino, ulcer, CVaR, autocorrelation penalty and a block-bootstrap drawdown. Gate each by `MIN_SAMPLE`. | `metrics.py` (`Metrics` fields), `tests/` | S each | Copying code needs Apache NOTICE entries. Re-implementing from the public maths avoids this. |
| C) Skip | Nothing. | none | none | We lose a few drawdown and risk views only. |

#### Risks and conflicts with our rules

- (a) Conflict if we use `download_returns`, `to_prices` or the `rf` fillna(0.0). The price-vs-returns heuristic can also misread dollar P&L. None if we pass clean returns ourselves.
- (b) None. It has no fill logic. The rule stays on our return construction.
- (c) None. It charges no fees, so fees must be inside our returns. Default rf=0 flatters Sharpe.
- (d) Minor. A benchmark reindexed with `bfill` and an rf `bfill` can use a later value. Only if we pass a benchmark or an rf Series.
- (e) Conflict. No 30-observation floor, so it needs a gate wrapper.
- (f) None found. No model component in the files read.
- (g) None. It knows nothing of tiers, so we must run each tier separately.
- (h) None found. It writes HTML offline. The dashboard could still serve it read-only. The template has two external links.
- Weight and licence: Apache-2.0, low risk. It hard-imports yfinance and matplotlib at `import quantstats`. Yahoo data is personal-use only, per our own research doc. That matters only if a download function is called.
- Maintainer risk: one maintainer, bursty, 25 open PRs.

#### Verdict reasoning

It is a reporting layer over daily returns. We have no daily-return history long enough for it. It adds no engine, no n-gate and no trial correction. Copy a few risk-metric ideas into `metrics.py` behind `MIN_SAMPLE`. Skip the dependency for now.

#### NOT VERIFIED

- Install and run on Python 3.12 with pandas 3.0.6 and numpy 2.5.3.
- Whether import is free of network calls (code read only).
- Numeric correctness of any metric.
- Whether the open PRs fix issues that matter to us (titles only).
- The Monte Carlo constant-Sharpe point (read from code, not executed).
- yfinance transitive dependencies, and its and Yahoo's current terms.
- PyPI parity and download counts (GitHub-only rule).
- How `research_daily.py` runs its steps (only the header of `research_daily_report.py` and `docs/research/research.md` were read).
- Star and issue counts came through unauthenticated API calls and may drift.
