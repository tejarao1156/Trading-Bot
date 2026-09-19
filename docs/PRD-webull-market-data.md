# PRD — Webull market data: what it replaces, what it must not, and why

Asked 2026-09-18: *"Can I integrate Webull now? What all changes do I need to
make? What all can we replace — remove all other code."* Then, immediately and
correctly: *"Wait wait. Don't remove. Before removing check if Webull have any
rate limits."*

That instinct is the finding. **Webull cannot replace the chain, and the number
that proves it is a rate limit.**

Every figure below was measured against the live account on 2026-09-18, not
recalled. Nothing in the repository has been modified; one new file exists and
nothing calls it.

---

## 1. The measurements that decide the design

### 1.1 The batch cap is twenty, enforced by the server

    n=1    HTTP 200    140 ms
    n=10   HTTP 200    152 ms
    n=20   HTTP 200    231 ms
    n=25   HTTP 417    ILLEGAL_PARAMETER: "symbols size must be between 1 and 20"

The SDK's own docstring says it too — *"For each request, up to 20 symbols can
be subscribed"* — and the server enforces it with a 417.

### 1.1b Request rate: no limit found, and that is not the same as no limit

Thirty back-to-back snapshot requests against the sandbox:

    30 requests in 4.1 s    =  7.3 req/s
    errors                     0
    latency   min 113   median 136   p90 155   max 175 ms
    drift     first-10 median 141 ms -> last-10 139 ms   (no throttling)

The SDK declares no rate-limit handling anywhere — the single `throttl` match in
its source is boilerplate inside a borrowed Apache licence header.

**Stated precisely, because the difference matters.** Nothing throttled and
nothing errored at 7.3 req/s. That does **not** establish the absence of a
per-minute or per-day quota: a four-second burst cannot see one, and
undocumented quotas usually bind at the daily level. It was also the SANDBOX;
production limits may differ.

Deliberately not probed further. Establishing a daily quota means trying to trip
it on the operator's live account, which is a real risk taken for a design that
is not being built.

It does not bind the design that IS being built:

    supplement  (1 request per cycle)      ~1,440 requests/day
    replace the chain (111 per cycle)    ~160,000 requests/day

The supplement is roughly one-hundredth of the load, so no plausible quota
reaches it — a second reason not to replace the chain, independent of the 25.6
seconds of cycle budget it would consume.

### 1.2 The chain is 2,212 contracts

    chain contracts in the live snapshot     2,212
    at 20 per request                          111 requests per cycle
    at 231 ms each, serial                    25.6 s of a 60 s cycle budget

**111 requests a minute, sustained, all session, to replace a source that
answers in one request today.** Against a repository whose rules already record
what happens when one slow source eats the cycle: *"8 of 22 live cycles took 601
seconds against a 60-second budget, the dashboard reported the bot as not
running, and the chain, the news and every decision waited on one blog."*

That is the whole answer to "what can we replace": **the chain, no.**

### 1.3 What the free tier actually returns

One contract, `TSLA260921C00370000`, HTTP 200 from `api.sandbox.webull.com`:

    bid 1.40 / ask 1.42        bid_size 1 / ask_size 2
    delta 0.2627  gamma 0.037  theta -0.5023  vega 0.1079  imp_vol 0.2663
    open_interest 3270         quote_time 1789761599000    delay_minutes 15

Against the bot's own chain for the same contract at the same instant:

    | field          | Webull | bot's chain |
    |----------------|--------|-------------|
    | premium        | 1.41   | 1.41        |
    | delta          | 0.2627 | 0.2685      |
    | IV             | 0.2663 | 0.2718      |
    | open interest  | 3270   | 3270        |
    | bid/ask size   | 1 / 2  | **absent**  |

It agrees. That matters: a source that disagrees needs settling before it can be
trusted, and this one does not. One of the bot's own 370-strike rows came back
`delta 0.0, iv 0.0` — a gap Webull fills.

### 1.4 Production is a locked door, and that is the good news

    api.webull.com          HTTP 401 UNAUTHORIZED — "Invalid credentials...
                            ensure you are connecting to the correct environment"
    data-api.webull.com     connect timeout, no response
    quotes-api.webull.com   does not resolve

The sandbox keys cannot reach production, so **there is no accidental real-money
path today**. But it also means real-time data needs *production* credentials,
and those reach `api.webull.com` — which is the real-money order host.

**An earlier plan recorded `data-api.webull.com` as a quotes-only host** so that
production keys could be confined somewhere harmless. **That host does not
work.** Production quotes and production orders share one endpoint. The
confinement cannot be done by hostname. It has to be done in code.

### 1.5 Delay is still 15, and tonight could not have proved otherwise

`delay_minutes: 15`. The entitlement is not active. But `quote_time` read
**15:59:59 ET** — the closing print — because the market was shut, so tonight's
probe **cannot distinguish a 15-minute delay from real time**. The 15 → 0 test
must be run during market hours. Anyone reporting otherwise from an evening
probe is reading a closing auction.

### 1.6 There is no way to ask what this account is entitled to

    /app/subscriptions/list      HTTP 404

