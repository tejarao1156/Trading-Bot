# C1 money-path and safety refuter report

(Saved by the orchestrator from the C1 agent's hand-back message. The C1 agent ran read-only and could not write the file itself. Text is the agent's own.)

**Result:** 45 claims tested. 32 CONFIRMED, 6 PARTLY, 6 REFUTED, 1 UNVERIFIABLE.

**The five most important corrections:**
1. **No long_term lot is open.** The brief says 7 of 12 lots may expire Fri 27 Nov. That is false. All 12 lots closed between 4 and 12 Nov. The position table has 0 rows, checkpoint.json shows open_positions 0, and net Webull fill quantity is 0 for every contract. No new lot can take the 27 Nov expiry, because on Mon 16 Nov that expiry has 11 days left and long_term_min_dte is 14. Exposure on 27 Nov is $0.
2. **The expiry gap in the code is real but latent.** `long_term_exits.decide` has no DTE floor. I traced every close path. None of them sells a long_term lot on its expiry day except a manual close. The earliest possible exposure is Mon 30 Nov or Fri 4 Dec 2026. I3-1 asks to "refuse a long_term entry whose expiry is inside the hold window". That would refuse almost every entry (target 28 DTE against a 45-day hold). Drop that part of the fix.
3. **Missed finding (SAFETY).** On 10-12 Nov the long_term stop and target could act on only 7-21% of cycles. The fresh-bid gate was blocked, with quote ages up to 3,512 s. The bot still bought 3 lots on 12 Nov during this outage.
4. **R9's live limit is 300 s, not 1,200 s.** The D3 clamp lowers it, and the boot log shows the clamp at every start. I2 is wrong and I3 is right.
5. **I3 used the wrong clock.** It put the -$728.50 trough at the open (09:30 ET). The trough was at 13:30 UTC, which is 08:30 ET, before the market opened. At the 09:30 ET open the unrealised loss was -$587.50.

---

## 1 Scope and method

**Reports:**
- I3-sell-risk-crash.md: all of it.
- I2-buy-predict.md: live strategies, calibrator, R9, config modes, all DO items.
- R5-quantstats.md section 7.
- R1-qlib.md section 7.
- X1-crash-regime.md: the shock detector and long_term stop claims.

**Method:** Evidence taken from primary sources first, then compared with the author's text.
- Code: repo HEAD da48a28 plus the uncommitted working tree, with file:line.
- Ledger: `sqlite3 -readonly ~/.trading-bot/tbot.sqlite3`.
- Files: config_cache.json, long_term.json, checkpoint.json, calibration.json, losing_streak_halt.json.
- Live process: ps (env, ppid) and lsof.
- Launch files: ~/Library/LaunchAgents/ai.wybe.tbot*.plist.
- Bot log: logs/tbot.err.log (boot lines).
- Exchange calendar: pandas_market_calendars 5.4.0 from the repo venv (a library, not repo code).
- Web (neutral User-Agent, robots.txt checked first): Webull FAQ 10614 and FAQ 662; Webull paper-trading landing page and Webull learn article 35d4dfd6; govinfo Federal Register E8-1155. theocc.com returned HTTP 403 (Cloudflare), so it was not used.

**Verdicts:** 45 claims tested. 32 CONFIRMED, 6 PARTLY, 6 REFUTED, 1 UNVERIFIABLE.

## 2 Claim table

Key: [V] = verified, [NV] = not verified.

### 2a Money path, expiry and exercise

