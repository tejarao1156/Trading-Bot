# The `long_term` stop: 10%, 15%, or an "intelligent stop"? (research report, Thu 26 Nov 2026)

> **Coordinator's note, Fri 27 Nov 2026 00:01 ET.** After this report was written, at about 23:56 ET on Thu 26 Nov 2026 he chose "Go to 10%" for Friday in a dialog (the option read: it goes live before 09:30 only if every check passes; if a check fails, 15% stays). Where this report says that 15% runs on Friday, read 10%, subject to those checks. The evidence and the figures below are unchanged.


Written Thu 26 Nov 2026, 23:36, to Fri 27 Nov 2026, 00:00 ET (times read from the clock). Research only. No code, no setting, no settings row and
no file in the repository was changed. Nothing under `~/.trading-bot` was written. No network request was made. The live bot
was not touched.

**Labels.** M = measured here (a query, a replay, a count). H = hindsight (a replay on recorded prices after the fact).
I = inferred. O = opinion. A figure from fewer than 30 independent windows is "insufficient", never a finding (CLAUDE.md
section 5). Real lots are in dollars AFTER fees. Replays are in dollars BEFORE fees (the fee is about $0.13 a lot, M: real
gross minus real net).

**Data read.** The ledger through a copy made with the SQLite backup API from a `mode=ro` connection (23:36:52 ET). The
option book and the TSLA one-minute bar files were read in place, read only. The code that ran is a `git archive` export of
`11be60bd`; every script printed `tbot.__file__` from that export. Every script and every raw table is in this folder
(section 12).

---

## 1. His question, and the reading

His words (Thu 26 Nov 2026, about 23:34 ET, as given to me): "we are having losses at 10% right is it a good one? or should
be go with 15% or once it reach 10% if you think it goes up based on metrics it can stop selling and see where it goes it
still goes down we can selli mean ambigious on this can you do a detaisl reserach on how can w ehave intelligent stop? give
me report and summary on tyhis"

**Reading, said plainly.** He asks three things:
1. Is a 10% stop on `long_term` good?
2. Or is 15% better?
3. Or an "intelligent stop": at -10% the bot reads some metrics. If they say the price will go up, the bot does not sell
   yet and watches. If the price keeps going down, the bot sells.

He wants a detailed report and a summary.

**Two later updates from him (Thu 26 Nov 2026, about 23:50 ET, as the coordinator gave them to me).**
1. In a dialog he chose the option "Keep 15% (Recommended)" for Friday 27 Nov. So the 10% row is NOT set. The stop that
   runs on Friday is 15%.
2. His goal, in his words: "main is to make money less losses". **Reading, said plainly:** rank each rule first by net
   dollars, and beside it show the losing lots and the size of the losses (mean loss, worst lot, worst session). Section 6.3
   does this, and says where a rule gives fewer losses but less money, or the reverse.

**One fact first.** No lot has run under a 10% stop. The stop was 20% until Tue 24 Nov 03:05 ET and 15% since. He chose 10%
at 20:40:38 ET on Thu 26 Nov, and then, at about 23:50 ET, kept 15% for Friday. So "losses at 10%" is read as "the losses
we would have with a 10% stop". Every 10% figure below is a replay, not a real result.

---

## 2. The short answer

1. **10% against 15%: a coin flip in this data.** On the 31 same-day lots (19 to 25 Nov), the replay gives 10% minus 15% =
   +$25 with one fill model and -$45 with the other (M, H). The per-lot t is about 0. The smallest difference this sample
   can see is about $36 a lot. Six model variants give -$45 to +$120: the sign does not hold.
2. **Why it is a coin flip.** A 10% stop saves $5 to $90 (about $48 on average) on each lot that would fall on to -15%
   (10 lots). It loses $110 and $340 on the two lots that dipped under -10% and then recovered. The two effects cancel here.
3. **A wider stop (20%) did better in this sample, but it hangs on two lots.** 20% beat 10% by +$245 to +$390 and 15% by
   +$225 to +$485 in all six model variants (M, H). Without its two largest lots, 20% is $300 to $420 WORSE than 10%.
4. **What a dip costs (MAE).** Of 12 lots that touched -10%, 4 ended in profit with no stop. Of 10 at -15%, 2. Of 6 at
   -20%, **0** (M, H). No lot that touched -20% came back.
5. **In TSLA terms**, a 10% stop fires on a TSLA move of about $2.40 against the lot (0.6%, at the median entry delta 0.24).
   TSLA makes a move that large inside 30 minutes in 29% of minutes in these sessions. For 15% the figures are $4.20 and
   12%. For 20%: $6.10 and 5% (M, I: delta only, IV flat).
6. **The "intelligent" part (the metric) did not help.** At the first -10% reading, no metric told the recoverers from the
   losers (section 7.1). Holding by a metric between -10% and -20% did WORSE than a plain 20% stop for 3 of 4 metrics
   (-$190, -$360, -$520). VWAP was +$70 (M, H).
7. **The best-looking rules hang on one lot.** Rule (b), sell only after 2 fresh readings under -10%, was +$370 against
   plain 10%; +$30 without one lot. Rule (c), a TSLA-move stop, was +$345; +$5 without one lot.
8. **Friday 27 Nov (13:00 close): 15% runs (his choice of about 23:50 ET). The evidence agrees that this is a sound
   choice, but not that 15% is better.** On his goal the two levels trade off (section 6.3): 15% gives fewer losing lots
   (12 against 14) but bigger ones (mean loss -$122 against -$83; worst lot -$195 against -$135; worst session -$430
   against -$265). The net is a tie (+$356 against +$381, or +$421 against +$376 with the other fill). Keeping 15% also
   avoids a settings change and a restart in the night before the open. Add no new rule for Friday: nothing here is proven,
   and no new rule can pass the gates before 09:30 ET.
