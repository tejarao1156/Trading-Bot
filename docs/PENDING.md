# PENDING — what is left, after tonight's merges

Updated 2026-09-19. Everything here is either **measured** against the running
system or labelled otherwise. Nothing below is an estimate presented as a fact.

---

## 🔴 1. The one that decides whether this makes money

**The bot still will not trade, and the reason is news.**

Measured live from `/api/blockers`:

    news 0.131  ×  flow 0.95  ×  chart 1.05  ×  data 0.641  =  0.084
    the bar is 0.40

| scenario | score | verdict |
|---|---|---|
| today | 0.084 | no trade |
| **perfect data** — real-time, 100% greeks, measured age | 0.136 | **no trade** |
| **perfect data + the best news in 554 clusters** | 0.333 | **still no trade** |

The bot names its own binding factor: **news**, capped by `corroboration = 0.3`,
whose stated fix is *"needs a second independent outlet on one story."* Only
tier-one sources (`sec_edgar`, `fred`, `nhtsa`, `nasdaq_halts`) reach
corroboration 1.0 from a single origin.

**Nothing merged tonight touches this.** Everything tonight makes the bot
*honest*; this is the only item that makes it *trade*.

**Next build, and the only one that changes the outcome:** more tier-one-grade
sources. Measured already: adding general outlets does **not** work —
`pr_newswire` returned 157 items and **zero** Tesla-relevant, `globe_newswire`
53 and zero. Candidates worth measuring: California DMV autonomous-vehicle
reports, the Federal Register, CPSC recalls, Tesla's own IR feed, court filings.

---

## 🔴 2. Cannot be fixed — by us or by anyone

| what | why |
|---|---|
| **Option quotes 15 min delayed** | **OPRA licenses real-time.** Every free feed is delayed *by rule*, not by choice |
| **Open interest is T-1** | the OCC computes it from **overnight clearing**. There is no real-time open interest to buy, at any price, from anyone |
| **GEX measures yesterday's positions** | follows directly from the above. The maths is live; the positions are a day old |

Both confirmed twice, from independent directions: Databento's `statistics`
schema priced **free** at **$0.000000 across the entire regular-hours session**
(it is a pre-open artefact), and Barchart updates open interest **once daily at
about 09:50 ET** with its option quotes delayed **25–30 minutes** — staler than
ours.

### Does the staleness actually cost anything?

**Open interest, measured on our own recorded book** — day-over-day change per
contract:

| | median | p75 | p90 |
|---|---|---|---|
| 09-16 → 09-17 | **8.3%** | 32.5% | 122% |
| 09-17 → 09-18 | **14.3%** | 61.5% | 188% |
| 09-18 → 09-19 | 0.0% | 0.0% | 0.0% |

The last row is **Saturday** — open interest did not move at all, which is
exactly what T-1 data should look like on a non-trading day, and is a check on
the method.

### Does 15 minutes change the VALUE? **Yes — and by more than a whole trade.**

Computed from the live spot and the repo's measured 44.5% at-the-money implied
volatility. **A one-sigma TSLA move over 15 minutes is $2.00** — which
independently reproduces the $2.05 in `compute/repricer.py`'s docstring, so the
repo's own figure checks out.

An option's price error is `delta × that move × 100`:

| delta | error on a 1σ move (≈32% of the time) | error on a **median** move |
|---|---|---|
| 0.10 | $20.03 | $13.51 |
| **0.26** — a typical buy | **$52.09** | **$35.13** |
| 0.50 — at the money | $100.17 | $67.56 |
| 0.65 | $130.22 | $87.83 |

Against the measured bid-ask cost of **$15–46 per round trip** (~$30 typical):

* a typical 0.26-delta contract: median error **1.2× the spread**, 1σ error **1.7×**
* at the money: median error **2.2× the spread**, 1σ error **3.3×**

**And here is the number that settles it.** Measured across our 13 real round
trips, the average **loss** is **−$27.30** and the average **win** is **+$87.42**.

* a median 15-minute error on a 0.26-delta contract is **$35 — 129% of an
  average losing trade**
* at the money it is **$68 — 247%**

**So the staleness error is larger than the entire average loss.** Every exit
fires on that mark: the ratcheting stop and the profit target both trigger off
it, and live exits fired at 22, 25, 33, 39 and 67 minutes. A 15-minute-stale
price inside a 22-minute hold is most of the trade.

### But note which staleness this is

This is about **QUOTES**, not open interest. They are different numbers doing
different jobs:

| | how stale | what it feeds | does it change value? |
|---|---|---|---|
| **Quotes (bid/ask)** | **15 min** | the mark → **every exit**, and the entry limit | **YES — $35–68/contract, more than an average loss** |
| **Open interest** | **a day** | GEX → the `flow` factor, and R3's floor of 200 | **No, not directly** — it never touches the price paid or the exit taken |

Open interest being a day old is a **ranking and sizing** question, not a
pricing one. It cannot cost you money on a fill. The 15-minute quote delay can,
and does.

*A full measurement of whether a day-old open interest moves **GEX** (which is OI-weighted, so
per-contract drift is not the answer) and whether a 15-minute-old quote changes
any **decision** is in `docs/ANSWER-does-staleness-matter.md`.*

---

## 🔴 3. Only money fixes — and it still would not make it trade

**Real-time OPRA from Databento: $199.00/month**, licence fees included at the
personal non-professional tier. Usage-based live was discontinued 2025-06-03.

Three things block it even if paid:

* the account has **no live licence** — the gateway accepts the key, then
  answers *"A live data license is required to access OPRA.PILLAR"*
* the repo has **no live client, no CRAM handshake, no DBN decoder**, and the
  SDK is not installed
* `chain_poll_seconds` is 120, so a feed swap moves staleness error from
  ~293% of the spread to ~107% — **not to zero**

---

## 🔴 4. Only you can fix

| | what | measured state |
|---|---|---|
| 🔴 | **Webull data credentials** | **HTTP 401** on *both* `api.webull.com` and `api.sandbox.webull.com`. This is the binding blocker on measured staleness |
| 🔴 | `.env` line 43 | endpoint is `api.webull.com␣␣␣␣␣␣# only if y`. The loader strips quotes and whitespace but **not inline comments**, so that whole string is the hostname |
| 🔴 | **Credential rotation** | Supabase, OpenRouter, Cloudflare, **plus the Webull app key logged this session**. Still outstanding |
| 🔴 | Production key / MQTT | `rc 104 Invalid AppKey` |
| 🔴 | Two free questions to Webull | does **OpenAPI** honour the consumer OPRA subscription, and does it reach **sandbox**? **Ask these first** — they cost nothing and decide whether anything paid is worth buying |
| 🟡 | **T14** — the spend guard | set to **$100** against **$125** of free credit. Stopping $25 short. One config value, your call |

---

## 🔴 5. Only time fixes

| | what | measured state |
|---|---|---|
| 🔴 | **Readiness gate: NOT READY** | 13 round trips against a floor of **30**; 4 trading days against **15**. After the T1 correction it gains a **third failure it currently believes it passes** — Wilson lower bound 12.68% against a 25.30% break-even |
| 🔴 | **Exit edge unproven** | even after T5. n=11 is below the sample floor of 30, so by this repo's own rule it must report **INSUFFICIENT**, never a finding |

The honest route to both is the same: **about 30 round trips over 15 trading
days.**

---

## 🔴 6. Small, real, unassigned

| | what | measured |
|---|---|---|
| 🔴 | `globe_newswire` **dead** | 11.7 h against 1 h expected |
| 🔴 | `marketwatch` **dead** | 4.0 h against 24 min expected |
| 🟡 | `realtime_spot` is `null` | *"no source answered inside its freshness window"* — normal with the market shut, **must be re-checked at Monday's open** |
| 🟡 | 97 worktrees, 1.9 GB | housekeeping, cleared after the merges |

Both dead sources are **news** feeds, which matters more than usual given news
is the binding constraint.

---

## ⏱️ What is real time, and what is not

Measured 2026-09-19, Saturday, market closed since Friday 16:00.

| what | latency | real time? |
|---|---|---|
| **TSLA stock price** | ~**4.9s** (pyth) | ✅ **the only one** |
| Option bid/ask | **15 min**, assumed not measured | ❌ |
| The book priced from now | **27 h** — Friday's close | ❌ |
| Open interest | **T-1** | ❌ |
| GEX | maths live, positions T-1 | ⚠️ half |
| Greeks | only as fresh as the quotes | ❌ |
| News | 136s at best; two feeds dead | ⚠️ |

---

## ✅ What will NOT be pending, because it shipped tonight

The gate reading P&L **6.8× too high**; the calibrator and lesson pool reading
the same inflated field; three provenance tiers summed into one headline; a
**fabricated $0.00 vega** on every trade attribution; greek coverage scored over
contracts the bot cannot buy; an unknown gamma rendered as `$0`; `oi_asof` that
did not survive a restart; a snapshot writer with **zero callers**; a missing
`bs_vega`; an unresolvable endpoint; a duplicated reservation margin; and an
exit replay that can finally drive the **real** exit ladder over the bot's own
recorded book.
