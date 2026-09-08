# Methodology for (a) an automated intraday event study labeling notable 5-minute TSLA candles with news causes and learning news-type → move mappings, and (b) honest evaluation of MACD/RSI threshold rules for options entries with a $50–$100 per-contract take-profit

Research conducted 2026-09-02/03 by an automated agent with web access, then
adversarially fact-checked where the API permitted. 64 findings, 11 recommendations, 19 edge cases.

Every fact carries its source URL and a confidence rating. Facts marked low
confidence were not used as load-bearing inputs to the PRD.

---

## Findings

### 1. [high] Classic event-study normal-return model is the market model R_it = α_i + β_i R_mt + ε_it; abnormal return AR_it = R_it − (α̂_i + β̂_i R_mt); CAR_i = Σ_t AR_it over the event window; Patell standardized residual scales AR by s_i·√C_it with C_it = 1 + 1/T + (R_mt − R̄_m)² / Σ(R_mt − R̄_m)²; BMP (Boehmer-Musumeci-Poulsen) standardized cross-sectional test corrects for event-induced variance; Kolari-P

ynnönen multiplies BMP by √((1 − r̄)/(1 + (n−1) r̄)) for cross-sectional correlation. Typical daily estimation windows cited: 90, 100, or 250 days (with a 45-day gap before the event); event windows 1–10 days.

