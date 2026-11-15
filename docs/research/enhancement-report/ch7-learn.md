# Chapter 7. Self-learning

Date: Sun 15 Nov 2026. Report only. No profit is promised. Tags: [V] verified (source report and section, file:line, or query). [NV] not verified. Tiers: T1 measured in our data, T2 primary source or paper, T3 secondary source, T4 reasoning or own arithmetic. [SIM] is a simulation by a refuter. Challenge status: SURVIVED, CHANGED, NEW, DROPPED. "C3 C25" means challenge report C3, claim C25.

## 1 Answer first

1. The bot has learned very little. One live adaptive action in 10 weeks: `earned_confidence` locked out `opening_drive`. First refusal: 29 Oct 10:40 ET; 831 refusal rows to 13 Nov. [V C3 C25]. Tuner, candidate test, auto-promotion, model books and model nudges have produced zero live outputs. [V C3 C22-C24].
2. No order can change through auto-promotion today. `opening_drive`, `macd_rsi` and `signal_desk` run in `shadow`. `long_term` acts, but auto-promotion excludes it by name, assertion and import test. [V C3 M3; config_cache.json]. The gate flaws are real but latent. Fix them before any strategy leaves `shadow`.
3. Several gates are weaker than CLAUDE.md says. The 5-trade gate false-KEEP rate at zero true mean is 3% to 8% for symmetric or skewed payoffs, 34% for the live ladder shape, and about 1% at the measured live means. Nightly looks add up to 9% to 17%. Eligibility counts rows, not windows (119 rows are 24 windows). Tiers are pooled (35 windows are 14 delayed plus 21 real-time).
4. Two defects are new. Candidate thinning uses the real exit time, which favours quick winners (KEEP at n=5: 16% to 61% against 10% to 18% [SIM]). A dormant path from a model proposal to a live settings row has no source filter. [V C3 M1, M2].
5. At our size, learn costs, fills and volatility where data are plentiful. Test every other idea forward, with a frozen rule and a look budget. A human reviews every proposal. Do not learn direction, entry thresholds or exits from 24 to 54 windows.

## 2 How it works today

Each cycle `Application.run_once` (app.py:1610) runs guarded learning stages after the trade tick. Nightly stages run once per trading day after the close. [V I4 F1].

| Mechanism | Writer and cycle | Reader | Restart | Can it change a live setting? | Output to date |
|---|---|---|---|---|---|
| Learning loop, `calibrate` (`learning/loop.py`, `calibration.py`) | `_learn` app.py:4191, each cycle | news weights; `earned_confidence`; band floors (dashboard only) | `lessons.json`, atomic | Yes, two readers | 83 lessons, 9 Sep to 12 Nov: 66 `opening_drive`, 12 `long_term`, 4 `mean_reversion`, 1 `macd_rsi` [V C6 M3]. 2 adjustments. 0 source weights moved. |
| `earned_confidence` (`learning/earned.py`, call at app.py:6474) | recomputed each cycle | the drive's confidence gate | none needed | Yes | n=31, wins 10, Wilson 0.186 to 0.499, net -$471.56. Threshold in force 0.40. Drive refused since 29 Oct [V C3 C25]. |
| `drive_earn_back` and `tier_promotion.compute_eligibility` | nightly | log, `/api/drive_earn_back` | date marker only | No. A human key `opening_drive_earn_back_override` | Log 11 to 13 Nov: win rate 21.5%, average -$17.68. Census: 22.7%, -$17.18. Not settled [V C3 M8]. |
| `parameter_tuner` | nightly | `strategy_parameter_proposal` (one row per strategy and key) | table | No (propose only) | 5 passes, 9 to 13 Nov. 9 rows, all `insufficient`. 0 rows `proposed` [V C3 C22]. |
| `parameter_candidates` | each cycle | `strategy_parameter_candidate` | table | No | 0 rows [V C3 C23]. |
| `shadow_auto_promotion` | nightly | settings row via `apply_tuned_row` | settings table | Yes. The only automatic writer. Shadow strategies only | Log 9 to 13 Nov: "0 candidate(s) checked, 0 applied". 0 audit rows [V C3 C23]. |
| `model_proposed_nudges` | no caller in `src` or `scripts` | n/a | n/a | Would write a proposal | Built, never called (dead_symbols_baseline.txt:391-394) [V C3 M2]. |
| `model_proposed_books` | writer has no caller | `StrategyLab.build` at boot | table | No | 0 rows [V I4 F1]. |
| `long_term` Apply/Reject | one POST route, api.py (uncommitted, but live now on the running process: a GET gives 405 [V stage 4 review R-01]) | settings row | table | Yes, after a human click; it does not read `source` (`long_term_proposal_resolution.py:153-191`) | 0 rows. CLAUDE.md section 7 still says "read-only" [V C1 C24]. Two public tunnels expose the page with no login [V review R-03]. |
| Strategy Lab | `_run_lab`, each cycle | `lab_events.jsonl`; `TrialRegistry` | replayed at boot | No | 547 closes, 373 distinct trades, net -$15,265.66 [V C3 C17]. No book has 30 independent windows (max 28; 21 among live books). |
| Exit shadow arms (8) | engine, each cycle | `exit_shadow` | table | No | 136 rows, 10 to 28 per arm, same 35 lots [V C6 G11]. |
| `signal_reading` | app.py:3775 | dashboard | table | No | 3,293 rows, 28 dates. `signal_reading_hold` has no writer: 0 rows [V C3 2B]. |
| LLM sidecar (Jev, council, daily review) | `scripts/llm_shadow.py`, by hand | boards | boards | No | 5 Jev views. Trade board 56 entries (50 INSUFFICIENT_PANEL, 6 NO_MAJORITY). Daily review: 9 Nov only. No council board [V C3 C24]. |
| VRP shadow arm | `_run_vrp_shadow`, each cycle | `vrp_shadow_structure` | table | No | 56 rows, opened at 00:00 ET and on weekends, `UNRESOLVABLE` [V C3 C34]. |
| Research replays | scripts, by hand | json files | n/a | No | No output files. No scheduler [V C3 2B]. |

