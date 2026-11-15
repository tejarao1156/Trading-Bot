# I4 report: how we learn and how we backtest

Date: 2026-11-15 (Sunday, market closed). Agent prefix: I4-. Mode: read-only. No profit is promised.
Tags: [V] verified (file:line, query, or log line). [NV] not verified. Tiers: T1 measured in our data, T2 primary source or paper, T3 secondary source, T4 reasoning or own arithmetic.

## 1 Scope and method

What I read (whole files unless stated):
- CLAUDE.md sections 2, 3, 5, 7, 8 and the learning parts of section 4. LEDGER (all 231 lines). TEJAS-REVIEW (all). docs/research/research.md (lines 1-102 and verdicts).
- Code: app.py cycle (1610-2000, 4191-4410, 6431-6560, 2697-3040), learning/{calibration, evidence, earned, reflection, tier_promotion, parameter_tuner, parameter_candidates (1-372), shadow (resolve_due, independent_rows), loop (157-450, 1862-2110)}, shadow_learning/{lab (selected), lab_gates, shadow_auto_promotion, drive_earn_back, vrp_shadow (selected)}, research/{trials, readiness, metrics, strategy, backtest and the docstrings of 12 more research modules}, controlled_replay (docstrings), 15 script docstrings, llm/shadow.py (_ask_council).
- Data: tbot.sqlite3 opened `mode=ro` (58 tables counted incl. sqlite_sequence, about 20 queried). lessons.json, calibration.json, trials.json, 9 nightly or board json files. lab_events.jsonl (57,473 lines, all parsed). Parquet footers and 4 columns of 44 option-book partitions. Databento spend ledger (125 rows) and cache listing (160 files). The cached TSLA tape (1,730,015 rows). bars/ listing. tbot.err.log (1,613,547 lines, grep only). launchd plists (arguments only; environment not read).
- External sources: none relied on. I tried two primary sources for multiple-testing method (AMS Notices: robots file reserves AI use; FDA adaptive-design guidance: PDF unreadable by the fetch tool). Both stayed unread, so method claims are T3/T4. See section 5.

Facts about the host that change how to read this report:
- [V] The ledger is `~/.trading-bot/tbot.sqlite3` (262,193,152 bytes). `~/.trading-bot/ledger.sqlite3` is 0 bytes (8 Nov). The repo-root `tbot.sqlite3` is 0 bytes. The brief and CLAUDE.md name the wrong file.
- [V] The running bot started Sat 14 Nov 16:02:22. The working tree holds 71 uncommitted files, all stamped 14 Nov 23:51-23:54. I read the working tree. Learning code that differs from the running process: parameter_tuner and tier_promotion (signal_desk keys), llm/shadow.py, schema.sql, api.py. My counts come from files and logs the running process wrote.
- [V] Module paths in CLAUDE.md are stale. `tbot.research.lab` is now `tbot.shadow_learning.research.lab`. `tbot.learning.drive_earn_back` and `shadow_auto_promotion` are now under `tbot.shadow_learning.learning`.
- [V] Date range of all learning evidence: 9 Sep to 13 Nov 2026. Real strategies on Webull paper: 80 round trips (opening_drive 63, long_term 12, mean_reversion 4, macd_rsi 1).

## 2 Findings

### F1 Map of every learning mechanism [V]

Entry point: `main()` app.py:11554 -> `_run_loop` app.py:11934 -> `Application.run_once` app.py:1610. After the trade tick, one guarded stage after another runs each cycle (app.py:1783-1960): `_record_history`, `_record_premarket`, `_record_macd_rsi`, `_run_macd_rsi_watcher`, `_settle_postmortems`, `_record_observability`, `_record_refusals`, `_run_lab`, `_run_parameter_candidates`, two long_term shadow recorders, `_learn`, `_run_parameter_tuner_nightly`, `_run_vrp_shadow`, `_run_shadow_auto_promotion`, `_run_drive_earn_back_nightly`. Nightly stages wake once per trading day after the close.

