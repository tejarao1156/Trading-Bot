# Today's three losing `long_term` trades, 19 Nov 2026: an explanation, not a finding

Written Thu 19 Nov 2026, 18:42 ET, at HEAD `0514e49d`, by a read-only research agent; saved to disk by the
lead (the agent's own write was refused; its 18:31 draft with the frozen pre-statement is kept at
`~/tbot-wt/today-3-losers-draft-18-31.md`). Labels: **(M)** Measured: a query, file or replay shows it. **(I)** Inferred.
**(O, x%)** Opinion with credence. Times are Eastern. "Hindsight" marks what the bot could not know then.

**Three trades are a tiny sample. Nothing here is a finding about the strategy. It explains these three trades only.**
Under 30 independent observations a statistic is "insufficient" (CLAUDE.md section 5).

## 0. Answer in one box

| Trade | Why it lost, in one line | Label |
|---|---|---|
| 1. 4 Dec 410 call, 09:33 to 09:54, -$190.13 | Bought at the first minute the rule fired (+0.49% from the open, 2-minute-old reading). TSLA gave it back by 09:40 and fell to 1.2% under the open. The call lost 24% of premium. Designed -20% stop = $157 of the $190; cycle lag $33. | M |
| 2. 18 Dec 350 put, 10:46 to 11:00, -$20.13 | Cost, not direction. TSLA flat 14 minutes; mid +$10; spread crossed $30. Operator sold by hand at the bid. | M; hindsight marked |
| 3. 18 Dec 340 put, 12:18 to 12:26, -$195.13 | Bought -3.98% under the open, 12 min after the low, in a base. TSLA +1.84% in 8 min. Put lost 21%; stop sold. Designed stop $186 of $195. | M |

| Question | Answer | Label |
|---|---|---|
| Why are the two big losses large? | Premium size. The stop is 20% of price paid: $157 to $186 on a $785 to $930 contract. Overshoot was $33 and $9. | M |
| Faster stop? | Trade 1: about $30 (sale at the first tick under -20%, 33 s earlier). Trade 3: at most $9. | M / I |
| Cheaper contract, same side? | Smaller loss on every modelled cheaper contract (-$56 to -$115 vs -$165 to -$195), but R6 would have refused each. With a $500 cap, no R6-admitted contract existed at any of the 3 decision moments. | M (model) |
| One pattern? | No. "Late" fits trade 3 and partly 2. Trade 1 was early. All three were bought on a persistent signal at the first cycle the gates allowed. | I |
| Pattern test | Not supported (section 8). | M |
| Context | Fits studies A, B, C: coin-flip direction, stop 1.3x the target, about $30 friction a lot, breakeven about 61% to 66% wins. | I; O (85%) |

## 1. Sources and method

- Fills and orders: view `long_term_fills`, `order_events` meta. Decision time = order's first event; fill = `fill.filled_at`.
- Reading: stored 1-minute bars (`~/.trading-bot/bars/webull-2026-11-19.jsonl`, newest `final` version; `bar_book.py`). The rule has one input, the bars (`read_direction`, `long_term.py:283`). The replay with bars final by each cycle reproduces the stored move and bar age of `long_term_decision_features.why` on **302 of 302 rows** (M).
- Cycles: `HH:MM:SS L3` lines in `logs/tbot.err.log`. Picks and gates: `long_term_prediction` (top pick + `refusing_rule` per cycle). Option bids: `position_price_snapshot` + `held_watch/2026-11-19.jsonl` 5-s ticks (124, 30, 23 ticks for the three holds). Dollar split: `trade_postmortem` 83, 85, 87. Book: `parquet/option_book/date=2026-11-19` (350 reads); the picker replay returns the actual contract in 3 of 3 cases (M).
- Cited, not redone: A-autopsy, B-entry, C-costs (and their refutations), eod/2026-11-19, the stale-candidates note, dead-families.json.
- Rule facts (M, code): **direction = sign of (last closed close minus the 09:30 open) once at least 0.15%.** The picker returns ONE contract: DTE 14 to 90, |delta| 0.08 to 0.65, spread at most 5% of mid, OI at least 200, cost at most $1,000; sorts by expiry nearest 28 days then |delta| nearest 0.35. If a risk rule refuses that one contract the cycle buys nothing. Exit: fresh printed bid, +15% target, -20% stop, 15:40 flatten. R6 for `long_term` needs 15% of the ask at least 4x the spread, so spread at most 3.75% of ask. R9 quote age; R14 buying power; R15 open positions.

