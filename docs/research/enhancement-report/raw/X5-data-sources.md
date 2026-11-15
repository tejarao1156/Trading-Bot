# X5: Data we could add, where to get it, what it costs, what we may legally use

Date of research: Sunday 2026-11-15 (US markets closed). Agent prefix: X5. Report only. No repo file was changed. No vendor account, API key or purchase was used. Every web request used the header `User-Agent: Mozilla/5.0 (compatible; research-check)` and no name, email or account id.

Tags: [V] verified (source and date given). [NV] not verified. Evidence tiers: T1 measured in our own data (n and dates given). T2 primary source. T3 secondary source. T4 reasoning only. No promise of profit is made anywhere in this report.

## 1 Scope and method

**What I read in the repo (whole file unless marked partial).**

| Item | Read |
|---|---|
| CLAUDE.md | sections 1-3, 5-8 and "Working practice" (lines 1-210 and 745-1115). Section 4 only by search, not in full. |
| docs/audit/research/LEDGER-what-has-been-tried.md | whole (231 lines) |
| docs/TEJAS-REVIEW.md, docs/long-term.md, docs/audit/research/long-term-data-availability.md, docs/REPORT-data-sources-2026-09-18.md, docs/PRD-webull-market-data.md, docs/MISSING-INPUTS.md | whole |
| docs/PRD-databento-realtime-and-today.md | lines 1-330 and 440-649 (T8-T11 not read) |
| docs/audit/research/data-purchase-design-2026-10-16.md | lines 1-210 (sections 6-8 not read) |
| docs/audit/research/data-sources-and-ibkr.md | lines 1-200 and 300-540 (IBKR detail and source-check appendix not read) |
| docs/audit/research/data-capture-enhancement-audit-2026-11-11.md, external-best-practices-data-capture-2026-11-11.md, data-storage-completeness-2026-11-09.md | whole |
| docs/STRATEGY-DATA-MAXIMAL-CAPTURE-PLAN-2026-11-13.md | lines 1-140 only |
| docs/research/research.md, docs/research/README.md, docs/research/enhancement-report.md | summary parts only |
| docs/research/free-us-option-chain-data-sources-for-tsla-quotes-oi-volume-.md | first 60 lines only. The other `docs/research/*.md` notes (3 Sep 2026 scans) were NOT read, so I make no claim that they hold or lack anything. |
| docs/audit/webull-api-terms.md, docs/audit/LIVE-DATA-BACKLOG.md | parts |
| src/tbot/data | sources.py (header and the sec_edgar spec), databento.py (header), rates.py (header), nasdaq_chain.py (header), webull_chain.py (constants). Other modules by search only. |

**What I queried live (read-only).** Vendor pages for Databento, Massive (ex-Polygon), ThetaData, ORATS, Tradier, Alpaca, Interactive Brokers, Cboe (DataShop, VIX CSV, VX futures CSV), OPRA fee schedule, FRED, SEC, FINRA and Webull OpenAPI (rate limits, changelog, bars, streaming). I checked robots.txt for 14 hosts before relying on them. I never executed a downloaded file. PDFs were parsed in memory only.

**What I read on this machine (read-only).** `ls`, `du`, `df`; pyarrow metadata and column reads of `~/.trading-bot/parquet/option_book` (44 partitions, 6,368,571 rows); `sqlite3 -readonly` on `tbot.sqlite3` table `databento_spend`; `grep -c` on `logs/tbot.err.log`.

**Counts.** 14 robots.txt checks. About 45 vendor page or file fetches. 1 sqlite table queried. 44 parquet partitions read.

**A note on file names.** The brief names `ledger.sqlite3`. That file is 0 bytes [V `ls -la ~/.trading-bot`, 2026-11-15]. The live ledger is `tbot.sqlite3` (265 MB) [V].

## 2 Findings

### 2.1 What we use now, and what was rejected

| # | Finding | Tag and source |
|---|---|---|
| F1 | The option chain comes from Webull OpenAPI only. The operator made Webull the only chain source on 2026-09-27. The Nasdaq client was removed. | [V] src/tbot/data/nasdaq_chain.py:1-20; docs/audit/DESIGN-webull-only-2026-09-27.md (cited in that header) |
| F2 | The OPRA "Real-Time Non-display" entitlement on our Webull data key went live on 2026-09-24 (`delay_minutes` 0.0, 10 of 10 contracts with sizes). The price of that OpenAPI entitlement is behind a login. | [V] docs/audit/LIVE-DATA-BACKLOG.md:72; [NV] price |
| F3 | Other feeds in use: Pyth and stockanalysis (spot vote), Treasury CSV (rates), about 19 RSS feeds and SEC data.sec.gov (news), Databento historical (research only, behind a $100 guard). | [V] src/tbot/data/rates.py header; sources.py:1530; databento.py header |
| F4 | Rejected earlier, with reasons in code: Nasdaq chain (robots `Disallow: /` and "any process, whether automated or manual" in its legal page); Yahoo chain; Cboe delayed-quote JSON (page says auto-extraction is "STRICTLY PROHIBITED"); Google News (robots); consumer OPRA subscription (does not carry to OpenAPI). | [V] nasdaq_chain.py:1-20; config.py:2209; docs/research/free-us-option-chain...md finding 7; docs/MISSING-INPUTS.md section 2 |
| F5 | No VIX, VIX9D, VIX3M, SKEW or VX-futures data exists anywhere in `src/tbot`. No market-wide context is stored beside a decision. SPY and QQQ 1-minute watch bars exist (24 files each). | [V] grep -ri vix src/tbot returned no file; ls ~/.trading-bot/bars (35 TSLA, 24 QQQ, 24 SPY files); docs/audit/research/data-capture-enhancement-audit-2026-11-11.md "Cross-strategy gaps" |

### 2.2 What we hold and how dense it is