| ID | Source | Claim | Consequence if false | Evidence | Verdict | Corrected statement | Severity |
|---|---|---|---|---|---|---|---|
| C01 | I3 F9, I3-1 | "decide has no DTE floor"; only `days_left < 0` is tested | The expiry fix is not needed | long_term_exits.py:146-149 is the only expiry test. The shared ladder has a DTE floor at exits.py:2322-2334 ("A contract must never be allowed to expire in the book"). No test covers the expiry day. [V] | CONFIRMED | — | SAFETY (latent; path traced in section 3, M1) |
| C02 | Brief; I3 F26 "7 of the 12 entries expire 27 Nov" | 7 of 12 lots may expire on 27 Nov | The urgent 27 Nov action is not needed | position table: 0 rows. checkpoint.json: open_positions 0, cash 3149.80. Net qty of Webull fills is 0 on every contract. long_term.json: all 12 lots have closed_at. The 7 lots with a 27 Nov expiry closed 9-12 Nov (fills 151-163). config_cache shows long_term_min_dte 14; on 16 Nov the 27 Nov expiry has 11 days left. [V] | Brief premise REFUTED. I3's historical count CONFIRMED | 0 lots open. No new lot can take the 27 Nov expiry. Exposure on 27 Nov is $0 | NONE today |
| C03 | I3 F11 | OCC auto-exercises at $0.01 in the money. Webull's Do-Not-Exercise cut-off is 4:30 PM, but the page also says 4:00 PM | The exercise risk is overstated | govinfo FR 2008-01-24 (SR-OCC-2007-18): Rule 805 threshold lowered from $.05 to $.01. Webull FAQ 10614 (fetched 15 Nov): "$0.01 or more in-the-money ... automatically exercise". The page says 4:30 PM in one place and 4:00 PM in another. It also says it "reserves the right to close any options positions that pose a risk", and that on half days the cut-off is "by market close". [V] | CONFIRMED | — | NONE (fact) |
| C04 | I3 section 5 NV3 | What Webull PAPER does at expiry is not documented | — | Two Webull pages disagree. Learn article 35d4dfd6 (created 2022-07-28, updated 2024-07-19) says paper does not support exercise and contracts "will be liquidated at the closing price on the expiration date". The current paperTrade landing page says "options exercises and expirations ... mimicking real-world logic ... margin calls and liquidations". Neither page says which applies to the OpenAPI paper account. | UNVERIFIABLE | Contradiction recorded. The operator must check in the app or with support. | — |
| C05 | I3 F34 | AccountState has no exercise cost | — | No exercise or assignment handling exists anywhere in src/tbot/broker. The only "exercise" text is the rules.py:884 docstring. [V] | CONFIRMED | — | SAFETY (latent) |
| C06 | I3-1 fix text | "Refuse a long_term entry whose expiry is inside the hold window" | A fix that blocks the strategy | Hold ceiling is 45 days; DTE band is 14-90, target 28. The rule would refuse every pick of 45 DTE or less, which is the target. All 12 real picks had 14-21 DTE. [V] | REFUTED (as a design) | Use only an expiry-day sale, timed relative to the close | NONE (design error) |

### 2b Live modes and the shock detector

| ID | Source | Claim | Consequence if false | Evidence | Verdict | Corrected statement | Severity |
|---|---|---|---|---|---|---|---|
| C07 | I2 F1 | Only long_term places orders today | Other strategies could trade | config_cache: drive, macd_rsi and signal_desk are "shadow"; long_term is "act". Boot log 14 Nov 16:03:02: "long_term may place real paper orders ... opening_drive='shadow' [settings row] ... long_term='paper' (from long_term_mode='act' [settings row])". The live process (pid 77432, ppid 1) env has only TBOT_DATA_DIR, TBOT_DRY_RUN=false, TBOT_ALLOW_WEBULL=1, with no TBOT_*_MODE. No code writes a *_mode row automatically. [V] | CONFIRMED | Nuance: modes are re-read from Postgres every cycle (app.py:11314-11323). A row edit can flip a mode with no restart. | NONE |
| C08 | I2 NV2 | dry_run is unknown | — | TBOT_DRY_RUN=false in the plist and in the live process env. [V] | CONFIRMED (resolved) | dry_run is false | NONE |
| C09 | X1 F2, I3-8 | The shock detector has no consumer on the money path | The detector could block or fire trades | app.py:3756-3769 appends the reading to signal_readings and dashboard.shock. engine.py has no "shock" string. reading_prior.py:116 excludes shock_*. The learned_rate gate is "unreachable" (learned_rate.py:225-247). api.py:11182 is display only. Tests only check the wiring. [V] | CONFIRMED | Also: a shock read on a cycle with no chain is never recorded (known strict xfail) | REPORTING |
| C10 | X1 F3, I3 | 23 shock_down rows: 9 on 25 Sep, 14 on 5 Nov, 0 shock_up | — | SQL group-by on signal_reading gives 9 and 14. [V] | CONFIRMED | — | NONE |
| C11 | X1 F25 | The first 5 Nov reading came at 09:35:03 ET, spot 365.65 | — | Row at 14:35:03 UTC (EST), spot 365.6468, move 2.12%. [V] | CONFIRMED | — | NONE |

### 2c R9 and quote age

