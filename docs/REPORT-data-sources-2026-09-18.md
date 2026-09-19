# Data report — what is real-time, what is not, and what is broken

2026-09-18, measured against the running system. Every figure here came from the
live service, the live ledger or the vendor's own API tonight. Nothing is
recalled.

---

## 1. The one-line answer

**One of twelve data types is real-time: the TSLA stock price. Everything about
options is fifteen minutes delayed, from every source, without exception.**

That is not a misconfiguration. **OPRA licenses real-time options data.** Yahoo,
Nasdaq, Cboe and Webull's free tier are all delayed fifteen minutes by rule.

---

## 2. What is real-time

| data | source | measured freshness | when |
|---|---|---|---|
| **TSLA stock price** | **pyth** | vendor-stamp age **p50 4.87s / p90 9.99s** | 04:00–20:00 ET |
| TSLA stock price (vote 2) | stockanalysis | agrees with pyth to **−$0.010** median | 04:00–20:00 ET |

Two sources, polled one per cycle and voted on. Measured agreement tonight:
`pyth $364.18 ±$0.0325, stockanalysis $364.11 (agree to $0.07)`.

**It correctly goes dark outside trading hours.** The last live reading tonight
was **20:04:09 ET**, because after-hours ends at 20:00. Pyth keeps publishing
overnight with fresh timestamps and the bot refuses to call that live — from
`spot.py`: *"A fresh stamp is not a fresh trade."* That refusal is the feature
working.

---

## 3. What is delayed — everything about options

| source | status | delay | is the delay measured? |
|---|---|---|---|
| **nasdaq_chain** | **in use** | **900s constant** | ❌ assumed |
| cboe_delayed | enabled, critical | 807–75,564s | ❌ header stamp only |
| yahoo_chain | **disabled** | 900s | ❌ publishes no timestamp at all |
| Webull snapshot | built, disarmed | `delay_minutes: 15` | ✅ **declared + `quote_time`** |
| Webull 1-min bars | free, works | 15 min | ✅ declared |

**Across all 6,015 chain snapshots this bot has ever taken, `age_is_measured`
is 0.** Not once. `nasdaq_chain.data_age_s` is the literal constant `900.0` on
all 5,275 of its rows, whether the data is two minutes or six hours old.

**Webull is the only source that says when its prices were actually true.**

### Worse than fifteen minutes

| data | real age | why |
|---|---|---|
| **Open interest** | **T-1, a full day** | OCC publishes once daily pre-open |
| Greeks | 15 min, 69% coverage | derived from the delayed chain |
| GEX | live spot × **T-1** open interest | positions are yesterday's |
| Databento | **194 min behind** | a historical product. $1.96 of $100 used |
| marketdata.app | unusable | `feed=live` returns 402 |

### News — minutes to days

    pr_newswire     12 min      investing_com    66 min
    stocktwits      37 min      globe_newswire   92 min
    motley_fool    102 min      not_a_tesla_app 255 min
    bing_news      623 min      electrek       2120 min (35 h)

---

## 4. What Webull fixes — and what it does not

**Measured on the live account tonight**, one contract, HTTP 200 from
`api.sandbox.webull.com`:

    bid 1.40 / ask 1.42     bid_size 1 / ask_size 2
    delta 0.2627  gamma 0.037  theta -0.5023  vega 0.1079  imp_vol 0.2663
    open_interest 3270      quote_time 1789761599000     delay_minutes 15

Against the bot's own chain for the same contract, matched expiry, 18 contracts:

    |mid − bot premium|   median $0.000   max $0.005
    quote sizes present   18 of 18

**It agrees to the cent.** A credible source, not a second opinion needing
arbitration.

### What it adds, free, today

1. **`quote_time`** — a real timestamp. R9's freshness gate has fired **0 times
   in 1,512 cycles** because it has never had a true number to read.
2. **`bid_size`/`ask_size`** — no free chain publishes these.
3. **Greeks and open interest** that agree with the existing chain.
4. **1-minute option bars**, batched, up to 1,200 per request. `REQUIREMENTS.md`
   lists this (E4) as **BLOCKED**. It is not blocked — it works now, free.

