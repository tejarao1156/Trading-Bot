# Overnight-session facts, 2026-09-27 (Sunday evening ET)

Read-only fact-finding. No repo files other than this one were modified, no
Webull order was placed/cancelled/previewed, no secret value printed, no
service restarted, `.env`/plist/settings untouched.

Time of research: 2026-09-27, ~18:00-22:15 UTC log timestamps / ~14:00-18:15 ET.
It is Sunday; TSLA options last traded Friday 2026-09-25 09:30-16:00 ET.

---

## 1. Do US single-stock equity options (TSLA) trade overnight?

**No.** Every primary source read agrees: single-stock equity options trade
only the regular session, 09:30-16:00 ET (a few names get a 16:00-16:15 ET
"curb"/extended close; TSLA is not a broad-based ETF and is not in that
exception). Nothing resembling an overnight or 24-hour single-stock-options
session exists at any exchange checked.

- **Cboe**, `https://www.cboe.com/about/hours/us-options/` (fetched;
  robots.txt for `www.cboe.com` disallows only `/book/` and
  `*market_statistics/volume_reports/`, this path is not covered):
  Equity options (Cboe BZX/C2/EDGX) trade a **Core Trading Session 09:30-16:15
  ET**, order acceptance opens 07:30 ET. Separately, **index options only**
  (SPX, VIX, XSP, RUT, on Cboe Options Exchange/C1) get **Global Trading Hours
  20:15-09:25 ET the next day** plus a 09:30-16:15 RTH and a 16:15-17:00 curb.
  The near-24-hour window is exclusive to that cash-settled index-option
  product line, not equity options.
- **Cboe**, equity-options extended-trading-hours FAQ,
  `https://www.cboe.com/document/tech-spec/document/technical-specifications/equity-options-extended-trading-hours-faq/`
  (fetched): confirms the equity-option extended sessions are **GTH 07:30-09:25
  ET** (morning) and **Curb 16:00-16:15 ET** (afternoon) only, restricted to a
  short list of very high-volume names (>150,000 contracts/day, >$50B market
  cap, >10M shares/day). No Sunday-evening or overnight window for equity
  options is described. (TSLA plausibly meets the volume/cap bar for GTH/Curb
  eligibility, but nothing read here says Webull routes retail orders into
  that window — **UNVERIFIED**, and moot: it still starts Monday 07:30 ET, not
  Sunday evening, and is a listing/order-acceptance window, not full trading.)
- **Cboe IR**, `https://ir.cboe.com/news/news-details/2021/...VIX-and-SPX-Options-to-Nearly-24-Hours...`
  (via search, not independently fetched — matches the hours page above):
  confirms the near-24-hour session is **SPX/VIX/XSP only**, launched 2021,
  and Cboe's own 24x5 FAQ PDF (`cdn.cboe.com/resources/24x5_Trading_FAQ.pdf`,
  not fetched directly) is the primary spec for it.
- **Nasdaq**, `https://www.nasdaqtrader.com/Trader.aspx?id=optionshours`
  (fetched; `nasdaqtrader.com` has no robots.txt — a probe returned its own
  404 page, not a disallow): Nasdaq Options Market / PHLX / BX Options /
  ISE / GEMX / MRX all list **09:30-16:00 ET** for equity/ETF/index/currency
  options (a short list of ETFs — SPY, QQQ, IWM, DIA — to 16:15 ET). No
  overnight session for any Nasdaq options exchange.
- **OCC**: **not independently fetched** — `theocc.com` serves a Cloudflare JS
  challenge to both `robots.txt` and normal pages from this environment, so I
  could not read it directly and did not attempt to bypass the challenge.
  What I have on OCC is search-snippet corroboration only (product-spec page
  titles), consistent with Cboe/Nasdaq. **Mark OCC as UNVERIFIED-by-direct-read**,
  though the claim is not load-bearing on its own — two other primary
  exchange sources already agree.

**Conclusion for part 1:** TSLA options will not trade again until Monday
2026-09-28 09:30 ET (09:30-16:00 ET regular session; TSLA is presumably
liquid enough for Cboe's 07:30-09:25 ET equity-option GTH morning window in
principle, but that is still Monday morning, not Sunday evening, and whether
Webull retail even exposes it is unverified).

## 2. What Webull's own overnight session covers

