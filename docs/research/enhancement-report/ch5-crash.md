# Chapter 5. Market crashes, tail risk and regimes

Date: Sun 15 Nov 2026. Report only: no repo file, setting or code changed. No promise of profit.
Tags: [V] verified (source report and section, file:line, or query). [NV] not verified. Tiers: T1 own data (n and dates), T2 primary source or paper, T3 secondary, T4 reasoning. Status: SURVIVED, CHANGED, NEW, DROPPED. "C4 C03" = claim C03 in report C4. "C4 M2" = missed finding M2. DATA = `~/.trading-bot`. The live ledger is `DATA/tbot.sqlite3`. S2 = CLAUDE.md section 2, and so on.

## 1 Answer first

1. The shock detector only records. At 2% in 10 minutes it fires on 490 of 2,019 sessions (24.3%), so it is not a crash flag. A 5% move in 10 minutes happened on 28 sessions in 8 years. [V C4 C03, C04]
2. Nothing we tested warned before the one live crash (5 Nov 2026, TSLA -10.77%, prior VIX close 16.61). VIX-family flags lift the odds of a big day 1.3 to 3.0 times, on 22 episodes. They give no direction. A VIX gate on the 12 real trades would remove 4 trades worth +$29.46 net: a wash. [V C4 C10, C15, C18]
3. The real holes are operational. A dead loop (65.4 hours, 19-22 Oct) lost the only earnings window. On 5 Nov 20.4% of quotes in the 0.25-0.45 delta band were stale, and the `long_term` stop does not fire on a stale quote. Nothing reads a halt. A -20% stop is not a bound in a gap. [V]
4. Do not build: directional shock trading, a turbulence gate, an HMM switch, tail-hedge puts, live volatility-targeted sizing, a macro-night flatten. (Section 5)
5. Do first, all record-only: a stress row, a capture check with an event-day alarm, a stale-quote metric, a corrected PRD note, a "calm regime only" label. Any later gate: freeze it first, run it in shadow, grade it at 30 independent episodes (about 10 years at 3 a year).

## 2 How it works today

| # | Fact | Tag, source |
|---|---|---|
| 2.1 | Shock rule: 2% in 10 minutes (`shock.py:60-90`); 3 or more trail points; trail newer than 120 s. Only caller: `app.py:3758`. It writes `signal_readings` and a chip. `engine.py` has no "shock" string. | [V C4 C23; C1 C09] |
| 2.2 | Live record: 23 rows, all down (9 on 25 Sep, 14 on 5 Nov); 15 right at 5 minutes; independent n = 2. First 5 Nov row 09:35:03 ET at 365.65. Close 343.69. So 6.0% more fall followed. | [V query; C4 C16] |
| 2.3 | "Regime" means the 5-minute chart state. The dealer-gamma books never opened a trade in 2,248 beats (no down leg). GEX was negative in 326 of 328 snapshots on 5 Nov (1,307 of 6,643 overall). No VIX in `src/tbot` (0 files). | [V X1 F4; C4 C40, C23] |
| 2.4 | Brakes, paper / prod: kill switch on realised loss only, 0.50 / 0.30, L2 close-only, no forced flatten. Drawdown halt 0.80 / 0.30 of float. Losing-streak halt (2 days of 10%): armed once, 7 Oct, cleared 9 Oct. 5 positions. Exposure 0.95. | [V config_cache; engine.py:6812; C1 C33, C34] |
| 2.5 | Intraday strategies flatten 15:40 ET (15:30 before a release). `long_term` holds up to 45 days; its event flatten is 3 calendar days before a Tesla earnings or deliveries date (CLAUDE.md says "trading days"). Macro windows are entry-only. | [V long_term_exits.py:159; C1 C44] |
| 2.6 | `long_term` sells TARGET, STOP, EVENT and MAX_HOLD only on a fresh printed bid (30 s or less); else HOLD (`long_term_exits.py:193-195`, `exits.py:1971`, `596`). EXPIRY, UNPRICEABLE and a manual close skip the gate. The shared STOP fires on a bid or a mark. | [V C1 C15] |
| 2.7 | No rule sees an exit (`evaluate()` has one live call, `engine.py:2350`). R9 is entry-only; its live limit is 300 s (`app.py:10036-10038`). No venue stop: `protective_orders_enabled` False (`config.py:882`); option sells are DAY orders only. | [V C1 C12, C14, C19] |
| 2.8 | Ladder transitions: L0 165, L2 452, L3 761, L4 9. L3 is about 52% of in-session time (approximate). L0 blocks all orders, exits too (`engine.py:1976-1988`). | [V C1 C35; I3 F27] |
| 2.9 | `host_gap`: 29 rows = 26 asleep (42.14 in-session hours) + 3 late. 24 of the 26 asleep: lid closed on battery. None had an open lot. The last began 30 Oct. `caffeinate -dim` does not stop lid-close sleep. | [V query; C1 C20] |
| 2.10 | Prod is pinned: kill and drawdown 0.30, 1 position, $250 a contract, DTE 45, `long_term` off. The trailing stop is not pinned (a recorded decision). Modes are re-read every cycle (`app.py:11314-11323`). Only `long_term` is "act". | [V I3 F35; C1 C07, C37] |

## 3 What the evidence says

### 3.1 TSLA tail facts (corrected)

Tape: Nasdaq prints, 1-minute, 2018-09-04 to 2026-09-16: 2,019 sessions; 2,014 with 300 or more minutes; 2,018 split-adjusted returns. Close = the 15:59 bar (a 16:00 bar exists after the close and moves a count by 1 to 3). Splits (2020-08-31, 2022-08-25) are adjusted, not dropped: dropping them loses a real +12.6% day. [V C4 section 1, C05]

