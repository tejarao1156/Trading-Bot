# 🔴🟢 Status board — reds first, and how each one gets fixed

Verified against the running system, 2026-09-19 02:30 ET.

**Every red is sorted into one of four buckets:**

🔑 **needs a Webull production key** · 🛠️ **fixable with services we already pay
for** · ⏱️ **only time fixes it** · 🚫 **cannot be fixed by anyone**

---

> ## 🔵 BUILDING NOW — approved 2026-09-19 02:45 ET
>
> | group | what | status |
> |---|---|---|
> | group | what | status |
> |---|---|---|
> | **G1** | **T1–T4 — the money truth.** The readiness gate, the calibrator and the lesson pool all read a contract's *cumulative* P&L as a round trip's | 🔵 building |
> | **G2** | **T6–T12 — honest greeks and the unwired components.** `bs_vega`, the fabricated $0.00 vega attribution, band-scored coverage, `oi_asof` provenance, a snapshot writer with no caller | 🔵 building |
> | **G3** | **T11, T13 — plumbing.** An unresolvable endpoint, and a reservation margin duplicated as a literal | 🔵 building |
> | **A** | Databento loader → intraday exit replay → margin with its error bar | 🟢 **MERGED** |
> | **T5** | The same ladder over the bot's **own** recorded book, with **real** identity | 🔵 building |
> | **B** | Webull free tier: measured `quote_time` + the greek gap | 🟢 **MERGED AND LIVE** |
>
> Built from the PRD at `docs/PRD-databento-realtime-and-today.md`, three
> **file-disjoint** groups in parallel, each going through build → adversarial
> review → fix → independent verify. `app.py` belongs to exactly one group so
> two agents can never fight over it. Merged one at a time with a full
> regression between, then an end-to-end pass and a safe restart.
>
> **T5 — replaying the exits on the bot's own recorded book, for $0 — is held
> until A merges**, so it reuses that replay engine rather than building a
> second one.
>
> Built against **three real OPRA trading days already on disk** (801 MB, paid
> for) so development costs **$0**. The paid three-month pull ($19.80) happens
> only after the pipeline is proven, and only by hand — spending is gated behind
> `TBOT_ALLOW_DATABENTO`, which the build does not have.
>
> **Verified before starting, from the live spend ledger:** 6 requests, **$1.96
> settled**, **$98.04 remaining**. What is on disk is **three FULL sessions** of
> OPRA `cbbo-1m` — 2026-09-11, 09-15, 09-16 — 5.7M quote rows over **4,982
> distinct contracts**, more than double the 2,212 the live chain sees. Measured
> cost of a full trading day: **$0.2865**. The spend guard refuses before
> sending, and `should_exit` is a pure function, so the replay drives the real
> exits rather than a copy.
>
> **Two things found while checking, both worth knowing:**
>
> 1. **The guard's budget is set to $100, but the free credit is $125.** It is
>    deliberately stopping **$25 short**. Not a bug — a conservative default —
>    but it is your money and one config value.
> 2. **The cached quotes identify contracts only by integer `instrument_id`.**
>    There is no strike, expiry or symbol column: the original pulls did not ask
>    for one. So the replay can read every quote but cannot yet say *which
>    contract* it is reading. Group A builds the seam and **refuses rather than
>    guessing**; resolving it needs one small vendor request, which is an
>    operator action and is listed below.

