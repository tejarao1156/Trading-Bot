# PRD — the state of the system, and what to do next

**2026-09-20.** Written after **165 audit agents** across three waves and **101
commits** in one day. Every figure is measured against the running system or
labelled otherwise.

> **The one-sentence version.** The bot is now *honest* — it reports its own
> performance correctly, knows what it does not know, and refuses to publish
> statistics it cannot support. It is **not** profitable, it does **not**
> currently trade, and the reason is **news**, not data freshness.

---

## 0. Where we are, live, right now

    score     news 0.119 x flow 0.95 x chart 1.05 x data 0.708 = 0.084
    the bar   0.40          binding factor: NEWS
    gate      12 trades, 3 trading days, win 33.3%
              Wilson 13.81% against a 19.50% break-even -> NOT READY
    money     equity $1,103.95   realised $105.00   float $1,000
    service   live, 200 cycles, level L0 (market closed)

---

## 1. Where we started this morning

| | state at 00:00 |
|---|---|
| The readiness gate | reported **$711.95** — **6.8× too high**, in the loosening direction |
| Trade attribution | an unknown vega recorded as a confident **$0.00** on 81 of 115 rows |
| `record_account_snapshot` | written, tested, mirrored to Postgres — **zero callers, 0 rows** |
| Greek coverage | scored over contracts the bot **cannot buy** |
| A 100× vega error | **passed the entire 146-file test suite** |
| The exit edge | believed to be **+7 points**, never measured |
| Webull endpoint | **45 DNS failures an hour**, silently swallowed |
| `oi_asof` | clock arithmetic, did not survive a restart |

---

## 2. What shipped today — 13 of 14 PRD items, six groups merged

| group | what | commit |
|---|---|---|
| **A** | Databento exit replay driving **16 of 18** live risk rules | `ccb15f9` |
| **B** | Webull free tier: measured staleness, per-field provenance | `f77c803` |
| **T5** | The exit ladder replayed over the bot's **own** recorded book | `018f9f8` |
| **G1** | T1–T4 — the money truth | merged |
| **G2** | T6–T12 — honest greeks, unwired components | merged |
| **G3** | T11, T13 — plumbing | merged |

**The gate now tells the truth:**

    before   16 trades   +$711.95     a contract's CUMULATIVE figure
    after    12 trades   +$169.03     money_source=ledger, tier=recorded
                                      reconciles_with_pnl = TRUE

**And the exit edge was finally measured** — against what the bot actually did:

    paired difference, same 11 entries
      +$51.00 total, +$4.64/trip   --  0.45 SE from zero
      leave-one-out -$23 to +$113: the sign does NOT survive dropping one trip
    excluding two DEGRADED windows, as the rules require
      +$9.00 total, +$1.00/trip    --  0.09 SE from zero

**There is no detectable difference between the exit ladder and what the bot
did.** The study refuses to publish — on price tier, not even the sample floor.

---

## 3. The gaps the audit found

### 3a. 🔴 COSTS MONEY — both on the path that actually traded

| # | gap | evidence |
|---|---|---|
| **1** | **R2 tests the order, never the resulting position** | Three 1-contract buys one minute apart on 2026-09-18 reached a **$466** cost basis against a **$248.48** cap. **No R2, no R15 rejection.** Positions key by OCC symbol so three lots are one R15 slot; there is no per-symbol cap and no re-entry memory. It won +$240.75, which is why nobody noticed |
| **2** | **The chart cap is escaped by a defaulted keyword** | `lab_signals.py:245/278` call `explain(...)` bare, so `carried_by` defaults to `"news"`. The same 0.76 reading scores **0.5367 → TRADE** as news and **0.2260 → hold** as chart. **All four signal-desk trades** went through it. The repo already fixed this in the sibling function |

### 3b. 🟠 CORRUPTS EVIDENCE

| gap | evidence |
|---|---|
| **Greeks solved at the wrong instant** | Priced when quotes *arrive*, not when they were *struck*. Moving one timestamp gives a **15.8× reduction** in disagreement with Cboe's published greeks; vega **25% low** at 2 DTE; **78.6%** of 1.5M recorded rows solved outside market hours |
| **`implied_vol` fabricates values** | Checks only the *lower* bound, and uses undiscounted rather than forward intrinsic. 162 rows solve to **1e-4** (0.01% vol), one to **5.0** (500%). The caller `implied_vol(...) or 0.0` then writes `vega_known=True` |
| **`shadow_prediction.resolve_after` compared as TEXT in SQL** | 9 of 115 rows written with an Eastern offset; they became due **four hours early**, and 7 resolved before the snapshot they needed existed |
| **`independent_n` can never collapse anything** | Its key is unique by construction. Reports **108** independent observations where there are **3** — a Wilson interval **6× too narrow** |
| **`yahoo_chain` never sets the known-flags** | Absent volume/OI recorded as a vendor-published zero |
| **Expiry year guessed by a ±180-day heuristic** | While the vendor publishes the year explicitly in a field the parser discards |