## 2. Trade 1: TSLA 4 Dec 410 call (lot 83), -$190.13

| Time | Event | Label |
|---|---|---|
| 09:30 | Open 389.905. First bar 388.32 to 390.96, close 389.80 (-0.03%). | M |
| 09:32:59 | 09:31 bar closes 391.82 (+0.49%). **First reading: up.** Same cycle: pick and order. | M |
| 09:33:12 | Fill $7.85 (limit was the $8.20 ask; the venue filled near mid, bid 7.65 ask 8.00 at 09:33:20). | M |
| 09:35 | Day high 393.60 (+0.95%). Option bid peak 8.45 at 09:35:35 (+7.6%). | M |
| 09:38 to 09:46 | TSLA back to the open (389.94, +0.01%) and under. Rule read "none" 6 of 9 cycles. Bid 6.70 (-14.6%) at 09:46. | M |
| 09:47:02 | Rule flips to **down**, stays down to 15:30. The bot holds the call (the exit does not read direction). | M |
| 09:53:03 | Bid 6.40 (-18.5%). Stop level 6.28. No sale. | M |
| **09:53:30** | **First fresh tick under -20%: bid 6.25 (-20.4%, quote 1.2 s old).** | M |
| 09:54:03 | Cycle: printed bid 5.95 (-24.2%). Stop decided, limit 5.80. | M |
| 09:54:13 | Fill $5.95. Net -$190.13. | M |

- Signal age at entry: 0 min. TSLA had moved +0.49% from the open in 2 bars, 3.3x the threshold (M).
- Contract: 4 Dec 410C, 15 days, delta +0.334, ask $8.20, paid $7.85, IV 46.5%, spread 3.73% of mid. Four contracts passed the hard filters, all 15-day; the 29-day calls had quotes 850 s old (carried from before the open) with 9% to 19% spreads. R6 passed it by 0.02 points (3.73% vs 3.75%) (M).
- Why it lost (M, post-mortem 83): TSLA -1.36% (391.63 to 386.29). Delta effect -$166, implied vol -$24 (46.5% to 45.7%), spread -$30, fill +$35.
- What the bot knew at 09:32:59 that pointed against it: the move was 2 bars old; the opening bar's range (0.68%) was wider than the signal; the record-only chart gate "would have vetoed" but held only yesterday's bars (`price_bar_regime_classifiers`, dead); the opening drive's own confidence 0.19, under its 0.33 bar (`direction_filters_on_tape`, dead). Skipping the first 30 minutes is `time_of_day_alone` (dead). Nothing in the stored inputs separates this entry from a winner (B 4.2).

## 3. Trade 2: TSLA 18 Dec 350 put (lot 85), -$20.13

| Time | Event | Label |
|---|---|---|
| 09:47:02 | Put signal starts (388.94, -0.25%); never breaks until 15:30. | M |
| 10:17 to 10:30 | TSLA to -2.8%. Another put (lot 16) is open until the operator sells it at 10:30:24; R15/R14 refuse new picks. | M |
| 10:30:07 to 10:33:07 | The P350 pick is allowed 4 cycles; each order is cancelled by the venue. | M |
| 10:34 to 10:45 | R9 then R6 refuse the pick. Morning low 378.15 at 10:36 (-3.01%). | M |
| 10:46:09 | **Pick allowed, ordered.** TSLA 380.62 (-2.38%). Fill 10:46:26 at $9.45 (the ask). | M |
| 10:47 to 11:00 | TSLA ranges 379.0 to 381.8. Bid 9.00 to 9.80 (+3.7% at 10:55) and back to 9.25. Stop level 7.56 never near. | M |
| 11:00:11 / 11:00:28 | Operator Sell picked up; fill $9.25. Net -$20.13. | M |

- Signal age at entry: 59 min. The entry time was set by the gates (a held lot, venue cancels, R9, R6), not by a market event (M).
- Contract: 18 Dec 350P, 29 days, delta -0.255, ask $9.45, IV 52.3%, spread 2.68% of mid, OI 16,632.
- Why it lost: cost. Mid $9.325 to $9.425 (+$10). Entry crossed $12.50, exit $17.50 = $30. Post-mortem 85: spread -$30, move -$20.6, vol +$23.2 (M). The bot's own exit would have held it (hindsight: the contract reached +15% about 12:05 to 12:13).
- Knew at entry: extension -2.38% (dead family); 5-min RSI 31.6, MACD histogram shrinking ("momentum fading") (`macd_rsi_threshold_forms`, `price_bar_regime_classifiers`, dead); `macd_rsi` showed a **call** signal on the 10:40 bar against this put and placed no order; drive confidence 0.19.