> ### ⚠️ Found while checking, before any money was spent
>
> **The three days we already own cannot answer the question. They can only
> prove the pipeline works.**
>
> Measured against 501 sessions of TSLA history already on disk:
>
> | day we own | intraday range | percentile |
> |---|---|---|
> | 2026-09-11 | 1.94% | **6th** |
> | 2026-09-15 | 2.32% | **14th** |
> | 2026-09-16 | 2.83% | **24th** |
>
> All three sit in the **quietest quartile** (below p25 = 2.88%, median 3.73%),
> and all three finished flat open-to-close (+0.33%, −0.58%, +0.08%). Three days
> landing in the bottom quartile by chance is a **1.6%** event — they were
> picked as three recent consecutive sessions, and mid-September was calm.
>
> This matters because the thing being tested is a **ratcheting stop and a
> profit target**. That shape lives or dies on moves that did not happen on
> these days. A +7 point margin measured only on quiet, directionless sessions
> would say almost nothing about the ones that actually cost money.
>
> **So the paid pull must be stratified, not just recent.** ~60 sessions split
> 25/50/25 across quiet / normal / volatile costs **$17.19** ($21.49 reserved
> against the guard's $98.04) — and buying "the last three months" instead would
> risk repeating exactly this mistake if those months were also calm.
>
> The three cached days still earn their keep: they prove the loader, the
> replay and the fee model end to end at **$0**, before a cent is committed.

# 🅆 WEBULL — what it fixed, and what it still owes us

## 🟢 Fixed WITH Webull (working, merged, verified)

| | what | evidence |
|---|---|---|
| 🟢 | **Trading execution** | **24 fills, $0.00 divergence** from the venue |
| 🟢 | Quote agreement | **$0.000 median** across 18 contracts vs our own book |
| 🟢 | The quotes adapter | built, wired, **ships disarmed**; verified across **6** on/off combinations |
| 🟢 | The overlay | merged `f77c803` — measured staleness, per-field provenance, per-side sizes |
| 🟢 | Order-path isolation | quotes build only `DataClient`, hold **no account id**, define no `submit` — 5 tests enforce it |

**The code side of Webull is done.** Everything below is a credential or an
answer, not a build.

## 🔴 What we still NEED from Webull

| | what | measured state | who can fix |
|---|---|---|---|
| 🔴 | **Working data credentials** | `WEBULL_DATA_*` returns **HTTP 401** on **both** `api.webull.com` and `api.sandbox.webull.com` | **you** — this is the binding blocker |
| 🔴 | `.env` line 43 | endpoint is `api.webull.com␣␣␣␣␣␣# only if y` — the loader strips quotes and whitespace but **not inline comments**, so that whole string is the hostname | **you** — one line |
| 🔴 | Production API credentials | from Webull's **developer portal**, which is separate from the app account | **you** |
| 🔴 | OPRA entitlement scope | is the subscription for **options**, or only equity Premium? | ask Webull — free |
| 🔴 | Does OpenAPI honour it? | API access may carry its **own** entitlement separate from the consumer subscription | ask Webull — free |
| 🔴 | Does it reach sandbox? | the sandbox is simulated and **may report `delay_minutes: 15` whatever you buy** | ask Webull — free |
| 🔴 | MQTT streaming | `rc 104 Invalid AppKey` — the only path that could replace the chain wholesale | needs a valid production key |

**Order those two free questions first.** They cost nothing and they decide
whether any of the paid options are worth buying at all.

---

# ⏱️ IS EVERYTHING REAL TIME? — no, and here is every gap

Measured live **2026-09-19 18:5x ET, Saturday, market closed since Friday
16:00** — so the ages below are frozen weekend values, not failures.

| what | actual latency | real time? | why |
|---|---|---|---|
| **TSLA spot** | ~**4.9s** when market is open (pyth) | ✅ **yes** | the only genuinely real-time input we have |
| **TSLA spot, right now** | `realtime_spot: null` | ⚠️ | *"no source answered inside its freshness window"* — normal on a weekend, **must be re-checked at Monday's open** |
| **Option bid/ask** | **15 min**, assumed not measured | ❌ | **OPRA licenses real-time.** Every free feed is delayed by rule |
| The book we price from | `nasdaq_chain`, **27 h old** (Friday close) | ❌ | correctly shown as `≥27h`, `age_is_measured: false` |
| `cboe_delayed` | 1,862s, **past the freshness ceiling** | ❌ | refused, correctly — not priced from |
| **Open interest** | **T-1** | ❌ | OCC computes it from **overnight clearing**. No vendor has it live, at any price |
| **GEX** | maths live, **positions T-1** | ⚠️ half | spot is live and recomputed every cycle; the positions it measures are a day old |
| **Greeks** | solved from a 15-min book | ❌ | can only ever be as fresh as the quotes they come from |
| News — best case | **136s** (`stocktwits`) | ✅ | |
| News — `sec_edgar`, the only tier-one that clears the bar | **1,418 h** | ⚠️ | **correct** — Tesla files a median of 21 days apart. Sparse sources are judged on request success, not content age |
| News — `globe_newswire`, `marketwatch` | **dead** | 🔴 | 11.7 h and 4.0 h against 1 h and 24 min expected |

### The one-line answer

**Only the stock price is real time.** Everything option-shaped is 15 minutes
behind because OPRA sells real-time and no free feed may carry it, and open
interest is a day behind because clearing happens overnight. **Neither gap is
closeable with code** — the first costs $199/month plus a client we have not
built, and the second is closed to everyone on earth.

---

# 🔴 THE REDS

## 🚨 NEW — two news feeds look dead because it is a WEEKEND, and that can halve Monday's size

**Found 2026-09-19 19:12 ET. This one is timed badly and should be fixed before
Monday's open.**

`globe_newswire` and `marketwatch` both show **dead** on the health panel. They
are not dead:

| feed | HTTP | items returned | newest item | our threshold |
|---|---|---|---|---|
| `globe_newswire` | **200** | 20 | Sat 07:13 ET | 1 h |
| `marketwatch` | **200** | 10 | Sat 14:57 ET | 24 min |

The staleness figures are **correct** — the content really is 12 h and 4.25 h
old. But it is **Saturday evening**: press releases do not go out at weekends,
and a top-stories feed slows down. Their `expected_gap_s` values (3,600 s and
1,440 s) are **weekday cadences**, and the health check has no idea the market
is shut.

**Why it costs money rather than just looking untidy.** Tracing it through:

    L3_REDUCED = "a non-critical source down: trade, SMALLER, lower ceiling"
    app.py:3686  "DEGRADED is what pins the ladder to L3 and half size."
    app.py:1458  "The capability level caps news confidence: at L3 the
                  ceiling is 0.75"

So a feed that is merely *quiet over a weekend* can pin the ladder to **L3 and
halve every position** at Monday's open, for no real reason. The 0.75 news
ceiling does not bind today (the best story ever recorded is 0.334) — **the
half size does.**

**This is the repo's own documented failure mode**, from CLAUDE.md:

> *"Cadence thresholds come from the 90th percentile, not the median. Using the
> median marked a healthy feed dead during a normal quiet spell."*

A weekend is a normal quiet spell.

**The fix, and why not tonight.** `sparse=True` already exists for legitimately
quiet feeds and is exactly right for `sec_edgar` — but it is the wrong tool
here, because these feeds are *not* sparse on a weekday: `marketwatch` publishes
every 24 minutes. The correct fix is to make the staleness check
**session-aware**, so non-trading hours are not counted against a feed's
cadence — the exchange calendar is already in the repo (`sessions.session_for`).

Deliberately **not** done tonight: it touches `ops/health.py`, which `app.py`
imports, and four branches are mid-merge. Adding a fifth concurrent edit to a
shared file is how a clean merge becomes a bad night. **Scheduled before Monday
09:30 ET**, which is the only moment it can actually bite.



## ⛔ Before buying real-time: it will **not** make this bot trade

**Asked directly, measured live from `/api/blockers`, and the arithmetic
reproduces the bot's own three published numbers exactly.**

The score is a product: `news × flow × chart × data`.

    news 0.1164 × flow 0.95 × chart 1.05 × data 0.641 = 0.0744   bar is 0.40

The bot names its own binding factor, and it is **not** the option data:

> *"NOT reachable on this source list: the best confidence any story has ever
> reached here, this cycle included, is 33% over 542 recorded clusters, which
> arrives at 21% against a 40% bar. Perfect news would give 64%, but no source
> on the list has produced it: **the constraint is the SOURCE LIST, not the
> story.**"*

What perfect option data — real-time, 100% greeks, measured staleness, the lot —
actually buys, with `data` going 0.641 → 1.0:

| scenario | score | bar | verdict |
|---|---|---|---|
| today | 0.074 | 0.40 | no trade |
| **perfect data**, today's news | 0.116 | 0.40 | **no trade** |
| **perfect data + the best news ever recorded** | 0.333 | 0.40 | **still no trade** |

**So real-time option data does not clear the bar, even combined with the best
story this bot has seen in 542 clusters.**

What it *does* buy, stated honestly: it lowers the news score needed to trade
from **0.626 to 0.401**. That is a genuine gain. But the best non-tier-one story
ever recorded is **0.334** — still short — and a tier-one SEC filing scores
~0.90, which clears the bar **with or without** better data.

### So what is real-time actually worth?

Not more trades. **Better exits** — and the exits are the only thing earning
money. Every exit fires on a mark, the ratcheting stop and the profit target
both trigger off it, and today that mark is **15 minutes old**. Live exits fired
at 22, 25, 33, 39 and 67 minutes; a 15-minute-stale price inside a 22-minute
hold is not a detail.

**That is the case for real-time, and it is a real one. "It will make the bot
trade more" is not.**

### The actual lever for trade frequency

`corroboration = 0.3` on the best current story, and the stated fix is *"needs a
second independent outlet on one story."* Only tier-one sources (`fred`,
`nasdaq_halts`, `nhtsa`, `sec_edgar`) reach corroboration 1.0 from a single
origin. The constraint is the **news source list**, and no amount of Databento
changes it.



