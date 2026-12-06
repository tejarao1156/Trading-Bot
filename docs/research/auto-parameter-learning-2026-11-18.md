# Automatic parameter learning: what exists, why it learns nothing, and a safe design

Written 18 Nov 2026, 10:55 ET (read from the clock). Read-only research. No code, setting or process was changed.
Databases were opened with `mode=ro` and `query_only=1`. Repo code was imported only from a colon-free `git archive` copy
(`tbot.__file__` printed, under the scratch folder). Nothing here promises profit.

## 1. The problem, in his words

18 Nov 2026, about 10:45 ET: "Did you plan anything for the learning? The above ones can add to a plan and do a research
on this. How do we automatically make it learn so that it gets the best parameters out of it, and so that in your
production it doesn't make any issue?"

Short answer to "did you plan anything": yes. `docs/LEARNING-LOOP-PLAN-2026-11-16.md` plans a nightly rule loop (T3.x), a
monthly learner (T3.3), models (T4.x) and an automatic pause/switch (T5.6). Part of it is built. None of it has learned a value yet.

## 2. What exists and what actually runs (Q1)

Counts are from `~/.trading-bot/tbot.sqlite3` on 18 Nov 2026 between 10:48 and 10:55 ET, unless marked.

| Part | Entry point and schedule | Writes | Dashboard reader | Produced so far | State |
|---|---|---|---|---|---|
| `parameter_tuner` | `app.py:1967` `_run_parameter_tuner_nightly`; after the close (log 17 Nov 16:01 ET) | `strategy_parameter_proposal` (12 rows), `..._history` (10 rows) | `GET /api/parameter_proposals` (`api.py:10900`) | 12 rows, all `insufficient`, **0 `proposed`** | Runs. Produces nothing (section 3). |
| `parameter_candidates` | `app.py:1927`, every cycle | `strategy_parameter_candidate` (0 rows) | none | 0 | Called. Idle: it tests only `proposed` rows, and none exist. |
| `shadow_auto_promotion` | `app.py:1987`, after the tuner | `strategy_parameter_auto_promotion` (0 rows), `strategy_parameter_version` (0 rows) | `GET /api/shadow_auto_promotions` | 0 candidates checked, 0 applied (log 17 Nov 16:01) | Runs. Idle. |
| Dashboard Apply (`long_term_proposal_resolution`) | button | `long_term_proposal_resolution` (0 rows) | the proposals panel | 0 | Blocked by design: decision P27 (key lists are disjoint). |
| `drive_earn_back` | `app.py:1995`, nightly | state file only | `GET /api/drive_earn_back` | Same line on 13, 16, 17 Nov: win rate 21.5%, avg -$17.68 | Runs on a frozen record (section 3, A1). |
| Council (sidecar) | `llm/shadow.py:1318`; `council_nightly.json`: ok, 18 Nov | `llm_board.json` | `GET /api/llm_council` | 0 reviews: `council_door.proposed()` is empty, so it returns (`shadow.py:1318` onward, "nothing pending tonight") | Runs. Nothing to review. |
| Daily review (sidecar) | after the close | board file | `GET /api/daily_review` | `daily_review_nightly.json`: `failed`, `NoUsableDailyReviewPanel`, 17 Nov | Failing (fix L3 is queued for tonight). |
| Strategy Lab | `app.py:1915`, every cycle | `lab_events.jsonl` (58,778 lines) | `GET /api/lab` | 29 books in the journal (27 loaded at boot), 23 with closed trades: 549 closed simulated trades since 14 Sep; net **-$15,495.93**; 4 books have 30 or more closes; 3 books net positive (K0946 variants, n 19-20, one entry clock, so correlated) | Runs. Books are fixed specs. It feeds nothing back. |
| `calibration.calibrate` | `_learn`, every cycle | `calibration.json` (updated 18 Nov 09:31) | `GET /api/learning` | 2 live adjustments: `band:watch` 0.40 to 0.45 (sample 50); `repricer:model_error_abs` 0.2 to 0.028 (n 43). `long_term` path: n 2, "insufficient" | Runs. The only automatic learning that really moves a number. It is global. It touches no strategy parameter. |
| Decision-feature tables | engine writers | `shadow_decision_features` 97, `long_term_decision_features` 145 (7 sessions), `signal_desk_decision_features` 30 (2 sessions) | strategy boxes | see section 3 | Recorded. Mostly unread by any learner. |
| Exit evidence | engine, each cycle | `exit_shadow` 151 (8 arms; 77 rows on the 14 `long_term` lots), `long_term_giveback_shadow` 7 (4 armed, 3 fired), `long_term_trend_shadow` 5, `position_price_snapshot` 3,274 (16 lots), `post_exit_price_trace` 559 (8 lots) | strategy boxes | evidence only | Recorded. Read by no tuner (`tests/test_nothing_reads_the_position_price_snapshot.py`). |
| `model_proposed_book` and model nudges | sidecar | 0 rows; no `source='model'` proposal | none | 0 | Built. Never produced: no sidecar credential for it. |
| **Rule loop** (`src/tbot/shadow_learning/rules/`, 10,977 lines; `scripts/rule_loop.py`) | LaunchAgent template `docs/ops/ai.wybe.tbot.rule-loop-nightly.plist.template` | `~/.trading-bot/rule_loop.sqlite3` | `GET /api/rule_loop` | **Does not exist.** No `rule_loop.sqlite3`, no `~/.trading-bot/rules/`, no seed rules, no `ai.wybe.tbot.rule-loop-nightly.plist` in `~/Library/LaunchAgents` | Built, never run. Needs his install (U1). Even installed, it replays zero rules until seeds (T3.7) exist. |
| Monthly learner (T3.3) | none | none | none | `grep learner` finds only the origin label in `schema.py`, `store.py`, `vocabulary.py`, `intake.py` | **Not built.** |
| Models T4.x, auto pause/switch T5.6 | none | none | none | none | Not built (night plan row L8). |

