# C. Costs and execution of the `long_term` trades (read-only study, 19 Nov 2026)

Question: how much of the losing `long_term` trades is cost and execution, and can a cost fix help?
Agent C of a read-only study. No code, setting or database was changed. Short plain sentences (ASD-STE100).

Labels: **Measured** = read from the ledger or the recorded book. **Inferred** = derived from measured numbers with a stated step. **Opinion** = my judgement.
Sample rule: 21 trades is under 30 independent observations, so every result here is **insufficient**. The 8 losing trades are under 10, so every loser number is **noisy**.

## 0. Answer in six lines

1. **Measured.** Cost explains **11.6%** of the losers' dollars on paper fills ($173.5 of -$1,491.0, 8 losing trades). It is **18.3%** if every fill had been at the printed far side ($272.5, the structural half-spread).
2. **Measured.** The other 88% is the premium move itself: the mid-to-mid move of the 8 losers is -$1,317.5. At zero cost, 7 of the 8 losers still lose $150 or more.
3. **Measured.** One loser is made by cost: trade 85 (+$10.0 at mid, -$20.1 after cost).
4. **Measured.** Over all 21 trades, cost is $550.8 against a mid-to-mid gain of $1,521.0 (36% of the gross move). Net is +$970.2.
5. **Measured.** The exit concession (3 or 6 ticks under the printed bid) cost **$0**. 20 of 21 sells filled above their limit (mean +$29.7). One filled at the limit.
6. **Opinion.** No cost or execution fix turns the losing side around. The largest cost-like item is the stop overshoot (-$278 below the -20% line, 18.6% of the loser dollars), and it is a latency and gap effect, not a spread effect.

## 1. Data and method

| Item | Source | Note |
|---|---|---|
| 21 round trips | `trade_postmortem` (strategy `long_term`, 4 Nov to 19 Nov), 21 rows | Same 21 as the EOD note. 3 rows have status `unavailable` (80, 86, 89); I do not use their attribution columns. |
| Fills, limits, fees | `fill`, `order_events` (one `filled` event per order; cancelled orders kept) | All fills are `venue=webull`, fee basis `venue_recorded`. |
| Entry decision book | `long_term_prediction` row of the entry cycle (bid, ask, mid) | Entry limit = printed ask in 21 of 21 filled orders. |
| Exit decision book | `position_price_snapshot` at the cycle of the first exit order | Bid and ask of the book at that cycle (5 to 14 s old, "webull_chain measured"). |
| Exit offer | `order_events.meta` (`printed_bid`, `concession_ticks`, `reason`) | Code: `exit_limit`, `exit_concession_ticks`, `MUST_FILL_REASONS` in `src/tbot/risk/exits.py`. |
| Option book | `~/.trading-bot/parquet/option_book`, 4 to 19 Nov, 12 sessions with rows | Unique quotes only (identical consecutive quotes dropped). 09:35 to 15:55 ET. |

Definitions (all in dollars per 1 contract):

- `entry cost` = (entry fill - decision mid) x 100.
- `exit cost` = (mid of the first exit cycle - exit fill) x 100. A retried exit is charged from the FIRST cycle, so drift during retries is inside it.
- `mid-to-mid` = (first-exit-cycle mid - decision mid) x 100. Identity checked on all 21 rows: mid-to-mid - entry cost - exit cost - fees = net (error 0.00).
- `structural` = half the printed spread at entry + half at the first exit cycle. It is what a fill at the printed far side costs.

Caveat (Measured fact about the venue): the paper venue is a Webull paper account. It fills a marketable limit at its own best price, not at the limit. So fills here are kinder than an exchange fill at the printed quote by $67 over 21 trips (structural $615.0 against realised $548.0 before fees). Plan real-money cost on the structural number.

## 2. Cost per trade

Times are Eastern. `kept` = same day or overnight (6 of the 21 were held overnight; the 18 Nov rule sells every lot the same day).

