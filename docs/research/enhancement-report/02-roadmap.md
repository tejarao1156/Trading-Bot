# 02 Roadmap: phases, dependencies, gates and the evidence calendar

Date: Sunday 15 Nov 2026. Report only. No profit is promised. Register IDs (G-nnn) are in [01-gap-register.md](01-gap-register.md). Every register row sits in exactly one phase below (Phase 0: 7; Phase 1: 4 + 36; Phase 2: 12; Phase 3: 23; Phase 4: 31; total 113, after the stage 4 review added G-106 to G-113). Two rows are split by design: G-016 step 1 is in Phase 1B and its step 2 decision in Phase 4; the G-018 parser part is in Phase 1A and its record part in Phase 1B. A script checks this (file 03, section (e)).

## 0 Rules for every phase

1. Build, review, verify and merge only outside 09:30 to 16:00 ET on a trading day (CLAUDE.md Working practice). Market hours are for read-only research.
2. Money-path code needs the full gate: tests first, a test named after the mistake, adversarial review, an independent verifier, a mutation test, ruff, the full suite, a ledger replay, and a blue-green restart while flat.
3. Merge one group at a time. The launchd restart runs at 06:00 ET every day, weekends included, and loads what is on disk, so merge only when closed and flat (C1 M4; review R-02).
4. Paper only. A prod profile stays pinned to its conservative values.
5. CLAUDE.md s5 sets 30. The operator's 9 Nov decision allows 5 for shadow promotion; G-041 asks him to choose. Until then, this plan uses 30 independent windows over 15 sessions for every new gate. A model proposes; code computes; a human approves.
6. Recorded tiers (W, D, O, T) and modelled data (M) are never blended. Every count names its set and its tier.
7. The dashboard stays read-only, unless the operator records an exception in CLAUDE.md section 7 (G-002, G-038).

## 1 Phase 0: checks now, no change

| Register ID | Item | Why now | Depends on | Evidence that lets us go on | What stops us |
|---|---|---|---|---|---|
| G-106 | Two public tunnels forward to the dashboard; the page has no login; 3 write routes are live. Stop both tunnels or remove the 3 routes; hold no `long_term` lot while both are true | Anyone with a tunnel URL could request a sell or apply a `long_term` setting (review R-03) | none | Tunnels stopped, or routes removed | Both true and a lot held: the exposure is real, not latent |
| G-002 | The 3 POST routes and the widened guard test: record the exception in CLAUDE.md s7, or remove only the routes and the test change. Never revert the whole tree; copy it first | The routes are live now (review R-01). The restart runs every day; the next is Sun 15 Nov 06:00 ET | G-106 | A written decision | No decision: the routes stay live |
| G-109 | Copy the working tree; then commit it through the merge gate, or remove only what is unsafe | 53 modified and 18 untracked files run live with no merge gate; the next 06:00 restart loads all of them | none | A copy exists; a decision is written | A whole-tree revert cannot be undone |
| (check 3) | Webull paper app: 0 TSLA option positions, 0 working orders | The venue is the authority; venue positions are [NV] | none | Screen shows 0 and 0 | Any open position or order: reconcile before the open (Mon 16 Nov 09:30) |
| G-003 | Ask Webull, or read the paper app: what happens to an in-the-money long option at expiry? | Sets the real size of the expiry risk; two Webull pages disagree (C1 C04) | none | A logged answer | No answer: assume exercise to 100 shares (worst case) |
| G-004 | AC power, lid open, every session (the event-day check is built in Phase 1) | Host absence (asleep, logged out) or a venue halt caused 65.8% of lost book minutes; the 21 Oct window was lost (C2 2.5) | none | No `host_gap` "asleep" row in session | Battery or lid-closed sleep |
| G-024 | Confirm the Q4 Tesla dates; replace the Saturday 2 Jan 2027 entry | The `long_term` event flatten reads the 2 Jan entry and acts from Wed 30 Dec 2026 | Company notice | Deliveries entry decided before Tue 29 Dec 2026; earnings entry before Wed 13 Jan 2027 | An unconfirmed date moves or misses the flatten |
| G-028 | Disk plan; answer the Databento questionnaire as a natural person | Disk 92-93% used; a wrong answer may trigger the $2,000 OPRA fee | none | A plan and an answer | Any purchase before both |
| (check 5) | Manual close on a `long_term` expiry day until G-019 ships. Start by 14:00 (11:00 on a half day); no fill by 15:00 (12:00 [T4]): close in the Webull app, then reconcile the ledger before the next restart | No expiry-day sale exists; a manual close needs a quote | A lot held into its expiry week | `python -m tbot.ops.manual_close SYMBOL --dry-run` rehearsed now (a live rehearsal sells a real lot) | Earliest exposure Mon 30 Nov [NV listing] or Fri 4 Dec |
| (check 4) | To stop `long_term`: `python -m tbot.storage.config_sync --set 'long_term_mode="shadow"'` (next cycle, no restart). Never `long_term_enabled=false` | The written rollback dumps held lots (C1 M3); the value is JSON (`config_sync.py:1209-1212`) | none | The operator knows the lever and the command | n/a |
| (check 7) | Each morning, confirm the chain answers | 10-13 Nov in-session snapshots 30 / 81 / 71 / 32; exit blind 79-93% of cycles | none | Snapshots near 390 a session | A held lot and a refusing chain: consider `mode=shadow` |
| (check 8, 9) | Manual copy of the ledger, the settings rows and the research files; ask for the W3/M3 transcript copy | One disk; transcripts may be pruned | none | Copies exist on a second disk | n/a |