Facts that change how to read every count:
- The ledger is `~/.trading-bot/tbot.sqlite3`. `ledger.sqlite3` has 0 bytes. [V C6 s1].
- The data window is 9 Sep to 13 Nov 2026. Real record: 80 round trips (79 Webull plus 1 simulator). `opening_drive` 62 Webull trips (63 with the simulator trip). `long_term` 12 trips on 7 sessions. [V C6 B1, C5].
- `status='complete'` is a data filter, not an outcome. It means a Webull chain row exists at both fills. 32 of 80 postmortems are `unavailable`. The 35 "complete" `opening_drive` trips are a subset of 62. The 7 "complete" `long_term` trips (4 sessions, +$1,024.04) are a subset of 12 (7 sessions, +$1,608.37). Never join the two sets. [V C6 C6, C8, M6].
- Counts come from the database and logs. Statements about code describe the working tree (71 uncommitted files; the bot started 14 Nov 16:02 ET). [V I4 s1].

## 3 What the evidence says

### 3.1 Honest status of "self-learning"

- It changed one decision. The lockout is protective. It came from the older `earned_confidence` path, not from the new tuner chain. [V I4 F2; C3 C25].
- Two calibration adjustments exist (band `watch` 0.40 to 0.45; `model_error_abs` 0.20 to 0.028). Neither moves a trade. [V C3 C26].
- Independent samples: `opening_drive` 470 graded rows = 33 windows; allowed 119 = 24; `rich_lifted` 612 = 5; refused 64 = 12; `long_term` shadow 652 = 40; all shadow 1,180 = 54 windows on 24 sessions. [V C3 C9-C11].
- 20 of 23 lab books that traded lose. The three positive books are one hypothesis (`K0946_call` +$34.35, sd $154.95, t 0.97, n=19; `_hold30m` +$22.72; `_hold3h` +$10.49). The best book shrinks to -$17 to -$21. [V C3 C62, C63].
- The only positive real record is `long_term`: 12 trips, 9 wins, +$1,608.37, on 7 sessions (4 to 12 Nov). It sits on one fall (TSLA about 405 to 349) and one rebound (to about 395). Session sign-flip p 0.078. Not evidence of an edge. [V C3 C66].

### 3.2 Gates weaker than CLAUDE.md says (corrected numbers)

| Gate | What the code does | Corrected finding |
|---|---|---|
| 5-trade auto-promotion (`shadow_auto_promotion.py:194,328-345,517`) | `compute_metrics(min_sample=5)` then `eliminate`. Absolute test on the candidate alone. KEEP needs mean above 0, profit factor 1.2 or more, drawdown 35% or less, bootstrap lower bound above 0. [V C3 s2A] | False KEEP at n=5, true mean zero [SIM, C3 C01]: normal sd $36 7.9%; coin flip 3.125% (exact); skewed 30% win +$58.33 / 70% lose -$25 3.08% (exact); ladder shape +$12 / -$50 with 80.6% wins **34.1%** (exact). At measured live means: 0.5% (24 real windows as they are), 1.15% (40% wins). Any look from n=5 to 30: 11% to 20% (ladder 38% to 41%). Nightly looks (1.6 new windows a night), by night 5 / 10 / 30: normal 8.8 / 13.0 / 17.3%; ladder 26 / 31 / 35%. With +$2 for mid pricing, ladder at n=30 doubles (5.6% to 10.2%). |
| Thinning of candidate rows (`:307`) | `independent_rows` keeps earliest-ending rows. Candidate rows pass `resolved_at` (real exit) as `resolve_after`. | A quick +$12 target ends early, so winners are preferred. Toy model, true mean zero: kept mean +$1.94 to +$8.97 against +$0.1 as live shadow rows are thinned. KEEP at n=5: 16.2% against 9.8% (sd $1.5); 60.8% against 18.2% (sd $3.6) [SIM, C3 M1]. Sign certain, size unmeasured: 0 candidate rows exist. |
| Candidate sample key (`:302`) | Rows match the exact `proposed_value`. | A tuner target that moves each night restarts the count at 0. The "look at every n" case is the exception [V C3 M5]. |
| Model path (`model_proposed_nudges.py:227` to `evaluate_candidates`, and the dashboard Apply route) | `source='model'` rows flow to `apply_tuned_row`. No source filter on either path. `model_proposed_nudges.py:69-76` lets a model propose `long_term` stop, target and DTE values, and the Apply route applies any "proposed" row. | Latent: no caller writes a model row today. Conflicts with the CLAUDE.md section 3 rule that a model has no field for a threshold. [V C3 M2; stage 4 review R-04]. |
| `compute_eligibility` (`tier_promotion.py:438-444`) | `trades = len(graded)`. Counts every exchange day. Unknown P&L becomes 0.0 (`:440`). | 119 rows = 24 windows. 612 rows = 5. 24 of 30 wins by chance: 0.07%. 4 of 5 wins: 18.75%. Reader is a log and a human key, so no automatic effect. [V C3 C27, C28; C1 C26]. |
| `_graded_rows` (tier) | No source filter. | Allowed `opening_drive` rows: 59 `cboe_delayed` (6 days, mean -$12.29), 6 `nasdaq_chain`, 54 `webull_chain` (9 days, mean -$27.48). [V C3 C29]. |
| Floor claims on `opening_drive` | I2 F4: "35 independent windows pass the floor". | CHANGED. 35 = 14 delayed plus 21 real-time windows. X4 F1: 33 = 12 plus 21. Allowed 24 = 11 plus 13. Each tier is below 30. Real-time tier: 36 trips, 21 windows, -$460.32, t -2.08. Delayed: 26 trips, 14 windows, -$232.80, t -0.67. The "-2.3 SE" claim is wrong: t = -1.91 on 35 windows. X4's t -2.86 is -1.78 on 20 windows. [V C6 C3, C4, C7, M7]. |
| Lab readiness | Counts raw trades. N counts duplicate books. | 11 books trade more than 1.2 times a day: design effect mean 2.17 (2.61 with G/(G-1)). `E_meanrev` 65 trades = 27 windows; `E_meanrev_inv` 68 = 28; `A_short` 37 = 15. Of the 21 live books that traded, the maximum is 21 windows. Lab -$15,265.66 counts four subset books twice: -$10,619.15 on 19 streams. [V C3 C13-C18, M4; C6 G9]. |
| Multiple testing | `TrialRegistry`: N=86 (56 lab rows for 29 books, 24 `chart_rsi_macd`, 4 `iv_beta`, 2 `spread_table`). | W2 counts 1,034 program hypotheses [NV parts] plus an 8,640-setting sweep outside any family. Best-of-N noise z: 2.48 / 3.26 / 3.82 at N=86 / 1,034 / 8,640. Sidak z: 3.43 / 4.06 / 4.53. DSR is reported, not gated; the gate is a noise benchmark (about t 2.5 at n=30, N=86). `earned_confidence` passes `hypotheses_tested=1`. [V C3 C46, C49, C64, C31]. |
| `TrialRegistry.record` (`trials.py:175-218`) | `self.save()` rewrites the whole file on every call. `load` runs once. | 547 bytes a row. 8,640 single records write about 20.4 GB and cost about 17 to 20 minutes of CPU plus 8,640 fsyncs. "Hours" was wrong. A stale writer erases newer rows (last writer wins). The Lab reads one N for all books. No second writer exists, so the risk is latent. [V C3 C47, C48]. |
| `calibrate` step | `learned = prior + (rate - prior)/3` once n is 30 or more. | At n=30 a true 57% band reads below 50% 16.9% of the time; a true 55% band reads above 65% 13.5%; a true 50% class reads below 40% 10.0%. [V C3 C69]. |
| `earned_confidence` demotion | `demoted = max(0, min(prior, lower))` (`earned.py:194`). | 0.55 to 0.186 in one step. Protective, but not "part way". `drive_break_even` exists nowhere in `config.py`; fixed 0.70. [V C3 C32, C31]. |
| Noise bands in CLAUDE.md section 5 | "31, 22, 18 point" bands at n=10, 20, 30. | These are 1.96-sd half-widths (31.0, 21.9, 17.9). Full 95% ranges are 60, 40, 33 points; at n=5 it is 0% to 100%. Fix the wording. [V C3 C72]. |
| `starting_equity=2000.0` (`metrics.py:136`) | Default drawdown base. | Same 79 trips: 32.6%, 60.3%, 13.7% at $2,000, $1,000, $5,000. Callers with the default: `parameter_tuner.py:782` (read by API only), `shadow_auto_promotion.py:344`, `parameter_candidates.py:251`. Latent. [V C1 C22; C5 C60]. |

