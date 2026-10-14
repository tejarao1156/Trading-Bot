# EXIT-FILL: how an exit the rules have already decided is offered to the venue

Read first: `CLAUDE.md` section 4 ("Limit orders only, and round in the direction that fills",
"The simulator is pessimistic by construction"), section 2 ("Unknown is not zero"), section 6
("Every write is idempotent", "Reconcile with the venue before any new decision") and section 8.

The operator, 13 Oct 2026, about lot `TSLA261014C00380000`: "didn't exit in the right time as well
when it go profit". The +$12 tier fired twice on a fresh printed bid ($1.40 at 14:07:46, $1.38 at
14:09:46). Both sells were struck AT that bid and both were cancelled at the bot's 5.5 s deadline.
The next offer was a cycle later; the bid had fallen; the lot was sold at $1.12 by the one-hour
clock, $14 under what it cost. The ladder called the exit and the sale did not execute.

**What this changes** (paper account only): the FIRST offer of an exit is placed a few ticks UNDER
the printed bid, and an exit the venue declined at the deadline is offered ONCE more inside the same
cycle, after the venue has confirmed the first order gone, instead of a minute later. **What it does
not change:** no rung, no threshold, no decision of `should_exit`; not what a lot sells for when the
venue executes it. It raises the chance a SELL the rules already decided actually executes. It does
not make the exit a good one.

## 1. The four things CLAUDE.md asks of a feature

