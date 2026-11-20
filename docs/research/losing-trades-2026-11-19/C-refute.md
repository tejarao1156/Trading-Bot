# Refutation of `C-costs.md` (independent refuter, read-only, 19 Nov 2026)

Target: `docs/research/losing-trades-2026-11-19/C-costs.md` (agent C, costs and execution of the 21 real `long_term` trades).
I recomputed from the ledger (`~/.trading-bot/tbot.sqlite3`, `mode=ro`, `PRAGMA query_only=ON`) and from `~/.trading-bot/parquet/option_book`. No API call, no broker call, no `.env`, no pytest, no repository file changed except this one.
Times are Eastern (EST, UTC minus 5, in November). Labels: **Measured** (a query shows it), **Inferred** (my reading), **Opinion**.
Sample rule applies to everything here: 21 trades is under 30 (insufficient), 8 losers is under 10 (noisy).

## 0. Verdict in six lines

1. **Every dollar figure in C reproduces.** Costs, totals, caps, overshoot and the order counts match my recomputation to the cent. Entry and exit fills are paired correctly (21 of 21: same contract, qty +1 and -1, exit after entry, the exit order key carries the entry fill time). No pairing error.
2. **The reading of the numbers is where C goes wrong.** Three readings do not follow: "the venue lags the book" (section 4 below), "dte 22 or more fills 38% against 73%" (section 6), and "the concession cost $0" (section 3).
3. **"Venue lags the book" is contradicted by the order record.** In 4 of 4 same-cycle retries the fill price equals the re-read printed bid to the cent. The first printed bid was a transient print, not a venue that was behind.
4. **The 38% against 73% is an order-count artefact.** Per contract, dte 22 or more filled 5 of 6 (83%) and dte 21 or less filled 16 of 19 (84%). All 13 orders come from one session.
5. **Top fix 3 does not follow, and the one-line version hides that it needs the operator's word.**
6. **The headline "cost is 12% of the losers, 36% of the gross" is arithmetic only.** It mixes drift and selection into "cost". In the regime now in force (19 Nov, n=7), cost is $141.4 against a gross of $43.5.

## 1. Table of claims