### What it does NOT add — two claims corrected

Both were made earlier in this work and both were wrong:

* **"Sizes end one-lot-only trading."** **False.** `quantity = 1` is hardcoded
  at `compute/decision.py:722`, deliberately: *"Size comes from the threshold
  being cleared, not from how far above it the score sits."* Sizes make the
  *simulator's fill modelling* honest; they will not produce a two-lot until
  that line changes.
* **"Webull is fresher."** **Not on the free tier.** `delay_minutes: 15` is 900
  seconds — exactly what `nasdaq_chain` already assumes. The gain is that it is
  **measured**, not that it is newer.

### What it cannot do: replace the chain

    REST snapshot cap     20 symbols per request (HTTP 417 at 21)
    live chain            2,212 contracts
    to replace it         111 requests per cycle, 25.6s of a 60s budget

Measured: `n=20` → HTTP 200 in 231 ms; `n=25` → `HTTP 417 ILLEGAL_PARAMETER:
"symbols size must be between 1 and 20"`.

Request rate showed no limit at **7.3 req/s over 30 requests**, zero errors, no
latency drift — but a four-second burst cannot see a per-day quota, and this was
the sandbox. Not probed further: finding a daily quota means trying to trip it
on a live account.

**There IS a path that could replace the chain**: Webull's **MQTT streaming**
API has no documented symbol cap and is push-based, so genuinely real-time. It
is tested and blocked — see §5.

---

## 5. The blocker for real-time, and it is not code

    api.webull.com          HTTP 401  "Invalid credentials... ensure you are
                                       connecting to the correct environment"
    data-api.webull.com     connect timeout, no response
    quotes-api.webull.com   does not resolve
    MQTT stream             rc 104, "Invalid AppKey"

**Sandbox credentials are rejected by production REST and by the stream.** Two
things are needed and neither is a code change:

1. **Production API credentials** from Webull's developer portal — separate from
   the app account.
2. **An OPRA options entitlement** on that account. A "Premium" subscription may
   be equity Level 2 / TotalView, which this bot never reads.

**There is no way to check an entitlement from the API.**
`/app/subscriptions/list` returns **404**, verified twice including with the
SDK's own correctly-constructed request. The only test is to read
`delay_minutes` and see whether it reads 0.

**A risk worth stating before more money is spent:** the sandbox is a simulated
environment and reports `delay_minutes: 15` on everything. It may report 15
whatever is bought. Two free questions to Webull support settle it:

* Does **OpenAPI** market data honour the consumer OPRA subscription, or does
  API access carry its own entitlement?
* Does it apply to `api.sandbox.webull.com`, or production only?

**Safety constraint if production keys arrive.** Production quotes and
real-money orders share one endpoint, so the separation cannot be done by
hostname and is done in code: `WebullQuotes` builds only `DataClient`, imports
no `TradeClient`, defines no order method, holds no account id, reads separate
`WEBULL_DATA_*` credentials and refuses to borrow the trading ones. Guard tests
assert each of those and that the trading adapter still points at the sandbox.

**Production keys must go in `WEBULL_DATA_APP_KEY` — never `WEBULL_APP_KEY`**,
which feeds the order path.

---

## 6. Gaps that need fixing

Ordered by what they cost, not by effort.

### Blocking every trade

**1. News corroboration — the actual binding constraint.**

    news 15% × flow 95% × chart 105% × data 63% = 9.4%   vs a 40% bar
    with PERFECT data:                            15.0%  vs 40%  STILL BLOCKED

Even a perfect zero-delay feed leaves the best contract at **15% against a 40%
bar**. News would have to reach **64%** at today's data quality, or **40%** with
perfect data. It is at 15%, *"capped by corroboration at 0.45 — needs a second
independent outlet on one story."*

**Real-time data does not unblock trading. This does.** 19 feeds that mostly
repeat one another rarely produce two independent outlets on one story.

