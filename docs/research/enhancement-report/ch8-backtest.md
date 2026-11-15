# Chapter 8 Backtesting

Date: 15 Nov 2026. Report only. No code, setting or ledger row was changed. No profit is promised.
Tags: [V] verified (source report and section, file:line, or query). [NV] not verified. [V ch8] I checked it myself, read-only. Tiers: T1 our data, T2 primary source, T3 secondary, T4 reasoning. Status: SURVIVED, CHANGED, NEW, DROPPED.
Rules: s1 to s8 are CLAUDE.md sections 1 to 8 (s1 time, s2 data honesty, s3 model boundary, s4 risk and money, s5 learning integrity, s6 resilience, s7 interface, s8 honesty). WP is Working practice. Codes I, X, R are stage 1 and 2 reports. C1 to C6 are challenge reports (C2-nn is claim nn of C2).

## 1 Answer first

1. The operator wrote "in our application, I'll be doing backtesting". Today the app has many replay files (section 2.1). None runs one strategy from signal to fee. `Backtester.run` has no caller outside its test. `controlled_replay` cannot give a valid verdict, because its gating checks V4 and V7 are not run [V I4 F5; C3 2B; script docstring]. Section 4A gives the build plan from our own parts.
2. Data limits decide what a result can mean: 13 dense real-time sessions; 30, 81, 71 and 32 in-session snapshots on 10-13 Nov; no 20-21 Oct book; no stress day; no way to replay a multi-week hold from held data. A first result is a description, not a finding [V C2, C6].
3. Fix our numbers before any backtest result is quoted. The same record reads Sharpe 0.085 or 3.18 by unit choice. The same 79 trips read 13.7% or 60.3% drawdown by an unstated $ base (BT-5, BT-6).
4. Count before sweeping. The trial registry holds N=86 for the Lab only and needs `record_many` and a family key first (BT-8). The W3 and M3 harness code is not gone: it sits in two transcripts, and a cleanup may prune them (BT-10).
5. Import no outside repo. Re-derive about 8 metric functions. Keep only ideas (section 3.4). Run backtests as scripts that write files, not from the dashboard (BT-21).

## 2 How it works today

### 2.1 Inventory of every backtest and replay tool [V I4 F5 unless marked]

| Tool and file | What it does | What it cannot do | Guard tests | Caller |
|---|---|---|---|---|
| `Backtester`, `src/tbot/research/backtest.py` | Snapshot-driven, one option leg. Fills on the next snapshot. Fees, expiry, `LookAheadError`. Refuses mixed sources. Reads snapshots the caller gives | No ladder, no R-rules, no spread | `tests/test_backtest.py` | None outside the test (docstring) [V ch8] |
| `option_backtest.py`, `scripts/run_option_backtest.py` | Daily bars, Black-Scholes prices, 10-year sweep, tier M | No intraday exit, no real spread | `test_option_backtest.py`, `test_run_option_backtest_script.py` | Script by hand |
| `intraday_exit_replay.py`, `scripts/replay_exit_edge.py` | Imports live `should_exit`. OPRA cbbo-1m cache plus definition files. Ask in, bid out, next-minute fill. 14 of 18 rules (docstring) | No bot entries (neutral, cheapest friction first). No 15-minute stale book. Four rules diverge (`DIVERGENCES`) | `test_intraday_exit_replay.py`, `test_opra_cache.py` | Script by hand |
| `option_book_replay.py` and its `scripts/replay_*` exit scripts | Same ladder on the bot's own recorded book and ledger fills. Quote clock `ingest_ts - data_age_s` (line 492) | Only entries the account took. 43 of 80 trips have a book row at both fills (C6 1.1) | `test_option_book_replay.py`, `test_lot_clock_replay.py` | Scripts by hand |
| `entry_track.py` and `scripts/replay_entry_arms.py`, `replay_open_clocks.py` | `opening_drive` entry timing; 60-minute premium path per fill | Other strategies. No output file on the host | `test_replay_entry_arms.py`, `test_entry_track.py` | Scripts by hand |
| `replay_tier.py` | Registered hypotheses on underlying minute bars (CSV directory). sha256 registry, Holm over K, hold-out, one window a session. INSUFFICIENT below 30 windows over 15 sessions. Refuses in market hours | Prices no option. Registry log has "no chain, no signature, no lock" (docstring) [V ch8] | `tests/research/test_replay_tier.py` | Operator, by hand |
| `event_study.py`, `cost_alternatives.py`, `kronos_replay.py` | Event windows; paired spread shadow; forecast windows | Read by no decision. Kronos is off | `test_event_study.py`, `test_cost_alternatives.py` | By hand |
| `research/controlled_replay/` (repo root, outside `src/tbot`), `scripts/controlled_replay.py` | Whole-bot A/B across two code versions. Fill oracle | Verdict INVALID until V4 and V7 are run. "No recorded dataset to perform" the run (script docstring) | `tests/controlled_replay/` | By hand |
| `research_daily.py`, `scripts/macd_rsi_replay.py` | Three scripts at nice 19; MACD/RSI signal replay | Nothing schedules `research_daily`. No `research_daily` or `nightly` output exists on the host (C3 2B) | `test_research_daily.py` | Nobody |

Statistics layer: `compute_metrics` (`metrics.py:132`), `TrialRegistry` and deflated Sharpe (`trials.py`), `assess_readiness`, `eliminate`, `independent_rows` (`learning/shadow.py:1341`). The Lab (27 books in the registry, 29 in the journal) is a forward simulator, not a backtest [C6 G6].

### 2.2 Conventions the replay tools share, each paid for by a mistake [V file docstrings]

- Ask in, bid out (`test_the_replay_charged_less_than_the_venue_did_on_a_sell`). Decide on one observation, fill on the next (`test_a_replayed_order_filled_on_the_bar_that_decided_it`). Charge fees (`test_the_replay_charged_no_fees`).
- Place a quote when it was true, not when it was captured. A first draft sold into a $1.48 bid while the market was $0.76: +$37.00 against +$51.00. Median error is $0.02 by `data_age_s` and $0.39 by capture time, on 22 real fills (`option_book_replay.py` docstring).
- Import the live function; never re-implement it ("two-copies defect"). Pair round trips with one function (`test_two_lots_of_one_contract_are_two_round_trips`).
- Two shadow resolvers break these rules: `resolve_due` (`learning/shadow.py:1110-1224`) holds to the horizon with no ladder and no fees [C3 C07]; `_candidate_exit_verdict` (`parameter_candidates.py:267-300`) prices at the mid with no fees [C3 C08]. See BT-4.

