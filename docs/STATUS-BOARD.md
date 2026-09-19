# 🟢🔴 Status board

Every figure verified against the running system, 2026-09-19 02:15 ET.

🟢 healthy · 🟡 works but degraded · 🔴 broken or not real-time · 🚫 cannot be fixed
🛠️ I can fix in code · 🔑 needs you

---

## ⚡ RIGHT NOW

    service        live, heartbeat 35s, level L0 (market closed)
    equity         $1,103.95     open positions 0
    realised       webull +$169.03 (12 trades) · simulator -$65.08 (1, paper)
    chain          nasdaq_chain, 2,293 contracts, >=10.0h old (market shut)
    suite          green · ruff clean · main c9628c2 · working tree clean

---

## ✅ WEEKEND BUILD — COMPLETE

Five groups built **in parallel**, reviewed independently, merged **one at a
time** with a full regression between each, verified live.

| group | reviewer | merged | live evidence |
|---|---|---|---|
| **G1** news visibility | ❌ → fixed | ✅ | ceiling **0.334 over 486** clusters, `reachable=false` |
| **G2** money | ✅ 1 must-fix → fixed | ✅ | `fee_basis: venue_measured, $0.02/contract` |
| **G3** chain hygiene | ✅ 2 must-fix → fixed | ✅ | 21-hour books refused |
| **G4** observability | ❌ → fixed | ✅ | `source_health` **18 rows** (was 0) |
| **G5** data quality | ❌ → fixed | ✅ | a replay no longer counts as health |

**Three of five came back unsound.** Every finding was real; all six fixed:

* a 21-hour book inherited *"two sources agreeing"* from a comparison against a
  book that no longer existed
* a **replayed** body earned its source a health record — *"a 200 response is
  not health"*, and a replay is not even a 200
* `describe()` printed **13:30-20:00 ET** for a session that ran 09:30-16:00
* the news ceiling read a column **the capability ladder had capped** — 90 of
  486 degraded rows reported as what the source list can produce
* the verdict **blamed the source list** when news was not the binding factor —
  the same misattribution it was built to stop, one level down
* `FeeBasis` was stamped and **read by nothing**

**One interaction only sequential merging could catch:** G3 and G5 were each
green alone and **red together**. G3 correctly refuses a cross-check partner
past the staleness ceiling; G5's fixture used a 1,609s partner against a 1,200s
limit. Neither fix was wrong — the fixture was.

---

## 📊 MARKET DATA

| | what | actual | how it gets fixed | who |
|---|---|---|---|---|
| 🟢 | **TSLA stock price** | **4.87s** (pyth) | — | — |
| 🟢 | TSLA price, 2nd vote | agrees to **$0.01** | — | — |
| 🟢 | Backup chain staleness | **capped at 20 min** | fixed — 21-hour books refused | ✅ |
| 🟢 | Cross-source agreement | **repaired** | a not-due source now replays its last body | ✅ |
| 🔴 | **Option bid/ask** | **15 min** | 🚫 OPRA licenses real-time; every free feed is delayed **by rule** | 🔑 |
| 🟡 | Chain age is **assumed** | constant `900.0` | Webull publishes a real `quote_time`; adapter built, **not wired** | 🛠️ |
| 🟡 | **Greeks** | **69% coverage** | Webull free tier fills it — **deferred**, see bottom | 🛠️ |
| 🔴 | **Open interest** | **T-1, a full day** | 🚫 OCC publishes once daily, for everyone | — |
| 🔴 | GEX / gamma | live spot × **T-1** OI | 🚫 inherits the above | — |

---

## 🔌 WEBULL

| | what | status |
|---|---|---|
| 🟢 | **Trading (orders)** | 24 fills, **$0.00** divergence from the venue |
| 🟢 | Quotes agree with our chain | **$0.000** median over 18 contracts |
| 🟢 | 1-minute option bars | **works, free** — `REQUIREMENTS.md` wrongly calls this blocked |
| 🟢 | Enable/disable switch | `TBOT_WEBULL_QUOTES` — verified across **6** combinations |
| 🔴 | **Real-time options** | `delay_minutes: 15` — entitlement has not arrived |
| 🔴 | **Production REST** | **HTTP 401** with sandbox keys |
| 🔴 | **MQTT streaming** | **`rc 104 Invalid AppKey`** — the only path that could replace the chain |
| 🚫 | Entitlement check | `/app/subscriptions/list` **404** — no endpoint exists |