9. **On his goal ("main is to make money less losses"), no plain level gives both.** 10% gives the smallest losses (mean -$83, worst
   lot -$135) but the most losing lots (14) and little money. 20% and 25% give the most money (+$671, +$801) and the
   fewest losing lots (10), but bigger losses (mean -$135 and -$122; worst lot -$220 and -$265). 15% sits in the middle on
   the count and has the largest total of losses of any stop level (-$1,465) and the worst session (-$430). One rule, (b)
   sell after 2 fresh readings under -10%, had both more money (+$751) and small losses (mean -$89, worst lot -$130, worst
   session -$225), but its money hangs on one lot (section 6.3).
10. **Next week:** do not change the live stop on this evidence alone. Build an OFFLINE daily table first (research code,
   not loaded by the bot). It compares the live stop with 15%, 20%, 25% and three candidate rules on each day's real lots.
   Every input is already recorded. `confident: yes` for that build (section 10).

11. **His rule of Fri 27 Nov (watch from -10%, sell at -15%; section 6.4).** Of the 12 lots that touched -10%, 10 went on
   to -15%; only 2 turned up in between, both on 19 Nov. So the most the rule could ever gain is +$450 over plain 10%
   (a perfect signal). With the four metrics it gained -$210 to +$260 (VWAP +$260, but -$80 without its largest lot). With
   a second fresh reading in a row under -10% as the signal it gained +$370, with the smallest worst session (-$225); that
   too hangs on one lot.

O (kind S, my credences for the next 30 same-day lots): 10% better than 15%: about 45%. 20% better than 10%: about 55 to
60%. A metric-based hold better than a plain stop at its own backstop by $10 a lot or more: about 10%. "Two fresh readings"
better than the plain line: about 35%. His -10%/-15% rule with any of the four metrics better than plain 10%: about 15%;
with the 2-fresh-readings signal: about 35%. None is near the 70% bar of 16 Oct.

---

## 3. The real record (M, after fees)

### 3.1 The same-day era: lots opened from Thu 19 Nov 06:18 ET to Wed 25 Nov

31 lots, 5 sessions, **24 independent windows** (time-disjoint holds, greedy by close time). Net **-$176.06**, 17 wins.

| Exit reason | Lots | Net | Mean a lot | Wins |
|---|---|---|---|---|
| `long_term_stop` | 10 | -$1,616.29 | -$161.63 | 0 |
| `long_term_target` | 9 | +$1,018.81 | +$113.20 | 9 |
| `long_term_session_end` | 6 | +$92.22 | +$15.37 | 4 |
| `operator_manual` (his Sell) | 5 | +$334.33 | +$66.87 | 4 |
| `long_term_profit_floor` | 1 | -$5.13 | -$5.13 | 0 |

Split by the stop in force:

| Period | Stop | Lots | Windows | Net | Stops | Stop net |
|---|---|---|---|---|---|---|
| 19 to 23 Nov | 20% | 19 | 14 | +$140.50 | 5 | -$925.65 |
| 24 to 25 Nov | 15% | 12 | 10 | -$316.56 | 5 | -$690.64 |

The 24 to 25 Nov lots are 12 lots on 2 sessions. They say nothing about 15% against 20% by themselves.

### 3.2 Where the real stops filled (M)

A stop is a line. The fill is lower. Same-day 20% stops filled at -20.3% to -24.2%. Same-day 15% stops filled at -15.0% to
-18.5%. In the overnight regime two 20% stops filled at -29.3% and -33.1% (16 Nov). So a stop of X% costs about X% plus 0 to
4 points on a normal day, and more on a gap.

### 3.3 The overnight regime (lots opened 4 to 18 Nov), for context only

This is another strategy (held over nights). It is never pooled with the same-day era. 14 lots, net +$1,068.11, 9 wins (all
targets), 5 stops (-$1,085.65), 10 independent windows, 7 sessions. Of the 9 winners, 4 went to -10% or lower before they
won, 1 to -15%, 0 to -20% (M, held fresh bids). The pattern is the same as in the same-day era: winners dip to -10%, they do
not dip to -20%.

---

## 4. Maximum adverse excursion (MAE) on fresh printed bids (M, H)

Fresh = a bid above zero, a quote age from 0 to 30 s, not carried. The path is the bot's own held reads
(`position_price_snapshot`), then the option book's fresh bids of the same contract after the real exit, to the first fresh
bid at or after 15:40 ET.

**Before the REAL exit**, of the 18 lots that ended at the target, the floor, or a profitable same-day or hand sale:

| Went to this depth first | -5% | -8% | -10% | -12% | -15% | -20% |
|---|---|---|---|---|---|---|
| Lots | 12 of 18 | 5 of 18 | 3 of 18 | 2 of 18 | 2 of 18 | 0 of 18 |

**With NO stop** (target, floor at +10%/+5%, same-day sale; hindsight): 21 lots end in profit and 10 do not.

| MAE at or below | Ended in profit (n=21) | Ended in a loss (n=10) | Share at that depth that still ended in profit |
|---|---|---|---|
| -5% | 14 | 9 | 14 of 23 |
| -8% | 7 | 8 | 7 of 15 |
| -10% | 4 | 8 | 4 of 12 |
| -12% | 3 | 8 | 3 of 11 |
| -15% | 2 | 8 | 2 of 10 |
| -20% | 0 | 6 | 0 of 6 |
| -25% | 0 | 3 | 0 of 3 |

