# New rules for the strategies: research for shadow arms (18 Nov 2026)

Written Wed 18 Nov 2026, 12:02 ET (read from the clock), market hours. Read-only research. No code, setting, process or database was changed.
The live database was opened with `mode=ro` and `query_only=1`. Outbound requests carried no identifier. No profit is promised.
Kind of every credence below: my opinion (kind S), not a measurement. Sources marked "no sample" give no sample I could read.

## 1. The question

The operator, 18 Nov 2026: "Similarly, why don't you do a deep research in the internet on how we can enhance this particular thing?"
Then: "In the strategies, adding new rules or something like that."
This note covers entries, filters, contract choice and when not to trade. Exits are covered by two other reports.

## 2. Short answer

1. The published edges I found are 2 to 6 bp a day gross, on shares, indexes or futures. `long_term` needs a TSLA move of 17.6 bp (spread and fees) to 23.7 bp (with decay) to break even (LL5). Direction rules do not clear that cost.
2. Every direction family the operator named is dead in the ledger, or sits on data the bot cannot use. Ten of the 15 families in section 4 are dropped for that reason.
3. What is left is small: rules on cost and contract choice, one "when not to trade" rule, and two conditioners that need a new feature (gamma state, relative volume).
4. Best credence for any single arm: 7%. The ledger's own range for any durable rule in this scope is 2% to 6% (LL21). Nothing here nears the 70% bar.
5. The shortlist is where measurement is cheapest. It is not where profit is expected.

## 3. What the nightly loop can write today (code read, 18 Nov)

| Fact | Source in repo |
|---|---|
| A rule may condition on 11 features only: `rsi5`, `macd_hist5`, `macd_hist_slope5`, `adx5`, `momentum_regime`, `iv`, `delta`, `move_from_open_pct`, `minute_of_day`, `session_range_pos`, `vwap_gap_pct` | `src/tbot/shadow_learning/rules/vocabulary.py` FEATURES |
| A rule that reads `move_from_open_pct`, `vwap_gap_pct` or `session_range_pos` is refused as dead (`direction_filters_on_tape`); `rsi5`/`macd_*` (`macd_rsi_threshold_forms`); `adx5`/`momentum_regime` (`price_bar_regime_classifiers`) | same file, DEAD_FAMILY_MATCH |
| A rule may also set: `entry.window` (minutes after the open), `instrument` (dte, delta, `cost_cap`, `max_spread_share`), `risk` (`entries_per_day`, `cooloff_minutes`). Alive and expressible now: `iv`, `delta`, window, instrument, risk | `schema.py` FIELDS |
| A rule that changes the exit of a live base is refused (`exit_tuning_on_current_entries`). Every arm below keeps its base's own exit | vocabulary.py |
| `signal_desk:conviction` and `signal_desk:negative_gamma` are refused as bases. Reason given: "the bot does not record" the news or gamma reading | vocabulary.py REFUSED_BASES |
| But `gex_levels` IS recorded: 14,127 rows, 13 Sep to 18 Nov, 51 distinct UTC dates (total, call, put gex; zero-gamma level; call and put wall; `oi_asof`). The refusal text is out of date, or means point-in-time use | live database, read 18 Nov 11:58 ET |
| Recorded 1-minute bars carry volume `v`: 65 bar files for TSLA and QQQ together, 27 for SPY | `~/.trading-bot/bars/*.jsonl` |
| A new feature is a code task (source, grid, test) and counts as a trial. The vocabulary version rises | vocabulary.py docstring |

## 4. Candidate rules by family

Status words: DEAD = in `dead-families.json` or a ledger row, dropped. OPEN = not closed by the ledger. BLOCKED = the bot lacks the data.

