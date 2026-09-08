# US equity options market rules and edge cases a rule-enforcing TSLA options paper-trading bot must implement (hours/calendar, TSLA expiration cycle incl. Mon/Wed weeklies, exercise/assignment, PDT replacement (June 2026), cash-account rules, approval levels, spread margin, LULD/halts, earnings/IV crush, corporate actions, tick sizes/fills, regulatory fees) — researched 2026-09-02/03 against primary sources

Research conducted 2026-09-02/03 by an automated agent with web access, then
adversarially fact-checked where the API permitted. 38 findings, 15 recommendations, 19 edge cases.

Every fact carries its source URL and a confidence rating. Facts marked low
confidence were not used as load-bearing inputs to the PRD.

---

## Findings

### 1. [high] Cboe Rule 5.1: Regular Trading Hours for equity options are 9:30 a.m. to 4:00 p.m. ET Monday-Friday; only options on certain ETFs/ETNs/Trust Issued Receipts that the Exchange designates (e.g. SPY, QQQ) may trade past 4:00 p.m., and 'in no case will the RTH session continue after 4:15 p.m.' TSLA (single-stock) options therefore stop trading at 16:00 ET.

- Source: https://www.govinfo.gov/content/pkg/FR-2025-10-03/html/2025-19445.htm
- Dated: 2025-09-30 (filing date; FR published 2025-10-03)
- Notes: Index options (SPX, VIX, XSP, RUT) trade until 16:15 ET RTH plus a 16:15-17:00 curb session per Cboe hours page.

### 2. [high] Cboe US options hours page: RTH 9:30 a.m.-4:15 p.m. ET (exchange-wide window), Curb 4:15-5:00 p.m. ET (SPX/XSP/VIX/RUT only), Global Trading Hours 8:15 p.m.-9:25 a.m. ET (index products only). 2026 early closes: Nov 27 and Dec 24, RTH 09:30-13:00 ET. New Year's Day, Good Friday and Christmas have no sessions at all; other holidays have modified GTH only.

- Source: https://www.cboe.com/about/hours/us-options/
- Dated: accessed 2026-09-02

### 3. [medium] Cboe notice C2026081001: 21 equity option classes INCLUDING TSLA (also AAPL, AMZN, NVDA, MSFT, META, GOOGL, AVGO, etc.) are to get expanded sessions: GTH 7:30-9:25 a.m. ET and a Curb session 4:00-4:15 p.m. ET, effective Aug 17, 2026 'TBD pending regulatory review'; no market or stop/stop-limit orders allowed in those sessions. RTH remains 9:30-4:00 p.m. ET.

- Source: https://www.cboe.com/notices/content/?id=61230
- Dated: 2026-08 (Reference ID C2026081001)
- Notes: Status of regulatory approval not confirmed. Bot should treat anything outside 09:30-16:00 ET as out-of-scope by default and make extended-session support a config flag.

### 4. [high] NYSE 2026 full-day holidays: New Year's Day Thu Jan 1; MLK Day Mon Jan 19; Washington's Birthday Mon Feb 16; Good Friday Fri Apr 3; Memorial Day Mon May 25; Juneteenth Fri Jun 19; Independence Day (observed) Fri Jul 3; Labor Day Mon Sep 7; Thanksgiving Thu Nov 26; Christmas Fri Dec 25. Early closes: Fri Nov 27 and Thu Dec 24 at 1:00 p.m. ET (eligible options 1:15 p.m. ET). Core hours 9:30 a.m.-4:0

0 p.m. ET.

- Source: https://www.nyse.com/markets/hours-calendars
- Dated: accessed 2026-09-02
- Notes: 2027 partial: Jan 1, Jan 18, Feb 15, Good Friday Mar 26, Juneteenth (observed) Jun 18. Rule: when New Year's Day falls on Saturday no holiday is observed (relevant 2028). TSLA is Nasdaq-listed; Nasdaq follows the same holiday schedule.

### 5. [high] pandas_market_calendars (pip install pandas_market_calendars): mcal.get_calendar('NYSE').schedule(start_date, end_date) returns tz-aware market_open/market_close per session with early closes reflected; open_at_time() checks a timestamp. Also ships 'CBOE_Equity_Options' (08:30-15:00 America/Chicago = 09:30-16:00 ET, early close 12:00 CT) and 'CBOE_Index_Options' (close 15:15 CT, early close 12:15 

CT) and 'CFE'/'CBOE_Futures'. NYSE calendar covers 1885-present incl. all full closes, early closes, late opens.

- Source: https://raw.githubusercontent.com/rsheftel/pandas_market_calendars/master/pandas_market_calendars/calendars/cboe.py
- Dated: accessed 2026-09-02 (docs PDF dated 2026-05-27)
- Notes: README: https://github.com/rsheftel/pandas_market_calendars . CBOE_* calendars inherit holiday rules from the CFE class; verify their 2026 early-close list against NYSE before relying on them.

### 6. [high] exchange_calendars (pip install exchange_calendars, Apache-2.0, actively maintained): xcals.get_calendar('XNYS'); methods is_session(date), sessions_in_range(), is_open_on_minute(ts), session_open()/session_close(); calendars cover regular trading only (no pre/post) and are 'side aware'. No dedicated Cboe options calendar (use XNYS and apply 16:00/13:00 ET option close).

- Source: https://github.com/gerrymanoim/exchange_calendars
- Dated: accessed 2026-09-02

### 7. [high] Standard monthly equity options expire on the third Friday of the expiration month; since the Feb 1, 2015 cutover the expiration date is the Friday itself (previously the Saturday after the third Friday). If the third Friday is an exchange holiday, the last trading day/expiration is the preceding Thursday.

