# I3 - How we sell, how we limit risk, and what happens in a crash

Agent I3. Date of work: Sunday 15 Nov 2026 (markets closed). Read-only research. No profit is promised.
Tags: [V] verified (file:line, query, or URL + date). [NV] not verified. Tiers: T1 own data, T2 primary source or paper, T3 secondary, T4 reasoning only.
Repo root is quoted as REPO. Runtime data is ~/.trading-bot. Line numbers are from the working tree on 15 Nov 2026 (HEAD da48a282).

## 1 Scope and method

What I read.

| Item | What | Count |
|---|---|---|
| Rules and docs | CLAUDE.md in full; LEDGER lines 1-86 in full (lines 87-231 only keyword-scanned); TEJAS-REVIEW in full; PRD-shock-detector in full; PLAN-shock-trading lines 1-80; REAL-MONEY-READINESS and ROADMAP in full | - |
| Exit code | REPO/src/tbot/risk/exits.py (ExitRules, should_exit, exit_limit, sellable_mark, too_late_to_open, event_aware_rules; about 2,300 of 3,180 lines; SpotTrail and trail sizing 1246-1637 only skimmed); exit_arms.py lines 1-300 and 577-726; paper_trading/risk/long_term_exits.py in full (210 lines) | - |
| Risk code | risk/rules.py all 21 rules; ops/health.py capability ladder; engine.py tick(), _run_exits(), _kill_switch(), _drawdown_gate(), _account_state(), _mark_the_expired(), _mark_the_unsellable(); compute/shock.py in full; config.py DEFAULTS and the PROD_* tables | - |
| Ledger | ~/.trading-bot/tbot.sqlite3 (262 MB), opened with sqlite3 mode=ro. NOTE: ~/.trading-bot/ledger.sqlite3 is 0 bytes [V ls]. The live ledger is tbot.sqlite3 (config.py:3848). | 158 Webull fills, 5 simulator fills, 143 exit orders, 48,765 account snapshots |
| Tape | event_study.json holds aggregates only. It names the raw tape: two CSV files (extension .bin) in ~/.trading-bot/databento_cache. I read those files as text with python -I (csv module). | 1,730,015 one-minute rows, 2018-09-04 to 2026-09-16, 2,019 regular sessions |
| Web | luldplan.com (robots.txt allows, fetched 15 Nov 2026); govinfo.gov Federal Register 24 Jan 2008; webull.com/help (robots.txt allows /help; fetched 15 Nov 2026). theocc.com blocks bots (HTTP 403 Cloudflare on robots.txt), so I did not use it. | 3 pages |

Method notes.
- Round trips: FIFO pairing per contract on Webull fills. Exit reason comes from the order's meta in order_events. P&L is fill price difference x 100 x qty minus the recorded fees. The total (+$1,149.80) equals account_snapshot.realized_pnl ($1,149.7995 at 2026-11-15T05:58Z) [V]. That is a cross-check.
- Five simulator fills are left out: a 14 Sep buy and sell (one round trip, -$65 gross, before the Webull venue), and three sells on 22 Sep 13:32 UTC booked on the simulator while Webull held the lots (the venue-mismatch incident the engine now refuses, engine.py:4909-4935). The Webull exits of those lots follow on 22 Sep and are kept.
- Tape: Nasdaq prints only (no consolidated tape). Prices before 31 Aug 2020 divided by 15 and before 25 Aug 2022 by 3 (the two splits named in event_study.json tape.split_nights). The adjusted gap on the split nights is +0.45% and +1.77%, so the adjustment is right [V]. Regular session = bars starting 09:30-15:59 ET. Early-close days are not special-cased (their last "regular" bar can be a post-13:00 print). Five sessions have under 300 regular bars [V].
- Walk-throughs of options on the worst days are paper exercises with first-order (delta-only) arithmetic. They are MODELLED. They are never mixed with recorded numbers.
- Code I did not run: all repo scripts, tests and the bot. I imported pandas_market_calendars from the repo venv with python -I once, to read the NYSE calendar for 26-27 Nov 2026.
- Mistake to disclose: before I re-read rule 2 I wrote three scratch JSON files into the er/ folder: I3-daily.json, I3-trips.json, I3-trips-webull.json. They hold my derived numbers only. I did not delete them (no rm allowed).

## 2 Findings

### 2.1 The exit ladder (shared ladder: opening_drive, macd_rsi, signal_desk)

F1 [V] Order of evaluation in `should_exit` (REPO/src/tbot/risk/exits.py). The first rung that fires wins. The docstring list (2259-2261) matches the code.

| # | Rung | Fires when | Price it reads | Line |
|---|---|---|---|---|
| 0 | clock check | naive clock raises ValueError | - | 2272 |
| 1 | EXPIRY (already expired) | expiry date is before today (Eastern) | none | 2296-2298 |
| 2 | UNPRICEABLE | mark missing, NaN, or <= 0, or entry price bad | none | 2314-2317 |
| 3 | EXPIRY (DTE floor) | days to expiry < `min_dte_to_hold` (1) and <= 30 min to close | none | 2327-2334 |
| 4 | SESSION_END | <= `close_before_end_min` (20) min to close, or after the close | none | 2337-2339 |
| 5a | TARGET | mark change >= +50% (suppressed while a sized trail holds the lot) | MARK (mid) | 2364, 2390-2399 |
| 5b | QUICK_PROFIT | fresh printed bid - price paid >= max($12, 4% x price paid x 100) | fresh printed bid, rounded down to tick | 2419-2434 |
| 5c | STOP | sellable (bid) change <= -stop_fraction; falls back to the mark if no spread | bid, else mark; NO freshness gate | 2438-2450 |
| 5d | GIVEBACK | armed at peak >= paid + $5; fires at >= max(2 ticks, 25% of peak gain) below peak; never below price paid | fresh printed bid | 2476-2496 |
| 5e | MACD_RSI | the strategy's own lot, closed 5-min bar reads reversal, gain strictly > 0 | fresh printed bid | 2528-2540 |
| 6 | TRAIL | trail stop within one tick of the bid | bid, else mark; no freshness gate | 2579-2593 |
| 7 | TREND | 10-bar Donchian break on closed 1-min bars, only if net profit after sell fees > 0 | bid | 2642-2669 |
| 7b | LOSER_CUT | OFF by default | fresh printed bid | 2694-2712 |
| 8 | THETA | decay share of premium >= 20% (theta/entry x hours held / 6.5) | theta (worst case 118.8%/day if unreadable) | 2734-2748 |
| 9 | TIME | held >= `max_hold_hours`; a trend may extend it to the 4.0 h ceiling | - | 2751-2775 |

F2 [V] Dials. "Not a dial" means no config key was found by grep in config.py or config_table.py.