## 🚨 The readiness gate is reading net P&L **6.8× too high** — found 2026-09-19

**This is the component that decides whether the bot may ever trade real money,
and it is wrong in the loosening direction.**

Three independent sources, measured live:

| source | trades | win rate | net |
|---|---|---|---|
| **`fill` ledger**, FIFO within contract | **13** | **30.8%** | **+$103.95** |
| **`/api/account`** equity | — | — | **$1,103.95** − $1,000 float = **+$103.95** |
| **the readiness gate** | 16 | 37.5% | **+$711.95** |

The book and the ledger agree **to the cent**. The gate is the outlier, by
**6.8×**.

**Why.** The gate reads `state.learning_loop.reflections.resolved`, and each
reflection carries `outcome.realised_pnl` — which is the **cumulative realised
figure for that contract**, not that round trip's. Contracts 15, 32 and 38 were
each traded 2–3 times in a session, so each of their reflections books the
contract's *whole* run. That is also why it counts 16 where the ledger finds 13.

**What this does NOT mean.** The money is fine. Equity, the ledger and the venue
all agree; nothing is missing and nothing was mis-paid. What is wrong is the
*statistic the gate judges readiness on*.

**Why it matters anyway.** `docs/NOTE-live-trading-readiness.md` §4 already flags
$711.95 as inflated and estimates it "roughly three times too large". **Measured,
it is 6.8×.** If the gate ever reaches its 30-trade floor while these rows are
still in the sample, it will judge readiness on a number nearly seven times too
large — and it will judge it *loose*.