## 4. Trade 3: TSLA 18 Dec 340 put (lot 87), -$195.13

| Time | Event | Label |
|---|---|---|
| 11:23 to 12:02 | Another put (lot 18) open; R15/R14 refuse. Operator sells it at 12:02:35. | M |
| 12:06 | Day low 370.81 (-4.90%). | M |
| 12:08 to 12:17 | TSLA ranges 372.5 to 375.0 (higher lows). R9/R6 refuse the pick. | M |
| 12:18:23 | **Pick allowed, ordered.** TSLA 374.38 (-3.98%), 0.97% above the low. Fill 12:18:44 at $9.30 (the ask). | M |
| 12:20 | The 12:20 bar closes 376.45 (+0.5% in one bar). The base breaks up. | M |
| 12:20 to 12:24 | Bid 8.75, 8.25, 8.15, 8.00, 7.85 (-15.6% at 12:24:27). | M |
| 12:24:31 to 12:25:38 | Three data timeouts open the shared breaker for 30 s. | M |
| 12:25:24 | Blind cycle: no chain; held read skipped ("breaker open (29s)"); lot quote 57 s old; ticks stopped at 12:24:13. | M |
| 12:26:24 | Printed bid 7.35 (-21.0%); stop level 7.44. Stop decided. | M |
| 12:26:38 | Fill $7.35. Net -$195.13. TSLA 380.73 (+1.84% against). | M |

- Signal age at entry: 151 min. The gates set the entry minute again.
- Contract: 18 Dec 340P, 29 days, delta -0.243, ask $9.30, IV 56.1%, spread 3.28%, OI 8,007.
- Why it lost: TSLA bounced +1.84% off a 14-minute base. Delta effect -$155 of -$195; vol -$5; spread -$37.5 (post-mortem 87).
- Knew at entry: extension -3.98%, the largest of the three (dead family; B: no extension cap supported on 2,014 tape sessions); 0.97% off the low with higher lows (`price_bar_regime_classifiers`, dead; ledger M6: no state separates a real bottom from a falling knife); 5-min RSI 29.9 (dead family); `macd_rsi` showed a **call** signal on the 12:10 bar against this put (right here, wrong on trade 2: two cases say nothing); drive confidence 0.19.

## 5. What the three share, and do not (M from bars, orders, post-mortems)

| Feature | T1 | T2 | T3 |
|---|---|---|---|
| Signal age at entry | 0 min | 59 | 151 |
| Extension from open | +0.49% | 2.38% | 3.98% |
| Off the extreme | at the move (3 min before the high) | 0.65% above the low (10 min) | 0.97% above the low (12 min) |
| Entry time set by | first cycle with a direction | gates + venue cancels | R9/R6 |
| Hold | 21 min | 14 | 8 |
| TSLA against the side by exit | -1.36% | none (+0.21%) | -1.84% |
| Result | stop -$190.13 | hand sale -$20.13 | stop -$195.13 |

Common (I):
1. **Entry is not timed.** The rule is a persistent state. On 19 Nov it read down for 343 straight cycles from 09:47. The bot buys when its one contract clears R6, R9, R14, R15 and the venue. Trades 2 and 3 were bought 59 and 151 minutes into one unbroken signal.
2. **The stop is close in stock terms.** -20% of premium needs about 1.2% (T1) to 2.0% (T3) of TSLA against the side; +15% needs 0.9% to 1.5% with it. Today's median TSLA range was 0.73% in 15 min, 1.02% in 30 min, 1.48% in 60 min (M, today only). So a normal 30 to 60 minute swing on a volatile day reaches the stop.
3. **Friction about $30 a lot, stop wider than target.** Breakeven about 61% wins (C); the direction rule hits 50% (B: 230 of 454 windows).

Not common: T1 early (minute 3), T2 and T3 late. "Late" cannot be the whole story.

## 6. Dollar size

### 6.1 Where each loss came from (M)

