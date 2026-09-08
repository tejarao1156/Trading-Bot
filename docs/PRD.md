# Trading-Bot — Product Requirements Document

**Version 1.0 — 2026-09-03**
A zero-cost, self-learning, fault-tolerant agentic paper-trading system for TSLA equity options.

Companion documents: [`tradingagents-reference.md`](tradingagents-reference.md) (patterns we
reuse), [`strategy-arena-guide.md`](strategy-arena-guide.md) (the evaluation method),
[`edge-cases.md`](edge-cases.md) (the failure catalogue).

---

# 0. What I need from you

Nothing here blocks phases 0 through 5. Each item unlocks the phase named. The system is designed
so that a **missing credential degrades a capability, it never stops the bot** (section 4).

| # | Item | Where to get it | Unlocks | Without it |
|---|---|---|---|---|
| 1 | Alpaca paper API key + secret | alpaca.markets, free paper-only signup with an email | Phase 1 | No 5-year bars, no option snapshots, no paper execution. Cboe + yfinance still feed the bot |
| 2 | Supabase project URL + service key + connection string | supabase.com, free tier | Phase 1 | Runs entirely on local SQLite and Parquet. Dashboard still works, single-machine only |
| 3 | OpenRouter API key | openrouter.ai | Phase 6 | Agents cannot run. Deterministic signal path still trades |
| 4 | FRED API key (free) | fred.stlouisfed.org/docs/api/api_key.html | Phase 1, optional | No macro regime context |
| 5 | Reddit OAuth app (free, non-commercial) | reddit.com/prefs/apps | Phase 1, optional | No Reddit sentiment. Confidence scores lose one corroborating source |
| 6 | Confirmation of paper account settings ($2,000, margin) | Alpaca dashboard | Phase 9 | Cannot mirror the venue faithfully |
| 7 | Whether this Mac stays awake 09:30-16:00 ET | your call | Phase 8 | Sessions truncate; the bot detects and reports it either way |

**Recommended but optional:** a one-time $10 OpenRouter credit purchase. It raises the free-model
cap from 50 to 1,000 requests a day and is never spent, because every `:free` call still costs
nothing. Measured news volume is 25-40 items a day, so 50 is workable; 1,000 removes the ceiling
entirely. Your call, and the system runs either way.

---

# 1. Vision, objective, and what is not promised

## 1.1 What this is

A paper-trading system for TSLA options that is a faithful replica of a real trading bot: the same
decision logic, the same rules, the same data, with execution simulated rather than sent to a
market. It reads news, options flow and gamma exposure, forms a view, sizes a position within hard
risk limits, records everything, and learns from what actually happened.

## 1.2 The objective, stated honestly

The goal is **to make money**. The measurable objective is **maximum expectancy per unit of risk,
under hard caps, measured out of sample**.

Those are not the same sentence, and the difference matters. Profit over weeks on $2,000 is
statistically indistinguishable from noise in either direction. So the system is built to measure
its own edge honestly and to stop rather than flatter itself.

## 1.3 What is not promised

**Profit is not guaranteed and cannot be.** No amount of engineering makes a retail options bot on
free delayed data reliably profitable. Three specific limits are irreducible:

1. **Speed.** Free option quotes are 15 minutes delayed and free equity data is one exchange
   representing about 2.5% of volume. Professional participants react in microseconds. Any edge
   here comes from interpretation, not latency.
2. **Sample size.** At one to two trades a day, a year produces roughly 300 trades. Separating a
   55% win rate from 50% needs more than that. Most conclusions will remain provisional.
3. **The literature is against short-horizon technical rules.** Intraday moving-average and
   relative-strength rule grids do not survive data-snooping correction once costs are included.
   We use them as filters, not as entries, and we measure rather than assume.

The system will say so out loud rather than producing a confident-looking number.

## 1.4 Design principles

1. **Models generate hypotheses, code computes results.** No number a language model emits is ever
   treated as a measurement. Taken from the Arena guide, section 12.
2. **No single point of failure.** Every component has a defined degraded mode. Nothing stops the
   whole system. Section 4 is the full ladder.
3. **A parse failure is never a trade.** Unresolvable output produces a REVIEW sentinel, not a
   neutral default. Taken from TradingAgents.
4. **Missing data is never invented data.** An absent value produces an explicit sentinel that
   instructs the model not to estimate.
5. **Cost gates everything.** A trade whose friction exceeds a tenth of its target is rejected
   before any other consideration.
6. **Refuse to conclude below the sample floor.** Any statistic with fewer than 30 observations is
   reported as insufficient, never as a finding.

---

# 2. Scope

## 2.1 In scope

- **Instrument:** TSLA equity options only. Long calls, long puts, and debit spreads. Defined risk
  in every case.
- **Horizons:** intraday (minutes to hours) and swing (days to weeks). Horizon is a first-class
  attribute that changes contract selection, sizing and exit rules.
- **Capital ladder:** $2,000 virtual simulator, then $2,000 Alpaca paper, then your real paper
  account.
- **Signals:** news confidence, options flow, gamma exposure, technical regime filters, and a
  five-year historical event study.
- **Learning:** reflection per closed trade, strategy population with promotion gates, source
  reliability weights, parameter evolution.
- **Interface:** a real-time command-center dashboard.

## 2.2 Out of scope

- Naked short options, credit spreads, undefined risk of any kind.
- Real money. Every phase in this document is simulated or paper.
- Equities, futures, crypto. TSLA options only until the method is proven.
- Any paid data feed, paid model, or paid hosting.
- Sub-second execution. The design assumes a decision cadence of minutes.

---

# 3. Architecture

## 3.1 Components