- Source: https://www.federalregister.gov/documents/2013/06/20/2013-14685/self-regulatory-organizations-the-options-clearing-corporation-notice-of-no-objection-to-advance
- Dated: 2013-06-20 (rule); cutover 2015-02-01
- Notes: 2026 instance: June 19, 2026 (third Friday) is Juneteenth -> June monthly (and quarterly 'triple witching') expires Thursday June 18, 2026 (secondary confirmation: https://www.macroption.com/options-expiration-calendar/).

### 8. [medium] Cboe Rule 4.5 Short Term Option Series (weeklys): the Exchange may list series expiring on each of the next five Fridays that are business days and not standard/monthly/quarterly expiration Fridays; 'if the Exchange is not open for business on a Friday, the Short Term Option Expiration Date ... will be the first business day immediately prior to that Friday' (i.e., Thursday). 2026 shifted Friday w

eeklys: Thu Apr 2 (Good Friday Apr 3), Thu Jul 2 (Jul 3 holiday), Thu Jun 18 (Juneteenth), Thu Dec 24 (Christmas Dec 25; Dec 24 is ALSO a 13:00 early close), Thu Dec 31 (Jan 1 2027).

- Source: https://www.sec.gov/files/rules/sro/cboe/2023/34-99113-ex5.pdf
- Dated: 2023 rule text; accessed 2026-09-02
- Notes: Rule text came via search summary of SEC exhibit; specific 2026 dates cross-checked with Cboe XSP fact sheet and Macroption. Cboe 2026 options calendar PDF (https://cdn.cboe.com/resources/options/Cboe2026OPTIONSCalendar.pdf) is the authoritative list but could not be text-extracted here.

### 9. [high] TSLA has Monday and Wednesday weekly expirations (in addition to Friday weeklys and monthlies) effective Jan 26, 2026 under the Nasdaq ISE Short Term Option Series 'Qualifying Securities' expansion (SEC approved Jan 16, 2026). Nine names qualified: AAPL, AMZN, GOOGL, META, MSFT, NVDA, TSLA, AVGO, IBIT. Contracts are P.M.-settled with physical delivery; Friday weeklys and monthlies unchanged.

- Source: https://www.govinfo.gov/content/pkg/FR-2026-01-22/html/2026-01118.htm
- Dated: 2026-01-22 (FR approval order); listing effective 2026-01-26
- Notes: Broker confirmation: https://help.firstrade.info/en/articles/13604696-new-monday-wednesday-options-expirations-now-available . Cboe adopted the same in Rule 4.5(d), operative Jan 16, 2026: https://www.govinfo.gov/content/pkg/FR-2026-01-26/html/2026-01374.htm

### 10. [high] Qualifying Securities criteria (re-measured quarterly): (1) market cap > $700B for stocks (or ETF AUM > $50B) on last trading day of prior quarter; (2) monthly options volume > 10 million sides in the last month before quarter end; (3) position limit >= 250,000 contracts; (4) in the Penny Interval Program. Exchanges may list up to TWO Monday and TWO Wednesday expirations beyond the current week. N

O Monday/Wednesday expiry is listed on a day with an official (SEC-filed) earnings announcement after the close. If Monday is not a business day the series expires the first business day immediately FOLLOWING (Tuesday); if Wednesday is not a business day it expires the first business day immediately PRIOR (Tuesday).

- Source: https://www.govinfo.gov/content/pkg/FR-2026-01-26/html/2026-01374.htm
- Dated: 2026-01-26
- Notes: Implication: TSLA can lose Mon/Wed weeklys in a future quarter if market cap dips below $700B; earnings-week Wednesdays may be missing. Bot must read the live chain, never assume.

### 11. [medium] Cboe 'Available Weeklys' CSV (downloaded 2026-09-03) lists TSLA under 'Available Weeklys - Equity' and shows the generic equity schedule rows: 'Standard' 09/04/26; 'Equity/ETF/ETN (MON)' 09/14/26 only (Mon Sep 7 is Labor Day -> that expiry shows as 'Equity/ETF/ETN (TUE)' 09/08/26); 'Equity/ETF/ETN (WED)' 09/09/26 and 09/16/26; 'End of Week' 09/04, 09/11, 09/25, 10/02, 10/09 (09/18 is the September

 monthly).

- Source: https://www.cboe.com/available_weeklys/get_csv_download/
- Dated: accessed 2026-09-03
- Notes: CSV does not map Mon/Wed dates per symbol; it confirms the holiday-shift behavior (Labor Day Monday -> Tuesday expiry) empirically.

### 12. [high] A standard equity option contract = 100 shares of the underlying; premium is quoted per share (multiply by 100 for contract value); American-style options may be exercised any time before expiration, European-style only at expiration; brokers must approve an account for a specific options level before trading.

- Source: https://www.finra.org/investors/investing/investment-products/options
- Dated: accessed 2026-09-03
- Notes: OIC FAQ also confirms American style for equity options: https://www.optionseducation.org/referencelibrary/faq/options-exercise

### 13. [high] OCC 'exercise by exception' (ex-by-ex): at expiration OCC automatically exercises equity options that are in-the-money by $0.01 or more per contract in customer, firm and market-maker accounts unless the clearing member submits contrary instructions; the holder may always instruct to exercise an OTM/near option or NOT exercise an ITM option.

- Source: https://www.optionseducation.org/referencelibrary/faq/options-exercise
- Dated: accessed 2026-09-02
- Notes: OCC memos apply the same $.01 threshold (e.g. https://infomemo.theocc.com/infomemos?number=58375). For accelerated/adjusted options thresholds may be removed entirely (positive instructions required).

### 14. [high] Exercise cut-off: the options exchanges/FINRA deadline for a final exercise/do-not-exercise decision on expiring options is 5:30 p.m. ET (4:30 p.m. CT) on expiration day; on a modified-close day the deadline is 1 hour 30 minutes after the announced close (so 2:30 p.m. ET on a 1:00 p.m. early close such as Nov 27 or Dec 24, 2026); member firms may impose EARLIER customer cut-offs (Contrary Exercise

 Advice process).

- Source: https://www.finra.org/rules-guidance/notices/10-36
- Dated: 2010-08-26
- Notes: Broker examples: Fidelity 'call prior to 4:15 p.m. ET' to prevent auto-exercise (https://www.fidelity.com/options-trading/options-auto-exercise-rules); Robinhood DNE requests before 5 p.m. ET, exercise requests after 4 p.m. ET queue to next trading day (https://robinhood.com/us/en/support/articles/expiration-exercise-and-assignment/).

### 15. [medium] The ITM determination for ex-by-ex uses the regular-session closing price of the underlying (last regular-hours trade reported to OCC at/before ~4:01:30 p.m. ET); OCC reports it tentatively ~4:15 p.m. and finalizes ~5:30 p.m. After-hours moves do NOT change the automatic exercise decision, but holders can still submit contrary exercise instructions until the cut-off -> source of pin risk for short

 legs.

- Source: https://www.sec.gov/files/rules/sro/nysearca/2010/34-62706-ex5.pdf
- Dated: 2010 (via search summary); accessed 2026-09-02
- Notes: Confirm current mechanics in OCC Rule 805 / OCC Rules PDF; the timing details came from a 2010 exchange filing and E*TRADE education page (https://us.etrade.com/l/h/options/expiration-process-risk, could not be fetched).

### 16. [high] Robinhood expiration policy: auto-exercises options ITM by $0.01+ only if the account has sufficient buying power/shares; may close 'at-risk' expiring positions during the final 30 minutes before the close on expiration day and 'may take action ... outside of that 30-minute window based on market conditions'; warns that 'on rare occasions, the in-the-money short ... option of a spread won't get as

signed' (counterparty DNE) leaving an unexpected long/short stock position that can exceed theoretical max loss; early assignments are processed after the close so the long leg cannot be exercised until the next trading day.

- Source: https://robinhood.com/us/en/support/articles/expiration-exercise-and-assignment/
- Dated: accessed 2026-09-03

### 17. [high] Assignment mechanics (OIC): assignments are determined on net short positions after the close each day and allocated randomly by OCC to clearing members; an American-style short option can be assigned on ANY business day, with likelihood rising when deep ITM with little time premium and near expiration; 'you really don't have any sure-fire way to predict when you will be assigned.'

- Source: https://www.optionseducation.org/referencelibrary/faq/options-assignment
- Dated: accessed 2026-09-03
- Notes: For spreads: early assignment of the short leg converts a defined-risk spread into stock + long option overnight; long leg exercise is only possible next day (T+1 delivery both sides).

### 18. [high] Settlement: options premium settles T+1 (next business day) and has done so since before the equities T+1 conversion; since May 28, 2024 the stock delivered on exercise/assignment also settles T+1.

- Source: https://www.optionseducation.org/news/understanding-t-1-conversion
- Dated: 2024-07

### 19. [high] PATTERN DAY TRADER RULE REPLACED: SEC approved SR-FINRA-2025-017 on Apr 14, 2026; FINRA Regulatory Notice 26-10 (Apr 20, 2026) sets effective date June 4, 2026 with an 18-month phase-in ending Oct 20, 2027. The amendments delete the 'pattern day trader' definition, the 4-day-trades-in-5-business-days count, the $25,000 minimum equity and 'day-trading buying power' from Rule 4210 and replace them w

ith intraday margin standards applicable to ALL margin accounts.

- Source: https://www.finra.org/rules-guidance/notices/26-10
- Dated: 2026-04-20
- Notes: SEC approval order text: https://www.govinfo.gov/content/pkg/FR-2026-04-17/html/2026-07485.htm . Firms may still be running legacy PDT logic during the phase-in (through Oct 20, 2027) and may impose stricter house rules.

### 20. [high] New FINRA 4210 intraday margin standard: 'intraday margin deficit' = largest negative intraday maintenance excess (IML) following an 'IML-reducing transaction' (any purchase/sale, option expiration, or withdrawal) during the day; firms may either monitor in real time and block deficit-creating trades OR run a single end-of-day calculation and issue a call; deficits must be satisfied 'as promptly a

s possible' and remain outstanding until met or the 15th business day; if a customer 'makes a practice' of failing to satisfy by the 5th business day the member must restrict the account for 90 calendar days from creating/increasing a short position or debit balance; de minimis exclusion = lesser of 5% of equity or $1,000; multi-leg spread legs from a single order, and exercise/assignment plus same-day liquidation, may be treated as simultaneous.

- Source: https://www.govinfo.gov/content/pkg/FR-2026-04-17/html/2026-07485.htm
- Dated: 2026-04-17
- Notes: Current rule text at https://www.finra.org/rules-guidance/rulebooks/finra-rules/4210 (paragraph (d)(2)); 'pattern day trader' no longer appears.

### 21. [high] Legacy PDT definitions (relevant if emulating a broker still in phase-in): a 'day trade' = purchasing and selling (or selling short and purchasing) the same security on the same day in a margin account; 'pattern day trader' = 4+ day trades within 5 business days (if >6% of total trades); $25,000 minimum equity; multiple legs of a spread executed via a single order or 'substantially contemporaneous

ly' could be treated as one simultaneous transaction; failure to meet a day-trading margin call -> 90-day cash-available restriction.

- Source: https://www.finra.org/rules-guidance/guidance/interps-4210
- Dated: pre-2026-06-04 versions; accessed 2026-09-02
- Notes: Historical; FINRA publishes separate interpretations 'valid from June 4, 2026' at https://www.finra.org/rules-guidance/guidance/interps-4210-202606

### 22. [medium] Broker implementation of the PDT repeal: Robinhood states 'No more day trade restrictions or day trade calls with your Robinhood margin account' as of June 4, 2026, monitors accounts in real time to prevent intraday margin deficits, and keeps a $2,000 minimum margin equity requirement. Press reports: Robinhood/Fidelity/tastytrade/Webull day-one; Schwab completed June 8, 2026; E*TRADE June 9, 2026.

- Source: https://robinhood.com/us/en/support/articles/pattern-day-trading/
- Dated: accessed 2026-09-03 (Benzinga 2026-06-04 for other brokers)
- Notes: Broker rollout dates other than Robinhood are from Benzinga: https://www.benzinga.com/trading-ideas/movers/26/06/53007723/robinhood-webull-interactive-brokers-set-to-gain-as-pdt-rule-dies-today

### 23. [high] Cash-account violations (Fidelity, applying Reg T): Good-faith violation = selling a security before paying for its purchase with settled funds (3 GFVs in 12 months -> 90-day restriction to settled-cash-only); Freeriding = paying for a purchase with proceeds from selling that same security (1 violation -> 90-day restriction); Cash liquidation violation = covering a purchase by selling other securi

ties after the purchase date (3 in 12 months -> 90-day restriction). Only cash or proceeds of fully-paid securities are 'settled funds'; stocks and options settle T+1.

- Source: https://www.fidelity.com/learning-center/trading-investing/trading/avoiding-cash-trading-violations
- Dated: accessed 2026-09-02
- Notes: SEC investor bulletin (freeriding -> broker must freeze account 90 days under Reg T 220.8(c)): https://www.investor.gov/introduction-investing/general-resources/news-alerts/alerts-bulletins/investor-bulletins/updated-9 (fetch blocked; content via search).

### 24. [high] Cboe strategy-based margin: long puts/calls with <= 9 months to expiration must be paid in full (no loan value); 'The requirement for debit (or long) spreads is to pay for the net debit in full'; for credit spreads 'cash or cash equivalents equal to the maximum risk (less the net credit received for selling the spread)' must be held (i.e., strike width x 100 minus credit); spreads may be carried i

n a CASH account only when composed of European-style cash-settled index options expiring simultaneously — so TSLA (American, physical) spreads require a margin account at most brokers.

- Source: https://www.cboe.com/us/options/strategy_based_margin/
- Dated: accessed 2026-09-02

### 25. [high] Options approval levels are broker-specific. Fidelity: Level 1 covered calls; Level 2 adds buying calls/puts, cash-covered puts, long straddles; Level 3 adds spreads, covered put writing, reverse conversions; Level 4 adds uncovered equity option writing; Level 5 adds uncovered index writing. Fidelity requires $10,000 minimum net worth for spreads and $20,000 (equity) / $50,000 (index) for naked wr

iting. Schwab uses Levels 0-3 (0 covered, 1 long options, 2 spreads, 3 uncovered).

- Source: https://www.fidelity.com/webcontent/ap002390-mlo-content/18.04/help/learn_trading_options.shtml
- Dated: accessed 2026-09-03
- Notes: Schwab level structure from https://www.brokerage-review.com/online-trading/options/charles-schwab-option-levels.aspx (secondary; Schwab help host unreachable).

### 26. [high] LULD: TSLA is a Tier 1 NMS stock (S&P 500). Price bands = 5% around the 5-minute average reference price for stocks > $3.00 (20% for $0.75-$3.00); bands are DOUBLED 3:35-4:00 p.m. ET for all Tier 1 stocks; a Limit State lasting 15 seconds triggers a 5-minute Trading Pause (extendable another 5 min) with re-opening auction on the primary listing exchange.

- Source: https://www.luldplan.com/
- Dated: accessed 2026-09-03 (Plan permanent since 2019-04-11)
- Notes: FINRA summary incl. market-wide circuit breakers (7%/13% -> 15-min halt if before 3:25 p.m.; 20% -> close for day): https://www.finra.org/investors/insights/guardrails-market-volatility

### 27. [high] Options behavior during LULD events (Cboe LULD FAQ): 'Market orders will be rejected when the underlying security is in a Limit state or a Straddle state'; when the underlying enters a Trading Pause 'all open option orders for the security will be cancelled' and 'New option orders will not be accepted until the security has resumed trading.' Options are not themselves subject to LULD bands.

- Source: https://www.cboe.com/document/tech-spec/document/technical-specifications/cboe-limit-updown-faq
- Dated: accessed 2026-09-02
- Notes: Regulatory halts: Cboe policy halts options immediately when the primary market halts the underlying and resumes on notification of resumption (RG92-040: https://cdn.cboe.com/resources/regulation/circulars/regulatory/RG92-040.pdf). Nasdaq halt codes T1 news pending, T2 news released, T5 single-stock pause, T6 extraordinary activity, T12 additional info requested, H10 SEC suspension, LUDP/LUDS volatility pause, MWC1-3/MWCQ circuit breaker: https://www.nasdaqtrader.com/Trader.aspx?id=TradeHaltCodes

### 28. [high] TSLA earnings release dates: Q4'25 on Wed Jan 28, 2026 after close (webcast 4:30 p.m. CT/5:30 p.m. ET); Q1'26 on Wed Apr 22, 2026 after close; Q2'26 on Wed Jul 22, 2026 after close. 2025 pattern: Jan 29, Apr 22, Jul 23, Oct 22 (all Wednesdays after close). Q3'26 date NOT yet announced by Tesla (third-party guesses: Oct 21 or Oct 28, 2026).

- Source: https://www.sec.gov/Archives/edgar/data/0001318605/000162828026049213/tsla-20260722.htm
- Dated: 2026-07-22 (8-K); Q1 8-K 2026-04-22; Q4 8-K 2026-01-28
- Notes: Q4'25: https://www.sec.gov/Archives/edgar/data/1318605/000162828026003837/tsla-20260128.htm ; Q1'26: https://www.sec.gov/Archives/edgar/data/0001318605/000162828026026551/tsla-20260422.htm . Tesla announces the date ~3 weeks ahead on ir.tesla.com.

### 29. [high] IV crush (OIC, July 2026): IV 'typically increases steadily' into earnings and collapses after; worked example: $105 call bought at $2.90 with stock at $100 fell to $2.10 after the stock rose to $106 because IV dropped from 80% to 30%.

- Source: https://www.optionseducation.org/news/the-crush-is-real
- Dated: 2026-07

### 30. [high] Tesla has 'never declared or paid cash dividends' (phrase present in every Tesla 10-K incl. FY2025 10-K filed 2026-01-29); common stock trades on the Nasdaq Global Select Market as TSLA. Stock splits: 5-for-1 effective Aug 31, 2020 and 3-for-1 (as stock dividend) effective Aug 25, 2022 — OCC adjusts option contracts on splits, so adjusted/non-standard series can appear after a corporate action.

- Source: https://www.sec.gov/Archives/edgar/data/1318605/000162828026003952/tsla-20251231.htm
- Dated: 2026-01-29 (10-K); splits 2020-08-31 and 2022-08-25
- Notes: Dividend phrase confirmed via EDGAR full-text search (16 matching 10-Ks, most recent accession 0001628280-26-003952). Split dates from secondary sources (https://capital.com/en-int/analysis/tesla-stock-split); no dividend means no dividend-driven early assignment on short calls.

### 31. [high] TSLA is in the Penny Interval Program with tick type 'Pennies to 3.00': minimum quoting/trading increment $0.01 for series priced below $3.00 and $0.05 for series at/above $3.00 (SPY/QQQ-type classes are 'Pennies all'). Classes not in the program quote in $0.05 below $3 and $0.10 above.

- Source: https://www.cboe.com/us/options/market_statistics/penny_tick_type/2026/02/cone_options_rpt_penny_tick_type_20260209.csv-dl?mkt=cone
- Dated: 2026-02-09 report
- Notes: Program rebalances: additions on first trading day of January (top-300 by volume, underlying < $200), removals on first trading day of April (outside top 425): https://www.cboe.com/notices/content/?id=57916 . Limit prices must be rounded to the valid tick or the order is rejected.

### 32. [high] OCC clearing fee: $0.025 per contract (flat, all trade sizes, since removal of the per-transaction fee under SR-OCC-2024-017) with a $200 minimum monthly fee per clearing member; a fee holiday applied Dec 1-31, 2025 and 'effective the first trading day of 2026, clearing fees will revert to the fee schedule in effect before December 1, 2025.'

- Source: https://www.govinfo.gov/content/pkg/FR-2025-12-03/html/2025-21775.htm
- Dated: 2025-12-03
- Notes: OCC fee page (https://www.theocc.com/company-information/schedule-of-fees) blocked to fetch; brokers pass the $0.025 through per contract both buys and sells.

### 33. [high] Options Regulatory Fee (ORF): through June 30, 2026 Cboe exchanges charged per contract side on all customer transactions cleared by a member: Cboe Options $0.0023, C2 $0.0003, BZX $0.0002, EDGX $0.0002; aggregate ORF across all US options exchanges was up to ~$0.023 per contract per side (as of June 1, 2026). From July 1, 2026 all exchanges moved to an 'on-exchange' model (assessed only on custom

er-range trades executed on that exchange): Cboe Options (C1) $0.01248, C2 $0.01417, BZX $0.00476, EDGX $0.00286 per contract side.

- Source: https://www.cboe.com/notices/content/?id=60003
- Dated: 2026-05-20 (Ref C2026052000), effective 2026-07-01
- Notes: Methodology filing: https://www.govinfo.gov/content/pkg/FR-2025-12-22/html/2025-23518.htm ; BZX rate filing Aug 13, 2026: https://www.govinfo.gov/content/pkg/FR-2026-08-31/html/2026-17665.htm . Other exchanges (Nasdaq ISE/PHLX/etc., NYSE Arca/Amex, MIAX, BOX) have their own rates; the effective ORF a retail customer pays depends on where the broker routes.

### 34. [high] FINRA Trading Activity Fee for options (sells only): $0.00279 per contract in 2025; $0.00329 per contract effective Jan 1, 2026; scheduled $0.00390 (2027), $0.00404 (2028), $0.00420 (2029); no per-trade maximum for options (equities: $0.000195/share, max $9.79 in 2026).

- Source: https://www.finra.org/rules-guidance/rule-filings/sr-finra-2024-019/fee-adjustment-schedule
- Dated: accessed 2026-09-03; 2026 rate effective 2026-01-01
- Notes: Robinhood fee page confirms '$0.00329 per contract' options TAF 'As of 1 January 2026': https://robinhood.com/gb/en/support/articles/trading-fees-on-robinhood/ . The FINRA By-Laws Section 1 page rendered the older $0.00279 figure when fetched - treat as version-display artifact.

### 35. [high] SEC Section 31 fee for FY2026: $0.00 per million on covered sales with charge dates through Apr 3, 2026 and $20.60 per million dollars on covered sales with charge dates on/after Apr 4, 2026 (charge date = trade date). Applies to SALES only, including sales of exchange-traded equity options (fee computed on the premium; OCC-issued options are expressly carved out of the registered-offering exempti

on; index options ARE exempt) and to the stock sale resulting from physical exercise/assignment (computed on the exercise price; charge date = exercise date).

- Source: https://www.sec.gov/rules-regulations/fee-rate-advisories/2026-2
- Dated: 2026-02-27 (advisory); effective 2026-04-04
- Notes: Options treatment from SEC Release 34-49928 (2004-06-28): https://www.sec.gov/rules-regulations/2004/06/collection-practices-under-section-31-exchange-act ; FINRA info notice 2026-03-17: https://www.finra.org/rules-guidance/notices/information-notice-20260317 . Example: selling 1 TSLA option at $2.50 -> notional $250 -> SEC fee $0.00515. FY2027 rate will be re-set (typically announced Feb-Apr).

### 36. [medium] Broker pass-through example (Robinhood, accessed 2026-09-03): FINRA TAF $0.00329/contract on options sells (as of Jan 1, 2026); 'combined $0.04 per options contract' for OCC clearing + exchange ORF (blended average); SEC fee $20.60 per $1M of principal on equity and options sell orders (as of Apr 4, 2026), not charged when notional <= $500.

- Source: https://robinhood.com/gb/en/support/articles/trading-fees-on-robinhood/
- Dated: accessed 2026-09-03
- Notes: Useful as a realistic all-in regulatory cost: ~$0.04-0.05/contract each way plus commission (many brokers $0.50-0.65/contract, some $0).

### 37. [low] Realistic spread/fill assumptions: no primary data source exists; structural minimum spread for TSLA options is 1 tick ($0.01 below $3 premium, $0.05 above). Third-party liquidity guides describe TSLA as among the most liquid single-stock option classes with near-the-money short-dated spreads of a few cents to ~$0.05-$0.50 depending on premium level, while far-OTM/deep-ITM and late-day 0DTE quotes

 can be 'wide and shallow'; consensus recommendation is limit orders at/near mid and never market orders.

- Source: https://my0dteoptions.com/blog/best-tickers-0dte-options-trading/
- Dated: accessed 2026-09-02
- Notes: Treat as heuristic only; the bot should measure NBBO width and depth from its own quote feed (e.g., free delayed/15-min or a free-tier API) and calibrate a slippage model empirically rather than trusting blog numbers.

### 38. [high] Market-wide circuit breakers (S&P 500 vs prior close): Level 1 -7% and Level 2 -13% -> 15-minute market-wide halt if before 3:25 p.m. ET (no halt after); Level 3 -20% -> trading closed for the remainder of the day. Options markets halt alongside.

- Source: https://www.finra.org/investors/insights/guardrails-market-volatility
- Dated: 2024-11-26

---

## Recommendations

- Session gate: derive every session from pandas_market_calendars ('NYSE' schedule) or exchange_calendars ('XNYS') at startup and cache per day; treat TSLA option RTH as [09:30:00, 16:00:00) ET on normal days and [09:30:00, 13:00:00) on early-close days (Nov 27 & Dec 24, 2026); compare using America/New_York tz-aware timestamps; reject any order whose submission time is outside the window with reason code MARKET_CLOSED. Do not hardcode holidays; add a unit test that asserts Jun 19, Jul 3, Sep 7, Nov 26 2026 are closed and Nov 27 / Dec 24 close at 13:00.
- Expiration engine: generate candidate expirations (Fri weeklys, Mon/Wed weeklys, 3rd-Friday monthlies) with holiday shifts (Fri holiday -> prior Thursday; Mon holiday -> following Tuesday; Wed holiday -> prior Tuesday; 3rd-Friday holiday -> Thursday, e.g. Jun 18, 2026), then VALIDATE against the live option chain each morning; never assume a Mon/Wed series exists (earnings-week Wednesdays are skipped; Qualifying-Security status is re-tested quarterly). Store expiration as date + 16:00 ET last-trade timestamp.
- 0DTE rules: mark a contract 0DTE when expiration date == today; disallow opening 0DTE positions after a configurable cutoff (e.g., 15:00 ET) and force-close ALL expiring positions by a hard deadline (default 15:30 ET; 12:30 ET on early-close days) with reason EXPIRY_FORCE_CLOSE; never let the paper account carry a spread into expiration. If simulation of expiry is desired, implement OCC ex-by-ex: use the 16:00 ET official close, auto-exercise if ITM >= $0.01, and model pin risk by flagging any short strike within +/- 0.5% of the close as 'assignment uncertain'.
- Contract math: P&L and notional = premium x 100 x contracts; American exercise means a short leg can be assigned any day - the risk manager should compute 'assignment exposure' (100 shares x strike per short contract) and reject short legs whose assignment would exceed the paper account's buying power, since brokers will DNE/liquidate in that case.
- Margin/BP model: long options and debit spreads consume the full net debit x 100; credit spreads consume (strike width - credit) x 100; require a simulated MARGIN account for any TSLA spread (cash accounts cannot hold American physical-delivery spreads per Cboe strategy-based margin); keep a $2,000 minimum margin equity floor (Robinhood/Reg T style).
- Day-trading rule: implement a pluggable 'DayTradePolicy' with three modes: (a) INTRADAY_MARGIN (default, post-June-4-2026 FINRA standard: track intraday maintenance excess after each fill; block any order that would create an intraday margin deficit; if a deficit occurs, require it to be cured by deposit/liquidation and apply a 90-day 'no new debit/short' restriction after a 5-business-day pattern of failures, ignoring deficits <= min(5% equity, $1,000)); (b) LEGACY_PDT (for brokers still in the phase-in through Oct 20, 2027: count round-trips of the same option contract in a margin account within a rolling 5-business-day window, flag PDT at 4+, enforce $25k minimum equity, 90-day restriction on breach; treat all legs of a single multi-leg order as ONE transaction); (c) CASH_ACCOUNT (settled-funds only, T+1 settlement of option premium, GFV counter with 3-in-12-months -> 90-day settled-cash restriction, freeriding -> immediate 90-day restriction).
- Fee model (configurable constants with effective dates): OCC clearing $0.025/contract both sides; ORF blended pass-through default $0.0125/contract both sides (range $0.003-0.023 depending on routing; Cboe C1 on-exchange rate $0.01248 from Jul 1, 2026); FINRA TAF $0.00329/contract on SELLS (bump to $0.00390 on 2027-01-01); SEC Section 31 $20.60 per $1,000,000 of premium notional on SELLS (from Apr 4, 2026; re-read the SEC advisory each spring); broker commission default $0.65/contract (set 0 for commission-free venues). Total ~ $0.04-0.05/contract/side in regulatory fees before commission - meaningful for $0.10-$0.50 options.
- Fill model: only limit orders; require a fresh NBBO (quote timestamp <= 5 s old for paper-live, or <= bar length for delayed data); fill a buy limit only if limit >= ask (or at mid + configurable slippage such as 25-50% of half-spread), sell only if limit <= bid or mid - slippage; round all prices to the valid tick ($0.01 below $3.00, $0.05 at/above $3.00 for TSLA); reject when bid == 0, ask == 0, spread > max(3 ticks, 10% of mid), or when the option's quote is crossed/locked.
- Quote-staleness and data-quality gate: refuse to trade on quotes older than N seconds, on zero-volume series with OI < threshold, or when the underlying last-trade timestamp is older than the current bar; log every rejection with reason code and the raw quote for post-mortem.
- Halt handling: poll/subscribe to TSLA halt status (Nasdaq halt feed codes T1/T2/T12/LUDP/LUDS/MWC1-3); on any halt cancel all open paper option orders and block new orders until the underlying has resumed for at least 60 s and a fresh two-sided NBBO exists; while the underlying is in an LULD Limit/Straddle state, reject market-like orders (there should be none) and widen the slippage assumption; implement 5-minute pause + possible extension.
- Earnings guard: maintain an earnings calendar (from Tesla 8-Ks / IR press releases; historically Wednesday after close in the 4th week of Jan/Apr/Jul/Oct) and block opening new positions from N days before through the first session after the release unless the strategy is explicitly an earnings strategy; annotate trades with 'IV crush window' so backtests can separate them.
- Corporate actions: no dividends for TSLA, so ignore ex-dividend early-assignment logic but keep the hook; watch for OCC adjustment memos (splits, symbol changes) and refuse to trade non-standard/adjusted series (OSI root != 'TSLA').
- Approval-level emulation: encode the strategy whitelist as an 'options level' config (Level 2-style: long calls/puts, cash-secured puts; Level 3-style: defined-risk verticals/iron condors; disallow naked short options entirely) and reject any order that would produce an uncovered short option.
- Operational checks: run a pre-open self-test each session that (1) loads the calendar and prints today's open/close, (2) lists valid expirations from the live chain, (3) verifies fee constants' effective dates, (4) confirms the data feed timestamp is current, and refuses to start if any check fails.
- Regulatory drift: put every regulatory constant (hours, fee rates, PDT mode, tick sizes, ex-by-ex threshold) in a versioned YAML with 'valid_from' dates and a monthly reminder to re-check the SEC fee advisory, FINRA fee schedule, OCC fee memos, Cboe ORF notices and FINRA 4210 phase-in status (ends Oct 20, 2027).

---

## Edge cases

See `../edge-cases.md` for handling and tests.

- Order submitted at 15:59:59.9 ET: must be accepted only if it can be matched before 16:00:00; anything timestamped >= 16:00:00 ET is rejected; on early-close days the same logic applies at 13:00:00 ET.
- Order submitted on a holiday or weekend (e.g., Fri Jul 3, 2026; Fri Jun 19, 2026; Mon Sep 7, 2026): reject with MARKET_CLOSED and do not roll it to the next session unless explicitly GTC-queued.
- Expiration that is not a Friday: Thu Apr 2, Thu Jun 18 (also the monthly/quarterly expiry), Thu Jul 2, Thu Dec 24 (which is ALSO a 13:00 early close), Thu Dec 31, 2026; Monday expiries that shift to Tuesday after a Monday holiday (e.g., Tue Sep 8, 2026 after Labor Day).
- Wednesday expiry missing in an earnings week (exchanges skip Mon/Wed listings on post-close earnings dates) - the strategy must not crash when the expected expiration is absent from the chain.
- TSLA losing Qualifying-Security status in a future quarter (market cap < $700B) -> Mon/Wed weeklies stop being listed; existing series continue to trade until they expire.
- Early close day exercise cut-off moves to 14:30 ET (1h30m after the 13:00 close) and brokers cut off even earlier; the force-close deadline must scale with the session length.
- Position held into expiration with the short leg ITM and long leg OTM (pin risk): long leg expires worthless while short is assigned -> unexpected 100-share stock position per contract with loss potentially > defined max loss; conversely counterparty DNE can leave the short un-assigned.
- Stock closes at 16:00 with the option $0.01 ITM but moves OTM after hours: OCC still auto-exercises (uses the regular-session close); a holder could file a DNE until 17:30 ET / broker cutoff. Model both branches or forbid holding through the close.
- Early assignment on a short leg overnight (American style): the position becomes stock + long option; the long leg can only be exercised the next business day; margin/buying-power must be re-computed at the open and may trigger an intraday margin deficit.
- LULD 5-minute trading pause in TSLA (Tier 1: 5% band, doubled to 10% after 15:35): all open option orders are cancelled by the exchange; new orders rejected until resumption; a pause starting at 15:57 can mean no re-open before 16:00 -> positions cannot be closed that day.
- Regulatory news halt (T1) that lasts into the close or across days; market-wide circuit breaker Level 3 (-20%) closes markets for the day - the bot must detect that the session ended early and not treat 16:00 as reachable.
- Stale or crossed quotes: bid 0 / ask 0, bid > ask, or a quote timestamp minutes old (common for far-OTM series and during halts) - reject and log rather than fill at a phantom mid.
- Limit price not on a valid tick (e.g., $3.02 for a series >= $3.00, which trades in $0.05) -> real exchanges reject; paper engine must do the same.
- Day-trade policy edge cases: (LEGACY_PDT) closing a multi-leg spread leg-by-leg counts as multiple day trades whereas a single multi-leg order counts once; an option opened and closed the same day but partially filled across the close is not a day trade; (INTRADAY_MARGIN) option expiration itself is an IML-reducing transaction that can create an intraday deficit; (CASH) selling an option bought with unsettled proceeds -> good-faith violation; premium proceeds are settled T+1, not same day.
- Fee-rate boundaries: Section 31 was $0.00 until Apr 3, 2026 and $20.60/M from Apr 4, 2026 (FY2027 rate unknown); FINRA TAF steps up every Jan 1 (2027: $0.00390); ORF changed methodology July 1, 2026 - fee engine must key off trade date.
- Section 31 on the stock sale resulting from assignment/exercise (computed on exercise price x 100 shares) - much larger than the option-premium fee; include if the simulator ever settles physical delivery.
- Corporate action: if Tesla announced another split, OCC would adjust deliverables (e.g., 300 shares per contract) and create non-standard OSI roots (TSLA1); the bot must not treat adjusted series as standard.
- Clock/timezone bugs: DST transitions (Mar 8 and Nov 1, 2026) shift UTC offsets for 09:30/16:00 ET; all comparisons must be tz-aware in America/New_York, never fixed UTC offsets.
- Data-vendor calendar mismatch: free/delayed feeds may report the previous day's close as 'last' on a holiday morning - cross-check session validity before acting on any price.

---

## Unresolved

- Tesla Q3 2026 earnings release date - not yet announced by Tesla (third-party sites disagree: Oct 21 vs Oct 28, 2026). Confirm via a Tesla 8-K / ir.tesla.com press release ('Tesla to post Q3 2026 financial results') roughly 3 weeks before; the bot should ingest the date from a config/API rather than assume.
- Whether TSLA remains a Nasdaq/Cboe 'Qualifying Security' (Mon/Wed expirations) in Q4 2026 and beyond - depends on quarterly $700B market-cap and 10M-sides volume tests. Confirm each quarter by inspecting the live option chain or exchange notices.
- Whether Cboe's expanded TSLA option sessions (GTH 7:30-9:25 ET and Curb 16:00-16:15 ET, notice C2026081001, 'effective Aug 17, 2026 TBD pending regulatory review') actually went live and are supported by the data feed. Confirm via Cboe notices/rule filings; default the bot to RTH only.
- Exact holiday-shift dates in Cboe's official 2026 options expiration calendar (PDF could not be text-extracted here). Confirm against https://cdn.cboe.com/resources/options/Cboe2026OPTIONSCalendar.pdf or by querying the live chain (expected: Apr 2, Jun 18, Jul 2, Dec 24, Dec 31 Thursday expiries; Sep 8 Tuesday expiry).
- Which broker's house rules the paper bot should emulate during the FINRA 4210 phase-in (through Oct 20, 2027): whether that broker still applies legacy PDT counting, its $ minimum margin equity, its expiration-day auto-close window and exercise cut-off. Confirm on the chosen broker's help pages (Robinhood/Fidelity confirmed above; Schwab/E*TRADE/IBKR pages were blocked to automated fetch).
- Precise current OCC ex-by-ex timing details (4:01:30 pm price capture, 5:30 pm final) - sourced from a 2010 exchange filing and education pages, not the current OCC Rule 805 text. Confirm in the OCC Rules PDF (theocc.com blocked automated fetch).
- Aggregate ORF a retail customer actually pays after the July 1, 2026 on-exchange switch across all 16+ options exchanges (Cboe's four rates confirmed; Nasdaq, NYSE, MIAX, BOX rates not collected). Confirm via each exchange's fee schedule or the broker's pass-through disclosure.
- SEC Section 31 rate for FY2027 (will replace $20.60/M; historically announced Feb-Apr and effective ~30 days later). Confirm at https://www.sec.gov/rules-regulations/fee-rate-advisories.
- Empirical TSLA option bid/ask width and mid-fill probability by moneyness/DTE/time-of-day - no primary dataset found. Confirm by recording NBBO snapshots from the chosen free data feed for several weeks and fitting the slippage model.
- Whether pandas_market_calendars' CBOE_Equity_Options calendar includes every 2026 NYSE early close (it inherits CFE's holiday class, which historically lists only Independence-Day-adjacent and Black Friday early closes). Confirm by diffing its 2026 schedule against the NYSE list; prefer 'NYSE' + a 16:00/13:00 option-close override.
- Position limits for TSLA options (Qualifying Securities must have >= 250,000-contract limits; irrelevant for a small paper account but the exact number was not captured). Confirm via OCC/Cboe position limit files if needed.