---

## 🚦 WHY IT IS NOT TRADING

| | factor | value | needed |
|---|---|---|---|
| 🔴 | **News** | **15%** | **64%** |
| 🟡 | Data quality | **63%** | 100% |
| 🟢 | Flow | 95% | — |
| 🟢 | Chart | 105% | — |
| | **RESULT** | **9.4%** | **40% bar** |

> **Even with PERFECT data the score is 15%.** Real-time data does not unblock
> trading.
>
> **The one route that does:** a Tesla 8-K through `sec_edgar` scores
> **1.00 × 1.00 × 0.90 ≈ 0.90** — tier-one short-circuits corroboration, so no
> second outlet is needed. It has never fired because Tesla files 8-Ks a median
> of **21 days apart** and the bot has run two weeks. **Proven end to end by
> test before it first runs for real.**
>
> **Adding Reuters/AP/Bloomberg was cancelled** — measured: high-reliability
> feeds carry **0** Tesla items, and the best non-tier-one cluster in the whole
> corpus reaches 0.428 against 0.637.

---

## ⚙️ SYSTEM HEALTH

| | what | status |
|---|---|---|
| 🟢 | Service | live, 0 failures, 0 recoveries |
| 🟢 | Book / ledger | **$0.00** divergence |
| 🟢 | Exits | +$87 win / −$27 loss — the only thing earning |
| 🟢 | Restart safety | idempotent, blue-green verified |
| 🟢 | **Ingest budget** | chain was **unbounded** (max 139.5s) → capped at 12s |
| 🟢 | **Weekend backoff** | ~73,000 → ~4,900 requests per weekend |
| 🟢 | **Fee model** | charges **$1.45**, and says the figure is *inferred* |
| 🟢 | **`source_health`** | **18 rows** — writes on state change only |
| 🟢 | Cancelled orders | **already recorded** — no writer needed |
| 🟡 | `market_session` | 0 rows — **correct, it is Saturday.** Verified: writes Monday 09:30-16:00 ET, handles the Nov 27 early close as 09:30-**13:00 ET**, refuses July 3 |
| 🟡 | Learning | **4 of 30** observations — only time fixes this |

---

## 💰 MONEY

| | | |
|---|---|---|
| 🟢 | Webull realised | **+$169.03**, 12 trades |
| 🟡 | Simulator (paper) | −$65.08, 1 trade — carried separately, never blended |
| 🟢 | Equity | **$1,103.95**, book flat |
| 🟢 | vs Webull statement | **closed** — the fee model now charges what the venue charged |
| 🔴 | Statistical significance | **+$8.00 ± $16.6/trade = 0.51σ from zero** |

> 16 trades against a floor of 30, over 7 days against a floor of 15. The bot's
> own readiness gate: *"16 trades across 7 days is one market condition sampled
> 16 times."*

---

## 🎯 NEXT

| # | action | who |
|---|---|---|
| 1 | **Let it run.** 30 trades over 15 days is the only free way to learn whether the +7-point exit margin is real | ⏱️ |
| 2 | Ask Webull: does **OpenAPI** honour the OPRA subscription, and does it reach **sandbox**? | 🔑 |
| 3 | **Production API credentials** — the only route to real-time *and* to MQTT replacing the chain | 🔑 |
| 4 | Wire Webull `quote_time` + greeks (the two ambers above) | 🛠️ |

---

### 🔴 Biggest red

Real-time options needs a licensed **OPRA entitlement on production
credentials**. Sandbox keys are rejected by production REST (401) and by the
stream (Invalid AppKey), and **no endpoint exists** to check an entitlement.

### 🟢 Biggest green

**The exits work.** 31% win rate against a 23.8% break-even — a **+7 point
margin** — from a ratcheting stop that cuts losers at −28% while letting winners
run to +64%. **Do not touch this.**

### ⚠️ Deferred, and said plainly

**B1 — fill the greek gap from Webull — was not built.** The agent refused it
with reasoning I accept: *"the stated outcome is arithmetically impossible on
the book the 69% was measured from."* It is amber above rather than green, and
it is not quietly marked done.
