# Chapter 4. Selling: how the bot closes positions and what is missing

Written Sun 15 Nov 2026 (market closed). Report only. No profit is promised.
Tags: [V] verified (report and section, file:line, or query). [NV] not verified. Tiers: T1 own data (n and dates), T2 primary source or paper, T3 secondary, T4 reasoning only. Challenge status: SURVIVED, CHANGED, NEW, DROPPED. "I3 F26, corrected by C1-C18" means: stage-1 claim, then the challenge report that changed it.
REPO = /Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git. Data = ~/.trading-bot/tbot.sqlite3, read-only. Line numbers: working tree, 15 Nov 2026. My recomputations (scratch scripts, read-only on the ledger): `scratchpad/ch4-scratch/ch4_recompute.py` and `ch4_stale.py`. I first wrote them into `er/F/`, then moved them out. No repo file was edited.

## 1 Answer first

1. Only long_term places paper orders now [V C1-C07]. Its exit has **no expiry-day sale** (SELL-01). Exposure today is $0 (no lot open). Earliest exposure: Mon 30 Nov or Fri 4 Dec. Fix: a must-fill sale timed from the close. Do NOT "refuse entries inside the hold window" [C1-C06].
2. The long_term stop and target need a bid at most 30 s old; entries accept a book up to 300 s old. On 10-12 Nov only 7-21% of held-lot cycles had such a bid (SELL-05) [V C1-M2, recomputed].
3. The documented rollback is a trap: `long_term_enabled=false` hands every held lot to the shared ladder, and the 1-hour TIME rung sells them on cycle 1 (SELL-04) [V C1-M3]. Use `long_term_mode=shadow`.
4. No exit reason has 30 independent windows (largest: TIME, 26 trips, 13 windows). Shared ladder -$458.57 on 67 trips; long_term +$1,608.37 on 12 trips (9 windows, one rising week). Exit tuning stays closed (LEDGER T03); the stored lot paths allow an offline descriptive study only (SELL-13).
5. A -20% stop is not a gap bound. The 10 Nov stops (-21.7%, -22.4%) came from IV drift [C4-C19]. No resting order exists; a DAY stop would not cover a gap (SELL-16, section 2.7).

## 2 How it works today (verified)

### 2.1 Who sells, and when

long_term is "act"; the other three strategies are "shadow". Modes are re-read each cycle, so a settings-row edit can flip one with no restart [V C1-C07]. No lot is open (cash = equity $3,149.80) [V C1-C02]. The cycle is 60 s. Exits run only when `acting.may_close` (market open); L0 blocks every order, exits too [V C1-M1; I3 F26]. `evaluate()` is called once, in the entry loop (engine.py:2350), so exits never pass R8 or R13 [V C1-C36]. With no quote the engine sends nothing and logs "no quote to sell against" (engine.py:4853-4861) [V].

### 2.2 The shared ladder (`should_exit`, REPO/src/tbot/risk/exits.py)

Idle for real orders today (three strategies in shadow). The first rung that fires wins. Order and anchors re-checked 15 Nov [V; I3 F1-F2].

| # | Rung (line) | Fires when | Paper dial (live cache) | Prod pin |
|---|---|---|---|---|
| 1 | EXPIRY past (2298) | expiry date before today (Eastern) | none | same |
| 2 | UNPRICEABLE (2316) | mark missing, NaN or <= 0 | none | same |
| 3 | EXPIRY floor (2330) | DTE under `min_dte_to_hold` 1 and <= 30 min to close | `expiry_close_before_end_min` 30 | no pin |
| 4 | SESSION_END (2338) | <= 20 min to close (30 on the 2 days before a release) | 20 | same |
| 5 | TARGET (2398) | mark +50% (off while a sized trail holds) | 0.50, not a dial | same |
| 6 | QUICK_PROFIT (2431) | fresh printed bid - paid >= max($12, 4% of paid x 100) | on / $12 / 0.04 | off / 0 |
| 7 | STOP (2450) | bid change <= -stop_fraction; bid, else mark; no freshness gate | 0.25 (0.10-0.50) | 0.50 |
| 8 | GIVEBACK (2495) | after +$5 on a fresh bid, falls max(2 ticks, 25% of peak gain) from peak, not below paid | on / $5 / 0.25 | off |
| 9 | MACD_RSI (2537) | own lot, 5-min reversal, gain > 0 | with macd_rsi | off |
| 10 | TRAIL (2590) | sized trail within 1 tick of bid | `exit_trailing_enabled` True | **not pinned** |
| 11 | TREND (2666) | 10-bar Donchian break, net gain only | 'act' | 'off' |
| 12 | LOSER_CUT (2708) | off | False | False |
| 13 | THETA (2746) | decay share >= 20% | 0.20, not a dial | same |
| 14 | TIME (2773) | held >= `max_hold_hours` | 1.0 (0.5-4.0) | 2.0 |

Flatten is 15:40 ET, 15:30 before a release, and relative to the close on early-close days (12:40 ET on Fri 27 Nov and Thu 24 Dec) [V C1-C45].

### 2.3 How a sale is priced

Limit at the printed bid, rounded down. Paper: first offer 3 ticks under the bid (floor 85% of bid); a **must-fill** reason gets twice that; one in-cycle retry goes deeper; each unfilled cycle lowers the limit 5% of the book, capped at 50%; 5.5 s deadline. Prod: 0 and 0 [V exits.py:2781-2873; config cache]. `MUST_FILL_REASONS` = STOP, TRAIL, SESSION_END, EXPIRY, UNPRICEABLE (exits.py:2823). The long_term reasons are a **separate enum** outside that set. I ran the function read-only: shared STOP is offered 6 ticks; long_term STOP, EVENT_FLATTEN, MAX_HOLD and TARGET 3 ticks [V; NEW, SELL-09].
Fate of 139 Webull exit orders: 60 (43%) unfilled and re-sent. Not filled / all: session_end 6/15, stop 6/16, target 5/10, time 8/34, theta 24/32, quick_profit 3/8, long_term_target 8/17, giveback 0/3, long_term_stop 0/3 [V C6-D8, corrected from I3 F15]. Filled sells print at or above the limit (median $ a contract: stop +4.5, n=10; time +3.0, n=26; quick_profit +8.0, n=5) [V C6-D8]. Fills in a true crash: [NV].

