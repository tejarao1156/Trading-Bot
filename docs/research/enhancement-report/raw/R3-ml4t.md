# R3 stefan-jansen/machine-learning-for-trading: source-level study and maths check

Date: Sun 15 Nov 2026 (markets closed). Agent R3. Report only. No file in our repo was changed. No profit is promised.

Tags: [V] verified (file:line with commit SHA, URL with date, or query with result). [NV] not verified. Evidence tiers: T1 measured in our own data (n and dates given). T2 primary source or paper. T3 secondary source. T4 reasoning only. In this report the ml4t notebooks count as T3 for the maths they use, because I did not open the original papers. I did reproduce the notebooks' own printed numbers, so the arithmetic is T1-checked.

## 1 Scope, method, commit SHA read, clone size

| Item | Value |
|---|---|
| Target | stefan-jansen/machine-learning-for-trading, branch main |
| Commit read | 457a6f95bba7e0f0e126c2be8a6f4fa939b07097 (12 Nov 2026 20:57 -05:00, "Fix generated research series and December workshop links (#1185)") [V git log] |
| Size before clone | API field size 1,294,740 KB (about 1.23 GiB) [V api.github.com, 15 Nov 2026]. This is over 400 MB, so I used a sparse clone. |
| Clone | `--depth 1 --sparse --filter=blob:limit=2m` into S/repos/ml4t. Pack 94.15 MiB. Working tree 98 MB [V git count-objects, du]. |
| Files checked out | `.py` and `.md` of chapters 6, 7, 9, 16, 18, 19, 21, 25, 26. Both option case studies (`.py`, `.md`, config). `utils/`, `docs/`. I also read single blobs with `git show` (ch20 `06_cost_survival.py`, embedded outputs of `12_dsr_validation.ipynb`). |
| Sibling libraries | ml4t/diagnostic at 166b2a8c9be39b528b1ffd21126ca64c91220604 (13 Nov 2026 14:58Z). ml4t/backtest at 379a4ae1401fc83d61275be91aa297a43154fcbb (13 Nov 2026 14:22Z). Both MIT. Read by raw.githubusercontent.com fetch to the screen. Nothing saved. |
| Licence | Code MIT (LICENSE). Book text "(c) 2026 Stefan Jansen. All rights reserved" (README, License section) [V]. I quote no prose and no more than 10 lines of code. |
| What I did not do | Run, import, install or build any repo code. I re-typed formulas and ran them with `python -I` (numpy 1.26.4, scipy 1.12.0) on numbers I typed or read from our own files. |
| Our side | Working tree at HEAD da48a282 (X4 reports uncommitted changes). Read only. `sqlite3 -readonly` on `~/.trading-bot/tbot.sqlite3`. `lab_events.jsonl` piped as data. |

### 1.1 Stage-1 claims I re-checked

| Claim | Result |
|---|---|
| X4 F5: best-of-N noise z is 2.48, 3.27, 3.83 at N = 86, 1,034, 8,640 | Right. My values 2.4771, 3.2646, 3.8248 [V calc]. |
| X4 F14: noise benchmark 0.46 per trade at n=30, N=86; 0.606 at N=1,034 | Right: sqrt(1/29) x 2.4771 = 0.460 and x 3.2646 = 0.606 [V calc]. |
| X4 F1/F3: independent windows 33 (all opening_drive) and 24 (allowed) | Right. I got 33 and 24 from the rows in `shadow_prediction` [V sqlite]. |
| X4 section 5: `trials.py` anchors 2.61, 7.90, 12.70 "unchecked" | They follow from the formula with a 10-day window factor sqrt(252/10). I get 2.61, 7.90, 12.70 [V calc]. Where the source paper prints them is still [NV]. |
| X4 gap table: PBO of the lab is 0.33 to 0.40 | Reproduced only when the performance metric is mean P&L per session (0.333, 0.400, 0.386 at S = 4, 6, 8). With Sharpe the range is 0.17 to 0.27. The metric choice moves the answer by a factor of 2 (section 4.6). |
| I1 F19: lot paths are stored, 2,319 rows, read by nothing | Right: 2,319 rows, 14 lots, 7 sessions [V sqlite]. The guard test forbids any SELECT in `src/tbot` [V tests/test_nothing_reads_the_position_price_snapshot.py:87-95]. |
| I1 F19 / I1-21: CLAUDE.md says MAE/MFE "is not stored" | Still stale. The 14 Nov research.md repeats the claim. |
| X4 F10: 5-trade gate false-KEEP rates | Not re-run by me. I take them from X4 [NV]. |
| research.md (14 Nov): zero hits for CSCV, PBO, BH-FDR in `src/tbot` | Right [V grep, 15 Nov]. But LEDGER row M3 already ran CSCV PBO (0.10), a reality check (p 0.52) and a deflated Sharpe (0.000) offline on RSI/MACD settings. So the idea is "built once in research, not in `src/`". |

## 2 What the repo really is

### 2.1 Summary

This is a book companion. It is not a library. It holds 27 chapter folders and nine case studies. Every notebook is a Jupytext pair (`.py` and `.ipynb`). The README says the book "carries no code listings", so these notebooks are the implementation (README:131) [V]. Code is MIT. The AlgoSeek equity file is (c) AlgoSeek. Embedded notebook outputs let me read printed results without running anything.

Four facts limit its use for us.

| Fact | Source |
|---|---|
| It needs Python 3.14 (`requires-python = ">=3.14,<3.15"`). We run 3.12. | pyproject.toml:6 [V] |
| Both option case studies use daily AlgoSeek data for S&P 500 names, 2017 to 2021. `sp500_options` sells ATM straddles to expiry with a daily delta hedge. `sp500_equity_option_analytics` trades equities from option features (Friday close to Monday open, option features lagged one day). We buy single option legs on one stock, intraday. | Both READMEs [V] |
| The shared `ml4t-backtest` engine does not model paired option legs or daily option premium marks. The case study uses its own engine `_htm_backtest.py`. | sp500_options/README.md "Backtest engines" [V] |
| The README does not restate results. The registry holds them. The strategy-analysis notebook says "Neither resolves a statistically reliable edge" and "The validation Sharpe straddles zero". | 18_strategy_analysis.py:690-700, 955-965 [V] |

### 2.2 Module map (verified with `git ls-tree`)

| Path | What it holds | Use for us |
|---|---|---|
| `06_strategy_definition/` | Idea sources, CV foundations (walk-forward, label buffer, embargo, CPCV), case-study overview | Checklist value |
| `07_defining_the_learning_task/` | Data checks, labels (fixed horizon, triple barrier, trend scan), MAE/MFE, IC, HAC inference, multiple testing, causal checks | Highest value |
| `09_model_based_features/` | Kalman, spectral, GARCH, HAR, HMM, regime features | Partial |
| `16_strategy_simulation/` | Backtest first principles, engine parity, Sharpe inference, DSR/PBO/RAS, cost sensitivity | High value |
| `18_transaction_costs/` | Cost taxonomy, spread estimators, impact, cost cliff | Partial |
| `19_risk_management/` | VaR/CVaR, exits, MAE/MFE sizing, stress, drift, deep hedging | Partial |
| `21_rl_execution_hedging/`, `22`-`24` | RL, RAG, graphs, agents | None |
| `25_live_trading/`, `26_mlops_governance/` | Broker demos, order state machine, drift, rollout gate, breakers | Partial |
| `case_studies/sp500_options/`, `sp500_equity_option_analytics/` | Pipelines from labels to holdout | Method only |
| `utils/`, `data/`, `docs/` | Helpers, loaders, guides | None |

### 2.3 README claims against code

