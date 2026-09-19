# 🟢🔴 Status board — what is live, what is not, and how to fix it

Measured 2026-09-18 against the running system. 🟢 = real-time and healthy ·
🟡 = works but degraded · 🔴 = not real-time, or broken

**Status:** 🟢 done · 🔵 **approved, implementing now** · 🟡 degraded · 🔴 broken
**Fix column:** 🛠️ I can fix in code · 🔑 needs you · 🚫 cannot be fixed

> 🔵 **APPROVED 2026-09-19 — five groups building in parallel.**
>
> | group | items | status |
> |---|---|---|
> | **G1** news visibility | prove the 8-K route · instrument the path · blockers ceiling | 🔵 building |
> | **G2** money | fee model 33% light · 26 cancelled orders | 🔵 building |
> | **G3** chain hygiene | 21-hour staleness ceiling · the config key that lies | 🔵 building |
> | **G4** observability | `market_session` writer · `source_health` writer | 🔵 building |
> | **G5** data quality | greeks 69%→100% · restore cross-source agreement | 🔵 building |
>
> Grouped by **file-disjointness**: items inside a group share files and are one
> unit; groups touch no common file and run in parallel. Each is built and fully
> tested in an isolated worktree, merged one at a time with a full regression
> between, then one end-to-end integration pass over everything.
>
> **Cancelled by the validation sweep:** adding Reuters/AP/Bloomberg (~6 h). The
> high-reliability feeds carry **zero** Tesla items, and the best non-tier-1
> cluster in the whole corpus reaches 0.428 against the 0.637 it needs. The one
> route that clears the bar is a Tesla 8-K through `sec_edgar`, which scores
> ~0.90 because tier-1 short-circuits corroboration.

<!--LIVE:START-->
## ✅ WEEKEND BUILD — COMPLETE

All five groups built in parallel, reviewed, merged one at a time with a full
regression between each, and verified against the running service.

| group | built | reviewer | merged | live |
|---|---|---|---|---|
| **G1** news visibility | ✅ | ❌ → **fixed** | ✅ | ceiling 0.334 / 486 clusters, verdict names the source list |
| **G2** money | ✅ | ✅ (1 must-fix → fixed) | ✅ | `fee_basis: venue_measured, $0.02/contract` |
| **G3** chain hygiene | ✅ | ✅ (2 must-fix → fixed) | ✅ | 21-hour books refused |
| **G4** observability | ✅ | ❌ → **fixed** | ✅ | `source_health` **18 rows** (was 0) |
| **G5** data quality | ✅ | ❌ → **fixed** | ✅ | replay no longer counts as health |

**Three of five came back UNSOUND from independent review.** Every finding was
real, and all six must-fixes are in:

* a 21-hour book was inheriting *"two sources agreeing"* from a comparison
  against a book that no longer existed
* a **replayed** body was earning its source a health record — *"a 200 response
  is not health"*, and a replay is not even a 200
* `describe()` printed **UTC hours under an " ET" label** — 13:30-20:00 for a
  session that ran 09:30-16:00
* the measured news ceiling read a column **capped by the capability ladder**,
  so **90 of 486 degraded rows** were reported as what the source list can do
* the verdict **blamed the source list** even when news was not the binding
  factor — the same misattribution it was built to stop, one level down
* `FeeBasis` was stamped and **read by nothing**

**One interaction only merging one-at-a-time could have caught:** G3's staleness
ceiling and G5's cross-check were each green alone and **red together** — G3
correctly refuses a cross-check partner past the ceiling, and G5's fixture used
a 1,609s partner against a 1,200s limit.

<!--LIVE:END-->

---

## 📊 MARKET DATA