**Note the direction of the correction.** On the honest figures the margin is
*better*, not worse: break-even 23.8% against a 30.8% win rate is **+7.0 points**,
where the gate's inflated inputs give **+3.6**. The defect is not hiding a loss —
it is corrupting the evidence in both directions at once, which is why it has to
be fixed rather than argued about.

**Status:** the concurrent-lot defect itself was fixed on 2026-09-18
(`_claim_pool_lot`), so no *new* row inflates. These are the poisoned historical
rows, and per the note they will not wash out on their own.



## 🔑 Fixed by a Webull production key + OPRA entitlement

| | what | now | with the key |
|---|---|---|---|
| 🔴 | **Option bid/ask** | **15 min delayed** | **real time** (`delay_minutes` 15 → 0) |
| 🔴 | Production REST | **HTTP 401** with sandbox keys | works |
| 🔴 | **MQTT streaming** | `rc 104 Invalid AppKey` | **the only path that could replace the chain** — no symbol cap, push-based |
| 🔴 | Entitlement check | `/app/subscriptions/list` **404** | still 404 — read `delay_minutes` instead |

**What you need:** production API credentials from Webull's *developer portal*
(separate from the app account), **plus** confirmation the OPRA entitlement is
for **options**, not equity Premium.

**The risk, stated before you spend:** your endpoint is
`api.sandbox.webull.com`. A sandbox is simulated and may report
`delay_minutes: 15` whatever you buy. Two free questions settle it — *does
OpenAPI honour the OPRA subscription, and does it reach sandbox?*

---

## 🛠️ Fixable with services we ALREADY pay for — no new money