| Dial | Class default | Paper (live) | Bounds | Prod pin | Source |
|---|---|---|---|---|---|
| target_fraction | 0.50 | 0.50 (not a dial) | - | same | exits.py:246 |
| quick_profit_enabled | False | True | bool | False | exits.py:731; config.py:491; 3204 |
| quick_profit_dollars | 12.0 | 12.0 | 5 to 40 | (tier off) | exits.py:738; config.py:2581 |
| quick_profit_fraction | 0.0 | 0.04 | 0 to 0.10 | 0.0 | exits.py:750; config.py:504, 3231 |
| stop_fraction | 0.50 | 0.25 | 0.10 to 0.50 | 0.50 pinned | exits.py:288; config.py:680, 2612, 3218 |
| max_hold_hours | 2.0 | 1.0 | 0.5 to 4.0 | 2.0 pinned | exits.py:321; config.py:505, 3205 |
| max_hold_hours_ceiling | 4.0 | 4.0 (not a dial) | - | same | exits.py:329 |
| trend_min_move (hold extension) | 0.002 | same | - | same | exits.py:372 |
| theta_budget | 0.20 | 0.20 (not a dial) | - | same | exits.py:383 |
| assumed_daily_decay | 1.188 | same | - | same | exits.py:417 |
| close_before_end_min | 20 | 20 (not a dial) | - | same | exits.py:447 |
| pre_release_extra_flatten_min | 10 | 10 (not a dial) | - | same | exits.py:454, 466 |
| expiry_close_before_end_min | config | 30 | 1 to 240 | none | config.py:777; config_table.py:709 |
| min_dte_to_hold | 1 | 1 (not a dial) | - | same | exits.py:519 |
| giveback_enabled / gate / fraction | False / 5 / 0.25 | True / 5 / 0.25 | gate 3 to 12; fraction 0.10 to 0.50 | False | exits.py:810-841; config.py:684-686, 2629; 3217 |
| loser_cut_enabled / minutes / reach | False / 10 / 5 | False / 10 / 5 | 3 to 60; 1 to 20 | False | config.py:681-683, 2612; 3210 |
| exit_trend_mode | off | act | off, shadow, act | off | config.py:950; 3221 |
| exit_trailing_enabled | False | True | bool | NOT PINNED | config.py:921; app.py:11252 |
| trail k / window / min spread x / min hwm frac / min sample / max quote age / hwm gap / max spread | 2.0 / 15 min / 2.0 / 0.10 / 30 / 30 s / 90 s / 0.05 | same (not dials) | - | same | exits.py:555-618 |
| macd_rsi exit | off | on while macd_rsi on | - | off | app.py:11293; config.py:2860 |
| exit_first_concession_ticks / retry_max_in_cycle | 0 / 0 | 3 / 1 | 0 to 10; 0 to 2 | 0 / 0 | config.py:716-717, 3032-3062 |
| reentry_after_profit_cooloff_minutes | - | 15 | 5 to 120 | none | config.py:512; 2583 |

F3 [V] The kill levers for the shared ladder are all in-process rules evaluated once per cycle (cycle_seconds 60, config.py:785). No venue-resident protective order exists: `protective_orders_enabled` is False (config.py:882; also in ~/.trading-bot/config_cache.json). The config comment says the order types were "documented and not measured" (config.py:866-877) [NV whether the venue accepts them].

F4 [V] Prod is not byte-for-byte the old ladder, and the trailing stop is not pinned off. `exit_trailing_enabled` defaults True and PROD_PINNED (config.py:3203-3240) does not list it. A sized trail suppresses the +50% target (exits.py:2390-2397). CLAUDE.md section 4 says two prod differences are known (theta charge and target re-buy cool-off). The trail is a third path that is not named there [NV whether a prod run could size a trail: needs 30 one-minute returns, exits.py:587].

F5 [V] Intraday flatten (SESSION_END) is 15:40 ET on a normal day, 15:30 on the two calendar days before a deliveries or earnings release and on the release day if the release is after the close (exits.py:1189-1226), 12:40 on a 13:00 early close (minutes before close, not a clock time; exits.py:447-452). The expiring-today flatten is 15:30 (12:30 on a half day). Fri 27 Nov 2026 closes at 18:00 UTC = 13:00 ET and Thu 26 Nov is closed [V: pandas_market_calendars 5.4.0, repo venv, 15 Nov 2026].

F6 [V] New entries stop inside the flatten window plus one cycle (`too_late_to_open`, exits.py:3131-3180), so a lot is not opened to be sold 60 s later.

### 2.2 The long_term exit (isolated function)

F7 [V] `long_term_exits.decide` (REPO/src/tbot/paper_trading/risk/long_term_exits.py:113-210) order: already expired, no mark, event flatten (lead 3 calendar days before a Tesla earnings or deliveries date), max hold 45 days, take-profit +15%, stop -20%, else hold. It is never SESSION_END.

F8 [V] Every long_term sale needs a fresh printed bid (age <= 30 s): the event flatten, the max hold, the target and the stop all return HOLD "no fresh printed bid" otherwise (long_term_exits.py:158-196). The shared ladder fires STOP and TRAIL on any quote, by design (exits.py:41-84, finding F11 in the header). The two paths disagree on this point.

F9 [V] `decide` has no DTE floor. The only expiry test is `days_left < 0` (long_term_exits.py:145-148). On the contract's expiry day (days_left = 0) nothing sells the lot. The engine writes an expired lot off at $0 (engine.py:7358-7455) and says "If one ever did expire in the money the account holds shares and the true equity is higher" (engine.py:7390-7391). No test covers expiry day for long_term (tests/test_long_term_exits_decide.py; tests/test_long_term_exit_isolation.py: only "already expired" after the date) [V grep].

F10 [V] All 12 long_term entries had 14 to 21 days to expiry (query on option_contract.expiry and fill date), below the 45-day hold ceiling. So the ceiling cannot bind; expiry or the +15%/-20% band ends the lot. All 12 closed within 3 trading days (9 targets, 3 stops).

F11 [V] Auto-exercise rule. OCC amended Rule 805 to reduce the in-the-money threshold from $.05 to $.01 for exercise by exception (File SR-OCC-2007-18; Federal Register 24 Jan 2008, govinfo.gov, fetched 15 Nov 2026) [T2]. Webull says long options at least $0.01 in the money are auto-exercised; the account must hold equity to support it; failing that it may auto-liquidate; Do-Not-Exercise must be sent by 4:30 PM EST (page contradicts itself: 4:00 PM in another section) (webull.com/help/faq/10614, fetched 15 Nov 2026) [T2/T3]. TSLA at about $400 makes 100 shares about $40,000 against a $2,000 float [V config.py capital; spot level from strikes in ledger].

### 2.3 How an exit order is priced and sent

F12 [V] The sell is a limit order at the printed bid rounded down (exits.py:2989-2993, 3027). Paper: first offer 3 ticks under the bid (floored at 85% of bid), twice that for a must-fill rung (STOP, TRAIL, SESSION_END, EXPIRY, UNPRICEABLE), one in-cycle retry one more concession down (exits.py:2811-2871; config.py:716-717). Each unfilled cycle lowers the limit another 5% of the book, capped at 50% (exits.py:2781-2798). An order has a 5.5 s deadline (config.py:690 comment). After 3 unfilled cycles the engine says "EXIT NOT FILLING" (engine.py:345). Prod: concession 0, retry 0.

F13 [V] No quote means no order. If the engine has no quote for a lot, it logs "no quote to sell against" and sends nothing (engine.py:4853-4862). A lot with a bid of 0 and an ask over 0 is written down to $0 after 5 cycles ("STRANDED", engine.py:263, 7322-7343).

F14 [V] Exits do not pass through the risk rules. `evaluate()` has one live call, in the entry loop (engine.py:2350); the other caller is the shadow lab (lab.py:3051). `_run_exits` builds an OrderIntent and calls `broker.submit` (engine.py:4871-5020). R8 and R13 never see a sell. This matches docs/VALIDATION-end-to-end.md:548-549.

F15 [V] Ledger evidence on exit order fate (order_events, n = 143 exit orders; one order can be a retry of an earlier one). Cancelled share by reason: session_end 6 of 15; stop 6 of 17; target 5 of 10; time 8 of 34; theta 24 of 35; quick_profit 3 of 8; long_term_target 8 of 17; giveback 0 of 3; long_term_stop 0 of 3. Filled sells print at or above their limit: median fill minus limit (dollars a contract) stop +4.5 (n=10), time +3.0 (26), session_end +1.0 (9), quick_profit +8.0 (5), target +56 (5). So on this venue a marketable limit fills near the bid. How the paper venue fills in a true crash is [NV].

### 2.4 Measured exits in the ledger (n and dates stated)

F16 [V] Sample: 79 round trips, 15 Sep to 12 Nov 2026, Webull venue only, 23 distinct exit days, 28 wins, net +$1,149.80 after $9.20 fees. Shared ladder 67 trips, net -$458.57. long_term 12 trips, net +$1,608.37 (all in 4-12 Nov, 8 trading days, 10 calls and 2 puts, one up-trending stretch).

