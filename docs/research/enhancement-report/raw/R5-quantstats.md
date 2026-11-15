# R5 quantstats (ranaroussi/quantstats): source-level study and comparison with our metrics

Date: Sun 15 Nov 2026 (market closed). Agent R5, stage 2. Report only. No profit is promised.
Tags: [V] verified (file:line with the commit SHA, URL with date, or query with result). [NV] not verified.
Evidence tiers: T1 measured in our own data (n and dates stated). T2 primary source or paper. T3 secondary source. T4 reasoning or own arithmetic.
Paths: `qs/` means `quantstats/` inside the clone at commit d1a214f. Our repo paths are relative to the repo root.

## 1 Scope, method, commit SHA read, clone size

**Topic.** `ranaroussi/quantstats`. The operator typed "qunatstats". The typed name returns HTTP 404 on `api.github.com/repos/ranaroussi/qunatstats` (checked 15 Nov 2026) [V]. The right name is `ranaroussi/quantstats` [V].

**Commit read.** `d1a214fb906e76f974f45cdccf923b601c67a756`, dated 2026-11-02 14:00:34 UTC, message "Update funding sources in FUNDING.yml". Package version `0.0.86` (`qs/version.py:1`) [V]. The last code commit is `9ef4c6d` of 2026-09-27 [V, API /commits]. Licence Apache-2.0 [V, API].

**Clone.** One shallow clone, `--depth 1 --filter=blob:limit=2m`, into `scratchpad/repos/quantstats/`. API `size` field 5,992 KB. On disk 4.0 MB (1.3 MB of it is `.git`). No sparse mode was needed. I ran nothing from the clone. I imported nothing from it. I installed nothing.

**Our repo.** HEAD `da48a282`. The working tree has 71 uncommitted files [V, `git status --short`]. The files I compare (`metrics.py`, `trials.py`, `readiness.py`, `strategy.py`, `research_daily.py`, `research_daily_report.py`) are NOT among the changed files, so HEAD equals the working tree for them [V].

**What I read in quantstats.**

| File | Lines read | Not read |
|---|---|---|
| `qs/stats.py` (3,616 lines) | 1-145, 428-870, 875-1470, 1508-2300, 2562-2830, 3301-3616 (every function in the brief) | `compare`, `greeks`, `monthly_returns`, outlier helpers |
| `qs/utils.py` (1,099) | 60-190, 300-430, 545-845 | plotting helpers, `make_index` |
| `qs/_montecarlo.py` (294) | all | |
| `qs/reports.py` (2,622) | 38-420, 700-830, 1280-1700, 2490-2622 | the rest of `metrics()`, `full()`, `basic()` |
| `qs/report.html`, `qs/__init__.py`, `qs/_compat.py` (head), `pyproject.toml`, `README.md`, CI workflow | all or the parts quoted | `_plotting/*` beyond import lines |
| `CHANGELOG.md` | 1-330 (0.0.72 to 0.0.86) | older entries |
| `tests/test_stats.py` | 1-60 and the test list | other test files (names only) |

**What I read on our side.** CLAUDE.md sections 1-8 and "Working practice". LEDGER (86 of 231 lines in full, plus the rows quoted by X4 and I4). `docs/research/research.md` (all of the summary and the quantstats section). Stage-1 reports X4 and I4 in full. I1, I3, X1, X2, X3, X5 by grep. Code: `src/tbot/research/{metrics,trials,readiness,research_daily_report}.py` in full; `strategy.py` 100-300; `research_daily.py` 1-140; `backtest.py` 240-290; `tests/test_research_daily.py` 830-900; `src/tbot/web/api.py` 12700-12850 (route list).

**Data.** `~/.trading-bot/tbot.sqlite3` through `sqlite3 -readonly`. All arithmetic ran in `python -I` on numbers piped from those read-only queries (numpy, scipy, standard library). No repo code was imported. No file was written to our repo.

**Disclosure.** The WebFetch tool saved one PDF (Lo 2002, 397 KB) under `~/.claude/projects/.../tool-results/`. I did not create it by hand, and I could not read it (no PDF renderer on the host). It is outside both repos.

## 2 What the repo really is

QuantStats is a reporting library. It takes one pandas Series or DataFrame of periodic returns. It returns metrics, matplotlib charts and one HTML page. It has no engine, no fills, no fees, no data model and no sample-size floor. The README says "Full documentation coming soon" (`README.md:199`) [V].

### 2.1 Module map (verified against code)

| Path | Lines | Job | Notes |
|---|---|---|---|
| `qs/__init__.py:24` | 160 | `from . import plots, reports, stats, utils` | Imports everything at `import quantstats`. `extend_pandas()` is defined but its call is commented out (`# extend_pandas()`) [V] |
| `qs/_compat.py:16` | 451 | pandas, numpy and yfinance shims | `import yfinance as yf` at module level [V]. So `import quantstats` needs yfinance installed |
| `qs/stats.py` | 3,616 | 81 top-level functions: Sharpe 938, Sortino 1085, PSR 1297-1401, Omega 1508, CAGR 1636, Calmar 1788, ulcer 1829, risk of ruin 1968, VaR 2014, CVaR 2086, tail ratio 2192, profit factor 2370, drawdown 2677-2783, Kelly 2786, drawdown details 3301, Monte Carlo 3428-3616 | Pure numpy and pandas. scipy only for `norm` and `linregress` |
| `qs/utils.py` | 1,099 | `_prepare_returns` 676, `_looks_like_returns` 593, `to_excess_returns` 551, `download_returns` 758 (yfinance), `_prepare_benchmark` 798, a module-level cache 104-185 | The price-versus-returns guess is at lines 717-721 |
| `qs/_montecarlo.py` | 294 | `run_montecarlo`: `rng.permutation` of the returns | A shuffle without replacement |
| `qs/reports.py` | 2,622 | `html` 206, `full` 828, `basic` 1053, `metrics` 1193, `_embed_figure` 2575 | `html()` fills a template by `str.replace` |
| `qs/_plotting/core.py`, `wrappers.py` | n/a | matplotlib and seaborn charts (`core.py:24,35`) | Charts render to SVG strings |
| `qs/report.html` | 65 | the tearsheet template | One favicon link to `qtpylib.io`. One link to `quantstats.io`. No script. `<body onload="save()">` calls a function that exists nowhere in the package [V grep: only `report.html:19`] |
| `tests/` | 9 files, 199 `def test_` | smoke and regression tests | See 4.3 |

Dependencies (`pyproject.toml`): pandas>=2.0, numpy>=1.24, scipy>=1.11, matplotlib>=3.7, seaborn>=0.13, tabulate>=0.9, yfinance>=0.2.40, python-dateutil>=2.8 [V]. Our `uv.lock` has pandas 3.0.6, numpy 2.5.3, scipy 1.18.1, python-dateutil. It has NO yfinance, matplotlib, seaborn or tabulate [V, grep of `uv.lock`]. So adoption adds four direct packages and their trees.

### 2.2 README claims versus code

| README or docstring claim | Code | Verdict |
|---|---|---|
| "Win Rate = percentage of periods with positive returns" (`README.md:204`) | `win_rate` drops every zero return from the denominator: `len(series[series > 0]) / len(non_zero_returns)` (`qs/stats.py:610,618`) | README is wrong. A flat day does not count. For us a no-trade day would vanish from the win rate |
| "Run probabilistic risk analysis with built-in Monte Carlo" (`README.md:23-37`) | `rng.permutation` only reorders the returns (`qs/_montecarlo.py:273`). The product of (1+r) does not depend on order. My arithmetic on 36 real daily returns: terminal value spread across 1,000 shuffles = 1.4e-15 | `goal_probability` can only be 0 or 1. The tool measures path order, not return uncertainty (see 4.1) |
| `risk_of_ruin`: "gambler's ruin formula" (`qs/stats.py:1994`) | `((1 - wins) / (1 + wins)) ** returns.count()` | The textbook formula uses the edge, not the win rate. Wrong by 25 to 46 orders of magnitude on my test (4.1) |
| `ulcer_index`: "square root of the mean of squared drawdowns" (`qs/stats.py:1834`) | divides the sum by `n - 1` (`qs/stats.py:1852`) | Code differs from its own docstring and from Martin's definition (4.1) |
| `kelly_criterion`: "recommended maximum amount of capital" | returns `p - q/b`, the fixed-odds fraction, after a flip-flop in 0.0.82 to 0.0.84 | Formula is standard. The inputs are period returns, not trades (4.1) |
| Metrics need no benchmark | `reports.metrics()` runs `df = df.fillna(0)` at `qs/reports.py:1348` | The 0.0.83 fix "gaps are no longer zero" does not reach the HTML table (4.4) |

