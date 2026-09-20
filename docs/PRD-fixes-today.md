# PRD — the fixes, in detail, and what each one costs you

**2026-09-20.** Every item states what is wrong, where, the change, the
regression test, the **measured** effect, and the risk. Nothing here is an
estimate presented as a measurement.

> **Read §0 first.** Two of these fixes make the bot trade **less**, and one of
> them would have cost you **$160.50 of Friday's profit**. That is the point of
> them, but you should decide it knowingly.

---

## 0. The honest headline

Friday made **+$281.35** — your best day. **86% of it came from a risk-cap
breach:**

    10:16:16  TSLA260928C00390000  +74.92
    10:17:15  TSLA260928C00390000  +88.92    same contract, one minute later
    10:18:17  TSLA260928C00390000  +76.92    same contract, one minute later
                                   +240.75

Three lots, ~**$466** cost basis, against a cap of **$248.48** — **47% of a
$1,000 float in one option.** With R2 working, Friday is **+$120.85**.

**The cap exists for the day it goes the other way.** You set 25%; the code
permitted 47%. If you would rather raise the cap deliberately, that is one
config value and a legitimate choice — what should not continue is a cap that
*says* 25% and *allows* 47%.

---

## 1. 🧠 THE LEARNING RATE — newly audited, five gaps

### 1.1 The mechanism itself is correct. Do not change it.

    admitted    -> min(max(prior, wilson_LOWER_bound), ceiling)
    refused     -> max(0, min(prior, lower))
    below floor -> prior unchanged, "keeps collecting"

It moves toward the **Wilson lower bound**, never the observed rate. That is
exactly this repo's rule — *"Learning moves part way toward the evidence, not
all the way"* — and the docstring names why: *"Raising confidence to the
OBSERVED rate is what every false edge in this project did."* **Verified. Leave
it alone.**

The deliberate non-deadlock is also right: a path below the floor keeps trading
on its prior, because *"a strategy capped to nothing below the floor can never
reach the floor."*

### 1.2 🔴 GAP A — nothing has ever adapted. The loop is inert.

**MEASURED**, live, both paths:

    MIN_INDEPENDENT = 30
    mean_reversion   n=4   adapted=False   "4 of 30 graded outcomes"
    opening_drive    n=3   adapted=False   "3 of 30 graded outcomes"

**The learning rate has never once been applied.** Every trade this bot has made
was on the untouched prior of 0.55.

**Time to the floor, measured:** 3 trading days produced 7 graded outcomes =
**2.3/day**. Both paths need 60; **53 to go ≈ 23 trading days ≈ 5 weeks** —
*and only if the bot trades*, which today it does not.

**This is not a bug. It is the honest state of a system with 13 trades.** It
belongs in the PRD because the dashboard implies learning is happening.
**Fix: label it, do not accelerate it.**

### 1.3 🟠 GAP B — 6 of 13 round trips are missing from the learning record

    round trips in the ledger    13
    graded outcomes across paths  7   (mean_reversion 4 + opening_drive 3)
    -> 6 round trips (46%) are in NO path's learning record

**46% of the evidence is not reaching the learner.** At 2.3 outcomes/day, those
six are ~2.6 trading days of progress toward a floor that is 5 weeks away.
**Effort: 3h to trace where they are dropped. Value: HIGH** — it is the cheapest
possible acceleration and it costs nothing.

### 1.4 🟠 GAP C — the inflated figure is still in the store

    lessons.json  path_performance.mean_reversion.net_after_costs = 710.17
    the true figure for that path                                 ~$228.67

Today's fix withdrew it from the **API**. The **store still carries it.**

**It does not currently affect a decision** — `earned_confidence` reads only `n`
and `wins`, never `net_after_costs` — but it is a wrong number sitting in the
learning record waiting for a future reader. **Effort: 1h.**

### 1.5 🟠 GAP D — `independent_n` can never collapse anything

`learning/shadow.py:314` — `independent_n = len({r.resolve_after for r in graded})`.
The key is **unique by construction**, so overlapping hold windows never
collapse. It reports **108 independent observations where there are 3** — a
Wilson interval **6× too narrow**.

The correct helper **already exists** at `learning/evidence.py:44`
(`independent_windows`). **Effort: 1h. This one directly inflates confidence.**

### 1.6 🟡 GAP E — even at n=30 it would be one market sampled 30 times

3 trading days. The readiness gate already says this in its own words: *"16
trades across 7 days is one market condition sampled 16 times."* Reaching the
floor is necessary, not sufficient. **No fix — a caveat to keep visible.**

---

## 2. 🔴 COSTS MONEY — the two refusals

### 2.1 R2 must test the resulting position, not the order

| | |
|---|---|
| **Where** | `src/tbot/risk/rules.py` — R2, and the absence of a per-symbol cap |
| **Wrong** | R2 sizes the *order*. Positions key by OCC symbol, so three lots are one R15 slot. No per-symbol cap, no re-entry memory in `propose_signal_desk` |
| **Verified** | Three buys 14:16/14:17/14:18 → cost basis $152 → $307 → **$466** vs a $248.48 cap. **No R2 and no R15 rejection that day** |
| **Fix** | Evaluate `existing position + this order` against the cap; add a per-symbol cap and re-entry memory |
| **Test** | `test_three_lots_of_one_contract_cannot_exceed_the_position_cap` |
| **Effect** | **Friday +$281.35 → +$120.85.** It removes trades, and some won |
| **Risk** | **LOW to break, HIGH to your P&L.** Pure refusal — it can only withdraw a trade |