### 3c. 🟡 The news pipeline — the binding constraint

| gap | evidence |
|---|---|
| **`bing_news` reports HEALTHY and returns zero items** | Three fetches: HTTP 200, 662 bytes, **0 items**. It supplies **90.5%** of 16,274 stored news items |
| **Ten weighted sources have no fetcher** | Including **three of the four tier-one** sources. The bot advertises *"only a tier-one item (fred, nasdaq_halts, nhtsa, sec_edgar) reaches corroboration 1.0"* — and three of those four do not exist |
| **`sec_edgar` is on a robots-disallowed path** | It fetches `sec.gov/cgi-bin/...`; `sec.gov/robots.txt` says **`Disallow: /cgi-bin`**. A standing violation of this repo's own ToS rule, on the only working tier-one source |

---

## 4. What was INACCURATE — nine corrections

**Stated rather than quietly edited, because a board that misreports is the
defect it exists to prevent.**

| # | I said | measured truth |
|---|---|---|
| **1** | Webull HTTP 401 is "the binding blocker" *(said six times)* | `WEBULL_DATA_APP_KEY` is **21 chars beginning with `<`** — the literal placeholder. Every 401 was the server rejecting placeholder text. **And Webull's own docs say the consumer OPRA subscription does not carry to OpenAPI — the route is closed** |
| **2** | A dead critical source halves position size | `critical_dead` routes to **L2_DEFENSIVE** — `may_open: False`, multiplier **0.0**. **No entries at all.** I understated it |
| **3** | Equity $1,103.9507, "preserved to the cent" | **$1,103.4707.** The fee fix applies to future fills only. Overstated by **$0.48005** |
| **4** | Chain age is blocked on the 401 | **Half of it is not.** `_age_at_least_s` already computes an honest floor with no credential, serving **117,878 s** while R9 and the router read **900** — **131× understated** |
| **5** | The GEX two-spot defect is live | **It no longer exists.** Both call sites pass `snap.spot` |
| **6** | A 15-min stale quote costs $35/contract | **$3.50** — 1.00× the spread. My delta×σ calculation priced a contract the bot cannot afford |
| **7** | T6's greek-coverage lift is 1.1062 | **1.0216** — one fifth of the claim, zero actionable crossings |
| **8** | The corrupted endpoint is 35 chars | **31.** The 35 belongs to the working trading key |
| **9** | `PENDING.md`'s readiness figures | Stale on **all four**: 13/4/12.68%/25.30% vs live **12/3/13.81%/19.50%** |

**Also:** `r9_quote_freshness` has **never bound** — `quote_age_s` returns the
900.0 constant for every row and every row is unstamped. **The system cannot
tell 900 seconds from 31 hours.**

---

## 4b. 🧠 The learning rate — audited separately, five gaps

**The rate mechanism is correct and must not be changed.** It moves toward the
Wilson *lower bound*, never the observed rate — exactly the repo's rule.

| gap | measured |
|---|---|
| **Nothing has ever adapted** | `MIN_INDEPENDENT = 30`; both paths at **n=4** and **n=3**, `adapted=False`. Every trade ever made used the untouched 0.55 prior. **~5 weeks to the floor** at 2.3 outcomes/day — and only if it trades |
| **6 of 13 round trips missing** | Only **7** graded outcomes exist. **46% of the evidence never reaches the learner** |
| **The inflated figure survives in the store** | `lessons.json` still holds `net_after_costs = 710.17`; true ≈ **$228.67**. Withdrawn from the API, not from disk |
| **`independent_n` can never collapse** | Reports **108** independent observations where there are **3** — Wilson **6× too narrow** |
| **One market sampled N times** | 3 trading days. Reaching the floor is necessary, not sufficient |

Full detail and the implementation plan: **`docs/PRD-fixes-today.md`**.

---

## 5. ✅ FIXABLE RIGHT NOW — free, no vendor, no subscription

Ranked by (value to making money) ÷ (risk of breaking something).