### 2.4 The long_term exit and every way its lot can close

`long_term_exits.decide` (REPO/src/tbot/paper_trading/risk/long_term_exits.py:121-210), in order [V re-read]: already expired (line 148, `days_left < 0`); no usable mark; event flatten (3 calendar days before a Tesla earnings or deliveries date, 159-171); 45-day max hold (176-188); +15% target and -20% stop on a fresh printed bid (193-210); else HOLD. Never SESSION_END. Dials are paper-only because `LONG_TERM_PINNED` runs it off on prod. Live: $2,000 capital, $1,000 a contract, DTE 14/28/90, +15%, -20%, 45 days, lead 3, 10 fires a day [V config cache; config.py:1717-1753].

| Path | Closes a long_term lot? |
|---|---|
| TARGET, STOP, EVENT_FLATTEN, MAX_HOLD | Yes; each needs a fresh printed bid (<= 30 s) |
| EXPIRY | Only **after** the expiry date (line 148) |
| UNPRICEABLE | Yes; no fresh-bid gate; needs a quote |
| Shared DTE floor and SESSION_END | No; only by fallback (SELL-04) |
| Manual close | Yes; operator in session; needs a quote |
| Kill switch, halts, capability ladder | No forced close (L2 = close only) |
| Protective orders | No (`protective_orders_enabled` False) |
| `_mark_the_expired` (engine.py:7358) | No order; writes the lot off at $0 |

[V C1-M1.] On the expiry day a lot inside the band returns HOLD, and after the close nothing runs. The venue then exercises or liquidates it; for paper that is [NV] (C1-C04: two Webull pages disagree). The write-off text claims the universe is "far out of the money ... max |delta| 0.2512 at the $250 cap" (engine.py:7385-7389). That is stale: long_term buys about 0.35 delta at up to $1,000 [V C1-M1]. "True equity is higher if exercised" is unproven: 100 shares cost 100 x strike.
MODELLED exposure if one lot were exercised (none open) [V C1-M1]:

| Case | Exposure |
|---|---|
| One call at the 13 Nov spot of $389.90 | about $38,990, 12.4 times equity |
| The 3-lot cluster of 12 Nov | about $123,000 |
| A 5% gap on 100 shares | about $1,950 |
| The worst recorded gap (-14.89%) | about $5,806 a lot |

Likelihood is low. All 12 real lots left the band within 3 sessions; entry DTE was 14-21 [V recomputed; I3 F10]. Earliest exposure: a lot opened Mon 16 Nov with DTE >= 14 can take Mon 30 Nov if that expiry is listed [NV], else Fri 4 Dec [C1-M1]. The 13 Nov recorded book lists Fri 4 Dec and Thu 24 Dec (13:00 close) [V read-only].

### 2.5 Quote age: exit 30 s, entry 300 s

R9 refuses an entry book over **300 s**. The raw row says 1,200 s, but the D3 clamp lowers it ("clamped from 1200s to 300.0s", app.py:10034-10044; app.py:5256) [V C1-C12; I2 F16(4) wrong, I3 right]. The long_term exit needs <= 30 s (`trail_max_quote_age_s`, exits.py:596; `fresh_printed_bid`, exits.py:1971). The shared STOP acts on any quote, by design (exits.py:41-84) [V C1-C15].

### 2.6 Protection, process and manual close

1. All stops are bot-side rules run once a cycle. `protective_orders_enabled` is False. The config says option sells "can only be DAY" and order types are "documented and not measured" (config.py:866-877) [V C1-C19].
2. The host slept: 26 asleep gaps (104.3 wall hours, 42.14 in-session hours, 19-30 Oct, none since) and 3 late gaps [V C1-C20].
3. The loop was down from 19 Oct 19:36 ET to 22 Oct 13:00 ET (battery at 1%), with no lot open [V `host_gap`, ledger; C4-M1 gave 16:02, which the ledger refutes: 214 `account_snapshot` rows exist between 16:02 and 19:36 ET].
4. A launchd job restarts the bot at 06:00 ET every day, weekends included (`plutil`: Hour 6, Minute 0, no weekday key). It loads the working tree: 53 modified and 18 untracked files. The next restart is Sun 15 Nov 06:00 ET [V C1-M4; review R-02].

Manual close: `python -m tbot.ops.manual_close SYMBOL` writes a `manual_close_request` row. The engine skips every rung and sells with reason OPERATOR_MANUAL through the same order code (engine.py:4568-4591). The command has a `--dry-run` flag (`manual_close.py:160`). The table has 0 rows: never used live [V C6-C15]. A dashboard Sell route (api.py:12838) is not committed (`git show HEAD:` has 0 `@app.post`), but the running process serves it now: a GET gives 405, a made-up path 404 [V review R-01]. CLAUDE.md section 7 still says read-only [V C1-C24]. Two public tunnels forward to the dashboard, and the page has no login [V review R-03].

### 2.7 What a prod profile pins and lacks

Pinned or capped [V config.py:2507-2529, 3203-3240]: halt 0.30, kill 0.30, 1 position, exposure 0.60, quick-profit off, hold 2 h, stop 0.50, give-back off, loser cut off, trend off, long_term off. Docs: NOT READY for real money (28 Oct, six checks failed) [V I3 F35].

What a prod profile lacks, for selling:

1. An order that survives a dead process.
2. Expiry-day handling (only if long_term were unpinned).
3. Halt awareness.
4. A measured fast-market fill model on a real venue.
5. A pinned trailing stop (SELL-19).
6. Proof of host uptime.
7. A loss limit that counts unrealised loss (chapter 5 crash).