| | what | now | the service that fixes it | cost |
|---|---|---|---|---|
| 🔴 | **Chain age is ASSUMED** | constant `900.0`, `measured=False` on all 6,015 snapshots | **Webull FREE tier** publishes a real `quote_time` — adapter built, not wired | **$0** |
| 🔴 | **Greeks only 69%** | 31% of contracts carry none | **Webull FREE tier** returns full greeks on every contract it answers | **$0** |
| 🔴 | **Exit edge unproven** | 16 trades, **0.51σ from zero** | **Databento** — $98.04 left at $0.22/day = **~448 trading days** of real 1-minute option quotes | **$0 more** |
| 🔴 | Option bar history | listed as BLOCKED in requirements | **Webull FREE tier** 1-minute bars, 1,200/request — *already works* | **$0** |

### 🔬 The one worth acting on: test the exit edge without waiting

The only thing earning money is the exit shape — winners +$87, losers cut at
−$27, **break-even 23.8% against a 30.8% win rate, a +7 point margin.** At 16
trades that is **0.51 standard errors from zero**: it may be real or it may be
noise, and the live route to an answer is ~30 trades over 15 days — about four
months.

**Databento can answer it now, with money already spent.** $98.04 remaining at
a measured $0.218 per trading day buys **~448 trading days** — roughly 1.8 years
of real 1-minute TSLA option quotes, or **~750 simulated round trips against 16
real ones.**

Replay the exact exit rules over that history and the +7 point margin either
survives or it does not. That is the single highest-value thing available, it
needs no new subscription, and it is the difference between *believing* the
exits work and *knowing*.

*Caveat: Databento historical runs 194 minutes behind live, which is irrelevant
for backtesting and fatal for trading. This is measurement only.*

---

## ⏱️ Only time fixes these

| | what | now | needs |
|---|---|---|---|
| 🟡 | Learning record | **4 of 30** independent observations | ~10 more sessions |
| 🟡 | Readiness gate | 16 trades / 7 days | 30 trades / 15 days |
| 🔴 | **News reaching the bar** | 15% against 64% needed | **a Tesla 8-K.** Tesla files a median of **21 days apart**; the route scores ~0.90 and is proven by test |

---

## 🚫 Cannot be fixed — by us or by anyone

| | what | why |
|---|---|---|
| 🚫 | **Open interest is T-1** | the OCC publishes once daily, pre-open, **for the whole market**. Everyone has yesterday's positions |
| 🚫 | **GEX measures yesterday** | spot is live and the maths is recomputed every cycle, but the *positions* are T-1. "Today's position building is invisible" |
| 🚫 | Free real-time options | **OPRA licenses it.** Yahoo, Nasdaq, Cboe free feeds are all 15-min delayed *by rule*, not by choice |
| 🚫 | More general news outlets | measured: high-reliability feeds carry **0** Tesla items; the best non-tier-one cluster in the whole corpus reaches **0.428** against 0.637 needed |
| 🚫 | Statistical significance by effort | only more trades |

### On GEX specifically, since it is the most misread number on the page

    spot            $364.38    LIVE, recomputed every cycle
    implied vol     15 min delayed, from the chain
    open interest   T-1 — YESTERDAY
    coverage        75.4% of the 2,293-row book

It is **not hourly and not real-time.** The mathematics is live; the positions
it measures are a full day old. A Webull key does not change this.

---

---

# 🟢 THE GREENS

## Working, verified live

| | what | evidence |
|---|---|---|
| 🟢 | **TSLA stock price** | **4.87s** (pyth), second source agreeing to **$0.01** |
| 🟢 | **Webull trading** | 24 fills, **$0.00** divergence from the venue |
| 🟢 | **The exits** | +$87 win / −$27 loss — the only thing earning |
| 🟢 | Service | live, **0 failures**, 0 recoveries |
| 🟢 | Book / ledger | **$0.00** divergence, all 13 trades visible |
| 🟢 | Restart safety | idempotent replay, blue-green boot verified |
| 🟢 | Webull quote agreement | **$0.000** median over 18 contracts |
| 🟢 | Enable/disable switch | `TBOT_WEBULL_QUOTES`, verified across **6** combinations |

## Merged 2026-09-19 — Group A, the exit replay

An intraday replay driving the **real** exit code — `should_exit` plus **16 of
the 18 live risk rules** through the live `risk.rules.evaluate` — over 5.7M
recorded one-minute OPRA quotes. Buys at the ask, sells at the bid, fills on the
next minute, charges the measured $0.0575/contract.

