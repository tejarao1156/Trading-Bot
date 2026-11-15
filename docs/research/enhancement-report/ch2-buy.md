# Chapter 2: BUYING. How the bot decides to buy, what the record shows, and every gap

Date: Sunday 15 Nov 2026. Report only. Nothing in the repo or ledger was changed. No profit is promised.
Tags: [V] verified (source named). [NV] not verified. Source codes: `I2:F4` = report I2, finding F4. `C6:C3` = refuter report C6, claim C3. Own query = I ran `sqlite3 -readonly` or `python3 -I` on `~/.trading-bot/tbot.sqlite3` today. Tiers: T1 measured in our data, T2 primary source or paper, T3 secondary, T4 reasoning. Challenge status: SURVIVED, CHANGED, NEW, DROPPED. Code paths are under `src/tbot/` in the repo root (the path holds "https:").

## 1 Answer first

1. Only `long_term` buys today. The other three strategies are in `shadow` mode. [V config_cache.json; C1:C07; dry_run is false, C1:C08]
2. No buy rule has a measured edge. `opening_drive`: 62 Webull trips, 35 independent windows, -$693.12, t = -1.9 (uncorrected). The 35 windows mix two data tiers: 14 delayed, 21 real-time. Neither tier reaches the floor of 30. [V C6:C3, C6:C4; own query]
3. `long_term` made +$1,608.37 on 12 trips, 9 independent windows, 7 sessions, t about 2.0 (uncorrected). It covers seven sessions, 4 to 12 Nov: one fall and one rebound of TSLA. Its direction rule is unproven at that horizon. [V own query; C4:C17; LEDGER credence 5%]
4. The largest new buy-side hole: entries may use a quote up to 300 s old, but a `long_term` lot's stop acts only on a bid under 30 s old. On 10-13 Nov the stop could act on 7-21% of cycles while the bot bought 3 lots. [V C1:C12, C1:M2; app.py:5256; exits.py:596]
5. Cheap, safe work: fix the record labels (BUY-1), write the `long_term` stop rule (BUY-2), store full features on every entry (BUY-13), refuse entries inside the event-flatten lead (BUY-12), retire six dead Lab books (BUY-20). Do not add IV, VIX, skew, sizing or model gates (section 5).

## 2 How it works today

### 2.1 Live mode and last fill per strategy [V]

| Strategy | Mode | Last real fill | Evidence |
|---|---|---|---|
| opening_drive | shadow; also self-demoted | 29 Oct 2026 | config_cache.json; C3:C25 (831 refusals to 13 Nov) |
| macd_rsi | shadow | 28 Oct | config_cache.json; C6:C9 |
| signal_desk | shadow | 18 Sep | config_cache.json; C6:C9 |
| long_term | act (paper orders) | 12 Nov | boot log 14 Nov 16:03; C1:C07 |

`long_term_mode` is a settings row re-read each cycle (app.py:11314-11323). A row edit flips the mode with no restart. [V C1:C07]

### 2.2 The buy decision per strategy [V]

| Part | opening_drive | macd_rsi | signal_desk | long_term |
|---|---|---|---|---|
| Trigger and side | Move from the official open at least 0.15%; window 09:31-15:30; follow the move: up = call, down = put (`shadow_learning/compute/opening_drive.py:1157`) | Closed 5-minute bar: RSI(14) at most 30, MACD histogram under zero and turning up = call; mirror = put; ignored if ADX(14) under 20 (config.py:1627-1637) | Five readings plus a mirror of each; acts at confidence 0.33 (`signal_desk.py:123`) | Same 0.15% rule, own copy, on a closed bar at most 3 bars old, 09:31-15:30 (`paper_trading/compute/long_term.py:122-132, 253-349`) |
| Contract pick | `select_contract` (`compute/contract_selection.py:752-913`): hard filters first, then nearest expiry, then highest abs delta (lines 912-913) | Same, `min_dte` 5 (app.py:7060) | Best-ranked affordable row (app.py:8550-8610) | DTE 14-90, delta 0.08-0.65, spread at most 5%, OI 200+, cost at most $1,000, not held; then expiry nearest 28 DTE, then delta nearest 0.35 (long_term.py:397-452) |
| Volatility checks | Rich-expiry skip (band 0.09), decay at most 130% a day | Rich-expiry skip | Volatility applied in ranking | None. Only R10 sees the IV curve |
| Confidence | Prior 0.55 (opening_drive.py:301), replaced by `earned_confidence` (app.py:6474); gate `confidence < act_threshold and not override` (app.py:6491-6496) | Constant 0.55 | Reading strength, chart cap | None. Intent carries no confidence (app.py:7285-7350) |
| Size | 1 lot, `sized_for_level(1, level)` (app.py:6689) | 1 lot (app.py:7114) | 1 lot | 1 lot, `quantity=1` (app.py:7350) |