```
                    ┌─────────────────────────────────────────────┐
                    │           SCHEDULER (calendar-gated)        │
                    └───────────────────┬─────────────────────────┘
                                        │
        ┌───────────────────────────────┼───────────────────────────────┐
        │                               │                               │
┌───────▼────────┐           ┌──────────▼─────────┐          ┌──────────▼────────┐
│  INGEST LAYER  │           │   COMPUTE LAYER    │          │   DECISION LAYER  │
│                │           │                    │          │                   │
│ news pollers   │──────────▶│ confidence scorer  │─────────▶│ signal assembler  │
│ chain snapshot │──────────▶│ GEX + flow tables  │─────────▶│ strategy matcher  │
│ bar poller     │──────────▶│ indicators, regime │─────────▶│ agent panel (LLM) │
│ X / social     │──────────▶│ repricer (BS)      │          │ REVIEW sentinel   │
└───────┬────────┘           └──────────┬─────────┘          └──────────┬────────┘
        │                               │                               │
        │                               │                    ┌──────────▼────────┐
        │                               │                    │   RISK MANAGER    │
        │                               │                    │  (hard gates)     │
        │                               │                    └──────────┬────────┘
        │                               │                               │
        │                               │                    ┌──────────▼────────┐
        │                               │                    │  BROKER INTERFACE │
        │                               │                    │ sim │ alpaca paper│
        │                               │                    └──────────┬────────┘
        │                               │                               │
┌───────▼───────────────────────────────▼───────────────────────────────▼────────┐
│  STORAGE   local SQLite + Parquet (always)  ->  Supabase Postgres (when up)     │
└───────┬────────────────────────────────────────────────────────────────────────┘
        │
┌───────▼────────┐        ┌──────────────────┐        ┌────────────────────────┐
│ LEARNING LOOP  │        │  STRATEGY ARENA  │        │ DASHBOARD (Next.js)    │
│ reflection     │◀──────▶│ backtest/rank    │        │ read-only on storage   │
└────────────────┘        └──────────────────┘        └────────────────────────┘
```

## 3.2 One decision cycle

1. **Tick** (every 60s during session). Scheduler checks the market calendar. Outside 09:30-16:00
   ET, or on a holiday, or after a 13:00 early close, the trading path does not run.
2. **Ingest.** Pollers refresh on their own cadences and write to the local store. Each records
   `ts_source`, `ts_ingest` and a health status. A dead source marks itself unhealthy and the
   cycle continues without it.
3. **Compute.** Confidence scores for new news clusters; gamma exposure and flow tables from the
   newest chain snapshot; indicators from the newest bars; the repricer refreshes theoretical
   option values from the real-time underlying.
4. **Assemble.** A signal bundle is built with an explicit **data-quality vector**: which sources
   are live, how stale each is, and the resulting confidence ceiling.
5. **Decide.** If the bundle clears the trigger threshold, the agent panel runs. If models are
   unavailable or out of quota, the deterministic rule path decides instead, at a lower confidence
   ceiling. Either way a typed decision object or a REVIEW sentinel comes out.
6. **Gate.** The risk manager applies every hard rule in section 11. A rejection is logged with a
   reason code and the cycle ends cleanly.
7. **Execute.** The broker interface places a limit order. Fills reconcile against the order
   ledger.
8. **Record.** Every input, score, decision, rejection, order and fill is written locally first,
   then mirrored to Postgres when it is reachable.
9. **Learn.** On position close, a reflection is queued. It resolves once the outcome window has
   fully elapsed, never before.

---

# 4. No single point of failure

This section is a requirement, not a nicety. Every component below has a defined degraded mode.
**No single failure stops the system.** The bot always knows which capability level it is running
at, and the dashboard always shows it.

## 4.1 Capability levels

The system declares one of five levels each cycle. Level is computed from the data-quality vector,
never asserted by hand.

| Level | Name | Condition | Behaviour |
|---|---|---|---|
| L4 | Full | All critical sources live and fresh | Normal trading, full position sizes |
| L3 | Reduced | One non-critical source down, or model quota exhausted | Trade, but confidence ceiling drops and size is halved |
| L2 | Defensive | Chain data stale beyond tolerance, or underlying feed degraded | No new positions. Manage and exit existing ones only |
| L1 | Frozen | No reliable price for an open position | No orders at all. Alert, keep recording, keep the dashboard live |
| L0 | Halted | Market closed, or a kill switch fired | Ingest and learning continue; trading path idle |

Downgrades are immediate. Upgrades require the condition to clear for two consecutive cycles, so a
flapping feed cannot oscillate the system into trading.

## 4.2 Failure map

| Component fails | Detection | Degraded behaviour | Never happens |
|---|---|---|---|
| One news feed 403s or changes layout | Health check: no new item in 5x its median gap, or error rate over 20% in an hour | Feed auto-demoted. Confidence recomputed from remaining sources, with the corroboration term reduced. Others continue | The bot stops, or silently treats a dead feed as "no news" |
| All news feeds down | Zero healthy news sources | L3. Flow and gamma signals still trade. News-triggered strategies suspend | Trading on stale news |
| Cboe chain blocked or removed | HTTP error, or `timestamp` not advancing for N polls | Fail over to Alpaca option snapshots. If both fail, L2 | Gamma and flow computed from stale data without saying so |
| Alpaca data API down | Error rate, or 401/403 | Cboe covers the chain; yfinance covers bars. Underlying repricing uses the last good spot with a widening staleness penalty | Repricing silently using an old spot |
| Underlying price feed down | No tick in 120s during session | L2 immediately, L1 if a position is open and unpriceable | Sizing or exiting on an unknown price |
| OpenRouter quota exhausted | 429 body contains `free-models-per-day` | Rotate to the next free model. If all exhausted, fall back to `deepseek-v4-flash` within the spend ceiling. If that is refused, deterministic rule path at L3 | The decision loop blocking on a model |
| All models unavailable | Every provider erroring | Deterministic path only. Strategies that require model classification are suspended, the rest trade | The bot stopping because an LLM is down |
| Model returns invalid JSON | Schema validation fails | Retry once on a different model, then fall back to the rule-based scorer | A malformed response becoming a trade |
| Supabase down or project paused | Connection refused, or DNS failure | Everything writes to local SQLite and Parquet, which is the primary store anyway. A sync worker backfills when it returns | Data loss, or the bot pausing on a database |
| Supabase storage cap reached | Nightly size check crosses 400 MB | Retention job drops the oldest partitions early after archiving them locally. Alert raised | Writes failing silently |
| Broker API down | Error, or timeout on order submission | Order marked `submission_unknown`, never resubmitted blindly. Reconciliation queries order state on reconnect before any new action | A duplicate order from a retry |
| Broker rejects an order | Rejection response | Logged with reason. If the rejection reveals a rule the simulator did not model, it becomes a new hard gate and a test | The simulator and the venue silently diverging |
| Process crashes mid-order | Startup finds an unreconciled order | Reconciliation runs before the trading path is enabled | Trading with an unknown position |
| Mac sleeps mid-session | Wall-clock gap exceeds one cycle | Session marked truncated. Open positions reconciled on wake. The gap is recorded so learning does not treat it as a flat period | Learning from a period the bot did not observe |
| Network drops | Consecutive failures across unrelated hosts | L1. Local recording continues. Recovery re-runs reconciliation first | Orders sent into an unknown network state |
| Dashboard crashes | Independent process | No effect. The bot does not depend on it | The trading loop coupled to the interface |
| Scheduler thread dies | Heartbeat table stops advancing | A watchdog restarts it; if it cannot, alert and L0 | Silent stoppage that looks like a quiet market |
| Clock drift or DST switch | Session boundaries validated against the exchange calendar each morning | Refuse to trade if local time disagrees with the calendar beyond tolerance | Trading outside session because of a clock bug |