| | |
|---|---|
| **Writer, and its cycle** | `app.build` reads `exit_first_concession_ticks` and `exit_retry_max_in_cycle` from the post-overlay config into `ExitRules.first_concession_ticks` and `.retry_max_in_cycle`, once per process; `Engine._run_exits` reads them per position, per cycle (60 s). The in-cycle re-read of one contract's bid is `Engine.exit_requote`, built in `app.build` over `WebullChainBuilder.refresh` only while the retry is on and the process is not a reporting one. |
| **Reader, and where it is visible** | The order itself (`order_events.payload_json.meta` now carries `printed_bid`, `concession_ticks`, and on a retry `retry_in_cycle` and `requoted`, so the NEXT study of unfilled exits has the bid each limit was struck from, which this one had to reconstruct); `CycleResult.exits` / the log line of every offer (`RETRY 1 of 1 at $1.33 against the cycle bid $1.40 (tick term 6, the offer declined was $1.37): closed`); `exit_findings`; the boot line `exit fill (paper): ...` with each value and its source. |
| **Across a restart** | Nothing in memory is relied on. The two numbers are configuration. A retry that was in flight when the process died is a lost order like any other: the adapter's register and `reconcile` settle it, and `_exit_outcome_unknown` / `_sell_leg_unresolved` hold the next cycle's exit until the venue says nothing rests on the contract. |
| **Which venue** | An exit is only sent by the process wired to the venue that holds the lot (`_venue_refusal`, unchanged); the retry repeats that gate through `_release_before_exit`. The dials are per process, not per venue; a prod profile (or any real-money venue's credentials) pins both at 0. |

## 2. What the ledger says (JOB 1)

**Sources, never blended.** A read-only COPY of the 20:17 ET backup of the live ledger on 13 Oct
2026 (`order_events` 221 rows, `fill` 117 rows; the copy was opened `mode=ro`), joined to the
recorded option book (`~/.trading-bot/parquet/option_book`, one full-chain row set per cycle) on
contract and cycle clock. The Webull venue only (107 exit orders, 15 Sep to 13 Oct 2026; the
simulator's 4 are excluded). The book that priced an order was found as the first recorded snapshot
of that contract whose `ingest_ts` falls within 30 s after the cycle clock (86 of the 107 orders;
the 21 without a row are 19 of the delayed era and 2 real-time, no book recorded), and every match
was checked by the arithmetic: the order's limit equals `exit_limit(printed bid, unfilled)` for some
whole count of declines on 80 of the 86 -- all 35 real-time and 45 of the 51 delayed; the other six
are delayed-era limits struck from a corrected, lower mark, which this table does not use. Two regimes, reported separately and never pooled: the **delayed book**
(to 25 Sep, `cboe_delayed` / `nasdaq_chain`, a 15-minute-old print) and the **real-time chain**
(`webull_chain`, from 28 Sep; the regime the bot runs in).

### 2.1 Fill rate (every Webull exit order ever recorded)

| regime | orders | filled | cancelled unfilled | fill rate | Wilson 95% |
|---|---|---|---|---|---|
| delayed book | 70 | 30 | 40 | 42.9% | 32-55% |
| real-time chain | 37 | 26 | 11 | **70.3%** | 54-83% |
| all | 107 | 56 | 51 | 52.3% | 43-62% |

By rung, real-time (n filled / n):

| rung | n | filled |
|---|---|---|
| quick_profit | 2 | 0 |
| session_end | 6 | 5 |
| stop | 3 | 3 |
| theta | 4 | 2 |
| time | 21 | 15 |
| trail | 1 | 1 |

(Delayed: theta 6 of 28, stop 5 of 11, target 5 of 10, session_end 4 of 9, time 10 of 12: a
15-minute-old print; it says what the limit rested above, not what the venue would do today.)

### 2.2 By how far the limit sat from the printed bid (real-time chain)

| limit minus the printed bid | orders | filled | cancelled | fill rate |
|---|---|---|---|---|
| 0 ticks (at the printed bid; every FIRST attempt) | 28 | 20 | 8 | 71.4% (Wilson 53-85%) |
| 3 to 8 ticks under (the per-unfilled ladder, after a decline) | 7 | 6 | 1 | 85.7% |
| no recorded book row | 2 | 0 | 2 | |

First attempts (nothing declined before them), real-time: 26 orders, 18 filled (69.2%). Attempts
after a decline: 11 orders, 8 filled (72.7%).

**What the venue did with a limit under its bid** (the paper venue; "fill minus limit" and "fill
minus printed bid" in dollars a share):

| era | filled with the limit UNDER the printed bid | filled above the limit | fill minus printed bid |
|---|---|---|---|
| delayed | 7 | 7 of 7 (+$0.01 to +$0.40) | -$0.73 to $0.00 (the print was 15 minutes old) |
| real-time | 6 | **6 of 6** (+$0.03 to +$0.10) | +$0.02, +$0.02, +$0.02, 0.00, -$0.01, -$0.01 |

Across both eras, 13 of 13 sells that filled with a limit under the printed bid filled ABOVE that
limit; of 56 filled exits none filled below its limit. The paper venue sells at ITS bid, not at the
limit. Confirmed on 18 Sep (the date in the lead's note was 21 Sep; the values are right):
`TSLA260928C00390000` limits 1.71 / 1.86 / 1.82 filled at 2.27 / 2.44 / 2.36 (+$0.56, +$0.58,
+$0.54), delayed era, three STOP exits whose limits were struck from a corrected, lower mark. In the
real-time era 11 of 26 fills priced above their limit (max +$0.10); at the printed bid 15 of 20
filled exactly at the limit, 5 above.

### 2.3 The eight declines at the printed bid, and what the next book said

Real-time exits whose limit WAS the printed bid and that were cancelled unfilled (8). "Next bid"
is the NEXT recorded book's bid, 60 s later: a proxy, not the bid at the cancel time, which no
store holds.

| day, cycle ET | rung | printed bid / ask | limit | next-minute bid | next minus limit (ticks) |
|---|---|---|---|---|---|
| 29 Sep 15:47 | time | 0.62 / 0.64 | 0.62 | 0.60 | -2 |
| 1 Oct 18:08 (UTC) | time | 1.42 / 1.45 | 1.42 | 1.45 | +3 |
| 5 Oct 17:06 (UTC) | time | 1.07 / 1.10 | 1.07 | 1.07 | 0 |
| 5 Oct 19:40 (UTC) | session_end | 0.96 / 0.98 | 0.96 | 0.91 | -5 |
| 7 Oct 16:05 (UTC) | time | 0.64 / 0.65 | 0.64 | 0.58 | -6 |
| 13 Oct 14:00 | time | 0.78 / 0.80 | 0.78 | 0.73 | -5 |
| 13 Oct 14:07 | quick_profit | 1.40 / 1.41 | 1.40 | 1.34 | -6 |
| 13 Oct 14:09 | quick_profit | 1.38 / 1.40 | 1.38 | 1.35 | -3 |

(Times in the first column are the ledger's own clock, UTC for 1 to 7 Oct; 13 Oct is ET.)

* In 6 of the 8 the next book's bid was two or more ticks under the limit; among the 20 real-time
  fills at the printed bid it was in 1 (Fisher two-sided p = 0.0005, a description of 28 orders).
  That is the signature of a bid that ticked down between the read and the venue's decision.
* In 2 of the 8 (1 Oct, 5 Oct 17:06) the limit was at or UNDER the next book's bid and the order was
  declined all the same. A bid that ticked down does not explain those; why the venue declined them
  is NOT VERIFIED (a sub-minute dip the minute book cannot show, or the venue's own matching).
  A concession is not evidenced for these two and is not claimed for them.

**Timing (real-time chain).** The recorded book lands a median 6.9 s after the cycle clock (p10
5.2, p90 9.8), and its quote is a median 6.7 s old when it lands (p10 5.1, p90 9.7; the vendor's
own stamp). A fill is recorded a median 11.2 s after the cycle clock (p10 8.9, p90 15.4, max 20.1);
a cancel at a median 17.5 s (p10 15.3, p90 22.6). On 13 Oct the quotes behind the two declined
sells were stamped 14:07:40 and 14:09:44, and the order cannot have gone out before the chain fetch
was logged (14:07:55, 14:09:53): at least 15 s and 9 s old at the venue. The vendor's stamp of a
quote is therefore 10 to 20 s older than the order that is struck at it.

**What a decline cost, as a description.** All 11 real-time declines were followed by a fill of the
same lot: 6 within 70 to 80 s (the next cycle), one at 136 s, two at 45 to 47 minutes (13 Oct) and two
overnight (6 Oct, theta). The sale that finally executed was $0.11 a contract under the declined
limit on average (median -$0.04, -$124 over the 11; -$57 of it on 13 Oct, -$59 on 6 Oct). That is
the market's path after the decision, not a measured cost of the non-fill, and it is five events.

**Entries, for the same table** (CLAUDE.md section 8 asks that the sibling be said): real-time
Webull entries 26 filled, 6 cancelled, 1 accepted and unresolved (n 33); every limit was the
displayed ask (28 of 28 joined). `docs/audit/research/entry-fill-rate-2026-10-13.md` has the entry
table and recommends against a pay-up on 5 misses. This group changes no entry.

### 2.4 What the data cannot show

* **No venue tape, no sub-minute book.** The store holds one full-chain row set a minute. The bid
  at the instant the venue decided is not recorded anywhere; `place_time_at`, which the venue
  sends, is dropped by the adapter (`entry-fill-rate`, section 2).
* **Why any one order was declined** is inferred, not observed. "The bid ticked down" is the
  reading the next-minute book supports in 6 of 8; it is not a measurement.
* **Time from placement to fill** is not in the ledger (`order_events.occurred_at` is the cycle
  clock). The fill is 8.9 to 15.4 s after it; the book it priced from landed 5 to 10 s after it.
* **The sample.** 11 real-time declines against the 30-observation floor of CLAUDE.md section 5,
  across 13 calendar days. Every cell above is below it. Nothing here is a finding about the
  venue's matching; the table says what happened.
* The paper venue's behaviour (fills at its bid) is the one measured. A real-money venue's marketable
  sell also executes at the best bid, but nothing here verifies that and prod is pinned at 0.

## 3. The rule

| key | paper | bounds | prod (pinned) | what it is |
|---|---|---|---|---|
| `exit_first_concession_ticks` | **3** | 0 to 10 | **0** | ticks UNDER the printed bid the first offer is placed |
| `exit_retry_max_in_cycle` | **1** | 0 to 2 | **0** | extra offers inside the same cycle after a deadline decline |

**The first offer** (`tbot.risk.exits.exit_limit(..., concession_ticks=N)`):

* the printed bid is rounded DOWN to the tick, as it always was; the offer is `N` ticks under it on
  the option grid ($0.01 under $3.00, $0.05 from it; 3.05 steps to 3.00 then 2.99);
* **never above the bid**, never under the $0.01 minimum tick, and **never under 85% of the printed
  bid** (`EXIT_CONCESSION_FLOOR_FRACTION`; rounded up to the grid): three ticks is 2% of a $1.40
  contract and 20% of a $0.15 one, and the floor is what keeps the dial from becoming a discount;
* it is applied AFTER the per-unfilled ladder (5% a declined cycle, cap 50%, unchanged) and takes
  the lower of the two, so a run of declines deepens exactly as it did and the tick term only adds;
* a count that is not a positive whole number (None, a bool, a float, a negative) is zero.

**Which rung gets how many ticks, and why** (`exit_concession_ticks`):

| rung | ticks at the paper dial of 3 | why |
|---|---|---|
| stop, trail, session_end, expiry, unpriceable (`MUST_FILL_REASONS`) | **6** (twice the dial) | they exist to be out; a stop fires because the contract is falling, which is when the venue's bid is most likely under the printed one, and the flatten, an expiry and an unpriceable lot have no better cycle. |
| quick_profit, target, giveback, trend (profit rungs), theta, time, loser_cut | **3** | the rule decided on the printed bid; the margin is the bid's own tick-down in the 10 to 20 s between the quote and the venue. |

No rung is exempt, including quick_profit. The tier's TRIGGER is unchanged (it reads the printed
bid, fresh); the concession only moves the limit, and the venue sells at its own bid. Whether the
factor of two for a stop is right is NOT measured (three real-time stops, all filled at the printed
bid; six session-end exits, five filled): it is a decision, and it is the only place a stop's offer
is anything but the first offer plus the ladder.

**The retry** (`Engine._retry_exit_in_cycle`, one function, called from the one place an exit is
submitted -- today the per-position body of `_run_exits`; when HELD-WATCH-B's `_exit_one` lands the
call moves with it and passes `watch_tick=` for a 5 s tick):

1. the previous order came back from `submit` **terminal, CANCELLED, no fill, no venue refusal**.
   `submit` never returns a non-terminal order; it cancels and polls until the venue says terminal,
   and RAISES when it cannot (that raise marks `_exit_outcome_unknown` and ends the exit for the
   cycle: no retry);
2. the lot is still open in this book;
3. the cycle has `EXIT_RETRY_MIN_LEFT_S` (6 s: the adapter's 4 s floor plus a 2 s poll) of its 30 s
   deadline left, before the requote and after it, **and the venue's order-detail window has room
   for the retry's worst case** (section 3.1). With no `started` clock (a direct drive) there is
   no budget and no retry;
4. `_release_before_exit` is asked AGAIN (clock guard, standing protective sell, and "nothing else
   rests on the contract");
5. `_sell_leg_unresolved` is False (the adapter's own lost-order register, keyed contract and side)
   and `resting_sell_on_contract` answers **False** (not None, not True);
6. the freshest printed bid is read where a reader exists (`Engine.exit_requote`); the answer is
   used only if it is a finite two-sided market, STAMPED by the venue, and not older than the quote
   in hand. Otherwise the retry is priced off the cycle's own book (one dial further down) and the
   order says so (`requoted: false`);
7. a rung that sells a GAIN (`GAIN_REASONS`) is not retried into a bid under the price paid (the
   give-back's own condition); a loss or clock rung has no such condition;
8. the retry's limit is **at most one tick under the declined one** (`exit_retry_limit`): an offer
   is never repeated, and a bid that ROSE since the first offer cannot make the retry a higher
   limit than the one refused (two of the eight recorded declines were limits at or under the next
   book's bid). That gives it its own idempotency key. Each retry concedes `N` ticks more than the
   one before and the ladder deepens per declined offer; the tick term's 85% floor holds against
   the book the retry is priced on unless the ladder itself went deeper; a declined offer already at
   the minimum tick is not re-sent. The retry's order is a separate row in `order_events`;
9. a held-position watch tick (`watch_tick=True`) does not retry in-tick: it has its own attempt
   budget and send path and is re-run five seconds later, so the in-cycle retry is the 60 s cycle's.

Exits are not cost-gated (closing is how risk is reduced), so there is no cost gate to re-run; the
retry takes every gate the first offer took (venue refusal, release, the lost-order block, the
host-clock guard in `_offer_budget`). A retry that fills is booked exactly as the first attempt's
would be and joins the same cool-off; one that does not leaves the unfilled-cycle count at one for
the cycle (the alarm counts cycles, not offers).

**Why three, and what the data does and does not say.** The same eight declines priced at every
dial (repository `exit_limit`, the printed bid of the cycle's own book, one uniform count; no rung
doubling), asked whether the FIRST offer would have been marketable:

| ticks | marketable at the next-minute bid (60 s later) | at the bid interpolated to the cancel time (MODELLED) | most a share under the printed bid |
|---|---|---|---|
| 0 | 2 of 8 | 2 of 8 | $0.00 |
| 1 | 2 of 8 | 7 of 8 | $0.01 |
| 2 | 3 of 8 | 8 of 8 | $0.02 |
| **3** | **4 of 8** | **8 of 8** | **$0.03** |
| 4 | 4 of 8 | 8 of 8 | $0.04 |
| 5 | 6 of 8 | 8 of 8 | $0.05 |
| 6 | 8 of 8 | 8 of 8 | $0.06 |

Under the interpolation two ticks already cover all eight; under the harsher next-minute proxy the
count keeps rising to six. The conceded offers the ladder placed after a decline (3 to 8 ticks) were
filled 6 of 7 at prices within two cents of the printed bid, and a random-walk model of the minute
moves of held-like contracts (60,168 consecutive-book pairs, MODELLED, one pooled sd of 5.1 ticks
a minute; the moves have fat tails, a median absolute move of 2 ticks, so a normal approximation
overstates the middle of the range) puts a drop of three ticks or more inside a 12 s window at
about 14% and two ticks or more at about 26%. **Three is a decision inside the range the data supports (two to six), not a
measured optimum**; the in-cycle retry, a further dial down, covers the rest, and the cost of a
tick that turns out unnecessary is none in every recorded fill (the venue sells at its bid).

### 3.1 The venue's order window, and the 5 s tick (what a sale attempt can cost)

The venue meters its order endpoints (order detail, open orders, history): 30 calls per 60 s on the
sandbox and 2 per 2 s in production, and a call over the limit is a 429 -- on an order's poll, an
order whose fate is unknown. HELD-WATCH-B's tick sells through the same exit function under an
attempt budget (two a minute, one per contract per cycle, a 5 s submit) and refuses to start unless
`WebullBroker.order_query_state(budget)` says the detail window has room for the attempt's worst
case. The retry spends the same window, so it asks the same question of the same reading, and a
tick never retries.

Worst case per `submit` of budget `b` seconds (the adapter's own arithmetic: a detail poll every
0.35 s until the 2.5 s cancel reserve, the cancel's confirming reads, and three more for the
standing-sell release and re-arm): **4 s: 17, 5 s (a tick): 20, 6 s: 22, 8 s (the cycle's ceiling):
28 detail calls**, one place, one cancel, and one open-orders read for the release.

| attempt | place | cancel | detail (worst case) | open-orders reads |
|---|---|---|---|---|
| a tick's sale (first offer only; the tick's own 5 s budget) | 1 | 1 | 20 (HELD-WATCH-B's number, unchanged) | 1 |
| the same with `exit_first_concession_ticks` 3 | 1 | 1 | 20 | 1 |
| the 60 s cycle's first offer | 1 | 1 | up to 28 | 1 |
| the 60 s cycle with the retry | 2 | 2 | up to 28 + the largest retry budget that fits the window | 3 |
| a tick, in-cycle retry | **0** | **0** | **0** | **0** |

* **The concession changes no count.** It is a price; `test_the_first_offer_made_more_venue_calls_
  with_a_concession_than_without` counts place, cancel, detail and open-orders reads of a declined
  first offer against the real adapter at dial 3 and at 0 and they are equal (1, 1, 2, 1 under the
  test's fake clock; the worst-case arithmetic above is the bound, not these).
* **A tick never retries in-cycle.** The call is `_retry_exit_in_cycle(..., watch_tick=True)`, which
  returns before anything is read or sent; `test_a_tick_retried_in_cycle_and_spent_the_attempts_the_
  watch_budget_counted` hands it a declined order and the real adapter's counters do not move, while
  the same call from the 60 s cycle goes. The next tick, five seconds later, is the tick's retry, and
  it is the watch's own attempt (counted by its budget).
* **The cycle's retry cannot exhaust the window.** `Engine._retry_submit_budget` takes the largest
  of 8, 6, 5 and 4 seconds, no more than the cycle has left, whose worst case fits in the room the
  adapter reports; with none that fits there is no retry and the line says how much room there was
  (`test_a_retry_started_with_the_order_detail_window_spent`: 6 left, 17 needed, one place). The
  chosen budget is handed to the adapter (`test_the_retry_was_given_a_whole_eight_seconds_it_could_
  not_afford`: 18 left after the first offer, so a 4 s retry). The whole cycle with a never-filling
  venue stays inside 30 detail calls (`test_the_retry_left_a_cycle_with_more_order_calls_than_the_
  window_holds`: 2 places, 2 cancels, 3 open-order reads, at most 30 detail).
* **The retry makes the tick's gate refuse more often, in the safe direction.** The detail calls a
  retry spends are in the window the tick's gate reads, so a minute that had a retry has less room
  for a tick and the tick waits. It is the adapter's own count and does not see another process on
  the key.
* **A shorter retry has a shorter poll.** A 4 s budget is a 1.5 s poll window against the first
  offer's 5.5 s: a fill that takes 2 s to land is cancelled first. That is the price of staying
  inside the venue's limit, and the reason the retry is not sized at 8 s unconditionally. NOT
  measured: how often a real retry gets the full 8 s.

## 4. The replay (a DESCRIPTION, below any floor)

The eight real-time declines at the printed bid of section 2.3, priced with the repository's own
`exit_limit` / `exit_concession_ticks` at the paper dial (3), on each cycle's own recorded book
row, then asked whether each offer was marketable (limit at or under the bid) against the NEXT
recorded book's bid and against a linear interpolation to the cancel time (MODELLED). The retry is
priced off the SAME book (history holds no sub-minute re-read), one dial further down.

| day, cycle | rung | printed bid | old limit | new first offer | new retry (same book) | next-minute bid | marketable at the next-minute bid: old / first / retry | at the interpolated bid: old / first / retry |
|---|---|---|---|---|---|---|---|---|
| 29 Sep 15:47 | time | 0.62 | 0.62 | 0.59 | 0.56 | 0.60 | n / Y / Y | n / Y / Y |
| 1 Oct 18:08 | time | 1.42 | 1.42 | 1.39 | 1.34 | 1.45 | Y / Y / Y | Y / Y / Y |
| 5 Oct 17:06 | time | 1.07 | 1.07 | 1.04 | 1.01 | 1.07 | Y / Y / Y | Y / Y / Y |
| 5 Oct 19:40 | session_end | 0.96 | 0.96 | 0.90 | 0.84 | 0.91 | n / Y / Y | n / Y / Y |
| 7 Oct 16:05 | time | 0.64 | 0.64 | 0.61 | 0.58 | 0.58 | n / n / Y | n / Y / Y |
| 13 Oct 14:00 | time | 0.78 | 0.78 | 0.75 | 0.72 | 0.73 | n / n / Y | n / Y / Y |
| 13 Oct 14:07 | quick_profit | 1.40 | 1.40 | 1.37 | 1.33 | 1.34 | n / n / Y | n / Y / Y |
| 13 Oct 14:09 | quick_profit | 1.38 | 1.38 | 1.35 | 1.31 | 1.35 | n / Y / Y | n / Y / Y |

At the next-minute bid the old limit was marketable in 2 of 8 (the two the venue declined for a
reason the minute book cannot show), the first offer in 5 of 8, and the retry in 8 of 8; under the
interpolation the first offer in 8 of 8. Of the five exits sent on 13 Oct, three were declined
(14:00, 14:07, 14:09) and two filled. The two declined quick-profit sells would have been
marketable at the next-minute bid on the retry (1.33 against 1.34; 1.31 against 1.35), which sells
at the venue's bid of about $1.34 to $1.35 ($8 to $9 over the price paid) where the lot actually
sold at $1.12 (-$14). **That is a description of one lot.** It does not say the exit was a good
one: on that lot the ladder's own next rungs, the give-back, and every other rule are unchanged,
and the same concession on a lot whose bid keeps falling sells it at a falling bid.

## 5. What this does NOT claim

* **Not a finding, not an edge.** 11 real-time declines in 13 days against a floor of 30. The
  concession is a decision acted on by the operator's request and the shape of the data, recorded
  with its sample so the next 30 can judge it.
* **Not a better price.** The venue sells at its own bid. The concession can only change whether a
  decided exit executes. A bid that ticks down is sold at the lower bid; a bid that would have
  bounced is not waited for. On a falling book the retry sells into the fall.
* **Not a fix for the two declines the next-minute book does not explain** (1 Oct, 5 Oct 17:06).
* **Not verified on a real-money venue.** Prod is pinned at 0 and 0 at every door.
* **Not a change to the ladder.** The 13 Oct QUICK_PROFIT lot sold at $1.12 by the TIME rung is
  also what the give-back, the stop and the clock would have done; nothing here moves a rung.
* **Not measured: the factor of two on a stop**, and the six-second budget floor (set from the
  recorded fill latencies and the adapter's 4 s floor, not from a test of a slow cycle).

## 6. Rollback, deployment, and every door

**Rollback needs no deploy and is rows to SET, not rows to clear:** `exit_first_concession_ticks`
0 and `exit_retry_max_in_cycle` 0 (settings rows, or `TBOT_EXIT_FIRST_CONCESSION_TICKS=0` and
`TBOT_EXIT_RETRY_MAX_IN_CYCLE=0`), then a restart. The built-in defaults ARE the decision, so
deleting a 0 row re-seeds 3 and 1: `standing_rollback_rows` names both so a bare
`python -m tbot.storage.config_sync --apply` leaves them. Both keys are NEW, so there is no stale
seeded row to clear on deployment: merge, start.

| door | test |
|---|---|
| loader default (a prod profile, nobody asked) | `test_the_concession_reached_a_prod_profile_at_the_loader_default` |
| an environment line | `test_the_concession_reached_a_prod_profile_through_the_environment` |
| a real-money venue's credentials | `test_the_concession_reached_a_prod_profile_through_a_real_money_venues_credentials` |
| a settings row, and `enforce_profile` called again | `test_the_concession_reached_a_prod_profile_through_a_settings_row` |
| the boot (`app.build`: rules and reader) | `test_the_concession_reached_a_prod_profile_through_the_build` |

The boot line (`exit fill (paper): the first offer of an exit is placed 3 tick(s) under the printed
bid (6 on a stop, trail, session end, expiry or unpriceable lot) ...`) names both values and the
source of each (default, settings row, environment, or the profile that pinned it).

## 7. Verified, and not

Verified by test (fakes, no network): the pricing on the grid and its floor; the per-rung ticks
through the engine; the 13 Oct replay with the old and the new rules; the retry in the same cycle;
every refusal of a second sell (resting, unreadable, unresolved register, raised first submit,
partial fill, raised retry); the clock budget, before the requote and after a slow one; the
requote's refusals (unstamped, older, one-sided, crossed, NaN, naive) and the closure the build
hands the engine; a retry that is never above the declined offer; the watch tick's guard; every
prod door; the rollback rows against the sync tool; the boot line. Every named test was
mutation-proven: the defect reinstated, the named test fails, the file restored, `git diff` clean.

**Not verified:** any behaviour on the live venue; how many detail reads a real declined order
takes (the counts above are the adapter's worst-case arithmetic and a scripted venue's fake clock); whether a retry at 5.5 s plus a requote fits a
real cycle at the p99 (the budget is checked, not measured); the snapshot endpoint's real latency
for one contract inside a cycle; whether `refresh` is allowed a request when the held watch has
spent its share (it is skipped, never waited for, and the retry falls back to the cycle's book);
the factor of two; anything about an entry.

## Proposed CLAUDE.md paragraph

(For the lead to place under section 4; this group does not edit `CLAUDE.md`.)

- **An exit is offered a few ticks under the bid, and once more in the same cycle (EXIT-FILL, 13 Oct
  2026, paper account only).** The +$12 tier fired twice on a fresh printed bid; both sells were
  struck AT it and cancelled at the 5.5 s deadline, and the lot was sold a cycle and $0.28 later.
  The ledger's 37 real-time exit orders were declined 11 times; a limit at the printed bid filled 20
  of 28, in 6 of the 8 declines the next minute's bid was two or more ticks under the limit, and
  every sell that filled with a limit under the printed bid filled ABOVE that limit (13 of 13): the
  paper venue sells at its own bid. So `exit_first_concession_ticks` (3; a stop, trail, session
  end, expiry or unpriceable lot twice that; never above the bid, never under 85% of it) places the
  first offer under the printed bid, and `exit_retry_max_in_cycle` (1) re-offers a declined exit
  inside the same cycle, a dial further down, only after the previous order is CONFIRMED terminal
  and the venue positively says nothing rests on the contract (never two live sells on one lot),
  with 6 s of the cycle left and the venue's order-detail window holding the retry's worst case,
  off the freshest stamped bid where one can be read; a held-position watch tick never retries in
  the cycle. A rung that sells
  a gain is not retried into a bid under the price paid. **Paper only, and enforced:** a prod
  profile or any real-money venue's credentials runs both at 0 at every door
  (`EXIT_FILL_PINNED`). Rollback needs no deploy and is two rows to **set**, not clear (both 0,
  or the `TBOT_*` lines), then a restart; the boot line names both values and their sources.
  **Not claimed:** 11 declines against a floor of 30; the venue sells at its bid, so this changes
  whether a decided exit executes and not what it sells for; two of the eight declines are not
  explained by a falling bid; the factor of two on a stop is a decision. A hypothesis acted on by
  the operator's request, with its sample recorded (`printed_bid`, `concession_ticks`,
  `retry_in_cycle` on every exit order) so the next 30 can judge it. Detail: `docs/exit-fill.md`.