Verified twice on 2026-09-18, the second time with the SDK's own
`GetAppSubscriptions()` constructed correctly, so the 404 is the endpoint and
not the call. **The only entitlement test is to enable the subscription and read
`delay_minutes`**, which both the snapshot and the bars endpoint declare on every
response.

**The risk to weigh before paying, stated plainly.** The credentials point at
`api.sandbox.webull.com`. A sandbox is a simulated environment and it reports
`delay_minutes: 15` on everything. It is entirely possible that it reports 15
regardless of what is bought, in which case the subscription buys nothing for
this bot and there is no way to find out except by paying.

Two questions for Webull support, which cost nothing and settle it:

1. Does **OpenAPI** market data honour the consumer OPRA Real-Time subscription,
   or does API access carry its own entitlement?
2. Does it apply to `api.sandbox.webull.com`, or only to production?

If either answer is "no", the $2.99 buys nothing here.

### 1.7 One-minute option bars work, free, today

`get_option_history_bars` returns HTTP 200 on the free tier, batched, up to
1,200 bars per request:

    TSLA260921C00370000
      19:59:00Z  o 1.50  c 1.42  h 1.52  l 1.39  vol 371
      19:58:00Z  o 1.48  c 1.53  h 1.56  l 1.45  vol 144
      19:57:00Z  o 1.53  c 1.47  h 1.60  l 1.47  vol 340

`REQUIREMENTS.md` lists E4, "every-1-minute option data", as **BLOCKED on E3**.
It is not blocked. It is available now, at no cost, delayed fifteen minutes --
and a fifteen-minute delay is irrelevant to the thing E4 was wanted for, which
is measurement and backtesting rather than execution. Supported timespans are
`M1, M5, M15, M30, M60, M120, M240, D, W, M, Y` (lowercase is refused with a
417).

**Operational note.** The SDK logs the entire signed request, headers included,
whenever a call errors -- which puts `x-app-key` in the output. It did so once
here before this was noticed. Silence `webull`, `webull.core` and
`webull.core.client` before any probe, as `broker/webull.py` already does in
`_silence_sdk_logging`, and treat any key that reached a log as needing
rotation.

---

## 2. What is replaced, what is supplemented, what is untouched

| source | today | Webull can | verdict |
|---|---|---|---|
| option chain (yahoo / cboe / nasdaq) | full chain, one request | 20 contracts/request → 111 requests | **cannot replace** |
| quote sizes | **nothing publishes them** | `bid_size` / `ask_size` | **new capability** |
| quote timestamp | assumed, never measured | real `quote_time` | **new capability** |
| greeks / open interest | present, with gaps | present, agrees | supplement only |
| underlying spot | pyth + stockanalysis, agree to **$0.0076** sub-second | equity quotes | **no case at all** |
| news | ~19 RSS feeds | nothing | not applicable |
| Databento | historical only, $1.96 of $100 | nothing historical | orthogonal |

**Nothing is decommissioned. Nothing is removed.** The repository rule is
explicit and was paid for:

> *"No single point of failure. Every component has a defined degraded mode."*
> *"A source that answers is not a source that is usable. Six minutes into a
> session one provider returned 52 usable quotes out of 1,005 while another
> returned 4,516 out of 4,854. Choose between alternatives by measured quality
> every cycle, never by position in a list."*

Webull becomes a **fourth** source the router may prefer on measured quality, not
a replacement for three. Had the second source been deleted on the day of that
measurement, the session would have been unusable.

---

## 3. The shape that works: supplement the candidates, not the chain

The bot does not need 2,212 quotes. It needs good quotes on **the contracts it
might actually buy**.

    full chain (2,212)   -> existing sources, unchanged, for structure and GEX
    top ~20 candidates   -> ONE Webull request, 231 ms, for sizes and quote_time

One request per cycle. Not 111. And it lands exactly where it pays: the
contracts under consideration are the ones whose spread, size and freshness
decide whether a trade clears.

**CORRECTION — two claims in this PRD's first version were wrong**, found by an
adversarial survey of the integration and verified against source and the live
store. Both overstated the benefit, so they are corrected rather than quietly
dropped.

*"Sizes end one-lot-only trading."* **False.** `quantity = 1` is hardcoded in
the live decision path at `compute/decision.py:722`, deliberately: *"One
contract. Size comes from the threshold being cleared, not from how far above it
the score sits: a 92% score is not four times better than a 78% one, and
treating it that way is how positions get large."* `sized_for_level` then floors
at 1. Quote sizes replace the simulator's `assumed_size_when_unknown` in FILL
modelling — they make a modelled fill honest, and will not produce a two-lot
until that line changes. One-lot trading is a design decision, not a data gap.

*"Webull is fresher."* **Not on the free tier.** It reports `delay_minutes: 15`
— 900 seconds — which is exactly what `nasdaq_chain` already assumes. The gain
is that it is MEASURED:

    chain snapshots on the live store          5,930
    carrying a measured age                        0
    nasdaq_chain data_age_s                900.0 .. 900.0   (the constant)
    cboe_delayed data_age_s                807 .. 75,564

