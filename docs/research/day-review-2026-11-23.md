# Day review, Mon 23 Nov 2026: paper and shadow trades, gaps, causes, enhancements

Report only. No code, setting or rule was changed. Every enhancement below waits for the operator's word.

## Live status (updated by hand as each part lands; times read from the clock)

| Part | What | Status | Updated (ET) |
|---|---|---|---|
| 0 | Frozen data copy (ledger backup 16:39:53 ET, integrity ok, schema 24); end-of-day review run to scratch | done | 16:43 |
| A | Paper `long_term`: every lot, against the last 10 sessions | done | 17:08 |
| B | Shadow: `opening_drive`, `macd_rsi`, `signal_desk`, gate-first, big moves | done (digest landed; arms code order re-checked at src/tbot/app.py:8038-8131) | 17:01 |
| C | Data and system: Webull, held and entry reads, cycles, sidecar, archive, board | done (digest landed; archive count re-checked: 225 versions of lessons.json today, 40 MB) | 16:59 |
| D | Earlier mistakes: did today repeat any; what is already tested or dead | done (digest landed; claims to be re-checked in the synthesis) | 16:56 |
| S | Synthesis below, then the summary in chat | done | 17:08 |

## The operator's words (Mon 23 Nov 2026, Eastern time, from the session)

16:39:02 ET: "Okay, now mark it closed, right? Can you do a detailed research on today's trades from paper trading and shadow trading, and can you try finding gaps? Why does this happen? And the ways we can enhance it. So make sure that previously whatever mistakes we made, we shouldn't be making that today."

**Readings, said plainly.** (1) "mark it closed" is read as "the market is closed" (speech to text); it closed at 16:00 and the book was flat. (2) "the ways we can enhance it" is read as candidates for his decision, not changes: his 14:16:42 ET words ("Don't start implementing right away") and his rule of 22 Nov 23:40:52 ET (list first, nothing live before his yes) still stand. (3) "we shouldn't be making that today" is read as: check every earlier mistake against today, and check every candidate against what was already tested or ruled out.

Labels: M measured, I inferred, O opinion. Under 30 independent observations a figure is "insufficient", under 10 "noisy". One day is never a finding. Paper dollars are after fees. What-if dollars are modelled and before fees. Every time is Eastern. Sources: the four digests in the scratch folder `research-day-1123/digests/` (A paper, B shadow, C data, D history), the end-of-day review of 16:40 ET, and my own checks (marked "checked by me").

## 1. Short answer

| # | Finding | Label |
|---|---|---|
| 1 | Paper lost **-$530.53** after fees on 4 lots (3 independent windows, -$355.40). Three calls sold at the -20% stop. The fourth sold at the 15:40 same-day sale for +$9.86. | M |
| 2 | The loss came from the premium, not from the direction. At 15:40 TSLA (388.42) was within $0.63 of the entry price of lots 1 to 3. Held to 15:40 with no stop, those three still lose about $440 at the bid (-$160, -$140, -$140). | M |
| 3 | Loss split: stock move -31%, implied volatility (IV) -32%, spread -27%, other -10%. At-the-money IV fell from 0.554 (09:30) to 0.513 (15:30). | M |
| 4 | The direction rule read "up" on 230 of 230 cycles. It reads only the move from today's open. Today opened **+8.39%** above Friday's close, the largest gap in the record. The calls were bought 3% to 4% above the open. | M |
| 5 | Lots 2 and 3 were one signal, bought 7 minutes apart, 12 minutes after lot 1 had stopped. Together they lost -$325. | M |
| 6 | The stops sold on the bid. The mid was still above -20% at all three stops (-18.8%, -16.6%, -17.8%). Fills sat close to the line ($26 of slippage in total). | M |
| 7 | The fixes of 18 to 23 Nov worked. No lot was held overnight. No stop was blind. All 4 entry orders filled. The 15:40 sale sold. Held lots were priced through the Webull outage. | M |
| 8 | **New root cause, checked by me: this Mac's clock is 7.9 s fast** (sntp against time.apple.com, 17:05 ET). It explains three gaps: fills stamped 5.4 to 7.1 s before their own send time (8 of 8), every quote age at least 7.6 s, and 3 of 4 post-mortems "unavailable". | M offset, I link |
| 9 | Shadow: no strategy made money on its what-if trades. The drive had 6 windows, 1 win, -$80. The desk had 5 windows, 1 win, -$62. `macd_rsi` could price nothing. Two shadow records are broken: the drive's arms and `macd_rsi`'s budget. | M |
| 10 | Webull had its worst day since R4. 24% of option requests timed out in session (0% before the open). 27% of reads were refused. There was no option book for 34 minutes after one 401 and three 500s. No decision used a stale price. | M |

