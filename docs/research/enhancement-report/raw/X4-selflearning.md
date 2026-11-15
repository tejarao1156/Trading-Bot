# X4 Self-learning and validation methods that are valid at our sample size

Date: Sun 15 Nov 2026. Agent X4. Report only. No repo file, setting or ledger row was changed. No profit is promised.

## 1 Scope and method

**What I read.** CLAUDE.md sections 5 to 8 and "Working practice"; the whole LEDGER (231 lines); the W2 note `confidence-methods-2026-10-16.md`; `docs/research/research.md` (summary); `docs/TEJAS-REVIEW.md` (head). Code, whole or by section: `research/{trials,metrics,strategy,readiness,replay_tier}.py`; `learning/{evidence,earned,learned_rate,calibration,tier_promotion,parameter_tuner,parameter_candidates,reading_prior,shadow}.py`; `shadow_learning/learning/{shadow_auto_promotion,drive_earn_back}.py`; `shadow_learning/research/{lab,lab_gates}.py`; `llm/jev_grade.py`. I read the working tree: branch `base_tsla`, HEAD `da48a282` (14 Nov 21:09 ET), 71 files changed and not committed.

**What I queried (read-only).** `~/.trading-bot/tbot.sqlite3` through `sqlite3 -readonly` and Python `mode=ro`. (`ledger.sqlite3` is 0 bytes; the live ledger is `tbot.sqlite3`.) Also `lab_events.jsonl`, `trials.json`, `llm.sqlite3`, and the folder listing of `parquet/option_book` and `bars`. All maths ran in `python -I` with numpy and scipy. Nothing was written. Where I re-implemented repo logic (`compute_metrics`, `eliminate`, `independent_rows`) I say so. I did not run repo code.

**Sample, verified against the brief.**

| Item | Brief | Measured [V] |
|---|---|---|
| Recorded option book | about 6 weeks | 44 date folders, 40 weekdays, 2026-09-16 to 2026-11-13 = 8.3 weeks |
| Fills | about 160 | 163 (158 `webull`, 5 `simulator`), 2026-09-14 to 2026-11-12 |
| Real round trips | n/a | 80 postmortem rows: 43 complete, 5 partial, 32 unavailable; 24 sessions |
| Resolved shadow predictions | about 1,200 | 1,243 rows: 588 WIN, 592 LOSS, 63 UNKNOWN; 26 sessions (2026-09-17 to 2026-11-13) |
| `long_term` shadow rows | n/a | 699 rows; 652 graded; 12 sessions (2026-10-28 to 2026-11-13) |
| Lab books | about 28 | 29 distinct books ever registered; 23 closed a trade; 547 closes (2026-09-15 to 2026-11-13) |
| Floors | 20 and 30 | 30 (readiness, eligibility, `eliminate`), 15 days, 20 (tuner propose), **5** (auto-promotion) |

**External sources.** Primary only. I read robots.txt first. arXiv (abstract pages and one PDF, crawl delay 15 s obeyed), JMLR (no robots file) and Duke (no robots file) were used. AMS, Project Euclid and BMJ returned a bot challenge page; I did not bypass it and I did not use them. davidhbailey.com is a parked domain. No name, email or account id was sent. Fetch date for all: 2026-11-15.

## 2 Findings

### 2.1 The sample is smaller than the row counts say

**F1 [V: SQL on `shadow_prediction`, `long_term_prediction`; `independent_rows` re-implemented from `learning/shadow.py:1341`].** Rows are not observations. Greedy non-overlapping windows give:

| Stream | Graded rows | Independent windows | Sessions |
|---|---|---|---|
| `opening_drive` (all) | 470 | 33 | 18 |
| `opening_drive`, risk-allowed | 119 | 24 | 15 |
| `opening_drive_rich_lifted` | 612 | 5 | 3 |
| `long_term` shadow | 652 | 40 | 12 |
| all shadow signals pooled | 1,180 | 54 | 26 |

So "about 1,200 predictions" is about 24 to 54 independent looks. One day (2026-09-25) supplies 23 allowed `opening_drive` rows.

**F2 [V: calc on the same rows].** After thinning, same-session clustering is gone. The design effect (cluster-robust SE squared over iid SE squared) is 0.67 to 0.99 on the three thinned sets (G = 12 to 18 sessions, so imprecise). The `independent_rows` rule is sound for what it claims. It counts windows, not sessions.

**F3 [V: `lab_events.jsonl`, 547 closes].** Lab books count raw trades, not windows. Seven books with more than 1.2 trades a day show a design effect of 2.11 on average (range 1.17 to 3.18). Only 4 of 23 books have 30 or more raw trades. After dividing by their own design effect, only `E_meanrev` stays at 30 or more (65 / 2.10 = 31).

**F4 [V: trade-key comparison on `(opened_at, occ)`].** Several books are one trade stream. `C_middle`, `D_momentum` and `E_meanrev_inv` share 28 or 29 identical trades with identical net. `C_middle_inv`, `D_momentum_inv` and `E_meanrev` share 29. The 23 books are about 19 distinct streams. `K0946_call` and `K0946_call_hold30m` share all 19 entries and differ only in exit (identical net on 5). Across the 123 book pairs with 8 or more shared days (duplicates included) the median daily-P&L correlation is 0.02, and 20% of pairs are at or above 0.5.