## 4.3 Implementation rules

1. **Local first, always.** Every write lands on local disk before any network store. Postgres is
   a mirror, not a dependency. The bot can run indefinitely with no network to Supabase.
2. **Idempotency everywhere.** Every write carries a deterministic natural key. Restarts and
   retries cannot duplicate.
3. **Circuit breakers per host.** After N consecutive failures a host is opened for 15 minutes,
   then probed. One bad host cannot consume the cycle budget.
4. **Every source has a health record.** Last success, last failure, error rate, staleness, and a
   computed status. The dashboard shows all of them; the confidence scorer reads all of them.
5. **Timeouts on everything.** No network call is unbounded. A hung request cannot stall a cycle.
6. **The cycle has a deadline.** If work exceeds it, the cycle ends with whatever it has and
   records that it was truncated, rather than running into the next one.
7. **Degradation is logged as an event**, not just a state, so the learning loop can exclude
   periods when the system was impaired.
8. **A kill switch** any component can trip: daily loss limit, rule-violation count, reconciliation
   mismatch, or manual. It moves to L0 and requires explicit re-arming.

---

# 5. Free data-source catalogue

Every source below was probed live on 2026-09-03 and the result recorded. Reliability is the prior
used in confidence scoring. No source is critical on its own; section 4.2 gives each a fallback.

## 5.1 Market data

| Source | Endpoint | Gives | Latency | Cadence | Probe | Terms |
|---|---|---|---|---|---|---|
| Cboe delayed quotes | `cdn.cboe.com/api/global/delayed_quotes/options/TSLA.json` | Full chain: bid/ask/sizes, IV, OI, volume, all greeks, theo, underlying | ~15 min | 60-120s, conditional GET | 200, 2.19 MB, 4,720 contracts, 22 expiries | Page notice prohibits automated extraction. **Switchable, off by default in any published build** |
| Alpaca options snapshots | `data.alpaca.markets/v1beta1/options/snapshots/TSLA` | Chain snapshots, greeks, IV, indicative quotes | Quotes indicative, trades 15 min | Per cycle, paginated | 401 without key, as expected | Free Basic plan, legitimate |
| Alpaca stock bars | `data.alpaca.markets/v2/stocks/bars` | 5-minute and daily bars to 2016 | End must be >= 15 min back for consolidated feed | Backfill once, then incremental | Needs key | Free Basic |
| Alpaca real-time equity | IEX feed | Real-time TSLA price for repricing | Real-time, one exchange (~2.5% of volume) | Streaming | Needs key | Free Basic |
| yfinance | library | Daily history, current chain, news | Delayed | Fallback only | 200 once then throttled; 5-min capped at 60 days | Personal use |
| Cboe VIX history | `cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv` | Volatility regime | Daily | Daily | 200 | Public |

## 5.2 News and sentiment

Reliability priors are the `R` term in section 6.2.

| Source | Access | Reliability | Measured rate | Probe |
|---|---|---|---|---|
| SEC EDGAR full-text + submissions | `efts.sec.gov`, `data.sec.gov` | 1.00 | 10-22 8-Ks/year | 200, 42 hits, needs descriptive user agent |
| Nasdaq trade-halt feed | RSS | 1.00 | event-driven | 200 |
| Alpaca news (Benzinga) | `/v1beta1/news` | 0.80 | continuous | needs key |
| CNBC | RSS | 0.75 | 30 items sampled | 200 |
| MarketWatch | RSS | 0.75 | — | 200 |
| Yahoo Finance TSLA | RSS | 0.65 | ~15-18/day | 200, 15 items |
| Google News | RSS | 0.65 | 6.5/day | 200, 100 items. **robots.txt disallows crawling; opt-in, <= every 5 min, no redirect decoding** |
| Nasdaq | RSS | 0.65 | — | 200 |
| Electrek | RSS + WordPress REST | 0.60 | 1.7/day | 200 |
| Teslarati | RSS + WordPress REST | 0.60 | 4.7/day | 200 |
| Seeking Alpha TSLA | RSS | 0.50 | 1.9/day | 200 |
| Polymarket | `gamma-api.polymarket.com` | 0.50, probability not fact | continuous | 200 |
| StockTwits | `api.stocktwits.com/api/2/streams/symbol/TSLA.json` | 0.20, sentiment only | 30 msgs/poll | 200, bullish/bearish tags |
| Reddit | OAuth API | 0.20, sentiment only | — | 403 without OAuth app |
| GDELT | DOC API + 15-min files | 0.55 | 15-min batches | 200 in 20s |
| X syndication (Musk) | `syndication.twitter.com/srv/timeline-profile/screen-name/elonmusk` | 0.70 | event-driven | 200, 374 KB. **Unofficial and fragile; health-checked, auto-falls back to news echoes** |
| FRED | API | 1.00 | daily | 400 without key |

**Excluded on terms or feasibility:** Bloomberg (paywall, written-consent clause), Reuters and AP
HTML (no RSS, blocked), Barchart (JavaScript challenge, returned 202 with zero bytes), Tesla
investor relations (403 to bots; SEC 8-K covers the same events), Nitter and mirrors, NewsAPI free
(24-hour delay).