| Trade | Paid | Designed stop (20%) | Actual loss before fees | Overshoot past level | Cause |
|---|---|---|---|---|---|
| 1 | $785 | $157 | $190 | $33 (17%) | 60-s cycle: the bid fell 6.25 to 5.95 in the 33 s after the first tick under the level |
| 3 | $930 | $186 | $195 | $9 (5%) | small; one blind cycle (section 7) |
| 2 | $945 | no stop reached | $20 | n/a | operator sale; $30 spread |

### 6.2 Same trade on cheaper contracts (model)

Method: the picker's candidates rebuilt from the recorded book at the decision cycle (same side and filters); top of the list = the actual pick in 3 of 3 (M). Entered at its decision ask; later fresh book rows (30 s or less) walked with the live exit; fees $0.13. "R6 ok" = spread at most 3.75% of ask.

| Trade | Candidate | Cost | Delta | R6 ok | Modelled result |
|---|---|---|---|---|---|
| 1 | 4 Dec 420C (cheapest passing the picker) | $530 | +0.24 | No (4.8%) | stop -$110.13 |
| 1 | 4 Dec 415C | $660 | +0.29 | No | stop -$135.13 |
| 1 | **4 Dec 410C actual pick, at the ask** | $820 | +0.33 | Yes | stop -$165.13 (real -$190.13) |
| 1 | 4 Dec 405C | $1,000 | +0.38 | Yes | stop -$205.13 |
| 2 | 4 Dec 350P (cheapest) | $560 | -0.21 | No | stop -$115.13 |
| 2 | 4 Dec 355P | $670 | -0.24 | No | target +$164.87 (hindsight) |
| 2 | **18 Dec 350P actual pick** | $945 | -0.26 | Yes | target +$219.87 at 12:13 if the rules had held it (real: hand sale -$20.13) |
| 3 | 4 Dec 320P (cheapest) | $270 | -0.11 | No (4.9%) | stop -$56.13 |
| 3 | 4 Dec 355P (cheapest R6 admits) | $890 | -0.30 | Yes | stop -$185.13 |
| 3 | **18 Dec 340P actual pick** | $930 | -0.24 | Yes | stop -$195.13 (matches real) |

Reading (I): a cheaper contract loses fewer dollars on a stop and wins fewer on a target. Cheap contracts are cheap because their spread is wide in percent of the ask, so R6 refuses them.

### 6.3 A $500 cap instead of $1,000

- At the three decision moments no contract at $500 or less passed R6: the picker buys nothing at those minutes (M, book).
- Over today's 302 pick cycles: a contract at $500 or less existed in 210; also R6-admitted in 107 (35%). With the $1,000 cap, 258 cycles had an R6-admitted contract (M).
- Arithmetic (I): friction is about $30 a lot whatever the premium. On a $450 contract +15% is $68 (friction 44% of the target); on $900 it is 22%. A smaller contract halves the dollar loss; it does not raise value per dollar.

## 7. How fast the stop could have sold

| Trade | Level | First fresh print at or under the level | Bot decision | Fill | Gap | Saved by selling at the first print |
|---|---|---|---|---|---|---|
| 1 | 6.28 | 09:53:30 tick, bid 6.25 (1.2 s old) | 09:54:03, 5.95 | 09:54:13 at 5.95 | 33 s to decision, 43 s to fill | $30 (M) |
| 2 | 7.56 | none (worst 9.00) | operator Sell 11:00:11 | 11:00:28 at 9.25 | n/a | n/a |
| 3 | 7.44 | not seen: no tick or fresh quote 12:24:27 to 12:26:24 | 12:26:24, 7.35 | 12:26:38 at 7.35 | under 2 min | at most $9, probably about $0 (I) |

The 5-second ticks only publish. Acting on ticks over 21 lots lost $745 to $975 in sample (stale-candidates note). A faster stop is worth about $40 across these two trades.

## 8. Pattern test: "late in the move loses more"

### 8.0 Pre-statement (frozen at 18:31 ET, before any split was computed; the draft file holds it as written)

Three measures of "late", each from what the bot could read at the decision: L1 extension from the open (primary), L2 minutes since the price last crossed the open, L3 distance from the session's extreme. Sets: D1 the 21 real trades; D2 today's 302 proposal rows (one day); D3 the live rule re-run on the stored live sessions, independent 30-minute windows, terciles, session-block bootstrap (4,000 resamples, 90% interval). Verdict rule: "supported" only if (a) on D3 the top tercile of L1 has a hit rate at least 5 points lower than the bottom tercile with an interval that excludes zero, AND (b) on D1 the loser-versus-winner exact p is under 0.05 in the same direction. Deviation: D3 used 36 of 39 session files (3 lack a 09:30 bar or have under 300 bars).

