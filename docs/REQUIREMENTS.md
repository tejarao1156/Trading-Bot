# Requirements register

Everything the operator has asked for, as points, with an honest verdict on each
and the upstream/downstream it touches. Status verified against the running
system, not recalled.

**On "100% sure":** I cannot be, and saying otherwise would be the most
dangerous thing in this document. What each row carries instead is: what was
measured, what was not, and what breaks if it changes. A row marked **WON'T
WORK** is one where the evidence is already in.

Legend — **DONE** shipped and verified live · **BUILDING** in progress ·
**BLOCKED** waiting on something named · **WON'T WORK** measured and refused ·
**OPEN** not started

---

## A. Confidence and what the operator can see

| # | asked for | status | verdict |
|---|---|---|---|
| A1 | "confidence rate on each and every contract" | **DONE** | every row carries `break_even`, its own bar |
| A2 | "on the top what confidence it has to reach to buy" | **DONE** | header reads `buys at 40%+`, note spells it out |
| A3 | "current confidence that it WILL MAKE MONEY" | **BUILDING** | see A3 detail — the number does not exist yet in trustworthy form |
| A4 | "it has to be learning, iteratively incremented" | **BUILDING** | `learned_rate.py` written; needs wiring. Measured 2026-09-28 (`/api/learning`): 39 observations, all thresholds at their priors, nothing at the 30-per-category floor, so nothing has yet learned. No date is promised; the "one session" speed once claimed here was wrong (see A3/A4 detail) |
| A5 | "scale when confidence above 80%" | **WON'T WORK** | highest ever recorded is **0.76** across 31 decisions; the rule cannot fire, and the score is 5x overconfident |

### A3/A4 detail — what is actually being built
The panel shows two numbers that are **not the same kind of quantity**:
`threshold 0.40` is a conviction score; `break_even 51.4%` is a probability.
They are not comparable and the page invites comparing them.

Root cause found: **two graded records exist, only one gates anything.**

    signal_reading    independent obs a handful per day -- gates nothing
                      ("~78 a day" was an unmeasured ceiling, never measured)
    path_performance  ~3 obs per day                    -- gates everything

`earned_confidence` reads only the slow one, which is why its 30-observation
floor means ten trading days. The fast record does not remove that wait: measured,
it is a handful of independent observations a day, not one session's worth.

**Upstream:** `signal_reading` (writer shipped 2026-09-17, verified populating),
`score_by_tag`'s independent count, `evidence._wilson_lower`.
**Downstream:** `/api/potential` rows, the "what it is looking at" panel.
**Breaks if:** the grading horizon changes (the independence count assumes
readings one horizon apart), or the exit pair changes from +50/-50 (break-even
is computed for that geometry).

**Two claims I made and an audit disproved. Both corrected here rather than
quietly dropped.**

*"~78 independent observations per tag per day, so the floor is reached in one
session."* **Wrong.** The live record holds 28 rows across 2 tags, arriving in
bursts of consecutive one-minute cycles, and `score_by_tag`'s non-overlapping
pass reduces 14 raw readings to **3 independent**. At ~3/day the 30-floor is
~10 sessions — the same order as `path_performance`, not "days". The whole speed
argument for this feature was false.

*The panel's `break_even` is what a contract needs.* **It was too low.** It
charged the spread and omitted the decay of the hold, while
`app._hit_rate_needed` has always charged both. On TSLA260921C00370000 that is
**51.2% shown against 87.7% real — 36.6 points**. Fixed; the panel now charges
theta, and an absent theta is charged at the measured worst case rather than
zero.

**Honest prediction:** the learned rate will most likely converge to **~50%**
against a bar that is now known to be far higher than 51-54%, and report `short`
on every tag. That is a *correct* outcome — a trustworthy "no" — but it is not
profit, and it will arrive in weeks rather than days. Learning converges on the
truth; it does not improve it.

**A third finding, worse than either:** the confidence score is
**direction-invariant by construction**. `invert_reading` carries confidence over
untouched, so a claim and its exact negation are recorded with the same number —
verified across 14 live cycles where `macd_cross` (up) and `macd_cross_inverted`
(down) both carried 0.207-0.261. If it were P(correct) the pair would sum to
1.0; it sums to ~0.42-0.52. That is proof, not inference, that no asserted score
here is a probability.

---

## B. Sudden pump / dump