## 5.3 Polling policy

One identifying user agent across all hosts, and the SEC-format `Name email` for `sec.gov`.
`robots.txt` honoured with a 24-hour cache and fail-closed on errors. Conditional GET with ETag
and If-Modified-Since; a 304 costs nothing. Per-host token buckets. Exponential backoff with full
jitter on 429 and 503, honouring `Retry-After`, then a 15-minute circuit break. Raw payloads
persisted with fetch time and headers for audit. Steady-state traffic stays under 100 requests a
minute across all hosts combined.

---

# 6. Real-time pipelines

## 6.1 News ingestion and de-duplication

Primary key is `(source, native_id)`: the SEC accession number, the Alpaca article id, the
StockTwits message id, the RSS guid. Secondary key is the canonical URL with tracking parameters
stripped, plus a SimHash of the normalised title. Items within a 30-minute window cluster
together. **The originating publisher is stored separately from the delivery channel**, so
corroboration counts origination and a story syndicated to six aggregators does not look like six
independent confirmations.

## 6.2 Confidence scoring

For an event cluster `E`:

```
confidence(E) = R x C x D          clipped to [0, 1]
```

- **R, source reliability.** The maximum prior over sources in the cluster, from the table in 5.2.
- **C, corroboration.** `1 - prod(1 - 0.6 x R_i)` over **independent originating** sources. A
  single tier-1 source sets `C = 1`.
- **D, recency.** `2^(-age / half_life)`, with half-life by class: filings and halts 90 minutes,
  newswire 30, blogs 45, social bursts 10, prediction-market moves 60.

**Act only when `confidence >= 0.6` AND either a tier-1 source is present or at least two
independent tier-2/3 sources agree.** Social sources alone can never exceed 0.3, so a Reddit surge
cannot trigger a trade by itself.

Every component is stored, so the whole score can be re-derived and back-tested. **The confidence
ceiling is capped by the capability level** from section 4.1: at L3 the maximum achievable
confidence is reduced, so a degraded system naturally trades less.

## 6.3 Event taxonomy

A keyword and regular-expression pass runs first and can override sentiment, because a recall is
negative regardless of tone. FinBERT runs second on the headline and first sentence. Classes:
`FILING_8K` by item code, `HALT`, `RECALL` (campaign number pattern), `DELIVERIES`, `PRODUCTION`,
`PRICE_CHANGE`, `FSD_ROBOTAXI`, `REGULATORY`, `LEGAL`, `EXEC_CHANGE`, `MUSK_POST`,
`ANALYST_RATING`, `MACRO`, `MARKET_WIDE`, `UNEXPLAINED`.

Each class carries an expected direction and an expected volatility impact, which is what selects
between a directional trade and no trade.

## 6.4 Gamma exposure

Demonstrated working. Per contract:

```
GEX = gamma_per_share x open_interest x 100 x spot^2 x 0.01
      signed +1 for calls, -1 for puts
```

Gamma comes from the feed when present and non-zero, otherwise recomputed with Black-Scholes from
implied volatility, otherwise the row is dropped. Aggregates: net, per strike, per expiry, call
wall (maximum call gamma strike), put wall (minimum put gamma strike). The gamma flip level comes
from recomputing the whole profile at 25 spot levels spanning ±12% and interpolating the zero
crossing.

Measured on the 2026-09-03 snapshot: net +$724.4M per 1% move, call wall $400, put wall $350, from
3,288 usable contracts. The flip level is **$343.54** under a one-business-day near-expiry floor
and **$344.54** under a half-day floor.

That spread is the point. Near-expiry contracts carry enormous gamma, so how much weight the model
gives tomorrow's expiry moves the flip by more than a dollar. The floor is a named, configurable
parameter, and the flip is always published with its sensitivity rather than as a single number
with false precision.

**Dealer positioning is a modelling convention for a single name, not an observation.** The
dashboard labels it as such.

## 6.5 Options flow

Per polling interval, per contract: `delta_volume = max(volume_now - volume_prev, 0)` and
`premium = delta_volume x mid x 100`. Aggregates give call and put volume, the put/call ratio,
premium skew, and the top contracts by premium and by volume-to-open-interest. Unusual activity
uses the public rule: volume over 500, open interest over 100, last over $0.10, and
volume/open-interest at least 1.25.

Measured: 182 contracts with volume, $59.6M total premium, put/call volume 0.27, 91% call premium
skew, with two contracts correctly flagged unusual.

**Side classification, whether a trade lifted the offer or hit the bid, is not available from
delayed aggregate data.** It is reported as unavailable rather than guessed.

## 6.6 The repricer — the answer to the delay problem

A 15-minute-stale quote on a delta-0.50 TSLA contract is wrong by about $103 at one sigma, which is
2.9 times the bid-ask. So quotes from the chain are never used for pricing decisions.

1. Real-time underlying spot from the Alpaca IEX feed.
2. The implied-volatility surface from the most recent chain snapshot, since volatility is far more
   stable over 15 minutes than price.
3. Black-Scholes reprice at current spot. TSLA pays no dividend, so calls are European-equivalent;
   puts use a Leisen-Reimer binomial for the early-exercise boundary.
4. Widen by the observed bid-ask plus a staleness penalty that grows with snapshot age.
5. **Limit orders only.** Reject if the broker's own quote on arrival deviates beyond tolerance.
6. Every realised fill is compared to the repriced estimate and the error feeds back into the
   buffer, so the model calibrates itself and the divergence is a reported metric.

## 6.7 Indicators

Moving average convergence divergence (12, 26, 9) and relative strength index (14) on closed
5-minute bars, with at least 250 bars of warm-up and unit-tested parity against a reference
implementation. Signals fire on bar close and fill at the next bar's open, never the same bar.

**These are filters, not entries.** Section 8.3 covers how their conditional value is measured.

---

# 7. Trading rules

Every rule below is derived from measurement on the live TSLA chain, not from preference. Each is
a hard gate in the risk manager with its own test.

## 7.1 The measured basis

