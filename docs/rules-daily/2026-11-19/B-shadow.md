# B. Shadow strategies: Thu 19 Nov 2026, and Fri 20 Nov 2026 so far

Written 20 Nov 2026, 13:57 ET (read from `date`), at HEAD `6a426998`. Read-only analyst. I changed no code, no setting and no repo file.
Scope: `opening_drive`, `macd_rsi`, `signal_desk`, and the what-if rows of the drive and of the desk.

**Labels.** M = measured by me (query, file or log line). I = inferred (a credence follows). O = opinion (a credence follows).
"Independent" = the repo's `independent_rows` sweep (sort by `(resolve_after, cycle_at)`, keep a row when its `cycle_at` is at or after the last kept row's `resolve_after`, graded WIN or LOSS only). I re-implemented it and it reproduces the review's and the audit's counts for 19 Nov (drive 6 windows, desk 6 windows). Below 10 independent windows a result is "noisy", below 30 "still noisy". No number here is an edge.

**What I did not do.** I did not run `scripts/eod_review.py`. It refuses 09:20 to 16:05 ET on a trading day (`eod_review.refusal`, no flag lifts it). I used its 19 Nov output (`docs/research/eod/2026-11-19.md`, run 16:41 ET) and applied its own rules (`_line_for`, `_choose`) by hand to Friday's data so far. Friday's numbers are partial: 20 rows of the desk are not graded yet, and the session is open.

**Sources.** Ledger `~/.trading-bot/tbot.sqlite3` (`mode=ro`, `query_only`): `shadow_prediction`, `shadow_decision_features`, `signal_desk_decision_features`, `signal_reading`, `macd_rsi_bar`, `rejection`, `gex_levels`, `strategy_parameter_version`. Bars file `~/.trading-bot/bars/webull-2026-11-19.jsonl` and `-20.jsonl`. Option book (`parquet/option_book`, 8 snapshots, three columns projected). `logs/tbot.err.log` (grep only). GET: `/api/shadow`, `/api/switches`, `/api/parameter_proposals`, `/api/shadow_auto_promotions`. Settings values from `~/.trading-bot/config_cache.json` and confirmed by the log's "settings table says" lines.

---

## 0. The answer in ten lines