Other facts [V]:
- The 21 rules run in this order (`risk/rules.py:1394-1416`): R13, R8, R12, R9, R3, R1, R2, R4, R5, R6, R7, R10, R11, R17, R18, R15, R16, R14, R20, R21, R19. Account state is recomputed for every candidate (CLAUDE.md section 4).
- R3: spread at most 5% of mid, OI at least 200, long-leg mid at least $0.50 (rules.py:350-403; config.py:412-413). No rule or picker reads `bid_size` or `ask_size` (grep of `risk/`, `compute/`, `paper_trading/` and `shadow_learning/compute/` finds none; sizes appear in the book recorder, held-watch ticks, the exit requote, the simulator and replays).
- R6 cost gate: friction at most a quarter of the target; effective ceiling $3.00 a contract for shared strategies (`risk/cost_gate.py:200-240`). `long_term` is judged only against its own 15% target (cost_gate.py:230-232; rules.py:546-547). So a `long_term` entry may pay far more friction than the $3.00 line.
- `long_term` also uses: its own $1,000 per-contract ceiling in R2 (rules.py:268-274), R16 exemption (rules.py:945), R20 (10 fires a day), R21 ($2,000 open-cost envelope). `news_cluster_enabled` is false; R19 (model may only lower) is off.
- R17: earnings are a full blackout from 3 days before to 1 day after. Deliveries are blacked out only from the release minute for 30 minutes (rules.py:1215-1222; events.py:415-416). `same_day` mode ended with `SAME_DAY_AUTHORISED_THROUGH` 22 Oct 2026 (events.py:890, 940), so the next report gets the full blackout.
- R9: the effective chain-age limit is 300 s, not 1,200 s. The boot clamp is `min(row, WEBULL_ENTRY_MAX_AGE_S)` (app.py:5256, 10036-10038). [V C1:C12; I2:F16(4) corrected]
- Entry order: marketable limit at the ask, short deadline, re-proposed next cycle if cancelled. The requote helper `_requoted` serves exits (engine.py:5218-5251); I found no entry requote [NV, negative search].
- In the chart-cap rule (`compute/conviction.py:102,144-175`) the cap is min(0.35, 0.80 x 0.33) = 0.264 when orders can leave the process. With `dry_run` false, chart-carried readings cannot reach the 0.33 bar. [V I2:F3(ii), now resolved by C1:C08]

### 2.3 Live, shadow or idle [V]

| Component | State |
|---|---|
| Chart regime, GEX view, volatility surface | Live compute; reach an order only through shadow strategies' filters |
| earned_confidence | Live. It stopped the drive (n=31, wins 10, lower bound 0.186) |
| Kronos forecast (`compute/kronos_forecast.py`) | Built, never constructed. Replay 34.0% and 43.0% direction right; worse than "no change" (I2:F12; C4:C44) |
| Jev, panel, council, daily review | Shadow. 5 Jev views; 0 panel verdicts (I2:F13; C3:C24) |
| News clusters | Recorded; path off; 90% UNCLASSIFIED (I2:F13) |
| Strategy Lab | Shadow. 27 live books, 21 traded (C6:G6) |
| IV-inverse sizing overlay | Record only. 249 `long_term_sizing_overlay` rows; reference IV fixed at 0.50 (`learning/shadow.py:283-330`) |

## 3 What the evidence says

### 3.1 The real record by strategy [V own query; C6]

Recorded tier, Webull fills 15 Sep to 12 Nov, net of recorded fees. Windows use the repo sweep (`learning/shadow.py:1341`).

| Set | Trips | Windows | Net | Mean per trip | t on windows (uncorrected) |
|---|---|---|---|---|---|
| opening_drive, all Webull | 62 | 35 | -$693.12 | -$11.18 | -1.91 |
| of which delayed book, entries before 28 Sep | 26 | 14 | -$232.80 | -$8.95 | -0.67 |
| of which real-time book, from 28 Sep | 36 | 21 | -$460.32 | -$12.79 | -2.08 |
| opening_drive, `complete`-status subset (a data filter, not the record) | 35 | 20 | -$408.20 | -$11.66 | -1.78 |
| long_term, all | 12 | 9 | +$1,608.37 | +$134.03 | +2.00 |
| long_term, `complete`-status subset | 7 | 6 | +$1,024.04 | +$146.29 | +1.89 |
| signal_desk (tag mean_reversion), 18 Sep only | 4 | 2 | +$228.67 | +$57.17 | no claim |
| macd_rsi, 28 Oct | 1 | 1 | +$5.88 | n/a | no claim |

Notes [V]:
- I2:F4 said 35 windows "pass the floor" and "2.3 standard errors". Both are refuted. The 35 pool two tiers (CLAUDE.md section 5), and 2.3 mixed a 56-trip mean with n=35 (C6:C3, C6:C4). I2's fee total $7.20 is $7.12 (C6:C1).
- Never join "35 trips / 10 sessions" and "7 trips / 4 sessions" (the `complete` subsets) with "62 trips" and "12 trips on 7 sessions" (C6:C6, C6:C8, C6:M6).
- The 6 trips of 22 Sep are bot-issued theta exits after a venue incident, not manual closes (C6:C15). One simulator trip (-$65.08, 14 Sep) is excluded.
- `long_term`: 10 of 12 entries were calls. The two 5 Nov puts earned +$324.72; the week's gain is mostly calls bought into a rebound (C4:C17). Entries had 14-21 days to expiry (C1:C06; own check of the OCC symbols), not the 28-day target.
- `opening_drive` by side (56-trip set): 15 calls, 0 wins, -$395.72, 9 windows; 41 puts, 14 wins, -$214.68, 28 windows. By entry hour ET: 09h 17 trips (mean -$5.23), 10h 12 (-$16.03), 11h 9 (-$15.78), 12h 6 (-$14.95), 13h 6 (-$10.79), 14h 2 (+$1.88), 15h 4 (-$9.11). Every cell is under 30 windows: no claim (I2:F5; C6:C11).
- The drive's null: a random-time buyer lost -$4.58 a trade; the bot's real-time trips -$19.85; follow minus fade -9.4 (CI -32 to +12). Entry skill is undetectable, not excluded. [V LEDGER T02: 691 simulated trades, 9 real-time sessions]

### 3.2 Cost and fills at entry [V]