| # | Finding | Tag and source |
|---|---|---|
| F6 | The recorded option book holds 6,368,571 rows in 210,096,776 bytes (33.0 bytes per row), 44 date partitions, 2026-09-16 to 2026-11-13. It has 44 columns incl. bid, ask, sizes, iv, greeks, open_interest, quote age and source. | [V] pyarrow metadata read, 2026-11-15 |
| F7 | A full day costs 7.3 to 7.7 MB on disk: 2026-10-28 has 388 session snapshots, 226,811 rows, 7.32 MB; 2026-10-29 has 387, 243,545 rows, 7.69 MB. n=2 full days. | [V] T1 |
| F8 | The session cadence collapsed in the last four trading days. Snapshots between 09:30 and 16:00 ET: 10 Nov 30 (median gap 419 s); 11 Nov 81 (211 s); 12 Nov 71 (239 s); 13 Nov 32 (239 s). Earlier days: 28 Oct 388, 29 Oct 387, 2 Nov 307, 5 Nov 311, 9 Nov 224 (about 60 s). | [V] T1, same read |
| F9 | The log shows the chain refused the cycle ("hot coverage ... below the 90% floor") on 503, 510, 383 lines for 11, 12, 13 Nov (512 on 10 Nov). It was 126 on 2 Nov and 95 on 5 Nov. The cause is not proven. | [V] grep -c on logs/tbot.err.log; cause [NV] |
| F10 | The 21 Oct 2026 earnings window (the capture the 16 Oct plan called irreplaceable) is missing. There is no partition for 20 or 21 Oct. 22 Oct has 70 snapshots starting 13:02 ET, so the 09:30-10:45 reaction window is absent. The Databento ledger has no request after 2026-10-14, so nothing was bought as a replacement. | [V] partitions list; snapshot_ts min/max; databento_spend query; plan: docs/audit/research/LEDGER-what-has-been-tried.md row N2 |
| F11 | Databento ledger on 2026-11-15: 125 rows. 116 SETTLED (vendor estimate $23.47) and 9 RESERVED (estimate $2.93). Guard-counted total about $33.0 of $100. 56 OPRA cbbo-1m requests, 49 definition, 20 XNAS.ITCH ohlcv-1m. About 34 single historical sessions from 2018-09 to 2024-08 (stress and earnings dates) were bought for the shock test. | [V] sqlite3 -readonly; docs/audit/research/shock-falsification-test-2026-10-28.md |
| F12 | Disk: 35 GiB free, 26% used. `databento_cache` is 22 GB (every purchase is stored twice per the 16 Oct note). `parquet` 201 MB. `bars` 32 MB. | [V] df -h, du -sh |

### 2.3 Webull: the feed we already pay for

| # | Finding | Tag and source |
|---|---|---|
| F13 | Webull's changelog says on 2026-10-17: "Production rate limit for all Non-Display Solution (for Retail/Buy-side Inst) endpoints raised to 300/60s." The rate-limits page now lists option Snapshot, Tick and Historical Bars (Non-Display table only) at 300/60s production and 30/60s sandbox. The Display table carries no option endpoint and stays at 60/60s. Get Option Contracts (the listing endpoint) stays 60/60s. | [V] https://developer.webull.com/apis/docs/changelog.md and /rate-limits.md, fetched 2026-11-15 |
| F14 | Our code still holds `SNAPSHOT_REQUESTS_PER_60S = 60`, set on 27/28 Oct from the 27 Sep note, which quoted the older table. So the constant is 1/5 of the documented non-display ceiling for the snapshot endpoint. Whether our key is billed as "Non-Display (Retail)" is not proven. | [V] src/tbot/data/webull_chain.py:261; CLAUDE.md section 2; [NV] key class |
| F15 | The Webull MQTT stream covers stocks, ETFs, futures, crypto and event contracts. It does not list options. The option chain can only be polled over HTTP. | [V] https://developer.webull.com/apis/docs/market-data-api/data-streaming-api.md |
| F16 | Webull option historical bars: up to 180 days of minute bars and 5 years of daily bars, 20 symbols per query, 1,200 bars per call. These are trade bars (OHLCV), with no bid or ask. The contract-list `status` filter offers only LISTING and DELISTING. Whether bars exist for an expired OCC symbol is not shown. | [V] https://developer.webull.com/apis/docs/reference/option-historical-bars.md and option-contract-list.md; [NV] expired contracts |
| F17 | The Non-Display table also lists Earnings Calendar, Dividend Calendar, Filings and News Summary endpoints at 300/60s. Whether our entitlement covers them is not shown. | [V] rate-limits.md; [NV] entitlement |
| F18 | Webull publishes no OpenAPI acceptable-use text. The FAQ lists "algorithmic or quantitative trading" and "backtesting pipelines" as use cases. The agreement is shown only at app-key registration. | [V] docs/audit/webull-api-terms.md (fetched 2026-09-24) |

### 2.4 Vendors: fields, depth, latency, price (all fetched 2026-11-15 unless marked)

Prices are USD per month for an individual. "Delayed" means 15 minutes. `fit` columns: (i) live capture, (ii) backtest of multi-week option holds (the gap in docs/long-term.md section 7), (iii) tail and regime detection.

