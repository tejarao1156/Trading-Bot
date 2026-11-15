# I2: How we buy and how we predict (read-only research, 15 Nov 2026, Sunday, market closed)

Agent prefix: I2. Evidence tiers: T1 = measured in our own data, T2 = primary source or paper, T3 = secondary source, T4 = reasoning only. Tags: [V] verified, [NV] not verified. Repo paths are relative to `src/tbot/` unless stated. Ledger means `~/.trading-bot/tbot.sqlite3` (the file `ledger.sqlite3` in that folder is 0 bytes and holds nothing).

## 1 Scope and method

What I read. CLAUDE.md sections 1-8 and Working practice; the whole LEDGER (row ids, long rows in part); `docs/TEJAS-REVIEW.md` (first 120 lines). Source in full: `paper_trading/compute/long_term.py`, `risk/long_term_exits.py`, `risk/rules.py` (R1-R21), `risk/order.py`, `compute/contract_selection.py`. Source in part: `opening_drive.py`, `macd_rsi.py`, `signal_desk.py`, `lab_signals.py`, `learning/earned.py`, `learning/tier_promotion.py`, `compute/conviction.py`, `compute/kronos_forecast.py`, `llm/shadow.py`, `risk/jev_hook.py`, `broker/webull.py`, `broker/simulator.py`, `broker/fees.py`, `app.py` proposers.

What I queried (all read-only). Python `sqlite3` with `mode=ro` on the ledger, `llm.sqlite3`; JSON files in `~/.trading-bot` (config_cache, calibration, boards, lab_events.jsonl with 57,473 lines); the option-book parquet through the repo venv python with `-B -I` (read only). I ran no repo script, no test, no bot code. One web page was fetched (Webull options API doc). `robots.txt` on that host returned HTTP 404, so no rule forbids it.

Counts. 163 fills, 288 order events, 80 FIFO round trips (79 at the Webull venue, 1 at the simulator), 114 decision rows, 39,144 rejection rows, 1,243 shadow predictions, 699 long-term shadow predictions, 3,293 signal readings, 547 lab trades from 29 books, 5 Jev rows.

Pairing method. FIFO per (venue, contract), net P&L = (sell price minus buy price) x 100 minus recorded fees. [V] Check 1: this reproduces `entry-time-of-day.md` exactly at 23 Oct (58 trips, -$598.45, mean -$10.32, sd $33.42). [V] Check 2: the 79 Webull trips sum to +$1,149.80, equal to `account_snapshot.realized_pnl` 1149.7995 at 2026-11-15 05:53 UTC. It does not reproduce the LEDGER header (56 trips, -$520.25 at 16 Oct): I get 57 trips, -$585.33 at that date [NV: cause unknown, likely cut-off time of day].

Independent windows. I use the repo's sweep (`learning/shadow.py:1341`, `risk/exit_arms.py:1037`): sort by end, keep a window only if it starts at or after the last kept end. I claim nothing below 30 independent windows.

Read-only limits. The working tree is branch `base_tsla` with uncommitted edits in 15 or more files (`git status`). The bot (pid 77432) has run since 14 Nov 16:02 ET from this tree. `src/tbot/shadow_learning/strategy_space/` has no `.py` files in git or on disk, although CLAUDE.md line 622 names a 12-file package [V: `git ls-files` empty].

## 2 Findings

**F1 [V] Only one of the four strategies places orders today.** `~/.trading-bot/config_cache.json` (saved 14 Nov 16:02 ET) holds `opening_drive_mode`, `macd_rsi_mode`, `signal_desk_mode` = "shadow" and `long_term_mode` = "act". Only the exact string "act" is paper tier (`learning/tier_promotion.py:190-198`). The built-in default for the drive is also "shadow" (`config.py:1787`). The last fill of any other strategy is 2026-10-29 (ledger). The brief's phrase "four live strategies" does not match the config on 15 Nov: three are shadow.

**F2 [V] Buy logic per strategy (question a).** All four build one single-leg BUY, one contract, a marketable limit at the repriced ask, and face all 21 rules in `RULES` (`risk/rules.py:1394-1416`).