| id | entry ET | side | dte | entry mid | ask | fill | entry cost $ | exit reason | exit mid (1st cycle) | exit fill | exit cost $ | fees $ | cost $ | mid-to-mid $ | net $ | kept |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 69 | 11-04 11:59 | C 400 | 16 | 8.675 | 8.75 | 8.70 | +2.5 | target | 10.325 | 10.30 | +2.5 | 0.14 | +5.1 | +165.0 | +159.9 | same day |
| 70 | 11-04 12:50 | C 405 | 16 | 8.575 | 8.65 | 8.65 | +7.5 | stop | 6.800 | 6.80 | +0.0 | 0.13 | +7.6 | -177.5 | -185.1 | same day |
| 71 | 11-05 09:32 | P 357.5 | 15 | 9.125 | 9.25 | 9.25 | +12.5 | target | 10.775 | 10.50 | +27.5 | 0.14 | +40.1 | +165.0 | +124.9 | same day |
| 72 | 11-05 09:39 | P 350 | 15 | 9.725 | 9.80 | 9.60 | -12.5 | target | 11.975 | 11.60 | +37.5 | 0.14 | +25.1 | +225.0 | +199.9 | same day |
| 73 | 11-06 09:35 | C 367.5 | 14 | 8.475 | 8.60 | 8.20 | -27.5 | target | 10.300 | 9.85 | +45.0 | 0.14 | +17.6 | +182.5 | +164.9 | same day |
| 74 | 11-06 12:13 | C 380 | 21 | 9.100 | 9.20 | 9.20 | +10.0 | target | 12.050 | 11.45 | +60.0 | 0.14 | +70.1 | +295.0 | +224.9 | overnight |
| 75 | 11-09 09:48 | C 395 | 18 | 8.900 | 9.00 | 9.00 | +10.0 | stop | 7.200 | 7.05 | +15.0 | 0.13 | +25.1 | -170.0 | -195.1 | overnight |
| 76 | 11-09 09:48 | C 400 | 18 | 7.300 | 7.40 | 7.35 | +5.0 | stop | 5.800 | 5.70 | +10.0 | 0.13 | +15.1 | -150.0 | -165.1 | overnight |
| 77 | 11-10 10:22 | C 390 | 17 | 9.050 | 9.10 | 9.05 | +0.0 | target | 13.000 | 13.00 | +0.0 | 0.14 | +0.1 | +395.0 | +394.9 | overnight |
| 78 | 11-12 10:44 | C 405 | 15 | 7.175 | 7.30 | 7.30 | +12.5 | target | 11.200 | 10.65 | +55.0 | 0.14 | +67.6 | +402.5 | +334.9 | same day |
| 80 | 11-12 11:04 | C 410 | 15 | 5.575 | 5.65 | 5.65 | +7.5 | target | 9.200 | 8.90 | +30.0 | 0.13 | +37.6 | +362.5 | +324.9 | same day |
| 79 | 11-12 12:44 | C 415 | 15 | 4.925 | 5.00 | 5.00 | +7.5 | target | 7.525 | 7.25 | +27.5 | 0.13 | +35.1 | +260.0 | +224.9 | same day |
| 81 | 11-16 13:57 | P 360 | 18 | 9.725 | 9.90 | 9.90 | +17.5 | stop | 7.250 | 7.00 | +25.0 | 0.13 | +42.6 | -247.5 | -290.1 | overnight |
| 82 | 11-16 14:58 | P 350 | 18 | 7.450 | 7.55 | 7.55 | +10.0 | stop | 5.150 | 5.05 | +10.0 | 0.13 | +20.1 | -230.0 | -250.1 | overnight |
| 83 | 11-19 09:33 | C 410 | 15 | 8.050 | 8.20 | 7.85 | -20.0 | stop | 6.100 | 5.95 | +15.0 | 0.13 | -4.9 | -195.0 | -190.1 | same day |
| 84 | 11-19 09:56 | P 355 | 29 | 9.050 | 9.20 | 9.15 | +10.0 | manual | 10.325 | 10.15 | +17.5 | 0.14 | +27.6 | +127.5 | +99.9 | same day |
| 85 | 11-19 10:46 | P 350 | 29 | 9.325 | 9.45 | 9.45 | +12.5 | manual | 9.425 | 9.25 | +17.5 | 0.13 | +30.1 | +10.0 | -20.1 | same day |
| 86 | 11-19 11:23 | P 360 | 15 | 7.475 | 7.60 | 7.60 | +12.5 | manual | 8.925 | 9.05 | -12.5 | 0.13 | +0.1 | +145.0 | +144.9 | same day |
| 87 | 11-19 12:18 | P 340 | 29 | 9.150 | 9.30 | 9.30 | +15.0 | stop | 7.575 | 7.35 | +22.5 | 0.13 | +37.6 | -157.5 | -195.1 | same day |
| 88 | 11-19 13:02 | P 335 | 29 | 6.975 | 7.10 | 7.10 | +12.5 | session_end | 7.725 | 7.50 | +22.5 | 0.13 | +35.1 | +75.0 | +39.9 | same day |
| 89 | 11-19 14:40 | P 300 | 29 | 2.635 | 2.68 | 2.68 | +4.5 | session_end | 3.020 | 2.91 | +11.0 | 0.12 | +15.6 | +38.5 | +22.9 | same day |

