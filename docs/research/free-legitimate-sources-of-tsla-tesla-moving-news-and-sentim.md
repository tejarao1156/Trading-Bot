# FREE, legitimate sources of TSLA/Tesla-moving news and sentiment pollable every 1-2 minutes: access methods, fields, latency, rate limits, ToS/robots stance, reliability; plus free NLP options, a confidence-score definition, and polite-scraping practices

Research conducted 2026-09-02/03 by an automated agent with web access, then
adversarially fact-checked where the API permitted. 38 findings, 12 recommendations, 19 edge cases.

Every fact carries its source URL and a confidence rating. Facts marked low
confidence were not used as load-bearing inputs to the PRD.

---

## Findings

### 1. [high] SEC EDGAR fair-access policy: 'Current max request rate: 10 requests/second.' Automated clients must send 'User-Agent: Sample Company Name AdminContact@<sample company domain>.com' plus 'Accept-Encoding: gzip, deflate'. 'The SEC does not allow botnets or automated tools to crawl the site'; requests outside policy 'will be managed'. Missing UA yields an 'Undeclared Automated Tool' error.

- Source: https://www.sec.gov/os/accessing-edgar-data
- Dated: Last Reviewed June 26, 2024 (accessed 2026-09-02)
- Notes: Also stated in Webmaster FAQ (updated Aug 23, 2024): https://www.sec.gov/about/webmaster-frequently-asked-questions. Reliability for facts: HIGH (primary regulatory record).

### 2. [high] EDGAR dissemination latency: 'Filings are often available on sec.gov within 1-3 minutes of the EDGAR system timestamp. The lag time can increase significantly with high server load.' SEC: 'We don't guarantee and cannot predict this lag.' SEC recommends the Latest Filings search + its RSS/Atom feeds for near-real-time.