## 2. What happened today

### 2.1 Paper `long_term` (Webull paper venue)

| Lot | Contract | Bought | Sold | Rule | Net | Best bid while held | Mid at the stop |
|---|---|---|---|---|---|---|---|
| 1 | 18 Dec 420C | 09:38, $9.85 | 09:52, $7.70 | stop | -$215.13 | $9.15 (-7.1%) | -18.8% |
| 2 | 11 Dec 420C | 10:04, $7.25 | 12:49, $5.75 | stop | -$150.13 | $8.00 (+10.3%) | -16.6% |
| 3 | 11 Dec 415C | 10:11, $8.60 | 13:36, $6.85 | stop | -$175.13 | $9.60 (+11.6%) | -17.8% |
| 4 | 18 Dec 415C | 13:38, $9.65 | 15:40, $9.75 | same-day sale | +$9.86 | $10.00 (+3.6%) | - |

- 230 cycles priced a pick. The rules allowed 4 and refused 226 (R14 and R15 on 200, R21 on 83, R6 on 65, R9 on 38). After 10:11 the $2,000 float stopped more lots. R20 and R22 never bound (M).
- The refused picks, as what-if trades: 6 independent windows, 2 wins, -$135 before fees (M, insufficient).
- Loss split by lot (M, rebuilt to the cent):

| USD | Lot 1 | Lot 2 | Lot 3 | Lot 4 | Total | Share |
|---|---|---|---|---|---|---|
| Stock move | -96.2 | -61.8 | -48.6 | +39.6 | -167.0 | 31% |
| Implied volatility | -30.9 | -51.6 | -87.4 | +1.8 | -168.1 | 32% |
| Half spread, entry and exit | -47.5 | -40.0 | -25.0 | -30.0 | -142.5 | 27% |
| Decay, other, fees | -40.5 | +3.3 | -14.1 | -1.6 | -52.9 | 10% |
| **Net** | **-215.13** | **-150.13** | **-175.13** | **+9.86** | **-530.53** | |

### 2.2 Shadow strategies (no orders; what-if, before fees)

| Strategy | What it did | Label |
|---|---|---|
| `opening_drive` | 150 rows = 6 windows, 1 win, -$80. Its confidence gate (0.186 against 0.33) refused every fire. 39 of its 45 row-wins are holds cut short by the 15:40 sale. Last 10 sessions: 36 windows, 12 wins, -$73. | M |
| `opening_drive` (no row) | 85 of 235 fires left no row ("no contract selected"). On the stored book, 63 of the 85 had no call inside the cost gate's spread line. | M count, I cause |
| `macd_rsi` | 2 put signals (10:00, 10:10). No contract: its budget ($713.95, 0.4 of equity) is under the cheapest liquid put ($880). 22 of its 25 signals ever left no priced row. | M |
| `signal_desk` | 48 rows = 5 windows, 1 win, -$62 (or -$77 with the other row order). 54 attempts lost their row to a drive row on the same contract. | M |
| Gate-first record | 230 rows. An alternative contract passed every rule in 84 of 226 refused cycles, all after 12:00. No reader reads the table. | M |
| Big-move record | Recorded the 09:35 burst (+2.27% in 5 minutes, 7.2 sigma). Did not record the +8.39% gap: it has no gap trigger, and the pre-market recorder is off. | M |
| Daily review view | No shadow setting has room and a recorded near-miss. Every adjustable setting sits at its loosest grid end. His 44.3 is protected. | M |

### 2.3 Data and system