Notes on the table (Measured):

- Entry fill is at or below the printed ask in 21 of 21 (14 at the ask, 7 below, 0 above; mean -$5.5). Entry cost vs mid: mean +$5.2 (half-spread mean $10.7).
- Exit cost vs the first-cycle mid: mean +$20.9 (half-spread mean $18.6). Seven target exits carry the extra: 71, 72, 73, 74, 78, 80 and 79 cost $27.5 to $60.0 each. Six of the seven were retried (79 filled at its first offer, at the limit).
- "manual" = `operator_manual` close (trades 84, 85, 86). There is no manual exit before 19 Nov. Trade 86 was priced from a book "quoted 119 s ago" (`book` field); it sold at $9.05 against a printed bid $8.65.
- Fees are $2.8 in total ($0.12 to $0.14 a round trip). Fees are not a lever.

### 2.1 Totals

| Group | n | net $ | mid-to-mid $ | entry cost | exit cost | fees | cost total | structural |
|---|---|---|---|---|---|---|---|---|
| All trades | 21 | +970.2 | +1,521.0 | 109.5 | 438.5 | 2.8 | **550.8** | 615.0 |
| Winners (net >= 0) | 13 | +2,461.2 | +2,838.5 | 52.0 | 323.5 | 1.8 | 377.3 | 342.5 |
| **Losers (net < 0)** | **8** | **-1,491.0** | **-1,317.5** | 57.5 | 115.0 | 1.0 | **173.5** | 272.5 |
| Same day (15) | 15 | +1,251.0 | +1,628.5 | 57.0 | 318.5 | 2.0 | 377.5 | 357.5 |
| Overnight (6) | 6 | -280.8 | -107.5 | 52.5 | 120.0 | 0.8 | 173.3 | 257.5 |
| Same-day losers | 4 | -590.5 | -520.0 | 15.0 | 55.0 | 0.5 | 70.5 | 110.0 |
| Overnight losers | 4 | -900.5 | -797.5 | 42.5 | 60.0 | 0.5 | 103.0 | 162.5 |
| Exit = target | 9 | +2,153.8 | +2,452.5 | 12.5 | 285.0 | 1.2 | 298.7 | 237.5 |
| Exit = stop | 7 | -1,470.9 | -1,327.5 | 45.0 | 97.5 | 0.9 | 143.4 | 242.5 |
| Exit = manual | 3 | +224.6 | +282.5 | 35.0 | 22.5 | 0.4 | 57.9 | 102.5 |
| Exit = session_end | 2 | +62.8 | +113.5 | 17.0 | 33.5 | 0.3 | 50.7 | 32.5 |

All rows are **insufficient** (n under 30). Rows with n under 10 are also **noisy**.

### 2.2 How much of each loser is cost (Measured, noisy)

| id | net $ | mid-to-mid $ | cost $ | cost / loss | structural / loss | what made the loss |
|---|---|---|---|---|---|---|
| 70 | -185.1 | -177.5 | 7.6 | 4.1% | 6.8% | the move |
| 75 | -195.1 | -170.0 | 25.1 | 12.9% | 15.4% | the move (overnight) |
| 76 | -165.1 | -150.0 | 15.1 | 9.2% | 12.1% | the move (overnight) |
| 81 | -290.1 | -247.5 | 42.6 | 14.7% | 23.3% | the move (overnight, opening spread $1.00) |
| 82 | -250.1 | -230.0 | 20.1 | 8.0% | 18.0% | the move (overnight) |
| 83 | -190.1 | -195.0 | -4.9 | -2.6% | 15.8% | the move (filled better than mid) |
| **85** | **-20.1** | **+10.0** | **30.1** | **150%** | 149% | **cost** (flat trade, closed by hand) |
| 87 | -195.1 | -157.5 | 37.6 | 19.3% | 19.2% | the move |
| Sum | -1,491.0 | -1,317.5 | 173.5 | **11.6%** | **18.3%** | |

