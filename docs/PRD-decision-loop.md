# PRD: the decision loop — predict, buy, learn

**Status:** implemented and verified end to end on 2026-09-04 against the live
market. 586 tests pass.

This document consolidates every signal the system collects into one loop, and
specifies exactly how each is used. It supersedes the scattered descriptions in
`PRD.md` sections 5 to 9 for anything concerning how a decision is actually
made. `PRD.md` remains the reference for data sources, storage and operations.

It exists because of a specific failure. Every component below was built,
tested and working, and the trading engine consulted almost none of them. The
proposer filtered contracts on liquidity and price sanity, then bought. It
received the news clusters as an argument and never read them. It never asked
what similar news had done before, what the chart said, or how good the data
was. A bot that trades on liquidity alone is worse than one that does not
trade: it produces a track record that looks like a strategy and is not one.

---

## 1. The loop in one page

```
   ingest ──► predict ──► size ──► buy ──► settle ──► learn ──┐
     ▲                                                        │
     └────────────────────────────────────────────────────────┘
```

| Step | What happens | Where |
|---|---|---|
| Ingest | 13 news feeds, the option chain, the underlying, the chart | `data/` |
| Predict | Five factors multiply into one confidence per contract | `compute/decision.py` |
| Size | Position from the band, capped by budget and exposure | `risk/rules.py` |
| Buy | Limit only, repriced against a live spot, never above fair value | `compute/repricer.py` |
| Settle | After 60 minutes the outcome is measured, not described | `learning/loop.py` |
| Learn | Thresholds, source weights and precedent all move | `learning/` |

---

## 2. Predict: every item, and how it is used

The score for one contract is a **product**, not a weighted sum:

```
confidence = news × flow × precedent × chart × data_quality
```

A product because these are not interchangeable. A sum lets a strong news score
carry a trade the data quality cannot support, which is precisely the trade that
loses money. With a product, any one weak factor stops it, and that is the
intended behaviour.

### 2.1 News — what is being claimed, and by whom

`news = R × C × D`

| Term | Meaning | How it is computed |
|---|---|---|
| R | Source reliability | Prior per outlet, from a tier table, learned from outcomes |
| C | Corroboration | `1 − Π(1 − 0.6·Rᵢ)` over distinct originating domains |
| D | Recency | `2^(−age / half_life)`, half-life by event class |

Three properties matter.

**Corroboration counts origins, not articles.** Forty aggregators reprinting one
wire story is one source. The cluster key is the originating domain, so
syndication cannot manufacture confidence.

**Clustering is by stemmed Jaccard similarity, not exact hash.** Exact hashing
produced 268 clusters from 269 items, which is not clustering. Two outlets never
write the same headline.

**Relevance is filtered before scoring.** A regex gate removes items that
mention no Tesla entity. Without it, "Adobe names new CEO" entered the pipeline
from a general business feed.

Measured live on 2026-09-04: 119 items across 13 feeds became 42 clusters, of
which the strongest carried two independent sources at 31% confidence. That is
the honest reading of a quiet news day, and it is below the 40% floor, so
nothing traded. **That is correct behaviour, not a bug.**

### 2.2 Flow — what the options market is actually doing

Per contract: premium is `volume × mid × 100`. A contract agrees with the
direction when its right matches, and the factor is 0.95 when it agrees and 0.35
when it does not.

The unusual-activity rule is the public one: volume above 500, open interest
above 100, last above $0.10, and volume-to-open-interest at or above 1.25.

### 2.3 Precedent — what this kind of news did before

The precedent book maps event class to the distribution of subsequent moves.
`lookup` returns median move, up rate, dispersion and sample size.

**A class with fewer than 30 observations returns a factor of 1.00, not a
guess.** Refusing to adjust is the honest answer when the sample cannot support
one. Tesla files 10 to 22 8-Ks a year, so no filing class will ever reach 30 on
its own; the book is fed from the far larger news population and from the bot's
own realised outcomes.

### 2.4 Chart — a filter on direction, and a capped path of its own

MACD and RSI on 5-minute bars produce a regime reading, Momentum or Extension.
As a *filter*, `Regime.factor` is bounded to 0.75 to 1.10. Bounded
deliberately: intraday indicator grids do not survive data-snooping correction
once costs are included, so as a filter the chart may veto and nudge, never
decide.

Two things have changed since this was written, and both are in the code today.