**Read it this way.** A lot at -10% came back about 1 time in 3. A lot at -20% never came back in this sample. The losers
that reached -20% went on to -22% to -59%. The deepest: 19 Nov `TSLA261204C00410000` fell to -59% before 15:40.

**The break-even arithmetic (I).** Moving the stop from -10% to -15% costs about 4 to 5 points of premium (about $40 on a $9
lot) on each lot that falls on to -15%. It gains about 25 to 35 points (about $250 to $340) on each lot that recovers to the
target. So the wider stop pays when more than about 1 lot in 7 to 1 in 9 of the lots at -10% recovers. Here 2 of 12 did.
That is close to the break-even, so the total is close to zero.

---

## 5. The plain stop replays (M, H, before fees)

**Method.** Each of the 31 lots is walked on its fresh path. At each reading the live rung order is tested: target +15%,
then the stop, then the same-day sale (the first reading at or after 15:40 ET), then the profit floor. The sale fills at the
bid of the NEXT fresh reading when it comes within 130 s, else at the deciding bid ("next" fill). A second fill model sells
at the deciding bid ("same" fill, the model of the F14 table). Three floor models: "floor now" (+10% arms, +5% sells, the
rule from Friday), "floor as ran" (no floor to 23 Nov; +0% on 24 and 25 Nov), "no floor".

**Check of the model (M).** Run under the rule each lot really ran under, the replay gives the real exit reason on 26 of the
26 lots not sold by hand, and -$489 (next fill) or -$469 (same fill) before fees against the real -$510.39 after fees. The
"same" fill with no floor reproduces the published F14 and stop-10 figures exactly (10% -$4, 15% -$59, 20% +$241).

### 5.1 One table: stop level by net, wins, stops and later recoveries (floor now, next fill)

| Rule | Net | Wins | Stops | Stopped lots that later reached break-even / +15% the same day (H) |
|---|---|---|---|---|
| plain 10% | +$381 | 17 | 12 | 6 / 3 |
| plain 12% | +$236 | 18 | 11 | 5 / 3 |
| plain 15% | +$356 | 19 | 10 | 3 / 2 |
| plain 20% | +$671 | 21 | 6 | 1 / 0 |
| plain 25% | +$801 | 21 | 3 | 0 / 0 |
| no stop (same-day sale only) | +$576 | 21 | 0 | - |

Totals in all six model variants:

| Model | 10% | 12% | 15% | 20% | 25% | no stop |
|---|---|---|---|---|---|---|
| floor now, next fill | +381 | +236 | +356 | +671 | +801 | +576 |
| floor now, same fill | +376 | +326 | +421 | +646 | +756 | +561 |
| floor as ran, next fill | +51 | -119 | -44 | +441 | +481 | +396 |
| floor as ran, same fill | +91 | +11 | +76 | +421 | +451 | +401 |
| no floor, next fill | -49 | -229 | -169 | +256 | +241 | +11 |
| no floor, same fill | -4 | -99 | -59 | +241 | +211 | +16 |

By day (floor now, next fill):

| Rule | 19 Nov | 20 Nov | 23 Nov | 24 Nov | 25 Nov |
|---|---|---|---|---|---|
| plain 10% | -244 | +690 | +30 | -265 | +170 |
| plain 15% | +31 | +670 | -25 | -430 | +110 |
| plain 20% | +101 | +955 | -65 | -365 | +45 |
| plain 25% | +266 | +955 | -20 | -415 | +15 |

### 5.2 The paired differences, and how fragile they are

| A minus B (floor now) | Fill | Total | Mean a lot | SD a lot | t | Smallest detectable effect a lot | Without the largest lot | Without the 2 largest | Sessions left out with the same sign |
|---|---|---|---|---|---|---|---|---|---|
| 10% - 15% | next | +$25 | +$0.81 | $72 | +0.06 | $36 | +$365 | +$475 | 2 of 5 |
| 10% - 15% | same | -$45 | -$1.45 | $71 | -0.11 | $36 | +$295 | +$425 | 4 of 5 |
| 20% - 10% | next | +$290 | +$9.35 | $97 | +0.54 | $49 | -$50 | -$315 | 4 of 5 |
| 20% - 15% | next | +$315 | +$10.16 | $62 | +0.91 | $31 | +$30 | -$110 | 5 of 5 |
| 25% - 20% | next | +$130 | +$4.19 | $30 | +0.78 | $15 | $0 | +$75 | 4 of 5 |

"Smallest detectable effect" = 2.8 x SD / sqrt(n): the true difference this sample would find 80% of the time at 5%
two-sided. To see a $10 a lot difference between 10% and 15% needs about (2.8 x 72 / 10)^2, about 400 lots: about 80
same-day sessions at about 5 lots a session (I).

**What it says.** 10% against 15% hangs on two lots (19 Nov `TSLA261218P00350000`: 10% sells at -12.7% at 11:42, the lot
then reaches +23.8%; 19 Nov `TSLA261218P00335000`: 10% sells at -10.6%, the lot ends at the same-day sale at +7.7%). On the
other 10 changed lots 10% is better by $5 to $90 each. A 12% stop is worse than both 10% and 15% in all six model
variants (section 5.1): the curve is not smooth, which is what noise looks like. 20% against 10% hangs on the same 19 Nov put and on 20 Nov
`TSLA261218P00330000` (-17.1%, then the target).

**Earlier evidence, and why it differs.** The 18 Nov 20-day replay (mostly the overnight era, 88 lots) gave 15% +$77
against 20%, 10% -$1,094 against 20%, and no stop +$774 against 20%. The 24 Nov checker (18 same-day lots, inside the 31
here) put 15% behind 20% by $380. My 31 lots put 15% behind 20% by $225 to $485. The two eras disagree on 15% against 20%.
They agree that 10% is not better than 20%. None of these is a finding.