Same-day losers only (the rule now in force): cost $70.5 of $590.5 = **11.9%**; structural 18.6%.

**Inferred:** removing every cost would raise net from +$970.2 to +$1,521.0 and would turn 1 of the 8 losers (85) into a winner. It would not turn any other loser positive.

### 2.3 Stop overshoot (Measured; not a spread cost, listed so it is not mistaken for one)

A stop fires at -20% of the paid price on a fresh printed bid. The fill is what the venue gives after the 60 s cycle. Loss beyond -20%:

| id | kept | paid | fill | move | beyond the -20% line $ |
|---|---|---|---|---|---|
| 70 | same day | 8.65 | 6.80 | -21.4% | 12 |
| 75 | overnight | 9.00 | 7.05 | -21.7% | 15 |
| 76 | overnight | 7.35 | 5.70 | -22.4% | 18 |
| 81 | overnight | 9.90 | 7.00 | -29.3% | 92 |
| 82 | overnight | 7.55 | 5.05 | -33.1% | 99 |
| 83 | same day | 7.85 | 5.95 | -24.2% | 33 |
| 87 | same day | 9.30 | 7.35 | -21.0% | 9 |
| Sum | | | | | **278** (overnight 224, same day 54) |

$278 is 18.6% of the loser dollars, more than the spread cost. $224 of it is four overnight gaps that the 18 Nov same-day rule removes. $54 is the intraday latency of three stops (owned by the between-cycle exit study, not by this one).

## 3. The exit concession

Rule (code, `exit_limit` and `exit_concession_ticks`): first offer = printed bid minus `exit_first_concession_ticks` (3) ticks; doubled (6) for `MUST_FILL_REASONS` (`STOP`, `TRAIL`, `SESSION_END`, `EXPIRY`, `UNPRICEABLE`, and `long_term_session_end`). `long_term_stop` is not in that set, so a `long_term` stop gets 3 ticks (not 6 as the boot log text suggests). A tick is $0.05 from $3.00 and $0.01 under it. The tick term is never under 85% of the printed bid. The code says a marketable sell fills at the best bid, not at the limit.

### 3.1 What the concession cost (Measured)

| Reason | n | first offer, ticks / $ | first offer filled | declined at first offer | fill vs first printed bid, mean $ (+ = fill below bid) | fills above the limit that filled | concession paid $ |
|---|---|---|---|---|---|---|---|
| target | 9 | 3 / $15 | 3 | **6** (71, 72, 73, 74, 78, 80) | **+14.4** | 8 of 9 (1 at limit: 79) | 0 |
| stop | 7 | 3 / $15 | 7 | 0 | -8.6 | 7 of 7 | 0 |
| manual | 3 | 3, 3, 5 / $15 to $25 | 3 | 0 | -13.3 | 3 of 3 | 0 |
| session_end | 2 | 6 / $30 and $6 | 2 | 0 | +9.0 | 2 of 2 | 0 |
| All | 21 | | 15 | 6 | +2.3 (sum +$48) | 20 of 21 | **0** |

"Concession paid" = the offered limit minus the fill, when the fill is below the limit. It is 0 on all 21. Mean fill minus filled limit is +$29.7.

### 3.2 Would a smaller first offer still have filled? (Inferred from the fill price)

Method. A marketable sell fills at the venue best bid at fill time (F). A limit L fills if L <= F. So the smallest concession that fills is max(0, printed bid - F), in ticks. This assumes the venue bid at the order time equals the bid at the fill time (the fill is 10 to 30 s after the order). It is a counterfactual.