| Mechanism | Writer and cycle | Reader | Restart | Can change a live setting? | Floor | State on 15 Nov |
|---|---|---|---|---|---|---|
| Learning loop: record, settle, calibrate (learning/loop.py, calibration.py) | `_learn` app.py:4191; record on fill, settle each cycle, recalibrate when a lesson resolves | news source weights (live news confidence); `earned_confidence` (live); band floors (dashboard only); `model_error_abs` (nothing) | lessons.json, atomic, one .bak. calibration.json is a write-only copy (loop.py:1870) | Yes, two readers | 30 independent windows (calibration.py:83-87, 1001, 1023, 1050, 808) | 83 lessons (9 Sep-12 Nov). 2 adjustments only. 0 source weights moved. `class_direction` is passed `{}` always (app.py:4341, "KNOWN GAP") |
| `earned_confidence` (earned.py) | one call, app.py:6474, opening_drive only | the drive's confidence gate | none needed, recomputed each cycle | Yes. It shut the drive off | n >= 30 independent | n=31, wins=10 -> Wilson lower 0.186 < threshold 0.33 -> drive refused since 29 Oct |
| drive_earn_back + tier_promotion.compute_eligibility | nightly, app.py:1928 | log line, `/api/drive_earn_back` | state file holds only the date | No. A human key `opening_drive_earn_back_override` | 30 rows, 5 days, 80% win, avg P&L >= 0 | "not yet eligible -- win rate 21.5% ... average P&L $-17.68" on 11, 12, 13 Nov (same numbers 3 nights) |
| parameter_tuner | nightly, app.py:1901 | `strategy_parameter_proposal` (upsert on strategy,key: latest row only) | table | No ("propose, never apply") | 20 independent (operator) | 9 keys (7 from 13 Nov). Log: 5 passes (9-13 Nov), 0 proposals each. DB: 9 rows, all `insufficient` |
| parameter_candidates | every cycle, app.py:1861 | `strategy_parameter_candidate` | table | No | 30 independent | 0 rows. It acts only on `proposed` rows and none exist |
| shadow_auto_promotion | nightly, app.py:1921 | settings row via `apply_tuned_row` | settings table | Yes. The only automatic live writer | 5 independent (operator) | Log 13 Nov: "0 candidate(s) checked, 0 applied". `strategy_parameter_auto_promotion` 0 rows. `strategy_parameter_version` 0 rows |
| model_proposed_nudges | no caller in src or scripts (AST import scan) | n/a | n/a | Would write a proposal | 20 | built, never called. Listed pending in scripts/dead_symbols_baseline.txt:391-394 |
| model_proposed_books | reader `active_books` runs at boot (app.py build). Writer `record_proposal` has no caller | StrategyLab.build | table | No | lab floor | `model_proposed_book` 0 rows |
| long_term Apply/Reject (long_term_proposal_resolution) | one HTTP POST, api.py:8231 (uncommitted) | settings row | table | Yes, with a human click | none | 0 rows. CLAUDE.md section 7 still says "dashboard is read-only"; no exception is written there [V grep] |
| Strategy Lab (29 books) | `_run_lab` app.py:2697, each cycle with a new chain | lab_events.jsonl (28.8 MB, append-only, replayed at boot); dashboard; TrialRegistry | yes | No | 30 trades + 15 days (readiness) | 547 round trips, 23 books traded, net -$15,265 (F3) |
| Exit shadow arms (8 arms) | engine `_exit_arms_step`; `exit_arms_shadow_enabled` True | `exit_shadow` table | yes | No | none stated | 136 rows. 10 to 28 per arm, all on the same lots, so not independent of each other |
| Entry arms and rich-lifted (live staging) | app.py `_stage_arms`, `_stage_rich_lifted`; rows in shadow_prediction | nothing counts them | yes | No | n/a | 624 rich_lifted rows, 21 arm rows, all `risk_allowed=0`, so `_graded_rows` drops them |
| Entry-arms, flip, open-clock, exit-arms, lot-clock replays | scripts, run by hand after 16:05 | json files | n/a | No | 30 windows | No `entry_arms.json`, `flip_shadow.json`, `exit_arms`, `nightly/` or `research_daily/` output exists in ~/.trading-bot [V find]. No launchd job runs them |
| signal_reading (5-min direction of each tag) | app.py:3775 | dashboard, `learned_rate` (display only) | table | No | none | 3,293 rows, 28 days. `signal_reading_hold` has no writer: 0 rows. `reading_prior` reads that empty table and is imported only by dead `promotion.py` |
| Jev, council, daily review (LLM sidecar) | `scripts/llm_shadow.py --serve`, started by hand; no launchd job | boards in ~/.trading-bot | boards | No | council: proposals only | llm.sqlite3 (Jev) holds 5 calls ever. Daily-review calls are metered in llm_daily_review_paid.sqlite3 (not read). Council board file does not exist: `_run_council` returns when no proposal is pending (llm/shadow.py:1305-1306). Daily review board: one day (9 Nov), although its gate file says 13 Nov. Trade board: 56 entries, 50 INSUFFICIENT_PANEL, 6 NO_MAJORITY |
| VRP shadow arm | `_run_vrp_shadow` app.py:2938 every cycle | `vrp_shadow_structure` | table | No | none | 56 rows, invalid (F4 item n) |

### F2 What "self-learning" has really done [V]

- One live adaptive action in 10 weeks: `earned_confidence` demoted opening_drive when its independent record reached 31 windows with 10 wins. That action is the lockout of 29 Oct. It is protective, and it came from the code path that predates the new Phase 3-4 tuner.
- Zero tuner proposals. Zero candidate tests. Zero automatic promotions. Zero model-proposed books or nudges. Zero council reviews. One daily review.
- Two calibration adjustments exist and neither moves a trade. Band `watch` went 0.40 -> 0.45 on a 28% directional hit rate (n=50); the dashboard reads it. `model_error_abs` went 0.20 -> 0.028 (n=43); no caller passes it to the repricer (grep of `model_error_abs=`: none).
- Honest status: the loop records and grades. It has changed one decision. The new tuner chain is built, tested and idle because every key lacks 20 independent trades with raw features.

### F3 Results the learning loops and the lab produced [V]

| Source | Result | n and range |
|---|---|---|
| path_performance (calibration.json) | opening_drive: n=31, wins=10, CI 0.186-0.499, net -$471.56 on 49 lots, verdict unproven. long_term n=2, mean_reversion n=1, macd_rsi n=1 | 12 Nov |
| Real round trips (trade_postmortem) | opening_drive -$758.20 (63 trips); long_term +$1,608.37 (12 trips, 9 wins, 4-12 Nov); mean_reversion +$228.67 (4, one day); macd_rsi +$5.88 (1) | 14 Sep-12 Nov |
| Strategy Lab (lab_events.jsonl) | 547 closed trips, 29 books ran, 23 traded, sum of book nets -$15,265.40. Only 3 books are positive: K0946_call +$652.7, hold30m +$431.7, hold3h +$199.3. They share one entry. Best book mean +$34.4 per trip, sd $155, t=0.97, raw p 0.35, Sidak best-of-29 adjusted p about 1.0; top 3 trips are 54% of gross profit. No book has 30 independent windows (max 28: E_meanrev_inv, 68 trips, net -$185.3). Six books never opened (F_macd, F_macd_inv, G_neggamma, G_neggamma_inv, J_rsimacd_loose and _inv) | 15 Sep-13 Nov, 39 session days |
| Signal readings, independent 5-min windows | macd_cross 56 of 92 = 60.9% [50.7, 70.2]; mean_reversion 47.8% (161); conviction 48.6% (72); momentum 50.8% (65). The macd_cross lower bound is 47.9% at 4 hypotheses and 46.7% at 8 (own Wilson arithmetic). It grades spot direction, not option P&L; reading_prior docs put the break-even at 65.6-71.3% | 28 days |
| Exit arms | 10-28 rows per arm; none near 30 independent lots | 5 Oct-12 Nov |
| long_term shadow | 17 graded allowed rows, 9 independent, +$3,415, of which +$3,275 is 4 put rows on 5 Nov (TSLA fell from about 405 on 3 Nov to 349 on 6 Nov, then rose to about 395 by 12 Nov; spot read from long_term_prediction) | 6 days |