**F5 [V].** The registry counts N = 86 (56 lab rows for 29 books, 24 `chart_rsi_macd` sweep cells, 4 `iv_model`, 2 `cost_model`). The W2 note counts 1,034 program hypotheses (1,198 with extras) and an 8,640-setting sweep outside any family [V as quoted from the note, not re-derived]. The registry holds about 8% of the program count. The readiness gate therefore corrects for a lab family, not for the program. The cost of cheap sweeps, by the code formula (`trials.py:55`): the best of N noise strategies shows z = 2.48 at N=86, 3.27 at N=1,034, 3.83 at N=8,640 (Sidak two-sided z at N=8,640: 4.53). A sweep of 8,640 settings can show a t near 3.8 from noise alone if its settings were independent; they are not, so this is an upper guide.

### 2.2 What the data show

**F6 [V: per-book stats from `lab_events.jsonl`].** Of 23 books, 20 have a negative mean per trade. The three positive books are one hypothesis (the 09:46 call) with three exits: `K0946_call` +$34.4 (n=19, sd $155, t 0.97), `_hold30m` +$22.7 (t 0.79), `_hold3h` +$10.5 (t 0.27). Under a pure null the expected best of 23 normal draws is z = 1.96 (code formula, `trials.py:55`). A best t of 0.97 is below what noise gives.

**F7 [V: DerSimonian-Laird on 19 deduplicated books].** Between-book SD of true means: tau = $12.6 (cluster SE) or $16.8 (iid SE). Pooled mean: -$26.6 or -$28.4. Shrinkage weight on the pooled mean for `K0946_call`: 0.88 or 0.82. Its +$34.4 shrinks to -$19.5 or -$16.9. Heterogeneity test p = 0.051 (cluster) or 0.0017 (iid). Caveat: books are not exchangeable (different structures). Read this as a size check on the winner's curse, not as an estimate.

**F8 [V: `trade_postmortem`].** Real round trips (net): `opening_drive` n=35, 10 sessions, mean -$11.66, sd $24.10, t -2.86. `long_term` n=7, 4 sessions, mean +$146.29, sd $160.95, t 2.40, p 0.053. `macd_rsi` n=1. The exact sign-flip test on 4 sessions cannot return p below 0.0625 one-sided (2^-4). The `long_term` record is the only positive real record. It covers 4 sessions (4, 5, 6 and 12 Nov).

**F9 [V: calc].** Detectable edge at our sizes. Formula: MDE = 2.8 x sd / sqrt(n) (two-sided 5%, power 80%). At n=30 and sd $36 (`opening_drive` windows): $18.4 a trade. At sd $94 (`E_meanrev`): $48.1. At sd $155 (`K0946_call`): $79.2. Round-trip friction in the lab is $15. Trades needed for a $10 edge at sd $36: 102; for $5: 407. A Hoeffding 95% interval for the mean of the 33 `opening_drive` windows (range $182) is -$15.06 +/- $43.

### 2.3 The gate audit

**F10 [V: code plus Monte Carlo] The 5-trade auto-promotion gate.** `shadow_auto_promotion.py:194,326,518` applies `eliminate` at `min_sample=5`. KEEP means mean > 0, profit factor >= 1.2 (or no loss), drawdown <= 35%, and bootstrap lower bound > 0. It is an absolute test on the candidate alone. There is no paired test against the incumbent value.

I re-implemented `compute_metrics` plus `eliminate` and simulated candidates with a true mean of zero (seed 12345; 3,000 runs per cell; 1,000 bootstrap draws):

| Payoff law (true mean 0) | KEEP at n=5 | n=10 | n=20 | n=30 | KEEP at least once, checked at every n from 5 to 30 |
|---|---|---|---|---|---|
| Normal, sd $36 | 7.6% | 4.7% | 3.9% | 3.2% | 20.9% |
| Real `opening_drive` windows, demeaned | 4.5% | 3.0% | 2.8% | 2.4% | 16.3% |
| Coin flip, +/- $36 | 3.1% | 1.3% | 1.9% | 2.4% | 14.7% |
| Skewed: 30% win +$58.33, 70% lose -$25 | 2.8% | 0.8% | 1.0% | 1.7% | 12.9% |
| True mean -$15.06 (the measured value) | 0.5% | 0.07% | 0.03% | 0% | 0.9% |

(The last column used 1,500 runs and 400 bootstrap draws.) The one-sided nominal level is 2.5%. So at n=30 the gate is close to nominal for one test. At n=5 it is up to 3 times nominal. If the check runs at each new trade, the false-KEEP chance per candidate is 13% to 21%. A nightly check sees about 1.6 new windows each time (24 allowed windows in 15 sessions), so the true figure is somewhat lower; I did not simulate that cadence. Percentile-bootstrap under-coverage at small n is documented: "the common bootstrap percentile interval badly under-covers in small samples" (Hesterberg, arXiv:1411.5279, abstract, fetched 2026-11-15) [V]. A coin-flip stream shows 4 or more wins in 5 trades 18.75% of the time (binomial).