### 3.3 Methods and sample size

- Minimum detectable edge is 2.8 x sd / sqrt(n). At n=30: $18.4 (sd $36), $48.1 (sd $94), $79.2 (sd $155). A $10 edge at sd $36 needs 102 trades; $5 needs 406. `K0946_call` needs about 160 sessions. [V C3 C67; T4].
- A PBO of 0.2 to 0.4 says nothing at our size. A pure-noise PBO has mean 0.50 and sd 0.20 (5% to 95% band 0.15 to 0.85). Lab PBO is 0.17 to 0.38 (Sharpe) and 0.33 to 0.48 (mean P&L) for S=4 to 10. All lie inside the band. [V C3 C41, C42]. Benjamini-Hochberg changes no verdict: the best book has t 0.97, adjusted p about 1.0. [V R3 4.7; C5 G10].
- Our DSR equals the notebook form (0.4572; the library 2025 form gives 0.4082). Our MinBTL `2 ln N` is 1.86, 1.45 and 1.30 times the exact form at N=10, 86, 1,034. [V C3 C38, C39, C43].
- Already tested (M1, M3, M4, M5, M6): learned MACD/RSI values, 1,152 settings, out of sample +16.3 bp [-17.2, +57.3], p 0.186, reality check p 0.52, PBO 0.10, DSR 0.000, 0 survivors; regime filters 0 of 10 and 0 of 8 survive. [V I4 s4].
- HAR-RV beats a window baseline (Holm p 0.0008, 1,173 sessions); next-hour sign is not forecastable at a cost-covering size. Learning is feasible on volatility, spreads and fills, not on direction. [V C3 C71].
- Rolling retrain (qlib `RollingGen`) has no purge by default (`trunc_days=None`) [V C3 C53]. A refit claim needs 30 train plus 30 test sessions. We hold 13 dense Webull sessions (17 with the middle tier) [V C6 H2].
- FinRL picks the best of 5 agents by validation Sharpe. At 63 days the pick has true Sharpe 0.30 to 0.34 but shows 1.05 to 2.66; zero skill shows 2.33 to 2.37. A pick by recent performance is mostly noise. [V C3 C55; C5 C28].
- The W3 and M3 harnesses are not gone. Their source text survives in two subagent transcripts (W3: ptcommon, harlib, tdlib, mllib, mutcheck, test_pt; M3: `m3_lib.py` 649 lines, tests, main_run, canary). Truly missing: W3's `grid.npz`, all outputs, and any later edits (unchecked). The notes sit on one disk: `docs/audit/` is git-ignored (`.gitignore:71`) and 0 of 305 research entries are tracked. [V C3 C51, M6].

### 3.4 Methods that are valid at our n, and methods that give false confidence

| Valid (with limits) | False confidence |
|---|---|
| `independent_rows` thinning (design effect 0.67 to 0.99 after thinning) [V C3 C12]. Wilson bound with base rate and break-even. `replay_tier` (registry hash, Holm, hold-out, floors). `assess_readiness`: strict, needs 25 of 30 wins at Sidak z 3.43 [V C3 C68]. `eliminate` at n=30 (2.4% to 3.2% false KEEP per test; 19 independent streams give 44% for at least one [T4, X4]). | 5-trade KEEP. Row-count eligibility. Winner-only tuner targets. Per-trade percentile bootstrap (under-covers at small n, Hesterberg arXiv:1411.5279 [V abstract]). A lone PBO. `strategy.rank` (30% weight on total P&L, 20% on win rate [V X4 F14]). 5-minute readings graded as if they were option P&L. Shadow P&L read as live P&L. |

### 3.5 A minimal honest architecture for our scale [T4 on X4 3.3; SURVIVED]

Rule: learn where data are plentiful; test where data are scarce; decide only by pre-set evidence.

