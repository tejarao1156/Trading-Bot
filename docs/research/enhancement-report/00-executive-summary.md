# 00 Executive summary: how to make the TSLA options bot better

Date: Sunday 15 Nov 2026 (markets closed). Report only. No code, setting or ledger row was changed. No profit is promised.

Sources: chapters ch1 to ch9 and challenge reports C1 to C6. [V int] = a read-only check by the integrator; [NV] = not verified. Tiers: T1 own data, T2 primary source, T3 secondary, T4 reasoning. Register IDs (G-nnn): [01-gap-register.md](01-gap-register.md). Plan: [02-roadmap.md](02-roadmap.md). Method: [03-corrections-and-method.md](03-corrections-and-method.md). Words such as "window", "tier" and "fresh bid" are in the glossary, file 03 section (f).

> **In plain words**
> 1. **What the bot did:** 79 paper round trips in TSLA options, 15 Sep to 12 Nov. Net result +$1,149.80.
> 2. **What lost:** the short-hold strategies: 67 trips, -$458.57 (`opening_drive` alone -$693.12 on 62 trips).
> 3. **What made money:** `long_term`: +$1,608.37 on 12 trips in 7 sessions. That is too few trades to prove a skill.
> 4. **What is unsafe now:** 3 dashboard write routes are live behind two public tunnels with no login. A restart at 06:00 ET today loads untested edits. A `long_term` lot has no sale on its expiry day.
> 5. **What to do today:** stop both tunnels or remove the 3 routes; decide about the working tree before 06:00 ET; then read section 2.

---

## 1 The bottom line

1. The real record is 79 Webull round trips (15 Sep to 12 Nov), net +$1,149.80 after $9.20 of fees. `long_term` made +$1,608.37 on 12 trips, 9 independent windows, 7 sessions (4 to 12 Nov), in one fall and one rebound of TSLA. Without `long_term`, the other 67 trips lost -$458.57. The one-sided sign-flip p is 0.078 (7 sessions). Edge: **not shown** (T1; C6, C3 C66).
2. `opening_drive` lost -$693.12 on 62 trips. Its 35 windows mix two data tiers (14 delayed, 21 real time). Neither tier reaches the floor of 30. t is -1.91, uncorrected. A random-time buyer loses $4.58 a trade. Entry skill: **not shown** (T1; C6 C3, C4; LEDGER T02).
3. Money grew +$1,078 net of $1,000 of deposits, but the time-weighted return is -3.6%. The same record reads Sharpe 0.085 to 3.18 by the unit you pick. Per session it is 0.20 with a standard error of 0.18: not different from zero (C6 F4, C5 C58).
4. No tested direction signal covered its cost: 0 of 11 survived on 1,173 sessions (LEDGER T01). Only the size of the move has skill: HAR-RV beats a 21-session intraday-RV baseline (Holm p 0.0008, n = 1,172). That baseline is similar to, not the same as, the bot's 21-day close-to-close window (C4 C41). The live macd_cross up-cross rate (26 of 34) is an unexplained, gated subset; all crosses give 50.0% (ch3; C4 C37).
5. Biggest risks. All are latent today, because 0 lots are open (C1 C02). (a) A `long_term` lot has no expiry-day sale: one exercised call is about $38,990 of stock, 12.4 times equity (modelled). (b) The written rollback (`long_term_enabled=false`) sells every held lot at once. (c) On 10 to 12 Nov the `long_term` stop could see a fresh bid on only 7% to 21% of cycles, and the bot still bought 3 lots.
6. More risks. Three dashboard POST routes are live now on the running process (checked 15 Nov before 03:43 ET). They are not committed, and CLAUDE.md section 7 does not list them. Two public tunnels expose the dashboard with no login (review R-01, R-03). A restart runs at 06:00 ET every day; the next is Sun 15 Nov (R-02). One disk holds all the evidence; the newest ledger copy is from 11 Nov. Host absence (asleep, logged out) or a venue halt caused 65.8% of lost option-book minutes and lost the only earnings window (21 Oct) (C2 2.5).
7. Biggest opportunities are measurement, not edge: a per-session completeness report, decision-time capture with unknown as None, an as-of settings history, a backtest built from our own parts, and `long_term` graded on its own exit.
8. Cheap data wins: OPRA quotes for the lost 20 to 23 Oct window cost about $1.16 (ch1 DATA-6). Chain refusals caused 31.9% of lost minutes; a time-budget fix could recover up to that share (ch1 DATA-3). A higher Webull rate cap does not (C2-28).
9. The five outside repos: SKIP all as dependencies. Keep five design ideas only (ch9).
10. Confidence: six refuters tested 382 claims. 270 held, 79 held in part, 19 were refuted, 14 could not be checked. Nobody could check Webull paper behaviour at expiry, at a halt or for multi-leg orders.