## 3 What the evidence says

### 3.1 Already tested (do not repeat) [V LEDGER; numbers as I4, X3, X4 quote them]

| Row | Result |
|---|---|
| T01 | 11 pre-registered signals, 1,173 sessions: 0 survive, every adjusted p 1.000. Final tape year never opened. The tape cannot resolve 5-15 bp |
| T02, T03, T06 | A random-time buyer loses $4.58 a trade (CI -6.56 to -2.86); the bot's real-time trips lose $19.85; skill undetectable, not excluded. All 13 exit rules replayed on the same entries are negative. The record loses at the mid, $19.18 a trip (26 trips); the paper venue flatters about $1.70 a trip |
| M1, M3-M6 | MACD/RSI: 1,152 walk-forward settings, out-of-sample +16.3 bp [-17.2, +57.3], p 0.186, PBO 0.10, reality-check p 0.52 (I4 4; C3 C71). 0 survivors on SPY and QQQ. Regime filters: 0 of 10 and 0 of 8 |
| T09b canary | A zero-centred bootstrap false-passes 7.7% to 46% (`LEDGER:104`). Use a sign-flip or studentised test |
| Needed | About 110 sessions for a +$4 a trade edge (`LEDGER:48`). Detectable edge 2.8 sd/sqrt(n): $18.4 at sd $36, n=30; $48.1 at sd $94; $79.2 at sd $155 (C3 C67) |

### 3.2 Our own record, corrected [V C6, C3]

- 163 fills (158 Webull, 5 simulator). 80 trips = 79 Webull + 1 simulator. Net +$1,149.80 (79) or +$1,084.72 (80). 24 sessions with a close (23 Webull), 14 Sep to 12 Nov. Status: 43 complete, 5 partial, 32 unavailable (C6 1.1).
- `opening_drive`: 62 Webull trips, -$693.12. The "35 independent windows" pool two tiers: 14 delayed plus 21 real-time. Each is below 30. t = -1.91 on 35 windows, -2.08 on the 21 real-time windows (C6 C3, C4, M7).
- `long_term`: 12 trips on 7 sessions, 9 windows, +$1,608.37, 4-12 Nov, on one fall and one rebound of TSLA (405 to 349 to 395): no proof of edge (C3 C66).
- Lab: 547 closes, net -$15,265.66 (not -$15,265.40), 19 distinct streams. Best book `K0946_call`: n=19, t 0.97; shrinks to -$17 to -$21 (C3 C17, C62, C63).
- Fees: $9.20 on 79 trips ($4.81 modelled to 1 Oct, $4.39 venue-recorded from 5 Oct; C6 E2). Mean entry spread: $2.76 a contract for `opening_drive`, $18.33 for `long_term` (C6 M4).
- Fills: `opening_drive` 36 of 47 real-time entry orders filled; `long_term` 12 of 18; 60 of 139 Webull exit orders not filled; sells print at or above the limit (median +$4.50 on stops, n=10). 18-29 Sep: 15 exit orders of 2 or 3 contracts booked 1 contract per fill (C6 A8, D8, A7).

### 3.3 Metrics honesty [V C3 C56-C61; C5 C60; C6 F2-F6]

| Choice | Sharpe | Note |
|---|---|---|
| A. Ours: per trip, population sd, x sqrt(252), 80 trips (`metrics.py:180-181`) | 2.230 | B. 79 Webull 2.389. C. ddof 1: 2.374 |
| D. Per session, 23 days, annualised | 3.184 | Mean $49.99, sd $249.25 (not $45, $245). Per session 0.201, SE 0.179, PSR(0) 0.868, skew 1.81, kurtosis 7.94 |
| G. Return on prior equity plus deposit, 35 days | 0.085 | Growth 0.839 over 20 trade days |
| H. Daily equity change, deposits removed | 0.52 | Growth 0.964 (-3.6%), 35-37 sessions. R5 said 0.55 and -2.9% |

The spread is 0.085 to 3.18. The sign flips with the sample: `opening_drive` 63 trips gives -6.87, all 80 trips +2.23 (C5 N2). Only `strategy._risk_adjusted` reads `.sharpe` (`strategy.py:215-216`): the defect is latent and rank-neutral. "Base" is two things: paid-in capital ($1,000 to $2,000) and equity ($479.75 on 13 Oct, $3,149.80 on 12 Nov) (C6 F2).

`compute_metrics` defaults `starting_equity=2000.0` (`metrics.py:136`). The same 79 trips (max drawdown $708.48) read 32.6%, 60.3% and 13.7% at $2,000, $1,000 and $5,000. `eliminate` rejects above 35% (`strategy.py:156,173`). Callers on the default: `parameter_tuner.py:782`, `shadow_auto_promotion.py:344`, `parameter_candidates.py:251`. No live verdict is shown to change (C5 C60).

### 3.4 Outside repos [V C5; none enters `pyproject.toml` or `uv.lock`]

| Repo | Verdict | Corrected facts | Keep only |
|---|---|---|---|
| qlib | SKIP | Long only (`exchange.py:900-909`). No multiplier or expiry. Fee `max(trade_val x ratio, min_cost)`: wrong shape. IC is per date across names: NaN for one name. `RollingGen` default `trunc_days=None`: no purge. Day scaler 238, not 252 | As-of read; label equals fill; required purge |
| FinRL | SKIP | Pandas envs fill on the decision bar's close. Ensemble raises `KeyError` at HEAD (since the 22 Sep merge). `argmax` can pick a NaN Sharpe. `ffill().bfill()` looks ahead. TSLA turbulence: 32 flags, lift 2.03 | Selection lesson (R2-3, R2-4) |
| vectorbt | SKIP | Same-bar close fill, fees 0, all-cash fractional size, stop fill with no cost, 365-day year. No multiplier, expiry or per-contract fee. MAE/MFE and purged CV are PRO only. Commons Clause: copy no source | Sweep protocol; order log with reason codes |
| ML4T | SKIP as dependency | Python 3.14 only. DSR equals ours (0.4572; library form 0.4082). Noise PBO: mean 0.50, sd 0.20, band 0.18-0.84. `excursion.py:258-259` off-by-one; `compute_pbo` has no NaN check | Leak-channel test list; PBO as a report |
| quantstats | SKIP | Wrong or misleading in five places: ulcer divides by n-1 (ratio 1.0541); `risk_of_ruin` is off by 29 to 46 orders of magnitude on R5's three tests; smart Sharpe drops the autocorrelation sign; permutation Monte Carlo understates uncertainty 5 to 6 times; Sortino reads 2.6 times Sharpe on our skewed record. 25 open PRs, about 13 change a number (C53) | Nothing: re-derive about 8 functions (BT-7) |