| Measure | Value | Status |
|---|---|---|
| Close to close, 5% / 7% / 10% or more | 315 / 149 / 57 of 2,018 (15.6% / 7.4% / 2.8%). Down 5%: 142. Down 10%: 23. Sd 3.99%. | CHANGED from X1's 311/146/55 [V C4 C01; I3 F29] |
| Worst days | -21.05% (2020-09-08), -18.66% (2020-03-16), -17.28% (2020-02-05), -15.87% (2020-03-18), -15.46% (2025-03-10), -14.62% (2026-07-23) | [V C4 C01] |
| Worst gaps | -14.89% (2020-09-08), -14.23%, -13.91%. Gap of 5% or more: 101 nights. Last 2 years: gap at or below -5.3% on 8 days. | [V C4 C01; I3 F29] |
| Overnight share of squared move | 38.4% (X1 38.6%, ledger 38.1%) | CHANGED [V C4 C02] |
| 2% in 10 minutes | 490 of 2,019 sessions. By year: 26.8% (2018), 9.9, 44.3 (2020), 19.0, 41.0 (2022), 17.2, 27.0, 21.6, 8.5 (2026) | [V C4 C03] |
| 5% in 10 minutes | 28 sessions: 17 with a down move, 14 up, 3 both | [V C4 C04] |
| Short windows | 2% in 1 minute: 23 sessions. Worst 1 minute -5.59%; worst 5 minutes -8.40% | [V I3 F30; NV by a refuter] |
| Coverage | The tape ends 16 Sep 2026 (5 Nov is not in it). Webull bars start 28 Sep. Seven sessions (17-25 Sep) have no 1-minute bars. | [V ls; I3] |

### 3.2 The PRD precursor is not reproduced

The PRD says pre-market volume at 8 times its 20-session mean flags a big 30-minute move (9.8% to 42.8%). On 1,999 valid sessions the repo rule gives 9 raw flags (5 moved 3% or more; 2 moved 4% or more) and 7 after split adjustment (3 and 0). The Wilson upper bound for 0 of 7 is 35%, below 42.8%. [V C4 C06]. The one winning straddle (+$574.76 net, 2020-09-01) came on a split artefact. Raw volume ratio that day: 15.58x (X1's 22.9x is REFUTED, C4 C07). Adjusted: 4.25x (X1's 4.6x CHANGED, C4 C08). Both are under 8x, so the corrected rule does not flag it. Clean era (998 sessions): 2 flags, 3.78% and 2.31% moves. [V C4 C09]. `premarket_volume_flag` has 0 rows.

### 3.3 Can a stress state be seen in advance?

Target: a non-earnings 7% day in the next 5 sessions (base about 25%). X1 chose the thresholds, ran about 12 trials, made no multiplicity correction, and used overlapping windows. Effective n = episodes.

| Signal at the close | Days | Precision | Lift | Recall |
|---|---|---|---|---|
| VIX 25 or more | 350 | 48.6% | 1.96 | 35.8% |
| VIX 30 or more | 148 | 56.8% | 2.29 | 17.7% |
| VIX / VIX3M 1.00 or more | 159 | 50.9% | 2.04 | 16.4% |
| VIX / VIX3M 1.10 or more | 41 | 68.3% | 2.74 | 5.7% |
| VIX9D / VIX 1.00 or more | 486 | 31.5% | 1.26 | 31.0% |