| README claim | What the code shows |
|---|---|
| "Rademacher Anti-Serum, White's Reality Check" (README:61-63) | RAS and Rademacher code are in `ml4t/diagnostic` (`rademacher_adjustment.py`, `reality_check.py`). The notebooks call them [V file list]. I did not audit them. |
| Ch9 "all point-in-time correct" (README:160) | Not for `11_hmm_regimes.py`. It fits the model once on the whole sample. The notebook says so itself (11_hmm_regimes.py:855-889). `13_regime_as_feature.py` refits per fold. |
| README: "point-in-time correctness (no look-ahead bias)" for the engine (backtest README) | The library default is `ExecutionMode.NEXT_BAR` (backtest config.py:563). `SAME_BAR` triggers a warning about look-ahead (config.py:595-598) [V @379a4ae1]. But `19_risk_management/02_exit_strategies.py:311` enters at the close of the entry bar. With random entries this is harmless. With a signal on that bar it breaks our rule. |
| Options case study sets `entry_time: friday_close` (setup.yaml:14) | It decides at the Friday close and fills at the NEXT session close (`execution_delay: next_session_close`, setup.yaml:21; 01_feasibility_analysis.py:746-753) [V]. This closes a "not verified" item in research.md. |

### 2.4 Chapter value for us (item d)

I read chapters 6, 7, 16 and the two option case studies in depth, and parts of 9, 18, 19, 20 and 26. Every other verdict rests on the README and titles. Those verdicts are T4.

| Chapter | Verdict | Reason |
|---|---|---|
| 7, 16 | Useful | Method for tests we lack or need to check |
| 6, 19, 26 | Partly useful | Checklists, excursion method, gate structure |
| 9, 18, 20 | Marginal | HAR and range volatility already tested (LEDGER W3 T-A); cost framing equals ours |
| 1, 8, 25 | Marginal | We have the evidence boundary, parity tests and an order log |
| 2, 3, 4 | Worthless now | No L2 or trade prints held (I1-13, I1-14). Equity and SEC data are not our need |
| 5 | Worthless and risky | Synthetic history would blend modelled with recorded data (rule: never blended). It cannot create stress evidence |
| 10 | Worthless | We store titles only (I1-15) |
| 11-15 | Worthless at our n | Rule: nothing adapts below 30. LEDGER W3 T-D excluded a cost-covering next-hour edge on 5,763 decisions |
| 17 | Worthless | One asset, one lot. Caps set size. Kelly or HRP add nothing |
| 21 | Worthless | RL sets size or price, which breaks the model boundary. We run no hedged book |
| 22-24, 27 | Worthless | Our LLM layers are shadow only |

### 2.5 Ten most useful notebooks, in order (item c)

| Rank | Exact path | Gap served | What to take |
|---|---|---|---|
| 1 | `16_strategy_simulation/12_dsr_validation.py` | I4-8, X4-4 | CSCV matrices (884-909), PBO, a check of our DSR (149-183) |
| 2 | `07_defining_the_learning_task/07_multiple_testing.py` | I4-8, X4-4 | BH and Holm pipeline (339-487). Skip its PBO demo (see section 6) |
| 3 | `16_strategy_simulation/11_sharpe_ratio_inference.py` | X4-6, I2-2 | Sharpe standard error (169-193), MinTRL (480-519) |
| 4 | `07_defining_the_learning_task/04_maximum_favorable_adverse_excursion.py` | I4-14, I1-5, X3-14 | Window rule (129-237) and caveats |
| 5 | `19_risk_management/03_position_sizing_mae_mfe.py` | I4-14, I3-5 | Calibration versus future split (847-935). "Separation is not profit" |
| 6 | `07_defining_the_learning_task/03_label_methods.py` | I4-5, I4-9, X4-5 | Uniqueness and N_eff (1100-1169) as a check on our window count |
| 7 | `case_studies/sp500_options/01_feasibility_analysis.py` | X2-9, X2-7 | Cost against premium (416-480), kill conditions (762-776) |
| 8 | `26_mlops_governance/03_safe_model_rollout.py` | X4-1, I4-2, I4-3 | Gate written before the data, minimum effect, same-strategy check (557-680) |
| 9 | `06_strategy_definition/02_cv_foundations.py` | I4-11, I4-13 | Decision-time admissibility table (152-172) for the replay engine |
| 10 | `09_model_based_features/11_hmm_regimes.py` | X1-1, X1-6, X3-10, I1-7 | Filtered not smoothed (338-420). Simple rule first. Full-sample fit caveat (855-889) |

Next two: `26_mlops_governance/02_online_drift_detection.py` (X4-8) and `19_risk_management/02_exit_strategies.py` (I3-5, I3-6; replicates our closed row T03).

## 3 Comparison with our code, area by area

Each area has five rows. "Better, equal or worse" is from our point of view.

### 3.1 Buy

| Row | Content |
|---|---|
| Their mechanism | No buy rule. Entry design is feasibility plus labels. Cost per name and per date as a share of premium (01_feasibility_analysis.py:416-480). It asserts the assumed cost range against the measurement (:441-454). Triple-barrier label (03_label_methods.py:589-628). |
| Our counterpart | `risk/cost_gate.py:200 cost_gate` and `:243 passes_cost_gate`. A trade is refused when friction exceeds a quarter of its target (CLAUDE.md section 4). |
| Difference | Their check is a research pre-test. Ours is a live gate, in dollars, on the quote in hand. |
| Verdict | Ours is better for live buying. Equal on method: we also divide by premium. |
| Evidence | T1: shadow picks, n = 1,235 rows, 25 sessions: median full spread 1.8 to 2.2% of mid by DTE bucket [V sqlite]. X2 F11 gives 1.7 to 4.3% (n = 67,775 pairs, 20 sessions). |

### 3.2 Sell

| Row | Content |
|---|---|
| Their mechanism | Gap-aware bar fills: if the open is through the stop, fill at the open; if one bar touches both barriers, the stop fills first (02_exit_strategies.py:224-245). Trailing stop uses the resting stop before the new high (:476-490). Random entries as the control (:331-342). Calibrates a stop from the 90th percentile of MAE on the same trades (:1536-1553, "in-sample"). It says "no slippage, no partial fill, and no spread" (:1825-1827). |
| Our counterpart | `risk/exits.py:2096 should_exit`: severity order. The stop is tested against the sellable bid, not the mid (:2124-2128; `sellable_mark` :3061). `macd_rsi_watch.py:537-539` tests the stop before the target. |
| Difference | They price on bars with no spread. We price on bids and charge fees. Their extra is a named gap-through convention. In quote rows a gap shows as a lower or stale bid. |
| Verdict | Ours is better. Their own text agrees with our closed row T03: "the ranking by return is not" supported (:1818-1821). |
| Evidence | T1: LEDGER T03 (13 exits, all negative). T3: notebook text. |

### 3.3 Predict

| Row | Content |
|---|---|
| Their mechanism | IC with horizon-aware Newey-West (lags = horizon - 1) on all overlapping labels (06_ic_inference.py:240-320). Label uniqueness weights (03_label_methods.py:879-905). HAR and range estimators (09_har_rough_volatility.py:386-427). |
| Our counterpart | `learning/shadow.py:1341 independent_rows`. It sorts by (resolve_after, cycle_at) and keeps a row if it starts after the last kept end. This is the earliest-end rule, so it returns the largest possible set of disjoint windows. LEDGER W3 T-A: HAR-RV beats the 21-day window (Holm p 0.0008). T-D: no cost-covering next-hour edge. |
| Difference | HAC keeps every row and widens the error bar. We drop 93 to 95% of rows. Average uniqueness gives N_eff 41.0 (all opening_drive) and 32.7 (allowed); we count 33 and 24 [V sqlite, my calc]. |
| Verdict | Equal in validity. Ours is stricter. I checked the Parkinson, Garman-Klass and Rogers-Satchell constants by simulation (section 4.8). They are right. |
| Evidence | T1 for the counts. T3 for the notebooks. |

