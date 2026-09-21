# 🔴 STATUS BOARD — the gaps, grouped by what fixes each one

Everything that already works is in [`DONE.md`](DONE.md). This file is gaps only.

Verified live **2026-09-21 00:1x ET**. `main` green, ruff clean, suite exit 0
on **3,673 tests**, service live, equity **$1,103.95**.

**Merged since the last board:** Block R (every figure carries the instant it
was measured; the Nasdaq terms gate), Block N (Tesla's own IR feed, shipped
off because its terms could not be read), and three wiring fixes — the opening
drive's seven unbounded numbers, a latched streak halt that rendered as "Not
halted", and an endpoint guard a `//` comment could satisfy.

**Jump to what fixes it:** [🅆 Webull](#-webull) · [🅳 Databento](#-databento) ·
[📰 News sources](#-news-sources--the-binding-constraint) ·
[🛠️ Code](#️-code--things-i-can-build) · [⏱️ Time](#️-time--nothing-else-closes-these) ·
[🚫 Nobody](#-nobody-can-fix-these)

---

# ⚠️ CORRECTIONS — 2026-09-20, after 165 audit agents

**Nine things on this board were wrong. They are corrected here rather than
quietly edited, because a board that misreports is the defect it exists to
prevent.**

### 1. 🚨 The Webull HTTP 401 was never a valid test — and the route is closed

`WEBULL_DATA_APP_KEY` is **21 characters beginning with `<`** — the literal
placeholder `<production data key>`. `WEBULL_DATA_APP_SECRET` likewise. The
working trading key is 35 real characters, which is the contrast that makes it
obvious. **Every 401 I reported was the server rejecting placeholder text.**

I put that 401 at the top of this board as *"the binding blocker"* six times.

**And fixing it would not have helped.** Webull's own caution box documents that
**the consumer OPRA subscription does not carry to OpenAPI**. The "two free
questions" I told you to ask first are already answered in their docs: **no**.
Filling those credentials is hygiene, not a route to real-time.

### 2. Real-time options at **$0** does exist — Tradier

*"Real-time data is available to all Tradier Brokerage account holders for
US-based stocks and options."* **Lite plan $0/mo**, API included, $0 minimum,
OPRA's $1.25 absorbed. Supplies **19 of 23** fields in one call — including
`bid_date`/`ask_date`, **per-side publisher timestamps**, the field this repo
most needs and has on **zero rows, ever**.
**Unverified:** professional status is not addressed anywhere in their docs. Do
not assume $0 until the subscriber agreement is read.

### 3. A dead critical source means **no entries**, not half size

I wrote that L3 halves position size. Measured: `critical_dead` routes to
**L2_DEFENSIVE** — `may_open: False`, size multiplier **0.0**. `cboe_delayed` is
`critical: true, status: dead` right now. **I understated this one.**

### 4. `bing_news` reports **HEALTHY** and returns **zero items**

Three fetches with the bot's own UA: HTTP 200, 662 bytes, **0 items**. It
supplies **14,719 of 16,274** stored news items — **90.5%** of the corpus — and
news is the binding constraint. The two feeds this board *does* name as dead are
merely quiet on a weekend; the one it does not name is empty.

### 5. Equity is **$1,103.4707**, not $1,103.9507

Stated in bold three times, and DONE.md calls it *"preserved to the cent"*. The
fee correction applies to future fills only; all 26 existing rows carry the old
basis. **Overstated by exactly $0.48005.**

### 6. The chain-age gap is only **half** blocked

`_age_at_least_s` already computes an honest floor from the exchange calendar,
**with no credential and no vendor**, and is serving **117,878 s** on
`/api/market` while R9, the router ceiling and the freshness term all read
**900** — **131× understated**. The honest number is written, merged, and wired
to a dashboard header only.

### 7. `r9_quote_freshness` has **never bound**

`quote_age_s` returns the 900.0 constant for every unstamped row, and **every
row is unstamped**. The `_age_at_least_s` floor lives in `web/api.py`, not in
`risk/`. **The system cannot tell 900 seconds from 31 hours** — which is the
real argument for a publisher-stamped feed, not the 15 minutes.

### 8. The GEX two-spot defect **no longer exists**

I listed it as live. Both call sites pass `snap.spot`; there is exactly one spot
in the number. No dollar error to quantify.

### 9. `PENDING.md`'s readiness figures are stale on all four numbers

It says 13 trades / 4 days / Wilson 12.68% / breakeven 25.30%. Live: **12 / 3 /
13.81% / 19.50%**. This board matches the live system; PENDING.md does not.

---

# 🟥 ONE DECISION IS YOURS, AND IT TAKES EFFECT AT **07:00 ET** BY ITSELF

`ai.wybe.tbot.morning-restart` kickstarts the service at **06:00 CDT / 07:00 ET**.
That restart loads the merged code, and the merged code **does not call Nasdaq**.

**Why.** An audit read Nasdaq's own documents rather than trusting this repo's
account of them. `https://api.nasdaq.com/robots.txt` — the host the chain client
actually calls — is `User-agent: *` / `Disallow: /`, a blanket prohibition. The
mitigation in our code cited `www.nasdaq.com/robots.txt`, which is **a different
host** and therefore binds neither way, and it omitted that file's own
`Crawl-delay: 30`. Decisive and not previously on the table:
`https://www.nasdaq.com/legal`, fetched 2026-09-21T03:13Z, forbids

> "any process, whether automated or manual, to capture data or content from the
> Service"

and separately forbids extraction "for the purpose of training, coding or
development of artificial intelligence systems, machine learning models, or any
other form of data analysis software". This bot captures the option chain every
sixty seconds to feed a trading model. It is named twice.

CLAUDE.md §8 says a source that prohibits automated access ships **off by
default with the reason in code**, and that is what merged. `TBOT_ALLOW_NASDAQ`
is frozen at import, so a `.env` read after startup cannot arm it.

### What Cboe-only actually costs — measured, not assumed

| per RTH snapshot | `nasdaq_chain` | `cboe_delayed` |
|---|---|---|
| snapshots recorded | 1,353 | 556 |
| contracts seen | 2,269 | **4,931** |
| contracts **usable** | 2,269 | **4,715** — 2.08× more |
| vendor publish cadence, median | **60s** | 171s |
| same, p90 | **120s** | 480s |
| effective age the gate sees, median | **912s** | 988s |
| same, p90 | **922s** | 1,042s |
| **over the 1,200s freshness ceiling** | **0.6%** | 2.5% |

**Coverage is not the cost — freshness is, and it is small.** Cboe publishes
**2.08× the usable contracts** and carries bid/ask sizes on all 4,674 (Yahoo
publishes none). Its file advances every ~3 minutes against Nasdaq's ~1, which
lands as a median effective age of 988s against 912s. Measured against
`assess_data`'s own 1,200s ceiling over 556 recorded RTH snapshots, **2.5% of
Cboe cycles are refused on freshness against 0.6% of Nasdaq's** — so 97.5% of
cycles still price normally. All six unexpired contracts this bot has ever
traded are present in tonight's Cboe chain.

**The real cost is redundancy.** With Yahoo and Nasdaq both off on terms
grounds, Cboe is the *only* chain source, and CLAUDE.md §6's "no single point of
failure" is no longer satisfied for the data every trade is priced from.

**Proven in a live process, not only in tests.** A blue-green boot on port 8799
with its own `TBOT_DATA_DIR` and a copy of the ledger came up clean:
**0 calls to `api.nasdaq.com`, 1 to `cdn.cboe.com`.**

### If you want Nasdaq back, this is the whole change

Add to `EnvironmentVariables` in `~/Library/LaunchAgents/ai.wybe.tbot.plist`:

```xml
<key>TBOT_ALLOW_NASDAQ</key>
<string>true</string>
```

then `launchctl kickstart -k gui/501/ai.wybe.tbot`. **`.env` alone will not do
it, deliberately** — the value is frozen at import so a file read after startup
cannot arm a host the policy forbids, which is the same safety property
`_WEBULL_ARMED_AT_START` exists for.

**I did not set it.** It is a terms decision and the repo rule puts it with you.

---

# ⛔ FIRST: we are **not** getting real-time data

**Only the stock price is real time (~4.9s, pyth).** Option quotes are **15
minutes** behind by OPRA rule; open interest is **a full day** behind and
changes **zero times** during market hours. **Nothing merged today changed
that** — the work made the bot honest about its staleness, not fresher.

---

# 🅆 WEBULL

## What Webull could still fix

| | gap | what Webull gives | blocked by |
|---|---|---|---|
| 🔴 | **Chain age is ASSUMED** — a hardcoded 900.0s, `age_is_measured` false on all 6,085 snapshots | a real per-contract `quote_time`, so staleness becomes **measured** | the 401 |
| 🔴 | **Quote sizes missing** — Nasdaq publishes none, so every fill is modelled | bid/ask sizes on every contract it answers | the 401 |
| 🔴 | **Open interest unpublished on ~25% of the book** | fills the gap from the free tier | the 401 |
| 🔴 | **Option bar history** — listed BLOCKED in requirements | 1-minute option bars, 1,200 per request | the 401 |
| 🔴 | **Option bid/ask 15 min delayed** | **real time, IF** the OPRA entitlement reaches OpenAPI | unknown — ask |
| 🔴 | **MQTT streaming** — the only path that could replace the chain wholesale, no symbol cap, push-based | a live push feed | `rc 104 Invalid AppKey` |

## What is blocking every one of them

| | blocker | measured state | fix |
|---|---|---|---|
| 🔴 | **HTTP 401** | on **both** `api.webull.com` **and** `api.sandbox.webull.com`. **This is the binding blocker** — nothing above works until it clears | working data credentials in `WEBULL_DATA_APP_KEY` / `WEBULL_DATA_APP_SECRET` |
| 🔴 | **`.env` line 43** | **still broken.** The value contains a `#`, so the hostname becomes `api.webull.com␣␣␣␣␣␣# only if y`. `load_dotenv` strips quotes and whitespace but **not inline comments**. `.env` is gitignored — no code change can ship this | put a bare hostname on its own line |
| 🔴 | Production key | needed for MQTT and production REST | Webull **developer portal**, separate from the app account |
| 🟡 | **Two free questions** | **ask these first** — they cost nothing and decide whether anything paid is worth buying | 1) does **OpenAPI** honour the consumer OPRA subscription, or does API access carry its own entitlement? 2) does it apply to **sandbox**, or production only? |

**The honest risk, stated before you spend:** the endpoint is
`api.sandbox.webull.com`. A sandbox is simulated and **may report
`delay_minutes: 15` whatever you buy.** Those two questions settle it for free.

**Code side is done.** The adapter, the overlay, per-field provenance,
per-side sizes, the endpoint guard and order-path isolation are all merged and
tested. Webull **trading** already works — 24 fills, **$0.00 divergence**.
Everything outstanding is a credential or an answer.

---

# 🅳 DATABENTO

## What Databento can fix

| | gap | cost | verdict |
|---|---|---|---|
| 🔴 | **Real-time option quotes** — genuine 42µs cross-connect / 590µs internet | **$199/month** + a client that does not exist | **not now** — see below |
| 🟡 | **Contract identity** for the 680 MB already bought (rows carry only an integer `instrument_id`) | **$0.025048** — `definition` × 3 sessions | only alongside a loader |
| 🟡 | **The 2 round trips our own book cannot see** | **$0.285386** | after the above |
| 🟡 | **Volatility-stratified history** — our 3 owned sessions are the **quietest quartile** of 501 | **≈$3.40** for 10 sessions | the honest next purchase |

## What Databento cannot fix

| | why |
|---|---|
| 🚫 | **Open interest** — `statistics` prices at **$0.000000 across the entire regular-hours session**. It is a pre-open artefact. Nothing arrives intraday, at any price |
| 🚫 | **Greeks** — Databento is *raw market data*. It publishes no greeks and no IV in any schema |

## Why real-time is not bought yet

* the account has **no live licence** — `opra-pillar.lsg.databento.com` accepts
  the CRAM digest (**so the key is valid**) and answers *"A live data license is
  required to access OPRA.PILLAR"*
* the repo has **no live client, no CRAM handshake, no DBN decoder**, and the
  SDK is **not installed**. Our module speaks HTTP to `hist.databento.com` only
* `chain_poll_seconds` is 120, so a feed swap moves staleness error from ~293%
  of the spread to ~107% — **not to zero**
* **it would not make the bot trade**: perfect data reaches **0.136** against a
  0.40 bar
* **`freshmark` already corrects ~89%** of the error for free — median $7.50 →
  **$3.08**

**Budget: $98.04 of $100 left** (and the guard is set $25 below your $125
credit — one config value, **T14**). **Recommendation: buy none of it today.**

---

# 📰 NEWS SOURCES — the binding constraint

**This is the only gap that decides whether the bot makes money.**

    news 0.183  ×  flow 0.95  ×  chart 1.05  ×  data 0.708  =  0.13
    the bar is 0.40

| | gap | measured |
|---|---|---|
| 🔴 | **News never reaches the bar** | best of **554** clusters = **0.334**. `corroboration` caps at **0.3**; the stated fix is *"needs a second independent outlet on one story"* |
| 🔴 | **Only tier-one sources clear it alone** | `sec_edgar`, `fred`, `nhtsa`, `nasdaq_halts` reach corroboration 1.0 from a single origin. A Tesla 8-K scores ~0.90 — but Tesla files a median of **21 days apart** |
| 🔴 | **`globe_newswire` and `marketwatch` show dead** | both return **HTTP 200 with fresh items** — their thresholds are **weekday cadences** and the health check does not know the market is shut. See 🛠️ below |

**Adding general outlets is proven not to work** — measured, not assumed:
`pr_newswire` returned **157 items and zero** Tesla-relevant; `globe_newswire`
**53 and zero**. The lever is **more tier-one-grade primary publishers**:
California DMV autonomous-vehicle reports, the Federal Register, CPSC recalls,
Tesla's own IR feed, court filings.

**Nothing else on this board changes whether the bot trades.**

---

# 🛠️ CODE — things I can build

| # | gap | why it matters | when |
|---|---|---|---|
| 1 | 🚨 **Session-aware staleness** | `L3_REDUCED` is *"a non-critical source down: trade, **smaller**"*, and `app.py:3686` — *"DEGRADED pins the ladder to L3 and **half size**"*. Two feeds quiet over a weekend can **halve every position at Monday's open** | **before Monday 09:30** |
| 2 | **Tier-one news sources** | the only lever that changes whether it trades | next build |
| 3 | **T2's wiring half** | `LearningLoop(` at `app.py:3979` has **no `conn=`**, so path nets publish `null`. Guarded by a strict xfail. Note the PRD's premise was **wrong**: that number was *published*, never acted on | reporting fix |
| 4 | **Six residuals** | AST guard evades on `float(q.vega)` and `q.vega or 0.0`; T5's degraded-count regex catches only word-spelled numbers; `priced_population` served with no UI reader; `load_shadow_predictions` has no caller in `src/`; two docstrings freeze drifted counts; 97 worktrees / 1.9 GB | housekeeping |

---

# ⏱️ TIME — nothing else closes these

| | gap | measured |
|---|---|---|
| 🔴 | **Readiness gate: NOT READY** | **12 trades** vs a floor of **30**; **3 trading days** vs **15**. Publishes three failures, including a Wilson lower bound of **13.81%** against a **19.50%** break-even |
| 🔴 | **Exit edge unproven** | **measured, and no difference is detectable**: paired difference **0.45 SE from zero**, or **0.09 SE** excluding the two degraded windows. The sign flips if you drop any single trade |

Both need the same thing: **~30 round trips over 15 trading days.**

---

# 🚫 NOBODY CAN FIX THESE

| | gap | why |
|---|---|---|
| 🚫 | **Option quotes 15 min delayed** | **OPRA licenses real-time.** Every free feed is delayed *by rule* |
| 🚫 | **Open interest T-1** | the OCC computes it from **overnight clearing**. Confirmed twice — Databento `statistics` at $0.000000 across RTH, Barchart once daily at ~09:50 ET |
| 🚫 | **GEX measures yesterday** | follows from the above. The maths is live; the positions are a day old |

**Measured so nobody has to guess:** open interest changes **zero times** during
market hours (390,400 RTH pairs). Polling more often buys **literally nothing**.
Net GEX moved **−0.4%** over a full session, and the flip, both walls and the
peak strike moved in **0 of 79** snapshot-pairs — but that is **n=2 day-pairs:
INSUFFICIENT, not a finding.**

---

# 🎯 IN ORDER

| # | do this | cost | who |
|---|---|---|---|
| **1** | **Fix `.env:43`** | free | 🅆 you |
| **2** | **Ask Webull the two questions** | free | 🅆 you |
| **3** | **Session-aware staleness** — before Monday's open | free | 🛠️ me |
| **4** | **Rotate credentials** — Supabase, OpenRouter, Cloudflare, Webull app key | free | 🔑 you |
| **5** | **Working Webull data credentials** — clears the 401, unblocks six gaps | free? | 🅆 you |
| **6** | **Build tier-one news sources** | free | 📰 me |
| **7** | Let it run — the gate needs 30 trades over 15 days | time | ⏱️ |

### The single sentence

**Nothing here is blocked on money.** Six gaps clear the moment Webull's 401
does; three are physics; one decides whether this ever makes money and it is
**news**; the rest need trades.