| Exit reason | n | exit days | net after fees | mean | wins | worst / best |
|---|---|---|---|---|---|---|
| time | 26 | 11 | -$444.04 | -$17.08 | 1 | -$38.08 / +$2.88 |
| stop (shared) | 10 | 8 | -$361.00 | -$36.10 | 0 | -$68.12 / -$0.08 |
| session_end | 9 | 6 | -$52.04 | -$5.78 | 3 | -$28.12 / +$10.88 |
| theta | 8 | 3 | -$158.96 | -$19.87 | 1 | -$52.12 / +$12.88 |
| target (+50%) | 5 | 2 | +$399.55 | +$79.91 | 5 | +$49.88 / +$108.92 |
| quick_profit | 5 | 2 | +$129.40 | +$25.88 | 5 | +$13.88 / +$51.88 |
| giveback | 3 | 1 | +$18.64 | +$6.21 | 3 | +$4.88 / +$7.88 |
| trail | 1 | 1 | +$9.88 | - | 1 | - |
| long_term_target | 9 | 6 | +$2,153.76 | +$239.31 | 9 | +$124.86 / +$394.86 |
| long_term_stop | 3 | 2 | -$545.39 | -$181.80 | 0 | -$195.13 / -$165.13 |
| trend, macd_rsi_exit, loser_cut, unpriceable, expiry, operator_manual | 0 | - | - | - | - | never fired |

No reason has 30 independent windows. Trips on one day overlap. TIME (26 trips on 11 days) is the largest cell and it is also not enough. Per CLAUDE.md section 5 I claim no significance.

F17 [V] The TIME rung sold 26 lots at a median loss of $14.62; 1 of 26 won. The hold limit is one hour on paper. This repeats LEDGER T03 (all 13 replayed exits negative) in live fills [T1, n=26, 17 Sep to 23 Oct 2026].

F18 [V] Give-back: n=3, one day, +$18.64 after fees. Whether holding would have paid more is not measurable. `post_exit_price_trace` has only 6 closes, all long_term, since 10 Nov (399 rows). No shared-ladder exit has a trace.

F19 [V] Post-exit traces, long_term (bid after the sale, up to 120 min): stop 395C sold 7.05, bid 6.65 after 119 min (-$40/ct), high 7.35 at 82 min (+$30/ct); stop 400C sold 5.70, 5.25 after 119 min (-$45), high 5.85 (+$15); target 390C sold 13.00, 15.15 after 119 min (+$215), high 16.35 (+$335); the other three targets have 1 to 19 minutes only. n=6, no claim.

F20 [V] Shadow give-back and trend on long_term (tables long_term_giveback_shadow, long_term_trend_shadow). Give-back fired on two lots: 390C would have sold at +$25 and 410C at +$15, against real target exits of +$394.86 and +$324.87. The trend shadow fired on 410C in profit (+$50 shadow vs +$324.87 real) and on 415C at a loss (-$25 vs +$224.87 real). n=2 each. This is consistent with CLAUDE.md's own warning that a give-back "sells on noise and cuts some winners". It is not a finding.

F21 [V] Stop slippage. Stops that fired and booked: -48%, -34%, -14%, -51%, 0%, -53%, -53%, -52%, -27%, -34% of premium paid (n=10; the first eight had a 50% rule, the last two the 25% rule). The two 25% stops booked -27% and -34%. Two of the ten (-14% and 0%) cannot be a 50% stop on their own fill price; the book may have averaged several lots [NV]. Likely cause of the overshoot: the bid is read once per 60 s and the sale pays the spread [NV exact split].

F22 [V] Overnight carry of a shared-ladder lot: 7 of 67 trips ended on a later date than they opened. Six are the 21 to 22 Sep venue incident. One is TSLA261009P00365000: opened 6 Oct 09:45 ET; a THETA exit fired only after "5.2 trading hours" (order_events 18:59 UTC, limit 1.09, cancelled; 19:15 UTC, limit 0.84, cancelled); sold 7 Oct 09:32 ET at 0.67 against 1.19 paid, -$52.12. Why no exit fired earlier is [NV] (host_gap starts 19 Oct).

### 2.5 The risk rules R1-R21

F23 [V] `RULES` in rules.py:1394-1416 has 21 functions in this order: R13, R8, R12, R9, R3, R1, R2, R4, R5, R6, R7, R10, R11, R17, R18, R15, R16, R14, R20, R21, R19. All run unless `stop_early`. Test count = number of test files whose text matches `r<n>_` or `R<n>` (rough; R5 and R11 are likely over-counted).

| Rule | Checks | Inputs | Bypass or weak point | Test files |
|---|---|---|---|---|
| R1 | spread needs margin account and $2,000 equity | account | gates a spread no proposer builds | 19 |
| R2 | position (not order) cost <= min(fraction x unmarked base, max_cost_per_contract); refuses all while capital record unknown. long_term uses flat $1,000 | held_cost_by_occ, config | for long_term the cap is $1,000, not 40% of base | 41 |
| R3 | spread <= 5% of mid, OI >= 200, premium >= $0.50 (long leg) | quote | OI "unknown" is refused | 26 |
| R4 | single-leg abs(delta) 0.08-0.65 | greeks | none found | 12 |
| R5 | spread width 15-30 | - | no spread is built | 5 |
| R6 | friction <= 1/4 of smallest target (stated, +50% of limit, quick-profit) = $3.00 a contract ceiling | cost_gate.py | long_term judged on its own target only (rules.py:543-547) | 42 |
| R7 | day's friction <= 5% of min(equity, capital) | friction_spent_today | none | 25 |
| R8 | limit orders only; finite price; qty > 0 | intent | exits skip it | 3 |
| R9 | quote age and spot lag; NaN refused | quote_age_s | live limit is 300 s (D3 clamp app.py:10034-10038), not the 1,200 s in config.py:770; spot-lag half cannot fire (rules.py:726-745) | 25 |
| R10 | candidate's own expiry IV kink >= 0.15 over next 3 expiries | iv_curve | none | 12 |
| R11 | no 0DTE open after 15:00 (13:00-3h on half days) | now | subsumed by R18 for buys | 5 |
| R12 | no uncovered short | legs | none | 6 |
| R13 | regular session only | submitted_at | exits skip it | 6 |
| R14 | cost <= float cash; maintenance excess >= 0 | AccountState | both figures are the same number today (rules.py:1121-1145) | 9 |
| R15 | open positions < 5; deployed + cost <= 95% of float equity | AccountState | long_term not exempt; basis marked | 22 |
| R16 | per-contract $1,500; day budget $1,500; 15 trades a day | spent_today, trades_today | long_term steps aside entirely (rules.py:945-946) | 32 |
| R17 | earnings and deliveries blackout, macro windows, calendar-gap refusal | tbot.data.events | same-day lift lapsed 22 Oct (events.py:890, 940); macro windows are entry-only | 26 |
| R18 | never buy an option expiring today | now | none | 10 |
| R19 | model may only lower (off by default) | board file | off | 5 |
| R20 | long_term fires per day <= 10 | long_term_trades_today | no limit by value | 5 |
| R21 | long_term open cost + candidate <= $2,000 | long_term_open_cost | R21 $2,000 exceeds R15's 95% of a $2,000 float, so R15 binds first | 3 |

F24 [V] The kill switch (`_kill_switch`, engine.py:6812-6852) uses realised loss only, divided by the lower of marked and at-cost float equity. Paper limit 0.50 (config.py:1188; bound max 0.50 config_table.py:275); prod 0.30 (config.py:2509). A kill is L2 (close only, ops/health.py:915). The cumulative drawdown halt (`float_state`, drawdown.py:190-226) halts when float equity <= float x (1 - fraction): paper 0.80 so $400 on a $2,000 float; prod 0.30 so $1,400. The losing-streak halt needs 2 consecutive traded days each losing >= 10% of float (config.py:1208-1214). It fired once, 7 Oct 2026 (days 5 Oct -$148.60 and 7 Oct -$104.24), and the operator cleared it 9 Oct [V ~/.trading-bot/losing_streak_halt.json]. The halts exist and one has run. No learning loop writes a risk brake. `shadow_auto_promotion` cannot write long_term keys, and the tunable keys are entry thresholds and long_term exit fractions (tier_promotion.py:106-113).