| # | Family | Source, year, sample, cost, result | Bot data needed | Status | Credence |
|---|---|---|---|---|---|
| F1 | Opening-range breakout on relative volume ("stocks in play") | Zarattini, Barbon, Aziz 2024 [S1]: 7,000+ US stocks, 2016 to 2023, 5-minute ORB, top 20 "stocks in play" a day, shares. Net total over 1,600% against 198% for the S&P 500, Sharpe 2.81, alpha 36%. Costs "included"; the rates are not on the page and I did not read the PDF (abstract level). A QuantConnect copy [S2]: 1,000 stocks, year 2016 only, Sharpe 2.396, costs not stated | `v` in 1-minute bars (have); 14-session baseline | Plain ORB DEAD (T01, H08). Volume gate OPEN but thin: 9 of 63 drive fires were readable, none on a busy day, top ratio 1.03x (trend-volume frozen test, 5 Nov). About 14% of sessions qualify (ch3 PR-E: 279 of 1,997) | 2% |
| F2 | VWAP reclaim or loss | Zarattini and Aziz 2023 [S3]: QQQ, Jan 2018 to Sep 2023, +671%, Sharpe 2.1, drawdown 9.4%: authors' own newsletter figures, cost treatment not seen. A QuantConnect copy claims the edge vanishes at retail cost and decays after Sep 2023 (community claim, not checked). Zarattini, Aziz, Barbon [S4]: SPY 2007 to 2024, Sharpe 1.33 net of $0.0035 plus $0.001 a share, shares, own backtest | VWAP from bars (have) | DEAD: `vwap_gap_pct` is inside the loop's own dead predicate. W7 found VWAP is a benchmark, not a signal, in academic use | 1% |
| F3 | Gap behaviour | Lou, Polk, Skouras 2019 [S5]: overnight and intraday returns each continue by firm for years; cross-section; no gap-size test | bars | DEAD: T01 overnight drift 0 of 11; premarket study 322 trials, none tradeable | 1% |
| F4 | Last-half-hour intraday momentum | Gao, Han, Li, Zhou 2018 [S6]: SPY 1993 to 2013, R2 about 2%, 6.67% a year (about 2.6 bp a day), stronger on volatile, high-volume and macro days. Baltussen et al. 2021 [S7]: 60+ futures 1974 to 2020, Sharpe 0.87 to 1.73, no costs | bars | DEAD: T01 first-to-last half hour 0 of 11. Bot sells by 15:40, so the last 30 minutes are mostly outside the hold | 1% |
| F5 | Single-stock end-of-day reversal | Baltussen, Da, Soebhag [S8]: cross-section 1993 to 2024, 3.55 to 6.15 bp a day gross, authors say it may not survive costs. Own early-day return predicts the last half hour negatively; the market part predicts positively | SPY/QQQ beta | DEAD in effect: 3 to 6 times below the cost (LL11). Needs a long-short book | 1% |
| F6 | SPY/QQQ agreement, market-adjusted move | No source with an option-cost test. F5 implies the idiosyncratic part reverses by the close | SPY/QQQ bars (have) | M4/M6 closed it for MACD/RSI only (0 of 24, 0 of 8). Not tested for `long_term`. Record `qqq_move_from_open_pct` only, no arm | 2% |
| F7 | VIX level or term structure | No VIX feed. Cboe forbids automatic extraction (C2-37). Repo: a VIX-25 gate would have blocked 4 trades, net +$29.46, sign unknown (BUY-14) | none | BLOCKED | n/a |
| F8 | Dealer gamma (GEX), pinning | Barbon et al. 2021 [S9]: single stocks 2012 to 2019, negative (positive) gamma imbalance gives end-of-day momentum (reversal), 2.87 bp per sd, 4.36 bp a day combined, reverts next open (read in Report 5). Baltussen 2021 [S7]: index momentum only when net gamma is negative (secondary summary [S10] says no momentum when positive). Ni, Pearson, Poteshman, White [S11] (numbers from the 2006 author draft, CBOE 1990 to 2001): mean absolute daily return 310 bp, one sd of net gamma moves it 37 bp (about 12%), lowest-gamma decile about 100 bp more than the highest. Ni, Pearson, Poteshman 2005 [S12]: expiry closes cluster at strikes, at least 16.5 bp average shift, about $9bn a date; CXO reads it as not exploitable [S13] | `gex_levels` (have, 51 dates) | OPEN. LL22 test 3: 4%. Dealer sign for TSLA is unverified; the bot's GEX is a model; the paper uses real investor-type open interest. Effects are volatility and bp-sized | 3% |
| F9 | Option flow, IV skew, put-call parity | Cremers and Weinbaum 2010 [S14]: +50 bp a week, 1996 to 2005, fading. Xing, Zhang, Zhao 2010 [S15]: steepest against flattest smirk about 10.9% a year, deciles. Johnson and So 2012 [S16]: low against high option-to-stock volume 0.34% a week. All cross-section, weekly or longer, return of the shares | signed volume (no); IV by strike (have) | T05: 0 of 10 on 8 sessions, closed to 30 forward sessions. Horizon does not match a same-day hold. Record-only (PRED-12) | 2% |
| F10 | Buy premium only when IV is cheap against realised | Goyal and Saretto 2009 [S17]: cross-section of stocks, decile straddles on the HV-IV gap; short-straddle gain falls to 4.1% a month at quoted spread (2007 draft, not checked in the final). Driessen, Maenhout, Vilkov: single stocks (not TSLA) implied 43.38% against realised 41.99%, not significant (Report 5) | realised vol | DEAD: T08 (-0.7 vol points, CI -3.8 to +1.7), W3, `realised_volatility_regime` | 1% |
| F11 | Retail single-leg losses: cost and high IV | Beckmeyer, Branger, Gayda 2023 [S18]: SPX, Feb 2021 to Sep 2023, retail lost about $241k a day, over $90M of over $125M was cost; losses sat in single-leg, debit-paid, high-IV trades. Bryzgalova, Pavlova, Sikorskaya 2023 JF [S19]: retail prefers cheap weeklies with a 12.6% average quoted spread and loses on average | `delta`, `iv`, spread, dte (have) | OPEN as contract choice. Overlaps LL22 test 2 (cost surface). SPX sample, mechanism carries over | 6% |
| F12 | Spread timing | Muravyev and Pearson 2020 [S20]: 37 stocks and 2 ETFs, Apr 2003 to Oct 2006 (882 days). Timed trades: adjusted spread 1.3 cents against 8.1 quoted; "timing" means predicting a quote change from the stock's move; about 40% of trades; "likely beyond the reach of many individuals" | quote-change model | DEAD: kin of passive limit orders (N3, -$5.11 a trade). Waiting for a narrow spread is not what they measured | 2% |
| F13 | Spread by time of day | Option spreads are widest at the open and fall steeply; some studies see a rise again before the close: Chen 2018 thesis [S21] (OPRA, CBOE equity options, early 2010), AEA 2024 SPX paper [S22]. I read abstracts only: no sample numbers | `minute_of_day` | Time of day alone is DEAD (T04: carry plus friction $12.7 at 09:35, $3.1 at 12:00, midday still -$5.20). Used only as cost support for arm 3 | n/a |
| F14 | Day against night | Muravyev and Ni 2020 [S23]: delta-hedged option return -0.7% a day, -1% overnight, +0.3% intraday, 2004 to 2015, gross. CXO: spreads swamp it for most investors | none | Supports tonight's same-day sale. No new entry rule. Passed to the exit reports | n/a |
| F15 | Earnings and event drift, news against no news | Gao, Xing, Zhang 2018 [S24]: pre-earnings straddle +3.34% gross at mid, 1996 to 2013. Chan 2003 [S25]: drift after bad news, reversal after no-news moves, monthly, mostly small illiquid stocks | calendar | LL13 8%. R17 and the FOMC 13:30 to 15:30 window already exist. No same-day use | n/a |