## 3 What the evidence says

### 3.1 Results by exit reason (79 Webull round trips, 15 Sep-12 Nov 2026)

Method [V C6-B7; recomputed]: FIFO per contract; reason from the exit order meta; net after recorded fees. Total +$1,149.80 = account realised P&L; that checks arithmetic only, the account replays the same fills [C6-B2]. Of $9.20 fees, $4.81 are modelled (before 5 Oct) [C6-E2]. "Delayed" = entry before 28 Sep (15-minute book). Windows: repo rule (sort by end, keep if start >= last kept end) inside each reason; not additive.

| Exit reason | n | exit days | net | mean | wins | windows all / delayed / real-time |
|---|---|---|---|---|---|---|
| time | 26 | 11 | -$444.04 | -$17.08 | 1 | 13 / 5 / 8 |
| stop (9 opening_drive, 1 mean_reversion) | 10 | 8 | -$361.00 | -$36.10 | 0 | 10 / 5 / 5 |
| session_end | 9 | 6 | -$52.04 | -$5.78 | 3 | 6 / 3 / 3 |
| theta (6 = 21-22 Sep incident, -$82.72) | 8 | 3 | -$158.96 | -$19.87 | 1 | 3 / 1 / 2 |
| target +50% | 5 | 2 | +$399.55 | +$79.91 | 5 | 3 / 3 / 0 |
| quick_profit | 5 | 2 | +$129.40 | +$25.88 | 5 | 4 / 0 / 4 |
| giveback | 3 | 1 | +$18.64 | +$6.21 | 3 | 2 / 0 / 2 |
| trail | 1 | 1 | +$9.88 | | 1 | 1 / 0 / 1 |
| long_term_target | 9 | 6 | +$2,153.76 | +$239.31 | 9 | 7 / 0 / 7 |
| long_term_stop | 3 | 2 | -$545.39 | -$181.80 | 0 | 2 / 0 / 2 |
| **All** | 79 | 23 | +$1,149.80 | | 28 | 44 (shared 35, long_term 9) |

Never fired: trend, macd_rsi_exit, loser_cut, unpriceable, expiry, operator_manual. Corrections [C6]: the "6 manual closes" of 22 Sep were bot theta exits after a venue wiring fault (C15); long_term closed on 7 sessions, not 8 (B8); do not mix "12 trips, 7 sessions" with "7 complete-status trips, 4 sessions" (M6). No reason reaches 30 windows. The shared ladder is negative in both data tiers; long_term is positive on 9 windows in one rising stretch (10 calls, 2 puts). This repeats LEDGER T03 (13 replayed exits, all negative) [T1; I3 sec 4]. No significance is claimed (CLAUDE.md section 5).

### 3.2 Stops and slippage

| Group | Rule | n | Booked |
|---|---|---|---|
| Delayed book, 15-18 Sep | -50% | 5 | -48.1, -34.1, -13.8, -50.5, 0.0 |
| Real-time, 5-9 Oct | -50% | 3 | -52.7, -52.5, -52.1 |
| Real-time, 28-29 Oct | -25% | 2 | -26.9, -33.8 |
| long_term, 4 and 10 Nov | -20% | 3 | -21.4, -21.7, -22.4 |