**F11 [V: code] A false promotion also resets the evidence clock.** `shadow_auto_promotion.py:552` calls `bump_parameter_version`. `tier_promotion._graded_rows` cuts the record at that version's `started_at`. So each promotion restarts the 30-trade and 5-day window that `compute_eligibility` and DRIVE-EARN-BACK read. A noisy promoter can keep a strategy from ever building the record its own tier gate needs.

**F12 [V: code `parameter_tuner.py:279-445, 653`] The proposal targets are truncated estimators.** Each target is the median of a feature among independent WINNING trades only. A winner can only exist where the rule already fired. So the median is on the already-fired side of the threshold. `opening_drive_move_threshold` and `macd_rsi_adx_flat` are floors: winners sit at or above them, so the target is at or above the current value and the nudge can only tighten. `macd_rsi_rsi_low` is a ceiling: winners sit at or below it, so it can only move down (`rsi_high` mirrors it and can only move up). No loser is read, so no target compares winners with losers. The nudge is one third of the way to the target (`:653`). Result: every proposal moves toward fewer trades whatever the data say. Nothing here measures expectancy; the docstring says so ("a decision, not a validated finding").

**F13 [V: code `tier_promotion.py:438-444`] Eligibility counts rows and calendar days.** `trades = len(graded)` counts shadow rows. `trading_days` counts exchange days elapsed since the window start, not days with a trade. The bar is 30 rows, 5 days, 80% win rate, mean P&L >= 0. A true-coin stream of 30 independent trades reaches 24 or more wins with probability 0.07%. If the 30 rows are 5 perfectly correlated windows, 4 wins of 5 gives 18.75% (limit case). Live example: `opening_drive` has 119 allowed rows and 24 windows (4.96 to 1). It fails today on win rate (22.7%). DRIVE-EARN-BACK reads this gate.

**F14 [V: code and arithmetic] The lab readiness gate is strict, not weak.** `assess_readiness` uses a Sidak z of 3.43 at N = 86, a per-trade noise Sharpe benchmark of 0.46 at n=30 (t-equivalent 2.52; 0.606 and t 3.32 at N = 1,034), 15 days, a recent-third test and a 10% haircut. With z = 3.43, a Wilson lower bound above 50% needs 25 wins in 30 (83%), and is impossible at n=10. Real break-evens are above 50% (52.9% symmetric; 70% for the drive). So the gate is near unreachable at n=30. This is the correct direction at our size. Weak points: raw trades not windows (F3); N counts duplicates (F4, F5); `rank()` gives 30% weight to total P&L and 20% to win rate (`strategy.py:183-185`) while `evidence.py` warns that hit rate flatters the lottery-ticket shape.

**F15 [V: code `calibration.py:1007`; binomial] The global loop is noise-driven near its thresholds.** `learned = prior + (rate - prior) / 3`, once independent n >= 30. The weight on evidence is 0 below 30, then a fixed 1/3 at any n. For a band at n=30: a true 57% band shows below 50% with probability 16.9% (floor raised 0.05); a true 55% band shows above 65% with 13.5% (floor lowered 0.03); a true 50% class shows below 40% with 10.0% (direction set to "unclear"). Live effect not measured; code comments say band floors reach the dashboard reading and the promotion hash. The live gate `earned_confidence` (`app.py:6474`) passes `hypotheses_tested=1` and asserts `drift_removed=True` (`earned.py:130`) without computing drift.

**F16 [V: grep, `src/tbot`] Method inventory.** In `src/` there is no bandit, change-point, conformal, meta-label, off-policy, Bayesian-optimisation, CSCV/PBO or BH-FDR code. Holm exists (`research/event_study.py:684 holm_adjust`, used by `replay_tier.py`). Walk-forward appears in `research/kronos_replay.py` and in research scripts, not in a reusable harness. `learning/reading_prior.py` has the best sequential design in the repo (12 scheduled looks, k = 60, two consecutive looks must agree, leave-one-session-out). Only `learning/promotion.py` imports it, and no module in `src` or `scripts` imports `learning.promotion` [V grep], so it is not on the live path.

**F17 [V: `llm.sqlite3`].** The Jev store holds 5 views. `jev_grade.py` is well built (code grades, abstentions unscored). With 5 views, no accuracy, coverage or abstention statistic can be computed. The council's "overfitting risk" angle (CLAUDE.md section 3, COUNCIL-9NOV) is a model's opinion. It cannot replace a multiplicity ledger.