| ID | Source | Claim | Consequence if false | Evidence | Verdict | Corrected statement | Severity |
|---|---|---|---|---|---|---|---|
| C12 | I2 F16(4), I2-5 | R9's limit is 1,200 s, "100 times" the feed | The DO priority is wrong | app.py:10036-10038 clamps max_chain_staleness_s to min(row, 300.0) (WEBULL_ENTRY_MAX_AGE_S, app.py:5256). Boot log 14 Nov 16:02:55: "clamped from 1200s to 300.0s". [V] | REFUTED | The effective limit is 300 s, about 27 times p99. I3's row is right | STATISTICAL |
| C13 | I2 F16(4) | Chain age: median 6 s, p99 11 s, max 15 s, n=5,146 | — | Webull, 1 Oct-13 Nov, in session. Excluding rows stamped 15:59:59: n=5,299, median 6, p99 11, max 12,629 s. Keeping only rows recorded within 120 s: n=4,961, median 5, p99 10, max 15. Raw data includes after-close rows stamped 15:59:59 with ages up to 219,889 s. [V] | PARTLY | p99 of about 10-11 s holds. The max depends on the filter. n is not reproduced | REPORTING |
| C14 | I2-5 | "A 5-minute-old book would pass R9" | — | rules.py:764 refuses only when age > 300, so a book of 300 s or less passes. R9 is entry-only: exits never call evaluate (engine.py:2350 is the only call). The ladder's own DEAD horizon is also 300 s. [V] | PARTLY | True up to 300 s. R9 cannot block an exit | STATISTICAL |

### 2d Gaps, stops and halts

| ID | Source | Claim | Consequence if false | Evidence | Verdict | Corrected statement | Severity |
|---|---|---|---|---|---|---|---|
| C15 | I3 F8, X1 F9 | long_term sells only on a fresh printed bid (30 s or less) | The stop could fire on stale data | long_term_exits.py:161, 179, 193-195; fresh_printed_bid at exits.py:1988-1999; trail_max_quote_age_s 30. [V] | PARTLY | True for TARGET, STOP, EVENT and MAX_HOLD. EXPIRY, UNPRICEABLE and manual close sell without the gate. X1's "A stop" covers long_term only: the shared STOP fires on bid or mark (exits.py:2438-2450) | SAFETY |
| C16 | I3 2.8, X1 2.6 | A -20% stop is not a gap bound | — | Logic confirmed. The 10 Nov fills booked -21.67% (9.00 to 7.05) and -22.45% (7.35 to 5.70). Postmortem split: vega -$116.6 / -$108.3, move -$15.9 / -$29.0, decay -$39 / -$36, spread -$30 / -$20 (X1 F29 confirmed). [V] | CONFIRMED | — | SAFETY |
| C17 | I3 F26 | On 10 Nov, 8 cycles priced on a 899-1,322 s quote; first fresh quote at 09:38:31 ET | — | position_price_snapshot 14:30:29-14:37:31 UTC: bid 5.05 / 3.95, age 899 to 1,321.8 s. Fresh at 14:38:31 UTC: bid 7.00 / 5.70. [V] | CONFIRMED | — | SAFETY |
| C18 | I3 F25, F26 | "-$728.50 at 09:30"; trough $1,502 "10 Nov 13:30 UTC, the open" | The drawdown story is wrong | account_snapshot: 13:30 UTC shows equity 1501.9995 and unrealised -728.5. In EST, 13:30 UTC is 08:30 ET, before the open. At 14:30 UTC (09:30 ET) unrealised was -587.5 and equity 1642.9995. [V] | REFUTED (clock) | The trough was a pre-market mark on a stale pre-open book. This is the CLAUDE.md section 1 clock error | REPORTING |
| C19 | I3 F3, I3-3 | No resting stop exists; protective_orders_enabled is False | — | config.py:882 False; the cache also says False. config.py:868-877 says option sells "can only be DAY". [V] | CONFIRMED | A DAY stop would not cover an overnight gap in any case | SAFETY |
| C20 | I3 F26 | Host asleep: 26 gaps, 42.14 in-session hours, 19-30 Oct, no open lots; 9 Nov "late" gap of 1.8 min with 2 lots | — | host_gap table: asleep 26 gaps, 42.14 in-session h, 104.3 wall h, longest 16.51 in-session h. 24 of 26 had the lid closed on battery. No asleep gap after 30 Oct. The 9 Nov gap was 105 s with 395C and 400C open. [V] | CONFIRMED | caffeinate -dim does not stop lid-close sleep | SAFETY |
| C21 | X1 F32 | Options cannot be closed during a halt | — | Webull FAQ 662: "you won't be able to close that position unless the stock begins trading again". [V] for live accounts; [NV] for paper | CONFIRMED | — | SAFETY |

