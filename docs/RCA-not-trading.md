# Root cause: the bot never reaches its action threshold

**Date:** 2026-09-04, measured with the market open six minutes.
**Symptom:** 119 news items ingested, 80 Tesla-relevant clusters formed, 1,005
option contracts fetched, and **zero candidates proposed, zero orders placed**,
every cycle, indefinitely.

---

## 1. How the score is built

A contract's confidence is a **product**, so any weak factor caps the whole thing:

```
contract_confidence = news x flow x precedent x chart x data_quality
```

The operator's threshold to trade one contract is **75%**.

Measured on the failing cycle:

| Factor | Value | Contribution |
|---|---|---|
| News | 0.18 | best of 80 clusters |
| Flow | 0.95 | volume above open interest, healthy |
| Precedent | 1.00 | no history yet, correctly neutral |
| Chart | 0.85 | RSI 11, penalises both directions |
| **Data quality** | **0.41** | **the dominant term** |
| **Product** | **6%** | against a 75% threshold |

Even with perfect news the score reaches only 33%. **The bot cannot trade
regardless of what happens in the market.** That makes this a defect, not
conservatism.

---

## 2. Root cause one: the chain source was chosen by order, not by quality

The router tried sources in a fixed list and took the first that answered. Yahoo
answered, so Yahoo was used all day.

Measured in the same minute, six minutes into the session:

| Source | Contracts | Two-sided quotes | Greeks | Timestamp | Data score |
|---|---|---|---|---|---|
| Yahoo | 1,005 | **52 (5%)** | 58% | none published | **41%** |
| Cboe | 4,854 | **4,516 (93%)** | 70% | real, 23s old | **87%** |

Of Yahoo's 1,005 contracts, **953 had no bid at all**. The chain had not
populated after the open.

Two separate failures compound here:

- **No quality gate.** A source that answers is not a source that is usable, and
  nothing checked the difference.
- **No timestamp.** Yahoo publishes none, so the snapshot carries an assumed
  15-minute delay. Cboe publishes one showing 23 seconds. The freshness term is
  35% of the data score, so this alone is a large penalty.

**Why it was missed:** the fixture used for development was a Cboe capture with
4,505 usable quotes out of 4,720. Every test passed against good data. The
failure only appears against Yahoo, live, near the open.

---

## 3. Root cause two: no story ever has a second source

Corroboration is `C = 1 - prod(1 - 0.6 x R_i)` over **independent originating**
sources. For a single source that is `0.6 x R`, so:

| Sources on one story | Best reachable confidence |
|---|---|
| 1 (a top-tier outlet, R=1.0) | 0.60 |
| 1 (a good outlet, R=0.75) | 0.34 |
| 2 independent (R=0.75 each) | 0.57 |
| 3 independent (R=0.75 each) | 0.71 |

**A single source can never reach 75%.** That is intended: acting on one
unconfirmed report is how a bot trades a rumour. But it means the system depends
entirely on finding the same story in several outlets, and it was not finding
any.

Measured: 80 clusters, **every one single-source**, corroboration 0.39 across
the board.

Three causes, in order of size:

- **Too few independent outlets.** Eight feeds, of which StockTwits, Yahoo,
  Seeking Alpha, Electrek and Teslarati are Tesla-specific and the rest general.
  Realistically three or four independent originators were in the pool.
- **Exact-hash clustering, already fixed.** Grouping by identical normalised
  headline produced 268 clusters from 269 items. Replaced with stemmed token
  similarity, which now groups correctly in tests.
- **Syndication collapses to one origin, correctly.** Several feeds carry the
  same wire story, and counting them separately would be false corroboration.
  So the fix must add genuinely independent outlets, not more feeds of the same
  content.

---

## 4. Root cause three: no live underlying price

The repricer exists to make a stale chain usable by pricing it against a live
spot. It cannot, because every free spot is also delayed. The effective age of
the number the bot decides on stays at the age of the option quote.

Modelled effect, holding news and flow constant:

| Chain age | Data score | Best contract score | Trades? |
|---|---|---|---|
| 900s assumed (Yahoo) | 0.41 | 39% | no |
| 900s measured (Cboe) | 0.87 | 83% | **yes** |
| 900s, repriced off a live spot | 0.90 | 86% | **yes** |

---

## 5. What is not the cause

- **The threshold.** 75% is the operator's number and it is reachable at 83%
  once the data is good. Lowering it would hide the defect.
- **The chart filter.** RSI 11 with falling momentum genuinely penalises both a
  long and a short. That is the filter working.
- **The risk rules.** No candidate reached them; nothing was rejected by R1
  through R16 because nothing was proposed.
- **The session gate.** The market was open and level was L4.

---

## 6. Fixes

| # | Fix | Addresses | Status |
|---|---|---|---|
| F1 | Select the chain source by measured quality each cycle, not by list order | cause 1 | built |
| F2 | Enable Cboe, which publishes a real timestamp and 93% two-sided quotes | cause 1 | built |
| F3 | Fall back automatically when the chosen source degrades, and mark it when nothing clears the bar | cause 1 | built |
| F4 | Add five independent news outlets | cause 2 | built |
| F5 | Stemmed similarity clustering so outlets writing differently still group | cause 2 | built |
| F6 | Surface the blocking factor on the dashboard so a stuck bot is visible | all | to do |
| F7 | Live underlying via an Alpaca paper key | cause 3 | needs a credential |

### Acceptance

The fix is complete when, on a live session with the market open:

1. The chain source in use reports at least 70% data quality and at least 30%
   two-sided quotes, or the dashboard says plainly which source was used and why
   it was below the bar.
2. At least one news cluster in a normal session reaches two independent
   originating sources.
3. A synthetic cluster at 85% news confidence, on the live chain, produces at
   least one contract above 75% and an order in the simulator.

Point 3 is the real test: it proves the pipeline can reach a decision, without
waiting for the market to hand over a genuine two-source story.

---

## 7. The lesson for `CLAUDE.md`

**A source that answers is not a source that is usable.** Availability and
quality are different properties, and only quality was ever going to matter. The
development fixture was good data, so every test passed while the live path was
unusable. Any source with alternatives must be chosen by measured quality each
time, never by position in a list.