Reading: the only positive real record (long_term) sits on one crash leg and one rebound leg. It is not evidence of edge at n=12 over 7 days. The ledger's rows T01-T12 (nothing near 70%) stand.

### F4 Integrity check against CLAUDE.md section 5 [V unless marked]

Where the gate is as strong as the docs say: `calibrate` thins to independent windows and tiers by venue (calibration.py:446-513, 742-823). `Reflection.usable_for_learning` stamps impairment for the whole hold (loop.py:400-450). Source and band moves are one third or a fixed small step from the prior, never compounded (calibration.py:1005-1008, 1058-1062). The tuner step is one third with a 2% dead zone and the version bump resets its window.

Where a gate is weaker than the docs say:

a. **Eligibility counts rows, not windows.** `tier_promotion.compute_eligibility` sets `trades = len(graded)` with no `independent_rows` (tier_promotion.py:438). opening_drive: 119 graded allowed rows, 27 wins, 24 independent windows. rich_lifted: 612 graded rows, 515 wins (84%), 5 independent windows (4 wins, +$70). confidence_refused: 64 rows, 12 windows. No test covers this; `test_concurrent_lots_counted_as_independent_promotion_evidence.py` guards only dead `learning/promotion.py`.
b. **Tiers are blended.** `_graded_rows` has no source filter. opening_drive graded rows: 59 from `cboe_delayed` (15-minute quotes, 6 days), 6 `nasdaq_chain`, 54 `webull_chain` (real time, 9 days). All feed the eligibility count, the tuner and the earn-back snapshot.
c. **Shadow P&L is a hold-to-horizon sale at the bid, with no fees.** `resolve_due` (learning/shadow.py:1110-1224): exit = nearest recorded bid at `resolve_after`; `pnl = (exit - entry) * 100 * qty`. The live ladder (target, stop, give-back, flatten) is not applied. Fees are not charged. "Fees always charged" is broken here.
d. **Candidate tests resolve at the mid, with no fees.** `_candidate_exit_verdict` (parameter_candidates.py:267-300) compares the mark to the target. The mark is `get_marks`, "current mid" (app.py:10309-10312). `pnl_dollars = gain * 100 * qty` with no fee. The real ladder sells off a fresh printed bid. The test is "is the candidate positive", not "is it better than the unchanged value on the same cycles".
e. **The 5-trade promotion bar is easy to pass by luck.** With `compute_metrics(min_sample=5)` and `eliminate`, only a 5-of-5 sample returns KEEP (own enumeration of all 32 sequences, same bootstrap seed 7). A zero-expectancy candidate with the live ladder shape (+$12 target, -$50 stop, win chance 80.6%) shows 5 of 5 with probability 0.341. A coin flip with that shape (expectancy about -$19 a trade) does so with probability 0.031. The check repeats every night as n grows. No trial count is applied. [T4]
f. **The tuner target uses winners only.** Each registered method returns the median feature among WIN rows (parameter_tuner.py:279-484). No loser is compared. For the entry-threshold keys (rsi_low, rsi_high, adx_flat, drive move threshold, signal_desk RSI band) the winners of a rule that fires only past the threshold always sit on the firing side of it, so the nudge can only tighten, whatever the data. `long_term_target_dte` is the exception. No effect on P&L is tested. The parent rules are already refuted: M1, M3, M4, M5, M6 (0 survivors; walk-forward learning "NOT SHOWN"; reality check p 0.52).
g. **Earn-back reads a frozen record.** After 29 Oct only 4 `opening_drive` shadow rows exist (29 Oct). The 66 rows since 10 Nov carry tag `opening_drive_confidence_refused` and `risk_allowed=0`, so `STRATEGY_TAGS` and `_graded_rows` ignore them. The deadlock named in CLAUDE.md is not closed by data. The same holds for the tuner: opening_drive has 24 independent windows (floor 20) but no winning row with a raw feature, and no new rows can arrive.
h. **Multiple testing is wired to the Lab only.** `TrialRegistry` (86 configs, 8 Sep-8 Nov) is used by `Lab` book registration and `assess_readiness` (Sidak z, noise-Sharpe bar). `earned_confidence` uses `hypotheses_tested=1`, `base_rate=0.50`, `drift_removed=True`, `out_of_sample=True` fixed, and `break_even = config.get("drive_break_even", 0.70)` where that key exists nowhere in config.py (app.py:6478). evidence.py itself says the break-even must be measured per payoff. The tuner, candidates, auto-promotion, 8 exit arms, 14 signal tags and the research cells (ledger: 1,152, 576 and 357 cell grids) are not in the registry.
i. **Lab readiness counts trades.** `assess_readiness` needs 30 trades and 15 days. E_meanrev has 65 trades on 17 days but 27 independent windows; A_short 37 trades, 15 windows. A book near break-even could read READY on overlapping lots.
j. **Point-in-time memory has no caller.** `ReflectionLog.lessons_asof` is called by tests only (grep). Any replay of a strategy whose gate is `earned_confidence` needs that state as of the bar, and nothing builds it.
k. **long_term is excluded from learning by the clock.** 10 of its 12 lessons are `impaired` (lessons.json). `_mark_impaired_pending` stamps any decision pending at a non-L3/L4 cycle, and the closed-market ladder level is L0 (loop.py:400-450 docstring). A multi-day hold is impaired by construction. Several same-day lots are also impaired, probably by in-session L2 chain outages; I did not split the cause per lot [NV].
l. **Shadow degraded-window test uses the exit instant only** (`_graded_rows`: `when = row.outcome_at`). Reflections use the whole hold.
m. **Demotion moves all the way.** `demoted = max(0, min(prior, lower))` (earned.py:194): 0.55 -> 0.186 in one step. The rule says part way. The direction is protective.
n. **VRP shadow arm records invalid rows.** Rows open at 05:00 UTC (00:00 ET) from a frozen chain, and at 07:40 UTC on 9 Nov. Rows exist for Sat 14 and Sun 15 Nov, opened and resolved in the same second with identical P&L (-$70, credit $1,035). 3 of 7 rows per structure are UNRESOLVABLE. vrp_shadow.py:376-405 says `_safe_to_open_structure` was written to stop exactly this and is "not wired into that caller yet". app.py:270-273 does not import it.
o. **Entries are priced at the signal's own snapshot.** Lab and shadow buy at the ask of the cycle that produced the signal. Exits use the next observation. Zero latency is optimistic against "fill on the next bar". [T4 on size; the replay modules do model next-observation fills.]
p. **The noise bands in CLAUDE.md section 5 are one-standard-deviation bands.** The text gives 31, 22 and 18 points at 10, 20 and 30 trades for a coin flip. These equal 2 x sqrt(0.25/n): 31.6, 22.4, 18.3. The 95% bands (exact binomial, p=0.5) are 60, 40 and 33 points, and 100 points at n=5 (own arithmetic [T4]). The floors of 20 and 5 were argued from the narrower figure.

