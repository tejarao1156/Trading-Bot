# Why `long_term` made money on Friday and lost on Monday and today (24 Nov 2026)

Written Tue 24 Nov 2026, 13:23 ET (clock read with `date`). Research only: no code, setting or live process was changed.
Today's figures stop at about 13:21 ET. One lot is still open (18 Dec 415 call, bought 12:45 at $9.45, bid $8.80 at 13:21).

His question (24 Nov 2026, in chat): "Yesterday we made some changes. And so day before yesterday on Friday we made it was working good.
We didn't know, I don't know, but yesterday we was losing. Then we made some changes. So and we are losing again today. Can you try comparing
why it worked last week, why didn't it work yesterday and today?"

Data read: the ledger `~/.trading-bot/tbot.sqlite3` with `mode=ro` and `PRAGMA query_only=ON` (`trade_postmortem`, `order_events`,
`long_term_prediction`, `strategy_parameter_version`); the bot's 1-minute TSLA bars (`~/.trading-bot/bars/webull-<day>.jsonl`); today's recorded
option book (`~/.trading-bot/parquet/option_book/date=2026-11-24/`); `config_cache.json`; `git` on `6a426998` (Friday's code) and `680af31e` (today's code).
Labels: M measured, I inferred, O opinion. Under 30 independent observations every figure is "insufficient" (CLAUDE.md section 5).

## 0. Short answer

1. **The changes did not cause the losses.** The part of `long_term` that decides "call or put" (`read_direction`) and the part that picks the
   contract (`pick_contract`) are the same code on Friday and today (identical source hash, M). The changes since Friday change how an order is
   priced and how a lot is sold, not which way the bot bets.
2. **Friday was a one-way day.** TSLA fell 6.59% from the open, steadily, all day (trend ratio 0.83). The bot buys puts when TSLA is below the
   open, so every put it bought kept going its way. 8 lots, 8 wins, +$768.94 (M).
3. **Monday was a gap, then flat.** TSLA opened +8.39%, ran 3.7% more in the first 8 minutes, and did nothing after 10:11. The bot bought calls
   after the move, at a high option price. 4 lots, 1 win, -$530.53 (M).
4. **Today is a whipsaw.** TSLA went up $6 in 6 minutes, down $14.59 to 11:41, and back up $9. Open to now: +0.11% (trend ratio 0.01). The bot
   bought a call near the top and puts near the bottom, and each time TSLA turned. 4 closed lots, 1 win, -$240.52, plus one open call (M).
5. **The pattern of the whole record is the same.** The strategy makes money on days when TSLA moves far in one direction and keeps going. It
   loses on gap-then-flat days and on choppy days (section 3). This is a property of the rule, not of a change. No reading tested so far can tell
   in the morning which kind of day it will be (`docs/research/direction-and-rules-review-2026-11-24.md`, R1).
