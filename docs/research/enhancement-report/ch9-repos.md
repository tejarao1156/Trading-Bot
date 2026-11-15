# Chapter 9. The five repos: what each can and cannot add to our TSLA options bot

Date: Sun 15 Nov 2026 (market closed). Report only. No code, setting or dependency changes. No item claims an edge or a profit. A fix to measuring code changes what we report, not what we earn.

**Tags.** [V] verified and confirmed by a challenge report. [V-R] verified by the stage-2 author only, not re-checked. [NV] not verified. **Tiers.** T1 our data. T2 primary source. T3 secondary source. T4 reasoning. **Source names.** R1 to R5 are the stage-2 repo reports. C1 to C6 are the challenge reports. "C5 C04" is report C5, row C04. "§4" is a section of CLAUDE.md. "WP" is its Working practice.

All items are offline or record-only. None touches an order path (C5 section 5). All keep our rules: paper only, shadow first, 30 independent observations, recorded and modelled data apart, dashboard read-only, prod pinned.

## 1 Answer first

1. All five repos get SKIP as a dependency. No ADOPT. None can backtest TSLA options as we trade them. Four hold no option model at all. The ml4t option case studies cover daily S&P 500 straddles; TSLA in their data [NV] (C5 C01, C02, C35, C67).
2. Final ranking: 1 quantstats, 2 ml4t book repo, 3 qlib, 4 vectorbt, 5 FinRL. The 14 Nov scan ranked ml4t first. The challenge moved it.
3. What survives is design ideas that we write ourselves: a session-unit Sharpe (R1, R3, R4, R5 agree), a mean-form ulcer index, a read-only excursion study on 2,319 stored path rows, one as-of reader, a sweep protocol with an honest trial count.
4. The biggest finding from the quantstats review: money and return disagree. Money grew +$1,078 from 21 Sep to 13 Nov, net of $1,000 of deposits. Time-weighted growth is -3.6% [V] (C6 F4, C3 C59, C3 C60).
5. FinRL turbulence on TSLA was tested: 32 flags, each a move of 8.6% or more. It adds nothing beyond "today was a big move" [V] (C5 C30, C4 C32, C4 C33). Drop it.
6. Three defects in OUR code showed up, all latent: the per-trade Sharpe unit, the `starting_equity=2000.0` default, the `TrialRegistry` file write [V] (C1 C25, C1 C22, C3 C47). No live decision depends on them today.
7. 14 statements in `docs/research/research.md` need correction, plus one more from stage 2 (section 4). Four first-scan borrow items are DROPPED.
8. Of 56 stage-2 IDs: 21 DO, 17 STUDY, 18 SKIP; 12 CHANGED by the challenge, 44 SURVIVED. Three NEW (REPO-1 to REPO-3).

## 2 The five repos at a glance

| Typed name | Real name and URL | Commit read | Licence (quote) | Health facts (corrected) | What it is | FINAL verdict | Confidence and why |
|---|---|---|---|---|---|---|---|
| micospft/qlib | `microsoft/qlib` https://github.com/microsoft/qlib | `5435523` (8 Oct 2026) | "MIT License / Copyright (c) Microsoft Corporation." [V] | 57,118 lines in `qlib/`, 50 test files, classifier "Alpha", official data "disabled temporarily" [V] (C5 C18). 512 open issues and PRs [V-R]. Install on 3.12 and pandas 3 [NV] | Cross-sectional stock forecasting platform. Long-only. No option concept | SKIP (one weak idea: R1-1) | High on SKIP: no short leg, no expiry, wrong fee shape (C5 C01, C02, C04). Low weight on the idea |
| AI4Finance-Foundation/FinRL | same. https://github.com/AI4Finance-Foundation/FinRL | `7e98df4` (25 Oct 2026, merge of PR #1467) | "The MIT License (MIT) / Copyright (c) 2024 AI4Finance Foundation Inc." The licence "does not grant any right to use the FinRL name" [V] | Ensemble raises `KeyError` at HEAD since PR #1447 merged 22 Sep (authored 14 Sep) [V] (C5 C24, C23). 17 test files, none runs the ensemble [V] (C5 N5). Two "empty" folders hold `actor.pth` and `recorder.npy` [V] (C5 M5). Install on 3.12 [NV] | Teaching toolkit for daily-bar stock RL. The action is a share count | SKIP | High: no options, same-bar fills, a model sets size (§3), turbulence tested and dropped |
| stefan-jansen/machinelearning-for-trading (404) | `stefan-jansen/machine-learning-for-trading` https://github.com/stefan-jansen/machine-learning-for-trading | `457a6f9` (12 Nov 2026) | "Code: MIT License . Book content: (c) 2026 Stefan Jansen. All rights reserved." AlgoSeek file "(c) AlgoSeek" [V] | API size 1.23 GiB. 27 chapter folders, 9 case studies. Main env needs Python ">=3.14,<3.15"; we run 3.12 [V] (C5 C66) | Book companion with notebooks. Not a library. Option case studies: daily S&P 500 data, 2017 to 2021 | BORROW IDEA (method only) | Medium. Formulas check out. PBO and BH add little at our size (G10) |
| polakowa/vectordb (404) | `polakowo/vectorbt` https://github.com/polakowo/vectorbt | `9ac1b69` (11 Nov 2026), v1.2.1 | "Apache 2.0 with Commons Clause". "the License does not grant to you, the right to Sell the Software". The `vectorbt-rust` wheel has the same licence [V] (C5 C43) | 63,384 lines, 18 required packages [V] (C5 C46). numba is not in our `uv.lock`; numba 0.68.1 needs numpy<2.6 [V] (C5 C45). MAE, MFE, purged CV, multipliers are PRO-only [V] (C5 C42) | Numba sweep engine for price arrays. No option, no calendar | SKIP (one weak idea: R4-5) | Medium-high. Defaults fake edges (section 3.4). Licence limits a sold service |
| ranaroussi/qunatstats (404) | `ranaroussi/quantstats` https://github.com/ranaroussi/quantstats | `d1a214f` (2 Nov 2026), v0.0.86 | "Apache License, Version 2.0" (`LICENSE.txt`); `license = "Apache-2.0"` [V] | 78 public functions [V] (C5 C47). Last code commit 27 Sep. 25 open PRs, 0 merged [V] (C5 C53). CI green, no pandas 3.0.x in the matrix [V] (C5 C61). Works with pandas 3.0.6 [NV] (C5 C62) | Reporting library for one returns series. No engine, no floor | BORROW IDEA (reporting design; formulas re-derived by us) | Medium. High on SKIP as a dependency: five wrong metrics, `yfinance` import |

