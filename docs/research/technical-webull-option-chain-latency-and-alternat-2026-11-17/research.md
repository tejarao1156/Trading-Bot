---
title: 'Technical research: why Webull option snapshots are slow in session, and other option-data providers'
type: 'technical (select shape for providers)'
topic: 'Webull OpenAPI option-snapshot latency and alternative US option-data providers for TSLA'
decision: 'How to end the stale option-chain feed: keep Webull with R4, upgrade the Webull plan, add a second data provider, or switch'
source: 'native run (bmad-deep-recon), 5 research assistants, 17 Nov 2026'
status: complete
preset: 'standard'
validation: 'normal'
created: '2026-11-17'
updated: '2026-11-17'
---

# Why the option feed is stale, and other providers

**Decision this research serves:** how to end the stale option-chain feed ("DEAD FEED",
"CHAIN IS STALE") on the TSLA paper bot: keep Webull and fix our side (R4), upgrade the
Webull plan, add a second data provider, or switch.

Written for the operator. Short sentences. Every number has a source in the table at the end.
"Measured" means measured on this computer from the bot's own files. Nothing was bought, no
account was opened and no code was changed for this report.

## Executive summary

**What is happening.** Since **10 Nov 2026**, Webull's option-quote server often does not answer
within 3 seconds during market hours. About 1 request in 10 waits that long [1][3]. Before
10 Nov this was rare: 7-78 such timeouts a day. Since 10 Nov it is 245-428 every session day,
and almost none outside market hours [1]. The bot asks for ~365 contract prices in 19 requests,
one after another, inside a 10-second budget. With 1 in 10 requests stalling for 3 s, only 3-10
requests fit, so the bot gets about a third of the prices and refuses the data as incomplete
[1][3]. That is the "DEAD FEED" message.

**It is Webull's side, not ours.** Our connection to Webull opens in about 65 ms [5]. Every
failure is the server sending nothing for 3 s after the connection is up [1][4]. A 2-contract
request stalls as often as a 20-contract one, so the delay is per request, not per contract [2].
We never hit Webull's request limit: 0 rate-limit errors, about 10 requests a minute against
a published limit of 300 [3][7][8]. Our own code did not change around 10 Nov [1]. Webull
publishes no latency figure, no service level and no status page, and its issue tracker has no
report of this [6][7][11]. So the cause on Webull's side is **not known**, only measured.

**Our computer adds to it, a little.** Memory is nearly full (swap 97.6% used) and other apps
use a lot of CPU [A]. When test runs stopped at 14:25, the bot's Webull requests got about 25%
faster, but the 3-second stalls did not fall [2][3].

**The Premium plan you saw is not a fix on this evidence.** It raises the request limit, which we
never reach. No Webull page says it makes answers faster [9][12]. The plan table is not on any
public Webull page; it is probably shown only after login [B].

**What to do (details in Recommendations):**
1. Tonight's R4 change (3 requests at a time, one counted retry), already approved. It stops
   one slow request from starving the whole minute. It cannot make Webull answer faster.
2. Keep this computer lighter in market hours: no test runs (already a rule), and close heavy
   apps (an IDE language server at 224% CPU and a browser at 110% were measured today) [A].
3. Ask Webull support what changed on 10 Nov 2026. Only they can answer.
4. If R4 does not bring most minutes back by the end of this week, trial a second data
   provider for one month. Best fit on current evidence: **Massive (formerly Polygon.io) Options
   Advanced, about $199 a month**; runner-up **Alpaca Algo Trader Plus, $99** (needs an Alpaca
   account). **No provider has an independent latency report, so any choice needs a trial
   measured with the same monitor.**

