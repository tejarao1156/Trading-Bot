# Refutation of D-published.md (independent refuter, read-only)

Written Thu 19 Nov 2026. Web and repository read only. I edited no code, setting or process. I wrote only this file.
No personal identifier went into any request. All requests used neutral queries and the default fetch and search tools. No login, no purchase, no sign-up. Two pages refused the fetch tool (HTTP 403: investor.gov, SSRN). I did not retry them.
Method: for each source I opened the page, or saved the PDF the fetch tool returned and extracted its text locally, then checked each number against its table row and column. "S" in a source label means the digest's own source ID.
Verdict words: CONFIRMED = exists and the numbers match. PARTLY = exists, but a number or the framing is off (the correction is given). NOT FOUND, WRONG = none were needed.

## 0. Short answer

1. Every cited source exists. No title, author, journal or year is invented. All five sources you named check out (section 1).
2. The digest copies its numbers well. Of about 60 numbers I checked, almost all match their table.
3. The weak points are framing and mapping, not existence:
   - The headline "every study finds cost large" is contradicted by three of the digest's own sources.
   - The digest cites a cost row (S2 expiry rows) that is harsher than the row that matches the bot's contract size.
   - The digest omits the repository's own measurement that points the other way on passive orders (ledger N3) and on early entries (LT-LATE).
   - The digest says a published stop text "names the same mechanism" as the bot's. It does not. The bot's stop is software, not a resting exchange stop.
   - The 93% critique of S4 is stated without the authors' rebuttal in the same letter the digest read.
   - One date is wrong: S6 is not "2023 SPX data".
4. Counts: 26 sources checked. 16 CONFIRMED, 10 PARTLY, 0 NOT FOUND, 0 WRONG.

## 1. The five sources you named

