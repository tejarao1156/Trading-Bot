# PRD: Potential Buys — the watchlist of trades not yet justified

**Status:** analysed 2026-09-04 against the live market, then built.
**Asked for as:** "if it reaches this price it might go up and I am planning to
buy that... based on learning loop... has to learn from mistakes."

---

## 1. Why this is worth building

The bot currently answers one question — *should I trade right now?* — and
answers it "no" almost every time. That is honest but useless as a display: the
operator sees nothing and cannot tell the difference between "nothing is close"
and "everything is one headline away".

Measured on the live chain, 2026-09-04, spot $351.55:

| Fact | Value |
|---|---|
| Affordable contracts inside the delta band | 31 |
| That would clear 75% **if a strong story broke** | **23** |
| Live best news confidence | 39% |
| News confidence those contracts need | 85% |
| Gamma walls in the front expiries | $350, $370, $400 |

So the system is not idle. It is loaded, and the only missing input is
identified and measurable. A Potential Buys tab makes that visible, and turns a
blank screen into a specific statement: *these 23 contracts, this much more
evidence, or this price.*

---

## 2. What a watch is

A **watch** is a contract the bot would buy if one named condition changed,
together with the probability that it changes and what happened last time.

```
watch = (contract, trigger, confidence_if_triggered, probability, precedent)
```

Four trigger kinds, because the reasons a trade is not yet justified are
genuinely different and collapsing them would hide the useful one.

| Trigger | Meaning | Fires when |
|---|---|---|
| `PRICE` | The underlying must move first | Spot reaches a level |
| `NEWS` | The story is real but thin | A cluster reaches the needed confidence |
| `VOLATILITY` | The option is too expensive | Implied falls to or below realised |
| `CHART` | Direction is not confirmed | Momentum rises into an overbought RSI |

The `CHART` trigger fires on one side only, and that asymmetry is measured
rather than an oversight. `Regime.direction` (`src/tbot/compute/regime.py:61`)
returns `"up"` when momentum is rising and extension is overbought, and
`"unclear"` in every other state. **There is no `"down"` leg.** Falling momentum
with an oversold RSI used to read `"down"` on the strength of the
`RSI < 25, 5m, overlapping` row — n=140 with overlapping windows, which is
exactly the sample the study's own method discards, because overlapping forward
returns count one move many times. The oversold row that survives the method
says the opposite: 56.0% up over 50 independent observations against a 48.7%
base. So the chart was originating a direction its own measurement contradicts,
and `conviction.chart_path` turned that into a put at up to 0.90 strength. The
leg was removed on 2026-09-09. A watch whose binding constraint is `CHART` is
therefore waiting for one specific state, not for "the chart to make up its
mind".

Judging a direction and originating one remain different jobs, and only the
second was unsupported: `Regime.factor` still penalises a `"down"` view arriving
from the news path on an oversold, falling chart.

The operator's phrasing — "if it reaches this price it might go up and I am
planning to buy" — is the `PRICE` kind. The other three exist because the
measurement above shows the binding constraint today is `NEWS`, not price, and a
tab that only showed price triggers would be silent about the real blocker.

### Where price levels come from

Not invented. Three sources, in order:

1. **Gamma walls, per expiry.** Measured 2026-09-04: front-expiry call wall
   $360, five-day $400, seven-day $370. These are where dealer hedging
   concentrates and therefore where price tends to stall or turn — a natural
   target and a natural trigger. They must be per expiry: pooled across all 21
   expiries the call wall and put wall were *both* $350, which carries no
   information.
2. **The gamma flip.** Crossing it is a volatility-regime change, not a
   direction, so it triggers a re-read rather than a buy.
3. **The contract's own break-even**, from its delta and the cost of holding it.

### Probability the trigger fires

From the option market's own implied volatility, using the reflection principle
for a barrier touch:

```
z = ln(L / S) / (σ √t)
P(touch before expiry) ≈ 2 · (1 − Φ(|z|))
```

This is deliberately taken from the market's price rather than from a fitted
model. It is the market's own probability, and using it means the watchlist
cannot claim a move is likelier than the price of the option implies.

---

## 3. Learning from mistakes

The operator's requirement, and the part that makes this more than a screen.

Every watch that fires is recorded the same way a trade is: what was believed,
before the outcome. Then:

1. **Did the trigger fire?** A watch that never fires is not a failure; a
   watchlist full of never-firing watches is.
2. **When it fired, was the trade good?** The existing learning loop already
   records decisions and settles them after a full holding window.
3. **Per trigger kind and per event class**, the hit rate accumulates.

The watchlist is then **ranked by measured hit rate**, not by confidence alone —
but only once a kind has 30 observations. Below that it is ranked by confidence
and labelled *unvalidated*, because a hit rate from four watches is not a hit
rate.

This is the mechanism by which "learn from mistakes" becomes concrete: a trigger
kind that keeps firing into losses sinks down the list and eventually stops
being proposed, without anybody editing a threshold.

---

## 4. What it must not do

- **It must not become a second path to trading.** The watchlist proposes
  nothing and places nothing. It is read-only, like the rest of the dashboard,
  and the risk engine remains the only route to an order. Enforced by test.
- **It must not invent probabilities.** Every probability comes from the
  contract's own implied volatility. Where that is missing, the watch says
  `unknown` rather than assuming.
- **It must not present an unvalidated hit rate as a finding.** Below 30
  observations the label is *insufficient*, consistent with every other
  statistic in the system.
- **It must not show what cannot be bought.** Affordability, liquidity and delta
  gates apply before a watch is created, for the same reason they apply before
  ranking: a list topped by contracts the account cannot afford wasted a full
  session once already.

---

## 5. Acceptance criteria

| # | Criterion |
|---|---|
| A1 | With no actionable trade, the tab lists the contracts that are close and names the single binding constraint for each |
| A2 | Each price trigger carries a probability derived from the contract's own implied volatility, or `unknown` |
| A3 | Trigger levels come from per-expiry gamma walls, never pooled |
| A4 | A watch whose trigger fires is recorded before its outcome is known |
| A5 | Hit rate by trigger kind is reported only at 30+ observations, else `insufficient` |
| A6 | The watchlist cannot place an order; asserted by test |
| A7 | Only affordable, liquid, in-band contracts appear |
| A8 | A watch expires when its contract does, and never lingers |

---

## 6. Interface

A panel titled **Potential buys**, showing per row:

```
CALL 370 · 5d · $123      needs: TSLA $362.50 (+3.1%)   P≈34%   [unvalidated]
   why: 88% confident if triggered · call wall $400 above · IV cheap (-9.6%)
   last time: RECALL n=4 — insufficient to conclude
```

Sorted by measured hit rate where one exists, otherwise by confidence, with the
distinction visible rather than hidden.