1. Both days were strong down days: TSLA open-to-close -3.97% on 19 Nov (high 393.60, low 370.81), and -5.45% by 13:47 ET on 20 Nov (open 370.22, low 349.87) [M, bars file].
2. No shadow strategy placed an own trade on 19 Nov. The drive is locked out by its earned confidence (0.186 against 0.33). The desk cannot act on a chart-carried view by design. MACD/RSI died at the cost gate 3 times and at the flatten once [M].
3. The what-if rows ran: drive 260 rows, desk 110 rows on 19 Nov. Grade: drive 6 windows, 4 wins, -$9 (3 wins, -$178 in the review's usable minutes); desk 6 windows, 1 win, -$146 [M, noisy].
4. Friday so far: drive 13 rows (2 windows, 1 win, +$90), desk 72 rows (4 graded windows, 0 wins, -$127), MACD/RSI 5 signals and its first priced row since 18 Nov (-$15) [M, partial].
5. The drive's what-if record **stopped at 11:37 ET on Friday** while the drive kept firing at -3.5% to -5.5% from the open. Cause (I, 70%): no put in its pool passes the $3.00 cost gate after about 11:30 ET, because the Friday book has no 1-day expiry (Monday is 3 days away) and 3-day spreads are $4 to $5.
6. Three desk signals are silent for a traced reason, not a bug: `conviction` and `momentum` read only on days when the 5-minute RSI reached 70. `negative_gamma` needs that too, plus negative gamma. There is no down leg in the code (`regime.py:140`). No bar reached RSI 70 since 12 Nov [M].
7. The desk's what-if record is lopsided: calls are recorded on 41% (19 Nov) and 28% (20 Nov) of mean-reversion readings; the mirror puts on 7% and 2%. The "calls lose, puts win" reading rests on 91 against 15 rows [M].
8. SHADOW-DAILY-TUNING gives KEEP, KEEP, KEEP for 19 Nov (the script's own lines). Applied to Friday so far it gives KEEP, **TIGHTEN `macd_rsi_rsi_low` 45 to 44.3**, KEEP. That one step changes no signal seen so far (M). Nothing is switched off.
9. Every allow-listed MACD/RSI key already sits at the loosest end of its grid. A step of 0.7 RSI points cannot undo the 14:19 ET jump of 18 Nov (45 from 30 needs 21 nightly steps). The real levers are code or his word (section 5).
10. The review's rule reads own trades only, so for the drive and the desk it can only say KEEP. That is a design gap (section 5, C5), not a market finding.

---

## 1. What happened, per strategy

### 1.1 `opening_drive` (shadow; own trades locked out since 29 Oct)

| Item | Thu 19 Nov | Fri 20 Nov to 13:57 ET | Label |
|---|---|---|---|
| Cycles with a reading (usable part) | 335; first stage that stopped it: refused_confidence 75, "unknown, text clipped" 227, no_note 26, no_signal 7 | still firing at -5.45% from the open (note at 13:48 ET) | M (review; log) |
| Why it cannot trade | earned confidence 0.186 below the 0.33 bar: "lower bound 18.6% does not clear the 50.0% base rate over the same windows" | same | M (log line 1811795) |
| Own trades | 0 (last own graded row 29 Oct; 33 independent, 8 wins, 24%, interval 13% to 41%, 18 sessions) | 0 | M (`/api/shadow`) |
| What-if rows (`opening_drive_confidence_refused`, refusing rule `CONFIDENCE_BELOW_THRESHOLD`) | 260 rows (259 graded, 1 UNKNOWN), 17 contracts; 254 puts, 6 calls | 13 rows, 12 contracts; 10 puts, 3 calls | M |
| Result | 156 W, 103 L raw, +$5,801 raw. Independent: 6 windows, 4 wins, -$9. Review's usable minutes: 6 windows, 3 wins, -$178 | raw 10 W, 3 L, +$1,523. Independent: 2 windows, 1 win, +$90 | M |
| Calls | 6 rows, all lost or unknown, -$711. The six fired 09:32 to 09:39 ET at +0.34% to +0.81% from the open | 3 rows, all lost, -$154. Fired 09:56 to 10:09 ET at +0.33% to +0.58% from the open | M |
| Puts | 254 rows, 156 W, 98 L, +$6,512 (from 09:47 ET) | 10 rows, 10 W, +$1,677 (from 10:29 ET) | M |
| Last row of the day | 15:29 ET (20:29Z); cap 400, used 260 | **11:37 ET (16:37Z)**; cap 400, used 13 | M |
| 12 to 20 Nov, all rows | 22 independent windows, 7 wins, -$121 (still noisy). Wilson lower bound of 7 of 22 is about 16% (I computed) | | M |

**Effective evidence is about two trend-down days** (raw +$5,801 on 19 Nov against -$2,237 on 18 Nov). The puts won because the day fell. The calls fired early and lost on both days.

**By the size of the move at the fire** (`shadow_decision_features.od_move`, all 414 graded drive rows 12 to 20 Nov; direction always follows the move) [M]:

| Move from the open at the fire | Rows (W / L) | Raw win share | Independent windows (wins), net |
|---|---|---|---|
| under 0.5% | 67 (14 / 53) | 21% | 5 (1), -$161 |
| 0.5% to 1% | 34 (13 / 21) | 38% | 7 (0), -$478 |
| 1% to 2% | 87 (40 / 47) | 46% | 12 (4), +$54 |
| 2% to 3% | 99 (53 / 46) | 54% | 9 (5), +$35 |
| 3% or more | 127 (68 / 59) | 54% | 6 (2), -$52 |

Under 1%: 12 windows, 1 win. At 1% or more: 27 windows, 11 wins. Each bucket is swept on its own, so the windows do not add up to 22. Five buckets were looked at (a forking path). One regime. Credence that "a threshold near 1% beats 0.15% in general" is about 25% (O). It is a lead for a record, not a finding.

### 1.2 `macd_rsi` (shadow; priced rows almost never exist)

| Item | Thu 19 Nov | Fri 20 Nov to 13:57 ET | Label |
|---|---|---|---|
| Bars read (5-minute slots in window) | 77 (73 no-signal, 4 signal) | 51 (46 no-signal, 5 signal) | M |
| Signals (all calls; RSI, ADX at the bar) | 10:45 ET 31.6/29.9; 12:15 29.9/38.1; 15:20 43.8/17.3; 15:40 42.0/16.0 | 09:45 39.7/20.1; 10:35 35.6/25.9; 11:10 33.4/32.9; 11:50 23.2/44.4; 12:10 29.3/51.2 | M |
| Outcome | 3 no contract (cheapest friction $10, $7, $6 against $3.00); 1 "blocked: the desk did not reach the proposer (L3)" at 15:41:19 ET | 4 no contract (cheapest $15, $15, $5, $6); **1 priced row**: TSLA 27 Nov 390 call at $0.98, 7 days, lost -$15 at 1 hour | M |
| Underlying move 30 min after the signal (call is right when positive; no option cost) | +3.7, +90, -2.2 bp (one has none) | -21, -59, -166, -80, -54 bp | M |
| Own shadow trades | 0 | 1 (n=1, 0 wins, -$15) | M |

- The "L3" in the blocked line is only `result.level` printed in brackets. `Level.may_open` is true for L3. The signal bar closed 15:40 ET, so the read at 15:41:19 fell inside the session-end flatten window and the engine returned before the proposer (`app.py:2148-2172`: no cycle record for this tick). Cause: I, 80%. The review and the gap audit both name it as "L3"; the cause is the flatten [I].
- **One signal, four reads, three different answers.** The 12:05 bar (closes 12:10 ET) was read at 12:11:05 (no contract, cheapest $6), 12:12:08 (no contract, cheapest $6), 12:13:05 ("proposed TSLA261127C00390000 at $0.98"), 12:14:03 (no contract). The spread flickered between $3.00 and $6.00 on one contract and the cost gate admits $3.00 exactly. The bar row keeps only the last outcome, so it shows "no contract" with a contract and an ask filled in, while the ledger holds a priced shadow row (id 2515, risk allowed). The review will count this signal as blocked and as a trade [M, log lines 1811796-1811972].
- 22 signals ever (Oct 19 to Nov 20). At 30 minutes the underlying moved the signal's way on 12 of 21 (57%): calls 9 of 16 (the five misses of 20 Nov included), puts 3 of 5 [M, n=21, noisy, before any option cost].
- Cost gate by expiry, call side, delta band 0.08 to 0.65, spread x 100 ("friction"), at the 8 book snapshots nearest to the 8 signals read on 19 and 20 Nov [M, one snapshot each]: expiry 0 to 1 days: $1 to $5 (1 to 3 contracts at or under $3.00 in 6 of 8 snapshots); 3 to 4 days: $4 to $7; 5 to 6 days: $5 to $15; 7 to 8 days: $3 to $11. The gate admits $3.00. A 5-day floor (`macd_rsi_min_dte` 5) leaves only knife-edge contracts. Credence that `min_dte` is the binding lever: 65% (I).

### 1.3 `signal_desk` (shadow; what-if rows only)

| Item | Thu 19 Nov | Fri 20 Nov to 13:57 ET | Label |
|---|---|---|---|
| Readings (`signal_reading`) | 518 over 229 cycles: `macd_cross` 38 + mirror 38; `mean_reversion` 221 + mirror 221 | 518 over 245 cycles: `macd_cross` 19 + 19; `mean_reversion` 240 + 240 | M |
| Direction of `mean_reversion` readings | 216 up (RSI 22.8 to 44.9, mean 37.9), 5 down (RSI 63.7) | 230 up (RSI 21.8 to 43.0, mean 32.2), 10 down (RSI 55.1 to 56.6) | M |
| Cleared the 0.33 bar | 0 (chart-carried views are held to 0.264) | 0 | M |
| What-if rows (`*_below_bar`, refusing rule `BELOW_SHADOW_BAR`) | 110: `mean_reversion` 91 (all calls), its mirror 15 (14 puts), `macd_cross` 3, its mirror 1 | 72: `mean_reversion` 67 (66 calls), mirror 4 (puts), mirror of `macd_cross` 1 | M |
| Coverage of readings (rows over readings) | `mean_reversion` calls 41%; mirror puts 6.8%; `macd_cross` 5% | `mean_reversion` 28%; mirror 1.7%; `macd_cross` rows 1 of 38 | M |
| Result | all names as one stream: 6 windows, 1 win, -$146. Raw: 25 W, 85 L, -$2,504. By name (independent): `mean_reversion` 6 (1 win) -$170; mirror 4 (2 wins) -$73 | 52 graded: one stream 4 windows, 0 wins, -$127. `mean_reversion` 4 windows (0 wins) -$127; mirror 1 window (1 win) +$110; raw 5 W, 47 L, -$701 | M |
| By RSI at the reading (`mean_reversion` calls, rows) | RSI 30 or under: 3 W / 11 L; 30 to 38: 3 / 26; 38 to 45: 5 / 43 | 30 or under: 0 / 25; 30 to 38: 0 / 19; 38 to 45: 1 / 2 | M |

- The calls lost at every RSI level on both days. Moving the RSI line is not the cause. The cause is that a dip-buying signal meets a trending day (O, 60%). The repo's own earlier test (lab_signals docstring) already read this signal at 40% up-rate over 140 overlapping bars.
- The desk is one strategy for grading (`tier_promotion`, "one indivisible unit"). Over two days: about 10 windows, 1 win, -$273 as one stream (still noisy).

---

## 2. Silence, traced

| Signal that did not fire | Why (code line) | Data | Label |
|---|---|---|---|
| Drive, own trades (since 29 Oct) | `app.py` `_opening_drive_intents`: `confidence < act_threshold` returns before any intent. `earned_confidence` is the Wilson lower bound of its real record, frozen at 18.6% because no real order has resolved since 29 Oct | log: "lower bound 18.6% does not clear the 50.0% base rate"; 0.186 on all 417 what-if rows | M |
| Drive what-if rows after 11:37 ET on Fri | `_stage_confidence_refusal` writes a row only if `select_contract` returns a contract; on `None` it returns with no record and no reason. The drive never picks a same-day expiry (0 of 417 rows have 0 days; Friday's pool starts at 3 days) | the recorded book at 16:24Z to 18:45Z: puts with delta 0.08 to 0.65 at 3 days: 0 or 1 of 15 pass the $3.00 gate (the gate scales to 1% of price above $300); at 5 and 7 days 0 of 20+. Only 0-day puts pass (2 to 3 per snapshot) | I 70% (cause), M (silence, book) |
| Desk, own trades (always) | `signal_desk._actable`: a chart-carried reading is held to the chart cap (`min(chart_cap 0.35, 0.8 x 0.33 = 0.264)`). `mean_reversion`, `macd_cross`, `momentum`, `negative_gamma` are all `carried_by="chart"` | `conviction` readings sit at exactly 0.264 on 9, 11, 12 Nov; the highest raw `mean_reversion` reading was 0.707 and still did not clear | M |
| `momentum`, `conviction` since 12 Nov | `Regime.direction` returns "up" only for RISING momentum and OVERBOUGHT (`regime.py:140`; overbought at RSI 70, `regime.py:240`). It never returns "down" (`regime.py:85`, "There is no 'down' leg", the docstring explains why). `momentum` calls `chart_path`, which needs that direction. `conviction` needs a news or structure view or the same chart direction | 5-minute RSI at or above 70 on 8 of the last 22 sessions (19 Oct, 26 Oct, 2 Nov, 4 Nov, 6 Nov, 9 Nov, 11 Nov, 12 Nov). `momentum` readings exist on 7 of them (26 Oct has one bar at 70 and no reading). On every other day: none (`conviction` had 2 readings on 22 Oct from the news path, RSI maximum 44.8). The RSI maximum on 13, 16, 17, 18, 19, 20 Nov was 61.3, 52.3, 60.1, 66.4, 63.7, 56.6 | M (RSI is `macd_rsi_bar.rsi`; the chart's own RSI may differ a little: I 85%) |
| `negative_gamma` (never) | `lab_signals.negative_gamma`: needs `gamma.regime is NEGATIVE` with a flip level, then `momentum(view)`; so it needs RSI at 70 and negative gamma on the same cycle | total GEX was negative in 1 of 236 snapshots on 9 Nov, 0 of 90 on 11 Nov, 0 of 87 on 12 Nov (the days RSI reached 70). It was negative in 214 of 261 snapshots on 20 Nov, a day with no overbought bar. The two never coincided | M |
| `macd_cross` rows (thin) | strength = `floor + min(1, hist) x 0.55` (`lab_signals.py:318`), 0.20 to 0.36 here, times the contract factors; then `_best_intent` needs a score of 0.08 or more and a contract through the cost gate | 4 rows from 76 view-sides on 19 Nov; 1 from 38 on 20 Nov; lowest score of any desk row 0.102 | M (counts); I 55% (cause) |
| Desk mirror puts (thin) | same `_best_intent` path; puts must pass the cost gate and the ranking | 15 rows from 221 readings (19 Nov), 4 from 240 (20 Nov) | M (counts); I 50% (cost gate on wider put spreads) |
| MACD/RSI priced rows | see 1.2: cost gate against a 5-day floor, spread flicker, flatten window | 1 priced row in 10 signals since 18 Nov | M |

---

## 3. Gaps, each traced

| # | Gap | Evidence | Label |
|---|---|---|---|
| G1 | The drive's earn-back cannot start. Its real record is frozen at 29 Oct and its earned confidence is 0.186 | `/api/shadow`: last graded own row 2026-10-29; the review's drive line says "stopped at the confidence gate, which is not tunable here" | M |
| G2 | The drive's what-if recorder is silent for 2 hours on a day it still fires, and says no reason | rows end 16:37Z; notes show the drive firing to 18:48Z; no counter, no funnel for the no-contract case (`_stage_confidence_refusal` returns silently; "no funnel tracking" is in its docstring) | M (silence), I 70% (cause) |
| G3 | The review's funnel cannot read 227 of 335 drive cycles | `rejection.detail` is cut at 400 characters; the drive's sentence is longer, so the stage is "unknown, text clipped". Log lines show the same text ending "...below the 0.33 thresh" | M |
| G4 | MACD/RSI's `last_signal_min` 385 (15:55 ET) is later than the flatten (15:40 ET; 15:30 on a release day). A signal after the flatten can never be ordered | the 15:40 ET signal on 19 Nov; `window_bounds` uses `window_end_min` 385 | M (one case) |
| G5 | One macd_rsi signal is recorded as "no contract" and as a priced trade at once | bar row 17:05Z: outcome no-contract, `occ_symbol` and `entry_ask` filled in; `shadow_prediction` id 2515 risk allowed | M |
| G6 | The 14:19 ET loosening of 18 Nov (RSI 45/55, ADX 5, cool-off 0) put every MACD/RSI key at the end of its grid. The daily step is 0.7 RSI points | all five allow-listed MACD/RSI keys: `next_value(..., "looser")` returns None | M |
| G7 | The desk's what-if record is biased by side: calls 41% and 28% covered, mirror puts 7% and 2% | section 1.3 | M |
| G8 | A what-if grade is a fixed one-hour bid exit with no fees, from the nearest book row, and 43.8% of 19 Nov's book rows are carried copies (provisional) | gap audit D8 (153 of 470 grades flip under the live ladder, 35 contracts, 2 days), D22, R-B12b | M (cited; not re-measured here) |
| G9 | The daily review's tuning line reads own trades only. The drive and the desk have none (0 in 14 sessions). The line can only say KEEP or give a "needs a code change" sentence that is now stale (DESK-SHADOW-BAR built the shadow bar as record-only) | script output for 19 Nov, lines 1 to 3 | M |
| G10 | Log noise: the "settings table says X, built-in says Y" warning for every deliberate shadow row is printed every cycle (10 lines a cycle in all, 6 of them for MACD/RSI keys) and each shadow strategy's notes are logged as "cycle error". The log is 237 MB | `logs/tbot.err.log` lines 1811730-1811795 | M |
| G11 | Silent signals have no "why silent" line, so a quiet market and a break look the same | section 2 needed code reading to explain 12 Nov | I 80% |

---

## 4. Rule changes as settings rows (SHADOW-DAILY-TUNING)

**The rule, as the script implements it** (`eod_review._line_for`): one line per shadow strategy a day. `off` after 3 losing traded sessions in a row. `keep` when it has trades not yet graded, or traded and did not lose. `tighten` when its own trades lost (key follows the side that lost). `loosen` when it placed no own trade (key follows what stopped it; `keep` when no setting can change that). One step = 2% of the key's BOUNDS range, but never more than 10% of the value, never less than 10% of the grid step, clamped to BOUNDS. The sample is own trades after the strategy's last version bump. What-if rows are evidence only.

**Settings now** (`config_cache.json`, confirmed by the log's "table wins" lines): `opening_drive_move_threshold` 0.0015; `macd_rsi_rsi_low` 45, `macd_rsi_rsi_high` 55, `macd_rsi_adx_flat` 5, `macd_rsi_cooloff_min` 0, `macd_rsi_last_signal_min` 385; `signal_desk_mean_reversion_rsi_low` 45, `_rsi_high` 55, `signal_desk_macd_cross_floor` 0.20; `shadow_confidence_refusal_max_rows_per_day` 400. Versions: macd_rsi v2 (18 Nov 19:19Z), signal_desk v3 (19 Nov 11:17Z), opening_drive none [M].

### 4.1 Lines for 19 Nov (the script's own output) and for Friday so far (my application of the same rule)

| Strategy | 19 Nov (script, run 16:41 ET) | Friday so far (same rule, by hand) | Label |
|---|---|---|---|
| `opening_drive` | KEEP. Own n=0. Stopped by the confidence gate, which is not tunable here | KEEP. Own n=0, same reason | M |
| `macd_rsi` | KEEP. Own n=0. Stopped downstream of its own rule | **TIGHTEN** (own n=1, 0 wins, -$15; the lost side is the call, so the key is `macd_rsi_rsi_low`) | M |
| `signal_desk` | KEEP. Own n=0. "Every view stayed under the act bar...; needs a code change" | KEEP. Own n=0, same reason | M |

### 4.2 The one row the rule produces

| Field | Value |
|---|---|
| Line | TIGHTEN |
| Strategy, key | `macd_rsi`, `macd_rsi_rsi_low` |
| Now, new | 45.0 to **44.3** (one step: 2% of the range 10 to 45 is 0.7, below the 10%-of-value cap of 4.5). `next_value("macd_rsi_rsi_low", 45.0, "tighter")` returns 44.3 [M, ran the repo function] |
| Inside BOUNDS | yes: BOUNDS (10.0, 45.0). Allow-listed (`TUNABLE_KEYS["macd_rsi"]`). Not on the deny list (`is_denied` false) [M] |
| Direction proof | `shadow_learning/compute/macd_rsi.py:610`: `call = (r.rsi <= profile.rsi_low and r.hist < 0.0 ...)`. A call needs RSI at or under the line, so a higher line lets more calls through and a lower line lets fewer. LOOSER_SIGN is +1; lowering it tightens. Not like the 14:19 mistake: that key was `signal_desk_macd_cross_floor`, where `lab_signals.py:318` ADDS the floor to the strength, so a lower floor weakens every cross [M] |
| Sample and noise label | n=1 independent, 0 wins, -$15, one day: "noisy". The side that lost is a call (TSLA 27 Nov 390 call, 12:13 ET) [M] |
| Reason | the protocol's rule for a strategy that traded and lost, and the operator's 18 Nov 20:56 ET words ("it have to do it daily with what it got") |
| Expected effect | none that can be seen. Of the 22 signals ever, the highest RSI at a signal was 43.8; none sat between 44.3 and 45. Of 338 five-minute bars since 16 Nov, 7 had RSI in 44.3 to 45 and fewer still the right histogram shape [M]. It restarts the strategy's learning window (version v3); that window holds 1 row [M] |
| Retire rule | revert if tomorrow's independent net is below zero (the script's own rule) |
| Rollback | `python -m tbot.storage.config_sync --set macd_rsi_rsi_low 45.0` (dry run first), then a restart. The version bumps again |
| My recommendation | **Set it only if the lead keeps the protocol strict.** Cost nil, effect nil (I 90%). Skipping it loses nothing. The row the script prints after 16:05 ET decides; recompute if a second MACD/RSI row grades. |

### 4.3 What I considered and did not propose

| Candidate | Why not |
|---|---|
| `opening_drive_move_threshold` TIGHTEN (0.0015 to 0.00165) | The rule would only name it if the drive had own losing trades. One step is 0.00015 (0.015%), about 5% of the smallest early move that lost (+0.33%). It cannot separate the buckets in 1.1. A threshold test needs a bigger step (C4, C5) |
| `opening_drive_move_threshold` LOOSEN | the gate that stops the drive is the earned confidence, not the move. A lower threshold fires more and stops at the same gate |
| `signal_desk_mean_reversion_rsi_low` TIGHTEN (45 to 44.3) | what-if windows are not the desk's own trades (CLAUDE.md DESK-SHADOW-BAR, D-refute R11-R12: changing the sample basis needs his word and an entry). The calls lost at every RSI level, so the line is not the cause. A step changes at most 2 readings (max RSI 44.9 on 19 Nov) |
| `signal_desk_macd_cross_floor` LOOSEN (0.20 to 0.214) | the review's rule returns KEEP because the act bar holds every view. The step lifts a cross's strength by 0.014 and its contract score by about 0.007. It might add 1 or 2 `macd_cross` rows a day (I 50%) |
| `macd_rsi_last_signal_min` 385 to 378.5 | that is a tighten, and the rule names it only for own losses by side. Effect: 0 signals so far (the last real signal was 15:40 ET) |
| `macd_rsi_min_dte` 5 to 4 | **not allow-listed** (not in `TUNABLE_KEYS` or `EXTRA_SHADOW_KEYS`). One step is useless: at 3 to 4 days the cheapest call is $4 to $7 against $3.00 (M, 1.2). See C1 |
| `<strategy>_enabled` false (OFF), any of the three | the script's rule is 3 losing own sessions in a row; none has own trades. On the operator's "totally failed" test: the drive's real record is poor (8 of 33, interval 13% to 41%) but it is the only evidence stream and it is already locked out of orders. MACD/RSI has 22 signals and 1 priced row, so it has not been tried. The desk's mean-reversion call side lost 10 windows to 1, yet its mirror won 3 of 5, which is the point of the pair. Switching any off ends the record he asked for ("it should trade all day") |
| Reverting the 14:19 rows (RSI 30/70, ADX 20) | the signals the loosening added: 6 with data, 2 right at 30 minutes; the 3 that survive the old values: 1 right of 3 (M, n=9, noisy). No evidence for or against. A revert is a manual row and his word |

---

## 5. Changes that need code or his word (for the plan)

Each is shadow-only or record-only unless stated. None touches a paper path, a risk rule, `learning_act_threshold` or `chart_cap`.

| ID | Change | Reason and evidence | Files | Needs |
|---|---|---|---|---|
| C1 | Let the review tune `macd_rsi_min_dte`, and move it (one step is useless; the lever is 0 to 1 days). Add it to `EXTRA_SHADOW_KEYS`, `LOOSER_SIGN` (-1: a lower floor lets more through), a grid test | 9 of 10 signals since 18 Nov made no priced row. At the 8 nearest snapshots only 0-1 day calls had a spread at or under $3.00 (1.2). 5 DTE was his 18 Oct design ("use longer-dated contracts"). The repo's tape had 1-day expectancy at -$7.75 a trade against -$0.56 at 6 to 8 days (CLAUDE.md DECAY-HORIZON). It is a shadow strategy, so a money cost does not arise. It is not a threshold form (that family is dead) | `src/tbot/research/eod_review.py`, `tests/test_eod_review_directions.py`; the setting `macd_rsi_min_dte` already has BOUNDS (0, 30) | **his word** (the 18 Oct design) |
| C2 | Record why the what-if recorders wrote nothing (the drive's `select_contract` returned None; the desk's per-side pick failed). A per-cycle funnel counter on the recorder stats, and one line in the review: "rows by side, and cycles with a fire and no row" | G2, G7: 2 silent hours on Friday and 7%/2% put coverage are unexplained without it. The macd_rsi path already has `drive_funnel` | `src/tbot/app.py` (`_stage_confidence_refusal`), `src/tbot/learning/shadow.py`, `src/tbot/research/eod_review.py` | no (record-only) |
| C3 | Write a short stage code at the start of a strategy's rejection note, or raise the 400-character cut for those notes | G3: 227 of 335 drive cycles are "unknown, text clipped" | `src/tbot/app.py` (the `rejection.detail` write), `eod_review.CLIP_LIMIT` | no |
| C4 | Add a read-only table to the review: drive what-if windows by size of move at the fire, and desk windows by RSI bucket and side, with raw and independent counts and a noise label. Labelled "evidence, never a tuning sample" | 1.1 shows a gradient the one-step rule cannot see. Data already exists (`shadow_decision_features.od_move`, `signal_desk_decision_features.chart_rsi`). Costs no new recording | `src/tbot/research/eod_review.py` | no |
| C5 | Decide the sample for shadow strategies that have no own trades: (a) keep own trades only (the line is KEEP forever for the drive and the desk), or (b) let the line read the labelled what-if windows for those two | G9. Under (b) the lines for 12 to 20 Nov would be: drive 22 windows, 7 wins, -$121, TIGHTEN `opening_drive_move_threshold`; desk about 10 windows, 1 win, -$273, TIGHTEN `signal_desk_mean_reversion_rsi_low`. Both steps are tiny, so (b) needs C6 to matter. (b) reverses a stated rule (D-refute R11-R12) | CLAUDE.md section 5 entry; `eod_review.strategy_samples` | **his word and a CLAUDE.md entry** |
| C6 | Decide the step size after a sustained miss: for example three same-direction lines in a row allow a step of up to 20% of the range, or a one-time reset of a key to its default | G6: restoring RSI 45 to 30 takes 21 nightly steps. The step rule (2% of range, 10% of value) was set to stop noise chasing, and it also stops undoing a manual jump | `eod_review.next_value`, `MAX_STEP_FRACTION`; CLAUDE.md entry | **his word** |
| C7 | A "why silent" line per desk signal in the review and on the page: last reading date, the condition it needs (for example "5-minute RSI at 70; max today 56.6") | G11, section 2. Prevents a false alarm and a missed break | `src/tbot/research/eod_review.py`; the gap audit's D9 / rank 22 already plans a silence line | no |
| C8 | Keep the last outcome AND the first priced proposal on the macd_rsi bar row, or count a signal once | G5: one signal counted as blocked and as a trade | `src/tbot/shadow_learning/storage/macd_rsi.py`, `app.py` `_settle_macd_rsi_outcome` | no |
| C9 | Align `macd_rsi_last_signal_min` with the flatten (and the pre-release flatten) | G4: signals after 15:40 ET (15:30 before a release) cannot be ordered | setting only after C6 or his word; or a code guard | tiny; his word if set by row |
| C10 | Refresh the review's desk sentence ("needs a code change (a shadow-only act threshold)"): the shadow bar exists as record-only | G9 | `eod_review._act_bar_holds_every_view` | no |
| C11 | Name deliberate shadow rows once, not every cycle (an acknowledged-rows list) | G10: 10 lines a cycle in all, 6 of them for MACD/RSI keys | `src/tbot/config.py` (the stale-row warning) | no |
| C12 | Give the drive's threshold a real test: record-only what-if arms at 0.5% and 1.0% (new names in `COUNTERFACTUAL_SIGNALS`, a daily cap) **only if** C4 is not enough | 1.1: under 1%: 12 windows, 1 win. Offline the existing `od_move` column answers it (C4); an arm adds a graded record going forward. A direction filter on the tape is a dead family (`direction_filters_on_tape`) | `learning/shadow.py`, `storage/shadow.py` | **his word** (a rule in a dead family; shadow arm) |

**Order I advise** (O, 60%): C4 and C2 first (pure read and record), then C3, C8, C10, C7. C1, C5, C6, C12 wait for his answer.

---

## 6. What to check at the next session (Mon 23 Nov), and tonight

**Tonight (after the 16:05 ET close).**
1. Run `scripts/eod_review.py --date 2026-11-20` once the 15:00 to 16:00 rows resolve (after 16:30 ET). Compare its lines with section 4.1. If it prints a macd_rsi TIGHTEN, it matches mine. If it prints more, read why.
2. Count the drive's what-if rows for 20 Nov. Expect 13 plus anything after 13:57 ET. If the total is still 13, the silence ran to the close (G2) [check: `select count(*), max(cycle_at) from shadow_prediction where signal='opening_drive_confidence_refused' and market_date='2026-11-20'`].
3. Re-sum the desk's 20 Nov windows once the 20 open rows grade.

**For the one setting row (`macd_rsi_rsi_low` 44.3), if set.**
- `strategy_parameter_version` shows macd_rsi v3.
- Any MACD/RSI signal with RSI between 44.3 and 45 (expect none; M so far).
- The review's "earlier changes" section lists it and judges only rows after the bump.
- Rollback line ready (section 4.2).

**For each finding, so it can be confirmed or dropped.**

| Finding | Check at the next session |
|---|---|
| Drive: first fires lose, later fires win | first 15 minutes of fires: rows by time and size of move; if TSLA trends up, the call side should win and the reading flips (a one-regime result, O 75%) |
| Drive recorder silence | rows per hour; and, if C2 is built, the no-contract count. On a Monday, 1-day expiries return (Tuesday expiry): expect rows again (I 70%) |
| Desk call/put coverage | rows over readings by side; the gap should narrow on an up day (I 55%) |
| Silent signals | RSI maximum of the day: `momentum` and `conviction` should read on a day when it reaches 70 (M rule 9 of 10) |
| MACD/RSI | signals, cost-gate sentence (cheapest friction), and any priced row; whether a second proposal appears on a later cycle of the same signal |
| Gaps G2, G3 | the share of drive cycles "unknown, text clipped" (227 of 335 on 19 Nov) |

---

## 7. Not verified, and what could be wrong

- I did not run the review script (market hours). Friday's lines are my reading of its rules. The script also drops degraded minutes (56 of 390 on 19 Nov); my window counts on Friday use all rows and the usable-minutes difference was -$9 against -$178 for the drive on 19 Nov.
- The cost-gate evidence for G2 and 1.2 uses the nearest recorded snapshot to each moment, a crude gate (the $3.00 line, and 1% of price above $300), and no contract-level check of the proposer's other filters (rich skip, decay ceiling, budget $686.56). One desk call at 3 days was recorded at a $3.00 spread while my snapshot showed $4 to $5 at a nearby minute, so the gate is knife-edge and my pass counts are lower bounds. Cause for G2 stays I 70%.
- Wilson lower bounds, buckets and sides are descriptive. Five size buckets and two RSI splits were looked at without correction.
- The RSI used for the silent signals is the MACD/RSI strategy's 5-minute RSI, not the chart `Regime`'s own number (I 85% they agree).
- What-if grades have no fees (369 of 369 rows) and may use carried book copies (G8). Every dollar here is a little high.
- Two days, one regime (both strongly down). Nothing here supports or refutes any strategy.

Not claimed: any edge.