| # | fix | why | hours |
|---|---|---|---|
| **1** | **Wire the free news sources** — `nhtsa` ($0, verified live, tier-one), `nasdaq_halts` ($0, 13 items, 0.1 s), port `sec_edgar` to `data.sec.gov` | **The only lever on whether the bot ever trades.** Also fixes a live robots violation | 6 |
| **2** | **Fix `bing_news`** — 90.5% of the corpus returns nothing while reporting healthy | Free, and it is the largest single news source | 2 |
| **3** | **R2 must test the resulting position**, not the order | A risk cap walkable by splitting an order | 3 |
| **4** | **Pass `carried_by` explicitly** in `lab_signals.py` | A cap escaped by a default; all four desk trades used it | 1 |
| **5** | **Wire `_age_at_least_s` into R9 and the router** | Already written, already correct, **131× more honest** than what the gates read | 2 |
| **6** | **Price greeks at the quote instant** | **15.8×** better agreement with Cboe | 4 |
| **7** | **Make `implied_vol` refuse** instead of fabricating 1e-4 / 5.0 | Unknown is not zero | 3 |
| **8** | **Session-aware staleness** — before Monday 09:30 | Weekend-quiet feeds can block entries entirely | 3 |
| **9** | **Fix `resolve_after`** TEXT comparison and `independent_n` | Wilson **6× too narrow** | 2 |
| **10** | **Fix `.env:43`** | One line. Stops 45 DNS errors an hour | 0.1 |

**Total: ~26 hours. Zero dollars.**

---

## 6. 💵 NEEDS A SUBSCRIPTION — and what each actually buys

| route | vendor fee | OPRA fee | verdict |
|---|---|---|---|
| **Tradier Brokerage** | **$0** (Lite) | **$0**, absorbed | ✅ **The best route.** Real-time options for account holders. **19 of 23 fields**, including `bid_date`/`ask_date` — per-side publisher timestamps, the field this repo has on **zero rows, ever**. ⚠️ **Professional status is not addressed anywhere in their docs — read the subscriber agreement first** |
| **IBKR** | $1.50/mo non-pro | included | ❌ **Throughput, not price.** 100 concurrent lines against a **2,293-contract** book = **4.3% coverage**. 48% costs **$301.50/mo** — dearer than Databento for the whole feed |
| **marketdata.app** | $30–75/mo | — | Viable second choice |
| **Databento** | **$199/mo** | included | ❌ **Not now.** No live licence on the account, and no live client, CRAM handshake or DBN decoder in the repo |
| **Webull** | — | — | ❌ **Closed.** Their docs state the consumer subscription does not carry to OpenAPI |

**What a real-time feed actually buys:** the **20-field option block and nothing
else**. It does **not** buy open interest — and **GEX's binding input is open
interest**, so $199/mo would not make one GEX number fresher than T-1.

**And it will not make the bot trade.** Perfect data reaches **0.136** against a
0.40 bar. The honest case for real-time is **better exits** — tempered by
`freshmark` already correcting **~89%** of the staleness for free.

---

## 7. 🚫 CANNOT BE FIXED — by us, or by anyone, at any price

| | why |
|---|---|
| **Option quotes 15 min delayed** | OPRA Fee Schedule footnote 6: data becomes delayed *"after at least 15 minutes"*. Every free feed is delayed **by rule** |
| **Open interest is T-1** | The OCC computes it from **overnight clearing**. Cboe's own words: *"Intraday feeds exclude open interest fields."* Measured: OI changes **zero times** during market hours across 390,400 RTH pairs |
| **GEX measures yesterday's positions** | Follows directly — the maths is live, the positions are a day old |
| **Scraping as a route to real-time** | **No.** Public sites are delayed *by licence*; Cboe's own URL is literally `delayed_quotes`. Scraping trades a **measured** delay for an **unmeasurable** one — no provenance, no publisher timestamp, usually no sizes, silent breakage |
| **Statistical significance by effort** | Only more trades: ~30 over 15 trading days |

---

## 8. The order

| # | do | cost | who |
|---|---|---|---|
| **1** | Free news sources + fix `bing_news` | **$0** | me |
| **2** | The two COSTS_MONEY refusals (R2, `carried_by`) | **$0** | me |
| **3** | `.env:43`, then the evidence fixes | **$0** | me |
| **4** | Read Tradier's subscriber agreement on professional status | **$0** | **you** |
| **5** | Open a Tradier account if it clears | **$0** | **you** |
| **6** | Rotate credentials — Supabase, OpenRouter, Cloudflare | **$0** | **you** |
| **7** | Let it run — the gate needs 30 trades over 15 days | time | — |

### The single sentence

**Nothing that matters is blocked on money.** One item decides whether this ever
makes money and it is the **news source list**; two are risk caps that can be
walked through; three are physics; and the rest need trades.