| Claim in your brief | Result | Evidence |
|---|---|---|
| Hendershott, Khan, Riordan, RFS 2026 | CONFIRMED | "Option Auctions", Review of Financial Studies 39(3) (2026) 783-834. DOI 10.1093/rfs/hhaf043. Advance access 8 Jul 2025. Authors in the PDF: Hendershott (Berkeley), Khan (HEC Montreal), Riordan (LMU Munich and Queen's). |
| Bryzgalova, Pavlova, Sikorskaya, JF 2023 | CONFIRMED | "Retail Trading in Options and the Rise of the Big Three Wholesalers", Journal of Finance 78(6), 3465-3514, 2023. DOI 10.1111/jofi.13285. I read the published text. |
| SEC DERA working paper, Mar 2025, SPXW 0DTE limit orders | CONFIRMED | Fu, Li, Musto, Pearson, "Hope at a Reasonable Price: Customer Use of Limit Orders in the 0DTE Market". Cover date 16 Mar 2025 (page 2 says 14 Mar). DERA series, "does not indicate a Commission determination". Note: two of the four authors are outside the SEC (Wharton, Illinois). The digest calls it a "regulator staff paper"; that is only half true. |
| 1995 JFQA time-of-day spread study | CONFIRMED | Chan, Chung, Johnson, "The Intraday Behavior of Bid-Ask Spreads for NYSE Stocks and CBOE Options", JFQA 30(3), Sep 1995, 329-346. Abstract: options show "a very different intraday pattern". |
| 2024 randomised broker experiment | CONFIRMED | Huang, Jorion, Schwarz, "Some Anonymous Options Trades Are More Equal than Others", SSRN 4951825. Trades Mar-Jun 2024. The authors' own letter (SEC file 4-887, 16 Apr 2026) says "approximately 7,000 market and marketable limit orders ... two dozen of symbols at six different retail brokers". The letter is signed by Huang and Schwarz only. |

## 2. Source table

| ID | Source (short) | Verdict | Evidence | Correction |
|---|---|---|---|---|
| S1 | Hendershott, Khan, Riordan, Option Auctions, RFS 39(3) 2026 | CONFIRMED | Table 1: quoted half-spread 10.45 c, effective 7.02 c, price improvement 3.43 c, option price $8.66, 25.22 days, abs delta 0.35. Text: quoted 1.21% of mid, about 79 million trades, Aug-Dec 2020. Table 4: continuous EQ 0.88-0.99 on ARCA, CBOE, PHLX, MIAX, AMEX; auction EQ CBOE 0.43, MIAX 0.49, AMEX 0.50, PHLX 0.50; other auctions 0.53-0.84. Footnote 23 exists. All match. | (a) The sample is single-leg options on S&P 500 stocks only (underlying mean $142, market cap $58B). The digest says "all single-leg trades" and never says this. (b) The paper's own "0.79% of the option price" for price improvement is arithmetically the effective spread (7.02/866 = 0.81%); 3.43 c is 0.40% of $8.66. The digest copies the label in row 2.1 but uses the right 0.8% as the one-way cost. (c) Footnote 23 is about how price improvement is measured. It does not study how stale a quote gets. Row 2.11 "quote quality" stretches it. |
| S2 | Bryzgalova, Pavlova, Sikorskaya, JF 78(6) 2023 | PARTLY | Table VI panel E (SLIM, Nov 2019-Jun 2021): 2-4 weeks gross 1.78, net -0.63, t -8.51. 1-3 months gross 1.65, net -0.69, t -8.56. 5 days net -0.10 (t -0.52), 10 days 0.00 (0.02). Table I: under 1 week 12.6/6.6; 2-4 weeks 15.2/7.1; 1-3 months 14.0/6.2. All match. The text says TSLA and AMZN were losses. | (a) Panel E adds buys and sells. The digest knows this but headline row 1 says "retail single-leg trades lose". Panel B (buys only, all expiries): gross intraday -2.40 (t -1.49), 5 days -9.63 (t -0.54). Buy gross is NOT significant at any horizon, and buys gain +$72.6M (t 2.03) to expiration. "Buys lose even gross at most horizons" (row 1.1) is too strong. (b) The cost comparison uses the expiry rows (3.1-3.6% one way). Table I also has a trade-size row: $500-1,000 trades have quoted 7.4% and effective 3.1% full spread, about 1.6% one way. That row fits the bot's $1,000 cap and sits next to the bot's 1.9%. The digest's "between the all-trade average and the retail-flagged figure" leans on the harsher row. (c) Sample is the 2019-21 retail boom; the paper says losses concentrate in short-dated (weekly) long options. |
| S3 | Fu, Li, Musto, Pearson, SEC DERA, Mar 2025 | CONFIRMED | Intro: 50% fill early, 62% late; marketable replacement $0.056/$0.057; all-in $0.028 and $0.021 against $0.05. Table 5 row "C buy": 50.2% and 62.8%; net eff. spread 0.028 and 0.021. Tables 6-7 numbers match (22/36%, 84/90%, 13/52/87 and 33/65/89; 7.5 c and 10 c marketable). Sample 1 Jul 2020-28 Sep 2023. | The digest says "SPXW 0DTE only" (fair). Add: the cost is under a mechanical rule (wait one second, then cross). The section 4 text says the below-$3 mid fill rate is "around 45% to around 60%" across all cases; 50/62 is the call-buy row. The "Mid-peg ... costs about half" headline (finding 3) rests on one case: call buys under $3, two-tick book. |
| S4 | Huang, Schwarz letter to SEC, 16 Apr 2026 (file 4-887) | CONFIRMED | Table 9 copy: Vanguard 51.5, Fidelity 40.5, Schwab 33.2, TD Ameritrade 19.0, E*Trade 18.8, Robinhood 7.2; correlation -0.91; Robinhood own 9.3% and 12.5%; "almost the entire quoted spread (89%)". All match. | The letter's footnote 5 answers S5 directly. See S5. |
| S5 | CCMR staff report, Jun 2025 | PARTLY | Figure 1: market 7.04%, marketable limit 15.06%, non-marketable limit 48.77%, other 29.31%. Unweighted average of six brokers, share of orders received (its footnote 12). CCMR is the Committee on Capital Markets Regulation, a think-tank. The digest's label is right. | (a) The digest says "93% of orders are not market orders, so 2.4 describes a minority". S4's sample includes marketable limit orders: 7.0% + 15.1% = 22% of orders, not 7%. (b) S4's letter (which the digest read) says marketable orders are 62% of executed retail volume, that CCMR's figures count orders submitted, and that CCMR equal-weights brokers. The digest gives the critique and omits the reply. Both views should be shown. |
| S6 | Cao, Jacobs, Ke, Derivative Spreads, 28 Dec 2023 | PARTLY | Title, authors, date, AEA 2024 program: match. Section 4.1: highest at the open, declining "steadily through the first trading hour", stable to 16:00, bounce at 16:00, fall at 16:15. 14-180 days, weeklies excluded, 15-minute snapshots. | (a) The digest says "2023 SPX data". The sample is Jan 2004-Dec 2020; 2023 is the draft date. (b) The paper says dollar spreads are low at the open, jump at 10:00, then "gradually increase (for calls)". It says this "differs" from Chan et al. The bot's cost gate is in dollars. The digest reports only the percentage pattern. (c) The intro says percentage spreads are also high "shortly before the market close". |
| S7 | Chen, MSc thesis, Saskatchewan | CONFIRMED | First 30 minutes 19.3% (calls) and 10.6% (puts), then about 14% and 8%. "after the first 90 minutes". Near the close "maintain option spread but reduce the depth". Jan-Mar 2010. All match. | Cover says December 2017, not 2018. Sample drops every ticker starting with "A" and all ADRs, and keeps the highest-quote stocks. Depth: "the drop ... at market close is usually much less than the jump at the market open" (the digest says depth "gets thin"). |
| S8 | Chan, Chung, Johnson, JFQA 1995 | CONFIRMED | Metadata and abstract match. | "30 to 90 minutes" is from S6 and S7, not S8. The digest cites all three, so this is fair. |
| S9 | Baltussen, Da, Soebhag, End-of-Day Reversal, Sep 2026 | CONFIRMED | Abstract: cross-section, last 30 minutes, intraday losers, retail "buy-the-dip", short-seller risk management. "3.55 to 6.15 basis points per day". "very sizable in gross terms". Match. | Cross-section of all stocks since 1993. Its fit to one stock's put or call is weak. The digest says so. |
| S10 | de Silva, So, Smith, Review of Finance 2025 | CONFIRMED | Stanford GSB listing and search summary of the abstract: 5-9% and 10-14%. Journal DOI 10.1093/rof/rfaf052. | The unit ("of the money paid") is the digest's reading. I could not read the abstract page itself. |
| S11 | Cao, Han, JFE 108(1) 2013 | CONFIRMED | Abstract: monotone fall with idiosyncratic volatility; limits to arbitrage cut it "by about 40%". | None. |
| S12 | Goyal, Saretto, JFE 94(2) 2009 | PARTLY | Exists. Abstract has no cost figure and no 4.1%. | The digest already marks 4.1% as unverified. I could not confirm it. The abstract has no "short straddle" or "at the quoted spread". Treat the sentence as unsupported. |
| S13 | Bakshi, Kapadia, RFS 16(2) 2003 | CONFIRMED | Exists. S&P 500 index options; underperformance larger when volatility is higher. | Index options, not single stocks (the digest says so). |
| S14 | Muravyev, Ni, JFE 136(1) 2020 | PARTLY | Abstract: S&P 500 index close-to-open -1% a day, open-to-close +0.3%; pattern holds for "equity options". | The equity numbers (-0.4%, +0.1%) are not in the abstract. They come from the 2015 working paper through the repository digest, which says the JFE text may differ. The digest grades this "R, A". Say "working paper". |
| S15 | Kaminski and Lo 2014; Lo and Remorov 2017 | CONFIRMED | Both papers exist (JFM 18 and JFM 34, 1-15). Findings match: random walk, stop lowers return; tight stops lose to cost. | The one URL given (MIT dspace 1721.1/114876) is Kaminski and Lo only. The "0.2% a trade" figure comes from the repository digest, grade S. |
| S16 | SEC investor bulletin on stop orders | CONFIRMED | Page refused my fetch (403). Search result confirms title, stop becomes a market order, stop-limit may not fill, last-sale vs quote trigger. | I could not open the page. The "18 Aug 2026" update date is from a listing only. |
| S17 | Federal Register 90 FR, 28 Nov 2025, SR-CBOE-2025-081 | CONFIRMED | Page read. Release 34-104245. More stops triggered together near the open, executing up to Obvious Error levels. No counts. Matches rows 3.4 and 3.10. | Scope: simple orders, "class-by-class", not run for a set period before the close. The digest gives no scope for S17 (it does for S18). |
| S18 | Cboe notice, wide market protection, effective 15 Dec 2025 | CONFIRMED | SPX and SPXW only. Determinant $1.50 for NBB up to $3.00. Steps every 200 ms. | None. |
| S19 | SR-CBOE-2026-024 | PARTLY | Filing opened. It concerns stop-limit COMPLEX orders and a new Stop Complex Order Auction. Market-Maker SBBO is meant to "avoid cascading events". President approved 24 Feb 2026. | "Effective 18 May 2026" is not in the filing text I read. Do not read the cascading text as covering single-leg stops. The digest's grade S (search summary) was fair. |
| S20 | tastylive, Low Implied Volatility Long Straddles, 11 Jun 2015 | PARTLY | The URL returned only a generic show page. A search confirms the episode, IV rank under 25%, at-the-money straddles, exit at expiry or +25%, no profitable setup. | Summary only. A vendor episode, not a study. The digest grade S is right. |
| S21 | Numerix 0DTE white paper, Jan 2026 | CONFIRMED | Text: end-of-day or hourly data "could misrepresent P&Ls"; spreads, fees and slippage "can consume a large fraction of the expected profit". | About 0DTE index and single-stock strategies, not 14-90 DTE. |
| S22 | ORATS Intraday Backtester | PARTLY | Product page: "Percent stop losses and profit targets are checked on every minute bar". | "Applies no default stop" is not on the page. It is a $99 a month product page. |
| S23a | Repository digest, intelligent-exits-academic | CONFIRMED | File exists. Rows for Muravyev-Ni, Muravyev-Pearson, Lo-Remorov, Gao match what D says. | D row 2.9 sentence "the authors say the skill is likely out of reach of many individuals" is not in this file. |
| S23b | Repository digests and ledger | CONFIRMED | Files exist. FlashAlpha 2 cents at 09:35 and 15:55, Volos expiry-day widening, ledger T02-T06, T08, N3, LL5 (17.6 and 23.7 bp), M1, M3, LT-COST, LT-IV50: all as D states. | See the mapping section for what D left out of these files. |
| S25 | Anand, Muravyev, Do auctions impact quote competition, Feb 2025 | PARTLY | Abstract: "quoted spreads decline, while the impact on effective spreads is more muted". | (a) The rule change is 18 Jan 2017, by all auction exchanges together, for penny-spread series below $3 in penny-pilot classes. The digest says "Cboe-type". (b) The paper's conclusion is that auctions reduce quote competition. "Use the effective spread, not the quoted one" is the digest's advice, not the paper's. (c) Effective spreads also fell, with a significant fall in percent terms. |
| S26 | Muravyev, Pearson, RFS 33(11) 2020 | PARTLY | Exists. Abstract: timed executions have effective spreads "under 40%" of conventional; overall average about a quarter lower. (One index lists a third author, Van Nieuwerburgh. That is a metadata error; the paper has two authors.) | The 1.3 c, 8.1 c and 6.2 c figures are not in the abstract. They come from a 2015 working paper through the repository digest. The "out of reach of many individuals" sentence has no source I can find. |

Numbering note: the digest has no S24. Not an error, only a gap.

## 3. Claims stated more strongly than the evidence

1. **Section 0, finding 1: "every study measures and every study finds large."** The digest's own S3 says customer costs "are low". S26 is titled "Options Trading Costs Are Lower than You Think". S25 says effective spreads move much less than quoted. S1 gives 0.8% one way. Say: "costs are material but depend a lot on order type and routing".
2. **Finding 1, "two independent datasets [S1][S2]".** Both are OPRA-based and overlap in time (Aug-Dec 2020 sits inside Nov 2019-Jun 2021). They measure different things. They are not independent confirmations of one number.
3. **Finding 2, "three independent samples".** The thesis (S7) states it was built to confirm Chan et al. (1995). S6 cites it as its starting point. The samples differ, the questions do not. Also: S6 is 2004-2020 data (not 2023); S6's dollar spreads do not show the "wide at the open" shape.
4. **Row 1.1 "Buys lose even gross at most horizons".** True in sign, not in significance (t -0.27 to -1.49). See S2.
5. **Finding 3 and row 2.7: mid orders "cost about half".** One case (call buys under $3, two-tick book, SPXW 0DTE, a mechanical one-second rule). The paper says the same pattern holds for all two-tick cases. Wider books need two ticks of improvement for a high fill rate (row 2.8 says this correctly).
6. **Row 2.6, "quoted spreads overstate cost".** The paper concludes that auctions reduce quote competition. Retail routing for Webull is unknown (the digest says so in section 7).
7. **Row 3.7 and A9: "The published hedged evidence supports same day".** A delta-hedged long option's overnight loss (-0.4% a night, gross, working-paper number) is a volatility-pricing effect. It does not give the sign for an unhedged long lot. Row 3.7 itself says the two results "point in different directions", so A9 contradicts it.
8. **Row 3.10 and A4: "The published texts name the same mechanism".** See mapping A4.

## 4. "Applies to us" mapping checks

| # | Fair? | Check |
|---|---|---|
| A1 | PARTLY | Direction (wider percentage spread early) is supported by S6 and S7 and the 2010 thesis. Missing counter-evidence: (a) S6 says dollar spreads are low at the open and rise through the day for calls; the bot's gate is in dollars ($3.00 friction). (b) New-strategy-rules (the digest's S23b) line 78 records that for the 14 `long_term` trips, 9 of the 11 entries before 12:50 won and all 3 at or after 12:50 lost. It is post hoc, n = 14, but it points the opposite way from `LT-NOOPEN60`. (c) Ledger T04 already measured the clock as a cost lever (friction $12.7 at 09:35, $10.4 at 10:30, $3.1 at 12:00) and still found midday negative (-$5.20). The digest cites T04 but not this cost result. The digest's plan to measure first, with no arm, is sound. |
| A2 | PARTLY | "The paper venue charges the full cross (crossing=1.0)". `crossing=1.0` is the simulator and backtest parameter (src/tbot/research/backtest.py). The 21 `long_term` trips filled on a Webull paper account. Agent C (C-costs.md) measured those fills at about 89% of the structural far-side cost ($548 against $615 over 21 trips). So the paper venue is kinder than "full cross", though still less kind than the 44-67% published averages. The conclusion "keep the pessimistic model" stands. The reason given is wrong. |
| A3 | PARTLY | The ledger status (`passive_limit_orders` dead until second-level NBBO and a fill log; record-only does not reopen) is right. But the digest omits the repository's own number for the same idea: ledger N3 "passive-then-chase at the mid, 5 minutes, minus marketable: -$5.11 a trade, 25 of 33 sessions negative". That is a quote-touch proxy and has the limits the digest names. It still points the other way from S3 and should sit beside it. Also C-costs found the exit concession cost $0 (20 of 21 sells filled above their limit), so the exit side has less to save. The 6% credence is higher than the 2-3% the ledger holds for this family and is not explained. |
| A4 | NO (as worded) | The cited texts (S16, S17, S18) describe a stop order resting at the broker or the exchange, which becomes a market order or a drill-through when triggered. The bot's stop is a software rule that reads a quote and then sends a limit sell a few ticks under the printed bid (EXIT_CONCESSION in src/tbot/risk/exits.py; C-costs: "exit offer"). Clustered stop triggers, the exchange book-exhaustion path and wide market protection do not apply to it. What can apply is a stale or wide quote at the moment the bot's rule fires. S17 gives no frequencies. The record-only log the digest proposes is fine. The sentence "the published texts name the same mechanism" should be removed. |
| A5 | YES | Evidence says "avoid the last minutes" and cannot pick 15:40 over 15:30. S6's 16:00 bounce belongs to the index cash close; TSLA options stop with the stock. Measurement M1 first is right. |
| A6 | YES | "Do not build a rule" is right. Dead-family `direction_filters_on_tape` and ledger T02 exist as cited. T02 tested follow against fade on bot entries; S9 is a cross-sectional effect. The link is loose but harmless. |
| A7 | YES | R17 covers earnings. FOMC is not an "announcement" in S10's sense (single-stock earnings). Minor. |
| A8 | YES | `realised_volatility_regime` (T08, W3) and the count-only LT-IV50 arm exist as cited. The family covers realised-volatility regimes and HAR-RV. An IV-level filter is near it, not inside it. |
| A9 | PARTLY | See claim 7 above. The control arm `long_term@overnight` is the right test. |
| A10 | YES | LT-COST exists (rank 2). The new metric is cheap. Use the S2 trade-size row as one of the cost bands. |