## 3 One section per repo

### 3.1 qlib

**What it really is.** A platform for ranking many stocks at once. One value per instrument per bar. Long-only: source line `exchange.py:900` reads "make the trading shortable". A sale is clipped to the held amount. A negative amount raises an error [V] (C5 C01). Greps for strike, expiry and greeks find only cache code [V] (C5 C02).

**What to take.**

| ID | What | Tier | Status | Rule |
|---|---|---|---|---|
| R1-1 | One as-of reader for recorded journals. Key is a full aware instant. Unknown time gives `None`, never "period end + 45 days" (qlib's own mistake, C5 C10). Merge the two near-copy bar-journal readers | T2 qlib `pit.py`. T1: no settings history, one row per key [V] (C2 C2-41). Near-copy claim [V-R] | SURVIVED | §1, §2, §5 |
| R1-2 | A new chain label is the replay's net P&L from the first fill observation. Never mid-to-mid. qlib's label matches its fills only because every example sets `deal_price: close` [V] (C5 C13) | T2 | SURVIVED | §5, WP |
| R1-6 | Rank correlation across the contracts of one chain snapshot. Unit is the session. Expect a null. (The first-scan IC and lag-check idea is DROPPED: G01.) | T2 definition, T4 use | SURVIVED (C5 RC2) | §4, §5 |
| R1-3 | Purged walk-forward helper. `purge` has no default | T1 | CHANGED: the W3 and M3 code is not gone. It survives in two session transcripts. Restore it, do not rebuild [V] (C3 C51) | §5 |

**What to avoid (confirmed).**
- A missing, NaN or at-most-1e-8 deal price becomes the close. A zero bid sells at the last print (C5 C05). A held name with no price keeps its last price, so an expired contract stays on the book (C5 C03).
- `RollingGen` default `trunc_days=None` gives no purge. The examples omit it (C5 C08). Rolling operators use `min_periods=1` (C5 C14).
- The PIT reader is day-inclusive and invents a date (+45 or +90 days) (C5 C10).
- `risk_analysis` uses a 238-day year; its docstring says 252. A `mode="product"` exists that R1 missed (C5 C09, M1). `return` is gross. `PredUpdater` overwrites history (C5 C15).
- Fee is `max(trade value x ratio, min_cost)`: wrong shape for options (C5 C04, C16).

**Licence and dependencies.** MIT. Core dependencies include `mlflow<3.13`, `redis`, `pymongo`, `cvxpy` [V-R].

**Fit with our eight areas.** Buy: model picks names, code sizes equal weight; `only_tradable=False` ranks before it filters (C5 C12). Ours better. Sell: exit is "drop out of top-k"; no stop. Predict: 158 OHLCV(+VWAP) transforms (C5 C11); our 13-feature test found AUC 0.511 to 0.520 [V-R]. Equal. Crash: nothing [V-R]. Spreads: impossible. Self-learning: no purge by default, no floor. Backtesting: gross returns, stale marks. Data: cleaner record layout (R1-1); day-inclusive reader.

### 3.2 FinRL

**What it really is.** A teaching toolkit for daily-bar stock RL. A policy outputs a share count (`actions * hmax`), which breaks §3 [V] (C5 section 2.6). No options code.

**What to take.**

| ID | What | Tier | Status | Rule |
|---|---|---|---|---|
| R2-3 | Count K, the candidates graded in one night, in the 5-trade gate. Log K with each promotion. Ask the operator first: 5 is his dated override of 9 Nov | T4. T1 simulation (C5 C28) | CHANGED: K is 0 today (9 keys, all `insufficient`). Candidates are not independent. No real order is reachable: the three strategies it may touch run in `shadow`; `long_term` is excluded by name and assertion [V] (C3 C06, M3) | §5 |
| R2-6 | Test that every new rolling statistic returns `None` until its window is full | T1: FinRL feeds 0 for 252 days to a policy (C5 C20, C26) | SURVIVED (part of X1-1) | §2 |
| R2-4 | Record each pick, its metric and the next window's outcome, beside a random pick | T4 | SURVIVED, STUDY | §5 |
| R2-2 | Basket turbulence (TSLA, SPY, QQQ) as one record-only field | T3 | SURVIVED, STUDY, low. Blocked: no SPY or QQQ tape on disk (R2 s5, C4) | §2 |

**Tested and dropped: turbulence as a TSLA regime label (first-scan option B).** For one name the index is z squared [V] (C5 C20, C4 C31). On our tape, 32 sessions have `d >= 9` (1.8%). Each moved 8.6% or more (C4 C32, C5 C30). The flag repeats on the next session 3 times in 32. The 32 flags are the same days as the top 32 by absolute return (lift 2.02) [V] (C4 C33). So it adds nothing beyond "today was a big move", and it needs the close that holds that move. Selling at the next open forgoes +3.0 to 3.7% over 5 sessions (n 26) against 1.1 to 1.3% unconditional [V] (C4 C34): a rebound, not a loss avoided. R2's wording "no better than controls 1.46 to 1.54" is wrong (2.03 is above 1.5), but the conclusion stands (C4 C33). Already tested. Add a LEDGER row.

**What to avoid (confirmed).**
- Pandas envs fill on the decision bar's close; the numpy env one bar later (C5 C19).
- Unknown becomes zero: 252 leading zeros, NaN to 0, two forced zeros (C5 C20). `ffill().bfill()` fills series starts from the future (C5 C26). Fundamentals are back-filled by `datadate`: defect confirmed, size of the lead [NV] (C5 C25).
- The ensemble argmax lets a NaN Sharpe win; its printed "Sharpe" is 2 times the daily Sharpe; it cannot run at HEAD (C5 C22, C23). The adaptive threshold is dead code (C5 C27).
- Optuna scores trials on the test env; `hyperparams_opt.py` imports a missing `linear_schedule` (C5 C33).
- `PortfolioOptimizationEnv` commission differs from its paper (arXiv 1706.10059, eq. 14) by up to 25 bp (C5 C21). D12, D18, D21 to D23 [V-R].

**Selection lesson.** Five agents, true annual Sharpe 0.5, 0.4, 0.3, 0.2, 0.0, 63 days. The pick is the true best 0.23, 0.25, 0.31 of the time (error correlation 0, 0.5, 0.9). Its true Sharpe is 0.30, 0.31, 0.34 against a mean of 0.28. It shows 2.61, 1.94, 1.05 on screen [V] (C5 C28, C3 C55). "More rows" is not "more evidence".

**Licence and dependencies.** MIT plus a trademark notice. Never load a torch `.pth`: it is a pickle.

**Fit with our eight areas.** Buy and Sell: no friction gate, no stop; ours better. Predict: no forecast; direction is closed on our data (LEDGER T01, W3 T-D, M3) [V-R]. Crash: tested above. Spreads: nothing. Self-learning: argmax of 5 noisy numbers, no null, no K. Backtesting: same-bar fill, percent cost. Data: zero and back-fill.

### 3.3 ML4T book repo (stefan-jansen/machine-learning-for-trading)

**What it really is.** A book companion of notebooks. Its option case studies sell ATM straddles on S&P 500 names to expiry, on end-of-day data: decision at the Friday close, fill at the next session close [V] (C5 C75). The median stock gives up 11.84% of the straddle premium per round trip: not TSLA, not intraday [V] (C5 C67). Its own text: "Neither resolves a statistically reliable edge" [V-R]. TSLA in its data [NV].

**What to take.**

| ID | What | Tier | Status | Rule |
|---|---|---|---|---|
| R3-10 | Five leakage channels as tests for the replay engine: label horizon, standardiser, setting as of t, survivorship, point-in-time lessons | T3 notebook. T1: `lessons_asof` has no caller [V] (C3 I4-13) | SURVIVED, DO | §5, §1 |
| R3-5 | Drop `sqrt(252)` from `Metrics.sharpe`. Show per-trade Sharpe, its error, trades needed | T1, T4 | CHANGED: latent. Never displayed. Rank-neutral [V] (C1 C25, C3 C61) | §8 |
| R3-1 | Read-only MAE/MFE study on stored paths. Measure on the bid. Quotes older than 60 s never set an extreme. Reader sits outside `src/tbot` | T1: 14 lots, 2,319 rows, 29 Oct to 12 Nov. 62.5% of rows older than 15 s. 11 disjoint windows [V] (C2 C2-23, C5 C72) | CHANGED: no new recorder needed (C4 rec 3). Output is "insufficient" until 30 windows. Exit tuning is closed (LEDGER T03) [V-R] | §5 |
| R3-4 | Promotion gate that is paired, has a minimum effect, and is written before the window | T3 notebook. T1 via X4 F10, corrected: false KEEP at n=5 is 3% to 8% for symmetric or skewed laws, 34% for a ladder-shaped law, about 1% at live win rates [V] (C3 rec 1) | CHANGED: latent; needs the operator | §5 |
| R3-2, 3, 7, 8, 9 | PBO as a labelled report; BH or BHY; K_eff column; rule-based regime tag; record-only drift monitors | T3, T1 | SURVIVED, STUDY, low value | §5 |

**First-scan claim "audit tools we lack: CSCV/PBO and BH-FDR" is overstated.** Our deflated Sharpe equals the notebook form: 0.4572 against 0.4572 [V] (C5 C68, C3 C38). A noise PBO is 0.509 with SD 0.198 and a 5-95% band of 0.18 to 0.84 [V] (C5 C69). Our lab books give 0.17 to 0.48 by metric, all inside the band [V] (C3 C42). The best book's adjusted p is 1.0 under BH or Holm [V-R]. LEDGER M3 already ran PBO 0.10 and a reality check p 0.52 [V] (C3 C71).

**What to avoid (confirmed).**
- `compute_excursions` slides h+1 bars, so the entry bar is inside the window (C5 C63). `compute_pbo` has no NaN check and breaks ties by array order (C5 C64).
- Notebook DSR 0.4572 and library DSR 0.4082 differ on the same inputs (C5 C68).
- `forward_fill()` on missing prices; entry at the entry bar's close in the exit notebook (C5 C77).
- Our MinBTL `2 ln N / SR^2` is an upper bound. The "exact" form is the square of the same approximation. The ratio is 1.86, 1.45, 1.30 at N = 10, 86, 1,034 (C5 C71). The Sharpe standard-error formula runs 7.4 to 7.5% low at n=30 (C5 C70, C3 C45).
- HMM fitted on the whole sample; circular stop calibration [V-R].

**Licence and dependencies.** Code MIT. Book prose and the AlgoSeek file are not ours to copy. Python 3.14 only.

**Fit with our eight areas.** Buy: cost-over-premium method; our live gate is stricter. Sell: excursion method (R3-1). Predict: HAR notebooks; we have the result. Crash: a rule-based tag is worth storing (R3-8); an HMM is not (LEDGER M5, M6). Spreads: nothing; it sells straddles only. Self-learning: rollout-gate structure (R3-4). Backtesting: formulas equal ours. Data: leakage list (R3-10).

### 3.4 vectorbt

**What it really is.** A numba toolkit that runs many strategy variants at once on price arrays. No calendar, option, spread, contract or expiry [V] (C5 C35, C46). It points to PRO for multipliers, purged CV and MAE/MFE (C5 C42).

**What to take.**

| ID | What | Tier | Status | Rule |
|---|---|---|---|---|
| R4-5 | Give every simulated order attempt a status and a reason from a closed list. VBT has 3 statuses and 14 reason codes [V-R] | T1: 7 free-text `note_skip` calls; 63 + 47 UNKNOWN shadow rows with no reason [V] (C3 R4-5, X4-12) | SURVIVED, DO (inside I4-11) | §2 |
| R4-7 | Six design constraints for the end-to-end backtest: the trade is the vector unit; the event loop owns point-in-time; the fill comes from the quote; one copy of the ladder | T1 (code read). No engine exists [V] (C3 I4-11) | SURVIVED, DO | §5, WP |
| R4-2 | Add `record_many`, a family key and one file per family to `TrialRegistry` before any sweep above about 100 cells | T1 | CHANGED: latent (no second writer). "Hours" is wrong: 17 to 20 minutes. Real reasons: stale-writer erasure, higher N for the Lab [V] (C3 C47, C48) | §5 |
| R4-4 | Write the 10-step sweep protocol. Add a hash chain to the registry log | T1 (M3) | SURVIVED, DO. Premise "`replay_tier` admits no chain" [NV] (C3 rec) | §5 |
| R4-3 | Reusable sweep harness: purge, session-block nulls, planted-edge and planted-null checks | T1 (M3 ran once) | CHANGED: restore, do not rebuild (C3 C51). First decide if a sweep above 50 cells is planned | §5 |
| R4-8, R4-6 | Shift signals inside each session in any vector step (conditional). One differential check of `replay_tier` | T1, T4 | SURVIVED (DO conditional; STUDY low) | §1, WP |

**Defaults that fake an edge (confirmed).** Same-bar close fill. Fees and slippage 0. Size is all cash and fractional. A stop fills at the stop price at no cost. The stop reference is the entry bar's close. The vendor's own note on next-open fills plus stops: "you're looking into the future" (C5 C35, C36). `year_freq` is 365 days: Sharpe 1.2035 times high on daily data and 2.31 times on minute bars, against a 252-day year (C5 C37). RSI and MACD default to simple means, not Wilder or EMA (C5 C38). R4's worked RSI and MACD numbers [NV] (C5 C39). Drawdown from returns omits the starting peak: -5.00% against -10.225% (C5 C40). `nb_trials` defaults to the number of columns (C5 C41).

**Corrected.** R4 found no leakage sentence. The docs site says splitters "do not fit a model or prevent leakage automatically" [V] (C5 C44). The first scan was right.

**Licence and dependencies.** A private paper bot is not a "Sell"; a sold bot service might be. Not legal advice [NV]. The README warns that optional dependencies "may be subject to a more restrictive license"; the `full` extra adds 11 packages (C5 M7). Copy no source.

**Fit with our eight areas.** Buy: no contract pick; worse. Sell: optimistic stop model; worse. Predict: its RSI and MACD are other rules; worse. Crash: nothing. Spreads: no atomic legs; worse. Self-learning: DSR formula equals ours. Backtesting: ours better on fills, fees, expiry, tiers. Data: no provenance.

### 3.5 quantstats

**What it really is.** A reporting library over one returns series. No fills, no fees, no floor [V] (C5 C47, R5 s2). Its value to us: it showed how our own record reads under different units.

**What to take.** All of it is our own code: about 177 lines for 8 functions, a plan and not code (C5 C55).

| ID | What | Tier | Status | Rule |
|---|---|---|---|---|
| R5-1 | Headline Sharpe per session, ddof=1, not annualised, with SE and PSR. `None` below 30 sessions | T1 [V] (C5 C58, C3 C56, C3 C57) | CHANGED: latent. Never displayed; the scale cancels in `rank()` [V] (C3 C61) | §2, §5 |
| R5-2 | One session series with an explicit unit: P&L over start-of-day equity plus same-day deposit. A day the bot was blind is `None`, not 0 | T1 [V] (C6 F2) | CHANGED: say "equity", not "base". Capital went $1,000 to $2,000; equity grew 6.6 times | §2 |
| R5-3 | Print money change beside time-weighted return on every record | T1 | CHANGED: time-weighted growth is 0.964 (-3.6%) at the 16:00 close [V] (C6 F4, C3 C59). R5's -2.9% needs another deposit rule (C5 H: 0.971). Per-session-return growth is 0.839 (-16.1%) [V] (C3 C58, C6 F5) | §8 |
| R5-4 | Ulcer index in the mean form. Drawdown-period table that includes a drawdown in the first session | T2 Martin page. T1 [V] (C5 C49) | SURVIVED, DO | §8 |
| R5-5, R5-6, R5-7 | Historical CVaR only at 100 or more sessions, with tail count. Session-block bootstrap. Time-weighted series | T4, T1 | SURVIVED, DO | §5 |
| R5-12 | Remove the `starting_equity=2000.0` default | T1: same 79 trips give max drawdown 32.6%, 60.3%, 13.7% at bases $2,000, $1,000, $5,000 [V] (C5 C60) | CHANGED: latent. Only the API reads `demotion_verdict`; the other callers have 0 rows; the Lab passes its own capital [V] (C1 C22) | §2 |
| R5-14 | Pin each new metric to a hand-derived reference value in its test | T3 | SURVIVED, DO | WP |
| R5-10, R5-11 | Nightly static HTML tearsheet from our code; null comparison from our own bars | T4 | SURVIVED, STUDY first. `research_daily` has never produced output [V] (C3 I4-18). The dashboard must stay read-only; the working tree holds 3 uncommitted POST routes, a DOC gap [V] (C1 C24) | §7 |

**One record, one Sharpe, several units** (14 Sep to 12 Nov 2026).

| Row | Choice | n | Sharpe | Check |
|---|---|---|---|---|
| A | Our formula, all trips | 80 | 2.23 | C5 C58 |
| B | 79 Webull trips | 79 | 2.39 | C5 C58 |
| C | Per-trip, ddof=1 | 79 | 2.37 | C5 C58 |
| D | Per-session dollars, trade days, ddof=1 | 23 | 3.18 (0.20 per session, SE 0.18, PSR 0.87) | C5 C58, C3 C57 |
| G | Per-session return on prior equity | 35 | 0.09 (C3: 0.085) | C3 C58, C6 F5 |
| H | Daily equity change, deposits removed | 37 sessions | 0.52 (16:00 close, deposit on its effective date), growth 0.964 (-3.6%). With the deposit at the start of the day: 0.55 and growth 0.971 (-2.9%) | C3 C59, C6 F4; C5 C58 |

Rows E (2.17) and F (2.27) [NV] (C5 NV5). The spread is 0.09 to 3.18. R5 finds all indistinguishable from zero [V-R]. 3.3 trips a session, not 1 (80 trips, 24 sessions) [V] (C5 C57). Money change: 3,149.80 - 1,071.61 - 1,000 = +$1,078.19 [V] (C5 C58).

**What to avoid (confirmed).**
- Ulcer divides by n-1: 5.4% high at n=10 (C5 C49). `win_rate` drops zero returns; recovery factor uses `abs()` (C5 C56). Smart Sharpe drops the sign of rho; error or choice is a judgement (C5 C51).
- `risk_of_ruin` is wrong by 29.0, 37.1 and 45.7 orders of magnitude on three tests (C5 C48).
- Permutation Monte Carlo: terminal value constant; Sharpe SD about 0.5 against a bootstrap SD of 2.84 (ratio 5 to 6) (C5 C50, N7).
- `fillna(0)` at `reports.py:1348`, `utils.py:346, 574, 794, 821-826`, `stats.py:100, 2985, 3023, 3248` (C5 C52, M3).
- Price-or-returns guess (`utils.py:717-721`). Issue #571 reports a sub-$1 price series read as returns (Sharpe 233.73 against -0.07). Our dollar-P&L risk follows from the same line (C5 C54).
- 25 open PRs, none merged. The maintainer lands fixes by direct commit in bursts, so "none merged" does not prove number bugs are ignored (C5 C53, M4).

**Licence and dependencies.** Apache-2.0. Re-deriving formulas needs no notice. It would add `yfinance`, `matplotlib`, `seaborn`, `tabulate` [V-R].

**Fit with our eight areas.** Buy, Sell, Spreads: no counterpart. Predict: PSR is our DSR at N=1: 0.9338 against 0.9348 on 79 trips (C5 C59). Crash: CVaR needs 100 sessions; n=23 gives 1.15 tail points. Self-learning: no floor. Backtesting: ours better on fills and fees; theirs better on the drawdown table. Data: `fillna(0)` in several places.

## 4 Corrections to the 14 Nov first scan (`docs/research/research.md`)

Line numbers are lines of that file. C5 section 2.6 owns the list.

| ID | Line | First-scan statement | Status now | Corrected statement and evidence |
|---|---|---|---|---|
| G01 | 57, 109 | qlib: borrow a rank-IC check and a signal-lag check | WRONG, DROPPED | IC is per date across names; one name gives NaN. qlib has a convention, not a check. C5 C06, C07 |
| G02 | 159 | qlib costs are "a proportion of trade value plus a flat `min_cost` of 5" | MISLEADING | `max(trade value x ratio, min_cost)`. C5 C04 |
| G03 | 185 | qlib model scores feed sizing | MISLEADING | `TopkDropout` sizes equal weight. Only `EnhancedIndexingStrategy` passes the score to an optimiser. C5 C12 |
| G04 | 160 | `score_ic.py` not read | ANSWERED | Same per-date correlation; plot only |
| G05 | 59, 260 | FinRL: "turbulence-index regime label. Weak." Option B: re-code it for TSLA | TESTED, DROPPED | Section 3.2. C5 C30, C4 C31 to C34 |
| G06 | 64 | "FinRL fills on the same bar at the close" | TRUE for pandas envs only | The numpy env fills one bar later. C5 C19 |
| G07 | 270 | FinRL point-in-time "Partly met" | GENEROUS | Back-fill; same-close action. C5 C25, C26 |
| G08 | 250, 296 | `hyperparams_opt.py`, `clean_data` "not verified" | ANSWERED | Tuner scores on the test env and cannot import. Cleaner does `ffill().bfill()`. C5 C33, C26 |
| G09 | 69 | ml4t: MAE/MFE "is not stored. The missing piece is recording the data" | WRONG as a plan | Paths are stored: 14 lots, 2,319 rows. No MAE or MFE value is computed. A guard test bans every reader. `CLAUDE.md:795-796` is "incomplete, not false": fix the wording. C5 C72, C2 C2-24 |
| G10 | 55, 65 | ml4t rank 1: "audit tools we lack: CSCV/PBO and BH-FDR" | OVERSTATED | Section 3.3. C5 C68, C69 |
| G11 | 392 | ml4t options case study "reads like a same-session fill" | WRONG | Decision at the Friday close, fill at the next session close. C5 C75 |
| G12 | 454 | vectorbt: memberships "cover non-commercial use only" | OVERSTATED | Upgrade page: "personal, non-commercial use. Organization and commercial use options are explained in the FAQ." |
| G13 | 507 | `vectorbt-rust` "has an unchecked licence" | NOW CHECKED | "Apache-2.0 WITH Commons-Clause-1.0". C5 C43 |
| G14 | 463 | "The docs say the splitters do not prevent leakage" | TRUE, STOOD | It is on the docs site. R4 was wrong. C5 C44 |
| G15 | 473, 498 | `ffill_val_price` carries the price "for portfolio valuation" | HALF RIGHT | It feeds decisions. Output equity uses `fillna_close`. C5 C35 |
| G16 | 559 | quantstats: "About 70 `stats` functions" | LOW | 78 public, 81 with helpers. C5 C47 |
| G17 | 570 | "Issue #571 concerns" dollar P&L converted to prices | WRONG direction | Section 3.5. C5 C54 |
| G18 | 583 | `montecarlo_sharpe` "should be near-constant" | WRONG in size | SD about 0.5, not 0. C5 C50 |
| G19 | 56, 70, 612 | Borrow Sortino, ulcer, CVaR, smart Sharpe | MISLEADING | Sortino reads 2.6 times Sharpe on our record: DROPPED (C5 C59). Smart Sharpe: DROPPED (C5 C51). Ulcer: write the mean form. CVaR: floor of 100 sessions |
| G20 | 65 | qlib "pandas 3 support looks incomplete (PR #2402)" | NOT RE-CHECKED [NV] | C5 NV7 |
| G21 | 481 | vectorbt: `trials.py` "is safer than its deflated Sharpe" | MISLEADING | The DSR formulas are the same (C5 C41). The safety is in counting every configuration. Our registry is not sweep-safe yet: latent (C3 C47) |

**Statements that stood.** SKIP for all five as a dependency (stronger now). Side note 6, our per-trade `sqrt(252)` Sharpe [V] (C6 J3), and it is never displayed (C3 C61). vectorbt same-bar fills and zero fees. quantstats imports `yfinance`. FinRL action is the share count. ML4T needs Python 3.14. All five licences. Zero CSCV, PBO or BH code in `src` (C3 C70). `forward_fill` at ml4t `16/01:193`.

**Numbers that disagree, and the right number.**

| Item | Loose or wrong | Right | Source |
|---|---|---|---|
| FinRL ensemble break | 14 Sep | authored 14 Sep, committed 21 Sep, merged 22 Sep | C5 C24 |
| FinRL test files | 18 | 17 | C5 N5 |
| quantstats ruin gap | 25 to 46 orders | 29.0, 37.1, 45.7 on three tests | C5 N6 |
| Monte Carlo SD ratio | 5.4 | 5 to 6 | C5 N7 |
| Noise PBO | 0.503, SD 0.198, 0.20 to 0.85 | 0.509, 0.198, 0.18 to 0.84 | C5 N8 |
| Pooled lab windows | 82 | 84 | C3 section 4 |
| E[max], N = 1,034 and 8,640 | 3.27, 3.83 | 3.2646, 3.8248 | C5 N3 |
| TSLA 1-minute sessions | 2,014 or 2,019 | both: 2,019 dates; 2,014 with 300+ bars | C5 N1 |
| Sharpe on `opening_drive` | -7.68, -6.137 | 63 trips -6.87; all 80 trips +2.23. The sign depends on the sample | C5 N2 |
| R1 trips per session | 3.5 (35 in 10 sessions) | 35 is a data filter; the ledger has 62 Webull `opening_drive` trips. Use 3.3 (80 over 24) | C6 C8, C5 C57 |

## 5 Ranking for our app

| Rank | Repo | Verdict | Surviving items (DO / STUDY / SKIP) | First-scan rank |
|---|---|---|---|---|
| 1 | quantstats | BORROW IDEA | 9 / 2 / 4 | 2 |
| 2 | ml4t book | BORROW IDEA | 2 / 7 / 3 | 1 |
| 3 | qlib | SKIP (weak idea) | 3 / 4 / 4 | 3 |
| 4 | vectorbt | SKIP (weak idea) | 5 / 2 / 3 | 4 |
| 5 | FinRL | SKIP | 2 / 2 / 4 | 5 |

**Reasons.**
1. quantstats. Nine DO items, all T1, numbers rebuilt by two or three refuters. They are cheap and change what we print: the Sharpe unit, money against return, the ulcer form. Risk: three of the four first-scan formulas were wrong as stated, so we re-derive them.
2. ml4t. The best method source: excursion study, rollout-gate structure, leakage list. It covers the most areas. Its two first-scan headline items shrank to low-value STUDY items. Its best study (R3-1) stays "insufficient" until 30 windows; we have 11.
3. qlib. The as-of reader (R1-1) targets a confirmed, non-latent gap: no settings history [V] (C2 C2-41). MIT licence. It has the most defects to avoid.
4. vectorbt. Ranks 3 and 4 are close; confidence in 3 above 4 is low. Its top item (R4-2) is latent. Its design items wait for an end-to-end engine that does not exist [V] (C3 I4-11). It adds a licence clause and a numba cap on numpy.
5. FinRL. Its one idea was tested and dropped. What is left is a negative example. Confidence high.

## 6 Source ID map

Area names point to the chapter that owns the topic. Stage-1 IDs show the link. "Rule" is the CLAUDE.md section touched.

| ID | Feeds (area, idea) | Final | Tier | Status and why | Rule |
|---|---|---|---|---|---|
| R1-1 | Data, Backtesting: one as-of reader (I1-3, I4-13) | DO | T2, T1 | SURVIVED. Settings-history gap [V] (C2 C2-41) | §1 §2 §5 |
| R1-2 | Backtesting: label equals replay fill | DO | T2 | SURVIVED. One line in the pre-registration template | §5 |
| R1-3 | Backtesting: purged walk-forward | STUDY | T1 | CHANGED: restore, not rebuild (C3 C51) | §5 |
| R1-4 | Self-learning: rolling refit, model card (X4-8) | STUDY | T2, T1 | SURVIVED. "About 9 weeks" is T4; census counts differ (C6 H1, H2) | §5 |
| R1-5 | Predict: 26-feature state subset against HAR. Expect a null | STUDY | T2, T1 | SURVIVED. Partly tested: W3 T-A, T-D | §5 |
| R1-6 | Buy, Predict: rank IC across one chain | STUDY | T2, T4 | SURVIVED (C5 RC2) | §4 §5 |
| R1-7 | Backtesting: session Sharpe (X4-6) | DO | T1 | CHANGED: latent; "3.5 a session" refuted (C6 C8) | §8 |
| R1-8 | Backtesting, Data: qlib engine or `.bin` store | SKIP | T2 | SURVIVED (C5 C01, C02, C04) | §4 |
| R1-9 | Self-learning: qlib RL, DDG-DA, model zoo | SKIP | T2 | SURVIVED. Needs history we lack | §5 |
| R1-10 | Backtesting: partial fills from displayed size | SKIP | T4 | SURVIVED. Size-null rate [NV] | §4 |
| R1-11 | Crash: a regime idea from qlib | SKIP | T2 | SURVIVED. No such code [V-R] | none |
| R2-1 | Crash: no turbulence gate | SKIP | T1 | SURVIVED; wording CHANGED (C4 C33). Already tested. Add a LEDGER row | §5 |
| R2-2 | Crash, Data: basket turbulence (X1-1) | STUDY | T3 | SURVIVED. Blocked: no SPY/QQQ tapes | §2 |
| R2-3 | Self-learning: count K in the 5-trade gate (X4-1, I4-3) | DO | T4, T1 | CHANGED: latent, K is 0, ask operator (C3 C06, M3) | §5 |
| R2-4 | Self-learning: selector audit record (X4-10) | STUDY | T4 | SURVIVED. 20 of 23 books lose (C3 C62) | §5 |
| R2-5 | Predict: RL as a shadow label | SKIP | T1 | SURVIVED. Already tested (LEDGER T01, W3 T-D, M3) [V-R] | §3 |
| R2-6 | Data: `None` until the window is full (X1-1) | DO | T1 | SURVIVED | §2 |
| R2-7 | Self-learning: Optuna-style search | SKIP | T1 | SURVIVED (C5 C33) | §5 |
| R2-8 | Backtesting: FinRL or pyfolio as engine | SKIP | T1 | SURVIVED | §4 |
| R3-1 | Sell, Self-learning: excursion study (I4-14, X3-14, I1-5) | STUDY | T1 | CHANGED: paths exist; no recorder (C2 C2-24, C4 rec 3) | §5 |
| R3-2 | Backtesting: PBO as a labelled report | STUDY | T1, T3 | SURVIVED. Already ran: LEDGER M3 (C3 C71) | §5 |
| R3-3 | Backtesting: BH or BHY beside Holm | STUDY | T3 | SURVIVED. Changes no verdict | §5 |
| R3-4 | Self-learning: paired rollout gate (X4-1) | STUDY | T3, T1 | CHANGED: latent (C3 C01 to C06, M3). Operator decision | §5 |
| R3-5 | Backtesting: drop `sqrt(252)` per trade (X4-6) | DO | T1 | CHANGED: latent (C1 C25) | §8 |
| R3-6 | Backtesting: N_eff as sample floor | SKIP | T1 | SURVIVED. Lifts 24 to 32.7, loosens the floor (C3 C19) | §5 |
| R3-7 | Self-learning: K_eff beside N | STUDY | T1 | SURVIVED. K_eff 8.36 [NV]; lab is about 19 streams (C3 C15) | §5 |
| R3-8 | Crash: rule-based regime tag (X1-1, X4-12) | STUDY | T3, T1 | SURVIVED. 66 feature rows today (C3 X4-12) | §1 §5 |
| R3-9 | Self-learning, Data: drift monitors (X4-8) | STUDY | T3 | SURVIVED | §2 §4 |
| R3-10 | Backtesting: leakage-channel tests (I4-11, I4-13) | DO | T3, T1 | SURVIVED | §5 |
| R3-11 | Backtesting: adopt ml4t libraries | SKIP | T3 | SURVIVED (C5 C63, C64, C66) | §4 |
| R3-12 | Backtesting: noise benchmark at null variance | SKIP | T1 | SURVIVED. Effect size [NV] (C3 C50) | §5 |
| R4-1 | Backtesting: keep vectorbt out of the lock | SKIP | T1, T4 | SURVIVED. Extended in REPO-2 | §4 |
| R4-2 | Self-learning: harden `TrialRegistry` (X4-4, I4-8) | DO | T1 | CHANGED: latent; drop "hours" (C3 C47, C48) | §5 |
| R4-3 | Backtesting: sweep harness | STUDY | T1 | CHANGED: restore (C3 C51). Already ran once: M3 | §5 |
| R4-4 | Self-learning: sweep protocol, hash chain | DO | T1 | SURVIVED. Premise [NV] | §5 |
| R4-5 | Backtesting, Data: reason code per order (X4-12, I4-11) | DO | T1 | SURVIVED (C3 R4-5) | §2 |
| R4-6 | Backtesting: differential check of `replay_tier` | STUDY | T4 | SURVIVED | WP |
| R4-7 | Backtesting: six design constraints (I4-11) | DO | T1 | SURVIVED | §5 |
| R4-8 | Backtesting: shift inside each session | DO (conditional) | T1 | SURVIVED (C3 R4-8) | §1 |
| R4-9 | Backtesting: vectorbt Sharpe, Sortino, drawdown | SKIP | T1 | SURVIVED (C5 C37, C40) | §8 |
| R4-10 | Sell: wait for vectorbt MAE/MFE | SKIP | T1 | SURVIVED (C5 C42) | none |
| R5-1 | Backtesting: session Sharpe with SE and PSR (X4-6) | DO | T1 | CHANGED: latent (C3 C61) | §2 §5 |
| R5-2 | Data: session series with a stated unit | DO | T1 | CHANGED: equity, not "base" (C6 F2) | §2 |
| R5-3 | Backtesting: money beside time-weighted return | DO | T1 | CHANGED: -3.6% (C6 F4) | §8 |
| R5-4 | Backtesting: mean-form ulcer, drawdown table | DO | T2, T1 | SURVIVED (C5 C49) | §8 |
| R5-5 | Crash, Backtesting: CVaR at 100 sessions | DO | T4 | SURVIVED | §5 |
| R5-6 | Self-learning: session-block bootstrap (X4-6) | DO | T1 | SURVIVED. Ratio 5 to 6 | §5 |
| R5-7 | Self-learning: time-weighted series | DO | T1 | SURVIVED | §2 |
| R5-8 | Backtesting: Sortino | SKIP | T1 | SURVIVED. 2.59 times Sharpe (C5 C59) | §8 |
| R5-9 | Backtesting: smart Sharpe | SKIP | T1, T4 | SURVIVED. Sign dropped; noise at n=23 (C5 C51) | §5 |
| R5-10 | Backtesting, Interface: HTML tearsheet (I4-18) | STUDY | T4 | SURVIVED. Writer apart from the read-only reader | §7 |
| R5-11 | Backtesting: null comparison from own bars | STUDY | T1 | SURVIVED. Random buyer already tested: LEDGER T02 | §2 |
| R5-12 | Backtesting: remove `starting_equity=2000.0` | DO | T1 | CHANGED: latent (C1 C22, C23) | §2 |
| R5-13 | Backtesting: quantstats as dev cross-check | SKIP | T1 | SURVIVED. A bad oracle gives false comfort | §8 |
| R5-14 | Backtesting: pin each metric to a reference value | DO | T3 | SURVIVED. Reference 0.0611842872618962 is from PR text [NV] | WP |
| R5-15 | Backtesting: do not import listed functions | SKIP | T1 | SURVIVED | §2 §8 |
| REPO-1 | Docs: correct `docs/research/research.md`: the 14 statements G01 to G03, G05 to G07, G09 to G12, G16 to G19, and G21. Keep G14 | DO | T1 | NEW (C5 RC1) | §8 |
| REPO-2 | Dependencies: keep all five repos out of `pyproject.toml` and `uv.lock`. Guard test `test_a_research_library_never_enters_the_core_dependencies`. Copy no vectorbt source | DO | T1 | NEW (C5 RC9; extends R4-1) | §4 |
| REPO-3 | Reporting: when quoting the Sharpe defect, quote today's rows; say the sign depends on the sample | DO | T1 | NEW (C5 RC8, M8) | §8 |

**Defect IDs.** R1 D1 to D16, R2 D1 to D23, R3 #1 to #14 and R5 section 6.1 #1 to #12 feed the "avoid" lists in section 3. Confirmed by C5 unless listed here as [V-R] only: R2 D12, D18, D21 to D23; R3 #3, #4, #5, #9, #10, #12, #13 (C5 NV15).

## 7 NOT VERIFIED

| Item | Why open |
|---|---|
| Runtime behaviour of any repo; installs on Python 3.12 (qlib, FinRL); qlib pandas 3 support; quantstats on pandas 3.0.6; vectorbt with numpy 2.5.3 and numba 0.68.1; the numba cap on numpy in a universal lock | Nothing was run, imported or installed. The cap is reasoning about `uv` (C5 NV1, NV7, NV8, NV12) |
| R4's RSI and MACD worked numbers | Typed series not printed (C5 NV2) |
| R3 lab numbers: K_eff 8.36, `K0946_call` benchmark 0.570, DSR 0.069 | Not re-read by C3 or C5. N_eff, PBO values and n=19 were confirmed |
| R2 out-of-sample flag split (12 flags, lift 1.74); size of the FinRL fundamentals look-ahead; TSLA in the ml4t AlgoSeek data; ml4t notebooks on 3.12 | Not re-run or not fetched (C5 NV6, NV9) |
| Primary papers (Lo; Bailey and Lopez de Prado; Kritzman and Li; Benjamini and Hochberg). Legal reading of the Commons Clause | Formulas checked by code agreement and simulation only. Not legal advice (C5 NV10, NV11) |
| R5 Sharpe rows E and F; exact time-weighted growth | Depends on the deposit rule: 0.971 (C5), 0.964 (C6), 0.9832, 0.9907 or 0.7729 in other variants |
| The "177 lines" estimate; the W3 and M3 code in the transcripts | A plan, not code; later edits not checked (C5 C55, C3 C51) |
| `position_price_snapshot` sessions (7 Eastern or 8 UTC dates); star, issue and release counts | Not reconciled; they drift (C5 N11, NV14) |