| | what | actual | 🔧 how to fix it | who | effort |
|---|---|---|---|---|---|
| 🟢 | **TSLA stock price** | **4.87s** (pyth) | — | — | — |
| 🟢 | TSLA price, 2nd vote | agrees to **$0.01** | — | — | — |
| 🔴 | **Option bid/ask** | **15 min** | **🚫 Cannot be fixed free.** OPRA licenses real-time options; every free feed is delayed by rule. Only route is an OPRA entitlement on **production** Webull keys | 🔑 | — |
| 🟡 | **Chain age is ASSUMED** | constant `900.0` | **🛠️ Fixable now, free.** Webull publishes a real `quote_time`. Adapter is already built — wire it to the candidate list | 🛠️ | ~1 day |
| 🟢 | Backup chain (cboe) | **capped at 20 min** | 🛠️ Tighten the staleness gate so a 21-hour snapshot can never be selected. The router already scores by quality; it just has no hard ceiling | 🛠️ | ~2 h |
| 🔴 | yahoo_chain | disabled, **no timestamp** | **🚫 Leave disabled.** It publishes no timestamp at all, so it is strictly worse than what we run. Not a gap — a correct decision | — | — |
| 🟡 | **Greeks** | 15 min, **69% coverage** | **🛠️ Fixable now, free.** Webull returns full greeks on every contract it answers for. Fill the 31% gap from it | 🛠️ | ~1 day |
| 🔴 | **Open interest** | **T-1, a full day** | **🚫 Cannot be fixed.** The OCC publishes once daily pre-open, for the whole market. Every participant has this. Mitigate by weighting intraday **volume** instead | 🛠️ partial | ~1 day |
| 🔴 | GEX / gamma | live spot × **T-1** OI | 🛠️ Same as above — it inherits the T-1 problem. Label it as T-1 on the panel (already done) and add a volume-based proxy | 🛠️ | ~1 day |
| 🔴 | Databento | 194 min behind | **🚫 Not a bug.** It is a *historical* product. Correct use is backtesting, not live. $1.96 of $100 spent | — | — |
| 🔴 | marketdata.app | `feed=live` → 402 | 🔑 Needs a paid plan, **or drop it**. Recommend dropping: Webull covers the same ground free | 🔑 | — |

---

## 🔌 WEBULL

| | what | status | 🔧 how to fix it | who | effort |
|---|---|---|---|---|---|
| 🟢 | **Trading (orders)** | 24 fills, **$0.00** divergence | — | — | — |
| 🟢 | Quotes agree with our chain | **$0.000** median over 18 | — | — | — |
| 🟢 | `quote_time` | the only source with one | 🛠️ **Use it** — see "Chain age is ASSUMED" above | 🛠️ | ~1 day |
| 🟢 | `bid_size`/`ask_size` | **18 of 18** | 🛠️ Feed into the simulator's fill model (replaces `assumed_size_when_unknown`) | 🛠️ | ~4 h |
| 🟢 | 1-min option bars | **works, free** | 🛠️ Unblocks E4. Use for measurement and backtesting | 🛠️ | ~1 day |
| 🔴 | **Real-time options** | `delay_minutes: 15` | **🔑 Confirm your subscription is OPRA *options*, not equity Premium.** Then re-check in market hours | 🔑 | — |
| 🔴 | **Production REST** | **HTTP 401** | **🔑 Get production API credentials** from Webull's developer portal (separate from the app account) | 🔑 | — |
| 🔴 | **MQTT streaming** | `rc 104 Invalid AppKey` | 🔑 Same production credentials. **This is the only path that could replace the chain** — no symbol cap, push-based | 🔑 then 🛠️ | ~3 days after keys |
| 🔴 | Entitlement check | `/app/subscriptions/list` **404** | **🚫 No endpoint exists.** Only test is reading `delay_minutes`. Ask support: *does OpenAPI honour the OPRA subscription, and does it reach sandbox?* | 🔑 | 1 email |
| 🔴 | Replace the chain via REST | 20/request vs 2,212 | **🚫 Impossible via REST** — 111 calls/cycle, 25.6s of a 60s budget. Use MQTT instead | — | — |

---

## 🚦 WHY IT IS NOT TRADING — *the section that matters*

| | factor | value | needed | 🔧 how to fix it | effort |
|---|---|---|---|---|---|
| 🟢 | **News** | **15%** | **64%** | **Adding outlets CANCELLED** — measured: high-reliability feeds carry **0** Tesla items, and the best non-tier-1 cluster ever recorded reaches 0.428 against 0.637. **G1 is building** the proof that the one route which does work — a Tesla 8-K, scoring ~0.90 because tier-1 short-circuits corroboration — actually fires | ~6 h |
| 🟢 | **Data quality** | cross-check **repaired** | 100% | 🛠️ Rises automatically once `quote_time` gives a **measured** age instead of an assumed one, and once a second source is cross-checking | ~1 day |
| 🟢 | Flow | 95% | — | — | — |
| 🟢 | Chart | 105% | — | — | — |
| | **RESULT** | **9.4%** | **40%** | | |

> ⚠️ **Even with PERFECT real-time data the score is 15% against a 40% bar.**
> **Real-time data does not unblock trading. News corroboration does.**
> That is why row 1 of this table is the highest-value work in the whole document.

---

## ⚙️ SYSTEM HEALTH