**Biggest caveat:** the cause on Webull's side is unexplained. Our evidence shows where the time
goes (on Webull's servers, in market hours, since 10 Nov), not why.

## 1. Why the requests are slow (measured on this computer)

| What was measured | Result | Source |
|---|---|---|
| Kind of failure | Every option-snapshot failure since 3 Nov is a READ timeout at 3.0 s on `api.webull.com`. No connect timeouts, no 429, no 5xx | [1] |
| Timeouts per session day | 1 Oct-2 Nov: 0-51 (median ~7). 3-6 Nov: 29-37. 9 Nov: 78. **10 Nov: 330**. 11-17 Nov: 245-428 | [1] |
| Timeouts outside market hours | under 10 a day, since 10 Nov | [1] |
| Share of requests that time out today | about 10% (362 of 3,424, 09:27-14:53) | [3] |
| Held-watch request time (2 contracts) | p50 747 ms, p90 3,501 ms today; the slowest day on record. 6 Nov: p50 415, p90 682 | [2] |
| Connection cost to Webull | DNS 4 ms + TCP 25 ms + TLS 36 ms, about 65 ms. Signing: 0.014 ms | [4][5] |
| Where `api.webull.com` lives | Behind Amazon CloudFront. The wait is beyond the edge, at Webull's origin | [5] |
| SDK behaviour | A new connection for every request (no keep-alive). No retry. Default read timeout 10 s; the bot sets 3.0 s | [4] |
| Our code | No change to the Webull reader after 4 Nov, so code does not explain the 10 Nov step | [1] |

**What this means.** The time is lost on Webull's servers after the connection is up. It is a
market-hours problem, and a new one: it stepped up on 10 Nov and has stayed up for six sessions.
Earlier single-day spikes (7 Oct, 28 Oct) went away the next day; this one has not [1].

**Our own load.** The test runs ended at 14:25. The bot's request time then fell by about a
quarter (p50 776 → 574 ms), but the timeouts per minute did not change (1.17 → 1.24) [2][3].
The computer stayed busy for other reasons: swap 97.6% used, memory pressure at "warn", load
about 12 on 8 cores, with an IDE language server at 224% CPU and a browser at 110% [A]. Our load
adds a tail. It is not the cause.

**Connection reuse.** The SDK opens a new TLS connection for every request [4]. Reusing it would
save about 65 ms a request [5]. That is worth having, but it cannot remove 3-second stalls.

## 2. What Webull's own documents say

| Question | Answer | Source |
|---|---|---|
| Contracts per option-snapshot request | At most 20 | [6] |
| Request limit for option snapshots | "Non-Display" tier: 300 per 60 s in production since 17 Oct 2026 (was 60). Our code still assumes 60. We use about 10 | [7][8] |
| Stated latency, service level or priority | None, on any page read | [6][7][9][10] |
| Does a paid plan make answers faster | No page says so | [9][10] |
| The Basic/Premium table ($3.99, 300 vs 1,500 a minute, 100 symbols) | Not on any public page; Webull's "Advanced Quotes" page describes one service with no tiers | [9] |
| Option quotes on the streaming feed (MQTT) | Not listed. The stream lists stocks, ETFs, futures, crypto and event contracts; 5 connections per app key; at most 3 pushes a second per connection | [10] |
| Real-time options entitlement | Needs "OPRA Real-Time Non-display" for OpenAPI; app subscriptions do not carry over | [12] |
| Developer reports of slowness | None on Webull's SDK issue tracker (18 of 20 issues open); one consumer-app report on 1 Oct ("option data lagging") | [11][13] |
| Status page | None found | [11] |

**So:** Webull's documents neither explain nor promise anything about speed. A streaming
replacement inside Webull is not documented for options. Upgrading the plan changes limits we do
not reach.

## 3. Fixes that keep Webull

| Fix | What it addresses | Cost | Evidence it helps |
|---|---|---|---|
| **R4: 3 requests at a time, one counted retry** (approved 14:27 today; builds tonight) | One slow request no longer eats the minute; 19 requests fit in about 4-6 s at today's speed | Code; risk of a 15-minute pause if Webull ever returns 429 | Model only; measured from tomorrow's open by the monitor [3] |
| Keep the computer light in market hours | The ~25% of request time our load added | Free | Measured today: p50 776 → 574 ms [2] |
| Reuse the TLS connection (keep-alive) | About 65 ms a request | Small code change in how the SDK is called | Arithmetic from the probe [5]; minor |
| Read timeout 3 s → longer, with R4's parallel lanes | Some answers arrive at 3-5 s (today's p90 is 3.5 s) | A tuning change after R4 | Inference from [2]; test after R4 |
| Ask Webull support what changed on 10 Nov | The actual cause | An email (operator) | The step is measured [1] |
| Premium plan ($3.99) | The request limit | $3.99 a month | None found [9]; at most a cheap test |

## 4. Other providers (data only; Webull stays the order venue)