### Dead-family check

I read `docs/audit/research/dead-families.json` (9 families, format dead-families/1).
- IDs and ledger rows the digest cites all exist: `time_of_day_alone` (T04), `passive_limit_orders` (N3), `exit_tuning_on_current_entries` (T03), `direction_filters_on_tape` (T01/T02), `realised_volatility_regime` (T08, W3). No wrong ID.
- **Open question on A1.** The code accepts a `stated_reason` for any dead family (src/tbot/shadow_learning/rules/schema.py lines 946-947), so the digest's "a rule needs a stated_reason" matches the code. But the JSON sets `dead_until_kind` to `new_data_tier` for `time_of_day_alone`, and its description names "the opening window" as a rule. `LT-NOOPEN60` (no entry before 10:30) is an opening-window rule. The digest's split into "clock as P&L rule: dead; clock as cost support: open" comes from F13 in the new-strategy-rules file, not from the JSON. The digest should say the two disagree.
- **Family the digest did not check.** `longer_dated_itm_vertical_structures` lists "longer-dated contracts" as dead, with 240 signal-free cells none positive. `long_term` is a 14-90 DTE strategy. The digest does not mention this family when it says the cost-side evidence is open.
- A4 as a "record, not a loop rule" is a fair way around `exit_tuning_on_current_entries`.