### 2e R5, R1 and the dashboard

| ID | Source | Claim | Consequence if false | Evidence | Verdict | Corrected statement | Severity |
|---|---|---|---|---|---|---|---|
| C22 | R5 s7#2, 4.4 | starting_equity=2000 flips the 35% rule (32.6% vs 60.3%) | A promotion or demotion would be wrong | metrics.py:136 sets the default; drawdown is peak-relative (metrics.py:67-77). The 79 trips have a $708.48 drawdown: 0.3257 at a $2,000 base, 0.6029 at $1,000, 0.1369 at $5,000. [V] Callers: demotion_verdict (parameter_tuner.py:782), read only by the API (api.py:8174, 10661). shadow_auto_promotion.py:344: 0 rows ever, and it cannot touch long_term. parameter_candidates.py:251: 0 candidate rows. The Lab passes its own capital. No caller grades the 79 real trips | PARTLY | Arithmetic right. No live decision depends on it today | STATISTICAL (latent) |
| C23 | R5 s7#9 | The 35% test cannot fail at 5 trades | — | The test fails only when 5 losses sum to more than $700 on a $2,000 base. A shadow lot can cost up to $1,500. The "$50 stop" premise holds only for cheap lots. [T4] | PARTLY | The test is weak, not impossible | STATISTICAL |
| C24 | R5 s7#4 | 3 POST routes exist, but CLAUDE.md section 7 says the dashboard is read-only | — | api.py:12822, 12832, 12838 exist only in the working tree: `git show HEAD:...api.py` has no @app.post. The guard test was widened (uncommitted) to allow exactly 3 buttons and 2 POST fetches. The api.py docstrings (8233-8238, 8295-8297) call them a "deliberate, narrow, operator-authorized exception". CLAUDE.md section 7 is unchanged. The server binds 127.0.0.1 (lsof). Apply needs a 'proposed' row, and all 9 proposals are 'insufficient'. Manual close needs an open lot, and there is none. [V] | CONFIRMED | Not a bypass today. It is a whitelist in the test that CLAUDE.md does not record, and it is uncommitted. It goes live at the 06:00 restart (M4) | DOC |
| C25 | R1 S1 | Sharpe = per trip x sqrt(252) with pstdev | — | metrics.py:180-181 [V]. The only reader is the rank, where the scale cancels | CONFIRMED | — | REPORTING |
| C26 | R1 S5 | tier_promotion.py:440 turns an unknown P&L into 0.0 | — | Line 440 [V]. Readers: drive_earn_back (log only) and the API | CONFIRMED | — | REPORTING |

### 2f Ledger exit table and P&L

| ID | Source | Claim | Consequence if false | Evidence | Verdict | Corrected statement | Severity |
|---|---|---|---|---|---|---|---|
| C27 | I3 F16 | The exit-reason table (time 26 / -$444.04 ... long_term_stop 3 / -$545.39) | Wrong attribution | trade_postmortem joined to exit order meta.reason reproduces every row to the cent. Total +$1,149.80, n=79. [V] | CONFIRMED | Note: 6 of the 8 "theta" exits are the 21-22 Sep venue-incident lots | REPORTING |
| C28 | I3 method | The total equals account_snapshot.realized_pnl | — | Total 1149.80 against 1149.7995194 (snapshot of 15 Nov 06:59 UTC). [V] | CONFIRMED | — | NONE |
| C29 | I3 F16 | long_term trades span "8 trading days" | — | Close dates: 4, 5, 6, 9, 10, 11, 12 Nov. [V] | REFUTED | 7 sessions | REPORTING |
| C30 | I3 F21 | The -14% and 0% stops happened because "the book may have averaged several lots" | Wrong cause | qty is 1 on each lot. The decisions read -60% and -55% "on the bid" from the 18 Sep delayed book; the fills printed 0.75 and 0.64. [V] | REFUTED | The cause was the stale delayed book. The fills were better than the decision price | REPORTING |
| C31 | I3 F21 | 50% stops booked about -48% to -53%; 25% stops booked -27% and -34% | — | Recomputed: -26.9% and -33.8%. [V] | CONFIRMED | — | STATISTICAL |
| C32 | I3 F17 | TIME exits: median -$14.62, 1 win in 26, 17 Sep-23 Oct | — | Recomputed: median -14.62, n 26, dates 17 Sep-23 Oct. [V] | CONFIRMED | — | STATISTICAL |