### 3.4 Crash and regime

| Row | Content |
|---|---|
| Their mechanism | HMM with filtered probabilities (11_hmm_regimes.py:249-300, 338-420). Per-fold refit (13_regime_as_feature.py:668-672). "Two rules that need no fitting set the bar" (11_hmm_regimes.py:871). Stress windows with a lagged state (06_stress_testing.py:1017-1070). Breaker state machine CLOSED, OPEN, HALF_OPEN (26/04_circuit_breakers.py:125-255). |
| Our counterpart | Kill switch (`Engine._kill_switch`), cumulative drawdown halt (`risk/drawdown.py:81`), consecutive-loss halt (`risk/losing_streak.py`). The shock detector only records (I3-8 [NV by me]). No regime tag is stored beside any decision (X1-1). |
| Difference | Breakers: equal. Ours latch until a person clears them (`risk/drawdown.py:81` file, `clear`/`resume_below` at :240-250). Theirs retry after a timeout. Regime: they have a method and we store nothing. |
| Verdict | Breakers equal, ours safer. Regime tag: a rule-based tag is worth storing. An HMM is worse for us: LEDGER M5 and M6 found 0 of 10 and 0 of 8 regime or context conditions net-positive, and X1 F35 finds one stock and 22 VIX episodes. |
| Evidence | T1 ledger. T3 notebooks. |

### 3.5 Option spreads

| Row | Content |
|---|---|
| Their mechanism | Short ATM straddle held to expiry, so one entry cost (sp500_options/README.md). Cost as a share of premium (01_feasibility_analysis.py:441-454). Cost-survival note: for options the spread, not a commission, is the cost (20_strategy_synthesis/06_cost_survival.py:472-491). No long spreads, no verticals. |
| Our counterpart | No multi-leg path: `broker/webull.py:2720-2742` refuses more than one leg [V]. The shadow arm is broken (X2 F10). X2 F11 to F14 measured single, vertical, condor and calendar costs. |
| Difference | They study selling at EOD on 172 names. We studied buying and selling on TSLA with intraday quotes. |
| Verdict | Equal on framing. They add nothing on spreads. See 3.9. |
| Evidence | T1: X2 F11 to F13. T3: notebook. |

### 3.6 Self-learning

| Row | Content |
|---|---|
| Their mechanism | Promotion gate as a conjunction of five thresholds fixed before the data: minimum Sharpe gain, minimum sessions, signal correlation, position agreement, drawdown ratio (26/03_safe_model_rollout.py:557-680). Two drift detectors calibrated on a quarter the test does not judge (26/02_online_drift_detection.py:448-560). |
| Our counterpart | `learning/shadow_auto_promotion.py` (5 trades, absolute test, X4 F10). `learning/parameter_tuner.py:596 propose_nudge` (winners-only target, X4 F12). `learning/tier_promotion.py:396 compute_eligibility` (counts rows). `learning/calibration.py:826 calibrate` (step of 1/3 at any n >= 30, X4 F15). |
| Difference | Their gate is paired, has a minimum effect, a minimum session count and a same-strategy check. Ours is absolute at 5 trades. Their thresholds are "defensible in shape" but "not calibrated" (03_safe_model_rollout.py, known limitations). |
| Verdict | Theirs is better in structure. Copy the structure, never the thresholds. |
| Evidence | T1: X4 F10, F11, F13 [NV: not re-run by me]. T3: notebook. |

### 3.7 Backtesting

| Row | Content |
|---|---|
| Their mechanism | DSR, PBO and RAS (12_dsr_validation.py), Sharpe inference (11_sharpe_ratio_inference.py), BH and Holm (07_multiple_testing.py), CPCV and nested walk-forward (06/02_cv_foundations.py:770-1065). Engine default `NEXT_BAR` with `QUOTE_SIDE` fills (backtest config.py:563; README "Quote-Aware Execution"). |
| Our counterpart | `research/trials.py:55-141` (benchmark and DSR). `research/readiness.py:230-479` (gate). `research/event_study.py:684 holm_adjust`. `research/backtest.py:12` (fill on the NEXT snapshot, never the signal snapshot). `option_book_replay.py`, `intraday_exit_replay.py`. No PBO. No BH. |
| Difference | The formulas match (section 4). They have PBO and BH. We have quote-side option fills with fees. Their engine does not model option legs. |
| Verdict | Formulas equal. Their extras have little power or change no verdict at our n (4.6, 4.7). For options ours is better. |
| Evidence | T1: section 4 numbers. |

### 3.8 Data

| Row | Content |
|---|---|
| Their mechanism | Registry of every run, addressed by a hash of its spec (sp500_options/README.md, "Run Log"). Decision-time admissibility table with five leak channels (02_cv_foundations.py:152-172). Daily chains 2017 to 2021 [NV: data README not read]. |
| Our counterpart | `research/trials.py:169-173` hashes each config (sha256, 16 characters). Parquet book, one snapshot per 60 s cycle, 44 sessions (I1 F4). No settings history (I1-3). |
| Difference | They have 5 years at 1 point a day. We have 44 sessions at 390 points a day. Their registry covers runs. Ours covers configs only. |
| Verdict | Equal on hashing. Tiers must stay apart. Their five-channel table is worth copying as a test list (R3-10). |
| Evidence | T1: I1 F4, F5. T3: notebook. |

### 3.9 Option cost against premium: their feasibility analysis against our X2 (item b)

| Question | ml4t sp500_options | Our X2 | Comparable? |
|---|---|---|---|
| Instrument | ATM straddle, about 30 DTE, sold, held to expiry | Single legs, delta .08 to .45, 1 to 45 DTE, bought. Also verticals and condors | No |
| Quotes | One end-of-day quote per contract per day, 2017 to 2021 | Recorded Webull chain, half-hour marks, quote age at most 30 s, 20 sessions | No |
| Cost definition | (combined ask - combined bid) / combined mid, one crossing = half | Full bid-ask of each leg, crossed once, times 100 (X2 method) | Yes: both are full spread over mid |
| Level | Median stock 11.84% of premium (70.1 bps of share price). Cheapest fifth about 9%. Range under 4% to about 27% (01_feasibility_analysis.py:733-738 and chart text) | TSLA single legs 1.7 to 4.3% of mid (X2 F11). Verticals 6.9 to 44.6% of debit. Condors 8 to 42% of credit | Yes |
| Move against cost | Median 5-session premium move is 1.00x the round trip. 49.7% of entries move more than the full round trip | Friction-only break-even move 4.4 to 10.8 bp for singles (X2 F12) | Different unit |
| Assumed cost | 2 to 5% of premium per crossing (setup.yaml:76) | Gate: friction at most $3.00 a contract | Different unit |
| Volatility gap | Mean about zero, positive on 59.6% of sessions | LEDGER T08: TSLA ATM implied minus realised -0.7 vol points (CI -3.8 to +1.7) | Both near zero. Units differ [NV] |
| Result | "Neither resolves a statistically reliable edge" (18_strategy_analysis.py:690-700) | LEDGER T04, T09b: no positive cell | Agree |

My judgement. Five points.

1. The method is sound. The denominator is the premium. They measure per name and per date. They write down what would send the design back (01_feasibility_analysis.py:762-776). We already do all three.
2. The level does not transfer. TSLA singles at 1.7 to 4.3% sit at the tight end of their universe. So spread share is not our binding cost. Theta is. LEDGER T04 shows carry plus friction of $12.7 at 09:35 and $3.1 at 12:00. Their seller earns theta. Our buyer pays it.
3. Their exceedance curve is direction-blind (01_feasibility_analysis.py:560-563 says so). For a buyer, half of the large moves are losses. The signed version is the excursion table in R3-1.
4. Their data are end-of-day. Closing spreads can be wider than intraday spreads. The 11.84% is not a TSLA number and not an intraday number [T4].