[V recomputed; C6-C31.] The -13.8% and 0.0% were single lots; the decisions read -60% and -55% on the stale 18 Sep book and the fills printed better [C1-C30, replacing I3 F21's "averaged lots"]. The 10 Nov stops came from IV drift: spot 376.29 to 375.82, IV 47.5% to 43.6%; vega -$116.6 and -$108.3, move -$15.9 and -$29.0, decay -$39 and -$36, spread -$30 and -$20 [V C1-C16; C4-C19]. Seven of eight real-time stops overshot by 1.4-2.7 points; one (29 Oct) by 8.8. n is too small for a claim.

### 3.3 long_term lots

- 12 trips, 9 windows: wins averaged +32.2% of premium (13.5% to 57.5%) against the 15% target; losses -21.8% [V C6-C12]. Gaps cause the overshoot (11 Nov: $9.05 to $13.00).
- Overnight: 4 trips +$259.46 (+$224.86, -$195.13, -$165.13, +$394.86); 8 intraday +$1,348.91 [V C6-D7].
- Give-back shadow: 5 lots, armed 3, fired 2. 390C would sell at +$25 and 410C at +$15; real target exits paid +$394.86 and +$324.87. Trend shadow: 410C fired in profit (+$50 vs +$324.87 real); 415C fired at a loss (-$25 vs +$224.87 real); 405C never fired [V re-queried]. Every firing would have cut a winner. n=3 lots; consistent with the CLAUDE.md warning, not a finding. Not known: the give-back is not invariant to read cadence (a faster read sells more: 600 vs 429 of 800 same-path hours, CLAUDE.md section 4) and no replay at 2-3 s exists. A lot opened before a restart gets no give-back or loser-cut cover (exit_arms.py `ineligible_restart`); the trend rung survives (bars) [V I3 F26].
- Post-exit traces (399 rows, 6 lots): 395C sold 7.05, bid 6.65 after 119 min (high 7.35); 400C sold 5.70, 5.25 (high 5.85); 390C sold 13.00, 15.15 (high 16.35). Three lots sold at 15:41-15:59 ET have 1-19 minutes [V re-queried]. n=6, no claim.
- Exit arms (`exit_shadow`: CUT5, CUT10, D7P5, GB30C, HOLD30, HOLD60, MOM3, TP8; 136 rows, 10-28 per arm, 35 lots, 5 Oct-12 Nov) pool strategies and share lots; none is near 30 lots. I quote no arm total [V C6-G11].

### 3.4 The 10 Nov drawdown, clock corrected

I3 F25 put the trough at "the open" (13:30 UTC). That is **08:30 ET**, before the market opened [V; C1-C18; the CLAUDE.md section 1 mistake]. Marked equity fell from $2,325.50 (9 Nov 14:57 UTC) to $1,502.00 at 08:30 ET (unrealised -$728.50, stale pre-open book), then $1,643.00 at 09:30 ET (unrealised -$587.50). The fall to 09:30 ET is $682.50: 29% of the peak, 34% of the $2,000 float. The lots sold at 09:38 ET for -$360.26. Neither paper brake (kill 0.50, halt 0.80) came near [V I3 F24-F25; C4-C26 for the 0.80 value]. Why the 08:30 mark sat $227 under the booked result: [NV].

### 3.5 The quote-age asymmetry in the data

| Measure | Result | Source |
|---|---|---|
| Held-lot cycles in session with bid age <= 30 s, 10-12 Nov | 390C 24/334 (7%); 405C 51/296 (17%); 410C 48/294 (16%); 415C 37/176 (21%); oldest 3,512 s | [V C1-M2; recomputed] |
| Same, all lots, by day | 4 Nov 64%; 6 Nov 73%; 9 Nov 57%; 10 Nov 7%; 12 Nov 18% | [V recomputed] |
| Chain | in-session snapshots 30, 81, 71, 32 on 10-13 Nov vs 198-311 on 2-9 Nov; 3 lots still bought 12 Nov | [V C1-M2; C6-H3] |
| Cycles where the stop or target level held on a stale bid | 380C 4 (stop); 395C 8, 400C 8 (stop); 410C 17 (target) | [V recomputed; approximate] |
| 10 Nov 395C | stale bid 5.05 (-44%) for 8 cycles; first fresh bid 7.00 at 09:38:31 ET; sold 7.05 (-21.7%) | [V C1-C17] |
| Option quotes over 30 s old (delta 0.25-0.45, DTE 7-32; a different measure) | 5 Nov 20.4% (p90 361 s); 9 Nov 16.1%; 6 Nov 8.8%; calm days 0.0-0.1% | [V C4-M2] |

The gate was shut on most cycles, but a stop or target level was reached on a stale bid in only 37 cycles (approximate): the risk is the tail, not the average. Both directions are real. On 10 Nov the gate saved money (the stale bid was lower than the fresh one; n=1). On 12 Nov it delayed a target sale 17 cycles on 410C. The study that rejected "refuse stale marks" (-$54,470 over 139,000 replayed positions, exits.py:75-84) used the **15-minute delayed book of 8-10 Sep**, where every mark was stale. It does not transfer to the real-time book. On healthy days (4-9 Nov) 27-43% of held cycles were still over 30 s; the cause (quiet strike or slow chain) is [NV].

### 3.6 Gaps (tape: TSLA 1-minute, 4 Sep 2018-16 Sep 2026)

[V I3 F28-F31; C4-C01/C03/C04 re-ran the worst days, 5% day counts and the 28-session count; the gap-share percentages were not re-run (NV).] 

| Measure | Value |
|---|---|
| Worst day | -21.05% (8 Sep 2020) |
| Worst gap | -14.89% |
| Days at or below -5% | 142 of 2,018 |
| Gaps at or below -5% | 43 |
| Sessions with 5% or more in 10 minutes | 28 in 8 years |
| Gap that wipes the first-order value of a $6.47 premium at delta 0.32 (MODELLED upper bound) | about 5.3% |
| Share of nights with such a gap | about 2% (down), 2.7% (up) |

The tape ends 16 Sep, so the 10 Nov gap is not in it.

### 3.7 What the stored lot paths allow (MAE/MFE)

CLAUDE.md:796 says excursion "is not stored either". The exact fact: paths are stored; no MAE or MFE value is computed (except macd_rsi_watch `mfe_bp`/`mae_bp`); no module may read the table [C2-24; C5-C72; C4-C47].

| Store | Count |
|---|---|
| `position_price_snapshot` (bid, ask, mark, age per held cycle; real lots; 29 Oct-12 Nov) | 2,319 rows; 14 lots (12 long_term, 2 opening_drive); 8 dates; 11 disjoint windows; age <= 15 / 15-60 / 60-300 / > 300 s: 870 / 154 / 702 / 593 |
| Dense paths (>= 100 rows at <= 60 s) | 405C 140; 380C 176; 395C 236; 400C 236 (opened 51 s apart: one path) = 3 independent paths |
| `held_watch/*.jsonl` (5 s ticks, 23 Oct-12 Nov) | 8,583 lines, 9 sessions |
| `post_exit_price_trace` | 399 rows, 6 lots |

Design [T3 method, T1 counts; R3 sec 5.3 as corrected]: offline script **outside** `src/tbot` (tests/test_nothing_reads_the_position_price_snapshot.py:87-95 bans any SELECT inside it). Unit = disjoint window. The window opens after the fill, never on the entry bar (ml4t `excursion.py:258-259` includes it: confirmed defect [C5-C63]). Measure on the bid; use quotes <= 60 s; unknown stays None; mark a path cut by our own exit as censored; keep real lots, held_watch and the recorded book as separate tiers; percentiles only at >= 30 windows; freeze any level before the test window. Expected: "insufficient" (11 of 30). At one window a session, about 4 more weeks; by sessions with a lot, about 7 [T4]. **Exit tuning stays closed:** LEDGER T03; the notebook says winner/loser separation "is not a profit"; a stop calibrated on lots our own stop closed is circular (CLAUDE.md section 5). The study measures overshoot and regret. It does not tune.

### 3.8 Outside sources

- OCC Rule 805: exercise by exception at $.01 in the money (SR-OCC-2007-18, Federal Register 24 Jan 2008) [T2; C1-C03]. Webull FAQ 10614: long options $0.01 or more in the money are auto-exercised; the account must hold the equity; Webull may close risky positions; Do-Not-Exercise cut-off 4:30 PM in one place, 4:00 PM in another [T2; C1-C03]. Webull paper: one page says exercise is unsupported and contracts "liquidated at the closing price"; a newer page says exercises are mimicked; neither names the OpenAPI paper account [NV; C1-C04].
- Webull FAQ 662: a halted stock halts its options; a holder cannot close [T2, live accounts; paper NV; C4-C28]. LULD: 15 s limit state, 5-minute pause, no reopen if the pause falls in the last 10 minutes [T2]. The recorded bars show 0 zero-volume minutes in 13,290, so "cannot sell in a pause" was never seen live [V C4-M7].

## 4 Gaps and enhancement points

Verdict: DO = build after the operator agrees; STUDY = measure first; SKIP = do not build. Rules key: s1 time and dates, s2 data honesty, s4 risk and money, s5 learning integrity, s6 failure and resilience, s7 interface (dashboard read-only), s8 honesty (CLAUDE.md sections); WP = Working practice. Each fix needs a named test first, an independent verifier on money-path code, ruff and the full suite, and a build outside 09:30-16:00 ET.

| ID | Source IDs | What | Challenge status | Tier, n | Why it matters | How to close (no code) | Rules | Prior work | Effort / Risk | Verdict | Gate |
|---|---|---|---|---|---|---|---|---|---|---|---|
| SELL-01 | I3-1; X2-12 (single-leg); C1-C01, C06, M1 | long_term has no expiry-day sale | CHANGED: keep the sale; DROP "refuse entry inside the hold window" (C1-C06). Latent; $0 today | T1 n=12 lots; T2 OCC 805, Webull 10614 | An in-the-money lot at the bell becomes 100 shares (about $38,990 a call, 12.4x equity) | In `long_term_exits.decide`, after UNPRICEABLE: on the expiry date, within `expiry_close_before_end_min` (30) of the calendar close (`_hours_until_close`, as exits.py:2327; 12:30 ET on 24 Dec), reason `ExitReason.EXPIRY` (inherits must-fill). No fresh-bid gate; a quote is still needed. Tests: `test_a_long_term_lot_was_left_to_expire_in_the_book`, `test_an_early_close_expiry_day_sells_relative_to_the_close`, `test_the_expiry_day_sale_needs_a_quote_not_a_fresh_bid`. Rollback: one paper settings row, set false. Interim: manual close before 15:30 ET (12:30 half day) | s1, s2, s4, s6 | shared floor exits.py:2319-2334; `_mark_the_expired` | S / sells a lot with value left | DO | Operator OK; verifier; full suite; flat restart; live before Mon 30 Nov |
| SELL-02 | C1-C04 | Paper behaviour at expiry for an in-the-money long option | NEW: UNVERIFIABLE | T2, pages contradict | Sets the real size of the SELL-01 risk | Operator reads the Webull paper app or asks support. No bot change | s8 | none | S / none | STUDY | Answer logged |
| SELL-03 | X1-12; I1-21; C1-M1, C44; C2-24 | Stale selling text: engine.py:7385-7389; config.py:865 ("under the $150 cap ... out of the money"); CLAUDE.md:491 "3-trading-day" (code counts calendar days, long_term_exits.py:33, 159); CLAUDE.md:796 MAE/MFE | SURVIVED (C2-24: wording incomplete, not false) | T1 file:line | A reader acts on a false premise | Dated text edits: "paths stored; no MAE/MFE computed; no module may read the table"; "calendar days"; long_term delta and cap | s8 | none | S / none | DO | none |
| SELL-04 | C1-M3 | Rollback trap: `long_term_enabled=false` sets the hook None (app.py:11389-11390); `_is_long_term_lot` False (engine.py:3756-3772); held lots go to `should_exit`; TIME or THETA sells them on cycle 1. Same if long_term.json is lost | NEW (C1); code re-read | T1 code; no lot open | CLAUDE.md:517 rollback can dump every lot | Rewrite the rollback: while any lot is open use `long_term_mode='shadow'`. Add `test_switching_long_term_off_never_hands_a_held_lot_to_the_shared_ladder` | s4, s6 | LONG-TERM entry | S / low | DO | Text now; test with next long_term change |
| SELL-05 | I3-2; I2-5 (dropped as a buy fix); C1-C12, C15, C17, M2; C4-C24, M2 | Exit needs a bid <= 30 s; entry takes <= 300 s; exit gate shut on 79-93% of cycles 10-12 Nov | CHANGED: I3's "n=1 STUDY" raised to an operator decision by C1-M2; I2-5 refuted | T1: 4 lots, 1,100 cycles (10-12 Nov); 37 stale level-hit cycles on 4 lots | In a crash with a degraded feed the stop waits; the gate also helped once | Step 1, no new recorder: an offline report from `position_price_snapshot` (stored bid, age, fill price): per lot, cycles over 30 s, stale level hits, delay to first fresh bid after each open. Script outside `src/tbot`. Step 2 (operator): keep; or let STOP (not TARGET) act on a quote <= 300 s; or stop new entries while a held lot is blind. Test: `test_a_blind_held_lot_is_counted_every_cycle` | s2, s5 | exits.py:41-84 (delayed book only) | S / low | DO step 1; STUDY step 2 | Step 2: 30 independent opens, operator decision, never a model |
| SELL-06 | I3-5; I1-6 (exit side); C1-C30, C31, M5; C6-A7 | Stop overshoot not measured per stop; exit lifecycle has one event per order | CHANGED: cause of -13.8% and 0% fills corrected | T1 n=10 shared + 3 long_term | The stop is the only bound on a loser | Per exit store: bid at decision, bid at order, limit, fill, cycle gap, submit-to-fill time. Use the 5 s `held_watch` stream as evidence only. Test: `test_a_stop_records_the_bid_it_decided_on_and_the_fill` | s2, s6 | wk-dynamic-exit-replay | S / none | STUDY | 30 stops per era |
| SELL-07 | I3 sec 2.8; X1-8; C1-C16, C18 | -20% stop is not a gap bound; R21 allows $2,000 of $3,150 equity (63%) overnight; no operator number | CHANGED: trough clock corrected (3.4) | T4 model; T1 n=2 stops, 4 overnight trips | A gap through every open lot can take most of the float | Read-only dashboard: premium at risk overnight as a share of equity, exercise notional, days to expiry per lot. Operator picks any cap (paper dial, pinned low on prod) | s4, s7 | R21 | S / cuts upside | DO display; STUDY cap | Operator number |
| SELL-08 | I3-12; X3-5 | Overnight carry not graded apart from intraday | SURVIVED (C6-D7) | T1 n=4 vs n=8 | Gap risk lives overnight | Tag each trip; report separately; no rule change below 30 each | s5 | CLAUDE.md 5 Nov | S / none | STUDY | 30 each |
| SELL-09 | none (NEW here) | long_term STOP, EVENT_FLATTEN, MAX_HOLD, TARGET are not must-fill: 3 ticks, not 6 | NEW (code run read-only) | T4; T1 n=3 stops filled first time | A falling market may decline a 3-tick offer | Decide with SELL-01. Option: add the long_term STOP, EVENT_FLATTEN, MAX_HOLD to the must-fill set. Test: `test_every_long_term_stop_is_offered_as_a_must_fill_rung` | s4 | EXIT-FILL, docs/exit-fill.md | S / deeper offers cost more per sale | STUDY | 30 real stops (the code says 3 is not a sample) |
| SELL-10 | I2-15; X1-12; C1-C43 | Event flatten inputs: Q4 deliveries date 2 Jan 2027 is a Saturday, flagged "cannot be right" (events.py:530-539); Q4 earnings 27 Jan 2027 unconfirmed; the flatten also needs a fresh bid | SURVIVED | T1 | A wrong date moves or misses the flatten | Confirm the dates in January from the company notice | s1, s2 | events.py | S / low | DO | Dates confirmed |
| SELL-11 | I3-13; X1-18 | Flatten long_term before FOMC, CPI, jobs | CHANGED: I3 STUDY vs X1 SKIP. event_study.json day level, gap vs controls: FOMC 0.72x (n=54), CPI 1.29x (n=88), jobs 1.11x (n=83), all "DESCRIPTION". 30-minute range multiples differ between I3 and X1 [NV] | T1 | Event minutes move a lot, but day-level gap and close moves are not larger than controls | None | s5 | event_study.json | - | SKIP | Pre-registered test, >= 30 lot-days |
| SELL-12 | I3-7 | Give-back or trend rung on long_term | SURVIVED (re-queried) | T1 n=3 lots | Shadow cut 3 of 3 winners | Keep shadow-only; judge at 30 lots | s5 | LONG-TERM-GIVEBACK/TREND-SHADOW | - | SKIP (keep shadow) | 30 lots |
| SELL-13 | R3-1; I4-14; I1-5; X3-14; X4-12 (part); R4-10; C2-24; C5-C42, C63, C72; C4-C47 | MAE/MFE for real lots | CHANGED: no new recorder (paths exist); ml4t and vectorbt code unusable | T1 14 lots, 11 windows; T3 method | Measures overshoot and regret | Offline script per 3.7. Tests: `test_an_excursion_window_never_opens_on_the_decision_snapshot`, `test_a_quote_older_than_60s_never_sets_an_extreme`, `test_a_path_cut_by_our_own_exit_is_marked_censored`, `test_an_unknown_quote_is_none_not_zero` | s2, s5 | LEDGER T03 | M / offline | STUDY (descriptive) | 30 windows; never tunes |
| SELL-14 | I3-17(a) | Post-exit trace for every exit | CHANGED: shared exits are not real now; writer exists for long_term. NEW (T4): 3 of 6 traces end at the 16:00 close | T1 n=6 | Judge regret of near-close sales | Continue the trace through the first 30 minutes of the next session. Shared case only if a shared strategy returns to act | s2 | post_exit_trace | S / none | STUDY | none (record only) |
| SELL-15 | I3-17(b)-(d); C1-C38 | Float/reserve split beside equity; greeks on every entry (4 of 12 long_term order metas, 5 of 12 in postmortem); vega 0.0 on 11 of 72 reads as a measurement | SURVIVED | T1 | Risk per lot and the prod halt level cannot be rebuilt | Write greeks on every entry; unreadable vega is None; store reserve and float equity. Test: `test_an_unreadable_vega_is_stored_as_none` | s2, s5 | account_snapshot | S / low | DO | none (record only) |
| SELL-16 | I3-3; X1 F10; C1-C19, C20; C4-C30, M1 | No order survives a dead process or sleeping host | CHANGED: a DAY stop would not bound an overnight gap | T1 29 gaps, one 2.9-day outage, no lot open | Prod cannot rest on one laptop | One-contract acceptance tests of which order types paper takes; keep the release-before-exit interlock (engine.py:4936-4943: "killed four designs") | s6 | `_refresh_protection` | L / two sells = naked short | STUDY (prod gate) | Operator approval |
| SELL-17 | I3-9; X1-7; C1-C21; C4-C28, M7 | No halt awareness on the exit side | SURVIVED | T2; T1 0 pauses in 13,290 bars | Exit retries into a halted name mislead the "EXIT NOT FILLING" alarm | Check for an API status field; else show "CANNOT EXIT" from a no-print proxy. Never gate an exit. Test: `test_a_halt_label_never_blocks_an_exit` | s6, s7 | halt parser (news only) | S-M / false label | STUDY (low) | none (label) |
| SELL-18 | I3-15 | Fast-market exit fills on a real venue unmeasured | SURVIVED | T1: 43% of exit orders unfilled in calm paper; paper flatters about $1.70 a trip (LEDGER T06) | Prod crash fills unknown | REAL-MONEY-ROADMAP stage 2: smallest size, compare 30 fills | s4 | roadmap | L / real money | STUDY (prod gate) | 30 real fills |
| SELL-19 | I3-4; C1-C37 | `exit_trailing_enabled` True is not in PROD_PINNED; a sized trail suppresses the +50% target | CHANGED: PARTLY. Predates PROFIT-TURN; operator decision (config.py:900-920) | T4 | Prod is said to run the ladder it was measured on | Operator: pin off on prod, or write the difference into CLAUDE.md section 4 | s4 | PROFIT-TURN verifier | S / low | DO (decision) | Operator words |
| SELL-20 | C6-A7, M1 | 15 filled exit orders asked for 2-3 contracts and booked 1 per fill (18-29 Sep) | NEW (C6) | T1 n=15 | A 2-lot stop sold 1 and waited a cycle; entries are 1 lot today | Read-only check of the venue reply. Test: `test_a_two_lot_exit_is_sold_in_one_cycle` | s6 | none | S / none | STUDY (low) | none |
| SELL-21 | R5 s7#4; C1-C24, M4; review R-01 to R-03 | Manual Sell route (api.py:12838) and 2 other POST routes are uncommitted but live now on the running process; section 7 unchanged; manual-close path never used (0 rows) | CHANGED by the stage 4 review: the routes are live now (GET gives 405); two public tunnels forward to the page, which has no login, so the 127.0.0.1 bind gives no protection | T1 | CLAUDE.md and code disagree; a stranger with a tunnel URL could request a sell | Operator: stop both tunnels or remove the 3 routes (register G-106). Record the exception in section 7, or remove only the 3 routes and the guard-test change; never revert the whole tree. Rehearse once with `--dry-run`. Test: `test_the_dashboard_write_routes_are_listed_in_claude_md_section_7` | s7 | api.py docstrings | S / high while a tunnel runs | DO (decision) | Before the next 06:00 restart (every day; next Sun 15 Nov) |
| SELL-22 | X1-11; C4-C19 | A premium stop fires on IV drift (10 Nov: vega -$116.6, -$108.3; spot -0.1%) | SURVIVED | T1 n=2, one day | Vega was as big as the 15% target | Shadow arm reading the stop on the delta-equivalent stock move | s5 | shadow-arm pattern | S / none | STUDY (low) | 30 stops |
| SELL-23 | I3-6 | Retune TIME, quick-profit, give-back, stop levels | SURVIVED: already tested | T1 n=26 TIME (13 windows); LEDGER T03 | Operator choices; the ladder is idle now | No work; judge shadow arms at 30 windows | s5 | LEDGER T03: all 13 negative; best no-stop -$2.70 | - | SKIP | 30 windows |

## 5 Do not do

| Idea | Evidence | Source |
|---|---|---|
| Refuse a long_term entry inside the hold window | Blocks the 28-DTE target; all 12 picks had 14-21 DTE | C1-C06 |
| Find an exit rule that makes entries pay | 13 replayed exits all negative; best no-stop -$2.70; credence 4% | LEDGER T03 |
| Persistence before a stop (N = 2-4) | Lost $6,598, $4,243, $10,390 against N=1 (delayed book) | exits.py:56-73 |
| Quote -$54,470 as proof for the real-time book | 900 s delayed book; shows the shared stop must not be gated | exits.py:75-84; 3.5 |
| Tune stops or targets on 12-14 lots, or from MAE of lots our stop closed | Circular; 11 windows | R3 sec 6 #10; CLAUDE.md s5 |
| Sell the top, rebuy the bottom | A perfect oracle earns about a random path's result (2,002 sessions) | CLAUDE.md 11 Nov |
| Apply give-back or trend to long_term below 30 lots | Shadow cut 3 of 3 winners | 3.3 |
| Widen or tighten stops by regime | All 13 exit variants negative; regime entries failed 0 of 10 and 0 of 8 | X1-20 |
| Flatten long_term before FOMC, CPI, jobs | Day-level gaps 0.7x-1.3x controls | SELL-11 |
| Rely on a resting DAY stop for gap cover | A DAY order does not survive the night | C1-C19 |
| Tail puts or debit spreads as crash cover | Loss of a long lot is capped at premium; verticals 3.7-5.0x worse per bp | LEDGER T04; X1-16, X1-21 |
| Import ml4t `excursion.py` or buy vectorbt PRO for MAE/MFE | Entry bar inside the window; PRO-only | C5-C63, C42 |

## 6 Data to store or add for this area

| Field | Source | Cost | Terms | Storage a day |
|---|---|---|---|---|
| Blind cycles, stale level hits, first-fresh-bid delay (SELL-05) | existing `position_price_snapshot`, read offline | none | none | 0 new |
| Bid at decision, bid at order, limit, fill, cycle gap, submit-to-fill (SELL-06) | engine `_run_exits` values | none | none | under 1 KB a sale [T4] |
| Float and reserve beside equity; greeks every entry; vega None (SELL-15) | engine, account state | none | none | a few KB [T4] |
| Next-session first 30 minutes after a near-close sale (SELL-14) | existing trace writer | none | none | under 0.1 MB [T4] |
| Expiry date, minutes to close, rung fired (SELL-01) | engine | none | none | negligible |
| Excursion table (SELL-13) | derived offline | none | none | one small file |

## 7 Order of work and dependencies

1. **Now (operator):** stop both public tunnels or remove the 3 write routes. Decide SELL-21 before the next 06:00 ET restart (every day; next Sun 15 Nov). **Before Mon 16 Nov 09:30 ET:** in the Webull paper app confirm 0 TSLA option positions and 0 working orders [C1 rec 1].
2. **Text first** (SELL-03, SELL-04, SELL-19 wording, SELL-21). No code; the rollback text can lose a lot today.
3. **SELL-01 with SELL-09**, tested, verified, live before Mon 30 Nov. SELL-02 is a question; it does not block the code.
4. **Record-only data** (SELL-05 step 1, SELL-06, SELL-14, SELL-15). They touch no decision.
5. **SELL-13** after about 4 more weeks of data.
6. **Operator policies:** SELL-05 step 2, SELL-07 cap. SELL-08, SELL-22 collect evidence quietly.
7. **Prod-gate items last:** SELL-16, SELL-17, SELL-18, after real-money stage 2.
Dependencies: SELL-01 needs the exchange calendar (early closes 27 Nov, 24 Dec). SELL-05 step 2 needs the step 1 numbers.

## 8 Questions only the operator can answer

1. Does the Webull paper account hold 0 TSLA option positions and 0 working orders now?
2. What does Webull paper do to an in-the-money long option at expiry?
3. May long_term get an expiry-day sale 30 minutes before the close (12:30 ET on half days)?
4. When a held lot has no fresh bid: keep waiting (today), let the stop act on a quote up to 300 s, or stop new entries while any lot is blind?
5. How much premium may stay overnight as a share of equity? Today up to 63%.
6. Pin the trailing stop off on a future prod profile?
7. Keep the dashboard Sell route (and record it in CLAUDE.md section 7), or remove it? It is live now behind two public tunnels with no login. Decide before the next 06:00 ET restart (every day; next Sun 15 Nov).
8. To stop long_term with lots open: keep the lots (mode `shadow`) or sell them?
9. Do you want a read-only "CANNOT EXIT" halt label?

## 9 Source ID map

| Source ID | Fate |
|---|---|
| I3-1, I3-2, I3-3, I3-4, I3-5 | KEPT as SELL-01, SELL-05, SELL-16, SELL-19, SELL-06 |
| I3-6, I3-7 | KEPT as SELL-23, SELL-12 (both SKIP) |
| I3-8, I3-10, I3-11, I3-14 | BELONGS TO chapter 5 crash (shock detector, unrealised-loss brake, delta cap, capability ladder) |
| I3-9 | MERGED into SELL-17 (exit side); the halt rule is in chapter 5 |
| I3-12, I3-13, I3-15 | KEPT as SELL-08, SELL-11 (now SKIP), SELL-18 |
| I3-16 | DROPPED here (LEDGER T04: verticals worst); BELONGS TO chapter 6 spreads |
| I3-17 | (a) SELL-14; (b)-(d) SELL-15; (e) chapter 5 crash |
| X1-7, X1-8, X1-18 | MERGED into SELL-17, SELL-07, SELL-11 |
| X1-11, X1-12 | KEPT as SELL-22; MERGED into SELL-03 |
| X1-16, X1-20, X1-21 | DROPPED (section 5) |
| X1-1 to X1-6, X1-9, X1-10, X1-13 to X1-15, X1-17, X1-19 | BELONGS TO chapter 5 crash |
| X1-4 | BELONGS TO chapter 5 crash and chapter 1 data (loop uptime; used in 2.6) |
| X2-12 | MERGED into SELL-01 (single-leg); the structure part BELONGS TO chapter 6 spreads |
| I1-5, I4-14, X3-14, R3-1, R4-10 | MERGED into SELL-13; X4-12 (MAE/MFE part) also |
| I1-6 | MERGED into SELL-06 (exit side); entry side BELONGS TO chapter 1 data |
| I1-21 | MERGED into SELL-03 |
| I1-3 | BELONGS TO chapter 1 data (no settings history; limits SELL-06, SELL-13) |
| I1-4, I1-19, I2-1, I2-2, I4-1, I4-8, I4-15, R5-12 | BELONGS TO chapter 7 learn |
| I2-5 | DROPPED as a fix (limit is 300 s, C1-C12); the 300 s vs 30 s gap is SELL-05 |
| I2-7 | BELONGS TO chapter 2 buy (duplicate lots; 66% of stop losses 9-10 Nov) |
| I2-15 | KEPT as SELL-10 |
| I4-11, I4-12, I4-18, I4-21, R4-5 | BELONGS TO chapter 8 backtest |
| X3-5 | BELONGS TO chapter 3 predict (SELL-08 is the own-data counterpart) |
| X4-14 | DROPPED (no online stop updates; section 5) |
| X5-3, X5-4 | BELONGS TO chapter 1 data |
| R5 s7#4 | KEPT as SELL-21 |
| C1-M1 to M4; C6-M1 | KEPT as SELL-01, SELL-05, SELL-04, SELL-21; SELL-20 |
| C4-M1, M2, M7 | USED in 2.6, SELL-05, SELL-17 |
| New in this chapter | SELL-09; SELL-14 (trace past the close) |

## 10 NOT VERIFIED

- Webull paper behaviour at expiry, at a halt, and for resting orders on options.
- Venue positions and buying power now (section 8, question 1); current Postgres settings rows. (Now verified by the stage 4 review: the running process serves the POST routes; a GET gives 405. Whether a POST works through a tunnel is still [NV].)
- Paper fills in a true crash (the ledger shows calm days only, n=79).
- Whether Mon 30 Nov or Wed 2 Dec expiries will be listed. The 13 Nov recorded book lists Fri 27 Nov, then Fri 4 Dec, Fri 11 Dec, Thu 24 Dec, Thu 31 Dec, Fri 15 Jan 2027 [V read-only].
- Why the 08:30 ET mark on 10 Nov sat $227 under the booked loss; the cause of the 10-13 Nov chain outage; why quotes were stale on healthy days.
- My stale-cycle counts (3.5) approximate `decide`: they use the stored `bid`, not the engine's sellable/printed split.
- The I3 vs X1 difference in 30-minute event range multiples (FOMC 1.87x vs 1.94x; CPI 2.88x vs 2.35x; jobs 2.44x vs 2.35x).
- Tape statistics beyond what C4 re-ran (gap-share percentages, p99 shock sizes).
- I ran one read-only Python import to test the must-fill set. It changed no source file; a `__pycache__` write is possible.
- Parts of the exit code no report read: SpotTrail and trail sizing (exits.py 1246-1637); exit_arms.py 300-577.