| Premium bucket | Median bid-ask as % of mid |
|---|---|
| $0.00-0.25 | 100.0% |
| $0.25-0.50 | 44.6% |
| $0.50-1.00 | 50.1% |
| $1.00-2.00 | 15.8% |
| $2.00-5.00 | 10.7% |
| $5.00-15.00 | 6.5% |
| $15.00+ | 3.3% |

Cheap contracts are untradeable. That single table drives most of what follows.

## 7.2 The rules

| # | Rule | Value | Basis |
|---|---|---|---|
| R1 | Capital | $2,000 virtual, then $2,000 paper | Clears the $2,000 Reg T margin floor; measured minimum for a workable universe is $1,880 |
| R2 | Maximum position | 25% of capital | Below this no contract meets the liquidity gate |
| R3 | Liquidity gate | bid-ask <= 5% of mid and open interest >= 200 on every leg; premium >= $2 on long legs only | See 7.1 and 7.5 |
| R4 | Short-hold instrument | Single leg, delta 0.40-0.65 | One bid-ask crossed, not two |
| R5 | Multi-day instrument | Debit spread, 15-30 points wide | Friction falls from 66% to 4% of the payoff range |
| R6 | Profit target | >= 10x measured round-trip friction | A $100 target loses 15-46% of itself to the spread |
| R7 | Daily friction budget | 2.5% of capital, so $50 at $2,000 | Permits one wide spread or two single legs. See 7.5 |
| R8 | Order type | Limit only, never market | Delayed data makes market orders unpriceable |
| R9 | Quote freshness | Reject if the underlying tick is older than 120s, or the chain snapshot older than 20 minutes | Section 6.6 |
| R10 | Event guard | No new position into a front-month volatility kink above a threshold | Measured: the 1-day expiry priced 72.4% against 44% for later expiries |
| R11 | Expiry discipline | No new position in a contract expiring today after 15:00 ET; force-close all expiring positions by 15:30 ET (12:30 on early-close days) | Avoids auto-exercise with insufficient buying power |
| R12 | Defined risk only | Reject any order producing an uncovered short leg | Scope |
| R13 | Session gate | Trade only 09:30-16:00 ET, or to 13:00 on early-close days | Options have no extended hours |
| R14 | Margin | Maintain intraday maintenance excess; block any order creating a deficit | The rule that replaced Pattern Day Trader |

## 7.3 Spread width is the lever

Measured medians, which is why narrow spreads are banned:

| Width | Median debit | Median max profit | Median round-trip friction | Friction as % of max profit |
|---|---|---|---|---|
| $2-3 | $148 | $102 | $67 | 66% |
| $4-6 | $265 | $235 | $75 | 32% |
| $7-10 | $405 | $478 | $70 | 16% |
| $11-15 | $590 | $795 | $65 | 8% |
| $16-30 | $745 | $1,508 | $60 | 4% |

## 7.4 Fees

Modelled explicitly even though the paper venue charges nothing, so simulated profit and loss
matches a real account: OCC $0.025 per contract per side, Options Regulatory Fee $0.0125 per
contract per side, FINRA Trading Activity Fee $0.00329 on sells, SEC fee $20.60 per $1M of premium
on sells, commission $0 on a commission-free venue. Every constant carries a `valid_from` date.

Measured: fees are $0.09-0.12 per single-leg round trip against $20-45 of bid-ask friction. **The
spread is the entire cost problem; fees are a rounding error.** Both are modelled anyway.

## 7.5 Two thresholds the implementation corrected

Building the rule engine falsified two numbers taken from the first pass. Both
were caught by running the rules against the real chain rather than by review.

**The premium floor was $5, and it made single-leg trading impossible.** At
$2,000 with a 25% position cap, the most a position may cost is $500. A
delta-0.40 TSLA contract priced above $5 costs more than that. Measured on the
2026-09-03 chain, a $5 floor left **zero** qualifying single legs; the only
affordable candidate was a $4.62 contract with a 3.2% bid-ask and 2,368 open
interest, which is perfectly liquid. The floor was only ever a proxy for "cheap
options have terrible spreads", and the spread-fraction test measures that
directly. It is now **$2, and it applies only to long legs**. The short leg of a
spread is always further out of the money and therefore cheaper, so a blanket
floor would have made wide spreads unbuildable.

**The daily friction budget was 1%, and it blocked the instrument the data
recommends.** At $2,000 that is $20. The cheapest qualifying 15-30 point debit
spread costs **$40** in round-trip bid-ask, so the budget forbade every one of
them while R5 required them. Measured: two single legs cost 1.5% of the account,
one wide spread costs 2.0%. The budget is now **2.5%**.

That second number deserves to be stated plainly rather than buried. **At
$2,000, a single wide debit spread spends 2% of the account on bid-ask before
the trade can be right.** That is not a tuning artefact, it is what trading
options with $2,000 costs. It is the strongest argument in this document for
more capital, and the system reports it on every trade rather than hiding it in
a fill price.

**The tradeable universe at this size is thin.** On the snapshot examined, one
single-leg contract and four wide spreads passed every gate out of 4,505
quotable contracts. The bot will frequently have nothing it is permitted to
trade, and that is the rules working, not failing.

---

# 8. Historical research engine

## 8.1 Data

Five years of 5-minute TSLA bars from Alpaca's free Basic plan on a paper-only account, with the
consolidated feed set explicitly and the end time at least 15 minutes in the past. Roughly 98,000
regular-hours bars. Raw prices stored alongside a corporate-actions table, with adjustment applied
in the engine rather than trusting the vendor flag. SPY and QQQ bars for market adjustment.

## 8.2 Notable candles and attribution

A candle is notable when `|z_return| >= 3`, or `|z_return| >= 2` with relative volume at least 2,
where the standard deviation is time-of-day normalised over the prior 20-60 sessions using a
median-absolute-deviation estimator, because 5-minute returns are fat-tailed.

Market-adjusted abnormal return is computed first: `AR = r_TSLA - (alpha + beta x r_SPY)` with beta
from a rolling regression. A candle notable in raw but not abnormal terms is labelled
`MARKET_WIDE`, not attributed to Tesla news.