| # | Claim in C | Verdict | My number | Evidence |
|---|---|---|---|---|
| 1a | Cost is $173.5 of the 8 losers' -$1,491.0 (11.6%) | CONFIRMED | cost $173.5; 173.5 / 1,491.0 = 11.6% | Recomputed per trade: entry cost (fill minus decision mid) + exit cost (first-exit-cycle mid minus fill) + fees. Losers: entry $57.5, exit $115.0, fees $1.04. Structural (half-spread both ends) $272.5 = 18.3%. |
| 1b | "The other 88% is the premium move (mid-to-mid -$1,317.5)", so cost is not the cause | PARTLY | mid-to-mid -$1,317.5 (88.4%) is right as arithmetic | It is a leftover, not a cause. The mid at the first exit cycle is the print that triggered the stop. A stop is a selection on a low print, so some of the "move" is the print and not the market (section 4). Also the stop tests the bid against the ask paid, so the spread moves the trigger: 87 stopped at mid -17.2% and 75 at -19.1% (both inside the -20% line on a mid basis). "At zero cost 7 of 8 still lose $150 or more" is true (76 is exactly -$150.0), but at zero cost the stop would also have fired on fewer lots, which C does not model. |
| 2a | All 21: cost $550.8 against mid-to-mid +$1,521.0, net +$970.2 | CONFIRMED | cost $550.8 (entry 109.5, exit 438.5, fees 2.8); m2m $1,521.0; net $970.2 | The identity m2m - cost = net holds with error 0.00 on all 21. That test is true by construction (all three terms are differences of the same fills), so it proves arithmetic, not that the mids are right. |
| 2b | Cost is 36% of the gross move | PARTLY | 550.8 / 1,521.0 = 36.2% | Right arithmetic. Wrong as a spread cost. $285 of the $438.5 exit cost sits on the 9 target exits, and 4 of those 9 are the transient-print cases (section 4). Without 3 trades priced from stale mids (84: entry quote 65 s old; 89: entry 129 s; 86: exit book 119 s) the share is 507.4 / 1,210.0 = 41.9% (n=18). In the regime in force (19 Nov only, n=7, noisy) cost is $141.4 against gross +$43.5, net -$97.9: cost is 3.2 times the gross. The pre-19 Nov 14 trades carry the average (gross +$1,477.5, cost $409.4). |
| 3a | 20 of 21 sells filled above their limit, mean +$29.7, one at the limit | CONFIRMED | sum +$623 / 21 = +$29.7; 79 filled at its limit (7.25) | Fill minus the limit of the order that filled. |
| 3b | "The exit concession cost $0" | PARTLY | first-offer fills (15): mean +$24.9; retry fills (6): mean +$41.7 | A limit sell cannot fill below its limit on any venue. "Concession paid = limit minus fill when the fill is below the limit" is zero by definition. It is not a finding. The 6 retried fills carry limits 10 to 12 ticks under the re-read bid (71: 9.95 against 10.50 is 11 ticks; 73: 10 ticks; 74: 12; 78: 11), which lifts the mean. The real cost of the 3-tick first offer is that 6 of 9 target exits were declined and went to a deeper offer (4 inside the same cycle about 20 s later, 72 after 5 minutes, 80 after 18). C reports this in section 3.2 but the answer line and top three say "$0". The paper venue caveat is missing from those two lines. |
| 4a | Targets fill $14.4 below the first printed bid, stops $8.6 above | CONFIRMED | targets: +130 / 9 = +$14.4; stops: -60 / 7 = -$8.6; manual -$13.3; session_end +$9.0; all 21 +$2.3 | Printed bid from the first exit order meta, fill from `fill.price`. The all-reason mean is +$2.3 (sum +$48): the two signs cancel. |
| 4b | "Inferred: the venue price lags the book" is the reading | PARTLY | in 4 of 4 same-cycle requotes, fill = requoted bid exactly | Trades 71, 73, 74, 78: first printed bid 10.70 / 10.25 / 11.85 / 11.05; requote about 18 to 23 s later 10.50 / 9.85 / 11.45 / 10.65; fill 10.50 / 9.85 / 11.45 / 10.65. The venue paid the fresh book price, so the venue did not lag the fresh book. The decision print was $0.20 to $0.40 too high. That is what selection on a trigger print gives: a target fires when the print crosses +15%, the highest print of the run, and it regresses. A stop fires on a low print and regresses up. Same two signs, no lag needed. See section 4. The "on a real exchange expect the stop side to be worse" is an opinion with no data behind it. |
| 5a | Stops fell $278 below the -20% line | CONFIRMED | 12 + 15 + 18 + 92 + 99 + 33 + 9 = $278 | Paid x 0.8 minus fill, times 100, per stop. 18.6% of the loser dollars (18.9% of the stop losers). |
| 5b | $224 overnight gaps, $54 intraday latency | CONFIRMED | overnight 75, 76, 81, 82 = $224; intraday 70, 83, 87 = $54 | Intraday: 83 dropped 6.40 to 5.95 in one 60 s cycle (line 6.28); 87 dropped 7.85 to 7.35 (line 7.44); 70 dropped 7.00 to 6.75 (line 6.92). Cycle granularity, as C says. |
| 5c | "$224 is four overnight gaps that the 18 Nov same-day rule removes" | PARTLY | the rule removes the whole overnight move, about $800 or more | Measured from sampled snapshot rows at 20:40 UTC (15:40 ET) on the entry day: 75 bid about 9.20 against 9.00 paid; 76 about 7.45 against 7.35; 81 about 10.05 to 10.35 against 9.90; 82 about 7.30 against 7.55. Three of four lots were at or above cost at 15:40. The four lots lost $900 across the night. The overshoot figure undercounts what the rule does. Also 81 and 82 were held across two nights. For 81, 17 Nov has 8 fresh snapshot rows out of 386 (the blind-stop bug that HELD-WATCH-ACT fixed), its last fresh bid that day was 9.65 at 15:31 ET, and the loss (to 6.75) came on the 17 to 18 Nov night. |
| 6a | 35 entry orders, 21 filled, 14 cancelled | CONFIRMED | 35 / 21 / 14 | Orders with `meta.strategy = long_term` and a key starting `entry|`. |
| 6b | dte 22 or more fills 38% against 73% | PARTLY | orders: 5 of 13 against 16 of 22 (Fisher p = 0.075); contracts: 5 of 6 (83%) against 16 of 19 (84%) (p = 1.0) | The order counts are right. As a fill rate they count repeats: 350P had 4 cancelled orders on one carried quote (15:30 to 15:33, then a fill at 15:46), 300P had 2. Per contract the two tiers fill alike. What differs is delay (350P took 16 minutes, 300P 6). All 13 dte 22 or more orders are from 19 Nov, one session. Under 10 episodes: noisy. |
| 6c | "Inferred cause: the warm-tier ask is a carried copy, so the order is not marketable" | PARTLY | 6 of 8 cancelled warm orders had quotes 65 to 247 s old; 2 of 8 had 9.9 s and 10.9 s | Quote ages (`long_term_decision_features`): 122.9, 9.9, 65.0, 126.2, 184.8, 247.3, 10.9, 66.6. Two cancels were on fresh quotes. Two stale quotes filled (84 at 65.2 s, 89 at 129.1 s). Also 6 of the 14 cancels are dte 21 or less on the hot tier, 3 of which never filled. |
| 6d | Cost of waiting: net -$92 | CONFIRMED | +5, +20, 0, +35, +8, -160 = -$92 | One trade (410C, re-bought 69 minutes later at $1.60 less) sets the sign. Without it the waiting cost +$68. |
| 7 | Caps: 1 a day -$466.3, 2 a day -$217.2, 3 a day -$12.5 | CONFIRMED | kept 8 / 15 / 17 trades; net +503.9 / +753.0 / +957.7; cost saved 357.2 / 153.8 / 88.5 | Entries per Eastern day 2, 2, 2, 2, 1, 3, 2, 7. Weak ground: the days 4 to 16 Nov were already limited by R7 (not by the strategy), so "first k of the day" is a cap on top of a cap. Cap 3 acts only on 19 Nov (removes 86, 87, 88, 89: net +$12.5 together). Eight day-clusters in all. "Cost saved" is not a gain: removing a trade removes its gross too. |
| 8a | Spread-cap counts and refused-trade nets | CONFIRMED (cap 4%, 3%, $0.20, $0.25); PARTLY (cap 2.5%) | cap 4%: 0 changed, 0 refused. Cap 3%: refuse 83, 86, 87, 88, 89, net -$177.6. $0.20: refuse 83, 85, 86, 88, net -$25.5. $0.25: change 81, 83, 84, 87. Cap 2.5%: I get 9 refused, -$573.2 (C: 11, -$513.4) | I rebuilt the picker (right, dte 14 to 90, delta 0.08 to 0.65, spread 5%, open interest 200, cost $1,000, ranked by dte distance to 28 then delta distance to 0.35) on the recorded snapshot of each entry. It matches the live pick on 16 of 21 (C says 19). The counts that depend only on the live pick's own spread are exact: picks over 3% = 9, over 2.5% = 15, over $0.20 = 10, over $0.25 = 4. |
| 8b | Estimated spread savings: +$55 (3%), +$41 (2.5%), +$85 ($0.20), +$71 ($0.25), +$29 (tie-break) | PARTLY | my rebuild: +$47.9, +$41.1, +$84.9, +$57.5 | Within my rebuild error. The savings are not spread savings: the alternative contract is a different bet. 87 goes from a $9.30 ask to $2.70; 84 under 2.5% goes from $9.20 to $2.91. C says so in one line, but the table column is headed "spread saving". The 1.37 factor (exit half-spread 1.74 times entry half-spread) is measured on these 21 and is an assumption for the alternatives. |
| 8c | Spread % does not separate losers from winners (2.8% against 2.7%) | CONFIRMED | losers 2.84%, winners 2.70% | From the decision bid and ask. n=8 against 13. |
| 8d | "The 21 picks paid a mean 2.7% of mid, under the window median 4.9% (dte 14 to 21)" | PARTLY | picks 2.75%; survivors of the picker's own filters 3.38% (mean of per-snapshot means) | The 4.9% window median includes rows the picker refuses (spread over 5%, open interest under 200). The fair comparison is against the survivors: picks are tighter by about 0.6 points. The direction of C's remark holds; the number does not. |
| 9a | Top fix 1: leave the exit concession alone | PARTLY | n/a | No change, so no word needed. The evidence ("$0") is a tautology (claim 3b). The safe part of C's argument is the session-end case: a smaller offer would decline 88 and 89, a lot left open at the bell. |
| 9b | Top fix 2: do not build a spread cap | CONFIRMED | n/a | Follows: no consistent sign, and the savings are different bets. No word needed (nothing is built). |
| 9c | Top fix 3: "fix the stale warm-tier entry price (R-B12b-4) because dte 22 or more fills 38% against 73%" | REFUTED as stated | per contract 83% against 84% | The premise is an artefact (6b). R-B12b-4 is "the repricer sizes the quote-age allowance from the book age, not the contract's own age". Its own evidence (gap-audit) is 2 of 7 buys on 19 Nov priced on 65 s and 129 s rows, and both of those FILLED. It is a money-path change to entry limits and the rich-offer veto: `gap-audit-2026-11-19.md` row R-B12b-4 says "design, verifier and your word needed". C's F6 row says that; the "Top three" line does not. It needs the operator's word before any build. |
| 9d | F7: cap entries per day at 1, 2 or 3 (shadow rule) | PARTLY | n/a | Shadow in the nightly loop is allowed. A paper cap would cut across his 5 Nov words ("Why don't you increase it to 10?", R20) and needs his word. In-sample it only removes winners at caps 1 and 2 and does nothing at 3. |

