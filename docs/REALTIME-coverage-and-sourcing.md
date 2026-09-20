# Real-time coverage, and what it would cost to fix

**Question asked:** *"I need real time data for all fields. Check what all data we
are getting in real time. If not real time, research how we can get it in real
time."* And separately: *"scraping is fine, but it has to be accurate."*

**Answer in one line.** Of the 37 fields the bot consumes, exactly **one** is
real time. Twenty are pinned to a 900-second OPRA licence delay that no amount
of scraping can shorten. One — open interest — has **no better source at any
price**, because the number does not exist intraday. Five are never populated at
all. The cheapest licensed route to real-time option quotes is **$0/month**
(Tradier brokerage) or **$1.50/month** (IBKR, capped at 100 contracts), not the
$199 Databento benchmark — and none of it will make the bot trade.

Every claim below is labelled **MEASURED** (I ran it), **DOCUMENTED** (quoted
from a primary source), **INFERRED** (reasoning from documented facts), or
**UNVERIFIED** (needs a sales conversation or a login). Every price is quoted
from the vendor's own page.

> **Weekend caveat, stated once and meant throughout.** This was written
> Saturday night ET with the market shut since Friday 16:00. Every age read from
> the live service tonight is a frozen weekend value, not a latency. The service
> reports `data_age_s: 900.0` against `age_at_least_s: 118,089` — 32.8 hours.
> In-session figures below come from re-measuring stored books, and are labelled
> as such.

---

## 1. The table

This is the spine. Coverage percentages are from one consolidated census of
`~/.trading-bot/parquet/option_book`: 177 files, **1,712,720 rows**, 2,986
snapshots, 803 distinct contracts, dates 2026-09-16..19. Split: `nasdaq_chain`
1,517,146 rows (88.58%), `cboe_delayed` 195,574 (11.42%). All **MEASURED**.

### 1a. OptionQuote — contract identity and raw quote (12 of 23)

| Field | Source | Class | Measured age at decision | Coverage |
|---|---|---|---|---|
| `occ_symbol` | built locally from root/expiry/right/strike (Cboe passes its own) | LOCAL | none — reference data | 100.00% |
| `root` | parsed from vendor URL (Nasdaq) or OCC symbol (Cboe) | LOCAL | none | 100.00% |
| `expiry` | OCC symbol / vendor row | LOCAL | none | 100.00% |
| `right` | vendor row | LOCAL | none | 100.00% |
| `strike` | vendor row | LOCAL | none | 100.00% |
| `bid` | OPRA via cdn.cboe.com / api.nasdaq.com | **DELAYED-BY-LICENCE** | **900–950 s** in session | 100.00% |
| `ask` | same | **DELAYED-BY-LICENCE** | **900–950 s** | 100.00% |
| `bid_size` | **Cboe only** | DELAYED-BY-LICENCE, else never populated | 900–950 s | **11.42%** overall — **0.00% on nasdaq_chain** (0 of 1,517,146), 100% on cboe |
| `ask_size` | same | same | 900–950 s | **11.42% / 0.00% nasdaq / 100% cboe** |
| `last` | vendor last-trade price, **substituted when absent** | DELAYED-BY-LICENCE | 900–950 s, but the print itself can be days old | 100% populated — `nasdaq_chain._build` writes `last = last if last is not None else mid`, and `last == mid` exactly on 97,211 nasdaq rows (6.41%) and 11,300 cboe rows (5.78%). **There is no `last_known` flag**, unlike volume/OI/vega |
| `volume` | vendor, cumulative since the open | DELAYED-BY-LICENCE | 900–950 s | 100% populated; see `volume_known` |
| `open_interest` | OCC overnight clearing, republished | **T-1** | 1 session; **T-2 right now** (`oi_asof: 2026-09-17`) | 100% populated; see `open_interest_known` |

### 1b. OptionQuote — derived values, honesty flags, vendor stamps (11 of 23)

| Field | Source | Class | Measured age | Coverage |
|---|---|---|---|---|
| `iv` | Nasdaq: **solved here** from the quoted mid; Cboe: vendor | **DERIVED** | inherits its binding input — 900–950 s | 100%, nonzero on 100% |
| `delta` | `bs_delta(spot, strike, t, iv, r)` | DERIVED | 900–950 s | 100% |
| `gamma` | `bs_gamma` | DERIVED | 900–950 s | 100% |
| `theta` | one-day finite difference | DERIVED | 900–950 s | 100% populated; exactly 0.0 on 2,223 nasdaq rows (failed IV solve) |
| `vega` | `bs_vega_per_point` | DERIVED | 900–950 s | 100% populated *as a number*; only **11.82%** is a number anybody computed — see `vega_known` |
| `volume_known` | local flag | LOCAL | instantaneous | TRUE on 96.66% of recorded band rows. On the **full live chain** `/api/blockers` reports volume unpublished on **39%** — the band is the liquid part |
| `open_interest_known` | local flag | LOCAL | instantaneous | TRUE on 96.30% of band rows; **25% unpublished** on the full live chain |
| `vega_known` | local flag | LOCAL | instantaneous | TRUE on **11.82%** — 195,574 cboe (100%) plus 6,929 nasdaq (0.46%). Nasdaq vega was a flat 0.0 with `vega_known=False` on every row of 09-16, -17 and -18 (1,488,364 rows) and only began carrying a computed number at the 20:12 ET restart on 09-19 |
| `last_trade_at` | Cboe `last_trade_time`, US Eastern, no suffix | publisher-stamped, delayed | 900–901 s behind the file header; the trade it names can be weeks old | **11.26%** — **0.00% on nasdaq_chain** (the source that wins ~89% of cycles), 98.59% on cboe |
| `quoted_at` | quote_overlay / webull_quotes | **NEVER POPULATED** | n/a | **0.0000%** — 0 of 1,712,720 rows, and 0 of the 28,788 rows in the 26 files that even carry the column |
| `field_sources` | same overlay | **NEVER POPULATED** | n/a | **0.0000%** (1 distinct value: null) |

### 1c. ChainSnapshot — all 14 fields

| Field | Source | Class | Measured age | Coverage |
|---|---|---|---|---|
| `source` | router selection | LOCAL | instantaneous | 100%; nasdaq 88.58% / cboe 11.42% of rows |
| `snapshot_ts` | Nasdaq: **not a publisher clock** — `parse_nasdaq` sets it to `ingest_ts`; Cboe: the file's own UTC header | LOCAL / publisher | `ingest_ts − snapshot_ts`: nasdaq **0.0 s on all 2,654 snapshots**; cboe p50 +31.8 s, p90 +99.2 s, min −92.4 s (vendor clock ahead of ours) | 100% |
| `ingest_ts` | this process's clock | LOCAL | 0 s | 100% |
| `spot` | put-call parity solved back out of the delayed book | **DERIVED** | exactly as old as the book — 900–950 s | 100%. On Cboe `spot == underlying_last` to the bit on **195,574 of 195,574 rows**, which is why the freshmark correction is structurally zero there |
| `quotes` | the list | — | — | 2,293 contracts live (nasdaq); 4,574 on the cboe attempt |
| `publisher_stamped` | local flag | LOCAL | instantaneous | **TRUE on 0 rows, ever.** `age_is_measured` is 0 on all 6,111 `chain_summary` rows |
| `assumed_delay_s` | hard-coded constant | LOCAL | instantaneous | min = max = **900.0** on every row of both sources |
| `underlying_last` | Nasdaq: the stock's own last trade; Cboe: `data.current_price` | **REAL-TIME on Nasdaq**, delayed on Cboe | nasdaq ~0–60 s; cboe 900 s | 100% |
| `underlying_last_ts` | Nasdaq `AS OF …` regex (minute precision); Cboe `last_trade_time` | publisher-stamped | **NOT PERSISTED** — no column in parquet or `chain_summary` | 0% of stored rows. Live value right now is `None`: *"the live print carries no usable clock, so its age is unknown"* |
| `solved_rates` | Treasury daily par yield curve | DERIVED from a T-0/T-1 input | 0–1 business day | 88.58% (nasdaq only; empty on cboe by design) |
| `solved_rate_source` | same | LOCAL label | — | `treasury` on 5,232 of 5,290 nasdaq snapshot-expiry pairs (**98.9%**); `default` (4.00%) on 30 pairs |
| `greeks_source` | local label | LOCAL | instantaneous | `solved` 88.58%, `vendor` 11.42% |
| `underlying_realtime` | local label | LOCAL | instantaneous | **NULL on 100% of nasdaq rows** — the source that wins ~89% of cycles leaves it unstated; FALSE on 100% of cboe; **TRUE on 0 rows, ever** |
| `replayed` | set when a host's min interval has not elapsed | LOCAL flag | instantaneous | **NEVER PERSISTED** — reaches `ChainAttempt` and the `/api/blockers` narrative, then gone |

### 1d. The non-option inputs