5. The sibling study `sp500_equity_option_analytics` trades equities, not options. It charges 13 bps a round trip. Its median 5-session move is 209 bps, 16 times that cost, and 96.5% of moves exceed it (case_studies/sp500_equity_option_analytics/01_feasibility_analysis.py:722-724). Cost is not binding there, so it says nothing about option spreads.

Verdict: agree with X2 F11 and X2-9. Do not import their numbers or their level. Take the method only.

## 4 Correctness audit of the repo's code that we might copy

I re-typed each formula and ran it with `python -I`. I did not run repo code. "Ours" means `src/tbot/research/trials.py` and `readiness.py`. "Notebook" means the ml4t file named.

### 4.0 Verdict summary: where ours is right, different or wrong

| Item | Ours | Verdict |
|---|---|---|
| Deflated Sharpe formula | `trials.py:115-141` | Right. Same result as the notebook on the same inputs. The library's 2025 form differs by design |
| Expected best noise Sharpe | `trials.py:55-76` | Right. The approximation errs 0 to 2.5% high for N from 3 up |
| Minimum backtest length | `trials.py:78-87` | Different. A loose upper bound, 1.45 to 1.9 times the exact form |
| Sharpe standard error | `trials.py:90-112` | Right form. Asymptotic, so 7.5% low at n = 30 and up to 24% low at an observed Sharpe of 0.4 |
| Benchmark variance in the gate | `readiness.py:444-445` | Different. A stand-in at the observed Sharpe. Effect under 1% |
| Sharpe estimate in the gate | `readiness.py:95-110` | Different. Population sd, 1.7 to 2.7% high |
| `Metrics.sharpe` | `metrics.py:180-181` | Wrong unit (per trade times sqrt(252)). Rank-neutral. Not displayed |
| Holm adjustment | `event_study.py:684` | Right |
| Independent windows | `learning/shadow.py:1341` | Right. It is the optimal greedy rule |
| CSCV and PBO, BH-FDR | absent in `src/` | Not built. PBO was run offline in LEDGER M3 |

### 4.1 Deflated Sharpe ratio: ours against the notebook, same inputs

Inputs (12_dsr_validation.py:199-223): annual Sharpe 1.5, skew -0.3, kurtosis 4.0, n = 252, N = 50 trials, trial variance 0.5 per year.

| Form | DSR | Note |
|---|---|---|
| Ours (`trials.py:115-141`) | 0.4572 | Benchmark 0.1014 per day |
| Notebook local (12_dsr_validation.py:149-183) | 0.4572 | Benchmark 1.6096 per year, which is 0.1014 x sqrt(252) |
| Library 2025 form, printed in the notebook output | 0.4082 | I reproduce 0.40808 |

Result. Our formula is the notebook's formula. The library differs in two ways. It multiplies the Sharpe variance by 0.46334 squared at K = 50. That factor is the sd of the maximum of K standard normals, from a table in `sharpe_inference.py:28-48`. It divides by n, not n - 1 (`sharpe_inference.py:228-233`). I got 0.40808 with both changes, so I read the library right. The effect is small and pushes the z-score away from zero in whichever direction it already points. Do not copy the library form. [V calc; T3]

### 4.2 Expected best Sharpe from noise (`trials.py:55-76`)

| N | Our formula | Exact expected maximum of N normals | Error |
|---|---|---|---|
| 2 | 0.5198 | 0.5642 | -7.9% |
| 10 | 1.5746 | 1.5388 | +2.3% |
| 86 | 2.4771 | 2.4532 | +1.0% |
| 1,034 | 3.2646 | 3.2510 | +0.4% |

The formula is the standard Euler-constant approximation. It is within 2.5% for N from 3 to 1,034. It errs high, which suits our policy. The docstring anchors (`trials.py:9-11`) follow from it with the factor sqrt(252/10): 2.61, 7.90, 12.70 [V calc]. Our quantile function (`option_backtest.py:650`, Acklam form) agrees with scipy within 5e-9 at the 12 points I tested.

### 4.3 Minimum backtest length (`trials.py:78-87`)

Ours is 2 ln(N) / SR^2. The exact form is the square of E[max z] divided by SR^2. At SR = 1:

| N | Ours (years) | Exact form (years) |
|---|---|---|
| 10 | 4.61 | 2.48 |
| 86 | 8.91 | 6.14 |
| 1,034 | 13.88 | 10.66 |

Ours is an upper bound. The docstring says "about 4.6 years" for ten configurations. The exact answer is 2.5 years. This is not wrong, because the bound errs high, but it is not the number the docstring implies. [V calc]

### 4.4 Sharpe standard error (`trials.py:90-112`)

Both ours and `11_sharpe_ratio_inference.py:169-193` use V = (1 - skew x SR + (kurt - 1)/4 x SR^2) / (n - 1). With a normal law this is (1 + SR^2/2) / (n - 1) [V formula match].

I checked it by Monte Carlo. Law: 30% win +$58.33, 70% lose -$25. True mean 0, skew 0.87, kurtosis 1.76. Per-trade Sharpe over n = 30 trades, 200,000 runs.

| Quantity | Value |
|---|---|
| Observed sd of the Sharpe estimate | 0.2007 (population sd), 0.1973 (sample sd) |
| Formula at true SR = 0 | 0.1857 (7.5% low) |
| Formula with this law's skew and kurtosis at observed SR 0.2 | 0.1695 (16% low) |
| Same at observed SR 0.4 | 0.1534 (24% low) |

The formula is asymptotic. At n = 30 it understates the spread, and it understates it more when it is evaluated at a positive observed Sharpe on a positively skewed payoff. A null book can show 0.2 or 0.4 by luck, and our code uses that value in the formula. The notebook says the same: the formulas are asymptotic and the intervals are "optimistic rather than conservative" at short lengths (11_sharpe_ratio_inference.py:1210-1212). [V calc; T1 on my law]

### 4.5 Our noise-benchmark gate (`readiness.py:439-447`)

The gate computes the cross-trial variance with `sharpe_estimate_variance(sharpe, n, skew, kurt)`. It uses the book's own observed Sharpe, skew and kurtosis. The library defines the benchmark variance as the variance of Sharpe estimates across the trials (`sharpe_inference.py:252-253`). So ours is a stand-in. The stand-in is evaluated at the observed Sharpe, not at the null (Sharpe 0).

I simulated 60,000 zero-edge books of 30 trades each at N = 86. I counted books whose Sharpe beats the benchmark.

| Payoff law (true mean 0) | Pass as coded | Pass with null variance 1/(n-1) | Median benchmark as coded (null: 0.460) |
|---|---|---|---|
| Normal, sd $36 | 0.81% | 1.00% | 0.461 |
| 30% win, skew 0.87 | 0.24% | 0.65% | 0.443 |
| 10% win +$190 / 90% lose -$21.11, skew 2.67 | 0.72% | 0.04% | 0.411 |
| 5% win +$400 / 95% lose -$21, skew 4.13 | 0.30% | 0.01% | 0.406 |

So the stand-in is self-referential. A lucky big win raises the Sharpe, and positive skew then lowers the benchmark. For a lottery-shaped payoff the false-pass rate is 18 to 30 times the null form (the null rates, 0.04% and 0.01%, are too small for a sharper ratio). In absolute terms it stays under 1%. The gate also needs the Wilson bound and a positive recent third, so the effect is small. [V MC; T1 on my laws]