6. **Today's new 15% stop did not cause today's loss.** On today's recorded prices the 15% stop lost about $80 less than a 20% stop
   (-$230 against -$310 before fees, section 4). The new profit floor never armed today. On Friday a 15% stop would have cost about $275 (the
   morning review's replay): a tighter stop helps on choppy days and hurts on trend days.

## 1. What changed between Friday and today, and what each change did

| Change (live from) | What it changes | What it did on Mon 23 and Tue 24 Nov | Label |
|---|---|---|---|
| Direction reading and contract picker | Nothing: same code | Same bets as Friday's code would make | M (source hash `f6be619f406c` and `a1bcaf6ae360` on both commits) |
| Fresh price before each buy, one re-send (wave 3, from Sun 22 Nov) | The buy limit is struck from a price read seconds before the order | 9 of 9 entry orders filled at once (Thu and Fri: 15 of 39 filled, 24 cancelled). The bot now buys at the minute its signal says | M |
| R22, no call beside a held put and the reverse (wave 3) | Refuses an opposite-side buy | 1 refusal today (12:54 put); R14 and R15 refused the same pick anyway. No effect | M |
| Held read keeps trying (wave 4, from Mon 23 Nov) | A fresh price for a held lot more often | Lets the stop and the target act on time. It does not choose any trade | I |
| Exact target and stop edge (wave 2) | A bid exactly at the target or the stop sells one tick sooner | Its verifier found no recorded `long_term` lot that changes (4,028 bids); not checked for Mon and Tue | I |
| 15% stop (settings row, from 06:00 today) | Stop at -15% of the price paid, not -20% | Today: about $80 better than 20% (section 4) | M, hindsight |
| Profit floor (wave 5, from 07:04 today) | After +10%, sell at the price paid | Never armed today: no lot reached +10% without first reaching +15% | M |
| The other wave-5 items (records, market lane, reviews) | Record only | Nothing | M (each entry says record only) |

What I cannot measure: what Monday and today would have looked like with the old order pricing, where most orders were cancelled and the first
fill came minutes later. That needs a replay with a fill model, which does not exist. On a gap-then-flat day or a choppy day, a later fill gives a
different entry point, but there is no evidence that it gives a better one (I).

## 2. The four days, side by side (M)

| | Thu 19 Nov | **Fri 20 Nov** | **Mon 23 Nov** | **Tue 24 Nov (to 13:21)** |
|---|---|---|---|---|
| TSLA gap at the open | +1.61% | -1.12% | **+8.39%** | -0.41% |
| TSLA open to close | -3.97% | **-6.59%** | +2.83% | +0.11% |
| Day's range | 5.8% | 8.0% | 5.8% | 3.8% |
| Trend ratio (open-to-close move / day's range) | 0.68 | **0.83** | 0.49 | **0.01** |
| Shape | Fell to 12:06, flat after | Fell all day | Rose in the first hour, flat after 10:11 | Up, down, up |
| Lots / wins | 7 / 4 | **8 / 8** | 4 / 1 | 4 / 1 (+1 open) |
| Net after fees | -$97.91 | **+$768.94** | -$530.53 | -$240.52 |
| TSLA move in the lot's favour 30 min after the buy (average a lot) | +$0.30 | **+$2.13** | +$1.77 | **-$0.31** |
| Post-mortem split: stock move / volatility / spread | -$139 / +$3 / -$150 | **+$713 / +$235 / -$240** | (1 lot complete; morning review: stock about -$157, volatility -$181 to -$216, spread -$140 to -$180) | -$152 / +$65 / -$138 |
| Entry orders filled / sent | 7 / 15 | 8 / 24 | 4 / 4 | 5 / 5 |

Notes:
- **Friday:** the put gains came from the stock move ($713) and from volatility, which rises when TSLA falls (+$235). Both helped puts on a
  down day. One lot came within $24 of the 20% stop and then won (the 20 Nov review): the day's real margin was thin (M).
- **Monday:** TSLA did move the calls' way within an hour (+$4.50 to +$6.54), about as far as on Friday. The lots still lost. The calls were
  bought at a high option price after the gap. Each needed about +$4.40 to +$5.55 of TSLA for its +15% target. The first lot was stopped
  14 minutes after the buy by a dip, before the rise. Lots 2 and 3 reached +11% and +12% and then fell to the stop (M; the morning review).
- **Today:** the four buys came after moves that then reversed: the 09:34 call at +0.99% from the open (TSLA peaked at 09:36), the 10:28 and
  11:37 puts at -1.80% and -1.99% (TSLA bottomed at 11:41). Only the 10:14 put caught a move (+$149.86 at its target, M).

## 3. The whole record by day: the strategy wins on one-way days (M)

Lots counted on the day they closed. Before 19 Nov, lots were held overnight, so those days mix two sessions.

| Day | TSLA open to close | Trend ratio | Lots | Wins | Net |
|---|---|---|---|---|---|
| Wed 4 Nov | +1.42% | 0.33 | 2 | 1 | -$25.27 |
| Thu 5 Nov | -8.11% | 0.84 | 2 | 2 | +$324.72 |
| Fri 6 Nov | +2.67% | 0.57 | 1 | 1 | +$164.86 |
| Mon 9 Nov | +4.94% | 0.80 | 1 | 1 | +$224.86 |
| Tue 10 Nov | +2.49% | 0.97 | 2 | 0 | -$360.26 (2 lots from 9 Nov, held overnight) |
| Wed 11 Nov | +1.10% | 0.47 | 1 | 1 | +$394.86 (held overnight) |
| Thu 12 Nov | +3.01% | 0.72 | 3 | 3 | +$884.60 |
| Wed 18 Nov | -0.38% | 0.13 | 2 | 0 | -$540.26 (held overnight) |
| Thu 19 Nov | -3.97% | 0.68 | 7 | 4 | -$97.91 |
| **Fri 20 Nov** | **-6.59%** | **0.83** | **8** | **8** | **+$768.94** |
| **Mon 23 Nov** | +2.83% | 0.49 | 4 | 1 | **-$530.53** |
| **Tue 24 Nov** (to 13:21) | +0.11% | 0.01 | 4 | 1 | **-$240.52** |

- Days with a trend ratio of 0.57 or more and a range of 4% or more (5, 6, 9, 12, 19, 20 Nov): +$2,270.07 on 22 lots; 5 of the 6 days made
  money. 19 Nov is the exception: it fell 3.97%, but all of it by 12:06, and the afternoon lots lost (M for the sums; the grouping is mine, I).
- The other 6 days (4, 10, 11, 18, 23, 24 Nov): -$1,301.98 on 15 lots; 1 of the 6 made money (I; the overnight lots of 10, 11 and 18 Nov
  make the split rough).
- The same-day era (19 to 24 Nov, 23 lots so far): -$100.02. All of the profit came from Friday (M).
- 12 days and 37 lots are far under the floor of 30 independent windows: insufficient. This describes what happened. It is not proof of an edge
  on trend days (O: it is what a "buy in the direction of the move from the open" rule is expected to do).

## 4. Today's lots replayed at a 15% and a 20% stop (M, hindsight, before fees)

Fresh recorded bids only (quote age 30 s or less), target +15%, sale at 15:40; today's book to 13:21.

| Lot | Paid | Best bid after the buy | 15% stop | 20% stop |
|---|---|---|---|---|
| 18 Dec 415 call, 09:34 | $10.00 | $10.60 at 09:37 | stop 10:07 at $8.20: -$180 | stop 10:11 at $7.95: -$205 |
| 18 Dec 350 put, 10:14 | $8.95 | $11.10 at 11:40 | target 10:28 at $10.50: +$155 | same: +$155 |
| 18 Dec 325 put, 10:28 | $5.60 | $5.85 at 11:43 | stop 12:40 at $4.75: -$85 | still open, bid $4.60: -$100 |
| 24 Dec 330 put, 11:37 | $8.00 | $7.75 at 11:37 | stop 12:12 at $6.80: -$120 | stop 12:40 at $6.40: -$160 |
| **Total** | | | **-$230** | **-$310** (one lot open) |

- The profit floor arms at +10%. No lot reached +10% except the 350 put, which reached its +15% target first, so the floor did nothing.
- With a 20% stop the 325 put would still be open at 12:45, and R22 would have refused the 12:45 call. That call is -$40 now (I).
- In stock terms today, a lot's +15% target needed about $4.90 to $6.89 of TSLA, and its 15% stop about $4.13 to $5.20 (from the new entry
  record, `meta.long_term.entry_record.needed`). The stop is nearer than the target. On a choppy day the stop is hit first more often (M for
  the figures; I for the effect).
- Three days of the 15% stop against 20% (morning replay for 19, 20 and 23 Nov; this file for today): Thu -$240, Fri -$275, Mon +$135,
  Tue about +$80. Better on the choppy days, worse on the trend days. Insufficient: the week's trial ends Fri 27 Nov 13:00 ET (his decision).

## 5. What this means

1. The losses are the strategy meeting two days of the kind it loses on. Friday's profit and this week's losses are the same rule on different
   days (I).
2. The rule has one input for direction: is TSLA above or below today's open? It cannot tell a day that keeps going from a day that turns.
   The morning review found that no reading in the first 30 to 60 minutes predicts what TSLA does after minute 60, on 40 recorded sessions and
   1,743 tape sessions (M, from that review).
3. So a fix is not a matter of undoing a change. Undoing the 15% stop would have lost about $80 more today. Undoing the fresh-price entry would
   bring back the cancelled orders of last week, with no evidence that later fills are better.
4. What could reduce the damage on bad days, each a hypothesis that needs his word and a shadow test first (none is built, none is proposed as
   proven):
   - Stacking: on 23 Nov lot 3 was bought 7 minutes after lot 2 while lot 2 was open; today the 11:37 put was bought while the 10:28 put was open
     and losing. A rule of one open lot at a time (the arm `long_term@one_lot`, prepared last night for registration) tests this.
   - Re-entry right after a sale: today the 10:28 put was bought in the same minute the 10:14 put sold at its target, and lost $85.
   - The stop size: the week's 15% trial is running; its daily 15%-against-20% table is in the evening review.
   - A "stop for the day after 2 stops" rule: on the four same-day days it changes little. It would skip only 3 small closed lots (+$72.61 in
     all) and today's open 12:45 call (I).
5. The registration of the comparison arms (`@stop20`, `@one_lot`, `@stop25`, `@dte21`) and the nightly loop are what would give forward
   evidence on these questions. Both wait for his command tonight.

## 6. Not claimed

- That any change would have made Monday or today profitable.
- That trend days can be found in advance. No tested reading does it.
- That Friday shows an edge: one day, 5 independent windows.
- That the 15% stop is better or worse: 2.5 sessions of a trial, by construction insufficient.
- That the old order pricing would have done better or worse on Monday and today: not measured.