| Input | Source | Class | Measured age | Coverage |
|---|---|---|---|---|
| risk-free rate | home.treasury.gov par yield curve CSV (robots: `Allow: /`) | **T-0 after the afternoon publication, T-1 before** | refreshed on a background thread, never on the cycle path; `MAX_CURVE_AGE_DAYS = 7` | `treasury` on 98.9% of nasdaq pairs; values 3.93–4.00% |
| news clusters | 22 RSS/API feeds | **DELAYED, per source** | detection latency (`recorded_at − published_ts`, backfill excluded, n=930): **p50 1,046 s, p90 12,336 s**. Best per source: stocktwits p50 60 s, globe_newswire 157 s, pr_newswire 190 s, cnbc 6,829 s | 16,641 `news_item` rows, 598 clusters. The cluster being scored right now is **18,026 s old** (5.0 h) against a 21,600 s half-life, D = 0.5608 |
| exchange calendar | `pandas_market_calendars` 5.4.0 — a **pinned wheel**, not a feed | LOCAL; its age is the wheel's age | verified live: 2026 has 251 trading days, exactly two 13:00 ET early closes (11-27, 12-24), July 3 2026 a full closure, 10 weekday holidays. Both CLAUDE.md claims check out | the one staleness exposure is an ad-hoc closure announced after the wheel was built |
| real-time spot | hermes.pyth.network + stockanalysis.com, rotated one per cycle | **REAL-TIME** | see §2 — the vendor stamp is not the age at decision | right now: `realtime_spot: null`, *"no source answered inside its freshness window"* |
| GEX | `sign × gamma × open_interest × 100 × spot² × 0.01` | DERIVED — and its **binding input is open interest** | true age = **T-1**, currently T-2 | `gex_levels` holds 6,111 rows; `oi_asof` is NULL on 6,098 of them (99.79%) |

### 1e. The summary that matters

Splitting all 37 fields by what actually binds them:

- **5** are contract identity — no age at all.
- **1** is genuinely real-time and already free (`underlying_last`).
- **20** are pinned to the 900 s OPRA licence delay.
- **1** is T-1 and **no money changes that** (`open_interest`).
- **8** are local labels and flags — instantaneous by construction.
- **2** are day-grained inputs already as fresh as they get (rate, calendar).

A real-time OPRA feed buys the **20-field block and nothing else**. It does not
buy open interest — and GEX's binding input *is* open interest, so buying
real-time OPRA would not make a single GEX number fresher than T-1.

---

## 2. What is already real time

**One field: the underlying's last-trade price.** That is the honest answer, and
it is worth saying plainly before anything is bought.

`ChainSnapshot.underlying_last` comes from the stock's own print inside the same
vendor payload as the option book, and it is genuinely current — Nasdaq's
`data.lastTrade` is not subject to OPRA's options licence. On a Cboe-won cycle
even this is delayed 900 s, identical to the book. **MEASURED.**

Two corrections to figures that have been repeated in this project:

1. **The "~4.9 s" figure is stockanalysis.com's vendor stamp, not pyth's.**
   `src/tbot/data/spot.py:31-33` records stockanalysis measured 2026-09-09 over
   899 requests, 0 failures, vendor-stamp age **p50 4.87 s / p90 9.99 s**,
   agreeing with an independent real-time reading to a median −$0.010. Pyth, at
   `spot.py:50-52`, measured **p50 0.49–0.56 s, worst 1.09 s** over 13 polls —
   ten times fresher. **DOCUMENTED** (the repo's own recorded measurements).

2. **No trading decision reads the rotation's spot at all.** `app.py:3304` sets
   `live = snap.correction_spot` — the chain snapshot's own `underlying_last`,
   same vendor and same payload as the book. The rotation contributes only a
   veto (`gap_against`, app.py:3311); the comment at 3293-3297 says so outright:
   *"The independent readings the rotation holds are a veto only … A second
   opinion that can refuse but cannot contribute a number is a check, not a
   blend."* `RotatingSpot.consensus()` has exactly one reader in `src/`: the
   read-only dashboard panel at `web/api.py:3032`. **MEASURED.**

So there is no single "spot age at decision time". The decision's live spot is
the chain vendor's own underlying stamp; the rotation's freshest reading is
typically 5–65 s old, with pyth up to ~180 s behind it under the 120 s poll
gate; and both serve only as a $0.75 disagreement veto.

Right now, with the market shut, the system holds **no** real-time spot:
`/api/market` returns `realtime_spot: null`. That is a weekend value, not a
fault.

---

## 3. For each non-real-time field: the cheapest licensed route

### 3.0 The three costs, separated — and the one that does *not* apply

This is the commonest error in retail options data, so it goes first, from
OPRA's own fee schedule (`https://cdn.opraplan.com/documents/OPRA_Fee_Schedule.pdf`,
`last-modified: Thu, 26 Feb 2026 19:24:22 GMT`, text extracted locally).
**DOCUMENTED, verbatim:**

- **(b) Non-professional exchange fee:** *"Nonprofessional Subscriber Fees:
  Monthly fees payable by every vendor that furnishes OPRA Data to
  nonprofessional subscribers … Up to 75,000: **$1.25 per nonprofessional
  subscriber** … 500,001+: $0.60 per nonpro."* Note the payer: this is what a
  **vendor** remits to OPRA per head. It is not a price an individual can buy
  at, and it is a ceiling — the usage-based alternative ($0.0075/quote packet,
  $0.03/options chain) is *"capped at $1.25"* for a nonpro.
- **(c) Professional status:** *"$31.50 per display device commencing January 1,
  2018"*, for *"persons that enter into Professional Subscriber Agreements
  directly with OPRA."* 25x the nonpro rate.
- **(a) Vendor fee:** everything else. Anything above ~$1.25 is vendor margin,
  integration, and throughput.

**The $2,000/month Non-Display fee does not reach this operator.** This is the
figure that normally kills retail options automation, and it is worth being
precise. Footnote 10 defines Non-Display Use to include *"trading (such as in a
'black box' or a trading engine that performs automated trading, algorithmic
trading or program trading)"* — a description of this bot — at *"$2000 per
Enterprise"* for Category 1. But two independent clauses exclude it:

1. **Scope.** Footnote 10's first sentence: *"Non-Display Use refers to the
   accessing, processing or consuming by an OPRA data recipient (**either an
   OPRA vendor or an OPRA professional subscriber that has entered into a
   Professional Subscriber Agreement directly with OPRA**)."* A non-professional
   buying through a vendor is neither, so the fee is not addressed to them.
2. **Explicit carve-out.** *"The Category 1 Non-Display Fee shall not apply …
   during which the data recipient (i) has a single UserID (a single natural
   person) that uses OPRA data for Non-Display Use for the benefit of that
   UserID and (ii) is not a broker-dealer and does not place more than 390
   orders in listed options per day on average … for its own beneficial
   account(s)."*

**INFERRED for this operator:** one natural person, not a broker-dealer, placing
zero orders. The exemption applies. **UNVERIFIED:** whether the account is held
by a natural person or an entity — an LLC fails both (ii) above and the
non-professional test independently. That is a question for the operator, not a
document.

**And automation does not reclassify you.** OPRA's own FAQ defines a
Non-Professional Subscriber by occupation and business use — *"uses current
options last sale information and current options quote information for personal
non-business use"*, disqualified only for being a broker-dealer, investment
adviser, FCM, exchange member, or bank/insurer employee in a securities role.
**Nothing makes automation itself professional.** **DOCUMENTED.** Individual
vendors may gate it more tightly in their own contracts; see §6.

Two further vendor-layer fees, recorded as context and **never as a cost line**:
the Redistribution Fee is *"$1,500; $650 (Query service only)"*, payable *"by
every vendor that redistributes OPRA Data to any person, whether on a current or
delayed basis"*; the Subscriber Indirect Access Fee is $600/mo. Neither is owed
by a personal bot.

### 3.1 `bid` / `ask` / `last` / `volume` — the 900 s block

**Why the delay exists, from the primary source.** Fee Schedule footnote 6:
*"OPRA Data becomes 'delayed' after **at least 15 minutes** have passed since
the information was first transmitted by OPRA, OPRA's processor or an OPRA
Participant to vendors."* **DOCUMENTED.**

Two things follow, and both matter:

- **"At least 15 minutes" is a floor, not a mandate.** A vendor delaying 25–30
  minutes is equally compliant — which is why Barchart measures 25–30 min behind
  while the bot's own feeds sit at 900 s. `assumed_delay_s = 900.0` should be
  read as a **lower bound**, never as a measured value. **DOCUMENTED + MEASURED.**
- **Delayed is not fee-free to the vendor**, which is why nobody gives it away
  without limits: the $1,500 Redistribution Fee applies *"whether on a current or
  delayed basis"*, and OPRA's own site states only that *"OPRA does not charge
  usage-based or device-based fees for the use of delayed data."*

**The delay is re-measured, not assumed.** Two independent methods, both
**MEASURED** by me:

- *Cboe, direct.* For every `cboe_delayed` snapshot inside RTH (n=237),
  `snapshot_ts` minus the newest `last_trade_at` in the file is min 900 s, p10
  900 s, p50 901 s, p90 901 s.