On our real record, the effect is nil. The best book is `K0946_call`: n = 19, mean +$34.35, per-trade Sharpe 0.228. Benchmark as coded 0.570. Benchmark with null variance 0.584. Deflated Sharpe 0.069. Both forms refuse it. [V lab_events.jsonl, 547 closes]

The library's definition of this variance (across trials), measured over our 23 books' per-trade Sharpes, is 0.175 (sd 0.419). It is 3 to 12 times the stand-in (1/(n-1) for n from 19 to 68). But it is inflated by real differences between books and by mirror books (`_inv`, with opposite signs). Do not switch to it. [V calc]

### 4.6 CSCV and PBO

I re-derived CSCV from `12_dsr_validation.py:884-909`: split into S blocks, take all C(S, S/2) halves as in-sample, the rest out-of-sample, pick the in-sample best, rank it out of sample, count the share below the median.

| Check | Notebook output | My result |
|---|---|---|
| All-noise PBO, 20 strategies, 4,800 rows, S = 10, seed 42 | 0.702381 (252 combinations) | 0.702381 |
| Mixed universe (3 of 20 with Sharpe 1.5) | 0.0 | 0.0 |
| Block sweep S = 4, 6, 8, 10, 12, 16 | 0.0 for all | 0.0 for all |

My code reproduces the notebook's printed numbers to six digits. The CSCV recipe in the notebook is right.

Now the harsh part. A single noise PBO is a random number with a wide spread. Under pure noise:

| Shape | Mean PBO | Sd | 5% to 95% band |
|---|---|---|---|
| 20 strategies, 4,800 rows, S = 10 | 0.503 | 0.198 | 0.20 to 0.85 |
| 23 strategies, 27 sessions, S = 6 | 0.489 | 0.208 | 0.15 to 0.80 |
| 23 strategies, 27 sessions, S = 8 | 0.483 | 0.192 | 0.17 to 0.80 |
| 23 strategies, 27 sessions, S = 10 | 0.483 | 0.187 | 0.18 to 0.81 |

Our lab books give these values (23 books, 27 sessions, daily net P&L):

| Metric | S = 4 | S = 6 | S = 8 | S = 10 |
|---|---|---|---|---|
| Sharpe per session | 0.167 | 0.200 | 0.271 | 0.377 |
| Mean P&L per session | 0.333 | 0.400 | 0.386 | not run |

Every value is inside the noise band. The metric choice moves the answer by a factor of about 2. So PBO cannot tell us anything at our size. It also measures rank persistence, not edge. Our own LEDGER row M3 shows this: PBO 0.10 with a reality-check p of 0.52. And structural differences persist without any edge: three `K0946` books share the same 19 entries, so they rank together.

Two code points in `compute_pbo` (backtest_overfitting.py:156-213). First, ranks come from `argsort(argsort(...))`, so ties break by array order, not by average rank. In our data the out-of-sample vector has tied values in every one of the 20 and 70 splits (identical books). Second, there is no NaN check. In numpy, `argmax` returns the index of a NaN (I checked `argmax([1, nan, 3])` = 1) and NaN sorts last. So a NaN is both in-sample best and out-of-sample best. The notebook avoids NaN with a variance floor of 1e-12 (`:875`). The library function does not. The strict `>` against (n+1)/2 (`:200-201`) leaves out a rank exactly at the median. Whether the original paper counts that rank is [NV]. [V code, V numpy, T1]

### 4.7 Benjamini-Hochberg and Holm

`benjamini_hochberg_fdr` (false_discovery_rate.py:20-107): the step-up scan, adjusted p as a running minimum of n x p / rank from the top (:93-97). This matches the textbook form. `holm_bonferroni` (:110-205) matches too. Our `event_study.py:684 holm_adjust` uses (m - rank) x p with a running maximum. It matches.

Test vector (15 p-values I typed: 0.0001, 0.0004, 0.0019, 0.0095, 0.0201, 0.0278, 0.0298, 0.0344, 0.0459, 0.324, 0.4262, 0.5719, 0.6528, 0.759, 1.0):

| Procedure | Rejections at 0.05 | First adjusted p values |
|---|---|---|
| BH (library logic) | 4 | 0.0015, 0.003, 0.0095, 0.0356 |
| Holm (our logic) | 3 | 0.0015, 0.0056, 0.0247, 0.114 |

BH needs independent or positively dependent tests. Our lab has mirror books, which are negatively dependent. So use the Benjamini-Yekutieli form, which divides by c(m) = sum of 1/j. c(m) is 3.55 at m = 19, 3.73 at m = 23, 5.04 at m = 86 [V calc]. On our data none of this changes a verdict. The best book has t = 0.97, so its adjusted p is 1.0 under either rule.

### 4.8 Other formulas I checked

| Formula | Source | Check | Result |
|---|---|---|---|
| Parkinson, Garman-Klass, Rogers-Satchell variance | 09_har_rough_volatility.py:386-427 | Simulated Brownian paths, 4,000 x 4,000 steps, true variance 1 | Means 0.972, 0.967, 0.970 (grid bias low). Efficiency against close-to-close 5.07, 8.10, 6.57 |
| Cornish-Fisher quantile, Student-t shortfall, Kupiec test | 19/01_var_cvar.py:228-239, 352-359, 517-529 | Hand and numeric checks (skew -0.5, kurtosis 3, 5%; df 4; n 250 with 10 exceptions) | z = -1.7217 against -1.6449. Shortfall 3.20287 both ways. Kupiec LR 0.5634, p 0.453. All match |
| MinTRL | 11_sharpe_ratio_inference.py:504 | `K0946_call`: Sharpe 0.228, n = 19 | 54.4 trades to reach significance if 0.228 were the true Sharpe; 19 held |

### 4.9 Look-ahead, same-bar fills, NaN, off-by-one, annualisation

| Topic | Finding | Where |
|---|---|---|
| Off-by-one in excursion window | `compute_excursions` slides a window of h + 1 bars from t. The entry bar is inside it. The docstring says `high[t:t+h]`, which is h bars. With high and low supplied, the entry bar's own range inflates both excursions. The chapter 7 notebook fixes this in its own code and says why (04_maximum_favorable_adverse_excursion.py:51-55, 196-201). | ml4t/diagnostic excursion.py:258-259 [V @166b2a8c] |
| Same-bar entry | Entry at the close of the entry bar, exits scanned from the next bar. Harmless with random entries. A signal on that bar would break our rule. | 19/02_exit_strategies.py:311 [V] |
| Forward fill of prices | `forward_fill()` on missing prices breaks "unknown is None". | 16/01_backtest_first_principles.py:193 [V] |
| Full-sample HMM fit | Filtered probabilities use parameters fitted on all sessions. The notebook says so. | 11_hmm_regimes.py:855-889 [V] |
| Circular stop calibration | The 90th percentile of MAE is taken over trades already stopped by an ATR rule. If more than 10% were stopped, the answer is the stop itself. The notebook prints no stopped share [NV]. CLAUDE.md section 5 names the same problem. | 19/02_exit_strategies.py:1499-1537 |
| Annualisation | `breakeven_alpha` says "one-way turnover" but multiplies by a round-trip cost, so the unit reads as a 2x error. The numbers in the same file treat turnover as round trips. | 18/_cost_analysis.py:285-296 [V] |
| PSR variance floor | If the variance term is not positive it is set to 0.01, a silent constant. Ours floors at 1e-12. | sharpe_inference.py:92-94 [V] |
| Next-bar default | `NEXT_BAR` is the default. `SAME_BAR` warns. | backtest config.py:563, 595-598 [V] |

## 5 Enhancement points for us