---

## 2 CHECK THESE NOW

All times are Eastern (ET). Each item is an operator action. The choice is the operator's; this report changes nothing. Items 1 and 2 are due first.

| # | What | Why | By when | Evidence |
|---|---|---|---|---|
| 1 | Two public tunnels (cloudflared pid 1095, ngrok pid 12584) forward to the dashboard port 8787. The dashboard has no login. It now serves 3 write routes (`api.py:12822, 12832, 12838`), among them a manual-close sell request and the `long_term` Apply route. Choose one: stop both tunnels, or remove the 3 routes. Do not hold a `long_term` lot while both are true. | Anyone with a tunnel URL can send a sell request for a held lot, or apply a `long_term` setting. The 127.0.0.1 bind gives no protection through a tunnel. The exposure is latent only because 0 lots are open and 0 proposals are "proposed". | Now; at the latest before Mon 16 Nov 09:30 | Review R-01, R-03 (`ps`; `api.py:194, 4414`; GET gives 405 on both write paths, 404 on a made-up path); G-106, G-002 |
| 2 | A launchd job restarts the bot at 06:00 ET **every day**, weekends included [V int: `plutil`, 03:47 ET, no weekday key]. The next restart is **Sun 15 Nov 06:00 ET**. It loads every edit made since the 16:02 ET start on Sat 14 Nov (for example `api.py` 23:54, `app.py` 23:51). Do **not** revert the whole tree. Copy it first. Then either commit it through the merge gate, or remove only the 3 routes and the widened guard test. | 53 modified and 18 untracked files [V int, 03:02 ET] run live with no merge gate. A whole-tree revert discards them and cannot be undone. CLAUDE.md section 7 does not record the routes. | Before Sun 15 Nov 06:00 | Review R-02, S-10; C1 M4, C24; G-002, G-109 |
| 3 | In the Webull paper app, confirm 0 TSLA option positions and 0 working orders. | The ledger shows 0 open lots, but the venue is the authority (CLAUDE.md section 6). Venue positions are [NV]. | Before Mon 16 Nov 09:30 | C1 rec 1; ch4 Q1 |
| 4 | To stop `long_term`, use `python -m tbot.storage.config_sync --set 'long_term_mode="shadow"'`. It acts on the next cycle; no restart. Do **not** use `long_term_enabled=false`. | `enabled=false` hands held lots to the shared ladder; TIME or THETA sells them on the first cycle. `mode=shadow` stops entries and keeps the exit (`engine.py:2360-2369`). The value is JSON, so the quotes are needed (`config_sync.py:1209-1212`). | Now, and in CLAUDE.md text | C1 M3, C07; review S-09; ch4 SELL-04 (G-001) |
| 5 | Rehearse a manual close now: `python -m tbot.ops.manual_close SYMBOL --dry-run`. Until an expiry-day sale exists, close any `long_term` lot by hand on its expiry day. Start by 14:00 (11:00 on a half day). If no fill by 15:00 (12:00 on a half day [T4]), close the lot in the Webull app, then reconcile the ledger before the next restart. | No exit rule sells on expiry day. A manual close needs a quote, and on 10-13 Nov the chain refused 80-92% of in-session cycles. Manual close was never used live (0 rows). A live rehearsal would sell a real lot early. | Rehearse now. Exposure from Mon 30 Nov (if listed [NV]) or Fri 4 Dec. Half days 27 Nov and 24 Dec close 13:00 (calendar library). | C1 M1, C45; review S-07, S-08; ch4 SELL-01 (G-019) |
| 6 | Keep the Mac on AC power with the lid open in every session. | 24 of 26 asleep gaps were lid closed on battery; `caffeinate -dim` does not stop that. The 19-22 Oct gap (65.4 h) lost the only earnings window. | Every trading day | C2 M3; ch1 DATA-5 (G-004) |
| 7 | Each morning, check that the chain answers. If a lot is held and the chain refuses most cycles, think about `long_term_mode=shadow` to stop new entries. | On 10-13 Nov in-session snapshots were 30, 81, 71, 32 (198 to 311 on 2-9 Nov). Request time doubled against a 10 s budget; why is [NV]. | Every trading day until G-046 is decided | C1 M2; C2-11; ch2 BUY-5; ch4 SELL-05 |
| 8 | Copy the ledger and research files to a second disk now. | No scheduled backup; newest ledger copy 11 Nov. 0 of 305 research notes are in git. The settings rows in Postgres are not backed up either (G-110). | This week | C2-19, C3 M6; ch1 DATA-20 (G-006) |
| 9 | Ask for the W3 and M3 harness code to be copied out of the two session transcripts. | The code behind LEDGER W3 and M3 lives only there; a cleanup could prune it. | This week | C3 C51; ch8 BT-10 (G-007) |
| 10 | Do not raise `SNAPSHOT_REQUESTS_PER_60S` because of the Webull changelog. | The limiter never bound; our key's class is unproven; a 429 opens a 900 s breaker. | Standing | C2-27, C2-28; ch1 DATA-4 |
| 11 | Confirm the Q4 Tesla dates. `events.py` lists deliveries on Sat 2 Jan 2027 ("cannot be right"); earnings 27 Jan 2027 is unconfirmed. | The `long_term` event flatten reads these dates and acts 3 calendar days before: from Wed 30 Dec 2026 for the 2 Jan entry. | Deliveries entry: decide before Tue 29 Dec 2026. Earnings entry: before Wed 13 Jan 2027. | C1 C43; review S-11 (`long_term_exits.py:158-171`; `events.py:532`); ch4 SELL-10 (G-024) |
| 12 | Before any Databento purchase: get the free `get_cost` quote, and answer the questionnaire as a natural person. | A wrong answer may trigger the $2,000 OPRA Category 1 fee. | Before any buy | C2-34, C2 M4; ch1 DATA-24 (G-028) |
| 13 | Do not read the 13 Nov option-book folder point-in-time until its weekend writer is found. | A weekend writer re-recorded Friday's snapshot; duplicates rose from 272 to 575. | Before any replay of 13 Nov | C6 M2, C2 M8; ch1 DATA-19 (G-013) |