---

## 6. The intelligent-stop candidates (pre-registered before any run, M, H)

All candidates keep the target (+15%), the floor now (+10%/+5%) and the same-day sale. Each changes only the loss side.
16 candidates were run. With 16 tries, the best one is expected to look good by chance (O).

- **(a) Soft line and hard backstop.** At or below -10%, read one metric at each fresh reading. Hold while it says
  "recovery likely". Sell when it says otherwise, when it cannot be read, or at the hard backstop (-20% or -25%). Metrics,
  one at a time, one fixed threshold each, all point in time (a one-minute bar is used only after the bar feed marked it
  final):
  - `donchian`: the bot's own `tbot.risk.exits.donchian_trend_verdict` (TR-DON(10) on TSLA one-minute closes since the
    entry). Hold while it has not fired. My point-in-time reading agrees with the bot's own recorded first fire
    (`long_term_trend_shadow.fired_at`) within 180 s on 27 of 31 lots (M).
  - `mom5`: TSLA's last one-minute close against the close 5 minutes earlier. Hold while it moved in the lot's favour.
  - `vwap`: TSLA's last close against the session VWAP. Hold a call while TSLA is above VWAP, a put while below.
  - `macd5`: the slope of the 5-minute MACD(12,26,9) histogram (with the previous session as warm-up). Hold while it moves
    in the lot's favour.
- **(b) Confirmation stop.** Sell only after the fresh bid stays at or under -10% for N consecutive fresh readings (N = 2,
  3) or for T minutes (T = 2, 5).
- **(c) Stop on the underlying.** At the entry, D = L x price paid / |entry delta| (L = 10% or 15%; the delta from
  `long_term_decision_features`, found for 31 of 31 lots). Sell when TSLA moves D against the lot. An option backstop at
  -25% stays (IV or decay can drop the option with no TSLA move).
- **(d) Time-shaped stop.** 20% (or 15%) for the first 30 minutes after the entry, then 10%.

### 6.1 One table (floor now; dollars before fees; "next" fill unless named)

| Rule | Net (next / same fill) | Stops | vs plain 10% (next / same) | vs plain 15% | vs plain 20% | Lots changed vs 10% | vs 10% without its largest lot | Sessions with the same sign vs 10% |
|---|---|---|---|---|---|---|---|---|
| (a) soft 10% + donchian, hard 20% | +481 / +461 | 10 | +100 / +85 | +125 | **-190** | 8 | -165 | 2 better, 3 worse |
| (a) soft 10% + donchian, hard 25% | +561 / +541 | 10 | +180 / +165 | +205 | -110 | 8 | -85 | 3 better, 2 worse |
| (a) soft 10% + mom5, hard 20% or 25% | +311 / +311 | 12 | -70 / -65 | -45 | **-360** | 1 | 0 | 1 worse |
| (a) soft 10% + vwap, hard 20% | +741 / +701 | 9 | +360 / +325 | +385 | +70 | 8 | +20 | 1 better, 2 worse |
| (a) soft 10% + vwap, hard 25% | +926 / +871 | 8 | +545 / +495 | +570 | +255 | 8 | +205 | 1 better, 2 worse |
| (a) soft 10% + macd5, hard 20% | +151 / +196 | 12 | -230 / -180 | -205 | **-520** | 5 | -135 | 4 worse |
| (a) soft 10% + macd5, hard 25% | +251 / +296 | 12 | -130 / -80 | -105 | -420 | 5 | -60 | 3 worse, 1 better |
| (b) 10% line, 2 fresh readings | +751 / +741 | 10 | +370 / +365 | +395 | +80 | 11 | +30 | 3 better, 2 worse |
| (b) 10% line, 3 fresh readings | +606 / +741 | 10 | +225 / +365 | +250 | -65 | 11 | -115 | 1 better, 4 worse |
| (b) 10% line, 2 minutes | +606 / +741 | 10 | +225 / +365 | +250 | -65 | 11 | -115 | 1 better, 4 worse |
| (b) 10% line, 5 minutes | +501 / +466 | 10 | +120 / +90 | +145 | -170 | 11 | -220 | 2 better, 3 worse |
| (c) TSLA move = 10% at entry delta, backstop 25% | +511 / +541 | 9 | +130 / +165 | +155 | -160 | 12 | -210 | 1 better, 4 worse |
| (c) TSLA move = 15% at entry delta, backstop 25% | +726 / +731 | 6 | +345 / +355 | +370 | +55 | 11 | +5 | 2 better, 3 worse |
| (d) 20% first 30 min, then 10% | +381 / +401 | 10 | 0 / +25 | +25 | -290 | 8 | -265 | 1 better, 4 worse |
| (d) 15% first 30 min, then 10% | +66 / +141 | 12 | **-315** / -235 | -290 | -605 | 8 | -225 | 5 worse |

The per-session differences and the full per-lot changes are in `stats.md` and `05_validate_and_detail.md`.

### 6.2 What the table says

1. **Every rule that beats plain 10% does it by NOT selling at -10%.** That is the same as a wider stop. Against the fair
   comparison (plain 20%, the same backstop) most of them lose.
2. **Only VWAP adds something beyond a wider stop** (+$70 against plain 20% with a 20% backstop; +$125 against plain 25%
   with a 25% backstop). That is 1 metric of 4, on 8 changed lots, with the sign against plain 10% holding in only 1 of 3
   sessions where it changed anything. O: noise until shown otherwise.