| Case | n | Needed ticks | Smaller offer (0 to 2 ticks) fills? |
|---|---|---|---|
| First offer filled, F at or above the printed bid | 12 (69, 70, 75, 76, 77, 81, 82, 83, 84, 85, 86, 87) | 0 | Yes. A limit AT the bid fills as well. Saving $0: the price is the venue bid. |
| First offer filled, F below the printed bid | 3 (79, 88, 89) | 3 | **No.** 88 and 89 are the session-end flattens. A miss leaves the lot open at the bell. |
| First offer declined at 3 ticks | 6 (71, 72, 73, 74, 78, 80) | 71: 4. 73, 74, 78: 8. 72: more than 9 (see below). 80: more than 3 (see below). | No (a smaller offer is declined too). |

- **Measured.** 6 of 21 first offers were declined (all 6 are target exits). 4 of those 6 (71, 73, 74, 78) were retried inside the same cycle with a deeper offer (10 to 12 ticks under the re-read bid, because of the 5% ladder) and filled seconds later. 72 took 3 cycles, and its deep in-cycle retry was declined too. 80 took 18 minutes.
- **Inferred.** A 0 to 2 tick concession would have been declined on 9 of 21 first offers (6 + 3), and on 2 session-end flattens. It would have saved $0.
- **Inferred.** A first offer of 6 ticks on targets would have filled 1 of the 6 declines at once (71, needs 4). A first offer of 8 ticks would have filled 4 of 6 (71, 73, 74, 78). The price would still be the venue bid, so the dollar gain is not shown. For 73, 74 and 78 the printed bid was $0.40 above what the venue paid.
- **Measured.** Trade 80 is not a clean test: its 3-tick offer (8.90) was declined at 20:41 and a 3-tick offer (8.80) filled at 8.90 eighteen minutes later, and the rows between were carried copies of the 20:41 quote.
- **Measured.** The cost of an exit is the gap between the book's printed bid and the venue's bid, not the concession. By reason: targets fill $14.4 below the printed bid on average (book ahead of venue on a rising premium), stops fill $8.6 above it (book ahead on a falling premium). **Inferred:** the venue price lags the book. Stops are helped and targets are hurt. On a real exchange expect the stop side to be worse than in paper.
- **Cannot know.** The bid path after a filled order: the lot is closed and `position_price_snapshot` stops. For trade 72 the book bid rose 11.85, 12.00, 12.70 over three cycles while the venue declined limits of 11.70, 11.40 and 11.40 and then paid 11.60. The venue never showed a bid at the book level. For trade 80 the book row was a carried copy for 18 minutes (quote age 11 to 1,020 s after 20:41), so there is no real bid path.

## 4. Entries per day and caps

### 4.1 Entries and their spread

Order counts (Measured, from `order_events`): 35 `long_term` entry orders, 21 filled, 14 cancelled (the entry limit is the printed ask; it rests until the cycle ends).

| Entry tier | orders | filled | fill rate |
|---|---|---|---|
| dte 22 or more | 13 | 5 | **38%** |
| dte 21 or less | 22 | 16 | 73% |

All 8 cancelled entries on 19 Nov were dte 29 contracts (warm tier). **Inferred** cause: the warm tier is a carried copy about 84% of the time (route-cpu note, section 2.1), so the printed ask is stale and the order is not marketable. Of the 14 cancelled orders, 10 were followed by a fill on the same contract and 4 never filled (352.5P and 355P on 5 Nov, 370C on 6 Nov, 360P on 19 Nov).

Cost of waiting (Measured): refill limit minus first cancelled limit on the six contracts that did refill: +$5, +$20, +$0, +$35, +$8 (395C, 405C, 355P, 350P, 300P) and **-$160** (410C on 12 Nov: re-bought 69 minutes later, $1.60 cheaper). Net -$92. A non-fill is not shown to cost money here.

19 Nov, seven entries (Measured):

| # | entry ET | contract | dte | quote age s | spread $ (% of mid) | entry vs mid $ | exit | round-trip cost $ | net $ |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 09:33 | C 410 04 Dec | 15 | 8 | 0.30 (3.7%) | -20.0 | stop | -4.9 | -190.1 |
| 2 | 09:56 | P 355 18 Dec | 29 | **65** | 0.30 (3.3%) | +10.0 | manual | +27.6 | +99.9 |
| 3 | 10:46 | P 350 18 Dec | 29 | 12 | 0.25 (2.7%) | +12.5 | manual | +30.1 | -20.1 |
| 4 | 11:23 | P 360 04 Dec | 15 | 9 | 0.25 (3.3%) | +12.5 | manual | +0.1 | +144.9 |
| 5 | 12:18 | P 340 18 Dec | 29 | 13 | 0.30 (3.3%) | +15.0 | stop | +37.6 | -195.1 |
| 6 | 13:02 | P 335 18 Dec | 29 | 10 | 0.25 (3.6%) | +12.5 | session_end | +35.1 | +39.9 |
| 7 | 14:40 | P 300 18 Dec | 29 | **129** | 0.09 (3.4%) | +4.5 | session_end | +15.6 | +22.9 |