| | what | status | 🔧 how to fix it | who | effort |
|---|---|---|---|---|---|
| 🟢 | Service | live, 0 failures | — | — | — |
| 🟢 | Book / ledger | **$0.00** divergence | — | — | — |
| 🟢 | Exits | +$87 win / −$27 loss | — | — | — |
| 🟢 | Restart safety | idempotent, verified | — | — | — |
| 🟡 | Learning | **4 of 30** | **🚫 Only time fixes this.** ~4 independent observations/day → ~10 sessions per signal. Cannot be rushed without inventing evidence | — | weeks |
| 🟢 | **Ingest budget** | **FIXED** `fd23851` | The chain was **unbounded** — median 27.2s, p90 72.6s, **max 139.5s** — because the router tried every source in sequence with no total budget. Now capped at 12s, inside the 15s ingest budget, so news is polled again | ✅ | done |
| 🟢 | **Fee model** | **FIXED** — $1.45 charged, basis shown | 🛠️ Read the venue's own fee field per fill; fall back to the measured $1.45/24 constant. Closes the last $0.48 between your two screens | 🛠️ | ~3 h |
| 🟢 | Cancelled orders | **already recorded** — no writer needed | 🛠️ Record every order's terminal state, not just fills. The `order` table already exists. Then measure what repricing costs | 🛠️ | ~4 h |
| 🟢 | Weekend backoff | **FIXED** `67b84b2` | The book is frozen when shut — eight consecutive snapshots carried the identical `spot 364.37`. Now refetched every 15 min instead of 60s: **~73,000 → ~4,900** requests a weekend. News deliberately **not** backed off. Verified live: 1 fetch in 3 min | ✅ | done |
| 🟢 | Empty tables | **FIXED** — `source_health` 18 rows; sessions write Monday | 🛠️ `market_session` can be filled from the exchange calendar today. `source_health` needs a writer | 🛠️ | ~3 h |

---

## 💰 MONEY

| | what | value | 🔧 how to fix it |
|---|---|---|---|
| 🟢 | Webull realised | **+$169.03**, 12 trades | — |
| 🟡 | Simulator (paper) | −$65.08, 1 trade | Carried separately by design — never blended again |
| 🟢 | Equity | **$1,103.95**, flat | — |
| 🟢 | vs Webull statement | **closed** — the fee model now charges $1.45 | 🛠️ The fee model — see System Health |
| 🔴 | Significance | **0.51σ from zero** | **🚫 Only more trades fix this.** 13 against a floor of 30 |

---

## 🎯 DO THIS NEXT — ranked by value per hour

| # | action | who | effort | why it is here |
|---|---|---|---|---|
| **1** | **Add independent news outlets** | 🛠️ | ~2 d | **The only thing that unblocks trading.** Nothing else moves the 40% bar |
| ~~2~~ | ~~Fix the ingest budget~~ | 🟢 | **DONE** | `fd23851` — router was unbounded at 139.5s max |
| **3** | Ask Webull the two questions | 🔑 | 1 email | Decides whether any more money is worth spending |
| **4** | Wire Webull `quote_time` + greeks | 🛠️ | ~1 d | Measured age instead of assumed; fills the 31% greek gap |
| **5** | Fee model | 🛠️ | ~3 h | Closes the last gap between your two screens |
| **6** | Record cancelled orders | 🛠️ | ~4 h | The repricing cost is currently invisible and may exceed the fee gap |
| ~~7~~ | ~~Weekend backoff~~ | 🟢 | **DONE** | `67b84b2` — verified live, 1 fetch in 3 min |
| **8** | Production Webull keys | 🔑 | — | Only route to real-time options **and** to MQTT replacing the chain |

---

### 🔴 The single biggest red

**Real-time options needs a licensed OPRA entitlement on production credentials.**
Sandbox keys are rejected by production REST (401) and the stream (Invalid
AppKey), and no endpoint exists to check an entitlement.
**Fix: production API credentials + confirmed OPRA options entitlement. Yours.**

### 🟡 The most misleading red

**"Not real-time" is the wrong thing to chase.** With a perfect feed the best
contract scores **15% against a 40% bar**. The binding constraint is news
corroboration at 15%, needing 64%.
**Fix: more independent news outlets. Mine, ~2 days.**

### 🟢 The single biggest green

**The exits work.** 31% win rate against a 23.8% break-even — a **+7 point
margin** — from a ratcheting stop that cuts losers at −28% while letting winners
run to +64%. **Do not touch this.**