### 2g DO items and other risk claims

| ID | Source | Claim | Consequence if false | Evidence | Verdict | Corrected statement | Severity |
|---|---|---|---|---|---|---|---|
| C33 | I3 F24 | The kill switch uses realised loss only and goes to L2 (close only), with no forced flatten | — | engine.py:6812-6852; health.py:915-916 "closing only"; may_close is true at L2. [V] | CONFIRMED | — | NONE |
| C34 | I3 F24 | The losing-streak halt fired on 7 Oct and was cleared on 9 Oct | — | losing_streak_halt.json [V] | CONFIRMED | — | NONE |
| C35 | I3 F27 | Ladder transitions L0 165, L2 452, L3 761, L4 9; 9 "venue did not answer" | — | capability_event [V] | CONFIRMED | — | REPORTING |
| C36 | I3 F14 | Exits never pass through the risk rules | — | evaluate() is called only at engine.py:2350 [V] | CONFIRMED | — | NONE |
| C37 | I3-4 DO | Trailing stop is not pinned off on prod | — | config.py:921 is True and is not in PROD_PINNED (3203-3240) [V] | PARTLY | True. But it predates PROFIT-TURN and is a recorded operator decision (config.py:900-920). It is not a "third PROFIT-TURN difference" | DOC (prod only) |
| C38 | I3-17 DO | long_term greeks on 4 of 12 entries; vega is 0.0 in 11 of 72; post-exit trace covers 6 closes (399 rows) | — | Order meta: long_term 4 of 12, total 72, vega==0 on 11. The postmortem has greeks for 5 of 12. Trace: 399 rows, 6 symbols. [V] | CONFIRMED | — | REPORTING |
| C39 | I2 F4, F6 | long_term: 12 trips, 9 independent, mean 134.03, median 182.36, sd 206.05, +1,608.37; win mean +32.2%; loss mean -21.8% | — | Recomputed, all match. [V] | CONFIRMED | — | STATISTICAL |
| C40 | I2-1 DO | All 699 long_term_prediction rows use hold_hours 1.0 | — | SQL [V]. Tier grading reads them (tier_promotion.py:350-353). No code writes long_term_mode | CONFIRMED | Display only | STATISTICAL |
| C41 | I2 F16(2) | The calibrator counts 2 long_term lots (+$324.72) | — | calibration.json [V]. These are the two 5 Nov puts. long_term reads no confidence | CONFIRMED | — | REPORTING |
| C42 | I2-4 DO | VRP shadow writes rows on Sat and Sun 14-15 Nov, -$240 each | — | vrp_shadow_structure [V] | CONFIRMED | — | REPORTING |
| C43 | I2-15 DO | The Q4 earnings date is unconfirmed; 2 Jan 2027 deliveries is a Saturday | — | events.py:531-539 [V]. I2's line numbers (467-468) are stale | CONFIRMED | — | DOC |
| C44 | X1 F47 | CLAUDE.md says "3-trading-day" lead, but the code counts calendar days | — | long_term_exits.py:159 vs CLAUDE.md:491 [V] | CONFIRMED | — | DOC |
| C45 | I3 F5 | 27 Nov closes at 13:00 and 26 Nov is closed | — | pmc 5.4.0: 27 Nov closes 18:00 UTC; early closes are 27 Nov and 24 Dec. [V] | CONFIRMED | — | NONE |

## 3 Missed by the authors

### M1. Traced inventory of every path that can close a long_term lot

Entry chain: app.py launches the loop → engine.tick (1695) → `_run_exits` (2108, only when `acting.may_close`, which needs the market open) → `_is_long_term_lot` (4631) → `long_term_exits.decide` (4633).