### F5 Backtest and replay inventory [V]

| Tool | Reads | Does | Cannot do | Guards |
|---|---|---|---|---|
| research/backtest.py `Backtester` | caller-supplied snapshots | next-snapshot fills, costs, look-ahead error | no caller except its test; no R-rules, no ladder | tests/test_backtest.py |
| option_backtest.py + scripts/run_option_backtest.py | daily bars, Black-Scholes prices | 10-year daily sweep, tier "modelled" | intraday exits, real spreads | test_option_backtest.py, test_run_option_backtest_script.py |
| intraday_exit_replay.py + replay_exit_edge.py | OPRA cbbo-1m cache + definition files | live `should_exit`, ask in, bid out, next-minute fill, 14 of 18 live rules | 4 rules diverge (DIVERGENCES); no entry signal (240 signal-free cells) | test_intraday_exit_replay.py, test_opra_cache.py, test_opra_symbols.py |
| option_book_replay.py + replay_recorded_book_exits, replay_exits_v2, replay_exit_arms, replay_lot_clock | recorded book + ledger fills | exits on the account's own entries, clock at `ingest_ts - data_age_s` | only real entries (80 trips) | test_option_book_replay.py, test_recorded_book_replay_clock_and_tiers.py, test_exit_arms_*.py, test_lot_clock_replay.py |
| entry_arms, flip_shadow, replay_open_clocks, entry_track | recorded book, 1-min bars | opening-drive entry timing; 60-minute premium path per fill | other strategies; outputs absent on host | test_replay_entry_arms.py, test_replay_open_clocks.py, test_replay_flip_shadow.py, test_entry_track.py |
| replay_tier.py | 1-min underlying bars, pre-registered hypotheses | grades in basis points, registry hash, hold-out | no option price | tests/research/test_replay_tier.py:746, 772 |
| event_study.py, event_calendar.py | TSLA tape + calendar | event windows. event_study.json is from 3 Oct | not read by any decision | test_event_study.py |
| cost_alternatives.py | recorded book | paired spread shadow | no output file on host | test_cost_alternatives.py |
| kronos_replay.py, kronos_watcher.py | recorded bars | forecast, non-overlapping windows | not imported by app.py; off | test_kronos_*.py |
| controlled_replay (research/, scripts/controlled_replay.py) | recorded session, ledger copy | whole-bot A/B across two code versions, fill oracle | verdict is INVALID until checks V4 and V7 exist; "no recorded dataset to perform" the run | tests/controlled_replay/ |
| research_daily.py | runs three scripts at nice 19 | one command after 16:05 | nothing schedules it | test_research_daily.py |

No tool replays the whole decision path (signal, contract pick, R-rules, fill, exit, fees) for macd_rsi, signal_desk or long_term. `controlled_replay` is the closest and has never produced a valid verdict. research.md (14 Nov) reaches the same gap; I confirm it.

### F6 Data census [V]

