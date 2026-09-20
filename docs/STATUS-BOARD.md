# 🔴 STATUS BOARD — the gaps

**This file carries gaps only.** Everything that works has moved to
[`DONE.md`](DONE.md).

Verified against the running system, 2026-09-19 21:0x ET. `main = faabc34`,
ruff clean, full suite exit 0, service live, equity **$1,103.9507**.

Every gap is sorted by **who can close it**:

🧠 **the only one that decides whether we make money** · 🚫 **nobody can fix** ·
💵 **money** · 🔑 **only you** · ⏱️ **only time** · 🛠️ **buildable**

---

# ⛔ NO — WE ARE NOT GETTING REAL-TIME DATA

**Read this first. It is the most misread thing on this board.**

**Only the stock price is real time. Nothing else is, and almost none of it can
be made so.**

| what | actual latency | real time? |
|---|---|---|
| **TSLA stock price** | ~**4.9s** (pyth) | ✅ **the only one** |
| `realtime_spot` right now | `null` — *"no source answered inside its freshness window"* | ⚠️ normal with the market shut; **re-check Monday 09:30** |
| **Option bid/ask** | **15 minutes**, and the age is *assumed*, not measured | ❌ |
| The book we price from | **Friday's close** | ❌ |
| **Open interest** | **T-1 — a full DAY**, and it changes **zero times** during market hours | ❌ |
| **GEX** | maths live, **positions a day old** | ⚠️ half |
| Greeks | only ever as fresh as the quotes they come from | ❌ |
| News | 136s at best; two feeds falsely dead | ⚠️ |

### Nothing merged on 2026-09-19 changed any of this

Everything shipped made the bot **honest about how stale its data is**. That is
not the same as making the data fresh, and it was never sold as that. The data
term improved **0.641 → 0.708** — real, and still nowhere near enough.

### Why the two big gaps cannot be closed by code

* **Option quotes: OPRA licenses real-time.** Every free feed is delayed 15
  minutes *by rule*. Databento **does** sell genuine real-time — 42µs
  cross-connect, 590µs internet — but our key carries **no live licence** (the
  gateway accepts the CRAM digest, then refuses), the repo has **no live client,
  no CRAM handshake and no DBN decoder**, and the SDK is not installed. That is
  **$199/month plus a build**.
* **Open interest: the OCC computes it from overnight clearing.** There is no
  real-time open interest to buy, from anyone, at any price. Confirmed twice —
  Databento's `statistics` prices at **$0.000000 across the whole session**, and
  Barchart updates once daily at ~09:50 ET.

### And buying it would not make the bot trade

Measured: **perfect data reaches 0.136 against a 0.40 bar.** The binding factor
is news. What real-time would genuinely buy is **better exits** — and
`freshmark` already corrects ~89% of that error for free.

---


# 🧠 THE ONE THAT MATTERS

## The bot will not trade, and the reason is news

Measured live from `/api/blockers`:

    news 0.131  ×  flow 0.95  ×  chart 1.05  ×  data 0.641  =  0.084
    the bar is 0.40

| scenario | score | verdict |
|---|---|---|
| today | 0.084 | no trade |
| **perfect data** — real-time, 100% greeks, measured age | 0.136 | **no trade** |
| **perfect data + the best news in 554 clusters** | 0.333 | **still no trade** |

The bot names its own binding factor:

> *"NOT reachable on this source list… **the constraint is the SOURCE LIST, not
> the story.**"*

`corroboration = 0.3`, and its stated fix is *"needs a second independent outlet
on one story."* Only tier-one sources (`sec_edgar`, `fred`, `nhtsa`,
`nasdaq_halts`) reach 1.0 from a single origin.

**Nothing merged so far touches this.** Everything shipped makes the bot
*honest*. This is the only item that makes it *trade*.

**And adding general outlets does not work — that is measured, not assumed:**
`pr_newswire` returned 157 items and **zero** Tesla-relevant; `globe_newswire`
53 and zero. The lever is **more tier-one-grade sources**: California DMV
autonomous-vehicle reports, the Federal Register, CPSC recalls, Tesla's own IR
feed, court filings. Each is a primary publisher that could clear the bar alone.

---

# 🚫 NOBODY CAN FIX THESE

| what | why | confirmed |
|---|---|---|
| **Option quotes 15 min delayed** | **OPRA licenses real-time.** Every free feed is delayed *by rule* | — |
| **Open interest is T-1** | the OCC computes it from **overnight clearing** | twice, independently |
| **GEX measures yesterday's positions** | follows from the above; the maths is live, the positions are not | — |

**Both confirmed from opposite directions:** Databento's `statistics` schema
priced **free** at **$0.000000 across the entire regular-hours session** — it is
a pre-open artefact. Barchart updates open interest **once daily at ~09:50 ET**
and delays its quotes **25–30 minutes**, staler than ours.

### And the staleness was measured, so nobody has to guess

**Open interest changes ZERO times during market hours** — the feed steps once
at ~07:03 ET and is frozen all session and all weekend. Across **390,400 RTH
pairs: zero changes.** Polling more often buys literally nothing.

Net GEX moved **−0.4%** over a full session on the one real test, and the gamma
flip, both walls and the peak strike moved in **0 of 79** snapshot-pairs. But
that is **n=2 day-pairs, both OPEX week — INSUFFICIENT, not a finding.**

**Quotes at 15 minutes cost about one whole spread:** median **$3.50/contract =
1.00×** the spread, p90 $16.50 = 4.83×, exceeding the entire spread **46.6% of
the time**. Corroborated on our own book at 1.17×. All sessions used are the
**quietest quartile**, so these are **lower bounds**.