"When not to trade", already in the bot: spread gate (`max_spread_fraction` 0.05, $3.00 friction ceiling), earnings and delivery blackout (R17), FOMC window, quote age. No sourced sample exists for a news-shock or low-volume rule.
One own-evidence item cannot be a shadow arm: a lot held while the chain refuses most minutes. On 10 to 12 Nov four held lots had a usable bid on 7% to 21% of cycles (C1 M2). On 16 to 17 Nov two stops came at -32% and -36% (loss $540; about $349 at -20%) (shadow-not-trading report). A replay needs a recorded book, so it cannot replay a book that was missing. Tonight's L2 change addresses it.

## 5. Ranked shortlist: at most 6 shadow arms

Common rules for every arm. Same sessions and same signal as its base's control (`<base>@base`). Exit and risk blocks equal the base's own. Origin `claude`. No `paper_setting`.
Retire rule: after 30 independent trips and 15 sessions, retire if the mean net difference against the control is under +$5 a trip, or its session-block 90% lower bound is not above 0.
Also retire if it cannot reach 30 trips in 90 trading days. Under 30 trips, report "insufficient", never a result.
Trials: 11 in all (arm 1 has 3, arm 2 has 2, arm 3 has 2, arm 4 has 1, arm 5 has 2, arm 6 has 1). Holm over 11 means the first test needs raw p under 0.0045.