## 2. How I rechecked each number (reproducible)

- Pairing: for each `trade_postmortem` row (`strategy = 'long_term'`, ids 69 to 89), the entry and exit `fill` rows have equal `contract_id`, qty +1 and -1, `filled_at` of exit later, and the exit `idempotency_key` contains the entry `filled_at` (which is `trade_postmortem.opened_at`). 0 problems in 21.
- Decision mid: `long_term_prediction` row with `cycle_at` equal to the entry order event time and `rank = 1`. Entry limit equals the printed ask on 21 of 21.
- Exit mid: `position_price_snapshot` at the cycle of the first exit order. Book ages 7.0 to 15.2 s, except trade 86 at 118.9 s. (C says 5 to 14 s.)
- Totals reproduce exactly: all 21 (110 / 438 / 551), winners 13, losers 8, same-day 15 (net +1,251.0), overnight 6 (net -280.8), by exit reason (target 9 +2,153.8, stop 7 -1,470.9, manual 3 +224.6, session_end 2 +62.8).
- Bid and ask at the entry of each filled order equal the order limit for the ask (21 of 21); 7 fills below the ask, mean -$5.5.

## 3. The exit concession, the point C gets least right

- A limit sell never fills below its limit. So "20 of 21 above the limit, concession paid $0" is true for any limit sell on any venue. It does not say the concession is free.
- What a 3-tick concession does cost is a decline. 6 of 9 target offers were declined (71, 72, 73, 74, 78, 80). The venue price at the time was more than 3 ticks under the printed bid. C shows this and then does not use it in the headline.
- 6-tick and 10-to-12-tick offers are different things. The `concession_ticks` field in the order meta reads 6 on the retries, but the limits sit 10 to 12 ticks under the re-read bid (the 5% ladder). C notes this in 3.2 but the table in 3.1 (first offer "3 / $15") and the mean +$29.7 do not separate the two.
- Only one fill sits exactly at its limit (79, first offer, 33 s after the order). C's caveat that this paper venue "fills at its own best price" is right for 20 of 21 and is not shown for real money. "On a real exchange expect the stop side to be worse" has no test behind it.