**F18 [V: ledger rows N1, W3 T-A/T-D, M3].** Already measured in our own tape data: HAR-RV volatility forecasts beat baselines (Holm p 0.0008, 1,173 sessions); next-hour sign is not forecastable at a cost-covering size (5,763 decisions, upper bound 3.6 to 5.1 bp against 15 bp cost); walk-forward learned RSI/MACD values: out-of-sample p 0.186, PBO 0.10, reality-check p 0.52, deflated Sharpe 0.000. The 33 held option sessions hold no stress episode (N1). Learning is feasible on volatility, spreads and fills. It is not feasible on direction.

### 2.4 Gate verdicts

| Gate | Verdict | Reason |
|---|---|---|
| `independent_rows` (`learning/shadow.py:1341`) | Sound | Outcome-blind greedy rule; design effect 0.67 to 0.99 after thinning (F2). Counts windows, not sessions. Drops 93% to 95% of rows |
| `calibrate` floors on independent windows | Sound floor, noisy action | CALIB-INDEP fix is in place. Step rule moves on noise 10% to 17% of the time at n=30 (F15) |
| `evidence.admits`, `earned_confidence` | Sound design | Wilson bound, base rate, break-even, k. Live call passes k=1 and asserts "drift removed" (F15) |
| `assess_readiness` | Sound; over-strict below 30 | F14. Counts raw trades. N counts duplicate books |
| `eliminate` KEEP at n=30 | Near nominal for one test | 2.4% to 3.2% false KEEP under a null. No correction across books: with 19 independent streams at 3% each, P(at least one false KEEP) = 1 - 0.97^19 = 44% (T4; less if correlated) |
| `eliminate` KEEP at n=5 (auto-promotion) | False confidence | F10, F11 |
| `compute_eligibility` | False confidence | F13 |
| Tuner targets | Biased | F12 |
| `strategy.rank` score | Weak | 30% total P&L, 20% win rate, no shrinkage. The top row is the winner's curse (F7) |
| `replay_tier` | Sound | Pre-registered, Holm, hold-out, floors |
| `reading_prior` | Sound design, not wired | F16 |
| `jev_grade` | Sound, no data | F17 |

### 2.5 Formulas and inputs used

| Quantity | Formula | Inputs |
|---|---|---|
| Independent windows | Sort by `(resolve_after, cycle_at)`; keep a row if its `cycle_at` is at or after the last kept `resolve_after` | `shadow_prediction`, `long_term_prediction` |
| Design effect | (SE of mean with day-clustered residuals / iid SE)^2 | trades by `opened_at` date |
| Sidak z | alpha = 1 - 0.95^(1/N); z = Phi^-1(1 - alpha/2) | N = 86 gives 3.43 |
| Best of N noise | (1-g) Phi^-1(1-1/N) + g Phi^-1(1-1/(N e)), g = 0.5772 | N as listed |
| Minimum detectable edge | 2.8 x sd / sqrt(n) (alpha 5%, power 80%) | sd $36, $94, $155 |
| Hoeffding half-width | range x sqrt(ln(2/0.05) / (2n)) | range $182, n = 33 |
| Between-book spread | Q = sum w(m - m_w)^2; tau^2 = max(0, (Q-(k-1)) / (sum w - sum w^2 / sum w)); shrink weight B = se^2 / (se^2 + tau^2) | 19 books, w = 1/se^2 |
| Exp3 bound | sqrt(2 n K ln K), rewards in [0,1] (Thm 3.1) | n = 40, K = 23 |
| Sign-flip floor | 2^-k one-sided for k sessions | k = 4 gives 0.0625 |
| PBO | Share of CSCV splits where the in-sample best has an out-of-sample rank at or below the median | S = 4, 6, 8 blocks; 19 books x 27 sessions; zero for a no-trade day |

## 3 Enhancement points and gaps

### 3.1 Method map: what each method needs, and where it would plug in

Tier tags: T2 = primary source read this session [V] or only via the W2 note [NV]. "Fit" means fit with CLAUDE.md sections 3 and 5 (code computes; floor 30; point in time; part way).