The day cost $141.4 for 7 trips ($20.2 each) and netted -$97.9. Entries 2 and 7 were priced from rows 65 s and 129 s old (the repricer allowance is sized for the book age of about 10 s; route-cpu note, case 3).

### 4.2 Pre-stated caps: first k entries per Eastern day (in-sample)

Caps stated before the run: 1, 2, 3. I did not tune them. A cap also removes winners, and it is chosen on the same 21 trades it is tested on.

| Cap | kept n | kept net $ | net change vs +970.2 | cost kept $ | cost saved $ | removed n | removed losers $ | removed winners $ |
|---|---|---|---|---|---|---|---|---|
| 1 a day | 8 | +503.9 | **-466.3** | 193.6 | 357.2 | 13 | -815.6 (5) | +1,281.9 (8) |
| 2 a day | 15 | +753.0 | **-217.2** | 397.0 | 153.8 | 6 | -215.3 (2) | +432.5 (4) |
| 3 a day | 17 | +957.7 | -12.5 | 462.3 | 88.5 | 4 | -195.1 (1) | +207.6 (3) |

Entries per day: 2, 2, 2, 2, 1, 3, 2 and 7 (the 19 Nov day). Mean net by entry number of the day: 1st +$63.0 (n=8), 2nd +$35.6 (7), 3rd +$102.4 (2), 4th to 7th: +144.9, -195.1, +39.9, +22.9 (one each). All noisy.

**Opinion.** A cap is a risk choice, not a cost fix. The cost saved is smaller than the profit removed at caps 1 and 2. At cap 3 the effect is nil (-$12.5). On 19 Nov six of seven entries were puts bought as TSLA fell, so a cap would be a correlation limit, and that belongs to the signal study.

## 5. Contract choice against cost

### 5.1 Spread on the recorded book

Pick window = what `pick_contract` sees: dte 14 to 90, |delta| 0.08 to 0.65, ask <= $10 (cost cap $1,000), 4 to 19 Nov, unique quotes (84,948 rows, 505 contracts, 12 sessions). Rows are not independent. **Measured.**

| dte | rows | median spread $ | median spread % of mid | p90 spread % | share <= 5% | share <= 3% |
|---|---|---|---|---|---|---|
| 14 to 21 | 68,518 | 0.21 | 4.9% | 27.3% | 52% | 22% |
| 22 to 30 | 6,573 | 0.25 | 5.7% | 13.0% | 40% | 9% |
| 31 to 45 | 7,029 | 0.40 | 8.5% | 24.9% | 29% | 12% |
| 46 to 60 | 2,090 | 0.55 | 9.8% | 28.6% | 11% | 2% |
| 61 to 90 | 738 | 0.30 | 5.8% | 10.0% | 37% | 8% |

| abs(delta) | rows | median spread $ | median spread % | share <= 5% | share <= 3% |
|---|---|---|---|---|---|
| 0.08 to 0.2 | 44,997 | 0.20 | 6.5% | 37% | 11% |
| 0.2 to 0.3 | 25,821 | 0.25 | 4.6% | 55% | 24% |
| 0.3 to 0.4 | 13,628 | 0.30 | 3.4% | 70% | 41% |
| 0.4 to 0.5 | 502 | 0.25 | 2.8% | 69% | 52% |

| ask (premium) | rows | median spread $ | median spread % | share <= 5% | share <= 3% |
|---|---|---|---|---|---|
| under $3 | 20,442 | 0.13 | 6.3% | 38% | 14% |
| $3 to $5 | 23,810 | 0.25 | 6.1% | 39% | 7% |
| $5 to $7 | 18,493 | 0.25 | 4.7% | 54% | 23% |
| $7 to $10 | 22,203 | 0.30 | 3.8% | 61% | 37% |