| # | Vendor and product | Fields | History depth | Latency | Price and page |
|---|---|---|---|---|---|
| F19 | **Databento OPRA.PILLAR** | Schemas cmbp-1, cbbo-1s, cbbo-1m, tcbbo, trades, ohlcv-1s/1m/1h/1d, definition, statistics (open interest), status. No greeks, no IV. | cbbo-1m, trades, ohlcv, definition, statistics from 2013-04-01. cmbp-1, cbbo-1s, tcbbo only from 2023-03-28. Data before 2023-03-28 is "subsampled", not packet captures; `bid_pb_00` and `ask_pb_00` are empty then. | Live: "Immediate publication, nanosecond-resolution timestamps". Historical publishes on a day boundary (T1 note, 194 min behind on 17 Sep). | Standard $199. Plus $1,500 (annual). Unlimited $4,000 (annual). Usage-based live OPRA ended 2025-06-03. https://databento.com/catalog/opra/OPRA.PILLAR (via fetch tool, model-summarised); https://databento.com/blog/introducing-new-opra-pricing-plans [V]. |
| F20 | Databento OPRA licence | Personal OPRA licence $1.25 per display or non-display device a month; Databento adds a 2.9% Stripe fee on licence fees. Standard monthly total = 199 + 1.25 + 0.04 = **$200.29**. Commercial $2,000 per firm. Credits ($125) "can be used towards the cost of the first month of a subscription plan" and expire after 6 months. | | | https://databento.com/docs/portal/live-data.md and https://databento.com/docs/faqs/usage-pricing-and-data-credits.md [V]. This settles the contradiction in docs/PRD-databento-realtime-and-today.md section 1. |
| F21 | Databento plan history rule | "Each plan also provides free historical data, with the amount of included history varying by schema." The catalog page (fetch tool) shows L0 schemas (ohlcv, definition, statistics, status) "13+ years" and L1 schemas (cbbo, tcbbo, cmbp-1, trades) "Last 12 months" on Standard, "3 years" on Plus, "13+ years" on Unlimited. | | | https://databento.com/blog/upcoming-changes-to-pricing-plans-in-january-2025 [V]; catalog page [V by fetch tool]. Whether "included" means $0 per GB for a Standard user is [NV]; check the free `metadata.get_cost` under a subscription. |
| F22 | Databento historical unit price | CBBO-1m $2.00 per GB (our ledger reproduces it: 1,891,818 rows x 80 B = $0.2819). The vendor PDF also holds TCBBO $210, Trades $280, OHLCV-1s/1m $280, OHLCV-1h/1d $600, Definition $5, Statistics $11, CMBP-1 $0.16 per GB (from the 16 Oct note). I fetched the PDF (25,075 bytes, HTTP 200) and the table layout matches; its fonts hide most digits, so only the $2.00 is re-proved. | | | https://databento-media.s3.us-east-1.amazonaws.com/media/opra-unit-pricing.pdf [V partial] |
| F23 | **Massive (ex-Polygon)** options | Basic $0: end of day, 2 years, 5 calls a minute. Starter $29: delayed, 2 years, greeks, no quotes. Developer $79: delayed, 4 years, trades, greeks, no quotes. **Advanced $199**: real time, 5+ years, quotes, trades, greeks, flat files, websocket. Indices Advanced $99 real time (VIX family). All plans `license_type: personal`. | 2 to 5+ years | Real time only on Advanced | https://massive.com/pricing?product=options (embedded plan JSON) [V]. polygon.io now answers HTTP 301. |
| F24 | **ThetaData** options | Free: EOD only, first access 2023-06-01, 1 day delay, 30 requests a minute. Value $40: 1-minute NBBO quotes, open interest, OHLC, from 2020-01-01, real time, 2 concurrent requests. Standard $80: tick-level quotes, trades, IV and first-order greeks, option-chain snapshots, from 2016-01-01, 4 concurrent, 10,000 streamed contracts. Pro $160: from 2012-06-01, full trade stream, 2nd and 3rd order greeks, 8 concurrent. | 2012-2023 start by tier | Real time (Free: 1 day) | https://thetadata.net/pricing and https://thetadata.net/docs/Articles/Getting-Started/Subscriptions.html (tier table via fetch tool) [V]. Page also says "1 year of free historical EOD"; it conflicts with the 2023-06-01 start. Both recorded. |
| F25 | **ORATS** data API | Delayed $199 (20,000 requests a month): EOD strikes with bid, ask, smoothed IV and greeks, gathered 14 minutes before the close, back to 2007, about 6,000 symbols. Live $299 (100,000 requests). Live Intraday $599 (1,000,000 requests, 1-minute history from August 2020). All-In $899 (page shows $1,395 list less $496). Tools add-ons $99 to $299. No stock prices. No free trial. | EOD 2007; 1-minute 2020-08 | Delayed 15 min or live | https://orats.com/data-api [V] |
| F26 | **Tradier** | Lite $0 a month, $0.35 per option contract, API included. Real-time options for brokerage account holders only. Greeks hourly (ORATS). No history for expired options. Sandbox 15 minutes delayed. 120 requests a minute (production), one streaming session. | live only | Real time (account holders) | https://tradier.com/individuals/pricing [V]. Data rules: docs.tradier.com copy fetched 2026-10-01 (page updatedAt 2026-02-05). Live re-fetch on 2026-11-15 returned 404 pages, so the data rules are [V as of 1 Oct] only. |
| F27 | **Alpaca** | Basic $0: options "Indicative Pricing Feed" (not real OPRA quotes). Algo Trader Plus $99: OPRA feed, 1,000 quote subscriptions, 10,000 calls a minute. Historical options only since February 2024. | 2024-02 | Real time on Plus | https://docs.alpaca.markets/us/docs/about-market-data-api.md and historical-option-data.md [V] |
| F28 | **Interactive Brokers** | OPRA Top of Book L1 $1.50 (waived above $20 commissions). Cboe Streaming Market Indexes $3.50. Snapshot bundle $10. 100 lines default; $30 per extra 100. Needs an IBKR Pro account. | n/a | Real time | https://www.interactivebrokers.com/en/pricing/market-data-pricing.php [V]. That the index bundle carries VIX is [NV] (third-party only, per the 1 Oct brief). |
| F29 | **Cboe DataShop** | Option Quotes: 1-minute or N-minute NBBO with sizes, OHLC, volume; optional open interest and Calcs (IV, greeks). Whole-market historical orders. | January 2012 to present | Intraday files delayed 15 min; daily files next morning | https://datashop.cboe.com/option-quote-intervals [V]. **Price [NV]**: it appears only after choosing symbols and dates in the cart. robots.txt: `crawl-delay: 10`, `Disallow: /*?*`; I waited 11 s between fetches. |
| F30 | Cboe LiveVol Pro (platform) | A screen product, not an API. $420 per user a month month-to-month (Cboe filing, effective 13 Feb 2025). | | | [T3] web-search summary of Cboe's own notice; page not opened. |
| F31 | OptionMetrics IvyDB, Nasdaq Data Link | OptionMetrics robots allow all (crawl-delay 10). No public price found. Nasdaq Data Link robots disallow `/api/*.csv`, `/api/*.json` and similar for crawlers. I did not read either product page. | | | [NV] |

### 2.5 Free sources that are new to this repo