| Rank | Arm | Strategy | Exact parameters | Needs | Credence |
|---|---|---|---|---|---|
| 1 | ST-DTE3 | `opening_drive`, `signal_desk:macd_cross` | `instrument.dte_min` 3 (live floor: desk 1, R18; drive floor not checked; `macd_rsi` already 5, so no arm). Rest equals base | nothing, expressible now | 7% |
| 2 | LT-COST | `long_term` | Three rules. (a) `lt_spread3`: `max_spread_share` 0.03 (live 0.05). (b) `lt_dte21_35`: `dte_min` 21, `dte_max` 35. (c) `lt_dte35_60`: `dte_min` 35, `dte_max` 60. Rest equals base (delta band 0.25 to 0.40 as picked live) | nothing | 6% |
| 3 | LT-LATE | `long_term` | `lt_cut1330`: `entry.window` start 0, end 240 (no entry after 13:30). `lt_cut1230`: end 180 | nothing. `stated_reason` filled | 5% |
| 4 | LT-IV50 | `long_term` | `conditions`: `iv` `<=` 0.50. One condition, no other | nothing | 3% |
| 5 | GEX-STATE | `long_term`, `opening_drive` | New feature `gex_total` (sign, from `gex_levels`, with `oi_asof`). (a) enter only when `gex_total` < 0. (b) skip a call within 0.30% below `call_wall`, a put within 0.30% above `put_wall` | one new feature, one new trial | 3% |
| 6 | RVOL5 | `opening_drive`, `long_term` | New feature `rvol5` = volume of bars 09:30 to 09:34 over the mean of the same bars in the last 14 sessions. Enter only when `rvol5` >= 1.5 | one new feature. Record it beside every signal from now | 2% |

Why each one, and what retires it early:
- **ST-DTE3.** Own ledger: 1 to 2 DTE won 0 of 9, -$27.34 a lot (-26.9% of premium); 3 to 5 DTE won 8 of 42, -$11.21 (-9.2%); Fisher p 0.33 (evidence digest, 13 Oct). Mechanism: a 2-DTE contract decays about 63% a day, a 5-DTE one about 33% (DEFAULT-BAND note, `RESEARCH-REPORT-STE100.md` line 1556). The 1-DTE tape figure (-$7.75 against -$0.56 at 6 to 8 DTE) is cited in code with no sample. Not the dead family "opening_drive on longer contracts": that one starts at 14 DTE. Shadow only, so no paper effect. Early retirement: none; it runs in a week of normal fires.
- **LT-COST.** Sources F11 [S18, S19] and LL5 (`long_term` 17.6 bp to break even on spread and fees, 23.7 bp with decay). The 16 Nov puts paid $67.5 and $45 of spread, the other 11 recorded trips $12.5 to $65. Metric: round-trip cost in bp of TSLA per unit of delta, then net a trip. Early retirement: an arm that fires on fewer than 60% of the control's days.
- **LT-LATE.** Post hoc, said plainly: I looked at the 14 `long_term` trips (`trade_postmortem`, read-only) before choosing this arm. All 3 entries at or after 12:50 lost (-$185, -$290, -$250; the 12:50 lot was sold 15:38, the 13:57 and 14:58 lots were held overnight and stopped 18 Nov at 09:31). Of the 11 earlier entries, 9 won. The 3 late entries fall on 2 sessions. This is a selected view of 14 trips: a hypothesis, not a finding. Real reasons that exist before the look: tonight's rule sells the same day by 15:40, so a 14:58 entry has 42 minutes to reach +15%; and F13 (cost). Judge it only on sessions after 18 Nov.
- **LT-IV50.** F11 [S18] (high-IV debit trades lose). Own `iv_in` on the 13 trips with a reading ranges 0.40 to 0.56 and does not separate winners from losers (n = 13). The ledger says "do not add an IV gate" (BUY-14, ch2 section 5). It is a shadow arm only to close the question with a count.
- **GEX-STATE.** Stage 1, no trades: on the 51 recorded dates, compare the mean absolute open-to-close TSLA move on negative-gamma and positive-gamma sessions. Retire before any P&L test if the negative group is not at least 12% larger (the size [S11] gives for one sd). Stage 2 only if it passes. Also test the sign convention for TSLA first: if the dealer sign cannot be checked, say so in the report.
- **RVOL5.** At about 14% of sessions qualifying, 30 qualifying sessions take about 215 sessions (about 10 months). So it runs as a recorded feature first. Retire if fewer than 15 sessions qualify by 30 Jun 2027.