Verdicts: DO = build with tests. STUDY = measure first, or needs the operator. SKIP = do not do. Effort S, M or L. Evidence tier: T1 measured by me in our data, T3 notebook or library (original papers not opened).

### 5.1 Summary table

| ID | Area | What | Evidence | Why it matters | Prior work | Effort | Risk | Verdict |
|---|---|---|---|---|---|---|---|---|
| R3-1 | Sell, Self-learning, Data | Offline MAE/MFE excursion table from stored paths (study in 5.3) | T1 counts, T3 method | Measures stop overshoot and stop regret. Closes I4-14, X3-14 | LEDGER T03 (13 exits negative), wk-dynamic-exit-replay | M | Low offline | STUDY |
| R3-2 | Backtesting, Self-learning | PBO as a labelled report with a noise band. Never a gate | T1 MC and lab data, T3 | Stops a PBO of 0.2 to 0.4 being read as evidence | LEDGER M3 (PBO 0.10, RC p 0.52), W2 | S | Misreading | STUDY |
| R3-3 | Backtesting | BH and BHY beside `holm_adjust` | T1 vector, T3 | Needed once any book has p < 0.05. Changes no verdict today | `event_study.py:684` | S | None | STUDY |
| R3-4 | Self-learning | Promotion gate that is paired, has a minimum effect, and is written before the window | T3 (26/03), T1 via X4 F10 [NV by me] | The 5-trade absolute gate writes live settings | X4-1, I4-2, I4-3 | S-M | Slower loop | STUDY (needs operator) |
| R3-5 | Backtesting | Remove sqrt(252) from `Metrics.sharpe`. Show per-trade Sharpe, its error, trades needed | T1 (`K0946_call`: 3.62 after the factor, against 0.228 +/- 0.24 per trade; no screen shows it) | Stops a wrong number being quoted if a screen ever shows it | research.md note 6, X4-6 | S | None | DO |
| R3-6 | Backtesting | Average-uniqueness N_eff as the sample floor | T1 (41.0 vs 33; 32.7 vs 24) | It would lift 24 to 32.7 with no new data | CALIB-INDEP | S | Floor loosened | SKIP |
| R3-7 | Self-learning | Effective trial count K_eff shown beside N | T1 (effective rank 8.36 of 23) | Shows how much of N is duplicate | X4 F4, F5 | S | Low | STUDY (report only) |
| R3-8 | Crash and regime | Causal rule-based regime tag stored per decision. No HMM | T3 (11_hmm takeaways), T1 ledger M5, M6 | Nothing can be learned about regimes without a tag | X1-1, X1-6, I1-7 | M | Low | STUDY |
| R3-9 | Self-learning, Data | Record-only drift monitors on spread and fill error, calibrated on a separate window | T3 (26/02) | Cost, fill and volatility are the only levers with enough n | X4-8 | M | Low | STUDY |
| R3-10 | Backtesting | Leakage-channel test list for the replay engine | T3 (02_cv_foundations:152-172), T1 (I4-13) | The drive-gate replay leaks the future today | I4-11, I4-13 | S | None | DO |
| R3-11 | Backtesting | Adopt `ml4t-diagnostic`, `ml4t-backtest` or the notebooks as dependencies | T3, T1 | See section 6 | research.md | M | High | SKIP |
| R3-12 | Backtesting | Evaluate the noise benchmark at the null variance | T1 MC | Effect under 1% absolute. K0946 benchmark 0.570 against 0.584 | X4 F14 | S | None | SKIP |

### 5.2 Design detail

R3-6, R3-11 and R3-12 are SKIP and need no design.

| ID | Integration design (no code) | Data | Guard tests (named after the mistake) | Rollback | Rules touched |
|---|---|---|---|---|---|
| R3-1 | New offline script outside `src/tbot` (for example under `scripts/`). It reads `position_price_snapshot`, `held_watch/*.jsonl`, `post_exit_price_trace` and the parquet book (through the de-duplicating loader). It writes its own derived file, not the ledger. The reader must sit outside `src/tbot`, because `tests/test_nothing_reads_the_position_price_snapshot.py:87-95` bans any SELECT inside it. The operator decides. | Stored paths (5.3) | `test_an_excursion_window_never_opens_on_the_decision_snapshot`. `test_a_quote_older_than_60s_never_sets_an_extreme`. `test_a_long_is_measured_on_the_bid_from_the_entry_ask`. `test_a_path_cut_by_our_own_exit_is_marked_censored`. `test_an_unknown_quote_is_none_not_zero`. `test_a_lot_with_fewer_than_3_fresh_points_is_not_summarised` | Delete the script and its file. No setting | Section 5 (floor 30, point in time, tiers apart, degraded periods out). Section 2. Section 7 |
| R3-2 | New function in `research/trials.py`: CSCV over a sessions-by-books matrix, with a noise band from shuffled data. Pre-register the metric (mean P&L per session) and S = 6. Ties get average rank. NaN raises. Output is a string, never a gate. | Per-session book P&L (exists in `lab_events.jsonl`) | `test_pbo_of_pure_noise_lands_inside_its_own_band`. `test_a_nan_performance_is_refused_not_ranked`. `test_tied_books_share_an_average_rank`. `test_no_gate_reads_pbo` | Delete the function | Section 5. Section 8 |
| R3-3 | New `research/multiplicity.py` beside `holm_adjust`. BHY with c(m). One p per hypothesis in `trials.json`. A `None` p stays in the family. | Registered hypotheses | `test_bh_rejects_more_than_holm_on_the_fifteen_value_vector`. `test_bhy_divides_by_the_harmonic_sum`. `test_a_none_p_stays_in_the_family` | Delete | Section 5 (honest search count) |
| R3-4 | In `learning/shadow_auto_promotion.py` (lines 194, 326, 518 per X4): grade the candidate value against the live value on the same cycles, net of fees. Write the minimum effect, window count and session count into the code before the window opens. Add a fire-overlap check. | Candidate and incumbent P&L per cycle | `test_a_candidate_is_graded_against_the_incumbent_on_the_same_cycles`. `test_a_threshold_is_fixed_before_the_window_opens`. `test_a_candidate_that_fires_on_other_cycles_is_held_not_promoted` | Row `shadow_auto_promotion_enabled` false (exists) | Section 5. The 9 Nov operator override sets the floor at 5, so he must agree |
| R3-5 | `research/metrics.py:180-181`: sample sd, no annualiser. Keep `strategy.py:215` unchanged. Print per-trade Sharpe, its error and trades needed. | None | `test_ranking_is_unchanged_by_removing_the_annualiser`. `test_sharpe_uses_the_sample_sd` | Revert | Section 8 |
| R3-7 | Extra column on the lab leaderboard. Effective rank of the correlation matrix. Print T and N beside it. | Per-session matrix | `test_k_eff_never_lowers_the_trial_count_a_gate_reads` | Remove column | Section 5 (trials.py:189-198 errs high on purpose) |
| R3-8 | Store a rule tag in `shadow_decision_features` (66 rows exist). For example: prior-session TSLA range percentile against a trailing window that ends before the decision day. Add VIX only if the free Cboe delayed feed (I1 F23) is stored first. | Bars (exist), VIX [not stored] | `test_a_regime_tag_reads_only_bars_closed_before_the_decision`. `test_a_threshold_window_ends_before_the_decision_day` | Drop the column | Section 1, Section 5. No model sets a number |
| R3-9 | Record-only monitors on `touch_residual` and quoted spread. Calibrate on a pre-registered early window (for example the first 20 sessions). Judge on later ones. Show an independent turbulence reading beside every alert. | Option book, fills | `test_a_detector_is_never_judged_on_its_calibration_window` | Remove monitor | Section 2. Never loosen the cost gate (section 4) |
| R3-10 | Put the five channels into the I4-11 design as tests: label horizon, standardiser, threshold or setting as of t, survivorship, point-in-time lessons. | Settings history (I1-3 gap) | `test_a_replay_reads_settings_as_of_the_decision_time`. `test_a_replay_reads_lessons_as_of_the_decision_time` | None | Section 1, Section 5 |