---

## 3 By topic

### 3.1 Buying ([ch2-buy.md](ch2-buy.md))

| Part | Text |
|---|---|
| Where we are | Only `long_term` buys; the other three strategies are in shadow. Every buy is 1 lot at the ask. `long_term` pays an $18.33 spread a contract; `opening_drive` paid $2.76 (ch2 2.1, 3.2; C1 C07; C6 M4). |
| | `long_term` +$1,608.37 on 9 windows in one regime. `opening_drive` -$693.12; it is locked out by `earned_confidence` since 29 Oct (n=31, 10 wins) (ch2 3.1; C3 C25). |
| | Entries fill 67% (`long_term`) to 77% (drive) since 28 Sep. The cause of misses is unknown (C6 A8). |
| Most important gap | An entry accepts a book up to 300 s old. A `long_term` stop needs a bid at most 30 s old (C1 C12, C15). |
| | On 10 to 12 Nov the four held lots had a usable bid on 7%, 17%, 16% and 21% of cycles. The bot bought 3 lots on 12 Nov (C1 M2). |
| | No `long_term` entry rule checks the 3-day event-flatten lead; R17 blocks deliveries for only 30 minutes (ch2 BUY-12; review S-12). |
| Do first | Measure the blind share per lot offline (G-016). |
| | Store full greeks, IV, quote age and features on every entry; unknown is None (G-018). Name the set and tier in every count (G-010). |
| | Write and sign a `long_term` stop rule: metric, floor 30 windows, second regime, action = `mode=shadow` (G-040). |
| Do NOT | Add an IV, VIX, skew, sizing or model gate. Use Kronos, an LLM or news to buy (ch2 section 5). |
| | Re-enable the drive through the earn-back override on today's data. Use passive limits to save spread (LEDGER T02, N3). |