| Layer | Job | May it change a live setting? |
|---|---|---|
| 0 Measure | Per-session P&L, paths, near-miss features, UNKNOWN reasons, tiers apart | No |
| 1 Learn costs, fills, volatility | Pooled tables, drift alarms, monthly refit, model card | Only toward more caution. Never loosen the cost gate (s4) |
| 2 Test | Frozen rule, forward only, look budget, Holm or BHY, shrunk report, hold-out opened once | No. Output is a verdict string |
| 3 Decide | A human reviews each proposal. Needs a paired win, 30 windows over 15 sessions, a stress label | Paper only. `long_term` stays human |
| 4 Advise | Jev, council, daily review | Never (s3) |

## 4 Gaps and enhancement points

Verdicts: DO = build with tests. STUDY = measure or decide first. SKIP = section 5. Every proposal is shadow-only or report-only, paper only, and a human reviews it. "Gate" = what must hold before the item may act.

| ID | Source IDs | What | Challenge status | Tier and n | Why it matters | How to close (no code) | Rules touched | Prior work | Effort | Risk | Verdict | Gate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| LEARN-1 | I4-3, X4-1, R2-3, R3-4 | The 5-trade gate tests one candidate alone: no paired test, no look budget, no count of K candidates. A promotion resets the evidence clock (`:552`). | CHANGED. Rate depends on payoff law. Urgency lowered: no order can change today (C3 C01-C06, M3). | T1 code. [SIM] n/a. 0 candidates. | It is the only automatic settings writer. | Ask operator (Q1). Option A: floor 5 only queues; a write needs 30 windows over 15 sessions, a paired win over the incumbent on the same cycles, two agreeing looks (as `reading_prior.py`), alpha split over K. Option B: `shadow_auto_promotion_enabled` false until a strategy has 30 windows. Guards: `test_five_candidates_graded_the_same_night_do_not_each_get_the_one_candidate_bar`; `test_a_candidate_is_graded_against_the_incumbent_on_the_same_cycles`. Rollback: revert, or the settings row. | s5 floor 30 (his 9 Nov override); s3 | SHADOW-AUTO-PROMOTE | S-M | Low (only blocks) | DO (needs his word) | Before any strategy leaves `shadow`. |
| LEARN-2 | I4-2, C3 M1, M5 | Candidate path prices at the mid, charges no fee, tests absolute, thins by real exit time, and restarts the sample when the target moves. | CONFIRMED plus NEW (M1, M5). | T1 code; [SIM] toy. 0 rows. | The writer path would read optimistic, biased samples. | Price at the sellable bid; charge fees; grade candidate minus current value on the same cycles; thin by planned hold or start order; simulate on the recorded book first. Guards: `test_candidate_rows_are_thinned_without_using_the_outcome_time`; `test_a_candidate_win_is_priced_at_the_bid`. | s4 fills, fees; s5 | none | M | None until a proposal exists | DO | Before the first `proposed` row is tested. |
| LEARN-3 | C3 M2 (new); stage 4 review R-04 | No apply path has a `source` filter. `evaluate_candidates` (nightly auto-apply) and the dashboard Apply route for `long_term` (`long_term_proposal_resolution.py:153-191`) would both apply a `source='model'` row. The Apply route serves `long_term`, the one strategy that places paper orders. | NEW; widened by the review. | T1 code trace. Latent: no caller writes a model row today; the Apply route is live now. | Conflicts with the model boundary. | Refuse any `source='model'` proposal on every apply path. Guard `test_a_model_sourced_proposal_is_never_applied_by_any_path`. Align CLAUDE.md s3 with the MODEL-SOURCED-NUDGE text. | s3 | dead_symbols_baseline.txt:391-394 | S | None | DO (register G-021, P0) | In the first build window, because the Apply route is live; in any case before any caller of `record_model_nudge` exists. |
| LEARN-4 | I4-5, X4-2, C1 C26 | Eligibility counts rows and calendar days; unknown P&L becomes 0.0. | CONFIRMED. | T1: 119 rows = 24 windows; 612 = 5. | "30 trades" can be 5 windows. | Thin with `independent_rows`; count sessions with a trade; show rows and windows side by side; keep unknown as None. Guard `test_thirty_rows_in_five_windows_are_not_thirty_trades`. | s5; s2 unknown not zero | CALIB-INDEP | S | None | DO | 30 windows, 5 sessions with a trade. The 80% bar stays his choice. |
| LEARN-5 | I4-6, C6 C4, M7 | `_graded_rows` pools delayed, Nasdaq-modelled and real-time rows. Headline floors pool them. | CONFIRMED. Headline CHANGED (14 + 21). | T1: 59 + 6 + 54 rows. | Tiers must never blend. | Filter by `spot_source`. Report each tier apart. Count only real-time Webull for any gate. Name the set in every count (62 Webull, 63 with simulator, 35 complete, 12 `long_term` trips on 7 sessions). Guard `test_a_graded_count_never_pools_delayed_and_real_time_quotes`. | s2 never mix; s5 tiers | `calibrate` already tiers by venue | S | Counts fall (honest) | DO | None. |
| LEARN-6 | I4-1, I2-1, I1-4 | Shadow rows resolve at a fixed hold at the recorded bid with no ladder and no fee. 699 `long_term` rows are graded at 1 hour; the strategy holds days. | CHANGED. Fee effect small ($0.12 a lab trip). Real fault is policy mismatch. | T1: 699 rows (all `hold_hours` 1.0). | Gates grade a policy the desk does not run. | Re-grade each row with the strategy's own exit on the recorded book. Store gross, fees, net. Keep real trips as a separate tier. Guard `test_a_long_term_shadow_row_is_graded_by_the_long_term_exit`. | s4 fees; s5 | `option_book_replay` ExitLadder | M | Every shadow figure changes | DO | Before any shadow figure feeds a gate. |
| LEARN-7 | I4-4, X4-3 | Tuner targets are medians of WIN rows only (`parameter_tuner.py:279-577`). Every entry nudge only tightens. | CONFIRMED. | T1 code; parents refuted (M1, M3, M4, M5, M6). | A nudge tests no effect on P&L. | Label proposals "tighten-only" now. Retire the `macd_rsi` and `signal_desk` RSI keys. For a kept key: a pre-registered value grid scored on all independent windows, winners and losers, net of fees, grid counted as trials. Expect a null. Guard `test_a_tuner_target_reads_losers_as_well_as_winners`. | s3 code computes; s5 part way | LEDGER M1-M6, H1 | S to retire, M to replace | Low | SKIP `macd_rsi` keys; STUDY grid | 30 windows, trial count applied. |
| LEARN-8 | I4-8, X4-4, R4-2, R3-7 | Multiple testing covers the Lab only. The registry rewrites its whole file per record. | CHANGED. "Hours" wrong (17 to 20 min). Latent stale-writer erasure kept. | T1 `trials.json` (86 rows). K_eff 8.36 of 23 [NV]. | Gates look rigorous but cover about 8% of the program count (1,034 [NV]). | `record_many` with one atomic save; a `family` field; one file per family; a read-only program roll-up; K_eff beside N (report only). Guards: `test_a_batch_of_8640_cells_is_one_write_not_8640`; `test_two_processes_cannot_erase_each_others_trials`; `test_a_research_sweep_does_not_raise_the_labs_bar`. Old files must load. | s5 honest count | W2; M3 | M | A wrong family label changes verdict text | DO before any sweep above 100 cells | Live gates read the program N. |
| LEARN-9 | R4-4 | Write the 10-step sweep protocol into the research rules. Add a hash chain to the registry log. | SURVIVED (not challenged; T4). | T4 on T1 (M3). | A cheap sweep can fake an edge. | One page under `docs/audit/research/` (cost inside the engine; sessions as unit; 1,000 session-aware nulls; hold-out opened once; MDE stated first). Guard `test_a_deleted_registry_line_is_detected`. | s5 | `replay_tier.py` steps 0, 2, 7, 8 | S | None | DO | None. |
| LEARN-10 | R3-2, R3-3 | PBO and BHY as labelled reports with a noise band. | CHANGED. Overstated (C5 G10). | T1 [SIM]; T3. | Stops a PBO of 0.3 being read as evidence. | Report only. Metric pre-registered (mean P&L per session, S=6). Ties average rank. NaN raises. BHY beside `holm_adjust` (`event_study.py:684`). Guard `test_pbo_of_pure_noise_lands_inside_its_own_band`. | s5 | M3 PBO 0.10 | S | Misreading | STUDY | Never a gate. |
| LEARN-11 | I4-9, X4-5, X3-2 | Lab readiness counts trades; duplicate streams; six books never opened. | CONFIRMED; numbers CHANGED. | T1: 373 trades in 547 closes. | Readiness could pass on overlapping lots. | Thin to windows; show distinct streams and n / design effect (2.2, or 2.6 corrected). Print -$10,619.15 on 19 streams beside -$15,265.66 on 23 books. Retire or redesign the six never-opened books as new registered trials. Guard `test_lab_readiness_counts_windows_not_trades`. | s5 independent | `StrategyLab.diversity` | S | None | DO | None. |
| LEARN-12 | X4-6, R1-7, R3-5, R5-1, R5-2, R5-3, R5-6, R5-7, R5-12, R5-14 | Statistics use the trade as the unit: per-trade percentile bootstrap; Sharpe times sqrt(252) per trade; default base $2,000. | CONFIRMED; latent (only reader is `strategy._risk_adjusted`). | T1: same record reads +2.23 (80 trips) or -6.87 (`opening_drive`, 63 trips). | A headline can change sign with the sample. | Session series; Sharpe on sessions, ddof 1, not annualised, None below 30 sessions; session-block bootstrap-t, print G; time-weighted return beside money change (-3.6% to -16.1% against +$1,078 net of deposits); base a required argument; each metric pinned to a hand-derived vector. Guards: `test_a_per_trade_sharpe_is_not_scaled_as_if_one_trade_a_day`; `test_a_deposit_day_showed_a_gain`. | s5; s8 | research.md note 6 | S | Verdict text changes | DO | None. |
| LEARN-13 | I4-13, R1-1, R1-2, R3-10, I1-3 | No as-of state: `lessons_asof` has tests only; no settings history; two bar-journal readers are near copies. | CONFIRMED. | T1 grep; `strategy_parameter_version` 0 rows. | A replay of the drive gate leaks the future. | One as-of reader with a full-instant `known_at`; an append-only settings-change log; `path_performance` rebuilt as of t; labels start after the first fill observation. Guards: `test_an_asof_read_never_sees_a_row_first_seen_after_the_decision_instant`; `test_a_replay_reads_lessons_as_of_the_decision_time`. | s1; s5 point-in-time | `reflection.py:331` | M | None | DO | Before any replay of a learning gate. |
| LEARN-14 | X4-7, C3 C63 | Hard cliff at 30, fixed 1/3 step, no shrinkage. | CHANGED. Shrunk value -$17 to -$21; cluster heterogeneity p 0.051 (0.117 corrected). | T1: 19 books. | Winner's curse turns +$34 into a loss. | Report posterior mean and P(mean above friction) per book with a fixed prior strength. Study replacing the 1/3 step. | s5 part way | W2 M8 | M | Low | DO (report); STUDY (live arms) | None for the report. |
| LEARN-15 | X4-8, R1-4, R3-9 | Costs, fills and volatility are the only levers with enough n. No drift monitor, no refit record. | SURVIVED. | T1: 155 fills with `touch_residual`; HAR p 0.0008. | A safe place for learning. | Record-only monitors on spread, `touch_residual`, `model_error_abs` (CUSUM), calibrated on an early window and judged later. Monthly refit pooled across delta and DTE buckets; append-only model card. Guard `test_a_detector_is_never_judged_on_its_calibration_window`. | s2; s4 never loosen cost gate | W3 T-A/T-B | M | Low | STUDY, then DO | 30 sessions before use; only toward more caution. |
| LEARN-16 | X4-9, I2-2, X3-15 | No frozen-rule forward tests with a look budget. No written stop rule for `long_term`. The sealed final year (to 16 Sep 2026) is not clean. | SURVIVED. FEC-0 status [NV]. | T1: K books 9 to 21 sessions; `long_term` 9 windows in 6 days. | The only route to a "ready" claim. | Freeze rule, metric, floor (30 windows over 15 sessions) and a second-regime check before more `long_term` trades. Scheduled looks; session is the unit; report the sign-flip floor 2^-k. | s5 | P1-P3 pre-registrations; `replay_tier.py` | M | Low | DO | Forward data only. |
| LEARN-17 | I4-17 | `signal_reading_hold` has no writer; `reading_prior.py` is unwired. | CONFIRMED (C3 2B). | T1: 0 rows; macd_cross 56 of 92 = 60.9% [50.7, 70.2] at 5 min. | The fastest route to 30 windows is empty. | Wire `record_reading_hold` (`storage/signal_reading_hold.py:224`). Grade at the real hold against break-even; refute only. macd_cross live rows pass a data-quality gate (hit 77.4% on 31 gated up-crosses, 41.5% on the other 65; a clean re-detection gives 50.0%, n=84 [V C4 C37]): freeze the rule first. | s5 refute only | `reading_prior`, DESIGN-learning-speedup | M | Low | DO | 30 windows after the freeze. |
| LEARN-18 | I4-7 | Earn-back reads a frozen record: after 29 Oct only 4 `opening_drive` rows; 66 refused rows carry another tag. | CONFIRMED. | T1: 12 windows. | The route cannot open. | Grade refused-candidate rows as a labelled tier after LEARN-6, or retire the route. Settle 21.5% against 22.7% first. | s2 tiers apart | DRIVE-EARN-BACK; LEDGER T02 | S | Low | STUDY | Operator decides (Q2). |
| LEARN-19 | I4-15 | Closed-market L0 stamps `long_term` lessons impaired. | CHANGED. Explains 4 of 12, not 10 of 12. | T1: 4 overnight holds (23.1 to 69.4 h). The other 6 fell on days with 172, 190, 316 refusals. | A multi-day hold is impaired by construction. | Separate "market closed" from "degraded" in the stamp for overnight lots only. Keep outage exclusion. | s5 degraded excluded | `loop.py:400-450` | S | Must not hide outages | DO (narrow) | None. |
| LEARN-20 | I4-16, I1-20, X2-1, I2-4 | VRP shadow arm writes invalid rows. | CONFIRMED. | T1: 56 rows. | Zero valid observations. | Call the existing safety predicate (`_safe_to_open_structure`) before opening. Quarantine rows 9 to 15 Nov; never delete. Guard `test_a_vrp_row_is_never_opened_outside_a_session`. | s1; s2 | LEDGER T09b | S | Low | DO | None. |
| LEARN-21 | I4-18 | Research replays have no scheduler and no output. | CONFIRMED. | T1: no files. | Built tools give no evidence. | Run `research_daily.py` after 16:05 at nice 19. launchd edits need the operator (hand him the commands). | s7 | `research_daily.py` | S | CPU | DO | Not in market hours. |
| LEARN-22 | R1-3, R4-3, C3 C51, M6 | W3 and M3 harness code lives only in two transcripts. | CHANGED. "Gone" is false. | T1 scan; later edits unchecked. | The LEDGER W3 and M3 verdicts cannot be re-run. | Copy the code out; re-run its tests and mutants; track the notes in git. Rebuild a purged walk-forward helper only if a sweep above 50 cells is planned (R4-3). | s5 | M3, W2 | S (restore), L (rebuild) | Low | DO (restore); STUDY (rebuild) | Operator decides on tracking `docs/audit` (Q6). |
| LEARN-23 | I4-20 | `earned_confidence` uses fixed break-even 0.70, base rate 0.50, `hypotheses_tested=1`, `drift_removed=True`. | CONFIRMED. | T1 code (`app.py:6478`). | The one live gate rests on constants. | Compute break-even each night from the drive's own win and loss size. Log inputs. | s2; evidence.py | break-even note | S | Could flip the lockout | STUDY | Operator reviews. |
| LEARN-24 | I4-21 | Lab and shadow entries fill at the signal's own snapshot. | SURVIVED. | T4. | Zero latency is optimistic. | A one-cycle-delay twin of each shadow entry, 30 sessions. | s5 fill next bar | LEDGER T06 | S | Low | STUDY | None. |
| LEARN-25 | X4-12, I1-19, I1-18, X4-13 | Data not stored for learning: raw features at decision, near-misses, resolving-snapshot key, UNKNOWN reasons, stress label. | CONFIRMED (C3 2B). | T1: features 66 + 74 + 0 rows (from 7 to 10 Nov). | Cannot test tuner targets or exits. | See section 6. Print "calm regime only" on verdicts. | s2; s5 | research.md note 5 | M | Low | DO | None. |
| LEARN-26 | I4-19, X4-11, I2-12 | LLM layers are unsupervised and have little to review. | SURVIVED. | T1: 5 views; LEDGER T10 (2,430 answers, no skill). | More layers add cost, not evidence. | Add no layer. Report coverage beside accuracy. | s3 | COUNCIL-9NOV | S | Spend | SKIP growth; STUDY supervision | None. |
| LEARN-27 | X4-10, R2-4 | No allocation or selector audit. | SURVIVED. | T4. | Tests "does choosing by recent performance help". | Record-only: store each pick, its window metric and next-window outcome beside a random pick. | s5 | none | S | None | STUDY | Only after a book shows a positive shrunk mean. |
| LEARN-28 | I2-3, C6 G15, M3 | `calibration.json` counts 2 `long_term` lots and 49 `opening_drive` lots; the ledger holds 12 and 56 Webull trips. `lessons.json` has 3 pre-ledger trades. | CONFIRMED; cause [NV]. | T1. | A learning reader sees 17% of the record. | One read-only reconciliation of `lessons.json`, `calibration.json` and the ledger. Add a count check that fails when they disagree. | s6 upstream/downstream | none | S | None | DO | None. |
| LEARN-29 | I1-21, C3 C72, M9, C49; C1 C24; C6 G6 | CLAUDE.md and notes are stale: noise-band wording; "reflection log had no writer"; DSR said to gate; dashboard POST routes (uncommitted) against section 7; "24 books"; "MAE/MFE not stored". | CONFIRMED. | T1 file:line. | A reader acts on a false statement. | Dated edits by the operator's decision. | s7; s8 | none | S | None | DO | None. |