F25 [V] Measured loss versus those limits. Worst realised day -$360.26 on 10 Nov (2 trips). Second worst -$148.60 (5 Oct). Largest marked peak-to-trough in account_snapshot: -$823.50, from $2,325.50 (9 Nov 14:57 UTC) to $1,502.00 (10 Nov 13:30 UTC, the open): 35% of that peak and 41% of the $2,000 float. Neither paper brake would have fired (50% daily realised; $400 floor on float equity). The prod brakes (0.30) would not have fired on realised loss. The cumulative halt reads float equity (equity minus the swept reserve, drawdown.py:190-226). The snapshot stores total equity and not the reserve, so I cannot say if the prod 30% halt level ($1,400 on a $2,000 float) would have been crossed [NV].

### 2.6 Crash and shock handling, scenario by scenario

F26 [V] What the code does and what could go wrong.

| Scenario | What the code does | What could go wrong | Evidence |
|---|---|---|---|
| Fast crash inside the day (>= 2% in minutes) | Shared lots: stop on the bid each 60 s cycle; quick-profit sells a winner at +$12 (or 4% of price paid). The shock detector only records. | The 60 s read can miss a minute. TSLA moved >= 2% in one minute in 42 windows on 23 of 2,019 sessions and >= 3% in 5 minutes on 64 sessions (tape, 2.7). A stop prices at the bid read last cycle; the sale pays the spread. Winners are capped near +$12. | F21, 2.7 |
| Gap over the close | Shared lots are flat by 15:40. long_term lots are held overnight with no resting order; the stop fires on the first fresh printed bid after the open. | Loss can pass the -20% stop. 10 Nov 2026: stale pre-open quote (age 899 to 1,321 s) for 8 cycles, first fresh quote 09:38:31 ET, sold -21.7% and -22.4%. Equity marks showed -$728.50 at 09:30 against -$360.26 booked [NV why the mark was lower]. | position_price_snapshot; F25 |
| Data outage, chain stale | Capability ladder: critical source dead gives L2 (close only); one position unpriceable gives L1; impaired non-critical source gives L3. Exits still run in L1-L3. Marks fall back across four snapshots; a remembered quote can sell (flag "HELD ON A STALE BOOK" past 300 s, engine.py:313, 4410-4420). | The ladder sits at L3 or L2 almost always (below), so it carries little signal. long_term lots cannot be sold without a fresh printed bid. | health.py:827-960; capability_event |
| Venue unreachable | L0: no order of any kind, exits included (health.py:894-895; engine.py:1976-1988). Operator's decision. | Open lots cannot be closed. No resting stop exists. 9 events "venue did not answer: ClientException" (capability_event, Oct-Nov). | health.py:619-670 |
| TSLA trading halt, LULD pause | Nothing. No rule reads halt state. The Nasdaq halt feed is parsed (sources.py:894) and enters as a Tier-1 news item (news.py:138, 244) only. | LULD: a limit state not left in 15 s starts a 5-minute pause, extendable by 5; a pause in the last 10 minutes means no reopen (luldplan.com, 15 Nov 2026) [T2]. Sell orders are cancelled during a pause (docs/research file, Cboe FAQ, not re-fetched) [NV]. Exit retries would send into a halted name. | VALIDATION-end-to-end.md:550 "halts are unprotected" |
| Market-wide circuit breaker or early close | Calendar is pandas_market_calendars 5.4.0 (uv.lock:1536-1537). Flatten is minutes before the scheduled close. | A closure announced after the library release is unknown to the bot [NV]. A halt at 15:25 leaves no time to flatten. | market_calendar.py:1-9 |
| Expiry and exercise | Shared: DTE floor flatten at 15:30. R18 stops 0DTE buys. R12 stops short options. | long_term: nothing on expiry day (F9). A lot in the money at expiry is auto-exercised (F11). | long_term_exits.py:145-148 |
| Early-close day | Flatten and expiry minutes are relative to close, so 12:40 and 12:30. | Fri 27 Nov 2026 is a 13:00 close and also the 11/27 expiry date of 7 of the 12 long_term entries, including the last 7 [V]. | F5, F10 |
| Host sleep | `_stale_cycle` and `_clear_to_send` refuse to send if the clock jumped, and re-check the session at send time (engine.py:2604-2669). | 26 sleep gaps, 42.14 in-session hours, 19-30 Oct, all with no open lot. None after 30 Oct. The 9 Nov "late" gap (1.8 min) had 2 open lots. A sleeping host sends no stop. | host_gap table |
| Restart and reconcile | Venue reconcile every cycle before exits (engine.py:2013-2047). Portfolio is rebuilt from the ledger. | A lot opened before the process started gets no give-back and no loser-cut protection (exit_arms.py:668-673), and the trail memory is empty. The trend rung survives (bars). | exit_arms.py; CLAUDE.md 11 Nov entry |
| Event blackouts | R17 refuses new premium in earnings and deliveries windows and 13:30-15:30 around FOMC. long_term flattens 3 days before a Tesla event. | Macro events are entry-only: a long_term lot is held through FOMC, CPI and jobs. Q4 2026 deliveries date 2 Jan 2027 is a Saturday and flagged "cannot be right" (events.py:530-535). | events.py |
| Bid disappears | After 5 no-bid cycles the lot is marked $0 so the halts see the loss (engine.py:7322-7343). | The sale cannot be sent until someone bids. | engine.py |

F27 [V] Capability ladder use. Transitions: L0 165, L2 452, L3 761, L4 9 (capability_event, 4 Oct to 14 Nov). All 9 L4 events are on 5 Oct 14:19-17:07 UTC. The common reasons are "impaired: globe_newswire, webull_chain" (258) and "critical source down: webull_chain" (226). My duration estimate over in-session hours: L3 about 52%, L0 24%, L2 23%, L4 1% [approximate: only transitions are logged, and asleep periods carry the last level]. A non-critical news feed keeps the bot at L3 (half size, 0.75 confidence ceiling, ops/health.py:116-124). So the "five levels" are mostly two.

### 2.7 What TSLA did: shock sizes from the 1-minute tape

Method. Two CSV files in ~/.trading-bot/databento_cache, 1,730,015 rows, Nasdaq prints, first bar 2018-09-04, last 2026-09-16, 2,019 regular sessions, 2,018 close-to-close returns (from 2018-09-05). Split-adjusted as in section 1. Close = close of the last regular bar. Open = open of the first regular bar. A k-minute move = close of a bar over the close k minutes earlier, both inside one regular session, both bars present (873 regular minutes missing of 787,349 [V]). Tape ends 16 Sep 2026: the live ledger period (15 Sep to 12 Nov 2026) is not in it, so the worst day inside the bot's life is not measured here. [T1, n as stated]

F28 [V] Worst days, close to close (percent only; 2018-2022 dollar levels are split-adjusted).

| Date | Close to close | Overnight gap | Open to close | High/low range | Note |
|---|---|---|---|---|---|
| 2020-09-08 | -21.05% | -14.89% | -7.23% | 11.73% | worst day |
| 2020-03-16 | -18.66% | -14.23% | -5.17% | 11.89% | |
| 2020-02-05 | -17.28% | -7.30% | -10.76% | 20.12% | |
| 2020-03-18 | -15.87% | -9.51% | -7.03% | 15.50% | |
| 2025-03-10 | -15.46% | -3.86% | -12.06% | 15.07% | 5th worst |
| 2026-07-23 | -14.62% | -8.74% | -6.45% | 8.32% | 6th; worst in the last 2 years by gap |