R9's freshness gate has fired **0 times in 1,512 cycles** because it has never
had a true number to read. A real vendor stamp is the first one it could — and
`age_is_measured` has been `0` on every snapshot this bot has ever taken.

So the free tier's honest value is **a measured stamp and honest fill
modelling**, not bigger positions and not fresher prices. Zero delay is the only
thing the subscription adds, and §1.6 records that it may not reach this
account at all.

---

## 4. The safety design, which is the non-negotiable part

Production quotes and real-money orders are the same endpoint (§1.4). So:

1. **`WebullQuotes` constructs `DataClient` and nothing else.** It does not
   import `TradeClient`. It defines no `submit`, `place`, `cancel` or `preview`.
   It holds **no account id** — there is no account for an order to be placed
   against.
2. **Separate credentials.** It reads `WEBULL_DATA_APP_KEY` /
   `WEBULL_DATA_APP_SECRET`, never the `WEBULL_APP_KEY` the broker trades with,
   and refuses to run rather than borrowing them. Production data keys therefore
   never occupy the variable the trading adapter reads.
3. **Ships disarmed.** `from_env` returns `None` unless `TBOT_WEBULL_QUOTES` is
   set on the host — the same pattern as `TBOT_ALLOW_WEBULL` and
   `TBOT_PROTECTIVE_ORDERS_ENABLED`. Arming a venue is a host action, never a
   shipped default, so a container or CI run cannot reach it.
4. **Defaults to the sandbox endpoint**, even though the sandbox is delayed.
   Pointing at production is an explicit operator act via
   `WEBULL_DATA_ENDPOINT`, never a default this code chose.
5. **Guard tests, by AST rather than by convention**: no order-shaped method
   exists on the class, `TradeClient` is not imported in the module, and the
   *trading* adapter's endpoint is still the sandbox. These fail the build.

---

## 5. Edge cases

1. **Vendor down mid-session with a position open.** `snapshot` never raises and
   returns `{}`. The chain the bot already trusts is untouched, so the degraded
   mode is "no sizes this cycle", not "no chain".
2. **Unknown is not zero.** An absent size, greek or volume is `None` and its
   `*_known` flag is `False`. Reading an absent bid size as zero is what made
   every order unfillable the last time this rule was broken.
3. **A symbol the vendor does not answer for** is absent from the result, never
   present and empty — silence must not read as a market with no bid.
4. **Never mix sources inside one snapshot.** A Webull size must not be attached
   to another vendor's bid in the same row without provenance travelling with it.
   This is why wiring into the router is a *separate* change with its own
   evidence.
5. **Timestamps are aware or absent.** `quote_time` is epoch-millis; a naive
   datetime is an error, not a default-to-UTC.
6. **The 21st symbol.** Server returns 417. Any caller must chunk at 20.
7. **Market closed.** `quote_time` is the closing print, and delay is
   indistinguishable. Any entitlement test must run in session hours.
8. **Sandbox vs production entitlement.** There is no endpoint to ask —
   `/app/subscriptions/list` 404s. The only test is to read `delay_minutes`.
9. **Cost is not fixed.** $2.99/mo non-professional, **$0 in any month the
   account trades options at least once**, $45 professional. 24 fills in
   September ⇒ $0 — but it reverts to $2.99 in a month with no trades.

---

## 6. Work items, in order

| # | item | touches | status |
|---|---|---|---|
| 0 | quotes-only reader, disarmed | **new file only** | **done** |
| 1 | guard tests: no order path, trading host still sandbox | new file only | next |
| 2 | measure Webull vs the chain, in session, recording both | new file only | needs a session |
| 3 | operator: OPRA questionnaire, read `delay_minutes` in session | none | **operator** |
| 4 | operator: production data credentials, if 15 → 0 needs them | none | **operator** |
| 5 | wire sizes into the candidate path | existing files — **full regression** | gated on 2 |
| 6 | give R9 a measured age | existing files — **full regression** | gated on 2 |

Items 0–2 touch **no existing file**. Items 5–6 do, and are deliberately last:
they only earn their way in once §2 has a session's worth of evidence that
Webull's book agrees with — or usefully differs from — the one being traded on.

## 7. Success criteria

* No existing source is removed, and the router still chooses on measured quality
* The quotes class has no order path, proven by a test that parses it
* The trading adapter still points at `api.sandbox.webull.com`, proven by a test
* Full suite green and ruff clean at every step
* `delay_minutes` is reported, never assumed — and 15 is reported as 15

## 8. What NOT to do

* **Do not remove yahoo, cboe or nasdaq.** 111 requests a minute is not a
  replacement, and the no-single-point-of-failure rule is not advisory here.
* **Do not touch spot.** Two sources already agree to $0.0076 at sub-second age.
* **Do not pay anything yet.** The two capabilities worth having — sizes and
  `quote_time` — are on the free tier, and the entitlement question cannot even
  be tested until the market is open.
* **Do not put production keys in `WEBULL_APP_KEY`.** That variable feeds the
  order path, and on production the order path is real money.