| Item | Today | Label |
|---|---|---|
| Option-price book | 388 cycles: 262 accepted (67%), 96 refused for coverage, 30 paused. 24.3% of 8,470 requests timed out in session; 0% before the open. | M |
| 401 and 500 | 10:32:59: one 401 on a 2-symbol held read opened the shared 900 s pause. 10:48:11: three 500s opened another. No book 10:32 to 11:06. The same key answered at 10:38. | M |
| Held lots | Priced in 110 of 121 cycles. The 11 blind cycles all fall in 10:33 to 10:47. No stop or target fell due in them. 0 HTTP 429. | M |
| Entry reads | 5 of 5 usable; 4 of 4 orders filled; 0 cancels, 0 re-sends. | M |
| Cycles | No late cycle (every start 60 or 61 s apart). Capability L3 all day, because `globe_newswire` answers 403 (no L4 since 10 Nov). | M |
| Sidecar | Running. Today's daily LLM review: ok at $0.011, but 18 of its 33 paid replies were empty. | M |
| Learning archive | 486 of 486 versions pass their checksum. But `lessons.json` wrote **225 versions today (40 MB)**, against the 9 to 28 a day the design expected (count checked by me). | M |
| Mirror | 0 rows behind. | M |
| Board | 9 red rows at 16:37: 5 real (Webull data), 4 stale date pins. The off-hours pass crashed 9 times since 21 Nov 23:34, because it names a deleted test folder. | M |

## 3. Why it happened (ranked)

1. **Premium bought at a high price on a gap day.** IV was near the day's high at the three morning buys, then fell. With the stock flat, the calls still lost 14% to 19% (M).
2. **Spread.** Half spreads cost $142 of the $531 (27%). The exit spread was 1.7 times the entry spread, as on every earlier day (M).
3. **The direction rule only reads the move from the open.** On a +8.4% gap day it read "up" all day. The run was mostly done before the first buy. The stock then moved sideways (M).
4. **The stop acts on the bid at -20%.** It fired with TSLA only 0.5% to 0.8% below the entry price. Spread and IV did the rest. This is the rule as built, not a fault (M).
5. **Stacking one signal.** Lots 2 and 3 were the same reading (M).
6. **The venue.** It did no money harm today (I). It cost the record 37% of the session minutes (M).

## 4. Gaps found

| # | Gap | Kind | Evidence | Effect |
|---|---|---|---|---|
| G1 | This Mac's clock is 7.9 s fast | system | `sntp time.apple.com` 17:05 ET: offset -7.918 s. `fill.filled_at` is 5.4 to 7.1 s before `timing.sent_at` on 8 of 8 fills (checked by me); `sent_at` is stamped just before the place call (`broker/webull.py:2880`). | Every quote looks about 8 s older than it is. So the 30 s fresh-bid rule acts like about 22 s, and R9 is stricter than set (the safe direction). The post-mortem cost split is lost. |
| G2 | One 401 on a 2-symbol held read shut the whole chain scan for 900 s | data path | log 10:32:59; the key answered at 10:32:16 and 10:38:14 | 34 minutes with no book. This is the rule as built: CLAUDE.md sends a 401 to the shared reader. |
| G3 | The 401 text says "until the API key is fixed" | report | `webull_quotes.py:3516-3519` | It sends the operator to the wrong fix. |
| G4 | The 3-in-a-row timeout breaker trips in 28% of reads | data path | 84 of 96 refusals had a trip; 38 of 96 refused reads were 80% to 89% covered | Most of the lost books come from the breaker, not from the coverage itself. |
| G5 | Warm-priority rows stay old | data | median p90 age 318 s against R9's 300 s; 31% of reads asked no priority symbol | `long_term` picks carried quotes over 300 s old in 20% of cycles. |
| G6 | A mark falls back to a 656 to 1,079 s old chain row after a failed read | record, risk input | lot 2 marks 7.95, 7.15, 7.55, 7.15, 7.85, 7.15 (10:39 to 10:45) | Equity read about $125 low in those cycles. Equity feeds R14 and R15. |
| G7 | The post-mortem is "unavailable" for 3 of 4 lots | record | the cause is G1; reproduced exactly; with the host send time all 4 are complete | No cost split for the losing lots. It happened on 19 Nov (2 of 7) and 20 Nov (1 of 8) too. |
| G8 | Give-back and trend shadows keep one lot each; the trend shadow fired on a stale mark | record | lot 2's record stops at 10:11 (peak 7.00; real peak 8.00); lot 3 "fired" at 10:35 on a 356 s old mark | The exit evidence for lot 2 is wrong. Known since 21 Nov. |
| G9 | The drive's contract arms record nothing while the drive is refused | record | `app.py:8038` returns before `_stage_arms` at `app.py:8131` (checked by me); 0 arm rows since 29 Oct | The arms built for the drive give no evidence. |
| G10 | `macd_rsi`'s budget is under every liquid put | shadow record | $713.95 against $880; 22 of 25 signals ever unpriced | The strategy cannot be judged. |
| G11 | 85 of 235 drive fires leave no row and name no stage | record | log "no contract selected" | A missing row cannot be told from a market with no contract. |
| G12 | Nothing reads the gate-first table or the desk's `signal_reading` stream | record | 230 gate-first rows today; 212 desk windows graded on the stock | Built, recorded, never read. |
| G13 | No gap trigger in the big-move record; the pre-market recorder is off | record | the +8.39% gap is not in `big_move_record` | Today's main market fact is not in any table. |
| G14 | 55% of the daily LLM review's paid replies are empty | sidecar | 18 of 33 at 586 to 700 tokens against a 700 cap | The review pays for empty answers. |
| G15 | The sidecar's clock gate closes on a "76 s skew" | sidecar | warning on 5 days; the time is likely measured after the body is read (`egress.py:324`) | Not the same as G1 (8 s). |
| G16 | `lessons.json` makes 225 archive versions a day | record | 40 MB today; the 1 GB cap covers only the lab-journal copies | At this rate the archive grows about 0.5 GB every 14 days. Free disk is 74 GB, so it is not urgent. |
| G17 | `globe_newswire` 403 keeps capability at L3; `pyth` dead since 28 Sep | data | 131 refused pyth requests a day; spot has one source | No L4 since 10 Nov. |
| G18 | The board shows 4 stale-pin reds, and its off-hours pass crashes | tooling | `features.json` F9 names the deleted `suite-ced29139`; the exception is uncaught at `validate_features.py:118-119` | False reds; test groups T1 to T7 have not run since 21 Nov. |
| G19 | The review's "cancels by quote age" table reads the fresh read's age | report | every entry now reads "under 30 s" | That table can no longer show old-quote cancels. |
| G20 | A WARNING says "the bot was not running" at 10:35 to 10:39 | report | log "signal grading" lines | It ran; it had no book. |
| G21 | Process: the plan's step table stopped moving 06:40 to 14:18; three different figures for the 10% stop in my write-ups; the 14:35 report gave a day total before the close | process | plan row 211; section 7 below | Numbers he reads can disagree. |