### 2.2 Pass `carried_by` explicitly

| | |
|---|---|
| **Where** | `src/tbot/compute/lab_signals.py:245` and `:278` |
| **Wrong** | `explain(...)` called bare, so `carried_by` defaults to `"news"` and `INSTRUMENT_READ_BY` never maps to `chart` |
| **Verified** | The same 0.76 reading: **0.5367 → TRADE** as news, **0.2260 → hold** as chart. **All four signal-desk trades** used it. Also escapes the L3 ceiling of 0.75 |
| **Fix** | Pass it explicitly. **The repo already fixed this in the sibling function, 100 lines above** |
| **Test** | `test_a_chart_reading_is_capped_as_chart_not_carried_as_news` |
| **Effect** | Those three Friday lots were signal-desk trades — this likely prevents them too |
| **Risk** | **LOW.** One keyword |

---

## 3. 🟠 CORRUPTS EVIDENCE — five fixes, none touches trading

| # | fix | where | measured effect | h |
|---|---|---|---|---|
| **3.1** | **Price greeks at the quote instant**, not at arrival | `nasdaq_chain.py:315` → `:219`, `:331` | **15.8× better** agreement with Cboe; vega **25% low** at 2 DTE corrected; **78.6%** of 1.5M rows affected | 4 |
| **3.2** | **`implied_vol` must refuse**, not fabricate | `greeks.py:216-241` | 162 rows at a fake **1e-4**, one at **5.0**; forward intrinsic instead of undiscounted | 3 |
| **3.3** | **`resolve_after`** — stop comparing ISO strings as TEXT | `storage/shadow.py:199` | 9 of 115 rows due **4 h early**; 7 resolved before their snapshot existed | 2 |
| **3.4** | **`independent_n`** → use `independent_windows` | `learning/shadow.py:314` | Wilson **6× too narrow** | 1 |
| **3.5** | **`yahoo_chain` known-flags** + expiry-year heuristic | `yahoo_chain.py:125-127`, `nasdaq_chain.py:337-352` | Absent values stored as vendor zeros; year guessed while published | 3 |

---

## 4. 🟢 FREE WINS — no vendor, no money

| # | fix | why | h |
|---|---|---|---|
| **4.1** | **Wire `nhtsa` + `nasdaq_halts`; port `sec_edgar` to `data.sec.gov`** | **The only lever on whether the bot ever trades.** Three of four tier-one sources have **no fetcher**. Also fixes a **live robots.txt violation** on the one that works | 6 |
| **4.2** | **Fix `bing_news`** | HTTP 200, 662 bytes, **zero items** — while supplying **90.5%** of the corpus and reporting HEALTHY | 2 |
| **4.3** | **Wire `_age_at_least_s` into R9 and the router** | Already written and correct. Serving **117,878 s** while the gates read **900** — **131×**. `r9_quote_freshness` has **never bound** | 2 |
| **4.4** | **Session-aware staleness** — before Monday 09:30 | A dead critical source routes to **L2_DEFENSIVE**: `may_open: False`. Weekend-quiet feeds **block entries entirely** | 3 |
| **4.5** | **`.env:43`** | One line. Stops 45 DNS errors an hour | 0.1 |

---

## 5. What I will NOT fix, and why

| | why |
|---|---|
| **The learning rate formula** | It is correct. Moving toward the Wilson lower bound is the rule working |
| **The sample floor of 30** | Lowering it to make learning "work" would manufacture an edge from noise — the exact failure this repo was built to avoid |
| **The 0.40 trade bar** | Your instruction, and it is a risk control. Nothing measured says it is wrong |
| **The exit ladder** | It is what is being *tested*. Changing it mid-measurement destroys the comparison |
| **Anything to make it trade more** | Perfect data reaches **0.136** against a 0.40 bar. Only news moves it |

---

## 6. Order, effort, and what each buys

| # | block | hours | what it buys |
|---|---|---|---|
| **1** | §4.1 + §4.2 — news | 8 | **The only chance of trading at all** |
| **2** | §2.1 + §2.2 — the two refusals | 4 | Caps that hold. **Costs P&L** |
| **3** | §4.3 + §4.4 + §4.5 | 5 | Honesty about staleness; entries not blocked Monday |
| **4** | §1.3 + §1.4 + §1.5 — learning record | 5 | 46% more evidence; Wilson stops being 6× narrow |
| **5** | §3.1–§3.5 — evidence | 13 | Greeks 15.8× better; no fabricated values |

**Total ≈ 35 hours. $0.**

### The decision only you can make

**Block 2 removes trades, and on Friday it would have removed $160.50 of
profit.** Everything else is strictly additive — better evidence, honest
staleness, more news coverage, and no change to what the bot buys.

If you want the P&L-neutral path, take **1, 3, 4, 5** and leave **2** until you
have decided whether the cap should be 25% or something higher. I will implement
either, but I will not leave a cap that says one number and permits another
without telling you.
