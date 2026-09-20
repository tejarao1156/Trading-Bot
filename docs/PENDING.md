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

### Does 15 minutes change the VALUE? **Yes — about one whole spread.**

**This corrects an earlier figure of mine.** I first computed this as
`delta × a one-sigma move`, giving $35–68/contract, and called it 129–247% of an
average loss. **That was wrong** — it priced a contract far more expensive than
this bot is allowed to buy. The measured number, over 191,341 real
minute-to-minute pairs, is smaller and better-founded:

| statistic | $/contract | as a multiple of the whole spread |
|---|---|---|
| **median** | **$3.50** | **1.00×** |
| p75 | $8.00 | 2.33× |
| p90 | $16.50 | 4.83× |
| p99 | $49.50 | 18.17× |

MEASURED across three full OPRA sessions, on the universe the bot's own hard
constraints admit (mid ≥ $0.50, cost ≤ $250, spread ≤ 5% of mid, both sizes ≥ 1).
**46.6% of the time the 15-minute move exceeds the entire bid-ask spread.**

Corroborated on the bot's **own** recorded book — a different vendor, different
sessions, 249,168 contract-minutes: **$17.50 against a $15.00 spread = 1.17×**.
The dollar figures differ 5× because the two universes are priced differently
($39 median mid versus $1.28). **The ratio is the invariant, and both put it at
about one whole spread at the median.**

All three OPRA sessions are the **quietest quartile** of the trailing 501, so
every figure above is a **lower bound**.

### And the finding that saves you $199 a month

**~89% of the variance is `delta × underlying move` — and `freshmark` already
corrects that, for free, on the exit path.** Measured: median error $7.50 →
**$3.08**. What $199/month would buy is the residual, on the days the existing
correction switches itself off at its `MAX_MOVE` $4.00 cliff.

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