- Mean entry spread: `opening_drive` $2.76 a contract (62 entries); `long_term` $18.33 (12 entries, median $17.50, range $10-$25, 1.1%-3.4% of price paid). Six-fold difference. [V own query; C6:M4]
- `long_term` entries in the first 20 minutes (n=5) paid a mean $21 spread; later ones (n=7) $16.4. Description only. [own query]
- Fees are $0.114 a round trip for the drive and $0.14 for `long_term`. The spread is the cost. Fees before 5 Oct are modelled, not venue-recorded (C6:E2).
- Entry fill rate, real-time book from 28 Sep: drive 36 of 47 (77%); `long_term` 12 of 18 (67%). Delayed book: 26 of 72 at Webull (C6:A8). Cause of the misses: unknown. Entries are always 1 lot (C6:A4).
- "No partial fills" (I2:F8) is refuted. 15 filled exit orders asked for 2 or 3 contracts and each booked one contract per fill, 18-29 Sep (C6:A7, C6:M1). Whether the venue split them is [NV].
- Paper flatters about $1.70 a trip; the loss shows at the mid: -$19.18 a trip (LEDGER T06, 26 trips).

### 3.3 Quote freshness and the 10-13 Nov outage [V]

- Entry age limit 300 s; `long_term` exit fresh-bid limit 30 s (target, stop, event and max-hold sales; expiry, unpriceable and manual closes need none; the shared ladder's stop acts on any bid or mark; C1:C15). Chain age in session: p99 about 10-11 s (C1:C13).
- The chain reader refused 356, 308, 316 and 357 in-session cycles on 10-13 Nov. Cause: request latency doubled (0.19 s to 0.38-0.48 s) against a sequential 10 s budget. The 60-per-60-s limiter did not bind. Host sleep was not the cause on those days. (C2-09, C2-11)
- The `long_term` exit read a fresh printed bid on only 24 of 334 (7%), 51 of 296 (17%), 48 of 294 (16%) and 37 of 176 (21%) in-session cycles for lots 390C, 405C, 410C and 415C. The oldest quote was 3,512 s. [V C1:M2]
- On 5 Nov, 20.4% of quotes (delta 0.25-0.45, DTE 7-32) were over 30 s old; 9 Nov 16.1%; calm days 0.0-0.1% [V C4:M2].
- The bot bought three calls on 12 Nov inside this outage. The latest recorded quote for two of them was 6.3 s and 6.5 s before the fill (the third lot has no postmortem quote row). So the entry rule worked as written; the exit side could not see the lots. [own query on `trade_postmortem.entry_gap_s`; C1:M2]
- I3:F26's -$728.50 trough was at 08:30 ET, not the 09:30 open; at 09:30 ET it was -$587.50 (C1:C18).

### 3.4 Candidate funnel and Strategy Lab [V]

Lab and shadow P&L are modelled. They are never blended with the ledger (CLAUDE.md section 5).

- Drive shadow rows allowed by the rules: 119 graded, 27 wins, 24 windows, 15 sessions, mean -$17.18; tiers mixed (59 delayed, 6 Nasdaq, 54 Webull). `rich_lifted`: 612 rows, 515 wins, 5 windows, 3 sessions. Refused-by-confidence rows: 64 graded, 12 windows. (C3:C10, C3:C29)
- Shadow P&L is a hold-to-horizon sale at the bid with no ladder and no fee (`learning/shadow.py:1110-1224`; C3:C07). The "+$3,004 modelled" on the refused rows (I2:F9) was not re-derived by any refuter [NV], and 4 days, 12 windows is not a finding.
- Lab: 29 books in the journal, 27 in the registry, 21 traded live. 547 closes, net -$15,265.66. No live book has 30 windows (live max 21). The 547 closes are 373 distinct trades; design effect about 2.2. (C6:G4, C6:G6, C6:G9, C3:C13, C3:C15)
- The best book `K0946_call` (n=19, +$652.66, t 0.97) has a put twin `K0946_put` (n=20, -$1,237.44): a pair with opposite signs follows the tape of those days (I2:F17; I4:F3).
- Six books never opened a trade: F_macd and mirror, G_neggamma and mirror (2,248 beats each), J_rsimacd_loose and mirror (230). G_neggamma needs momentum and short gamma; momentum has no down leg. GEX was negative in 1,307 of 6,643 Webull snapshots, so the gate did open. The idea was never tested (C4:C40).

### 3.5 Signals [V]

- `signal_reading`, 5-minute horizon, windows: macd_cross 56 of 92 (61%); mean_reversion 77 of 161 (48%); conviction 35 of 72 (49%); momentum 33 of 65 (51%) (C6:G10). `negative_gamma` has 0 rows.
- macd_cross is a lead, not a finding. Found after looking at 4 tags (8 with mirrors); uncorrected p about 0.04, about 0.15 after 4 tags (I2:F10). A clean re-detection of all MACD crosses gives 50.0% up (n=84) and 48.8% down (n=82). The 31 of 96 up-crosses that have live rows hit 77.4%; the other 65 hit 41.5%; Fisher p about 0.03. The live rows are gated by chain data quality 0.60 or more (C4:C37, C4:M3).
- Momentum and conviction readings never point down (263 and 293 rows, all "up"). (C4:M4)

### 3.6 Outside sources (abstract level, T2/T3)

- Retail buyers prefer cheap weekly options with a 12.6% average spread and lose on average (Bryzgalova, Pavlova, Sikorskaya, J Finance 2023; X3:F25). This agrees with the R3/R6 cost gates.
- Option quotes carry no information beyond the stock (Muravyev, Pearson, Broussard, JFE 2012; X3:F14). Option-implied predictors are cross-sectional, weekly or monthly, and decay (McLean, Pontiff: 26% lower out of sample; X3:F12, F14).
- ml4t's cost-vs-premium method matches ours. Its level (11.84% of premium for stock options) does not transfer; TSLA single legs cost 1.7%-4.3% of mid and our binding cost is theta (R3:§3.9; X2:F11).
- Opening-range breakout (Sharpe 2.81) is a stock-portfolio working paper with no option spreads (Zarattini et al.; X3:F17).

## 4 Gaps and enhancement points

Verdict key: DO = build or fix. STUDY = measure or decide first. SKIP = do not do. All rows are paper only, shadow first, nothing adapts below 30 independent windows. None promises profit.

| ID | Source IDs | What | Challenge status | Tier and n | Why it matters | How to close it (no code) | Rules touched | Prior work | Effort | Risk | Verdict | Gate before it may act |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BUY-1 | I2:F4-F7; C6:C1-C8, C13, C15, M6, M7 | The buy record is quoted with mixed sets and a wrong t | CHANGED (I2 "35 windows pass the floor" refuted) | T1; 62 trips, 35 windows (14+21), t -1.91 | A pooled floor claim breaks the tier rule | Name the set in every count; show era split and window count beside every real-trip headline; print t on windows as "uncorrected". Files: `research/metrics.py` `compute_metrics`; record panel in `web/api.py`. Guard: `test_a_floor_claim_never_pools_two_data_tiers` | s5 tiers, floor; s8 | C6 section 5 | S | none | DO | none (report only) |
| BUY-2 | I2-2; I4-23 | No written forward test and stop rule for `long_term` | SURVIVED; CHANGED: the action must be `long_term_mode` shadow, never `long_term_enabled` false | T1; 12 trips, 9 windows, 7 sessions, one regime; credence 5% | At 1.5 windows a day, 21 more windows take about 14 trading days (to about 4 Dec), all one regime | Before more trades write: metric (mean net per independent window), floor 30, a second-regime condition, and the action if the lower bound is at or under zero. The action is `long_term_mode`=shadow: it stops entries and keeps the exit path. `long_term_enabled`=false sells every held lot at once (C1:M3). Operator signs | s4 LONG-TERM; s5 | long-term-strategy.md; long-term-signal-audit.md (5-day momentum null, n=100-167) | S | low | DO | Operator signature; 06:00 daily restart runs the working tree (C1:M4) |
| BUY-3 | I2-1; I1-4 | `long_term_prediction` rows are graded at a 1-hour hold; the strategy exits at +15%/-20%/45 days | SURVIVED; CHANGED: a 45-day replay is impossible on a 6-week book, so grade forward at fixed trading-day marks and replay only inside the 44 folders | T1; 699 rows all `hold_hours` 1.0; 652 graded, mean -$24.76, 40 windows; 17 allowed, +$200.88, 9 windows (C6:G3) | The only acting strategy is judged on a question it never asks | Add a graded column "own-exit net" by replaying `paper_trading/risk/long_term_exits.decide` on the recorded book (`research/option_book_replay.py`); add fixed-day marks (1, 2, 3, 5, 10...). Keep 1-hour rows as a labelled tier; never blend | s5 point-in-time, tiers | LEDGER: no multi-week backtest possible; C1:C40 (display only) | M | low | DO | Read-only |
| BUY-4 | I2-3; I4-15; C6:G15, M3; C3:C33 | The learning record counts 2 `long_term` lots; the ledger has 12 | CHANGED: 10 of 12 lessons are impaired by rule; only 4 are closed-market stamps; the 2 counted lots are the 5 Nov puts; `long_term` reads no confidence, so no order effect | T1; 12 lots | A reader sees 17% of the record | Add a count check that names the cause per lot ("market closed", "chain outage"); owner chapter 7 | s5 degraded periods | C6:M3 (3 pre-ledger lessons) | S | low | STUDY | none |
| BUY-5 | I2-5; I2:F16(4); I3-2; I4-10; C1:C12, C14, M2; C4:M2 | Entry may use a 300 s quote; the stop needs a 30 s bid. Outage-day entries | CHANGED: I2-5 as written (R9 is 1,200 s) is refuted; the real gap is the asymmetry (C1 rec 3). NEW: C1:M2 | T1; 4 lots 10-13 Nov: exit-visible 7%, 17%, 16%, 21%; 3 entries 12 Nov | A lot can open when its own stop cannot act on 79-93% of cycles | Step 1: per lot, compute "exit-visible share" (cycles with a fresh printed bid) from `position_price_snapshot` (exists, 2,319 rows). Step 2: shadow-record a feed-health entry test (open lots' exit-visible share, chain refusals in the last 30 minutes). Step 3: operator decides entry max age (300 s now) and whether the test refuses. Files: `app.py:5256`; `engine.py` account state. Guard: `test_an_entry_was_allowed_when_no_open_lot_could_be_sold_on_a_fresh_bid` | s2 fresh data; s6 degraded mode | none on the entry side | S record; M gate | refuses entries on bad-feed days (intended) | STUDY | Operator decision; 30 sessions of the record |
| BUY-6 | I2-8; R1-10; I1-14; X3-11 | Size at touch is not a gate | SURVIVED (grep confirms no size read in rules or pickers) | T1; 17 unfilled real-time entries (11 drive, 6 `long_term`); sizes stored 100% for in-band Webull rows since 28 Sep (I1:F4) | Cause of 23-33% misses unknown | Join each unfilled entry to the recorded displayed size and the next-cycle price. Revisit at 30 misses. Add no size gate: 1 lot is far below displayed size [T4]. Depth and trade prints: skip | s2 unknown is None | entry-fill-rate-2026-10-13.md (a miss costs a cycle) | S | low | STUDY; SKIP the gate | 30 misses |
| BUY-7 | I2:F8, F15; X2-2; I1-6; I4-21; X5-7; C6:A7, M1 | Multi-lot orders, order lifecycle and entry re-pricing are unmeasured | CHANGED ("no partial fills" refuted for exits) | T1; 15 filled exit orders of 2-3 lots booked 1 per fill, 18-29 Sep | A multi-lot order may be mis-sized or half-filled | (a) Read the Webull replies for those 15 orders. (b) Operator paper probe: one 2-lot single-leg order read back (X2-2). (c) Lifecycle timestamps (chapter 1 owns). (d) One-cycle-delay twin for shadow entries (chapter 8 owns). (e) Independent NBBO cross-check of fill quality (X5-7; chapter 1 owns the vendor choice) | s2 unknown is None; s4 limit orders | LEDGER N3, T06 | S | paper only | STUDY (probe: DO) | Operator approves probe |
| BUY-8 | I2:F7; X2-9; R3-9; R3:§3.1, §3.9; C6:C13, C14, M4 | Entry cost differs six-fold by strategy and is reported with wrong labels | CHANGED (fee share is 0.06% of traded notional, not "0.5% of gross turnover") | T1; 62 and 12 entries | `long_term` friction is judged only against its own target | Report per strategy: spread dollars, friction as a share of the target, entry hour. Add a drift monitor on spread and `touch_residual` (R3-9). No new gate | s4 cost gate; never loosen | T04, T06, N3 | S | none | STUDY (report) | none |
| BUY-9 | I2:F5, F15; I1-17; LEDGER T04 | Entry timing and time of day | SURVIVED | T1; every hour bucket under 30 windows; T04 modelled: carry plus friction $12.7 at 09:35, $3.1 at 12:00 | Mornings cost more; no bucket proves an edge | Store entry clock and spread percentile on every entry. Do not add a clock rule. Pre-market bars (I1-17) only after 30 windows exist for any use | s5 floor | entry-time-of-day.md (58 trips); T04 | S | over-fit | SKIP the rule; STUDY the record | 30 windows per bucket |
| BUY-10 | I2:F15; X3-9; LEDGER T05 | Skew and term structure at entry | SURVIVED | T1; n=8 sessions (below floor: insufficient, not refuted) | R10 has a front-IV kink test (rules.py:783); no skew metric | No new trial. At n=30 with Holm over 8, the smallest detectable rank correlation is about 0.60 (C4 PR-F), so a null is certain. Optional: compute 25-delta skew offline from the book, display only | s5 | T05, W3 | S | trial inflation | SKIP | n/a |
| BUY-11 | I2-10; X3-4; X5-9; X5-6; C4:C41, C19 | IV level, IV rank, and the 21-day volatility input | CHANGED: the HAR gain is for an intraday-RV baseline, not the bot's close-to-close input | T1; W3 n=1,172 p 0.0008; forecast error 11-13 vol points vs a -0.7 gap (T08, CI -3.8 to +1.7); 11 recorded entry IVs 39.6%-56.0%; two 10 Nov stops lost $116.6/$108.3 to vega (IV 47.5 to 43.6, n=2) | TSLA shows no measured variance premium; a buyer still carries vega | Record only: store HAR next-day variance and the 21-day figure beside each decision. Operator decides on bought history (free ThetaData EOD from 2023-06; ORATS $199, EOD to 2007; C2-40 prices confirmed). No gate | s3 code computes; s5 | W3 T-A/T-E; T08 | S-M | cost; over-fit | STUDY | 30 independent decisions; terms check [NV] |
| BUY-12 | I2-15; I1-16; I3-13; X3-7; X1-10; X5-3; C1:C43, C44; C4:M1 | Event proximity | NEW (this writer, code only): R17 blacks out deliveries only for 30 minutes from release, but the `long_term` exit flattens 3 calendar days before any Tesla earnings or deliveries date. R17 does read event dates for entries (earnings window; deliveries 30-minute window), but no `long_term` entry rule checks the 3-day flatten lead (corrected by the stage 4 review, S-12) | T4 plus code [V]: rules.py:1209-1222; events.py:415-416; engine.py:3820-3836; long_term_exits.py:158-171; grep finds no entry check of the lead. No live instance yet | A lot bought inside the lead is sold next cycle: one full round-trip spread (about $18 at the mean entry spread) plus fees, for no exposure. If no fresh printed bid exists the flatten waits (HOLD) and the lot rides into the event | (a) Replay the event calendar against the entry window; if confirmed, add an entry refusal "no `long_term` entry inside the flatten lead" with guard `test_a_long_term_entry_inside_the_event_flatten_lead_was_refused`. (b) Operator confirms Q4 deliveries (2 Jan 2027 is a Saturday, flagged) and earnings (27 Jan 2027, unconfirmed) and replaces the entry in place (events.py:531-539; I2's lines 467-468 are stale). (c) Macro windows stay entry-only: flattening before CPI, jobs or FOMC is not supported (X1-18, t 3.18 under 3.3). CLAUDE.md says "3-trading-day"; code counts calendar days (C1:C44) | R17, R10; s1 calendar | INDEX-event-calendar.md | S | adds refusals only | DO (a, b); SKIP (c) | Operator approves (a) |
| BUY-13 | I3-17; I1-18; X4-12; R3-8; C1:C38 | Entry-time features are stored for few real entries | SURVIVED | T1; greeks in order meta for 4 of 12 `long_term` entries, in the postmortem for 5 of 12; vega 0.0 in 11 of 72 reads as a measurement | Nothing can be sliced by IV, delta or spread at entry | Write full greeks, IV, quote age, spread, spot move, minutes to event and regime tag on every real entry from the quote object in hand. Unknown is `None`, never 0.0. Files: `_long_term_intents` (app.py:7285), `_opening_drive_intents` (app.py:6299). Guard: `test_a_missing_vega_is_none_not_zero` | s2 unknown is None | `long_term_decision_features` (74 rows), `shadow_decision_features` (66) | S | none | DO | Record only |
| BUY-14 | X1-1, X1-3; I1-7; X5-5; R3-8; C4:C10, C18; C2-37 | No market or stress state beside any decision; no regime filter for buying | CHANGED: lift is 1.3-3.0 (not 1.8-2.0) and applies to big days, not losses; a VIX 25 gate would have blocked 4 trades, net +$29.46 (sign unknown); Cboe auto-extraction is prohibited by the repo's own source note | T1; 22 VIX-25 episodes in 8 years; 2 live shock days | Stress days are rare; 30 independent stress episodes cannot accrue | Record a stress tag from own data (prior-close range percentile from bars; ATM IV; front vs next IV gap from the book). External VIX only from a source whose terms allow storage [NV]. No gate | s5; s8 terms | M5, M6 (regime and context: 0 survivors) | S-M | terms | DO (record); SKIP (gate) | Terms check |
| BUY-15 | I2-7; I3-11 | Correlated simultaneous lots | SURVIVED (C1, C6 confirm) | T1; 9 Nov 395C+400C both stopped, -$195.13 and -$165.13 = 66% of stop losses (-$545.39); 12 Nov 405C/410C/415C cost $1,795 of the $2,000 envelope; 10 of 12 entries calls | The picker blocks only the same OCC (long_term.py:446); R15 counts lots | Record cluster id (direction + expiry), net delta and vega each cycle. Decide a cap only after 30 windows. Guard: `test_two_neighbour_strikes_on_one_expiry_share_a_cluster_id` | R2, R15, R21 | none | S | low | STUDY | 30 independent windows |
| BUY-16 | I2:F15; I2-14; X1-17; I3-14 | Sizing method | SURVIVED | T1; all 158 Webull fills are +-1 lot (C6:A4) | Sizing is 1 lot by design. `sized_for_level` floors at 1 (compute/decision.py:841-870), so the L3 "half size" changes nothing for one lot. The overlay floors at 1.0 and uses an arbitrary 0.50 anchor | Keep the overlay record-only. Do not size by volatility (X1-17: out-of-sample no better than unmanaged) | R2, R14 | `learning/shadow.py:283-330` | none | none | SKIP | n/a |
| BUY-17 | I2:F3; I2-6; X3-1; C4:C37, M3, M4; C1:C07, C08 | What must be true before `macd_rsi` or `signal_desk` buys again | SURVIVED F3 (dry_run false now verified) | T1; macd_rsi 1 trip; `macd_rsi_bar` 908 rows, 17 days, 11 signals, 1 filled; desk chart cap 0.264 under the 0.33 bar | A shadow strategy can be switched on by one settings row | Write the gate per strategy before any switch: 30 independent real-time windows, a second regime, a stop rule. macd_cross stays shadow: the 77% up-cross rate is unexplained (owner chapter 3) | R19; s5 | M1-M6 (0 survivors) | S | low | STUDY | Operator signature |
| BUY-18 | I4-7; I4-20; I2:F9; C3:C25, C30, C31 | The opening-drive earn-back route cannot open, and rests on fixed constants | SURVIVED | T1; demoted since 29 Oct (n=31, wins 10, Wilson 0.186-0.499); 66 refused rows carry another tag; break-even 0.70, base rate 0.50, `hypotheses_tested`=1 fixed | The route back reads a frozen record | Decide: grade the refused-candidate rows as their own labelled tier after the shadow-P&L fix, or retire the route. T02 says entry skill is undetectable, so finishing it may not be worth it | s5 floor 30, 5 days, 80% | DRIVE-EARN-BACK (11 Nov) | S | low | STUDY | 30 windows plus a hand-set override |
| BUY-19 | I2-11, I2-12, I2-13 | Kronos, LLM and news as buy inputs | SURVIVED | T1; Kronos 34.0% and 43.0%; 5 Jev views; 21,266 clusters, 90% UNCLASSIFIED | Idle code is not a feature, but these have no edge | Keep unwired (owner chapter 3) | s3 | T10; kronos-shadow.md | none | spend, false trust | SKIP | n/a |
| BUY-20 | X3-2; I4-9; C4:C40; C6:G6, G9; C3:C13, C15 | Six Lab books never opened a trade; the Lab roster text is stale | CHANGED: reason is the conjunction (momentum has no down leg), not "never exercised" | T1; 2,248 beats each (4 books), 230 (2 books) | They add trials and no evidence | Retire the six, or redesign each as a new pre-registered trial with a trigger that can fire. Update CLAUDE.md "24 hand-authored" to 27 live, 21 traded | s5 trial count | `shadow_learning/research/lab.py:1082-1085` (E_meanrev retired 12-13 Nov; C6:G6) | S | low | DO | Operator |
| BUY-21 | I2:F6; X2-6; C1:C06; X2:F16 | `long_term` buys 14-21 DTE, not 28; the $1,000 cap decides | NEW (C1:C06; own check) | T1; 12 entries; 20 sessions: median single leg at 17-45 DTE and delta 0.30-0.65 is $1,702 | The "2 weeks to a month" design is run at its short end | Report realised DTE and delta against target per entry. Operator decides: raise the cap, accept 14-21 DTE, or study wide verticals (owner chapter 6) | R2, R21; s4 | taxonomy C1 | S | thin sample | STUDY | Operator |
| BUY-22 | R1-6 | Contract choice test: rank IC over affordable contracts | SURVIVED (C5 RC2: keep as a separate idea) | T4; 33 real-time weekdays, 13 dense | Tests contract choice alone | Offline script on the recorded book; scores fixed before outcomes; unit is the session | s5 | T04 (240 cells, none positive) | S-M | likely null | STUDY | Pre-registration |
| BUY-23 | X3-8; C4 PR-E | Opening-range breakout gated by relative volume | CHANGED: split-adjust volume; measured sd 181 bp (not 150); MDE about 35 bp; 43 weeks of forward data | T3; 279 of 1,997 sessions qualify | Could only remove fires | Pre-register and hash; fixed fill at the next bar | s5 | H08, W10 | S | adds a trial | STUDY (low) | Registration |

## 5 Do not do

| Idea | Evidence |
|---|---|
| Debit verticals for quick-profit holds | About 4x-7x the friction per unit delta at 1-3 DTE (X2:F11 says 4.8-7.5; C4:C49 says 4.2-6.4). R6 pass by delta band: vertical 26%/8%/2%/0%, single 73%/39%/13%/4% (levels move by session, direction holds, C4:C48). Credence 3% (T04) |
| Refuse `long_term` entries whose expiry is inside the hold window | Would refuse every pick of 45 DTE or less (C1:C06). I3-1's entry half is DROPPED |
| An IV-rank, VIX or skew gate | No TSLA premium (T08); forecast error swamps the gap (W3); VIX 25 gate sign unknown, n=4 (C4:C18); null certain at n=30 (C4 PR-F) |
| Wire Kronos, an LLM or the news path into a buy | Worse than "no change"; 0 usable verdicts (I2:F12, F13; T10) |
| Directional shock trading | 316 detectors found no direction (X1-13) |
| Volatility-targeted or Kelly sizing | X1-17; one lot is the design |
| Passive resting limits to cut friction | -$5.11 a trade, 25 of 33 sessions negative (N3) |
| Re-enable the drive through the earn-back override on today's data | 62 trips, t -1.9; T02 |
| Raise the Webull request cap to fix the thin book | Latency vs a 10 s budget binds, not the cap (C2-28 REFUTED) |
| Order-flow, depth or trade-print feeds | Seconds-horizon, contemporaneous (X3-11; I1-13, I1-14) |
| Trust the macd_cross up-cross rate | Clean re-detection 50.0% (C4:C37) |
| Quote `complete` subsets or pooled windows as the record | C6:C7, C6:C8 |
| Calendar spreads, diagonals, new direction models, adaptive gates below 30 | X2-8; X3-12; I4-23 |

## 6 Data to store or add for buying

| Field | Source | Cost | Terms | Storage a day |
|---|---|---|---|---|
| Quote age at decision and at fill, every real entry | decision-time quote object | none | n/a | under 1 KB |
| Full greeks, IV, spread, spot, move, entry clock | same | none | n/a | about 200 B an entry |
| Exit-visible share per lot | `position_price_snapshot` (exists) | none | n/a | none new |
| Displayed size at fill, next-cycle price for unfilled entries | option book (exists) | none | n/a | none new |
| Stress tag (range percentile, ATM IV, front-next IV gap) | own bars and book | none | n/a | about 40 KB (T4, per cycle) |
| Minutes to next Tesla event; event id | calendar (git-ignored CSVs) | none | n/a | about 20 B a decision |
| Cluster id, net delta, net vega of open lots | book, ledger | none | n/a | about 100 B a cycle while held |
| HAR next-day variance beside the 21-day figure | bars | none | n/a | small |
| IV history (EOD) | ThetaData free tier or ORATS $199 | $0-$199 | terms [NV] | small |
| External VIX family | FRED or Cboe | $0 | Cboe forbids auto-extraction (C2-37); FRED [NV] | small |

## 7 Order of work and dependencies

1. Now, text only: BUY-1, BUY-20, BUY-12(b). No dependency.
2. Record-only capture: BUY-13, BUY-14, BUY-15, BUY-5 step 1. They need the recorder to run on full sessions (chapter 1: the 10-13 Nov cause is latency, C2-11).
3. Offline studies on existing data: BUY-3, BUY-8, BUY-6, BUY-21, BUY-22.
4. Operator decisions: BUY-2 (stop rule), BUY-5 (entry age), BUY-7 (probe), BUY-11 (history), BUY-18, BUY-21.
5. Gates only after 30 independent windows and a second regime: BUY-5 gate, BUY-12(a), BUY-15 cap.
Pace: `long_term` needs 21 more windows (9 now): about 14 trading days, to about 4 Dec, if the 1.5 windows a day hold, and all in one regime. The drive's real-time tier has 21 windows and gains none while it is in shadow.

## 8 Questions only the operator can answer

1. Do you sign a written stop rule for `long_term` (BUY-2): which metric, which floor, and which second regime?
2. Should an entry be refused when open lots cannot be sold on a fresh bid (BUY-5)? Should the entry age limit fall from 300 s?
3. May we run one 2-lot paper order read-back (BUY-7)?
4. Raise the $1,000 cap, accept 14-21 DTE, or study wide verticals (BUY-21)?
5. Retire the six dead Lab books (BUY-20)?
6. Buy or fetch IV history (BUY-11)? Who confirms the Tesla dates in January (BUY-12)?
7. Finish the drive earn-back route or retire it (BUY-18)?

## 9 Source ID map

| Source ID | Fate |
|---|---|
| I2-1, I2-2, I2-3, I2-5, I2-7, I2-8 | KEPT as BUY-3, BUY-2, BUY-4, BUY-5, BUY-15, BUY-6 |
| I2-4 | BELONGS TO chapter 6 (VRP shadow defect) |
| I2-6 | BELONGS TO chapter 3 (macd_cross audit); buy side in BUY-17 |
| I2-9 | BELONGS TO chapter 6 (venue probe); buy side in BUY-7, BUY-21 |
| I2-10 | MERGED into BUY-11 (SKIP as a gate) |
| I2-11, I2-12, I2-13 | MERGED into BUY-19 (SKIP) |
| I2-14 | MERGED into BUY-9, BUY-16 (SKIP) |
| I2-15 | MERGED into BUY-12 |
| I1-1, I1-8, I1-2, I1-9, I1-10, I1-21 | BELONGS TO chapter 1 (BUY-5 depends on I1-1) |
| I1-3, I1-19 | BELONGS TO chapters 1 and 7 |
| I1-4 | MERGED into BUY-3 |
| I1-5 | BELONGS TO chapter 4 |
| I1-6 | MERGED into BUY-7 |
| I1-7 | MERGED into BUY-14 |
| I1-11, I1-12 | BELONGS TO chapter 1 (the book's delta band 0.02-0.70 holds the picker's 0.08-0.65) |
| I1-13, I1-14 | MERGED into BUY-6 (SKIP) |
| I1-15 | BELONGS TO chapter 3 |
| I1-16 | MERGED into BUY-12 |
| I1-17 | MERGED into BUY-9 |
| I1-18 | MERGED into BUY-13 |
| I1-20 | BELONGS TO chapter 6 |
| I3-1 | BELONGS TO chapter 4; entry half DROPPED (C1:C06) |
| I3-2 | BELONGS TO chapter 4; linked to BUY-5 |
| I3-3 to I3-10, I3-12, I3-15, I3-16 | BELONGS TO chapters 4, 5 and 6 |
| I3-11 | MERGED into BUY-15 |
| I3-13 | MERGED into BUY-12 |
| I3-14 | MERGED into BUY-16 |
| I3-17 | MERGED into BUY-13 (items c, d); rest chapter 4 |
| X1-1, X1-3 | MERGED into BUY-14 |
| X1-10, X1-18 | MERGED into BUY-12 |
| X1-13 | MERGED into section 5 |
| X1-17 | MERGED into BUY-16 |
| X1-2, X1-4 to X1-9, X1-11, X1-12, X1-14 to X1-16, X1-19 to X1-21 | BELONGS TO chapters 1, 4, 5, 6 (X1-4: BUY-12 cites it) |
| X2-2 | MERGED into BUY-7 |
| X2-6 | MERGED into BUY-21 |
| X2-9 | MERGED into BUY-8 |
| X2-1, X2-3, X2-4, X2-5, X2-7, X2-8, X2-10 to X2-12 | BELONGS TO chapters 1 and 6 (X2-5 in section 5) |
| X3-2 | KEPT as BUY-20 |
| X3-4 | MERGED into BUY-11 |
| X3-7 | MERGED into BUY-12 |
| X3-8 | KEPT as BUY-23 |
| X3-9 | MERGED into BUY-10 |
| X3-11 | MERGED into BUY-6 (SKIP) |
| X3-1, X3-3, X3-5, X3-6, X3-10, X3-12 to X3-15 | BELONGS TO chapters 1, 3, 4, 5, 8 |
| X4-1 to X4-14 | BELONGS TO chapter 7 (X4-1, X4-3 touch entry thresholds; see BUY-18) |
| X5-3 | MERGED into BUY-12 |
| X5-5 | MERGED into BUY-14 |
| X5-6, X5-9 | MERGED into BUY-11 |
| X5-7 | MERGED into BUY-7 |
| X5-8 | MERGED into section 5 |
| X5-1, X5-2, X5-4, X5-10 to X5-15 | BELONGS TO chapters 1 and 8 (X5-1 is STUDY, C2-28) |
| R1-6 | KEPT as BUY-22 |
| R1-10 | MERGED into BUY-6 (SKIP) |
| R1-1 to R1-5, R1-7 to R1-9, R1-11 | BELONGS TO chapters 3, 7, 8, 9 |
| R3-8 | MERGED into BUY-14, BUY-13 |
| R3-9 | MERGED into BUY-8 |
| R3-1 to R3-7, R3-10 to R3-12; R2, R4, R5 IDs | BELONGS TO chapters 4, 7, 8, 9 |
| I4-7, I4-20 | KEPT as BUY-18 |
| I4-15 | MERGED into BUY-4 |
| I4-21 | MERGED into BUY-7 |
| I4-23 | MERGED into section 5 |
| I4-10, I4-22 | BELONGS TO chapter 1 (I4-10 cited in BUY-5) |
| I4-9 | MERGED into BUY-20 |
| I4-1 to I4-6, I4-8, I4-17, I4-19 | BELONGS TO chapters 3 and 7 |
| I4-11 to I4-14, I4-18 | BELONGS TO chapters 4 and 8 |
| I4-16 | BELONGS TO chapter 6 |

Chapter numbers follow the chapter file names in `F/`: ch1-data, ch3-predict, ch4-sell, ch5-crash, ch6-spreads, ch7-learn, ch8-backtest, ch9-repos [V ls].

## 10 NOT VERIFIED

1. Webull paper behaviour for multi-lot and multi-leg orders, and whether the venue split the 15 exit orders (C6:N1).
2. Whether any entry requote exists (I searched; absence is not proven).
3. The "+$3,004 modelled" on 64 refused drive rows (I2:F9); no refuter re-derived it.
4. Terms for storing VIX data from FRED or Cboe (C2-37; C4:C59).
5. Whether bid and ask sizes are filled for out-of-band contracts (I1:F4 covers in-band rows).
6. Which edits the live process (since 14 Nov 16:02) runs; the working tree has uncommitted edits, and the 06:00 restart loads it (C1:M4).
7. All t-values here are uncorrected, from one regime, with overlapping looks. They are not findings.
8. LEDGER rows T01, T02, T04, T05, T06, T08, N3, N4, M1 were read in the repo (file dated 29 Oct); other LEDGER citations come through I2 and X reports.
9. BUY-12(a) rests on code reading only; no event has fallen inside the `long_term` window since 4 Nov.
10. The 13 Nov option-book folder and two `chain_summary` rows were rewritten on 15 Nov by an unknown writer (C6:M2). BUY-3, BUY-6 and BUY-8 replays need that settled first.
11. I did not read the other chapters. A gap I mapped to them in section 9 may sit elsewhere.