## 2 Phase 1: record-only and defect repairs that change no decision

### 2.1 Phase 1A, the safety track (the only items here that change a decision)

These change one exit or add entry refusals. They are in Phase 1 because of hard dates, not because they are record-only.

| Register ID | Item | Why now | Depends on | Evidence that lets us go on | What stops us |
|---|---|---|---|---|---|
| G-001 | Rollback text now; guard test with the next `long_term` change | The obvious lever dumps the book | Operator approves the text | Text merged; later `test_switching_long_term_off_never_hands_a_held_lot_to_the_shared_ladder` | None |
| G-019 | `long_term` expiry-day sale, timed from the close, must-fill, no fresh-bid gate | Earliest exposure Mon 30 Nov or Fri 4 Dec; one exercised call is about $38,990 (modelled) | Exchange calendar (early closes 27 Nov, 24 Dec); G-003 answer is useful but does not block | Named tests pass; verifier; full suite; flat restart before Mon 30 Nov | Missing the build window before 30 Nov: keep the manual close |
| G-020 | Decide the must-fill set for `long_term` STOP, EVENT_FLATTEN, MAX_HOLD | Same code area as G-019 | G-019 | Operator decision; 30 real stops for any later tuning | Deeper offers cost more per sale |
| G-025 | Refuse a `long_term` entry inside the event-flatten lead | A lot bought inside the lead is sold next cycle: one round-trip spread (about $18) for no exposure | G-024 dates; a calendar replay confirms the case | Replay and operator approval; live before Wed 30 Dec 2026 | No confirmed case in the replay |
| G-018 (parser part) | A missing vendor greek is None, not 0.0 (`webull_quotes.py:1389-1391`) | The parser feeds the contract picker, so this part can change a pick when a greek is missing (0.00% of rows today) | none | Verifier; full suite; flat restart | The record part of G-018 stays in Phase 1B |

### 2.2 Phase 1B, record-only items and defect repairs