| Path | Applies to long_term? | Evidence |
|---|---|---|
| TARGET +15% / STOP -20% | Yes. Each needs a fresh printed bid | long_term_exits.py:193-206 |
| EVENT_FLATTEN (3 calendar days) | Yes. The next events are 2 Jan and 27 Jan 2027 | long_term_exits.py:158-171; events.py:531-539 |
| MAX_HOLD 45 days | Yes, but it cannot bind before expiry when DTE is 45 or less | long_term_exits.py:176-188 |
| EXPIRY | Only after the expiry date | long_term_exits.py:146-149 |
| UNPRICEABLE (mark missing or 0 or less) | Yes, with no fresh-bid gate. It needs a quote | long_term_exits.py:153-155; engine.py:4853 |
| should_exit DTE floor and SESSION_END | No. Only by fallback (M3) | exits.py:2322-2339 |
| too_late_to_open, R11, R18 | No (entry only) | rules.py:881-905 |
| Manual close (CLI; dashboard POST uncommitted) | Yes. The operator must act in session, and a quote must exist | engine.py:4568-4591 |
| Kill switch | No forced close (L2 closing only) | engine.py:6812-6852; health.py:915 |
| Drawdown and losing-streak halts | No (entry gates) | engine.py:1842-1853 |
| Capability ladder | No forced close. L0 blocks all exits | engine.py:1976-1988 |
| Protective orders | No (disabled) | config.py:882 |
| `_mark_the_expired` | No order. It is a $0 write-off at the expiry moment | engine.py:7358-7455 |

**Result on expiry day:** If the lot stays inside the -20%/+15% band, decide returns HOLD (long_term_exits.py:207). Then engine.py:4846-4852 skips the lot. After the close nothing runs. Next, the venue either exercises the lot or liquidates it [NV for paper].

**Engine docstring premise is stale:** engine.py:7385-7389 justifies the $0 write-off with "far out of the money by construction: measured max |delta| 0.2512 at the $250 cap". long_term buys about 0.35 delta at up to $1,000. Likewise config.py:865 says "every contract under the $150 cap is out of the money".

**Worst-case exposure if exercised (MODELLED; no lot open today):**
- One call: 100 x strike, about $38,990 at the 13 Nov spot of $389.90. That is 12.4 times bot equity of $3,149.80.
- A 3-lot cluster like the 12 Nov 405/410/415 calls: $123,000, about 39 times bot equity.
- A put creates a short position of 100 shares.
- The real risk is the gap on the shares over the weekend. A 5% gap costs about $1,950 per lot. The worst recorded overnight gap (-14.89%) costs about $5,806 per lot.
- The bot books neither the shares nor the cash.
- Venue buying power is [NV].

**Likelihood:** Low. All 12 real lots left the band within 3 trading days (n=12).

**Earliest exposure:** Mon 30 Nov 2026, if a Monday expiry is listed [NV]: 14 DTE from Mon 16 Nov. Otherwise Fri 4 Dec. The next half-day expiry is probably Thu 24 Dec (13:00 close). That is [NV]: it assumes the 25 Dec weekly moves to 24 Dec.

### M2. long_term exit was blind during the 10-13 Nov chain outage (SAFETY, traced)

**What happened:** Webull chain snapshots per session fell to 30, 81, 71 and 32 on 10-13 Nov (against 198-311 on 2-9 Nov). The 12 Nov log has 297 lines of "no chain snapshot this cycle".

**Share of in-session cycles with a quote age of 30 s or less** (position_price_snapshot):

| Lot | Fresh cycles | Share | Oldest quote |
|---|---|---|---|
| 390C | 24 of 334 | 7% | 3,512 s |
| 405C | 51 of 296 | 17% | — |
| 410C | 48 of 294 | 16% | — |
| 415C | 37 of 176 | 21% | — |

**Path:** decide → fresh_printed_bid returns None → HOLD (long_term_exits.py:193-195). On those cycles the stop could not fire.

**Entries continued:** The bot still bought 3 lots on 12 Nov. Entries need age of 300 s or less (R9) and level L3. The exit needs 30 s or less.

**Outcome:** By chance it was +45% to +57% (the target overshoot). I2 F6 blames once-a-minute checks and the overnight gap, which is incomplete.

### M3. The documented rollback dumps held lots (SAFETY, traced)

1. Rollback sets `long_term_enabled` false (CLAUDE.md LONG-TERM).
2. app.py:11389-11390 then sets `long_term_lot=None`.
3. `_is_long_term_lot` returns False (engine.py:3766-3768).
4. The lot goes to should_exit (engine.py:4701).
5. TIME (held more than 1 h) or THETA fires at once (exits.py:2734-2775).
6. Every held long_term lot is sold on the first cycle after the restart.