### 3.5 Data limits, corrected census [V C2, C4, C6 unless marked]

| Item | Corrected value |
|---|---|
| Option book | 44 folders = 40 weekdays + 4 weekend folders (19, 20, 26, 27 Sep). Missing weekdays: 23 Sep, 20 Oct, 21 Oct. 6,368,857 rows on 15 Nov (6,368,571 at stage 1): the 13 Nov folder grows on weekends |
| Source tiers | D delayed 15-minute quotes, 16-28 Sep (overlaps W on 25 and 28 Sep); W Webull real time from 28 Sep (33 folders with data); O OPRA; T tape; M modelled |
| Density, W, 35 weekdays | 6,462 of 13,650 in-session snapshots (47.3%). 13 sessions at 300 or more (11 at 90% or more); 6 at 50-90%; 6 at 10-50%; 12 under 10%. Only 30 Sep has 390. The "15 dense days" figure pools two delayed days (C2-07) |
| Last four sessions | In-session 30, 81, 71, 32 (all-hours 39, 90, 87, 44) |
| Why thin | Of 7,188 lost snapshot-minutes, 65.8% fell on 13 October days when the bot was absent, asleep or halted (29 `host_gap` rows, 42.2 in-session hours, one gap of 65.4 h); 31.9% were chain refusals on 2-13 Nov; 2.3% other |
| 21 Oct hole | No 20 or 21 Oct book. Loop down 19 Oct 19:36 ET to 22 Oct 13:00 ET (battery at 1%; ledger `host_gap`). 22 Oct has 69 in-session snapshots (13:02-14:15). The 8-K (Items 2.02, 9.01) was accepted 21 Oct 16:41 ET. Bars for 20-22 Oct are a 22 Oct backfill |
| Bars | TSLA: 34 sessions of 390 bars (29 Sep-13 Nov). SPY and QQQ: 23 full sessions. No SPY or QQQ tape on disk: bought ($2.48, 18 requests), all 18 cache files missing (C4 C42) |
| OPRA O | 49 settled cbbo-1m request rows (18 in 2026) = 34 unique 2026 sessions (24 Aug-9 Oct) + 30 distinct historic sessions (7 Sep 2018-5 Aug 2024) [V ch8; C2-18, M12]. No data after 9 Oct. Spend $33.00 by the guard's formula ($32.03 is a column sum; no bill is recorded). Headroom $67.00 of $100 |
| Multi-week holds | Cannot be replayed from held data: 44 folders (40 weekdays, 4 weekend), 31 sessions with in-session Webull snapshots, mostly thin; `long_term` buys 14-90 DTE and may hold up to 45 days (real lots lasted 0.1 to 69.4 hours, review R-05); its shadow rows are graded at 1 h (I1-4; X5-4 quoting `long-term-data-availability.md`, not re-read). Needs history (BT-16) or forward marks. Tape: 4.1. Settings history: none (C2-41) |

## 4 Gaps and enhancement points

### 4A Exact specification of an end-to-end strategy backtest on our data

| Stage | Rule | Source or guard | Missing today |
|---|---|---|---|
| 1 Clock | Decide at a bar's close. Fill on the first observation after it. Place a quote at `ingest_ts - data_age_s`, never `snapshot_ts` | `option_book_replay.py:492`; `backtest.py:159-165`; `test_a_recorded_quote_is_placed_when_it_was_true_not_when_it_was_captured` | One shared reader (two near-copies: `flip_shadow.py:340-418`, `entry_arms.py:1745-1772`) (BT-2) |
| 2 Inputs | Tiers W (median `data_age_s` 5-6 s), D, O, T, M (3.5), never pooled. Read through `load_option_book`, never parquet footers. Bars: closed `final` bars with `first_seen` | `metrics.py:149-150` (weakest tier wins); C2-14 | A guard on the 13 Nov weekend rewrite (BT-14) |
| 3 State at t | Capability level (1,387 `capability_event` rows), loss-day halts, daily fire log (R16, R20), 15-minute re-buy cool-off, config in force, `path_performance` as of t, R17 calendar as of t | `lessons_asof` (`reflection.py:331`) | Settings history; a caller for `lessons_asof` (BT-2) |
| 4 Signal | Pure proposers, data up to t only: `read_drive`, `evaluate_bars`, `propose_signal_desk` [V I4 3A; not re-read by C3] | `macd_rsi_replay.py` | Harness for `signal_desk`, `long_term`, news path |
| 5 Contract pick | Hard limits first (affordable, size, premium floor, spread cap, tenor), then rank. Budget, held, cooled | WP "rank only what you can buy"; `cost_alternatives.py` calls the live pick | Volatility surface for the RICH-expiry skip |
| 6 Gates | `tbot.risk.cost_gate` (multiple 4; target max($12, 4% of price paid); $3.00 friction ceiling at the $12 tier) before ranking, then every R-rule on an account recomputed per candidate | `intraday_exit_replay.py` docstring: 14 of 18 rules | The live file defines 21 rule functions [V ch8 grep]: R19-R21 coverage [NV]; 4 divergences |
| 7 Fill | Ask in, bid out, limit orders only, rounded the way that fills. Cap at displayed size; unknown size is None plus a stated assumption. Fees both legs (`round_trip_fees`: buy side $0.0575 = OCC 0.025 + ORF 0.0125 + venue 0.02). Report orders and fills apart; a non-fill is a counted skip with a reason | `fees.py:82,175-181` (C5 C16); fill rates in 3.2 | One shared fill oracle (`controlled_replay/fill_oracle.py` exists). Venue-fill tier apart (T06) |
| 8 Exit | One copy of the ladder: `ExitLadder.observe` plus `should_exit`. `long_term` uses `long_term_exits.decide` (+15% target, -20% stop, 45-day ceiling, 3-day event flatten). `long_term` sells only on a printed bid at most 30 s old; entries accept 300 s (R9); the shared ladder acts on any quote (a September STOP decided -60% and filled at -14% on a delayed book) | `intraday_exit_replay.py:507,558`; C1 M2, M5 | Both freshness rules in the replay |
| 9 Statistics | One window = one trade, entry fill to exit fill. Keep a window only if it starts at or after the end of the last kept one (sort by end, start; `shadow.py:1341`). Floor 30 windows over 15 sessions. Show sessions and the design effect (Lab books 2.17, or 2.61 corrected; thinned sets 0.67-0.99). A once-a-day strategy gives one window a session | `replay_tier.py`; C3 C09-C13 | Program-level N (BT-9); sign-flip or studentised test |
| 10 Hold-out | Only forward data after 16 Sep 2026 is clean. The tape's last year is sealed or "not clean" (LEDGER T01, M3, M5) | LEDGER | A written hold-out ledger (BT-8) |
| 11 Validation | Reproduce real trips first (BT-3) | `controlled_replay` V1-V9 | V4, V7, one recorded session |