### 3.2 Selling ([ch4-sell.md](ch4-sell.md))

| Part | Text |
|---|---|
| Where we are | `long_term` exits at +15%, -20%, 45 days or 3 days before an event, each on a fresh bid. The shared ladder is idle for real orders (ch4 2.4; C1 M1). |
| | No exit reason has 30 windows. TIME exits lost -$444.04 on 26 trips. Every replayed exit rule was negative (ch4 3.1; C1 C27; LEDGER T03). |
| | Seven of eight real-time stops overshot by 1.4 to 2.7 points (one by 8.8). The 10 Nov stops came from IV drift, not price (ch4 3.2; C1 C16; C4 C19). |
| Most important gap | No expiry-day sale for `long_term` (latent; earliest 30 Nov or 4 Dec) (C1 C01, M1). |
| | The written rollback dumps held lots. The `long_term` STOP is offered 3 ticks under the bid, not 6 (not must-fill) (C1 M3; ch4 SELL-09). |
| | No order survives a dead process; a DAY stop would not cover a gap (C1 C19). |
| Do first | Fix the rollback text (G-001). Close by hand on expiry day until the fix ships. |
| | Build the expiry-day sale, timed from the close, must-fill, no fresh-bid gate; live before Mon 30 Nov (G-019). |
| | Decide the must-fill set with it (G-020). |
| Do NOT | Refuse `long_term` entries whose expiry falls inside the hold window: it refuses every pick of 45 DTE or less. |
| | Tune stops or targets on 12 to 14 lots. Put give-back or trend on `long_term` below 30 lots (shadow cut 3 of 3 winners). |

### 3.3 Predicting ([ch3-predict.md](ch3-predict.md))

| Part | Text |
|---|---|
| Where we are | No tested direction signal covered its cost: T01 0 of 11 on 1,173 sessions; W3 upper bounds 3.6 to 5.1 bp against a 15 bp cost; a 24-feature model 0.5019 against a 0.5051 base (ch3 3.1; LEDGER T01, W3). |
| | Size has skill: HAR-RV beats a 21-session intraday-RV baseline (Holm p 0.0008, n=1,172). That baseline is similar to, not the same as, the bot's 21-day close-to-close window. Options already price size (ch3 3.5; C4 C41). |
| | Kronos was worse than "no change" (34.0% and 43.0%). Jev has 5 views; the panel has 0 verdicts (C4 C44; C3 C24). |
| Most important gap | macd_cross up-crosses grade 26 of 34 (76.5%) on the Webull tier. The live rows pass a data-quality gate; ungated crosses hit 41.5% (ch3 3.3; C4 C37, M3). |
| | The cause is [NV]. No option P&L test exists (ch3 3.3). |
| | The displayed magnitude band is never graded (ch3 section 2, row 3). |
| Do first | Re-detect every MACD cross offline and compare with the live subset (G-032). |
| | Freeze and hash the up-cross rule; count only new readings (G-049). |
| | Grade the band (G-033). Record a size forecast beside each decision (G-051). |
| Do NOT | Build another price-only direction model, deep net or RL label. |
| | Invert Kronos or mean_reversion. Treat the up-cross rate as a trade rule. |

### 3.4 Market crashes ([ch5-crash.md](ch5-crash.md))