| Register ID | Item | Why now | Depends on | Evidence that lets us go on | What stops us |
|---|---|---|---|---|---|
| G-005 | Chain request log; per-session completeness report (370+ min = complete) | Every grade and replay reads the book; the next events (Jan 2027) would be lost the same way | none | Report on the read-only dashboard | Must not slow the 60 s cycle |
| G-006 | Scheduled backups; weekly restore test | One disk holds every record | A second disk (operator) | A restore test that passes | No target disk |
| G-007 | Copy the W3/M3 harness; re-run its tests | Transcripts may be pruned | Operator word on tracking `docs/audit` | The restored harness reproduces LEDGER M3 (+16.3 bp, p 0.186) | Later edits may be missing [NV] |
| G-008 | Dated text corrections (CLAUDE.md, comments, research.md) | Readers act on false lines | Operator word for CLAUDE.md | Edits merged | None |
| G-009 | PRD 8x claim note; split-spanning baseline guard | A "survived" claim drives a built-never-called feature | none | Test passes | None |
| G-010 | Name set and tier in every count; filter by `spot_source` | Pooled tiers broke the floor claim | none | `test_a_floor_claim_never_pools_two_data_tiers` | Counts fall (honest) |
| G-011 | Eligibility counts windows, not rows | "30 trades" can be 5 windows | G-010 | `test_thirty_rows_in_five_windows_are_not_thirty_trades` | None |
| G-012 | Reconcile `lessons.json`, `calibration.json`, ledger | A learning reader sees 17% of the `long_term` record | none | A count check that fails on disagreement | Cause of 49/2 counts [NV] |
| G-013 | Find and stop the weekend partition rewrite; quarantine; log rotation (copy, then truncate in place) | 13 Nov counts move on a closed Sunday | Read-only search for the writer | `test_a_closed_market_cycle_never_rewrites_a_past_partition` | No bulk delete without the operator's go |
| G-014 | Repair and label S4; add a reader | 0 valid rows; it writes junk every day | none | `test_a_shadow_structure_is_never_opened_outside_a_session` | Label 7 dates invalid needs the operator's yes (no deletes) |
| G-015 | Daily capture audit; reason codes | Run on live data before believing it | none | Audit runs after the next close | None |
| G-016 | Exit-visible share per lot (step 1, offline) | The stop was blind 79-93% of cycles on 10-12 Nov | `position_price_snapshot` (exists) | A per-lot report | Step 2 is a Phase 4 decision |
| G-017 | Keep the five repos out of the lock; guard test | Prevents silent adoption | none | Test passes | None |
| G-018 (record part) | Full features and greeks on every decision; float/reserve stored | Nothing can be sliced by IV, delta or spread at entry | none (the parser part is in Phase 1A) | `test_a_missing_vega_is_none_not_zero` | None |
| G-021 | Refuse any `source='model'` proposal on every apply path: the nightly auto-apply and the dashboard Apply route (P0) | The Apply route is live now and never reads `source`; a model may propose `long_term` stop, target and DTE (review R-04) | none | `test_a_model_sourced_proposal_is_never_applied_by_any_path` | None (it only refuses) |
| G-107 | Push alerts for loop death, host sleep, chain refusals, blind held lots | The 19-22 Oct outage ran 65.4 h unseen | G-005 | An alert fires in a test outage | No personal identity in any outbound alert |
| G-108 | Nightly ledger-against-venue reconciliation (fills, positions, cash; orders with no terminal event) | The only total check replays the same fills (C6 B2); order 88ca40fa has no terminal event | none | A nightly report with 0 unexplained gaps | Venue reads count against the rate cap |
| G-110 | Back up the Postgres settings rows (`bot_config`) with G-006 | Not one of the 14 mirrored tables; no history | G-006 | A restore test includes the settings | None |
| G-112 | Log the host clock offset; alarm when large | Every rule reads Eastern time | none | Offset logged each session | None |
| G-026 | Versioned calendar; `event_id` on decisions | R17 and event studies need slices | none | Files copied; field present | None |
| G-029 | "Calm regime only" label on verdicts | No stress session in any sample | Stress definition (G-082 freeze) | Label present on every verdict | None |
| G-030 | Overnight premium-at-risk display | A gap hits all lots at once | G-018 (greeks) | Read-only panel | None (any cap is G-067) |
| G-031 | Lab windows and streams; retire or redesign six dead books | Trials without evidence | Operator decides retire (Q12) | `test_lab_readiness_counts_windows_not_trades` | None |
| G-033 | Grade the displayed magnitude band | The one forecast with skill is never checked | none | Coverage per window, read-only | None |
| G-034 | Shared label rule (first fill after the signal bar) | Prevents a silent label/fill split | none | `test_a_mid_to_mid_label_is_refused` | None |
| G-036 | Sweep protocol; registry hash chain; hold-out ledger | A cheap sweep can fake an edge | none | Page written; `test_a_deleted_registry_line_is_detected` | None |
| G-037 | Schedule `research_daily` after 16:05 | Built tools give no evidence | Operator runs launchd commands | First output file | CPU in market hours (refuses) |
| G-039 | "Closed" vs "degraded" stamp, overnight lots only | 4 of 12 `long_term` lessons impaired by construction | none | Outages still excluded | Must not hide outages |
| G-043 | Stress and context row per cycle | No regime can be tested later without stored state | G-005 | `test_a_stress_row_never_reads_the_decision_days_own_close` | Cycle time |
| G-048 | `long_term` graded by its own exit and forward marks | 699 rows graded at 1 hour; the strategy holds days | G-005 coverage | Read-only file; 1-hour tier kept apart | Thin book days (censor) |
| G-050 | Hold-horizon and delayed grading of readings | 5-minute spot grades are not tradable evidence | Call site where `signal_reading` is written | `test_a_hold_grade_never_starts_at_the_claim_snapshot` | None |
| G-051 | Size forecast beside each decision; model card | Builds the PR-C dataset at no risk | Tape and chain; G-005 | `test_a_replay_at_t_never_uses_a_model_fitted_after_t` | None |
| G-065 | Overnight vs intraday trip tags | Gap risk lives overnight | none | Tags on all trips | None |
| G-066 | Post-exit trace into the next session | 3 of 6 traces end at 16:00 | none | Trace rows next morning | None |
| G-075 | `decision_key` and `window_key` | Joins use symbol plus a time window today | Schema choice (local file vs ledger) | A key on new rows | 21 s reconnect budget |
| G-077 | Order lifecycle; per-exit record; read the 15 multi-lot replies | One event per order; "no partial fills" is false | Verifier (poll loop is money path) | `test_a_two_lot_exit_that_fills_one_lot_is_recorded_as_partial` | Money-path risk |

## 3 Phase 2: backtest foundation and metrics honesty