| Store | Count | Notes |
|---|---|---|
| Option book (parquet) | 44 partitions, 40 weekdays of 43 (missing 23 Sep, 20 Oct, 21 Oct), 6,368,571 rows, 201 MB | 4 weekend partitions (19, 20, 26, 27 Sep) hold chain snapshots on non-trading days. File schema changes across dates (39, 42 or 44 columns) |
| Tier of those weekdays | 7 delayed-quote weekdays (16-25 Sep, 15-minute quotes); 33 Webull real-time weekdays from 28 Sep (`data_age_s` median 5-6 s, `age_is_measured` true) | |
| Webull weekdays by snapshot count | dense (>=300): 13 (28 Sep-1 Oct, 5, 8, 13, 14, 19, 28, 29 Oct, 2, 5 Nov). Middle (200-299): 4. Thin (<200, many 1-15): 16 | A full session is about 390 |
| Last four sessions | 39, 90, 87, 44 snapshots (10-13 Nov) | The bot ran 389-390 cycles a day |
| Why thin in November | In-session cycles refused for no chain (hot coverage under the 90% floor, Webull read timeout 3.0 s): 2 Nov 81, 3 Nov 251, 4 Nov 172, 5 Nov 78, 6 Nov 190, 9 Nov 164, 10 Nov 356, 11 Nov 308, 12 Nov 316, 13 Nov 357 (tbot.err.log) | 80-92% of in-session cycles on 10-13 Nov. Lab, shadow loop and candidates saw no chain on those cycles |
| Process restarts | 1-8 boots a day on 2-13 Nov (FRIDAY-MODE boot line count) | each restart clears in-memory state |
| 1-minute bars, recorded Webull | TSLA 35 days (28 Sep-13 Nov), SPY and QQQ 24 days each. Versioned journal with `first_seen` | point-in-time safe |
| TSLA tape (Databento XNAS.ITCH ohlcv-1m) | 1,730,015 rows, 2,019 dates, 4 Sep 2018-16 Sep 2026, median 897 bars a day | Nasdaq prints only. Nothing after 16 Sep. SPY and QQQ tapes bought (about $2.48, 18 requests) but no cache file matches their fingerprints |
| OPRA TSLA cbbo-1m | 48 settled sessions cached: 30 sparse historical (7 Sep 2018-5 Aug 2024) and 18 in 2026 (24 Aug-9 Oct). 46 also have definition files. 12 Oct request is RESERVED, never settled | Nothing after 9 Oct. Ledger spend $32.03 of the $100 guard. Cache 22 GB: 98 .bin files (15.7 GB) and 62 .csv files (LEDGER row N1 says every purchase is stored twice) |
| Real fills | 163 (5 simulator, 158 Webull), 114 decisions, 80 round trips; 32 of 80 postmortems `unavailable` (no Webull chain row at the fill) | |
| Shadow rows | shadow_prediction 1,243; long_term_prediction 699; independent windows: opening_drive 24, long_term 9, macd_rsi 1, mean_reversion 1 | |
| Raw features at decision time | shadow_decision_features 66; long_term_decision_features 74; signal_desk_decision_features 0 | started 7 Nov |
| Per-lot price trace | position_price_snapshot 2,319; post_exit_price_trace 399 | read by nothing (schema.sql comment, test_nothing_reads_the_position_price_snapshot) |
| Empty tables (no writer or no input) | reflection, premarket_call, premarket_volume_flag, source_reliability, strategy, strategy_version, strategy_parameter_candidate, strategy_parameter_auto_promotion, strategy_parameter_version, model_proposed_book, model_call, reading_prior_verdict, signal_reading_hold, signal_desk_decision_features, shadow_sizing_overlay, long_term_proposal_resolution, flow_interval, position, quota_ledger, manual_close_request | 20 of 58 |

research.md says MAE/MFE "is not stored". That is only half true: `position_price_snapshot` stores bid, ask and mark for each held lot each cycle (2,319 rows). Nothing summarises or reads it.

## 3 Enhancement points and gaps

### 3A What an end-to-end strategy backtest needs, and what is missing

"End to end" means: signal on a closed bar, contract pick, R-rules, fill on the next observation, exit ladder, fees, statistics. The plan below uses our own parts. research.md reaches the same conclusion for the five outside repos (none models option legs or our fee rule) [V].

| Stage | Needs | What exists | What is missing |
|---|---|---|---|
| 1 Inputs as of bar close t | chain as of `ingest_ts - data_age_s`; 1-min bars with `first_seen`; GEX; news | option book (33 real-time weekdays), bars journal (35 days), gex_levels 13,908, news 21k clusters | 13 dense sessions only. Hole on 10-13 Nov. Refused partial cycles are not stored. OPRA stops 9 Oct |
| 2 State as of t | capability level, loss-day halts, per-day fire log, cooldowns, config in force, `path_performance` (earned_confidence) | capability_event 1,387 rows, lessons.json, `lessons_asof` | no as-of rebuild of path_performance (no caller of `lessons_asof`). No config history table found [NV]. opening_drive.json is 5.9 KB, last written 29 Oct |
| 3 Signal | pure proposers called with data up to t only | read_drive, evaluate_bars, propose_signal_desk are pure; macd_rsi_replay.py runs the MACD/RSI one | no harness for signal_desk, long_term or the news path |
| 4 Contract pick | `select_contract`, budget, held, cooled, RICH-expiry skip | cost_alternatives.py rebuilds a ChainSnapshot and calls the live pick | the volatility surface is not replicated, so the RICH skip is missing (its own docstring) |
| 5 R-rules | all 18 on an account recomputed per candidate | 14 of 18 in intraday_exit_replay (`DIVERGENCES` lists 4) | 4 rules; R17 calendar as of t |
| 6 Fill | next observation, ask in, bid out, size, partial | ExitLadder (decide here, fill next); fill_oracle.py in controlled_replay | one shared oracle for all replays. Paper venue flatters about $1.70 a trip (LEDGER T06) and must stay a separate tier |
| 7 Exit | live `should_exit`: target, stop, give-back, chart-trend, flatten | ExitLadder drives it | none for the ladder itself |
| 8 Fees | full schedule both legs | `round_trip_fees` | the shadow resolver and candidate resolver charge none (F4 c, d) |
| 9 Statistics | independent windows, trial count, calibrated test, hold-out | metrics.py, trials.py, readiness.py | program-level N; sign-flip or studentised test (LEDGER T09b canary: zero-centred bootstrap false-pass 7.7-46%); no untouched hold-out left for the 2018-2026 tape (LEDGER M3 and M5 mark the final year "not clean") |
| 10 Validation | reproduce the 80 real trips first | controlled_replay checks V1-V9 | V4, V7 gating and the dataset. Verdict INVALID until then |