| Method | Needs (n, data) | Protects against | How it fails at our n | Fit | Plug-in point | Source |
|---|---|---|---|---|---|---|
| Holm, BH-FDR, BHY | One p-value per hypothesis; K known | Best-of-K false wins. Holm: any false win. BHY: share of false wins under dependence | Holm grows conservative as K grows. BHY divides by c(K) = sum 1/j (3.73 at K=23). Both need honest K | Fits. Offline | `research/event_study.py::holm_adjust` exists; add BHY beside it; read in `StrategyLab.leaderboard` | Harvey-Liu 2015 (Duke PDF) T2 [V] |
| Deflated Sharpe, MinBTL | Per-trade Sharpe, skew, kurtosis, N | Selection bias | Skew and kurtosis unstable below 30. N is not the effective N | Fits. In code | `research/trials.py`, `readiness.assess_readiness` | Code docstrings; Bailey papers not fetched (AMS challenge) T2 [NV] |
| CSCV / PBO | N x T P&L matrix, T of 16 or more blocks | Overfit in picking the best of N | 27 sessions: all 20 splits reuse the same data. My run (19 books): PBO 0.33 to 0.40. The in-sample best was `K0946_call` in 12 of 20 splits (S=6); its out-of-sample median is +$7.5 a day; its t is 0.97. PBO tests rank persistence, not edge | Fits as report | New helper in `research/trials.py` | W2 M3 T2 [NV]; my run T1 |
| White RC, Hansen SPA, Romano-Wolf | N x T matrix, block bootstrap | Best rule vs a benchmark | Few blocks; asymptotic | Fits offline | Beside `replay_tier` bootstrap; benchmark = random-time null | W2 M5 abstracts T2 [NV] |
| Walk-forward, purge, embargo, CPCV | Fitted model; hundreds of observations | Leakage | Folds of 5 to 10 sessions. CPCV re-cuts the same 40 sessions and adds no information | Fits §5, but no power | Tape tier only (W3 harness, `kronos_replay.py`) | AFML via W2 M4 T2 [NV] |
| Partial pooling (empirical Bayes) | Mean and SE per unit; 10+ units | Winner's curse; the cliff at 30 | tau is noisy; units not exchangeable | Fits ("part way") | `StrategyLab.leaderboard`, `strategy.rank`; `calibration.calibrate` arms; `earned.earned_confidence` | My calc T1 (F7); Jones-Shanken, Efron via W2 M8 T3 [NV] |
| Session-cluster inference | Session id per trade | Same-day dependence | G = 12 to 18 clusters is few: use t with G-1 df, wild or block bootstrap-t | Fits | `metrics.compute_metrics` (`expectancy_ci`, line 178) | Hesterberg arXiv:1411.5279 T2 [V] |
| Sequential tests, e-processes, confidence sequences | Stream of bounded payoffs | Peeking | Low power below 60 | Fits; payoffs are bounded | `shadow_auto_promotion.evaluate_candidates`; `tier_promotion.compute_eligibility`; pattern in `reading_prior.py` | Johari 1512.04922; Howard 1810.08240; Waudby-Smith 2010.09686 T2 [V abstracts] |
| Online learning: Hedge / Exp3 / Thompson | T far above K ln K; reward per arm | Allocation regret | Exp3 pseudo-regret <= sqrt(2 n K ln K). At n=40, K=23: 76, above n, so useless. We see every book every session (full information), so no exploration is needed; the full-information order sqrt(n ln K / 2) is 7.9, about 20% of n (constant NV) | Code, not a model (§3 ok). Sizing and allocation touch the caps | Shadow diagnostic beside `lab.daily_returns` | Bubeck-Cesa-Bianchi 1204.5721 Thm 3.1 T2 [V]; Russo 1707.02038 [V abstract] |
| Meta-labelling | Hundreds of labelled primary signals, features | Primary-signal false positives | 24 independent allowed signals, 6 wins. A 3-feature model has 4 parameters for 6 events | §3 ok; §5 fails | none | AFML T2 [NV]; ledger W3 T-D, K1 T1 |
| Conformal, abstention | 20+ exchangeable calibration outcomes | Overconfidence | Expected (T4: sd $36 to $155 against $15 friction): intervals wider than friction, so the rule abstains. Exchangeability breaks across regimes | Fits (abstain by default) | `risk/jev_hook.py` abstain semantics; Jev report | Angelopoulos-Bates 2107.07511; Gibbs-Candes 2106.00170 T2 [V abstracts] |
| Change-point (CUSUM, BOCPD) | High-frequency series | Drift in cost, fill or data | Fine for spreads and fills (thousands of rows a day). Useless on 27 sessions of P&L | Fits §2 | `calibration.calibrate` fill errors; data health | Adams-MacKay 0710.3742 T2 [V abstract] |
| Off-policy evaluation | Logging propensities, overlap | Bias when judging a new policy from logs | Our logging policy is deterministic: no overlap. A full replay on the recorded book is exact for a 1-lot taker | Not needed | `option_book_replay.py` direct replay | Dudik 1103.4601 T2 [V abstract] |
| Bayesian optimisation vs grid | Cheap, low-noise objective | Search cost | Our objective noise exceeds differences between settings; every try adds to N | §5 trial count | none | Bergstra-Bengio JMLR 13:281 [V]; Snoek 1206.2944 [V abstract] |
| Regime-conditional models | Regime label, n per regime | Pooling across regimes | Stress n = 0 in held data (N1) | Stratified report only | tag per session | Ledger N1 T1 |

Bergstra and Bengio state that random search beats grid search when only a few dimensions matter (JMLR 13:281-305, abstract) [V]. That is a point about efficiency. Our problem is noise and counting, not search cost.

### 3.2 Gaps and enhancement points

Verdicts: DO = worth building with tests. STUDY = measure first. SKIP = do not do.