Missing to build it: a harness for three strategies; as-of state; a volatility surface; R19-R21 and four rule divergences; one fill oracle; a program-level trial count; a calibrated test; V4 and V7.

### 4B Gap table

Every "Gate" means: the output is a description and never feeds a setting or promotion.

| ID | Source IDs | What | Challenge status | Tier and n | Why it matters | How to close (no code) | Rules | Prior work | Effort | Risk | Verdict | Gate before it may act |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BT-1 | I4-11, R4-7, R1-2, R4-5, R4-8, R3-10, I4-5, I4-6, I4-9, X4-5 (window rule only) | End-to-end replay engine, phased (4A) | SURVIVED (C3 2B) | T1: 43 complete trips; 13 dense W sessions | The operator starts backtesting. One skipped rule invents edge | New package with an import wall like `replay_tier` (nothing that can place an order). Drive the ladder, `select_contract`, `evaluate`, `round_trip_fees`, one observation at a time. Closed list of order status and reason codes. Guards: `test_a_label_never_starts_on_the_signal_observation`, `test_every_unfilled_order_has_a_reason_from_the_closed_list`. Rollback: delete the package | s1, s2, s4, s5, s6 | `option_book_replay`, `intraday_exit_replay`, `Backtester` | L | A copied rule can drift | DO, phased | Passes BT-3 first. "Description" until 30 windows over 15 sessions, calibrated test, N counted |
| BT-2 | I1-3, I4-13, R1-1, I1-16, R3-10 | As-of state: append-only settings-change log, daily config hash, nullable `config_hash` on new decisions, one bar reader, versioned calendar, a caller for `lessons_asof` | SURVIVED (C2-41, C3 2B) | T1: 0 history tables; `bot_config` has one row per key | A replay of the drive gate leaks today's settings and lessons | Local log file; `asof_read(rows, known_at, t)`; unknown stays None (qlib invents +45/+90 days). Guards: `test_a_replay_reads_settings_as_of_the_decision_time`, `test_an_unknown_known_at_is_none_not_a_guessed_date`. Keep old readers until output is byte-equal. Rollback: stop writing the log | s1, s2, s5, s6 | `lessons_asof`, `BookQuote.effective_at` | S log, M reader | Write path touches decision rows | DO | Until built, label each replay "config assumed from the boot line" |
| BT-3 | I4-12, R4-6, I1-8 | Prove the replay reproduces reality on the 43 complete real trips. Decide `controlled_replay`: finish V4, V7 and one session, or retire it and move `fill_oracle.py` into BT-1 | CHANGED: set is 43, not 80 (C6 1.1) | T1: 35 `opening_drive`, 7 `long_term`, 1 `macd_rsi` | The harness verdict is INVALID today | Compare each entry to the ask and each exit to the bid at `effective_at`; log each mismatch; one independent numpy check on one frozen hypothesis. Guard: `test_a_replay_that_cannot_reproduce_a_real_fill_is_called_invalid`. Read-only: no rollback needed | s2, s4, s5 | `alignment_check` (22 fills); LEDGER R3, M3 | M | Sunk cost | DO (reproduce); STUDY (fate of `controlled_replay`) | No BT-1 result is quoted before this passes |
| BT-4 | I4-1, I4-2, I4-21, I1-19, I2-1 | One pessimistic resolver for shadow rows, candidate tests, Lab and replays: ladder, printed bid, full fees, gross/fees/net columns, start-order thinning, `window_key`, one-cycle-delay twin of each entry, `long_term` rows graded by its own exit | CHANGED: fee gap is $0.12 a trip (DOC); policy and mid pricing matter; +$2 of mid-for-bid doubles the n=30 false KEEP, 5.6% to 10.2% (C3 C07, C08). NEW: thinning by outcome time biases candidate samples up (C3 M1, [SIM] +$1.94 to +$8.97 against +$0.1) | T1: 1,243 shadow rows; 0 candidate rows; 699 `long_term` rows graded at 1 h | The gates that may write a live setting read these figures | Route `resolve_due` and `_candidate_exit_verdict` to the BT-1 resolver; keep the old column as a labelled tier. Guards: `test_a_shadow_row_was_graded_by_a_hold_not_by_the_ladder`, `test_a_candidate_was_priced_at_the_mid`. Rollback: revert; the old column stays | s4, s5 | `ExitLadder`; LEDGER T03, T06 | M | Every shadow figure changes | DO, before the first candidate row exists | Gate logic belongs to Self-learning |
| BT-5 | R5-1, R5-2, R5-3, R5-7, R3-5, R1-7, X4-6 | Quote Sharpe in the right unit: per-session series with a named base; Sharpe per session, ddof 1, not annualised, with SE and PSR; None below 30 sessions; time-weighted return beside money change | CHANGED: numbers in 3.3; latent, not live (C3 C61) | T1: 23 sessions, 15 Sep-12 Nov | The same record reads 0.085 to 3.18 | `metrics.py:180-181`; new `session_series` from `trade_postmortem`, `account_snapshot` (last row at or before 16:00 ET), `capital_event`. A flat day is 0 only if the bot was healthy, else None. Guards: `test_a_sharpe_over_trips_was_annualised_as_if_one_trip_a_day`, `test_a_deposit_was_counted_as_a_return` | s2, s5, s8 | research.md note 6 | S-M | Changes verdict text | DO | Show n and dates |
| BT-6 | R5-12 | Remove the `starting_equity=2000.0` default | SURVIVED; STATISTICAL (C5 C60) | T1: 79 trips, 13.7% to 60.3% | `eliminate` passes or fails by the base | Required argument; each caller names its base. Guard: `test_a_drawdown_was_measured_against_a_stale_account_size`. Rollback: restore the default | s2 | `readiness.py` fixed the same bug | S | Changes verdicts at the margin | DO, ask the operator | Check `shadow_auto_promotion.py:344` first (5 trades of -$50 cannot pass 12.5%, T4) |
| BT-7 | R5-4, R5-5, R5-6, R5-14, X4-6, R5-10, R5-11 | Re-derive about 8 functions: session series, per-session Sharpe, ulcer (mean form), drawdown periods (with a first-session drawdown), historical CVaR (None below 100 sessions), time-weighted return, lag-1 autocorrelation with SE, session-block bootstrap-t. Pin each to a hand vector. Later: a nightly tearsheet file (tier-separated, inline SVG, fourth `research_daily` step) | CHANGED: "17 numeric PRs" is 17 data, date or index fixes (C5 C53); 177 lines is unproven (C5 C55) | T1/T2: Martin's page; the n=23 CVaR tail holds 1.15 points | Per-trade bootstrap CI is too narrow: trips cluster by session | New functions beside `compute_metrics`. Guards: `test_ulcer_index_divided_by_n_minus_one`, `test_a_tail_average_was_taken_over_one_session`. The dashboard only reads the file. Rollback: delete the functions | s2, s5, s7, s8 | `metrics.max_drawdown`; `research_daily_report.py` | M | Changes verdict text; the page is reachable by a public tunnel | DO (functions); STUDY (tearsheet, after BT-18) | Never show Sortino, smart Sharpe, ruin, Kelly, CAGR |
| BT-8 | R4-2, R4-4, R4-3 | Before any sweep: harden `TrialRegistry` (`record_many`, one atomic save, a family key, read-only roll-up). Write the sweep protocol (4.2), a hash chain for the registry log and a hold-out ledger | CHANGED: "hours" is 17-20 minutes; stale-writer erasure and N inflation stand (C3 C47, C48). `replay_tier.py` has no chain, no signature, no lock [V ch8] | T1: 47,019 B / 86 rows = 547 B a row; M3; T09b canary | A sweep raises the Lab's bar at next boot (`lab.py:2267-2270`, `3285`); a deleted line shrinks K | `trials.py:175-219`. Guards: `test_a_batch_of_8640_cells_is_one_write_not_8640`, `test_two_processes_cannot_erase_each_others_trials`, `test_a_deleted_registry_line_is_detected`. Old files must load. Rollback: revert | s5 | LEDGER W2, M3 | M | A wrong label changes Lab verdict text | DO, before any sweep above about 100 cells | Tests use sign-flip or studentised, never zero-centred bootstrap |
| BT-9 | I4-8, X4-4, R3-2, R3-3, R3-7 | One program-level trial ledger by family (K and effective K). PBO and BHY as labelled reports with a noise band | CHANGED: PBO and BH add little at our n (C5 G10); the 1,034 count is quoted, parts unverified (C3 C65) | T1: Lab PBO 0.167-0.377 (Sharpe), 0.333-0.484 (mean P&L), all inside the null band | Gates cover N=86, not the program | Family files (BT-8); BHY with c(m) (3.55 at 19, 3.73 at 23, 5.04 at 86); PBO with average ranks and NaN refusal. Guards: `test_pbo_of_pure_noise_lands_inside_its_own_band`, `test_no_gate_reads_pbo`. Rollback: delete the function | s5 | M3 (PBO 0.10, RC p 0.52) | S-M | Misreading | DO (ledger); STUDY (PBO, BHY, K_eff) | No gate reads PBO or K_eff. K never falls |
| BT-10 | R1-3, R4-3, C3 C51, C3 M6 | Restore the W3 and M3 harness; do not rebuild it. Copy the code out of two transcripts, re-run its tests and mutants, regenerate `grid.npz` and outputs from the tape, track the notes in git | CHANGED: "code is gone" REFUTED (C3 C51). NEW: transcripts may be pruned; retention [NV] | T1 [V ch8]: files of 1,885,439 B (16 Oct) and 1,555,271 B (19 Oct); `harlib.py` is named on 4 lines, `m3_lib.py` on 9. 0 of 305 research notes are tracked (`.gitignore:71`) | LEDGER W3 and M3 verdicts rest on code nobody can re-run | Copy `ptcommon.py`, `harlib.py`, `tdlib.py`, `mllib.py`, `mutcheck.py`, `test_pt.py`, `m3_lib.py` (649 lines), `tests_m3.py`, `main_run.py`, `canary.py`. Not on disk: `signal-scan/out/grid.npz` and all outputs (regenerate from the tape); later Edit changes may be lost [NV]. Guard: `test_the_restored_harness_reproduces_ledger_row_m3` | s5, s8 | W3, M3 notes | S copy, M restore | A copied bug gives false confidence; mutants guard it | DO (copy now) | No new sweep until it reproduces M3 (+16.3 bp, p 0.186) |
| BT-11 | X3-1, X3-5 to X3-9, X1-10 | Pre-registered tests PR-A to PR-F as C4 corrects them (4.3) | CHANGED (C4 PR table) | T1: n in 4.3 | The only queued backtest-like studies | Hash the text first; each adds 1 to K (bar z = 3.73 at K=523 [V ch8]). Offline: no rollback needed | s5 | W3, M6, T05, T08 | S to M | Nulls expected | DO PR-A; STUDY PR-B to PR-F | Candidate for a shadow arm at most |
| BT-12 | X4-9, I2-2 | Frozen-rule forward tests with a look budget on the recorded book (FEC-0, P1-P3); session is the unit; "calm regime only" label | SURVIVED; FEC-0 status unverified (C3) | T1: `K` books 9-21 sessions; `long_term` 9 windows in 6 days | The only route to a ready claim | Confirm FEC-0 build status; schedule looks. Offline: no rollback needed | s5 | LEDGER P1-P3 | M | Slow | DO (confirm status) | 30 windows over 15 sessions; one frozen rule |
| BT-13 | I4-14, R3-1, X3-14, I1-5, I3-5 | Offline MAE/MFE study on stored lot paths. Script outside `src/tbot` (a test bans readers of the table) | CHANGED: paths stored, no value computed, no reader allowed (C2-24) | T1: 2,319 rows, 14 lots, 11 disjoint windows; ages 870 / 154 / 702 / 593 rows by 15 s / 60 s / 300 s / over | Measures stop overshoot and regret; T03 closes tuning | Bid-based; quotes at most 60 s old; censored paths marked. Guard: `test_a_quote_older_than_60s_never_sets_an_extreme`. Rollback: delete the script | s2, s5 | wk-dynamic-exit-replay | M | Thin, stale paths | STUDY | "Insufficient" (11 windows) until 30 |
| BT-14 | X3-3, X1-4, X2-3, I1-1 | Per-session completeness report (Webull, in-session). Guard the 13 Nov rewrite: two `part-webull_chain-2026-11-13T21-00-03` files change on weekends; duplicates went 272 to 575 (3.8%); `recorded_at` moved | CHANGED: thin Nov is chain refusals, Oct is absence (3.5); latency doubled, 0.19 to 0.38-0.48 s, against a 10 s budget (C2-11) | T1: 6,462 of 13,650 in-session snapshots | Picks the sessions a replay may use | Per day: snapshots, cycles, refusals, host gaps. Find the weekend writer before any point-in-time read of 13 Nov (C6 rec 10). Rollback: delete the report | s2, s5 | cadence audit | S | None | DO | Strictly complete = 370+ minutes (9 dates) |
| BT-15 | X5-3, I1-2, I4-22 | Buy OPRA cbbo-1m and definitions: (a) 20-23 Oct, $1.162 estimate, $1.453 with the guard's 1.25; (b) 12 Oct-13 Nov (25 weekdays, 21 after (a)) to cross-check and fill the thin November book | SURVIVED (C2-32). The 8-K (Items 2.02, 9.01) was accepted 21 Oct 16:41 ET (C2-12). Cost of (b) is mine | T1/T4: mean session $0.28209; (b) 21 x ($0.2819 + $0.0084) = $6.10, $7.62 with the guard; filtered $0.06-0.28 a session | Only earnings case in the option era (n=1: descriptive). Tier O is the only complete November book | Free `get_cost` first, then approval. Tier O apart from W. Join by `raw_symbol` per day. Bought data stays; no rollback | s2, s8 | LEDGER N1, N2, M4 | S | Small money | DO (a) after approval; STUDY (b) | Descriptive and cross-check only |
| BT-16 | X5-4, I1-4 | Multi-week hold history: one cbbo-1m stamp per session plus definitions, 2013 on | CHANGED: cost $55 to $81 (single stamps $31.3, range $19.6-$52.9; entry windows $25.5-$51.0). A 10-minute quote rule may make it $53.6, reserve $67.0 = all guard room (C2-33). The per-day join is unbuilt | T1/T4: 388,000 B a slice; about 1.33 GB for 3,430 stamps [V ch8] | Month-long holds and a second regime cannot be judged without it. Real lots lasted 0.1 to 69.4 hours, so at today's rate forward data gives 30 windows in about 14 trading days, but all in one regime (review R-05) | Free quote at 10-minute-aligned times; disk plan first (C2-38); decide `databento_budget_usd`. One stamp a day tests a daily ladder only; bias unknown (T4). The `.direction` signal is unproven at this horizon. No rollback: bought data stays | s2, s8 | LEDGER N1 | M | Money; coarse stamps | STUDY | Operator approves the quote first |
| BT-17 | X1-9, X4-13, X3 F1, X5-6, X5-8, X5-9, X5-11 | Stress-day OPRA (2020-03, 2022, 2025-04) after X1-3 is frozen. Do not re-buy SPY and QQQ tapes. Other sources: ThetaData free EOD ($0), ORATS $199, Databento Standard $200.29, Webull expired-option bars (no bid or ask) | CHANGED: tapes are missing (C4 C42); `databento_spend` has 20 settled `ohlcv-1m` rows, 18 SPY/QQQ [V ch8; C4]. Prices verified; plan history, credit, Cboe terms not (C2-29, C2-30, C2-36) | T1/T3: 30 stress files held (X1-5); N1 price $0.06-0.28 a session | Held data has no stress episode | Freeze the rule first. LEDGER M4: 0 survivors on SPY and QQQ. Do only the $0 steps. No rollback needed | s2, s5, s8 | LEDGER M4, N1, N3 | S | Spend; terms | STUDY (stress, $0 sources); SKIP (re-buy tapes, paid plans) | "Calm regime only" label until stress data exist |
| BT-18 | I4-18 | Schedule `research_daily` after 16:05 on trading days (launchd, nice 19; it refuses in session) | SURVIVED (C3 2B) | T1: only `ai.wybe.tbot*.plist` exists | Built tools give no evidence | The operator runs the plist commands. Rollback: unload the job | s6, s7 | `test_research_daily.py` | S | CPU | DO | None |
| BT-19 | I1-10 | Back up the research record: nightly SQLite backup; copy parquet, bars, `lab_events.jsonl`, `held_watch`; track or copy `docs/audit/research`; weekly restore test | CHANGED stronger: no Time Machine destination; newest ledger copy 11 Nov (C2-19) | T1 | One disk holds all evidence and hashes | A second disk or private store. Rollback: stop the job | s6 | none | S-M | Wrong copy deleted | DO | None |
| BT-20 | I1-21, C3 M9, C3 C49, C3 C72, C5 RC1, RC4 | Correct text that misleads a backtest reader (list below) | SURVIVED | T1 | A reader acts on a false sentence | Dated edits; the operator's word for CLAUDE.md. Rollback: revert the text | s8 | none | S | None | DO | None |
| BT-21 | NEW (operator's words) | Decide where backtests run: scripts that write files; the dashboard shows results read-only | NEW | T4 | s7 is enforced by test; three POST routes added 14 Nov already bend it (C1 M4); research refuses in market hours | One result page like `research_daily_report`; no "run" button. Rollback: none needed | s7, WP | `test_no_control_exists_anywhere_on_the_page.py` | S | A button is a second path to trading | DO (decision) | Operator |

Text for BT-20: (1) `CLAUDE.md:796` says MAE/MFE "is not stored": say "paths stored, no value computed, no module may read them". (2) "The reflection log had no writer": the log is live in `lessons.json`; only the SQL table `reflection` is dead (C3 M9). (3) Noise bands 31, 22, 18 points: the 95% half-widths are 31.0, 21.9, 17.9; the exact 95% range of an observed rate is 60, 40, 33 points wide (C3 C72). (4) Deflated Sharpe is reported, not gated (`readiness.py:430-470`); the gate is the noise benchmark (C3 C49). (5) "W3 and M3 code is gone". (6) `intraday_exit_replay` says 14 of 18 rules; the live file has 21. (7) The 14 first-scan statements marked WRONG, MISLEADING or OVERSTATED (C5 2.6).

### 4.1 The tape tier (T) [V ch8 unless marked]

1,730,015 rows in two cache files; 2,019 regular sessions, 4 Sep 2018 to 16 Sep 2026; 2,014 have at least 300 bars; 4 rows hold an undefined price (all after hours, C4 M11). Prices are not split-adjusted: the close is $2,212.90 on 28 Aug 2020 and $498.33 on 31 Aug 2020 (5-for-1); $891.34 on 24 Aug 2022 and $296.12 on 25 Aug 2022 (3-for-1). The last regular bar starts at 15:59 ET. A 16:00 bar exists and is post-close (C4). The tape holds Nasdaq prints only: no quote, no size, partial volume. Volume ratios must be split-adjusted (BT-11 PR-E).

### 4.2 Sweep protocol (R4 3.9b, steps 0 to 10) and the registry hazards

Step 0: write the question, one metric and the hold-out cut before any data is read. 1: write the grid; K rises by the full grid at once. 2: the unit is the session; a cell below 30 windows over 15 sessions cannot win. 3: charge costs in every cell. 4: run on train sessions; keep the cells-by-sessions P&L matrix. 5: build at least 1,000 session-aware nulls (R4's choice, T4); the best real cell must beat the 95th percentile of the best null cells; test with a planted edge and a planted null. 6: PBO as a rank note; DSR with N = grid plus earlier cells. 7: open the hold-out once, for one frozen winner. 8: the best verdict is "candidate for a shadow arm". 9: any change is a new family; log a manifest. 10: state the minimum detectable edge first.

Hazards [V C3 C47, C46]: `record` ends with `save()`, which rewrites and fsyncs the whole file; `load` runs once; a stale writer erases others' rows (latent: only `app.py:11065` builds the live registry); the Lab passes one N to every book. The 86 rows are 56 lab (29 books), 24 `chart_rsi_macd`, 4 `iv_beta`, 2 `spread_table`. Sidak z: 3.43, 4.06, 4.53 at N = 86, 1,034, 8,640. Deflated Sharpe is reported, not gated.

### 4.3 PR-A to PR-F after C4's corrections

| Test | n today | Correction | Verdict |
|---|---|---|---|
| PR-A macd_cross audit | 71 live windows (72 with one unresolved) | Regrade equals the live grade by construction. Re-detect all crosses. Of 96 re-detected up-crosses, 31 have a live row (hit 77.4%) and 65 do not (41.5%); a clean re-detection gives up 50.0% (n=84), down 48.8% (n=82). Live rows pass a chain-quality gate of 0.60 (`confidence.py:384`); Fisher p about 0.03 | DO (K=1, audit) |
| PR-B overnight vs intraday | At most 32 pairs | No sd, so no MDE. Weekends apart | STUDY |
| PR-C HAR vs implied variance | 120 sessions needed | Fix the implied-variance snapshot at the prior day's 15:59. MDE: 2,072 sessions for $5, 518 for $10 at sd $33.19 | STUDY |
| PR-D earnings move | 14 option-era events; 32 on tape | Descriptive until 30 | STUDY |
| PR-E opening bar with volume | 279 of 1,997 qualify (14.0%); 268 after split adjustment | Measured sd 181 bp, not 150: MDE about 35 bp, not 29. Forward accrual about 43 weeks | STUDY, low |
| PR-F four option-implied predictors | 13 Webull-only dates (15 only if two delayed days are pooled) | Holm over 8: smallest detectable rank correlation about 0.60 | STUDY, free |

## 5 Do not do

| Item | Evidence |
|---|---|
| Adopt qlib, FinRL, vectorbt, ML4T or quantstats (R1-8, R2-8, R4-1, R3-11, R5-13); Sortino, smart Sharpe, risk of ruin, Kelly, CAGR, permutation Monte Carlo (R5-8, R5-9, R5-15) | Sections 3.3, 3.4 |
| FinRL turbulence gate or regime label (R2-1) | TSLA: 32 flags, each after a 7%+ move; lift 2.03 against controls 1.46-1.54 (controls not re-run by C5) (C5 C30) |
| Optuna or Bayesian search on the same 40 sessions (R2-7, X4-14) | Each try is a trial; noise exceeds setting differences |
| Walk-forward or CPCV on fitted models; open the sealed tape year (X4-14, X3-15) | Folds of 5-10 sessions re-cut the same 40 sessions. LEDGER T01 allows one frozen rule, once |
| N_eff as the floor (R3-6); null-variance noise benchmark (R3-12) | N_eff lifts 24 to 32.7 with no new data; effect under 1% |
| Partial fills from displayed size (R1-10); a multi-leg engine now (X2-5) | One lot is far below displayed size [NV]. Spread cost case refuted on two tiers |
| Repeat tested ideas: MACD/RSI threshold learning, next-hour ML, exit rules, LLM decider | LEDGER M1, M3-M6, W3 T-D, T03, T10 |
| Poll the Cboe delayed-quote JSON (I1-7); raise the Webull cap to fix the thin book (X5-1) | Auto-extraction notice (C2-37). Cap did not bind: 0 `rate limit spent` lines on 10-13 Nov (C2-28) |

## 6 Data to store or add for backtesting

| Field | Source | Cost | Terms | Storage a day |
|---|---|---|---|---|
| Settings-change log, daily config hash, `config_hash` on decisions | Our settings write path | None | n/a | Under 10 KB [T4] |
| Per-session completeness row; `window_key` and reason code per resolved shadow row | Existing tables, logs | None | n/a | Tiny |
| Split-factor table for the tape (5:1 on 31 Aug 2020; 3:1 on 25 Aug 2022) | Public corporate actions (source to name) | None | [NV] | Tiny |
| MAE/MFE table, derived, outside the ledger | `position_price_snapshot`, `post_exit_price_trace` | None | n/a | Tiny |
| Forward marks of `long_term` candidates at trading days 1, 2, 3, 5, 10, 20 (I1-4) | Recorded book | None | n/a | Not sized [NV] |
| OPRA slices (BT-15 to BT-17) | Databento | $1.45; about $7.62; $55-81 | Non-professional status (X5-13) | 388,000 B a slice; 151 MB a whole session |

Disk: the data volume is 93% used with 32 GiB free; the Databento cache is 22 GB, partly stored twice (C2-38; I4 F6).

## 7 Order of work and dependencies

1. Now, no code: copy the two transcripts (BT-10); ask the section 8 questions; fix the text (BT-20). Gate: the copies re-run their own tests.
2. Phase 1, report layer only: BT-6, BT-5, BT-7, BT-8, BT-14, BT-18, BT-19. Gate: each function matches its hand vector; no trading module imports it.
3. Phase 2: BT-2, BT-4, BT-3, then BT-1 for the `opening_drive` family. BT-1 needs BT-2 and BT-4. Gate: BT-3 reproduces the 43 trips (entry and exit price errors near the $0.02 median seen on 22 fills) and lists every mismatch.
4. Phase 3: `macd_rsi`, then `signal_desk`; BT-11 (PR-A first); BT-9. Gate: K counted before each run; results labelled description.
5. Phase 4: BT-15, BT-16, then `long_term` last. BT-12 runs forward from now. Gate: operator approves each quote and spend.
Each phase ends with a mutation test: reinstate the defect and confirm the named test fails. Merge one group at a time, market closed (WP). Thirty windows of a once-a-day strategy need about 3 to 4 weeks of normal uptime (T4, I4 3A); at the November refusal rate that is not reachable.

## 8 Questions only the operator can answer

1. Run backtests as scripts with a read-only result page (BT-21), or allow a "run" button as an exception to s7?
2. Approve the free `get_cost` quotes, then BT-15 (about $1.45, and about $7.62 for the November book)? BT-16 ($55 to $81; guard room is $67)?
3. Which strategy first? Plan: `opening_drive` family, `macd_rsi`, `signal_desk`, then `long_term` (needs BT-16).
4. Accept that first results are descriptions? What counts as "shown"? (LEDGER:48: 30 sessions out of sample; about 110 for +$4.)
5. May `starting_equity` become a required argument (BT-6)? It can change `eliminate` at the margin.
6. May the W3 and M3 code be copied from the transcripts into the repo, and `docs/audit/research` be tracked (`.gitignore:71`)?

## 9 Source ID map

Area names (Data, Self-learning, Prediction, Crash, Spreads, Selling, Buying) stand for the other chapters. Every ID in the "Source IDs" column of 4B is mapped to that row. The first ID is KEPT; the others are MERGED into it.

Split IDs:

| Source ID | Where its parts go |
|---|---|
| I4-1, I4-2 | Gate parts BELONG TO Self-learning |
| I1-4 | The 1-hour grading part BELONGS TO Self-learning |
| I3-5 | The per-stop record BELONGS TO Selling |
| R4-3 | BT-8 (protocol) and BT-10 (harness) |
| X4-6 | BT-5 (Sharpe) and BT-7 (bootstrap) |
| R3-10 | BT-1 and BT-2 |

| Fate | Source IDs |
|---|---|
| DROPPED (reasons in section 5) | X4-14, X3-15, X2-5, I2-10, X5-14, X5-15, I1-14, R1-8 to R1-11, R2-1, R2-5, R2-7, R2-8, R3-6, R3-11, R3-12, R4-1, R4-9, R4-10, R5-8, R5-9, R5-13, R5-15; I4-23 (nothing adapts below 30, so no backtest action) |
| BELONGS TO Self-learning | I4-3, I4-4, I4-7, I4-15, I4-16, I4-17, I4-19, I4-20, X4-1, X4-2, X4-3, X4-7, X4-8, X4-10, X4-11, R1-4, R2-3, R2-4, R3-4, R3-9, I2-3, X3-2 |
| BELONGS TO Data | I4-10, X4-12 (MAE/MFE part is in BT-13), X5-1, X5-2, X5-5, X5-7, X5-10, X5-12, X5-13, R2-6, I1-6, I1-8 (BT-3 reads it), I1-9, I1-11, I1-12, I1-13, I1-15, I1-17, I1-18, I3-17 |
| BELONGS TO Prediction, Buying | X3-4, X3-10 to X3-13, R1-5, R1-6, I2-6, I2-5 (R9 limit; a replay reads the live setting) |
| BELONGS TO Crash | R2-2, R3-8, I1-7, X1-1, X1-2, X1-3, X1-5, X1-6, X1-20, I3-8, I3-16 |
| BELONGS TO Spreads, Selling | I1-20, I2-4, I2-9, X2-1, X2-2, X2-4, X2-6, X2-7, X2-8, X2-10, X2-11, X2-12 (Spreads); I3-2, I3-15, X1-11, I2-8 (fill misses: BT-1 reports orders and fills apart), I3-14 (capability level: BT-1 state) (Selling) |
| BELONGS TO other chapters, no backtest content | I2-7, I2-11, I2-12, I2-13, I2-14, I2-15 (R17 date: BT-2 calendar), I3-1, I3-3, I3-4, I3-6, I3-7, I3-9, I3-10, I3-11, I3-12, I3-13, X1-7, X1-8, X1-12 to X1-19, X1-21, X2-9 |

## 10 NOT VERIFIED

- The running bot started 14 Nov 16:02 and may run older code than the working tree (71 uncommitted files: 53 modified, 18 untracked). Code statements describe the working tree. The stage 4 review verified that it already serves the 3 dashboard POST routes.
- Whether `DIVERGENCES` covers R19-R21 (the live file has 21 rule functions; the replay docstring says 18).
- Whether the transcript extraction is complete (C3 scanned tool-use records only; later Edit changes and scripts `s2`, `s4`, `s6` to `s8` are unchecked). Transcript retention is [NV]; no `cleanupPeriodDays` is set in the settings files I read.
- How the tape reaches `replay_tier`'s CSV directory. FEC-0 build status. The T09b range (quoted from `LEDGER:104`).
- The real Databento bill; any per-request minimum; whether a 1-minute slice is quoted as 10 minutes; Standard-plan history and credit (C2-29, C2-30).
- Session counts since 2013 and 2023 (my estimate). That all 34 OPRA sessions of 2026 are in the cache (7 GB files unscanned; the purchase is in `databento_spend` [V ch8]).
- Why Webull latency doubled (C2-11). The writer of the weekend `part-` files (C6 N2). Webull paper behaviour on the 15 multi-contract exit orders (C6 A7).
- Primary papers were not re-fetched. No repo test was run. BT-15 costs and BT-16 storage are my arithmetic on C2's byte model.