Data limits for any backtest, from the census:
- A once-a-day strategy gets at most one independent window a session. Real-time book today: 13 dense sessions, 17 with the middle tier. The 30 floor needs about 13-17 more dense sessions. At the November refusal rate of 80-92% that is not reachable; fixed at normal rates it is about 3-4 weeks.
- OPRA tier O: 46 sessions with identity (16 in 2026, 30 sparse and hand-bought between 2018 and 2024). It is a different tier from the recorded book. The two are never pooled. Whether the 30 historical days were chosen by a rule is NOT VERIFIED.
- Underlying tape: 2,019 dates, but Nasdaq prints only and it ends 16 Sep. LEDGER rows M3 and M5 mark the final year (to 16 Sep 2026) "not clean", so a clean TSLA hold-out exists only in forward data after 16 Sep 2026.
- Result: a first end-to-end result will be a description, not a finding, for every strategy except those that trade many times a day. The ledger's own estimate of what a finding needs (about 110 sessions for a +$4 edge, LEDGER "what would be needed") still holds [T3].

### 3B Gap list

Verdicts: DO = build or fix now. STUDY = decide or measure first. SKIP = not worth doing. Effort S/M/L. No gap here promises profit.

| ID | Missing or weak | Tier and source | Why it matters | How to close (no code) | Data needed | Rules touched | Prior work | Effort | Risk | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| I4-1 | Shadow P&L is hold-to-horizon at the bid, no fees. Eligibility, tuner and earn-back read it | T1; F4 c; learning/shadow.py:1110-1224 | A hold policy is graded as if it were the live ladder. Fees skipped | Resolve shadow rows with the live ladder over the recorded book. Charge fees. Store gross, fees, net as three columns. Keep the old column as a labelled tier | recorded book; fee table | fees always charged; fills pessimistic; tiers apart | option_book_replay ExitLadder; LEDGER T03 (13 exits, all negative) | M | every shadow figure changes; re-baseline | DO |
| I4-2 | Candidate test resolves at mid, no fees, and is absolute, not paired | T1; F4 d; parameter_candidates.py:267-300; app.py:10309 | The gate that can write a live setting reads inflated P&L | Resolve at the sellable bid with fees. Grade the difference between the candidate value and the current value on the same cycles | marks as bid; fees | fills pessimistic; fees charged; nothing adapts below 30 | built 9 Nov; 0 candidates, so no history to redo | M | none while no proposal exists | DO (before the first proposal) |
| I4-3 | Auto-promotion passes on luck at 5 trades | T4; F4 e (own enumeration, seed 7) | 0.341 chance that a zero-edge, ladder-shaped candidate shows 5 of 5. Re-checked every night | Give the operator the arithmetic. Ask him to choose: floor 30 independent, or a paired lower bound above zero at 20, or keep 5 with the live write behind a click | none | nothing adapts below 30 (operator override, 9 Nov) | TRADE-LEARNING-LOOP quotes 31/22/18-point bands; these are one SD, not 95% (F4 p) | S | low | DO (ask operator) |
| I4-4 | Tuner target is the median of winners only | T1; F4 f; parameter_tuner.py:279-484 | Entry-threshold nudges can only tighten. Tests no effect. Parent rules are refuted | Retire the macd_rsi keys and the signal_desk RSI keys. For any key kept, use a pre-registered value grid scored on all independent windows, winners and losers, net of fees, with the grid size counted as trials | recorded book; raw features | model boundary (code computes); learning part way | LEDGER M1, M3, M4, M5, M6, H1: already tested, 0 survivors | S to retire; M to replace | low | SKIP the macd_rsi keys; STUDY the grid |
| I4-5 | Eligibility counts rows, not independent windows | T1; F4 a; tier_promotion.py:438 | 119 rows are 24 windows; 612 are 5. "30 trades" can be 6 windows | Thin with `independent_rows` before each count. Show rows and windows side by side on the panel | none | independent windows; nothing adapts below 30 | calibrate and the tuner already thin | S | none | DO |
| I4-6 | Tiers blended in `_graded_rows` | T1; F4 b; spot_source query | 59 delayed, 6 Nasdaq and 54 Webull rows pooled | Filter by tier. Report each tier apart. Count only real-time Webull for any gate | spot_source column exists | tiers never blended; point-in-time | calibrate already tiers by venue | S | the count falls, honestly | DO |
| I4-7 | Earn-back reads a frozen record (tag mismatch) | T1; F4 g; shadow_prediction query; log 11-13 Nov | The route back for opening_drive cannot open. Its tuner key is stuck too | Choose: (a) grade the refused-candidate rows as their own labelled tier (12 independent windows now), after the I4-1 fix, or (b) retire the route | refused rows | recorded vs modelled never blended; 30 independent | DRIVE-EARN-BACK (11 Nov); LEDGER T02 (entry skill undetectable) | S | low | STUDY. Harsh view: T02 says the drive has no entry edge, so finishing the route may not be worth it |
| I4-8 | Multiple testing sits in the Lab only | T1; F4 h; trials.json N=86 | Tuner, candidates, 8 exit arms, 14 tags and research grids add thousands of looks | One program-level trial ledger. Every proposal, arm, tag, candidate value and research cell registers once. Live gates read its N. Add CSCV/PBO and a false-discovery step (research.md rank 1) | trial configs | nothing adapts below 30; honest search count | LEDGER W2 (paper ledger); trials.py | M | gates get stricter | DO |
| I4-9 | Lab readiness counts trades, not windows | T1; F4 i; lab_events.jsonl | E_meanrev 65 trades = 27 windows. A_short 37 = 15 | Thin the readiness input to independent windows. Show the window count on each leaderboard row | none | independent windows | calibrate `_independent` | S | none | DO |
| I4-10 | Chain refusals starve every learner in November | T1; F6; tbot.err.log | 80-92% of in-session cycles on 10-13 Nov had no chain | Store each refused cycle's partial book as its own tier, coverage stamped (14-73% seen), never used by a decision. Study the cause: 3.0 s read timeout against the 60 a minute ceiling | partial books; request log | unknown is None; sources never mixed; the 60 a minute ceiling holds | LEDGER T11 cadence audit; section 2 Webull rate note | M | extra writes only | DO (store); STUDY (cause) |
| I4-11 | No end-to-end backtest engine | T1; F5; research.md | The operator starts backtesting now; nothing covers signal to fee | Build from own parts per 3A. Order: reproduce the 80 real trips; then the opening-drive family; then macd_rsi; then signal_desk; long_term last | tier O and tier W, kept apart | all section 5 rules | controlled_replay (INVALID), option_book_replay, intraday_exit_replay | L | a replay can invent edge if one rule is skipped | DO |
| I4-12 | controlled_replay has never produced a valid verdict | T1; F5 | The largest harness has zero use | Finish V4, V7 and one recorded session, or retire it and move its fill oracle into I4-11 | one recorded session | point-in-time; replay is pure | DESIGN-controlled-replay | M | sunk cost | STUDY |
| I4-13 | No as-of state for replays (lessons, config, fire log) | T1; F4 j; grep | A replay of the drive gate leaks the future | Rebuild `path_performance` as of t with `lessons_asof`. Log every settings change with a time | lessons; settings history | point-in-time | `lessons_asof` has tests only | M | none | DO (inside I4-11) |
| I4-14 | Per-lot price trace is stored and unread | T1; F6; position_price_snapshot 2,319 rows | MAE/MFE data exists; research.md says it does not | Compute MAE and MFE per lot offline. Use them for paired exit replays only. Do not tune exits at 12 lots | trace table | tests keep the trace out of trading | wk-dynamic-exit-replay: no design made money; LEDGER T03 | S | low | STUDY |
| I4-15 | Closed-market L0 stamps long_term lessons impaired | T1; F4 k | 10 of 12 lessons excluded | Separate "market closed" from "system degraded" in the impaired stamp. Keep outages excluded | capability_event | degraded periods excluded (kept) | loop.py:400-450 | S | must not hide real outages | DO |
| I4-16 | VRP shadow arm writes invalid rows | T1; F4 n; vrp_shadow_structure | Zero valid observations; weekend rows | Call the existing safety predicate before opening. Quarantine rows from 9 to 15 Nov | none | point-in-time; tiers apart | LEDGER T09b, R3: condor credence 12% | S | low | DO |
| I4-17 | Hold-horizon readings have no writer | T1; F1; signal_reading_hold 0 rows | The fastest route to 30 independent observations is empty. macd_cross 60.9% [50.7, 70.2] at 5 minutes is not tradable evidence | Wire the existing `record_reading_hold`. Grade at the real hold against the break-even. Use refute-only, as designed | spot; hold horizons | nothing adapts below 30; refute only | learned_rate (display), reading_prior (dead), DESIGN-learning-speedup | M | low | DO |
| I4-18 | Research replays have no scheduler and no output on this host | T1; F1; find in ~/.trading-bot | Built tools give no evidence | Run `research_daily.py` from launchd after 16:05 on trading days | none | replay is pure; refuses in session (already) | research_daily.py | S | CPU at nice 19 | DO |
| I4-19 | LLM sidecar is unsupervised and has nothing to review | T1; F1 | Zero proposals, one daily review, 5 Jev calls | Add no more LLM layers. If the layers stay, add a launchd job. Send reviews only to real proposals | none | model boundary (kept) | COUNCIL-9NOV; LEDGER T10 | S | low | SKIP expansion; STUDY supervision |
| I4-20 | Drive gate rests on constants: break-even 0.70, base rate 0.50 | T1+T3; F4 h; evidence.py docstring | The one live adaptive gate uses two fixed numbers | Compute the break-even from the drive's own win and loss size each night. Log the inputs | ledger fills | evidence.py rule; unknown is None | break-even note in evidence.py | S | could flip the lockout either way | STUDY |
| I4-21 | Lab and shadow entries fill at the signal's own snapshot | T4; F4 o | Zero latency is optimistic | Add a one-cycle-delay twin of each shadow entry for 30 sessions and compare | recorded book | fill on the next bar | LEDGER T06 ($1.70 venue flatter) | S | low | STUDY |
| I4-22 | OPRA tier stops 9 Oct; recorded book is thin from 10 Nov | T3; LEDGER N1 prices ($0.06-0.28 a session) | Tier O could fill the November hole and cross-check tier W | Operator decides a purchase for 12 Oct-13 Nov (24 sessions) under the $100 guard ($32.03 spent) | OPRA cbbo-1m and definitions | spend guard; tiers apart | LEDGER N1, M4 purchases | S | small money | STUDY |
| I4-23 | Adaptive gates for macd_rsi, signal_desk, long_term | T1; F2 | Each has 1-2 independent windows | Do nothing until 30 | none | nothing adapts below 30 | earned_confidence keeps the prior below the floor | none | none | SKIP |