| Register ID | Item | Why now | Depends on | Evidence that lets us go on | What stops us |
|---|---|---|---|---|---|
| G-038 | Decide where backtests run (scripts and a read-only page) | The operator said "I'll be doing backtesting" | Operator | A written decision | A "run" button is a second path to trading |
| G-035 | `starting_equity` a required argument | 13.7% to 60.3% drawdown on the same trips | Check `shadow_auto_promotion.py:344` | `test_a_drawdown_was_measured_against_a_stale_account_size` | Changes `eliminate` at the margin |
| G-042 | Settings-change log; as-of reader | A replay of a gate leaks today's settings | none | `test_an_asof_read_never_sees_a_row_first_seen_after_the_decision_instant` | Old readers kept until byte-equal on 35 sessions |
| G-044 | Session-unit statistics; money beside time-weighted return | One record reads 0.085 to 3.18 | G-035 | `test_a_per_trade_sharpe_is_not_scaled_as_if_one_trade_a_day` | Verdict text changes |
| G-045 | Program-level trial ledger; PBO/BHY as reports | Gates cover N = 86 of the program | G-053 | `test_no_gate_reads_pbo` | Misreading |
| G-052 | Re-derive about 8 metric functions | Outside formulas are wrong in five places | G-044 | Each pinned to a hand vector | Never show Sortino, smart Sharpe, ruin, Kelly, CAGR |
| G-053 | Harden `TrialRegistry` | Stale-writer erasure; N inflation | none | `test_two_processes_cannot_erase_each_others_trials` | Old files must load |
| G-047 | One pessimistic resolver | The gates that may write a setting read optimistic figures | G-042 | `test_candidate_rows_are_thinned_without_using_the_outcome_time` | Every shadow figure changes |
| G-054 | Reproduce the 43 complete real trips | `controlled_replay` is INVALID today | G-042, G-047 | Entry and exit price errors near the $0.02 median of 22 fills; every mismatch listed | Large mismatches: fix before G-056 |
| G-056 | End-to-end replay engine, phased (`opening_drive` family, then `macd_rsi`, `signal_desk`, `long_term` last) | No tool runs a strategy from signal to fee | G-054; G-053 before any sweep | "Description" until 30 windows over 15 sessions, a calibrated test, N counted | A copied rule drifting from the live one |
| G-055 | Shrinkage report per book | Winner's curse turns +$34 into a loss | G-044 | Report only | None |
| G-113 | A dated plan for the first usable backtest result (a description of the `opening_drive` family) | The operator's first words were about backtesting; G-056 is size L and has no date | G-042, G-047, G-053, G-054; Q37, Q38 | A written plan with a date the operator accepts | No day counts for sizes S, M, L in the chapters |

Mutation test at the end of each group: reinstate the defect; the named test must fail.

## 4 Phase 3: shadow experiments and pre-registered tests

Each test: hash the registration text first; natural fills; $0.12 a leg; unit = session or event; floor 30; Holm inside the family; each test adds to the program count K (bar z = 3.73 at K = 523).

| Register ID | Item | Why now | Depends on | Evidence that lets us go on | What stops us |
|---|---|---|---|---|---|
| G-032 | PR-A: re-detect all MACD crosses | Decides how G-049 is worded | Bars and `signal_reading` (exist) | Report by gate state and session | None |
| G-049 | Freeze macd_cross up; count only new readings | Turns a post hoc lead into a test | G-032; G-005 uptime | 30 new windows over 15+ sessions; then an option P&L test; then the program bar | Thin chain (the 0.60 gate drops readings) |
| G-059 | Size at touch and unfilled entries | Cause of 23-33% misses unknown | Book sizes (exist) | 30 misses | None |
| G-060 | Entry cost by strategy | `long_term` pays 6 times the drive's spread | none | Report | None |
| G-061 | Correlated lot clusters | 66% of stop losses came from one cluster | G-018 | 30 windows | None |
| G-063 | PR-B overnight vs intraday | Prices the `long_term` overnight hold | Held OPRA sessions | 30 pairs | At most 32 pairs [NV] |
| G-064 | PR-F option-implied predictors (record) | Accrues at no risk | G-005 | 30 complete sessions; Holm over 8 | Detectable correlation only about 0.60 |
| G-071 | Tuner "tighten-only" label; grid study | Nudges test no P&L effect | G-047 | 30 windows; grid counted as trials | Expected null |
| G-076 | Offline MAE/MFE | Measures stop overshoot and regret | Paths (exist) | 30 windows; never tunes | 11 windows today |
| G-079 | PR-C HAR vs implied | Decides if any forecast edge exists | G-007 harness; G-051; a purchase (Phase 4) | 120 sessions; a pass opens only the P&L question | Spend |
| G-080 | Stress sessions on disk: cost and fills | Only stress-day option data we own | Frozen plan | Report only | None |
| G-081 | Rarer and normalised shock reading | 2%/10 min fires on 24.3% of sessions | G-043 | 30 episodes before any use | Clusters in 2020 and 2025 |
| G-082 | Frozen stress gate in shadow | The protective actions have no evidence here | G-043; 30 sessions of rows | 30 episodes (about 10 years) | Overfitting |
| G-083 | Single vs vertical twin, offline | Cost tables are not P&L | G-014, G-005; frozen text | 30 independent sessions | Over-fit; trial count |
| G-084 | Drift monitors; refit; model card | Costs, fills and volatility have enough n to learn | G-005 | 30 sessions; only toward caution | None |
| G-086 | PR-E ORB with volume | Asked for in W9 | Split-adjusted volume | MDE about 35 bp | Effects below 35 bp are invisible |
| G-087 | Coverage beside accuracy for Jev and the panel | Abstentions are unscored | none | 50 graded views for conformal sets | Spend |
| G-089 | Stop graded on delta-equivalent move | Vega was as large as the target | none | 30 stops | None |
| G-090 | Macro-day held-lot loss | `long_term` rides through FOMC, CPI, jobs | G-026, G-043 | 30 lot-days | None |
| G-091 | Selector audit | Tests "choosing by recent performance" | A book with a positive shrunk mean | 30 windows | None today |
| G-093 | Rank IC across one chain | Tests contract choice alone | Pre-registration | 30 sessions | Likely null |
| G-097 | PR-D earnings | R17 rests on a cross-section | G-027 purchase; G-026 | 30 events (about 7 years) | Never changes R17 |
| G-098 | Basket turbulence, offline | One-name turbulence is z squared | SPY/QQQ closes | 252 sessions | Tapes not on disk |