| Part | Text |
|---|---|
| Where we are | The shock reading only records. At 2% in 10 minutes it fires on 24.3% of sessions, so it is not a crash flag (C4 C03; C1 C09). |
| | Nothing warned before 5 Nov (TSLA -10.77%, prior VIX 16.61). VIX flags raise the odds of a big day 1.3 to 3.0 times and give no direction (C4 C10, C15). |
| | A VIX-25 gate on the 12 real trades would remove 4 trades worth +$29.46: a wash (n=4) (C4 C18). |
| Most important gap | The holes are operational: a dead loop has no stops; 20.4% of quotes were stale on 5 Nov; nothing reads a halt (ch5 3.6, 3.7; C4 M2, M7). |
| | A -20% stop is not a bound in a gap (modelled: a 0.35-delta call loses 81% on a -10% gap) (C4 C27; T4). |
| | No stress state is stored, so no regime can be tested later (ch5 CRASH-1). |
| Do first | Per-session completeness report and an event-day alarm (G-005, G-004). |
| | One stress row per cycle from own data (G-043). "Calm regime only" label on every verdict (G-029). |
| | Read-only display of overnight premium at risk (G-030). |
| Do NOT | Trade shock direction. Build a turbulence gate, an HMM switch, tail-hedge puts or live volatility-targeted sizing. |
| | Flatten `long_term` before CPI, jobs or FOMC (day gaps 0.7 to 1.3 times controls). |

### 3.5 Option spreads, both meanings ([ch6-spreads.md](ch6-spreads.md))

| Part | Text |
|---|---|
| Where we are | Multi-leg: the adapter refuses any order with more than 1 leg. The only multi-leg record (S4 shadow) has 56 rows and 0 valid rows (C4 C51, C52; ch6 2.2). |
| | Debit verticals cost 4.2 to 6.4 times more friction per unit of delta at 1 to 3 DTE (C4 C49; X2 reported up to 7.5). Condors: credence 12%, 0 surviving cells (LEDGER T09b). |
| | Bid-ask on single legs is known and gated by R3 and R6. `long_term` pays six times the drive's spread (ch6 2.3; C6 M4). |
| Most important gap | S4 opens at 00:00 ET and on weekends, so there is no clean forward data (ch6 2.2; C4 M10). |
| | Webull does not say how a net credit is signed, how fills split or how a combo closes. Paper behaviour is unknown (C4 C58). |
| | R4 returns OK for any spread: a spread has no delta check (ch6 2.1, `rules.py:405-441`). |
| Do first | Repair and label S4; add a read-only reader (G-014). |
| | Operator paper probe: a 2-lot read-back and a vertical preview, bot stopped (G-023). |
| | Report entry cost by strategy (G-060). Then an offline single-versus-vertical twin (G-083) and wide verticals for `long_term` (G-078). |
| Do NOT | Debit verticals for quick-profit holds; calendars; a live condor; spreads as crash cover. |
| | Passive or mid-limit entries to save spread (-$5.11 a trade, LEDGER N3). |

### 3.6 Self-learning ([ch7-learn.md](ch7-learn.md))