Spread by time of day, dte 14 to 30, |delta| 0.25 to 0.45 (Measured): median spread $0.35 at 09:35 to 10:30 (p90 $2.05 to $2.55), $0.30 at 10:30 to 12:00, $0.25 after 12:00 (p90 $1.05 to $1.15). The 21 picks do not show the opening spread because the 5% cap already filters it: the structural round trip of entries made before 10:00 ET was $24.3, midday $31.2. **Not proposed:** "time of day alone" is a dead family in the ledger.

**Measured:** the 21 picks paid a mean spread $0.21 (about 2.7% of mid), under the window median (4.9% at dte 14 to 21). The existing `max_spread_fraction` 0.05 and delta ranking already choose tight contracts. The picker ranks by distance to 28 dte, then |delta| near 0.35, and never by spread.

### 5.2 Would a spread cap have changed the picks? (Inferred, in-sample)

Method: for each of the 21 entries I found the recorded book snapshot that holds the picked quote (bid and ask equal) and rebuilt the survivor list with the picker rules (right, dte 14 to 90, delta, `max_spread_fraction` 0.05, open interest >= 200, cost cap, not held). My rebuild picks the same contract as the live bot in **19 of 21** cases (the misses are 77 and 88; I did not model the re-buy cool-off). Saving = spread saved at entry x 100 x 1.37, where 1.37 = 0.5 + 0.5 x 1.74 and 1.74 is the measured ratio of exit to entry half-spread. That factor is an assumption.

| Rule (spread = ask - bid) | picks changed (real) | entries refused (no survivor) | est. spread saving on changed picks | net of the refused trades | comment |
|---|---|---|---|---|---|
| cap 4% of mid | 0 | 0 | $0 | $0 | the live picks are all at or under 3.7% |
| cap 3% of mid | 4 (78, 79, 81, 84) | 5 (83, 86, 87, 88, 89) | +$55 | -$177.6 (2 losers, 3 winners) | removes 5 of 21 trades |
| cap 2.5% of mid | 4 | 11 | +$41 | -$513.4 (6 losers, 5 winners) | removes half the trades |
| spread <= $0.20 | 6 | 4 (83, 85, 86, 88) | +$85 | -$25.5 | favours cheap contracts |
| spread <= $0.25 | 4 (81, 83, 84, 87) | 0 | +$71 | $0 | |
| tie-break: lowest spread % inside the same expiry, |delta - 0.35| <= 0.10 | 5 (70, 71, 78, 80, 83) | 0 | **+$29** | $0 | about $1.4 a trade, 5% of cost |

- **Measured:** spread % at entry does not separate losers from winners: losers mean 2.8%, winners mean 2.7%. The "net of the refused trades" column is selection on 4 to 11 trades and is noise. Do not read +$232 (cap 3%) as a signal.
- **Inferred:** a changed pick also changes premium and delta (for example 70 goes from $8.65 to $7.05; 84 under the "any delta" tie-break goes to a delta 0.09 contract). The dollar P&L profile changes. The saving counts only the spread.
- **Cannot know:** the outcome of any alternative contract.

## 6. Fixes

All dollars are in-sample on the 21 trades. None is a finding.