## 5 Phase 4: decisions only the operator can make

| Register ID | Decision | Evidence that would unlock it | Available now? | What stops us |
|---|---|---|---|---|
| G-040 | Sign the `long_term` stop rule (metric, floor, second regime, action = mode shadow) | The written text | Yes, now | Unsigned: `long_term` keeps trading with no stop rule |
| G-041 | 5-trade gate: Option A, Option B, or keep | C3 simulations (3-8%, 34%, about 1%) | Yes | Before any strategy leaves shadow |
| G-022 | Gate before `macd_rsi` or `signal_desk` may act | 30 real-time windows, a second regime, a stop rule | No (1 trip; desk cannot reach 0.33) | A one-row switch with no gate |
| G-046 | Chain budget: parallel dispatch, latency-sized budget, or smaller hot band | G-005 numbers (latency, coverage) | Partly (C2-11) | Money-path build; verifier; replay on recorded latency |
| G-057 | Webull key ceiling: probe, ask Webull, or leave 60 | A probe result or a written answer. Probe on a Saturday only, 0 lots open; stop at the first 429; recheck access before Monday | No | A 429 opens a 900 s breaker; repeated 429s may bring a temporary IP block that stops the chain and every exit |
| G-058 | VIX: Cboe in writing, FRED, or skip | A terms answer | No | Terms [NV] |
| G-016 (step 2) | Blind lot: keep waiting, let STOP act on a 300 s quote, or stop entries while a lot is blind; lower the 300 s entry age? | G-016 step 1 report; 30 independent opens | Partly (4 lots) | Never decided by a model |
| G-067 | Overnight premium cap (today up to about 60% of equity) | G-030 display; shadow arm | No | Cuts the only positive record |
| G-062 | Finish or retire the drive earn-back route | G-047 grading of refused rows | No | T02: no entry edge |
| G-078 | Raise the $1,000 cap, accept 14-21 DTE, or study wide verticals | G-083 twin arm; realised DTE report | No | Months to 30 entries |
| G-023 | Paper probe (2-lot read-back, vertical preview), bot stopped | 0 lots open. Previews on a closed day. The 1-lot fill test in a session, bot stopped, 0 lots open | Yes | A stray paper position (close by hand, reconcile); a stopped bot stops the exits of any held lot |
| G-069 | Paper account type and option level; which $2,000 test governs | Read the account | Yes | None |
| G-068 | Written expiry and assignment policy for structures | FAQ 10614; G-003 answer | Partly | Before any overnight arm |
| G-027 | Buy 20-23 Oct OPRA (about $1.16, reserve $1.45) | A free `get_cost` quote | Yes | Operator approval |
| G-073 | Multi-week history ($55 to $81) and the 12 Oct-13 Nov fill (about $7.62) | A frozen test that needs month-long holds or a second regime; a free quote at 10-minute-aligned times; disk plan. Real lots lasted 0.1 to 69 hours, so forward data reaches 30 windows in about 14 trading days, in one regime | No | Guard room is $67; disk |
| G-099 | Stress-day OPRA | G-080 result; a frozen stress rule | No | Spend; disk |
| G-095 | OPRA trades or TCBBO ($200.29 a month) | A frozen test | No | LEDGER N3 credence 2% |
| G-074 | A second chain source | Free tiers tried first | No | Terms [NV] |
| G-072 | Partial-book tier | G-046 done | No | Money-path module |
| G-096 | Wing sweep; listing archive | G-046 done | No | 429 breaker |
| G-085 | Low-value probes | none | Yes | Terms |
| G-070 | `earned_confidence` break-even from data | Logged inputs | No | Could flip the lockout |
| G-088 | Pin the trailing stop off on prod | none | Yes | Prod only |
| G-092 | Prod unrealised-loss freeze | Float and reserve stored (G-018) | No | A freeze at the worst time |
| G-094 | "CANNOT EXIT" label; may a halt flag block entries? | A Webull status field or measured latency | No | A false alarm blocks entries |
| G-100 | Ladder level from chain, spot and venue only | Replay of past levels | No | Changes live sizing |
| G-101 | Spread rule design note | G-023 answers | No | Design review |
| G-102 | Multi-leg paper fill fidelity | G-023 | No | Paper only |
| G-103 | Credit spreads and condors (frozen plans); waiver of PRD 2.2 | T09b list: 60+ sessions with an earnings week; venue acceptance; 30 paper fills | No | PRD 2.2 says out of scope |
| G-104, G-105 | Resting-order acceptance; real-venue fills | Real-money roadmap stage 2 | No | Real money; naked-short risk on double sells |
| G-111 | Owner list for helper processes (pids 57536, 64787, 1095, 12584, 18232): which keep running? | An inventory | Yes | None |