## 5. Earlier mistakes: did today repeat them?

| Earlier mistake | First seen | Today |
|---|---|---|
| Held overnight into a gap | 9-10 Nov, 16-18 Nov | **No.** All 4 lots closed the same day. |
| Blind stop (no fresh bid when the stop was due) | 17 Nov | **No.** 4.4% of lot-cycles had no fresh bid; all inside the outage; no exit fell due. |
| Stop sold far below the line | 17-19 Nov (-24% to -33%) | **No.** -21.8%, -20.7%, -20.3%. |
| Entry orders cancelled on a stale ask | 19-20 Nov (24 of 34) | **No.** 4 of 4 filled. |
| Hand Sells cut winners | 19-20 Nov | **No.** No hand Sell today. |
| Bought into the opening run | 9 Nov, 19 Nov | **Yes.** Lot 1 at 09:38, right after "+3.17% in 10 min". 9 Nov is the closest earlier day (two calls at 09:48, both stopped). |
| Stacked lots from one signal | 20 Nov | **Yes.** Lot 3, 7 minutes after lot 2. |
| IV fell after a long-premium entry | 1, 13, 16 Oct | **Yes.** -$168 (32%). |
| Direction no better than a coin | 19 and 22 Nov | **Yes.** "Up" on every cycle; the stock went sideways. |
| Board false reds from date pins | 18, 20 Nov | **Yes.** 10:17 (fixed for 2 rows); 4 rows still pinned. |
| Plan table left stale | 19 Nov | **Yes.** 06:40 to 14:18. |
| A record that keeps one lot only | 21 Nov | **Yes.** Lot 2's give-back record. |
| Post-mortem without a cost split | 19-20 Nov | **Yes.** 3 of 4 lots; the cause is now found (G1). |
| His words paraphrased in quotes | 13 Oct, 21 Nov | **No.** All quotes found in the transcript. |
| A live change or build in session | earlier waves | **No.** No commit after 06:39 ET; no setting changed. |

## 6. Enhancements (candidates for his decision; nothing is built)

### 6.1 Fix the records and reports (no effect on orders)

Each goes through the full pipeline (research brief, tests, review, verifier) and his yes before it goes live.