## 4. "The venue lags the book": the order record says otherwise

Measured, the four same-cycle retries (all target exits, all 09:34 to 09:42 ET or 15:41 ET):

| Trade | first printed bid (decision, 5 to 9 s old) | re-read bid (`requote_quoted_at`) | gap | fill price | fill minus re-read bid |
|---|---|---|---|---|---|
| 71 | 10.70 | 10.50 (14:35:22) | -0.20 | 10.50 | 0.00 |
| 73 | 10.25 | 9.85 (14:42:09) | -0.40 | 9.85 | 0.00 |
| 74 | 11.85 | 11.45 (14:34:59) | -0.40 | 11.45 | 0.00 |
| 78 | 11.05 | 10.65 (20:41:27) | -0.40 | 10.65 | 0.00 |

- If the venue lagged the book, the fill would sit above the fresh book price, not on it. It sits on it in 4 of 4. The decision print was the outlier.
- Selection on a trigger print gives the same two signs as lag. A target fires on the highest print of the run, then the next read is lower. A stop fires on the lowest print, then the next read is higher. No lag is needed.
- A discriminating look, small n (inferred, not proof): exits not triggered by a threshold crossing show about zero gap. Manual and session_end: 84 0, 85 0, 88 +15, 89 +3 (mean +$4.5 on four); 86 is -$40 but its book was 119 s old.
- The stop sign is two trades. 81 and 82 stopped at 09:30:52 ET, 30 s into the session, with printed bids 6.75 and 4.80 and fills 7.00 and 5.05 (-$25 each). The other five stops average -$2.0 (70 -5, 75 -5, 76 0, 83 0, 87 0). So "stops are helped by $8.6" is two opening-minute prints.
- The target mean is moved by one outlier: 77 filled $60 above its print at 09:30:23 ET (the first print of the session). Without 77 the target mean is +$23.75; the median of the nine is +$20.
- Only trade 72 supports a venue-versus-book gap. The book bid rose 11.85, 12.00, 12.00, 12.70 over four cycles; the venue declined limits of 11.70, 11.40, 11.40 and paid 11.60 at the 12.70 print (a $110 gap). One of nine.
- Entries show the same mismatch the other way: 83 filled at 7.85 against a printed bid of 7.90 and ask 8.20; 72 at 9.60 against bid 9.65; 73 at 8.20 against bid 8.35. A buy filled below the printed bid says the printed book was off, not that the venue was late.