## 3 Comparison with our code, area by area

QuantStats has one job: describe a return series after the fact. Five of our eight areas have no counterpart in it. I say so and do not invent one.

| Area | Their mechanism (path:line) | Our counterpart (path:line) | Difference | Better, equal or worse | Evidence |
|---|---|---|---|---|---|
| Buy | None. It never sees an order or a signal | `src/tbot/risk/cost_gate`, engine entry rules (CLAUDE.md section 4) | Not comparable | n/a | [V] no entry code in `qs/` |
| Sell | None. `max_drawdown` (`qs/stats.py:2677`) and `drawdown_details` (3301) describe a path after the fact | Exit ladder and R-rules in `src/tbot/risk/exits.py` | They describe a loss. We cause or avoid it | n/a. Their drawdown table is a report helper only | [V] |
| Predict | `probabilistic_sharpe_ratio` (1369) is a statement about the past Sharpe, not a forecast | `trials.deflated_sharpe` (`src/tbot/research/trials.py:115-141`) | Same formula family. Ours adds the trial count N | Ours is better (equal at N=1; see 4.1 table) | T1: PSR 0.9338 vs our DSR(N=1) 0.9348 on 79 trips; 0.8684 vs 0.8726 on 23 sessions |
| Crash and regime | `conditional_value_at_risk` (2086), `value_at_risk` (2014), `tail_ratio` (2192), `drawdown_details` (3301) | none for the account series. Lab drawdown limit in `strategy.eliminate` (`strategy.py:173`) | They give tail numbers from the same series. A 5% tail holds 1.2 observations at n=23 (T4). No regime label, no stress test | Equal in value: both blind to a crash we have not seen (X4-13: held data has no stress episode) | T4 arithmetic, 4.1 |
| Option spreads | None. A spread is a return series of one number | `src/tbot/research/option_book_replay.py` and spread arms in the Lab | They cannot price a leg or charge a fee | n/a | [V] |
| Self-learning | None. No adaptation, no n-gate. `validate_input` only rejects empty or all-NaN data (`qs/utils.py:88-92`) | `MIN_SAMPLE=30` (`metrics.py:33`), `independent_rows`, trial registry (`trials.py:144`) | They print any statistic at any n. We return None below 30 | Ours is better. This is the main reason not to show their table raw | [V] one `len(returns) < 2` check exists in `omega` (`qs/stats.py:1541`) and no other floor |
| Backtesting | `qs/_montecarlo.py` shuffles returns. `reports.html` (`qs/reports.py:206`) builds a tearsheet. No engine | `Backtester` (`src/tbot/research/backtest.py`), `option_book_replay.py`, `intraday_exit_replay.py` | They report. We simulate and charge fees. Their annualised metrics assume 252 periods a year | Ours is better for fills and fees. Theirs has the better drawdown table and charts. Their Sharpe estimator is the better form (ddof=1) | T1 measured in 4.4 |
| Data | Input: one Series or DataFrame. `download_returns` calls Yahoo and runs `fillna(0)` (`qs/utils.py:794`). `_prepare_benchmark` back-fills prices then `fillna(0)` (`qs/utils.py:821-826`). A rate Series gets `ffill().bfill().fillna(0.0)` (`qs/utils.py:574`) | Ledger tables `trade_postmortem`, `account_snapshot`, `capital_event` (`schema.sql`). Unknown is None (CLAUDE.md section 2) | They turn unknown into zero in three places. We forbid it | Ours is better | [V] |

### 3.1 The area that matters: how we measure a record

Their Sharpe estimator is the textbook form: `mean / std(ddof=1) * sqrt(periods)` (`qs/stats.py:983,995`). Ours is `mean(pnls) / pstdev(pnls) * sqrt(252)` over per-TRADE dollars (`src/tbot/research/metrics.py:180-181`) [V]. Three differences:

1. ddof. Ours uses the population SD. At n=10 that lifts the ratio 5.4%. At n=30 it lifts it 1.7%. At n=80 it lifts it 0.6% (sqrt(n/(n-1)); T4).
2. Unit. Ours treats one trade as one day. The ledger has 80 closed trips in 24 sessions: 3.3 trips a session, up to 10 in one session (T1, 14 Sep to 12 Nov 2026).
3. Input. Theirs takes fractional returns. Ours takes dollars. A dollar Sharpe is the same number as a return Sharpe only if the capital base never changes. Our base moved from $480 to $3,150 with two deposits (T1, 4.4).

Where our Sharpe is used: `Metrics.sharpe` is read in one place, `strategy._risk_adjusted` (`strategy.py:215`), inside `rank()` [V grep of `src/` and `scripts/`]. `rank()` min-max normalises the value across the field (`strategy.py:205`), so a constant factor such as sqrt(252) cancels. The Sharpe is not printed by `Metrics.summary()` (`metrics.py:113-129`) and no dashboard field shows it [V grep of `src/tbot/web`]. So the defect is latent. It bites the day someone prints it or quotes it from a backtest result. `readiness.py` already uses a better form: per-trade, not annualised, with sample skew and kurtosis (`readiness.py:95-113,439-447`) [V]. The codebase therefore holds two different "Sharpe" numbers.

## 4 Correctness audit of code we might copy

### 4.1 Hand checks of formulas (numbers from `python -I`; nothing imported from the repo)

I re-derived each formula from the quantstats source and ran it on numbers. "Typed vector" means the 10 returns I typed: 0.012, -0.008, 0.015, -0.020, 0.005, 0.009, -0.011, 0.018, -0.004, 0.007. "Real" means our ledger (Webull trips n=79, sessions n=23; defined in 4.4).