Settings read from `~/.trading-bot/config_cache.json` (18 Nov): `profile` paper; `long_term_mode` act; `opening_drive_mode`, `macd_rsi_mode`,
`signal_desk_mode` shadow; `shadow_auto_promotion_enabled`, `rule_loop_enabled`, `rule_promotion_gate_enabled`, `run_now_trigger_enabled` all true.

Real record: `trade_postmortem`: `long_term` 14 trades, +$1,068.11 (9 wins), 4 Nov to 18 Nov. `opening_drive` 63 (62 Webull, net -$693.12 plus 1 simulator).
`macd_rsi` 1. Both 16 Nov puts closed today at 09:31 ET (`closed_at` 14:31 UTC) for -$290.13 and -$250.13.

## 3. Why no parameter is learned (Q2)

Four separate causes. Any one is enough.

**A. Wiring: the data and the outcomes never meet.**

1. A1, `opening_drive`. The only feature rows (`shadow_decision_features`, 97 rows, 10 to 18 Nov) all carry the signal `opening_drive_confidence_refused`.
   The tuner reads `signal="opening_drive"` (`parameter_tuner.py:302`) and `STRATEGY_TAGS["opening_drive"]` is `("opening_drive",)` only (`tier_promotion.py:89`).
   The 24 independent outcomes end on 29 Oct, before feature capture began (7 Nov, commit 488cf785). So the join is empty (n 0).
   The refused stream is the live counterfactual: 75 graded rows since 10 Nov (23 WIN, 52 LOSS). It counts toward no tuner, no auto-promotion and no earn-back
   (`storage/shadow.py:156` keeps it apart on purpose). That is why `drive_earn_back` prints the same 21.5% on three nights.
2. A2, `macd_rsi`. Signals live in `macd_rsi_bar`: 1,056 rows, 20 sessions (19 Oct to 18 Nov), 12 signals (7 calls, 5 puts), all graded at 30 and 60 minutes
   on the stock. The tuner reads `shadow_prediction`, which holds 1 `macd_rsi` row ever. `shadow_decision_features` holds 0 rows with `mr_rsi`.