**The chart is also an evidence path**, `conviction.chart_path`
(`src/tbot/compute/conviction.py:198`). It can originate a view, and it is
capped rather than forbidden: `CHART_CAP_WHEN_LIVE = 0.60`
(`src/tbot/compute/conviction.py:93`) sits below the operator's 0.75 action
threshold on purpose, so with real money the chart cannot open a position alone
and can only raise a trade the news path was already close on. In learning mode
the cap is lifted, because the whole purpose of learning mode is to accumulate
the thirty graded outcomes the readiness gate needs before it can rule on the
chart at all. Refusing to measure it would be as dishonest as trusting it.

**It has one direction, not two.** `Regime.direction`
(`src/tbot/compute/regime.py:61`) returns `"up"` only when momentum is rising
into an overbought RSI, and `"unclear"` otherwise. The `"down"` leg — falling
momentum plus an oversold RSI — was removed on 2026-09-09. It had rested on the
`RSI < 25, 5m` row measured with *overlapping* windows (n=140), which is the
sample the study's own method discards; the row that survives the method reads
the opposite way, 56.0% up over 50 independent observations against a 48.7%
base. The chart was originating a direction its own measurement contradicts, at
up to 0.90 strength. Judging a direction is a different job from originating
one, so `factor()` still penalises a `"down"` view arriving from the news path
on an oversold, falling chart.

The measurement behind all of this is `docs/research/indicator-edge-measured.md`:
one of 42 rules survived, which is what chance alone predicts.

### 2.5 Data quality — the factor that stopped everything

`assess_data` scores the snapshot on two-sided quote share, age, and whether the
publisher stamped a real timestamp.

This was the dominant blocker for a full session, and the finding generalises.
Measured the same minute:

| Source | Contracts | Two-sided | Timestamp | Score |
|---|---|---|---|---|
| Yahoo | 1,005 | 52 (5%) | none published | 41% |
| Cboe | 4,854 | 4,516 (93%) | real, 23s old | 87% |

At 41% data quality, a story with perfect news, flow, precedent and chart still
scores 6% against a 75% threshold. Nothing could ever trade.

**The rule this produced:** a source that answers is not a source that is
usable. `ChainRouter` measures both every cycle and picks by quality, with a
70% floor and a 30% minimum two-sided share. It never picks by position in a
list. Live on 2026-09-04 it selected Cboe at 95% quality.

### 2.6 Thresholds

| Band | Floor | Action |
|---|---|---|
| Strong | 0.90 | Act at full size |
| **Act** | **0.75** | **Act** |
| Lean | 0.60 | Half size |
| Watch | 0.40 | Watch, do not trade |
| None | 0.00 | Ignore |

The 75% threshold is the operator's stated rule: at 75% confidence it buys or
sells. Thresholds are priors, and the calibrator moves them once enough outcomes
exist to justify it.

---

## 3. Buy: from a score to a filled order

### 3.1 Affordability is decided before ranking

This ordering is not a detail. It was a bug that stopped every trade.

On a $356 underlying the highest-scoring contracts are all near the money at
$300 to $500 each. The per-contract cap is $150. Ranking first and filtering
second put contracts the account could never buy at the top of the list, and the
engine proposed nothing while 23 affordable contracts inside the delta band were
never examined.

**Rank only what you can buy.** Measured on the live chain:

| Filter | Contracts |
|---|---|
| Two-sided quotes | 4,619 |
| Pass the liquidity gate | 1,378 |
| Also at or under $150 | 53 |
| Also inside the delta band | **23** |

### 3.2 The gates, in order

| Gate | Value | Why |
|---|---|---|
| Premium | ≥ $0.50 | Below this the median spread is 100% of mid |
| Spread | ≤ 5% of mid | Friction dominates everything cheaper |
| Open interest | ≥ 200 | Thin books do not fill |
| Cost | ≤ $150 per contract | Operator limit |
| Delta | 0.08 to 0.65 | Excludes lottery tickets and deep ITM |
| Daily budget | $500 | Operator limit |
| Trades per day | ≤ 30 | Operator limit |
| Total exposure | ≤ 60% of account | Four in-cap positions were 88% |
| Profit target | ≥ 10× round-trip friction | A $100 target loses 15-46% to the spread |

### 3.3 Pricing

Never from the stale chain. At 44.5% at-the-money implied volatility, a
one-sigma 15-minute TSLA move is $2.05, so a 15-minute-old quote on a delta-0.50
contract is wrong by about $103, roughly three times the spread.

The volatility surface comes from the delayed chain, keyed by `(expiry, right)`
because call and put implied volatilities differ by up to a full point on the
wings. It is re-applied to a live spot. The band widens by the spread, the
staleness, and the model's own measured error of $0.20 or 2% of premium.

