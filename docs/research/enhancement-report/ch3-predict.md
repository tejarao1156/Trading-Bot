# Chapter 3. Predicting

Date: Sun 15 Nov 2026. Report only. No repo file or setting changed. No profit is promised.
Tags: [V] verified (source given). [NV] not verified. Tiers: T1 our own data, T2 primary source or paper, T3 secondary, T4 reasoning only. X3, I2 are stage 1/2 reports. C1 to C6 are stage 3 refuters. "LEDGER" is docs/audit/research/LEDGER-what-has-been-tried.md.
My own checks (15 Nov, read-only): `sqlite3 mode=ro` on `~/.trading-bot/tbot.sqlite3`, `lab_events.jsonl`, `config_cache.json`, and file:line reads (HEAD da48a282, uncommitted working tree).

## 1 Answer first

1. **Direction is closed.** No direction signal on TSLA has covered its cost at any horizon we tested: T01 0 of 11 on 1,173 sessions; W3 T-D upper bounds 3.6 to 5.1 bp against a 15 bp cost; a 24-feature model scored 0.5019 against a 0.5051 base rate. Do not build another price-only direction model (PRED-20, PRED-25).
2. **Only the size of the move has skill.** HAR-RV beats a 21-session intraday-RV baseline (Holm p 0.0008, n=1,172). That baseline is similar to, not the same as, the bot's 21-day close-to-close window (C4 C41). Options already price it, and nobody has linked it to dollars. The live magnitude band is displayed, but nothing grades it. Record a forecast beside each decision and grade the band (PRED-5, PRED-6).
3. **One live anomaly, not explained.** macd_cross up-crosses grade 26 of 34 (76.5%) on the Webull tier. Stage 3 refuted "timing artifact": a regrade from final bars gives the same. A clean re-detection of all crosses gives 50.0% up (n=84). The 31 of 96 re-detected up-crosses that have a live row (gate passed) hit 77%; the other 65 hit 41.5%. Keep it away from orders. Audit it, then freeze a forward test (PRED-1, PRED-2).
4. **No usable record exists for Kronos, Jev, the panel, the council or news.** Kronos: 34.0% (5 min) and 43.0% (15 min), n=200 each, worse than "no change". Jev: 5 views. Panel: 0 verdicts. News: 89.9% UNCLASSIFIED. Keep all record-only (PRED-15, PRED-17 to PRED-19).
5. **Two structural facts.** The signal desk cannot place an order (chart cap 0.264 below the 0.33 bar). Six Lab books never opened a trade, so the strongest live reading has no option-P&L test (PRED-3, PRED-4).
6. **Most pre-registered tests will end "cannot be settled".** PR-E has MDE 35 bp. PR-F sees only a rank correlation near 0.60. PR-C needs a purchase. Only PR-A (revised) and PR-B are cheap (PRED-1, PRED-9 to PRED-13).

## 2 How it works today

Config check [V own: `config_cache.json`, 15 Nov]: `opening_drive_mode`, `macd_rsi_mode`, `signal_desk_mode` = shadow; `long_term_mode` = act; `news_cluster_enabled` False; `learning_act_threshold` 0.33; `chart_cap` 0.35; `signal_grading_horizon_min` 5.0. `dry_run` is false [V C1 C08: `TBOT_DRY_RUN=false` in the live process]. So only long_term orders (I2 F1, C1 C07).