## 4 Already done or already refuted

| Idea | Result | Source |
|---|---|---|
| Learn MACD/RSI thresholds (median of winners, walk-forward, per stock) | Already tested. 1,152 settings; out of sample +16.3 bp [-17.2, +57.3], p 0.186; reality check p 0.52; 0 survivors on SPY and QQQ. The tuner is a weaker form of this | LEDGER M1, M3, M4 |
| Regime or context filters for MACD/RSI | Already tested. 0 of 10 and 0 of 8 survive | LEDGER M5, M6 |
| Hindsight "learn the lows" | Already tested. 24.6% of true lows show RSI <= 30; 79.8% of rule signals saw a lower low later | LEDGER H1 |
| Next-hour sign by ML, HAR volatility, earnings size | Already tested. A cost-covering edge is excluded. The volatility forecast beats a baseline but not the implied-minus-realised gap | LEDGER W3 |
| Exit rules, structures, passive fills, flow signals | Already tested; all negative or undetectable | LEDGER T02-T06 |
| Language model as decider | Already tested. No value shown | LEDGER T10 |
| Independent windows in `calibrate`, venue tiers, ledger net, impairment stamp, `lessons.json` durability, `Calibration.load` gap | Done and guarded | calibration.py, loop.py |
| Trial registry plus Sidak and deflated Sharpe in Lab readiness | Done for the Lab only | readiness.py, trials.py |
| Lab never loosens fills, fees, R6, the floor | Done and tested | lab_gates.py NEVER_LOOSENED |
| Propose-never-apply tuner, import-closure tests, long_term kept out of auto-apply | Done and tested | parameter_tuner.py, shadow_auto_promotion.py |
| Council with 5 questions, paid panel, daily review | Built. Never produced output beyond one day | CLAUDE.md section 3; F1 |
| Outside quant libraries (qlib, FinRL, vectorbt, ML4T, quantstats) | Skip as dependencies. Borrow CSCV/PBO, false-discovery control, the MAE/MFE method, extra risk metrics | research.md, 14 Nov |

