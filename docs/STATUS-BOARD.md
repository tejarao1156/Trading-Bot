# 🔴 STATUS BOARD — the gaps, grouped by what fixes each one

Everything that already works is in [`DONE.md`](DONE.md). This file is gaps only.

Verified live 2026-09-19 21:3x ET. `main` green, ruff clean, suite exit 0,
service live, equity **$1,103.9507**.

**Jump to what fixes it:** [🅆 Webull](#-webull) · [🅳 Databento](#-databento) ·
[📰 News sources](#-news-sources--the-binding-constraint) ·
[🛠️ Code](#️-code--things-i-can-build) · [⏱️ Time](#️-time--nothing-else-closes-these) ·
[🚫 Nobody](#-nobody-can-fix-these)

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