Worst overnight gaps: 2020-09-08 -14.89%, 2020-03-16 -14.23%, 2020-03-09 -13.91%, 2018-09-28 -12.05%, 2019-07-25 -11.97%. Largest up days: 2025-04-09 +22.75%, 2024-10-24 +22.00%, 2020-02-03 +19.95%. Largest open-to-close fall: 2021-11-09 -12.79%.

F29 [V] Distribution, 2,018 sessions. Close-to-close: median abs r 2.02%, p95 8.05%, p99 13.65%; days at or below -5%: 142 (7.0%), -10%: 23 (1.1%); at or above +5%: 173, +10%: 34. Overnight gap: median abs gap 1.03%, p95 4.99%; days at or below -5%: 43 (2.1%), -10%: 7; at or above +5%: 58, +10%: 11. Share of squared daily move that is the overnight gap: 38.4%. (The PRD says 41.1% of absolute movement is overnight; different measure.) Last 2 years only (2024-09-17 to 2026-09-16, n=501): gap at or below -5.3% on 8 days (1.6%). Worst year-by-year close-to-close is -12% to -21% every year from 2018 to 2026 [V].

F30 [V] Shock sizes inside the session (all regular-hours windows, 2018-2026).

| Window | n windows | median abs | p95 | p99 | p99.9 | max | days with >= 2% | days with >= 3% | days with >= 5% |
|---|---|---|---|---|---|---|---|---|---|
| 1 min | 784,102 | 0.066% | 0.302% | 0.545% | 1.04% | 5.59% (2018-09-18 11:42, down) | 23 | 7 | 1 |
| 3 min | 780,022 | 0.114% | 0.520% | 0.921% | 1.76% | 7.27% (2020-02-04 15:54, down) | 132 | 36 | 3 |
| 5 min | 775,982 | 0.148% | 0.663% | 1.167% | 2.21% | 9.12% (2025-04-07 10:13, up) | 244 | 64 | 10 |
| 10 min | 765,912 | 0.211% | 0.910% | 1.592% | 3.04% | 10.25% (2025-04-07 10:17, up) | 490 | 138 | 28 |
| 30 min | 725,610 | 0.357% | 1.520% | 2.572% | 4.86% | 18.60% (2020-03-19 10:14, up) | 1,023 | 394 | 69 |

Worst down moves: 1 min -5.59% (2018-09-18); 5 min -8.40% (2020-02-04 15:54); 10 min -9.03% (2020-02-04 15:58); 30 min -10.80% (2020-03-17 10:00). Largest single-minute bar high/low range 5.98%. Down-only days with >= 3% in 5 min: 43. The shock.py trigger (>= 2% over 10 min, shock.py:81-86) fires on 490 of 2,019 sessions (24%): it is a frequent event, not a crash flag. A crash-sized flag (>= 5% in 10 min) is 28 sessions in 8 years (1.4%), 17 of them down.

F31 [V] Where the exit dials sit against that noise (MODELLED, first order, from recorded entry delta and price; spot level about $380 from ledger strikes). Opening-drive lots (n=62): median premium $0.97, delta 0.13. A -25% stop is a $1.92 adverse spot move (0.50%), inside the 5-minute p95 (0.66%). The +$12 tier needs about $0.92 (0.24%) in favour, about 1.6 times the 5-minute median (0.15%) [T1 inputs, T4 arithmetic]. long_term lots (n=4 with greeks): median premium $6.47, delta 0.32. A -20% stop is $3.98 (1.05%). 22.3% of overnight gaps (451 of 2,018) are at or below -1.05% and 26.9% at or above +1.05%. A gap of 5.3% or more (the size that erases a $6.47, delta-0.32 premium at first order) happened on 2.0% (down) and 2.7% (up) of nights. The first-order loss is an upper bound for a long option on a down move (gamma helps), so treat the 5.3% as a rough line.

F32 [V] Daily theta of the recorded opening-drive entries: median 46% of premium a day, p10 24%, p90 70% (n=71 with theta). Holding such a lot overnight is not a plan; the flatten is doing real work.

### 2.8 Paper walk-through: the 5 worst days (plus the 6th)

All lines below are MODELLED, first order, delta x gap on a $380 spot, premium and delta from recorded medians. Sign and size are the point, not the cents. Rules as they stand on 15 Nov 2026 on the paper profile.

| Day (gap / open-to-close) | long_term CALL held from the prior close (premium $647, delta 0.32) | long_term PUT held from the prior close | Shared-ladder CALL opened that morning (about $97, delta 0.13) | Shared-ladder PUT opened that morning |
|---|---|---|---|---|
| 2020-09-08 (-14.9% / -7.2%) | Gap is $56.6, first-order option move -$18.1 a share, more than the $6.47 premium. Premium nearly gone. The -20% stop sells at the first fresh printed bid after the open: realised loss near -80% to -100% ($520 to $647 a contract) | First-order +$18.1 a share (+280%). TARGET (+15%) fires on first fresh bid; the order sells at the open bid. Profit taken at the open, not at the low | Stop (-25%) fires within 1-2 cycles; loss -$24 to -$97 depending on whether the bid collapses between reads | Quick-profit sells at about +$12 within the first favourable cycle; the underlying then falls 5% to 7% more |
| 2020-03-16 (-14.2% / -5.2%) | Gap $54.1, -$17.3 a share: same as above | Same as above | Same | Same |
| 2020-02-05 (-7.3% / -10.8%) | Gap $27.7, -$8.9 a share: still more than the premium. Premium nearly gone | +$8.9 (+138%) taken at the open | Same | Quick-profit at +$12; day falls 10.8% |
| 2020-03-18 (-9.5% / -7.0%) | Gap $36.1, -$11.6: premium gone | +$11.6 taken at the open | Same | Same |
| 2025-03-10 (-3.9% / -12.1%) | Gap $14.7, -$4.7 a share (-73%, less with gamma); the day then falls 12% more. The stop sells on the first fresh bid: likely -50% to -73% | +$4.7 (+73%) taken at the open, then 12% more is missed | Opened before the fall: -25% stop in 1-2 cycles | Quick-profit at +$12; most of the 12% fall is missed |
| 2026-07-23 (-8.7% / -6.5%) | Gap $33.2, -$10.6: premium gone | +$10.6 taken at the open | Same | Same |

What the walk-through shows. [T4 on the arithmetic, T1 on the tape and the lot sizes]
1. The -20% stop of a long_term lot is not a -20% loss when the market gaps. On a gap of 3.9% to 14.9% the first-order loss is 73% to 100% of the premium (an upper bound; gamma helps a long call). A long_term lot has no resting order and no defined worst case below the premium. The recorded case on 9-10 Nov 2026 booked -21.7% and -22.4%, because that gap was small (n=1).
2. The shared ladder is flat before each of these gaps (15:40 flatten), so the gap itself cannot reach it. Its crash risk is the intraday move after entry. Its loss is bounded by the premium of each lot.
3. The ladder is built to cut the crash payoff short. A long put in a crash is sold at +$12 (or 4% of price paid) at the first favourable cycle, and a long call is sold at -25% (the 50% paper-era stop was bigger). TSLA fell a further 5.2% to 12.1% from the open to the close on all six of these days. This is the exact choice CLAUDE.md records as the operator's own ("whenever you see profits ... you have to exit it", PROFIT-TURN). It is not a bug. It means the bot cannot earn from the tail it fears.
4. A sale in a crash needs the venue, a fresh bid, and a calendar that knows the session. Each of those can fail at the same time that the market is worst (2.6).

### 2.9 Portfolio-level risk and what a prod profile needs