3. A3, `signal_desk`. `signal_desk_decision_features` holds 30 rows (macd_cross and its inverse, 16 to 18 Nov, 2 sessions) and no outcome link.
   `shadow_prediction` holds 5 `mean_reversion` rows, all 18 Sep. Independent n is 1.
4. A4, `long_term` exits. `position_price_snapshot` has the path (3,274 rows, 16 lots, 3 to 507 rows a lot) but a test forbids any reader.
   `post_exit_price_trace` follows a lot for at most 119 minutes (n 8 lots: 4 stop, 4 target). `long_term` holds up to 45 days.
   Chain coverage is poor: 8 usable minutes of 387 on 17 Nov (night plan, section 0), so each path has holes.

**B. Method: the registered targets cannot find an optimum.**
Six targets are "median of one feature among winning trades" (`parameter_tuner.py:280-581`). The feature is censored by the key itself.
A trade only fires when |move| is at least the threshold, so the median of winners is always at or above it.
Measured: `od_move` over 97 rows has minimum |move| 0.001506 against a threshold of 0.0015. The same holds for the RSI lines by the module's own text (`:332-336`).
The method can only tighten. It never finds a better value. It also ignores losers. Treat it as unsound. Do not add more of this kind.

**C. Sample: no key reaches its floor.** Floors: 20 to propose (`MIN_TRADES_TO_PROPOSE`), 30 to promote, 5 for shadow auto-apply (his 9 Nov choice), 15 sessions.

| Key (current; bounds) | Tier | Method? | Data a real answer needs | Recorded now? | Independent n (17 Nov 16:01) |
|---|---|---|---|---|---|
| `opening_drive_move_threshold` (0.0015; 0.0005-0.05) | shadow | yes, censored | move at fire, outcome | yes, wrong tag (A1) | 24 stale, 0 joinable |
| `macd_rsi_rsi_low` (30; 10-45), `_rsi_high` (70; 55-90), `_adx_flat` (20; 5-40) | shadow | yes, censored | RSI, ADX at each bar, forward return, including near misses | `macd_rsi_bar` has them for 12 signals; near misses are not graded | 1 |
| `signal_desk_mean_reversion_rsi_low/high` (30/70; 10-45, 55-90) | shadow | yes | RSI at fire, outcome | `chart_rsi` for macd_cross only | 1 |
| `signal_desk_macd_cross_floor` (0.2; 0-0.70) | shadow | none | strength, outcome | 30 rows, no outcome link | 1 |
| `long_term_target_dte` (28; 14-90) | paper | yes | DTE of wins | `long_term_prediction.dte`, 769 rows | 11 (from 20 risk-allowed rows of 405 since 4 Nov, not from the 14 fills) |
| `long_term_stop_fraction` (0.20; 0.10-0.50), `long_term_take_profit_fraction` (0.15; 0.05-0.30) | paper | none | max favourable and adverse excursion per lot, plus the path after exit | partial (A4) | 11 |

For `long_term_target_dte` a floor-clearing nudge will probably echo 28: the picker already takes the contract nearest the target (`parameter_tuner.py:118-127`). Not measured.