| Strategy | Trigger and direction | Contract pick | Confidence | Exits (paper values) |
|---|---|---|---|---|
| opening_drive (shadow) | Move from the official open of 0.15% or more, window 09:31-15:30 (`opening_drive_move_threshold` 0.0015, end 360 min), direction = sign of the move (follow), up = call, down = put. `shadow_learning/compute/opening_drive.py:1157`. Chart gate is in "record" mode: it blocks nothing. Re-fire gap 1 min, 15 fires a day. | `compute/contract_selection.py:752-913`. Hard stages in order: DTE 1 to 90; rich-expiry skip (premium band 0.09); decay at most 130% of premium a day (theta budget 0.20 x 6.5 h / 1.0 h horizon); side; quoted since open; delta 0.08-0.65; spread at most 5% of mid, open interest 200 or more, mid 0.50 or more; budget at ask and at offer; cost gate (friction x 4 at most the smaller of target, +50%, $12 or 4%); not held; not cooled off. Then the nearest expiry that survives, then the highest absolute delta in it (lines 912-913). | Constant prior 0.55 (`opening_drive.py:301`), replaced by `earned_confidence` (`learning/earned.py`), capped by the ladder ceiling, compared with `learning_act_threshold` 0.33 (`app.py:6474-6490`). | Ladder in `risk/exits.py`: target +50% (line 246), stop 25% (paper), quick profit max($12, 4% of price), give-back (gate $5, 25% of peak), theta budget 20%, hold 1.0 h (4 h ceiling), flat 20 min before close. |
| macd_rsi (shadow) | Closed 5-minute bar: RSI(14) 30 or less, MACD histogram under zero and turning up = call; mirror = put; ignored if ADX(14) under 20. Window minute 5 to 330, 10 fires a day, one position, 15-minute cool-off (`shadow_learning/compute/macd_rsi.py`). | Same `select_contract` with `min_dte` 5 (`app.py:7060-7254`). | Constant 0.55, no earned step. | Ladder, plus take-profit $30 and an RSI/MACD turn exit. |
| signal_desk (shadow) | Five readings plus a mirror of each ("_inverted"): conviction, momentum, mean_reversion (RSI 30/70), macd_cross (fresh histogram cross), negative_gamma (`shadow_learning/research/lab_signals.py`). Acts when actable confidence reaches 0.33; re-fire gap 30 min (`signal_desk.py`). | Best-ranked row of the candidate universe by `rank_contracts`, `apply_volatility`, repricer, entry limit, cost gate; sorted by hit rate needed (`app.py:8550-8610, 8904`). | Reading strength, held under the chart cap. | Ladder. |
| long_term (act) | Move from official open of 0.15% or more on a closed bar not older than 3 bars, window 09:31-15:30; up = call, down = put (`paper_trading/compute/long_term.py:122-132, 253-349`). It copies the drive's rule. | DTE 14-90, delta band 0.08-0.65, spread at most 5%, open interest 200 or more, cost at most $1,000, not held. Rank: expiry nearest 28 DTE, then delta nearest 0.35 (lines 397-452). It reads no volatility surface, no rich skip, no decay test. Only R10 sees the IV curve. | None. The intent carries no confidence (`app.py:7358-7386`). | +15% target, -20% stop on a fresh printed bid, 45-day cap, flat 3 calendar days before a Tesla event, never a session-end flatten (`paper_trading/risk/long_term_exits.py`). Daily cap 10 fires (R20), $2,000 envelope (R21). |

Rule gates: R1 (spreads only), R2 per-position cap (long_term uses its own $1,000 ceiling), R3 liquidity, R4 delta band, R5 spread width, R6 cost gate, R7 daily friction (5% of capital), R8 limit only, R9 freshness, R10 front-IV kink (0.15), R11 no 0DTE after the cutoff, R12 no naked short, R13 session, R14 buying power, R15 five positions and 95% exposure, R16 operator limits (long_term exempt), R17 earnings and event blackout (same-day mode on paper), R18 no 0DTE buy, R19 model may only lower (off), R20 and R21 long_term only.

**F3 [V] The news/structural/chart desk and the signal desk cannot place an order now.** (i) The news path is off on paper (`news_cluster_enabled` false in the cache; `compute/marketview.py:953`). (ii) With orders leaving the process, the chart cap is min(0.35, 0.80 x 0.33) = 0.264, below the 0.33 bar (`compute/conviction.py:102,144-175`). Chart-carried readings (mean_reversion, macd_cross, momentum, negative_gamma, and conviction when the chart carries it) cannot clear [NV: `dry_run` is not in the cache; fills at Webull imply it is false]. (iii) The ledger has 0 fills with no strategy tag, and the last signal-desk fills were 4 trades on 18 Sep. (iv) `signal_desk_mode` is "shadow". So the "candidate funnel" is a recorder, not a buyer.

**F4 [V] Measured results from the ledger (question c).** Recorded tier only (Webull both legs), net of recorded fees, fills 2026-09-15 to 2026-11-12.