| Part | Text |
|---|---|
| Where we are | One live adaptive action in 10 weeks: `earned_confidence` locked out `opening_drive` (about 830 refusals to 13 Nov: C3 C25 counts 831; a text match on "opening drive's 0.19 is below" gives 828 [V int]). |
| | Tuner: 9 rows, all "insufficient". Candidates: 0. Auto-promotions: 0. Model books: 0 (C3 C22-C24). |
| | Strategy Lab: 547 closes, -$15,265.66 (-$10,619.15 on 19 distinct streams). No book has 30 windows (C3 C17, M4). |
| Most important gap | Gates are weaker than CLAUDE.md says. The 5-trade gate passes a zero-mean candidate 3% to 8% of the time, 34% for a ladder-shaped payoff (about 1% at today's live win rates) (C3 C01-C06). |
| | Eligibility counts rows, not windows (119 rows = 24 windows). Candidate thinning favours quick winners (C3 C27, M1). |
| | A dormant path lets a model-sourced number reach a live setting, including `long_term`, which places paper orders. The nightly auto-apply and the new dashboard Apply route both skip a `source` check. Today no caller writes such a row (C3 M2; review R-04). |
| Do first | Refuse any `source='model'` proposal on every apply path (G-021, now P0). One pessimistic resolver (G-047). |
| | Operator decides the 5-trade gate before any strategy leaves shadow (G-041). |
| | Count windows, not rows; keep tiers apart (G-010, G-011). |
| Do NOT | Learn direction, entry thresholds or exits from 24 to 54 windows. |
| | Replace the floor with N_eff; add more LLM layers; copy Sortino, smart Sharpe or ruin metrics. |

### 3.7 Backtesting ([ch8-backtest.md](ch8-backtest.md))

| Part | Text |
|---|---|
| Where we are | Many replay files exist. None runs one strategy from signal to fee. `Backtester.run` has no caller outside its test. `controlled_replay` is INVALID (V4, V7 not run) (ch8 2.1; C3 2B). |
| | Data: 13 dense real-time sessions, no 20 to 21 Oct book, no stress day, no multi-week replay (ch8 3.5; C2-07). |
| | Statistics: the trial registry counts N=86 for the Lab only (C3 C64). |
| Most important gap | No end-to-end engine and no as-of state (no settings history) (ch8 4A; C2-41). |
| | Metric units are wrong: Sharpe per trip times sqrt(252); drawdown base defaults to $2,000 (13.7% to 60.3% on the same trips) (C1 C22, C25; C5 C60). |
| | The W3 and M3 harness code lives only in two transcripts (C3 C51). |
| Do first | Copy the harness now (G-007). Build the as-of reader and settings log (G-042). |
| | Reproduce the 43 complete real trips (G-054). Then the engine in phases, `opening_drive` family first (G-056). |
| | Fix metric units (G-044, G-035, G-052) and harden the registry before any sweep (G-053). |
| Do NOT | Adopt qlib, FinRL, vectorbt, ML4T or quantstats as an engine. Run Optuna or CPCV on 40 sessions. |
| | Add a "run" button to the dashboard. Open the sealed final tape year. |

### 3.8 Data we store ([ch1-data.md](ch1-data.md))

| Part | Text |
|---|---|
| Where we are | Ledger: 57 tables, 262 MB. Option book: 44 folders, about 6.37 million rows (the count moves on weekends; see CHECK 13). Bars, Lab journal, 22 GB Databento cache (ch1 2.1; C2-01, C2-03). |
| | The book holds 6,462 of 13,650 possible in-session snapshots (47.3%). Only 13 sessions reach 300 minutes (C2-04, C2-07). |
| | Decision-time capture is thin: 66, 74 and 0 feature rows; greeks on 4 of 12 `long_term` entries (C3 X4-12; C1 C38). |
| Most important gap | Two causes of the thin book: host absent or venue halted in October (65.8%), chain refusals in November (31.9%) (C2 2.5). |
| | No settings history. One order event per order. "No partial fills" is false (15 multi-lot exits booked 1 lot each) (C2-41; C6 A5, A7). |
| | One disk, no backup. Missing vendor greeks are stored as 0.0 (C2-19; C2 M11). |
| Do first | Power and event-day check (G-004). Completeness report and chain request log (G-005). |
| | Backups (G-006). Unknown is None and full features on every entry (G-018). |
| | Settings history and as-of reader (G-042). |
| Do NOT | Put learning tables into the Postgres mirror (free tier 500 MB [T3]; news alone 204 MB). |
| | Quote refuted numbers: "$31 to $50", "settled $32.03", "$1.60 per GB", "disk 26%". |

### 3.9 Data we need ([ch1-data.md](ch1-data.md) section 6)

| Part | Text |
|---|---|
| Where we are | Own data first: chain request log, settings changes, context row, `long_term` forward marks, order lifecycle. All cost $0 (ch1 section 6). |
| | Bought data: Databento guard counts $33.00 of $100. OPRA quotes held for 30 historic and 34 sessions of 2026, none after 9 Oct (C2-17, C2-18, C2 M12). |
| | No source here has a measured edge. New data buys measurement, not profit (X5 F48). |
| Most important gap | The design allows holds up to 45 days. Real lots lasted 0.1 to 69 hours, because the +15% and -20% exits hit fast. At today's rate, 30 windows take about 14 trading days, all in one regime (review R-05; ch2 BUY-2). |
| | Bought history is the fast route only for month-long holds or for a second regime. It costs $55 to $81, not "$31 to $50"; the guard may count $67 of $67 room (C2-33). |
| | The 20 to 23 Oct earnings window has no option price (C2-12). |
| Do first | Buy 20 to 23 Oct OPRA, about $1.16 (reserve $1.45), after a free quote and approval (G-027). |
| | Decide multi-week history only after a quote, a disk plan and a frozen test that needs a second regime (G-073, G-028). |
| | VIX only from a source whose terms allow storage (G-058). |
| Do NOT | Poll the Cboe delayed-quote JSON (auto-extraction "STRICTLY PROHIBITED"). |
| | Add Level 2, a second live OPRA stream or order-flow feeds. Raise the Webull cap to fix the book. |

---

## 4 The five repos: final verdicts

| Rank | Repo | Verdict | Take (written by us) | Leave | Confidence |
|---|---|---|---|---|---|
| 1 | quantstats (Apache-2.0) | BORROW IDEA | Session-unit Sharpe with SE; money beside time-weighted return; mean-form ulcer; CVaR only at 100+ sessions | The library: five wrong or misleading metrics | Medium |
| 2 | ML4T book repo (code MIT) | BORROW IDEA (method) | Excursion study design; paired rollout gate; leakage-channel tests | Library code (Python 3.14 only; off-by-one excursion window) | Medium |
| 3 | qlib (MIT) | SKIP (weak idea) | As-of reader rule (unknown time gives None); label equals fill | Engine (long-only, no expiry); rank-IC; no purge by default | High on SKIP |
| 4 | vectorbt (Apache-2.0 + Commons Clause) | SKIP (weak idea) | Reason codes for every order attempt; sweep protocol | Same-bar fills, zero fees, 365-day year; copy no source | Medium-high |
| 5 | FinRL (MIT) | SKIP | Lesson: the best of 5 agents by Sharpe is mostly noise | RL sets size (breaks CLAUDE.md s3); turbulence; ensemble broken at HEAD | High |

Keep all five out of `pyproject.toml` and `uv.lock` (G-017). In `docs/research/research.md`, 14 first-scan statements need correction, plus one more found in stage 2 (G21 in ch9; register G-008).

---

## 5 How sure we are

### 5.1 Challenge results by report

| Report | Area | Claims tested | Confirmed | Partly | Refuted | Unverifiable |
|---|---|---|---|---|---|---|
| C1 | Money path and safety | 45 | 32 | 6 | 6 | 1 |
| C2 | Data | 44 | 26 | 11 | 5 | 2 |
| C3 | Learning and statistics | 73 (+23 DO premises: 18, 3, 0, 2) | 56 | 13 | 2 | 2 |
| C4 | Prediction, crash, spreads | 60 | 41 | 14 | 2 | 3 |
| C5 | Outside repos (+20 first-scan statements: 14 wrong, misleading or overstated) | 77 | 64 | 9 | 1 | 3 |
| C6 | Ledger and headline numbers | 83 | 51 | 26 | 3 | 3 |
| **All** | | **382** | **270** | **79** | **19** | **14** |

No refuter found a MONEY-class error. SAFETY items with traced paths: the expiry gap, the blind exit, the rollback trap and the 06:00 restart (C1); the dormant model-to-setting path (C3 M2); the dead loop and stale quotes on stress days (C4). These paths are latent because 0 lots are open. The stage 4 review then found two items that are **live now**: the 3 write routes on the running process, and the two public tunnels with no login (R-01, R-03). Their exposure is latent only because 0 lots are open and 0 proposals are "proposed".

### 5.2 What the challenge corrected

The largest corrections:

1. 0 lots are open, not 7 (C1 C02).
2. R9 is 300 s, not 1,200 s (C1 C12).
3. The floor claim pooled two data tiers (C6 C3, C4).
4. "No partial fills" is false (C6 A7).
5. The Webull cap does not fix the book (C2-28).
6. The W3 and M3 code is not gone (C3 C51).
7. The SPY and QQQ tapes are missing (C4 C42).

The top 30 are in file 03. The stage 4 review added 36 fixes; file 03 section (g) lists them.

### 5.3 Honest limits

- Nobody could verify Webull **paper** behaviour at expiry (two Webull pages disagree), at a halt, for multi-leg orders, or for the 15 multi-lot exits.
- Markets were closed, so no claim was checked on a live session. The running bot already serves the 3 write routes (GET gives 405, review R-01). Whether a POST works through a tunnel was not tested.
- Samples are small and from one calm regime. Every t-value is uncorrected. Literature is from abstracts. Some costs are T4 arithmetic.
- We cannot be "100% sure". Each number carries a source ID and a tier. File 03 lists what is open.

---

## 6 Corrections to what the assistant told the operator earlier

| Earlier statement | Right statement | Evidence |
|---|---|---|
| "7 of 12 `long_term` lots expire 27 Nov, about $40,000 of shares" (urgent alert) | Wrong as a present risk. All 12 lots closed 4-12 Nov; 0 are open; no new lot can take 27 Nov (min DTE 14). The code gap is latent: from Mon 30 Nov or Fri 4 Dec, one exercised call would be about $38,990 of stock (modelled). | C1 C02, M1 |
| First scan of 14 Nov (`docs/research/research.md`) | 14 of its 20 checked statements are wrong, misleading or overstated. Main ones follow. | C5 section 2.6 |
| Borrow a rank-IC check and a signal-lag check from qlib | Wrong. qlib's IC is across many names per date; for one name it is NaN. qlib has no lag check, only a `shift=1` habit. | C5 C06, C07 (G01) |
| "MAE/MFE is not stored; record it first" | Wrong as a plan. 2,319 path rows on 14 lots are stored. No MAE or MFE value is computed. An offline study is the step. | C2-24, C5 C72 (G09) |
| FinRL turbulence as a "weak" regime idea | Tested and dropped. For one name it is z squared: 32 TSLA flags, the same days as the 32 biggest moves. | C4 C31-C33 (G05) |
| ML4T options study "reads like a same-session fill" | Wrong. It decides at the Friday close and fills at the next session close. | C5 C75 (G11) |
| ML4T gives "audit tools we lack"; borrow Sortino, ulcer, CVaR, smart Sharpe | Overstated and misleading. Our deflated Sharpe equals the notebook form. Sortino reads 2.6 times Sharpe on our record; smart Sharpe drops the sign; CVaR needs 100 sessions. | C5 C68, C59, C51 (G10, G19) |
| "SPY and QQQ tapes are held" (stage 1, X3 F1; not one of the 20 first-scan statements) | Bought for about $2.48, but all 18 cache files are missing. | C4 C42 |
| Sharpe figures (-7.68 on 35 trips, -6.137 on 56, +2.23 on 80) | The unit is wrong (per trip times sqrt 252). Today: drive 63 trips -6.87; all 80 trips +2.23; the sign depends on the sample. By unit the record reads 0.085 to 3.18; per session 0.20 (SE 0.18). Only a ranking reads it, so the defect is latent. | C5 N2, C58; C3 C61 |
| "35 independent windows pass the floor; 2.3 standard errors" | 35 = 14 delayed + 21 real-time windows, each below 30. t is -1.91, uncorrected. | C6 C3, C4 |
| First issue of this package: "commit or revert the working tree before the 06:00 restart on Mon 16 Nov"; "the routes go live at that restart" | The 3 routes are live now. The restart runs every day; the next is Sun 15 Nov 06:00 ET. Two public tunnels expose the page with no login. Do not revert the whole tree: copy it, then commit through the merge gate or remove only the 3 routes and the guard-test change. | Review R-01, R-02, R-03, S-10 |
| First issue: "`long_term` holds for weeks; 30 windows need about 120 weeks forward" | Real lots lasted 0.1 to 69 hours. At today's rate 30 windows take about 14 trading days, in one regime. Bought history helps only for month-long holds or a second regime. | Review R-05 |