| ID | Missing or could improve | Evidence | Why it matters | How to close (no code) | Data needed | Rules touched | Prior work | Effort / Risk | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| X4-1 | The 5-trade auto-promotion gate has no paired test, no look budget, and resets the evidence clock | T1: F10, F11 (MC; n=5 false KEEP up to 7.6%, 13-21% with peeking) | The only path that writes a settings row with no human. Dormant today (0 candidates, 0 promotions, 1 `macd_rsi` window) | Ask the operator. Option A: keep floor 5 only to queue a candidate; promote only on 30 windows over 15 sessions, a paired win over the incumbent on matched sessions, and two consecutive agreeing looks (copy `reading_prior`). Option B: set `shadow_auto_promotion_enabled` false until `macd_rsi` has 30 windows | Candidate and incumbent P&L on the same cycles | §5 floor 30 (operator override 9 Nov); §3 | SHADOW-AUTO-PROMOTE entry says "not claimed"; `reading_prior` design | S-M / low | DO (needs his word) |
| X4-2 | `compute_eligibility` counts rows and calendar days | T1: F13 (119 rows, 24 windows) | DRIVE-EARN-BACK reads it. One burst can fill 30 rows | Count independent windows and sessions with a trade; keep the 80% bar as his choice | none | §5 | CALIB-INDEP (calibration); unwired `promotion.py` has a window floor | S / low | DO |
| X4-3 | Tuner targets are winner-only truncated medians. Entry knobs tune rules with no measured edge | T1 F12; T1 ledger M1, M3, M4, M6 (0 survivors) | Every nudge tightens; no data test of benefit | Label proposals "tighten-only" now. Replace with outcome-by-feature bins with shrinkage on all fires plus near-misses. Expect a null | Features for non-fired near-misses with simulated forward P&L | §5, §2 | research.md notes MAE/MFE missing | M / low | STUDY |
| X4-4 | Multiplicity is counted for the lab (N=86), not the program (1,034+, plus an 8,640 sweep) | T1 F5; T2 Harvey-Liu [V] | Gates look rigorous but cover 8% of the search | One ledger of hypothesis families with K and effective K. Holm for confirmatory, BHY for the 19-23 books, PBO and DSR on the leaderboard. Count every sweep | Per-session P&L matrix (exists) | §5 | research.md 14 Nov proposed CSCV/PBO and BH-FDR; W2 M3, M5 "specified, not run" | S-M / none | DO |
| X4-5 | Lab shows duplicate trade streams and raw n | T1 F3, F4 | 23 rows are 19 streams; n overstated 2.1 times on signal books | Show distinct streams and n divided by design effect on each row. Detect shared (open time, contract) | `lab_events.jsonl` (exists) | §5 independence | `StrategyLab.diversity` (daily-return correlation only) | S / low | DO |
| X4-6 | Per-trade percentile bootstrap; Sharpe x sqrt(252) per trade | T1 F10; T2 Hesterberg [V] | CI too narrow at small n; the Sharpe is not a Sharpe | Session-block bootstrap-t, t with G-1 df; print G; drop the annualised figure | none | §5, §8 | research.md side note 6 | S / changes verdict text | DO |
| X4-7 | No shrinkage; hard cliff at 30; fixed step 1/3 at any n | T1 F7, F15 | Winner's curse: +$34 becomes -$17 to -$19. Cells flip on noise 10-17% of the time | Report posterior mean and P(mean > friction) per book. Pre-set prior strength; never tune it. Study replacing the 1/3 step | Existing | §5 "part way" | W2 M8 | M / low | DO (report), STUDY (live arms) |
| X4-8 | Learn where data are plentiful, and watch it | T1 W3 T-A (p 0.0008); 158 fills; T2 Adams-MacKay [V] | Cost, fill and volatility are the only levers with enough n | Record-only drift monitors on spread, `touch_residual`, `model_error_abs`. HAR-RV for the vol input. Refit tables monthly with pooling across delta/DTE buckets | Option book (44 sessions), `fill.touch_*` | §2, §4 (never loosen cost gate), §5 | W3 T-A/T-B; T06 execution | M / low | STUDY then DO |
| X4-9 | No frozen-rule forward tests with a look budget on option P&L | T1 (K books have 9-21 sessions); T2 Johari, Howard [V] | The only route to a ready claim | Run the frozen FEC-0 rule on the parquet book; scheduled looks; session is the unit; report the sign-flip floor 2^-k | Parquet book; P2 sizes the long-premium arm at 125 valid sessions | §5 | P1, P2, P3 preregistrations; `replay_tier.py`. Build status of FEC-0: [NV] | M / low | DO (confirm status) |
| X4-10 | No allocation view across books | T2 [V Thm 3.1]; T1 T=26 | Not needed now: 20 of 23 books lose | Shadow-only Hedge weights and regret log after 60 sessions | Daily P&L matrix | §3, §4 | none | S / none | STUDY |
| X4-11 | Jev and council have no coverage statistic | T1 F17 (5 views) | Abstentions are unscored, so accuracy on answered views is selected | Report coverage and accuracy together; conformal sets only when 50+ graded views exist | Graded Jev views | §3 | T10 (no skill shown, 2,430 answers) | S / none | STUDY |
| X4-12 | Data not stored for learning | T1: `shadow_decision_features` has 66 rows (from 2026-11-10); `strategy_parameter_candidate` has 0 | Cannot test tuner targets or exits | Store MAE/MFE per position; features and simulated outcome for near-misses; seed for any random control arm; a regime tag per session; reason per UNKNOWN row (63 + 47 today) | as listed | §2, §5 | research.md side note 5 (MAE/MFE) | M / low | DO |
| X4-13 | No stress episode in any learning sample | T1 ledger N1 (held data has none) | A rule learned in calm sessions is untested in a crash | Print "calm regime only" on every verdict. Ask the operator about the RP-1 data purchase ($10-20 filtered, quoted in N1) | Stress sessions | §5, §8 | N1, RP-1 | S / none | STUDY |
| X4-14 | Methods to refuse at this n | T1 F18, F9; T2 above | They fit noise or add trials | Meta-labelling; ML direction; regime-switch edge models; online updates of price, size or stop; Bayesian optimisation; live bandit allocation; walk-forward or CPCV on fitted models; off-policy estimators | n/a | §3, §5 | W3 T-D, M3, K1 | n/a | SKIP |