Attribution collects candidate events in `[T - 15min, T + 5min)`, ranks by relevance and lag, and
assigns the earliest relevant primary-source event. Two unrelated candidates give `CONFOUNDED`;
none gives `UNEXPLAINED`. A large unexplained share is the expected outcome and is reported, not
hidden.

## 8.3 What can and cannot be learned

Measured: Tesla files 10-22 8-Ks a year, so **65-75 over five years**. Split by item type, no
filing class reaches 30 observations. This is a hard limit.

Therefore:
- The statistical base is the **news population**, roughly 25-40 items a day, about 40,000 over
  five years. Filings are high-confidence anchors, not the sample.
- Event classes pool hierarchically with shrinkage toward the parent class.
- **The system refuses to publish a mapping for any class with fewer than 30 observations.** It
  reports "insufficient sample", and the dashboard shows that rather than a number.
- Notable candles run 100-300 a year, so 500-1,500 over five years. Enough for aggregate
  conclusions, not for fine-grained per-class ones.

## 8.4 Indicator evaluation

The rule grid is pre-registered before any testing, and the number of trials is counted. Evaluation
uses walk-forward plus purged cross-validation with an embargo. Results report hit rate with a
Wilson confidence interval, expectancy with a bootstrap interval, and a Sharpe ratio deflated by
the number of trials. P-values are corrected for multiplicity.

**The null hypothesis is no edge.** The literature finds intraday rule grids do not survive
data-snooping correction net of costs. Any positive result must clear a raised bar after
correction and survive on a hold-out period never touched during selection. Otherwise indicators
remain regime filters conditioned on event class, which is the expected outcome.

Crucially, **rules are evaluated on option profit and loss, not on underlying direction.** A
correct directional call that fails to reach the target before theta and spread is a loss.

---

# 9. The Strategy Arena

Follows the seven-step method in `strategy-arena-guide.md`, adapted where the guide's assumptions
do not survive contact with options data.