Requirements: real-time bid and ask with sizes for ~365 TSLA contracts at least once a minute
(or streamed), greeks, IV and open interest wanted, for one non-professional person, automated
personal use allowed, Python or plain HTTP/WebSocket.

**Important for any choice:** no provider has an independent latency report [C][D]. Vendor speed
claims are marketing until measured. A one-month trial measured with our monitor is the only
honest test. The repo's rule also applies: never mix two sources inside one snapshot, and choose
between sources by measured quality each cycle (CLAUDE.md section 2).

| Provider and plan | Real-time options | Price a month | Whole chain | Streaming | Greeks / IV / OI | Main catch | Source |
|---|---|---|---|---|---|---|---|
| **Massive (Polygon.io) Options Advanced** | Yes | $199 | 2 calls (250 per page) | WebSocket (limits not published) | Yes / yes / yes (daily) | Highest price; OPRA fee inclusion unclear | [20][21][22] |
| **Alpaca Algo Trader Plus** | Yes (OPRA) | $99 | 1 call (up to 1,000 per page) | WebSocket, 1,000 option quotes | Yes (Alpaca-computed) / yes / no OI | Needs an Alpaca account; non-pro eligibility not stated | [14][15][16] |
| **ThetaData Options Standard / Pro** | Yes | $80 / $160 | Chain snapshot (Standard) | Streams | Greeks on Pro; IV and OI not stated | Probably a local helper program; concurrency 2-8; non-display fee question | [23][24][22] |
| **tastytrade (DXLink)** | Yes, live | No fee stated | 100 symbols per REST call | 25,000 subscriptions per session, 5 sessions | Greeks event; IV and OI not stated | Needs a funded tastytrade account | [17][18] |
| Tradier | Yes, for account holders | $0-$35 plans | Chain endpoint (not read) | Doubtful | Not read | Needs a Tradier brokerage account; 120 requests a minute | [19][25] |
| Databento Standard | Yes (raw OPRA) | $199 + $1.25 OPRA fee | Build it from the stream | Yes | None supplied: we compute greeks | Heaviest integration | [26][27] |
| MarketData.app Trader / Quant | Yes | $75 / $125 | Chain endpoint; credit cost unclear | Not on self-service plans | Not confirmed | Polling only; one source | [28] |
| ORATS Live | Yes | $299 | By expiry | None | Greeks and IV; OI not mentioned | Price; refresh interval not stated | [29] |
| Interactive Brokers | Yes | $1.50 OPRA (waived over $20 commission) | 100 contracts per snapshot query | 100 lines by default (below 365) | Not read | A second brokerage; local gateway | [30] |
| Cut: Cboe, Intrinio, Schwab | — | — | — | — | — | No individual real-time API plan found (Cboe, Intrinio); no primary page readable (Schwab) | [D][C] |

### Round 2: the facts that decide between the top four

| Question | Massive | Alpaca | ThetaData | tastytrade |
|---|---|---|---|---|
| Who it is for | "Options Basic, Starter, Developer and Advanced are Individual plans and are for non-professional subscribers" [36] | Needs the $99 plan **and** a signed OPRA agreement; non-pro wording not found [14][35] | "Personal use only" [23] | Must be a "fully onboarded tastytrade customer" [18] |
| Account needed | None beyond the data subscription | An Alpaca brokerage account that has finished onboarding (forum, weak) [35] | None, but a **local "Theta Terminal" program must run** [23] | A tastytrade brokerage account; no minimum deposit stated (weak) [18] |
| Whole chain | REST 2 calls; WebSocket **1,000 option contracts per connection** [21][33] | 1 REST call; WebSocket 1,000 quotes (docs) vs "unlimited" (marketing), unreconciled [14][16] | One call with `expiration=*`: bid/ask **with sizes**; greeks only on Pro, in a separate call without sizes [23] | 25,000 subscriptions per session; Quote, Greeks and Summary (with open interest) events [17][18] |
| Automated personal use | Terms allow "your own personal applications", non-commercial (updated 3 Nov 2026) [32] | Not found for the data licence | "Personal use only" | Not found |
| OPRA fee | Not stated whether $199 includes it [32] | Not stated | Non-pro $1.25 paid by ThetaData; **a bot may count as "Non-Display" at $2,000 a month — unsettled, ThetaData defers to OPRA** [24] | Not stated |
| Rename / continuity | Polygon.io renamed Massive on 30 Oct 2025; old API host still works [31] | — | — | — |