| # | Fix | $ on the 21 trades | Risk | Paper or shadow | Forward test |
|---|---|---|---|---|---|
| F1 | **Keep the exit concession as it is** (3 ticks, 6 on must-fill) | 0 | none | no change | Log `fill - printed bid` per exit by reason. Revisit only if a real-money venue shows fills at the limit. |
| F2 | Cut the first concession to 0 to 2 ticks | $0 saved (price = venue bid) | 3 more first offers decline (9 of 21 instead of 6); 2 are session-end flattens, so a lot can stay open at the 16:00 bell | do not build | none |
| F3 | First offer of 6 to 8 ticks on target exits | $0 shown; 6 ticks fills 1 of the 6 declines at once (71), 8 ticks fills 4 of 6 (71, 73, 74, 78) | price effect has no sign; a deeper offer on a falling book sells lower | shadow note only | Count declines on targets over the next 30 target exits. |
| F4 | Tie-break on spread % inside the same expiry and delta band | about +$29 (5 picks) | changes delta and premium; tiny effect | shadow arm if wanted (`long_term@spread_tiebreak` in the nightly loop) | 30 independent entries, paired cost against the live pick. **Opinion:** not worth the code. |
| F5 | Tighten `max_spread_fraction` 5% to 3% for `long_term` | +$55 spread on 4 picks, and 5 entries refused | spread % has no link to the outcome; removes winners | shadow only | Only with a pre-registered rule and 30 trades. **Opinion:** no. |
| F6 | Pass the contract's own quote age to the repricer (R-B12b-4) for dte >= 22 picks | $0 shown (waiting netted -$92) | money-path change: needs a design, a verifier and the operator's word | paper change after review | Fill rate by tier (now 38% against 73%), quote age at decision, entry limit against the next fresh ask. **Opinion:** a data-honesty fix, not a profit fix. |
| F7 | Cap entries per day at 1, 2 or 3 | -$466 / -$217 / -$12.5 (cost saved $357 / $154 / $89) | removes winners | shadow rule in the nightly loop | Replay on each new session; judge only paired on the lots the cap changes. |
| F8 | Plan real-money cost on the structural figure | n/a | paper flatters by about $3.2 a trip | planning number | Compare the first real fills with the printed far side. |
| F9 | (not a cost fix) stop overshoot -$278 below the -20% line | n/a | $224 is the overnight gap the same-day rule already removed; $54 is intraday latency | other study | Between-cycle exit study. |

## 7. Top three (one line each)

1. Leave the exit concession alone: it cost $0 on 21 exits, and a smaller one would decline 3 more first offers, 2 of them at the session-end flatten.
2. Treat cost as 12% of the loser dollars (18% structural), not as the cause: do not build a spread cap (it moves $29 to $55 on 21 trades, and spread % does not separate losers from winners).
3. Fix the stale warm-tier entry price (R-B12b-4): dte 22 or more entry orders fill 38% of the time against 73% for dte 21 or less. It buys honesty and fewer wasted cycles, not dollars.

## 8. Not verified

- The decision mid of an exit is the book at the first exit cycle (5 to 14 s old), not the venue's mid. A carried (stale) row would bias the exit cost. Trade 80 had a carried quote for about 22 to 32 minutes before 20:41 UTC; trade 86 was priced from a book 119 s old.
- All fills come from a Webull paper venue. I did not verify how that venue prices a marketable order. The finding "the concession is free" rests on the recorded fill prices (20 of 21 above the limit), not on the venue's rules.
- The "smaller offer would still fill" test assumes the venue best bid at the order time equals the bid at the fill time. Fills are 10 to 30 s after the order. It is a counterfactual and I cannot test it. After a filled order the lot is closed and the book has no bid path; I did not read `held_watch/` or `post_exit_price_trace`.
- Entry decision mid comes from the `long_term_prediction` rank-1 row. Quote age at entry exists only from 10 Nov (`long_term_decision_features`); for earlier entries the age is unknown, not zero.
- The candidate rebuild (section 5.2) uses the recorded band (not the full chain), approximates held and cool-off sets, and applies no R9 age test on snapshots before 18 Nov (no `quote_age_s` column there). 19 of 21 live picks reproduced.
- The 1.37 factor (exit spread about 1.74 times the entry spread) is measured on these 21 trades and assumed to hold for the alternative picks.
- The book spread tables use unique consecutive quotes, 12 sessions, mixed hot and warm tiers. A warm-tier spread can be a carried copy.
- n = 21 trades, 8 losers, 6 overnight. 15 of the 21 closed the same day, but only the 7 trades of 19 Nov ran under the same-day rule. Everything is **insufficient**.
- I did not call the API (no POST, no GET needed). I did not read `.env`, make a broker call or run pytest.

## 9. Reproduce (read-only)

SQLite (`mode=ro`, `query_only=ON`): `trade_postmortem`, `fill`, `order_events` (`payload_json.meta`), `position_price_snapshot`, `long_term_prediction`, `long_term_decision_features`. Parquet: `~/.trading-bot/parquet/option_book/date=*`. Scratch scripts and intermediate files are under the session scratchpad (`trips.py`, `seq.py`, `cost.py`, `caps.py`, `tie.py`, `book.py`, `cands.py`), not in the repository.