The same happens if long_term.json is lost or corrupt, because lot_side returns None. `long_term_mode=shadow` stops entries and keeps the long_term exit path.

### M4. The daily 06:00 restart runs the working tree (SAFETY, process)

- ai.wybe.tbot.morning-restart.plist runs `launchctl kickstart -k` at 06:00 every day.
- The working tree has 53 modified files plus an untracked `learning/long_term_proposal_resolution.py`.
- The 3 POST routes and the widened guard test go live on Mon 16 Nov 06:00 with no commit.
- Not checked whether the current process (started 14 Nov 16:02) already serves them. api.py was last modified at 23:54. [NV]

### M5. The shared STOP fired on the stale delayed book in September

C30 shows the bot decided -60% and the fill came at -14%. This is evidence for the I3-2 question: long_term refuses stale bids, while the shared ladder acts on them.

### M6. Minor

- `_tier_blocks_submission` lets an intent with no strategy tag through (engine.py:7774-7776). I2 counts 0 such fills.
- Order 88ca40fa… (7 Oct) never got a terminal event in the ledger.
- A loop started 24 Sep (pid 57536) rewrites docs/audit/*.md every 90 s. It does not touch money.
- A pytest run (pid 26617) is running on the bot host. It is a weekend, so this is harmless today.

## 4 Numbers that disagree, and the right number

| Item | Reports | Right number |
|---|---|---|
| R9 limit | I2 1,200 s; I3 300 s | 300 s (boot log) |
| long_term days | I3 8; X1 and R5 7 | 7 sessions (I2's 6 counts entry days) |
| Trough time | I3 "09:30 / the open" | 08:30 ET pre-market. At 09:30 ET: -$587.50 |
| Chain max age | I2 15 s | 15 s or 12,629 s, depending on the filter. p99 10-11 s |
| Chain n | I2 5,146 | 5,299 or 4,961 (not reproduced) |
| long_term greeks | I3 4 of 12 | 4 in order meta; 5 in the postmortem |
| host_gap | I3 26; X1 29 | Both right: 26 asleep + 3 late |
| Total P&L | I2, I3, R5 +$1,149.80 | +$1,149.80 |

## 5 Recommendations that must change

1. **27 Nov:** No urgent action. Before Mon 16 Nov 09:30 ET, the operator should check in the Webull paper app that there are 0 TSLA option positions and 0 working orders.
2. **I3-1:** Keep the expiry-day sale. Time it relative to the close (expiry_close_before_end_min), make it must-fill, and give it no fresh-bid gate. Drop "refuse entry inside hold window" (C06). Ship it before the first possible expiry, Mon 30 Nov / Fri 4 Dec. Until then, the operator should close any long_term lot by manual close on its expiry day, before 15:30 ET (12:30 ET on a half day).
3. **I3-2:** Raise from "n=1 STUDY" to an operator decision with evidence M2. The real asymmetry is the 300 s entry limit against the 30 s exit limit.
4. **I2-5 (R9):** Lower the priority. The effective limit is 300 s, and R9 is entry-only.
5. **R5 s7#2:** STATISTICAL and latent, not a live flaw.
6. **R5 s7#4:** Update CLAUDE.md section 7 or revert the routes before the next 06:00 restart.
7. **CLAUDE.md LONG-TERM rollback:** It must warn about M3.
8. **I3-3:** A resting DAY stop does not bound an overnight gap.

## 6 NOT VERIFIED

- Webull paper behaviour at expiry. The two Webull pages contradict each other (C04).
- Venue positions and venue buying power.
- Current Postgres settings rows.
- Whether the running process serves the POST routes.
- The 24 Dec and 30 Nov expiries.
- The cause of the 10-13 Nov chain outage.
- Tape statistics (I3 2.7, X1 2.2): not re-run.
- The float/reserve split.
- The NYSE website calendar: the library was used only.

Sources: Webull FAQ 10614 (https://www.webull.com/help/faq/10614-Option-Expiration-Exercise-Assignment-and-Potential-Risks), Webull FAQ 662 (https://www.webull.com/help/faq/662), Webull paper trading (https://www.webull.com/activity/paper-trading), Webull learn article (https://www.webull.com/learn/35d4dfd6df8d49b1b62e6d5e307f7688), Federal Register E8-1155 (https://www.govinfo.gov/content/pkg/FR-2008-01-24/html/E8-1155.htm).