| Strategy | n trips | Independent windows | Days | Wins | Mean / median | Total | Fees | Entry dates |
|---|---|---|---|---|---|---|---|---|
| opening_drive, all Webull trips | 62 | 35 | 18 | 15 (24%, Wilson 95% 15-36%) | -$11.18 / -$12.12 | -$693.12 | $7.20 | 15 Sep-29 Oct |
| opening_drive, without 6 manual closes of 22 Sep | 56 | 35 | 17 | 14 (25%, 15-38%) | -$10.90 / -$12.12 (sd $28.45) | -$610.40 | $6.40 | same |
| long_term | 12 | 9 | 6 | 9 (75%, 47-91%) | +$134.03 / +$182.36 (sd $206.05) | +$1,608.37 | $1.63 | 4-12 Nov |
| mean_reversion (signal_desk tag) | 4 | 2 | 1 | 3 | +$57.17 / +$75.92 | +$228.67 | $0.33 | 18 Sep |
| macd_rsi | 1 | 1 | 1 | 1 | +$5.88 | +$5.88 | $0.12 | 28 Oct |

Only opening_drive passes the floor (35 independent windows). Its mean of -$10.90 is about 2.3 standard errors below zero (sd 28.45 over 35 windows; uncorrected, one regime). Every other line is below the floor: no claim. The 6 manual closes are the documented cross-venue artifact (`storage/roundtrips.py`, 22 Sep). One simulator trip (-$65.08, 14 Sep) is excluded. Compare LEDGER T02/T03/T06: same sign, same size order (mean about -$10 a trade); nothing here contradicts them.

**F5 [V] opening_drive detail (56-trip set, 17 days).** By exit: time 26 trips (1 win, -$444.04); stop 9 (0 wins, -$348.92); session_end 9 (3 wins, -$52.04); theta 2 (-$76.24); quick_profit 5 (5 wins, +$129.40); target 2 (+$158.80); give-back 2 (+$12.76); trail 1 (+$9.88). By DTE: 1-2 days 18 trips (7 wins, -$177.12); 3-5 days 36 (7 wins, -$389.04); 6-9 days 2 (0 wins). By entry hour ET: 09h 17 trips (8 wins, mean -$5.23); 10h 12 (2 wins, -$16.03); 11h 9 (0 wins, -$15.78); 12h 6 (-$14.95); 13h 6 (-$10.79); 14h 2 (+$1.88); 15h 4 (-$9.11). Calls 15 trips, 0 wins, -$395.72 (9 independent); puts 41 trips, 14 wins, -$214.68 (28 independent). Era: entries before 28 Sep (15-minute-delayed book, 20 trips ex manual) and after (real-time book, 36 trips, 21 independent, 11 wins, -$460.32) are different data tiers; I do not blend them for any claim. Median hold 67 min. Every hour bucket and the call/put split are below 30 independent windows: no claim.

**F6 [V] long_term detail.** Exits: 9 target (all wins), 3 stop. Realised win mean +32.2% of premium (range +13.5% to +57.5%) against a nominal +15% target; loss mean -21.8% against -20%. Wins overshoot because the bot checks once a minute and some lots gapped overnight (e.g. 11 Nov: $9.05 to $13.00). TSLA moved from $349.43 (6 Nov entry spot) to $397.66 (12 Nov exit spot) (`trade_postmortem.spot_in/spot_out`): one volatile week, 9 independent windows. On 12 Nov three calls on one expiry (strikes 405, 410, 415) were open together; on 9 Nov two neighbour calls (395, 400) were bought at 09:48 and both stopped on 10 Nov (-$195, -$165, 66% of all stop losses). The picker only excludes the same OCC symbol (`long_term.py:446`). Credence in LEDGER: 5% (3-10%) (`long_term.py` docstring); 12 trades in one regime do not move it.

**F7 [V] Cost shares.** Fees are $0.114 a round trip for opening_drive (56 trips: $6.40 of -$610.40 net, 1.0% of the loss, 0.5% of gross turnover) and $0.14 for long_term (0.06% of gross). The spread is the cost: mean entry spread $0.0278 a share ($2.78 a contract, n=63 fills, `fill.spread_at_fill`). Real-money commission is not in this ledger (`broker/fees.py` carries a configurable $0.65 default per contract).

**F8 [V] Entry fill rate.** Real-time book era (from 28 Sep): opening_drive 36 of 47 entry orders filled (77%); long_term 12 of 18 (67%). Delayed era: 27 of 73 (37%). Orders are limits at the displayed ask with a short deadline; cancelled ones are re-proposed next cycle. LEDGER/`entry-fill-rate-2026-10-13.md` already found a miss "mostly costs a cycle, not a trade". Quantity is always 1, so there are no partial fills.