- `https://www.webull.com/help/faq/10988-All-About-Overnight-Trading`
  (fetched; `www.webull.com` robots.txt disallows `/api/*`, `/webull-oas-center/*`
  and query strings containing `source=`/`inviteCode=`/`?theme*` — `/help/faq/`
  paths are not covered):
  > "Select stocks and ETFs are available to trade in the overnight session,
  > determined in part by Blue Ocean internal risk controls. Please note,
  > options and bonds are not tradeable in the overnight session."
  Hours: **20:00-04:00 ET, Sunday through Thursday** (i.e., no Friday-night
  session; the first overnight window of the week opens Sunday 20:00 ET).
- `https://www.webull.com/help/faq/10960-What-are-the-trading-hours-for-stock-and-ETF-orders`
  (fetched): lists Pre-Market 04:00-09:30 ET, Regular 09:30-16:00 ET,
  After-Market 16:00-20:00 ET, and separately notes "options (with certain
  index and equity exceptions), warrants, rights, OTC stocks, and fractional
  shares" are not available in extended hours generally — consistent with
  #1's index-only exception.
- `https://www.webull.com/help/faq/356-Can-I-trade-during-extended-hours-on-Webull`
  (fetched): does not add options-specific detail.
- Corroborating trade press (not Webull's own site, background only):
  PR Newswire / Yahoo Finance coverage of "Webull Launches Consolidated
  Market Data Feed for Overnight Trading" describes the overnight venue as
  **Blue Ocean ATS** (an alternative trading system, not an exchange) plus
  "Bruce Markets," both equities-only, 20:00-04:00 ET Sun-Thu.

**Conclusion for part 2:** Webull's overnight session is stocks/ETFs only, by
design (per Webull's own FAQ, options are explicitly excluded), 20:00-04:00
ET Sunday-Thursday. It has nothing to do with TSLA options.

## 3. What Webull market data returns during the overnight session

- Stock/ETF **streaming Snapshot** message
  (`https://developer.webull.com/apis/docs/market-data-api/data-streaming-api/`,
  fetched; `developer.webull.com/robots.txt` returns HTTP 404 — no robots.txt
  file, i.e. no crawl restriction declared) documents 24 fields including six
  `ovn_*` fields: `ovn_trade_time`, `ovn_price`, `ovn_high`, `ovn_low`,
  `ovn_volume`, `ovn_change`, `ovn_change_ratio`, alongside the regular
  (`price`/`open`/`high`/...) and extended-hours (`ext_*`) fields. The doc
  text does not explain the fields further, but their existence, in a
  schema the page says supports "Stocks, Futures and Crypto," is
  itself the documented fact: Webull's own market-data schema carries a
  **separate overnight bucket for stocks**, distinct from regular and from
  pre/after-market extended-hours.
- **Option snapshot** endpoint
  (`https://developer.webull.com/apis/docs/reference/option-snapshot/`,
  fetched): documented only as `GET /market-data/options/snapshots/list`,
  "Retrieves a real-time option snapshot (price, change, volume, best
  bid/ask). US options only," with no field list and **no `ovn_*` fields and
  no statement of overnight behaviour** anywhere on the page.
- **What it actually returns 20:00-09:30 ET is therefore UNVERIFIED** — I did
  not find it documented, and did not have a live, in-window (options-closed)
  Webull API/app session to test it against directly (this task is read-only
  against the running bot, which currently reports its own Webull DATA
  reader unarmed — see operator's note on `.env` line 43, not independently
  probed). The only related fact this repo's own code has actually
  *measured* against a comparable vendor (stockanalysis.com, used for stock
  spot display, not options) is that the vendor keeps its "open" flag true
  and **replays the last after-hours print all night** rather than returning
  nothing or a live number (`src/tbot/data/quote.py:23-44`, measured live at
  01:44 ET 2026-09-09). By extension it would not be safe to assume a
  Webull option snapshot read overnight is "no data" — replaying the last
  quote is at least as plausible as an empty/null response, and neither is
  confirmed. Treat as **UNVERIFIED** in either direction.

## 4. What the bot itself does, Sunday 20:00 ET -> Monday 09:30 ET

### Code

- `src/tbot/market_calendar.py:37-96` (`ET`, `session_for`): the bot's
  entire notion of a trading session comes from
  `pandas_market_calendars.get_calendar("NYSE")`, i.e. the ordinary
  09:30-16:00 (or 09:30-13:00 on an early close) equity session.
  `market_calendar.py:39-40` states the design decision explicitly:
  > "Equity options trade the regular session only; there is no
  > extended-hours options market, so the equity session bounds are the
  > options session bounds."
  `session_for(day)` returns `None` for a Saturday/Sunday (not in the NYSE
  schedule index) and a `Session` object bounding Monday's 09:30-16:00 ET
  otherwise. There is no Cboe-GTH, no Webull-overnight, and no pre/post
  extended-hours concept anywhere in this function.
- `src/tbot/engine.py:884-888` (`Engine.tick`):
  ```
  session = session_for(local.date())
  market_open = session is not None and session.contains(local)
  ```
  From Sunday 20:00 ET through Monday 09:29:59 ET, `session_for` on Sunday
  returns `None` (weekend) and on Monday returns a `Session` whose `.contains`
  is `False` until 09:30:00 ET — so `market_open` is `False` for the entire
  window the task asks about.
- `src/tbot/ops/health.py:708-715` (`CapabilityLadder._target`): the very
  first check is
  ```
  if not market_open:
      return Level.L0_HALTED, "market closed"
  ```
  — checked ahead of the venue, the kill switch, and every data-quality gate,
  because (per the comment at `health.py:711-713`) "when there is nothing to
  trade into there is nothing to close into either, and L0 is the only level
  that stops both."
- `src/tbot/engine.py:1125-1137`: the cycle returns **before** reconcile,
  before exits, before any entry proposal, whenever `not market_open`:
  ```
  if not market_open or acting.is_halted:
      ...
      result.elapsed_s = time.monotonic() - started
      return result
  ```
  Reconcile (`engine.py:1139+`, step 4) and everything after it — exits,
  entries, order submission — is downstream of this return and simply does
  not run while the market is shut. **No trading, no reconcile, no exits,
  while `market_open` is False.**
- Ingestion is deliberately different from trading: `engine.py:901-922`
  runs chain/news ingest **unconditionally**, "even outside the session, so
  learning and the event study keep receiving data on a closed day."
  - Chain refetch while shut is throttled to at most once per
    `closed_chain_poll_s` (default **900s = 15 minutes**,
    `engine.py:507`, `_chain_due` at `engine.py:4845-4874`), because
    (`engine.py:4851-4855`) the book is frozen and open interest is T-1
    regardless, so refetching every cycle "spent ~88,000 requests across a
    weekend to learn nothing."
  - News polling is explicitly **not** backed off (`engine.py:524-527`):
    "stories break overnight and at weekends, and news is the binding
    factor on every candidate" — so news keeps polling every ~60s cycle
    all night.
  - The dashboard/equity/drawdown/consecutive-loss figures are recomputed
    every cycle regardless of session so they stay current "overnight and
    through a weekend, which is exactly when an operator has time to act on
    them" (`engine.py:972-999`).
- The strategy also never intends to hold a position overnight in the first
  place: standing sells are DAY orders that the venue itself expires at the
  close (`engine.py:3573-3579`), and positions are flattened at the bell by
  the `SESSION_END` exit rule (`engine.py:4497-4501`, `app.py:1497-1498`:
  "this universe is never held overnight").

### Live confirmation (2026-09-27, ~18:09-18:12 ET / 22:09-22:12 UTC), read-only

- `GET http://127.0.0.1:8787/api/status` →
  `"market_open": false, "level": "L0", "run_state": "live", "cycles": 21`,
  `"cycle_at": "2026-09-27T18:09:02.753182-04:00"` — the live process,
  right now, is `market_open: false` at level `L0`, and it is still cycling
  (`cycles` incrementing), i.e. alive and ticking, not stopped.
- `logs/tbot.err.log` tail, same window: `"18:08:02 L0: market closed"` and
  `"18:09:02 L0: market closed"` one cycle apart (~60s, matching
  `cycle_seconds: 60` in `config.py:393`), each preceded by a run of ~15-20
  HTTP GETs to news/RSS sources (stocktwits, Bing News, Fool, PRNewswire,
  GlobeNewswire, SEC EDGAR, Benzinga, Electrek, Seeking Alpha, Teslarati,
  InsideEVs, Investing.com, CNBC, Nasdaq trade-halts feed — several
  returning `304 Not Modified`, correctly cached-and-replayed rather than
  treated as empty per this repo's own 304-handling rule) — i.e., news
  ingest is visibly still running every cycle overnight, exactly as the code
  above says it should.
- `GET .../api/blockers`: `"market_open": false, "level": "L0"`, chain
  attempt log shows `"webull_chain: not asked (api.webull.com: breaker open
  (777s))"` and `cboe_delayed` priced from a book **50.0h old** (frozen
  since Friday's close, correctly flagged past its freshness ceiling and
  not used to price anything) — consistent with the chain being un-refetched
  over the weekend rather than the process being stuck.
- `GET .../api/freshness`: `"book_age_s": 76711.98` (~21.3h),
  `"book_age_at_least_s": 180574.7` (~50.2h floored by the calendar per
  `market_calendar.age_at_least_s`), `"acting_on": "recorded"` — the book is
  visibly, numerically stale, not silently presented as current.
- `GET .../api/webull`: `"connected": true, "halted": false`, zero open
  `positions`, most recent trade closed 2026-09-25 by `"closed_by":
  "session_end"` — no position is being carried into the weekend, matching
  the SESSION_END design above.

### Direct answer

Between Sunday 20:00 ET and Monday 09:30 ET the bot **holds at L0**
(`L0_HALTED`, reason `"market closed"`): it does not trade — no reconcile,
no exits, no new entries, because `engine.tick` returns before all of those
whenever `market_open` is `False`. It **does poll**: news every ~60s cycle
(deliberately not backed off) and the option chain at most once every 15
minutes while shut, purely for learning/dashboard purposes, never to act on.
This matches the currently-running live process exactly (`level: "L0"`,
`market_open: false`, `cycles` still incrementing, log repeating
`"L0: market closed"` every cycle with news HTTP traffic visible and chain
fetch skipped).

## Reconciling the operator's "overnight market opens in two hours"

Two different real things open around Sunday evening, and neither is TSLA
options:

1. **Webull's own overnight session** (stocks/ETFs only, Blue Ocean ATS)
   opens **20:00 ET Sunday**. TSLA *stock* could, per Webull's own product,
   trade there — but Webull's own FAQ says options are explicitly excluded,
   and this bot trades TSLA options, not the stock.
2. **Cboe's Global Trading Hours for SPX/VIX/XSP/RUT index options** opens
   in the same Sunday-evening window (Cboe's own materials give ~20:15 ET on
   weeknights; a secondary search source describes Sunday's own start
   slightly differently — **that discrepancy is unresolved and immaterial**
   here). It is index options only, never single-name equity options.

Single-stock TSLA options trade **09:30-16:00 ET only**, per Cboe's and
Nasdaq's own hours pages, and the bot's own calendar module encodes exactly
that ("there is no extended-hours options market"). Nothing about TSLA
options opens at 20:00 ET tonight; the next TSLA-options session is Monday
2026-09-28 09:30 ET.

## What was and was not verified

Verified by direct fetch/read (primary source, this session):
- Cboe equity-options hours (09:30-16:15 core; no overnight) — `cboe.com` x2
- Cboe SPX/VIX/XSP/RUT GTH being index-only, near-24h — `cboe.com`
- Nasdaq options hours (09:30-16:00/16:15; no overnight) — `nasdaqtrader.com`
- Webull overnight session = stocks/ETFs only, options excluded, 20:00-04:00
  ET Sun-Thu — `webull.com/help/faq/10988`, `.../10960`
- Webull stock/ETF streaming snapshot has `ovn_*` fields; option-snapshot
  endpoint doc has none — `developer.webull.com`
- Bot's calendar/session code and its live behaviour right now — file:line
  citations above, plus live `/api/*` reads and log tail, all read-only

Explicitly UNVERIFIED (said so rather than guessed):
- OCC's own hours page (Cloudflare-blocked from this environment)
- What a live Webull option-snapshot call actually returns during the
  20:00-04:00 ET window (not documented; not tested against a live
  options-closed window in this session)
- Whether Webull's retail platform exposes Cboe's equity-option GTH/Curb
  windows to any customer, TSLA included
- The exact Sunday-vs-weeknight start time of Cboe's index-option GTH
  (two sources gave different times; doesn't change any conclusion above)
