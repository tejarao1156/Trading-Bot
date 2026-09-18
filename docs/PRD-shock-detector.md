# PRD — mid-session shock detection

Requested 2026-09-18. The operator asked for a detector that spots a sudden
pump or dump, scores it against a library of past shocks, buys, and exits at a
target or with a small loss if the move does not develop.

**The directional version of this is measured dead. This PRD says so with the
numbers, and specifies the one version the evidence still permits.**

---

## 1. The gap is real

The bot has **no mid-session shock detector**. `opening_drive` fires on
`|move from the session OPEN| >= 0.30%` between minute 16 and 360. A 3% spike at
14:00 on an otherwise flat day produces **no signal at all** — the drive only
ever measures from 09:30. The operator identified this correctly.

Shocks are frequent and slow enough to act on:

    >=3% inside 30 min      309 of 1,518 sessions = 20.4%   (~51/yr)
    >=4% inside 30 min      151 distinct days     =  9.9%   (~30/yr, declustered)
    at 3 minutes in         ~21% complete, 68% of the move still ahead
    82% are fast trends, not instantaneous gaps

So the mechanism is catchable. That is not the problem.

## 2. What was measured, and what it rules out

### 2.1 Shocks do not continue
Trigger on a fast move, buy its direction, hold 30 minutes. Strictly causal —
trigger window ends where the outcome window begins:

    5min  >=1.5%   n=738   46.3% continued   median next 30m  -0.14%
    10min >=2.0%   n=629   45.3%                              -0.17%
    10min >=3.0%   n=163   42.9%                              -0.37%
    15min >=3.0%   n=246   47.2%                              -0.08%
    30min >=3.0%   n=478   42.5%                              -0.29%

Every variant below 50% against the ~53% an option needs, and **the larger the
shock the worse it gets**.

### 2.2 The conditional version — the operator's actual proposal — also fails
"Compare this shock with previous ones and rate a score" only works if some
sub-population continues. Splitting 478 events by every feature available at the
trigger minute:

    base continuation                       42.5%
    by magnitude          43.0 / 42.4 / 42.0
    by volume vs day avg  44.3 / 43.0 / 40.1
    by time of day        41.9 / 45.5 / 40.1
    by straightness       43.7 / 43.0 / 40.7
    pumps 43.8            dumps 41.0

**Range 40.1%-45.5%, every bucket below 50%, spread within noise at n~160.**
There is no subgroup that continues. A nearest-neighbour score has nothing to
separate, because the feature space is flat.

### 2.3 Nothing predicts the direction
316 detectors (18 precursors x 4 thresholds, plus 252 two-feature rules) against
210 declustered events. Excursion **with** the signal against excursion
**against** it: 1.08, 1.07, 0.86, 0.79, 0.95 — below 1.0 for the largest
triggers. Mean terminal return after every trigger is negative (-0.08% to
-0.37%, t from -0.69 to -2.59).

Every "quiet before the storm" precursor was at or **below** the base rate:
range compression 0.0-0.12% precision against a 0.47% base; consecutive
same-direction minutes 0.4-0.7%.

### 2.4 Two corrections to the premise
* **"$100-200 becomes $2,000-3,000" is 10-30x.** Median shock is 4.95%; the
  largest 30-minute move in six years is 18.6%. That multiple needs the
  underlying through several strikes AND the direction right.
* **"350 -> 430" (+23%) does not occur intraday in this name.** 41.1% of TSLA's
  absolute movement happens overnight, unreachable by an intraday strategy.
  Moves that size are earnings gaps — held through a close, priced far worse.

## 3. The one thing that survived

**Pre-market volume >= 8x normal raises shock-day probability from 9.8% to
42.8%**, and it survives an out-of-sample split (48.1% -> 35.9%). It is known
**before the opening bell**, while options are still cheap.

It predicts **that** a large move happens. It does not predict **which way** —
nothing does. So the only instrument the evidence supports is **non-directional**:
a straddle or strangle, which profits from magnitude regardless of sign.

**And that has already been measured unconditionally, and it loses:** -$23.48 per
round trip, 12.4% of windows profitable, requiring 3.64x realised/implied
variance against 0.85x delivered — a tenfold shortfall.

**The untested question, and the only one left:** every straddle measurement so
far was unconditional. Nobody has priced a straddle bought **only on bars where
the precursor fires** — bars where the physical probability of a >=3% move is
17-25% rather than 1.06%, a 16-24x change. Whether implied volatility on those
specific bars already contains that 16-24x is **unknown**.

Honest prior: **mostly priced**. The market maker sees the same pre-market range
you do; it is the most visible thing on the screen. But "mostly" is not
"entirely", and the test is cheap.