## 5 Do not do

| ID | Item | Evidence |
|---|---|---|
| LEARN-S1 | Tune `macd_rsi` RSI/MACD thresholds, regime filters or hindsight "learn the lows". | Already tested: M1, M3, M4, M5, M6, H1. 0 survivors. [V I4 s4]. Sources I4-23, I2-14. |
| LEARN-S2 | Meta-labelling, ML or RL direction, regime-switch edge models, Alpha158 features, a bandit or Hedge allocator live, Bayesian optimisation, CPCV, off-policy estimators. | 24 independent allowed signals; AUC 0.511 to 0.520; Exp3 bound 76 at n=40, K=23 exceeds n [V C3 C73]. Every try adds to N. Sources X4-14, R2-5, R2-7, R1-9, R1-10. |
| LEARN-S3 | Adopt qlib, FinRL, vectorbt, quantstats or ml4t as dependencies or engines. | No option legs, same-bar defaults, wrong formulas, Commons Clause. [V C5 s5]. Sources R1-8, R1-11, R2-8, R3-11, R4-1, R5-13. |
| LEARN-S4 | Copy outside metrics: Sortino, smart Sharpe, risk of ruin, Kelly, VBT annualised Sharpe. | Sortino reads 2.6 times Sharpe on our skew; smart Sharpe drops the sign; ruin formula wrong by 29 to 46 orders. [V C5 C48, C51, C59]. Sources R5-8, R5-9, R5-15, R4-9, R3-12. |
| LEARN-S5 | Replace the sample floor with average-uniqueness N_eff. | It would lift 24 to 32.7 windows with no new data. [V C3 C19]. Source R3-6. |
| LEARN-S6 | Apply the give-back or trend rung to `long_term` below 30 lots. | Shadow would have cut +$395 and +$325 winners (n=2). Source I3-7. |
| LEARN-S7 | Loosen the closed-market stamp for same-day `long_term` lots. | Those days had 172, 190, 316 refused cycles. [V C3 C33]. |
| LEARN-S8 | Open the sealed final year (17 Sep 2025 to 16 Sep 2026) for a current lead. | It is the last clean sample. Source X3-15. |
| LEARN-S9 | Let any model emit a number that enters a gate. | CLAUDE.md s3. See LEARN-3. |