CHANGED: X1 said "lift near 1.8 to 2.0". The range is 1.3 to 3.0 (C4's replication: 1.29-3.02; VIX 25 = 1.99). [V C4 C10]. The TSLA 10-day-vol lift is 1.82, 1.46 or 1.13 by definition: do not cite it as a control. [V C4 section 4]. Episodes: 22 at VIX 25, 15 at VIX 30. [V C4 C11]. The lift holds in both halves. [V C4 C12]. Prior VIX was 25 or more on only 7 of the 15 worst non-earnings days. [V C4 C13]. They say "more big days", not "down", and miss most big days.

### 3.4 The one live stress day, 5 Nov 2026

| Item | Value |
|---|---|
| Price | -10.77% close to close (day before: -3.34%, gap -4.69%). [V C4 C15] |
| VIX family | 4 Nov: VIX 16.61, VIX9D/VIX 0.91 (X1: 0.92), VIX/VIX3M 0.88. 5 Nov: VIX 28.18, ratios 1.16 and 1.10. [V C4 C15] |
| Options | ATM IV 60.5-62.1% against 44.9% on 4 Nov. Median spread $0.25 against $0.15-0.20. Median bid size 11 against 30-110. [V C4 C22] |
| Stale quotes | Share older than 30 s in the 0.25-0.45 delta, 7-32 DTE band: 20.4% on 5 Nov (p90 361 s), 16.1% on 9 Nov, 8.8% on 6 Nov, 0.0-0.1% on calm days. [V C4 M2] |
| Bot result | 12 closed `long_term` trades, 4-12 Nov, +$1,608.37. The two 5 Nov puts: +$324.72. The rest is mostly calls bought into the rebound. 7 sessions, so n is far below 30. [V C4 C17; C1 C29] |
| VIX gate | Prior-close VIX 25 or more blocks 4 trades: +$164.86, +$224.86 (6 Nov), -$195.13, -$165.13 (9 Nov). Net +$29.46 removed. It would not flag 5 Nov. n = 4 trades, 2 days. [V C4 C18] |
| 10 Nov stops | Spot -0.1%, IV 47.5 to 43.6. Loss: vega -$116.6 and -$108.3, stock -$15.9 and -$29.0. Fills -21.67% and -22.45%. [V C4 C19; C1 C16] |
| 10 Nov mark | The $1,502 trough was 13:30 UTC = 08:30 ET, pre-open, on a stale book. At 09:30 ET equity was $1,643 (unrealised -$587.50). Booked: -$360.26. I3 and C6 D6 called the trough "the open". CHANGED. [V C1 C18] |

### 3.5 Earnings and event risk (21 Oct 2026)

- The print came after the close on 21 Oct (8-K accepted 20:41:42 UTC, an upper bound). Reaction: gap -3.22%, close to close -3.08%. The median over 32 events is 6.6% and 7.6%. 31.2% were 10% or more. Up share 40.6% (13 of 32; X1 said 47%). [V C4 C20, C21]
- IV on the print's expiry (23 Oct): 77.9% to 53.5%. Next expiries: 56.3 to 42.6, 50.1 to 41.4, 45.0 to 39.8. n = 1. The first snapshot is 2 days before; the second starts 4 hours after the open. R10's kink was 27.8 vol points on 19 Oct (threshold 15). [V C4 C20; arithmetic]
- Data hole, cause known. `host_gap`: last cycle 19 Oct 23:36 UTC (19:36 EDT), next 22 Oct 17:00 UTC (13:00 EDT). That is 65.4 hours (16.5 in session), battery 1%. `account_snapshot` has 0 rows for 20-21 Oct. No fill from 16 to 23 Oct, so nothing was exposed. [V query; C4 M1]. C4 M1 gives a 16:02 ET start; the ledger row says 19:36 EDT, and this chapter uses it.
- Next events: 2 Jan 2027 deliveries is a Saturday ("cannot be right" in `events.py`). The 27 Jan 2027 earnings date is unconfirmed. [V C1 C43]

### 3.6 Gaps, halts and LULD

- LULD (luldplan.com, 15 Nov): Tier 1 band is the prior 5-minute mean plus or minus 5%. A limit state not cleared in 15 s becomes a 5-minute pause, extendable by 5. A pause in the last 10 minutes means no reopen. [V C4 C28]. TSLA is Tier 1 [NV]. Market-wide breakers 7%, 13%, 20% [V]; their 15-minute length and 15:25 cut-off [NV].
- Webull FAQ 662: a halted stock halts its options; you cannot close until it trades [V live; paper NV]. No Webull halt field is known [NV]. The Nasdaq halt RSS item (`sources.py:894`) is only a news item; its delay is unmeasured.
- The recorded era has 0 zero-volume 1-minute bars in 13,290. A pause has never been seen live, so "the exit cannot fire in a pause" is untested. [V C4 M7]
- A -20% stop is not a bound in a gap. Modelled (spot $380, IV 45%, 0.35-delta, 28 DTE): a call loses 94% on a -15% gap, 81% on -10%, 53% on -5%; a put gains 281% on -15%. The bound is the premium. [V C4 C27; T4]
- Expiry tail, latent: `long_term_exits.decide` has no DTE floor. No close path sells a lot on its expiry day, except a manual close. No lot is open now. Earliest exposure: Mon 30 Nov or Fri 4 Dec. Modelled worst case if exercised: one call about $38,990, 12.4 times equity. Paper expiry behaviour: [NV]. [V C1 C01, C02, M1]

### 3.7 Loop outage and stale quotes

- A dead loop has no stops at all, because venue stops are off (2.7). It lost 65.4 hours on 19-22 Oct and 25 more asleep gaps by 30 Oct. No lot was open in any. [V query]
- From 2 Nov the chain reader refused many cycles. In-session snapshots on 10-13 Nov: 30, 81, 71, 32. Request time doubled (0.19 s to 0.38-0.48 s) against a fixed 10 s sweep budget; the cause is [NV]. Of 7,188 lost snapshot-minutes, 65.8% were bot-absent days and 31.9% chain refusals. [V C2 C2-06, C2-11, 2.5]
- On 10-12 Nov the share of cycles with a fresh held-lot quote was 7%, 17%, 16% and 21% (oldest 3,512 s). The stop could not fire on the rest. Three lots were bought on 12 Nov: entries accept 300 s, exits need 30 s. [V C1 M2]

### 3.8 Protective actions: cost and evidence

No protective action has a positive, tested result in our own data. The table shows where evidence is missing.

| Action | For | Against | Status |
|---|---|---|---|
| Stop new buys in stress | Stress clusters; lift 1.3-3.0 | No loss test. 12-trade sample is a wash. LEDGER M5 (chart regime, 0 of 10) and M6 (QQQ/SPY context, 0 of 8) did NOT test VIX; M6 lists "VIX: not tested". So a stress gate is untested, not refuted. | Not built |
| Cut size in stress | Moreira-Muir (in sample) | Cederburg et al. (JFE 2020, 103 strategies): no better out of sample [V abstract] | Shadow overlay only [X1 F12; NV by a refuter] |
| Flatten before the close | Overnight 38.4% of variance | none | Done for 3 intraday strategies |
| Flatten for macro events | 30-minute range after release (`event_study.json`, 2026-10-03): FOMC n=53, multiple 1.87; CPI n=73, 2.88; jobs n=67, 2.44 (X1 quoted the "premium" field, I3 the "multiple" field) | Open gap (description only): FOMC 60 bp against 92 bp controls (n=54); CPI 131 against 97; jobs 114 against 98. No direction. | Not justified [V file read] |
| Hedge with puts or spreads | Convex payoff | Long option already loses only its premium. Index puts return below risk-free (Coval-Shumway). Verticals 3.7-5.0 times worse per bp (T04) | SKIP |
| Stops wider or tighter | Kaminski-Lo: depends | All 13 exit variants negative (T03). A premium stop fires on IV drift. | No change |
| Regime switch (HMM) | Nystrup: multi-index daily, cash leg | One stock, 22 episodes | Do not build |
| Resting venue stop | Survives a dead host | A DAY order does not cover an overnight gap. Paper acceptance not measured. | Not armed |

### 3.9 The turbulence index

For one name it is z squared (checked numerically). [V C4 C31; C5 C20]. On TSLA, d at or above 9: 32 flags, every one a move of 8.57% or more. 32 of 135 days of 7% or more are flagged. It repeats 3 times in 32. Lift 2.02, recall 3.7%, 22-24 episodes. The top 32 days by absolute return are the same set, so it holds no information beyond "today was big" (C4 C33 CHANGED R2's "no better than controls 1.46-1.54": controls depend on definition). A sale at the next open forgoes +3.0% to +3.7% (n=26, t 1.4-1.7). [V C4 C32-C34; C5 C30]. C5 RC3 also drops R2's option B ("re-code turbulence as a TSLA feature").

## 4 Gaps and enhancement points

DO = build after the operator agrees. STUDY = measure first. SKIP = not now. Every item is paper only, record-only or shadow first. A model never sets a price, size or threshold (S3). "Reader" = the named consumer of a new table. Rollback for a record-only item: stop the writer (nothing reads the table). Rollback for a text fix: revert the edit.

Rank by value over cost and risk: CRASH-5, 13, 1, 24, 11, 18, 15, 17, 6, 4, then 2, 9, 10, 8, and the rest.

### 4A Data and state

| ID | Source IDs | What | Status | Tier, n | Why | How to close (no code) | Rules | Prior work | Effort | Risk | Verdict | Gate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| CRASH-1 | X1-1 (own data), R3-8, R3-9, R2-6, X3-10, X4-8, X4-12, I1-12, I1-16, I3-17e | One stress row each cycle: TSLA 5- and 10-minute move; 10-day realised-vol percentile (250-session base); ATM IV per expiry and front gap; median spread, bid size and stale share in the 0.25-0.45 delta band; dealer-gamma sign (`gex_levels` exists); SPY and QQQ day move; minutes to next event; ladder level. Unknown is None. | CHANGED: VIX split to CRASH-2; lift 1.3-3.0 | T1: 5 Nov n=1 day; lifts on 2,008 days, 22 episodes | No regime can be learned or backtested without stored state. The recorded era holds 1 stress episode. | One table, written by the existing recorder path after the tick (no rule gates recorders: LEDGER N2). Name the reader first (dashboard panel, nightly job). Guards: `test_a_stress_field_is_none_until_its_window_is_full`, `test_a_stress_row_never_reads_the_decision_days_own_close`. Rollback: stop the writer. | S2, S5, S7 | Data-capture audit item 5 (planned, not built) | S-M | Low. Must not slow the 60 s cycle | DO | None. Record-only. |
| CRASH-2 | X1-1 (VIX), I1-7, X5-5 | Daily prior-close VIX, VIX9D, VIX3M, used only from the next session. | CHANGED: "DO" lowered to STUDY. Cboe terms lean against automated storage (C2 C2-36). Do not poll the delayed-quote JSON (C2 C2-37) | T2: CSVs exist (VIX from 1990; last row 13 Nov) | A free label, but VIX is S&P, not TSLA. | Operator picks: ask Cboe in writing; or FRED VIXCLS (VIX only, a day late, "reprinted with permission", terms unread); or skip. Robots first. Guard: `test_a_vix_value_is_used_only_from_the_next_session`. | S8; robots; no identity | LEDGER M6 | S | Terms breach; IP block | STUDY | Written terms answer. Then record-only. |
| CRASH-3 | R2-2 | Offline basket turbulence (TSLA, SPY, QQQ; 252 sessions). | SURVIVED, low. SPY/QQQ tapes are not on disk (C4 C42) | T3; no TSLA evidence | The one-name version is z squared. | In `research/research_daily.py`, never `engine.py`. Needs daily SPY/QQQ closes first. Guard: `test_a_turbulence_value_uses_returns_before_the_decision_day`. | S2, S5 | R2-2 | M | One more hypothesis | STUDY (defer) | 252 sessions. No money-path reader. |
| CRASH-4 | X4-13, R5-5 | Print "calm regime only" on any verdict with no stress session in its sample. Count stress episodes. Show worst-k sessions, not CVaR, below 100 sessions. | CHANGED: the recorded book holds 1 episode (5-6 Nov); the 33 OPRA sessions hold none | T1: 22 episodes in 8 years. R5-5: a 5% tail holds 1.2 points at n=23 (T4) | A rule learned in calm sessions is untested in a crash. | One text field on each verdict. Stress = the rule frozen in CRASH-10. Guard: `test_a_verdict_with_no_stress_session_says_calm_only`. | S5, S8 | X4-13; LEDGER N1 | S | None | DO | None. Label only. |
| CRASH-5 | X1-4, I1-1(a)(b), X3-3, X2-3, R5-2 (C4 M1; C2 M1-M3) | Per-session report: Webull real-time snapshots, minutes at 370 or more. Event-day check at T-30 minutes: host awake and on AC, fresh `option_book` write, disk. A healthy-day flag. | CHANGED: the 20-21 Oct cause is known. The thin book after 2 Nov is chain refusals, not sleep. "15 of 38 dates" mixes 3 sources: 13 dense Webull days, 9 at 370+ minutes (C4 C38) | T1: `host_gap` n=29; 7,188 lost snapshot-minutes | Every grade and replay reads the book. The next Tesla events (about 2 Jan, 27 Jan 2027) would be lost the same way. | Nightly report from `host_gap`, `chain_summary` and parquet counts, on the read-only dashboard. Operator keeps the Mac on AC with the lid open. Guard: `test_a_session_with_under_370_minutes_is_not_called_complete`. | S2, S6, S7 | earnings-capture-plan 16 Oct (failed) | S | None | DO | None. Alarm only. |
| CRASH-6 | X1-10, I1-2, X5-3, X3-7 | Buy OPRA cbbo-1m and definitions for 20-23 Oct as tier O. Store each event's implied move at T-1 close from now on. | SURVIVED (C2 C2-32) | T1: n=1 event; 14 since Apr 2023 | The only IV-crush case. The 22 Oct reaction window is absent. | Free `get_cost` quote first. About $1.16 (four sessions; guard $1.45; the ledger holds reservation arithmetic, not a bill, C2 M4). Never blend with tier W. Guard: `test_option_tiers_are_never_blended`. | S2, S5; vendor terms (X5-13) | LEDGER N2 | S | Under $2; terms unread | DO | Operator approval. Descriptive only. |
| CRASH-7 | X1-9, X4-13, X5-9 | After CRASH-10 is frozen, buy filtered OPRA for stress dates (2020-03, 2022, 2025-04). Option: ORATS EOD ($199 a month, C2 C2-40; one chain-day per request [NV]). | SURVIVED, defer | T3: LEDGER N1 prices: $0.06-0.28 a session, $2.00 per GiB | Stress episodes are scarce. Money is not. Counted spend $33.00 of $100. | Pre-register. Keep a hold-out. Free quote first. Guard: `test_a_holdout_session_is_never_used_to_choose_a_rule`. | S5, S2 | LEDGER N1 | M | Spend. 93% disk used | STUDY (defer) | CRASH-8 result; budget |
| CRASH-8 | X1-5 | Use the 30 distinct stress sessions on disk (2018-2024). Measure spread, quote age, IV change, fill feasibility against controls. No direction P&L. | SURVIVED | T1: n=30 | The only stress-day option data. It answers cost and fill. | Pre-register. Trigger = `read_shock`. Next-bar fill. Guard: `test_a_shock_study_fills_on_the_next_bar`. | S5 | PRD Phase B | M | Dates spaced by year, pre-2025 | STUDY | Frozen plan. Report only. |

### 4B Detection and tests

| ID | Source IDs | What | Status | Tier, n | Why | How to close (no code) | Rules | Prior work | Effort | Risk | Verdict | Gate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| CRASH-9 | X1-6, I3-8, I3-17e | Add a rarer reading (5% in 10 minutes; 3% in 5) and a normalised one (Lee-Mykland: return over bipower local volatility). Log what open lots did in the next 30 minutes. | SURVIVED | T1: 28 sessions in 8 years. T2: Lee-Mykland finds a jump when it happens, no lead. K for 1-minute data [NV] | The fixed rule fires on 8.5% of sessions in 2026 and 44.3% in 2020. A crash flag must be rare. | Write beside CRASH-1. Compare detection minute and false alarms on the tape. Guards: `test_a_shock_threshold_scales_with_local_volatility`, `test_a_shock_reading_uses_closed_bars_only`. | S5, S2 | PRD A.1. Direction tested dead [as quoted] | M | 28 sessions cluster in 2020, Apr 2025 | STUDY | Record-only. 30 episodes before any use. |
| CRASH-10 | X1-3, X1-17 (shadow) | Freeze a rule first. Example: stress = prior VIX 25 or more (if CRASH-2 clears) or TSLA 10-day vol at or above its 80th percentile. Actions: refuse, or halve the size. Record what each decision would have done. Report blocked winners and blocked losers apart. | CHANGED: "already tested" narrowed (3.8). Live sample is a wash | T1: n=4 trades, 2 days. T2: Cederburg | The two usual protective actions have no evidence here. 30 episodes take about 10 years. | Use `independent_rows`; count episodes. To stop `long_term` buys use `long_term_mode` shadow, never `long_term_enabled` false (CRASH-18). Guard: `test_a_stress_gate_report_lists_blocked_winners_and_blocked_losers_apart`. | S5, S4 (prod pin), S3 | LEDGER M5, M6; VOL-SIZING-OVERLAY | M | Overfitting; about 12 trials | STUDY | 30 episodes, shadow, operator, prod pin |
| CRASH-11 | X1-2, X1-14 | Mark the PRD claim "not reproduced; n = 7-9". Make the volume baseline refuse a window that spans a split. Keep the live feed off. | CHANGED: raw ratio 15.58x (not 22.9x); adjusted 4.25x (not 4.6x); flags 9 and 7 in 1,999 sessions (C4 C06-C08) | T1: 7-9 flags | A "survived" claim drives a built-never-called feature. PR-E has the same artefact (C4 M8). | Edit the PRD and the 28 Oct note. Guard: `test_a_volume_baseline_that_spans_a_split_is_refused`. | S2, S5 | PRD A.2 | S | None | DO (docs, test). Feed: SKIP | None |
| CRASH-12 | I3-13, I2-15, X1-18, I1-16 | Measure held-lot loss on macro days against control days. Confirm the Q4 dates. No flatten. | CHANGED: X1 said SKIP, I3 said STUDY. Resolved as measure only | T1: n=53/73/67 (range), 54/88/83 (gap) | `long_term` rides through FOMC, CPI, jobs. Range rises 1.9-2.9 times; gaps do not clearly rise. | Tag lot-days with CRASH-1's "minutes to next event". Guard: `test_a_q4_event_date_on_a_weekend_is_refused`. | S5, S1 | R17 macro window | S | Low | STUDY (low) | 30 lot-days |

### 4C Protection in a crash

| ID | Source IDs | What | Status | Tier, n | Why | How to close (no code) | Rules | Prior work | Effort | Risk | Verdict | Gate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| CRASH-13 | I3-2, I2-5 (C1 M2, C4 M2) | Count per session the cycles when a held lot's quote is older than 30 s. Record the first fresh bid after each open and its delay. The operator then decides on 300 s entry against 30 s exit. | CHANGED: C1 raised it from "n=1 STUDY". I2-5 (R9 "1,200 s") DROPPED: live limit 300 s, entry-only | T1: 5 Nov 20.4% stale; held-lot fresh share 7-21%; 4 lots, 3 days | In a crash with a dead feed the stop waits. But "hold on a stale mark" also cost (-$54,470 in an exits.py replay, as quoted [NV]). | Compute in the `position_price_snapshot` writer or offline: a test bans any reader of that table (C2 C2-24). Guard: `test_a_held_lot_with_a_stale_quote_is_counted_not_hidden`. | S2, S6 | exits.py F11 study | S | Low | DO (metric). STUDY (rule) | 30 independent opens. Operator. |
| CRASH-14 | X1-7, I3-9 (C4 M7) | Show "CANNOT EXIT" and stop new entries when the underlying has no print for N seconds in session with a lot held, or a fresh Nasdaq halt item exists. Never gate an exit. First check for a Webull status field. | CHANGED: I3-9's "no exit retry while halted" DROPPED (its own risk: a wrong flag blocks a real exit) | T2: LULD plan, FAQ 662. T1: 0 pauses in 13,290 bars | Nothing can be sold in a halt. The flatten leaves 20-30 minutes. | Read-only flag, dashboard line, entry-only rule. Guard: `test_a_halt_flag_never_blocks_an_exit`. | S6, S7 | Parser built (`sources.py:894`) | S-M | False alarm blocks entries | STUDY | Measured latency. Record-only first. |
| CRASH-15 | X1-8 (display), I3-11, I3-12, I3-17(c)(d), I2-7 | Show overnight premium at risk as a share of equity, the gap table, net delta, call/put split. Tag trips overnight or intraday. Write greeks on every entry. Store unreadable vega as None. | CHANGED: X1's "63% of equity" is high. R15 caps cost at 95% of the $2,000 float ($1,900): about 60% of $3,149.80 (float $2,000: C6 F3) | T1: 10 of 12 entries calls. Overnight trips +$259.46 (4), intraday +$1,348.91 (8) [I3, not re-run]. Vega 0.0 on 11 of 72 | A gap hits all lots at once. All are TSLA. | From existing fields. Display only. Guard: `test_an_unreadable_vega_is_none_not_zero`. | S2, S4, S7 | R15 | S | Low | DO | None. No cap yet. |
| CRASH-16 | X1-8 (cap) | The operator names a number for overnight premium at risk. Any cap is a paper dial, pinned low on prod. | SURVIVED (operator) | T4. Worst real gap -14.89% | Cuts upside on the only strategy with a positive record (not significant). | Shadow arm first. Guard: `test_the_overnight_cap_is_pinned_on_a_prod_profile`. | S4 | R15, R21 | S | Cuts winners | STUDY (operator) | Operator. Shadow first. |
| CRASH-17 | I3-1 (C1 M1) | Sell a `long_term` lot on its expiry day, timed to the close, no fresh-bid gate. Do NOT add "refuse entry inside the hold window" (C1 C06). Until then, close by hand before 15:30 ET (12:30 on a half day). | CHANGED by C1: "7 of 12 expire 27 Nov" is false (0 lots open). Latent. The code belongs to chapter 4 (selling and exits) | T2: OCC $0.01 rule; Webull FAQ 10614. T1: 12 lots, 14-21 DTE | One exercised call is about $38,990 (modelled). | Operator check before Mon 16 Nov 09:30 ET: 0 TSLA option positions, 0 working orders in the paper app. Guard: `test_a_long_term_lot_is_sold_on_its_expiry_day`. | S4, S6 | `min_dte_to_hold` (`exits.py:2322-2334`) | S | Edits a live paper path | DO (chapter 4 owns it) | Before 30 Nov or 4 Dec |
| CRASH-18 | C1 M3 | The documented rollback (`long_term_enabled` false) sends every held lot to the shared ladder, and TIME or THETA sells it on the first cycle. `long_term_mode` shadow keeps the lot's exit path. Add this to CLAUDE.md. | NEW | T1: trace (`app.py:11389-11390`; `engine.py:3766-3768`, `4701`; `exits.py:2734-2775`) | The obvious emergency lever dumps the book. | Doc fix, then a test that records the behaviour or a code fix. Guard: `test_turning_long_term_enabled_off_must_not_sell_a_held_lot`. | S4, S6 | LONG-TERM rollback text | S | None | DO | Operator approves the text |
| CRASH-19 | X1-11 | Shadow arm: grade the stop on the stock's move (delta-equivalent). | SURVIVED | T1: n=2 (vega 60% of the loss) | Vega was as large as the 15% target. | Give-back shadow pattern. Guard: `test_a_shadow_arm_cannot_reach_the_live_desk`. | S5, S4 | LONG-TERM-GIVEBACK-SHADOW | S | None | STUDY (low) | 30 stops |
| CRASH-20 | I3-3 | Test one contract at a time which order types the paper account accepts. Then decide arming with the release-before-exit interlock. | CHANGED: a DAY order does not cover an overnight gap (C1 C19) | T1: 26 asleep gaps | Prod cannot rely on a laptop. | Operator runs the test. Guard: `test_a_resting_stop_is_released_before_the_bot_sells`. | S6 | Protective stage built, disarmed | L | Double sell = naked short | STUDY (prod gate) | Measured acceptance, interlock, operator |
| CRASH-21 | I3-15 | No crash fill data exists. Paper stop sells print at or above the limit (median +$4.5, n=10, calm days). Use roadmap stage 2: smallest real size, 30 fills. | SURVIVED | T1: n=10 | Prod fills in a crash are unknown. | Roadmap only. | S4 | REAL-MONEY-ROADMAP | L | Real money | STUDY (prod gate) | 30 real fills |
| CRASH-22 | I3-10, I3-17(b) | Prod only: study a freeze of NEW risk when marked daily loss passes a level. Store the float and reserve beside equity. | CHANGED: trough was pre-open. At 09:30 ET equity was $1,643 against a $2,325.50 peak (-$682.50, 29%). Booked -$360.26 | T1: n=23 exit days. No paper brake would fire | A marked trough could matter at prod's 0.30. Whether the prod halt would have fired: [NV]. | Store the reserve first. Guard: `test_the_float_and_reserve_are_stored_beside_equity`. | S4, S2 | Brake-ordering test | S store, M build | A freeze on a dip can stop the bot at the worst time | STUDY (prod) | Operator. Paper unchanged. |
| CRASH-23 | I3-14, I4-15 | Let only the chain, spot and venue set the ladder level. Keep news health as a separate label. Separate "market closed" from "degraded". | SURVIVED | T1: transitions (2.8) | The five levels are mostly two. | Replay past levels first. Guard: `test_a_news_feed_alone_does_not_set_the_ladder_to_l3`. | S6, S5 | `health.py` | M | Changes live sizing | STUDY | Operator |
| CRASH-24 | X1-12 | Fix five texts. (1) The comment above `drawdown_halt_fraction` says half the float; the value is 0.80 (`config.py:151-172`). (2) CLAUDE.md says "3 trading days"; the code counts calendar days. (3) `engine.py:7385-7389` and `config.py:865` say lots are far out of the money; `long_term` buys about 0.35 delta. (4) The 23 Sep kill-switch denominator note [NV]. (5) The trailing stop is a recorded decision, not a "third PROFIT-TURN difference". | (1)(2) SURVIVED (C4 C25, C26). (3) NEW (C1 M1). (5) CHANGED (C1 C37) | T1: file:line | Wrong comments cause wrong beliefs. | Dated edits only. | S8 | wk-diagnosis 13 Oct | S | None | DO | None |

## 5 Do not do

| Idea | Evidence | Source IDs |
|---|---|---|
| Directional shock trading | Continuation 42.5-47.2% against about 53% needed; fade 57.5% then 52.7% on holdout [as quoted, not re-run] | X1-13 |
| Live pre-market volume feed | Not reproduced (7-9 flags); 30 flags need about 30 years | X1-14 |
| Turbulence gate or flag; sell at next open after a flag | z squared; same set as the 32 biggest days; forgoes +3.0-3.7% | R2-1 |
| HMM or Markov regime switch | One stock, 22 episodes; M5 0 of 10 | X1-15, X4-14, R3-8 |
| Tail-hedge puts or VIX calls | Long premium is already capped at the premium; index puts return below risk-free | X1-16 |
| Live volatility-targeted sizing | Cederburg: no better out of sample | X1-17 |
| Flatten `long_term` before CPI, jobs, FOMC | Gaps not larger (FOMC 60 against 92 bp, n=54); CPI/jobs nights 1.26 times, t 3.18 [as quoted, NV] | X1-18 |
| Logic for market-wide breakers; regime stop widening | Rare and exchange-wide; all 13 exit variants negative (T03) | X1-19, X1-20 |
| Debit spreads as crash protection | Verticals 3.7-5.0 times worse per bp (T04). Chapter 6 (spreads). | X1-21, I3-16 |
| Crash ideas from qlib, vectorbt, quantstats | 0 files with crash logic | R1-11, R4 3.4 |
| Poll the Cboe delayed-quote JSON | Its notice bans auto-extraction | C2 C2-37 |
| "Refuse a `long_term` entry inside the hold window" | Refuses almost every entry | C1 C06 |

## 6 Data to store or add

| Field | Source | Cost | Terms | Storage per day |
|---|---|---|---|---|
| Stress row (CRASH-1), 5- and 10-minute move | Own book, bars, `gex_levels`, spot trail | $0 | None | About 80 KB (T4) |
| VIX, VIX9D, VIX3M daily close | Cboe CSV or FRED VIXCLS | $0 | Cboe conflict; FRED permission-marked, free key | Under 1 KB |
| SPY, QQQ day move | Kept Webull bars (24 sessions each) | $0 | Personal use (text unread) | Exists |
| SPY, QQQ 1-minute tapes | 18 Databento requests, about $2.48 (arithmetic); all 18 cache files missing | About $2.48 | Personal licence | Not needed yet |
| Stale-quote count, first fresh-bid delay | `position_price_snapshot` writer | $0 | None | Under 1 KB |
| Halt state | Nasdaq halt RSS; Webull field [NV] | $0 | Unchecked | Under 1 KB |
| Float and reserve; greeks on every entry | `account_snapshot`, order meta | $0 | None | Under 5 KB |
| Completeness report; implied move at T-1 | `host_gap`, `chain_summary`, parquet, book | $0 | None | Under 5 KB |
| OPRA 20-23 Oct; stress-day history | Databento | About $1.16; $0.06-0.28 a session | Personal licence | About 151 MB a whole session |

## 7 Order of work and dependencies

1. Operator, no code: answer section 8. Keep the host on AC. Check the paper app for 0 TSLA option positions before Mon 16 Nov 09:30 ET.
2. Text and tests (outside market hours): CRASH-24, 11, 18, 4.
3. Record-only: CRASH-5 first (it defines "complete"), then 13, 15, then 1.
4. CRASH-6 after approval. CRASH-17 before 30 Nov (chapter 4 owns it).
5. CRASH-2 after the terms answer. CRASH-9 after CRASH-1.
6. CRASH-10 and 8 after 30 sessions of CRASH-1 rows.
7. Later or never: CRASH-3, 7, 12, 14, 16, 19-23.
No build in market hours without the operator's named authorisation. Each build starts from a brief in `docs/audit/research/`.

## 8 Questions only the operator can answer

1. VIX: ask Cboe in writing (it carries your identity), use FRED, or skip (CRASH-2)?
2. Approve about $1.45 for the 20-23 Oct OPRA window after a free quote (CRASH-6)?
3. How much overnight premium at risk is acceptable? Today it is up to about 60% of equity (CRASH-16).
4. Keep entries at 300 s and exits at 30 s, or study a stale-bid sale (CRASH-13)?
5. Will you keep the Mac on AC with the lid open in session (CRASH-5)?
6. Should a halt flag also block new entries (CRASH-14)? Do you want an unrealised-loss freeze on prod (CRASH-22)?

## 9 Source ID map

| Source ID | Fate |
|---|---|
| X1-1 | SPLIT: CRASH-1 (own data), CRASH-2 (VIX) |
| X1-2 / 3 / 4 / 5 / 6 / 7 | KEPT: CRASH-11 / 10 / 5 / 8 / 9 / 14 |
| X1-8 | SPLIT: CRASH-15 (display), CRASH-16 (cap) |
| X1-9 / 10 / 11 / 12 | KEPT: CRASH-7 / 6 / 19 / 24 |
| X1-13, 15, 16, 19, 20; X1-14 (feed) | DROPPED: section 5 |
| X1-17 | DROPPED live; shadow part MERGED into CRASH-10 |
| X1-18 | DROPPED as a flatten; measure part MERGED into CRASH-12 |
| X1-21, I3-16 | DROPPED; BELONGS TO chapter 6 (spreads) |
| I3-1 | BELONGS TO chapter 4 (selling and exits); tail view KEPT as CRASH-17 |
| I3-2 / 3 / 8 / 10 / 13 / 14 / 15 | KEPT: CRASH-13 / 20 / 9 / 22 / 12 / 23 / 21 |
| I3-9 | MERGED into CRASH-14 (exit gating DROPPED) |
| I3-11, I3-12 | MERGED into CRASH-15 |
| I3-4, 5, 6, 7 | BELONGS TO chapter 4 (selling and exits) |
| I3-17 | SPLIT: (a) chapter 4; (b) CRASH-22; (c)(d) CRASH-15; (e) CRASH-1, CRASH-9 |
| R1-11, R2-1 | DROPPED: section 5 |
| R2-2 | KEPT: CRASH-3 |
| R2-6, R3-8, R3-9, X4-8 | MERGED into CRASH-1 (fill-error drift monitors BELONG TO chapter 7 (learning)) |
| R5-5 / R5-2 | MERGED into CRASH-4 / CRASH-5. R5-12 BELONGS TO chapter 7 (learning) |
| I1-1 / I1-2 | KEPT: CRASH-5 / CRASH-6 |
| I1-7 | SPLIT: CRASH-1, CRASH-2 |
| I1-12, I1-16 | MERGED into CRASH-1 (I1-16 also CRASH-12) |
| I1-3, 10, 11, 17 | BELONGS TO chapter 1 (data) (C2 C2-42: 249 calls take 50-125 s against a 10 s budget) |
| I2-5 | DROPPED as a priority; asymmetry KEPT in CRASH-13 |
| I2-15 | MERGED into CRASH-12 |
| I2-7, I2-9 | BELONGS TO chapters 2 (buying) and 6 (spreads) |
| I4-15 | MERGED into CRASH-23 |
| I4-10, I4-22 | BELONGS TO chapter 1 (data) |
| X2-3 | MERGED into CRASH-5. X2-7, X2-12 BELONG TO chapter 6 (spreads) |
| X3-3 / 7 / 10 | MERGED into CRASH-5 / 6 / 1 |
| X3-5, X3-14 | BELONGS TO chapter 3 (prediction) and chapter 4 (selling and exits) |
| X4-12 / X4-13 / X4-14 | MERGED into CRASH-1 / KEPT as CRASH-4, 7 / DROPPED: section 5 |
| X5-3 / 5 / 9 | KEPT: CRASH-6 / 2 / 7 |
| X5-1, 2, 4, 10, 11, 12 | BELONGS TO chapter 1 (data) (X5-11 calendar probe may help CRASH-12) |
| X5-13 | MERGED into the gates of CRASH-6 and CRASH-7 (vendor terms) |
| C1 M1 / M2 / M3 | CRASH-17 / 13 / 18 |
| C4 M1 / M2 / M7 | CRASH-5 / 13 / 14 |

## 10 NOT VERIFIED

1. Cboe terms for storing VIX values (the text read leans against). FRED VIXCLS terms.
2. A Webull halt or status field. The Nasdaq halt RSS delay.
3. TSLA Tier-1 status. Market-wide breaker length (15 minutes) and 15:25 cut-off.
4. Webull PAPER behaviour at expiry (two pages disagree), in a halt, in a fast market, and for resting stops.
5. Why Webull request time doubled after 2 Nov.
6. The 1- and 5-minute tape windows, the overnight-note figures (Tesla nights 3.8-4.5 times; CPI/jobs 1.26 times; worst overnight -90% of premium), the PRD's 82% and 81%, and the `exits.py` replay costs: none re-run by a refuter.
7. The 23 Sep kill-switch denominator note. Whether float is exactly $2,000.
8. C4 M1's 16:02 ET loop start conflicts with the ledger row (19:36 EDT). I used the ledger.
9. Black-Scholes tables are modelled (T4). Kaminski-Lo, Israelov-Nielsen, Kritzman-Li details are search summaries.
10. Whether the dead-tables guard accepts a new table with a named reader.