| # | Candidate | Fixes |
|---|---|---|
| R1 | **Fix the Mac's clock** (System Settings > General > Date & Time > set automatically). This is his action: I may not change system settings. Then check quote ages and fill stamps for one session. | G1, G7 |
| R2 | Post-mortem: accept the host send time, or a measured clock offset, as the fill instant. My offline check gives 4 of 4 complete today. | G7 |
| R3 | The 401 text names the status and the last good answer time, and does not say "fix the key". | G3 |
| R4 | Stage the drive's arms before the confidence-gate return. | G9 |
| R5 | One give-back and one trend record per lot; no shadow firing on a mark older than 30 s. | G8 |
| R6 | Record the gap, the prior close, the minutes since the open and the point-in-time IV rank with each `long_term` pick. Add a gap trigger to the big-move record. | G13, section 3 |
| R7 | Give the review a reader for the gate-first table and the desk's stock-graded readings. Print desk plain and mirror rows apart. Print drive rows cut by 15:40 apart. | G12 |
| R8 | Log the stage that emptied the drive's contract list. | G11 |
| R9 | Archive `lessons.json` only on a real change, plus one version an hour. | G16 |
| R10 | Sidecar: raise the paid review's token cap and log `finish_reason`; time the skew from the request start. | G14, G15 |
| R11 | Board: fix F9's path and catch the error; re-point or retire the four date pins. These are tools outside the bot. | G18 |
| R12 | The review's quote-age table reads `entry_read.book_quote_age_s`; the "bot was not running" WARNING says "no book". | G19, G20 |

### 6.2 Data-path changes (they reach paper through the data; each needs his word)

| # | Candidate | Fixes | Note |
|---|---|---|---|
| D1 | Breaker opens after 8 timeouts in a row, not 3 (plan N23 P1, his decision Q11). Replay today's timeouts first. | G4 | Not built. |
| D2 | A held 401 that comes within 60 s of a good answer does not open the shared 900 s pause. | G2 | CLAUDE.md says the opposite today. |
| D3 | A one-symbol probe may end a shared pause early. A 429 keeps its full 900 s. | G2 | Check the vendor's rate rules first. |
| D4 | Chain read budget from 10 s to 15 s, only together with D1. Cycles have about 31 s unused. | G4 | |
| D5 | A mark keeps the last fresh held price (under about 2 minutes) instead of an old chain row. | G6 | It moves equity, so R14 and R15 read it. |
| D6 | Mark `globe_newswire` disabled with the reason (as StockTwits), so L4 can come back. Set `TBOT_STANDBY_PYTH=0` (his edit of `.env`). | G17 | |

### 6.3 Strategy rules

**Already tested or dead.** I do not propose these again without a new reason. He can still decide one; then it is "a hypothesis acted on by decision".

| Idea | Earlier result | Today alone (hindsight) |
|---|---|---|
| Stop 10% (his 13:50:17 ET idea, row 208) | 18 Nov replay over 20 days: -$1,094, the sign flips between the two halves. Today's 18-lot replay: +$176 against +$751 for the 20% stop (-$575). | about +$250 on lots 1 to 3 |
| Take-profit band +13% to +18% with a turn (his 14:16:42 ET idea, row 209) | No band variant beats today's rule over 18 lots (-$25 to -$255). The 8 lots that missed +15% never reached +13%. At 13% R6 admits only 8 of 19 real entries (row 46 is held). | lots 2 and 3 reached +10.3% and +11.6%, under 13% |
| First sale near +10%, or give-back (Q12, held) | 19 Nov: worse than none on every setting ($184 to $687 worse). | would have saved lots 2 and 3 |
| Wait after the open; the move must hold; no entry past a 3% extension | Closed 22 Nov: no pass (Holm p 0.06 to 0.21). | would have skipped lot 1 |
| One entry a day | Drops +$411 of winners on 19 same-day lots. | +$315 |
| Spacing between entries | No help on 19 lots. | moves the buys; the sign stays |
| Skip gap days | Tape: no signal (p 0.98). Options record: only one big gap day (today). | - |
| Chart-gate veto | 9 Nov: removed the best winners; credence 10% to 15%. | would have vetoed lots 2, 3, 4 (+$315) |
| Longer expiry, in the money, verticals, selling above the bid, trend exit | Dead families (`docs/audit/research/dead-families.json`). | - |

**Open and untested.** Shadow first; none touches paper.