## 6. Dropped, with the reason

| Dropped | Reason |
|---|---|
| ORB without a volume gate, VWAP direction, gap, last half hour (F2 to F4) | Dead family `direction_filters_on_tape` or T01 (0 of 11, 357 trials, 0 survivors). The loop refuses them without a `stated_reason`. No source offers a new data tier |
| ADX as a trend filter on the drive (W9, W11) | Dead family `price_bar_regime_classifiers`. The 5 Nov frozen test read only 22 of 63 fires on 8 days, one day gave most of the signal |
| Spread timing, passive fills (F12) | Dead family `passive_limit_orders`. Muravyev-Pearson's timers predict quote changes; a retail bot cannot |
| End-of-day reversal, market-adjusted move (F5, F6) | 3 to 6 times below cost; needs a long-short book |
| VIX gate (F7) | No lawful feed, sign unknown |
| IV against realised, HAR-RV (F10) | Dead: T08, W3. Forecast error 11 to 13 vol points against a gap of -0.7 |
| Option flow, skew, put-call parity (F9) | Weekly or longer, cross-section; T05 closed until 30 forward sessions. Record four values a day (PRED-12), test nothing |
| Pre-earnings straddle, news drift (F15) | Not a same-day idea; 4 TSLA events a year; LL13 |
| Intraday-news or "conviction" inverse | The loop cannot replay a news reading (REFUSED_BASES). The one count (13 of 44 correct) is a live-only reading below the floor for independence |
| Confluence of two signals | No source. Needs a new rule type. Both inputs are price momentum, so errors are correlated |

## 7. What not to do

1. Do not read a published Sharpe as an option result. F1, F2, F4 and F5 trade shares, indexes or futures with costs near $0.0045 a share (Report 5). `long_term` needs 17.6 to 23.7 bp to break even.
2. Do not run any arm on the 14 trips that suggested it. LT-LATE is frozen as written now and judged on later sessions only.
3. Do not lower a threshold to raise trade count (W8). A filter can only remove trips.
4. Do not tune a value inside an arm. Each arm has one frozen set of values. A second value is a second trial.
5. Do not buy data for this (flow, signed volume, VIX). Every sourced result above is weekly, cross-sectional or bp-sized.
6. Do not call an arm a finding below 30 independent trips and 15 sessions. Do not move any arm to paper: the 70% rule of 16 Oct stands and no arm is near it.
7. Do not add a feature to the loop during market hours. Arms 5 and 6 are code tasks for the evening build, each with its own test and trial count.

## 8. Not verified, and limits

- I read abstracts, summaries and one author draft, not full text, for: Zarattini et al. (F1, F2), Gao et al., Baltussen et al., Cremers-Weinbaum, Xing-Zhang-Zhao, Johnson-So, Goyal-Saretto, Chan, F13 sources. Figures are as those summaries state them.
- The Ni, Pearson, Poteshman, White numbers come from a 2006 preliminary draft. The published 2021 version may differ.
- The CXO pages are secondary. QuantConnect posts are community work.
- The loop's `REFUSED_BASES` note says gamma is not recorded. The table says it is. I did not check how many of the 51 dates are complete or point-in-time safe.
- I did not check that recorded TSLA bars hold a clean `v` on every session. Two sources disagreed on volume by a factor of three before (CLAUDE.md section 2): use one source per snapshot.
- Credences are my opinion. Costs for the arms are not measured on bought quotes.

## 9. Sources