- *Nasdaq, indirect lag fit.* Nasdaq publishes no option clock, so I fitted the
  parity spot implied by the option book against the real-time equity print in
  the same payload. 2026-09-17 (n=276): sharp minimum at lag **960 s**, median
  absolute error $0.128, against $0.707 at lag 0. 2026-09-18 (n=266): minimum at
  960 s, $0.079, against $0.670. The curve is monotone into and out of the
  minimum. 960 s vs 900 s is inside the 60 s sampling grid.

The pipeline adds essentially nothing: `recorded_at − snapshot_ts` is p50 10.4 s,
p90 41.7 s. **The delay is all licence and none of it is ours to fix by polling
faster.**

#### The routes, cheapest first

**Route A — Tradier Brokerage. Vendor fee $0. OPRA fee $0 (absorbed). Status UNVERIFIED.**

> *"Real-time data is available to all Tradier Brokerage account holders for
> US-based stocks and options. If you are not a Tradier Brokerage account
> holder, we are unable to provide you with any real-time data solution."*
> — `https://docs.tradier.com/docs/market-data` **DOCUMENTED**

Plans, from `https://tradier.com/individuals/pricing`: **Lite $0/month**
($0.35/contract), **Pro $10/month** ($0.00/contract), **Pro Plus $35/month**,
all with *"API Access: Included"*; account minimum $0; *"Inactivity Fee
$50/year"*. **No market-data line item exists anywhere in the plan comparison or
the fee schedule** — only regulatory passthroughs (SEC, TAF, ORF). **DOCUMENTED.**

- **(a) vendor fee:** $0 on Lite.
- **(b) OPRA exchange fee:** no separate passthrough; Tradier absorbs the $1.25
  for its own account holders, which is ordinary broker behaviour.
- **(c) professional status:** **NOT ADDRESSED ANYWHERE** in Tradier's public
  documentation or fee schedule. **UNVERIFIED** — needs the subscriber agreement
  or a compliance answer. Do not assume $0 until it is read.

*Fields.* `GET /v1/markets/options/chains?symbol=TSLA&expiration=…&greeks=true`
returns an entire expiry in one call: `symbol` (OCC-21, parseable by
`parse_occ_symbol`), `root_symbol`, `expiration_date`, `option_type`, `strike`,
`bid`, `ask`, **`bidsize`**, **`asksize`**, `last`, `volume`, `open_interest`,
`bid_date` / `ask_date` / `trade_date` (unix seconds), `bidexch`/`askexch`, and a
`greeks` block. **19 of the 23 OptionQuote fields directly.** **DOCUMENTED.**

*The strongest item, and it is the one Tradier under-sells:* `bid_date` and
`ask_date` are **per-side publisher timestamps**. They would let a Tradier
snapshot set `publisher_stamped = True` and carry a **measured** staleness
instead of the hard-coded `assumed_delay_s = 900`. That is the single field this
repo most needs and currently has on **0 rows, ever**.

*Blockers.* Sandbox is 15-min delayed *and has no greeks at all* (their table:
Greeks "Hourly" on Brokerage, "Not Available" on Sandbox) — so evaluating on a
sandbox key tests a strictly degraded product. Rate limits 120 req/min
production, 60 sandbox. Streaming permits one market session at a time. **Their
greeks are ORATS-supplied and refresh "Hourly"** — 4x staler than the quote
delay — so under this repo's provenance rule they are a modelled tier
(`greeks_source = ORATS-hourly`) and must never be recorded as live. The repo
already solves its own greeks, so this is a non-issue. Also **UNVERIFIED and
must be measured before a parser is written:** whether an untraded contract
returns `0` or `null` for `volume`/`open_interest` — Tradier documents no
sentinel, and "unknown is not zero" has already bitten here.

**Route B — Interactive Brokers. Vendor fee $1.50/mo non-pro (waived at $20 commissions). OPRA fee included. Status: registration-based, a personal bot qualifies.**

> `OPRA (US Option Exchanges)(L1) | United States | USD 1.50 | USD 32.75`
> under headers `Non-Pro Fees/month | Pro Fees/month`; footnote 15 *"Includes
> all options exchanges"*; footnote 16 *"For each subscriber the account must
> generate at least USD 20 in commissions per month to have the monthly fee
> waived for all users."*
> — `https://www.interactivebrokers.com/en/pricing/market-data-pricing.php` **DOCUMENTED**

- **(a) vendor fee:** $1.50 non-pro / $32.75 pro.
- **(b) OPRA exchange fee:** **included, not passed through.** IBKR: *"IBKR
  retains 5% - 10% of market data fees to cover administrative costs, with the
  remaining amount paid to the data vendor."* The arithmetic corroborates:
  $1.50 = OPRA's $1.25 + $0.25; $32.75 = $31.50 + $1.25. **DOCUMENTED.**
- **(c) professional status:** IBKR's test is purely registration/employment —
  *"not Registered or qualified with: the SEC, the CFTC, any state securities
  agency, any securities exchange or association … nor Engaged as an 'investment
  advisor' … nor Employed by a bank…"*. **No automation or non-display clause.**
  But: *"By default, all users are classified as Professional Market Data
  users"* — you must self-certify or pay 22x. **DOCUMENTED.**

**The binding constraint is not price, it is throughput.** IBKR meters
concurrent market data lines:

> *"All clients initially receive 100 concurrent lines of real-time market data
> (which can be displayed in TWS or via the API) and always have a minimum of
> 100 lines"*, allocated thereafter as the greater of monthly commissions / 8,
> equity × 100 / $1,000,000, or 100. Quote Boosters are *"USD 30.00 per pack"*
> giving *"100 simultaneous Level I quotes"* each, *"Limit of 10 Quote Booster
> packs per account."* **DOCUMENTED.**

**MEASURED against this bot:** the live TSLA book is **2,293 contracts**, and the
account holds $1,000, so the formula yields exactly 100 lines. $1.50 buys
real-time OPRA on **~99 of 2,293 contracts — 4.3% of the book**. The self-serve
ceiling is 1,100 lines at **$301.50/month** (48% coverage), dearer than
Databento's $199 for the whole feed. Above 1,100 IBKR's own table says *"special
offer"* — unpublished, sales conversation. Full-chain coverage by formula needs
~$18,344/month in commissions or ~$22.9M equity. **INFERRED arithmetic on
IBKR's published formula.**

Lines gate *concurrency*, not coverage — a 2,293-contract chain can be swept in
21 batches of 100 with `cancelMktData` between them — but the API accepts *"up
to fifty messages per second"*, so a full sweep is ~46 s of request messages
alone against a 60-second budget. **INFERRED, not measured.**

*Fields.* Sizes are supplied (ticks 0 and 3) — the exact hole Nasdaq leaves.
Per-contract open interest is **not**: tick 22 is *"(Deprecated, not currently
in use)"* and ticks 27/28 give only aggregate call/put OI on the underlying.
Greeks and IV come from tick 13 *"Model Option Computation"* — IBKR-modelled,
not OPRA-carried. **There is no publisher quote timestamp**: the only timestamp
is tick 45, *"Time of the last trade"*. So `publisher_stamped` stays False and
`quoted_at` stays local receipt — the same honesty gap the repo has today,
bounded at 100 ms instead of 900 s. Options L1 is also *"aggregated snapshots
taken at intra-second intervals"* at 100 ms, and *"Real time tick-by-tick data is
currently not available for options."* **DOCUMENTED.**

*Blockers.* A funded account with ≥ USD 500 equity (*"Trading accounts with less
than USD 500 in equity will have their market data turned off"*), two mandatory
API compliance questionnaires, and **a resident TWS or IB Gateway process plus a
socket client** — `grep` finds zero `ibapi`/`ib_async`/`ib_insync` anywhere in
`src/`, `tests/` or `pyproject.toml`. A second always-on local daemon, inside a
bot whose supervision rule is *"a clean exit is a failure."* **MEASURED.**

**Route C — marketdata.app. Vendor fee $30/mo annual or $75/mo monthly. OPRA fee bundled. Status non-pro only, with a documented self-contradiction.**

> *"OPRA Entitlement — Data Type: Options quotes and trades … **Plan
> Requirement: Paid Trader plan or above**"* — `https://www.marketdata.app/docs/account/entitlements/`
> Trader card: *"$ 75 | $30 | / month · Annual commitment required. $75 when
> paid monthly"*, *"100,000 Daily API Credits"*, licence *"Internal Use"*.
> Comparison table: *"Real-time options data — Available on the Trader plan and
> above for users who qualify as non-professionals."* **DOCUMENTED.**

Entry is **Trader, not Quant**. Quant at $125/month buys **throughput only** —
their own docs head the section *"Quant — Same freshness profile as Trader"*;
the difference is 10,000 credits/minute with no daily cap versus 100,000/day.

- **(a) vendor fee:** $30 annual / $75 monthly (Trader); $125 (Quant).
- **(b) OPRA exchange fee:** bundled — *"These plans include exchange fees only
  for non-professional use"* and *"non-professionals can use API plans without
  paying non-display use fees."* **DOCUMENTED.**
- **(c) professional status:** **the vendor contradicts itself.** Their FAQ: *"As
  long as you are trading your own account, the frequency of your trades does
  not impact your non-professional status."* Their "Key criteria" section lists
  *"algorithmic trading"* under professional classification. Per this repo's
  rule, the contradiction is recorded and must be settled in writing before
  paying. Hard disqualifiers that **do** apply: *"a LLC is not a natural person
  and therefore will always be classified as professional data user"*; paying
  from a business account or requesting a company-name invoice reclassifies you;
  and *"Will you access the data from a work location (as opposed to your
  home)?"* must be No. Misclassification means *"Exchange fees will be assessed
  retroactively from the date of the incorrect certification."* **DOCUMENTED.**