- Source: https://www.sec.gov/about/webmaster-frequently-asked-questions
- Dated: Page updated Aug 23, 2024 (accessed 2026-09-02)
- Notes: The data.sec.gov submissions API (https://data.sec.gov/submissions/CIK##########.json) has a 'typical processing delay of less than a second' per https://www.sec.gov/search-filings/edgar-application-programming-interfaces; no auth, no CORS, bulk ZIPs nightly ~3am ET.

### 3. [high] EDGAR hours: 6:00 a.m.-10:00 p.m. ET Mon-Fri excl. federal holidays. Live submissions begun at/before 5:30 p.m. ET get that day's filing date; most begun after 5:30 p.m. ET get a filing date of 6:00 a.m. ET next business day and 'will not be disseminated by EDGAR until the next business day'. Exceptions (Forms 3/4/5/144 etc.) transmitted 5:30-10:00 p.m. are disseminated same day until 10 p.m.

- Source: https://www.sec.gov/submit-filings/filer-support-resources/how-do-i-guides/determine-status-my-filing
- Dated: Page dated June 4, 2024; last reviewed Oct 31, 2024 (accessed 2026-09-03)
- Notes: Implication: a Tesla 8-K filed after 5:30 pm ET appears at ~6:00 am ET next day -> pre-market is a key polling window; overnight polling of EDGAR yields nothing except Section 16 forms.

### 4. [high] EDGAR Full-Text Search (EFTS) JSON endpoint works unauthenticated: https://efts.sec.gov/LATEST/search-index?q=%22Tesla%22&forms=8-K&dateRange=custom&startdt=2026-08-01&enddt=2026-09-02&from=0 returned Elasticsearch JSON (took 73 ms, hits.total.value=17). _source fields: ciks, display_names, form, root_forms, file_date, period_ending, file_num, film_num, adsh, file_type (e.g. EX-99.1), items, xsl, 

sequence, sics, biz_states, biz_locations, inc_states. Page size default 100 in observed response; pagination via 'from'. Coverage: 'all EDGAR filings submitted electronically since 2001'. Query syntax: quoted phrases, OR/NOT/-, NEAR(n), trailing wildcard only.

- Source: https://efts.sec.gov/LATEST/search-index?q=%22Tesla%22&forms=8-K&dateRange=custom&startdt=2026-08-01&enddt=2026-09-02&from=0
- Dated: accessed 2026-09-03
- Notes: EFTS is NOT documented as an API by SEC (FAQ https://www.sec.gov/edgar/search/efts-faq.html is silent on API/latency); parameters are reverse-engineered (secondary doc: https://tldrfiling.com/blog/sec-edgar-full-text-search-api, Apr 9 2026 says size default 10/max 100). Third-party claim of '<60 s' indexing (sec-api.io) is unverified. Exhibits appear as separate hits sharing one adsh; 'Tesla' also matches SolarCity/other filers -> filter ciks=1318605.

### 5. [high] EDGAR 'Latest Filings' Atom feed https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K&count=100&output=atom returns 100 entries (count=100 works). Entry fields: title ('8-K - COMPANY'), link (filing index), updated, category term (form type), summary (filing date, accession no., size, Item numbers), id. Sample flow: 100 8-Ks spanning 16:04:56 to 17:30:10 ET on 2026-09-02 (~56/hour).

 The company= parameter did NOT filter (returned 'No recent filings').

- Source: https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K&count=100&output=atom
- Dated: accessed 2026-09-03
- Notes: Poll every 60 s and match display name/CIK client-side. SEC RSS index page: https://www.sec.gov/about/rss-feeds.

### 6. [high] Tesla company-specific Atom feed https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0001318605&type=&dateb=&owner=include&count=40&output=atom returns 40 entries (paged via 'next' link) incl. 10-K, 10-Q, 8-K, Form 4, 144, 13G/A, S-8, SD; most recent 10-Q filed 2026-07-23 (acc 0001628280-26-049270). Tesla CIK = 1318605, title 'Tesla, Inc.' per SEC company_tickers.json.

- Source: https://www.sec.gov/files/company_tickers.json
- Dated: accessed 2026-09-03
- Notes: Add &type=8-K to restrict. Use as authoritative de-dup anchor (adsh accession number).

### 7. [high] Tesla IR has a working RSS feed at https://ir.tesla.com/rss.xml (RSS 2.0; fields title, link, description, pubDate, dc:creator, guid). Observed 3 items, newest 'Tesla, Inc. Q2 2026 Financial Results and Q&A Webcast' 2026-07-30 16:23:21 UTC. ir.tesla.com/robots.txt (Drupal default) disallows only /admin/, /user/login, /search/, /node/add/ etc.; no Crawl-delay. HTML pages (ir.tesla.com/, /press) ret

urned HTTP 403 to an automated fetcher (bot protection).

- Source: https://ir.tesla.com/rss.xml
- Dated: accessed 2026-09-03
- Notes: Reliability HIGH (company primary source) but low volume (quarterly cadence). Tesla also distributes earnings PRs via Business Wire (e.g. https://www.businesswire.com/news/home/20260422960098/en/Tesla-Releases-First-Quarter-2026-Financial-Results) which returned 403 to fetcher.

### 8. [high] Yahoo Finance ticker RSS https://feeds.finance.yahoo.com/rss/2.0/headline?s=TSLA&region=US&lang=en-US works: RSS 2.0, 16 items, fields title/link/pubDate/description/guid; newest 2026-09-03 04:58:54 UTC; mixed sources (Yahoo Finance, TheStreet, 24/7 Wall St, press releases). Yahoo ToS (updated May 6, 2025) s2.4(i) prohibits 'access or collect data ... using any automated means ... robots, spiders,

 scrapers ... for any purpose without our express, prior permission'; s2.5: 'you may not access or reuse the Services ... for any commercial purpose'. finance.yahoo.com robots.txt blocks anthropic-ai/ClaudeBot/GPTBot/Perplexity entirely, disallows /quotes/*, has no rule on the feeds host.

- Source: https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html
- Dated: ToS updated May 6, 2025; feed accessed 2026-09-03
- Notes: Gray area: RSS is a syndication format intended for readers, but ToS text is broad. yfinance README: 'the Yahoo! finance API is intended for personal use only', Apache-2.0, not affiliated with Yahoo (https://github.com/ranaroussi/yfinance). Reliability MEDIUM (aggregator; includes low-quality contributors).

### 9. [medium] yfinance Ticker.get_news(count=10, tab='news'|'all'|'press releases') -> list; each item (per current Yahoo JSON) has id, contentType, content.title, content.summary, content.pubDate (ISO 8601), content.provider.displayName, content.canonicalUrl.url, thumbnail.

- Source: https://ranaroussi.github.io/yfinance/reference/api/yfinance.Ticker.get_news.html
- Dated: accessed 2026-09-03
- Notes: Signature is from official docs; field names from secondary write-ups (https://algotrading101.com/learn/yfinance-guide/). Uses undocumented Yahoo endpoints; breaks periodically.

### 10. [high] Google News RSS https://news.google.com/rss/search?q=Tesla+OR+TSLA&hl=en-US&gl=US&ceid=US:en works: 100 items (hard cap, no pagination), fields title/link/pubDate/description/source; newest 2026-09-03 04:58:55 GMT. ALL links are redirects (news.google.com/rss/articles/CBMi...) that need decoding via Google's internal batchexecute endpoint (rate-limited, 429/CAPTCHA). news.google.com/robots.txt: 'U

ser-agent: * Disallow: /' with an Allow list that does NOT include /rss. Google ToS (effective July 30, 2026) forbids 'using automated means to access content from any of our services in violation of the machine-readable instructions on our web pages (for example, robots.txt files ...)'.

- Source: https://news.google.com/robots.txt
- Dated: accessed 2026-09-03; Google ToS effective 2026-07-30 (https://policies.google.com/terms)
- Notes: Polling this feed with a bot is technically contrary to robots.txt + ToS -> classify as HIGH ToS risk despite being 'free'. Decoder libs: https://github.com/SSujitX/google-news-url-decoder. Reliability MEDIUM (aggregator of mixed publishers).

### 11. [medium] CNBC RSS: legacy URL https://www.cnbc.com/id/100003114/device/rss/rss.html returned 403 to an automated fetcher, but https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114 (Top News, 27 items), id=10001147 (Business News, 30 items) and id=19854910 (Tech, 30 items) all returned valid RSS with title/link/pubDate/description/guid plus metadata and a channel ttl; newest i

tems 2026-09-03 ~05:00 GMT.

- Source: https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=10001147
- Dated: accessed 2026-09-03
- Notes: CNBC ToS page (https://www.cnbc.com/nbcuniversal-terms-of-service/) returned 403; terms unverified. Reliability HIGH-MEDIUM (major outlet; not Tesla-specific, filter by keyword).

### 12. [high] MarketWatch public feeds: https://feeds.content.dowjones.io/public/rss/mw_topstories is fresh (10 items, newest 2026-09-03 04:01 GMT, ttl=60, fields guid/title/description/link/pubDate/dc:creator/media:content). BUT mw_realtimeheadlines newest item is 2025-06-11 and mw_marketpulse newest is 2025-07-03 -> both STALE for 14+ months while still serving 200 OK.

- Source: https://feeds.content.dowjones.io/public/rss/mw_topstories
- Dated: accessed 2026-09-03
- Notes: Illustrates need for feed-staleness monitoring. Copyright Dow Jones; www.marketwatch.com/rss and dowjones.com terms were unreachable to the fetcher.

### 13. [medium] Seeking Alpha symbol feed https://seekingalpha.com/api/sa/combined/TSLA.xml works: 30 items, newest 2026-09-01 12:33:56 -0400, fields title, link (points to symbol news page), pubDate, sa:author_name, sa:stock. Seeking Alpha Terms (effective May 2, 2021) prohibit 'any robot, spider, site search/retrieval application, or other manual or automatic device or process to download, retrieve, index, "dat

a mine", "scrape", "harvest"' and limit use to 'personal, non-commercial use'.

- Source: https://about.seekingalpha.com/terms
- Dated: Terms effective 2021-05-02; feed accessed 2026-09-03
- Notes: Reliability MEDIUM (mix of news-desk items and contributor opinion; often echoes Electrek etc.). ToS risk medium for a personal paper bot.

### 14. [high] Nasdaq Trade Halt RSS http://www.nasdaqtrader.com/rss.aspx?feed=tradehalts is a 'free service'; 'Data is updated, each trading day once a minute. Please do not query the data more than once a minute.' Fields: ndaq:IssueSymbol, ndaq:HaltDate, ndaq:HaltTime, ndaq:ReasonCode, ndaq:Market, ndaq:ResumptionDate, ndaq:ResumptionQuoteTime, ndaq:ResumptionTradeTime (15 items observed 2026-09-03). Reason co

des: T1 'Halt - News Pending', T2 'Halt - News Released', T5 single-stock pause (10%+ move in 5 min), T6 extraordinary market activity, LUDP volatility pause, H10 SEC suspension.

- Source: https://www.nasdaqtrader.com/Trader.aspx?id=TradeHaltRSS
- Dated: accessed 2026-09-03
- Notes: Highest-signal free event feed for a TSLA options bot (a T1 halt on TSLA = imminent material news). Terms PDF (https://www.nasdaqtrader.com/content/administrationsupport/agreementstrading/THRSSFeedTermsCond.pdf) could not be text-extracted; secondary summary: no editing/misrepresenting the feed. Nasdaq.com ticker feed https://www.nasdaq.com/feed/rssoutbound?symbol=TSLA timed out (>60 s) on 3 attempts.

### 15. [medium] Reuters 'officially stopped producing RSS feeds in June 2020'; reuters.com robots/ToS pages were unreachable to the fetcher. AP (apnews.com) offers no discoverable official public RSS; only third-party feed generators exist.

- Source: https://www.fivefilters.org/2021/reuters-rss-feeds/
- Dated: article 2021-04-26 (accessed 2026-09-03)
- Notes: Reuters/AP content still reaches the bot indirectly via Yahoo/CNBC/Google News items that cite them. Do not scrape reuters.com/apnews.com HTML.

### 16. [high] Bloomberg ToS s.A.3: 'You shall not use or attempt to use any "scraper," "robot," "bot," "spider," "data mining," ... or any other automate device, program, tool, algorithm, process or methodology to access, acquire, copy, or monitor any portion of the Service ... without the prior express written consent of BLP.' bloomberg.com/robots.txt: GPTBot, ClaudeBot, Claude-Web, CCBot 'Disallow: /'; 'User-

agent: *' disallows /search, /account/*, /polska. Content is paywalled.

- Source: https://www.bloomberg.com/notices/tos/
- Dated: ToS references July 31, 2023 update (accessed 2026-09-02)
- Notes: EXCLUDE from the bot. Reliability of Bloomberg facts is high, but there is no legitimate free automated path.

### 17. [medium] Benzinga: 'Benzinga Basic Financial News API (free tier)' on AWS Data Exchange - 'The fee-free tier includes the article's headline, body teaser, and a hyperlink to read the full story on Benzinga.com'; 'available free of charge. Free subscriptions have no end date'; delivered as S3 objects via ADX (not a pollable REST endpoint; 'Additional AWS infrastructure costs may apply'). Benzinga's site RSS

 https://www.benzinga.com/feed returned valid RSS (newest 2026-09-02 11:12 UTC) but /topic/tesla/feed returned 403 and benzinga.com/apis pages returned 403 to the fetcher.

- Source: https://aws.amazon.com/marketplace/pp/prodview-xwgvhwowjmw3g
- Dated: accessed 2026-09-03
- Notes: Cheapest way to get Benzinga headlines with low friction is via Alpaca (next finding). Reliability HIGH-MEDIUM (fast newswire; some listicle/SEO content).

### 18. [high] Alpaca News API: GET https://data.alpaca.markets/v1beta1/news with params symbols, start, end (RFC-3339; 'defaults to current time or 15 minutes ago'), limit (1-50, default 10), sort, include_content, exclude_contentless, page_token; response fields id, headline, author, created_at, updated_at, summary, content (HTML), url, images[], symbols[], source, next_page_token. Auth via APCA-API-KEY-ID / A

PCA-API-SECRET-KEY; headers X-RateLimit-Limit/Remaining/Reset; 429 on excess. Streaming: wss://stream.data.alpaca.markets/v1beta1/news (same message fields, T='n'). 'All news data is currently provided directly by Benzinga', 130+ articles/day, history to 2015.

- Source: https://docs.alpaca.markets/reference/news-3
- Dated: accessed 2026-09-02
- Notes: Streaming doc: https://docs.alpaca.markets/docs/streaming-real-time-news; provider statement: https://docs.alpaca.markets/us/docs/historical-news-data. Reliability HIGH-MEDIUM.

### 19. [medium] Alpaca pricing: launch blog (Feb 7, 2022) says 'News API is currently available for free with rate limits determined by current Market Data API subscription plans; 200 calls per minute for Free plans and 10,000 call per minute for Unlimited plans.' Current Free plan page: '$0/mo', '200 API calls/min', '15 minute delay via API' (REST market data), IEX real-time via websocket 'Limited to 30 symbols'

; Algo Trader Plus $99/mo, unlimited calls. Neither the plan page nor the market-data docs list News as a plan feature.

- Source: https://alpaca.markets/blog/introducing-news-api-for-real-time-fiancial-news/
- Dated: blog 2022-02-07 (STALE; accessed 2026-09-03); plan page https://alpaca.markets/data accessed 2026-09-03
- Notes: Whether News REST/WS on the Free plan is real-time or 15-min delayed in 2026 is UNVERIFIED (see unknowns). A paper-trading account is free, so this is the best zero-cost structured newswire if it still works on Free.

### 20. [medium] Reddit Data API (official pages redditinc.com and support.reddithelp.com were unreachable to the fetcher; secondary sources consistently report): free for non-commercial use at 100 queries/min per OAuth client ID (averaged over a rolling 10-min window); 10 QPM / effectively blocked without OAuth. Archived official API rules: User-Agent must be '<platform>:<app ID>:<version string> (by /u/<reddit u

sername>)'; 'NEVER lie about your user-agent ... We will ban liars with extreme prejudice'; monitor X-Ratelimit-Used/Remaining/Reset. reddit.com robots.txt has blocked all crawlers since July 2024 (Public Content Policy).

- Source: https://github.com/reddit-archive/reddit/wiki/API
- Dated: archived rules last updated 2015-12-18; rate-limit figures from 2026 secondary sources (https://prowlo.com/blog/reddit-data-api)
- Notes: Reliability for FACTS: LOW (r/wallstreetbets, r/teslainvestorsclub are sentiment/rumor). Use only for sentiment/volume features, never as factual corroboration.

### 21. [medium] Reddit RSS (.rss on subreddit/new URLs) still works without OAuth but was throttled on June 11, 2026 from '100 updates per 10 minutes' to '1 update per 1 minute' per feed/IP, returning HTTP 429; workaround is appending the private 'user=' and 'feed=' tokens from Reddit RSS preferences.

- Source: https://lapcatsoftware.com/articles/2026/6/3.html
- Dated: 2026-06-12
- Notes: For 2 subreddits at 1 req/min each you must stagger; 429 must be honored. Reddit ToS of RSS token use for bots is unclear.

### 22. [high] StockTwits public symbol stream https://api.stocktwits.com/api/2/streams/symbol/TSLA.json returns JSON without auth: messages[] with id, body, created_at (ISO UTC), user{username, followers, ideas}, entities.sentiment.basic ('Bullish' | 'Bearish' | null), symbols[] (with price data), likes{total}; cursor{more, since, max} for pagination. Rate limit per StockTwits' own MCP README: 'The StockTwits p

ublic API allows 200 requests per hour per IP address. No API key or authentication is required.' Developer registration is closed: 'We unfortunately won't be accepting new registrations until we have finished our review'.

- Source: https://github.com/stocktwits/stocktwits-mcp
- Dated: accessed 2026-09-03; stream sample 2026-09-03 04:54 UTC
- Notes: 200/hr = one poll every 18 s max; use 60 s (60/hr) leaving headroom. StockTwits Terms (updated July 10, 2026, https://stocktwits.com/terms) s5 bans scraping 'except ... through an approved API' - public API is arguably approved but not explicitly for third-party bots. Reliability for facts: LOW; useful for crowd sentiment + message-rate bursts.

### 23. [high] X API moved to pay-per-usage: 'Posts: Read - $0.005 per resource', 'User: Read - $0.010 per resource', 'Post: Create - $0.015 per request'; 'Pay-per-usage plans are capped at 3 million Post reads per monthly billing cycle'; no free tier listed for new developers. Secondary sources date the switch to Feb 6, 2026 and say legacy Basic ($200/mo)/Pro ($5,000/mo) are closed to new signups.

- Source: https://docs.x.com/x-api/getting-started/pricing
- Dated: accessed 2026-09-03
- Notes: Cheapest legitimate Musk-timeline monitor is NOT zero-cost: ~50-100 posts/day x $0.005 = ~$7.50-$15/month. X ToS (2026-01-15) reportedly keeps liquidated damages of $15,000 per 1,000,000 posts accessed in 24h and bans scraping outside published interfaces (x.com/en/tos returned 402 to fetcher; secondary: https://knightcolumbia.org/content/knight-institute-says-xs-new-terms-of-service-will-stifle-independent-research).

### 24. [medium] Nitter (account-free X front end with /rss) received a cease-and-desist from X in late August 2026; nitter.net is offline and development suspended. RSS-Bridge (public-domain, actively maintained) lists no Twitter/X bridge. Self-hosted Nitter now requires real X account session tokens.

- Source: https://www.theregister.com/personal-tech/2026/08/27/nitter-might-be-no-more-but-twitter-is-back-sort-of/5292949
- Dated: 2026-08-27
- Notes: No free, ToS-compliant automated path to Elon Musk's X posts exists as of 2026-09-03. Legacy syndication.twitter.com/srv/timeline-profile endpoint status unverified and ToS-gray.

### 25. [medium] Truth Social ToS: 'you will not access the Service through automated or non-human means, whether through a bot, script, or otherwise'; prohibits 'any data mining, robots, or similar data gathering and extraction tools' and systematic retrieval 'without written permission'. TMTG launched a paid 'Truth API' on Aug 1, 2026 offering 'a direct, licensed, real-time feed of the platform's most market-mov

ing Truths' to firms (no free tier). truthbrush (unofficial client, needs account creds) was archived 2026-04-27 (fork: w2rc/truthbrush). Third-party archive https://trumpstruth.org/feed serves a working RSS (50 items, newest 2026-09-03 03:18 UTC, fields title/link/description/guid/pubDate/truth:originalUrl).

- Source: https://help.truthsocial.com/legal/terms-of-service
- Dated: accessed 2026-09-03; NBC article 2026-08-01 (https://www.nbcnews.com/politics/donald-trump/truth-social-launches-service-selling-faster-access-trump-posts-rcna590419)
- Notes: Musk does not post on Truth Social; relevance is Trump posts on tariffs/EV credits/Musk. trumpstruth.org is unofficial, unknown operator, latency unknown -> reliability MEDIUM-LOW; polling it does not touch truthsocial.com. Truth API price reported at $100k/mo by secondary outlets (unverified).

### 26. [high] Polymarket Gamma API https://gamma-api.polymarket.com/markets returns JSON without auth with fields id, question, slug, outcomes, outcomePrices, clobTokenIds, volume24hr, liquidity, endDate, active, closed, lastTradePrice, bestBid, bestAsk, updatedAt. /public-search?q=Tesla returned Tesla events incl. slugs 'musk-out-as-tesla-ceo-before-2027', 'will-tesla-launch-robotaxis-in-california-by-december

-31-...', 'another-tesla-recall-before-july', 'tesla-and-spacex-merger-officially-announced-by-june-30'. Official rate limits (IP-based, Cloudflare throttling - 'delayed/queued rather than immediately rejected'): Gamma /markets 300 req/10s, /events 500 req/10s, general 4,000/10s; CLOB /price, /midpoint, /book 1,500 req/10s; Data API 1,000 req/10s.

- Source: https://docs.polymarket.com/api-reference/rate-limits
- Dated: accessed 2026-09-03
- Notes: Read access is open; 'Trading is blocked in the United States on polymarket.com' (irrelevant for read-only). Polymarket page: https://polymarket.com/predictions/tesla (130 active Tesla markets claimed). Reliability: crowd probability, not fact - use as a feature, not corroboration. outcomePrices is a JSON-encoded string.

### 27. [high] FRED API: https://api.stlouisfed.org/fred/series/observations?series_id=...&api_key=...&file_type=json; API key required ('All web service requests require an API key'), free via fredaccount.stlouisfed.org; response observations[] {date, value, realtime_start, realtime_end}. Official docs state no numeric rate limit; the Fed 'may impose or adjust the limit'; community (fredr NEWS) reports 'The rat

e limit seems to be 120 requests per minute' -> HTTP 429. Terms require the notice 'This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank of St. Louis.'

- Source: https://fred.stlouisfed.org/docs/api/fred/series_observations.html
- Dated: accessed 2026-09-03; terms https://fred.stlouisfed.org/docs/api/terms_of_use.html
- Notes: Macro series (VIXCLS, DGS10, FEDFUNDS, T10Y2Y) update daily at best; useless at 1-2 min cadence - poll daily/at release times (fred/releases/dates). Reliability HIGH.

### 28. [high] NHTSA APIs need no key: https://api.nhtsa.gov/recalls/recallsByVehicle?make=tesla&model=model%20y&modelYear=2025 -> {Count, Message, results[{Manufacturer, NHTSACampaignNumber, ReportReceivedDate, Component, Summary, Consequence, Remedy, Notes, ModelYear, Make, Model, parkIt, parkOutSide, overTheAirUpdate}]}; https://api.nhtsa.gov/complaints/complaintsByVehicle?make=tesla&model=model%20y&modelYear

=2025 -> 96 complaints, fields odiNumber, dateComplaintFiled, dateOfIncident, components, summary, crash, fire, numberOfInjuries, numberOfDeaths (newest filed 2026-08-23). NHTSA policy: 'Users/Applications attempting bulk VIN lookups will be controlled by an automated traffic rate control mechanism'; no other published limit.

- Source: https://api.nhtsa.gov/recalls/recallsByVehicle?make=tesla&model=model%20y&modelYear=2025
- Dated: accessed 2026-09-02
- Notes: Reliability HIGH (regulator). Cadence is daily; not a 1-2 minute source. Official docs page https://www.nhtsa.gov/nhtsa-datasets-and-apis returned 403 to fetcher.

### 29. [high] DOT Socrata 'Recalls Data' dataset https://data.transportation.gov/resource/6axg-epim.json (filter manufacturer=Tesla, Inc., $order=report_received_date DESC) returns fields report_received_date, nhtsa_id, recall_link, manufacturer, subject, component, mfr_campaign_number, recall_type, potentially_affected, defect_summary, consequence_summary, corrective_action, fire_risk_when_parked, do_not_drive

. Metadata: update frequency 'R/P1D' (daily), 30,271 rows, license 'Public Domain U.S. Government'. Most recent Tesla recall observed: 2026-09-01 'Front Suspension Lateral Link May Separate' (2026 Model Y). Socrata: without app token requests share an IP pool and 'may be subject to throttling'; with an X-App-Token header 'We do not throttle API requests'.

- Source: https://data.transportation.gov/api/views/6axg-epim.json
- Dated: accessed 2026-09-03; Socrata token doc https://dev.socrata.com/docs/app-tokens
- Notes: Preferred recall source: SoQL filtering, daily refresh, free app token. Caught a Sept 1 2026 recall that the model-year-filtered api.nhtsa.gov query missed.

### 30. [high] Electrek: https://electrek.co/feed/ (50 items, newest 2026-09-03 05:04 UTC) and Tesla-only https://electrek.co/guides/tesla/feed/ (50 items) are WordPress RSS 2.0 with title, link, pubDate, dc:creator, category, description (HTML); sy:updatePeriod 'hourly', sy:updateFrequency '1', no ttl. Teslarati https://www.teslarati.com/feed/ : 10 items, includes content:encoded, same hourly hint (newest 2026-

09-02 18:05 UTC).

- Source: https://electrek.co/guides/tesla/feed/
- Dated: accessed 2026-09-03
- Notes: Reliability MEDIUM (fast, Tesla-focused, but editorial slant - Electrek notably critical, Teslarati notably favorable; frequently first on Musk posts, recalls, price changes). No feed-specific ToS located.

### 31. [high] Google Trends: unofficial pytrends is ARCHIVED (read-only since 2025-04-17), 'not an official or supported API', users hit 429s ('60 seconds of sleep between requests ... once you reach the limit'). Google announced an official Trends API alpha on 2025-07-24, application-only, with daily/weekly/monthly/yearly aggregations (no intraday). Official trending-searches RSS https://trends.google.com/tren

ding/rss?geo=US works (fields title, ht:approx_traffic, pubDate, ht:news_item{title,url,source}; 11 items).

- Source: https://developers.google.com/search/blog/2025/07/trends-api
- Dated: 2025-07-24; pytrends https://github.com/GeneralMills/pytrends accessed 2026-09-03
- Notes: Not a 1-2 minute signal for TSLA; treat as optional daily context. Trending RSS is geo-wide, rarely Tesla-specific.

### 32. [medium] Finviz: https://finviz.com/quote.ashx?t=TSLA loaded to an automated fetcher and shows a news table (timestamp, headline, source, link) with ~60 items back to Aug 25, 2026 (newest 2026-09-02 7:00 PM); 'Stock quotes delayed by 1 minute'. finviz.com/robots.txt disallows /export, /image, /search, /publish, /screener?* but NOT /quote.ashx or /news.ashx; no Crawl-delay. The page footer has Privacy and '

API and Exports' (paid Elite) links but no Terms of Service link; no public Finviz ToS text was located.

- Source: https://finviz.com/robots.txt
- Dated: accessed 2026-09-02
- Notes: HTML scraping - fragile and ToS-ambiguous; third-party libs warn it 'may be against their Terms of Service'. Reliability MEDIUM (aggregates Reuters/Bloomberg/Yahoo headlines with source labels, useful for corroboration counting).

### 33. [high] FinBERT (ProsusAI/finbert): BERT further trained on financial text and fine-tuned on Financial PhraseBank (Malo et al. 2014); outputs softmax over positive/negative/neutral; Apache-2.0 (GitHub repo); 4.9M+ downloads; usage: pipeline('text-classification', model='ProsusAI/finbert'). Alternative yiyanghkust/finbert-tone: FinBERT pre-trained on 4.9B tokens of corporate reports/earnings calls/analyst 

reports, fine-tuned on 10,000 analyst-report sentences; labels LABEL_0 neutral, LABEL_1 positive, LABEL_2 negative; ~804k downloads/month; license not stated on model card.

- Source: https://huggingface.co/ProsusAI/finbert
- Dated: accessed 2026-09-02; license from https://github.com/ProsusAI/finBERT
- Notes: ~110M-parameter BERT-base; runs on CPU at tens of headlines/sec; 512-token limit -> classify headline + first sentence, not full articles.

### 34. [medium] VADER (cjhutto/vaderSentiment): MIT license; 'specifically attuned to sentiments expressed in social media'; outputs neg, neu, pos, compound (-1..+1); thresholds compound >= 0.05 positive, <= -0.05 negative. Published comparisons: FinBERT 59.7% accuracy vs VADER 44.3% (F1 0.44) on FOMC text; FinBERT F1 82.5 / acc 83.7 on FiQA+PhraseBank - VADER misclassifies negative financial news as neutral.

- Source: https://github.com/cjhutto/vaderSentiment
- Dated: accessed 2026-09-02; comparison https://dl.acm.org/doi/fullHtml/10.1145/3677052.3698675
- Notes: Use VADER only for StockTwits/Reddit slang text; use FinBERT for headlines/filings.

### 35. [high] Loughran-McDonald Master Dictionary (updated March 2026) provides sentiment word lists: negative, positive, uncertainty, litigious, strong modal, weak modal, constraining (+ complexity). 'The dictionary/sentiment lists are free for use in academic research. For commercial licenses, please contact ... loughranmcdonald@gmail.com.'

- Source: https://sraf.nd.edu/loughranmcdonald-master-dictionary/
- Dated: March 2026 version (accessed 2026-09-03)
- Notes: Best free lexicon for 8-K/10-Q text, but license is academic-only - a personal paper-trading bot is a gray case; document or replace with own keyword taxonomy.

### 36. [high] RFC 9309 (Robots Exclusion Protocol): crawlers 'MUST use case-insensitive matching' of product tokens; 'The most specific match found MUST be used' (longest octet match; ties favor allow); 'If no matching group exists, crawlers MUST obey the group with a user-agent line with the "*" value'; robots.txt 4xx -> 'the crawler MAY access any resources'; 5xx/unreachable -> 'MUST assume complete disallow'

; 'Crawlers SHOULD NOT use the cached version for more than 24 hours'. Crawl-delay is not part of the RFC.

- Source: https://www.rfc-editor.org/rfc/rfc9309.html
- Dated: RFC 9309 (accessed 2026-09-02)
- Notes: Implement a per-host robots cache with 24h TTL and fail-closed on 5xx.

### 37. [high] RFC 9110 conditional requests: If-None-Match (s13.1.2, weak ETag comparison) and If-Modified-Since (s13.1.3, 'evaluates to false if the selected representation's last modification time is earlier than or equal to the date provided') let servers answer 304 Not Modified (s15.4.5) with metadata only; Retry-After (s10.2.3) 'indicates how long the user agent ought to wait before making a follow-up requ

est' and applies to 429 and 503.

- Source: https://www.rfc-editor.org/rfc/rfc9110.html#name-conditional-requests
- Dated: RFC 9110 (accessed 2026-09-02)
- Notes: Most RSS hosts observed (Dow Jones, WordPress, SEC) support ETag/Last-Modified; conditional GET cuts bandwidth and is the strongest 'polite' signal.

### 38. [medium] Bayesian state-space work on noisy news sentiment shows aggregate reliability should scale with information volume: 'when coverage is high, latent sentiment is anchored more strongly to the observed aggregate; when coverage is low, inference relies more on the latent dynamics and uncertainty increases' - i.e., observation noise is scaled by an effective information weight (article count).

- Source: https://arxiv.org/abs/2601.16769
- Dated: submitted 2026-01-23
- Notes: Supports weighting cross-source corroboration count in the confidence score and using exponential recency decay exp(-dt/tau).

---

## Recommendations

- Source tiering and polling schedule (all within published limits, ~1.5 req/s total): Tier-1 factual every 60 s - SEC Latest Filings Atom (type=8-K, count=100) and Nasdaq trade-halt RSS (their stated max: once/minute); every 120 s - EFTS q="Tesla" forms=8-K,8-K/A with ciks=1318605 filter client-side; every 5 min - Tesla CIK Atom feed and ir.tesla.com/rss.xml. Tier-2 newswire - Alpaca news WebSocket (symbols TSLA) held open plus REST backfill every 60 s (well under 200/min). Tier-3 media RSS every 2-5 min staggered - CNBC (search.cnbc.com view.xml ids 100003114/10001147/19854910), MarketWatch mw_topstories, Electrek /guides/tesla/feed, Teslarati, Yahoo TSLA headline RSS, Seeking Alpha TSLA.xml. Tier-4 sentiment - StockTwits TSLA stream every 60 s (60/hr of the 200/hr per-IP cap), Reddit via OAuth API (not RSS) every 60-120 s per subreddit. Tier-5 context - Polymarket Gamma for a fixed slug list every 60 s; Socrata recalls (with app token) + NHTSA complaints daily; FRED daily.
- Explicitly EXCLUDE (ToS/robots/cost): Bloomberg (written-consent clause, paywall), reuters.com/apnews.com HTML (no RSS, blocked), X API (pay-per-use, no free tier), Nitter/xcancel (C&D, Aug 2026), Truth Social direct access (ToS bans bots), Google Trends scraping (pytrends archived). Treat Google News RSS as OPT-IN with a documented risk flag: news.google.com/robots.txt is Disallow:/ and Google ToS ties robots.txt violations to misuse; if used, poll <= every 5 min, never decode redirect URLs at scale, and prefer the <source> tag for corroboration counting instead of fetching articles.
- Elon Musk monitoring without X: implement a 'Musk proxy' detector = (a) Alpaca/Benzinga headlines matching /\bMusk\b|Elon/ within 15 min, (b) Electrek/Teslarati items (they typically report Musk posts within minutes), (c) StockTwits $TSLA message-rate z-score burst (messages/min vs trailing 60-min baseline) + share of messages containing 'Musk'/'tweet'/'post', (d) Polymarket Musk-related market price jumps. Record in the PRD that the only compliant direct path is X API pay-per-use (~$0.005/post read, ~$8-15/month for one timeline) as a future paid upgrade.
- Confidence score definition (per event cluster E): confidence(E) = R x C x D, clipped to [0,1]. R (source reliability prior, max over sources in cluster): SEC EDGAR/Tesla IR/Nasdaq halts 1.00; NHTSA/Socrata 0.95; Alpaca-Benzinga 0.80; CNBC/MarketWatch 0.75; Yahoo/Nasdaq/Finviz aggregators 0.65 (use underlying publisher's R if labeled); Electrek/Teslarati 0.60; Seeking Alpha 0.50; Polymarket 0.50 (probability, not fact); StockTwits/Reddit 0.20 (sentiment only; can never alone exceed 0.3). C (corroboration) = 1 - prod_i(1 - w_i) over INDEPENDENT originating sources i with w_i = 0.6*R_i, where syndicated copies of one article (same canonical URL, same Benzinga id, or SimHash Hamming distance <= 3 on normalized title) count once; a single Tier-1 source sets C = 1. D (recency) = 2^(-age/half_life) with half_life by event class: filing/halt 90 min, newswire headline 30 min, blog 45 min, social burst 10 min, prediction-market move 60 min. Act only if confidence >= 0.6 AND (Tier-1 present OR >= 2 independent Tier-2/3 sources); log all components for backtesting.
- Event taxonomy (keyword/regex first pass, FinBERT second pass): FILING_8K_ITEM {1.01 material agreement, 2.02 results, 5.02 officer change, 7.01 Reg FD, 8.01 other, 3.02 unregistered sales}, HALT_T1/T2/T5/LUDP, RECALL (NHTSA campaign no. regex /\d{2}V\d{3}000/), DELIVERIES/PRODUCTION (quarterly release, 'deliveries' + number), PRICE_CHANGE ('price cut', 'raises price', '$' + 'Model'), FSD/ROBOTAXI/CYBERCAB, REGULATORY (NHTSA investigation, 'probe', 'DMV', 'EU', 'tariff', 'EV credit'), LEGAL ('lawsuit', 'settlement', 'jury'), EXEC ('CEO', 'resigns', 'pay package', 'CFO'), MUSK_POST, ANALYST ('upgrade', 'downgrade', 'price target'), MACRO (FOMC, CPI). Map each to expected direction (+/-/unknown) and expected IV impact (directional vs straddle) to drive the options paper strategy.
- NLP stack (all free, CPU): FinBERT (ProsusAI/finbert, Apache-2.0) on headline + first sentence for news/filings; VADER (MIT) on StockTwits/Reddit bodies after stripping cashtags/URLs; use StockTwits' own entities.sentiment.basic Bullish/Bearish labels as ground-truth-ish features (compute bull ratio per 15-min window); optional finbert-tone as ensemble member; keyword taxonomy always runs first and can override sentiment for factual events (a recall is negative regardless of tone). Avoid Loughran-McDonald in code unless licensing is confirmed (academic-only wording); note it as an optional upgrade.
- Polite client implementation: one identifying User-Agent for all hosts, e.g. 'TSLA-PaperBot/0.1 (+https://github.com/you/repo; contact: you@example.com)' and SEC-format 'Name email' for sec.gov; honor robots.txt per RFC 9309 with 24 h cache, fail-closed on 5xx; conditional GET (ETag / If-Modified-Since, e.g. feedparser.parse(url, etag=..., modified=...) and skip on 304); per-host token bucket (SEC <= 5 req/s to stay under 10; StockTwits <= 3/min; Nasdaq halts 1/min; Reddit <= 60/min per OAuth app); exponential backoff with full jitter on 429/503 honoring Retry-After, max 5 retries, then circuit-break host for 15 min; respect feed ttl / sy:updateFrequency as the minimum interval; gzip; 10 s timeouts; never fan out parallel requests to one host; persist raw payload + fetched_at + HTTP headers for audit.
- De-duplication and provenance: primary key = (source, native_id) where native_id is SEC adsh, Alpaca news id, StockTwits message id, RSS guid, Polymarket market id; secondary key = canonical URL (strip utm_*, resolve known redirect hosts only where allowed) and SimHash of normalized title; cluster items within a 30-min window; store originating publisher (from <source>, dc:creator, or Alpaca 'source') separately from the delivery channel so corroboration counts origination, not syndication.
- Feed-health monitoring: compute per-feed expected cadence (median inter-item gap over 7 days); alert and auto-demote a feed when newest pubDate age > 5x expected gap or HTTP 403/timeout rate > 20% over an hour (MarketWatch mw_realtimeheadlines and mw_marketpulse are already stale since mid-2025 while returning 200; Nasdaq rssoutbound TSLA timed out repeatedly).
- Time semantics: normalize all timestamps to UTC but keep an ET clock for EDGAR rules (6:00-22:00 ET operations; post-17:30 ET filings disseminate ~06:00 ET next business day); parse RFC 822 pubDates with mixed offsets (-0400, GMT, -0700); mark items as pre-market / RTH / after-hours; the options paper-trader should only open positions during RTH and should pre-compute a 'watch list' from overnight Tier-1 events at 06:00-09:30 ET.
- Zero-cost infrastructure: all sources above need at most an Alpaca paper API key (free), a FRED key (free), a Socrata app token (free), and a Reddit OAuth app (free, non-commercial). Persist everything in SQLite; run the poller as a single asyncio process; total steady-state traffic is well under 100 requests/minute across all hosts.
- Backtest data: build a labeled event set from EFTS (8-K Item codes since 2001) and Alpaca news history (to 2015) joined to TSLA daily/intraday bars; measure whether the confidence score predicts absolute return / IV change at 15/60/240 min horizons before wiring it to the paper strategy.

---

## Edge cases

See `../edge-cases.md` for handling and tests.

- Stale-but-200 feeds: MarketWatch mw_realtimeheadlines (last item 2025-06-11) and mw_marketpulse (2025-07-03) still return valid XML; bot must detect staleness by pubDate age, not HTTP status.
- Bot-blocking 403s on HTML and some feeds: ir.tesla.com pages, cnbc.com legacy RSS URL, benzinga.com/apis and /topic/tesla/feed, businesswire.com, nasdaq.com terms - need fallback URLs and must not retry aggressively.
- Slow endpoints: nasdaq.com rssoutbound?symbol=TSLA exceeded 60 s three times; enforce hard timeouts and don't let one host stall the scheduler.
- SEC 'Undeclared Automated Tool' error when User-Agent lacks name+email; 10 req/s limit is per source IP; EDGAR after 17:30 ET filings appear next business day at ~06:00 ET; 8-K/A amendments and exhibit hits (EX-99.1) share one adsh; EFTS 'Tesla' matches SolarCity and unrelated filers (filter by cik 1318605); EFTS is undocumented and parameters may change.
- SEC Latest Filings Atom 'company=' filter does not work - must filter client-side; feed shows ~50-60 8-Ks/hour so count=100 at 60 s intervals is sufficient but bursts at 16:00-17:30 ET can exceed 100/hour.
- Alpaca: free plan market data REST is 15-min delayed - news REST/WS delay on Free plan unverified; 'end' defaults to 'current time or 15 minutes ago'; symbols[] lists many tickers so a TSLA-tagged item may be a market wrap; WebSocket disconnects need reconnect with backfill by updated_at; content may be HTML.
- Google News RSS: links are opaque redirects requiring batchexecute decoding (429/CAPTCHA at volume); robots.txt Disallow:/ and Google ToS create legal exposure; 100-item cap with no pagination.
- Reddit: RSS throttled to ~1 req/min per feed/IP (429) since 2026-06-11; OAuth API 100 QPM per client averaged over 10 min; robots.txt blocks all crawlers; UA spoofing is a ban offense; content is rumor/meme-heavy (never use as factual corroboration).
- StockTwits: 200 req/hour per IP - shared cloud/NAT IPs exhaust it faster; developer registration closed; cashtag spam, YouTube-link posts and bots inflate message counts; sentiment label is null on most messages.
- X/Nitter: no free path; Nitter instances down after Aug 2026 C&D; any scraping of x.com risks $15,000 per 1M posts liquidated damages clause; syndication widget endpoints are undocumented and may vanish.
- Truth Social: ToS bans bots; third-party archive (trumpstruth.org) has unknown latency/operator and may disappear; relevance to TSLA is indirect (tariffs, EV credits, Musk feud).
- Polymarket: outcomePrices is a JSON string inside JSON; markets resolve/close and slugs are date-suffixed; thin liquidity produces spurious probability jumps; Cloudflare throttling delays rather than rejects, so latency spikes rather than errors.
- NHTSA: api.nhtsa.gov filters by exact make/model/modelYear strings so a new recall on a different model year is missed (Socrata 6axg-epim caught the 2026-09-01 Model Y recall the filtered query did not); daily refresh only; manufacturer string is 'Tesla, Inc.'.
- FRED: 120 req/min community-observed limit; data is daily/weekly - irrelevant intraday; must display the FRED attribution notice.
- NLP: FinBERT 512-token limit and neutral bias; sarcasm/slang on social defeats FinBERT; VADER misreads financial negatives as neutral; headline sentiment != stock direction (e.g. 'Tesla cuts prices' is negative tone but ambiguous for TSLA); duplicates across Yahoo/Nasdaq/Alpaca of one Benzinga article inflate corroboration if not de-duplicated by origin.
- Timestamps: pubDate offsets vary (-0400, GMT, -0700, ISO Z); DST transitions; market holidays; Nasdaq halt feed only populated on trading days and resumption fields are blank until resumption.
- ToS gray zones to document in the PRD: Yahoo (personal, non-commercial, 'without permission'), Seeking Alpha (no robots, personal only), StockTwits ('approved API' wording), Reddit (non-commercial only), Finviz (no public ToS found), Loughran-McDonald (academic-only license).
- Impersonation/rumor: parody Musk accounts, fake 8-K-like press releases (verify via EDGAR/IR RSS before treating as Tier-1), and SA/Electrek headlines quoting unverified reports ('reportedly').
- Volume spikes on earnings days and product events (e.g. the Sept 3, 2026 Cybercab event) can exceed per-poll page sizes (Alpaca limit 50, RSS 10-50 items) - increase frequency or paginate on such days.

---

## Unresolved

- Whether Alpaca News REST and WebSocket on the Free/Basic plan are real-time or 15-min delayed in 2026 (the only pricing statement is a Feb 2022 blog; plan page omits News). Confirm: open a paper account, subscribe to wss .../v1beta1/news for TSLA and compare created_at vs local receipt time; check X-RateLimit-Limit header value.
- Alpaca/Benzinga redistribution and display terms for news content (no clause found in docs). Confirm by reading Alpaca's Market Data Agreement in the dashboard and Benzinga content terms; internal paper-trading use is likely fine but should be logged.
- Reddit's official Data API Terms text and current free-tier limits (redditinc.com and support.reddithelp.com were unreachable). Confirm at https://www.redditinc.com/policies/data-api-terms and https://support.reddithelp.com/hc/en-us/articles/16160319875092 from a browser, and register an app to observe X-Ratelimit headers.
- StockTwits: whether unauthenticated public endpoints count as an 'approved API' under the July 10, 2026 Terms, and whether the 200/hr limit still holds (developer registration closed). Confirm by emailing developers@stocktwits.com and by measuring 429 onset.
- EFTS indexing latency (SEC does not publish; third parties claim <60 s). Confirm by timing first appearance of a known Tesla 8-K in EFTS vs its acceptance timestamp in the Latest Filings Atom feed over several filings.
- Nasdaq.com ticker RSS (rssoutbound?symbol=TSLA) availability and its terms (timed out 3x; terms PDF not text-extractable here). Confirm with curl -m 30 and by opening the THRSSFeedTermsCond.pdf; consider Nasdaq category feeds at https://www.nasdaq.com/nasdaq-RSS-Feeds.
- CNBC RSS terms (ToS page returned 403) and whether the search.cnbc.com view.xml endpoint is officially sanctioned. Confirm via https://www.cnbc.com/rss-feeds/ in a browser.
- Finviz Terms of Service existence/text (no ToS link in footer; only Privacy). Confirm via Elite signup terms or by emailing Finviz before scraping quote.ashx.
- Whether ir.tesla.com/rss.xml carries every press release and how quickly (only 3 items observed). Confirm by comparing with https://ir.tesla.com/press over one quarter.
- Google News RSS legal posture: whether feed polling by a personal reader-style client is tolerated despite robots.txt Disallow:/. Cannot be confirmed from public docs; treat as risk-flagged optional source.
- Current Truth API pricing (secondary reports of $100k/month) and whether trumpstruth.org's feed latency is adequate. Confirm by timing feed items vs post timestamps for a week.
- Nitter/xcancel status after the Aug 2026 C&D and whether any account-free X mirror remains; also whether syndication.twitter.com timeline endpoints still respond. Do not rely on either.
- yiyanghkust/finbert-tone license (not on model card) - confirm in the model repo before use; ProsusAI/finbert is Apache-2.0.
- FRED's official rate limit (docs say limits may be imposed; community says 120/min). Confirm by observing 429 with a test loop or asking FRED support.
- api.nhtsa.gov rate limits beyond the VIN-lookup statement (none published). Confirm empirically; use Socrata with app token as primary.
- Whether Loughran-McDonald's 'free for academic research' wording covers a personal, non-commercial paper-trading project. Confirm by email (loughranmcdonald@gmail.com) or avoid.
