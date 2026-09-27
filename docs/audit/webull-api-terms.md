# Webull OpenAPI — market data terms, rate limits, entitlements

Research date: 2026-09-24. All quotes pulled directly from developer.webull.com's
markdown source (`<page>.md` — Docusaurus serves the raw doc source at that
suffix) via `curl`, not from WebFetch's summarized/re-written text, so these are
verbatim. Primary sources only; no figure below is recalled from training data.

---

## 1. Documented rate limits

**Primary, current source:** https://developer.webull.com/apis/docs/rate-limits
(added 2026-08-14 per the changelog — this superseded an older rate-limit
section that used to live on the Market Data API Overview page).

Format: `N/Ts` = N requests per T-second window, counted **per `app_key`**,
**per endpoint** (hitting one endpoint's limit does not affect others).

Relevant rows, verbatim from the table:

| Endpoint | Method | Path | Sandbox | Production |
|---|---|---|---|---|
| Get Option Contracts | GET | `/trading/instruments/options/contracts/list` | 30/60s | 60/60s |
| Snapshot (options) | GET | `/market-data/options/snapshots/list` | 30/60s | 60/60s |
| Tick (options) | GET | `/market-data/options/ticks/list` | 30/60s | 60/60s |
| Historical Bars (options) | GET | `/market-data/options/bars/list` | 30/60s | 60/60s |
| Snapshot (stock, Non-Display) | GET | `/market-data/stocks/snapshots/list` | 30/60s | 60/60s |
| Quotes/Depth (stock) | GET | `/market-data/stocks/depths/list` | 30/60s | 60/60s |
| Historical Bars (stock) | POST | `/market-data/stocks/bars/list` | 30/60s | 60/60s |
| Subscribe (streaming) | POST | `/market-data/streaming/subscribe` | 30/60s | 60/60s |

**All market-data endpoints in the Non-Display Solution table (the category
the bot's use falls under — see §2) share the same 30/60s sandbox / 60/60s
production limit.** There is no endpoint-specific higher or lower limit for
options versus stocks in this table.

**What happens when exceeded**, quoted exactly:
> "When a rate limit is exceeded:
> - The API returns HTTP status **429 Too Many Requests**.
> - The request is rejected — no partial processing occurs."
>
> ":::caution
> Repeatedly exceeding rate limits may result in temporary IP-level blocking.
> Ensure your application respects the limits and implements proper retry
> logic.
> :::"

No permanent account ban is documented anywhere I found — only temporary
IP-level blocking on repeated violation, and no threshold or duration is given
for that.

**⚠️ Contradiction between two current primary-source pages**, which
CLAUDE.md's data-honesty rule says to record rather than silently pick one:
the **Market Data API FAQ** (https://developer.webull.com/apis/docs/market-data-api/faq)
states: *"The Data API (HTTP) has a rate limit of 300 requests per 60
seconds."* That number appears nowhere in the dedicated rate-limits table and
doesn't match any per-endpoint figure there (60/60s production per endpoint).
It reads like stale text left over from before the granular rate-limits page
was introduced (2026-08-14) and never updated. **Trust the rate-limits table**
(it's the newer, more specific, and more recently-touched source per the
changelog) — but this is not verified with Webull support, only inferred from
publish dates.

**For the bot's ~28 req/60s across option-contract-list + option-snapshots (≤20
symbols/request) + stock snapshot/quotes/bars:** each endpoint has its own
60/60s production bucket, so 28 requests/cycle spread across ~4-5 distinct
endpoints is comfortably under any single endpoint's limit — *provided the
requests are actually spread across endpoints and not all hitting one path*.
I could not find any *aggregate* cross-endpoint cap in the primary docs (the
FAQ's "300/60s" figure, if real, would be the one to watch, but it's
unreconciled with the per-endpoint table as noted above).

---

## 2. Is automated/programmatic use for a personal trading bot permitted?

**No explicit OpenAPI-specific "acceptable use" or redistribution policy
document was found** despite extensive searching (site search, llms.txt index,
FAQ pages, About page, Getting Started, Non-Display Solution page). This is a
genuine gap — not a "the answer is yes" default.

What **is** documented, verbatim:

- FAQ, "What can I build with the Webull OpenAPI?":
  > "Common use cases include:
  > - Automated trading strategies (e.g., algorithmic or quantitative trading)
  > - Custom trading dashboards and monitoring tools
  > - Market data analysis and backtesting pipelines"

  This affirmatively lists automated/algorithmic trading and backtesting as
  in-scope use cases. Source:
  https://developer.webull.com/apis/docs/faq

- Trading API Application page frames retail access as for natural persons:
  > "The Trading API is a direct trading interface designated for natural
  > persons... **Retail Individual Mode** — Applicable to direct account
  > holders. Should you require the use of Trading API to trade accounts
  > registered under your own name, please initiate the application
  > independently."

  Source: https://developer.webull.com/apis/docs/trade-api/getting-started
  (rendered from `authentication/IndividualApplicationAPI.md`)

- The general (non-OpenAPI-specific) Webull Non-Professional Subscriber
  Disclaimer — which is the industry-standard exchange-data framework (OPRA,
  Nasdaq, etc. all require this certification) — states, verbatim:
  > "Nonprofessional subscriber means any natural person who receives market
  > data solely for his/her personal, nonbusiness use and who is not a
  > 'Securities Professional.'" ... "As a Nonprofessional Subscriber, you shall
  > receive Market Data solely for your personal, non-business use."

  Source: https://www.webull.com/help/faq/647-Webull-Market-Data-Non-Professional-Disclaimer
  (full page text fetched and confirmed — the whole disclaimer, no other
  restriction text like redistribution/storage/backtesting appears on that
  page at all; it's short).

  **This page does not say whether/how it applies to OpenAPI specifically** —
  it reads as Webull's general retail-brokerage market-data certification. I
  could not find a separate, OpenAPI-specific non-professional/redistribution
  agreement text; the docs only say (see §3) that you must separately
  subscribe for OpenAPI and that the app/desktop subscription doesn't carry
  over — they don't restate the professional/non-professional definition in
  that OpenAPI-specific subscription flow.

- I could not locate: a downloadable "OpenAPI License Agreement" or
  "Acceptable Use Policy" PDF; explicit language permitting or forbidding
  redistribution, display to others, or long-term storage/recording of
  quotes; anything about backtesting restrictions beyond the FAQ line above
  (which affirmatively includes backtesting pipelines as a stated use case).
  The application flow (both Individual and Institutional) requires clicking
  "I have read and accept the agreement" when registering an app key — the
  text of that agreement is presented in the Webull portal at
  application-time and is **not published on developer.webull.com** as far as
  I could find, so I cannot quote it. **This should be read directly at
  application time before relying on any assumption about its terms.**

---

## 3. Real-time vs. delayed options data (OPRA)

**Entitlement, verbatim** from Market Data API Overview
(https://developer.webull.com/apis/docs/market-data-api/overview):

> "| US Market | Options | Subscribe OPRA Real-Time Non-display for options
> last sale and quotation |"

> ":::caution
> Market data subscriptions purchased through the Webull mobile app or desktop
> platform (QT) are independent of OpenAPI. You need a separate subscription
> specifically enabled for OpenAPI usage. Only one device may access LV1/LV2
> data at any one time.
> :::"

So the entitlement needed is explicitly **"OPRA Real-Time Non-display"** — the
**Non-display** distinction matters: this is the machine/automated-consumption
tier, not the human-display tier. It must be purchased separately through
"Webull Technology Official Website → avatar → Advanced Quotes → OpenAPI
Advanced Quotes" (https://developer.webull.com/apis/docs/market-data-api/subscribe-quotes).

**Price: NOT FOUND for the OpenAPI/Non-display tier specifically.** I found a
price of **$2.99/month** for OPRA real-time data on the *regular Webull retail
app* (non-professional; $45/month professional; complimentary if you trade
options at least once in a calendar month), per
https://www.webull.com/help/faq/126-What-market-data-is-available-on-Webull —
but the OpenAPI docs explicitly state app/desktop subscriptions "do not apply
to OpenAPI" and a **separate** OpenAPI-specific subscription is required,
purchased through a different portal ("Webull Technology Official Website").
I could not find a published price for that separate OpenAPI Non-Display OPRA
subscription — it's presented inside the logged-in "Advanced Quotes Center,"
which isn't crawlable without an account. **Do not assume the $2.99 retail
price carries over; it is documented not to.**

**Sandbox default, verbatim:**
> "For market data that requires an additional subscription, the sandbox
> environment provides **15-minute delayed data** by default. If you have
> subscribed to real-time market data in the production environment, the
> sandbox environment will also be upgraded to provide real-time data
> accordingly."

Also restated in the Market Data API FAQ, Q11:
> "The sandbox environment provides 15-minute delayed data by default for
> market data that requires a paid subscription. It does not include a
> separate real-time Level 2 entitlement simply because you have a Paper
> Trading account. If you have the corresponding real-time OpenAPI market data
> subscription in the production environment, such as Nasdaq TotalView Level
> 2, the sandbox environment is also upgraded to provide that real-time data.
> Therefore, real-time Level 2 streaming is available in sandbox only when the
> required production OpenAPI entitlement is active."

**How to tell from the API response whether a quote is real-time or
delayed: it cannot be told from the response.** I pulled the full OpenAPI
schema for `GET /market-data/options/snapshots/list`
(https://developer.webull.com/apis/docs/reference/option-snapshot) directly —
every field in the 200 response is enumerated below, verbatim field names:
`instrument_id, symbol, price, open, high, low, pre_close, volume, change,
change_ratio, last_trade_time, close, strike_price, gamma, delta, rho, theta,
vega, imp_vol, open_interest, quote_time, bid, ask, ask_size, bid_size,
deal_amount`.

**There is no `delay_minutes`, `is_delayed`, `data_type`, or any other field
indicating real-time vs. delayed status.** `quote_time` gives you *when* the
snapshot was generated, which a caller could compare against wall-clock time
to infer staleness, but the API gives no explicit flag. This is a genuine gap
the trading bot must handle itself — per CLAUDE.md's "unknown is not zero"
rule, the bot should treat entitlement status (production + subscribed vs.
sandbox/unsubscribed) as the only ground truth for real-time-vs-delayed, not
anything in the payload, and should not assume `quote_time` freshness implies
real-time entitlement (a delayed feed's `quote_time` will still look
plausible, just 15 minutes stale).

---

## 4. Production market-data keys while trading only in sandbox/paper

**No explicit statement found either permitting or forbidding this.** What
the docs do establish, which bears directly on it:

- Separate hosts entirely: production is `api.webull.com` /
  `data-api.webull.com:1883`; sandbox/test is `api.sandbox.webull.com` /
  `data-api.sandbox.webull.com:1883`
  (https://developer.webull.com/apis/docs/market-data-api/data-api,
  https://developer.webull.com/apis/docs/market-data-api/getting-started).
- App Key/App Secret are generated **per environment**, through separate
  application flows ("Using OpenAPI service in Paper Trading" is a distinct
  button/flow from the production "OpenAPI Management → My Application," each
  producing its own key pair under "API Keys Management") — see
  https://developer.webull.com/apis/docs/trade-api/getting-started
  (`authentication/IndividualApplicationAPI.md`).
- Explicit isolation statement, verbatim:
  > "Sandbox data does not sync to production — the two environments are
  > fully isolated."

Given a sandbox app key only authenticates against `api.sandbox.webull.com`
and a production app key only authenticates against `api.webull.com`, the
architecture as documented implies you **cannot** point a production
market-data key at the sandbox host or vice versa — they're bound to
different environments by design, not just by convention. But I found no
sentence that says this outright for the specific "prod market data + sandbox
trading" combination the task asked about, so I'm not calling this confirmed —
it's an inference from the host/credential separation, not a quoted
statement. If the intent is "use real production market data quality/
entitlements while only ever placing orders in the paper account," the
documented sandbox behavior in §3 (15-minute delayed unless you carry a real
production entitlement, in which case *sandbox itself* gets upgraded to
real-time) suggests the intended path is: **subscribe to the real-time
entitlement in production, then use sandbox trading — the sandbox market data
inherits the production subscription automatically, on the sandbox host,
using sandbox credentials.** That is what the docs actually describe as
supported, which is a different (and simpler) thing than mixing a production
API key into sandbox calls.

---

## Sources (all fetched live, 2026-09-24)

- https://developer.webull.com/apis/docs/rate-limits — rate limit table
- https://developer.webull.com/apis/docs/market-data-api/overview — entitlements, sandbox delay notice
- https://developer.webull.com/apis/docs/market-data-api/faq — FAQ incl. contradictory "300/60s" line, sandbox Q11
- https://developer.webull.com/apis/docs/market-data-api/getting-started — hosts, SDK setup
- https://developer.webull.com/apis/docs/market-data-api/data-api — response format, rate-limit pointer
- https://developer.webull.com/apis/docs/market-data-api/subscribe-quotes — how to buy OpenAPI advanced quotes (no price shown)
- https://developer.webull.com/apis/docs/reference/option-snapshot — full response schema for options snapshot (no delay field)
- https://developer.webull.com/apis/docs/reference/option-contract-list — full request schema for option contract list
- https://developer.webull.com/apis/docs/faq — general FAQ, "what can I build" use cases, no extra API fees statement
- https://developer.webull.com/apis/docs/trade-api/faq — trading API FAQ
- https://developer.webull.com/apis/docs/trade-api/getting-started — Individual/Institutional application process, sandbox isolation statement
- https://developer.webull.com/apis/docs/about-open-api — platform overview
- https://developer.webull.com/apis/docs/resources — support contacts, legal disclosure library link
- https://www.webull.com/help/faq/647-Webull-Market-Data-Non-Professional-Disclaimer — non-professional subscriber definition (full page text)
- https://www.webull.com/help/faq/126-What-market-data-is-available-on-Webull — retail app OPRA/Level 2 pricing (does not apply to OpenAPI per above)
- https://developer.webull.com/apis/llms.txt — doc index used to enumerate all pages checked
- https://github.com/webull-inc/webull-openapi-python-sdk — SDK repo (Apache-2.0 license; README has no rate-limit/ToS content)

## What I could NOT find or verify

- The exact price of the OpenAPI-specific "OPRA Real-Time Non-display"
  subscription (it's behind a logged-in portal).
- Any published OpenAPI-specific Acceptable Use Policy / License Agreement
  text (the checkbox agreement shown at app-key-registration time is not
  published on the docs site).
- Explicit redistribution / display-to-others / quote-storage-duration
  restrictions specific to OpenAPI data (only the general retail
  non-professional-subscriber disclaimer was found, and it doesn't say
  whether/how it binds OpenAPI usage).
- An explicit statement on whether a production market-data API key can
  authenticate against the sandbox host or be otherwise combined with sandbox
  trading (only inferred from documented host/credential separation).
- Any aggregate (cross-endpoint) rate limit — the "300 requests per 60
  seconds" figure in the Market Data API FAQ is unreconciled with the
  per-endpoint rate-limits table and I could not confirm which one is
  authoritative.
- Whether the standard NYSE/Nasdaq/OPRA "Non-Professional Subscriber"
  certification framework (found on webull.com, not developer.webull.com)
  legally covers a personal algorithmic trading bot, or whether running an
  automated bot on your own account makes you a "Securities Professional" by
  the definition quoted in §2 — this is a legal question the primary sources
  don't resolve either way, and I am not qualified to interpret securities law
  on the user's behalf.