### 8.1 D3: 36 sessions, 430 independent windows at +30 minutes (M)

| Measure | Low third | Middle | High third | High minus low | Session-block 90% |
|---|---|---|---|---|---|
| L1 extension (cuts 0.74 / 1.99%) | 52.1% | 49.7% | 52.4% | **+0.4 pts** | -10.0 to +9.3 |
| L2 trend age (cuts 61 / 181 min) | 52.3% | 56.4% | 45.4% | -7.0 pts | -17.4 to +2.3 |
| L3 bounce (cuts 0.37 / 0.78%) | 50.0% | 52.4% | 51.7% | +1.7 pts | -6.9 to +11.8 |

### 8.2 D1: the 21 real trades (M)

| Measure | Losers (8) mean | Winners (13) mean | Exact p |
|---|---|---|---|
| L1 extension | 2.86% | 1.86% | **0.071** |
| L2 trend age | 127 min | 102 min | 0.593 |
| L3 bounce | 0.49% | 0.93% | 0.107 |

Four of the seven losers in the top extension buckets are overnight lots that the same-day rule removed.

### 8.3 D2: today alone (descriptive)

Independent 15-minute windows split at the median extension (2.77%): top half 5 of 12 right, bottom half 8 of 12 (n=24, one day: insufficient).

### 8.4 Verdict

(a) fails (+0.4 points); (b) fails (p 0.071). **"Late in the move loses more": not supported.** It looks true on today alone and is flat on 430 windows.

## 9. Fix options

Dead family = `docs/audit/research/dead-families.json`. Credence = the agent's opinion that the change raises paper P&L by at least $20 a trade over 30 independent sessions.

| # | Option | Evidence | Dead family? | Changes paper? | Shadow test | Credence |
|---|---|---|---|---|---|---|
| O1 | Lower `long_term_max_cost_per_contract` from $1,000 to about $500 | The designed stop loss falls from $157-$186 to at most $100. No R6-admitted contract at $500 or less at the 3 moments; 35% of today's cycles had one. Same $30 friction, so no better edge per dollar | No | **Yes, needs your word** | `long_term@cap500` in the nightly loop | 5% raises P&L; 95% lowers the worst single loss |
| O2 | Record "late" per decision; an extension guard as a shadow arm only | The pre-stated test says not supported; today alone leans yes | `direction_filters_on_tape` (dead) | No | `long_term@ext3`, `@ext2` | 5% |
| O3 | Held read through a timeout-only pause (plan N23 P2, Q11) | About $30 on T1, at most $9 on T3 | No | **Yes, your Q11** | share of held-lot cycles with a usable read | 25% it saves a few dollars a stop |
| O4 | Skip the first 30 minutes | Removes T1 only; no gain on the tape or live | `time_of_day_alone` (dead) | Yes | `long_term@skip30` | 8% |
| O5 | A tighter or different stop | -15% would cut T1 and T3 by $50-70 each, and also stops winners | `exit_tuning_on_current_entries` (dead) | Yes | none worth building | 3% |
| O6 | Use macd_rsi's opposite signal | Two cases, one right, one wrong | `macd_rsi_threshold_forms` (dead) | Breaks segregation | none | 2% |

**(O, 85%)** No single-trade fix changes the sign of the strategy. What these trades add: the large losses are large because each premium is large. That is a size decision, not a signal decision.

## 10. Not verified

1. Three trades: every cause statement is about these three only.
2. No bars before 09:30, so "30 minutes before entry" is 3 minutes for trade 1.
3. The option bid path is one snapshot a cycle plus 5-s ticks; trade 3 has no print from 12:24:27 to 12:26:24.
4. The cheaper-contract model enters at the decision ask, exits at the first fresh printed bid on a book row, with no concession and no R14/R15/R20/R21; "R6 ok" is arithmetic, not a run of the rule engine.
5. Hindsight marks: the 12:13 target on T2 and the lows after the entries.
6. The pattern test's pre-statement came after reading A and B and seeing the three timelines, but before any split was computed; the blind is not perfect.
7. The rule files named are drafts from A and B, not validated or registered; the rule loop has not run.

Reproduction: the scripts are in the session scratchpad (`.../scratchpad/L3/`); a reboot can clear that folder. The minute-by-minute tables for the three holds are in the agent's hand-back in the session transcript (19 Nov, about 18:41 ET).