**D. The ledger already calls two of these families dead.** `docs/audit/research/dead-families.json`:
`macd_rsi_threshold_forms` (0 of 12 pre-registered forms survive; operator's rule -19.37 bp a trade) and `exit_tuning_on_current_entries`
(13 exits on the same entries all negative; 1,750 cells, 0 of 350 adequately sized cells net positive). Dead until a new data tier, or, for exits, until an entry passes the frozen Half B test.
The best `long_term` sweep cells have n=3 and n=13 (`long-term-parameter-sweep.md`, section 4). So even a working learner would mostly learn "no change".

**E. Nothing can undo a change.** `shadow_auto_promotion.py` has a unique-row guard but no cool-off between changes, no probation, no automatic revert and no drift alarm
(grep for cooldown, demote, revert finds only the switch rollback text). `strategy_parameter_version` has 0 rows, so version windows have never been used live.

Sample a decision would need, from the real `long_term` record (n 14, mean $76.29, SD $239.85, t 1.19; per entry day n 7, t 0.82;
net without the best five trades -$436.21; source: `trade_postmortem`, query of 18 Nov):

| Question | Needed independent trades | At 1.0 / session | At 1.27 / session (14 in 11 sessions) |
|---|---|---|---|
| Is the mean above zero, if it is really $76 (one-sided 5%, power 80%) | 62 | 19 Feb 2027 (62nd session after today) | 49 sessions |
| Same, if it is really $40 | 223 | 11 Oct 2027 | 176 sessions |
| Same, if it is really $20 | 890 | about 3.5 years | about 2.8 years |
| Arm vs control, paired, one comparison: paired SD $100, difference $50 | 25 | 24 Dec 2026 | 20 sessions |
| Same, 3 alternatives (Bonferroni z 2.97), paired SD $100, difference $50 | 36 | 12 Jan 2027 | 28 sessions |
| Same, difference $20 | 221 (3 arms) | 7 Oct 2027 | 174 sessions |
| Same, paired SD $200, difference $20, 3 arms | 882 | about 3.5 years | about 2.8 years |

The paired SD of an exit-arm difference is not measured. The rows show how the need moves. Dates use the exchange calendar (`tbot.market_calendar`) from 19 Nov 2026.

## 4. Published methods that fit this setting (Q3)

Setting: one underlying, about 1 trade a session, non-stationary, high cost, 14 real trades. Eleven works were checked on 18 Nov against the publisher or arXiv page (PBO, deflated Sharpe, Efron-Morris, Howard et al., Russo et al., Agrawal-Goyal, Kaufmann et al., Johari et al., Ramdas et al., Besbes et al., Kaminski-Lo). Six are cited from memory and marked.

| Method | Needs | Gives | Where it fails here | Source |
|---|---|---|---|---|
| Walk-forward, anchored re-fit | several in-sample and out-of-sample windows of 30+ trades each | An honest out-of-sample number per re-fit | One window exists. One rally dominates. Each re-fit is another trial. | Pardo 2008, book (not re-checked) |
| Combinatorially symmetric cross-validation, probability of backtest overfitting (PBO) | A matrix: sessions x configurations, all on the same sessions; blocks (for example 16) | P(the in-sample best ranks below the median out of sample) | Blocks of 1-3 sessions at 11-40 sessions give noise. It detects overfit. It never says which value is best. Useful as a screen after about 100 sessions and at most 10 arms. | Bailey, Borwein, López de Prado, Zhu, 2017, *J. Computational Finance* 20(4), doi 10.21314/JCF.2016.322; [Berkeley Lab copy](https://escholarship.org/content/qt4w1110bb/qt4w1110bb.pdf) |
| Deflated Sharpe ratio | Sharpe, T, skew, kurtosis, the number of independent trials N (repo: 86 in `trials.json`, `research/trials.py:115`) | P(true Sharpe above 0 given N trials) | Skew and kurtosis are unstable at T 11-40. Plan section 6: it needs 0.45-0.53 a session at 100 sessions, so it rejects almost everything. Right answer, no ranking. Show it. Never use it as the gate. | Bailey, López de Prado, 2014, *J. Portfolio Management* 40(5):94-107, [SSRN 2460551](https://papers.ssrn.com/abstract=2460551) |
| Empirical-Bayes shrinkage | At least 3 arms to estimate the spread between arms | Estimates pulled toward the common mean. Less winner's curse. | The spread is estimated from the same tiny n, and the arms share sessions. It shrinks to "no effect". That is the right default. The repo's one-third step is the same idea in a cruder form (`parameter_tuner.py:654`). | Efron, Morris, 1973, *JASA* 68(341):117-130, doi 10.1080/01621459.1973.10481350 |
| Small grid of arms, Thompson sampling | A reward from each arm that is played | Low regret while exploring | Shadow arms are all observed on the same entries (full information). Exploration then has no use: it is a selection problem. The right frame is fixed-confidence best-arm identification. Cost grows as 1 / (gap)^2. | Agrawal, Goyal, 2012, [arXiv 1111.1797](https://arxiv.org/abs/1111.1797); Russo et al., 2018, [arXiv 1707.02038](https://arxiv.org/abs/1707.02038); Kaufmann, Cappé, Garivier, 2016, *JMLR* 17, [arXiv 1407.4443](https://arxiv.org/abs/1407.4443) |
| Always-valid confidence sequences, sequential tests | One paired difference per session | An interval valid under daily looks | Width shrinks like sqrt(log log t / t), so at 30 sessions it is wide. It will say "undecided" almost always. That is correct. The repo has one (`rules/stats.py`, normal mixture; plan T1.6). | Howard, Ramdas, McAuliffe, Sekhon, 2021, *Ann. Statist.* 49(2):1055-1080, [arXiv 1810.08240](https://arxiv.org/abs/1810.08240); Johari, Pekelis, Walsh, 2015, [arXiv 1512.04922](https://arxiv.org/abs/1512.04922); Ramdas, Grünwald, Vovk, Shafer, 2022, [arXiv 2210.01948](https://arxiv.org/abs/2210.01948) |
| Non-stationarity: sliding-window or discounted estimates, drift alarms | A variation budget; a monitored stream | Faster tracking; an alarm when the process shifts | Regret cannot beat the variation. Alarms false-fire at tiny n. Use them as an alarm and a pause trigger, never as a re-fit trigger. | Besbes, Gur, Zeevi, 2014, [arXiv 1405.3316](https://arxiv.org/abs/1405.3316); CUSUM: Page, 1954; ADWIN: Bifet, Gavaldà, 2007 (both from memory) |
| Multiple-testing wrappers for the best of K | A benchmark and K loss series | A p-value for "the best arm beats the benchmark" | Bootstrap is unreliable at 30 points. The repo has Holm (`research/event_study.py:684`). | White, 2000, *Econometrica* 68(5); Hansen, 2005, *JBES* 23(4); Romano, Wolf, 2005, *Econometrica* 73(4) (from memory) |
| Test the premise first, for stops | The path's autocorrelation | Whether a stop can help at all | Under a random walk a stop only gives up return. It can help only with momentum. This fits the repo's random-entry null (F1, F2). | Kaminski, Lo, 2014, *J. Financial Markets* 18:234-254, doi 10.1016/j.finmar.2013.07.001 |

Reading: no method makes 14 trades enough. The methods that fit are those that refuse to decide: shrinkage, always-valid sequences, trial-count deflation, and paired shadow arms.

## 5. Production safety (Q4)

Reuse the patterns that already exist. Each row names the file and the test named after the mistake.

| Control | How | Pattern and file | Test (named after the mistake) |
|---|---|---|---|
| Cannot touch prod or a real-money venue | New switch pinned off on prod, checked again inside the module | `SHADOW_AUTO_PROMOTION_PINNED` (`config.py:3201`), `enforce_profile` (`:4132`), `*_ROLLBACK`, `standing_rollback_rows` (`:3800`) | `test_prod_profile_ran_the_learned_value_the_paper_profile_applied` |
| Cannot reach the order path | The learner imports no engine, broker, `config_sync` or order code; the applier is one separate small module | `tests/test_parameter_tuner_cannot_reach_the_live_desk.py`, `tests/test_rules_package_cannot_reach_the_live_desk.py` (AST closure) | `test_the_learner_imported_a_venue_through_a_helper` |
| Cannot loosen a risk rule | Allow-list `LEARNABLE_KEYS`, a subset of `TUNABLE_KEYS`. Deny `lab_gates.NEVER_LOOSENED`, `PROD_CEILINGS`, `PROD_PINNED`. Each key has a risk direction. An automatic change may only move toward lower risk. A loosening needs a human. | `tier_promotion.TUNABLE_KEYS` (`:106`), `shadow_learning/research/lab_gates.py:105`, `rules/vocabulary.py:185` `PAPER_SETTING_KEYS` | `test_a_learnable_key_was_also_a_pinned_or_never_loosened_key` (the two sets must not meet) |
| Rate of change | At most one key a strategy at a time. At most one change in 10 trading sessions (new; the module has only a unique-row guard). Step of one third toward the evidence, snapped to the grid (existing step, `parameter_tuner.py:654`). A tether: a value may not leave a band around the pre-registered default. | `strategy_parameter_auto_promotion` unique index; new cool-off column | `test_two_changes_landed_in_one_session`, `test_the_value_walked_out_of_its_tether_in_small_steps` |
| Minimum sample | 30 independent trades and 15 sessions for any numeric change, and a sequence interval that excludes zero. The 5-trade shadow floor stays his call (decision D6). | `tier_promotion.MIN_TRADES`, `MIN_TRADING_DAYS`; `rules/stats.py` | `test_five_trades_moved_a_value_a_30_trade_floor_would_refuse` |
| Shadow first | An arm runs 15+ judged sessions in the loop before any apply. The loop reads a frozen config and never touches live settings. | Rule loop `frozen.py`, stage gates S0-S7 (plan T3.2) | `test_an_arm_was_applied_before_its_shadow_clock` |
| Promotion and demotion | Promotion is a proposal row. Paper `long_term` stays a human `approve` (his P16 covers only a rule with a `paper_setting`). Demotion: a probation window after any apply. | `long_term_proposal_resolution.py`, `rules/research/gates.py` | `test_apply_without_an_approved_row_changed_a_setting` (exists: `tests/test_long_term_apply_gate.py`) |
| Automatic rollback on a measured drop | Keep the control arm running after the change. If the upper bound of (new minus control) over the probation sessions is below zero, or the drift alarm trips, write the old value back through the same validated path. | `config_sync.apply_tuned_row` (`:1156`); new `revert` caller | `test_a_losing_change_stayed_in_force_after_its_probation` |
| Drift and data alarms | CUSUM or sliding-window alarm on session net, hit rate, spread cost and chain coverage. No judged session below 90% coverage (plan P14). A code change that alters what a trade is bumps the evidence window. | `tier_promotion.bump_parameter_version`; plan T3.1 degraded-session rule | `test_a_degraded_session_taught_the_learner` |
| Audit trail | Append-only `learned_change` row: strategy, key, old, new, evidence hash, trial count, frozen-config hash, approver. A `log.warning`. | Pattern: `strategy_parameter_auto_promotion` | `test_a_change_was_written_without_an_audit_row` |
| Read-only dashboard | `GET` only; the page lock stays | `tests/test_no_control_exists_anywhere_on_the_page.py`; `test_every_endpoint_the_api_serves_has_a_reader_in_the_page` | the existing lock tests |
| Models | A model may suggest an arm from a fixed list. It never writes a number. | CLAUDE.md section 3; `tests/test_param_council_cannot_originate_a_value.py` | existing |

Two gaps in code today that a design must close: (1) `strategy_parameter_version` has 0 rows, and only `config_sync --set` bumps it, so a code change
(tonight: same-day sells; R7; RSI lines 35/65) does not restart a strategy's evidence window; (2) there is no revert path at all.

## 6. Recommended design and phases (Q5)

### The design in five lines

1. One learner, not five. Put every "which value is better" question into the existing rule loop as pre-registered arms: the current value is the control, plus at most two alternatives a key, on a grid.
2. Arms replay nightly on the same recorded sessions with the live exit ladder and a frozen config. Judge the paired difference to control with the always-valid sequence, Holm over the family, and the deflated Sharpe shown but not used as a gate.
3. The output is a proposal row only. For shadow strategies the existing auto-apply stays, hardened (cool-off, tether, 30-trade floor, probation, automatic revert). For `long_term` the apply stays his `approve` (P27, D4, kept).
4. Freeze `parameter_tuner`'s median-of-winners targets. Add no more. Fix the wiring so the right streams are counted (A1, A2) once he decides D1.
5. Data before decisions: record what a future answer needs (path excursion per lot joined to arms; decision-time features for every candidate and every near miss), and make the whole system pause itself when chain coverage is below 90%.

### Phased build

| Phase | Task | Files | Tests first | Data floor | Loaded by the bot? | When |
|---|---|---|---|---|---|---|
| 0 | P0.1 Read-only evidence script: per `long_term` lot, max favourable and adverse excursion, post-exit path, coverage holes, and a descriptive table of stop 15/20/25 and target 10/15/20, labelled "seen data, not evidence" | new `scripts/param_evidence_report.py` (reads a backup copy of the ledger) | one golden-lot test; the script opens no write connection | none (descriptive) | No | **Tonight after 16:05** |
| 0 | P0.2 Pre-registration note: arms, grids, family size, trial count, floors, the test; hash it before any arm runs | `docs/research/param-arms-prereg-<date>.md` | none | none | No | Tonight |
| 0 | P0.3 Guard tests for the invariants (key sets disjoint, AST closure, prod pin, cool-off) written against a stub module and failing first | `tests/test_param_learning_*.py` | those tests | none | No | Tonight |
| 1 | P1.1 Seed arm rules (T3.7): `long_term@control`, at most two exit arms with a `stated_reason` (dead family: at most two exit arms, only after Half B), the entry-side arms that have a `paper_setting` | `rules/seed/` | rule validator tests | judged sessions at 90% coverage | No (loop process) | This week |
| 1 | P1.2 He installs the LaunchAgent (U1, two commands, `docs/ops/README.md`) | his action | n/a | n/a | No | Tonight or tomorrow |
| 1 | P1.3 The nightly judges nothing until the chain repair gives 90% coverage. Track coverage per session as the gate for the whole phase. | existing | existing | 15 judged sessions | No | After R4 is measured (L5/L6) |
| 2 | P2.1 Count the refused `opening_drive` stream and `macd_rsi_bar` signals as learning evidence (decision D1) | `tier_promotion.py` tag map, `parameter_tuner.py`, `drive_earn_back.py` | `test_the_refused_stream_was_never_counted`; a parity test that eligibility numbers move as documented | n/a | **Yes** | After his word |
| 2 | P2.2 Evidence window restarts on any code change that alters what a trade is (a version marker for code-level changes) | `tier_promotion.py`, `engine.py` | `test_a_same_day_sell_change_kept_the_old_evidence_window` | n/a | **Yes** | After his word; before the first learning window matters |
| 2 | P2.3 Record near misses with the raw feature for macd_rsi and signal_desk so a threshold sweep has a denominator | `storage/shadow.py` writers | writer test per table | 30 per side | **Yes** | After his word |
| 3 | P3.1 Hardened auto-apply for shadow strategies: cool-off, tether, probation, automatic revert, `learned_change` audit table, `GET /api/learned_changes` | `shadow_learning/learning/shadow_auto_promotion.py`, `config.py`, `storage/schema.sql`, `web/api.py` | the tests in section 5 | 30 trades, 15 sessions | **Yes** (new switch) | After Phase 1 has run 15 sessions |
| 3 | P3.2 Monthly learner T3.3 (code only, never a model): fits on 60% of sessions, confirms on 40%, one change a month | `rules/research/` | plan T3.3 tests | about 150 closed lots | No | Not before about 150 closed lots |
| 4 | P4 `long_term` exit keys open to the loop: only by a reviewed change to `PAPER_SETTING_KEYS` (R3b-B2) and his words (D5) | `rules/vocabulary.py`, `long_term_proposal_resolution.py` | `tests/test_the_gate_was_said_to_open_...` | Half B passed | **Yes** | Not planned |

Interplay with tonight's changes (context): "long_term sells the same day", "halt removed on paper", "R7 stops counting forced stops" and the RSI lines to 35/65 change the data-generating process.
The 14-trade record mixes 8 same-day trades (7 wins, +$1,348.91) and 6 overnight (2 wins, -$280.80) (night plan row LT1). After tonight a new window must start (P2.2). Until then, any learner reads a blend.

### Decisions the operator must make

Each new switch needs a dated CLAUDE.md entry with his words, a prod pin, a rollback row and a boot line. A read-only change needs no switch.

| # | Decision | Recommendation |
|---|---|---|
| D1 | Should the refused `opening_drive` stream and the `macd_rsi_bar` signals count as learning evidence? It changes the earn-back numbers (today frozen at 21.5%). | Yes, labelled counterfactual. Switch: `learning_counts_counterfactual_streams` (paper only). |
| D2 | Make the rule loop the only parameter learner, and freeze the tuner's measured targets? | Yes. |
| D3 | Install the nightly LaunchAgent (answered "install" for P10; I may not install it) | Install tonight or tomorrow. |
| D4 | Add cool-off, probation and automatic revert to shadow auto-apply? | Yes. Switch: `param_learning_revert_enabled`. Pinned off on prod. |
| D5 | Ever let a learned `long_term` stop or target apply without his `approve`? (P27 kept it closed.) | No. Keep. |
| D6 | The floor for an automatic numeric change: keep 5 (his 9 Nov choice), or 30? | 30, with the sequence interval. Needs his words. |
| D7 | Caps for arms: 3 values a key, 7 candidate slots, 14 judgements to 31 Dec 2027 (P12). | Agree. |
| D8 | A code-level version marker (P2.2). | Yes. |

## 7. Honest expectation (Q6)

1. At the real rate (14 trades in 11 sessions since 4 Nov, 1.27 a session; 1.0 is the planning figure), the tuner's own floor of 20 independent windows for `long_term` arrives about 2 Dec 2026
   if the 11 windows grow by one a session (not measured; 11 in 11 sessions so far), and the 30-trade floor about 16 Dec. At half that rate: 16 Dec and about 12 Jan 2027.
   That floor is for a proposal. It is not evidence of a better value (section 3, C and D).
2. For the other three strategies the floor is far away or unreachable until D1 is decided. `macd_rsi` makes 0.6 signals a session (12 in 20); 20 on one side takes about 55 sessions.
3. A paired exit-arm comparison at a large effect ($50, paired SD $100) could decide in about 25-36 trades (24 Dec 2026 to 12 Jan 2027). At $20 it needs 155-221 trades per
   arm family (about 7-11 months). If the paired SD is $200, it needs 600-900 trades (years). The paired SD is unmeasured. P0.1 is the first step to measure it.
4. "Best parameters" can mean: the least-bad value among a few pre-registered values, with a stated interval, and "no change" as the usual result. It cannot mean a point optimum.
   The plan's own simulation says a real edge of Sharpe 0.2 passes the promotion test only 45% of the time (17% with one look), and 92-98% is the chance that no rule is proposed by 31 Dec 2027.
5. What the system can do reliably is the opposite job: notice a failing strategy (drift alarm, probation, pause) and refuse to learn on bad data. That is where the safety value is.
6. Nothing here promises profit. The 14-trade record is one rally month; without the best five trades it is -$436.21.

## 8. Not verified

- Whether R4 raised chain coverage today. The 17 Nov figure (8 of 387 minutes) is from the night plan; I did not measure today's coverage.
- The paired SD of exit-arm differences. The table in section 3 uses assumed values.
- Whether `long_term_target_dte` nudges echo 28. I read the picker text; I did not run the tuner with 20+ rows.
- Counts in the "independent n" column are the 17 Nov 16:01 ET values stored in `strategy_parameter_proposal`; I did not re-run `independent_rows`.
- That the Johari paper has a journal version (I cite arXiv only). Pardo 2008, White 2000, Hansen 2005, Romano and Wolf 2005, Page 1954 and Bifet and Gavaldà 2007 are cited from memory.
- Whether `rules/stats.py` already implements the sequence exactly as plan T1.6 states. I did not read its code.
- Any claim that a learner would improve results. None was tested.
- Strategy Lab net (-$15,495.93) uses its own fill model; I summed `net` of `close` events and did not audit them.