## 6 Data to store or add for this area

| Field | Source | Cost | Terms | Storage per day [T4] |
|---|---|---|---|---|
| Raw feature values at each decision (RSI, ADX, MACD histogram, move) for all four strategies | bot, at decision time; tables `shadow_decision_features`, `long_term_decision_features`, `signal_desk_decision_features` | none | none | Under 100 KB |
| Near-miss features plus simulated forward outcome | bot | none | none | Under 100 KB |
| `window_key` (resolving snapshot id) on each resolved shadow row | bot | none | none | Under 50 KB |
| Reason on each UNKNOWN row (63 shadow, 47 `long_term`) | bot | none | none | Under 10 KB |
| Settings-change log: aware time, key, old, new, source | `config_table` writer | none | none | Under 1 KB |
| Seed and entry list of a random-control arm | bot | none | none | Under 50 KB |
| Regime or stress tag per session (stored from bars closed before the decision) | bars (exist) | none | none | Under 1 KB |
| Program-level trial ledger by family; model card per refit | `research/trials.py` | none | none | About 547 bytes a row [V C3 C48] |
| Per-lot path summary (MAE and MFE), derived offline | `position_price_snapshot` (2,319 rows, 14 lots) | none | none | Derived file only |
| Stress-episode data (RP-1, $10 to $20) and OPRA for 12 Oct to 13 Nov | Databento | $33.00 spent (guard count) of $100 [V C6 G14] | Operator decides (Q3) | [NV] |