| # | Candidate | Test |
|---|---|---|
| S1 | Record IV and the gap at entry (R6), then a shadow arm "no entry at IV rank 90 or more". | 30 lots after R6 is live. Post hoc today: 8 lots, 5 stops, -$546. |
| S2 | Shadow arm: one open lot at a time (`max_open_lots` 1), one field changed from `long_term@base`. | the nightly loop; 15 judged sessions with a lot and 30 lots |
| S3 | Stop judged on the mid, sold at the bid. | Replay on the 19 same-day lots first (n = 3 today), then a shadow arm. |
| S4 | Run the nightly loop and register the arms already built (`@floor_ride`, `@target20`, `@stop25`, `@dte21`, the ADX arms). | His action: install the LaunchAgent or allow the evening run; each registration needs his yes. Without the loop, no idea above gets forward evidence. |
| S5 | `macd_rsi`: price its what-if rows with the budget lifted, shadow only. | 30 signals (about 30 sessions) |

**Earlier shadow rule changes, judged against what came after** (added 23 Nov 2026, 19:56 ET; from digest B sections 1.5, 2.5 and 7.2; M, every sample under 30, so insufficient):

| Earlier change | After it | Read |
|---|---|---|
| `macd_rsi` lines loosened (the shadow rows of 18 Nov 14:19 ET; his 44.3 of 21 Nov) | Before: 12 signals, 8 right at 30 min, +23.5 bp. After: 11 signals, 3 right, -47.2 bp. Fri 20 and Mon 23 Nov: 7 signals, 0 right. Underlying moves, before option cost. | The looser lines give more signals, not better ones. No step proposed: his 44.3 is protected, and the other dials are at the end of their grids. |
| `opening_drive` trigger 0.15% and chart gate `record` (13-14 Oct), confidence gate (drive lock) | Last 10 sessions: 36 windows, 12 wins, -$73 before fees. Calls -$259, puts +$370 (overlapping, not added). | Flat. The dial's one looser step reaches 0 fires today. No step. |
| Desk shadow bar 0.08 (18 Nov); `signal_desk_macd_cross_floor` back to 0.20 (18 Nov) | 5 windows today, 1 win, -$62 pooled. The 20 Nov note "the mirror won on down days" did not hold on this up day (plain -$35, mirror -$33). | Noise. No step. |

**Held by him** (not proposed again until he raises them): rows 20 ($500 cap), 46 (R6 against the take-profit), 49, Q12 (give-back), Q4 (VIX), 52, PAPER-2 (a resting stop at Webull).

## 7. Corrections

| Item | Earlier | Now |
|---|---|---|
| Day total | -$540.39 on 3 lots (the 14:35 report) | -$530.53 on 4 lots |
| Lot 4 | "+$30 at the bid at 14:19" | sold 15:40 at $9.75, +$9.86 |
| Open and Friday close | 376.03 and 346.19 (my words and the earlier report) | the bars give 374.84 and 345.82; the gap is +8.39% |
| The 10% stop | three figures: plan row 208 (13:52: +$8 against +$133); exit-band report (+$176 against +$751 on 18 lots); failure report (+$250 on 3 lots) | Read the 18-lot figure and the 18 Nov 20-day replay. The 3-lot figure is today only. |
| IV rank in the failure report | used readings later in the day (hindsight) | point in time, entry IV did not separate winners from losers (correlation 0.01 on 21 lots) |
| `exit_shadow` TP8 in the failure report | cited as support for an early sale | it wins by construction (a row exists only when +8% was touched); do not use it |
| "Quote ages never under 7.6 s" (digest A) | read as a vendor stamp floor | it is the host clock (G1) |

## 8. What waits for him

1. Fix the Mac's clock: System Settings > General > Date & Time > set automatically.
2. Say which items of 6.1 go into the next build. Each then goes through the full pipeline.
3. Say yes or no to D1 to D6, one at a time.
4. The nightly loop: install the LaunchAgent, or allow the evening run. Say yes to each arm registration.
5. Rows 208 (stop 10%) and 209 (the band): the evidence says no; they stay held until he says.

## 9. Not claimed

- Any edge. Four lots, three windows: everything is insufficient.
- That the clock offset is constant. It was measured once, at 17:05 ET.
- That the clock offset caused any money loss. On the bound it touches, the bot errs to the safe side (it treats quotes as older).
- The causes of the Webull 401 and 500. Only the vendor can say.
- That the post hoc subgroups in 6.3 hold. They were read from the data, not fixed in advance.
