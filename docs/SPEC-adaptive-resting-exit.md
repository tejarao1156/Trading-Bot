# The adaptive resting exit — the operator's design

**Recorded 2026-09-21, in the operator's own framing. This supersedes the
PRD's B2/B4/B5/B6 items, which described pieces of it without the whole.**

---

## The design

> *"Just in case the server might go down — have a limit sell price, so whenever
> it reaches that particular point, it sells. Or limit stop, whatever is good
> for that particular contract.*
>
> *There might be a sudden pump. So you can keep on updating the price if you
> think it goes up. You bought at $1.00 and predicted $1.50, but re-analysis
> says it might go beyond that — so you can keep updating the sell price. But if
> you think the momentum is falling, you can keep the sell price near, so that
> when it touches, it will sell."*

Three properties, in order of importance:

1. **It survives us.** The order rests at the venue. If this process dies, the
   position still closes. Today's four-hour deadlock and tonight's
   nothing-resting state are both instances of not having this.
2. **It is chosen per contract**, not one fixed rule — a limit sell where the
   upside is the point, a stop where protection is.
3. **It is alive.** The resting price moves as the view changes: **up** when the
   evidence says further, **nearer** when momentum fades, so the gain is taken
   rather than given back.

---

## What the venue actually supports — probed, not assumed

All verified by `preview_order` (non-mutating) on 2026-09-21 against the real
held contract.

| | verdict |
|---|---|
| Resting `SELL LIMIT`, `SELL_TO_CLOSE`, `DAY` | ✅ **accepted** — `estimated_cost 129, fee 0.07` |
| Resting `STOP_LOSS_LIMIT` | ✅ accepted |
| A **second** resting sell on the same lot, sent as a separate request | ✅ **accepted** |
| Both legs in **one** request — `OCO`, `STOP_LOSS_PROFIT`, `OTOCO`, `MASTER+OCO`, two plain | ❌ all `417 OPENAPI_PARAM_ERR invalid combo_type` |
| Native `TRAILING_STOP_LOSS` on options | ❌ `417 invalid trailing_type` |
| Amending a live order — `replace_order(account_id, modify_orders, client_combo_order_id)` | ✅ exists; **this is the "keep updating" mechanism** |

**Payload shape that works** (getting it wrong gives `417 invalid
instrument_type`): the leg's `symbol` is the **root** `TSLA`, not the OCC, and
the leg carries `instrument_type: "OPTION"`, `strike_price`,
`option_expire_date`, `option_type`, `market`.

---

## The one hard constraint: no OCO

The venue will hold two resting sells, but **it will not link them.** If one
fills, the other keeps resting — and a later move fires it against a position
that no longer exists. That is a naked short.

`webull.py`'s own comment: *"Two resting sells on a one-lot is a naked short
this codebase cannot close — `Portfolio.apply_fill` refuses the second sale, so
the venue and the book diverge permanently and silently. It is the failure that
killed all four designs considered before this one."*

**The short is bad. The silence is worse.**

So either:
- **one resting order at a time** (the operator's later call: *"you can have the
  sell price, you can ignore the stop"*), or
- **two, plus a cancel-on-fill** that runs every cycle and makes any divergence
  loud rather than silent.

---

## Why this waits for live data — measured today

| time | the bot's mark | the real price |
|---|---|---|
| 10:02 | $0.945 | **~$1.10** |
| 10:14 | **$1.14** | ~$0.90 |

**Amending the sell price off that mark would have raised the target at the
exact moment the real price was falling** — chasing a high that never existed,
then sitting above the market while the position decayed.

The ratchet is only as good as the price driving it. With Webull's live
underlying the corrected mark is trustworthy enough to amend against; without
it, it is not.

**Dependency: live underlying → corrected mark → adaptive amend.** In that order.

---

## Build order

| step | what | gate |
|---|---|---|
| **1** | **The parser.** Cancel what you cannot read is impossible; so is amending it. | *in build now* |
| **2** | **One resting order per lot**, placed on entry, chosen per contract. Survives process death. | after 1 |
| **3** | **Amend on a corrected mark** — raise when the evidence extends, move nearer when momentum fades. | **needs live underlying** |
| **4** | **Two legs + cancel-on-fill**, only if the divergence can be made loud. | after 3 |

Requirement zero applies to every step: off by default, one switch, a measured
before/after, and **a read path before a write path** — the rule whose absence
cost four hours and −$53 on 2026-09-21.

---

# The operator's refinement, 2026-09-21 23:5x — a climbing stop, not a target

> *"Whenever you're buying a $100 contract you put the sell for $1000 — but you
> keep tracking the price and if you think it's an exit price you exit. Or else
> you don't put a sell order, you put a stop price, so whenever you think it
> reaches a maximum then you sell it."*

Two designs. **The second is correct and the first is not.**

## Why the far-away limit fails

A $1,000 limit on a $100 contract insures against nothing. If this process
dies, it never fills — and *surviving the process dying* was the whole reason
to rest an order at the venue. It pays the complexity and collects none of the
insurance.

## The climbing stop

| property | |
|---|---|
| Downside | capped — it is a stop |
| **Upside** | **uncapped — there is no ceiling** |
| Process dies | it still rests, still fires |
| "When it reaches the maximum" | you never know the maximum in advance. **A trailing stop does not need to** — it follows the high and fills on the reversal |

**The invariant that makes it safe: the stop moves UP only. Never down.**
Raising it banks gains. Lowering it widens a loss after the fact, which is the
one thing a stop must never do.

## The measurement that settles it

Every sell in the record, against the recorded book for the two hours after:

| exit type | left on the table | and |
|---|---|---|
| the 4 **TARGET** exits | **+$42 total** | sold within pennies of the local top every time |
| the **STOP** exits | **+$290** | *and lost $194.48 on top, 0 wins in 6* |

Worst single case: `TSLA260921C00375000` stopped at **$0.75** and traded
**$1.91** within two hours — sold at **39% of what it reached, 55 seconds after
entry**. Runner-up: `P00355000` stopped at $0.64, reached $1.48.

**The fixed target is not the leak. The stale stop is.** Those stops fired on a
15-minute-old bid, at the bottom of dips that had already reversed on the live
tape.

## The design

1. **On entry** — rest a stop at the venue. It survives everything.
2. **Every cycle** — if the price makes a new high, **raise the stop**. Never lower.
3. **It fills on a real reversal**, never a phantom one.

`replace_order(account_id, modify_orders, client_combo_order_id)` exists and is
the amend mechanism. **Webull has no native trailing stop for options** —
probed: `417 invalid trailing_type` — so the trailing is ours to compute.

## Why it waits for live data, in one measurement

At **10:14** today the bot displayed **$1.14** while the real price was
**$0.90**. A stop trailed against that mark would have ratcheted to a high that
never existed, then fired on the way "down" from a phantom.

**Live underlying → corrected mark → safe to trail.** In that order, and the
order is not negotiable.