| Step | Implementation |
|---|---|
| 1. Generate | Strategy specs with the guide's fields plus four options fields: delta band, days-to-expiry band, maximum bid-ask fraction, minimum open interest. Models propose, code validates |
| 2. Backtest | Options-aware engine, event-driven over snapshots. Signals may only use data with `ts <= decision time`; fills occur on the **next** snapshot |
| 3. Eliminate | Configurable thresholds on expectancy, profit factor, drawdown, trade count, fee sensitivity |
| 4. Stress | Regimes, **spread widening** (replacing the guide's fee sweep, which is immaterial here), delayed entries, parameter variation, out-of-sample, Monte Carlo resequencing with block bootstrap |
| 5. Rank | The guide's weights: performance 30%, risk-adjusted 25%, consistency 20%, drawdown 15%, robustness 10%, **plus a minimum-sample gate** |
| 6. Diversify | Return and signal correlation, shared risk, drawdown timing |
| 7. Forward test | Rules frozen. Live-versus-backtest divergence tracked per trade |

## 9.1 Data provenance tiers

Every backtest row carries its tier, and **tiers are never blended in a headline metric**:

| Tier | Meaning | Reported as |
|---|---|---|
| R | Recorded — our own chain snapshots | Realistic |
| Q | Quoted end-of-day from a free historical set | Realistic, end-of-day only |
| T | Trade bars, no spreads | Trade-price approximation |
| M | Modelled — Black-Scholes on free underlying history | Indicative, synthetic |

The recorder starts on day one, before any strategy work, so tier R history begins accumulating
immediately. A strategy is promoted to paper only after surviving on R or Q data, never on M alone.

## 9.2 Scale

The guide says 100 strategies. **We start with 30 to 40.** At one to two trades a day, 100
strategies cannot each accumulate a usable sample, and testing 100 variants destroys significance
through multiplicity. The population grows only when the trade count supports it.

---

# 10. The agent layer

Adapted from TradingAgents, with the graph shape and safety patterns reused and the roles changed
for options. See `tradingagents-reference.md` section 11.

## 10.1 Roles

| Agent | Model tier | Input | Output |
|---|---|---|---|
| News Analyst | quick | Scored clusters, event classes | Directional view, confidence, expected volatility impact |
| Flow Analyst | quick | Gamma exposure, flow tables, walls, flip level | Positioning read, key levels |
| Technical Analyst | quick | Indicators, regime, verified snapshot | Regime classification, timing filter |
| Bull / Bear researchers | quick | All reports | Counter-arguments, bounded by a counter |
| Research Manager | deep | The debate | A typed plan |
| Trader | quick | Plan plus the raw technical report | A contract proposal with delta, expiry and size |
| Risk panel | quick | The proposal | Three-sided challenge, bounded by a counter |
| Portfolio Manager | deep | Everything plus reflection memory | Final typed decision, or REVIEW |

## 10.2 When models run

**Not on a timer.** The 60-second loop is entirely deterministic. Models are invoked only when a
trigger fires: a new news cluster above the confidence floor, a flow anomaly, a scheduled
pre-market review, or a position-exit evaluation. Measured news volume of 25-40 items a day means
this fits inside the free 50-per-day cap.

## 10.3 Safety patterns carried over

- Structured output with a free-text fallback, so weak free models degrade rather than fail.
- The REVIEW sentinel: an unparseable decision never becomes a trade.
- A verified deterministic snapshot the prompt declares as the source of truth for any numeric
  claim, with an instruction to flag a discrepancy rather than reconcile it.
- Counter-based debate termination, so cost is bounded and no model decides when to stop.
- Complete router path maps, so a label change cannot crash a live session.
- Memory injected only into the final decision maker.

## 10.4 The model router

Free models first, ordered by capability for the task. Rotate to the next free model on a
rate limit. Fall back to `deepseek/deepseek-v4-flash` at $0.087 per million input tokens only when
every free option is exhausted.

- A persistent per-key, per-model quota ledger surviving restarts, since the daily cap is a rolling
  account-wide window.
- Error classification by message, not just status: `free-models-per-day` stops that provider until
  reset, `free-models-per-min` sleeps to the next minute, a 402 stops all calls and alerts.
- **A hard spend ceiling** with an alert, so a free-tier outage cannot quietly run up a bill.
- The free-model roster refreshes at startup and every six hours from the public models endpoint,
  because the list changes weekly.
- Output validated against the schema locally. On invalid JSON, retry once on a different model,
  then fall back to the rule-based scorer.
- **Free-tier prompts must be treated as public.** No credentials, no account identifiers, nothing
  that would be harmful to publish. Documented as an accepted risk.

---

# 11. Rules and compliance engine

Every rule is an independent, individually testable gate. An order passes all of them or it is
rejected with a reason code. Rejections are recorded, never silent.

## 11.1 The day-trading rule as it stands

Confirmed 2026-09-03: the Pattern Day Trader framework has been **replaced**. The
four-trades-in-five-days limit and the $25,000 threshold are both eliminated. The standard $2,000
Reg T minimum applies. Firms now monitor an Intraday Margin Level, the running balance of
maintenance margin excess during the day. Deficits must be satisfied promptly, with a capital
charge after five business days, and a pattern of failures triggers a 90-day freeze on new debits
and short positions. De-minimis relief applies below $1,000 or 5% of equity.

A 12-month interim transition period applies, during which firms may use either ruleset. So the
policy is **pluggable**, with three modes, and the bot reads the broker's actual behaviour rather
than assuming: `INTRADAY_MARGIN` (default), `LEGACY_PDT`, `CASH_ACCOUNT`.

## 11.2 Calendar and session

Sessions derive from an exchange calendar library at startup and cache per day. Holidays are never
hard-coded. A unit test asserts all ten 2026 closures and the two 13:00 ET early closes (Nov 27, Dec 24). Note that July 3 2026 is a full closure, not a half day, which is exactly the kind of detail a hard-coded list gets wrong. All
comparisons use timezone-aware America/New_York timestamps. A pre-open self-test each morning
loads the calendar, lists valid expirations from the live chain, verifies fee constants against
their effective dates, and confirms the data feed timestamp is current. **If any check fails the
trading path does not start**, while ingest and learning continue.

## 11.3 Options mechanics

Contract multiplier 100. American exercise, so a short leg can be assigned any day; the risk
manager computes assignment exposure of 100 shares times strike per short contract and rejects any
leg whose assignment would exceed buying power. Auto-exercise at $0.01 in the money at the close.
Pin risk flagged when a short strike is within 0.5% of the close at 15:30. Tick sizes: $0.01 below
$3.00, $0.05 at and above. Adjusted series with a non-standard root are refused outright.

---

# 12. Data model

## 12.1 The tiering that makes the free tier viable

Measured: a full chain at one-minute cadence is 221.7 MB a day, filling the 500 MB Supabase free
tier in 1.8 days. Even a near-the-money universe at two minutes fills it in 59 days.

Therefore:

| Store | Holds | Volume |
|---|---|---|
| **Local SQLite** | Operational state, order ledger, positions, health, quota ledger | small, always primary |
| **Local Parquet** | Raw chain snapshots, raw payloads, bars | 0.6-6 GB/year, weekly partitions |
| **Supabase Postgres** | Rollups, decisions, orders, fills, news, scores, memories, evaluations | ~0.8 MB/day, ~200 MB/year |

Postgres is a **mirror, not a dependency**. A sync worker backfills when it is reachable. The bot
runs indefinitely without it.

## 12.2 Tables

**Market:** `underlying_bar`, `underlying_quote_snapshot`, `market_session`.
**Chain:** `option_contract`, `option_snapshot` (Parquet), `chain_summary` (rollup).
**Derived:** `gex_snapshot`, `gex_levels`, `flow_interval`, `flow_unusual`.
**News:** `news_item`, `news_cluster`, `news_score` with every confidence component stored.
**Strategies:** `strategy` plus `strategy_version` with `valid_from`/`valid_to`, a params hash and
a change reason. An exclusion constraint prevents overlapping validity. Parameters are never
updated in place; every downstream fact references a `strategy_version_id`, never a `strategy_id`.
Same pattern for `risk_limit_version` and `router_config_version`.
**Research:** `backtest_run` with a provenance tier, `backtest_trade`, `stress_test`, `ranking`.
**Decisions:** `agent_run`, `decision`, `signal`, `rejection` with reason codes.
**Execution:** `order_events` (append-only, immutable at the grant level), `fills`, `orders` and
`positions` as rebuildable projections, `account_ledger` in double-entry form with a
sum-to-zero constraint, `account_snapshot` daily.
**Learning:** `memory`, `reflection`, `evaluation`, `source_reliability` versioned over time.
**Operations:** `source_health`, `capability_level` history, `model_router_log`, `rule_violation`,
`bot_heartbeat`, `job_log`.

## 12.3 Invariants

Two timestamps on every fact: `as_of` (market time) and `recorded_at` (ingest time). All stored in
UTC, all session logic in America/New_York. Deterministic natural keys with conflict-do-nothing, so
restarts and retries cannot duplicate. Large artifacts, model transcripts and backtest outputs,
live on disk with only hashes and paths in the database.

---

# 13. Dashboard

Next.js App Router, running locally, reading from storage. **An independent process: if it dies the
bot is unaffected, and if the bot dies the dashboard shows exactly that.**

Panels: account and equity curve; open positions with greeks; the trade log with entry and exit
times and prices; the news feed with every confidence component; gamma exposure by strike with
walls and flip level; the flow table for this week; the forward view by expiry; the Arena funnel,
leaderboard and finalists; live agent reasoning; learning progress; rule violations; model router
status and quota; backtest versus forward divergence; and a **system health panel showing the
current capability level and every source's status**.

Visual style follows the Arena guide: black background, orange accents, white type, a subtle
technical grid, thin borders.

**Stale data is always marked stale.** Every panel shows its data age. A panel whose source is
unhealthy renders greyed with the reason, never as if it were live. This is a hard requirement,
because a dashboard that looks fine while the feed is dead is worse than one that is obviously
broken.

---

# 14. Operations

Runs on the user's Mac. A single asyncio process for ingest and decisions, a separate process for
the dashboard, a watchdog for both. Scheduling is calendar-gated. Keep-awake during session hours.
Structured logs with rotation. Secrets in a `.env` file, never in logs and never in prompts.
Nightly local backup of the database plus the Parquet archive. Health is a first-class table, not
a log line.

---

# 15. Testing and acceptance

| Phase | Deliverable | Acceptance test |
|---|---|---|
| 0 | Skeleton, config, calendar, schema | Calendar returns 2026 holidays and both 13:00 ET early closes; schema migrates clean; config rejects a malformed value loudly |
| 1 | Data layer, health checks, storage | Five years of 5-minute bars land with no gaps beyond known halts; every source reports health; killing one feed leaves the others running |
| 2 | Indicators, gamma exposure, flow | Reproduces the appendix figures from a stored snapshot exactly; indicator parity against a reference implementation |
| 3 | Event-study engine | Labels notable candles, attributes causes, and **refuses** any class with fewer than 30 observations |
| 4 | Backtester and Arena | A known-losing rule reports a loss after fees; a deliberate look-ahead probe fails closed; tiers never blend |
| 5 | Simulator, risk manager, broker interface | Every rule R1-R14 has a test that rejects a violating order; a crash mid-order reconciles without duplicating |
| 6 | Router, agents, learning | Quota exhaustion degrades to the deterministic path without stopping; the spend ceiling holds; invalid JSON falls back |
| 7 | Dashboard | Panels render from stored state; a dead source renders visibly dead, not stale-as-live |
| 8 | $2,000 training run | A full session inside market hours with zero rule violations and a complete audit trail |
| 9 | $2,000 Alpaca paper | Simulator-versus-paper fill divergence measured and reported daily |
| 10 | Real paper account | Divergence stays within tolerance |

**Chaos tests are part of acceptance, not an extra.** For each of phases 1, 5, 6 and 8: kill a
feed mid-cycle, exhaust the model quota, drop the database connection, and kill the process between
order submission and fill. The system must degrade to the documented level and recover without
duplicate orders or lost state.

## 15.1 Day-one empirical tests

Five load-bearing assumptions, each settled by one request before any strategy code:

1. Alpaca returns consolidated 5-minute bars on a paper key with the end 15 minutes back. The
   paper-trading doc says IEX-only while the FAQ and staff say otherwise; one call settles it.
2. Alpaca free option snapshots return usable greeks and implied volatility for TSLA.
3. The Cboe endpoint still responds after a day of polite polling.
4. A paper limit order fills near the repriced estimate rather than the stale quote.
5. Supabase writes at the planned cadence stay inside the storage budget.

---

# 16. Phased build plan

| Phase | Content | Needs |
|---|---|---|
| 0 | Repo skeleton, config, calendar, local schema | nothing |
| 1 | Data layer: bars, chains, news, health, storage, sync worker | Alpaca, Supabase |
| 2 | Indicators, gamma exposure, flow tables, repricer | nothing |
| 3 | Five-year event-study engine | nothing |
| 4 | Options backtester and Strategy Arena | nothing |
| 5 | Simulator, risk manager, broker interface, scheduler, capability ladder | nothing |
| 6 | Model router, agent panel, learning loop | OpenRouter |
| 7 | Command-center dashboard | nothing |
| 8 | $2,000 virtual training run | nothing |
| 9 | $2,000 Alpaca paper phase | Alpaca settings |
| 10 | Real paper account | credentials |

Phases 0 and 2 through 5 need no credentials, so work proceeds while keys arrive.

---

# 17. Risks and irreducible limits

| Risk | Mitigation | Residual |
|---|---|---|
| No edge exists | Measure honestly, refuse to conclude below sample floors | Real. The system may correctly conclude it has no edge |
| Overfitting | Pre-registered grids, purged cross-validation, trial counting, deflated metrics, frozen forward rules | Reduced, never eliminated |
| Cboe blocks the endpoint | Alpaca snapshots as primary fallback | Gamma and flow degrade in resolution |
| X endpoint breaks | Health check, automatic fallback to news echoes | Musk posts arrive minutes later |
| Free model roster changes | Roster refreshed every six hours; capability-filtered | A bad week could force the paid fallback |
| Sample size | Hierarchical pooling, explicit refusal below 30 | Per-class conclusions stay weak for years |
| Simulator flatters | Conservative fill model, continuous divergence measurement | Bounded by measurement, not eliminated |
| Delayed data | Repricing off real-time underlying, self-calibrating buffer | Cannot compete on latency, and does not try |

---

# 18. Traceability

| Requirement | Section |
|---|---|
| Replica of a real bot | 3, 10, 12 |
| Options only, defined risk | 2.1, 7.2 R12 |
| Intraday and swing | 2.1, 7.2 R4/R5 |
| Market hours and US rules | 11 |
| Configurable caps | 7.2 |
| News every 1-2 min with confidence | 5.2, 6.1, 6.2 |
| Source reliability weighting | 5.2, 6.2 |
| Musk posts on X | 5.2, 4.2 |
| Live gamma exposure | 6.4 |
| Flow table with premium and best buy/sell | 6.5 |
| Forward view to two months | 6.5, 13 |
| Trade log with times and prices | 12.2, 13 |
| Five years of 5-minute candles, why each moved | 8 |
| Indicators with measured hit rates | 6.7, 8.4 |
| Self-learning and evolving | 9, 10 |
| Free models only, rotated | 10.4 |
| Everything stored and structured | 12 |
| Versioned history | 12.2 |
| Command-center dashboard | 13 |
| No single point of failure | **4** |
| Find all edge cases | 4.2, `edge-cases.md` |
| Build phase by phase with tests | 15, 16 |
| 100% profit | 1.2, 1.3 — answered honestly rather than promised |

---

# 19. Glossary

**Delta** the change in option price per $1 of underlying move. **Gamma** the change in delta.
**Theta** the daily time decay. **Implied volatility** the volatility the market's price implies.
**Gamma exposure** an estimate of dealer hedging pressure. **Gamma flip** the spot level where net
exposure changes sign. **Call wall, put wall** strikes with the largest concentrations.
**Debit spread** buying one option and selling a further one for a net cost, capping both loss and
profit. **Round-trip friction** the cost of crossing the bid-ask to enter and exit. **Expectancy**
average profit per trade including losers. **Out of sample** data never used during selection.
**Capability level** the system's declared operating mode from section 4.1.