- S1 Zarattini, Barbon, Aziz 2024, SFI 24-98: https://papers.ssrn.com/sol3/papers.cfm?abstract_id=4729284 and https://abarbon.com/papers/a-profitable-day-trading-strategy-for-the-u-s-equity-market
- S2 QuantConnect copy: https://www.quantconnect.com/research/18444/opening-range-breakout-for-stocks-in-play/
- S3 Zarattini and Aziz 2023: https://concretumgroup.com/volume-weighted-average-price-vwap-the-holy-grail-for-day-trading-systems/
- S4 Zarattini, Aziz, Barbon, SFI 24-97: https://www.sfi.ch/de/publications/n-24-97-beat-the-market-an-effective-intraday-momentum-strategy-for-s-p500-etf-spy
- S5 Lou, Polk, Skouras 2019: https://econpapers.repec.org/RePEc:eee:jfinec:v:134:y:2019:i:1:p:192-213
- S6 Gao, Han, Li, Zhou 2018: https://econpapers.repec.org/RePEc:eee:jfinec:v:129:y:2018:i:2:p:394-414
- S7 Baltussen, Da, Lammers, Martens 2021: https://econpapers.repec.org/RePEc:eee:jfinec:v:142:y:2021:i:1:p:377-403
- S8 Baltussen, Da, Soebhag: https://www3.nd.edu/~zda/EOD.pdf
- S9 Barbon, Beckmeyer, Buraschi, Moerke, SFI 22-40: https://papers.ssrn.com/abstract=3925725
- S10 Alpha Architect summary: https://alphaarchitect.com/hot-topic-does-gamma-hedging-actually-affect-stock-prices/
- S11 Ni, Pearson, Poteshman, White, RFS 2021 (2006 draft read): https://ou.edu/dam/price/Finance/CFS/paper/pdf/pearsonPoteshmanWhite.pdf
- S12 Ni, Pearson, Poteshman 2005, JFE 78(1): https://ideas.repec.org/a/eee/jfinec/v78y2005i1p49-87.html
- S13 CXO on pinning: https://www.cxoadvisory.com/equity-options/stock-price-pinning-at-options-expiration
- S14 Cremers and Weinbaum 2010: https://econpapers.repec.org/RePEc:cup:jfinqa:v:45:y:2010:i:02:p:335-367_00
- S15 Xing, Zhang, Zhao 2010: https://econpapers.repec.org/RePEc:cup:jfinqa:v:45:y:2010:i:03:p:641-662_00
- S16 Johnson and So 2012: https://econpapers.repec.org/RePEc:eee:jfinec:v:106:y:2012:i:2:p:262-286
- S17 Goyal and Saretto 2009: https://econpapers.repec.org/RePEc:eee:jfinec:v:94:y:2009:i:2:p:310-326
- S18 Beckmeyer, Branger, Gayda 2023: https://wp.lancs.ac.uk/fofi2024/files/2024/04/FoFI-2024-146-Leander-Gayda.pdf
- S19 Bryzgalova, Pavlova, Sikorskaya 2023: https://lbsresearch.london.edu/id/eprint/2827
- S20 Muravyev and Pearson 2020: https://www.cxoadvisory.com/equity-options/timing-option-trades-to-suppress-trading-frictions/ and https://ideas.repec.org/a/oup/rfinst/v33y2020i11p4973-5014..html
- S21 Chen 2018 thesis: https://harvest.usask.ca/bitstream/10388/8317/1/CHEN-THESIS-2018.pdf
- S22 AEA 2024 SPX spreads: https://topcat.aeaweb.org/conference/2024/program/paper/DFs2GZND
- S23 Muravyev and Ni 2020: https://econpapers.repec.org/RePEc:eee:jfinec:v:136:y:2020:i:1:p:219-238
- S24 Gao, Xing, Zhang 2018 (via Report 5): https://www.pbcsf.tsinghua.edu.cn/__local/B/7B/EF/9C90E5DE82928B64858EFBA685C_E7B3C45C_4183B.pdf
- S25 Chan 2003: https://econpapers.repec.org/RePEc:eee:jfinec:v:70:y:2003:i:2:p:223-260
- Repo: `docs/audit/research/LEDGER-what-has-been-tried.md` (T01, T04, T05, T08, W3, W5 to W11, LL5, LL11, LL13, LL21, LL22), `dead-families.json`, `docs/research/money-research-2026-11-16.md` (Report 5), `docs/audit/research/shadow-not-trading-2026-11-18.md`, `trend-volume-frozen-test-2026-11-05.md`, `evidence-digest-2026-10-13.md`, `docs/research/enhancement-report/ch2-buy.md`, `ch3-predict.md`.