### 3.3 A minimal, honest self-learning architecture for our scale

The rule: **learn where data are plentiful; test where data are scarce; decide only by pre-set evidence.** Five layers. Each fits CLAUDE.md sections 3 and 5.

| Layer | Job | Method | n it can use | May it change a live setting? |
|---|---|---|---|---|
| 0 Measure | Record everything, tiers apart | Per-session P&L, MAE/MFE, near-miss features, UNKNOWN reasons, session count G beside every n | n/a | No |
| 1 Learn costs, fills, volatility | Spread tables, fill-gap model, HAR-RV input | Pooled estimates across delta and DTE buckets, monthly refit, drift alarms (CUSUM or BOCPD) | Thousands of rows a day. Dependence still limits claims to sessions | Only toward more caution. Never loosen the cost gate (§4) |
| 2 Test hypotheses | Frozen rule, forward only, session unit | Look budget; Holm (confirmatory) or BHY (exploratory); DSR and PBO on the leaderboard; shrunk posterior reporting; hold-out opened once | 30+ independent windows over 15+ sessions per claim | No. Output is a verdict string |
| 3 Decide | Move a dial | Human-reviewed proposal (the existing "propose, never apply" pattern). Needs a paired win over the incumbent, a look-budget p, and a stress label. Paper only; prod stays pinned | As layer 2 | Paper only. `long_term` stays human |
| 4 Advise | Hypotheses and plain-language summaries | Jev, council, daily review. Graded by code, with coverage shown | Any | Never. Section 3 holds |

Calendar, from our own numbers [V calc]: the `K` books have 9 to 21 sessions and one trade a session, so 30 needs 9 to 21 more sessions. Detecting the best book's observed +$34 (sd $155) needs 163 sessions (about 0.65 years). If its true mean is nearer the shrunk -$17 to -$19, there is nothing to detect.

### 3.4 What we must NOT do

1. Do not let any setting move on fewer than 30 independent windows over 15 sessions. Do not use a winner-only target (F12).
2. Do not run a bandit, Thompson or Hedge allocator live. We see every book every session, so no exploration is needed. The full-information regret order, sqrt(n ln K), is still about 20% of the best possible total at n=40, K=23 (constant not verified). And 20 of 23 books lose.
3. Do not tune entry thresholds of rules with a measured null (M1, M3, M4, M6). You hunt for a zero.
4. Do not run Bayesian optimisation or large sweeps on the same 40 sessions. Each try is a trial. Count it.
5. Do not fit a meta-label, regime-switch or ML direction model on 24 independent signals.
6. Do not read a PBO near 0.4 or a best-of-23 t of 0.97 as evidence. Do not read rows as observations.
7. Do not let a model emit a number that enters a gate (§3). Do not let any learning loop change a price, size or stop.
8. Do not call a learned result "ready" without a stress label. The held data hold none.
9. Do not blend recorded and modelled tiers; do not pool duplicate books.

## 4 Already done or already refuted

| Idea | Result | Where |
|---|---|---|
| Deflated Sharpe, minimum backtest length, Sidak-widened Wilson bound, noise benchmark | Built, wired in readiness, strict by design | `research/trials.py`, `readiness.py` [V] |
| Independent windows; Wilson bound with base rate, break-even and k | Built after the "344 windows were 15" mistake | `calibration._independent`, `evidence.py`, `earned.py` [V] |
| Holm over a registered family, sealed hold-out, 30 windows over 15 sessions | Built (research tier) | `research/replay_tier.py` [V] |
| Scheduled looks with a leave-one-session-out check | Built, not wired | `reading_prior.py` [V grep] |
| Walk-forward learning of RSI/MACD thresholds | Not shown: out-of-sample p 0.186, PBO 0.10, reality-check p 0.52, deflated Sharpe 0.000 | LEDGER M3 |
| ML next-hour direction | Cost-covering edge excluded | LEDGER W3 T-D, W4 K1 |
| Regime systems, market context for MACD/RSI | 0 of 10 and 0 of 8 survive | LEDGER M5, M6 |
| Methods survey (DSR, PBO, purged CV, reality check, SPA, shrinkage, e-processes, Kelly) | Written; PBO and reality check "specified, not run" | W2 note, refuter R5 |
| CSCV/PBO and BH-FDR for `trials.py` | Proposed 14 Nov; zero grep hits today | `docs/research/research.md` |
| Jev and MiMo value | No predictive value on 2,430 graded answers | LEDGER T10 |
| Bandit, conformal, change-point, off-policy, meta-labelling, hierarchical shrinkage on live books | No prior note found (grep of `docs`) | new in this report |