| # | Source | Fields and depth (all measured 2026-11-15) | Terms and robots |
|---|---|---|---|
| F32 | Cboe VIX family CSV, `https://cdn.cboe.com/api/global/us_indices/daily_prices/{VIX,VIX9D,VIX3M,SKEW}_History.csv` | VIX from 1990-01-02, VIX9D from 2011-01-04, VIX3M from 2009-09-18, SKEW from 1990. Last row 2026-11-13: VIX close 19.30, VIX9D 17.82, VIX3M 20.62, SKEW 147.14. Daily OHLC, one file each. | `cdn.cboe.com/robots.txt` returns HTTP 403 (unreadable). `www.cboe.com/robots.txt` disallows only `/book/` and volume reports. The Cboe terms page for these files was not read. **Status: CONDITIONAL.** |
| F33 | Cboe VX futures per-expiry history, `.../futures/market_statistics/historical_data/VX/VX_YYYY-MM-DD.csv` | Columns: trade date, open, high, low, close, settle, change, volume, EFP, open interest. Example VX_2026-12-16.csv starts 2026-03-23. The older `settlement/csv?dt=` URL returned AccessDenied. | Same as F32. **CONDITIONAL.** |
| F34 | FRED series VIXCLS (daily VIX close) | Latest observation 2026-11-12 = 18.70, posted 2026-11-13 08:38 CST (one day behind Cboe's own file). Notes carry "Copyright, 2016, Chicago Board Options Exchange, Inc. Reprinted with permission." The API needs a free key. Real-time period parameters `realtime_start` and `realtime_end` let a query return what was known on a past date. | api.stlouisfed.org robots: allow all, `Crawl-delay: 2`. Terms: key required; no quoted rate number; third-party series need the owner's permission for any use beyond "your own personal use". https://fred.stlouisfed.org/docs/api/terms_of_use.html |
| F35 | SEC `data.sec.gov` | `submissions` (162,131 bytes) and `companyfacts` (3,700,279 bytes) both returned HTTP 200 to the neutral agent. `www.sec.gov` returned 403 "Request Rate Threshold Exceeded" to the same agent. SEC states "no more than 10 requests per second". | The repo's sec_edgar spec already uses this host with no contact string (sources.py:1530). The SEC User-Agent contact rule is not on the developer page I read [NV]. |
| F36 | FINRA daily short-sale volume file, `cdn.finra.org/equity/regsho/daily/CNMSshvolYYYYMMDD.txt` | TSLA 2026-11-13: ShortVolume 8,156,573; TotalVolume 13,846,898; market "B,Q,N". This is trade-reporting-facility volume, not full exchange volume. | `cdn.finra.org/robots.txt` returns 403. Terms not read. **CONDITIONAL, low value.** |
| F37 | OPRA fee schedule | The Category 1 Non-Display fee "shall not apply" in a month when the recipient has "a single UserID (a single natural person)", "is not a broker-dealer and does not place more than 390 orders in listed options per day on average". Orders are counted by the exchanges' rules. Our own ledger holds 216 Webull orders from the 8 to 9 real-time sessions up to 16 Oct, so about 24-27 a day (T1, from LEDGER row N3; the session split is my division, [A]). | https://cdn.opraplan.com/documents/OPRA_Fee_Schedule.pdf, parsed in memory [V]. Cancel and replace counts as orders. |

### 2.6 Terms, point-in-time property and fit

Fit scale: Y = fits well, P = partly, N = does not fit. Status: USABLE, CONDITIONAL (a term is unread or unclear), REJECTED (a term forbids it).

| # | Source | Terms for automated personal use | Point-in-time property | (i) live | (ii) multi-week backtest | (iii) tail and regime | Status |
|---|---|---|---|---|---|---|---|
| F38 | Databento | Personal licence is "a non-professional individual's own investment decisions, research, or educational purposes" and "cannot be shared or leveraged for profit". The questionnaire sets the status. [V live-data.md] | Packet-captured quotes with `ts_recv` from 2023-03-28. Before that, subsampled; `ts_recv` equals the event time and flag `F_BAD_TS_RECV` is set. `instrument_id` to `raw_symbol` mappings "can change" between historical files. [V opra-pillar.md] | P (needs a new streaming client; the SDK is not installed per the 19 Sep PRD) | Y (best quote quality; needs the per-day definition join) | Y (2013 on; includes 2020 and 2022 stress, at subsampled quality) | USABLE |
| F39 | Massive | "Individual Use" plans: "personal, individual, and non-business use". [V https://massive.com/legal/terms] | Not stated [NV] | P | P (quotes only on Advanced) | P | USABLE, redundant |
| F40 | ThetaData | "Personal use only, no redistribution or business use." [V pricing page] | Not stated [NV] | Y (second source) | Y (NBBO from 2016 or 2020; IV and greeks from Standard) | Y | USABLE |
| F41 | ORATS | Terms: use the Service "solely for his/her own purposes", no redistribution. Clauses on retention and derived models not found in what I scanned. [V https://orats.com/terms, partial] | EOD "cleaned using Smoothed Market Values"; whether history is re-smoothed later is [NV] | N | P (EOD only, smoothed, not fills) | Y (IV history to 2007) | CONDITIONAL |
| F42 | Tradier | "Unless you are a Tradier Partner, Tradier APIs are entitled for personal use only" (1 Oct copy). Real-time data only for Brokerage account holders. Professional-status handling is not in the docs. | Live only; no expired-option history | Y (independent NBBO check) | N | P | CONDITIONAL |
| F43 | Cboe VIX and VX CSV | Page robots allow; CDN robots unreadable (403); terms not read. | As published daily; FRED copy is permission-marked | N | N | Y | CONDITIONAL |
| F44 | Cboe delayed-quote tables | "STRICTLY PROHIBITED" to auto-extract. | n/a | n/a | n/a | n/a | **REJECTED** (already, F4) |
| F45 | Webull OpenAPI | General retail Non-Professional disclaimer applies "solely for your personal, non-business use". OpenAPI agreement text unpublished. | Our own recorder stamps it. | Y (in use) | N (no quote history; bars are trades) | P | USABLE, text unread |
| F46 | SEC data.sec.gov | 10 requests a second; no contact string needed in practice (repo spec, 2026-10-03; re-tested 2026-11-15 HTTP 200). `www.sec.gov` gave 403 to the same agent. | `submissions` and XBRL facts carry filing dates | N | P | N | USABLE (data.sec.gov only) |
| F47 | Databento-hosted OPRA fee PDF | Encrypted; I could not read it. The OPRA-hosted copy (F37) parsed. | | | | | n/a |

### 2.7 One honest reading of the evidence

| # | Finding | Tag |
|---|---|---|
| F48 | The ledger found no tested idea with a measured edge. Data was never the binding constraint in any closed row. The binding constraints were one stock, one calm regime, 33 option sessions and the cost of the spread. | [V] LEDGER "Where we stand" and the consolidated list |
| F49 | So a new data source earns a place only if it (a) adds independent observations, (b) closes a measured capture hole, or (c) gives a second quote source for a cross-check. More live speed does not meet any of these tests. | [T4] reasoning from F48 |
| F50 | A multi-week hold cannot reach 30 independent windows from forward recording in less than about two years. At 4 weeks a window, 30 windows take 120 weeks. History is the only fast route. | [T4] arithmetic |

## 3 Enhancement points and gaps

All prices are USD. "One-off" means a purchase paid once, not a monthly fee. A recommendation here is for the operator to decide. The 70% rule in the LEDGER means no bot change ships on my word.

| ID | What is missing or could improve | Evidence tier and source | Why it matters | How to close it (no code) | Data needed | Rules touched | Prior work | Effort | Risk | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| X5-1 | Our Webull snapshot ceiling may be 5 times too low. Vendor docs say 300 requests per 60 s for non-display option snapshots since 2026-10-17. Our constant is 60. | T2 (changelog and rate-limits page, 2026-11-15) plus T1 (F8, F9 log counts) | More snapshots per minute means a denser book and fewer refused cycles. It costs nothing. | Run a record-only probe on a market day (needs the operator's market-hours authorisation). Read the 429 behaviour at 61 to 120 requests in 60 s on the snapshot endpoint only, never on contract-list (60/60 s). Keep the 900 s breaker in mind. The operator then decides the constant. | Same Webull key | Section 2 Webull ceiling (operator's own 27/28 Oct instruction); section 6 breaker per host; market-hours rule (probe only when allowed) | CLAUDE.md section 2; docs/audit/webull-rate-limits-2026-09-27.md (older table) | S | A 429 opens a 900 s breaker with no book and unpriced lots. Key class (Retail non-display) unproven. | DO |
| X5-2 | Find why RTH snapshots fell from about 390 to 30-81 a day on 10-13 Nov. | T1 (F8, F9) | Any backtest on `option_book` after 9 Nov is thin. The next earnings window (late January 2027) would be lost the same way. | Read the log lines around the first low day. Test the host-sleep, 429 and listing-refresh explanations one at a time. Exclude the degraded days from learning. | Existing logs | Section 5 degraded periods excluded; section 2 "a 200 is not health" | LEDGER cadence audit (6 of 12 sessions lost to host sleep, 16 Oct) | S | None (read-only) | DO |
| X5-3 | The 21 Oct 2026 earnings window is missing from every store. Buy it from Databento. | T1 (F10: no partition 20-21 Oct; 22 Oct from 13:02 ET; no ledger row after 14 Oct). Price T4 from T1 calibration. | It holds the only IV-crush and tail-pricing case since the plan was frozen (N2). It is the cheapest high-value item here. | Free `price` quote first. Then one session per request for 20, 21, 22, 23 Oct 2026, cbbo-1m plus definition. Mean whole-session cost was $0.2821 (n=10), so about $1.13 plus $0.03 definitions; reserve $1.45 with the guard margin. A filtered pull costs about $0.3. Store as tier O, never blended with the Webull book. | OPRA cbbo-1m, definition for 4 sessions | Recorded and modelled never blended; point-in-time; guard $100 and one-session-per-request lesson | N2 plan named this exact purchase as the fallback ("about $0.60-0.70 + definitions"); not done | S | Credit expiry unknown; vendor serves history a session late (fine for Oct dates) | DO (after the operator's approval) |
| X5-4 | Backtest data for multi-week holds (the gap in long-term.md section 7): a clean per-contract quote history over 14-90 days. | T2 docs (Databento OPRA: cbbo-1m since 2013-04-01), T1 calibration (byte model reproduces ledger), T4 cost | Without it, `long_term` can only be judged forward, 2+ years (F50). | After a free quote, buy one-minute stamps only: for each past session one cbbo-1m slice (for example 15:45) plus that day's definition. Arithmetic: 1/391 of $0.282 plus $0.0084 is about $0.009 a session, so about $31-33 for 3,430 sessions since 2013. Add entry-window slices (design W, $0.028-0.056 a session): $24-48 for the 850 sessions since 2023-04. Join by `raw_symbol` per day, not by `instrument_id`. | OPRA cbbo-1m slices, definition | Point-in-time; signals fire on bar close and fill on the next stamp; fees always charged; pessimistic fills (buy at ask, sell at bid); 30 independent windows (not 30 days); tier O apart from tier W | LEDGER N1 (RP-1: 120 sessions, $10-20 filtered); data-purchase-design-2026-10-16; long-term-data-availability.md verdict "No"; 34 stress sessions already bought | M (the per-day join is unbuilt engineering) | Pre-2023-03-28 data is subsampled with no venue fields. Splits (2020-08, 2022-08) change symbols. Overlapping holds shrink independent n. Cost model for narrow windows has a 1.73x anomaly in one old request. | DO (after the free quote and the operator's approval; cap about $50) |
| X5-5 | No VIX, VIX term or SKEW context is stored beside any decision. | T2 (files exist, F32-F34) plus docs/audit/research/data-capture-enhancement-audit-2026-11-11.md rank 5 | Gives a regime label and a crash flag (VIX9D above VIX, VIX above VIX3M) for free. | Record-only daily pull of the four CSVs and the active VX expiries (1 request a file, once after the close, with `If-Modified-Since`). Store fetch time. Use a value for date D only from the next session. Read the Cboe terms page first; if it forbids automation, use FRED VIXCLS (permission-marked) and accept a one-day lag. | VIX, VIX9D, VIX3M, SKEW, VX settle and open interest | Point-in-time (as-of next session); unknown is None; terms of service (section 8); no identity in requests; do not mix sources in one snapshot | M6 tested QQQ/SPY context only: "Not tested: news, earnings, VIX, order flow" (LEDGER row M6). External best practice: ext-best-practices section 3.1 | S | Terms unread; CDN robots 403. The M6 null says a context filter may still add nothing. | STUDY |
| X5-6 | No second option-chain source for cross-checks, and no IV or greeks history back to 2016. | T2 (ThetaData tier table, F24) | The 9 Nov data-storage audit found "no independent NBBO cross-check". It also gives a spare feed if Webull refuses cycles. | Step 1, $0: create the free tier and pull EOD for TSLA from 2023-06-01 at 30 requests a minute; compare with our book and with Databento on 10 dates. Step 2, one month of Standard $80 only if step 1 matches. Record as its own tier. | ThetaData EOD, then NBBO and IV | Never mix sources inside one snapshot; recorded and modelled never blended; terms (personal only); no identity | Oct 1 brief ladder (did not list ThetaData) | M | Needs a local terminal program [NV]; vendor quality unproven; adds a dependency | STUDY |
| X5-7 | Independent real-time NBBO for the fill-quality cross-check. | T2/T3 (Tradier docs copy; live docs 404) | Settles whether Webull's book at a fill instant matches the consolidated quote. | Operator reads the Tradier agreement and the professional-status rule, then opens a Lite account only if clear. Use the token in a host-only variable. Record in parallel for 5 sessions. | Tradier chain quotes (greeks hourly) | Never mix sources; no identity in requests (account opening is the operator's act); terms | MISSING-INPUTS 2.4 and 1 Oct brief rung 1 | S-M | KYC, "personal use only", professional-status trap, one streaming session, no history for expired options | STUDY |
| X5-8 | Passive-fill and markout data (OPRA trades and TCBBO) for the question N3 left open. | T2 (price per GB), T4 (print counts are an assumption: 0.5-2.0M a session) | At pay-per-GB, 33 sessions of TCBBO cost $258-1,033 (N3 note). Under a Standard plan the last 12 months of L1 history may be included. | One month of OPRA Standard: $200.29, and about $102 net if the remaining credit (about $98 on the estimate basis, [A]) is still valid and applies to the first month. First get a free quote under the subscription to see whether TCBBO shows $0. Disk first: 12 months of TCBBO is 10-40 GB. | TCBBO, trades for TSLA.OPT | Point-in-time; tier O; 30-observation floor | LEDGER N3 (passive execution, "cannot move a credence" for quotes alone); data-purchase-design section 5(c) | M | $200 for a question the ledger rated low (2% for passive alone). Whether L1 history is really $0 is [NV]. Disk. | STUDY |
| X5-9 | A smoothed IV and greeks history to 2007 for regime work. | T2 (ORATS page, F25) | Gives IV rank, term-structure and event-day history across 19 years. | One month of Delayed $199 allows 20,000 requests; if one request returns one chain-day, about 4,000 dates fit. One request per date may return a whole chain-day (a customer quote on the page implies it; the page does not say so, [NV]). Use only if X5-4 proves too hard. Never use for fills. | ORATS EOD strikes and monies | Recorded and modelled never blended (this is a cleaned tier); terms: retention clause unread | none | M | $199; smoothed data hides real spreads | STUDY (lower than X5-4) |
| X5-10 | Macro actuals and revisions (CPI, jobs) as known at the time. | T2 (FRED real-time parameters, F34) | The repo has event dates (BLS, Fed) but no actual values. | Operator registers a free FRED key; fetch with `realtime_start` set to the event date. | FRED series | Point-in-time; terms; no identity in requests (key signup is the operator's act) | docs/audit/research/event-calendar-bls.md (dates only); T01 closed FOMC on the tape | S | Low expected value (T01: 0 of 11 signals) | STUDY (low) |
| X5-11 | Two free Webull probes: option bars for an expired OCC symbol, and the earnings and dividend calendar endpoints. | T2 (F16, F17) | Expired-contract bars would give free trade-based history. Calendars would replace hand-built CSVs. | One read-only call each from the existing key on a closed day. Record the HTTP status and the first rows. | Webull key | Unknown is None; no secrets in logs (SDK logs headers on error, per the 19 Sep PRD) | PRD-webull-market-data section 1.7 (option bars worked, delayed) | S | Bars have no bid or ask, so they cannot price a pessimistic fill | STUDY |
| X5-12 | A disk and retention plan before new data lands. | T1 (F6, F7, F12) and the storage table below | 35 GiB is free. A whole-chain year of CBBO-1m would not fit. | Decide: filtered pulls, one stamp a day, parquet not CSV, and the duplicate-cache cleanup (about 22 GB, operator's go). | none | Local disk is primary store; bulk deletes need the operator's go | LEDGER operator action #2 and #3 | S | Deleting the wrong copy | DO |
| X5-13 | Confirm non-professional status and account owner before any new OPRA-derived subscription. | T2 (Databento questionnaire; OPRA fee schedule F37; Webull disclaimer) | A wrong answer moves the floor to $1,500 or $2,000 a month. | The operator answers the questionnaire as a natural person trading for own account. Keep orders per day well under 390. | none | Terms of service honoured (section 8) | PRD-databento section 6 items 11 | S | Legal reading is the operator's | DO |
| X5-14 | Real-time OPRA streaming from any second vendor (Databento $200.29, Alpaca $99, Massive $199, IBKR $1.50). | T2 prices; T1 F48 | Live speed is not the binding constraint. Webull already gives a 4.8 s median quote age at $0 extra. | Skip. Revisit only if X5-1 shows Webull cannot be densified and the operator wants a spare feed. | n/a | Never mix sources | PRD-databento section 1 verdict | L | Cost, new client code, a second licence | SKIP |
| X5-15 | OptionMetrics, Nasdaq Data Link, LiveVol Pro ($420), Cboe DataShop (price unknown), FINRA short volume, www.sec.gov scraping. | T3/NV | No priced path, no clear terms, or no fit to a 14-90 day TSLA hold. | Skip. | n/a | Terms (section 8) | n/a | n/a | n/a | SKIP |

### 3.1 Storage per day for the option data we would record

| Dataset | Records a day | Bytes a day | Per year (252 days) | Basis |
|---|---|---|---|---|
| Current Webull book, 60 s cadence (about 700-1,000 contracts, 13 expiries, up to 105 DTE) | 227k-244k rows | 7.3-7.7 MB parquet | 1.8-1.9 GB | [V] T1, n=2 full days (28 and 29 Oct) |
| Same book at 20 s | about 3 times | about 22 MB | about 5.5 GB | [T4] same rows per snapshot, same compression |
| Same book at 10 s, hot band only (about 270 contracts is 14 requests of 20) | hot rows times 6 | about 15-20 MB extra | about 4-5 GB extra | [T4]; 84 requests a minute for the hot band alone, under 300 and over 60 |
| TSLA whole chain, 1-minute NBBO (Databento cbbo-1m) | 1.89M-1.92M rows | 151-154 MB binary; 220-233 MB CSV | 38 GB binary; 55-59 GB CSV | [V] T1, two sessions; the 80-byte record is from the docs |
| Same, filtered to 45 DTE and within 30% of spot | about 0.44M rows (22.85%) | about 35 MB binary | about 8.8 GB | [V] T1 filter table (9 Oct) |
| One whole-chain stamp a day (about 4,840 rows) | 4.8k rows | about 0.39 MB | about 0.1 GB | [V] T1 (rows per minute is flat) |
| OPRA trades or TCBBO (TSLA) | 0.5M-2.0M prints [assumed] | trades 24-96 MB; TCBBO 40-160 MB | 6-24 GB; 10-40 GB | [NV] print count is an assumption from the 16 Oct note |
| Daily open interest (Databento statistics) | about 5,000 contracts, a few records each | under 1 MB | under 0.25 GB | [T4] |
| TSLA 1-minute bars | about 390 | 0.39 MB jsonl | 0.1 GB | [V] 32 MB over 83 files |
| VIX family and VX files | 1 row per file per day | under 1 KB | negligible | [T4] |

### 3.2 Monthly cost scenarios

| Scenario | Monthly cost | What it buys | What it unlocks | What it does not give |
|---|---|---|---|---|
| Free | $0 | Webull limit probe (X5-1); Cboe VIX/VX files (X5-5) or FRED; data.sec.gov; Tradier Lite account (needs KYC); ThetaData Free EOD (2023-06 on); the Databento credit as a one-off (about $98 of the $125 on the vendor-estimate basis if unexpired, [A]). | Regime context; a denser Webull book; the missing earnings window (about $1.5 of credit); 13 years of daily chain stamps (about $31-33 of credit); a cross-check source. | Live NBBO tick data; any edge. |
| Under $50 | $40 (ThetaData Value); one-off Databento buys of $1-50 | 1-minute NBBO and open interest from 2020-01-01, real time, 2 concurrent requests. | A second live chain source at 1-minute quality and a 6-year history. | IV and greeks history (Standard tier and up). |
| Under $200 | $80 (ThetaData Standard); $99 (Alpaca Algo Trader Plus; Massive Indices Advanced); $160 (ThetaData Pro); $199 (Massive Options Advanced; ORATS Delayed) | Standard: tick NBBO from 2016, trades, IV and first-order greeks, chain snapshots, 10,000 streamed contracts. ORATS: EOD smoothed chain to 2007. | A 10-year IV and greeks history; a second feed with real greeks. | Whole-chain tick history for Databento-style fill replay. |
| Over $200 | $200.29 (Databento OPRA Standard); $299, $599, $899 (ORATS Live, Live Intraday, All-In); $420 (LiveVol Pro, T3) | Databento: live OPRA, 12 months of L1 history (if free), all L0 history. | Passive-fill and markout studies on 250 sessions (X5-8), if the L1 history is free. | An edge. The ledger found none in any tested family. |

### 3.3 Ranked buy-or-skip list

| Rank | Item | Cost | Verdict | One-line reason |
|---|---|---|---|---|
| 1 | X5-3 Databento earnings window 20-23 Oct 2026 | about $1.2-1.5 one-off | BUY (operator approves) | A missing, planned, irreplaceable window; the cheapest item. |
| 2 | X5-1 Webull 300/60 s probe | $0 | DO | Documented ceiling is 5 times our constant; F8 and F9 show a thin book. |
| 3 | X5-2 Recorder cadence diagnosis | $0 | DO | Backtests on the book are thin since 9 Nov. |
| 4 | X5-4 Databento daily stamps and entry windows | about $31-50 one-off | BUY after the free quote | The only fast route to 30 independent multi-week windows. |
| 5 | X5-5 VIX family and VX files | $0 | STUDY | Free regime context; terms check first. |
| 6 | X5-6 ThetaData free tier, then Standard 1 month | $0, then $80 | STUDY | Second source and IV history; test free first. |
| 7 | X5-7 Tradier Lite | $0 | STUDY | Independent NBBO cross-check; read the agreement first. |
| 8 | X5-8 Databento Standard 1 month | $200.29 (about $102 with the remaining credit, [A]) | STUDY | Only if free L1 history is proven and the passive-fill question is worth $200. |
| 9 | X5-9 ORATS 1 month | $199 | STUDY | Only if X5-4 fails. |
| 10 | X5-14, X5-15 | n/a | SKIP | No new information for a 14-90 day TSLA hold. |

## 4 Already done or already refuted

| Idea | What the record says | Source |
|---|---|---|
| Real-time OPRA from Databento to fix quote staleness | Already studied. $199 a month plus a streaming client that did not exist. Not the binding constraint. The account had no live licence on 17 Sep. | docs/PRD-databento-realtime-and-today.md section 1 |
| Webull consumer OPRA subscription for the API | Closed. It does not carry to OpenAPI. The separate "OPRA Real-Time Non-display" entitlement went live 2026-09-24. | docs/MISSING-INPUTS.md section 2; docs/audit/LIVE-DATA-BACKLOG.md:72 |
| Free chain scraping (Nasdaq, Yahoo, Cboe delayed JSON, Google News, theocc.com) | **REJECTED.** Nasdaq robots `Disallow: /` and legal text; Cboe delayed-quote notice forbids auto-extraction; Google News robots; theocc.com Cloudflare challenge not bypassed. | nasdaq_chain.py:1-20; config.py:2209; LEDGER row U1 |
| Real-time open interest | Cannot be bought. OPRA sends open interest once, about 06:30 ET (Databento docs say the same). Measured: zero changes in 390,400 market-hours pairs. | MISSING-INPUTS section 4; https://databento.com/docs/datasets/opra-pillar.md |
| Pre-market TSLA price from Pyth | Closed. Pyth moved those feeds to a $5,000 plan on 15 Jun 2026. | docs/audit/research/data-sources-and-ibkr.md section 3.1 |
| Ranking by 1-minute option bars | Webull option 1-minute bars already work and are free. | PRD-webull-market-data section 1.7 |
| Passive-order data (OPRA trades, TCBBO) as a route to an edge | Tested on quotes: passive-then-chase loses $5.11 a trade (n=33 sessions, 25 negative). The 2% credence stands. | LEDGER row N3 |
| SPY and QQQ underlying data | Bought (XNAS.ITCH 1-minute, about $2) and tested. No edge on 24 cells. Context filters (QQQ/SPY at the same bar) added nothing. | LEDGER rows M4 and M6 |
| Options flow, gamma and skew as direction signals | Closed until 30+ forward tier-W sessions. | LEDGER row T05 |
| Stress-session history | About 34 single sessions (2018-09 to 2024-08) were bought for the shock test. A 120-session RP-1 buy was designed but I found no ledger evidence it was completed. | databento_spend query; data-purchase-design-2026-10-16.md |
| Earnings-window capture plan | Planned for 21 Oct. The capture failed (F10). | LEDGER row N2; F10 |

**What is weak, or could hurt (harsh view).**

| # | Point |
|---|---|
| H1 | More data adds trials. The program already counts at least 780 option-tier cells (LEDGER row R5). A VIX or ThetaData feature added without a frozen plan raises the false-discovery bar. Freeze the use before looking. |
| H2 | The free VIX files are daily. A regime label from them has about 4 stress episodes in 3.5 years of today's market structure (data-purchase-design section 4). It cannot reach 30 independent stress observations by itself. |
| H3 | A second live feed adds a breaker, a request budget and a cycle-time risk. The 18 Sep report already recorded `INGEST_SLOW` 666 times with news skipped. Poll a second source on a separate schedule, never in the trading cycle. |
| H4 | Prices above 5-10% of a $1,000 float a month have no evidence of paying back. The ledger found nothing at $0 extra cost that makes money. Buy history to measure, not feeds to trade. |
| H5 | Databento history before 2023-03-28 is subsampled and carries no venue fields. Splits on 2020-08-31 and 2022-08-25 change option symbols. A multi-week result from that era is a different tier of quality. |
| H6 | ORATS and ThetaData give smoothed or vendor-derived IV and greeks. They are modelled values in our rule (g) "recorded and modelled are never blended". |
| H7 | A professional-status mistake can cost $1,500-2,000 a month, not $1. |

## 5 NOT VERIFIED

| # | Item |
|---|---|
| N1 | Price of Webull's OpenAPI "OPRA Real-Time Non-display" entitlement (login-gated). |
| N2 | Whether our Webull key is billed as "Non-Display (for Retail/Buy-side Inst)", the class the 300/60 s limit applies to. |
| N3 | Whether Databento "included" L1 history on Standard means $0 per GB. Per-GB prices other than CBBO-1m ($2.00). Credit balance and expiry date (portal only). Whether the Databento CFE (VIX futures) dataset needs its own $199 plan. |
| N4 | Cboe DataShop prices (cart widget). LiveVol price (only a search summary). OptionMetrics price. Nasdaq Data Link TSLA option products. |
| N5 | Cboe terms for downloading the VIX and VX CSV files. `cdn.cboe.com/robots.txt` returns 403. FINRA short-volume terms (`cdn.finra.org` robots 403). |
| N6 | Tradier data rules as of today: the live docs returned 404 on 2026-11-15; I used the 1 Oct copy and a search summary. Professional-status handling is not in the docs. |
| N7 | ThetaData: whether a local terminal program is required; point-in-time property; the conflict between "1 year of free EOD" and a 2023-06-01 start. |
| N8 | ORATS: retention and derived-model rights; whether one request returns a whole chain-day. |
| N9 | Massive: terms on automated use; point-in-time property. |
| N10 | Webull: bars for expired OCC symbols; entitlement for the calendar, filings and news endpoints; OpenAPI agreement text. |
| N11 | Print counts per session for TSLA options (my 0.5M-2.0M range is an assumption). Cost of a narrow-window Databento request (one 2026-09-16 request billed 1.73 times the byte model). |
| N12 | The cause of the thin option book on 10-13 Nov. |
| N13 | Whether IBKR's Cboe index bundle carries VIX. |
| N14 | SEC's contact-in-User-Agent rule; I read only the developer page (10 requests a second). |
| N15 | Date of the next Tesla earnings (late January 2027 is an expectation, not a fact). |
| N16 | Files I did not read in full are listed in section 1. I make no claim about their contents. |

## 6 Sources

All fetched 2026-11-15 with `User-Agent: Mozilla/5.0 (compatible; research-check)` unless a repo file or another date is named.

**Databento.** https://databento.com/docs/portal/live-data.md | https://databento.com/docs/faqs/usage-pricing-and-data-credits.md | https://databento.com/docs/datasets/opra-pillar.md | https://databento.com/docs/datasets/equs-mini.md | https://databento.com/blog/introducing-new-opra-pricing-plans (3 Jun 2025) | https://databento.com/blog/upcoming-changes-to-pricing-plans-in-january-2025 (11 Dec 2024) | https://databento.com/blog/updates-to-subscription-pricing (29 May 2026) | https://databento.com/catalog/opra/OPRA.PILLAR (fetch tool) | https://databento.com/pricing (fetch tool) | https://databento-media.s3.us-east-1.amazonaws.com/media/opra-unit-pricing.pdf | https://databento.com/robots.txt (`Disallow: /portal`).

**OPRA.** https://cdn.opraplan.com/documents/OPRA_Fee_Schedule.pdf (parsed in memory) | https://www.opraplan.com/robots.txt.

**Massive.** https://massive.com/pricing?product=options | https://massive.com/legal/terms | https://massive.com/robots.txt.

**ThetaData.** https://thetadata.net/pricing | https://thetadata.net/docs/Articles/Getting-Started/Subscriptions.html (fetch tool) | https://thetadata.net/robots.txt.

**ORATS.** https://orats.com/data-api | https://orats.com/terms | https://orats.com/robots.txt.

**Tradier.** https://tradier.com/individuals/pricing | repo copy docs/audit/research/data-sources-and-ibkr_sources/tradier/docs/ (fetched 2026-10-01).

**Alpaca.** https://docs.alpaca.markets/us/docs/about-market-data-api.md | https://docs.alpaca.markets/us/docs/historical-option-data.md | https://docs.alpaca.markets/us/docs/historical-news-data.md.

**Interactive Brokers.** https://www.interactivebrokers.com/en/pricing/market-data-pricing.php.

**Cboe.** https://datashop.cboe.com/option-quote-intervals | https://datashop.cboe.com/end-of-day-options-summary | https://datashop.cboe.com/robots.txt | https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv (and VIX9D, VIX3M, SKEW) | https://cdn.cboe.com/data/us/futures/market_statistics/historical_data/VX/VX_2026-12-16.csv | https://www.cboe.com/robots.txt | LiveVol price: web-search summary (T3).

**FRED, SEC, FINRA.** https://fred.stlouisfed.org/docs/api/terms_of_use.html | https://fred.stlouisfed.org/series/VIXCLS | https://fred.stlouisfed.org/docs/api/fred/realtime_period.html (all through the fetch tool; fred.stlouisfed.org timed out for curl) | https://api.stlouisfed.org/robots.txt | https://data.sec.gov/submissions/CIK0001318605.json (HTTP 200) | https://www.sec.gov/about/developer-resources | https://cdn.finra.org/equity/regsho/daily/CNMSshvol20261113.txt.

**Webull OpenAPI.** https://developer.webull.com/apis/docs/rate-limits.md | https://developer.webull.com/apis/docs/changelog.md | https://developer.webull.com/apis/docs/market-data-api/data-streaming-api.md | https://developer.webull.com/apis/docs/market-data-api/subscribe-quotes.md | https://developer.webull.com/apis/docs/reference/option-historical-bars.md | https://developer.webull.com/apis/docs/reference/option-contract-list.md.

**Repo and machine (read-only).** CLAUDE.md; docs/audit/research/LEDGER-what-has-been-tried.md; docs/audit/research/data-purchase-design-2026-10-16.md; docs/audit/research/data-sources-and-ibkr.md; docs/audit/research/data-capture-enhancement-audit-2026-11-11.md; docs/audit/research/external-best-practices-data-capture-2026-11-11.md; docs/audit/research/data-storage-completeness-2026-11-09.md; docs/audit/research/long-term-data-availability.md; docs/audit/research/shock-falsification-test-2026-10-28.md; docs/PRD-databento-realtime-and-today.md; docs/PRD-webull-market-data.md; docs/REPORT-data-sources-2026-09-18.md; docs/MISSING-INPUTS.md; docs/audit/webull-api-terms.md; docs/audit/LIVE-DATA-BACKLOG.md; src/tbot/data/webull_chain.py:261; src/tbot/data/sources.py:1530; ~/.trading-bot/parquet/option_book (pyarrow metadata); `tbot.sqlite3` table `databento_spend` (sqlite3 -readonly); logs/tbot.err.log (grep -c).