## 6 Dependency chains

1. G-005 (completeness) → G-043 (stress row) → G-029 (label), G-081, G-082, G-090.
2. G-005 → G-048 (`long_term` marks), G-051 (size record), G-064 (PR-F), G-049 (macd freeze, needs uptime).
3. G-042 (as-of) → G-047 (resolver) → G-054 (reproduce 43 trips) → G-056 (engine).
4. G-053 (registry) → G-045 (program ledger) and any sweep; G-036 (protocol) before any sweep.
5. G-035 → G-044 → G-052, G-055.
6. G-007 (harness) → G-079 (PR-C) → only then any P&L test of a size forecast.
7. G-046 (chain budget) → G-072, G-096.
8. G-023 (probe) → G-101, G-102, G-103; G-014 (S4 repair) → G-083, G-103.
9. G-018 (greeks, float/reserve) → G-030, G-061, G-092.
10. G-024 (dates) → G-025 (event-lead refusal).
11. G-019 (expiry sale) with G-020 (must-fill); G-003 informs both.
12. G-106 (tunnels or login) before any decision to keep G-002 (write routes); G-021 (model filter) on the Apply route as soon as it can be built; G-109 (change control) before any whole-tree action.
13. G-006 (backups) → G-110 (settings rows); G-005 → G-107 (push alerts).

## 7 The evidence calendar

At our rate, most gates are months or years away. All dates are T4 arithmetic from the chapters' rates. Trading days from Mon 16 Nov assume the exchange calendar: 26 Nov, 25 Dec, 1 Jan and 18 Jan 2027 closed; 27 Nov and 24 Dec close at 13:00.

| Gate | Needed | Now | Rate | Earliest (T4) | Source |
|---|---|---|---|---|---|
| `long_term` forward test (G-040) | 30 windows over 15 sessions, plus a second regime | 9 windows, 7 sessions | about 1.5 windows a day | 14 trading days: about Fri 4 Dec, all in one regime; the second regime has no date | ch2 BUY-2 |
| macd_cross up-cross freeze (G-049) | 30 new up windows over 15+ sessions | 0 after the freeze | 1.25 to 1.5 a Webull date | 20 to 25 sessions: about Mon 14 Dec to Mon 21 Dec, only with a healthy chain | ch3 PRED-2 |
| S4 or structure twin forward (G-083) | 30 independent valid sessions | 0 valid | 1 a session | Wed 30 Dec 2026 if it starts Tue 17 Nov and every session is valid | ch6 section 7 |
| MAE/MFE study (G-076) | 30 windows | 11 | 1 a session with a lot | about 4 more weeks; about 7 by sessions with a lot | ch4 section 3.7 |
| PR-F predictors (G-064) | 30 complete sessions | 13 | 39.5% of weekdays complete so far | 38 to 46 more trading days: about Mon 11 Jan to Fri 22 Jan 2027, at today's density | ch3 PRED-12; C4 |
| Lab books (G-031, G-055) | 30 windows a book | max 21 (live books) | about 1 a session | 9 to 21 more sessions | ch7 section 7 |
| Cost and fill refit (G-084) | about 43 more dense sessions | 13 dense | about 1 a full-uptime session | about 9 weeks at full uptime [NV] | ch7; R1 5C(a) |
| Once-a-day strategy, any | 30 windows | n/a | 1 a session | 3 to 4 weeks of normal uptime; not reachable at the November refusal rate | ch8 section 7 |
| `opening_drive` real-time tier | 30 windows | 21 | 0 while in shadow | Never, while in shadow | ch2 section 7 |
| Shared-ladder exit reasons | 30 windows each | TIME 13 (max) | 0 (the ladder is idle) | Never, while three strategies are in shadow | ch4 section 3.1 |
| Blind-lot rule (G-016 step 2) | 30 independent opens | 4 lots measured | depends on `long_term` entries | Unknown | ch4 SELL-05 |
| Unfilled-entry study (G-059) | 30 misses | 17 | depends on entries | Unknown | ch2 BUY-6 |
| Overnight vs intraday (G-065) | 30 each | 4 and 8 | depends on entries | Unknown | ch4 SELL-08 |
| PR-B (G-063) | 30 pairs | at most 32 on held data | n/a (held data) | Now, barely | C4 |
| PR-C (G-079) | 120 OPRA sessions; a P&L test needs about 518 sessions for $10 | 20 usable | bought, not accrued | After a purchase; P&L about 2 years of sessions | ch3 PRED-9 |
| PR-E (G-086) | 30 forward qualifying sessions | n/a | 1 in about 7 sessions | about 43 weeks | ch3 PRED-13 |
| PR-D earnings (G-097) | 30 events | 14 option-era | 4 a year | about 7 years | ch3 PRED-11 |
| Stress gate (G-082) | 30 stress episodes | 1 in the recorded book | about 3 a year | about 10 years | ch5 |
| Month-long holds, forward only | 30 windows of month-long holds | 0 (real lots lasted 0.1 to 69.4 hours) | 1 per 4 weeks if a lot held a month | about 120 weeks; bought history is the fast route for this case only (G-073). At today's real hold lengths the `long_term` row above applies (about 14 trading days) | ch1 section 3.5 (T4, X5 F50); review R-05 |
| First usable backtest result (G-113) | G-042, G-047, G-053, G-054 done; then G-056 phase 1 (`opening_drive` family) | none built | n/a | No date can be computed: the chapters give sizes (S, M, L), not days. The build windows outside market hours, G-054 passing and the operator's answers to Q37 and Q38 decide it. The first result is a description on 13 dense Webull sessions, never a finding | ch8 section 7; review section 3 |
| Any edge of +$4 a trade | about 110 sessions | 23 sessions with a close | about 1 a session | about 5 months of full sessions | LEDGER:48 via ch8 |
| Minimum detectable edge at n = 30 | $18.4 at sd $36; $48.1 at sd $94; $79.2 at sd $155 | | | A $10 edge at sd $36 needs 102 trades; $5 needs 406 | C3 C67 |