### 5.3 Study R3-1 in full (item a): MAE/MFE on our stored paths

**What exists** [V sqlite, 15 Nov 2026].

| Source | Content | Count |
|---|---|---|
| `position_price_snapshot` | bid, ask, mark, quote age per cycle, real lots only, 29 Oct to 12 Nov | 14 lots, 2,319 rows, 7 sessions, 11 disjoint windows |
| of which fresh | quote age at most 15 s / 15 to 60 s / 60 to 300 s / over 300 s | 870 / 154 / 702 / 593 rows |
| Lots with at least 100 rows at 60 s or fresher | 405C (4 Nov) 140, 380C (6 Nov) 176, 395C (9 Nov) 236, 400C (9 Nov) 236 | 4 lots. The last two opened 51 s apart: one path. So 3 independent dense paths |
| Lots with 4 or fewer fresh rows | the two 29 Oct puts, two 5 Nov puts, the 6 Nov 367.5C | 5 lots |
| `held_watch/*.jsonl` | 5-second ticks while a lot is held | 8,583 lines, 9 sessions (23 Oct to 12 Nov) |
| `post_exit_price_trace` | path after our exit | 399 rows, 6 lots, from 10 Nov |
| Lab closes | 547 closes, 373 distinct trades, 27 sessions | 82 disjoint windows pooled. Holds up to 6 h. Close reasons: time 343, session end 79, target 64, stop 57, theta 4 |
| Shadow rows | 1,180 graded | 54 disjoint windows pooled (X4 F1) |

The stored path is poor. On the 10 Nov lot (390C, 334 rows) the average quote age is 869 s. Only 35 rows are 60 s or fresher. Any extreme taken from it needs the freshness filter.

**Method (their idea, our rules).**

1. Unit: one lot or one trade. Independent unit: a disjoint window. Print sessions beside it.
2. Entry: the recorded fill price for a real lot. For shadow and lab: the ask at the NEXT snapshot after the decision. The window opens after the fill. It never includes the decision snapshot. (ml4t's notebook rule at 04_maximum_favorable_adverse_excursion.py:196-201. Our `macd_rsi_watch.py:423` already enters at the next bar's open, so its window rule is right.)
3. Measure on the bid. A long sells at the bid. MFE = best fresh bid minus entry ask. MAE = worst fresh bid minus entry ask. Do not use mid, high or low.
4. Count only quotes with age at most 60 s. A stale quote never sets an extreme. Unknown stays `None`.
5. Censoring. A real lot's path ends at our own exit. Calibrating a stop on it is circular (CLAUDE.md section 5 names this). Use `post_exit_price_trace` to extend it, or mark the lot censored. For stop-free paths use the lab and shadow rows, which hold to a horizon.
6. Keep tiers apart: real lots, held_watch, recorded book. Never pool them.
7. Report percentiles only with 30 or more disjoint windows. Otherwise print "insufficient".
8. Calibration and test split in time, as in 03_position_sizing_mae_mfe.py:882-935. Freeze the stop level before the test window. Remember what the notebook says: separation between losers and winners "is not a profit" (:837-843).

**Expected outcome [T4].** Real lots: 11 windows against a floor of 30, so "insufficient". At the 29 Oct to 12 Nov rate of one window per session, 19 more windows need about 4 weeks. Counted by sessions with a lot (0.64 per session), 23 more need about 7 weeks. The lab leg has 82 windows in 27 calm sessions, but it is the modelled tier. It is descriptive, not a stop recommendation. Exit tuning on these entries is a closed question (LEDGER T03). So the table's job is to measure stop overshoot (I3-5) and stop regret, not to tune.

## 6 Gaps and defects in the repo that we must avoid

| # | Defect | Where | Hazard for us |
|---|---|---|---|
| 1 | Excursion window includes the entry bar (h + 1 bars). Docstring says `[t:t+h]`. | ml4t/diagnostic excursion.py:258-259 [V @166b2a8c] | Inflates MFE and MAE. Never import it. The ch7 notebook has the right rule (04_...:196-201) |
| 2 | `compute_pbo` has no NaN check. Ties break by array order. A rank exactly at the median is not counted. | backtest_overfitting.py:156-213 [V code; NaN behaviour V numpy] | A NaN book looks both best in and out of sample, which pushes PBO down |
| 3 | The ch7 PBO demo feeds independent random in-sample and out-of-sample draws. Ch16 says such matrices "do not implement this mechanism". | 07_multiple_testing.py:1404-1416 against 12_dsr_validation.py:830-832 [V] | A reader learns a wrong picture of PBO |
| 4 | Ch7 says a noise PBO sits near one half. The ch16 noise run prints 70.2%. Neither notebook shows the spread (sd about 0.2). | 07_...:1440-1454; 12_...:926-932 [V] | A single value reads as a finding |
| 5 | Ch6 defines PBO as the "fraction of paths whose in-sample rank doesn't hold" and points to chapter 17. PBO is over CSCV splits, and the notebook is in chapter 16. | 02_cv_foundations.py:1061-1065 [V] | Wrong definition |
| 6 | Two different DSR formulas live in one repo. The notebook form gives 0.4572. The library form gives 0.4082 on the same inputs. | 12_dsr_validation.py:186-223 [V] | A result depends on which one is called |
| 7 | `forward_fill()` on missing prices. | 16/01_backtest_first_principles.py:193 [V] | Breaks "unknown is None" |
| 8 | Close-of-entry-bar entries in the exit and MAE notebooks. | 19/02_exit_strategies.py:311 [V] | Breaks "fill on the next bar" if a signal drives entry |
| 9 | HMM fitted once on all sessions, with filtered inference. | 11_hmm_regimes.py:537-543, 855-889 [V] | Parameter look-ahead. README says "all point-in-time correct" |
| 10 | Stop level taken from the MAE percentile of trades already stopped by an ATR rule. In-sample. | 19/02_exit_strategies.py:1499-1537, 1556 [V] | Circular when more than 10% were stopped |
| 11 | `breakeven_alpha` says "one-way turnover" but multiplies by a round-trip cost. | 18/_cost_analysis.py:285-296 [V] | Reads as a 2x error |
| 12 | Promotion-gate thresholds are "not calibrated". Validation window is 63 sessions. | 26/03_safe_model_rollout.py, known limitations [V] | Copy structure only |
| 13 | The option case study suppresses its own PBO as "underidentified" (two CSCV combinations). Two CV folds. | 18_strategy_analysis.py:739, 972, 1512-1513; README "CV Folds 2" [V] | Same low power we have |
| 14 | Python 3.14 pin, licensed data, about 3.1 GB of artifacts. | pyproject.toml:6; docs/what-this-is.md [V] | Cannot run on our 3.12 as-is |

## 7 Side findings about OUR code