## 5. What I could not verify

- S16 page (403), SSRN page of S4 (403). I used search summaries and the authors' letter.
- S19 effective date 18 May 2026. S12 4.1% figure. S10 unit of the 5-9%. S22 "no default stop". S20 episode text.
- S26 and S14 equity numbers: only the abstracts are public to me. The repository digest read the working papers.
- The digest's negative claim "no study tests stops or targets on long single-leg options". I found no counter-example. I saw adjacent work on the disposition effect in retail options (account-level working papers) that the digest does not cite. It is not an exit-rule test. The negative claim stands, with that caveat.

## 6. Counts

| Result | Number | IDs |
|---|---|---|
| Sources checked | 26 | S1-S23b, S25, S26 (no S24) |
| CONFIRMED | 16 | S1, S3, S4, S7, S8, S9, S10, S11, S13, S15, S16, S17, S18, S21, S23a, S23b |
| PARTLY | 10 | S2, S5, S6, S12, S14, S19, S20, S22, S25, S26 |
| NOT FOUND | 0 | |
| WRONG | 0 | |
| Mappings checked (A1-A10) | 10 | 5 fair (A5, A6, A7, A8, A10), 4 partly (A1, A2, A3, A9), 1 no as worded (A4) |
| Wrong numbers found | 2 | S6 "2023 SPX data" (it is 2004-2020); "93% not market orders" read against a sample that includes marketable limits |

## 7. The three most important corrections

1. **Cost headline and the cost comparison.** "Every study finds cost large" is false by the digest's own sources (S3, S25, S26). The comparison table uses S2's expiry rows (3.1-3.6% one way). S2's trade-size row for $500-$1,000 (about 1.6% one way) matches the bot's contract size and its 1.9%. S2 buys are not significantly negative gross.
2. **Evidence left out that points the other way.** For passive orders: ledger N3 (-$5.11 a trade, 25 of 33 sessions negative). For early entries: LT-LATE (9 of 11 earlier entries won) and S6's dollar spreads (low at the open). The digest's credences for A1 and A3 lean on one side.
3. **A4 mapping.** The exchange and regulator stop texts describe resting stop orders. The bot's stop is a software trigger that sends a limit a few ticks under the printed bid. "The same mechanism" is unsupported. Related: the S5 "93%" critique omits the authors' reply in S4 (62% of executed volume was marketable, and S4's own sample includes marketable limit orders).