**What running the real gates changed:** the book fell from **104 → 18 round
trips**. The earlier figure had no live gates behind it. `R16` alone refused
**72,834** candidate-minutes on 2026-09-11.

    n=18 (7W/11L)  pnl=-$243.18  prices=recorded  identity=fixture
    NO FINDING: contract identity is 'fixture', not 'vendor_map'.

**It refuses to publish a margin**, and that is the correct behaviour — the
Databento CSVs carry only an integer `instrument_id`, so it is running on
invented identity. It also measured the mid-to-mid giveback at **16.1% / 18.2%
/ 20.6% of mid**, which is what a replay that quoted mid-to-mid would have
handed itself for free.

Five defects were caught before merge. The one worth naming: **eleven live gates
were absent and undisclosed**, and account state was never recomputed per
candidate — so the replay had been measuring a far wider universe than the bot
can actually trade. `evaluate()` gained an optional `rules` argument that
defaults to the full set; `engine.py:1191` is unchanged, so **anything that
submits an order still runs every rule.**

Merged `ccb15f9`. 3,130 tests, ruff clean, suite exit 0. No byte was bought —
every cache file still carries its original mtime.

## Merged 2026-09-19 — Group B, measured staleness

| | what | before → after |
|---|---|---|
| 🟢 | **Staleness** | asserted 900.0 constant → **measured per contract**, worse-of |
| 🟢 | **R9 freshness gate** | read the constant → reads `quote_age_for(quote)` |
| 🟢 | Greek gap | open interest filled from the free tier, per-field provenance |

Four defects were caught before merge, each proven by **reinstating the bug and
watching the named test fail**:

1. the worse-of rule was conditional on an unrelated fill — **permanently inert
   on Cboe**, the source that often wins the router
2. a half-published size was overwritten, breaking the one invariant the module
   exists for
3. R9 still read the 900.0 constant, so the stated gain **was not delivered**
4. the stamp was borrowed from a vendor quoting a **different market**, which
   could let a supplementary source stop trading

Merged `f77c803`. Ruff clean, suite exit 0, restarted and verified live:
equity **$1,103.9507 unchanged to the cent**, heartbeat 2.1s, overlay **disarmed
as shipped**. It does **not** make option data real-time and is not sold as that.

## Fixed this weekend

| | what | before → after |
|---|---|---|
| 🟢 | Chain fetch | **unbounded, max 139.5s** → capped at 12s |
| 🟢 | Staleness ceiling | a **21-hour** book could be selected → refused above 20 min |
| 🟢 | Weekend polling | ~73,000 → **~4,900** requests |
| 🟢 | Cross-source agreement | never reached a partner → **repaired** |
| 🟢 | Closed trades | **8 of 13** shown → all 13, in Eastern |
| 🟢 | P&L | simulator blended with venue → carried separately |
| 🟢 | **Learning record** | one $241 trade counted **three times** → once |
| 🟢 | Grading after an outage | 5-min claim vs a **day-old** price → refused |
| 🟢 | Header staleness | "15m old" for a **6.5-hour** price → `≥6.5h` |
| 🟢 | Fee model | $0.97 charged vs $1.45 paid → **charges $1.45, labelled inferred** |
| 🟢 | `source_health` | 0 rows → **18 rows** |
| 🟢 | `market_session` | no writer → writes Monday, early closes in **ET** |
| 🟢 | Broker pluggability | hardcoded to Webull → **a venue is a row** |

---

# 🎯 WHAT TO DO, IN ORDER

| # | action | cost | who |
|---|---|---|---|
| **1** | **Backtest the exits on Databento's 448 days** — the only way to know if the +7 point margin is real without waiting 4 months | **$0** (already paid) | 🛠️ |
| **2** | Wire the Webull **free** tier — real `quote_time` and 100% greeks | **$0** | 🛠️ |
| **3** | Ask Webull the two questions before paying anything | free | 🔑 |
| **4** | Production API credentials, if the answers are yes | $0–2.99/mo | 🔑 |
| **5** | Let it run — the readiness gate needs 30 trades over 15 days | time | ⏱️ |

### The single sentence

**Nothing on the red list is blocked on money.** Two are fixed by services
already paid for, four need a key you can get free, three are physics, and the
rest need time.
