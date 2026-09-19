# 🟢🔴 Status board — what is live, what is not

Measured 2026-09-18 against the running system. 🟢 = real-time and healthy ·
🟡 = works but degraded · 🔴 = not real-time, or broken

---

## 📊 MARKET DATA

| | what | actual freshness | source |
|---|---|---|---|
| 🟢 | **TSLA stock price** | **4.87s** (p50) | pyth |
| 🟢 | **TSLA stock price (2nd vote)** | sub-second, agrees to **$0.01** | stockanalysis |
| 🔴 | **Option chain — bid/ask** | **15 min**, and *assumed* not measured | nasdaq_chain |
| 🔴 | Option chain — backup | **13 min – 21 hours** | cboe_delayed |
| 🔴 | Option chain — yahoo | **disabled**, publishes no timestamp at all | yahoo_chain |
| 🔴 | **Greeks** | 15 min · only **69% coverage** | from the chain |
| 🔴 | **Open interest** | **T-1 — a full day old** | OCC, once daily |
| 🔴 | **GEX / gamma** | live spot × **yesterday's** positions | derived |
| 🔴 | Databento | **194 min behind** — historical product | Databento |
| 🔴 | marketdata.app | **unusable** — `feed=live` returns 402 | — |

> **Across all 6,015 chain snapshots ever taken, `age_is_measured` = 0.**
> Nasdaq stamps a constant `900.0` whether the data is 2 minutes or 6 hours old.

---

## 🔌 WEBULL

| | what | status |
|---|---|---|
| 🟢 | **Trading (orders)** | **working** — 24 real fills, reconciled to **$0.00** |
| 🟢 | **Quote data agrees with our chain** | median difference **$0.000** over 18 contracts |
| 🟢 | **`quote_time`** | the **only** source that says when prices were true |
| 🟢 | **`bid_size` / `ask_size`** | present on **18 of 18** — nothing else publishes these |
| 🟢 | **1-minute option bars** | **works, free** (listed as BLOCKED in requirements — it isn't) |
| 🔴 | **Real-time options** | **`delay_minutes: 15`** — entitlement has NOT arrived |
| 🔴 | **Production REST** | **HTTP 401** — sandbox keys rejected |
| 🔴 | **MQTT streaming** | **`rc 104, Invalid AppKey`** — needs production keys |
| 🔴 | Entitlement check | **`/app/subscriptions/list` → 404** — impossible to query |
| 🔴 | Can it replace the chain? | **No** — 20 symbols/request vs 2,212 contracts = 111 calls/cycle |

---

## 🚦 WHY IT IS NOT TRADING

| | factor | value | needed |
|---|---|---|---|
| 🔴 | **News** | **15%** — capped by corroboration | **64%** |
| 🔴 | **Data quality** | **63%** — takes 37% off every score | 100% |
| 🟢 | Flow | 95% | — |
| 🟢 | Chart | 105% | — |
| | **RESULT** | **9.4%** | **40% bar** |

> ⚠️ **Even with PERFECT real-time data the score is 15% against a 40% bar.**
> Real-time data does **not** unblock trading. **News corroboration does.**

---

## ⚙️ SYSTEM HEALTH

| | what | status |
|---|---|---|
| 🟢 | Service | **live**, 0 failures, 0 recoveries |
| 🟢 | Book / ledger | **13 trades, $0.00 divergence** from the venue |
| 🟢 | Exits | winners **+$87**, losers cut at **−$27** by the ratcheting stop |
| 🟢 | Restart safety | replay idempotent · R16 tightens · blue-green boot clean |
| 🟡 | Learning | **4 of 30** observations · nothing acts yet |
| 🔴 | **Ingest budget** | **666 × INGEST_SLOW** — chain 15.4s vs 15s, **news skipped** |
| 🔴 | **Fee model** | **33% light** — $0.97 charged vs $1.45 paid |
| 🔴 | **Cancelled orders** | **26 recorded nowhere** — repricing cost invisible |
| 🔴 | Closed-market backoff | none — **~88,000 requests** over a weekend for nothing |
| 🔴 | `source_health` / `market_session` | **empty tables**, never written |

---

## 💰 MONEY

| | | |
|---|---|---|
| 🟢 | Webull realised | **+$169.03** — 12 trades |
| 🟡 | Simulator (paper, pre-venue) | −$65.08 — 1 trade, carried separately |
| 🟢 | Equity | **$1,103.95** · book flat · 0 open |
| 🔴 | vs Webull statement | **$0.48 apart** — the fee model (see above) |
| 🔴 | **Statistical significance** | **+$8.00 ± $16.6/trade = 0.51σ from zero** |

> ⚠️ **13 trades against a floor of 30.** One winning day of four.
> The record proves the plumbing works. It proves nothing about strategy.

---

## ✅ FIXED TODAY (14 commits)

| | |
|---|---|
| 🟢 | Closed trades showed **8 of 13** → now all 13 |
| 🟢 | A 5-min claim was graded against a **day-old price** after any outage |
| 🟢 | **One $241 trade counted three times** in the number that gates a strategy |
| 🟢 | P&L blended simulator with venue → now split per venue |
| 🟢 | News cluster class set by arrival order; `FILING_8K` unreachable |
| 🟢 | Header said **"15m old"** about a **6.5-hour-old** price → now `≥6.5h` |
| 🟢 | 127 restarts in the log, none datable → now dated |

---

## 🎯 NEXT — in order of value

| | action | owner |
|---|---|---|
| 1️⃣ | **News corroboration** — the only thing that unblocks trading | me |
| 2️⃣ | **Ingest budget** — free, and it is starving the news | me |
| 3️⃣ | **Fee model** — closes the last gap between the two screens | me |
| 4️⃣ | Run `compare_webull_chain.py` **in market hours** Monday | me |
| 🔑 | Confirm subscription is **OPRA options**, not equity Premium | **you** |
| 🔑 | Ask Webull: does OpenAPI honour it? does it reach sandbox? | **you** |
| 🔑 | **Production API credentials** if pursuing real-time | **you** |

---

### 🔴 The single biggest red

**Real-time options data requires a licensed OPRA entitlement on production
credentials.** Sandbox keys are rejected by both production REST (401) and the
stream (Invalid AppKey), and no endpoint exists to check an entitlement.

### 🟢 The single biggest green

**The exits work.** 31% win rate against a 23.8% break-even — a **+7 point
margin** — produced by a ratcheting stop that cuts losers at −28% while letting
winners run to +64%. That is machinery, and it repeats.