**F9 [V] The drive demoted itself.** `calibration.json` (20:59 UTC 12 Nov): opening_drive n=31, wins 10, Wilson 18.6%-49.9%, net -$471.56 over 49 lots. `earned_confidence` (n at or above 30, upper bound under the 0.70 break-even) returns min(prior, lower bound) = 0.186, below 0.33, so the drive proposes nothing (`learning/earned.py`). From 10-13 Nov the code staged 66 "confidence refused" shadow rows: 64 graded, 12 independent, 4 days, modelled +$3,004. Not a finding (4 days, 12 windows, modelled P&L), but it shows the demotion is sticky; `opening_drive_earn_back_override` exists (`app.py:6491`).

**F10 [V] Prediction readings (question b).** `signal_reading`, 5-minute horizon, 3,293 rows, 2026-09-18 to 2026-11-12. Independent windows by tag, direction right: macd_cross 56 of 92 (61%, Wilson 51-70%); mean_reversion 77 of 161 (48%, 40-56%); conviction 35 of 72 (49%, 37-60%); momentum 33 of 65 (51%, 39-63%). `negative_gamma` has 0 rows in two months. macd_cross mean move in its direction +5.64 bp (sd 29.7 bp, t = 1.8), split halves 32/55 and 24/37. Uncorrected p about 0.04; with four tags tested about 0.15. The old offline measure of the same signal was 42.6% over 136 observations (`lab_signals.py` docstring): the sign flipped. Treat as a lead, not a finding.

**F11 [V] Prediction components: live or shadow, outputs, consumers, reach to an order.**

| Component | Status | Output | Consumer | Can reach a real order? |
|---|---|---|---|---|
| Chart regime and GEX gamma view (`compute/regime.py`, `gex.py`) | live compute | RSI/MACD/EMA reading; flip, walls, regime | desk conviction, `negative_gamma`, record-only chart gate | Only through the desk, which is blocked (F3). |
| Volatility surface (`compute/volatility.py`) | live compute | per-expiry implied vs 21-day realised: RICH/FAIR/CHEAP | rich-expiry skip (drive, macd_rsi), `apply_volatility`, R10 kink | Yes, as a refusal or a skip, for shadow strategies. Not for long_term. |
| earned_confidence and calibrator (`learning/earned.py`, `calibration.py`) | live | confidence 0-0.95 per path; band floors; source weights | opening_drive only | Yes (it stopped the drive). long_term is not covered. |
| Kronos forecast (`compute/kronos_forecast.py`, `research/kronos_watcher.py`) | built, never constructed (grep: no caller outside tests; no `kronos_watch` folder) | direction and percent move | none | No. |
| Jev drive view (`llm/shadow.py`) | sidecar, shadow | yes/no/unclear for the next drive fire | R19 (`risk/jev_hook.py`), `llm_jev_lower_enabled` False | No (off; lower-only by design). |
| Jev trade panel, council, daily review | shadow | verdict words, notes on boards | boards and dashboard only | No. |
| News clustering (`news_cluster` 21,266 rows) | recorded, path off | event class, confidence | Jev pre-open news, dashboard | No on paper. |
| GEX/Greeks summary (`llm/gex_greeks_summary.py`) | built | plain-English text | only tests (grep) | No. |
| Signal readings and shadow predictions | recorded | graded direction rows | tier promotion, tuner, daily review | No (graded evidence only). |

**F12 [V] Kronos.** The offline walk-forward (`docs/kronos-shadow.md`, run 2026-10-27, 22 days, 200 non-overlapping windows per horizon) gave direction right 34.0% at 5 min and 43.0% at 15 min; mean miss 0.146% and 0.292%, both worse than the "no change" baseline (0.109%, 0.177%). It has not been wired in since.

**F13 [V] LLM layers have no usable record.** Jev drive views: 5 rows (9-13 Nov): 4 answered "yes", 1 missed; scored 1, right 1, unresolved 3 (`llm_board.json`: "insufficient (n=1 of 30)"). Trade-advisory panel board: 56 entries, 50 INSUFFICIENT_PANEL, 6 NO_MAJORITY, 0 verdicts. The daily-review board holds one day (9 Nov) although the nightly marker says 13 Nov [NV: cause]. `model_call` has 0 rows. LEDGER T10: no skill shown.

**F14 [V] Option structures (question d).** The data model can hold spreads; the live path cannot place them.