*Credits are per option symbol.* Their own example: SPX's 22,718 contracts cost
22,718 credits live, 1 credit cached. **MEASURED arithmetic** against this bot's
2,293-contract book: 100,000 / 2,293 = **43.6 full chain pulls/day** — the
budget dies ~44 minutes into the session at a 60 s cadence. Two documented
escapes: filter server-side (`delta`, `strikeLimit`, `minOpenInterest`,
`maxAsk`, `dte` — a near-exact match for this repo's "apply hard constraints
before scoring" rule; a 50-contract band is 21,793 credits/day, 22% of cap), or
use `mode=cached` at *"1 credit per request, regardless of the number of
symbols"* with `maxage` bounding staleness and a free 204 on cache-miss — but
*"Data freshness is not guaranteed."*

*Fields.* 18 of 23, **including `bidSize`/`askSize`** and an `updated` timestamp.
Two gaps: there is **no per-contract last-trade timestamp** (`last_trade_at`
must be None), and `updated` is documented as *"the date and time of this quote
snapshot"* — a vendor capture stamp, **not an OPRA publisher stamp**, so
`publisher_stamped` cannot be set True from it. **UNVERIFIED** whether a
publisher stamp is obtainable; one sales question. Also disqualifying for
backtests: *"on any request that includes the `date` parameter these columns
[iv, delta, gamma, theta, vega] are returned as null, on every plan."*

*Two repo-specific facts.* **MEASURED:** `MARKETDATA_API_TOKEN` (59 chars) and
`TBOT_ALLOW_MARKETDATA=1` are already in `.env`, `api.marketdata.app/robots.txt`
has no wildcard block and names `anthropic-ai` with `Allow: /`, and the account's
current entitlement header reads **`"OPRA data delayed 15 minutes"`** — the same
900 s the bot already has free. And `grep -ril marketdata src/ tests/ scripts/`
returns **zero files**: the token has no reader. This is not a drop-in; it is a
new client, though a plain-REST one.

*Also documented and worth knowing:* real-time cannot be trialled — *"Real-time
data is the only feature not included in our free trial, due to exchange
regulations"* — the only evaluation path is a paid month against their stated
two-week refund. And single-IP: *"Only one device is permitted"*, 403 with a
5-minute auto-clearing block if two IPs alternate.

**Route D — Alpaca. Vendor fee $99/mo. OPRA fee and professional status NOT PUBLISHED.**

> `alpaca.markets/data`: Free `$0/mo` → US Options (Opra) *"Yes, indicative"*;
> Algo Trader Plus `$99/mo` → *"Yes, real-time"*. Docs options table:
> *"Indicative Pricing Feed"* vs *"OPRA Feed"*. **DOCUMENTED.**

The one route that would close the `publisher_stamped` gap outright: the option
quote schema is `T, S, t, bx, bp, bs, ax, ap, as, c` where `t` is *"RFC-3339
formatted timestamp with nanosecond precision"* — **sizes and a genuine
publisher stamp**. The REST option-chain endpoint returns per contract, in one
call, `latestQuote`, `latestTrade`, `greeks`, `impliedVolatility` and
`dailyBar` — ~18 of 23 fields. Open interest is on the *Trading* API:
`GET /v2/options/contracts` carries `open_interest` **and `open_interest_date`**,
which is the honest provenance shape this repo wants. **DOCUMENTED.**

- **(a) vendor fee:** $99/month (Trading API; the **Broker API** is a different
  product at +$1,000/month — do not conflate them).
- **(b) OPRA exchange fee:** **NOT STATED ANYWHERE.** Checked `alpaca.markets/data`,
  `docs/about-market-data-api`, the market-data FAQ and the options-trading docs:
  zero occurrences of "exchange fee". **UNVERIFIED** — $99 cannot be certified as
  all-in from documents.
- **(c) professional status:** **NOT STATED ANYWHERE** on any of those four
  pages. For an individual running automated non-display consumption this is the
  largest unpriced risk in the route. **UNVERIFIED.**

*Blockers.* Greeks and IV are *"calculated via Black-Scholes"* by Alpaca — a
modelled tier that must be provenance-tagged, never blended. The OPRA websocket
is capped at **1000 quote subscriptions** on this tier while the marketing page
advertises *"Unlimited symbols"* — **the vendor contradicts itself**; settle it
empirically or with support. Options history begins February 2024. The stream is
msgpack-only, but `alpaca-py`'s `OptionDataStream` handles that, and the REST
path is plain JSON — so this is **not** a bespoke-client problem.

**Benchmark — Databento $199/month.** *"Standard Plan — $199/Month"*, *"No
license fees"*, personal use, *"Up to 2 devices"*. **DOCUMENTED.** Still the
reference point, and still the wrong buy for this repo: the key is valid but
carries no live licence, and there is no live gateway client, no CRAM handshake
and no DBN decoder. Note also that *"License fees included"* is scoped to
**display** use on up to 2 devices; see §3.0 for why non-display is nonetheless
$0 here.

### 3.2 `bid_size` / `ask_size` — 0.00% on the source that wins 89% of cycles

This is the most under-rated gap in the table, and the cheapest to close.

**MEASURED:** Nasdaq publishes no sizes at all, so 1,517,146 of 1,712,720 stored
rows carry `bid_size = None`. That is correct behaviour under "unknown is not
zero" — but it means `simulator.py:211`'s displayed-size cap and
`intraday_exit_replay.py:913`'s size gate are inoperative on the book the bot
actually trades.

Three of the four routes above supply sizes (**Tradier `bidsize`/`asksize`,
IBKR ticks 0/3, Alpaca `bs`/`as`, marketdata.app `bidSize`/`askSize`**). And one
fix is **free and already half-built**: Cboe's JSON carries per-contract
`bid_size` and `ask_size` and `chain.py:1000-1001` already parses them —
100% coverage on every cboe row. The obstacle is that `cboe_delayed` currently
loses routing (61% quality vs Nasdaq's 71%, and 3.1 h stale tonight), and
overlaying Cboe sizes onto a Nasdaq book is a cross-vendor mix that CLAUDE.md
warns about. That is a design decision with its own test, not a free win — but
it costs $0 and is worth pricing against a subscription.

### 3.3 `open_interest` — there is no better source at any price

**Say it plainly: this one cannot be bought.**

The T-1 prior survives every test. Confirmed at larger sample than the stated
ground truth: across 2026-09-16..19, comparing each snapshot to the next inside
09:30–16:00 ET, **461,298 consecutive RTH pairs across 2,041 series, open
interest changed 0 times (0.0000%)**. On the same pairs, volume changed on
19.38%, bid/ask on 56.06%, `underlying_last` on 84.39%. **MEASURED.**

The reason is structural, and the earlier explanation in this project was
subtly wrong. It is *not* that open/close intent is unobtainable — Cboe sells
recorded, clearing-member-marked open/close intent intraday. It is that **open
interest is a netted cleared-position figure that exists only after OCC's
overnight cycle.**

The decisive quote is from the one product that could plausibly beat this. Cboe
Open-Close Volume Summary categorises *"every trade by participant type
(customer, professional customer, broker-dealer, market maker), action
(buy/sell), and position (open/close)"* in *"End-of-day … 10-minute snapshots …
1-minute snapshots"* — and then:

> *"Open interest is included in EOD summaries only. **Intraday feeds (1-minute
> and 10-minute) exclude open interest fields.**"*
> — `https://datashop.cboe.com/cboe-options-open-close-volume-summary` **DOCUMENTED**

Prices, quoted verbatim from the SEC rule filing (SR-CboeBZX-2025-151 Exhibit 5,
*"Cboe U.S. Option Fee Schedules / BZX Options / Effective December 3, 2025"*):
*"End-of-Day Subscription $500 per month"*; *"Ten-Minute Intraday Subscription
$1,500 per month or $18,000 per year"*; *"One-Minute Intraday Subscription
$6,000 per month or $72,000 per year"* — **and that fee schedule is per
exchange**; C1, C2 and EDGX file separately, and the four Cboe venues are not the
whole tape. **DOCUMENTED.**

So the largest US options exchange operator, at $6,000/month **per exchange**,
sells you marked volume and explicitly withholds open interest. Anything derived
from it is **MODELLED** and under this repo's provenance rule would have to live
in a separately labelled field with `open_interest_known` left honest — never in
`OptionQuote.open_interest`.

**Recommendation: do not buy. Keep the T-1 figure and keep saying it is T-1.**
The flow factor already reads 0.95 off free T-1 OI (`/api/blockers`: *"volume is
20.0x open interest, 6.7x the usual at 1d — heavy fresh positioning"*), and the
binding constraint is news, not OI.

One honest correction while here: `gex_levels` carries `oi_asof` on only 13 of
6,111 rows (99.79% NULL), and the live GEX is currently computed off
`oi_asof: 2026-09-17` — **T-2**, not T-1, because of the weekend. The
assumptions block already says so to the operator, which is the right behaviour.

### 3.4 `iv`, `delta`, `gamma`, `theta`, `vega` — derived, so they inherit

None of these is a sourcing problem. Every one is computed here from the quoted
mid and the parity spot, both 900 s old, so **the greek is 900 s old** and
nothing but a fresher book changes that. Buying vendor greeks makes it worse,
not better, on every route surveyed: Tradier's are ORATS at **hourly** refresh;
IBKR's and Alpaca's are the vendor's own model output. Under *"modelled prices
must never be quoted as recorded ones"*, all three are a separate tier.

One real internal inconsistency, recorded rather than smoothed over:
`nasdaq_chain._build` computes `years_to_expiry` at `snapshot_ts`, which
**equals `ingest_ts`** (measured 0.0 s on all 2,654 snapshots), while the prices
it solves from are 900 s old. The tenor is struck fifteen minutes after the
prices. **MEASURED.** Immaterial in dollars at these tenors; wrong in principle.

### 3.5 The risk-free rate — already fresh enough, by a factor of ten thousand

Do nothing. The repo's own live measurement (`src/tbot/data/rates.py`,
2026-09-10, 1,989 quotes across 12 expiries, the 142 contracts 7–45 DTE within
5% of spot): with solve and price on one rate, theoretical value reproduces the
book's own mid to *"a median of $0.0000 per contract, at most $0.0001"*, and the
**level** of the rate between 4.00% and 3.81% moves the price *"$0.0001 per
contract … and not one accept/refuse decision or limit tick moved."* By
contrast the **mismatch** — solve at the curve, price back at a constant — costs
*"a median of $1.6762 per contract, up to $4.7466."* **DOCUMENTED.** Four orders
of magnitude apart. The level is irrelevant; the consistency is what matters,
and it is already enforced on the snapshot.

One correctable falsehood in the code, worth 30 minutes and $0: `rates.py`, its
`TreasuryRates` and `refresh_rates` docstrings, and `app.py:409-412` all assert
the curve is fetched *"at most twice per Eastern calendar date"* — and that is
the stated justification for bypassing the Fetcher's per-host breaker. **MEASURED
from `logs/tbot.err.log`: 6 requests on 2026-09-19, 23 on 09-18, 20 and 16 on
earlier days, 97 in the window.** The throttle key is per-`TreasuryRates`-instance
and nothing persists it across restarts, so every process start re-fetches. The
test at `tests/test_rates.py:333` asserts the bound *inside one object* and
passes regardless. Harm is small (robots permits it, no crawl-delay), but a false
bound asserted as a safety argument should be corrected or made real.

### 3.6 The exchange calendar — verified, one exposure

`pandas_market_calendars` 5.4.0 is a pinned wheel, not a feed. **MEASURED live:**
2026 has 251 trading days, **exactly two 13:00 ET early closes** (2026-11-27 and
2026-12-24), **July 3 2026 is a full closure**, 10 weekday holidays. Both
CLAUDE.md claims check out. The one real staleness exposure: an ad-hoc closure
announced after this wheel was built cannot appear until the package is upgraded
(the schedule does carry historical ad-hoc closures retrospectively — 2025-01-09
and 2018-12-05 are both absent). No purchase fixes this; a dependency bump does.

---

### 3.7 THE NEWS FEED — the binding constraint, and the most valuable finding here

> Read this section before deciding anything about options data. News is what
> stops the bot trading. Options freshness is not, has never been, and will not
> be. Everything above buys better exits; only this buys entries.

**Live right now** (`/api/blockers`, weekend values): `current_best: 0.086`
against `threshold: 0.4`, `binding_factor: "news"`, components
`R 0.60 · C 0.36 · D 0.5608`, `origin_count: 1`. The capping term is named by
the bot itself: *"corroboration … needs a second independent outlet on one
story."* And the ceiling over the whole ledger: **best_confidence 0.334 across
598 recorded clusters** — nothing has ever cleared 0.40. **MEASURED.**

#### Finding 1 — ten weighted sources have no fetcher, and three of them are tier-one

`src/tbot/data/news.py:160` declares:

```python
TIER1 = frozenset({"sec_edgar", "nasdaq_halts", "fred", "nhtsa"})
```

and `score_cluster` short-circuits corroboration to `C = 1.0` for any tier-one
item (news.py:679-680) — the **only** path to C = 1.0 from a single origin. The
bot advertises this to its own operator, verbatim in `/api/blockers` tonight:

> *"Only a tier-one item (fred, nasdaq_halts, nhtsa, sec_edgar) reaches
> corroboration 1.0 from a single origin."*

**MEASURED:** the registry in `sources.py` declares 23 specs — `benzinga,
bing_news, cboe_delayed, cleantechnica, cnbc, electrek, globe_newswire,
google_news, inside_evs, investing_com, marketwatch, motley_fool, nasdaq_tsla,
not_a_tesla_app, pr_newswire, reuters_business, sec_edgar, seeking_alpha,
stocktwits, teslarati, yahoo_chain, yahoo_finance, yahoo_topstories`. **`fred`,
`nasdaq_halts` and `nhtsa` are not among them.** The store agrees: 16,641
`news_item` rows across 16 sources, and **zero** from any of the three.

The defect is wider than the tier-one three. Ten names carry a published weight
in `SOURCE_RELIABILITY` with no spec, no poller, no `source_health` row and no
`news_item` row: `alpaca_news, business_wire, fred, gdelt, nasdaq_halts,
nasdaq_rss, nhtsa, polymarket, reddit, x_syndication`. Same pattern again in
config: `source_alpaca_enabled: True` (config.py:902) with no Alpaca client
anywhere in `src/tbot/data/`.

This is this repo's own rule failing: *"A component that is built, tested and
never called is not a feature."* Except here it was never built — only
advertised. **This is also a rediscovery, not news: it is already recorded in
`docs/VALIDATION-end-to-end.md` §3.2.4, `docs/SETUP.md:35`, `docs/PENDING.md:25`
and `docs/STATUS-BOARD.md:104`.** What is new is that it is still true.

#### Finding 2 — the one tier-one source that works is on a disallowed path, and filtered to 1% of the filings

`sources.py:205` fetches:

```
https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0001318605&type=8-K&...&output=atom
```

`sec.gov/robots.txt` (fetched, HTTP 200) contains `Disallow: /cgi-bin`, and
separately `Allow: /Archives/edgar/data`. **That is a standing violation of this
repo's own "Terms of service are respected" rule, on the single source carrying
tier-one status.** **MEASURED.**

The compliant replacement answers cleanly: `https://data.sec.gov/submissions/CIK0001318605.json`
→ HTTP 200, 162 KB, 0.23–0.31 s, no key, every form with an `acceptanceDateTime`.
`data.sec.gov` serves no robots.txt (404, S3 `NoSuchKey`). **But absence of a
file is not permission**: SEC's EDGAR APIs page states *"Automated access must
comply with SEC.gov's Privacy and Security Policy"*, and their access page sets
*"Current max request rate: 10 requests/second"* and *"Please declare your user
agent in request headers."* Polling one JSON endpoint at `min_interval_s = 1.0`
with a declared UA sits inside those terms. **DOCUMENTED.**

**This is not a one-URL change.** `parse_rss` is `ET.fromstring` over RSS/Atom;
the submissions API is columnar JSON, and `parse_rss(submissions.json)` returns
**0 items** — a URL-only swap silently zeroes the only working tier-one feed.
The work is a JSON parser, synthesised titles (the JSON has no title field), URL
assembly from `accessionNumber`/`primaryDocument`, `published_ts` from
`acceptanceDateTime`, and a rewritten `expected_gap_s`. **MEASURED.**

**And the form filter must be widened carefully, not dropped.** 91 filings landed
under Tesla's CIK in the trailing 365 days, but Tesla-the-registrant filed only
about 48 of them: 11 `PX14A6G` are third-party activist exempt solicitations
(two literally titled *"BOWYER RESEARCH - PX14A6G"*), 5 `SCHEDULE 13G/13G-A` are
institutional holders, 27 `Form 4`/`144` are individual insiders. Handing those
reliability 1.00 **and** corroboration 1.00 because they share a CIK is
reliability laundering. The defensible allowlist is the registrant's own
market-moving forms — **8-K (9), 10-Q (3), 10-K (1), 10-K/A (1) = 14 a year**
against today's 9. A 1.4x lift, not 10x. **MEASURED.**

#### Finding 3 — the cold shower, and the reason not to over-promise

Tesla times its filings out of the session. Over three years, **33 of 319
filings were accepted inside 09:30–16:00 ET (10%)**, and **2 of 32 8-Ks**
(0.7/year). The last-365-day acceptance histogram peaks after the bell: 16:00 →
24, 17:00 → 25, against 1 at 10:00 and 1 at 12:00. **MEASURED.**

So the full widening takes in-RTH tier-one items from roughly 0.7/year to
roughly 11/year — on the order of **16 tradeable hours a year** at the
90-minute `FILING_8K` half-life. It raises the ceiling. It does not make the bot
trade often, and refusing to promise more than that is the correct outcome at
this sample size.

#### Finding 4 — corroboration is a coverage problem, not an arithmetic one

`score_cluster` computes `C = 1 − Π(1 − 0.6·r)` over distinct origins. Today's
binding cluster is single-origin at R = 0.60, so C = 0.6 × 0.60 = **0.36**
exactly. Add one distinct origin at 0.70 → C = 0.629; at 0.80 → 0.667. Three
0.85 origins → C = 0.852, R·C = 0.724, which **clears 0.40 for 5.14 hours** at
the 6 h half-life — longer than a tier-one 8-K, which clears it for only 1.98 h
on its 5,400 s half-life. **MEASURED from the scoring code.**

So the frequent claim that "only tier-one changes the score" is false; what is
true is that **only tier-one can clear the bar from one origin**. The reason
`pr_newswire` and `globe_newswire` (both already enabled at 0.85) never clear it
is coverage, not arithmetic: `pr_newswire` returned 157 items with **zero**
Tesla-relevant, because it is an unfiltered all-industries RSS firehose. A
symbol-filtered API (`symbols=TSLA`) is exactly the coverage fix an RSS firehose
cannot perform.

#### What to do, and what not to do

| Action | Cost | Effect |
|---|---|---|
| Port `sec_edgar` to `data.sec.gov` + a registrant-form allowlist | **$0** | Fixes a live robots violation; ~14 tier-one items/yr vs ~12 |
| Wire `nhtsa` (`api.nhtsa.gov/recalls/recallsByVehicle`, HTTP 200, no key, 0.2 s) | **$0** | Fires on a TSLA-specific event at C = 1.0. Needs make+model+modelYear together — `?make=tesla` alone returns HTTP 400 with `Count:0` and the message *"Results returned successfully"*, a silent-empty trap |
| Wire `nasdaq_halts` | **$0** | Feed is live and healthy: 10 consecutive requests returned HTTP 200, 17,475 bytes, 13 items, 0.10–0.23 s. **No robots.txt is served** (302 → "File Not Found"); it is governed by a separate Terms & Conditions PDF that is not text-extractable → **ToS UNVERIFIED** |
| **Do NOT wire `fred` as tier-one** | — | At R = 1.00 with C forced to 1.0, a routine CPI or FOMC print would clear the bar and fire a TSLA options trade **on a story with no TSLA content** |
| **Do NOT build `alpaca_news`** | — | R = 0.80 ceilings at 0.384 single-origin against a 0.566 requirement; its free feed is **Benzinga-supplied** and `benzinga` already has a spec at `sources.py:252`, so EC-93 would count it as one confirmation — raising an existing origin's weight, not adding an origin |

**Paid news does not confer tier-one status.** Tier-one is membership in a
`frozenset` in our own code, keyed on publisher identity. A paid wire is a faster
*general* outlet: it raises C through the multi-origin product — real, and worth
having — but never to 1.0. And the cheapest paid news is cheaper than assumed:
**Alpaca's News API (Benzinga-supplied) is $0**, not $99. Their own launch page:
*"News API is currently available for free with rate limits determined by
current Market Data API subscription plans; 200 calls per minute for Free plans."*
**DOCUMENTED**, with the caveat that the page is a 2022 *"limited-time beta"*
notice warning *"there may be additional pricing changes."* Benzinga Pro's own
prices could not be read live (Cloudflare 403 today) but are verbatim in the
2026-08-06 Wayback capture of their own page and stable across three captures
over eight months: **Basic $37/mo, Streamlined $147/mo, Essential $197/mo
($1,997/year)**.

---

## 4. The scraping verdict

### The straight answer: no

**There is no publicly scrapeable source of genuinely real-time US option
quotes**, and the reason is structural rather than accidental. OPRA's own fee
schedule makes 15 minutes the **price boundary**: delayed data is exempt from
usage-based and device-based fees (*"All inquiries are counted … except that
requests for 'delayed' and 'historical' OPRA Data are not counted"*), so every
free site sits exactly where the meter stops. **DOCUMENTED.**

The strongest single piece of evidence: **Cboe — the largest US options exchange
operator — publishes its own public TSLA quotes under a URL path and page title
that say "Delayed."** `https://www.cboe.com/delayed_quotes/tsla/quote_table`
returns HTTP 200 with `<title>TSLA - Delayed Quotes</title>`; the JSON this bot
already consumes is at `cdn.cboe.com/api/global/**delayed_quotes**/options/TSLA.json`.
If any venue were going to give away real time on its own listings, it would be
this one. It does not. **MEASURED.**

### What each candidate actually is

All **MEASURED** tonight with a declared user agent:

| Site | Permission | Real time? |
|---|---|---|
| **api.nasdaq.com** | `User-agent: * / Disallow: /` — blanket | No. And **new since the last wave**: `www.nasdaq.com/robots.txt` line 78 disallows `/market-activity/*/option-chain/call-put-options/*` — the option-chain path **on the public site too**. The mitigating argument in `nasdaq_chain.py`'s docstring (that www permits the rest of the site) no longer holds for this part of it. **This is the bot's live primary chain source right now.** An operator call, not a code fix |
| **query1/query2/feeds.finance.yahoo.com** | `User-agent: * / Disallow: /` — blanket, all three, HTTP 200 | No |
| **marketwatch.com / bigcharts** | Prose at the top of robots.txt: *"NOTICE: Collection of content and other data on https://www.marketwatch.com/ through automated means is prohibited unless you have express written permission from Dow Jones & Company, Inc."* then `Disallow: /`. BigCharts 301s to the same file | No |
| **tradingview.com** | Permits most of the site; singles out `Disallow: /options/volatility/` and `Disallow: /options/chain/` by name | No |
| **barchart.com** | robots.txt is permissive — **which is exactly why robots.txt alone is not the test**. HTTP 202 with 0 bytes on the options page; 202 with *"we need to verify that you're not a robot"* on its own `/terms` page. Defeating a live technical control is this repo's stated line (it rejected Stooq for it) | No — and already measured **worse** than baseline: OI once daily ~09:50 ET, quotes 25–30 min behind |
| **marketchameleon.com** | HTTP 200 carrying an Access Denied page whose table reads: *"Using web automation or a non-standard web browser such as a crawler — This is prohibited under MarketChameleon's Terms of Use."* Note its robots.txt has real rules (`Crawl-Delay: 15`) and does **not** disallow `/Overview/*` — the refusal is entirely edge-level | No |
| **investing.com** | Reachable with HTTP/1.1 + a browser UA (the 403 is a Cloudflare HTTP/2 fingerprint block, not a UA refusal); robots.txt permits `/equities/`. But its own footer says the data is *"delayed"*, it credits **Barchart** as the source, only **6 strikes** are server-rendered, and it carries **no open interest and no sizes**. ToS body is client-rendered and unreadable → **UNVERIFIED** | No — and it is delayed Barchart re-served, minus the OI |
| **finviz.com** | **The exception on permission**: it does serve a free unauthenticated TSLA chain at `/stock?t=TSLA&ty=oc` (JSON in `<script id="route-init-data">`, 25 expiries, 110 contracts on the loaded expiry with bid/ask/OI/IV/greeks), and robots.txt disallows only the screener-export paths, not `/stock`. But its own footer: *"Stock quotes delayed by 1 minute. **Futures and options delayed by 15 minutes.**"* Elite at $39.50/mo does **not** lift it — the comparison row reads *"Stock quote data \| Delayed \| Real-time"*, scoped to stock. No sizes, no `occ_symbol`, no quote timestamp, `averageVolume` published as **0 on 110 of 110 contracts**, terms page 404s, and the page runs active automation detection | No |
| **stocktwits / bigcharts / Reddit** | — | Carry no option chain at all |

**Seven of nine forbid or actively block automated access. Zero of nine show
real-time quotes.**

### The accuracy comparison — which is the operator's actual bar

*"Scraping is fine, but it has to be accurate."* Even where scraping is
permitted (Finviz), it fails that bar on four counts, and each one maps to a rule
this repo has already paid for:

**1. Provenance.** Of the 23 `OptionQuote` fields, a scraped page can supply
prices but cannot honestly supply `field_sources`, `quoted_at` or
`publisher_stamped`. The repo's own history makes this concrete: `nasdaq_chain`
writes `--` for unknown volume on 36.8% of quoted rows and unknown OI on 28.9%,
and the system only survives that because the parser maps `--` to `None` and
sets `volume_known = False`. A scraper reading a rendered dash or a blank cell
has no way to distinguish *zero* from *not published* — "unknown is not zero"
failing at the source. Finviz demonstrates the failure live: `averageVolume` is
published as **0 on every one of 110 contracts**, and 9 carry a
`"2000-01-01T00:00:00"` never-traded sentinel. **MEASURED.**

**2. Publisher timestamp.** No scraped page carries one. So the trade is a
*measured* delay for an *unmeasurable* one — which is a downgrade. The bot
already has `age_is_measured = 0` on all 6,111 chain snapshots it has ever taken;
a scraper adds a second unmeasured hop (render lag plus cache age) on top of the
licence delay, with nothing in the page to size it. And note that even a
well-formed vendor JSON has already cost this project a bug: Cboe ships a
file-level `timestamp` in UTC with no suffix beside a per-contract
`last_trade_time` in US Eastern with no suffix, **in the same file** (EC-33,
`chain.py:868`). An HTML table gives strictly less.

**3. Sizes.** The one field the cost gate and the pessimistic simulator most
need, and the one no scraped chain publishes. Finviz: none. Investing.com: none.
Nasdaq: none.

**4. Silent breakage.** This is the failure mode that matters most, because the
architecture hides it. *"A cycle never raises. A failing stage is recorded and
the loop continues."* The repo has lived exactly this: *"Every history write from
the trading loop failed silently for 44 cycles."* A scraped selector is a
dependency on someone else's markup with no version, no contract and no
deprecation notice — and a parser that starts returning zero rows after a class
rename looks, to a sparse-source health model, exactly like a quiet market.
**DOCUMENTED.**

### The scraping verdict in one sentence

Scraping buys **nothing better than 15 minutes**, is forbidden on seven of nine
candidate hosts, and on the two that permit it trades a declared assumption for
an undeclared one — so it fails the operator's accuracy bar before it fails the
freshness bar. **The honest upgrade path is a licensed feed or nothing.**

---

## 5. The recommendation, in order, with costs

### The frame, before any number

**Real-time data will not make this bot trade, and nothing in this document
claims otherwise.** The score is 0.086–0.13 against a 0.40 bar, binding on
**news**, and perfect data reaches 0.136. The measured ceiling over 598 recorded
clusters is 0.334. Entries are gated by corroboration, not by quote freshness.

**The honest case for real-time options data is BETTER EXITS** — which are the
only thing in this system that has ever earned. And even that case is tempered,
because freshmark already recovers most of it for free. From
`src/tbot/compute/freshmark.py`, scored out of sample against the market's own
later prints in the delta band the risk engine trades (n = 5,663):

```
stale mid     median $30.00   mean $34.74   p90 $67.50
delta-shift   median  $8.11   mean $11.05   p90 $21.75    wins 84.1%
```

*"The share of marks wrong by more than the **entire** $15-46 round-trip
friction budget falls from 30.9% to 2.7%; in the ACT/LEAN band from 37.1% to
1.6%."* And on the decision that costs money: *"wrong stop decisions, six
levels: 4.36% → 0.33% (13x)."* **DOCUMENTED, measured in-repo.**

So a real-time feed is bidding for the residual after freshmark — real, but a
residual. Price it accordingly.

### Order of work

**1. FREE — fix the news path. This is the only item that can move the bar.**

Port `sec_edgar` off the robots-disallowed `/cgi-bin` path to
`data.sec.gov/submissions/CIK0001318605.json` with a JSON parser and a
registrant-form allowlist (8-K, 10-Q, 10-K, 10-K/A). Wire `nhtsa` and
`nasdaq_halts`. Do **not** wire `fred` as tier-one; do **not** build
`alpaca_news`. Guard each with a test named after the mistake, per §3.7.
Cost **$0**. Expect ~14 tier-one items a year, ~11 of them in-session — a
ceiling raise, not a trading machine.

**2. FREE — fix `.env:43`, then re-test the Webull entitlement properly.**

The standing "HTTP 401 on both hosts" result **was never a valid test**.
**MEASURED:** `.env:41` holds the literal placeholder string
`<production data key>` (21 chars), `.env:42` likewise (24 chars), and `.env:43`
carries an inline comment inside the value, so the SDK resolves the host
`api.webull.com%20%20%20%20%20%20` — 30 DNS failures in one log hour with the
market shut. Nothing ever authenticated, so nothing was ever refused. Also, the
recorded `{"error_code":"UNAUTHORIZED"}` is Webull's documented code for
*"Invalid credentials. Please verify your credentials and ensure you are
connecting to the correct environment"* — an entitlement refusal would return
`UNAUTHORIZED_STREAM_DATA` (401) or `MARKET_DATA_NOT_SUBSCRIBED` (403).

But fix it for hygiene, not for hope, because **the entitlement question is
already answered and the answer is no.** Webull's Market Data API Overview,
caution box, verbatim:

> *"Market data subscriptions purchased through the Webull mobile app or desktop
> platform (QT) are independent of OpenAPI. **You need a separate subscription
> specifically enabled for OpenAPI usage.**"*

and the permissions table requires *"OPRA Real-Time **Non-display**"* for US
options — a different licence class from the consumer display subscription the
operator already pays for. **DOCUMENTED.** Its price is not published anywhere
public; it sits behind a login in Webull's Advanced Quotes Center.
**The operator's existing Webull OPRA subscription is worth $0 to the bot.**

**3. FREE — decide the two source-honesty items that cost nothing.**

- **The Nasdaq robots question.** `nasdaq_chain` is the live primary chain
  source, and both `api.nasdaq.com` (blanket) and now the `www.nasdaq.com`
  option-chain path are disallowed. This is an operator call under CLAUDE.md §8,
  not an engineering one, and it is now less arguable than when the module
  docstring was written.
- **Cboe's sizes.** They are free, 100%-covered, and already parsed at
  `chain.py:1000-1001`. Overlaying them onto a Nasdaq book is a cross-vendor mix
  with its own design decision and test — but it is the only $0 route to
  `bid_size`/`ask_size`, which are 0.00% today on 89% of cycles.

**4. $0/month — open a Tradier Brokerage account if a real feed is wanted now.**

The best value on the board, and the best structural fit: one HTTP call per
expiry returns the whole chain with sizes **and per-side publisher timestamps**
(`bid_date`/`ask_date`) — the field that would finally let
`publisher_stamped = True` and replace the hard-coded 900. Plain REST/JSON, no
daemon, no binary protocol, no bespoke client.

- (a) vendor fee **$0** (Lite) / $10 (Pro) — **DOCUMENTED**
- (b) OPRA exchange fee **$0**, absorbed for account holders
- (c) professional status — **UNVERIFIED, and the one thing to settle first**

Before writing a parser, **measure two things**: whether an untraded contract
returns `0` or `null` for `volume`/`open_interest`, and whether Tradier's terms
permit automated non-display consumption. Both are cheap; both have bitten this
project's ancestors.

**5. $30–$75/month — marketdata.app Trader, if a brokerage account is unwanted.**

The cheapest no-brokerage route, the token is already in `.env`, robots is
already cleared, and sizes are already measured on real contracts. Buy **Trader**
(the entry tier for real-time OPRA), not Quant — Quant's extra $95 is throughput,
not freshness, and the server-side `delta`/`maxAsk`/`minOpenInterest` filters
make the credit budget fit at Trader by enforcing this repo's own
"rank only what you can buy" rule at the vendor. Get the non-professional
classification in writing first; their own pages contradict each other on
algorithmic trading.

### What NOT to buy, and why

| Do not buy | Price | Why not |
|---|---|---|
| **Cboe Open-Close intraday** | $1,500/mo (10-min) or **$6,000/mo (1-min) — per exchange** | It **explicitly excludes open interest** on the intraday feeds. Five figures a year to build a MODELLED number this repo's rules forbid putting in `OptionQuote.open_interest`, over a partial tape of unverified TSLA coverage |
| **Anything, for open interest** | any | **There is no better source at any price.** OI is a netted cleared position that exists only after OCC's overnight cycle. Measured zero changes in 461,298 consecutive RTH pairs |
| **IBKR as the chain feed** | $1.50, or $301.50 at the booster ceiling | The $1.50 is real and is the cheapest OPRA anywhere, but it buys **~99 of 2,293 contracts**. Full-chain coverage is unreachable at retail. It also supplies no per-contract OI, no publisher quote timestamp, modelled greeks, and needs a second always-on daemon. **Good for a 20–60 contract watchlist; not for a ChainSnapshot** |
| **Databento at $199** | $199/mo | Genuine and correctly priced — and the most expensive way to buy what Tradier gives for $0. Plus no live client, no CRAM handshake, no DBN decoder in this repo |
| **Massive (ex-Polygon) Starter / Developer** | $29 / $79 | Both are explicitly *"15-minute Delayed Data"* — **the exact delay the bot already has, for money.** Only Options Advanced at $199 is real-time. Note `polygon.io/pricing` now 301s to `massive.com/pricing` |
| **Alpaca at $99** | $99/mo | Technically the best field set (nanosecond publisher stamps, sizes, dated OI) — but it publishes **neither** the OPRA fee treatment **nor** any professional/non-professional language. $99 cannot be certified as all-in. Worth one email; not worth a purchase on today's evidence |
| **ORATS, Intrinio, Cboe All Access, Unusual Whales, dxFeed, FactSet, LSEG, Nasdaq Data Link, QuoteMedia, Finnhub, Twelve Data, EODHD** | $199–$5,100/mo, or unpublished | Variously: 1.5x the price with undisclosed exchange fees (ORATS $299, and its live spot is a **put-call-parity inference** the repo may not ingest as recorded); Enterprise-only with a synthetic-midpoint personal tier (Intrinio); ~$3,200–5,100/mo all-in at **forced professional rates** for a midpoint rather than the NBBO (Cboe All Access); no chain-level quote sizes or quote timestamp (Unusual Whales); a $49/mo OPRA SKU that explicitly lists **"API access"** under *"Subscription does NOT include"* (dxFeed); no retail price published at all (FactSet, LSEG, Nasdaq Data Link, QuoteMedia, Barchart); **no options product whatsoever** (Finnhub — 0 of 116 OpenAPI paths match "option"; Twelve Data — 0 occurrences in 6.2 MB of docs); or end-of-day only (EODHD $29.99) |
| **A paid newswire, for tier-one status** | $37–$197/mo | Tier-one is a `frozenset` in our own code keyed on publisher identity. No purchase confers it. Paid wires raise C through the multi-origin product — worth having, never 1.0 |
| **IEX Cloud** | — | Dead. Retired all API products 31 August 2024 and referred customers to Intrinio. **UNVERIFIED** date (secondary sources only; iexcloud.io serves no first-party page), but the conclusion — do not plan around it — is solid |

### The single-underlying question, answered

There is **no per-symbol real-time OPRA subscription anywhere**, and looking for
one chases a saving that cannot exist. OPRA prices the non-professional **per
user**, with no symbol dimension in the schedule. An underlying-scoped unit does
exist — footnote 5 defines an *"options chain"* as *"last sale, bid/ask, and
related market data for up to all series of put and call options on the same
underlying security or index"* at $0.03 — but only as a **usage meter**, and
footnote 7 caps a nonpro's usage-based fee at $1.25. Below ~42 chain requests a
month that is marginally cheaper; a bot polling one underlying once a minute
would run $245.70/month uncapped and therefore pins to $1.25 on its first
session. **Restricting to TSLA buys nothing at the exchange layer. The
whole-market subscription is the cheap one.** **DOCUMENTED.**

Related and also settled: **you cannot buy trades separately from quotes.** Fee
Schedule footnote 1: *"OPRA's Basic Service includes all last sale and quotation
information pertaining to equity options and index options."* The schedule
contains no last-sale-only product. That split exists for some equity feeds; it
does not exist for OPRA.

---

## 6. What could not be verified, and the question that would settle it

Ordered by how much the answer would change.

| Unknown | Status | The question that settles it |
|---|---|---|
| **Tradier's professional/non-professional treatment of an automated non-display bot** | **UNVERIFIED** — not addressed anywhere in their public docs or fee schedule | Email Tradier compliance: *"I am an individual trading my own account through an automated system on a production token. Am I a non-professional subscriber, and does automated non-display consumption change that?"* This decides whether the best route on the board is $0 or something else |
| **Alpaca's OPRA fee treatment and subscriber status at $99** | **UNVERIFIED** — zero occurrences of "exchange fee" or "professional" across `alpaca.markets/data`, the market-data docs, the FAQ and the options-trading docs | Two questions to Alpaca: *"Is the OPRA exchange/subscriber fee included in the $99, or passed through?"* and *"What subscriber status do you require for an individual running an automated non-display client?"* |
| **Webull's OpenAPI OPRA price** | **UNVERIFIED** — not published anywhere; visible only after a login to the Advanced Quotes Center | One email to `api-support@webull-us.com`, or one login. If it is single-digit dollars Webull becomes the answer; if it is enterprise-priced it is dead. Note the entitlement question itself **is** answered (the consumer subscription does not carry) |
| **marketdata.app's own contradiction on algorithmic trading** | **UNVERIFIED** — their FAQ permits own-account algo trading; their "Key criteria" section lists *"algorithmic trading"* as professional | Their compliance desk, in writing, quoting both passages. Misclassification is retroactive |
| **Whether the trading account is held by a natural person or an entity** | **UNVERIFIED** — I cannot determine this | Ask the operator. An LLC fails OPRA's non-professional test **and** the Category 1 carve-out **and** marketdata.app's stated rule, all independently |
| **Whether `underlying_last_ts` parses in session, and how often** | **UNVERIFIED** — the field is **never persisted** (no column in parquet or `chain_summary`), so there is nothing to count. `app.py:3798` records 291 of 300 in-session polls stamped | Persist the column, or instrument one session. Tonight it is `None` because Nasdaq's `AS OF` line goes date-only outside the session |
| **Whether Cboe's terms permit programmatic use of `cdn.cboe.com/api/global/delayed_quotes`** | **UNVERIFIED** — `cdn.cboe.com` serves **no** robots.txt (S3 AccessDenied); `www.cboe.com` disallows only `/book/` and `/*market_statistics/volume_reports/`; the terms pages are JS-rendered and return no body to curl | A browser-rendered read of Cboe's Terms & Conditions, or a note to Cboe. **A permissive robots.txt is not consent** — this project has already been burned by that inference on three hosts |
| **`nasdaqtrader.com`'s Terms & Conditions for the trade-halt feed** | **UNVERIFIED** — the host serves no robots.txt (302 → "File Not Found"); the governing document is a PDF that is not text-extractable | Read `THRSSFeedTermsCond.pdf` by another means before enabling `nasdaq_halts`. The feed itself is healthy: 10/10 requests returned HTTP 200, 17,475 bytes, 13 items |
| **Schwab, end to end** | **UNVERIFIED** — `developer.schwab.com` renders an empty Angular shell to any unauthenticated fetch; `api.schwabapi.com` answers 401, confirming the API exists and revealing nothing | Register a Schwab developer account and read the terms. **No Schwab figure should be quoted until someone does.** Separately, `schwab-py`'s docs state refresh tokens *"are only good for seven days"* and renewal needs an interactive browser login — a weekly human step in an unattended loop |
| **TSLA's share of options volume on the four Cboe exchanges** | **UNVERIFIED** | Moot given §3.3 — the intraday product excludes OI regardless — but it would be needed before any Cboe-derived estimate could claim coverage |
| **Live latency of anything** | **UNVERIFIED tonight** — the market has been shut since Friday 16:00 ET | Re-measure during RTH. Every in-session figure in this document comes from re-measuring stored books or from the repo's own recorded measurements, and is labelled as such. `age_at_least_s` of 118,089 s against a reported `data_age_s` of 900.0 is the weekend, not a fault |
| **IEX Cloud's retirement date** | **UNVERIFIED** — secondary sources only (Alpha Vantage migration guide, Integrity Research, Tiingo); `iexcloud.io` serves no first-party page | Immaterial. Do not plan around IEX |

### One measurement gap worth naming on its own

`r9_quote_freshness` gates `intent.quote_age_s` against
`max_chain_staleness_s = 1200`, and `quote_age_s` comes from
`ChainSnapshot.quote_age_for()`, which returns `data_age_s` — the **900.0
constant** — for every unstamped row. Every row is unstamped. **So the hard risk
gate has been comparing one constant against another for its whole life, and
would pass a 31-hour-old book.** What bounds the exposure today is the session
gate (`can_submit_order`), not r9. The `_age_at_least_s` floor that catches this
exists **only in the API layer** — `grep` finds it in `web/api.py` and
`web/static/index.html` and nowhere in `risk/`. **MEASURED.**

The one place this could bite inside a session is the first fifteen minutes
after the open, when a 15-minute-delayed book *is by construction* the previous
session's closing book. freshmark has a 30-minute opening warmup; r9 has no
equivalent.

This is the strongest non-monetary argument in the document for a feed with a
publisher timestamp: **not that 900 seconds is too slow, but that the system
cannot currently tell the difference between 900 seconds and 31 hours.**

---

## Appendix — method

- Repo read-only throughout. No file under `src/`, `tests/` or `scripts/` was
  edited. No commits, no service restarts. Scratch confined to `/tmp`.
- Coverage census: `~/.trading-bot/parquet/option_book`, 177 files, 1,712,720
  rows, 2,986 snapshots, dates 2026-09-16..19, read-only.
- Live service queried at `http://127.0.0.1:8787` (`/api/market`,
  `/api/blockers`, `/api/health`, `/api/freshness`), never restarted.
- `~/.trading-bot/tbot.sqlite3` opened `uri=True, mode=ro`.
- No request was made to `databento.com`; `TBOT_ALLOW_DATABENTO` was never set.
- No secret value printed anywhere — presence and character count only.
- OPRA's fee schedule was **downloaded and its text extracted locally** rather
  than summarised: `https://cdn.opraplan.com/documents/OPRA_Fee_Schedule.pdf`,
  HTTP 200, 175,757 bytes, `last-modified: Thu, 26 Feb 2026 19:24:22 GMT`,
  md5 verified against the live ETag. Currency cross-checked against SEC File
  No. OPRA-2025-02, Exhibit I, which leaves the quoted figures unamended.
