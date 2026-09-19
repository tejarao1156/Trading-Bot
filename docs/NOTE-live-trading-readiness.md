# Note — before this bot trades real money

Recorded 2026-09-19, on the operator's word that a production brokerage account
— Webull, Robinhood or Interactive Brokers — will be supplied in future for
**live trading, not paper**.

**Nothing is being built for this now.** This exists so that when the day comes
the constraints are already written down rather than discovered.

---

## 1. The architecture is ready. The strategy is not.

Adding a venue is genuinely small. `Broker` is an ABC with five methods:

    submit · cancel · get_order · reconcile · set_cycle_budget

`SimulatedBroker` and the Webull adapter both implement it, `venue` travels with
every fill and round trip, and the risk engine never knows which venue it is
talking to. **A new broker is an adapter, not a rewrite.**

The problem is not the plumbing.

## 2. The bot's own readiness gate says NOT READY — and says why

Read live today:

    ready:            False
    trades:           16   against a floor of 30
    trading_days:      7   against a floor of 15
    win_rate:        0.375
    wilson_low:      0.185   breakeven 0.149   margin +0.036
    max_drawdown:    0.1575

    "16 trades against a floor of 30; below the floor a statistic is
     insufficient, not a finding"
    "7 trading days against a floor of 15; 16 trades across 7 days is one
     market condition sampled 16 times"

That second line is the one to take seriously. Sixteen trades in seven days is
**one market** sampled sixteen times — not sixteen independent tests of an edge.

Measured separately: expectancy is **+$8.00 ± $16.6 per trade, 0.51 standard
errors from zero**. Five independent tests put direction at chance. **This bot
has not demonstrated an edge**, and real money should not be the experiment that
finds out.

## 3. The thing that stops a runaway loss has never executed

Straight from the live protection panel:

> *"Every protective order is STOP_LOSS_LIMIT / SELL_TO_CLOSE / DAY. That
> options accept it, and that a sell on an option can only be DAY, are
> **DOCUMENTED AND NOT MEASURED: no order of any type has ever been placed
> through this adapter.**"*

On paper, an unplaced stop costs nothing: the bot is its own counterparty and
the exit logic runs in-process. **On real money it is the only thing standing
between a gap-down and the whole position**, and it has never once been proven
to work at a venue.

**This is the single hardest blocker**, and it is not about the strategy. Before
any live account:

1. Place one real protective order at the venue and read it back.
2. Kill the process while a position is open and confirm the stop survives —
   that is the entire point of a resting order.
3. Confirm the venue's behaviour on a DAY stop at the close.

## 4. A number the readiness gate is currently reading wrong

`net_after_costs: 711.95` is inflated. It comes from the concurrent-lot defect
fixed on 2026-09-18, where three lots of one contract each booked the position's
full $241. Settlement is fixed; the three lessons already on disk keep their
values and will not wash out until real trades dilute them.

**If the gate ever reaches its 30-trade floor while those rows are still in the
sample, it will judge readiness on a number roughly three times too large — in
the loosening direction.** Re-check before trusting a READY verdict.

> **Measured 2026-09-19: it is 6.8×, not 3×.** The `fill` ledger FIFO-paired
> within contract gives **13 round trips, 4 wins (30.8%), +$103.95**, and
> `/api/account` independently reports equity **$1,103.95** against a $1,000
> float — the same $103.95, to the cent. The gate reports **$711.95 over 16
> trades**. The book and the ledger agree; the gate is the outlier.
>
> The cause is confirmed: the gate reads
> `state.learning_loop.reflections.resolved`, where `outcome.realised_pnl` is the
> **cumulative** realised figure for the contract rather than the round trip's.
> Contracts 15, 32 and 38 were each traded 2–3 times in one session, so each
> reflection books the contract's whole run — which is also why 16 trades are
> counted where 13 round trips exist.

## 5. Venue-specific realities

| venue | options API | note |
|---|---|---|
| **Interactive Brokers** | yes, documented, supported | technically the strongest choice. TWS/Gateway must run, which is an operational dependency this bot does not have today |
| **Webull** | yes — already implemented | production has **no paper mode**: `api.webull.com` is real money. There is no sandbox to rehearse against |
| **Robinhood** | **no official API** | options trading through unofficial/reverse-engineered clients. That is a terms-of-service question before it is an engineering one, and this repo's rule is explicit: *"Terms of service are respected. Sources that prohibit automated access are disabled by default with the reason stated in code."* |

## 6. What must be true first

Not a wish list — these are the repo's own gates, already implemented:

* **The readiness gate passes**: two books, each 30+ trades over 15+ trading
  days, net positive after costs, Wilson lower bound above break-even.
* **A protective order has been placed, read back and survived a restart** at
  the venue that will hold the money.
* **The inflated lessons have washed out** of `path_performance`, or been
  corrected deliberately.
* **The float is explicit and small.** The $1,000 mandate is enforced by
  `rebuild_portfolio(conn, config["capital"])` and every risk cap is a fraction
  of it. A production account's real balance must never become
  `AccountState.equity` — there is already a warning about this, because
  Webull's paper account shows $1,000,000 and the bot correctly ignores it.
* **`TBOT_DRY_RUN` and the venue arming are host actions**, never shipped
  defaults, so a container or a CI run can never reach a live venue.

## 7. The honest recommendation

Live trading is an **adapter plus four gates**, and the adapter is the easy part.
The strategy has not earned it yet: 16 trades, 0.51σ from zero, one market
condition, and an untested stop.

The cheapest way to get there is not a new broker. It is **more paper trades** —
the gate needs 30 over 15 days and has 16 over 7 — and **proving the protective
order works** at a venue while nothing is at stake.

When the account arrives, the fastest safe path is: wire the adapter, arm it
with the float at its smallest, prove the stop, and let the readiness gate decide
rather than the calendar.