| # | asked for | status | verdict |
|---|---|---|---|
| B1 | detect a sudden pump/dump mid-session | **OPEN** | genuine gap — `opening_drive` only measures from the session open, so a 3% spike at 14:00 produces no signal |
| B2 | buy into the move for 4-5x | **WON'T WORK** | 42.5-47.2% continuation against a ~53% requirement, five variants |
| B3 | "compare with previous shocks and rate a score" | **WON'T WORK** | split 478 events by magnitude, volume, time of day, straightness, direction: **40.1%-45.5% in every bucket**. Nothing separates |
| B4 | fade the shock instead | **WON'T WORK** | 57.5% in-sample collapsed to 52.7% out-of-sample, lower bound 40.7%, REFUSED |
| B5 | news-driven pump/dump | **BLOCKED** on C1 | the only version with a mechanism; untestable while no news history exists |
| B6 | record-only shock detector | **OPEN** | worth building: cheap, grades itself, trades nothing (`PRD-shock-detector.md`) |

Premise corrections recorded rather than skipped: "$100-200 to $2,000-3,000" is
10-30x against a **4.95% median shock**; "350 to 430" (+23%) does not occur
intraday in this name, because **41.1% of TSLA's movement is overnight**.

One precursor survived: **pre-market volume >= 8x normal lifts shock-day
probability 9.8% -> 42.8%**, out of sample. It predicts *that*, never *which
way* — so the only instrument it supports is non-directional.

---

## C. News

| # | asked for | status | verdict |
|---|---|---|---|
| C1 | persist the news being read | **BUILDING** | `news_item`/`news_cluster` had **0 rows**; no writer existed anywhere in `src/`. ~486 headlines a cycle discarded |
| C2 | a news -> trade panel | **BUILDING** | shows each story, its confidence, and what caps it |
| C3 | trade on breaking news | **OPEN**, gated | single-source stories cap at ~0.225 by design; breaking news appears on ONE outlet first. Speed vs safety, and the current setting chooses safety |

**Upstream:** `data/news.py` clustering, the cycle's `last_clusters`.
**Downstream:** nothing yet — deliberately. C3 is not wired to trading.
**Breaks if:** the `news_id` natural key changes (idempotency depends on it).

---

## D. Exits and protection

| # | asked for | status | verdict |
|---|---|---|---|
| D1 | don't sell on a 2-hour stopwatch; use trend | **DONE** | extends in 0.5h steps while trend favours, capped 4h, below every money rule |
| D2 | "are you updating the sell price with the market" | **DONE, pre-existing** | the stop ratchets at `-50%` of `max(entry, mark)` and never falls |
| D3 | resting protective sell at the venue | **BLOCKED** | armed on this host; the venue answered `none`. Deferred to prod by the operator |
| D4 | adaptive target (not fixed +50%) | **OPEN** | the one exit dimension tested came back **flat** (9 exits, 49.7-52.4%, inside noise) |

**D3 upstream:** `TBOT_PROTECTIVE_ORDERS_ENABLED` on the plist, NOT the shipped
default — a guard test asserts it ships disarmed and it is right to.
**Breaks if:** the default is changed, which would arm every CI run and container.

---

## E. Data

| # | asked for | status | verdict |
|---|---|---|---|
| E1 | real-time price on the page | **DONE** | two sources agreeing to $0.0076, 8-40s old, moves every cycle |
| E2 | Databento real-time | **WON'T WORK** | **$199/month** minimum, no live licence on this account. 20% of the float per month |
| E3 | Webull market data | **SCHEDULED** end of week 21 Sep | **$2.99/mo, or FREE** given the bot trades options monthly. Free tier already gives `bid_size`/`ask_size` and a real `quote_time` |
| E4 | every-1-minute option data | **BLOCKED** on E3 | the chain is 15 min stale; `delay_minutes: 15` is the field that would change |

**E3/E4 is the highest-value item in this document.** The staleness costs
**~$21 per contract** against a **$3.00** round-trip spread — seven times the
friction the bot carefully optimises, and every measurement this week was taken
through it.

---

## F. Learning machinery

| # | item | status |
|---|---|---|
| F1 | signal grading (writer only; the "~78 obs/day" once written here was an unmeasured ceiling, wrong) | **DONE** 2026-09-17 |
| F2 | venue provenance through the loop | **DONE** — three separate defects, each fixed at the link being looked at while the chain stayed broken |
| F3 | `path_performance` populating | **DONE** — `mean_reversion` 3/4, `opening_drive` 1/3, both correctly `insufficient` |
| F4 | connect the fast record to the gate | **BUILDING** — A3/A4 |

---

## G. Ordering

Dependency order, not preference order:

1. **C1** news persistence — free, blocks B5, every day deferred loses evidence
2. **A3/A4** learned confidence — small, makes the existing decision honest
3. **E3** Webull data — the $21 error dwarfs every edge being chased
4. **B6** shock detector, record-only — cheap, grades itself
5. **Backlog 6** option-chain flow/skew/gamma — the last untested edge class

**What I would not spend effort on:** making a ~50% signal more precisely
measured. Five independent tests put direction at chance. The measurement error
(**$21**) is larger than any edge found (**0**), which is the argument for doing
E3 before any further signal work.