| # | Component | Where | Status | Who reads it | Reaches an order? |
|---|---|---|---|---|---|
| 1 | Chart regime and GEX gamma view | `compute/regime.py`, `compute/gex.py` | live compute | signal desk, Lab books, record-mode chart gate on the drive [V I2 F11] | Only through the signal desk (row 6) |
| 2 | Volatility surface (the bot's one volatility judgement) | `compute/volatility.py:332` `realised_vol(window=21)`, `:118` `CHEAP_FACTOR` 1.10 | live | rich-expiry skip, `apply_volatility`, R10 kink for drive and macd_rsi [V I2 F11]. long_term reads none of it [V I2 F2] | Yes, as a skip or a refusal, for shadow strategies only |
| 3 | Magnitude band ("how far, not which way") | `compute/forecast.py`; `app.py:1983` -> `dashboard.forecast`; `web/api.py:9907` `/api/forecast` | live, display only | the page. `explain_miss` has no caller; no table grades the band [V own grep and table list] | No |
| 4 | `earned_confidence` | `learning/earned.py`; `app.py:6474` | live | opening_drive only. n=31, wins 10, Wilson 18.6% to 49.9%; the drive proposes nothing since 29 Oct [V C3 C25] | Yes, as a refusal |
| 5 | Calibrator | `learning/calibration.py` | live | Two adjustments exist; neither moves a trade; `class_direction` is `{}` [V C3 C26] | No |
| 6 | Signal desk (conviction, momentum, mean_reversion, macd_cross, negative_gamma) | `shadow_learning/compute/signal_desk.py:100`; `shadow_learning/research/lab_signals.py:495` | shadow recorder | Chart cap = min(0.35, 0.80 x 0.33) = 0.264, below the 0.33 bar, when `dry_run` is false [V own: `compute/conviction.py:102,144-175`]. Its use on desk readings is I2 F3 (ii); C1 did not re-trace it. News path off. So a chart-carried reading cannot act | No |
| 7 | Signal readings and grades | `storage/signal_reading.py` (`_independent` line 319) | recorded | 3,293 rows, 28 dates, 18 Sep to 12 Nov. Graded at 5 min only. `record_reading_hold` (`storage/signal_reading_hold.py:224`) has no caller; table has 0 rows [V C3 2B I4-17] | No |
| 8 | Strategy Lab signal books | `shadow_learning/research/lab.py` | shadow | Journal holds 29 books; 27 are registered; 21 traded live; 547 closes, -$15,265.66 [V C6 G6, own `lab_events.jsonl`] | No |
| 9 | Kronos forecast and watcher | `compute/kronos_forecast.py`, `research/kronos_watcher.py`, `storage/kronos_log.py` | built, never constructed | none. No hit in `app.py`, `engine.py`, `web/api.py`; no `kronos_watch` folder [V own grep, C4 C44] | No |
| 10 | Jev drive view | `llm/shadow.py`; sidecar PID 64787 | shadow | `llm.sqlite3` holds 5 `jev_view` rows [V C2-43]. R19 hook lowers only, off by default [V LEDGER T10] | No |
| 11 | Jev trade panel, council, daily review | `llm/` boards | shadow | Panel: 56 entries, 50 INSUFFICIENT_PANEL, 6 NO_MAJORITY. No council board. Daily review: one day [V C3 C24] | No |
| 12 | News clustering | `news_cluster` table | recorded, path off | 21,269 clusters; 19,127 UNCLASSIFIED (89.9%); top confidence 0.476; 6 at or above the 0.40 floor; 0 at or above 0.75 [V own query] | No |
| 13 | GEX/Greeks plain-English summary | `llm/gex_greeks_summary.py` | built | only tests [V own grep] | No |
| 14 | long_term entry direction | the drive rule: 0.15% from the official open, up = call (I2 F2) | live, no confidence field | The only acting strategy. UNPROVEN at multi-week horizon: 5-day momentum null, n=100 to 167 [V CLAUDE.md LONG-TERM] | Yes |

Four facts follow.
- The opening drive uses one number: the move from the open. No code uses a volatility forecast beyond row 2, skew, order flow, VIX or a cross-asset feature [V X3 F9; "vix" has 0 hits in `src`, C4 C23].
- momentum and conviction produced no down reading in two months: 263 and 293 rows, all "up". negative_gamma has 0 rows [V own query; C4 M4].
- The shock reading is record-only (C1 C09). The crash chapter owns it.
- The macd_cross reading needs `view.accuracy.is_tradeable`: a chain data-quality score of 0.60 or more (`lab_signals.py:310`, `compute/confidence.py:384`). A cross with a poor chain has no row.

## 3 What the evidence says

### 3.1 Direction: every own test is negative

| Test | n | Result | Source |
|---|---|---|---|
| T01: 11 pre-registered signals on the 8-year tape | 1,173 validation sessions; final year never opened | 0 of 11; every adjusted p 1.000. Caveat: two unadjusted split nights sat in T01's daily features (about 22 sessions, 1.9%, mislabelled). Rerun [NV] | [V LEDGER T01, W3 side finding] |
| W3 T-D: logistic, trees, GRU on 13 features | 5,763 decisions | AUC 0.511 to 0.520. Gain +0.7, +1.2, +1.7 bp; upper bounds 3.6, 4.2, 5.1 bp against a 15 bp cost | [V LEDGER W3] |
| `compute/forecast.py`: 24 causal features | 512 sessions, 193,840 rows | 0.5019 against base 0.5051; reliability slope 0.208 | [V docstring] |
| M1 to M6: RSI/MACD, learned values, context | M1 12 cells; M3 135 out-of-sample trades; M6 8 conditions | 0 survivors. M3 out of sample 2020 to 2025: +16.3 bp, p 0.186. M6: 0 of 8 | [V LEDGER M3, M6] |
| T05: 10 option-derived predictors | 8 sessions | none survives Holm (min adjusted p 0.396) | [V LEDGER T05] |
| T10: Jev and MiMo | 2,430 graded answers | no predictive value shown | [V LEDGER T10; count not re-derived by C4] |
| What is known by 09:29 | tape | day direction 50.3% [48.1, 52.6] | [V X3 s4; not re-derived] |

The cost bar is high. The measured hourly break-even move is 4.1 to 4.9 bp [V LEDGER N4]. The hurdle is 4.4 bp at 5 minutes, 7.3 bp at 60 minutes [X3 F10; not re-derived].

### 3.2 Live readings (5-minute horizon, readings at least 5 minutes apart)

I recomputed these read-only with the repo rule (`storage/signal_reading.py:319`). X3 and C4 used the Webull tier. I2, I4 and C6 pooled all tiers (Cboe delayed, Nasdaq, Webull). CLAUDE.md section 2 forbids that mix. Use the Webull column.

| Tag | Webull tier: windows / correct / rate / Wilson 95% / days | All tiers, mixed (for comparison) |
|---|---|---|
| macd_cross | 71 / 42 / 59.2% / 47.5 to 69.8 / 20 | 92 / 56 / 60.9% / 50.7 to 70.2 / 25 |
| macd_cross up | 34 / 26 / 76.5% / 60.0 to 87.6 / 17 | 43 / 33 / 76.7% / 62.3 to 86.8 / 22 |
| macd_cross down | 37 / 16 / 43.2% / 28.7 to 59.1 / 17 | 49 / 23 / 46.9% / 33.7 to 60.6 / 21 |
| mean_reversion | 150 / 71 / 47.3% / 39.5 to 55.3 / 17 | 161 / 77 / 47.8% / 40.3 to 55.5 / 19 |
| conviction | 70 / 33 / 47.1% / 35.9 to 58.7 / 12 | 72 / 35 / 48.6% / 37.4 to 59.9 / 13 |
| momentum | 63 / 31 / 49.2% / 37.3 to 61.2 / 11 | 65 / 33 / 50.8% / 38.9 to 62.5 / 12 |

[V own query; C4 C36 and C6 G10 confirm 71/42 and 92/56.] Base rate of an up 5-minute move: 49.6% [V C4 C43]. Four tags pass 30 windows, but none has 30 sessions (20 at most), and windows in one session share a market path. The other three tags sit at or below 50%.

### 3.3 The macd_cross 26-of-34 anomaly, as stage 3 corrected it

- **Not a timing artifact [V C4 C37].** A regrade from recorded final bars gives up 71.0% raw (live 69.3%) and 25 of 33 de-overlapped for both. The reading comes a median 38 s after bar close. No look-ahead found.
- **Not an edge on all crosses [V C4 C37].** A clean re-detection of every cross (12-26-9, 5-minute, same sessions) gives up 50.0% (n=84), down 48.8% (n=82). The tape says 49.1% (n=11,804 crosses, E26 [V X3; not re-derived]).
- **The live rows are a gated subset [V C4 C37, M3].** Of 96 re-detected up-crosses, 31 have a live row and hit 77.4%. The other 65 hit 41.5%. Fisher on 24/31 against 8/18: p about 0.03. The gate is chain data quality of 0.60 or more (`lab_signals.py:310`, `confidence.py:384`). Why it selects winners is [NV].
- **Chance is not excluded.** P(26 or more of 34 | 0.5) = 0.0015 [V C4 C36; I recomputed 0.00147], about 0.012 over 8 cells. The split was made after the total was seen: post hoc.
- **Stable in time [V own query].** Up-crosses before 19 Oct: 14 of 19. From 19 Oct: 12 of 15. LEDGER M1 showed 21/28 earlier; the windows overlap, so it is no independent proof.
- **Size, post hoc [V own query].** Mean move in the call direction: all 5.31 bp (t 1.37, n=71), near the 4.4 bp hurdle; up 14.6 bp (sd 40.5, t 2.10, n=34); down -3.25 bp (n=37). The old offline measure of up-crosses was 42.6% over 136 observations (`lab_signals.py:292-296`): the sign flipped.
- **Break-even is not settled.** LEDGER M1: about 61.7% needed. `reading_prior.py:13`: 65.6 to 71.3% at a two-hour hold [NV: not reconciled].
- **No option test exists.** Book F_macd never opened (3.4).

### 3.4 The honest record of each prediction component

| Component | Record (corrected) | Reading |
|---|---|---|
| Kronos | Offline replay, 22 days to 27 Oct, 200 non-overlapping windows per horizon: direction right 34.0% (5 min), 43.0% (15 min). Mean miss 0.146% and 0.292% against 0.109% and 0.177% for "no change". No live record [V `docs/kronos-shadow.md`, C4 C44] | Worse than the lazy baseline. 34.0% is below a coin, but one regime and sampling noise forbid reading it as a reversed signal |
| Jev, panel, council, daily review | Jev: 5 rows, scored 1 [V I2 F13, C2-43]. Panel: 0 verdicts of 56. Council board absent. Daily review: one day [V C3 C24]. T10: no skill in 2,430 answers | No record. Abstentions are unscored (PRED-15) |
| News path | 89.9% UNCLASSIFIED; top confidence 0.476 [V own query]; path off | Nothing to buy on |
| GEX books | G_neggamma and mirror: 0 trades in 2,248 cycles. GEX was negative in 1,307 of 6,643 Webull snapshots, 326 of 328 on 5 Nov. The book needs momentum AND short gamma, and momentum has no down leg [V C4 C40, M4]. K_wallavoid (gamma wall as a risk filter): 11 trades, -$392.41; mirror 11 trades, -$746.39 [V own `lab_events.jsonl`] | "Never exercised live" is CHANGED (C4 C40): the gate opened often; the second condition did not. Untested. T05 (n=8): nothing |
| Lab signal books | 547 closes, -$15,265.66, 23 books traded; the 2 retired books hold 133 closes and -$2,734.22 [V C6 G6, own query]. Six books never opened: F_macd, G_neggamma, J_rsimacd_loose and their mirrors (2,248, 2,248 and 230 five-minute beats). F_macd had a view 512 times, all below its bar [V C4 C39, C40] | No book has 30 independent windows. K0946_call +$652.66 against K0946_put -$1,237.44 follows the tape of those days [T4, I2 F17] |

### 3.5 Size versus direction

- **Size is forecastable [V LEDGER W3 T-A, C4 C41].** HAR-RV: next day Holm p 0.0008; next 5 days p 0.0345 (fails the strict K=365 reading, p 0.0069). Out-of-sample R-squared 0.22 against the 21-session window. The gain sits in volatility-shift episodes and vanishes in quiet regimes.
- **CHANGED (C4 C41).** The W3 baseline was a 21-session mean of 5-minute intraday RV. The bot uses a 21-day close-to-close deviation that includes overnight (`volatility.py:332`). The gain is for a similar input, not the same one.
- **Options price size.** Realised over implied: 0.30, 0.29, 0.31 across terciles [V X3 F5]. TSLA implied 42.4, realised 43.1, 33 sessions [V LEDGER T08, N4]. Forecast error (11 to 13 vol points) exceeds the -0.7 point gap.
- **The band was checked once.** In research a nominal 80% band realised 0.7966. The multipliers were fitted on 2018-09 to 2024-09 and checked once on 2024-09 to 2026-09 [V `forecast.py` docstring]. Live scoring: none.
- **Why record-only.** Size is a state variable. A model never sets a price or size (S3). A forecast edge is not a trade edge until PRED-9 passes and a P&L test follows.

### 3.6 What the literature supports (abstracts only [NV])

| Family | Evidence | Use for one large cap and its options |
|---|---|---|
| Decay is the norm | McLean-Pontiff: 97 predictors, 26% lower out of sample, 58% after publication (C4 C46 confirms). Harvey-Liu-Zhu: new factors need t above 3.0 [T2, X3 F12] | Treat every lead as shrinking. Program bar z = 3.73 at K=523 [V own: 0.05/523, one-sided] |
| Volatility | Corsi HAR; Liu-Patton-Sheppard: 5-minute RV is hard to beat [T2, X3 F18] | HAR is the size baseline |
| Option-implied cross-section | Eight papers (put-call, smirk, call-IV change, O/S, HV-IV): day to 6 months, portfolio sorts over many stocks, gross. Muravyev-Pearson-Broussard dispute the mechanism [T2, X3 F14] | Never tested on one stock at our horizon. T05 n=8 |
| Overnight against intraday | Muravyev-Ni: delta-hedged index options -1.0% overnight, +0.3% open to close; costs [NV] [T2, X3 F15] | PRED-10 |
| Intraday momentum, opening range | Gao et al.; Baltussen et al. Zarattini et al. working paper: Sharpe 2.81 on 7,000 stocks, commissions only, no option spreads [T2/T3, X3 F16, F17]. Our TSLA H07: +3.5 bp gross against 9 bp cost, excluded | Closed (H07); PRED-13 |
| Earnings | Gao-Xing-Zhang +3.34% straddle; de Silva et al. -11% (cross-section). TSLA's 32 earnings: t about 0.6 [X3 F21; LEDGER T08] | PRED-11 |
| News, language models, order flow | Lopez-Lira-Tang: small stocks, decays; Cont et al.: contemporaneous; Briola: not actionable [T2, X3 F13, F22] | Record-only |
| Deep and foundation models | Kronos paper: TSFMs "often underperform"; arXiv 2511.18578: off-the-shelf "perform poorly"; Zeng et al.: linear beats transformers [T2, X3 F24] | Agrees with our replay |

### 3.7 The six pre-registered tests, as C4 corrected them

All tests: hash the registration text first; natural fills; $0.12 a leg; unit is the session or event; floor 30; larger p of studentised bootstrap and sign-flip; Holm inside the family. Each test adds to program K.

| Test | n now | n needed | Look-ahead fix | Power | Verdict |
|---|---|---|---|---|---|
| PR-A macd_cross audit | 71 windows, 17 to 20 sessions | 30 windows met; 30 sessions not met | none found | CHANGED: regrade equals live by construction. Test = re-detect all crosses and compare with the live subset. Unit = sessions | DO |
| PR-B overnight against intraday | at most 33 pairs [T4, from the 34 sessions of C2 M12]; fewer if not consecutive; 28 if weekends are split [C4] | barely 30 | snapshots at 15:59 and 09:31 only | No sd known, so MDE not computable. Delta comes from the repo's greeks: label it modelled | STUDY |
| PR-C HAR against implied | 20 usable option sessions (W3 T-E) | 120 fresh OPRA sessions | CHANGED: fix the implied-variance snapshot at the prior day's 15:59. W3 used 10:00, which already holds the gap | A P&L overlay needs about 2,072 sessions for $5 and 518 for $10 (sd $33.19) [V C4]. Test the forecast first | STUDY |
| PR-D earnings move | 14 option-era events (32 on tape) | about 7 years at 4 a year | none | descriptive only; MDE about 50 premium points at n=32 | STUDY |
| PR-E ORB with volume gate | 279 of 1,997 sessions qualify (14.0%) | 30 forward qualifying sessions: about 43 weeks | CHANGED: volume is not split-adjusted (15 of 279 sit in the 20 sessions after the two splits; adjusted count 268) | CHANGED: measured sd 181 bp, not 150. MDE about 35 bp at n=279 [V own: two-sided 0.05/3, power 80%]. At n=30 forward it is about 107 bp | STUDY, low |
| PR-F four option-implied predictors | 13 dense Webull days (15 only if two delayed-tier days are pooled; 9 at 370+ minutes) [V C2-07, C4 C38] | about 38 to 46 more dates [T4] | none | Holm over 8, n=30: smallest detectable rank correlation about 0.60 [V own: 0.597]. Published effects are far smaller | STUDY, record-only |

Whether PR-E's 279 includes the sealed final year is [NV].

### 3.8 What the outside repos offer for prediction

| Repo | Take | Leave |
|---|---|---|
| qlib | One label rule: `Ref($close,-2)/Ref($close,-1)-1` starts one bar after the signal bar [V C5 C13]. The reason is a China T+1 rule, not a look-ahead guard | Alpha158 = 9 K-bar + 4 price + 29 operators x 5 windows = 158 [V C5 C11]; Alpha360 = 6 series x 60 lags. All are OHLCV transforms: the information set of our 13- and 24-feature tests. IC is per date across names; for one name it is NaN [V C5 C06]. Only the 26-feature state group could serve, as regressors for size |
| ML4T | Ch. 9 HAR and GARCH notebooks; regime outputs as conditioning features [X3 F27, README level]. Range-estimator constants are right [V R3 4.8] | Ch. 11 to 15 at our n; synthetic data blends modelled with recorded data; MFE/MAE window code includes the entry bar [V C5 C63] |
| FinRL | Nothing for features. One-name turbulence equals z squared [V C5 C20]. TSLA: 32 flags, all 8.57% moves or more, lift 2.02, recall 3.7%, 22 to 24 episodes [V C4 C32]. It adds nothing beyond "today was a big day" (C4 C33) and is known after the close | An RL policy sets size, which breaks S3. Only a shadow label in `LAB_ONLY_SIGNALS` (`lab_signals.py:519`) could comply: frozen hashed file, import-closure test, operator's word (R2 3.11a) |
| vectorbt, quantstats | Nothing for features or labels [X3 3D] | Same-bar fills, zero fees by default |

## 4 Gaps and enhancement points

Rules are CLAUDE.md sections (S1 time, S2 data honesty, S3 model boundary, S4 cost, S5 learning integrity, S7 read-only, S8 honesty). Every proposal is paper only and shadow first. "Gate" = what must hold before an item may influence any order: 30 independent forward observations, option P&L net of spread and $0.12 a leg, the program bar (z = 3.73 at K=523), operator sign-off, the prod pin. Record-only items have no gate: no decision reads them.

| ID | Source IDs | What | Challenge status | Tier and n | Why it matters | How to close (no code; guard test; rollback) | Rules | Prior work | Effort | Risk | Verdict | Gate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| PRED-1 | X3-1, PR-A | Re-detect every MACD cross from recorded final bars. Compare all crosses with the live subset | CHANGED (C4 C37, M3): a regrade of live rows alone is circular | T1: 71 windows, 20 days; 96 re-detected up-crosses, 31 live | The only live reading above 50% may be chosen by the 0.60 data-quality gate | Offline script outside `src/tbot` over `bars/*.jsonl` and `signal_reading`. Signal at bar close, fill at next open. Report by gate state and session. Guard `test_a_regrade_of_live_rows_alone_is_not_an_audit`. Rollback: delete script | S5, S2 | LEDGER M1 | S | Low | DO | none (audit) |
| PRED-2 | I2-6; X4-9 (part) | Freeze the rule "macd_cross up, Webull tier, 5 min". Count only readings after the freeze. Store the gate score on every cross, pass or fail | CHANGED (C4 M3) | T1: post hoc, 8 cells. 30 new up windows need about 20 to 25 sessions [T4: 1.5 per Webull date overall, 1.25 in Nov] | Turns a lead into a test with a look budget | Write and hash the registration text before the next session. Add the gate score to each reading, failures too. Report windows and sessions. Refute-only. Guard `test_a_reading_before_the_freeze_is_never_counted`. Rollback: withdraw the text | S5, S8 | LEDGER M1 | M | Low | DO | 30 new windows over 15+ sessions, PRED-3, program bar |
| PRED-3 | I4-17, I4-21 | Grade readings at the real hold and with a one-cycle delay, in option P&L | SURVIVED (C3 2B) | T1: `signal_reading_hold` 0 rows; `record_reading_hold` no caller | The 5-minute spot grade is not tradable evidence. Break-even is 61.7% or 65.6 to 71.3% | Call `record_reading_hold` (`storage/signal_reading_hold.py:224`) where `signal_reading` is written (`app.py:3775`). Add a delayed-entry twin. Grade net of spread. Guard `test_a_hold_grade_never_starts_at_the_claim_snapshot`. Rollback: remove the call | S5, S4 | `reading_prior.py` (unwired), `learned_rate` (display) | M | Low | DO | none (record) |
| PRED-4 | X3-2; C4 M4 | Retire or redesign the six never-opened Lab books | CHANGED (C4 C40): cause is the conjunction and no down leg; F_macd stays below its bar | T1: 2,248 and 230 beats, 0 trades | They add trials and review time. The dealer-gamma idea stays untested | Retire (journal stays; E_meanrev precedent) or register a new trial with a trigger that fires and a down leg. Check F_macd's bar against reading confidence. Guard `test_a_book_that_never_opens_is_reported_not_silently_kept`. Rollback: re-add | S5 (K grows) | T05 n=8; LAYER-CLEANUP plan | S | Low | DO | new design: registration |
| PRED-5 | X3-4; R2-6; R1-4 (volatility part) | Record a size forecast beside every decision: HAR next-session variance, 1 to 2 DTE implied variance at the prior 15:59, forward variance, seasonal factor | CHANGED (C4 C41): evidence is for intraday RV, not the bot's 21-day close-to-close | T1: W3 n=1,172, p 0.0008 | HAR beat a 21-session intraday-RV baseline. That is similar to, not the same as, the bot's one volatility judgement (a 21-day close-to-close window). A record builds the PRED-9 dataset at no risk | New record-only table from tape and chain. A model card per refit (fit time, window, code SHA). Each rolling value is None until its window is full. Guards `test_a_rolling_value_is_none_until_its_window_is_full_not_zero`, `test_a_replay_at_t_never_uses_a_model_fitted_after_t`. Rollback: drop table | S1, S2, S3, S5 | W3 T-A, T-B | M | Low | DO | none (no reader) |
| PRED-6 | NEW (stage 4; not refuted) | Grade the displayed magnitude band against the realised move | NEW | T1: research coverage 0.7966, one hold-out check; no live scoring (row 3) | The one forecast with skill is shown, never checked. Drift would be silent | Write band, spot and horizon each cycle. Score at horizon with the `explain_miss` logic. Report coverage per independent window, floor 30. Show read-only. Guard `test_the_displayed_band_is_scored_after_its_horizon`. Rollback: drop table | S5, S7 | `forecast.py` docstring | S | Low | DO | none |
| PRED-7 | R1-2 | Label rule for every new chain test: net P&L from the first fill observation after the signal bar. Never mid to mid | SURVIVED (C5 C13) | T2: qlib `handler.py:90,152`; T1: W3 mutants | qlib's label and fill agree by habit. Ours could split silently | One line in the pre-registration template. One shared label function reusing the Backtester fill rules. Guards `test_a_label_never_starts_on_the_signal_observation`, `test_a_mid_to_mid_label_is_refused` | S5 | W3 mutants | S | Low | DO | none |
| PRED-8 | I2-1; I1-4 | Grade long_term shadow rows at the strategy's own marks | SURVIVED (C1 C40, C2-20) | T1: 699 rows all `hold_hours` 1.0, 12 dates | The acting strategy is judged on a question it never asks. Tier grading reads these rows (`tier_promotion.py:350-353`) | Record forward marks at 1, 2, 3, 5, 10, 20 trading days and at target or stop hit from the recorded book. Keep the 1-hour label apart. Guard `test_a_multi_week_exit_is_never_graded_at_one_hour`. Rollback: stop writer | S5 | no multi-week replay from held data | M | Low | DO (capture) | none |
| PRED-9 | X3-6; PR-C | HAR against implied variance: QLIKE, implied snapshot fixed at the prior day's 15:59 | CHANGED (C4 table) | T1: W3 T-E 20 sessions, flawed. Need 120 | Decides whether any forecast edge exists before any P&L test | First restore the W3 harness: its source survives in one subagent transcript (C3 C51); `grid.npz` and later edits are not checked. Then buy 120 OPRA sessions: price [NV], ask a free `get_cost` quote first (C2 rec 5), operator approves. Guard `test_the_implied_snapshot_is_the_prior_close_not_the_open` | S5, S2 | W3 T-E; LEDGER N1 | M | Spend | STUDY | 120 sessions; a pass opens only the P&L question (about 518 sessions for $10) |
| PRED-10 | X3-5; PR-B | Overnight against intraday carry of TSLA options | CHANGED (C4): at most 33 pairs, no sd, delta modelled | T2 Muravyev-Ni; T1 pending | Prices the overnight hold of long_term. Not an entry signal | Offline, 34 held OPRA sessions (C2 M12). 15:59 snapshot to next 09:31; strata 1 to 7 and 14 to 45 DTE, delta 0.20 to 0.50; weekend nights apart; blind sd first. Guard `test_a_weekend_night_is_not_pooled_with_a_weekday_night`. Label delta as modelled | S2 (tiers) | E33 modelled only | S | Low | STUDY | 30 pairs; informs hold policy only |
| PRED-11 | X3-7; PR-D; X1-10 | TSLA earnings: realised against implied move, and net straddle return | SURVIVED | T1: 14 option-era events (32 on tape) | R17 rests on a cross-section. TSLA's t is about 0.6 | Descriptive. Buy the lost 21 Oct window (X5-3). Store the front-straddle implied move at T-1 close per new event. Guard `test_an_event_with_no_option_book_is_unknown_not_zero` | S5, R17 | T08, N2 | M | Low | STUDY | 30 events (about 7 years); never changes R17 |
| PRED-12 | X3-9; PR-F | Daily record of four option-implied predictors with signs fixed: call-minus-put IV, smirk, 1-day call-IV change, option-to-stock volume | CHANGED (C4): count is 13 Webull dense days; r of 0.60 needed | T1: T05 null at n=8 | Closes "30 forward sessions" at no trade risk | Store the four values per complete Webull session. Register no test until 30 complete sessions exist (about 38 to 46 more dates [T4]). Guard `test_a_session_under_370_minutes_is_not_complete` | S2, S5 | T05 | S | Low | STUDY (record) | 30 sessions, Holm over 8 |
| PRED-13 | X3-8; PR-E | Opening-range breakout gated by relative volume, on the tape | CHANGED (C4): split-adjust volume, sd 181, MDE 35 bp | T3 working paper; T1: 279 qualify | W9 asked for it. Plain ORB failed (H08) | Offline, tape tier. Signal at 09:35 close, entry at 09:36 open, exits at 60, 120 min and close; costs 15, 20, 25 bp; Holm over 3; final year sealed. Guard `test_volume_is_split_adjusted_before_the_ratio` | S5 | H08; W10 | S | Low | STUDY (low) | below 35 bp invisible |
| PRED-14 | R1-6 | Cross-sectional rank IC over the chain: score each affordable contract before the outcome | SURVIVED (C5 RC2) | T4 | IC is defined here (many contracts per snapshot) | Offline. Candidates = contracts passing the cost gate. Scores fixed first: friction share, delta-band distance, theta share. Unit = session. Guard `test_an_ic_over_overlapping_snapshots_counts_one_window` | S5, rank only what you can buy | T04 (240 cells, none) | S | Low | STUDY | 30 sessions |
| PRED-15 | X4-11 | Report coverage beside accuracy for Jev and the panel | SURVIVED | T1: 5 views | Abstentions are unscored, so accuracy is selected | Count abstentions; conformal sets after 50 graded views. Guard `test_an_abstention_is_counted_in_coverage` | S3 | T10 | S | Low | STUDY | R19 stays lower-only and off |
| PRED-16 | R1-5 | Alpha158 state group (26 price features) against HAR for the 60-minute range | SURVIVED | T4 | Options price size; adds 2 trials | Re-open if PRED-9 passes | S5 | W3 T-A | M | Overfit | SKIP | n/a |
| PRED-17 | I2-11; X3 3E | Wire Kronos or keep its optional install | SURVIVED (C4 C44) | T1: n=200 per horizon | Worse than "no change"; papers agree | Do not wire. Drop from the roadmap unless a new test beats the lazy baseline at 30+ windows | S3 | `kronos-shadow.md` | M | Wasted spend | SKIP | n/a |
| PRED-18 | I2-12; X3-13; X4-14 (part) | Language models as direction predictors | SURVIVED | T1: 2,430 answers; 5 views | No record exists | Keep as logs. No layer changes a trade | S3, R19 | T10 | n/a | Spend | SKIP | n/a |
| PRED-19 | I2-13 | Re-enable the news path | SURVIVED (own query) | T1: 21,269 clusters | 89.9% UNCLASSIFIED | Fix and grade the classifier first | S2 | `conviction.py` docstring | M | High | SKIP | n/a |
| PRED-20 | X3-12; R1-9; R2-5; X4-14 | New price-only direction models, Alpha158/360, deep nets, RL labels | SURVIVED | T1: four nulls on one information set | Adds trials, not information | Do not build. RL only as a shadow label with the operator's word | S3, S5 | T-D, `forecast.py` | L | Overfit | SKIP | n/a |
| PRED-21 | X3-10; R2-1; R2-2 | Turbulence or VIX-style state as a prediction input | CHANGED (C4 C33) | T1: 32 flags, lift 2.02 | Adds nothing beyond "today was big". Stress row = crash chapter | None. Cboe forbids auto-extraction of delayed JSON (C2-37) | S2 | M5, M6 | M | Terms | SKIP | n/a |
| PRED-22 | X3-11; I2-14 (part); I1-13, I1-14 | Stock quotes, trade sign, order flow | SURVIVED | T2 | Gone in seconds; cost 4 to 5 bp | None | S4 | N4 | L | Money | SKIP | n/a |
| PRED-23 | I2-10; X5-9 | IV rank against own history | SURVIVED | T4 | 44 folders too short; TSLA implied equals realised | None | S5 | W3, T08 | M | Overfit | SKIP | n/a |
| PRED-24 | X3-15 | Open the sealed final year | SURVIVED | T4 | Spends the last clean sample | Keep sealed for one frozen rule | S5 | T01 | S | Spends sample | SKIP | n/a |
| PRED-25 | X3 3E; M1-M6; X1-13 | RSI, MACD, band, trend rules, mirrors, shock-direction trades | SURVIVED | T1: 0 survivors | Closed. Live macd_cross lead is PRED-1 and PRED-2 only | None | S5 | M1 to M6 | n/a | Overfit | SKIP | n/a |

## 5 Do not do

Each row is already tested or refuted. The last column gives the result or the source.

| Idea | Why | Evidence |
|---|---|---|
| Another price-only direction model, Alpha158/360, deep nets, RL labels | Four nulls on one information set | PRED-20 |
| Invert Kronos or mean_reversion (47.3% means "52.7% inverted") | Post hoc, one regime, adds a trial | 3.2, 3.4 |
| Turn macd_cross into a trade rule now, or call it a "timing artifact" | Re-detected crosses give 50%; the live subset is gate-selected; regrade equals live; no option P&L | C4 C37, M3 |
| Borrow qlib rank-IC or a lag check for TSLA | IC is NaN for one name; qlib has no lag check, only `shift=1` | C5 C06, C07 |
| A turbulence or "stop buying" flag from one stock | Lift 2.02 is "today was big", known after the close | C4 C32, C33 |
| Poll the Cboe delayed-quote JSON for VIX | Cboe prohibits auto-extraction and blocks IPs | C2-37 |
| Treat "dealer gamma never exercised" as a finding | The gate opened; the second condition never fired | C4 C40 |
| Pool tiers to reach 30 (92 windows from 3 tiers) | CLAUDE.md section 2 | 3.2 |

## 6 Data to store or add for this area

| Field | Source | Cost | Terms | Storage a day [T4] |
|---|---|---|---|---|
| Gate score and cross flag on every bar-close MACD cross (pass and fail) | own bars, chain | none | own data | under 1 KB |
| Hold-horizon and one-cycle-delay grade per reading (PRED-3) | own spot, book | none | own | about 70 KB |
| Size forecast row per cycle (PRED-5) | tape, chain | none | own | about 80 KB |
| Displayed band, spot, horizon, outcome (PRED-6) | own | none | own | about 40 KB |
| Four option-implied predictors per complete session (PRED-12) | chain | none | own | under 1 KB |
| long_term forward marks at 1, 2, 3, 5, 10, 20 days (PRED-8) | recorded book | none | own | about 30 KB |
| Front-straddle implied move at T-1 close per event (PRED-11) | chain | none | own | negligible |
| OPRA cbbo-1m, 120 sessions (PRED-9) and the 21 Oct 2026 window (PRED-11) | Databento | LEDGER N1: $0.06 to 0.28 a session (X3 quoted $10 to $20 for 120); real bill unknown (C2 N3); `get_cost` first | operator approval; non-professional status (X5-13) | one time. Disk 93% used, 32 GiB free [V C2] |
| SEC 8-K accepted time per event | SEC submissions JSON | none | public; neutral agent only (CLAUDE.md); SEC access terms [NV] | negligible. Upper bound on the release time (C4 C20) |

Do not add: stock quotes with sizes, trade sign, the VIX delayed JSON.

## 7 Order of work and dependencies

Build only outside 09:30 to 16:00 ET on trading days (CLAUDE.md working practice). All steps are read-only or record-only.

1. PRED-1 first. It needs no purchase and no code in `src/tbot`. Its result decides how PRED-2 is worded.
2. PRED-4 and PRED-7 (documents and a retire decision). PRED-2 freeze text, then the gate-score write. PRED-2 depends on the recorder-uptime and completeness work (data chapter; C4 rec 5).
3. PRED-6, PRED-5, PRED-8 (small record-only writers). PRED-5 and PRED-8 need a complete book (13 dense Webull days today).
4. PRED-3 (medium). Needs a call site in the cycle that writes `signal_reading`.
5. PRED-10 (no purchase). PRED-9 needs the W3 harness restored (C3 C51), the PRED-5 data and an approved purchase. PRED-11 needs the 21 Oct purchase (X5-3). PRED-12 accrues quietly. PRED-13 and PRED-14 last, on request only.

## 8 Questions only the operator can answer

1. May we freeze the macd_cross up rule (Webull tier, 5 minutes) as a forward test, and accept that it cannot trade before 30 new independent windows and an option P&L test?
2. Do you approve about 120 OPRA sessions (PRED-9) and the 21 Oct 2026 window (PRED-11), after a free `get_cost` quote?
3. Do you want the six dead Lab books retired, or redesigned with a down leg?
4. Do you confirm Kronos leaves the roadmap? An RL label needs your explicit word: the 6 Nov override names language models and book rules only.
5. Should the sealed final year (2025-09-17 to 2026-09-16) stay sealed? Default: yes.

## 9 Source ID map

| Source ID | Fate |
|---|---|
| X3-1, PR-A | KEPT as PRED-1 |
| X3-2 | KEPT as PRED-4 |
| X3-3 (recorder uptime) | BELONGS TO data chapter (merged with X1-4, X2-3 by C4 rec 5); PRED-2, PRED-12 depend on it |
| X3-4 | KEPT as PRED-5 |
| X3-5, PR-B | KEPT as PRED-10 |
| X3-6, PR-C | KEPT as PRED-9 |
| X3-7, PR-D | KEPT as PRED-11 |
| X3-8, PR-E | KEPT as PRED-13 |
| X3-9, PR-F | KEPT as PRED-12 |
| X3-10, X3-11, X3-12, X3-13 | MERGED into PRED-21, PRED-22, PRED-20, PRED-18 in that order |
| X3-14 (MAE/MFE) | BELONGS TO sell chapter (C4 C47: derive from `position_price_snapshot`; no new recorder) |
| X3-15 | KEPT as PRED-24 |
| I2-1, I1-4 | KEPT as PRED-8 |
| I2-2 | BELONGS TO buy chapter (long_term forward test text) |
| I2-3 | BELONGS TO learning chapter |
| I2-4, I2-9 | BELONGS TO spreads chapter |
| I2-5, I2-15 | BELONGS TO data chapter |
| I2-7, I2-8 | BELONGS TO buy chapter |
| I2-6 | KEPT as PRED-2 |
| I2-11 | KEPT as PRED-17 |
| I2-13 | KEPT as PRED-19 |
| I2-14 | MERGED into PRED-22 (microstructure part); entry clock and sizing BELONG TO buy chapter |
| I4-17, I4-21 | MERGED into PRED-3 |
| I4-4, I4-8, I4-20, I4-23 | BELONGS TO learning chapter |
| I1-7, X1-1, X1-6, R3-8, X5-5 | BELONGS TO crash chapter; PRED-21 records SKIP for prediction |
| I1-12, I1-13, I1-14 | BELONGS TO data chapter; PRED-22 records SKIP |
| I1-15 | BELONGS TO data chapter; PRED-19 links |
| I1-16 | BELONGS TO data chapter; PRED-11 needs event ids |
| I1-17 | BELONGS TO data chapter (pre-market bars; prediction gain only for gap size, W3 T-B) |
| I1-18, I1-19, X4-12, X4-13 | BELONGS TO learning chapter |
| X4-9 | BELONGS TO learning chapter; the macd_cross part is merged into PRED-2 |
| X1-10 | MERGED into PRED-11 |
| X1-13 | MERGED into PRED-25 |
| X4-11 | KEPT as PRED-15 |
| I2-12, X4-14 | MERGED into PRED-18 (and PRED-20 for X4-14) |
| X5-3 | BELONGS TO data chapter; PRED-11 depends |
| I2-10, X5-9 | MERGED into PRED-23 |
| X5-10 | BELONGS TO data chapter |
| R1-2 | KEPT as PRED-7 |
| R1-1, R1-3, R1-7, R1-8 | BELONGS TO backtesting chapter; PRED-9 needs the W3 harness |
| R1-4 | MERGED into PRED-5 (volatility part); rest BELONGS TO learning chapter |
| R1-5 | KEPT as PRED-16 |
| R1-6 | KEPT as PRED-14 |
| R1-10 | BELONGS TO buy chapter (SKIP) |
| R1-11 | BELONGS TO crash chapter (SKIP) |
| R2-1, R2-2 | MERGED into PRED-21 |
| R1-9, R2-5 | MERGED into PRED-20 |
| R2-6 | MERGED into PRED-5 |
| R2-3, R2-4, R2-7, R2-8 | BELONGS TO learning chapter |
| C3 M2 (model-to-setting path) | BELONGS TO learning chapter; touches S3 |
| C4 M3, M4 | MERGED into PRED-1, PRED-2, PRED-4 |
| I3-8, I3-12 | BELONGS TO crash and sell chapters; PRED-10 links I3-12 |
| R4-x, R5-x, X2-x | No prediction item |

## 10 NOT VERIFIED

- Effect sizes in 3.6: abstracts only. Gao et al. R-squared, Barbon-Buraschi, Dim et al. are secondary [X3 s5]. de Silva et al. primary not re-fetched.
- LEDGER T01, T05, T10 counts, E26 (49.1%, n=11,804), the hurdle table and H07: quoted from X3 and the LEDGER, not re-derived by C4 or me.
- Why the 0.60 gate selects winning up-crosses (C4 s6). Whether 96 and 84 re-detected up-crosses differ only by de-overlap.
- Break-even for macd_cross: 61.7% (LEDGER M1) against 65.6 to 71.3% (`reading_prior.py:13`).
- Whether PR-E's 279 sessions include the sealed final year. The sds in PR-B and PR-D MDEs.
- ML4T ch. 8 and 11 to 13: README level only (X3); R3 and C5 did not open them.
- Program trial count K: 523 was the M6 figure of 19 Oct; later trials may add. The registry holds N=86 (C3 C64).
- The running bot may differ from the working tree (C3 NV9). Counts are from the live DB.