F33 [V] Largest loss the code allows (paper, today). There is no limit on a day's loss in dollars other than these.
- Shared strategies: R16 allows $1,500 of new premium a day (spent_today) and 15 trades; R2 caps one position at min(40% of the unmarked float, $1,500); R15 caps five positions and 95% of float equity deployed (rules.py:1105-1117).
- long_term: R16 steps aside (rules.py:945-946). R2 caps one contract at $1,000. R21 caps open long_term cost at $2,000. R15 still applies, so about $1,900 on a $2,000 float. R20 allows 10 fires a day.
- So a gap through every open long_term lot can lose up to about 95% of the float in one open. Per-position stops do not change this (F8, 2.8).
- Kill switch: realised only, 50% (paper). It does not see an unrealised crash with lots open (engine.py:6812-6852).
- No direction cap and no net-delta cap exists: 10 of 12 long_term entries were calls. All lots are TSLA, so correlation is 1. R15 counts positions, not direction.

F34 [V] Buying power and margin. `AccountState.buying_power` = float cash; `maintenance_excess` = equity minus held at market = cash (engine.py:7903-7969). The model assumes a fully paid long-premium book. It has no term for exercise cost (100 x strike, about $40,000 on TSLA) and no broker-reported margin field. account_type "margin" (config.py:173).

F35 [V] What a prod profile has today. PROD_CEILINGS: drawdown halt 0.30, kill switch 0.30, 1 concurrent position, 60% exposure, 1 drive fire a day, position fraction 0.25, contract cost $250, day budget $900, DTE 45 (config.py:2507-2529). PROD_PINNED: quick-profit off, hold 2 h, stop 0.50, give-back off, loser cut off, trend "off", decay horizon 2 h. long_term, macd_rsi, shadow auto-promotion pinned off. First five real sessions: 1 position, 2 trades a day (money.py:431-456). The opening drive refuses to run on prod (config.py:1228-1231 comment). The docs say the system is NOT READY for real money (REAL-MONEY-READINESS.md, 28 Oct 2026: net -$291.49, max drawdown 48.5%, all six checks fail) [V text]. Since then the ledger net is +$1,149.80, almost all from 12 long_term trips in 8 days, which is not a record [V].

What a prod profile still lacks, from this read: (1) a venue-resident protective order or an equivalent that survives a dead process (config.py:866-882); (2) any expiry-day and exercise handling for a held lot; (3) any halt rule; (4) a measured fill model for a fast market on a real venue (paper fills print above the limit, 2.3); (5) the trailing stop pinned (F4); (6) host uptime proof (26 sleep gaps, F26); (7) a daily loss limit that counts unrealised loss.

## 3 Enhancement points and gaps

Effort: S small, M medium, L large. Verdict: DO = build after the operator agrees; STUDY = measure first; SKIP = not worth it now. No item here claims an edge. Items I3-1 and I3-4 are safety fixes, not profit ideas.

### 3.1 Selling

| ID | What is missing or could improve | Evidence tier + source | Why it matters | How to close it (no code) | Data needed | Rules touched | Prior work | Effort | Risk | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| I3-1 | long_term exit has no DTE floor or expiry-day sale. Only `days_left < 0` is tested. | T1 (12 entries, all DTE 14-21 vs 45-day ceiling; 7 of 12 expire Fri 27 Nov, a 13:00 close); T2 (OCC SR-OCC-2007-18 $0.01 rule; Webull FAQ 10614 fetched 15 Nov 2026); code long_term_exits.py:145-148 | A lot that is neither +15% nor -20% by expiry rides to the bell. An in-the-money long option is auto-exercised: 100 shares, about $40,000, on a $2,000 float. The engine's write-off text assumes this never happens (engine.py:7390). | Add an expiry-day sale to the isolated long_term exit, a stated number of minutes before the close (relative, so early closes work). Refuse a long_term entry whose expiry is inside the hold window. Name a regression test after the mistake. | None | Keeps CLAUDE.md "long_term has its own exit" (isolated). Touches no model boundary. | Shared ladder has `min_dte_to_hold` (exits.py:519); long_term design chose isolation (long-term.md) | S | Edits a live paper path; might sell a winner on expiry day | DO |
| I3-2 | long_term sells only on a fresh printed bid; shared ladder sells a stop on any quote. | T1 n=1: 10 Nov, 8 cycles on a quote 899-1,321 s old (stale bid 5.05, first fresh bid 7.00 at 09:38:31 ET); code exits.py:41-84 vs long_term_exits.py:158-196 | In a real crash with a dead feed the stop waits. In this one case the stale bid was far below the fresh one, so selling on it may have been worse. | Record, for every long_term lot, the first fresh bid after each open and its delay. Decide only with 30 such opens. | position_price_snapshot (exists since 29 Oct) | "Freshness may only add exits" (exits.py:82-84); unknown is not zero | F11 study: stale-mark refusal cost -$54,470 over 139,000 replayed positions (exits.py:75-84) | S | Low | STUDY |
| I3-3 | No resting protective order. A dead process, a sleeping host or a venue outage leaves every lot without a stop. | T1 (26 sleep gaps, 42.14 in-session hours, 19-30 Oct; 9 "venue did not answer"); config.py:866-882 | Prod cannot rely on a laptop. Paper lost the same safety net in sleep gaps (no lot was open then; by luck). | Test, one contract at a time, which order types the Webull paper account accepts (the config says "documented and not measured"). Then decide arming with the existing release-before-exit interlock. | One-contract acceptance tests; Webull API behaviour | R-level: "reconcile with the venue"; double-sell hazard (engine.py:4936-4943) | Protective stage built and disarmed (engine.py `_refresh_protection`; config.py:857) | L | Two sells on one lot = a naked short. Four earlier designs died on it (engine.py:4943) | STUDY |
| I3-4 | Trailing stop is on by default and is not in PROD_PINNED. | T4; config.py:921; PROD_PINNED 3203-3240; app.py:11252 | Prod is said to run "the ladder it was measured on". A sized trail also suppresses the +50% target (exits.py:2390-2397). That is a third difference from the old ladder. | Pin `exit_trailing_enabled` False on prod, or write the difference into CLAUDE.md section 4 with the operator's words. | None | "A prod profile stays pinned conservative" | PROFIT-TURN verifier found two prod differences (CLAUDE.md section 4) | S | Low | DO |
| I3-5 | Stop overshoot is not measured per stop. Booked stops: -27% and -34% under the 25% rule (n=2); -48% to -53% under the 50% rule. | T1 n=10; F21 | The stop is the only bound on a loser. Its real distance from the rule sets the real worst case. | For each stop store: bid at the decision, bid at order, fill, and cycle gap. Read the 5 s held-watch publish stream as evidence only (act mode is "not built yet", config.py:2436). | position_price_snapshot, held_watch jsonl | "No replay exists at a 2 to 3 second cadence" (CLAUDE.md section 4) | wk-dynamic-exit-replay (stop levels) | S | None | STUDY |
| I3-6 | Quick-profit, give-back and trend cut the winner short, and TIME sells at a loss 25 times in 26. | T1 (F16, F17, F20) | These choices are the operator's. They are why the bot cannot earn from a crash. | No new work. Keep the shadow arms and the post-exit trace running; judge at 30 independent windows. | post_exit_price_trace for shared lots (I3-12) | Learning floor 30 | LEDGER T03: 13 exits all negative; best no-stop -$2.70 | - | - | SKIP (already tested) |
| I3-7 | Give-back or trend rung on long_term. | T1 n=2 each (F20): both would have cut +$395 and +$325 winners | The operator asked for reversal protection (LONG-TERM-GIVEBACK-SHADOW). The shadow says it would have cost money on both lots. | Leave shadow-only. Do not apply below 30 lots. | long_term shadow tables | 30 floor; 11 Nov trend shadow entry | CLAUDE.md 10-11 Nov entries; F10 "0 wins in 6 stops" | - | - | SKIP |

### 3.2 Crash, shock and portfolio risk