| # | Formula (quantstats path:line) | Check against | Numbers | Result |
|---|---|---|---|---|
| 1 | Sharpe `mean/std(ddof=1)*sqrt(P)` (`stats.py:983,995`) and its standard error `sqrt((1 - g3*SR + (g4-1)/4*SR^2)/(n-1))` (`stats.py:1359-1361`) | 100,000 simulated normal samples, n=23, true per-obs SR 0.20 | Simulated SD of the estimate 0.2215. Lo iid formula `sqrt((1+SR^2/2)/n)` = 0.2106. The `n-1` form = 0.2153. Estimate is 3.7% too high on average (0.2074 vs 0.20) | Formula is right. The estimator is biased up at small n. Annualising it multiplies the noise by sqrt(252) = 15.9 |
| 2 | PSR (`stats.py:1297-1366`) against our `deflated_sharpe(N=1)` (`trials.py:115-141`) with `_moments` (`readiness.py:95-113`) | Same inputs, two moment estimators | Trips n=79: PSR 0.9338 vs ours 0.9348. Sessions n=23: PSR 0.8684 vs ours 0.8726. Skew 1.81 vs 1.69, raw kurtosis 7.94 vs 6.68 (pandas bias-corrected vs population moments) | Same formula. Differences 0.001 to 0.004. Nothing to borrow. Both count rows as independent: PSR 0.93 on 79 trips is too kind |
| 3 | Ulcer index `sqrt(sum(dd^2)/(n-1))` (`stats.py:1852`) | Martin's own page: "the square root of the mean of the squared percentage drawdowns" (`https://www.tangotools.com/ui/ui.htm`, fetched 15 Nov 2026) [T2] | Typed vector: sum dd^2 = 0.00104161. Mean form 0.010206. Theirs 0.010758. Ratio 1.0541 = sqrt(10/9). Real n=23: 2.2% too high; n=80: 0.6% | Defect. Open PR #558 says the same and pins a PerformanceAnalytics reference value (0.0611842872618962, Bacon 2008 example) [NV: PR text only] |
| 4 | Normal expected shortfall `mu - sd*pdf(ppf(a))/a` (`stats.py:2083`) | Simulation of 4,000,000 standard normals | Closed form k = 2.0627. Simulated E[X given X <= q05] = -2.0637 | Formula is right |
| 5 | `risk_of_ruin = ((1-w)/(1+w))**n` with w = win rate and n = observation count (`stats.py:1995`) | Random-walk simulation of unit bets, 10 units of capital, 20,000 runs | w=0.4: simulated ruin 84.2% in 79 bets, 100% in 2,000 bets; their formula 8.5e-30 and 0. w=0.5: simulated 26.7% and 82.4%; theirs 2.0e-38. w=0.6: simulated 1.5%; textbook `(q/p)^10` = 1.73%; theirs 2.7e-48 | Wrong formula. It uses the win rate where the textbook uses the edge `2p-1`, and it shrinks as the sample grows. On our real trips it prints 3.8e-26 while the account fell 55% (T1: $1,072 on 21 Sep to $480 on 13 Oct 2026). Hide at every n |
| 6 | Smart Sharpe: divisor times `sqrt(1 + 2*sum(((n-k)/n) * abs(rho1)^k))` (`stats.py:920-932`) | AR(1) series, n=23, exact variance of the mean | rho = -0.3: true SE multiplier 0.744, theirs 1.343. rho = +0.3: true 1.343, theirs 1.343. Real sessions: lag-1 rho +0.19, SE of rho about 0.21 (T4 1/sqrt(n)), penalty 1.21; real trips: rho +0.35, penalty 1.43 | `abs()` drops the sign, so a mean-reverting book is punished. The `abs(rho)^k` form is an AR(1) guess. At n=23 the input is inside its own noise |
| 7 | `montecarlo_sharpe` (`stats.py:3482-3537`) | 1,000 shuffles of 36 real daily returns (4.4 series C) | Terminal value identical across shuffles (spread 1.4e-15). Sharpe path SD 0.53 (it only varies because `pct_change().dropna()` drops each path's first return). Bootstrap with replacement: SD 2.84 | The tool understates the uncertainty 5.4 times. It is a leave-one-out spread. Skip |
| 8 | Sortino `mean / sqrt(sum(r[r<0]^2)/n)` (`stats.py:1134,1149`) | Target downside deviation against 0 over all n (the paper quantstats cites, Red Rock Capital, `stats.py:1119`; not read [NV]) | Typed vector: downside 0.00775 over all 10 returns. Sortino per-obs 0.2967 vs Sharpe 0.1847 | Formula is standard. Real sessions: Sortino 0.52 vs Sharpe 0.20 per session, 2.6 times higher. It flatters our right-skewed record (skew +1.8) |
| 9 | Omega at threshold 0 (`stats.py:1567-1581`); gain-to-pain (`stats.py:1584-1633`) | Our `profit_factor` (`metrics.py:195`) | Real trips: PF 1.720, Omega(0) 1.720, GPR 0.720 = PF - 1. Real sessions: PF 1.936, Omega 1.936 | Identical to profit factor. Nothing new |
| 10 | Kelly `p - q/b` (`stats.py:2822`) | Hand arithmetic | Real trips: p 0.354, b 3.13, f = 0.148. Real sessions: p 0.304, b 4.43, f = 0.147 | Formula is standard. Standard error of p at n=79 is 0.054, so f moves several points on noise. We must never size from it (rule f, caps) |
| 11 | CAGR `(1+total)^(1/years)-1`, `years = count/periods` (`stats.py:1678,1686`) | Our window | 35 sessions = 0.139 years. A -16% window becomes about -72% a year; a +10% window becomes about +99% | Extrapolation, not measurement. Hide below 252 sessions |

Note on check 2: the per-trade rows are not independent. X4 found same-day clustering. So 0.93 overstates evidence. The session row is the fairer one.

### 4.2 Bug classes fixed in 0.0.82 to 0.0.86 (from `CHANGELOG.md:1-205`)

Five releases came in 35 hours: 0.0.82 at 2026-09-26 08:33 UTC, 0.0.86 at 2026-09-27 19:40 UTC [V, API /releases]. Before that the last release was 0.0.81 on 2026-01-13.

| Class | Examples fixed | Still open or still present in 0.0.86 |
|---|---|---|
| Unknown treated as zero | Gaps filled with 0.0 (#546); `_prepare_prices` filled prices with 0 (#545) | `reports.metrics()` runs `df.fillna(0)` (`reports.py:1348`). `download_returns` `fillna(0)` (`utils.py:794`). `_prepare_benchmark` `bfill` then `fillna(0)` (`utils.py:821-826`). `win_rate` returns 0.0 for "no data" (`stats.py:611-616`). `profit_ratio` returns 0.0 with no wins (`stats.py:2350`) |
| Annual rate charged per period | `rar()` took the annual rf every day (#552); rolling Sharpe and Sortino charged rf twice (#549); `rolling_volatility` passed the window into the rf slot | `rar()` still calls `cagr()` without `periods` (`stats.py:1731`). PR #570 open for it |
| Estimator mixing and units | CVaR mixed parametric VaR with historical mean (#547); PSR fed excess kurtosis into a raw-kurtosis formula (#551) | PSR uses `n = len(series)` and counts NaN rows (`stats.py:1355`). It applies the smart penalty to the ratio but not to its SE |
| Guessing from data level | Drawdown baseline guessed from price size (#541) | Price-or-returns guess at `utils.py:717-721` (#571 open; PR #574 open) |
| Wrong axis or shared state | `.dropna()` dropped whole rows on a DataFrame (#556); cache key used a truncated repr of rf (#555); Series and DataFrame shared a cache key (#544) | Cache key sums row hashes, so order does not change the key (`utils.py:136`). PR #580 open |
| Boundary and window errors | "10Y" covered 11 years (#523); weekly aggregation (#533) | Weekly across ISO year edge (PR #565 open). Quarter-to-date filter (PR #568 open). Drawdown in the first observation (PR #577 open) |
| Formula flip-flop | Kelly changed in 0.0.82 and reverted in 0.0.84 (#552); rolling alpha used full-sample means (#554) | Recovery factor takes `abs()` of the total, so a loser gets a positive factor (`stats.py:2595,2600`). PR #578 open |
| Crashes and compatibility | "truth value of a Series is ambiguous", `UnboundLocalError`, frequency alias `ME` on pandas 2.0, `DatetimeIndex.week` | RangeIndex input fails in drawdown code (issue #575, PR #576 open) |

### 4.3 How likely are other numerical bugs?

High. Four reasons, all checked.

1. I found six defects by reading that the CHANGELOG does not list as fixed: ulcer divisor, `risk_of_ruin`, `montecarlo_sharpe`, `_embed_figure`, `win_rate` against its README, and the `fillna(0)` in `reports.metrics`. Open PRs by third parties name four of them (#558, #577, #578, #581).
2. Twenty-five PRs wait. Seventeen fix numbers, dates or indexes (#557, #558, #562, #565-#570, #572-#574, #576-#580). Seventeen of the 25 were opened before 2026-10-12, over five weeks before today, and none is merged [V, API /pulls and /pulls/N, 15 Nov 2026]. PR #559 "pin estimators to reference values" is among them. PR #560 adds deflated Sharpe and minimum track record length. It is also open.
3. The test suite mostly checks types and finiteness. In `tests/test_stats.py` the Sharpe, Sortino, Calmar, Omega, CAGR, VaR and CVaR tests assert only that the result is finite or has a type. The one numeric identity is the sqrt(252) ratio of annual to daily volatility (`tests/test_stats.py:96-103`). `tests/test_regressions.py` (74 of the 199 tests) has 24 `approx` checks, each pinned to one fix [V grep]. No test pins a metric to an outside reference such as R PerformanceAnalytics.
4. One maintainer. Fix batches arrive in bursts (5 releases in 35 hours), then nothing.

Judgement: assume each metric we did not hand-check is wrong until we pin it to an outside value. This is the main reason for answer (d) in section 5.

### 4.4 Measurement on our real data (T1)

**Source.** `trade_postmortem` (80 rows, `method_version` pm1, `market_date` 2026-09-14 to 2026-11-12, 24 sessions with a close), `account_snapshot` (48,798 one-minute rows, 2026-09-20 to 2026-11-15), `capital_event` (2 deposits). Read with `sqlite3 -readonly`. Net per trip is after fees ($9.28 in total). Provenance: recorded paper fills at Webull. One trip (14 Sep, -$65.08) is on the simulator. I use the 79 Webull trips (23 sessions) and say so when I use all 80 [V].

**Cross-checks that hold.** Sum of net over the 79 Webull trips = +$1,149.80 and equals `account_snapshot.realized_pnl` = 1,149.7995 on 13 Nov. From 29 Sep the cumulative trip nets equal the snapshot to the cent. From 21 to 28 Sep the snapshot runs $65.08 lower, the simulator trip [V]. Total for all 80 = +$1,084.72.

**Facts about the sample.**

| Item | Value |
|---|---|
| Trips | 80 (79 Webull). opening_drive 63, long_term 12, mean_reversion 4, macd_rsi 1 |
| Sessions with a close | 24 (23 Webull). Calendar weekdays 14 Sep to 12 Nov: 44 |
| Best session | 12 Nov +$884.60 = 77% of the Webull net +$1,149.80 |
| Last 7 sessions (4 to 12 Nov) | +$1,608.37, all 12 long_term trips (every trip in those sessions). The 16 Webull sessions before them (15 Sep to 29 Oct) net -$458.57 |
| Account base | $1,071.61 on 21 Sep; low $479.75 on 13 Oct; +$520.25 on 14 Oct; +$479.75 on 4 Nov; $3,149.80 on 12 Nov |
| Skew and kurtosis (sessions) | skew +1.8, raw kurtosis 7.9 |

**How the headline changes with each choice.** Every row is a Sharpe, annualised by sqrt(252) unless it says "per obs". "SE" is the standard error of the annualised figure.

| # | Choice | n | Sharpe | Per obs | SE (ann.) | Comment |
|---|---|---|---|---|---|---|
| A | OUR formula: per-trip dollars, pstdev, x sqrt(252), all 80 trips | 80 | **2.23** | 0.140 | 1.6 (Mertens) | What `compute_metrics` returns today (n>=30 passes the floor) |
| B | Same, 79 Webull trips | 79 | 2.39 | 0.150 | 1.6 | Tier-clean |
| C | Per-trip, ddof=1 | 79 | 2.37 | 0.150 | 1.6 | ddof alone moves it 0.02 |
| D | Per-session dollars, trade days only, ddof=1 | 23 | 3.18 | 0.201 | 2.9 | Sessions without a trade left out. Flatters |
| E | Per-session dollars, 44 weekdays, 0 on no-trade days | 44 | 2.17 | 0.137 | 2.0 | Zero for a day the bot may have been blind (I4: 80-92% of in-session cycles had no chain 10-13 Nov) |
| F | Per-session dollars, 22 Sep to 12 Nov, base known, 0 on flat days | 35 | 2.27 | 0.143 | 2.7 (iid) | Same window as G and H |
| G | Per-session RETURN = net / prior-close equity (+ deposit), same 35 days | 35 | **0.09** | 0.005 | 2.7 | Time-weighted unit. Compounded growth over the 20 trade days 0.839 (-16.1%) |
| H | Daily equity change incl. open positions, deposits removed | 36 | 0.55 | 0.035 | 2.8 (bootstrap) | Time-weighted growth 0.971 (-2.9%) |
| I | Smart Sharpe (their penalty 1.206) on D | 23 | 2.64 | n/a | n/a | Penalty is noise at this n (4.1 row 6) |

**Reading.**

- Choices A to F put the annualised figure between 2.2 and 3.2. Choices G and H, which measure return on the capital at risk, give 0.09 and 0.55. The same two months give a Sharpe of 0.09 or 3.18, depending on one unit choice. The dollar series is back-loaded: the large dollar gains came after the operator had topped up the account, so each dollar was earned on a base 2 to 4 times larger. In return terms the record is flat or slightly negative: growth factor 0.84 to 0.97 [T1; n=35 and 36 sessions; 22 Sep to 12 Nov 2026]. In money terms it is +$1,078 from the 21 Sep close to the 13 Nov close, with $1,000 of deposits in between.
- None is distinguishable from zero. The t-statistics of A to F run from 0.85 to 1.33; G and H are near 0.03 and 0.2. The honest label for any of them is "indistinguishable from zero".
- Per-session, ddof=1, not annualised, with a standard error, is the least dishonest form: **0.20 per session, SE 0.18 (Mertens), n=23 sessions, 15 Sep to 12 Nov 2026, PSR 0.87.** Even this is below our floor of 30 independent observations. It must read "insufficient" until 30 sessions.
- Power: to see a true per-session Sharpe of 0.20 (3.2 annualised) with 80% power at 5% two-sided needs about 200 sessions (0.8 years). For 0.10 it needs 789 sessions (3.1 years). For 0.30, 91 sessions [T4, formula `(1.96+0.8416)^2 (1+SR^2/2)/SR^2`].
- Trade count: 3.3 trips a session. "One trade a day" is false for opening_drive days (up to 10).
- Max drawdown in `compute_metrics` uses `starting_equity=2000.0` by default (`metrics.py:136`). On the same 79 trips, in trade order, the maximum drawdown is $708.48. That is 32.6% of a $2,000 base, 60.3% of $1,000 and 13.7% of $5,000. `strategy.eliminate` rejects above 35% (`strategy.py:156,173`). So the same record passes or fails by the base chosen. Callers: the Lab passes its own capital (`lab.py:1908`). `parameter_tuner.demotion_verdict` and `shadow_auto_promotion.candidate_auto_promotion_verdict` use the default (`parameter_tuner.py:782`, `shadow_auto_promotion.py:344`). The tuner documents its choice. The auto-promotion path does not. At 5 trades of a one-contract stop near -$50, the drawdown cannot pass $250 = 12.5% of $2,000, so the 35% test cannot fail there [T4].

### 4.5 Look-ahead, same-bar fill, NaN and off-by-one

| Item | Path:line | Finding |
|---|---|---|
| Same-bar fills | none | The library has no fills. Our rule (signal on close, fill next bar) stays with our series builder |
| Look-ahead in rate alignment | `utils.py:574` | `ffill().bfill()` fills the leading gap with a LATER rate |
| Look-ahead in benchmark alignment | `utils.py:821-826` | `reindex(method="bfill")` carries a later price onto an earlier date. PR #557 (open) names this as look-ahead |
| NaN to zero | `utils.py:794`, `reports.py:1348`, `stats.py:2350,611-616` | See 4.2 |
| Off-by-one | `stats.py:1852` ulcer; `stats.py:1355` PSR n counts NaN | Ulcer confirmed by arithmetic. PSR n by reading |
| Annualisation | `stats.py:1678` | `years = returns.count()/periods`. Uses observation count, so a series with calendar gaps (our sessions with no close) is annualised as if every session were present |
| Price or returns guess | `utils.py:717-721`, `utils.py:617,620` | `min >= 0 and max > 1` means "prices". A dollar P&L series with no losing day and one value above 1 would be turned into `pct_change`. Sharpe and Sortino on a dollar series that has a loss run as given (scale-free, so they look fine). Anything that compounds (`comp`, CAGR, drawdown, ulcer) reads -$34 as -3,400%: growth factor -33. No warning. We must pass fractional returns only |
| Index type | `utils.py:94-99`, `stats.py:2711-2715` | A non-datetime index is converted in place, which mutates the caller's object. An integer index (a per-trip series) fails in the drawdown phantom date, by reading and by issue #575 [NV by execution] |
| Atomic write | `reports.py:824` | `open(output, "w")` is not atomic. `output=None` calls `webbrowser.open` (`reports.py:820`), which a headless job must never reach |
| Multi-figure reports | `reports.py:2608,2611` | `_embed_figure` returns after the first SVG in a list and drops the base64 list branch. A multi-column report loses charts. PR #581 open |

## 5 Enhancement points for us (prefix R5-)

### 5.1 Answers to the special questions

**(a) Which metrics are valid at small n, and which must be hidden.** "n" means independent sessions. A session is the unit because trips in one session are dependent (X4 F2, F3). Our floor is 30. Below 30 a statistic is "insufficient", not a finding (CLAUDE.md section 5).

| Metric | Minimum n | Reason | Action |
|---|---|---|---|
| Count, total net, fees, best and worst session, win count as k of n, drawdown in dollars with the base named, drawdown periods, time-weighted growth factor, money change | 1 | These are exact sums of what happened. They estimate nothing | Show at any n with n and dates |
| Mean net per session with standard error | 30 | Standard error needs a stable SD. At n=23 the SD of sessions is $245 on a mean of $45 | Show, marked insufficient below 30 |
| Sharpe per session, ddof=1, not annualised, with SE and PSR | 30; power only near 90 to 200 | Estimate is biased up 3.7% at n=23 (4.1 row 1). SE 0.18 on an estimate of 0.20 | Show with SE. Never alone |
| Sharpe annualised, CAGR, Calmar, rolling 126-session Sharpe | 252 | A two-month window scaled to a year is extrapolation (4.1 row 11). A 126-window needs 126 sessions | Hide |
| Sortino | 30 | Valid, but it counts only losing sessions in its risk term. It reads 2.6 times the Sharpe on our skewed record | Hide from the headline. Do not rank on it |
| Ulcer index (mean form) | 30 | It describes one path. Our record has 1 to 3 drawdown episodes, so there is no independent sample inside it | Show as a description of the path, with the base named |
| Skew and kurtosis | 30 (hard); 100 (stable) | SE of skew is 0.45 and of excess kurtosis 0.89 at n=30 (T4: sqrt(6/n), sqrt(24/n)) | Use only inside PSR and DSR. Do not print alone |
| Historical VaR and CVaR at 95% | 100 | The 5% tail holds 1.2 observations at n=23 and 1.5 at n=30; it needs 5 at n=100 | Below 100 print the worst k sessions as a list |
| Parametric VaR and ES | never as a headline | Normal model. Real sessions: ES -$464 against a worst session of -$360 (n=23) | Hide |
| Tail ratio, outlier win and loss ratio | 100 | Same tail-count reason | Hide below 100 |
| Win rate with interval, payoff ratio, profit factor | 30 trades | We have these (`metrics.py:191-198`, Wilson at `metrics.py:52`). The quantstats version drops zero days from the denominator | Keep ours |
| Autocorrelation penalty (smart Sharpe) | 100 | SE of rho is 1/sqrt(n) = 0.21 at n=23; `abs()` drops the sign (4.1 row 6) | Skip. Show lag-1 rho and its SE as a note |
| Kelly | 100, and never used to size | SE of p is 0.054 at n=79. Rule f and the caps own size | Hide |
| Risk of ruin | never | Wrong formula (4.1 row 5) | Hide |
| Omega at 0, gain-to-pain | n/a | Equal to profit factor, or profit factor minus 1 (4.1 row 9) | Skip |
| Monte Carlo by permutation | never | Terminal value is constant. Sharpe spread is leave-one-out (4.1 row 7) | Skip. Use a session-block bootstrap at 30 or more sessions |

**(b) Could a nightly static HTML tearsheet sit beside the research_daily JSON without breaking the read-only dashboard rule?** Yes, if the nightly runner writes it and the dashboard only reads it. Design only, no code:

1. Writer. Add a fourth step to `src/tbot/research/research_daily.py` (`STEP_ORDER` at line 115, now three steps). It runs a new script as a child at nice 19 with a timeout, on the same read-only ledger copy the other three steps read (the module docstring: "the ledger is only ever read through a copy"). Add a `classify_` function for it, as the three existing steps have, so an empty run is never `ok`.
2. Output. `<data_dir>/research_daily/YYYY-MM-DD-tearsheet.html`, written to a temp file and moved with `os.replace`, as `_write_json_atomic` does (`research_daily.py:575`). The name does not match `REPORT_NAME = ^\d{4}-\d{2}-\d{2}\.json$` (`research_daily_report.py:36`), so the existing reader ignores it. No dashboard code changes.
3. Pointer. The step's `facts` in the JSON carry the file's base name, n, G (sessions), dates, tier and status. `served_view` already passes `steps[].facts` through `_public`, which strips absolute paths (`research_daily_report.py:88-104,184`). So the panel can say "tearsheet written, 23 sessions, insufficient" with no new reader.
4. Viewing. The operator opens the file from disk. A route that serves it is a second, optional decision. If wanted: one GET route and one function in `research_daily_report.py` that reads text with `Path.read_text`, with a name whitelist, a size cap and a `Content-Security-Policy` of `default-src 'none'; style-src 'unsafe-inline'; img-src data:`. The existing guard test bans `subprocess`, `sqlite3`, `tempfile`, `shutil`, `socket`, `urllib`, `requests` imports and the calls `write_text`, `mkdir`, `replace`, `rename` in that module (`tests/test_research_daily.py:834-844`), so `read_text` passes. The page is reachable through a public tunnel (module docstring), so the HTML must hold no absolute path and must be reviewed for how much P&L it shows.
5. Contents. Inline SVG drawn by our own code from the series (equity, drawdown, session bars). No script, no external link, every string passed through `html.escape` (quantstats fills its template with plain `str.replace`, no escaping, `reports.py:360-375`). Each tier and each strategy gets its own section with n, G, dates, tier and a plain "insufficient" where the floor says so.
6. What breaks the rule. Calling `quantstats.reports.html()` inside the dashboard process would: it writes files, can call `webbrowser.open` (`reports.py:820`) and imports matplotlib and yfinance. Never do that.
7. Context. The dashboard already has three POST routes added 14 Nov (section 7). The rule is bent today. This design does not add to it.

**(c) Tiers apart (rule g).** One series and one call per tier and per strategy. Never a pooled series. Tiers on our disk: recorded Webull paper fills (`trade_postmortem`, `venue='webull'`), simulator fills (1 trip: leave out, label), Lab books (modelled simulator fills), shadow rows (hold-to-horizon at the bid, no fees: I4-1), replay outputs (recorded quotes, tier W) and OPRA minute data (tier O). The HTML shows the tier in each section header and in the `facts` of the JSON step. For the account-level view use `account_snapshot`, and say that it mixes strategies by construction. A benchmark may come only from our own recorded 1-minute bars, never from Yahoo.

**(d) Dependency or about 30 lines per metric?** Write them ourselves. The count:

| Function (new, in `src/tbot/research/metrics.py` or a sibling) | Lines | Replaces or adds |
|---|---|---|
| `session_series` (sessions, base, deposits, None for unknown) | 30 | adds; needed by all others |
| `sharpe_per_session` (mean, SD ddof=1, SE via `trials.sharpe_estimate_variance`, PSR via `trials.deflated_sharpe(n_trials=1)`) | 18 | replaces `metrics.py:180-181` |
| `ulcer_index` (mean form, base named) | 14 | adds |
| `drawdown_periods` (start, valley, end, length; includes a drawdown in the first session) | 32 | adds |
| `historical_cvar` (None below 100, tail count returned) | 14 | adds |
| `time_weighted_returns` (equity by day, deposits from `capital_event`) | 26 | adds |
| `lag1_autocorr` (value and SE) | 9 | adds |
| `session_block_bootstrap` (CI, fixed seed) | 34 | adds (overlaps X4-6) |
| Total | about 177 lines, 8 functions | plus about 350 lines of tests |

The dependency would add four direct packages that our `uv.lock` does not hold (yfinance, matplotlib, seaborn, tabulate) and their trees, for about 8,600 lines of which we would call 7 functions. Five of the functions we would call or print are wrong or misleading (4.1: ulcer, risk of ruin, Monte Carlo; 4.2: recovery factor, win rate). We would still write wrappers and tests of the size above. Its price-or-returns guess, its `fillna(0)` in `reports.metrics`, and its Yahoo calls conflict with CLAUDE.md section 2. Verdict: SKIP the dependency. No honest use remains. As an oracle it is weaker than hand vectors and published reference values.

**(e) Open issue and PR claims, checked on the live pages (15 Nov 2026).** See section 6.4.

### 5.2 Points

Verdicts: DO = build with a guard test. STUDY = decide or measure first. SKIP = do not do. Effort S/M/L. "Prior" = work already done or tested.

| ID | Area | What | Evidence | Why it matters | Integration design (file and function; data; guard test; rollback) | Rules | Prior | Effort / risk | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| R5-1 | Backtesting, self-learning | Replace the headline Sharpe (per-trip, pstdev, x sqrt(252)) by per-session, ddof=1, not annualised, with SE and PSR, and None below 30 sessions | T1: 4.4 rows A to H (n=80 trips, 24 sessions, 14 Sep to 12 Nov 2026). The Sharpe SE formula was checked by simulation (4.1 row 1). Lo 2002 itself was not read [NV] | The same record reads 0.09 to 3.18 by choice of unit. A reader sees "2.2" and believes it | `metrics.py` `compute_metrics` lines 180-181: add fields `sharpe_per_session`, `sharpe_se`, `sessions`; add `session` (a date or None) to `TradeResult`. `strategy._risk_adjusted` keeps ranking on its field until a separate decision. Data: trade dates already in the Lab and ledger. Test: `test_a_sharpe_over_trips_was_annualised_as_if_one_trip_a_day`. Rollback: keep the old field one release, then remove | unknown is None; nothing adapts below 30; honest n | X4-6 (same defect, no numbers); research.md side note 6 | S / low | DO |
| R5-2 | Data | Session series with an explicit unit: P&L over start-of-day equity plus same-day deposit; a flat day is 0 only when the bot was healthy that day, else None | T1: 4.4 rows F, G (35 sessions) and `capital_event` (2 deposits) | Dollars and returns disagree by 30 times because the base moved from $480 to $3,150 | New `session_series` next to `compute_metrics`. Data: `trade_postmortem`, `account_snapshot` (in-session last row), `capital_event`, capability level per day (`capability_event`). Test: `test_a_deposit_was_counted_as_a_return` and `test_a_day_the_bot_was_blind_was_filled_with_zero`. Rollback: unused until R5-1 reads it | unknown is None; point-in-time; fees charged | none | M / low | DO |
| R5-3 | Backtesting | Print money change and time-weighted return side by side on every record | T1: +$1,078 money change against -2.9% to -16.1% time-weighted (22 Sep to 13 Nov) | A growing or topped-up account makes a dollar total look like a return | Report layer only (R5-10 page, Lab panel text). Data as R5-2. Test: `test_a_record_was_called_profitable_on_dollars_alone`. Rollback: remove the line | honest reporting (section 8) | none | S / low | DO |
| R5-4 | Backtesting | Correct ulcer index (mean form) and a drawdown-period table that includes a drawdown in the first session; base stated | T2 Martin page; T1 4.1 row 3; open PRs #558, #577 | Their ulcer is high by sqrt(n/(n-1)); their table drops a first-day drawdown | New `ulcer_index`, `drawdown_periods`. Replaces the hidden base of `metrics.max_drawdown` for reports. Tests: `test_ulcer_index_divided_by_n_minus_one`, `test_a_drawdown_in_the_first_session_was_dropped`. Rollback: delete the functions | honest reporting | `metrics.max_drawdown` (fraction of a peak, `metrics.py:67`) | S / low | DO |
| R5-5 | Backtesting | Show worst-k sessions and a historical CVaR only at 100 or more sessions, with tail count | T4: 1.2 observations in the 5% tail at n=23 | A tail number from 1 observation is one session, not a tail | New `historical_cvar` returns None below 100. Test: `test_a_tail_average_was_taken_over_one_session`. Rollback: delete | nothing below floor | X1 (crash tail) | S / low | DO |
| R5-6 | Self-learning | Session-block bootstrap or bootstrap-t for mean and Sharpe, in place of the per-trade percentile bootstrap (`metrics.py:172-178`) | T1: 4.4 (bootstrap SD 2.84 against 0.53 for the shuffle). T2 Hesterberg via X4 | Per-trade CI is too narrow: trips are clustered by session | `compute_metrics` `expectancy_ci`. Data: session id per trade (R5-1). Test: `test_a_confidence_interval_resampled_trades_that_were_one_session`. Rollback: keep the old CI as a second field | independent windows | X4-6 | M / changes verdict text | DO |
| R5-7 | Self-learning | Time-weighted return series from equity and deposits, for any return-based metric | T1: 36 sessions, 22 Sep to 13 Nov | Needed by R5-2 and R5-3 | New `time_weighted_returns`. Data: `account_snapshot`, `capital_event`. Test: `test_a_deposit_day_showed_a_gain`. Rollback: delete | point-in-time | none | S / low | DO |
| R5-8 | Self-learning | Sortino | T1: 0.52 vs Sharpe 0.20 per session, 2.6 times | Flatters exactly our payoff shape (rare large winners) | none | honest reporting | none | S / misleads | SKIP |
| R5-9 | Self-learning | Smart Sharpe (autocorrelation penalty) | T1: rho 0.19, SE 0.21 at n=23; T4: sign dropped, 4.1 row 6 | Penalty is noise at our n and wrong in sign for mean-reverting books | Show lag-1 rho with its SE as a note (R5-10) | nothing below floor | none | S / misleads | SKIP |
| R5-10 | Backtesting, Data | Nightly static HTML tearsheet from our own code, tier-separated | 5.1 (b), (c). T4 design | Turns three JSON steps into a readable record | Fourth step in `research_daily.py`; new script `scripts/research_tearsheet.py`; inline SVG; atomic write. Tests: `test_the_tearsheet_step_wrote_to_the_live_ledger`, `test_an_empty_tearsheet_was_reported_ok`, `test_the_tearsheet_pooled_two_tiers`, `test_the_tearsheet_carried_an_absolute_path`. Rollback: remove the step from `STEP_ORDER` | (c), (g), (h), unknown is None | `research_daily_report` (reader), I4-18 (nothing schedules the run) | M / low | STUDY first; DO after R5-1 to R5-4. Today nothing runs `research_daily` (I4-18) |
| R5-11 | Backtesting | Compare the record with a null on the same sessions (random-time buyer; own recorded bars) in the tearsheet, never SPY from Yahoo | LEDGER T02 (random buyer -$4.58 a trade); T4 | A Sharpe alone says nothing about skill. The null does | `research_tearsheet.py` reads the recorded book and bars. Test: `test_a_benchmark_came_from_a_network_call`. Rollback: drop the section | (g), (d) point-in-time | T02 already tested the null | M / low | STUDY |
| R5-12 | Data | Remove the stale default `starting_equity=2000.0`; make the base a required argument or None | T1: same 79 trips give 32.6%, 60.3% or 13.7% drawdown for bases $2,000, $1,000, $5,000 | The 35% drawdown rule in `eliminate` passes or fails by the base. `readiness.py` fixed the same bug in `starting_capital` | `metrics.py:136`; callers `parameter_tuner.py:782`, `shadow_auto_promotion.py:344`, `parameter_candidates.py:251`, `backtest.py:112,261`. Test: `test_a_drawdown_was_measured_against_a_stale_account_size`. Rollback: restore the default | unknown is None | readiness docstring (`readiness.py:248-257`) | S / changes verdicts at the margin | DO |
| R5-13 | Backtesting | Add quantstats as a dev-only cross-check | 4.3: its metrics are wrong in 5 places | A bad oracle gives false comfort | none | n/a | research.md option A | S / misleads | SKIP |
| R5-14 | Backtesting | Pin every new metric to an outside reference value, as PR #559 proposes for quantstats (R PerformanceAnalytics numbers) | T3: PR #558 text, NV | Tests that only check "finite" let wrong formulas through (4.3) | Each new function gets one typed vector with a hand-derived answer in its test | Working practice: bug gets a test named after the mistake | none | S / low | DO |
| R5-15 | Backtesting | Do not import their `risk_of_ruin`, Kelly, CAGR, Calmar, rolling Sharpe, Omega, gain-to-pain, serenity, permutation Monte Carlo, `win_rate`, `download_returns`, benchmark and rf helpers | 4.1, 4.2, 4.5 | Each one fails a rule or a hand check | none | (a), (c), (d), (e) | none | n/a | SKIP |

## 6 Gaps and defects IN THE REPO that we must avoid

### 6.1 Defects in the metrics (by reading or by my arithmetic)

| # | Defect | Path:line | How checked | What we do |
|---|---|---|---|---|
| 1 | Ulcer index divides by n-1 | `stats.py:1852` | Martin page; typed vector; PR #558 | Use the mean form (R5-4) |
| 2 | Risk of ruin uses the win rate and the sample length | `stats.py:1995` | Simulation, 4.1 row 5 | Never print |
| 3 | Permutation Monte Carlo has a constant terminal value, so `goal_probability` is 0 or 1; Sharpe spread is leave-one-out | `_montecarlo.py:273`, `stats.py:3519-3526` | 4.1 row 7 | Use a session-block bootstrap |
| 4 | Smart-Sharpe penalty drops the sign of rho | `stats.py:920` | AR(1) exact, 4.1 row 6 | Skip |
| 5 | Recovery factor loses the sign of the total | `stats.py:2595,2600` | Reading; PR #578 repro (+0.8205 for a losing series) | Skip |
| 6 | `win_rate` drops zero days; returns 0.0 for no data | `stats.py:610-616` | Reading; README says otherwise | Use our own with None |
| 7 | `drawdown_details` hides a drawdown that starts on the first observation (empty table) | `stats.py:3339-3348` | Reading; PR #577 repro | Write our own (R5-4) |
| 8 | `_embed_figure` returns after the first figure | `reports.py:2608,2611` | Reading; PR #581 | Do not use their report |
| 9 | PSR counts NaN rows in n | `stats.py:1355` | Reading | Our DSR takes an explicit n |
| 10 | `cagr` annualises by observation count | `stats.py:1678` | Reading; 4.1 row 11 | Hide |
| 11 | `reports.metrics()` fills NaN with 0 | `reports.py:1348` | Reading | Pass no gaps; use our own table |
| 12 | Price-or-returns guess by data level | `utils.py:717-721` | Reading; issue #571 | Pass fractional returns only |

### 6.2 Design defects

- No sample-size floor anywhere. The README sells "Full documentation coming soon" and gives no guidance on n.
- Hard dependency on yfinance at `import` (`_compat.py:16`) and on a network call for a string benchmark (`utils.py:809-810`). `README.md` shows `qs.utils.download_returns("SPY")` as the normal path. Yahoo data terms are a conflict with CLAUDE.md section 8 (per our own research doc; not re-checked here [NV]).
- Module-level cache keyed by a hash (`utils.py:105-185`). An order-insensitive key already caused wrong output (PR #580). A cache in a statistics library is a risk we do not need.
- A time-zone strip and in-place index conversion (`utils.py:94-99,588-590`). It mutates the caller's data.
- Output through `webbrowser.open` when no path is given (`reports.py:820`) and a non-atomic file write (`reports.py:824`).
- Template filled by `str.replace` with no escaping (`reports.py:360-375`).
- Churn: five releases in 35 hours, then silence; one maintainer; 25 open PRs (6.4).

### 6.3 Licence

Apache-2.0 (`LICENSE.txt`, API `license.spdx_id`) [V]. Re-deriving a public formula (Sharpe, Sortino, mean-form ulcer, closed-form ES) needs no NOTICE entry. Copying their code needs one. We copy none.

### 6.4 Open issue and PR claims, checked on the live pages (T2, 15 Nov 2026)

Checked by API (`api.github.com`) and by the HTML page (`github.com/ranaroussi/quantstats/...`). GitHub's robots.txt does not disallow `/issues/N` or `/pull/N` [V].

| Stage-1 claim | Live result | Verdict |
|---|---|---|
| Issue #571 is open and concerns the price-versus-returns heuristic | OPEN. Created 2026-10-10. Title "Can the price/returns auto-detection tell a sub-$1 price series from a return series?". 9 comments, none from the maintainer (association NONE). Updated 2026-10-11. It quotes `utils.py:720` | Correct on "open" and "heuristic". But it reports the OTHER direction: a sub-$1 price series read as returns (Sharpe 233.73 against -0.07). Our dollar-P&L risk follows from the same line but is not what #571 reports |
| #582 and PR #583 are about pandas warnings | #582 OPEN: a matplotlib `UserWarning` from `set_xticklabels` in `yearly_returns`, on Python 3.14, pandas 3.1.0, matplotlib 3.11.1, quantstats 0.0.86. PR #583 OPEN, not merged, 3 commits, +72 -1, `mergeable_state` "unstable" | Correct. It is a chart warning, not an install failure. Our lock holds pandas 3.0.6. The pandas 3.1 release notes describe the bar-plot tick change [V, `pandas.pydata.org/docs/whatsnew/v3.1.0.html`], so it does not apply at 3.0.6 |
| 8 open issues and 25 open PRs; PRs from 14 Oct unmerged | 8 issues (#586, #584, #582, #575, #571, #520, #518, #514) and 25 PRs (#585 down to #522). #576 (14 Oct) is open. 17 PRs were opened before 12 Oct | Correct |
| quantstats may not work with pandas 3.0.6 [NV in research.md] | Still NV by execution. Facts: pandas 3.0's `Series.pct_change` signature is `(periods=1, fill_method=None, freq=None, **kwargs)` and says the argument "Must be None" [V, `pandas.pydata.org/pandas-docs/version/3.0/...pct_change.html`]. quantstats calls `pct_change(fill_method=None)` (`utils.py:718,721,791,824`), so those calls are valid. The Tests workflow on `main` at d1a214f (run 41457925424, 2 Nov 2026) shows all 11 jobs green, including "Latest pandas/numpy" [V, API]. The job log does not show the pandas version [NV] | Likely to import. Not proven |

## 7 Side findings about OUR code

| # | Finding | Path:line | Evidence |
|---|---|---|---|
| 1 | Two Sharpe numbers. `Metrics.sharpe` is per trip x sqrt(252) with pstdev. `Readiness.sharpe` is per trip, not annualised, with sample moments | `metrics.py:180-181`; `readiness.py:439-447` | [V]. `Metrics.sharpe` is only read by `strategy._risk_adjusted` (`strategy.py:215`) where scale cancels, and is never printed |
| 2 | `starting_equity=2000.0` default feeds the 35% drawdown rule. The same 79 trips pass or fail by base | `metrics.py:136`; `strategy.py:173`; `shadow_auto_promotion.py:344` | T1, 4.4. `parameter_tuner.py:770-777` documents the choice; the auto-promotion path does not |
| 3 | `TrialRegistry.verdict` has no reader in `src/`, `scripts/` or the page | `trials.py:221-241` | [V grep for `noise_benchmark_sharpe`, `beats_noise`, `min_backtest_years`]. Built, tested (`tests/test_trials.py`), not called. It also calls the Sharpe variance with default skew 0 and kurtosis 3, while `readiness.py:444` passes the sample moments |
| 4 | Three POST routes exist on the dashboard. CLAUDE.md section 7 still says "The dashboard is read-only" | `src/tbot/web/api.py:12822` (apply), `12832` (dismiss), `12838` (manual close, the "Sell button") | [V]. `tests/test_every_api_route_answers_at_its_old_path_and_its_namespaced_path.py:65,97` records them as the first POST routes. These are uncommitted changes of 14 Nov. I4 saw one of the three |
| 5 | `research_daily` has never produced output on this host. No `~/.trading-bot/research_daily/` folder. No launchd plist names it | `research_daily.py:1-60` | [V `ls`, grep of `~/Library/LaunchAgents/*.plist`]. Matches I4-18 |
| 6 | The account series mixes a simulator booking into Sep 21 to 28: snapshot realised P&L is $65.08 below the sum of Webull trips, then equal from 29 Sep | `account_snapshot` vs `trade_postmortem` | T1 (4.4). Any equity-based return series before 29 Sep is not tier-clean |
| 7 | No equity base exists for 14 to 18 Sep (first snapshot 19 Sep, a Saturday) | `account_snapshot` min `as_of` 2026-09-20T00:12Z | [V]. A return for those 3 sessions is unknown: None, not 0 |
| 8 | Equity rows on weekends and closed hours are stored, so a naive "last row per date" picks a closed-market row | `account_snapshot` (48,798 rows; I1-9) | [V]. I used the last row at or before 16:00 ET on weekdays |
| 9 | At the 5-trade auto-promotion floor the 35% drawdown test cannot fail (max 5 x $50 = $250 = 12.5% of $2,000) | `shadow_auto_promotion.py:344`, `strategy.py:173` | T4. Adds to X4-1 |

## 8 Does my evidence agree with the 14 Nov first-scan verdict?

The first scan (`docs/research/research.md`, section 5): "BORROW IDEA. Confidence: medium. Skip the dependency. Copy Sortino, ulcer, CVaR and an autocorrelation-adjusted Sharpe behind MIN_SAMPLE."

| Point | My result |
|---|---|
| Skip the dependency | **Agree, more strongly.** Four extra direct packages not in our lock; five wrong or misleading metrics; no n-floor; `fillna(0)` in the report table; Yahoo calls; one maintainer with 25 open PRs |
| Borrow ideas | **Agree in part.** Borrow the reporting ideas (drawdown table, time-weighted view, a tearsheet), written by us. Do not borrow the four named metrics as stated |
| Sortino | **Disagree.** It reads 2.6 times the Sharpe on our skewed record. It flatters what we trade |
| Ulcer index | **Agree on the idea, disagree on their formula.** Theirs is high by sqrt(n/(n-1)) |
| CVaR | **Agree with a floor of 100,** not 30. At n=23 the 5% tail has 1.2 observations |
| Autocorrelation-adjusted Sharpe | **Disagree.** The `abs()` removes the sign; at n=23 the input is inside its noise |
| "No daily-return history long enough" | **Partly wrong.** A daily series exists: 24 sessions with a close, 35 sessions with a known equity base, 36 days of mark-to-market equity. It is too short to infer from, not absent |
| "Our Sharpe assumes one trade a day and uses ddof=0" | **Confirmed and measured.** 3.3 trips a session. ddof moves the figure 0.02. The unit moves it from 0.09 to 3.18. The figure is latent: never printed, and its scale cancels in `rank()` |
| "Monte Carlo Sharpe should be near-constant [NV]" | **Mostly right, now verified by arithmetic.** Terminal value is constant to 1.4e-15. The Sharpe path SD is 0.53 against a bootstrap SD of 2.84 |
| "#571 concerns dollar P&L being converted" | **Corrected.** #571 reports the opposite direction. Our risk follows from the same line |
| "Whether it works with pandas 3.0.6: NV" | Still NV. Two facts added (6.4) |
| Option A (dependency, offline report) | Reject. Option B (borrow formulas) is right in size (about 177 lines) but not in the list of formulas |

## 9 NOT VERIFIED

1. Lo (2002) and Bailey and Lopez de Prado (2012) were not read. I fetched a hosted PDF copy of Lo; the tool saved it as binary and I had no PDF reader. The Sharpe SE formula was checked by simulation only (4.1 row 1). The annualisation claim "multiplying by sqrt(q) is wrong under serial correlation" rests on a search summary (T3).
2. quantstats was never imported or run. Every finding is by reading plus my own re-implementation of the arithmetic. The `drawdown_details` first-observation bug and the RangeIndex failure rest on reading and on the issue and PR texts. Whether pandas treats the NaN in `~no_dd & no_dd.shift(1)` as False is assumed.
3. The pandas version used by the "Latest pandas/numpy" CI job. The log needs a login.
4. The R PerformanceAnalytics reference value 0.0611842872618962 comes from PR #558 text only.
5. Whether a held trip's gain belongs to the close date (my trip series) or to each day it was held (the equity series). I show both. They give growth factors 0.839 and 0.971.
6. The sample is one two-month window of paper money (14 Sep to 12 Nov 2026), one stock, one regime, with no stress episode (X4-13). No result here says anything about a future edge.
7. NYSE had no holiday between 14 Sep and 12 Nov 2026 (my 44-weekday count). Checked from memory of the schedule, not against `market_calendar.py`.
8. The business effect of R5-12 on any live verdict (the callers use per-trade shadow rows, not the 79 trips).
9. Yahoo's terms. I did not re-read them.
10. The ledger rows are paper money. Real fills may differ (LEDGER T06).

## 10 Sources

**quantstats (commit d1a214f, read 15 Nov 2026).** `qs/stats.py`, `qs/utils.py`, `qs/_montecarlo.py`, `qs/reports.py`, `qs/report.html`, `qs/__init__.py`, `qs/_compat.py`, `pyproject.toml`, `README.md`, `CHANGELOG.md`, `.github/workflows/test-compatibility.yml`, `tests/test_stats.py`, `tests/test_regressions.py`.

**GitHub (API and pages, 15 Nov 2026; neutral User-Agent; no name or account id sent).**
- https://api.github.com/repos/ranaroussi/quantstats (metadata, size 5,992 KB)
- https://api.github.com/repos/ranaroussi/quantstats/releases, /commits, /pulls, /issues, /issues/571, /issues/571/comments, /issues/582, /issues/583, /pulls/557, 558, 560, 573, 577, 578, 580, 583
- https://api.github.com/repos/ranaroussi/quantstats/actions/workflows/test-compatibility.yml/runs and /actions/runs/41457925424/jobs
- https://github.com/ranaroussi/quantstats/issues/571, /issues/582, /pull/583 (HTML pages; state OPEN)
- https://github.com/robots.txt (no disallow for `/issues/N` or `/pull/N`)

**Primary and reference pages.**
- Peter Martin, Ulcer Index: https://www.tangotools.com/ui/ui.htm (fetched 15 Nov 2026): "the square root of the mean of the squared percentage drawdowns" [T2].
- pandas 3.0 release notes: https://pandas.pydata.org/docs/whatsnew/v3.0.0.html. pandas 3.1 release notes: https://pandas.pydata.org/docs/whatsnew/v3.1.0.html (bar-plot date ticks). pandas 3.0 `Series.pct_change`: https://pandas.pydata.org/pandas-docs/version/3.0/reference/api/pandas.Series.pct_change.html [T2].
- Lo (2002), "The Statistics of Sharpe Ratios", Financial Analysts Journal 58(4), 36-52: listing at https://rpc.cfainstitute.org/research/financial-analysts-journal/2002/the-statistics-of-sharpe-ratios. A hosted PDF copy at traders.studentorg.berkeley.edu was fetched but not readable [NV; provenance unverified].
- Bailey and Lopez de Prado, "The Sharpe Ratio Efficient Frontier", Journal of Risk (listing only: https://www.risk.net/journal-risk/2223785/sharpe-ratio-efficient-frontier) [T3; formula seen in secondary sources].

**Our repo (HEAD da48a282).** `CLAUDE.md`; `docs/audit/research/LEDGER-what-has-been-tried.md`; `docs/research/research.md`; `src/tbot/research/{metrics,trials,readiness,strategy,research_daily,research_daily_report,backtest}.py`; `src/tbot/learning/parameter_tuner.py`; `src/tbot/shadow_learning/{learning/shadow_auto_promotion.py,research/lab.py}`; `src/tbot/web/api.py` (12700-12850); `tests/test_research_daily.py`; `tests/test_trials.py`; `uv.lock`; `pyproject.toml`.

**Our data (read-only).** `~/.trading-bot/tbot.sqlite3`: `trade_postmortem` (80 rows), `account_snapshot` (48,798), `capital_event` (2). `~/.trading-bot/research_daily/` (absent). `~/Library/LaunchAgents/` (listing and one grep).

**Stage 1.** `er/X4-selflearning.md`, `er/I4-learn-backtest.md`, `er/I1-data.md`, `er/I3-sell-risk-crash.md` (cross-checked totals: +$1,149.80 on 79 Webull trips; 80 trips; 63 opening_drive trips; all match), `er/X3-prediction.md` (grep).