`marketable_limit` returns `None` when the market asks above fair value. **That
is a normal outcome and the bot does not trade it.** Limits round in the
direction that preserves executability, because rounding to nearest left buy
orders a cent short and resting forever.

### 3.4 What is recorded on every order

Every intent carries the factors that produced it: news, flow, precedent, chart,
data, plus the confidence, the event class, the headline, and the model value
accepted. **A decision that cannot be explained afterwards cannot be learned
from**, so this is asserted by test, not by convention.

---

## 4. Learn: the loop that was open

`ReflectionLog` had no writer. `calibrate` had no caller. The precedent book was
read and never written. Every piece was built and tested, and the loop was open,
so the bot would have made the same mistake on day two hundred as on day one.

### 4.1 Four steps

1. **Record.** A filled order stores what was believed *before* the outcome is
   known: direction, confidence, event class, sources, entry price, spot.
   Idempotent on the order key, so a retried cycle is one data point.
2. **Settle.** After 60 minutes the realised profit and loss is measured and the
   belief judged against it. A partially elapsed window is never settled.
3. **Calibrate.** Band floors and source weights move toward what worked.
4. **Remember.** The realised move enters the precedent book, so the next trade
   of that class is judged against a larger history than this one was.

### 4.2 Three rules that keep it honest

**Directional correctness is tracked separately from profit.** A right call that
lost to friction is a different lesson from a wrong call, and merging them
teaches neither.

**Degraded trades are recorded and excluded.** Losing money on stale data says
something about the plumbing, not the market. Trades below capability level L3
are marked impaired and never enter calibration.

**Nothing is learned from a sample too small to mean anything.** Verified: three
resolved outcomes produce `no adjustments yet: 3 observations, all thresholds at
their priors`.

### 4.3 Lessons outlive the process

Written to `lessons.json` after every settlement and restored at startup. A
restart that forgets is the same as never having learned. A damaged file starts
empty rather than refusing to boot.

---

## 5. Staying online

The requirement: even if something breaks, it comes back by itself.

Four layers, each catching what the one below cannot.

| Layer | Catches | Mechanism |
|---|---|---|
| Per-cycle guard | One bad tick | Exception caught, next tick retries |
| Capability ladder | A dead or stale feed | Degrade L4 to L0, size and ceiling fall |
| Watchdog | A loop alive but stuck | Heartbeat observed from outside the loop |
| Supervisor | An unhandled exception, or a clean exit | Restart with capped backoff |
| launchd | The process itself dying, or a reboot | `KeepAlive`, `RunAtLoad`, 30s throttle |

Four decisions worth stating.

**Backoff is capped at 60 seconds.** Unbounded exponential backoff is right for
a batch job and wrong here. An outage at 09:31 would leave the bot asleep past
the close, and the trading day is finite.

**A clean exit is treated as a failure.** A loop that returns without being
asked has stopped trading, and nothing raised, so nothing looks wrong. Silence
is not health.

**Every restart forces reconciliation.** The engine reconciles with the venue
before its first decision, and the supervisor clears that flag on restart, so a
crash between placing an order and recording it cannot become a second position.
Being down costs nothing; a duplicate costs money.

**The recovery layer never causes the outage.** A corrupt checkpoint, an
unwritable path, a failing alert hook: each is logged and stepped over.
Refusing to trade because the memory of the last run is damaged would be the
resilience layer creating the failure it exists to prevent.

---

## 6. Verification

Run on the live market, 2026-09-04, with the chain router selecting Cboe at 95%.

| Check | Result |
|---|---|
| Data quality above the 70% floor | 95%, up from 41% |
| At least one multi-source cluster | 42 clusters, top ones 2 sources |
| A strong story produces orders | 8 candidates, 3 filled at 86%, 86%, 77% |
| Orders respect the $150 cap | $63, $112, $96 |
| Every order carries its factors | asserted by test |
| A quiet day produces nothing | 0 orders, "no news cluster above the 40% floor" |
| Outcomes settle and persist | 3 resolved, restored across a restart |
| Small samples change nothing | 3 observations, all thresholds at priors |
| Full suite | 586 passing |

---

## 7. What this does not promise

Profit. The loop is now closed and every signal is used, which means the system
can measure its own edge rather than assume one. It does not mean it has an
edge. What it will do is refuse trades whose friction exceeds their target,
refuse to trade on data it cannot trust, refuse to learn from samples too small
to teach, and say so plainly rather than flatter itself.

The honest test is not this week's profit and loss. It is whether the hit rate
by confidence band, measured over enough trades to have a confidence interval,
is above what the costs require.