## 7 Order of work and dependencies

1. Operator decisions first (section 8). None needs code.
2. Guards that block a latent hole: LEARN-3, then LEARN-2, then LEARN-1. Land all three before any strategy leaves `shadow`.
3. Counting fixes with no new data: LEARN-4, LEARN-5, LEARN-11, LEARN-12, LEARN-28, LEARN-29. LEARN-5 comes before LEARN-4 so the counts use one tier.
4. Grading fixes: LEARN-6 (needs the replay ladder), then LEARN-18 and LEARN-7.
5. Honest search count: LEARN-8, then LEARN-9, then LEARN-10 and LEARN-14.
6. Data: LEARN-25 and LEARN-13. LEARN-20 and LEARN-19 are small and independent. LEARN-21 and LEARN-22 enable the next step.
7. Forward tests: LEARN-17, LEARN-16, LEARN-15. These need LEARN-13 and LEARN-25 first.
8. Last: LEARN-23, LEARN-24, LEARN-27, LEARN-26.
Calendar [T4]: the K books need 9 to 21 more sessions to reach 30. A cost or fill refit needs about 43 more dense sessions (about 9 weeks at full uptime) [R1 5C(a); NV]. Chain refusals (80% to 92% of in-session cycles on 10 to 13 Nov) would delay all of it. That is a data-chapter item.

## 8 Questions only the operator can answer

1. Q1. The 5-trade floor is your dated choice (9 Nov). Option A: 5 only queues; a write needs 30 windows and a paired win. Option B: switch it off until a strategy has 30 windows. Or keep it? No order can change today. Decide before any strategy leaves `shadow`.
2. Q2. Finish the `opening_drive` earn-back route, or retire it? LEDGER T02 says the drive has no entry edge.
3. Q3. Buy OPRA (12 Oct to 13 Nov) and stress-episode data under the $100 guard?
4. Q4. Run research replays nightly after 16:05 (I cannot edit launchd; I give you the commands)?
5. Q5. Keep the LLM layers running under supervision, or stop them?
6. Q6. Track `docs/audit/research` in git (today `.gitignore:71` hides it) and restore the W3 and M3 code from the transcripts?
7. Q7. Retire the six lab books that never opened?
8. Q8. Record the three dashboard POST routes as a written exception in CLAUDE.md section 7, or revert them? [V C1 C24].

