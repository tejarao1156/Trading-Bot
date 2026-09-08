# Free historical news archives (5 years back) with minute-level timestamps for explaining TSLA 5-minute candle moves, plus real-time counterparts — GDELT, Alpaca/Benzinga, SEC EDGAR, Google News RSS, yfinance, Common Crawl News, Wayback CDX, Reddit (Pushshift/Arctic Shift), StockTwits, Marketaux, NewsAPI, Finnhub, Tesla IR, Electrek/Teslarati

Research conducted 2026-09-02/03 by an automated agent with web access, then
adversarially fact-checked where the API permitted. 40 findings, 10 recommendations, 18 edge cases.

Every fact carries its source URL and a confidence rating. Facts marked low
confidence were not used as load-bearing inputs to the PRD.

---

## Findings

### 1. [high] GDELT 2.0 refreshes the Events, Mentions and Global Knowledge Graph (GKG) tables every 15 minutes; data begins 'late morning February 19, 2015'. Discovery files: https://data.gdeltproject.org/gdeltv2/lastupdate.txt (latest 15-min batch) and https://data.gdeltproject.org/gdeltv2/masterfilelist.txt (all batches); translingual variants use -translation suffix.

- Source: https://blog.gdeltproject.org/gdelt-2-0-our-global-world-in-realtime/
- Dated: 2015-02-19
- Notes: Announcement post; no licensing text on this page (see terms finding).

### 2. [high] Live probe of lastupdate.txt on 2026-09-03 returned three lines '<size> <md5> http://data.gdeltproject.org/gdeltv2/20260903051500.export.CSV.zip', '...mentions.CSV.zip', '...gkg.csv.zip' — filename carries the 14-digit UTC batch timestamp (YYYYMMDDHHMMSS). GKG batch was 3.39 MB zipped.

- Source: http://data.gdeltproject.org/gdeltv2/lastupdate.txt
- Dated: 2026-09-03 (fetched)
- Notes: Feed is alive and on the 15-minute cadence today. ~96 batches/day x 5 years ≈ 175k GKG files for a raw-file backfill.

### 3. [high] GKG 2.1 DATE field is YYYYMMDDHHMMSS and 'represents the 15-minute batch in which the article was processed', not the article's publication time. Fields include DocumentIdentifier (URL), SourceCommonName, V2Persons, V2Organizations, V2Themes, V2Tone, V2.1AllNames, V2.1Quotations, V2.1Dates.

- Source: http://data.gdeltproject.org/documentation/GDELT-Global_Knowledge_Graph_Codebook-V2.1.pdf
- Dated: 2015-03-01 (codebook V2.1, dated 2/19/2015)
- Notes: Timestamp precision is effectively 15 minutes with an unknown crawl lag; treat as 'seen-by' time, upper bound on publish time.

### 4. [medium] GDELT Mentions table: MentionTimeDate is 'the 15-minute interval timestamp within which this Mention was discovered' (YYYYMMDDHHMMSS); EventTimeDate is the 15-minute timestamp when the event was first recorded (equals DATEADDED of the event); MentionIdentifier is the article URL; Confidence 0-100; MentionDocTone.