**Verdict (re-weight it if your priorities differ):**

| Criterion (weight) | Massive Advanced | Alpaca Plus | ThetaData Standard | tastytrade |
|---|---|---|---|---|
| Fits without a new brokerage account (3) | 3 | 1 | 2 (local program) | 0 |
| Full chain with sizes, greeks, IV, OI (3) | 3 | 2 (no OI) | 1 (separate calls) | 2 (IV not named) |
| Streaming for ~365 contracts (2) | 2 | 2 | 2 | 2 |
| Clear terms for a personal bot (2) | 2 | 0 | 0 (non-display risk) | 0 |
| Monthly cost (1) | 0 ($199) | 1 ($99) | 1 ($80) | 1 (no fee stated) |
| **Weighted total** | **25** | 14 | 13 | 10 |

- **Pick for a trial: Massive (Polygon.io) Options Advanced.** It is the only one that fits
  without a second brokerage, gives the whole chain with sizes, greeks, IV and open interest, and
  has clear terms for a personal program.
- **Runner-up: Alpaca Algo Trader Plus ($99).** It wins if price matters more than open interest
  and you are willing to finish an Alpaca account's onboarding and sign its OPRA agreement.
- **Strongest argument against the pick:** $199 a month, and nobody has measured its speed from
  here. Its Options Advanced price was seen on a vendor search summary and a third-party page
  (FlashAlpha, June 2026), not on Massive's own pricing page as read today [22][E].
- **Cheapest way to stay reversible:** a monthly plan, one month, measured by the same monitor,
  used only as a whole second source chosen per cycle (never mixed into one snapshot).

## Cross-dimension insights

1. **More request allowance does not help us.** Webull raised the option-snapshot limit to 300 a
   minute on 17 Oct [8]. The slowdown started on 10 Nov [1] and we use about 10 a minute [3]. Both
   the Premium plan and Webull's own limit increase change something we do not hit.
2. **Parallel requests help even with an unexplained Webull problem.** The stall is per request,
   not per contract [2]. So spreading 19 requests over 3 lanes cuts the minute's total wait,
   whatever the stall's cause. That is why R4 is still the right first step.
3. **A second provider is a bigger change than a setting.** It is a new source in a money path,
   and the repo forbids mixing sources inside one snapshot. Its value is the choice it gives each
   cycle (Webull or the second source, by measured quality), not a blend.

## Recommendations

| # | Do this | Why | Confidence |
|---|---|---|---|
| 1 | Merge R4 tonight (approved) and read tomorrow's monitor from the open | Removes the serial budget that the stalls fill | Medium: modelled, not yet measured |
| 2 | In market hours, run no tests and close heavy apps on this computer | Measured 25% faster requests when quieter | Medium (21-minute sample) |
| 3 | Operator: ask Webull support what changed on 10 Nov 2026, and which rate tier (Display or Non-Display) the app key is on | Only Webull can explain the step | — |
| 4 | Do not buy Premium as a fix. If you want, try it for one month as a measured test | No evidence it changes speed; $3.99 | High that it does not lift a binding limit; unknown on speed |
| 5 | If R4 does not bring most minutes back by Fri 20 Nov, trial **Massive (Polygon.io) Options Advanced** for one month (runner-up: Alpaca Algo Trader Plus at $99), measured by the same monitor. The purchase is yours to make; the integration is a new data source and needs its own build, review and full suite | Gives the bot a working source when Webull stalls | Low until measured: no independent latency evidence exists for any provider |
| 6 | Later, small: reuse the TLS connection; tune the read timeout after R4 | About 65 ms a request; some answers come at 3-5 s | Medium for the saving, low for the timeout tuning |

## Open questions