| ID | What is missing or could improve | Evidence tier + source | Why it matters | How to close it (no code) | Data needed | Rules touched | Prior work | Effort | Risk | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| I3-8 | Shock detector only records. Nothing uses it defensively. Its 2%/10-min trigger fires on 24% of sessions, so it cannot be a crash flag. | T1 (tape F30: >= 5% in 10 min is 28 sessions in 8 years, 17 down); shock.py:81-86; live: 23 shock_down rows on 2 days (25 Sep, 5 Nov), 0 shock_up | A crash flag must be rare. A defensive flag needs no direction: it would only freeze new risk or tighten lots. | Record a second, rarer reading (>= 5% in 10 min, and >= 3% in 5 min). Write what the open lots did in the next 30 min. Judge after 30 independent episodes (many years at this rate; or buy history). | 1-min tape (held); OPRA for stress days (priced in LEDGER N1: stress episodes are the scarce thing) | 30 floor; recorded vs modelled never blended | PRD-shock-detector: directional use dead both ways (1,518 sessions); defensive use not tested [no test found] | M | Underpowered: 28 sessions cluster in 2020 and Apr 2025 | STUDY |
| I3-9 | No rule reads a TSLA trading halt. The Nasdaq halt feed arrives only as a news item. | T2 (luldplan.com: 15 s limit state then 5-min pause, extendable; no reopen if the pause is in the last 10 min); T1 (feed parsed, sources.py:894); VALIDATION-end-to-end.md:550 | Exit retries into a halted name waste cycles and mislead the "EXIT NOT FILLING" alarm. | Read the existing halt item as a flag: no new entry, no exit retry while halted, show it. Check how late the RSS item is first. | Halt feed latency (not measured) | R13-style gate | Halt parser built and tested | M | A late or wrong flag could block a real exit | STUDY (low) |
| I3-10 | Daily brakes do not count unrealised loss. Paper: kill 0.50, halt 0.80. Worst realised day -$360 (18% of float), marked trough -$823.50 (41% of the $2,000 float, 10 Nov). Neither brake came near. | T1 (23 exit days); engine.py:6812-6852; config.py:172, 1188 | On prod (0.30) a marked trough of this size could matter. On paper the operator chose wide brakes to learn. | For prod only: study a freeze of NEW risk when marked daily loss passes a stated level. Keep forced exits to the existing rules. Store the reserve beside equity so the halt level can be rebuilt. | Reserve in account_snapshot (not stored) | "Prod stays pinned conservative"; kill switch is realised-only by design (engine.py:6813-6818) | Brake ordering test (config.py:1148) | S to study, M to build | Halting on an unrealised dip stops the bot at the worst moment (engine.py:6813-6818) | STUDY (prod only) |
| I3-11 | No cap on direction or net delta. 10 of 12 long_term entries were calls; five calls are one bet on one stock. | T1 (ledger) + T4 | A gap against the book hits all lots at once (2.8). R15 counts lots. | First record net delta and call/put split every cycle. Then choose a cap. | greeks per lot at every cycle (4 of 12 long_term entries have greeks in meta) | CLAUDE.md "a per-position limit says nothing about the portfolio" | R15 (count + 95% exposure) | S to record | Low | STUDY |
| I3-12 | Overnight carry of long_term lots is not graded apart from intraday. 4 of 12 trips were overnight: +$259.46 net (n=4: +224.86, -195.13, -165.13, +394.86); the 8 intraday trips +$1,348.91. | T1 n=4 and n=8, one trending stretch | Overnight is where the gap lives (38% of squared daily move; 22% of nights open 1.05% or more lower, the stop line for a call). The sample cannot tell if carrying pays. | Tag each trip overnight or intraday. Report separately. No rule change below 30 each. | ledger (held) | 30 floor | CLAUDE.md 5 Nov: "entire real record is still 4 trades" has grown to 12 | S | None | STUDY |
| I3-13 | Event flatten covers only Tesla earnings and deliveries. FOMC, CPI and jobs windows are entry-only. The Q4 2026 deliveries date (2 Jan 2027, a Saturday) is flagged "cannot be right". | T1 (event_study.json, pre-registered 30-min range vs controls: FOMC 1.87x n=53; CPI 2.88x n=73; jobs 2.44x n=67, label FINDING); events.py:530-535 | A multi-day lot rides through a window that doubles the 30-min range. Direction is unknown. | Measure loss of held lots across macro days vs control days (needs 30 lot-days). Fix or confirm the Jan date first. | long_term trips; calendar | R17 | R17 macro window (rules.py:1250-1266) | S | Low | STUDY (low) |
| I3-14 | The capability ladder carries little signal. L3 (half size, 0.75 confidence cap) is the normal state because a non-critical news feed is always "impaired". L4 was reached on 5 Oct only. | T1 (capability_event: L0 165, L2 452, L3 761, L4 9 transitions; reasons) | When the ladder is always L3, a real data failure looks the same as an ordinary day. It also halves paper size all the time. | Let only the chain, the spot and the venue set the level. Keep news health as its own label. | None | "Every component has a defined degraded mode" (section 6) | health.py group rule (peers) | M | Changes live sizing (more size) | STUDY |
| I3-15 | Fill model for a fast market on a real venue is not measured. Paper sells print at or above the limit (median +$4.5 on stops, n=10). | T1 (F15); LEDGER T06 | Prod fills in a crash are unknown. The 0.12 round-trip fee and the paper venue are kind. | Stage 2 of the roadmap: smallest real size first, then compare 30 fills. | Real fills | "Simulator is pessimistic" (section 4) | REAL-MONEY-ROADMAP stage 2 | L | Real money | STUDY (prod gate) |
| I3-16 | Hedges or spreads as crash protection. | T1 (LEDGER T04: verticals worst on 33 sessions with no stress day); T2 (T07: buyers lose) | A hedge costs theta. The loss of a long lot is already capped at its premium. | None now. Reopen only if a pre-registered defined-risk test with stress days clears. | Stress-day OPRA (LEDGER N1) | - | LEDGER T04, T09, P1, P3 | - | - | SKIP |

### 3.3 Data to store (what is missing for sell and crash questions)

| ID | What is missing | Evidence tier + source | Why it matters | How to close it (no code) | Data needed | Rules touched | Prior work | Effort | Risk | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| I3-17 | (a) No post-exit price trace for shared-ladder exits (only 6 long_term closes since 10 Nov). (b) account_snapshot stores total equity but not the float/reserve split. (c) long_term entries carry greeks in 4 of 12 records. (d) `vega` is 0.0 in 11 of 72 recorded entry greeks, which reads as a measurement. (e) The shock reading is stored only when it fires, not its size each cycle. | T1 (queries in section 1) | (a) cannot judge any give-back or quick-profit sale; (b) the halt level cannot be rebuilt; (c)(d) risk per lot is not rebuilt; (e) no baseline for a rarer flag. | Extend the trace to every exit. Store reserve and float equity. Write greeks on every entry. Store unreadable vega as None. Store the 5- and 10-minute move every cycle. | Disk is small: market_detail is 2.5 MB | "Unknown is not zero" (vega); "data provenance travels" | post_exit_price_trace writer exists for long_term | S | Low | DO |

Evidence tags above: tier T1 means measured in our data at the n given. Nothing here was measured on 30 or more independent windows except the tape counts in 2.7.

## 4 Already done or already refuted

Do not present these as new.

