# Plan — trading sudden pumps and dumps

Operator's request, 2026-09-18: *"there might be some news which leads to a
sudden pump or dump... it might be at 350 but suddenly dump to 320, or go to
430... we can make maximum money, spend $100-200 and it might go to $2000-3000
in an hour... can you learn from those scenarios... $400 limit... plan for the
exit strategy... find all the edge cases and make sure you're 100% sure."*

**I cannot be 100% sure and will not claim to be.** What follows is what has been
measured, what has not, and what is worth building given the difference. Four
false edges have died in this project and one of them died this week; certainty
is the thing that kills accounts here, not uncertainty.

---

## 1. What is already settled

### 1.1 Shocks are real, frequent, and slow enough to trade
Measured over 1,518 sessions (2018-09 to 2024-09), TSLA one-minute bars:

    sessions with a >=3% move inside 30 minutes    309 = 20.4%  (~51/year)
    pumps 169 · dumps 140

They do **not** happen instantly. Of the total 30-minute move:

    after  1 min    93% still ahead
    after  3 min    81% still ahead     <- the bot's cycle is 60s
    after  5 min    74% still ahead
    after 10 min    60% still ahead

So the *mechanical* objection fails: there is time to act. One session in five
carries an event, and three minutes in, four fifths of it is still in front.

### 1.2 The option asymmetry is real
A 3% move on TSLA at $363 is ~$11 of underlying. Through a 0.15-delta OTM call
that is roughly $165 of movement on a contract costing $50-75, before gamma
(delta rises as it goes your way) and before the volatility expansion a shock
brings. The 4-5x the operator describes is arithmetically available.

### 1.3 And yet chasing the shock loses
**This is the finding that matters.** Trigger on a fast move, buy its direction,
hold 30 minutes. Strictly causal -- the trigger window ends where the outcome
window begins, never overlapping:

    trigger                     n     continued    median next 30m
    5min  >=1.5%              738       46.3%         -0.14%
    10min >=2.0%              629       45.3%         -0.17%
    10min >=3.0%              163       42.9%         -0.37%
    15min >=3.0%              246       47.2%         -0.08%
    30min >=3.0%              478       42.5%         -0.29%

Every variant below 50%, against the ~53% an option needs. **The larger the
shock, the worse the continuation.** The move being chased is, on average,
already over — the median next 30 minutes goes *against* it.

### 1.4 And fading it does not survive out of sample
The complement of 42.5% is 57.5%, which clears the bar on its face. It does not
hold:

    in-sample  2018-2024     57.5% reversal, n=478
    holdout    2024-2026     52.7%, n=110, Wilson lower bound 40.7%    REFUSED

That collapse is the exact signature of the four previous false edges, and of
the 60.1% "fade" found and killed the day before this was written.

**Conclusion: price-triggered shock trading is dead in both directions.** No
feature should be built on it.

---

## 2. What has NOT been tested — and is the operator's actual hypothesis

The tests above are **purely price-based**: does a price move predict the next
price move. The operator asked about **news**, which is a different question with
a different mechanism.

A price move carries no information the market has not already priced. A headline
*arriving* is genuinely new information, and an edge would come from reacting to
it before the option chain reprices. That is plausible in a way that momentum is
not.

### 2.1 It cannot currently be tested, and that is a defect
    news_item      0 rows
    news_cluster   0 rows
    live cycle     486 items / 299 clusters, every 60 seconds

`grep "INSERT INTO news_item"` across `src/` returns **nothing**. The tables
exist, the schema is detailed (`news_id`, `published_ts`, `ts_kind`,
`ts_precision`, `origin_domain`), the reader exists, and **no writer was ever
built**. The bot has been reading ~486 headlines a cycle for weeks and
discarding every one.

This is the "built, tested, never called" failure this repository names in its
own rules, and it is the single blocker to the operator's question.

---

## 3. The plan

### Phase 0 — persist what is already being read (**do this first; free**)
Nothing can be concluded about news without news history, and every day it is
not persisted is a day of evidence lost.

| # | work | why |
|---|---|---|
| 0.1 | Writer for `news_item` on every cycle, idempotent on `news_id` | the table's own natural key already exists |
| 0.2 | Writer for `news_cluster` + `news_cluster_member` | the clustering is the expensive part and is recomputed and thrown away each cycle |
| 0.3 | New `shock_event` table: session, start minute, magnitude, duration, direction | so events can be joined to news later without re-deriving them |
| 0.4 | Backfill `shock_event` from the 8 years of bars already bought | the event side of the join is available immediately |

After Phase 0 the join "did a headline precede this shock, and by how long"
becomes answerable. **Before it, the question is unanswerable at any price.**

Cost: zero. Time to useful sample: 4-6 weeks of live news at ~51 shocks/year,
which is why 0.1 is worth doing today rather than next month.

### Phase 1 — test what IS testable now: scheduled events
Earnings dates are **known in advance**. If shocks cluster around them, that is a
calendar edge needing no news feed at all.

* Do TSLA shocks concentrate on earnings days and the session after?
* Is the *magnitude* predictable even when direction is not? (it is the
  magnitude a straddle needs, not the direction)