---

## 4. What to build

### Phase A — the detector, RECORD ONLY (build now)
A mid-session shock detector that **never trades**. It fires, records, and is
graded by the existing `signal_reading` machinery shipped 2026-09-17, which
produces ~78 independent observations per signal per day instead of 3.

| # | work |
|---|---|
| A.1 | `compute/shock.py` — fires on `|move over N min| >= M%`, decidable at the firing minute, no look-ahead |
| A.2 | Pre-market volume ratio as a separate daily flag (the one precursor that survived) |
| A.3 | Emit into `CycleResult.signal_readings` as tags `shock_up` / `shock_down`, graded like every other signal |
| A.4 | A panel row showing it fired, with its graded record to date |

**It must not trade.** Sections 2.1-2.3 are why. One session of grading tells us
its live hit rate; `earned_confidence` already refuses to let any path act until
30 independent observations exist, and uses the Wilson **lower bound** of the
real record rather than an asserted score.

### Phase B — the falsification test (cheap, do alongside)
Buy real OPRA quotes for the 30 regime-stratified shock dates already identified
(~$0.29/session, ~$8.70 against $98 remaining) and price a straddle bought
**only on precursor bars**. Frame it as falsification with a low prior, not a
search for a known edge.

### Phase C — conditional on B
Trade **only** if B shows conditional straddles clear their cost on data not used
to form the hypothesis. Directional shock trading is not in scope at any phase.

---

## 5. Position sizing and exit — if any phase ever reaches trading

    budget                $400
    start                 1 contract
    scale                 ONLY on graded record, never on asserted confidence

**On the operator's "scale above 80% confidence":** the highest confidence ever
recorded by this system is **0.76**, across 31 decisions (27 at 0.55, one at
0.73, three at 0.76). The rule would never fire. And the score is not calibrated
— the 5-minute model's reliability slope was **0.208**, roughly five times
overconfident, with a predicted 0.4415 realising 0.5200. Scale on
`path_performance`, which is a measured record, not on a self-reported number.

**Exit, derived from the data rather than chosen:**
* 30-minute time stop, not the standard two hours — the event is over by then
* take profit in stages; the median post-shock drift is **negative**, so a winner
  must be taken rather than ridden
* hard stop at -50% (`ExitRules.stop_fraction`)
* never held through the close

## 6. Edge cases

1. **The 15-minute chain.** During a shock the underlying moves ~$11 while the
   book says nothing. The recorded option price mid-shock is worthless. This may
   make Phase C unbuildable until real-time data lands (`BACKLOG.md` item 1).
2. **Halts.** A large move triggers one. Quotes persist, fills do not.
3. **The shock IS the feed breaking.** Require two independent spots to agree
   (pyth + stockanalysis currently agree to $0.0076) before believing a move.
4. **Splits.** 5-for-1 (2020-08-31) and 3-for-1 (2022-08-25) enter unadjusted
   bars as -80%/-66% "shocks". Exclude explicitly.
5. **Regime non-stationarity.** 2019 had shocks on 0.8% of sessions; 2020 had
   25.3% — a **31x** swing. Any rate fitted across the whole sample is a blend of
   regimes that no longer exist.
6. **Spreads blow out in a shock.** The $2-3 round trip measured in calm markets
   is not what a shock charges. Backtests must use the spread at that moment.
7. **Size is not there.** `bid_size 4` means four. Requires the quote sizes that
   arrive only with the Webull feed.
8. **False positives each cost a premium.** A detector firing 200 times a year to
   catch 8 shocks burns ~192 premiums; at $150 that is $28,800 against the wins.
9. **Survivorship in the event list.** Selecting "the 30 biggest shocks" and
   pricing those selects on the outcome. The rule must fire prospectively.
10. **IV crush.** After a shock, implied volatility collapses — a correctly
    predicted move can still lose.
11. **Backtests of this will look brilliant.** Shocks are exactly where a
    look-ahead produces spectacular numbers. Causal and out-of-sample or nothing.
12. **~30-51 events a year is thin.** Even a real effect needs ~2 years to clear
    the 30-observation floor.

## 7. Verdict

**Build Phase A.** The detector is a genuine gap, it is cheap, and record-only
grading tells us its real hit rate within days at no risk.

**Run Phase B** as a falsification test with a low prior.

**Do not build the directional trade.** 42.5-47.2% against a 53% requirement,
flat across every feature, with nothing predicting direction among 316 detectors.
It would lose the $400 steadily rather than dramatically, which is the harder
kind of loss to notice.