Honest reading: no gate that could let a new rule act will open before December, and most need months. The November chain refusals (80-92% of in-session cycles on 10-13 Nov) would stop every forward clock. G-004, G-005 and G-046 come first because every other date depends on them.

## 8 Questions only the operator can answer

Merged from the nine chapters' section 8 lists (57 questions into 39), plus questions 2a and 3a from the stage 4 review. "By" is the latest useful date.

| # | Question | Register | From | By |
|---|---|---|---|---|
| 1 | Does the paper account hold 0 TSLA option positions and 0 working orders? | (check 3) | ch4 Q1 | Mon 16 Nov 09:30 |
| 2 | The 3 dashboard POST routes are live now: record them as an exception in CLAUDE.md s7, or remove only the routes and the guard-test change? (Copy the tree first; never revert it whole.) | G-002, G-109 | ch4 Q7; ch7 Q8; review R-01, S-10 | Sun 15 Nov 06:00 (the restart runs every day) |
| 2a | Two public tunnels expose the dashboard with no login: stop both, or remove the 3 write routes? Add a login and CSRF check before any write route? | G-106 | review R-03 | Now; at the latest Mon 16 Nov 09:30 |
| 3 | What does Webull paper do to an in-the-money long option at expiry? | G-003 | ch4 Q2; ch6 Q2 | Mon 30 Nov |
| 3a | Keep the helper processes (pids 57536, 64787, 1095, 12584, 18232)? Who owns each? | G-111 | review section 3 | Any time |
| 4 | May `long_term` get an expiry-day sale 30 minutes before the close (12:30 on half days)? | G-019 | ch4 Q3 | Before the build window for 30 Nov |
| 5 | To stop `long_term` with lots open: keep the lots (mode shadow) or sell them? | G-001 | ch4 Q8 | Now |
| 6 | Do you sign a written `long_term` stop rule: which metric, which floor, which second regime? | G-040 | ch2 Q1 | Before more `long_term` trades |
| 7 | When a held lot has no fresh bid: keep waiting, let the stop act on a quote up to 300 s, or stop new entries while any lot is blind? Should the entry age limit fall from 300 s? | G-016 | ch2 Q2; ch4 Q4; ch5 Q4 | After the step 1 report |
| 8 | How much premium may stay overnight as a share of equity (today up to about 60%)? | G-067 | ch4 Q5; ch5 Q3 | Any time |
| 9 | The 5-trade floor (your 9 Nov choice): Option A, Option B, or keep? | G-041 | ch7 Q1 | Before any strategy leaves shadow |
| 10 | Finish the `opening_drive` earn-back route, or retire it? | G-062 | ch2 Q7; ch7 Q2 | Any time |
| 11 | Retire the six Lab books that never opened, or redesign them with a down leg? | G-031 | ch2 Q5; ch3 Q3; ch7 Q7 | Any time |
| 12 | May we freeze the macd_cross up rule (Webull tier, 5 min) as a forward test, knowing it cannot trade before 30 new windows and an option P&L test? | G-049 | ch3 Q1 | Before the next session counted |
| 13 | Does Kronos leave the roadmap? (An RL label would need your explicit word.) | D-15, D-17 | ch3 Q4 | Any time |
| 14 | Should the sealed final tape year stay sealed? (Default: yes.) | D-18 | ch3 Q5 | Any time |
| 15 | Approve a free Databento quote and about $1.16 (reserve $1.45) for 20-23 Oct? | G-027 | ch1 Q1; ch5 Q2; ch8 Q2 | Any time |
| 16 | After a quote: raise `databento_budget_usd` for $55-$81 of history, about $7.62 for 12 Oct-13 Nov, 120 sessions for PR-C, stress-day slices? | G-073, G-079, G-099 | ch1 Q2; ch3 Q2; ch6 Q6; ch7 Q3; ch8 Q2 | After G-028 |
| 17 | Answer the Databento questionnaire as a natural person? | G-028 | ch1 Q7 | Before any buy |
| 18 | Where should backups go? May duplicate Databento CSVs be archived? | G-006, G-028 | ch1 Q6 | This week |
| 19 | VIX: write to `permissions@cboe.com` (it carries your identity), use FRED VIXCLS, or skip? | G-058 | ch1 Q3; ch5 Q1 | Any time |
| 20 | Chain budget: parallel dispatch, a latency-sized budget, or a smaller hot band? Keep the 90% floor? | G-046 | ch1 Q4 | Soon; it gates every forward clock |
| 21 | Webull ceiling: probe on a closed day, ask Webull, or leave 60? May CLAUDE.md s2 get a dated line? | G-057 | ch1 Q5 | Any time |
| 22 | Will the host stay on AC power, lid open, in session? | G-004 | ch1 Q7; ch5 Q5 | Every session |
| 23 | May stale lines in CLAUDE.md be corrected (MAE/MFE, Lab roster, Webull table, noise bands, reflection log, DSR, "3-trading-day")? | G-008 | ch1 Q8 | Any time |
| 24 | Spend on a second chain source only after the free tiers fail? | G-074 | ch1 Q9 | Any time |
| 25 | Buy or fetch IV history? Who confirms the Tesla dates? | G-051, G-024 | ch2 Q6 | Deliveries entry before Tue 29 Dec 2026; earnings entry before Wed 13 Jan 2027 |
| 26 | May one paper probe run (2-lot read-back, vertical preview), bot stopped, 0 lots open? Who closes the probe position? | G-023 | ch2 Q3; ch6 Q1 | Previews on a closed day; the fill test in a session with 0 lots open |
| 27 | Raise the $1,000 cap, accept 14-21 DTE, or study wide verticals? | G-078 | ch2 Q4; ch6 Q5 | Any time |
| 28 | What are the paper account's type (Cash or Margin) and option level? | G-069 | ch6 Q2 | Any time |
| 29 | Does PRD 2.2 (credit spreads out of scope) stand? | G-103 | ch6 Q3 | Before any condor beyond shadow |
| 30 | May the 7 S4 dates be labelled invalid, with no deletes? | G-014 | ch6 Q4 | Phase 1 |
| 31 | Is a real-money account planned? (Real commission, $0.65 a contract by default in `fees.py`, adds about $2.60 to a vertical round trip.) | G-104, G-105 | ch6 Q7 | Any time |
| 32 | Pin the trailing stop off on a future prod profile? | G-088 | ch4 Q6 | Before any prod profile |
| 33 | Do you want a read-only "CANNOT EXIT" halt label? Should a halt flag also block new entries? An unrealised-loss freeze on prod? | G-094, G-092 | ch4 Q9; ch5 Q6 | Any time |
| 34 | Run the research replays nightly after 16:05? (The launchd commands are handed to you.) | G-037 | ch7 Q4 | Any time |
| 35 | Keep the LLM layers running under supervision, or stop them? | G-087 | ch7 Q5 | Any time |
| 36 | Track `docs/audit/research` in git and restore the W3/M3 code from the transcripts? | G-007 | ch7 Q6; ch8 Q6 | This week |
| 37 | Run backtests as scripts with a read-only result page, or allow a "run" button as a written exception? | G-038 | ch8 Q1 | Before G-056 |
| 38 | Which strategy first in the backtest (plan: `opening_drive` family, `macd_rsi`, `signal_desk`, `long_term` last)? Do you accept first results as descriptions, and what counts as "shown"? | G-056 | ch8 Q3, Q4 | Before G-056 |
| 39 | May `starting_equity` become a required argument (it can change `eliminate` at the margin)? | G-035 | ch8 Q5 | Phase 2 |