## 5 NOT VERIFIED

- The running bot (started 14 Nov 16:02:22) may run older code than the working tree (files stamped 23:51-23:54). Counts from the DB and the log are real; statements about tuner signal_desk keys and the LLM console describe code that is not yet live.
- Whether setting `opening_drive_earn_back_override` true while `opening_drive_mode` is shadow would restore `opening_drive`-tagged shadow rows. I read the gate; I did not trace the shadow staging with the override on.
- Exact reconciliation of the earn-back log line (win rate 21.5%, average -$17.68) with my census (119 allowed graded rows, 27 wins, average -$17.18). Same order; the snapshot also removes degraded windows.
- The cause of the November Webull read timeouts (vendor, host, or the request pattern). The log shows effect only.
- That `Engine.marks()` is the mid in every candidate resolution. `get_marks` says "current mid" (app.py:10309) and the context passes `self.engine.marks()`; I did not trace each branch.
- Whether the 10 impaired long_term lessons are impaired by closure (L0) or by in-session L2. I proved the closure mechanism from code; I did not split by lot.
- Where the SPY and QQQ tapes bought for about $2.48 are stored. No cache file matches their 18 fingerprints.
- Whether the 30 historical OPRA sessions were chosen by a rule.
- Whether a settings-history table exists. I found none in schema.sql by name; not a full search.
- That no NYSE holiday falls on 16 Sep-13 Nov 2026 (used for the "43 weekdays" count). Not checked against the exchange calendar in the repo.
- Contents of llm_daily_review_paid.sqlite3 and llm_council_quota.sqlite3 (not opened).
- No test was run. Test names are cited from file names and docstrings, and from reading test files only where stated.
- Method sources for multiple testing (Bailey and others on deflated Sharpe and MinBTL; CSCV/PBO; alpha spending for repeated looks). I did not fetch a primary document: ams.org's robots file reserves AI use, and the FDA adaptive-design PDF came back unreadable. Method recommendations are therefore T3 (repo docs that cite them) or T4 (my arithmetic).
- Not looked at, outside my topic: news, GEX and chain-summary quality; web security; the dashboard write routes beyond noting them.

## 6 Sources

Repository (absolute prefix `/Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git/`, quote the path):
- CLAUDE.md sections 2, 3, 5, 7, 8. docs/audit/research/LEDGER-what-has-been-tried.md. docs/TEJAS-REVIEW.md. docs/research/research.md.
- src/tbot/app.py: 1610, 1783-1960, 2697-2760, 2833-2940, 3978-4090, 4191-4410, 6231-6560, 10309, 11430-11470.
- src/tbot/learning/: calibration.py (83-87, 446-513, 742-1095), evidence.py, earned.py, reflection.py, loop.py (157-450, 1862-2110), tier_promotion.py (100-464), parameter_tuner.py (196-902), parameter_candidates.py (1-372), shadow.py (1110-1390), precedent.py, model_proposed_nudges.py, long_term_proposal_resolution.py.
- src/tbot/shadow_learning/: learning/shadow_auto_promotion.py, learning/drive_earn_back.py, research/lab.py (1814-2130, 2242-2300), research/lab_gates.py, research/vrp_shadow.py (376-445).
- src/tbot/research/: trials.py, readiness.py, metrics.py, strategy.py, backtest.py, option_backtest.py, option_book_replay.py, intraday_exit_replay.py, replay_tier.py, entry_track.py, cost_alternatives.py, event_study.py, research_daily.py, kronos_replay.py, opra_cache.py. research/controlled_replay/*. scripts/*replay*.py, nightly_learning.py, research_daily.py.
- src/tbot/llm/shadow.py (1166-1330). src/tbot/web/api.py (8231-8300). src/tbot/storage/schema.sql (383-395, 961-988). scripts/dead_symbols_baseline.txt (378-394).
- Import graph: own AST scan of src/ and scripts/ (read-only), 43 modules checked.

Runtime data (read-only), prefix `/Users/tejaraognadra/.trading-bot/`:
- tbot.sqlite3 (`mode=ro`): row counts of 58 tables; shadow_prediction, long_term_prediction, signal_reading, strategy_parameter_proposal, trade_postmortem, fill, decision, exit_shadow, vrp_shadow_structure, databento_spend, account_snapshot.
- lessons.json (83 lessons), calibration.json, trials.json (86), lab_events.jsonl (57,473 lines), config_cache.json, parameter_tuner_nightly.json, shadow_auto_promotion_nightly.json, drive_earn_back_nightly.json, council_nightly.json, daily_review_nightly.json, llm_board.json, llm_trade_board.json, llm_daily_review_board.json, llm.sqlite3.
- parquet/option_book (44 partitions), bars/ (listing), databento_cache (listing; TSLA tape read as CSV).
- Repo logs/tbot.err.log (greps for "refusing the cycle", "parameter-tuner nightly pass", "drive-earn-back", "shadow-auto-promote", boot lines).
- Own arithmetic, run with `python3 -I` on read-only inputs: independent-window sweeps, Wilson bounds at k = 1, 4, 8, exact binomial bands, the 32-sequence enumeration of `eliminate` at n=5, Lab per-book t statistics.