- What changed at Webull on 10 Nov 2026? (Ask Webull support.)
- Is the bot's app key on the "Display" or "Non-Display" tier? (Ask Webull; affects the limit only.)
- Real latency of each alternative provider from this computer (needs a trial).
- First-byte time against connect time on the real, signed snapshot path (needs one timing field added to the bot's reader).
- Why a few held-watch ticks take 10-15 s although each request is capped at 2 s connect plus 3 s read [A].


## Source appendix

Accessed 2026-11-17 unless stated. "Measured" sources are this computer's own files and probes.
Digest files: [A] `digests/own-evidence-r1-A.md`, [B] `digests/webull-r1-B.md`, [C]
`digests/brokers-r1-C.md`, [D] `digests/vendors-r1-D.md`, [E] `digests/decisive-r2-E.md`.

| [n] | Supports | Publisher | Pub date | Confidence |
|---|---|---|---|---|
| [1] | Timeout kind, counts per day, the 10 Nov step, no reader-code change after 4 Nov | Measured: `logs/tbot.err.log`, `git log` ([A] C1.5-C1.7, C4.4) | 2026-11-17 | high |
| [2] | Held-watch request time by day and window | Measured: `~/.trading-bot/held_watch/*.jsonl` ([A] C1.3; quiet-machine check) | 2026-11-17 | high |
| [3] | Requests a minute, timeouts a minute, accepted minutes, 0 rate-limit lines | Measured: `~/tbot-wt/webull-quality/2026-11-17.csv` | 2026-11-17 | high |
| [4] | New connection per request, no retry, SDK default timeouts, the bot's 3.0 s | Code read: Webull SDK `core/http/response.py:126,140-158`, `core/client.py:69-71,91`; `src/tbot/data/webull_quotes.py:399-400` ([A] C2) | 2026-11-17 | high |
| [5] | DNS, CloudFront in front, about 65 ms connection cost | Measured: `dig` and `curl` probes 14:52-14:53 ET ([A] C3) | 2026-11-17 | medium (n=1) |
| [6] | 20 symbols per option-snapshot request | [Webull developer docs: option snapshot](https://developer.webull.com/apis/docs/reference/option-snapshot.md) | undated | high |
| [7] | Display / Non-Display rate tiers | [Webull developer docs: rate limits](https://developer.webull.com/apis/docs/rate-limits) | page added 2026-08-14 | medium-high |
| [8] | Non-Display limit raised to 300 per 60 s | [Webull changelog](https://developer.webull.com/apis/docs/changelog/) | 2026-10-17 | high |
| [9] | "Advanced Quotes" page: one service, no tiers | [Webull: subscribe quotes](https://developer.webull.com/apis/docs/market-data-api/subscribe-quotes.md) | undated | medium-high |
| [10] | Streaming categories exclude options; 5 connections; 3 pushes a second | [Webull: data streaming API](https://developer.webull.com/apis/docs/market-data-api/data-streaming-api.md) | undated | medium-high |
| [11] | No timeout reports on the SDK tracker; no status page | [GitHub: webull-openapi-python-sdk issues](https://github.com/webull-inc/webull-openapi-python-sdk/issues); [Webull llms.txt](https://developer.webull.com/apis/llms.txt) | to 2026-11-07 | medium |
| [12] | OPRA real-time non-display entitlement for OpenAPI | [Webull: market data overview](https://developer.webull.com/apis/docs/market-data-api/overview.md) | undated | medium-high |
| [13] | One consumer-app report, "option data lagging" | [StatusGator: Webull](https://statusgator.com/services/webull) (snippet) | 2026-10-01 | low |
| [14] | Alpaca plans: $99, OPRA on Algo Trader Plus, 10,000 calls/min, 1,000 option quotes | [Alpaca docs: market data API](https://docs.alpaca.markets/docs/about-market-data-api) | updated 2026-10-06 | high |
| [15] | Alpaca option-chain snapshot, up to 1,000 per page, greeks and IV, no OI | [Alpaca API reference: option chain](https://docs.alpaca.markets/reference/optionchain) | undated | high |
| [16] | Alpaca $99, real-time OPRA, "unlimited" symbols (marketing) | [Alpaca: data](https://alpaca.markets/data) | undated | high for price |
| [17] | tastytrade: 25,000 subscriptions a session, 5 sessions | [tastytrade: rate limits and backoff](https://developer.tastytrade.com/docs/guides/rate-limits-and-backoff/) | undated | high |
| [18] | tastytrade: event fields incl. open interest; must be an onboarded customer | [tastytrade: stream market data](https://developer.tastytrade.com/docs/guides/stream-market-data); [market data](https://developer.tastytrade.com/docs/concepts/market-data/) | undated | medium-high |
| [19] | Tradier plans $0 / $10 / $35, $0 minimum | [Tradier: pricing](https://tradier.com/individuals/pricing) | undated | high |
| [20] | Massive option plans and real-time on Advanced | [Massive: options](https://massive.com/options) | undated | medium-high |
| [21] | Massive chain snapshot, 250 per page, sizes, greeks, IV, OI | [Massive docs: option chain snapshot](https://massive.com/docs/rest/options/snapshots/option-chain-snapshot.md) | undated | high |
| [22] | Second source for Massive and ThetaData prices | [FlashAlpha: options data pricing comparison](https://flashalpha.com/articles/options-data-pricing-comparison-flashalpha-thetadata-polygon-spotgamma-squeezemetrics) | 2026-06-07, upd. 2026-11-11 | high (competitor) |
| [23] | ThetaData tiers, concurrency, local terminal, chain quote snapshot with sizes | [ThetaData: pricing](https://www.thetadata.net/pricing); [docs: subscriptions](https://thetadata.net/docs/Articles/Getting-Started/Subscriptions.html); [docs: option quote snapshot](https://thetadata.net/docs/operations/option_snapshot_quote.html) | undated | high |
| [24] | OPRA fees: $1.25 non-pro, $2,000 non-display, "nuanced" | [ThetaData: OPRA fee guide](https://thetadata.net/articles/2026-05-29-opra-fee-guide-for-options-market-data) | 2026-05-29 | high |
| [25] | Tradier 120 market-data requests a minute | [Tradier docs: rate limiting](https://docs.tradier.com/docs/rate-limiting) (search summary) | undated | medium |
| [26] | Databento Standard $199, OPRA personal fee $1.25 | [Databento: pricing](https://databento.com/pricing); [live data](https://databento.com/docs/portal/live-data.md) | undated | high on price |
| [27] | Databento OPRA feed contents, no greeks found | [Databento: OPRA.PILLAR](https://databento.com/docs/venues-and-datasets/opra-pillar) | undated | medium-high |
| [28] | MarketData.app plans and credits | [MarketData.app: pricing](https://www.marketdata.app/pricing/) | undated | medium-low |
| [29] | ORATS Live Data $299 | [ORATS: data API](https://orats.com/data-api) | undated | medium |
| [30] | IBKR non-pro OPRA $1.50, 100 lines by default | [IBKR FAQ](https://www.interactivebrokers.com/support/faq/content/market-data-package-need-see-35797042) (search summary); [TWS API: market data](https://interactivebrokers.github.io/tws-api/market_data.html) | 2016 page (deprecated) | medium |
| [31] | Polygon.io renamed Massive | [Massive blog](https://massive.com/blog/polygon-is-now-massive) | 2025-10-30 | high |
| [32] | Massive terms: personal applications, non-commercial; third-party charges separate | [Massive: individuals terms of service](https://massive.com/legal/individuals-terms-of-service) | 2026-11-03 | high |
| [33] | Massive WebSocket: 1,000 option contracts per connection | [Massive docs: options WebSocket overview](https://massive.com/docs/websocket/options/overview) | undated | high |
| [34] | Webull HTTP default timeouts 5 s connect, 10 s read | [Webull developer docs mirror: timeout](https://www.webullpay.com/api-doc/develop/advanced/timeout) | undated | medium-high (mirror only) |
| [35] | Alpaca OPRA agreement and onboarding | [Alpaca forum: OPRA agreement](https://forum.alpaca.markets/t/error-opra-agreement-is-not-signed/18445); [purchase issue](https://forum.alpaca.markets/t/alpaca-algo-trader-plus-purchase-issue-with-country-of-residence-error/19468) (search summaries) | undated | low-medium |
| [36] | Massive individual option plans are for non-professional subscribers | [Massive knowledge base: pro and non-pro](https://massive.com/knowledge-base/article/what-are-pro-and-non-pro-classifications-for-massives-options-date) | undated | high |

## Staleness map (when to re-check before acting)

| Claim class | Re-check by | Why |
|---|---|---|
| Our measurements (timeouts, latency, coverage) | 18 Nov 2026, after R4 | R4 changes the request pattern; the monitor measures it from the open |
| Webull limits, changelog, SDK version | 17 Dec 2026 | Versions and limits age within a month |
| Provider prices and plans | 17 Feb 2027 | Pricing pages age within three months |
| Provider terms and fees (OPRA, non-display) | before any purchase | A purchase rests on them |

**Earliest re-check: 18 Nov 2026** (tomorrow's session with R4). A selection report older than two
quarters should be refreshed before anyone acts on it.