**2. Ingest over budget, and it starves the news.**

    INGEST_SLOW  666 times   "the chain took 15.4s against a 15s ingest budget,
                              so news was not polled this cycle"

The chain fetch is over budget, and when it blows the budget **news is skipped**
— starving the very factor blocking every trade. Adding a fourth data source
makes this worse.

### Money and correctness

**3. Fee model 33% light.** $0.97 charged against $1.45 actually paid. It is the
only remaining difference between the dashboard and the Webull statement
($169.03 vs $168.55).

**4. 26 cancelled orders recorded nowhere.** More than half of all orders placed
were cancelled and the book holds none of them. The repricing loop spends six to
seven orders and six to seven minutes getting filled, and on the sell side walks
the price down — 0.54 to 0.42 in one measured sequence. That cost is currently
unmeasurable and is plausibly larger than the fee gap.

**5. Three inflated lessons on disk.** The concurrent-lot fix corrects future
settlement, not history. At n=4 against a floor of 30 nothing acts on them.

### Operational

**6. No closed-market backoff.** The loop runs the same 60s cycle against 19
hosts whether the market is open or shut — about **88,000 requests over a
weekend** for a session that cannot happen. This repo has already been bitten by
robots.txt and crawl-delay.

**7. `source_health` and `market_session` are empty tables.** Declared in the
schema, never written.

**8. The gap/backfill feature.** An adversarial sweep produced **28 findings, 14
blockers and 30 proven impossibilities**. Unbuilt. The blocker already live was
fixed (§7); the rest are constraints on a feature not yet started.

---

## 7. Fixed tonight

| | |
|---|---|
| `bf245fc` | closed trades showed **8 of 13**; up to 3 more invisible mid-session |
| `306e474` | closed list truncated at 20 |
| `5fb1b5e` | news cluster class set by whichever item seeded it; `FILING_8K` unreachable |
| `6f58176` | a 5-minute claim was graded against a **day-old price** after any outage |
| `ec09e13` | 127 restarts in the log, none datable — the stamp had no date |
| `50be48d` | realised P&L blended simulator with venue; now per-venue |
| `084cd6c` | pinned the invariant that made the news fix safe |
| `e1e034d` | **one $241 trade counted three times** in the number that gates a strategy |
| `ae8c7db` | Webull quote reader — cannot place an order, wired to nothing |
| `83cbbbd` | comparison harness; caught two of its own errors |
| `b4e5f63` | no entitlement endpoint exists; 1-minute bars already free |
| `12d8215` | corrected two claims I had made for the integration |
| `4dd30cb` | **header said "15m old" about a 6.5-hour-old price** |

Every one: full suite green, ruff clean, service restarted and verified.

---

## 8. Next

**Yours:**

1. Confirm whether the subscription is **OPRA options** or equity Premium.
2. Ask Webull support the two questions in §5 — free, and they decide whether to
   spend more.
3. If pursuing real-time: get **production API credentials** from the developer
   portal.

**Mine, in order of value:**

1. **News corroboration** (§6.1) — the only thing that unblocks trading.
2. **Ingest budget** (§6.2) — free, and it is starving the news.
3. **Fee model** (§6.3) — closes the last gap between the two screens.
4. Run `scripts/compare_webull_chain.py` **in market hours** Monday: settles the
   entitlement question and measures Webull against the chain in one pass.
5. MQTT streaming adapter — only once production credentials work.

---

## 9. What this report is not

It does not claim the bot makes money. Thirteen closed trades, **+$8.00 ± $16.6
per trade — 0.51 standard errors from zero**, against a floor of 30 where a
statistic becomes a finding. One winning day of four.

The exits are the part that has earned anything: winners +$87.42, losers cut at
−$27.30 by a ratcheting stop, break-even 23.8% against a 30.8% win rate. That is
machinery, and it repeats. The signals are at chance across five independent
tests.

**Real-time data buys honest fills and honest measurement. It does not buy an
edge, and nothing in this report should be read as saying it will.**