* Critically: **is the option already priced for it?** IV rises into earnings.
  The measured finding that options need 3.64x realised/implied variance to
  clear the spread applies here with more force, not less.

This phase is free -- bar data is already owned, earnings dates are public --
and it is the only part of this idea that can be tested this week.

### Phase 2 — conditional, and only on evidence
Build a trading feature **only if** Phase 1 or the news join produces a rule that
clears `admits()` on data it has never seen. Not before.

---

## 4. If Phase 1 or 2 produces a rule: the trade design

Written now so it is not designed in the excitement of a finding.

### 4.1 Position sizing at $400
    budget                    $400
    typical OTM contract      $50-75
    contracts                 5-8
    per-contract cap          $250 (config: max_cost_per_contract)

**Do not put $400 into one strike.** The existing risk rules already forbid it
(R2 per-position, R16 daily count), and those rules exist because four positions
each inside a 25% cap once committed 88% of the account.

Spread across strikes, and prefer the contract with the lowest **break-even**
(`app._hit_rate_needed`) rather than the cheapest — the board currently ranges
51.3% to 54.2% on that measure, a 2.9-point spread in what each contract demands.

### 4.2 Exit strategy — derived from the measurements above, not chosen
The data dictates this, and it is the opposite of "let it run":

* **The move completes in ~30 minutes.** Hold windows beyond that are holding
  through the reversal, not the move.
* **The median next-30-minutes after a fast move is NEGATIVE.** So a winner must
  be taken, not ridden. Any "let winners run" instinct is directly contradicted.
* **Take profit in stages.** The asymmetry is in the tail: p90 of the next 30
  minutes is +1.56% to +2.45% while the median is negative. Sell most of the
  position into strength; leave a small remainder for the tail.
* **Hard stop at -50%**, as the existing `ExitRules.stop_fraction`.
* **Time stop at 30 minutes**, not the standard 2 hours. The event is over.
* **Never hold through the close.** `close_before_end_min` already enforces this.

### 4.3 Edge cases — enumerated, because the request asked for them

**Data and detection**
1. **The 15-minute chain.** Option prices are 900s stale; in a shock the
   underlying moves ~$11 while the book says nothing. The recorded option price
   during a shock is *worthless*. This alone may make the feature unbuildable
   until real-time data lands (`BACKLOG.md` item 1).
2. **Halts.** A big enough move triggers a volatility halt. Quotes persist,
   fills do not. The bot must recognise a halt or it will rest orders into a
   frozen book.
3. **The shock IS the feed breaking.** A source glitch looks identical to a 3%
   move. Two independent spots agreeing (pyth + stockanalysis, currently to
   $0.0076) must be required before acting.
4. **Splits.** 5-for-1 and 3-for-1 enter unadjusted bars as -80%/-66% "shocks".
   Any detector must exclude them explicitly.
5. **Detection latency.** 60-second cycle + a 15-minute book means the true
   action lag is not 1 minute. Measure it before trusting the 81%-still-ahead
   figure.

**Execution**
6. **Spreads blow out in a shock.** The $2-3 round trip measured in calm markets
   is not what a shock charges. Every backtest of this must use the spread *at
   that moment*, never an average.
7. **Size is not there.** `bid_size 4` on a contract means four. A $400 order
   across 5-8 contracts may not fill at the quoted price. Requires the quote
   sizes that only arrive with the Webull feed.
8. **Limit orders only, rounded to fill.** Already the standing rule; a shock is
   where a market order would be worst.
9. **Slippage on exit is worse than entry.** Everyone exits at once.

**Strategy integrity**
10. **This will look brilliant in backtest.** Shocks are exactly where a
    look-ahead produces spectacular numbers. Any result must be causal and out
    of sample or it is noise with a decimal point.
11. **51 events a year is a thin sample.** Even a real effect needs ~2 years to
    clear the 30-observation floor. Nothing may be concluded from one good month.
12. **False positives cost a premium each.** A detector firing 200 times a year
    to catch 8 shocks burns ~192 premiums. At $150 that is $28,800 against the
    wins. Precision matters more than recall, and the arithmetic must be run
    before a single dollar.
13. **Survivorship in the event list.** Choosing "the 30 biggest shocks" and
    pricing those is selecting on the outcome. The rule must fire on a
    prospective condition.
14. **IV crush.** After a shock, implied volatility collapses. A correctly
    predicted move can still lose if the option was bought at inflated IV -- the
    classic earnings trap, and it is measured elsewhere in this project as
    options needing 3.64x realised/implied to pay.

---

## 5. Honest verdict

**Do not build the shock trader yet.** The version that was asked for -- detect
the pump, buy the call -- is measured at 42.5-47% against a 53% requirement, in
both directions, and its inverse fails out of sample. Building it would lose the
$400 steadily rather than dramatically.

**Do build Phase 0 today.** It is free, it takes hours, it closes a real
"built-but-never-called" defect, and without it the operator's actual
hypothesis -- that *news* precedes these moves -- cannot be tested at all, now or
ever. Every day it is deferred is a day of evidence discarded.

**Then let the evidence decide Phase 2.** If news does precede shocks with enough
lead time and enough precision to pay for the false positives, this becomes the
best idea in the project, because the option asymmetry is genuinely there. If it
does not, we will know for the price of some storage.