## 5 NOT VERIFIED

1. Full text of Bailey and Lopez de Prado (DSR, PBO, MinBTL). AMS gave a bot challenge, davidhbailey.com is parked, SSRN was not opened. I verified by computation only the `trials.py` anchor for N=10 (1.575 Sharpe units). The anchors 2.61, 7.90 and 12.70 are unchecked.
2. White 2000, Hansen 2005, Romano-Wolf 2005, Holm 1979, Benjamini-Hochberg 1995, Benjamini-Yekutieli 2001: primary text not read (Harvey-Liu and W2 used).
3. Meta-labelling, purged and combinatorial CV (AFML ch. 7, 12), Arian et al. 2024: not read.
4. The full-information Hedge bound sqrt(n ln K / 2): constant from memory. Only the Exp3 bound (Thm 3.1) is verified.
5. Conformal, change-point, off-policy, Thompson, Snoek: abstracts only. Few-cluster inference (Cameron-Miller): host unreachable; advice is standard practice (T3/T4).
6. My Monte Carlo re-implements `compute_metrics` and `eliminate`. Payoff laws, sd $36 and the seed are my choices. I did not simulate the nightly cadence. Design effects rest on 9 to 18 clusters.
7. Lab nets are simulator fills (modelled). I used all closes; readiness drops trades taken while degraded. UNKNOWN rows (63 + 47) could be missing not at random. Neither effect was measured.
8. I did not check whether FEC-0 was built or run. I did not read `shadow_auto_promotion_enabled` from settings. The state file shows a pass on 2026-11-13, written only after the enabled check, so the pass is live [V by inference].
9. Wording check: CLAUDE.md calls the coin-flip spreads at n = 10, 20, 30 "31, 22 and 18 point" bands. They match the half-widths (+/-31.0, +/-21.9, +/-17.9 [V calc]). Full widths are 62, 44 and 36 points; at n=5 the half-width is 43.8.

## 6 Sources

**Repo and data.** The files named in section 1; `app.py` line 6474; `~/.trading-bot/tbot.sqlite3`, `lab_events.jsonl`, `trials.json`, `llm.sqlite3`, `parquet/option_book`, `bars`, nightly state files (all read-only).

**External, fetched 2026-11-15, neutral user agent.**

| Source | URL | Used for |
|---|---|---|
| Bubeck, Cesa-Bianchi 2012, arXiv:1204.5721 (PDF) | https://arxiv.org/abs/1204.5721 | Exp3 Theorem 3.1 |
| Russo et al., arXiv:1707.02038 | https://arxiv.org/abs/1707.02038 | Thompson sampling (abstract) |
| Angelopoulos, Bates, arXiv:2107.07511 | https://arxiv.org/abs/2107.07511 | Conformal (abstract) |
| Gibbs, Candes, arXiv:2106.00170 | https://arxiv.org/abs/2106.00170 | Conformal under shift (abstract) |
| Adams, MacKay, arXiv:0710.3742 | https://arxiv.org/abs/0710.3742 | Online change-point (abstract) |
| Dudik, Langford, Li, arXiv:1103.4601 | https://arxiv.org/abs/1103.4601 | Doubly robust evaluation (abstract) |
| Hesterberg, arXiv:1411.5279 | https://arxiv.org/abs/1411.5279 | Percentile bootstrap under-coverage (abstract) |
| Johari, Pekelis, Walsh, arXiv:1512.04922 | https://arxiv.org/abs/1512.04922 | Peeking invalidates fixed-n tests (abstract) |
| Howard et al., arXiv:1810.08240 | https://arxiv.org/abs/1810.08240 | Confidence sequences (abstract) |
| Waudby-Smith, Ramdas, arXiv:2010.09686 | https://arxiv.org/abs/2010.09686 | Bounded-mean betting sequences (abstract) |
| Snoek, Larochelle, Adams, arXiv:1206.2944 | https://arxiv.org/abs/1206.2944 | Bayesian optimisation (abstract) |
| Bergstra, Bengio, JMLR 13:281-305 (PDF) | https://jmlr.org/papers/volume13/bergstra12a/bergstra12a.pdf | Random vs grid search |
| Harvey, Liu 2015, J. Portfolio Mgmt, "Backtesting" (PDF) | https://people.duke.edu/~charvey/Research/Published_Papers/P120_Backtesting.PDF | Bonferroni, Holm, BHY formulas; seven-trials remark |

Blocked, not used: www.ams.org (bot challenge), projecteuclid.org (bot challenge), www.bmj.com (bot challenge), davidhbailey.com (parked).