- Source: https://arpieb.com/2018/06/28/a-quick-look-at-the-gdelt-mentions-schema/
- Dated: 2018-06-28
- Notes: Secondary write-up of the official Event Codebook V2.0 (http://data.gdeltproject.org/documentation/GDELT-Event_Codebook-V2.0.pdf, which failed to parse in this session). Search snippet of the codebook confirms the same definitions.

### 5. [high] GDELT DOC 2.0 API (https://api.gdeltproject.org/api/v2/doc/doc) is a full-text search over monitored news: QUERY supports phrases, OR, exclusion, domain:/domainis:, sourcelang:, sourcecountry:, theme:, tone:; MODE includes ArtList, TimelineVol, TimelineTone etc.; TIMESPAN or STARTDATETIME/ENDDATETIME (YYYYMMDDHHMMSS); MAXRECORDS default 75, max 250 for ArtList; FORMAT html/csv/rss/rssarchive/json/

jsonp/jsonfeed; SORT DateDesc/DateAsc/ToneDesc/ToneAsc/HybridRel. 'the new API now searches back to January 1, 2017' while defaulting to a rolling 3-month window.

- Source: https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/
- Dated: 2017-06-20
- Notes: Page is 9 years old but the API behavior was confirmed by live probe today (next finding).

### 6. [high] Live probe on 2026-09-03: GET api/v2/doc/doc?query=tesla&mode=artlist&maxrecords=5&format=json&startdatetime=20210901120000&enddatetime=20210901180000&sort=DateAsc returned articles with fields url, url_mobile, title, seendate, socialimage, domain, language, sourcecountry; every seendate was '20210901T120000Z' (format YYYYMMDDTHHMMSSZ, 15-minute boundary). Confirms >=5-year reach and that matches 

are body-text mentions (returned Honda/NIO/RT stories mentioning Tesla).

- Source: https://api.gdeltproject.org/api/v2/doc/doc?query=tesla&mode=artlist&maxrecords=5&format=json&startdatetime=20210901120000&enddatetime=20210901180000&sort=DateAsc
- Dated: 2026-09-03 (fetched)
- Notes: A first attempt on a 2024 window failed with ECONNRESET (network); retry succeeded. Query 'tesla' alone is noisy — filter titles/domains or use GKG V2Organizations.

### 7. [high] GDELT states its APIs 'are rate limited to protect the underlying ElasticSearch clusters' and recommends the downloadable Web NGrams 3.0 dataset for unlimited querying; a later post describes 429 'quota exceeded' errors when fleet-wide QPS rose by 0.001. No official numeric limit is published.

- Source: https://blog.gdeltproject.org/ukraine-api-rate-limiting-web-ngrams-3-0/
- Dated: 2022-02-28 (and 2024-12-21 for the 429 post: https://blog.gdeltproject.org/behind-the-scenes-api-quotas-the-impact-of-a-fraction-of-a-qps/)
- Notes: Community sources (HackerNoon pipeline article; py-gdelt docs; gdelt-doc-api issue #22, 2023-02-15) report ~1 request per 5 seconds per IP, IP-level blocks that outlast the violation, a hard 250-record cap with no offset/cursor, and that a User-Agent header is required — medium confidence.

### 8. [high] GDELT Terms of Use: 'All datasets released by the GDELT Project are available for unlimited and unrestricted use for any academic, commercial, or governmental use of any kind without fee'; redistribution/rehosting allowed with a citation and link to gdeltproject.org.

- Source: https://www.gdeltproject.org/about.html
- Dated: undated (fetched 2026-09-03)
- Notes: Most permissive license of all sources reviewed.

### 9. [high] BigQuery public tables gdelt-bq.gdeltv2.gkg_partitioned, events_partitioned and eventmentions_partitioned are partitioned by _PARTITIONTIME; adding partition filters cut a sample query from 423 GB to 15 GB scanned (28x). Non-partitioned GKG table was 3.6 TB / 353 M rows in Aug 2016; ~300-400k GKG rows/day.

- Source: https://blog.gdeltproject.org/announcing-partitioned-gdelt-bigquery-tables/
- Dated: 2016-08-15
- Notes: Table size today is unknown (likely tens of TB). Always filter _PARTITIONTIME and select only needed columns (DATE, DocumentIdentifier, SourceCommonName, V2Organizations, V2Persons, V2Themes, V2Tone). Check size with SELECT size_bytes FROM gdelt-bq.gdeltv2.__TABLES__ (metadata, free).

### 10. [high] BigQuery Always Free tier: '1 TiB of querying per month' and '10 GiB of storage per month', applicable to any billing account in good standing; excess billed at standard rates.

- Source: https://docs.cloud.google.com/free/docs/free-cloud-features
- Dated: 2026-08-26 (page 'last updated')
- Notes: Secondary 2026 sources (StackScored, Yuki) put on-demand at $6.25/TiB scanned in US multi-region after the free TiB — medium confidence; official pricing page was truncated in fetch.

### 11. [high] GDELT Web News NGrams 3.0: files at https://data.gdeltproject.org/gdeltv3/webngrams/YYYYMMDDHHMMSS.webngrams.json.gz updated every minute; fields date, ngram, lang, type, pos, pre, post, url; 'date' is 'the JSON timestamp when the article was seen by GDELT'; dataset runs from 2020-01-01 to present.

- Source: https://blog.gdeltproject.org/announcing-the-new-web-news-ngrams-3-0-dataset/
- Dated: 2021-12-15
- Notes: Highest-cadence free GDELT product (1 minute) — useful as the real-time GDELT path; high duplicate-URL rate acknowledged.

### 12. [high] Alpaca Historical News API: GET https://data.alpaca.markets/v1beta1/news with start/end (RFC-3339 or YYYY-MM-DD; end defaults to now, or 15 minutes ago depending on plan), sort asc|desc (default desc), symbols comma-separated (e.g. AAPL,TSLA,BTCUSD), limit 1-50 (default 10), include_content, exclude_contentless, page_token. Response fields: id, headline, author, created_at, updated_at, summary, co

ntent (HTML), url, images, symbols[], source. Timestamps are RFC-3339 'with optional nanosecond precision'.

- Source: https://docs.alpaca.markets/reference/news-3
- Dated: undated (fetched 2026-09-03)
- Notes: Second-precision, ticker-tagged, paginated — the cleanest backfill source for TSLA-tagged headlines.

### 13. [high] Alpaca news 'provides historical news data dating back to 2015', 'average of 130+ news articles per day' across all symbols, 'All news data is currently provided directly by Benzinga'.

- Source: https://docs.alpaca.markets/us/docs/historical-news-data
- Dated: 2025-09-24 (page 'updated' stamp)
- Notes: TSLA-specific daily volume not published — measure during pilot.

### 14. [high] Alpaca real-time news WebSocket: wss://stream.data.alpaca.markets/v1beta1/news (sandbox: stream.data.sandbox.alpaca.markets), auth via APCA-API-KEY-ID / APCA-API-SECRET-KEY headers, subscribe {"action":"subscribe","news":["*"]} or a symbol list; messages carry RFC-3339 created_at/updated_at, headline, summary, content, symbols, source. Concurrent connections per endpoint are 'limited based on the 

user's subscription, but in many subscriptions (or without one) this limit is 1'.

- Source: https://docs.alpaca.markets/us/docs/streaming-real-time-news
- Dated: undated (fetched 2026-09-03); connection-limit quote from https://docs.alpaca.markets/us/docs/streaming-market-data
- Notes: One live connection is enough for TSLA.

### 15. [high] Alpaca market-data plans (equities): Basic = Free, IEX real-time, 30 websocket symbols, historical since 2016 but 'latest 15 minutes' restricted, 200 historical API calls/min; Algo Trader Plus = $99/month, all US exchanges, unlimited websocket symbols, no historical restriction, 10,000 calls/min. The plan table contains NO row for News.

- Source: https://docs.alpaca.markets/us/docs/about-market-data-api
- Dated: undated (fetched 2026-09-03)
- Notes: The 2022 launch blog (https://alpaca.markets/blog/introducing-news-api-for-real-time-fiancial-news/, 2022-02-07) said News API was free to all Market Data users 'during the beta' with 200 calls/min on Free — STALE; whether News remains on Basic must be verified with a paper key.

### 16. [high] Alpaca support: 'Unfortunately, you cannot redistribute Alpaca API data' — no carve-out for internal vs. end-user display.

- Source: https://alpaca.markets/support/redistribute-alpaca-api
- Dated: 2022-11 (page date)
- Notes: Benzinga headlines may be stored/used internally for model features but not re-served to third parties; store IDs/URLs and derived labels rather than full content if any output is user-facing.

### 17. [high] SEC EDGAR full-text search covers 'the full text of all EDGAR filings submitted electronically since 2001' with boolean/phrase/wildcard operators and custom yyyy-mm-dd date ranges.

- Source: https://www.sec.gov/edgar/search/efts-faq.html
- Dated: undated (fetched 2026-09-03)
- Notes: UI documentation; API is the undocumented-but-public JSON endpoint below.

### 18. [high] Live probe of https://efts.sec.gov/LATEST/search-index?q=%22Tesla%22&forms=8-K&dateRange=custom&startdt=2024-01-01&enddt=2024-01-31&ciks=0001318605 returned hits.total.value=4; _source fields: ciks, period_ending, file_num, display_names ('Tesla, Inc. (TSLA) (CIK 0001318605)'), xsl, sequence, root_forms, file_date (2024-01-24), biz_states, sics, form, adsh (0000950170-24-007073), film_num, biz_loc

ations, file_type (EX-99.1), file_description, inc_states, items (['2.02','9.01']). No acceptance time-of-day field — dates only.

- Source: https://efts.sec.gov/LATEST/search-index?q=%22Tesla%22&forms=8-K&dateRange=custom&startdt=2024-01-01&enddt=2024-01-31&ciks=0001318605
- Dated: 2026-09-03 (fetched)
- Notes: Secondary guide (tldrfiling, 2026-04-09) lists from/size paging (size max 100), 10 req/s, User-Agent required. Join adsh -> submissions JSON for the second-precision acceptance time.

### 19. [high] Live probe of https://data.sec.gov/submissions/CIK0001318605.json: filings.recent has parallel arrays accessionNumber, filingDate, reportDate, acceptanceDateTime, form, primaryDocument, items…; sample acceptanceDateTime '2026-07-23T01:02:31.000Z' (UTC, second precision); 1,180 recent filings back to ~May 2018, plus a files[] array pointing to older-filing JSON pages.

- Source: https://data.sec.gov/submissions/CIK0001318605.json
- Dated: 2026-09-03 (fetched)
- Notes: Complete 5-year TSLA filing timeline (8-K, 10-Q, 10-K, Form 4, SC 13G…) with exact acceptance times in one or two requests. SEC says submissions API updates 'with a typical processing delay of less than a second' (https://www.sec.gov/search-filings/edgar-application-programming-interfaces, reviewed 2025-04-08).

### 20. [high] Filing-folder index.json (e.g. /Archives/edgar/data/1318605/000162828026049270/index.json) lists items with 'last-modified' like '2026-07-22 21:02:31' — Eastern time to the second, consistent with the UTC acceptanceDateTime of the same filing.

- Source: https://www.sec.gov/Archives/edgar/data/1318605/000162828026049270/index.json
- Dated: 2026-09-03 (fetched)
- Notes: Note the ET vs UTC difference between the two SEC timestamp surfaces.

### 21. [high] SEC access rules: 'current maximum request rate is 10 requests/second'; automated requests must send User-Agent 'Sample Company Name AdminContact@<domain>.com'; daily/full indexes at /Archives/edgar/daily-index/ and /full-index/ (updated nightly from ~10 p.m. ET); EDGAR accepts filings 6:00 a.m.–10:00 p.m. ET business days; submissions beginning after 5:30 p.m. ET are disseminated the following bu

siness day (Forms 3/4/5/144 etc. excepted until 10 p.m.).

- Source: https://www.sec.gov/os/accessing-edgar-data
- Dated: 2024-06-26
- Notes: Corroborated by https://www.sec.gov/submit-filings/filer-support-resources/how-do-i-guides/determine-status-my-filing (2024-06-04): post-5:30 p.m. filings 'receive a filing date of 6:00 a.m. ET the next business day'. 8-K is NOT in the exception list, so use acceptanceDateTime, never filingDate, for candle alignment.

### 22. [high] Live probe of the EDGAR 'latest filings' Atom feed (browse-edgar?action=getcurrent&type=8-K&count=40&output=atom) returned 50 entries, each with <updated> carrying time-of-day and offset (e.g. '2026-09-02T17:30:10-04:00') and links of the form /Archives/edgar/data/[CIK]/[Accession]/[Accession]-index.htm.

- Source: https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K&company=&dateb=&owner=include&start=0&count=40&output=atom
- Dated: 2026-09-03 (fetched)
- Notes: Real-time regulatory path: poll every 60-120 s (well under 10 req/s) or poll the Tesla submissions JSON directly.

### 23. [medium] Google News RSS search: https://news.google.com/rss/search?q=<query>&hl=en-US&gl=US&ceid=US:en; operators include when:Nh/Nd/Nm, after:YYYY-MM-DD and before:YYYY-MM-DD (day granularity only), intitle:, allintext:, OR, -; hard cap of 100 items per call; RSS requests are far less likely to be blocked than UI scraping.

- Source: https://www.newscatcherapi.com/blog-posts/google-news-rss-search-parameters-the-missing-documentaiton
- Dated: 2024-05-07 (updated 2026-08-21)
- Notes: Unofficial documentation; behavior confirmed by live probe below.

### 24. [high] Live probe: q=tesla+after:2024-01-15+before:2024-01-16 returned ~70 items dated 15-16 Jan 2024 with pubDate in RFC-822 with seconds (e.g. 'Mon, 15 Jan 2024 16:15:41 GMT'; some at 08:00:00); all links are news.google.com/rss/articles/<encoded> redirect URLs, publisher only in <source>.

- Source: https://news.google.com/rss/search?q=tesla+after:2024-01-15+before:2024-01-16&hl=en-US&gl=US&ceid=US:en
- Dated: 2026-09-03 (fetched)
- Notes: Historical day-by-day headline sampling IS possible (≈1,826 requests for 5 years), but coverage per day is truncated at 100, biased toward Google's ranking, and URLs must be decoded. Another 2026 sampling (cloro.dev) found the live feed skews old (median ~6.6 days). No stated ToS for automated RSS use — review Google ToS.

### 25. [medium] yfinance Ticker.get_news(count=10, tab='news'|'all'|'press releases') POSTs to Yahoo /xhr/ncp?queryRef=latestNews|newsAll|pressRelease&serviceKey=ncp_fin with serviceConfig {snippetCount: count, s:[ticker]}; there is no date/from parameter, so only the latest N items are retrievable. Item timestamps are content.pubDate in ISO 8601 (e.g. '2026-02-27T12:01:00Z').

- Source: https://github.com/ranaroussi/yfinance/blob/main/yfinance/base.py
- Dated: undated (main branch, fetched 2026-09-03); signature also in https://ranaroussi.github.io/yfinance/reference/api/yfinance.Ticker.get_news.html
- Notes: Not a historical archive — real-time supplement only; unofficial scraping of Yahoo (ToS risk). Issue #1956 (2024) reports off-ticker results.

### 26. [high] Common Crawl CC-NEWS: WARC files since 2016, listed per month at s3://commoncrawl/crawl-data/CC-NEWS/yyyy/mm/warc.paths.gz or https://data.commoncrawl.org/crawl-data/CC-NEWS/yyyy/mm/warc.paths.gz; file names CC-NEWS-yyyymmddHHMMSS-nnnnn.warc.gz where the timestamp is the fetch time of the first record; yearly totals: 2021 6,605 files/6.435 TiB, 2022 7,956/7.754 TiB, 2023 8,318/8.102 TiB, 2024 6,22

4/6.072 TiB, 2025 5,988/5.842 TiB. Anonymous S3 (--no-sign-request) or HTTPS, no AWS account required; use us-east-1.

- Source: https://data.commoncrawl.org/crawl-data/CC-NEWS/index.html
- Dated: undated (fetched 2026-09-03); access notes from https://commoncrawl.org/get-started
- Notes: No per-URL CDX index for CC-NEWS (crawler tracks URL status in OpenSearch; discovery via RSS/Atom and news sitemaps — https://github.com/commoncrawl/news-crawl). Timestamp available = WARC-Date (fetch time) plus whatever publish meta the HTML carries. ~35 TiB for 5 years makes this a heavy, optional full-text tier.

### 27. [high] Common Crawl Terms of Use grant 'a limited, non-assignable, non-transferable, non-sublicensable, non-exclusive, limited license'; users must respect third-party copyrights; Common Crawl 'strongly recommends that you obtain the advice of legal counsel before making any use, including commercial use'.

- Source: https://commoncrawl.org/terms-of-use
- Dated: 2024-03-07
- Notes: Fine for internal feature extraction; do not republish article text.

### 28. [high] Wayback CDX Server API: http://web.archive.org/cdx/search/cdx?url=<url> (required) with matchType exact|prefix|host|domain, from/to as 1-14 digit YYYYMMDDhhmmss, filter (regex, ! to negate), collapse, limit (negative for last N), fl field list, output=json, showResumeKey/resumeKey and page/showNumPages pagination; default fields urlkey,timestamp,original,mimetype,statuscode,digest,length.

- Source: https://github.com/internetarchive/wayback/blob/master/wayback-cdx-server/README.md
- Dated: undated (fetched 2026-09-03)
- Notes: Timestamps are capture times (crawl), not publish times; use to enumerate archived snapshots of headline pages (e.g. electrek.co, ir.tesla.com/press, finance.yahoo.com/quote/TSLA) and diff between captures. WebFetch in this environment could not reach web.archive.org, so no live probe.

### 29. [medium] Wayback/CDX rate limiting (secondary reporting, 2026): ~60 requests/minute average, HTTP 429 when exceeded; ignoring 429s for >1 minute triggers a one-hour firewall block that doubles on repeat; limits tightened after 2024 incidents.

- Source: https://archivarix.com/en/blog/webarchive-2026/
- Dated: 2026 (undated within page)
- Notes: Not an official IA statement; the CDX README documents no limits. Plan ~1 req/s with backoff.

### 30. [high] Pushshift access has been restricted since May 2023 to Reddit moderators approved via r/pushshiftrequest, for moderation use cases only.

- Source: https://support.reddithelp.com/hc/en-us/articles/16470271632404-Pushshift-Access-Request
- Dated: undated (fetched 2026-09-03)
- Notes: Not usable for this project.

### 31. [high] Arctic Shift (free, community-run): API at https://arctic-shift.photon-reddit.com/api/posts/search and /api/comments/search with subreddit, author, after, before, query (full text), limit ≤100 (or 'auto' for 100-1000); dynamic rate limits returning 429 with reset headers; 'After roughly 36 hours, all data is updated and should then be the same as that released in .zst dumps' (score/num_comments ar

e 0/1 before that); 'No uptime or performance guarantees'.

- Source: https://github.com/ArthurHeitmann/arctic_shift/blob/master/api/README.md
- Dated: undated (fetched 2026-09-03)
- Notes: created_utc is a unix-seconds field in Reddit data — second precision. Good for r/teslamotors, r/RealTesla, r/teslainvestorsclub, r/wallstreetbets backfill.

### 32. [medium] Academic Torrents host Pushshift/Arctic Shift-derived dumps: 'Reddit comments/submissions 2005-06 to 2025-06' (monthly zst ndjson) and 'Subreddit comments/submissions 2005-06 to 2025-12' (top 40,000 subreddits in separate files), collected by pushshift and u/RaiderBDev.

- Source: https://academictorrents.com/details/3e3f64dee22dc304cdd2546254ca1f8e8ae542b4
- Dated: undated (torrent titles cite 2025-12 coverage; fetched 2026-09-03 via search)
- Notes: Direct page fetch returned 404 for one torrent id; titles come from search results. Per-subreddit files avoid multi-TB downloads.

### 33. [high] StockTwits developer portal: 'we are currently reviewing all of our APIs, documentation and terms' and 'won't be accepting new registrations until we have finished our review' (page copyright 2021); docs URL https://api.stocktwits.com/developers/docs returns 404.

- Source: https://api.stocktwits.com/developers
- Dated: 2021 (copyright; fetched 2026-09-03)
- Notes: Secondary sources say the legacy public stream endpoint allows ~200 requests/hour per IP without a key (medium). StockTwits 'Firestream' (firestream.stocktwits.com/symbols/stream) is an SSE feed with ISO-8601 second timestamps, Basic auth, 24-hour replay only — enterprise access. No free 5-year history path.

### 34. [medium] Marketaux free plan: 100 requests/day and 3 articles per request; paid $24/mo (2,500 req/day, 20 articles/req), $49/mo (10,000/day, 50/req), $99/mo (25,000/day, 100/req); published_at is ISO-8601 UTC with microseconds (e.g. '2023-10-27T10:00:00.000000Z'); published_after/published_before filters; symbols=TSLA and filter_entities=true supported.

- Source: https://www.marketaux.com/pricing
- Dated: undated (marketaux.com returned 403 to fetch; values from search snippets of the pricing page and secondary pages apispine.com, freeapihub.com, cloro.dev dated 2026)
- Notes: Historical depth on the free plan is described only as 'limited' — not quantified. 3 articles/request x 100/day makes a 5-year TSLA backfill impractical.

### 35. [high] NewsAPI.org Developer plan: $0, '100 requests per day', articles up to 1 month old, 'Articles have a 24 hour delay', 'may be used for development and testing in a development environment only', CORS localhost only. Business $449/mo: 250,000 req/month, up to 5 years history, real-time.

- Source: https://newsapi.org/pricing
- Dated: undated (fetched 2026-09-03)
- Notes: Free tier is unusable for both backfill (1 month) and real-time (24 h delay) and prohibits production use.

### 36. [medium] Finnhub free tier: ~60 API calls/minute (plus a global 30 calls/second cap), includes company news (/company-news?symbol=TSLA&from=YYYY-MM-DD&to=YYYY-MM-DD; datetime returned as unix seconds; fields headline, source, url, summary, related); free-tier company news is limited to ~1 year of history; free licence is non-commercial ('the moment your app is monetised or redistributes data, you need a pa

id plan').

- Source: https://apicostcalc.com/finnhub.html
- Dated: 2026-08-15 (page 'last verified'); 1-year note from search snippets citing finnhub.io/docs/api/company-news
- Notes: finnhub.io docs/pricing are JS-rendered and returned only headers in fetch; the 1-year limit is widely reported but not confirmed on a primary page here. Real-time supplement only.

### 37. [medium] Tesla IR press-release archive at https://ir.tesla.com/press is paginated (?page=N) back to 2010 (e.g. 'Tesla Announces Pricing of Initial Public Offering', 2010); individual release URLs follow /press-release/<slug>; the site returned HTTP 403 to automated fetch, and the RSS URL that aggregators list (http://ir.tesla.com/rss/news-releases.xml) returned 404 on 2026-09-03.

- Source: https://ir.tesla.com/press?page=99
- Dated: undated (fetched 2026-09-03; 403)
- Notes: Listing shows date-only stamps per prior observation; Tesla earnings releases are also distributed via Business Wire (e.g. 'Tesla Releases First Quarter 2025 Financial Results', businesswire.com, which carries time-of-day but also returned 403). Prefer the 8-K Item 2.02 acceptanceDateTime as the authoritative minute-level timestamp.

### 38. [high] Electrek exposes the WordPress REST API: https://electrek.co/wp-json/wp/v2/posts?search=tesla returns posts with date, date_gmt (second precision, e.g. '2026-09-02T21:03:28'), modified_gmt, link, title, content, excerpt, categories[], tags[]; oldest post via order=asc is dated 2012-07-22. robots.txt does not disallow /wp-json/ or feeds and sets no crawl-delay. RSS: https://electrek.co/guides/tesla

/feed.

- Source: https://electrek.co/wp-json/wp/v2/posts?per_page=2&search=tesla
- Dated: 2026-09-03 (fetched)
- Notes: WordPress core list args: per_page (default 10; core max 100), page, after/before ISO-8601, modified_after, search, categories, tags, orderby=date (https://developer.wordpress.org/rest-api/reference/posts/). Site ToS for bulk access not reviewed.

### 39. [high] Teslarati exposes the WordPress REST API: https://www.teslarati.com/wp-json/wp/v2/posts returns date_gmt to the second (e.g. '2026-09-02T18:05:40'), link, title, categories, tags; robots.txt does not block /wp-json/ or feeds; oldest post has a bogus 1970 epoch date (site founded 2013). RSS: https://www.teslarati.com/tag/elon-musk/feed.

- Source: https://www.teslarati.com/wp-json/wp/v2/posts?per_page=2
- Dated: 2026-09-03 (fetched)
- Notes: Same paging approach as Electrek; filter by tag/category IDs for Tesla.

### 40. [medium] Polygon.io rebranded to Massive (massive.com) effective 2025-10-30; existing endpoints continue to work. Stocks Basic plan: free, 5 API calls/minute, 2 years of historical data, end-of-day only; Starter $29/mo. Ticker News endpoint not listed among Basic features.

- Source: https://massive.com/pricing
- Dated: undated (fetched 2026-09-03); rebrand per https://massive.com/blog/polygon-is-now-massive (2025-11-03)
- Notes: Comparator only — 2-year depth and 5 req/min make it unsuitable for a 5-year backfill even if news is included.

---

## Recommendations

- Backbone table = Alpaca/Benzinga historical news for symbols=TSLA (2015-present, second-precision created_at, ticker-tagged). Backfill with GET /v1beta1/news?symbols=TSLA&start=2021-09-01T00:00:00Z&end=<now>&sort=asc&limit=50&include_content=true and follow page_token; at 200 req/min the whole 5-year TSLA history is minutes of work. First verify with a paper-trading key that the free Basic plan still returns news (docs no longer list it) and record TSLA articles/day per year as a coverage metric.
- Regulatory layer = SEC EDGAR. Pull https://data.sec.gov/submissions/CIK0001318605.json (+ its files[] pages) for every Tesla filing with acceptanceDateTime (UTC, seconds); enrich 8-Ks with the items array (2.02 earnings, 7.01/8.01 other events, 5.02 officer changes) and EX-99.1 links from EFTS (join on adsh). Use acceptanceDateTime, never filingDate (post-17:30 ET filings get next-day filing dates). Send a declared User-Agent and stay <10 req/s.
- Broad-web full-text layer = GDELT. For 5-year backfill prefer BigQuery gdelt-bq.gdeltv2.gkg_partitioned with WHERE _PARTITIONTIME BETWEEN ... AND (LOWER(V2Organizations) LIKE '%tesla%' OR LOWER(V2Persons) LIKE '%elon musk%'), selecting only DATE, DocumentIdentifier, SourceCommonName, V2Organizations, V2Persons, V2Themes, V2Tone — run it in monthly slices and check bytes-processed estimates so the 1 TiB/month free quota is not exhausted (check table size via __TABLES__ first). Fallbacks: (a) download the ~175k 15-minute gkg.csv.zip files from masterfilelist.txt and grep locally (free, bandwidth-bound); (b) DOC API sliced into 1-hour windows with maxrecords=250, sort=DateAsc, sourcelang:english, at <=1 request/5 s with a User-Agent (≈43.8k windows ≈ 2.5 days sequential). Store GDELT rows with ts_precision='15min_batch' and ts_kind='seen'.
- Publisher layer = Electrek + Teslarati via WordPress REST: iterate /wp-json/wp/v2/posts?after=<ISO>&before=<ISO>&per_page=100&page=N&orderby=date&order=asc (optionally categories/tags for Tesla), store date_gmt (seconds), link, title, excerpt; ~1 request per 100 posts, so 5 years is a few thousand requests — throttle to ~1 req/s and review each site's ToS. Add their RSS feeds for real-time.
- Social layer (optional) = Reddit via Academic Torrents per-subreddit dumps (r/teslamotors, r/RealTesla, r/teslainvestorsclub, r/wallstreetbets; created_utc seconds) or the Arctic Shift API with after/before windows and limit=auto, honoring 429s. Skip StockTwits (registration closed, no history) and Pushshift (mod-only).
- Headline gap-filler = Google News RSS day-by-day (q=Tesla+OR+TSLA+after:YYYY-MM-DD+before:YYYY-MM-(DD+1)) — 1,826 requests for 5 years, <=100 items/day, RFC-822 pubDate with seconds; decode the news.google.com/rss/articles redirect to the publisher URL and dedupe against Alpaca/GDELT by URL/title. Treat as supplementary because of the 100-item cap and ranking bias.
- Unified schema: news_event(id, source, source_id, url, headline, body_ref, published_ts_utc, ts_kind ENUM('published','accepted','seen','captured'), ts_precision ENUM('second','minute','15min_batch','day'), symbols[], entities jsonb, source_domain, raw jsonb). Alignment rule: bar_ts = floor_5min(published_ts_utc converted to America/New_York); if outside 09:30-16:00 ET, set session_bucket='pre'|'post'|'closed' and also attach next_session_open_bar_ts. For 15-minute-batch sources, attach to all 5-min bars in [ts-15min, ts] with a 'candidate' flag rather than a single bar.
- Real-time ingestion: (1) one Alpaca news WebSocket (news:['TSLA'] or '*') with REST catch-up on reconnect using start=last_seen; (2) poll SEC getcurrent Atom (type=8-K) and the Tesla submissions JSON every 60-120 s; (3) every 15 min read GDELT lastupdate.txt and filter the new gkg.csv.zip for tesla/musk, or consume Web NGrams 3.0 (1-minute files) for lower latency; (4) poll Electrek/Teslarati /wp-json posts?after=<last>&per_page=100 (or RSS) every 2-5 min; (5) Google News RSS q=Tesla+when:1h every 10-15 min as a supplement. All real-time sources emit into the same schema so the live 'why did this candle move' lookup is identical to the backtest.
- Licensing posture: keep Benzinga/Alpaca content internal (no redistribution); GDELT and Common Crawl are usable with attribution/copyright respect; do not build on NewsAPI free (dev-only, 24 h delay) or Finnhub free (non-commercial, ~1 year); use SEC data freely.
- Skip or defer Common Crawl News (6-8 TiB/year, no URL index) unless full article bodies from a curated domain list are needed for LLM-generated explanations; if used, stream WARCs by month, filter by WARC-Target-URI host, and take WARC-Date as capture time with HTML meta (article:published_time) as publish time.

---

## Edge cases

See `../edge-cases.md` for handling and tests.

- Timestamp semantics differ by source: Alpaca created_at (publish/ingest, UTC seconds), SEC acceptanceDateTime (UTC seconds) vs index.json last-modified (Eastern), GDELT DATE/seendate (15-minute processing batch, UTC), WordPress date (site local) vs date_gmt, Google News pubDate (GMT, sometimes 00 seconds), Wayback timestamp (capture time). Normalize to UTC and record ts_kind/ts_precision per row.
- GDELT batch timestamps mean a story could have been published up to 15 minutes (plus crawl lag) before the recorded time; a 12:00:00Z seendate can explain a 11:45-12:00 candle. Never treat GDELT time as the causal instant.
- GDELT DOC 'tesla' returns body-mention matches (probe returned Honda, NIO, RT stories) — apply title/entity filters (V2Organizations/V2Persons in GKG) and domain whitelists; expect heavy duplicate URLs (acknowledged in Web NGrams docs).
- GDELT DOC API hard-caps at 250 records with no cursor; a busy hour for Tesla can exceed 250 English articles, so windows may need to shrink to 15 minutes on high-volume days (earnings, Musk headlines).
- GDELT API rate limiting is IP-level and unpublished; community-reported blocks outlast the violation. Serialize requests (>=5 s apart), send a User-Agent, honor Retry-After, and prefer raw files/BigQuery for bulk.
- SEC: 8-Ks transmitted after 17:30 ET carry the next business day's filing date and are disseminated the next morning — filingDate can be off by a day versus the market-relevant acceptance time; EFTS returns file_date only.
- SEC 10 req/s applies across all sec.gov/data.sec.gov hosts and a missing/undeclared User-Agent yields blocks; bulk index files update only nightly (~10 p.m. ET).
- Alpaca: end defaults may be '15 minutes ago' on the free plan for other data types; check whether news REST on Basic is delayed. Benzinga updated_at changes on corrections — dedupe by id and prefer created_at.
- Alpaca 'symbols' tagging is Benzinga's: Musk/SpaceX/X/xAI stories that move TSLA may not be tagged TSLA. Consider a second pull with symbols omitted plus a headline keyword filter.
- Pre-market/after-hours news (earnings at ~16:05 ET, Musk posts at night) has no regular-session 5-minute candle; decide whether to use extended-hours bars or attach to the next open bar with a 'gap' flag.
- DST transitions and half-days (early 13:00 ET closes) affect 5-minute bucketing when converting UTC to America/New_York.
- Google News RSS: 100-item cap, day-level date bounds, redirect URLs that must be decoded, duplicate stories across sub-queries, and unknown/undocumented terms for automated use.
- Wayback CDX: ~60 req/min then 429 and escalating hour-long blocks; captures are sparse and irregular, so headline pages may be missing for many days.
- Arctic Shift data is not final for ~36 hours (scores 0/1) and the service offers no uptime guarantee; dynamic 429s. Reddit created_utc is fine, but deleted/removed posts may differ between API and dumps.
- Site fetch blocks encountered today: ir.tesla.com (403), businesswire.com (403), marketaux.com (403), finnhub docs (JS-rendered), web.archive.org (blocked from this environment) — production crawlers will need proper headers or alternative sources.
- Vendor renames/stale docs: Polygon.io is now Massive; Alpaca's 2022 'free during beta' news blog is stale; GDELT DOC docs are from 2017 though behavior was reconfirmed live.
- BigQuery cost trap: a single unpartitioned SELECT * over gkg_partitioned can exceed the 1 TiB free quota; always filter _PARTITIONTIME and columns, and use dry-run byte estimates.
- Licensing: Alpaca/Benzinga prohibits redistribution; NewsAPI Developer is dev-only with 24 h delay; Finnhub free is non-commercial; Common Crawl requires respecting third-party copyright; Reddit content has its own data-use policies.

---

## Unresolved

- Whether Alpaca's News API (REST and WebSocket) is still included in the free Basic market-data plan in 2026 — the current plan table has no News row; only the 2022 launch blog said it was free 'during the beta'. Verify with a paper key.
- TSLA-specific Benzinga article volume per year 2021-2026 via Alpaca, and whether created_at reflects Benzinga publication or Alpaca ingestion time.
- Current size (bytes) of gdelt-bq.gdeltv2.gkg_partitioned and eventmentions_partitioned — last public figure is 3.6 TB (2016); determines whether a 5-year filtered query fits in the 1 TiB/month free tier.
- Official GDELT DOC API rate limit and block duration (only community figures: ~1 request/5 s/IP).
- How GDELT GKG normalizes the Tesla entity in V2Organizations ('tesla', 'tesla motors', 'tesla inc') — needs an empirical query before filtering.
- Marketaux free-plan historical depth (described only as 'limited').
- Finnhub free-tier company-news history limit (~1 year) — reported by secondary sources; primary docs page is JS-rendered and unverified here.
- Tesla IR: whether an RSS feed currently exists (aggregator-listed URL returned 404), whether press-release pages expose time-of-day, and whether automated access is permitted (site returns 403 to bots).
- StockTwits: whether/when developer registration reopens and whether legacy unauthenticated endpoints (≈200 req/hour) remain available and permitted.
- Official Internet Archive CDX rate limits and terms for bulk automated access (terms page did not render; 60 req/min figure is secondary).
- WordPress REST per_page maximum on Electrek/Teslarati (core default cap is 100) and each site's terms for bulk API access.
- Whether Massive (ex-Polygon) Basic free plan includes the Ticker News endpoint (not listed on the pricing page).
- Google's terms regarding automated consumption of Google News RSS at ~2k requests for backfill plus periodic polling.