| Module | One-leg assumption | Evidence |
|---|---|---|
| `broker/webull.py` | Refuses any intent with more than one leg before sending: "single-leg orders only"; payload fixes `option_strategy` "SINGLE"; fill parser books no fills for a multi-leg row | lines 2718-2742, 2761, 3268-3325, 4667 |
| `risk/rules.py` R4 | reads only `legs[0]` delta | line 437 |
| `risk/rules.py` R6, `risk/cost_gate.py` | exits "each leg as its own position"; a spread keeps its stated target | rules.py:512, 541; cost_gate.py:212 |
| `engine.py` | exit re-quote and order checks read `legs[0]` | lines 2396, 5404, 8299 |
| `app.py` | `legs[0]` for the OCC symbol in three places | lines 2660, 2688, 6960 |
| `learning/shadow.py` | one quote per prediction row | line 199 |
| Portfolio, ledger | position, fill, postmortem, FIFO pairing all keyed on one contract | `position` PK `contract_id`; `trade_postmortem.occ_symbol`; R2 docstring |
| Exits (`risk/exits.py`) | per-position ladder, no combo target | rules.py:512 |

Models that already handle legs: `risk/order.py` (`is_spread`, `net_debit`, `has_uncovered_short`, `spread_width`), R1, R5, R12, R16 (spread cost), `broker/simulator.py:238-332` (signed net), `broker/fees.py:293` (legs argument), `shadow_learning/research/vrp_shadow.py` and table `vrp_shadow_structure` (legs as JSON, never an `OrderIntent`). R1 needs $2,000 of float equity for any spread, and R5 refuses a spread whose width is outside $15-$30 (`spread_width_min` 15, `spread_width_max` 30 in the cache), so a $1-$5 wing is refused today. External: [V] Webull's options API page lists `SINGLE, VERTICAL, STRADDLE, STRANGLE, CALENDAR, BUTTERFLY, CONDOR, IRON_BUTTERFLY, IRON_CONDOR, DIAGONAL, COVERED_STOCK, COLLAR_WITH_STOCK` and a `legs[]` array, and says `TRAILING_STOP_LOSS` is not supported for options (https://developer.webull.com/apis/docs/trade-api/options.md, fetched 2026-11-15). Whether the paper venue accepts them and reports per-leg prices is [NV] (the adapter comment says it needs "a live multi-leg fill in hand").

**F15 [V] Buy-side gap coverage (question e).**

| Gap | Status | Where |
|---|---|---|
| Entry timing | Partly. Windows only (09:31-15:30; macd_rsi minute 5-330); R11, R13, R17 same-day cut-off, R18. No cost-by-clock rule. Research: `entry-time-of-day.md` (no bucket clears 30), T04 (cost $12.7 at 09:35 vs $3.1 at 12:00, modelled). | `long_term.py:125-130`, `rules.py:881,917,1150` |
| Liquidity: spread | Covered. R3 (5% of mid, OI 200, mid $0.50) and the cost gate. | `rules.py:322-403`, `cost_gate.py:200-240` |
| Liquidity: size at touch | Not at all in the gate. Sizes are recorded in the Webull book (null share 0.0 on 15 Oct and 12 Nov, 1.0 on 16 Sep) and used only by the simulator. | `rules.py:322-347`, `simulator.py:225-240`, parquet |
| IV level | Partly. Implied vs 21-day realised per expiry. Not used by long_term. No IV rank or percentile (grep: none). | `compute/volatility.py:116,332` |
| Skew, term structure | Partly. Term structure: kink filter and R10. Skew: only a wider "buyer" band. No skew metric. T05 closed these as direction predictors. | `rules.py:783`, `app.py:8083-8086`, `volatility.py:51` |
| Earnings and events | Covered. R17, R10, long_term 3-day flatten. Q4 earnings date 2027-01-27 is unconfirmed; R17 fails closed after it. | `rules.py:1150`, `data/events.py:467-468` |
| Regime filters | Partly. ADX flat filter (macd_rsi only), chart gate in record mode, no market-wide filter. M5 and M6 closed regime and QQQ/SPY context. | `macd_rsi.py`, `opening_drive.py:324-337` |
| Underlying microstructure | Not at all. Only 1-minute bars; `flow_interval` has 0 rows. | ledger tables |
| Sizing method | Partly. Always 1 contract (`app.py:6689, 7114, 7350`; `decision.py:722`). Shadow IV-inverse overlay records 249 long_term rows; `shadow_sizing_overlay` has 0. | `learning/shadow.py:283-330` |
| Correlation between open positions | Not at all beyond the same-OCC block, R15 count 5, 95% exposure. No net delta, vega or theta cap (grep). | `rules.py:1089`, F6 |
| Partial fills, re-pricing | Partly. Entry limit at ask, short deadline, re-propose next cycle. Exits: 3 concession ticks, one in-cycle retry. | `engine.py:5291`, config `exit_first_concession_ticks` 3 |
| Time-of-day | Research only (F5 table agrees: nothing clears 30). | see timing row |