- Source: https://mike-data-analysis.share.connect.posit.cloud/sec-event-studies.html
- Dated: undated (accessed 2026-09-03)
- Notes: Secondary compilation that follows MacKinlay (1997, J. Econ. Lit. 35:13–39, https://www.semanticscholar.org/paper/Event-Studies-in-Economics-and-Finance-Mackinlay/61d66e74e0d6973baf01ced1ddc27bc182c88bce). For a single-name intraday design (one stock, many events) the cross-sectional dimension is 'events' not 'firms'; use time-of-day-normalized residuals (see Andersen–Bollerslev finding) instead of raw σ_ε.

### 2. [medium] Intraday event studies measure CAR_T = Σ_{t=0}^{T} AR_t with T in minutes; a data-driven event-window procedure computes CAR over the first ~5 minutes post-event, then extends minute by minute until the CAR stops being significant (the first non-significant CAR defines T*). Because intraday volatility is structurally highest right after the open and before the close, significance is assessed again

st a 60-trading-day control distribution of same-clock-time CARs, marking the event CAR significant if it exceeds the 2.5th/97.5th percentile. Jump-based alternatives listed: Aït-Sahalia jump-diffusion, bipower variation (BPV), Jiang–Oomen statistics; results are sensitive to model choice.

- Source: https://www.eventstudytools.com/intraday-event-studies
- Dated: undated (accessed 2026-09-03)
- Notes: Commercial methodology page, not peer-reviewed, but consistent with the academic sources below. Useful as the template for the 'notable candle → event window' algorithm.

### 3. [high] The Federal Reserve Bank of San Francisco's U.S. Monetary Policy Event-Study Database uses 30-minute windows around FOMC statement releases, 70-minute windows covering the Chair's post-meeting press conference, and 30-minute windows around FOMC-minutes releases, built from LSEG Tick History high-frequency data; policy surprises are the first principal component of money-market futures rate changes

 (Acosta et al. 2025 approach). Page updated 8/3/2026.

- Source: https://www.frbsf.org/research-and-insights/data-and-indicators/us-monetary-policy-event-study-database/
- Dated: 2026-08-03
- Notes: Adopt these window lengths as the default 'macro confounder exclusion windows' (statement: 14:00–14:30 ET; presser: 14:30–15:40 ET).

### 4. [high] Bradley, Clarke, Lee & Ornthanalai (2014, J. Finance 69:645–673) show I/B/E/S time stamps for intraday analyst recommendations are systematically delayed: using newswire time stamps, 30-minute returns are +1.83% for upgrades and −2.10% for downgrades, versus −0.07% and −0.09% using I/B/E/S stamps; recommendations are more likely than earnings announcements or guidance to cause intraday price jumps

.

- Source: https://onlinelibrary.wiley.com/doi/abs/10.1111/jofi.12107
- Dated: 2014
- Notes: Direct evidence that timestamp provenance dominates attribution accuracy: always store the earliest primary timestamp (newswire/8-K acceptance/X post time), not the aggregator's ingestion time.

### 5. [medium] Jiang, Li & Wang (2021, J. Financial Economics, 'Pervasive underreaction: Evidence from high-frequency data') decompose trading days into 15-minute intervals to capture the initial response to high-frequency firm news and find prices continue to drift in the same direction over subsequent trading days; 15-minute sampling is described as essentially optimal, with lower frequencies raising Type I/II

 error rates.

- Source: https://www.sciencedirect.com/science/article/abs/pii/S0304405X21001306
- Dated: 2021
- Notes: Details from search-result summaries; ScienceDirect abstract fetch was blocked. Supports 5–15 minute reaction windows plus a post-event drift label.

### 6. [high] Groß-Klußmann & Hautsch (2011, J. Empirical Finance 18:321–340) use 20-second data for LSE stocks with an automated news-analytics feed and find distinct responses in returns, volatility, trading volume and bid-ask spreads to news arrivals; classifying news by indicated relevance is 'crucial to filter out noise'; sentiment has some predictability for price trends but profitability is 'deteriorated

 by increased bid-ask spreads'.

- Source: https://ideas.repec.org/a/eee/empfin/v18y2011i2p321-340.html
- Dated: 2011
- Notes: Implication: a relevance filter (e.g., ticker-tagged, headline-level) must precede attribution; spread widening after news is a cost for options entries too.

### 7. [medium] Kalev, Liu, Pham & Jarnecic (2004, J. Banking & Finance 28:1441–1467) find the arrival rate of firm-specific announcements has a positive, significant effect on the conditional variance of intraday returns (after controlling for volume and high opening volatility) and that including the news-count variable reduces GARCH volatility persistence, especially intraday.

- Source: https://papers.ssrn.com/sol3/papers.cfm?abstract_id=407760
- Dated: 2004
- Notes: Supports using news-count in the volatility model that produces the z-score denominator.

### 8. [medium] Aït-Sahalia et al., 'So Many Jumps, So Few News' (NBER WP 32746, July 2024), using Thomson Reuters News Analytics, report that most relevant news lead quickly to price jumps, but 'the vast majority of price jumps do not have identifiable public news that can explain them'.

- Source: https://www.nber.org/papers/w32746
- Dated: 2024-07
- Notes: Exact percentages not extractable (PDF failed to parse). Key design implication: expect a large 'no identifiable cause' class; do not force a label.

### 9. [medium] Baker, Bloom, Davis & Sammon, 'What Triggers Stock Market Jumps?' (NBER WP 28687, Apr 2021, revised through May 2025) classify >8,000 large daily jumps since 1900 across 19 national markets using next-day newspaper accounts; roughly 17% of US jumps have no identifiable reason; 38% of jumps are attributed to US economic/policy developments; monetary policy and government spending account for a disp

roportionate share of upward jumps.

- Source: https://www.nber.org/papers/w28687
- Dated: 2025-05
- Notes: The 17% figure comes from a search-result summary of the paper; the full ~17-category taxonomy could not be retrieved (CEPR and AEA pages blocked). Project site: https://sites.google.com/view/stock-market-jumps/home. Their human-coded newspaper attribution with clarity scores is the closest published precedent for an event-labelling scheme.

### 10. [high] Lee & Mykland (2008, RFS) jump test: L(i) = r_i / σ̂(i), where σ̂² is a local bipower-variation estimate over a window of K returns, V̂(n,i) = (π/2(K−1)) Σ_j |Δ_j X||Δ_{j−1} X|; the max of |L| is normalized as ξ_n = (M_n − C_n)/a_n with C_n = √(2 log n) − (log π + log log n)/(2√(2 log n)) and a_n = 1/√(2 log n), rejecting when ξ_n exceeds the Gumbel α-quantile (p = 1 − exp(−e^{−ξ})). The test make

s no allowance for time-of-day volatility differences.

- Source: https://arxiv.org/html/2605.20828
- Dated: 2026-05-21
- Notes: arXiv 2605.20828 'Adaptive Test for Jump' restates the LM statistic; original: Lee & Mykland 2008 https://galton.uchicago.edu/~mykland/paperlinks/LeeMykland-2535.pdf. Seasonality caveat from https://www.sciencedirect.com/science/article/pii/S1544612323011868 search summary.

### 11. [medium] Lee & Mykland (2008) recommend local-volatility window sizes K = 78, 110, 156 and 270 observations for returns sampled at 60, 30, 15 and 5 minutes respectively.

- Source: https://s3.amazonaws.com/real.stlouisfed.org/wp/2007/2007-032.pdf
- Dated: 2007
- Notes: Reported in St. Louis Fed WP 2007-032 'Jumps, Cojumps and Macro Announcements' per search summary; K=270 five-minute bars ≈ 3.5 trading days of RTH data (78 bars/day).

### 12. [high] Andersen & Bollerslev (1997, J. Empirical Finance 4:115–158) document strong intraday periodicity (U-shape) in 5-minute return volatility and estimate it with a flexible Fourier form so returns can be deseasonalized before volatility modeling; a later multiplicative-component GARCH decomposes intraday volatility into daily volatility × time-scaling factor × normalized diurnal profile.

- Source: https://www.sciencedirect.com/science/article/abs/pii/S0927539897000042
- Dated: 1997
- Notes: Multiplicative component GARCH reference: https://arxiv.org/pdf/2111.02376. Practical version: σ̂_TOD(bucket) = robust std of 5-min returns in the same clock bucket over the prior 20–60 days.

### 13. [medium] Relative Volume by time of day (RVOL-TOD) compares a bar's volume to the average volume of the same clock-time bar on prior days (e.g., today's 9:30 5-minute bar vs. prior 9:30 bars), typically over a 10–20 day lookback; readings ≥2 are considered elevated and ≥3 strong.

- Source: https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/relative-volume-rvol
- Dated: undated (accessed 2026-09-03)
- Notes: Thresholds are practitioner conventions, not empirical. Prefer z-score of log(volume) within bucket for a symmetric statistic.

### 14. [medium] Realized beta is defined as realized covariance between asset and market returns divided by realized market variance (Andersen, Bollerslev, Diebold & Wu 2006); realized betas are less persistent than variances/covariances and best modeled as stationary. Separately, 5-minute log returns are commonly used because microstructure noise can be safely ignored at that frequency, and beta estimation from 

high-frequency returns improves when a lead and lag of the market return are included (Dimson-style).

- Source: https://papers.ssrn.com/sol3/papers.cfm?abstract_id=542802
- Dated: 2006
- Notes: Lead/lag statement from search summary of 'Beta measurement with high frequency returns' (Finance Research Letters, https://www.sciencedirect.com/science/article/abs/pii/S1544612321005687). Formula: β̂ = Σ r_i r_m / Σ r_m² over the window; Dimson: sum of β on r_m,t−1, r_m,t, r_m,t+1.

### 15. [high] 'The Arrival of News and Return Jumps in Stock Markets: A Nonparametric Approach' (arXiv 1901.02691, Jan 2019) finds non-scheduled company announcements and some macro announcements generate jumps following release, and documents 'pre-jumps' preceding scheduled information arrivals, indicating non-gradual information leakage (SPY with macro announcements; Nasdaq Nordic large caps).

- Source: https://arxiv.org/abs/1901.02691
- Dated: 2019-01-09
- Notes: Implication: for scheduled events, examine a pre-event window too (e.g., −15 min) and label pre-positioning separately.

### 16. [medium] 'News and intraday jumps: Evidence from regularization and class imbalance' (North American J. Econ. & Finance, 2022) links jump probability to news features (lead/lag timing, topic, relevance, surprise, persistence, sentiment) via elastic-net / adaptive-lasso logistic regression with class-imbalance handling because jumps are rare; jumps with news have more persistent price impact than jumps with

out news, though no-news jumps retain some impact up to 120 minutes.

- Source: https://www.sciencedirect.com/science/article/abs/pii/S1062940822000900
- Dated: 2022
- Notes: Template for the 'learn news-type → move' model: regularized logistic/multinomial model with imbalance correction, not naive frequency tables.

### 17. [medium] McWilliams & Siegel (1997, Academy of Management Journal 40:626–657) recommend excluding observations with other major (confounding) events within a two-day window around the focal event—dividends, earnings, executive changes, restructurings, M&A, JVs, litigation, guidance changes, major contracts—and stress short windows and careful event definition.

- Source: https://www.researchgate.net/publication/234075703_Event_Studies_in_Management_Research_Theoretical_and_Empirical_Issues
- Dated: 1997
- Notes: For 5-minute data the analogous rule is: flag/exclude candles with ≥2 distinct candidate events inside the attribution window, and flag all candles inside scheduled-macro windows.

### 18. [high] Tesla's Q2 2026 production & deliveries 8-K (exhibit 99.1) was accepted by EDGAR at 2026-07-02 09:01:26 (EDGAR times are US Eastern), i.e., ~29 minutes before the 9:30 ET open; the same release stated Q2 financial results would be posted after market close on Wednesday, July 22, 2026.

- Source: https://www.sec.gov/Archives/edgar/data/1318605/000162828026046717/
- Dated: 2026-07-02
- Notes: Primary-source timestamp for the deliveries event. Electrek's article was published 6:52 a.m. PT (9:52 ET), consistent. Pre-market release means the 'event candle' is the 9:30 open bar and the reaction is largely an overnight/open gap, not a 5-minute return.

### 19. [high] Tesla Q2 2026: 480,126 deliveries (Model 3/Y 467,762; other 12,364), 451,758 produced, 13.5 GWh storage, vs. Tesla-compiled consensus 406,024 (StreetAccount 406,600); TSLA nonetheless closed down about 7.5% on July 2, 2026 (worst day in nearly a year), attributed to the beat being anticipated/priced in.

- Source: https://www.fool.com/investing/2026/07/02/tesla-quarterly-deliveries-jump-25-here-s-why-the-stock-fell-anyway/
- Dated: 2026-07-02
- Notes: Also CNBC https://www.cnbc.com/2026/07/02/tesla-tsla-q2-2026-vehicle-delivery-production.html and Electrek https://electrek.co/2026/07/02/tesla-q2-2026-deliveries-480126/. Key edge case: sign of surprise ≠ sign of move; the model must include pre-event run-up/positioning features.

### 20. [high] Tesla posts quarterly financial results after market close (e.g., Q1 2026 on Wednesday April 22, 2026) with the Q&A webcast at 4:30 p.m. Central / 5:30 p.m. Eastern.

- Source: https://www.sec.gov/Archives/edgar/data/1318605/000162828026022956/exhibit9911111.htm
- Dated: 2026-04
- Notes: Earnings reaction is realized in after-hours and the next-day open; the earnings call (5:30 ET) is a second, separable event.

### 21. [medium] TSLA options implied roughly a 5.76% earnings move in July 2026 (largest since ~6% in Oct 2025); practitioner sources put TSLA's average post-earnings move at roughly 7–10% over recent quarters; expected move is commonly approximated as ~85% of the ATM straddle price.

- Source: https://www.cnbc.com/2026/07/21/tesla-shares-poised-for-biggest-earnings-move-in-a-year.html
- Dated: 2026-07-21
- Notes: Historical average from a Substack/Barchart summary (low-medium). Use as a prior for the 'earnings' event class magnitude, not as a parameter.

### 22. [high] 2026 FOMC meetings: Jan 27–28, Mar 17–18, Apr 28–29, Jun 16–17, Jul 28–29, Sep 15–16, Oct 27–28, Dec 8–9; statements released 2:00 p.m. ET; minutes released three weeks later at 2:00 p.m. ET (e.g., Feb 18, Apr 8, May 20, Jul 8, Aug 19); SEP meetings in Mar/Jun/Sep/Dec. Tentative 2027 dates listed (Jan 26–27, Mar 16–17, Apr 27–28, Jun 8–9, Jul 27–28, Sep 14–15, Oct 26–27, Dec 7–8).

- Source: https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm
- Dated: 2026 (accessed 2026-09-03)
- Notes: Press conference begins 2:30 p.m. ET per multiple sources (search summary). Encode as scheduled-macro events with FRBSF window lengths.

### 23. [high] BLS CPI 2026 release dates (all 08:30 a.m. ET): Jan 13, Feb 13, Mar 11, Apr 10, May 12, Jun 10, Jul 14, Aug 12, Sep 11, Oct 14, Nov 10, Dec 10.

- Source: https://www.bls.gov/schedule/news_release/cpi.htm
- Dated: 2026 (accessed 2026-09-03)
- Notes: Employment Situation is also 8:30 a.m. ET, typically first Friday (search summary). Both fall pre-open; the 9:30 candle inherits the reaction.

### 24. [medium] NHTSA recalls data (Office of Defects Investigation) is available via API (http://www.nhtsa.gov/webapi/), a daily-updated flat file (FLAT_RCL.zip) and a data dictionary (RCL.txt); records date back decades and cover vehicles, tires, child seats, equipment. Manufacturers must notify NHTSA within 5 business days of a defect determination.

- Source: https://catalog.data.gov/dataset/nhtsas-office-of-defects-investigation-odi-recalls-nhtsa-api
- Dated: undated (accessed 2026-09-03)
- Notes: nhtsa.gov itself returned 403. Recall 'date' fields are report-received/publication dates without intraday time; market-moving timestamps usually come from the press (Reuters/Bloomberg) hours to days later—attribute via the news timestamp, not the NHTSA date.

### 25. [medium] Public Musk-post datasets: Kaggle 'Elon Musk Tweets 2010 to 2025 (April)' and a Zenodo archive of 60,567 tweets (June 4, 2010 – January 24, 2025). X API pricing moved to pay-per-use by default in Feb 2026 (~$0.005 per post read; legacy Basic $200/mo and Pro $5,000/mo closed to new signups; Basic auto-migrated from June 1, 2026).

- Source: https://www.kaggle.com/datasets/dadalyndell/elon-musk-tweets-2010-to-2025-march
- Dated: 2025-04
- Notes: X API pricing from third-party blogs (e.g., https://postproxy.dev/blog/x-api-pricing-2026/), low-medium confidence; verify at developer.x.com. Gap: no free source for posts after April 2025.

### 26. [medium] Massive (formerly Polygon.io) Benzinga Analyst Ratings endpoint returns rating date (YYYY-MM-DD), action type (upgrades, downgrades, maintains, reiterates, initiates_coverage_on, etc.), firm, analyst, and split-adjusted price target; filterable by ticker, firm, action, date range.

- Source: https://massive.com/docs/rest/partners/benzinga/analyst-ratings
- Dated: undated (accessed 2026-09-03)
- Notes: Date-only granularity—insufficient for 5-minute attribution on its own (cf. Bradley et al. 2014). Pair with the Benzinga news headline timestamp for the same rating.

### 27. [high] Alpaca News API: GET /v1beta1/news, Benzinga-sourced, history back to 2015; params start/end (RFC-3339), sort, symbols, limit 1–50, include_content, exclude_contentless, page_token; fields id, headline, author, created_at, updated_at (RFC-3339), summary, content, url, images, symbols, source.

- Source: https://docs.alpaca.markets/reference/news-3
- Dated: undated (accessed 2026-09-03)
- Notes: Use created_at as event time; updated_at indicates edits. Free-plan availability and Benzinga-vs-original-source latency not documented.

### 28. [high] Massive/Polygon Ticker News: GET /v2/reference/news with ticker and published_utc.gte/gt/lte/lt filters, order, sort, limit (default 10, max 1000); fields include published_utc (RFC3339 UTC), publisher, tickers, insights{sentiment, sentiment_reasoning}, keywords, article_url; data updates hourly; Basic plan retains 2 years, paid plans since 2016-06-22.

- Source: https://massive.com/docs/rest/stocks/news
- Dated: undated (accessed 2026-09-03)
- Notes: 'Updates hourly' means this feed is unsuitable for live attribution latency but fine for historical labels if published_utc is the original publish time.

### 29. [high] Alpaca historical bars: GET /v2/stocks/bars; timeframe [1-59]Min (e.g., 5Min), [1-23]Hour, 1Day, 1Week, [1,2,3,4,6,12]Month; adjustment raw|split|dividend|spin-off|all; feed sip|iex|boats|otc; limit up to 10,000; bar fields t (bar open time, RFC-3339 ns precision, tz-aware), o,h,l,c,v,n (trade count), vw (VWAP). IEX data is free (≈2.5% of US volume); SIP consolidated data requires Algo Trader Plus

, except historical queries ending ≥15 minutes ago.

- Source: https://docs.alpaca.markets/us/reference/stockbars
- Dated: undated (accessed 2026-09-03)
- Notes: Bar timestamp = open time: a 09:30 5-min bar spans 09:30:00–09:34:59; align news timestamps accordingly. IEX-only bars understate volume and can misprice the 5-min close for RVOL/z-score—use SIP for research. Free-plan/15-minute details from https://docs.alpaca.markets/us/docs/market-data-faq (medium).

### 30. [medium] SEC EDGAR full-text search (efts.sec.gov) is free, requires no key, indexes filings 2001–present with form-type/date filters, and is rate-limited to 10 requests/second (temporary IP block if exceeded); EDGAR filing indexes expose an acceptance date-time for each filing.

- Source: https://tldrfiling.com/blog/sec-edgar-full-text-search-api
- Dated: undated (accessed 2026-09-03)
- Notes: Acceptance timestamp confirmed directly on the Tesla filing index above. 8-K Item 2.02/7.01/8.01 filings give exact-to-the-second times for earnings, deliveries, and material events.

### 31. [high] RSI (Wilder 1978): RSI = 100 − 100/(1 + RS), RS = Average Gain / Average Loss over 14 periods; first averages are simple 14-period means of gains and losses; thereafter Average Gain = [(prior Average Gain × 13) + current Gain]/14 (same for losses). Standard thresholds 70 overbought / 30 oversold, with 80/20 as a stricter alternative; Constance Brown's ranges: bull markets 40–90 (40–50 support), be

ar markets 10–60 (50–60 resistance). StockCharts uses ≥250 data points before the chart start for RSI convergence.

- Source: https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/relative-strength-index-rsi
- Dated: undated (accessed 2026-09-03)
- Notes: Because of recursive smoothing, RSI values depend on the series start—warm up ≥250 bars and verify parity across libraries.

### 32. [high] MACD (Appel): MACD Line = 12-period EMA − 26-period EMA of closes; Signal Line = 9-period EMA of the MACD Line; Histogram = MACD Line − Signal Line. Signal types: signal-line crossover (bullish when MACD crosses above signal), centerline (zero) crossover, and divergence. Caveats: MACD is unbounded so it is 'not particularly good for identifying overbought and oversold levels'; crossovers at extrem

es are less reliable and crossovers in non-trending markets produce whipsaws.

- Source: https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/macd-moving-average-convergence-divergence-oscillator
- Dated: undated (accessed 2026-09-03)
- Notes: EMA multiplier k = 2/(n+1). Histogram sign changes coincide with signal crossovers; 'histogram turning' (Δhist sign change) is an earlier, noisier variant.

### 33. [medium] TA-Lib RSI(timeperiod=14) requires 15 price observations because the first value depends on 14 consecutive changes; functions with memory (EMA, RSI) have an 'unstable period' that defaults to 0 and can be raised via set_unstable_period(); a compatibility switch selects TA-Lib vs. Metastock behavior, and TA-Lib's RSI matches MetaStock's exactly.

- Source: https://github.com/TA-Lib/ta-lib-python/issues/603
- Dated: undated (accessed 2026-09-03)
- Notes: Also https://ta-lib.github.io/ta-lib-python/. For reproducibility fix the warm-up (e.g., drop first 250 bars) rather than relying on library defaults.

### 34. [medium] Wilder's smoothing (RMA) is an EMA with α = 1/N, equivalent to pandas ewm(alpha=1/n, adjust=False); a 14-period RMA responds like a 27-period standard EMA (2N−1). pandas-ta's default rsi uses RMA and exposes a talib=True switch; the 'ta' library's RSIIndicator(close, window=14) and MACD(close, window_slow=26, window_fast=12, window_sign=9) expose rsi(), macd(), macd_signal(), macd_diff().

- Source: https://technical-analysis-library-in-python.readthedocs.io/en/latest/ta.html
- Dated: undated (accessed 2026-09-03)
- Notes: RMA/EMA equivalence from https://www.luxalgo.com/library/concept/rma/ (medium). Seeding differs across libraries (SMA seed vs. first value), so RSI can differ by several points early in a series—assert numerical parity in tests.

### 35. [high] pandas-ta latest PyPI release is 0.4.71b0 (pre-release, 2025-09-14), requires Python ≥3.12, uses numba/numpy/pandas, has 150+ indicators plus 60 candlestick patterns when TA-Lib is installed; marked beta/potentially unstable.

- Source: https://pypi.org/project/pandas-ta/
- Dated: 2025-09-14
- Notes: A NumPy-2/OpenBB fork exists (pandas-ta-openbb, https://pypi.org/project/pandas-ta-openbb/). Pin exact versions.

### 36. [high] TA-Lib Python wrapper 0.7.1 (released 2026-07-16) requires the TA-Lib C library 0.6.x; binary wheels for Linux/macOS/Windows and Python 3.9–3.14; NumPy 2 supported from 0.5.x onward (use 0.4.x for NumPy 1); install via pip, brew install ta-lib, or conda-forge; BSD-2-Clause.

- Source: https://pypi.org/project/TA-Lib/
- Dated: 2026-07-16

### 37. [high] 'ta' (bukosabino) latest release is 0.11.0 (2023-11-02), MIT license, pandas-based; no release in ~3 years.

- Source: https://pypi.org/project/ta/
- Dated: 2023-11-02
- Notes: Maintenance risk; acceptable as a cross-check implementation only.

### 38. [high] vectorbt (open source) 1.1.0 released 2026-07-05; Apache-2.0 with Commons Clause (free to use, cannot sell products primarily consisting of it); Python 3.11–<3.15; pandas/NumPy/Numba with optional Rust engine; described as the community edition of the separate paid VectorBT PRO.

- Source: https://pypi.org/project/vectorbt/
- Dated: 2026-07-05

### 39. [high] vectorbt Portfolio.from_signals(price, entries, exits, init_cash=..., fees=..., slippage=..., size=..., sl_stop=..., tp_stop=..., freq=...) builds a valid in/out position timeline from non-alternating signals; parameter grids are broadcast (e.g., run_combs over 10,000 dual-SMA windows) and results inspected via pf[...].stats(). Documentation warns to generate signals at the very end of the bar (cl

ose) or risk look-ahead bias; standard fixes are shifting signals one bar or filling at next bar's open.

- Source: https://vectorbt.dev/getting-started/usage/
- Dated: undated (accessed 2026-09-03)
- Notes: Same-bar execution warning also from https://forexcodes.com/learn/same-bar-execution-python (medium). Note sl_stop/tp_stop are percent-of-entry on the underlying, not option P&L.

### 40. [high] statsmodels 0.15.0 multipletests(pvals, alpha=0.05, method='hs', ...) supports bonferroni, sidak, holm-sidak, holm, simes-hochberg, hommel, fdr_bh, fdr_by, fdr_tsbh, fdr_tsbky, fdr_gbs; returns reject, pvals_corrected, alphacSidak, alphacBonf; procedures control FWER/FDR in the independent case and most are robust under positive correlation.

- Source: https://www.statsmodels.org/stable/generated/statsmodels.stats.multitest.multipletests.html
- Dated: undated (v0.15.0, accessed 2026-09-03)
- Notes: statsmodels also supplies OLS with cov_type='HAC' (Newey–West) for market-model regressions on autocorrelated 5-min data.

### 41. [high] Benjamini–Hochberg: sort p-values P(1)≤…≤P(m); find the largest k with P(k) ≤ (k/m)·α; reject H(1..k). FDR = E[V/R]. Benjamini–Yekutieli for arbitrary dependence uses P(k) ≤ k/(m·c(m))·α with c(m)=Σ_{i=1}^{m} 1/i ≈ ln m + γ. FDR control is less stringent than FWER (Bonferroni: α/m) and therefore has more power at the cost of more Type I errors.

- Source: https://en.wikipedia.org/wiki/False_discovery_rate
- Dated: undated (accessed 2026-09-03)

### 42. [medium] Brock, Lakonishok & LeBaron (1992, J. Finance 47:1731–1764) found moving-average and trading-range-break rules on the DJIA 1897–1986 produced buy-signal returns significantly above sell-signal returns; Ready (1997/2002) showed using intraday data that the profits were largely unachievable due to slippage between signal and execution, and later work attributed the apparent success to data snooping.

- Source: https://onlinelibrary.wiley.com/doi/abs/10.1111/j.1540-6261.1992.tb04681.x
- Dated: 1992
- Notes: Ready: https://papers.ssrn.com/sol3/papers.cfm?abstract_id=64168.

### 43. [high] Sullivan, Timmermann & White (1999, J. Finance 54:1647–1691) applied White's Reality Check bootstrap to 7,846 technical rules on 100 years of DJIA data; after adjusting for data snooping across the full rule universe, they found low profitability in a 10-year out-of-sample period.

- Source: https://onlinelibrary.wiley.com/doi/10.1111/0022-1082.00163
- Dated: 1999
- Notes: PDF: https://www.kevinsheppard.com/files/teaching/mfe/advanced-econometrics/Sullivan_Timmermann_White.pdf. The bootstrap is the stationary bootstrap of Politis & Romano.

### 44. [high] Marshall, Cahan & Cahan (2008, J. Empirical Finance 15:199–210) tested 7,846 popular intraday technical rules on 5-minute data for an S&P 500 ETF (2002–2003) and found none profitable after accounting for data-snooping bias.

- Source: https://www.sciencedirect.com/science/article/abs/pii/S0927539807000588
- Dated: 2008
- Notes: Closest published analog to the proposed 5-minute indicator evaluation; the prior should be 'no edge' until multiple-testing-corrected evidence says otherwise.

### 45. [high] Bajgrowicz & Scaillet (2012, J. Financial Economics 106:473–491) used the false discovery rate to select technical rules on DJIA 1897–2011; persistence tests show an investor could never have selected ex ante the future best-performing rules, and even in-sample performance is completely offset by low transaction costs.

- Source: https://www.sciencedirect.com/science/article/abs/pii/S0304405X1200116X
- Dated: 2012-12

### 46. [medium] Chong & Ng (2008, Applied Economics Letters 15:1111–1114) found MACD and RSI rules generated returns above buy-and-hold on 60 years (1935–1994) of FT30 data—one of few positive results, but on monthly-frequency index data without a data-snooping correction.

- Source: https://www.tandfonline.com/doi/full/10.1080/13504850600993598
- Dated: 2008
- Notes: Follow-up 'Revisiting the Performance of MACD and RSI Oscillators' (JRFM 2014, https://www.mdpi.com/1911-8074/7/1/1) tests other markets with mixed results.

### 47. [high] Neely, Rapach, Tu & Zhou (2014, Management Science 60:1772–1791) find technical indicators (MA, momentum, volume rules) have statistically and economically significant in- and out-of-sample power for the monthly US equity premium, comparable to macro variables, with regime dependence: technical indicators better detect the equity-premium decline near business-cycle peaks, macro variables the rise 

near troughs.

- Source: https://pubsonline.informs.org/doi/10.1287/mnsc.2013.1838
- Dated: 2014-07
- Notes: Regime dependence is documented at monthly horizon; do not extrapolate magnitude to 5-minute bars.

### 48. [medium] Han, Yang & Zhou (2013, JFQA 48:1433–1461) show a moving-average timing strategy applied to volatility-sorted decile portfolios substantially outperforms buy-and-hold, with profitability increasing in volatility (a proxy for information uncertainty).

- Source: https://www.cambridge.org/core/journals/journal-of-financial-and-quantitative-analysis/article/abs/new-anomaly-the-crosssectional-profitability-of-technical-analysis/B9E41049F2E55B4F274D46E72ECA8E29
- Dated: 2013-10
- Notes: Motivates conditioning indicator hit rates on a realized-volatility regime.

### 49. [medium] Hansen (2005) SPA test is more powerful and less sensitive to poor/irrelevant alternatives than White's Reality Check because it studentizes each model and uses a sample-dependent null; Romano & Wolf (2005) StepM and Hsu, Hsu & Kuan (2010) Step-SPA extend these to stepwise procedures that identify which rules (not just the best) beat the benchmark while controlling (generalized) familywise error.

- Source: https://www.sciencedirect.com/science/article/abs/pii/S0927539810000022
- Dated: 2010
- Notes: Hansen 2005 PDF: https://cdr.lib.unc.edu/downloads/zp38wf793.

### 50. [high] Harvey, Liu & Zhu (2016, Review of Financial Studies 29:5–68) catalog 316 published return predictors and argue, using a multiple-testing framework (Bonferroni, Holm, BHY) that allows for test correlation and publication bias, that a new predictor should clear a t-statistic hurdle above 3.0 rather than 2.0.

- Source: https://academic.oup.com/rfs/article-abstract/29/1/5/1843824
- Dated: 2016-01

### 51. [high] Deflated Sharpe Ratio (Bailey & López de Prado 2014): PSR(SR*) = Z[ (SR̂ − SR*)·√(T−1) / √(1 − γ3·SR̂ + ((γ4 − 1)/4)·SR̂²) ] with γ3 skewness and γ4 kurtosis of returns; SR0 = √V[SR_n] · ((1 − γ)·Z⁻¹[1 − 1/N] + γ·Z⁻¹[1 − 1/(N·e)]) with N independent trials, γ ≈ 0.5772; DSR = PSR(SR0). The expected maximum SR after 1,000 independent zero-skill backtests is ≈3.26.

- Source: https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf
- Dated: 2014
- Notes: Formula text confirmed via https://marti.ai/qfin/2018/05/30/deflated-sharpe-ratio.html (2018-05-30). SR̂ and T must be in the same frequency (per-bar or per-trade).

### 52. [medium] Combinatorial Purged Cross-Validation (López de Prado, AFML 2018 ch. 7 & 12): split into N groups, test on k at a time → C(N,k) train/test splits; purging removes training rows whose label horizon overlaps a test set; embargo removes training rows immediately after each test set; the number of reconstructed backtest paths is φ(N,k) = (k/N)·C(N,k) (e.g., N=6, k=2 → 15 splits, 5 paths). A synthetic-

environment comparison found CPCV yields lower probability of backtest overfitting and higher DSR than k-fold or walk-forward.

- Source: https://en.wikipedia.org/wiki/Purged_cross-validation
- Dated: undated (accessed 2026-09-03)
- Notes: Comparison paper: https://www.sciencedirect.com/science/article/abs/pii/S0950705124011110. Python: pip install purgedcv (MIT) provides PurgedKFold, CombinatorialPurgedCV, deflated_sharpe_ratio, probabilistic_sharpe_ratio, minimum_backtest_length (https://github.com/eslazarev/purged-cross-validation).

### 53. [medium] Triple-barrier labeling (AFML ch. 3) labels each signal by which of three barriers is hit first—profit-taking, stop-loss, or a vertical (max holding time) barrier—with barrier widths scaled to volatility; meta-labeling separates the side decision (primary signal) from the size/take decision (secondary classifier) to cut false positives.

- Source: https://mlfinpy.readthedocs.io/en/latest/Labelling.html
- Dated: undated (accessed 2026-09-03)
- Notes: Directly maps to the options objective: PT barrier = +$50–100 option P&L, SL barrier = −$X, vertical barrier = end-of-day or expiry.

### 54. [high] Wilson score interval for a binomial proportion: p ∈ [1/(1 + z²/n)]·(p̂ + z²/(2n) ± (z/(2n))·√(4n·p̂(1−p̂) + z²)); the Wald interval p̂ ± z√(p̂(1−p̂)/n) collapses to zero width near p̂→0 or 1 and overshoots [0,1]; Clopper–Pearson is exact but conservative; required n for margin E is ≈ z²·p(1−p)/E².

- Source: https://en.wikipedia.org/wiki/Binomial_proportion_confidence_interval
- Dated: undated (accessed 2026-09-03)
- Notes: Derived: to distinguish a 55% hit rate from 50% at α=0.05 (two-sided) with 80% power needs n ≈ (1.96+0.84)²·0.25/0.05² ≈ 784 independent signals per regime cell—most regime × indicator cells will be underpowered.

### 55. [medium] Trading expectancy per trade = (win rate × average win) − (loss rate × average loss); in Van Tharp R-multiples, Expectancy(R) = (win rate × average winning R) − (loss rate × 1R). Example: 50% wins at +$200, 50% losses at −$100 → +$50/trade.

- Source: https://www.pnlledger.com/expectancy-r-multiples-the-plain-english-guide/
- Dated: undated (accessed 2026-09-03)
- Notes: Practitioner sources only; the formula is elementary. Report expectancy with a bootstrap CI, per regime, net of spread/commission.

### 56. [high] OIC: delta is 'a theoretical estimate of how much an option's premium may change given a $1 move in the underlying'; long calls 0 to 1.00, long puts 0 to −1.00; deep ITM deltas approach 1.00 and OTM approach 0, with the effect sharpening as expiration nears. Some traders view |delta| as an approximate probability of finishing ITM, but 'Delta is constantly changing during market hours and will typi

cally not accurately predict the exact change in an option's premium.'

- Source: https://www.optionseducation.org/advancedconcepts/delta
- Dated: undated (accessed 2026-09-03)
- Notes: Black–Scholes call delta = e^{−qτ}·N(d1); N(d2) is the risk-neutral ITM probability (https://en.wikipedia.org/wiki/Greeks_(finance)).

### 57. [high] OIC 'Rule of 16' (June 2026): daily 1-σ move ≈ IV% × price / √252 ≈ IV/16 (e.g., $100 stock at 20% IV ≈ $1.25/day). For 0DTE, gamma and theta are concentrated in the shortest-dated ATM contract and rise exponentially into expiry; vega is roughly proportional to time and nearly absent at 0DTE; a 0DTE ATM call 'may lose 100% of its extrinsic value over the trading day, while a 10-day option loses on

ly a small percentage.'

- Source: https://www.optionseducation.org/news/may-keytakeaways
- Dated: 2026-06
- Notes: Derived for TSLA at $357 and 45% IV: daily 1σ ≈ $10.0; per-5-minute-bar 1σ ≈ 2.8%/√78 ≈ 0.32% ≈ $1.13.

### 58. [high] Brenner–Subrahmanyam approximation: ATM option price ≈ 0.4·S·σ·√τ (0.4 ≈ 1/√(2π)); accuracy degrades away from ATM. Used to back out IV from ATM straddles (straddle ≈ 0.8·S·σ·√τ).

- Source: https://support.spotgamma.com/hc/en-us/articles/15246449280787-Brenner-and-Subrahmanyam-Approximation
- Dated: undated (accessed 2026-09-03)
- Notes: Derived TSLA examples (S=$357, σ=45%): 5-trading-day ATM ≈ 0.4×357×0.45×√(5/252) ≈ $9.05 (~$905/contract); 1-trading-day ATM at the open ≈ $4.05 (~$405/contract) decaying to intrinsic by close. A $50–$100 target is therefore +12–25% on a 0DTE ATM or +5.5–11% on a weekly ATM.

### 59. [medium] TSLA closed at $357.01 on 2026-09-02; TSLA 30-day implied volatility readings in mid-2026 ranged roughly 42% (Fintel) to 49% with IV rank 83/100 (July 15, 2026 reading).

- Source: https://fintel.io/siv/us/tsla
- Dated: 2026-07 to 2026-09
- Notes: Price from search summary of Yahoo/Investing data (medium); IV figures are 2–3 months stale—treat as order-of-magnitude only and fetch live IV before sizing.

### 60. [medium] The SEC approved Nasdaq's proposal to list additional Monday and Wednesday weekly expirations for 'Magnificent Seven' single stocks including TSLA, NVDA, AAPL, AMZN, META, MSFT, GOOG (plus Broadcom and XLF); articles date the approval to January 19, 2026 with listing starting January 26, 2026, giving TSLA Mon/Wed/Fri expirations (0DTE three days a week).

- Source: https://finance.yahoo.com/news/sec-approves-expanded-option-expirations-113650138.html
- Dated: 2026-01-19
- Notes: Start date from secondary sources (moomoo, gar.capital). Verify current expiration calendar on the OCC/Nasdaq site before hard-coding expiry logic.

### 61. [medium] TSLA options are in the Penny Pilot/penny-increment program: quotes in $0.01 increments below $3.00 and $0.05 at or above $3.00; TSLA is described as Tier-1 liquidity with ATM spreads commonly $0.01–$0.03 wide.

- Source: https://www.optionseducation.org/news/penny-increments
- Dated: undated (accessed 2026-09-03)
- Notes: Spread-width figure from a practitioner blog (low-medium); measure from OPRA quotes. Even a $0.05 round-trip on a 0DTE is $5/contract (5–10% of a $50–100 target).

### 62. [high] Standardized exchange-traded equity options normally represent 100 shares of the underlying; equity and narrow-based ETF options trade 9:30 a.m.–4:00 p.m. ET (some broad-based ETF/index options until 4:15 p.m. ET).

- Source: https://www.optionseducation.org/referencelibrary/faq/general-information
- Dated: undated (accessed 2026-09-03)
- Notes: So a $50–$100 per-contract target equals a $0.50–$1.00 change in option price; with Δ≈0.5 that is roughly a $1–$2 (0.3–0.6%) move in TSLA before theta.

### 63. [low] Public event studies of Musk's tweets and TSLA give mixed results: some find no significant abnormal returns; others find positive, significant CARs for Tesla-related positive-sentiment tweets, and one minute-level study (900-minute windows) detected abnormal returns for ~9 minutes after a tweet; higher overall tweet frequency is associated with negative abnormal returns.

- Source: https://digitalcommons.georgiasouthern.edu/honors-theses/850/
- Dated: 2021–2023
- Notes: Student theses and lower-tier journals; treat as weak priors. Key design point: Tesla-related vs. unrelated posts must be separate classes.

### 64. [low] Trading-day counts and announcement effects: over 1958–2009, average excess stock return was 11.4 bps on macro/FOMC announcement days vs 1.1 bps on other days, with >60% of realized excess returns earned on announcement days that make up ~13% of trading days.

- Source: https://www.federalreserve.gov/econres/feds/files/2026023pap.pdf
- Dated: 2026
- Notes: From a search summary citing Fed FEDS work; verify in the paper. Supports treating scheduled-macro days as a distinct regime rather than a nuisance.

---

## Recommendations

- Define a 'notable candle' with two time-of-day-normalized statistics computed on closed 5-minute RTH bars (78/day): z_ret(t) = r_t / σ̂_TOD(bucket(t)), where σ̂_TOD is a robust (MAD-based) std of log returns for the same clock bucket over the prior 20–60 trading days (Andersen–Bollerslev periodicity); and z_vol(t) = (log V_t − μ_logV,TOD)/σ_logV,TOD or RVOL_TOD = V_t / mean(V same bucket, 20 days). Flag notable if |z_ret| ≥ 3 OR (|z_ret| ≥ 2 AND RVOL_TOD ≥ 2). Run Lee–Mykland (K=270) as a second detector and store both flags; calibrate thresholds to the empirical 99th percentile rather than Gaussian quantiles because TSLA 5-min returns are fat-tailed.
- Compute market-adjusted abnormal returns before flagging: AR_t = r_TSLA,t − (α̂ + β̂ r_SPY,t) (and a QQQ variant), with β̂ from a rolling 20-day OLS on 5-minute returns including ±1 lag of the market return (Dimson), HAC standard errors via statsmodels. Store both raw and abnormal z-scores; a candle that is notable in raw but not abnormal terms is labeled 'market-wide'.
- Attribution algorithm: for each notable candle at bar-open time T, collect candidate events with primary timestamp in [T − 15 min, T + 5 min) (bars are open-time stamped; a 5-min close at T+5 includes reactions to news at T+4:59). Rank candidates by (relevance: TSLA-tagged > sector > macro) and by lag; assign the earliest relevant primary-source event; if ≥2 unrelated candidates fall in the window, label 'confounded'; if none, label 'unexplained' (expect a large share per Aït-Sahalia et al. and Baker et al.). Record lag = T − event_time and the CAR path at +5, +15, +30, +60 minutes and to close (event-window length chosen by the eventstudytools stopping rule against a 60-day same-clock control distribution).
- Event taxonomy (proposed classes with primary timestamp source): EARNINGS (8-K Item 2.02 EDGAR acceptance, after-close), EARNINGS_CALL (17:30 ET), DELIVERIES (8-K ~09:01 ET, pre-open), GUIDANCE/PRODUCT (8-K 7.01/8.01, IR press release), RECALL (news timestamp; NHTSA date as secondary), REGULATORY/LEGAL (NHTSA/SEC/DOJ news), MUSK_POST_TESLA vs MUSK_POST_OTHER (X post time), ANALYST_RATING (newswire headline time; Benzinga ratings date is day-only), MACRO_SCHEDULED (CPI/NFP 08:30, FOMC 14:00/14:30 with FRBSF windows), MARKET_WIDE (SPY/QQQ |z| ≥ 3 with no TSLA-specific news), PEER/SECTOR (competitor news), UNEXPLAINED, CONFOUNDED. Pre-open/after-close events map to the 09:30 bar and must be measured as gap returns (close→open) separately from intraday 5-minute returns.
- Learning news-type → move mappings: use a regularized (elastic-net) multinomial/logistic model or gradient-boosted trees with class-imbalance handling, features = event class, surprise sign/magnitude where available (deliveries vs consensus, rating direction), pre-event 30-min CAR (positioning), time-of-day bucket, regime (RV tercile, VIX level, trend), and market-wide z; targets = triple-barrier outcome or CAR at +15/+60 min. Report per-class mean CAR with bootstrap CIs and sample counts; refuse to publish a class mapping with n < 30 events.
- Indicator evaluation protocol: (1) compute RSI(14) and MACD(12,26,9) on closed 5-min bars with ≥250-bar warm-up and unit-test parity against TA-Lib; (2) signals fire on bar close t and fill at bar t+1 open (shift by one bar in vectorbt) with explicit spread/slippage; (3) pre-register the rule grid (RSI thresholds {20,25,30}/{70,75,80}, MACD signal-cross, zero-cross, histogram-turn; regimes: RV tercile × trend (price vs 200-bar EMA or ADX≥25) × time-of-day × macro-day) and count total trials N; (4) evaluate with walk-forward AND CPCV (purgedcv) with purge = label horizon and embargo ≥ 1 day; (5) report hit rate with Wilson CI, expectancy per trade with bootstrap CI, and Sharpe deflated by N trials (DSR); (6) correct p-values across the grid with fdr_bh (statsmodels) and, for the 'best rule' claim, Hansen SPA/Step-SPA or at least a Reality-Check-style stationary bootstrap; (7) require the effect to survive on 2024–2026 hold-out data never touched during grid selection.
- Set the null hypothesis to 'no edge': Marshall–Cahan–Cahan (5-min SPY ETF, 7,846 rules, none survive), STW 1999, and Bajgrowicz–Scaillet all find intraday/daily technical rules do not survive data-snooping corrections and low transaction costs. Any positive result must clear t > 3 (Harvey–Liu–Zhu) after correction; otherwise the PRD should state indicators are used as regime/timing filters conditioned on event class, not standalone entries.
- Options translation: express the $50–$100 target as an option-price move of $0.50–$1.00 per contract (100 multiplier). Expected option P&L ≈ Δ·ΔS·100 + ½Γ·ΔS²·100 − Θ·Δt·100 (Greeks Taylor expansion). With TSLA ≈ $357 and 45% IV: per-5-min 1σ ≈ $1.13, daily 1σ ≈ $10; a Δ=0.5 contract needs ≈ $1–2 of underlying movement in the trade's direction, i.e., ~1–2 five-minute sigmas—reachable within minutes by noise alone, so the stop-loss and holding-time barriers define the edge, not the target. Prefer 0.45–0.60 delta with 2–7 days to expiry for signal horizons of 15–120 minutes (limits theta ≈ premium/(2·T) ≈ $0.90/day on a $9 weekly vs. total extrinsic loss intraday on 0DTE); use 0DTE only for event-window trades with hard time stops before 14:00 ET theta acceleration. Model theta and spread explicitly; a $0.05 spread is 5–10% of the target.
- Evaluate options rules on option P&L, not underlying direction: hit rate must be computed from actual or modeled option prices (OPRA 1-minute quotes, or Black–Scholes repricing with a per-bar IV series and the day's skew). A directional hit on TSLA that fails to reach +$0.50 on the contract before the vertical barrier is a loss after theta and spread.
- Data plumbing: use SIP-consolidated 5-min bars (Alpaca /v2/stocks/bars, feed=sip, adjustment=all; bar t = open time) plus SPY and QQQ bars; news from Alpaca/Benzinga (created_at) and Massive/Polygon (published_utc) cross-checked against EDGAR acceptance timestamps for filings, the FOMC/BLS calendars for macro, and an X-post archive (Kaggle/Zenodo to Apr 2025, then X pay-per-use API) for Musk posts. Persist every event with source, primary_timestamp, ingest_timestamp, and latency so timestamp bias (Bradley et al.) can be audited.
- Statistical power budgeting: with ~78 bars/day, 252 days/year → ~19,650 bars/year; at |z|≥3 expect ≈ 100–300 notable candles/year (fat tails), of which a large fraction will be unexplained. Regime × indicator cells will typically have n < 800, below the sample needed to separate 55% from 50% hit rates; report power alongside hit rates and merge cells hierarchically (shrinkage) rather than reporting sparse cells.

---

## Edge cases

See `../edge-cases.md` for handling and tests.

- Pre-market and after-hours events (deliveries at ~09:01 ET, earnings after 16:00 ET, CPI/NFP at 08:30 ET) have no 5-minute RTH candle at the event time; the reaction shows up as the 09:30 bar's gap. Measure close→open gap and first-30-minute CAR separately; do not compute z-scores on the overnight return with intraday σ.
- Bar timestamp semantics: Alpaca bars are stamped at bar OPEN; a 5-minute bar labeled 09:35 spans 09:35:00–09:39:59. News at 09:39:30 belongs to the 09:35 bar, not 09:40.
- Aggregator timestamp lag: news feeds may carry ingestion/update time (updated_at) or hourly batch refresh (Massive 'updates hourly'); Benzinga created_at can lag the original wire/X post by minutes; analyst ratings from Benzinga carry a date only. Mis-stamped events create the Bradley et al. artifact (true +1.83% 30-min reaction appears as −0.07%).
- Confounded windows: multiple events within ±15 minutes (e.g., Musk post during FOMC presser) must be labeled 'confounded' and excluded from class-average CARs; keep them for a multi-label model only.
- Sign of surprise ≠ sign of move (Q2 2026 deliveries beat by 18% yet TSLA fell 7.5%): include pre-event run-up (positioning) and implied-move features; classify outcomes relative to expectations and pre-positioning, not headline direction.
- Pre-jumps/leakage before scheduled events (arXiv 1901.02691): a notable candle 5–15 minutes before a scheduled release is not 'unexplained'—label 'pre-positioning:<event>'.
- Time-of-day heteroskedasticity: raw-return z-scores over-flag the 09:30–10:00 and 15:30–16:00 buckets; Lee–Mykland also ignores the diurnal pattern. Always normalize by same-bucket σ.
- Market-wide moves: a TSLA |z|≥3 candle coinciding with SPY/QQQ |z|≥3 and no TSLA news is 'market-wide'; beta-adjust first. Realized beta on 5-min data is noisy—use 20-day windows with ±1 lag and cap β within [0.5, 3.5] to avoid sign flips.
- Stock splits/dividends and IEX-only bars distort volume z-scores and RVOL; use adjustment=all and SIP feed; TSLA's 2020 and 2022 splits affect any history that spans them.
- Indicator warm-up and library parity: RSI/EMA are recursive; values differ across libraries for the first ~250 bars and depend on seeding (SMA seed vs first value). Session boundaries also matter: decide whether EMAs carry across the overnight gap or reset daily, and document it.
- Same-bar look-ahead in vectorbt: signals computed on the close and filled at that same close overstate results; shift signals one bar or fill at next open. Also avoid using the current bar's high/low for stop fills without intrabar assumptions.
- Multiple testing inflation: a modest grid (6 RSI thresholds × 3 MACD variants × 3 vol regimes × 2 trend states × 4 time buckets = 432 trials) yields an expected max Sharpe ≈ 3 under the null (Bailey–López de Prado); an uncorrected 'best cell' will look excellent by construction.
- Overlapping labels: 60-minute horizons on 5-minute bars overlap 12-fold; naive k-fold leaks. Use purged/embargoed CV and sample uniqueness weights.
- Options-specific: 0DTE ATM extrinsic decays to zero intraday with theta accelerating after ~14:00 ET; IV crush after earnings/deliveries can turn a correct directional call into a loss; expiration-day pin risk and assignment for ITM contracts held to 16:00 ET; Penny-increment quoting means $0.05 ticks above $3.00 premiums, so $0.50 targets are 10 ticks; wide spreads and thin quotes in the first minute after news (Groß-Klußmann & Hautsch) raise entry cost precisely when signals fire.
- Delta ≠ probability: |Δ| overstates the probability of finishing ITM (N(d1) vs N(d2)); for short-dated OTM contracts the gap is material—use N(d2) or the empirical hit rate.
- Weekly expiration calendar changed in Jan 2026 (Mon/Wed/Fri for TSLA); backtests before that date cannot assume Mon/Wed 0DTE liquidity existed.
- Regime leakage: regime labels computed with full-sample quantiles (e.g., RV terciles over 2020–2026) leak future information; compute regimes with trailing windows only.
- Sparse classes: RECALL, REGULATORY and unrelated MUSK_POST classes may have dozens of events over several years—report n and CIs, and do not train per-class regressions on n < 30.
- Holidays and early closes (13:00 ET) shrink the day to 42 bars; time-of-day buckets and RVOL baselines must handle them explicitly.

---

## Unresolved

- Exact fractions in Aït-Sahalia et al. (2024) 'So Many Jumps, So Few News' (share of jumps matched to news, share of relevant news producing jumps, matching window) — PDF not parseable; needs manual read of NBER w32746.
- Full list of Baker–Bloom–Davis–Sammon jump-trigger categories and their exact jump threshold (commonly cited as |daily return| > 2.5%) — CEPR and AEA pages returned 403/unparseable; needs manual read of NBER w28687 or the project's Google Sheet.
- Whether Tesla's deliveries releases consistently hit EDGAR at ~09:00 ET (only Q2 2026 acceptance time 09:01:26 verified); earlier quarters and the IR-site publish time vs. EDGAR acceptance offset are unverified.
- NHTSA recall data: which date field (report-received vs. public notice) and whether any intraday time exists; nhtsa.gov blocked. Likely day-granular only.
- Latency between original publication (wire/X/IR) and Benzinga created_at / Massive published_utc — not documented by either vendor.
- Current TSLA spot, IV30, and ATM option premiums as of 2026-09-03 (price $357.01 from a search summary; IV 42–49% from May–July 2026 readings) — all derived premium/theta figures are illustrative.
- Historical intraday TSLA options quote data source, cost, and coverage (OPRA via Massive/Polygon, ThetaData, Cboe DataShop) — not researched; required to evaluate options P&L honestly.
- Broker commission per contract and realistic fill assumptions for TSLA 0DTE/weekly options — not sourced.
- Access to Musk X posts after April 2025 without paid X API (pay-per-use ~$0.005/read per third-party blogs; official pricing page not fetched).
- Whether vectorbt open-source 1.1.0 supports option-P&L-based stops natively (sl_stop/tp_stop are underlying-percentage based); likely requires custom P&L simulation outside vectorbt.
- Peer-reviewed evidence specifically on RSI/MACD threshold rules at 5-minute frequency on single stocks (only ETF-level intraday evidence found: Marshall–Cahan–Cahan 2008); regime-filter (ADX/volatility) evidence found is practitioner-grade only.
- Expected reaction-lag distribution (seconds to minutes) for TSLA-specific news in 2025–2026 — literature values (20-second LSE data, 15-minute US intervals, 30-minute analyst windows) are from other markets/eras and must be re-estimated on TSLA data.