3. **The confirmation rule (2 fresh readings) looks best against 10%** (+$370) but one lot carries it (+$30 without it).
   Its idea is sound for a known data fault: a single low print followed by a normal one (section 8). It costs about one
   cycle (1 to 3 points of premium) on every real loser.
4. **The underlying stop at 15%** (+$345 against 10%) also hangs on one lot (+$5 without it). It sells 6 lots, like plain
   20%.
5. **The time-shaped stops are worse or equal.** The tight phase late in the hold is where the losers were cut anyway.

### 6.3 Ranked by his goal: "main is to make money less losses" (M, H)

Floor now (+10% arms, +5% sells), "next" fill, 31 lots, 5 sessions. Dollars before fees; the after-fees column subtracts
$0.13 a lot (the real fee), about $4 in all. A losing lot is a lot with a net under $0. The full table, with the deciding-bid
fill too, is `10_rank.md`.

| Rank by net | Rule | Net | Losing lots | Total of losses | Mean loss | Worst lot | Worst session | Losing sessions |
|---|---|---|---|---|---|---|---|---|
| 1 | (a) soft 10% + vwap, hard 25% | +$926 | 11 | -$930 | -$85 | -$150 | -$315 (24 Nov) | 2 of 5 |
| 2 | plain 25% | +$801 | 10 | -$1,220 | -$122 | -$265 | -$415 (24 Nov) | 2 of 5 |
| 3 | (b) 10% line, 2 fresh readings | +$751 | 12 | -$1,070 | -$89 | -$130 | -$225 (24 Nov) | 1 of 5 |
| 4 | (a) soft 10% + vwap, hard 20% | +$741 | 11 | -$1,115 | -$101 | -$205 | -$315 (24 Nov) | 2 of 5 |
| 5 | (c) TSLA move = 15% at entry delta, backstop 25% | +$726 | 10 | -$1,295 | -$130 | -$265 | -$420 (24 Nov) | 2 of 5 |
| 6 | plain 20% | +$671 | 10 | -$1,350 | -$135 | -$220 | -$365 (24 Nov) | 2 of 5 |
| 7 | (b) 10% line, 3 fresh readings | +$606 | 12 | -$1,215 | -$101 | -$155 | -$290 (24 Nov) | 2 of 5 |
| 9 | no stop (same-day sale only) | +$576 | 10 | -$1,445 | -$144 | **-$405** | -$275 (24 Nov) | 3 of 5 |
| 13 | (a) soft 10% + donchian, hard 20% | +$481 | 12 | -$1,285 | -$107 | -$205 | -$304 (19 Nov) | 3 of 5 |
| 14 | **plain 10%** | +$381 | **14** | -$1,165 | **-$83** | **-$135** | -$265 (24 Nov) | 2 of 5 |
| 16 | **plain 15% (Friday's stop)** | +$356 | 12 | **-$1,465** | -$122 | -$195 | **-$430 (24 Nov)** | 2 of 5 |
| 20 | plain 12% | +$236 | 13 | -$1,365 | -$105 | -$165 | -$330 (24 Nov) | 3 of 5 |
| 21 | (a) soft 10% + macd5, hard 20% | +$151 | 14 | -$1,395 | -$100 | -$205 | -$314 (19 Nov) | 3 of 5 |

(Ranks 8, 10 to 12, 15, 17 to 19 and 22 are in `10_rank.md`; they change nothing below.) With the deciding-bid fill the order
moves a little: plain 15% (+$421) is then above plain 10% (+$376), and the loss figures move by $5 to $40.

**The trade-offs, said plainly.**
1. **10% against 15%: fewer and smaller losses go opposite ways.** 10% has MORE losing lots (14 against 12) but SMALLER ones
   (mean -$83 against -$122; worst lot -$135 against -$195; worst session -$265 against -$430). The net is a tie. If his "less
   losses" means a smaller worst lot and worst day, 10% fits better. If it means fewer losing lots, 15% fits better.
2. **Wider stops (20%, 25%) make more money with fewer losing lots, and bigger losses.** They lose on 10 lots, not 12 or 14,
   but each loss is larger (worst lot -$220 or -$265). Their extra money comes from two lots that dipped and recovered
   (section 5.2): without those two lots, 20% is worse than 10%.
3. **No stop at all is the worst for the worst case.** Worst lot -$405 (19 Nov `TSLA261204C00410000`, which fell to -59%
   before 15:40). Three of five sessions lose.
4. **Rule (b), sell after 2 fresh readings under -10%, is the only rule here that is near the top on money AND near the bottom on
   loss size** (mean -$89, worst lot -$130, worst session -$225, 1 losing session of 5). Why: it keeps the 10% line, so the
   losses stay small, but it does not sell on a single low reading. Its extra money hangs on one lot (+$30 without the 19 Nov
   put that read -12.7% once and then went to +23.8%). With the deciding-bid fill it is +$741 with the same loss profile.
5. **Rule (a) soft 10% + VWAP, hard 25%, ranks first on both money and total losses,** but the VWAP reading did not tell recoverers
   from losers at the line (section 7.1: 3 of 8 against 1 of 4), and all of its gain against plain 10% comes from one
   session (19 Nov, +$635; the other two sessions it changed, -$90). O: luck until shown otherwise.
6. **Every figure here is in-sample on 31 lots.** The differences between ranks 1 and 16 are inside the noise of section 5.2.
   Read the table as the shape of the trade-off, not as a winner.

### 6.4 His rule of Fri 27 Nov: watch from -10%, sell at -15% (M, H)

His words (Fri 27 Nov 2026, just after 00:00 ET, as the coordinator gave them to me): "once it reaches 10% loss check
intelligently ifi goes furter if you think it goes further then sell it if you think it goes up then wait if it tocuhes 15%
sell it what about this research on this"

**Reading, said plainly.** Rule (a) with a hard backstop at -15%. At the first fresh reading at or under -10%, and at each
later fresh reading until -15%: if the signal says the price goes further down, sell; if it says it goes up, wait; at
-15%, sell.
The same lots, fills and floor (now) as above. The signals: the four metrics of section 6, and the confirmation rule (the
second fresh reading in a row at or under -10% means it goes further). Two bounds: the **oracle** (a perfect signal: sell at
the first -10% reading every lot that later reaches -15%, wait on every lot that does not) and the **ceiling** (the best
of every choice the rule could make on each lot, including a sale at a later reading inside the band).

**The key fact first.** Of the 12 lots that touched -10%, **10 touched -15% too. Only 2 turned up between -10% and -15%**:
19 Nov `TSLA261218P00350000` (deepest -12.7%, then the target, +$220) and 19 Nov `TSLA261218P00335000` (deepest -10.6%,
then the same-day sale, +$55). Both are on one day. Only on those 2 lots can "wait" help. On the other 10, waiting only
means selling at -15% where -10% was open: about $45 more lost each.

| Rule (floor now, next fill; before fees) | Net | Losing lots | Total of losses | Mean loss | Worst lot | Worst session | vs plain 10% (lots changed; without its largest lot) | vs plain 15% (without its largest lot) |
|---|---|---|---|---|---|---|---|---|
| plain 10% | +$381 | 14 | -$1,165 | -$83 | -$135 | -$265 | - | +$25 (+$365) |
| plain 15% (Friday's stop) | +$356 | 12 | -$1,465 | -$122 | -$195 | -$430 | -$25 (-$365) | - |
| his rule + donchian | +$236 | 13 | -$1,365 | -$105 | -$195 | -$304 | -$145 (8; -$255) | -$120 (+$220) |
| his rule + mom5 | +$326 | 14 | -$1,220 | -$87 | -$165 | -$265 | -$55 (1; $0) | -$30 (+$310) |
| his rule + vwap | +$641 | 12 | -$1,180 | -$98 | -$195 | -$315 | +$260 (8; **-$80**) | +$285 (+$195) |
| his rule + macd5 | +$171 | 14 | -$1,375 | -$98 | -$165 | -$334 | -$210 (5; -$120) | -$185 (+$155) |
| his rule + 2 fresh readings | +$751 | 12 | -$1,070 | -$89 | -$130 | **-$225** | +$370 (11; +$30) | +$395 (+$275) |
| ORACLE (perfect signal) | +$831 | 12 | -$990 | -$82 | -$135 | -$265 | +$450 (2; +$110) | +$475 (+$385) |
| CEILING (best choice on each lot) | +$941 | 12 | -$880 | -$73 | -$115 | -$175 | +$560 (7; +$220) | +$585 (+$465) |

With the deciding-bid fill: plain 10% +$376, plain 15% +$421, donchian +$286, mom5 +$321, vwap +$651, macd5 +$231,
2 fresh readings +$741, oracle +$846, ceiling +$886. The order does not change. Full tables and the per-lot detail:
`11_his_rule.md`.

**What it says.**
1. **The most his rule could ever gain on these lots is +$450 over plain 10% (the oracle), and +$475 over plain 15%.** All
   of the gain over 10% is the 2 recoverers of 19 Nov (+$340 and +$110). Against 15%, the oracle also gets the 10 fallers at
   -10% instead of -15%.
2. **On his goal ("main is to make money less losses"), the oracle is the best of both:** the money of a wide stop and the
   small losses of a tight one (12 losing lots, mean -$82, worst lot -$135). That is the prize. It needs a signal that is
   right on 2 lots out of 12 without being wrong on the other 10.
3. **Three of the four metrics lose money against plain 10%** (donchian -$145, mom5 -$55, macd5 -$210). They waited on lots
   that fell on to -15%, or sold the 2 recoverers. **VWAP** got +$260, but it is -$80 without its largest lot, and it waited
   on 4 lots that fell to -15% (worst lot -$195, as plain 15%).
4. **The 2-fresh-readings signal came closest to the oracle:** +$751 against +$831, and the smallest worst session of all
   real rules (-$225). Why (I): the 2 recoverers each read under -10% ONCE and the next fresh reading was back above -10%. A
   lot that keeps falling reads under -10% twice in a row, and is sold one cycle later. So this signal is not a forecast. It
   only refuses to act on one low reading. Its gain over plain 10% is +$30 without the 19 Nov put: it hangs on one lot, like
   everything else here.
5. **Plainly: 2 recoverers in 12 is too few to tell a good signal from luck.** A signal that is right on both by chance, and
   sells the other 10 a cycle late, looks like the oracle. To tell them apart needs many more lots that turn up inside the
   band (O: tens, not two).

---

## 7. What the evidence can and cannot say

### 7.1 The metrics at the -10% line do not tell recoverers from losers (M, H)

At the first fresh reading at or under -10% (no stop; floor now), what each metric said against what the lot did after:

| Metric | "Hold", ended in profit | "Hold", ended in a loss | "Sell", ended in profit | "Sell", ended in a loss |
|---|---|---|---|---|
| donchian | 2 | 6 | 2 | 2 |
| mom5 | 0 | 1 | 4 | 7 |
| vwap | 3 | 5 | 1 | 3 |
| macd5 | 0 | 5 | 4 | 3 |

n = 12 lots (4 ended in profit, 8 in a loss). A useful metric would put the 4 recoverers under "hold" and the 8 losers under
"sell". Donchian and MACD do the opposite. Momentum says "sell" almost always (a lot that just fell 10% usually saw TSLA
move against it in the last 5 minutes). VWAP is slightly in the right direction (3 of 8 against 1 of 4). This matches the
house record: loss-side trend exits won 0 of 6 stops on the 1-hour strategy (design note F10), and the bot has no measured
direction skill (ledger T02). A metric that cannot call the next move at entry is not expected to call it at -10%.

### 7.2 What the sample cannot say

- **It is small.** 31 lots, 24 independent windows, 5 sessions, one regime (TSLA $345 to $393, mostly puts, Thanksgiving
  week). Under 30 windows. Insufficient by construction.
- **It is one sample, used many times.** 6 plain levels and 16 candidates on the same lots. The best of 22 tries is
  expected to look good by chance.
- **It is hindsight.** One bid a cycle. No fill model beyond "the next fresh bid". Real stops overshoot by 0 to 4 points on a
  normal day (section 3.2), more on a gap.
- **The entries are held fixed.** A different stop frees or holds R21's $2,000 envelope, R15's slots and R22's side at
  other times, so later entries could differ. Not modelled.
- **A stop change sits in the dead family `exit_tuning_on_current_entries`** (13 exits replayed on the 1-hour strategy, all
  negative; credence 4%). The family's lesson: exits only shrink or widen the loss of entries that have no measured edge.
- **What the evidence favours, said plainly (O).** Nothing strongly. The one pattern that is the same in every model
  variant is that 20% did better than 10% and 15% here. It hangs on two lots and the 18 Nov replay disagrees for 15% against
  20%. 10% against 15% is a coin flip.

---

## 8. The risk side: what a hold-past-the-line rule costs

1. **A gap beats every stop.** The largest drops between two consecutive fresh readings in the record were 22% of the price
   paid in 480 s, 14% in 418 s and 13% in 660 s (M; each across a gap in the fresh reads). The 21 Nov resting-stop brief
   measured one-minute bid falls over 10% in 0.21% of minutes and over 20% in 0.015%. A gap from -10% to -40% in one cycle
   sells at about -40% under ANY rule, a 10% stop included. A stop cannot help in a gap.
2. **No fresh bid, no stop.** The longest gaps with no fresh reading on a held or replayed lot were 1,864 s and 2,587 s
   (23 Nov, the held-read failures) (M). In such a gap no stop of any kind acts.
3. **The normal worst case of a soft/hard rule is its backstop plus the overshoot.** With a -20% backstop, real fills were
   -20.3% to -24.2% on normal days. On a $1,000 lot that is about $200 to $240, against about $100 to $130 for a 10% stop.
   That is the price of holding through the band from -10% to -20%.
4. **What already protects a lot (no change needed for any option here):**
   - The profit floor: a lot that reached +10% is sold at the first later fresh bid at or under +5%. In the replay it turned
     the two 23 Nov calls (real stops at -$150 and -$175) into floor sales at +$60 and +$70. With a 10% stop, the stop now
     protects only lots that never armed.
   - The same-day sale at 15:40 ET (12:40 ET on Fri 27 Nov) closes every lot the day it is bought.
   - The close sale off an old print in the last 10 minutes, when no fresh bid exists.
   - R21 ($2,000 envelope) and R15 (open positions) bound how many lots can fall at once.
   - The stop-count gate exists and is OFF (both keys 0).

---

## 9. Recommendations

### 9.1 Tomorrow, Fri 27 Nov 2026 (a 13:00 ET close; the same-day sale at 12:40 ET)

1. **15% runs on Friday (his choice of about 23:50 ET, "Keep 15% (Recommended)").** The evidence agrees that this is
   sound: 10% and 15% tie on money (section 5.2), and keeping 15% needs no settings change and no restart in the night.
   The evidence does NOT say 15% is better. On his goal: 15% gives fewer losing lots, 10% gives smaller losses (section 6.3).
2. **Add no new rule for Friday.** No candidate is proven, and none can pass research, tests, review, verifier, the full
   suite and a flat restart before 09:30 ET.
3. **Expect, on a day like 19 to 25 Nov (H):** about 1 stop in 3 lots at 15% (10 of 31 in the replay). Each 15% stop
   costs about 15% to 18.5% of the premium in a real fill (section 3.2), about $135 to $167 on a $9 lot. Of the 10 replayed
   15% stops, 3 were sold on a dip that later came back to break-even the same day, and 2 later reached +15%.
4. **Friday is a half day** (the same-day sale at 12:40 ET). A shorter day leaves less time for a dip to recover, so a
   stop matters a little less than on a full day (I).

### 9.2 Next week

1. **Do not change the live stop on this evidence alone.** Leave it where he sets it (15% from Friday). If he wants smaller
   losses per lot, 10% is the lever (one settings row); if he wants fewer losing lots and more money in this sample, 20% is
   the lever; neither is proven.
2. **Build the offline daily table** (section 10, option A). Each evening it shows, on that day's real lots, what the live
   stop (15%) did against 10%, 20%, 25% and three candidates: his rule with the 2-fresh-readings signal and the -15%
   backstop (section 6.4); (c) TSLA move = 15% at entry delta, backstop 25%; his rule with VWAP and the -15% backstop. It
   also counts, each day, the lots that turn up between -10% and -15% (the only lots his rule can help), and the oracle. It adds a running total with n, the paired SE and the
   leave-one-session-out sign.
3. **Pre-register the decision now** (before the first look): paired per lot against the live stop; Holm over K = 3
   candidates plus the 3 plain levels; read at 30 NEW independent windows from Fri 27 Nov (about 6 to 7 sessions at about
   4.8 windows a session) and again at 60; a change is proposed only when the one-sided 95% lower bound of the paired mean
   is above $0 at both reads and the sign holds with any one session left out.
4. **A live smart rule is a later decision,** and only for a candidate that passes step 3. It needs his word, one setting at
   a time.

---

## 10. What each option needs to build

| Option | What changes | Bot-loaded? | Files | His word needed? |
|---|---|---|---|---|
| Keep 15% (Friday) | Nothing: the row already says 0.15 | - | - | Given (about 23:50 ET, "Keep 15% (Recommended)") |
| Stop 10%, 20% or 25% | One settings row; the operator list in the same change; a parameter-version bump | The row, yes (read at boot); `config.py` (the list) | `src/tbot/config.py` (`OPERATOR_SET_ROWS`), the seeds and the grader row (the 10% brief lists every place) | Yes |
| **A. Offline daily table of candidates (recommended)** | A research module that walks each day's lots on fresh bids (the F14 `stop_pair` method, extended to more arms and the three candidates), with the TSLA one-minute bars for VWAP and the TSLA-move stop | **No.** `stop_pair` is imported only by `scripts/daily_rule_review.py` and `src/tbot/research/rule_review_record.py` (M) | new `src/tbot/research/stop_candidates.py`; `scripts/daily_rule_review.py` (the call in section 5b); `src/tbot/research/rule_review_record.py` (the lines); `tests/test_stop_candidates.py` | No (record only), but every gate of Working practice applies |
| B. Live 2-fresh-readings stop | A per-lot counter across cycles in the engine (like `Engine._profit_floor_peaks`, `engine.py:1648`), passed to `long_term_exits.decide` (`long_term_exits.py:632`); a new key, a prod pin, a rollback row, a boot line | Yes | `src/tbot/engine.py`, `src/tbot/paper_trading/risk/long_term_exits.py`, `src/tbot/config.py`, tests | Yes |
| C. Live TSLA-move stop | The entry delta and the TSLA price at entry kept per lot; a fresh TSLA print each cycle in the exit stage; a new key, pin, rollback row | Yes | `src/tbot/engine.py`, `long_term_exits.py`, `config.py`, tests | Yes |
| D. Live soft line + metric | A metric read in the exit stage (the Donchian verdict is already computed per lot for the trend shadow; VWAP needs bar volume); new keys, pins | Yes | as C | Yes |

`confident: yes` for building option A (the offline table) as a shadow record of the best candidates. Every input is already
recorded (the held fresh bids, the option book after the exit, the one-minute bars with their `final_at`, the entry delta in
`long_term_decision_features`). The replay method reproduces the real exits on 26 of 26 lots and the published F14 figures to
the dollar. It writes only the day file. `confident: no` for any live rule (B, C or D) on this evidence.

---

## 11. Open questions for him

1. After Friday's close: keep 15%, move to 10% (smaller losses, more of them), or try 20% (fewer losing lots, bigger
   losses, more money in this sample)? (Sections 5 and 6.3: 10% against 15% is a coin flip on money; 20% looked better but
   hangs on two lots.)
2. "less losses": does he mean fewer losing lots, or a smaller worst lot and worst day? The two point to different stops
   (section 6.3).
3. May the offline daily table (option A) be built? It changes no trade.
4. Is a hold past the line acceptable in principle, given its normal worst case (the backstop plus 0 to 4 points; about $200
   to $240 on a $1,000 lot at a -20% backstop) and that no rule helps in a gap?
5. "based on metrics": which metric did he have in mind? The four tested here (trend channel, 5-minute momentum, VWAP,
   5-minute MACD slope) did not tell recoverers from losers at -10%.

---

## 12. Files in this folder (evidence)

Folder: `/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/stop-research/`

| File | What |
|---|---|
| `00_copy_ledger.py` | The read-only ledger copy (backup API from `mode=ro`) |
| `01_load_lots.py`, `lots.json` | Every closed `long_term` Webull lot: fresh path, entry delta, the day's one-minute bars |
| `02_replay.py`, `02_replay.out`, `replay.json`, `tables.md`, `compare.json` | The plain stops and the 16 candidates, both fill models, three floor models |
| `03_check_fills.py`, `03_check_fills.out` | The deciding bid, the next bid and the gap at each stop decision (why the next fill is capped at 130 s) |
| `04_stats.py`, `stats.md` | Real record, windows, MAE, the overnight regime, paired statistics, candidate comparisons, gap risk |
| `05_validate_and_detail.py`, `05_validate_and_detail.md` | The replay against the real exits; per-lot changes of the main candidates |
| `06_check_donchian.py`, `06_check_donchian.out` | My point-in-time Donchian reading against the bot's recorded first fire (27 of 31 agree) |
| `07_stock_terms.py`, `07_stock_terms.out` | Each stop as a TSLA move at entry delta; how often TSLA moves that far in 30 minutes |
| `08_model_grid.py`, `08_model_grid.md` | The plain differences in all six model variants, with leave-out checks |
| `09_metric_at_the_line.py`, `09_metric_at_the_line.md` | What each metric said at the first -10% reading against the outcome |
| `10_rank.py`, `10_rank.md` | Every rule ranked by his goal: net, losing lots, total and mean loss, worst lot, worst session; both fill models |
| `11_his_rule.py`, `11_his_rule.md` | His -10%/-15% rule with each signal, the oracle and the ceiling; the lots that touched -10% and -15% |
| `export/` | The `git archive` export of `11be60bd` the scripts ran on |