| Idea | Result | Source |
|---|---|---|
| Find an exit rule that makes the entries pay | 13 exits replayed on the same entries: all negative; best no-stop -$2.70, $12 tier + 60 min -$2.38, hold to close -$13.16; the ladder needs about a 70% hit rate and gets 59%. Credence 4%. Already tested. | LEDGER T03 (forensics-2026-10-16.md; wk-dynamic-exit-replay-2026-10-13.md) |
| Exits cannot fix entries | A random-time buyer on the live ladder loses about $4.58 a trade (CI -6.56 to -2.86). Skill undetectable, not excluded. | LEDGER T02 |
| Dynamic exit design (give-back, 25% stop, chart exit, loser cut) | On 11 to 14 real lots the shipped ladder totals -$21.32 against the old -$29.32 (in-sample, below the floor). Every total negative. The loser cut costs -$22 / -$18 on real lots and gains on research sets. Hypotheses by decision, not findings. | CLAUDE.md section 4, 13 Oct entries |
| Persistence before a stop (N = 2, 3, 4 cycles) | Lost $6,598, $4,243, $10,390 over 139,000 replayed positions against N = 1. Rejected. | exits.py:56-73 |
| Refuse to act on a stale mark | Holding instead of stopping costs -$54,470 (-$10.55 per stop). Freshness may only add an exit. Rejected. | exits.py:75-84 |
| Sell at the top, buy at the bottom (reversal re-buy) | Even a perfect oracle earns about what a random path offers (2,002 sessions, 3 Oct 2026). Not built. | CLAUDE.md section 4, 11 Nov entry |
| Trade the direction of a shock, either way | Continuation 42.5% to 47.2% against about 53% needed (n=1,518 sessions, 2018-2024). Fade fell from 57.5% to 52.7% on the 2024-2026 holdout, lower bound 40.7%, refused. | PRD-shock-detector 2.1-2.3; PLAN-shock-trading 1.3-1.4 |
| Conditional shock score ("compare with past shocks") | Every bucket 40.1% to 45.5%. Nothing separates. | PRD-shock-detector 2.2 |
| Quick-profit tier as an edge | 22 live lots replay at -$167 (-$7.57 a lot); 1-DTE expectancy -$7.75 a trade. A hypothesis by decision. | CLAUDE.md DECAY-HORIZON entry |
| Long-term strategy edge | 21 real sessions: every real variant lost at bid and mid; 1,800-cell sweep chose a 20% stop for being least contaminated, not for profit. | CLAUDE.md LONG-TERM entry |
| Defined-risk spreads and condors | Verticals worst on 33 sessions; condor Stage 2 mostly NOT SURVIVED; best cell tail loss $382 on one trade; no stress day in the 33 sessions. | LEDGER T04, T09, T09b, R3 |
| R17's "-11%, t = 19.55" | A published cross-section of 32,758 announcements, not a TSLA number. TSLA's own 32 earnings give t about 0.6; the study here is INSUFFICIENT (n=15 and 25). The rule stays because refusing is the safe side. | LEDGER T08; event_study.json kinds.earnings |
| R18's "-4.71%, t = -10.09" | Citation corrected in R4 refute: 890k option trades, -4.71% univariate, -2.3% to -2.95% controlled. | LEDGER T07, R4 |
| Host sleep | Cadence audit found the host asleep in 6 of 12 sessions; the host-clock guard was built. Sleep gaps ended 30 Oct. | LEDGER T11; host_gap table |
| Real-money readiness | NOT READY on all six checks (28 Oct). Plan: stage by stage, per strategy. | REAL-MONEY-READINESS.md; ROADMAP |
| Controls already built | Kill switch; cumulative drawdown halt; losing-streak halt (fired once); five-level ladder; venue halt; host-clock guard; release-aware flatten (R17D-B); expiry flatten; stranded and expired write-off; exit concession and retry; venue interlock; protective stage (disarmed). | engine.py; health.py; exits.py |

## 5 NOT VERIFIED

1. How the Webull paper venue fills a sell in a true crash (halted name, empty book, 5% moves in minutes). The ledger shows calm-day fills only (n=79).
2. Whether the Webull paper account accepts a resting stop on an option (config.py:866-877 calls it "documented and not measured").
3. What Webull paper does with an in-the-money long option at expiry (the Webull FAQ describes live accounts; page contradicts itself on 4:00 PM vs 4:30 PM).
4. Whether pandas_market_calendars 5.4.0 knows of an ad hoc closure announced late.
5. Latency of the Nasdaq halt RSS feed; whether a halt would reach the bot before an exit retry.
6. Why the 10 Nov 09:30 mark (-$728.50) was $227 lower than the booked result (-$360.26) on the same lots.
7. Why a shared-ladder put on 6 Oct held 5.2 trading hours before a THETA exit fired (host_gap starts 19 Oct, so sleep cannot be ruled in or out).
8. Cboe's rule that open option orders are cancelled in an underlying pause: I read it only in docs/research/us-equity-options-market-rules-and-edge-cases-a-rule-enforci.md and did not re-fetch the Cboe page.
9. Whether prod could size a trail (needs 30 one-minute returns) and so differs from the old ladder.
10. The float/reserve split at the 10 Nov trough, so whether the prod 30% halt would have fired.
11. Capability-level shares of in-session time are approximate (only transitions are logged).
12. Tape limits: Nasdaq prints only; the open print can differ from the consolidated open; early-close days are not special-cased; the tape ends 16 Sep 2026 so the 10 Nov gap is not in it.
13. Parts I did not read: LEDGER lines 87-231 in full, exits.py 1246-1637 (SpotTrail, trail sizing), exit_arms.py 300-577 and 726-1121, the rest of PLAN-shock-trading, the dashboard and API code. Statements about those areas come from docstrings elsewhere and are not checked.
14. Whether any alert path exists outside the dashboard when the venue is down and lots are open. I did not look for one.

## 6 Sources

Repo files (REPO = /Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git, read 15 Nov 2026).
- CLAUDE.md sections 1-8 and Working practice; docs/audit/research/LEDGER-what-has-been-tried.md; docs/TEJAS-REVIEW.md; docs/PRD-shock-detector.md; docs/PLAN-shock-trading.md; docs/REAL-MONEY-READINESS.md; docs/REAL-MONEY-ROADMAP.md; docs/VALIDATION-end-to-end.md (line 548-550); docs/long-term.md; docs/research/us-equity-options-market-rules-and-edge-cases-a-rule-enforci.md.
- src/tbot/risk/exits.py; risk/exit_arms.py; risk/rules.py; risk/drawdown.py; risk/portfolio.py; paper_trading/risk/long_term_exits.py; paper_trading/compute/long_term.py; ops/health.py; engine.py; app.py (10034-10038, 11243-11300); config.py; storage/config_table.py; compute/shock.py; data/sources.py; data/events.py; market_calendar.py; money.py; learning/tier_promotion.py; uv.lock.
- tests/ (file names only): test_long_term_exits_decide.py, test_long_term_exit_isolation.py, test_r17_same_day.py, and the R-rule counts in 2.5.

Local data (read only).
- ~/.trading-bot/tbot.sqlite3 tables fill, order_events, option_contract, account_snapshot, capital_event, capability_event, host_gap, position_price_snapshot, post_exit_price_trace, exit_shadow, long_term_giveback_shadow, long_term_trend_shadow, signal_reading.
- ~/.trading-bot/event_study.json; ~/.trading-bot/databento_cache/timeseries.get_range.a929db2dd93cec593d157db580f32cf9.bin and ...261cf2c7710d171152a62b72759596be.bin (CSV text); losing_streak_halt.json; config_cache.json; checkpoint.json.

Web (fetched 15 Nov 2026, neutral agent string, robots.txt checked first).
- https://www.luldplan.com/ (robots.txt: "User-agent: *" with no Disallow). Bands, doubling 3:35-4:00 pm, 15-second limit state, 5-minute pause, no reopen in the last 10 minutes.
- https://www.govinfo.gov/content/pkg/FR-2008-01-24/html/E8-1155.htm. OCC Rule 805 threshold $.05 to $.01, File SR-OCC-2007-18.
- https://www.webull.com/help/faq/10614-Option-Expiration-Exercise-Assignment-and-Potential-Risks (robots.txt does not disallow /help). Auto-exercise at $0.01 in the money; liquidation if equity is short; Do-Not-Exercise cut-off 4:30 PM EST (page also says 4:00 PM).
- https://www.theocc.com: not used. robots.txt returned HTTP 403 (Cloudflare challenge) to a neutral client.