**F16 [V] Four defects found on the way.** (1) `long_term_prediction` rows (699) all use `hold_hours` 1.0, but the real exit is +15%/-20%/45 days; tier promotion grades long_term from these rows (`learning/tier_promotion.py:348-353`). Allowed and graded: 17 rows, mean +$200.88 (9 independent); all graded rows: 652, mean -$24.76 (40 independent). They answer a question the strategy never asks. (2) `calibration.json` counts 2 long_term lots (+$324.72) while the ledger has 12 closed trips (+$1,608.37) [NV: cause]. (3) `vrp_shadow_structure` has rows for Saturday 14 Nov and Sunday 15 Nov: 16 structures opened and flattened at the same instant (00:00 ET), -$240 a day; weekday rows also open at 05:00 UTC (00:00 ET), before the session [their spot equals the previous day's level: NV, inferred]. Half of the 4 flattened days are weekend artifacts. (4) R9's chain age limit is 1,200 s (`config.py:770`, set for the 15-minute delayed feed); in-session snapshots from 1 Oct to 13 Nov (n=5,146) have median 6 s, p99 11 s, max 15 s.

**F17 [V] Strategy Lab.** 29 books, 547 closed modelled trades, total -$15,265.66; 0 books reach 30 independent windows. The best book is a 09:46 call (`K0946_call`: n=19, +$652.66); its put twin loses (`K0946_put`: n=20, -$1,237.44). A call/put pair at one clock that earns opposite signs follows the tape of those days, not skill.

## 3 Enhancement points and gaps

Harsh summary first. The buy side has no measured edge. opening_drive lost money at 35 independent windows and was demoted by its own rule. long_term won in one volatile week and has 9 independent windows. Nothing below promises profit. Most rows are measurement or hygiene, not new alpha.

| ID | What is missing or could improve | Tier and source | Why it matters | How to close it (no code) | Data needed | Rules touched | Prior work | Effort | Risk | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| I2-1 | long_term shadow rows are graded at a 1-hour hold, but the strategy holds hours to weeks and exits on +15%/-20% | T1: 699 rows, all `hold_hours` 1.0; F16 | The only acting strategy is judged on a question it never asks | Re-grade each row by replaying the strategy's own exit on the recorded book. Keep real trips as a separate tier. Show both. Do not blend | `option_book` parquet (44 date folders), ledger | Recorded and modelled never blended; point-in-time; floor 30 | LEDGER: no backtest of a 2-4 week hold is possible; forward grading only | M | Low (read-only) | DO |
| I2-2 | No written forward test and stop rule for long_term | T1: 9 independent windows in 6 days (1.5 a day); LEDGER credence 5% | At that pace 30 windows need about 14 more trading days, but all would be one regime | Before more trades, write down the metric (mean net per independent window), the floor (30), a second-regime condition, and the action if the lower bound is at or under zero (set `long_term_mode` to "shadow"). Operator signs | Ledger | Nothing adapts below 30; paper only; prod stays pinned | `long-term-strategy.md` (credence 5%); `long-term-signal-audit.md` (5-day momentum null, n=100-167) | S | Low | DO |
| I2-3 | `calibration.json` counts 2 long_term lots; ledger has 12 | T1: F16(2) | A learning reader sees 17% of the record | Find which reader drops 10 lots; add a count check that fails when ledger and calibrator disagree | Ledger, calibrator | Upstream/downstream in sync | None found | S | Low | STUDY |
| I2-4 | VRP shadow arm writes weekend and midnight rows | T1: 16 rows on 14-15 Nov, same-instant open and flatten | It is the only forward record of premium-selling structures; half its flattened days are artifacts | Refuse non-session dates and stale pre-open books; mark old rows as excluded, never deleted | `vrp_shadow_structure` | Point-in-time; degraded periods excluded; exchange calendar | `vrp_shadow.py` docstring; LEDGER T09b | S | Low | DO (owner X2) |
| I2-5 | R9 chain-age limit (1,200 s) is 100 times the real-time feed | T1: n=5,146 in-session snapshots, 1 Oct-13 Nov: p99 11 s, max 15 s | A 5-minute-old book would pass R9 | Set the paper limit from the measured p99.9 plus margin; keep prod at or above today's | `chain_summary` | Stale data visibly stale; prod pinned conservative | R9 docstring (Cboe 900 s era) | S | Refusals in a slow-feed day (intended) | DO |
| I2-6 | macd_cross 5-minute reading looks above 50% (56/92) but was found after looking at 4 tags (8 with mirrors) | T1: F10; the old offline value was 42.6% (n=136) | The only reading whose interval clears 50%; mean +5.64 bp is near friction | Freeze the rule and horizon today. Count only observations after the freeze. Need 30 new independent windows. Do not trade it. Test a Holm correction across tags | `signal_reading` | Floor 30; point-in-time; fees charged; bar-close signal, next-bar fill | M1-M4 closed MACD/RSI as an entry on the 8-year tape; `lab_signals.py` docstring | S | Low | STUDY |
| I2-7 | Duplicate near-identical lots (same direction, same expiry, neighbour strikes) | T1: 9 Nov two lots both stopped (66% of stop losses); 12 Nov three lots | One bet sized two or three times; R2 and the picker only block the same OCC | First record a cluster id (direction + expiry) and net delta and vega per cycle. Decide a cap only after 30 independent windows | Ledger, `position_price_snapshot`, greeks | R2, R15, R21; nothing adapts below 30 | None (grep: no net-delta rule) | S | Low (record-only) | STUDY |
| I2-8 | Size at touch is not a gate | T1: 17 unfilled real-time entries (below 30); sizes recorded since October | A 1-lot order seldom meets a thin touch; cause of the 23-33% misses is unknown | Join each cancelled entry with the recorded size and the next-cycle price. Revisit at 30 misses | `option_book`, ledger | Unknown is None | `entry-fill-rate-2026-10-13.md` | S | Low | STUDY |
| I2-9 | The live path cannot place any spread (F14) | T2: Webull doc lists 11 multi-leg strategies; paper acceptance NV | Defined-risk structures need it; the adapter says it needs a live multi-leg fill | Operator decision on a one-lot, paper-only capability probe: does the venue accept a vertical, and does it report per-leg prices? No strategy attached | One probe order | Model sets no price; R1 $2,000 floor; R12; per-leg price attribution | LEDGER T04 (verticals worst of 240 cells), T09b (0 of the condor cells survive), P1 (the bot cannot trade a $1 wing: R1, R5) | L | Medium (touches broker, ledger) | STUDY |
| I2-10 | IV rank or percentile against own history | T4 | Would add a "cheap vs own past" view | Do not build: 44 session folders is too short; HAR-RV test could not settle value | Needs 250+ sessions (N1 RP-1 data menu) | Point-in-time | LEDGER W3 (HAR beats a window, noise swamps -0.7 vol pts), T08 | M | Over-fit | SKIP |
| I2-11 | Wire Kronos | T1: 34% and 43% direction, worse miss than "no change" | Idle code is not a feature, but this code has no edge | Keep unwired. Delete from the roadmap unless a new test beats the lazy baseline at 30+ windows | n/a | Model boundary | `kronos-shadow.md`; `kronos-integration.md` | M | Wasted spend | SKIP |
| I2-12 | LLMs as predictors (Jev, panel, council) | T1: F13 (1 scored view; 0 panel verdicts) | No record exists | Keep as logs. Do not let any layer lower or raise a trade | n/a | R19; model boundary | LEDGER T10 | n/a | Spend, false trust | SKIP |
| I2-13 | Re-enable the news path | T1: 90% of 21,266 clusters UNCLASSIFIED; max confidence 0.476; 0 above 0.75 | Nothing to buy on | Only after the classifier is fixed and graded; no use now | `news_cluster` | Data honesty | `conviction.py` docstring (4 days, zero orders) | M | High | SKIP |
| I2-14 | Entry-clock rule, size-by-volatility, TSLA microstructure feed | T1/T4: F5 hour table, F15 | Each is a tuning step on a loser | Do none until a strategy shows an edge at 30 independent windows | n/a | Nothing adapts below 30 | T04, `entry-time-of-day.md`, T05, shadow IV-inverse overlay | M | Over-fit | SKIP |
| I2-15 | Tesla Q4 earnings date (27 Jan 2027) is unconfirmed; R17 fails closed after it | T1: `data/events.py:467-468` | Entries stop, which is safe, but long_term's event flatten also reads this calendar | Confirm the date in January and replace the entry in place | Tesla IR page | R17 | `INDEX-event-calendar.md` | S | Low | DO (owner I1) |

## 4 Already done or already refuted

Do not present these as new. Source: `docs/audit/research/LEDGER-what-has-been-tried.md` unless stated.

| Idea | Result already on file |
|---|---|
| Cheap directional signals on the underlying (11 signals, 8-year tape) | T01: 0 of 11 survive Holm; final year never opened |
| Entry beats a random-time entry | T02: random buyer -$4.58 a trade, bot -$19.85; skill undetectable |
| Better exit rule | T03: 13 exits, all negative |
| ITM legs, verticals, longer DTE, straddles | T04: none positive on 240 cells; verticals worst |
| Options flow, put/call, skew, gamma walls, term structure as direction signals | T05: none survives Holm (8 sessions) |
| Defined-risk condors and selling premium | T09b: 0 registered cells survive on 33 sessions (net about -$1 a structure-session); R3: weakened, hold-to-expiry not executable; P1 and P3 (SPY/QQQ) are frozen registrations, not run; credence 12-20% |
| LLM adds skill (Jev, MiMo) | T10: no predictive value shown |
| Passive resting limits to cut friction | N3: -$5.11 a trade, 25 of 33 sessions negative |
| Lower-friction underlyings (SPY/QQQ) | N4, U1, D1: design only; needs new quotes |
| MACD/RSI rule, learned thresholds, regime system, QQQ/SPY context | M1-M6: all negative after cost; M6 0 of 8 survivors |
| Next-hour sign by ML (logistic, trees, GRU) | W3 T-D: cost-covering edge excluded |
| HAR-RV volatility forecast as the IV-vs-realised input | W3 T-A/T-E: beats a 21-day window, error 11-13 vol points swamps the -0.7 point gap; value not settled |
| 5-day momentum for a multi-week option hold | `long-term-signal-audit.md`: clean null, n=100-167 |
| Entry time of day | `entry-time-of-day.md` (58 trips, no bucket clears 30); T04 (modelled) |
| Entry fills and misses | `entry-fill-rate-2026-10-13.md`: a miss costs a cycle |
| Kronos candle forecast | `docs/kronos-shadow.md`: worse than "no change" |
| Earned confidence, parameter tuner, auto-promotion, decision-feature capture, IV-inverse sizing overlay (measure only) | built: `learning/earned.py`, `parameter_tuner.py`, `long_term_decision_features` (74 rows), `shadow_sizing_overlay` |
| Opening-range breakout gated by volume; ADX trend filter on the drive | W9-W11: designs only, still untested; each can only remove fires |

Not worth doing now: re-enabling the opening drive through the earn-back override (62 trips, mean -$11, 35 independent windows); adding spread strategies for edge before a venue probe; wiring any LLM or Kronos output into a decision.

## 5 NOT VERIFIED

1. Why my 16 Oct count (57 trips, -$585.33) differs from the LEDGER header (56, -$520.25).
2. The runtime value of `dry_run` (it is not in `config_cache.json`). F3 (ii) depends on it.
3. Why `calibration.json` counts 2 long_term lots, and why the daily-review board holds only 9 Nov.
4. Whether the Webull paper venue accepts a multi-leg order and returns per-leg prices.
5. The exit-reason labels ("theta") on the 6 manual closes of 22 Sep.
6. That weekday VRP rows are priced on the previous session's book (inferred from equal spot values).
7. Settings rows live in Postgres `bot_config`; I read only the local cache file.
8. Prod pins for `max_chain_staleness_s` (listed at `config.py:3493`; pin logic not read).
9. The running process started 14 Nov 16:02 from a tree with uncommitted edits; I cannot say which edits it runs.
10. Significance numbers (Wilson intervals, t = 1.8, 2.3 standard errors) are my own arithmetic on the cited rows; no multiple-test correction beyond the 4-tag note in F10.
11. I consulted no external paper. I make no claim about published IV-rank or skew results.

## 6 Sources

Repo files (paths above): CLAUDE.md; `docs/audit/research/LEDGER-what-has-been-tried.md`; `entry-time-of-day.md`; `entry-fill-rate-2026-10-13.md`; `gex-horizon-accuracy.md`; `docs/kronos-shadow.md`; `docs/TEJAS-REVIEW.md`; `src/tbot` files named in each finding.

Local data, read-only, queried 2026-11-15 (ET): `~/.trading-bot/tbot.sqlite3` tables `fill`, `order_events`, `option_contract`, `trade_postmortem`, `account_snapshot`, `shadow_prediction`, `long_term_prediction`, `signal_reading`, `rejection`, `decision`, `news_cluster`, `vrp_shadow_structure`, `chain_summary`, `long_term_sizing_overlay`; `llm.sqlite3` `jev_view`; `config_cache.json`, `calibration.json`, `llm_board.json`, `llm_trade_board.json`, `llm_daily_review_board.json`, `lab_events.jsonl`; `parquet/option_book` (bid_size and ask_size null share by date). Queries and results are quoted in each finding.

Web: https://developer.webull.com/apis/docs/trade-api/options.md, fetched 2026-11-15 (HTTP 200); `https://developer.webull.com/robots.txt` returned 404 the same day (no rule). No name, email or account id was sent.