| # | Finding | File:line | Size of effect |
|---|---|---|---|
| 1 | The noise benchmark's variance uses the book's own observed Sharpe, skew and kurtosis. It should use the null, or the measured cross-trial variance. | `readiness.py:444-445`; `trials.py:90-112` | False-pass under 1% in all my laws. None on real books (4.5). Docstring note only |
| 2 | `readiness._moments` uses population sd (divides by n). The Sharpe is overstated by sqrt(n/(n-1)): 2.7% at n = 19, 1.7% at n = 30. | `readiness.py:95-110` | Small. Errs the permissive way |
| 3 | `Metrics.sharpe` is mean over population sd times sqrt(252), per trade. Only `strategy.rank` reads it. The ranking is rank-neutral to the constant. No dashboard shows it. Research.md note 6 is right but harmless today. `K0946_call` would print 3.62 against a per-trade 0.228. | `metrics.py:180-181`; `strategy.py:215` | Cosmetic |
| 4 | `minimum_backtest_length` is the bound 2 ln N / SR^2. The exact form is 1.45 to 1.9 times smaller at N = 10 to 86. | `trials.py:78-87` | Errs high |
| 5 | The stored lot path is mostly stale. 37.5% of rows (870 of 2,319) are 15 s or fresher. 25.6% (593) are over 300 s. This bears on I3-2 (long_term sells only on a fresh printed bid). | `position_price_snapshot` [V sqlite] | Any path study needs a freshness filter |
| 6 | CLAUDE.md section 5 and `parameter_tuner.py:68-90` say MAE/MFE is not stored. Real-lot paths are stored (14 lots). | CLAUDE.md:795-796 | Stale text (I1-21) |
| 7 | `independent_rows` is correct. It is the earliest-end-first rule, which maximises the count of disjoint windows. I reproduced 33 and 24. | `learning/shadow.py:1341-1400` | Good |
| 8 | `macd_rsi_watch.scan_exit` measures MFE and MAE on the bar high and low of the underlying, but tests the stop and target on closes. Descriptive only. Window rule is right (entry at next bar's open, :423). | `macd_rsi_watch.py:513-539` | Fine |
| 9 | The 14 Nov scan says CSCV/PBO are missing. LEDGER M3 ran CSCV PBO, a reality check and a deflated Sharpe on 1,152 RSI/MACD settings. Only `src/` lacks them. | LEDGER rows M3 (lines 194, 200) | Stale framing |
| 10 | Our `holm_adjust` matches the textbook step-down on my vector (0.0015, 0.0056, 0.0247, 0.114). | `event_study.py:684-702` | Good |

## 8 Does my evidence agree with the 14 Nov first-scan verdict?

The first scan said: BORROW IDEA, medium confidence. Borrow CSCV/PBO, BH-FDR and MAE/MFE exit calibration. Do not adopt the repo as a dependency.

| Point in the first scan | My result |
|---|---|
| Book companion, not a library. No options engine. Different data tier. | Agree [V]. |
| Verdict "BORROW IDEA" | Agree in kind. Disagree on what is worth borrowing. |
| "Gives audit tools we lack: CSCV/PBO, BH-FDR" ranked first | Overstated. Our `trials.py` already equals the notebook's DSR to four digits. PBO has no power at 27 sessions (noise sd about 0.2, our values sit inside the band). BH changes no verdict (best adjusted p = 1.0). The gap is the trial count (X4 F5: N = 86 against 1,034+) and the independence unit, not the procedure. |
| "MAE/MFE is not stored. The missing piece is recording." | Wrong. Path data exist: 14 lots, 2,319 rows, plus 5-second ticks and 399 post-exit rows. The data are thin (11 disjoint windows) and 62.5% are older than 15 s. |
| MAE/MFE for exit tuning | Exit tuning on these entries is closed (LEDGER T03). The notebook itself says separation "is not a profit". Use it to describe, not to tune. |
| Side note 6: Sharpe = mean / pstdev x sqrt(252) per trade | Right, and harmless: rank-neutral and not displayed. |
| "ch16/01 forward_fill breaks rule (a)" | Confirmed (16/01:193). |
| "Entry timing of the options case study: not verified" | Resolved: decision at Friday close, fill at the next session close (setup.yaml:21). |
| "Requires Python 3.14" | Confirmed (pyproject.toml:6). |
| "Cost-versus-premium framing agrees with our ledger" | Agree, with one limit: our binding cost is theta and the dollar friction line, not the spread share (3.9). |
| Top notebooks list | Similar list. I move the option feasibility notebook from 5 to 7, and add `26/03_safe_model_rollout.py` and `03_label_methods.py`. |

Net: the verdict stands as "do not depend, study a few ideas". The priority list is different. Verify the trial count and window count first. Treat PBO as a report. Treat MAE/MFE as a description.

## 9 NOT VERIFIED

1. I did not open the original papers (Bailey and Lopez de Prado on DSR and PBO, Benjamini and Hochberg, Mertens, Lo, O'Donovan and Yu, Sweeney). I verified formulas by reproducing the notebooks' printed numbers and by simulation. Where a paper prints the `trials.py` anchors is [NV].
2. Whether the paper counts a rank exactly at the median in PBO [NV].
3. I read embedded outputs only for `12_dsr_validation.ipynb`, and the results cell of `01_feasibility_analysis`. Other notebook outputs were not compared.
4. Chapters 10 to 15, 17, 22 to 24 and 27 were judged from the README and titles. Chapters 21 and 25 were read at outline level. Those "worthless" verdicts are T4. `ml4t-engineer`, `ml4t-live` and the purging code in `ml4t-diagnostic/splitters` were not read.
5. The library versions the notebooks use (`ml4t-diagnostic>=0.1.4`) may differ from the SHA I read.
6. Whether TSLA is in the AlgoSeek data. The data README was not read. The units of the volatility gap (-0.0008) are unclear.
7. X4 F10 (5-trade gate Monte Carlo) was not re-run.
8. My PBO and uniqueness figures use the working tree's `lab_events.jsonl` and `shadow_prediction` as of 15 Nov 01:00 to 03:00 ET. These tables keep growing.
9. The exact recipe behind X4's PBO range is not in X4. I matched its range with a mean-P&L metric. That is a guess about its method.
10. The notebook ranking in 2.5 is my judgement.

## 10 Sources

| Source | Where | Date |
|---|---|---|
| ml4t repo, commit 457a6f95bba7e0f0e126c2be8a6f4fa939b07097 | https://github.com/stefan-jansen/machine-learning-for-trading (local: S/repos/ml4t) | read 15 Nov 2026 |
| GitHub API for size, licence | https://api.github.com/repos/stefan-jansen/machine-learning-for-trading | 15 Nov 2026 |
| ml4t/diagnostic at 166b2a8c9be39b528b1ffd21126ca64c91220604 | https://raw.githubusercontent.com/ml4t/diagnostic/166b2a8c9be39b528b1ffd21126ca64c91220604/src/ml4t/diagnostic/evaluation/ (stats/backtest_overfitting.py, stats/false_discovery_rate.py, stats/sharpe_inference.py, stats/effective_trials.py, stats/hac_standard_errors.py, excursion.py) | 15 Nov 2026 |
| ml4t/backtest at 379a4ae1401fc83d61275be91aa297a43154fcbb | https://raw.githubusercontent.com/ml4t/backtest/379a4ae1401fc83d61275be91aa297a43154fcbb/ (README.md, src/ml4t/backtest/config.py) | 15 Nov 2026 |
| Our repo | CLAUDE.md; docs/audit/research/LEDGER-what-has-been-tried.md; docs/research/research.md; src/tbot/research/{trials,metrics,readiness,strategy,event_study,backtest}.py; src/tbot/learning/shadow.py; src/tbot/risk/{exits,drawdown}.py; src/tbot/storage/position_price_snapshot.py; tests/test_nothing_reads_the_position_price_snapshot.py; src/tbot/shadow_learning/compute/macd_rsi_watch.py | working tree, 15 Nov 2026 |
| Our data | ~/.trading-bot/tbot.sqlite3 (read-only), lab_events.jsonl, held_watch/*.jsonl | 15 Nov 2026 |
| Stage-1 reports | S/I1-data.md, I3, I4, X1, X2, X3, X4 | 15 Nov 2026 |