## 5. Missed by C

1. **The regime in force.** The same-day rule applies from 19 Nov. Its 7 trades: cost $141.4, gross mid-to-mid +$43.5, net -$97.9. Zero cost would flip that day's net to +$43.5. C shows the cost and the net of the day but not the gross beside them. The all-21 averages are carried by 14 trades under other rules (overnight, R7-limited, delayed exits).
2. **Delayed first exit cycle on 12 Nov.** 78, 79 and 80 first got a fresh bid at 15:41 ET, hours after the +15% line was crossed (no fresh bid; fixed 17 Nov by the held read). Their mid-to-mid (+$402.5, +$260.0, +$362.5) and their exit cost ($55.0, $27.5, $30.0) are measured against the first fresh mid, not against any time a sale was possible. C notes the carried quote for 80 in section 8 only.
3. **The spread moves the trigger.** Stop and target are tested on the bid against the price paid at the ask. A wider spread makes a stop fire on a smaller mid move (87 at -17.2%, 75 at -19.1% on a mid basis). "Cost explains 11.6%" treats cost as separate from which lots were stopped.
4. **Stale mids inside the totals.** Entry mid of 84 (65 s) and 89 (129 s), exit mid of 86 (119 s) are stale or carried. C lists 86 in section 8 but does not show the sensitivity (cost share 41.9% against 36.2% without the three).
5. **The 8 cancelled entries on 19 Nov are 3 contracts' worth of evidence** (360P once, 355P once, 350P four times, 300P twice). C counts them as 8 observations.
6. **The ledger's own attribution agrees with C's structural number.** `trade_postmortem.spread_usd` over the 12 `complete` rows is -$285.0; C's structural figure for the same 12 rows is $282.5 (the only difference is trade 72: $22.5 against $20.0). `venue_fill_usd` over the 12 sums -$125.0, and trade 72 alone carries -$90.0 of it (the $1.10 gap). C does not cite these columns as a cross-check.
7. **Top-three line 3 omits "needs the operator's word"** (the F6 row has it).
8. **Spread-cap thresholds were not pre-stated.** C states caps 1, 2, 3 as set before the run. The spread rules ($0.20, $0.25, 2.5%, 3%, 4%, the tie-break with a 0.10 delta band) are not declared as set beforehand and look drawn from the observed spread distribution in 5.1. C draws no positive conclusion from them, so the harm is small.

## 6. Not verified by me

- Section 5.1 tables (84,948 rows, 12 sessions, unique quotes): not recomputed. The parquet holds snapshots for 8 of the 12 dates in full and thin samples for others.
- The "warm tier is a carried copy 84% of the time" figure: read in `docs/research/route-cpu-and-book-readers-2026-11-19.md` (84.6% on 19 Nov, warm tier, age p50 189 s). Not rerun.
- The 15:40 ET same-day price check in claim 5c uses every third snapshot row; it is approximate by about 10 to 20 cents.
- My picker rebuild matches 16 of 21 live picks (misses 76, 77, 79, 80, 88: no re-buy cool-off, no held set, no R9 age test). C's rebuild matches 19.
- What the venue does with a marketable sell is not known to me either. Section 4 reads fill prices only.

## 7. Counts

Claims checked: 24 (the rows of the table in section 1).

| Verdict | Count | Rows |
|---|---|---|
| CONFIRMED | 11 | 1a, 2a, 3a, 4a, 5a, 5b, 6a, 6d, 7, 8c, 9b |
| PARTLY | 11 | 1b, 2b, 3b, 4b, 5c, 6b, 6c, 8b, 8d, 9a, 9d |
| REFUTED | 1 | 9c (top fix 3 as stated) |
| Split in one row | 1 | 8a (CONFIRMED for the 4%, 3%, $0.20 and $0.25 rules; PARTLY for the 2.5% rule) |

11 + 11 + 1 + 1 = 24. Missed items: 8. Pairing errors: 0. Arithmetic errors: 0.