## 9 Source ID map

| Global ID | Source IDs kept or merged |
|---|---|
| LEARN-1 | I4-3, X4-1, R2-3, R3-4 (KEPT) |
| LEARN-2 | I4-2 (KEPT, with C3 M1, M5) |
| LEARN-3 | C3 M2 (new) |
| LEARN-4 | I4-5, X4-2 (KEPT) |
| LEARN-5 | I4-6 (KEPT) |
| LEARN-6 | I4-1, I2-1, I1-4 (MERGED) |
| LEARN-7 | I4-4, X4-3 (KEPT) |
| LEARN-8 | I4-8, X4-4, R4-2, R3-7 (MERGED) |
| LEARN-9 | R4-4 (KEPT) |
| LEARN-10 | R3-2, R3-3 (KEPT) |
| LEARN-11 | I4-9, X4-5, X3-2 (MERGED) |
| LEARN-12 | X4-6, R1-7, R3-5, R5-1, R5-2, R5-3, R5-6, R5-7, R5-12, R5-14 (MERGED) |
| LEARN-13 | I4-13, R1-1, R1-2, R3-10, I1-3 (MERGED) |
| LEARN-14 | X4-7 (KEPT) |
| LEARN-15 | X4-8, R1-4, R3-9 (MERGED) |
| LEARN-16 | X4-9, I2-2, X3-15 (MERGED) |
| LEARN-17 | I4-17 (KEPT). I2-6 and X3-1 (macd_cross freeze and audit) MERGED here for the freeze rule; the audit itself BELONGS TO chapter Predicting |
| LEARN-18 | I4-7 (KEPT) |
| LEARN-19 | I4-15 (KEPT, narrowed) |
| LEARN-20 | I4-16, I1-20, X2-1, I2-4 (MERGED) |
| LEARN-21 | I4-18 (KEPT) |
| LEARN-22 | R1-3, R4-3 (MERGED) |
| LEARN-23 | I4-20 (KEPT) |
| LEARN-24 | I4-21 (KEPT) |
| LEARN-25 | X4-12, I1-19, I1-18, X4-13 (MERGED) |
| LEARN-26 | I4-19, X4-11, I2-12 (MERGED; growth SKIP) |
| LEARN-27 | X4-10, R2-4 (MERGED) |
| LEARN-28 | I2-3 (KEPT) |
| LEARN-29 | I1-21 (KEPT) |
| LEARN-S1 | I4-23, I2-14 (DROPPED: already tested or no edge at 30) |
| LEARN-S2 | X4-14, R2-5, R2-7, R1-9, R1-10, X3-12 (DROPPED: no power or adds trials) |
| LEARN-S3 | R1-8, R1-11, R2-8, R3-11, R4-1, R5-13 (DROPPED: dependency refused) |
| LEARN-S4 | R5-8, R5-9, R5-15, R4-9, R3-12 (DROPPED: wrong or flattering metric) |
| LEARN-S5 | R3-6 (DROPPED: loosens the floor) |
| LEARN-S6 | I3-7 (DROPPED: n=2) |
| LEARN-S8 | X3-15 (KEPT as a do-not rule) |
| Belongs to chapter Backtesting | I4-11, I4-12, R4-5 to R4-8, R4-10, R5-4, R5-10, R5-11 |
| Belongs to chapter Selling | I4-14, R3-1, X3-14, I1-5, I3-5, I3-12, I3-17 |
| Belongs to chapter Data | I4-10, I4-22, X5-1 to X5-6, X5-12, I1-1, I1-2, I1-7, I1-8, I1-10, I1-15, I1-16, I2-5, X3-3 |
| Belongs to chapter Predicting | R1-5, R1-6, X3-4 to X3-13, I2-10, I2-11, I2-13 |
| Belongs to chapter Crash and regime | R2-1, R2-2, R2-6, R3-8, R5-5, R1-11, X1-1, X1-6, X1-9 |
| Belongs to chapter Spreads | X2-4 (a paired "structure twin" in the Lab; same design pattern as LEARN-27) |
| Belongs to chapter Buying | I2-7, I2-8, I2-9 |
| Other IDs read, no self-learning content | I1-6, I1-9, I1-11 to I1-14, I1-17, X5-7 to X5-11, X5-13 to X5-15: chapter Data. I3-1 to I3-4, I3-6, I3-8 to I3-11, I3-13 to I3-16: chapter Selling. I2-15: chapter Buying. X1-2 to X1-5, X1-7, X1-8, X1-10 to X1-12: chapter Crash and regime. X2-2, X2-3, X2-5 to X2-12: chapter Spreads |

## 10 NOT VERIFIED

- Whether FEC-0 was built or run (X4-9). [NV C3 2B].
- The cause of the earn-back log difference (21.5%, -$17.68 against 22.7%, -$17.18). [NV C3 M8].
- Why `calibration.json` counts 49 `opening_drive` and 2 `long_term` lots. [NV C6 G15].
- The true exit-time law of candidate rows. No candidate rows exist, so the M1 sizes are [SIM] only. The nightly rate of 1.6 new windows and the payoff laws are assumptions. [NV C3 s6].
- The parts of the 1,034 program count (389, 609, 36) and K_eff 8.36 of 23. [NV C3 C65; C5 C73].
- Primary papers (Bailey and Lopez de Prado, Harvey-Liu, Hesterberg, Holm, Benjamini-Hochberg) were not re-fetched. Formulas were checked against code and by simulation. [NV C3 s6].
- Whether the later edits to the W3 and M3 scripts exist in the transcripts. [NV C3 s6].
- When `opening_drive_mode` was set to `shadow`. Config reads `shadow` now. [NV].
- The cause of the other 6 impaired `long_term` lessons (refusal days is inference). [NV].
- The running bot (started 14 Nov 16:02 ET) may run older code than the working tree. [NV C3 s6].
- I ran no repo code. I confirmed file:line only for `tier_promotion.py:438`, `shadow_auto_promotion.py:194,302,307,517,552`, `earned.py:194`, `app.py:6474`, `calibration.py:1005-1008`, `trials.py:175-218`, `shadow.py:1341`, `model_proposed_nudges.py:227` and the `config_cache.json` modes.