**But ~89% of that variance is `delta × underlying move`, which `freshmark`
already corrects for free** — median $7.50 → **$3.08**. See
[`ANSWER-does-staleness-matter.md`](ANSWER-does-staleness-matter.md).

---

# 💵 MONEY WOULD FIX — and it still would not make it trade

**Real-time OPRA from Databento: $199.00/month**, licence fees included at the
personal non-professional tier. Usage-based live was discontinued 2025-06-03.

Three things block it even if paid:

* the account has **no live licence** — the gateway accepts the key, then
  answers *"A live data license is required to access OPRA.PILLAR"*
* the repo has **no live client, no CRAM handshake, no DBN decoder**, and the
  SDK is not installed
* `chain_poll_seconds` is 120, so a feed swap moves staleness error from ~293%
  of the spread to ~107% — **not to zero**

**What it would actually buy** is the residual `freshmark` cannot correct, on
days the existing correction hits its `MAX_MOVE` $4.00 cliff and switches
itself off. That is the honest case. *"It will make the bot trade more"* is not.

---

# 🔑 ONLY YOU CAN CLOSE THESE

| | what | measured state |
|---|---|---|
| 🔴 | **Webull data credentials** | **HTTP 401** on *both* `api.webull.com` and `api.sandbox.webull.com`. **The binding blocker** on measured staleness |
| 🔴 | **`.env` line 43** | **still broken — verified 21:0x ET.** The value still contains `#`, so the hostname is `api.webull.com␣␣␣␣␣␣# only if y`. `.env` is gitignored: no code change can ship this |
| 🔴 | **Credential rotation** | Supabase, OpenRouter, Cloudflare, **plus the Webull app key logged this session**. Outstanding all day |
| 🔴 | Production key / MQTT | `rc 104 Invalid AppKey` |
| 🟡 | **Two free questions to Webull** | does **OpenAPI** honour the consumer OPRA subscription, and does it reach **sandbox**? **Ask these first** — free, and they decide whether anything paid is worth buying |
| 🟡 | **T14** — the spend guard | set to **$100** against **$125** of free credit. Stopping **$25 short**. One config value |

---

# ⏱️ ONLY TIME CLOSES THESE

| | what | measured |
|---|---|---|
| 🔴 | **Readiness gate: NOT READY** | **12 trades** against a floor of **30**; **3 trading days** against **15**. Publishes three named failures, including a Wilson lower bound of 13.81% against a 19.50% break-even |
| 🔴 | **Exit edge unproven** | **measured, and no difference is detectable**: paired difference **0.45 SE from zero**, or **0.09 SE** once the two degraded windows are excluded. n=11 against a floor of 30 |

Both need the same thing: **about 30 round trips over 15 trading days.**

---

# 🛠️ BUILDABLE — open work, ranked

### 1. 🚨 The weekend-dead feeds — **before Monday 09:30 ET**

`globe_newswire` and `marketwatch` return **HTTP 200 with fresh items**, but
show **dead** because their thresholds (1 h, 24 min) are **weekday cadences**
and the health check does not know the market is shut.

**It costs money, not tidiness:** `L3_REDUCED` is *"a non-critical source down:
trade, **smaller**, lower ceiling"*, and `app.py:3686` — *"DEGRADED is what pins
the ladder to L3 and **half size**."* Two feeds quiet over a weekend can
**halve every position at Monday's open.**

The repo's own rule: *"Using the median marked a healthy feed dead during a
normal quiet spell."* A weekend is a normal quiet spell. `sparse=True` is the
wrong tool — `marketwatch` publishes every 24 minutes on a weekday. The fix is a
**session-aware staleness check** using the exchange calendar already in the repo.

### 2. T2's wiring half — **not delivered**

`LearningLoop(` at `app.py:3979` still has **no `conn=`** (verified: zero
matches), so `round_trip_net` is None and path nets publish as `null`. Guarded
by a **strict xfail** so the build breaks the moment someone lands it. The live
state is the conservative one — unknown, never an inflated number.

**Note the PRD's premise for this item is wrong**, found by the verifier: the
inflated number was **published, not acted on**. Nothing on the acting path
reads `net_after_costs` or `verdict`. Budget it as a reporting fix.

### 3. Residuals the reviewers named rather than buried

| | what |
|---|---|
| 🟡 | G2's AST guard **evades** on `float(q.vega)` and `q.vega or 0.0` — both planted and both passed |
| 🟡 | T5's degraded-count guard catches only **word-spelled** numbers; the same claim in digits passes |
| 🟡 | `priced_population` is served with **no UI reader** (exception path only) |
| 🟡 | `load_shadow_predictions` has **no caller** in `src/` — only an operator script |
| 🟡 | Two docstrings freeze counts that have **already drifted** |
| 🟡 | 97 worktrees, **1.9 GB** — housekeeping |

---

# 🎯 IN ORDER

| # | do this | cost | who |
|---|---|---|---|
| **1** | **Fix `.env:43`** — one line | free | 🔑 you |
| **2** | **Ask Webull the two questions** | free | 🔑 you |
| **3** | **Session-aware staleness** — before Monday's open | free | 🛠️ me |
| **4** | **Rotate the credentials** | free | 🔑 you |
| **5** | **Build tier-one news sources** — the only lever that changes whether it trades | free | 🛠️ me |
| **6** | Let it run — the gate needs 30 trades over 15 days | time | ⏱️ |

### The single sentence

**Nothing on this board is blocked on money.** One item decides whether this
makes money and it is the **news source list**; three are physics; four need a
credential or a free question from you; and the rest need trades.
