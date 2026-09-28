# PRD — a learned confidence, per contract, that means what it says

Requested 2026-09-18: *"For each contract show the current confidence level.
Generalise at the top what confidence rate has to be reached to buy it. It has
to be iteratively incremented and learn, so the next trade is more confident.
Main purpose is to make money."*

---

## 1. The problem, stated exactly

The panel shows two numbers side by side that are **not the same kind of
quantity**:

    threshold   0.40    a strategy CONVICTION score -- unitless, uncalibrated
    break_even  51.4%   a PROBABILITY that contract must exceed to pay

A reader is invited to compare them and they are not comparable. 0.40 is not
"40% likely"; it is a score built from source reliability x corroboration x
recency, combined through a noisy-OR. Measured, these asserted scores are **five
times overconfident** (reliability slope 0.208; at a predicted 0.4415 the
realised frequency was 0.5200 -- the wrong side of even).

So the honest answer to *"what is the current confidence that this will make
money"* is today: **nobody knows.** `mean_reversion` is 3 wins from 4,
`opening_drive` 1 from 3, and both are correctly reported `insufficient`.

## 2. The root cause — two records, only one of which gates anything

    signal_reading    graded every cycle; independent count a handful per day
                      (the "~78 a day" once written here is an unmeasured ceiling)
                      read by: engine, app, signal_desk, storage
                      read by anything in learning/: NOTHING

    path_performance  ~3 graded observations per day (round trips only)
                      read by: earned_confidence, calibration, the whole
                      learning stack -- this is the one that GATES

`earned_confidence` reads `path_performance` only. **The fast record grades
itself every minute and gates nothing.** That single disconnection is one reason the
30-observation floor is slow to reach; measured, the fast record is itself only
a handful of independent observations a day, so it shortens the wait without
removing it, and it is why no number on the page has ever earned the right to be trusted.

## 3. What gets built

### 3.1 Connect the fast record to the gate
`earned_confidence` gains a second source: the graded `signal_reading` record
for the same tag, via `score_by_tag`, which already computes an honest
**independent** count (a greedy pass keeping only readings at least one horizon
apart -- 20 readings a minute apart on a 5-minute horizon score as 4, not 20).

**Tiers are never blended.** The reading record and the fill record measure
different things and must be carried separately:

| record | measures | what it cannot tell you |
|---|---|---|
| `signal_reading` | P(direction correct) over 5 minutes | whether the spread was cleared |
| `path_performance` | P(round trip profitable) | anything, at n=4 |

A direction that was right still loses if it does not clear the spread. So the
reading record supplies **P(direction)**, and the trade decision compares it
against the contract's **break-even**, which is precisely the hurdle the spread
imposes. That is the correct pairing, and it is why break-even is per contract
while the learned rate is per strategy.

### 3.2 The number shown per contract
For every row in "what it is looking at":

    P(direction)   the learned rate of the strategy that would propose it,
                   Wilson LOWER bound, never the observed rate
    needs          that contract's own break-even, from its premium and spread
    verdict        P(direction) - needs, and whether it clears

Until a tag reaches 30 independent observations the cell reads **"learning --
N of 30"**, never a number. A score shown before it is earned is the failure
this whole document exists to prevent.

### 3.3 The bar at the top
The generalised statement the operator asked for:

> **"Buys when a strategy's learned rate beats that contract's break-even."**

Not a fixed 0.40. The bar is **per contract**, because the spread differs per
contract -- measured live, break-even ranges 51.3% to 54.2% across the same
watchlist at the same instant, a 2.9-point spread. A single global threshold
cannot express that and never could.

The header also carries the learning state: how many tags have earned a rate,
and how far the rest have to go.

### 3.4 Iterative improvement
This is what makes it "learn":

* every cycle, every signal's reading is graded on a 5-minute horizon
* `score_by_tag` recomputes the independent record
* `earned_confidence` recomputes the Wilson lower bound
* the panel shows the new number

**Correction (2026-09-28).** This section used to say that a tag would cross
the 30-observation floor inside a single session, on the strength of a figure of
78 independent observations per signal per day. That was wrong. 78 is a
theoretical ceiling (390 one-minute readings over a 5-minute horizon) that was
never measured; readings arrive in bursts and overlap, and the measured
independent count is a handful a day
(`docs/audit/DESIGN-learning-speedup-2026-09-27.md` F4-F5). On 2026-09-28
`/api/learning` reported 39 observations in the learning record and nothing at
its 30-per-category floor. Until a category reaches 30 independent observations
the panel says "learning, N of 30" and no rate is shown; how many sessions that
takes is **not established**, and no date is promised here. The number moves
between one trade and the next only once a floor is reached.

**Learning moves part way, never all the way.** `earned_confidence` already
takes `min(max(prior, lower), ceiling)` and demotes rather than promotes when the
evidence is poor. That property is preserved exactly.

## 4. What is deliberately NOT built

* **No new score.** Every number shown comes from a record that already exists.
  A second implementation of a decision is a second decision.
* **No asserted confidence presented as a probability.** The conviction score
  stays visible as what it is -- a score -- and is never relabelled.
* **No trading change in this PRD.** The acting threshold, the risk rules and
  the exits are untouched. This makes the existing decision *visible and
  earned*; changing what the bot buys is a separate decision with its own
  evidence bar.
* **No claim that this produces profit.** A learned P(direction) above a
  contract's break-even is a necessary condition, not a sufficient one. Direction
  has been measured at ~50% over 1,492 out-of-sample sessions; if the learned
  rate converges there, the panel will say so honestly and nothing will clear.
  **That is a successful outcome for this feature, not a failure.**

## 5. Edge cases

1. **n < 30** -> "learning, N of 30". Never a number, never a default.
2. **Overlapping readings.** 390 readings a day on a 5-minute horizon are at
   most ~78 independent facts (a ceiling, never measured; the live count is far
   lower), not 390. `score_by_tag`'s greedy pass is the only count
   that may be used; a naive count inflated a z of 5.36 out of ~15 real
   observations once already.
3. **Tier blending.** The reading record and the fill record are never averaged.
   Separate columns, separate provenance.
4. **P(direction) is not P(profit).** Stated on the panel, not buried here.
5. **A tag with no readings** -> absent, not zero.
6. **Regime change.** A rate learned in one volatility regime may not hold in
   another; the record is rolling, and the window must be stated.
7. **Ceiling.** `earned_confidence` caps at 0.95. Nothing may display 100%.
8. **Asymmetric payoff.** `Claim.break_even`'s docstring records that a constant
   break-even admits losing rules -- target1%/stop3% hits 65.2% and still loses.
   The per-contract break-even used here is the symmetric +50/-50 pair the exits
   actually run, so it is valid; it must be recomputed if the exit pair changes.
9. **A signal that stops firing** keeps its stale record. Age it or state it.
10. **The dashboard is read-only.** Serve and render; never act.

## 6. Success criteria

* Every contract row shows either a learned rate or "learning, N of 30"
* The header states the buy condition in one sentence, per contract, not a
  global score
* When a tag crosses 30 independent observations its number is shown and
  visibly moves. No date is promised: on 2026-09-28 nothing was at its floor.
* No uncalibrated score is ever labelled as a probability
* Full suite green, ruff clean, dashboard-only files touched, safe merge
