# X1: Market crash, tail risk and regime detection for a small single-underlying options bot

Date of work: Sun 15 Nov 2026 (markets closed). Agent prefix: X1. Report only. No file in the repo was changed. No repo script, test or bot was run.

Tags: [V] verified (file:line, query, or URL fetched 2026-11-15). [NV] not verified. Evidence tiers: T1 measured in our own data (n and dates given). T2 primary source or paper. T3 secondary source. T4 reasoning only.

Short names used for paths. REPO = `/Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git`. DATA = `~/.trading-bot`. LEDGER-DB = `DATA/tbot.sqlite3` (262 MB, read with `sqlite3 -readonly`). Note: `DATA/ledger.sqlite3` and `REPO/tbot.sqlite3` are both 0 bytes [V, ls -la]. The live ledger is `DATA/tbot.sqlite3`.

---

## 1 Scope and method

What I read (whole files unless stated):

| Item | Size | Note |
|---|---|---|
| REPO/CLAUDE.md | 1,218 lines | whole |
| docs/PRD-shock-detector.md, docs/PLAN-shock-trading.md | 193 + 234 lines | whole |
| docs/audit/research/LEDGER-what-has-been-tried.md | 231 lines | whole |
| docs/TEJAS-REVIEW.md | 198 lines | whole (it is about LLM work; no crash content) |
| docs/audit/research/shock-falsification-test-2026-10-28.md | 339 lines | whole |
| docs/audit/research/data-capture-enhancement-audit-2026-11-11.md, external-best-practices-data-capture-2026-11-11.md | 190 + 66 lines | whole |
| docs/audit/research/overnight-and-reversal.md | 498 lines | NOT whole. I read rows E5, E7, E43, E55 and grep hits only |
| docs/research/research.md | 642 lines | NOT whole. FinRL section and grep hits only |
| src/tbot/compute/shock.py, compute/regime.py | 329 + 339 lines | whole |
| src/tbot/risk/rules.py R9, R10; engine.py kill switch; risk/drawdown.py header; risk/exits.py header, lines 1971-2000, 2790-2940; paper_trading/risk/long_term_exits.py 60-210; compute/volatility.py 1-160, 255-365; learning/shadow.py 278-330; app.py 3735-3884 | partial | read at the cited lines |
| `DATA/event_study.json` | 61 KB, as_of 2026-10-03 | read-only. Tape 2018-09-04 to 2026-09-16, 1,730,011 bars. Cells with n below 30 are printed as INSUFFICIENT with no numbers |

Own measurements (read-only, python -I, pandas, no file written): the 1-minute Nasdaq-print tape in `DATA/databento_cache` (2 CSV files, 1,730,015 rows, 2,014 regular sessions with at least 300 minutes, 2018-09-04 to 2026-09-16, Nasdaq prints only, share prices not split-adjusted). Live ledger tables. `DATA/parquet/option_book` (44 date partitions, 2026-09-16 to 2026-11-13). `DATA/bars/*.jsonl`. Cboe index CSVs streamed to python by process substitution (no file saved).

External sources: LULD plan site, NYSE trading-info page, Webull help FAQ, OIC halts article, Lee-Mykland PDF (author copy), seven paper abstracts on RePEc/EconPapers, Cboe CSVs. robots.txt was checked first for each host. See section 6. A fetch header `Mozilla/5.0 (compatible; research-check)` was used. No name, email or account id was sent.

Two process notes. First, one `curl -o` call wrote a 204 KB temporary file `/tmp/.x` by mistake. I deleted it at once. Second, the sec.gov host refused robots.txt to a neutral agent in an earlier ledger note, so I did not use it.

---

## 2 Findings

### 2.1 What the bot has today for shocks, regimes and tails

| # | Finding | Tag | Source |
|---|---|---|---|
| F1 | The shock detector is a fixed rule. It fires when the spot trail moves 2% or more over 10 minutes. It needs 3 or more trail points and a trail newer than 120 s. It returns a direction and a size. | [V] | shock.py:60-150 |
| F2 | The shock reading has no consumer in the money path. `app.py` appends it to `signal_readings` (graded after 5 minutes) and puts a chip on the dashboard. `engine.py` has no "shock" string. `exits.py` mentions it only in a comment. A shock never stops a buy, cuts a size or changes an exit. | [V] | app.py:3756-3769; grep of src/tbot |
| F3 | Live record of the detector: 23 rows, all `shock_down`, on 2 trading days (9 rows on 2026-09-25, 14 rows on 2026-11-05). Zero `shock_up` rows. 15 of 23 rows were "correct" at 5 minutes (2 of 9, then 13 of 14). The rows are consecutive minutes of one move. Independent n is 2 against a floor of 30. | [V] | LEDGER-DB `signal_reading` |
| F4 | The word "regime" in the code means the 5-minute chart state (momentum rising/falling, RSI oversold/overbought). It is not a volatility or stress state. Its own docstring says it has no measured standalone edge. | [V] | regime.py:1-14, 131-136 |
| F5 | The only market-structure regime in the Strategy Lab is dealer gamma (book G_neggamma). The ledger closed gamma and term-structure signals as direction predictors on 8 sessions (T05). No Lab book uses VIX, term structure, or a stress state. | [V] | lab_signals.py:390; lab.py:1108-1121; LEDGER T05 |
| F6 | No VIX anywhere in `src/`. No SPY or QQQ input to any decision. SPY and QQQ 1-minute bars are recorded for a watch page (24 sessions each, TSLA 35 sessions). The 11 Nov data-capture audit and the 11 Nov status plan (item 6) list VIX and its term ratio as a plan. Nothing is built. | [V] | grep -i vix src: no hits; ls DATA/bars; data-capture audit lines 147-156; SESSION-STATUS-2026-11-11.md:232 |
| F7 | Account-level brakes. Daily kill switch: realised loss only, paper 50% of float equity (prod pinned 30%). Cumulative drawdown halt: paper 80% of the float (prod 30%). Losing-streak halt: two days of 10% each. Max 5 concurrent positions. Total exposure 0.95. A comment above `drawdown_halt_fraction` still says "half the float" while the value is 0.80. The kill-switch denominator contradiction (recorded 23 Sep) is unsettled in the text. The losing-streak halt armed once, on 2026-10-07 (2026-10-05 -$148.60 and 2026-10-07 -$104.24), and is now clear. Kill-switch and drawdown history not checked [NV]. | [V] | config.py:151-172, 1176-1214, 2508-2509; engine.py:6812-6852; DATA/losing_streak_halt.json |
| F8 | Intraday strategies flatten by 15:30 to 15:40. `long_term` holds up to 45 days with a 15% target and a 20% stop. Its only event flatten is 3 days before a known Tesla earnings or deliveries date. No macro-event or stress flatten exists for it. | [V] | long_term_exits.py:159-170; config cache `long_term_*` |
| F9 | A stop sells only off a fresh printed bid that is above zero. With no such bid the rule returns HOLD. In a halt, a zero bid or a stale book, a stop cannot fire. This is by design, but it is a hole in a crash. | [V] | long_term_exits.py:193-195; exits.py:1988-1999 |
| F10 | Venue-resident protective stops are not armed (`protective_orders_enabled` False). The 13 Oct brief says nobody knows if the sandbox ever fires a resting stop. All stops are bot-side and need the process and the host awake. `host_gap` holds 29 rows (states late, act, asleep), so the host does stall. | [V] | config.py:882; protect-readiness-2026-10-13.md section 0, finding 2; LEDGER-DB `host_gap`, 29 rows |
| F11 | The data layer has no halt or trading-status field (grep for status, halt, suspend in `src/tbot/data` and `src/tbot/broker` finds nothing about a stock halt). R9 refuses a stale book. The exit ladder holds on a stale bid. | [V] | grep |
| F12 | The buyer factor compares implied vol with 21-day close-to-close realised vol and scales a score between 0.70 and 1.10. A one-day crash enters this window slowly. A shadow IV-inverse sizing overlay exists (reference IV 0.50, cap 5x). `long_term_sizing_overlay` holds 249 rows. `shadow_sizing_overlay` holds 0 rows. | [V] | volatility.py:111-130, 283-300; shadow.py:282-329; LEDGER-DB |

### 2.2 TSLA tail statistics (own measurement)

F13 and F14 are own computations on the Nasdaq-print tape. F15 to F18 use recorded Webull bars and the recorded option book. Daily rows use the last regular-session print as the close. Two unadjusted split nights (2020-08-31, 2022-08-25) are removed. Open gap = first 09:30 print against prior close. Nasdaq prints are not the official open or close. The ledger's overnight note used a different tape and gets slightly different numbers. I give both.

| # | Finding | Tag | Tier |
|---|---|---|---|
| F13 | Daily close-to-close, n = 2,011 sessions, 2018-09-05 to 2026-09-16. Absolute move of 5% or more: 311 days (15.5%). 7% or more: 146 (7.3%). 10% or more: 55 (2.7%). Open gap of 5% or more: 101 nights (5.0%). 10% or more: 18. Daily sd 3.97%. Worst days: -21.05% (2020-09-08), -18.66% (2020-03-16), -17.28% (2020-02-05), -15.87% (2020-03-18), -15.46% (2025-03-10), -14.62% (2026-07-23). Worst gap: -14.89% (2020-09-08). Overnight share of close-to-close variance: 38.6%. The overnight note says 38.1% (n = 1,982; 26.0% in the last 250 sessions). | [V] | T1 |
| F14 | Earnings reactions, n = 32 events, 2018-10-24 to 2026-07-22 (all after the close). Median absolute open gap 6.6%. Median absolute close-to-close 7.6%. Mean 7.7%. Share of reactions with absolute move of 10% or more: 31%. Since 2023-04 (n = 14) mean absolute close-to-close 9.15%. The ledger says 9.28% for the same 14 events. The overnight note says median absolute gap 597 bp on 31 matched nights and 642 bp on all 32. Mine is 660 bp. The gaps between these figures come from different tapes or definitions [NV]. The size is stable near 6 to 7% and the sign is a coin flip (47% up in the note). `event_study.json` marks earnings INSUFFICIENT (n = 25 day-level, 15 minute-level, floor 30). | [V] | T1 |
| F15 | Q3 2026 earnings (after the close Wed 21 Oct). Reaction on Thu 22 Oct: gap -3.22%, close-to-close -3.08% (Webull 10-minute aggregate bars, last bar 15:50). That is less than half the usual size. The ledger priced the front straddle near $26 on 16 Oct, about 7% of spot [from the N2 row, not re-measured]. A straddle holder lost. n = 1. | [V] bars; [NV] straddle price | T1 |
| F16 | IV crush on that event, recorded book, strikes within 2% of spot, median IV. Expiry containing the print (23 Oct): 77.9% on 19 Oct 15:30-15:59, then 53.5% on 22 Oct 13:02-13:30. Next expiry (30 Oct): 56.3% then 42.6%. 6 Nov: 50.1% then 41.5%. 20 Nov: 45.0% then 39.8%. The pre-event snapshot is 2 days before the print and the post-event snapshot starts 4 hours after the open. Time passed too. n = 1 event. | [V] | T1 |
| F17 | **The only scheduled TSLA event in the recorded option era was not captured.** `option_book` has no partition for 20 Oct or 21 Oct. 22 Oct starts at 13:02 ET, so the open and the first 3.5 hours of the reaction are missing. Underlying bar records for 20 and 21 Oct exist (390 final stamps and 10-minute aggregates each), so the stock path is complete but the option path is not. The cause is not recorded in the files I read [NV]. The N2 plan named exactly these two windows as irreplaceable. | [V] | T1 |
| F18 | R10 would have caught the event. On 19 Oct the 23 Oct expiry sat 27.8 vol points above the median of the next three expiries (77.9% against 50.1%). The threshold is 15 points. | [V] arithmetic on F16 | T1 |

### 2.3 Can a stress state be detected, and with what lead time?

Test design (own): target = at least one non-earnings day with absolute close-to-close of 7% or more in the next 5 sessions. Base rate about 25% of days. Signals use data known at the close of day t. Earnings reaction days are removed from signals and targets because the calendar knows them in advance. Thresholds were set by me with about 12 trials in total and no multiplicity correction. Five-day windows overlap, so effective n is the episode count, not the day count. The VIX family comes from Cboe daily CSVs (close values).

| Signal at close of day t | Days flagged | Precision (base about 25%) | Lift | Recall |
|---|---|---|---|---|
| TSLA 10-day realised vol above its 80th percentile of the past 250 days | 366 (18.6%) | 45.6% | 1.82 | 35.2% |
| TSLA 5-day vol at least 2.0x its 60-day vol | 33 (1.7%) | 42.4% | 1.69 | 2.9% |
| A non-earnings 7% day in the last 3 sessions | 328 (16.7%) | 44.8% | 1.79 | 30.9% |
| VIX close at 25 or more | 350 (18.2%) | 48.6% | 1.96 | 35.8% |
| VIX close at 30 or more | 148 (7.7%) | 56.8% | 2.29 | 17.7% |
| VIX / VIX3M at 1.00 or more (backwardation) | 159 (8.0%) | 50.9% | 2.04 | 16.4% |
| VIX / VIX3M at 1.10 or more | 41 (2.1%) | 68.3% | 2.74 | 5.7% |
| VIX9D / VIX at 1.00 or more | 486 (24.6%) | 31.5% | 1.26 | 31.0% |
| VIX at 25 or more and VIX / VIX3M at 1.00 or more | 109 (5.5%) | 58.7% | 2.35 | 13.0% |

| # | Finding | Tag | Tier |
|---|---|---|---|
| F19 | Stress clusters. After a non-earnings 7% day, the next day is a 7% day 13.1% of the time (n = 130) against 6.6% on any day. | [V] | T1 |
| F20 | Every signal above has lift near 1.8 to 2.0 and false-alarm share near 50%. The lift holds in both halves (VIX at 25 or more: 55.5% against base 31.7% up to 2022-06, then 30.2% against 18.9%). Recall is 30 to 36% at best. These flag "more big days than usual". They do not give a direction and they miss most large days. | [V] | T1 |
| F21 | TSLA's own large drops are often not market stress. Among the 15 worst non-earnings days, the prior VIX close was 25 or more on only 7. It was 12.4 before 2018-09-28 (-13.9%), 17.6 before 2025-06-05 (-14.3%), 16.1 before 2020-02-05 (-17.3%). Cause of each day not checked [NV]. | [V] | T1 |
| F22 | Independent stress episodes are few. VIX at 25 or more: 363 days but 22 episodes (runs separated by more than 10 sessions) in 8 years. VIX at 30 or more: 153 days, 15 episodes. Both are below the 30 floor. | [V] | T1 |
| F23 | A fixed 2%-in-10-minutes threshold means different things in different years. Share of sessions with such a move: 10.0% (2019), 44.3% (2020), 19.0% (2021), 41.0% (2022), 17.2% (2023), 27.0% (2024), 21.6% (2025), 8.5% (2026 to 16 Sep). Overall 24.3% (n = 2,014). The median 1-minute absolute return moved from 5.2 bp (2019) to 8.4 bp (2020). PRD edge case 5 says the same about regime swings (0.8% against 25.3%, at a different threshold). | [V] | T1 |
| F24 | **No lead on the one live stress day.** TSLA fell 10.77% close-to-close on Thu 5 Nov 2026 (range 10.7%; Webull 10-minute bars). The day before it fell 3.34% with a -4.69% gap. VIX closed 16.61 on 4 Nov. VIX9D / VIX was 0.92 and VIX / VIX3M 0.88, deep contango. VIX closed 28.18 on 5 Nov (VIX9D 32.66, ratio 1.16, VIX / VIX3M 1.10). The VIX9D / VIX ratio was 1.05 to 1.06 on 2 and 3 Nov, a weak early hint. A ratio of 1.00 or more is right only 31.5% of the time and 24.6% of days are inverted (see the table above). | [V] | T1, n = 1 |
| F25 | On 5 Nov the shock detector fired first at 09:35:03 ET (spot 365.65, 2.1% down in 10 minutes). The day closed at 343.69. So 6.0% of further fall followed the first reading. The low was 338.15. n = 1. | [V] | T1 |
| F26 | Option market on 5 Nov, recorded book, delta 0.25-0.45, 7-32 DTE, 09:45-15:30 ET: ATM IV 62.1% (44.9% on 4 Nov, 47.9% on 3 Nov, 54.1% on 6 Nov, 47.1% on 9 Nov). Median absolute spread $0.25 (normal days $0.15 to $0.20). Median bid size 11 on 5 Nov and 24 on 6 Nov, against 30 to 110 on other days with 8,000+ rows. Relative spread barely moved (2.65%) because prices rose with IV. 10-13 Nov show 5-8% relative spread on 1,500-3,750 rows: this looks like a recorder-coverage change, cause [NV]. | [V] | T1, n = 1 |
| F27 | The live bot made money on that crash week: 12 closed `long_term` trades, 4-12 Nov, net +$1,608.37 (complete +$1,024.04, partial +$259.46, unavailable +$324.87). Two puts bought at 09:32 and 09:39 ET on 5 Nov closed in 3 to 5 minutes at +$124.86 and +$199.86. All 12 trades sit in 7 sessions, so independent n is far below 30. Equity is $3,149.80 on 15 Nov. | [V] | T1 |
| F28 | **A gate is not free, and its sign is unknown.** Take the rule "no new buy when the prior VIX close is 25 or more". In the 12 trades it blocks 4. Two are wins opened 6 Nov after the 28.18 close: +$164.86 and +$224.86 (+$389.72). Two are the 9 Nov stops opened after the 25.64 close: -$195.13 and -$165.13 (-$360.26). Net of the four, the gate lowers the 12-trade total by $29.46. That is a coin flip on 4 trades in 2 days, not a result. | [V] arithmetic from F27, F29 and the VIX rows | T1, n = 4 trades, 2 days |
| F29 | Two real stops came from IV drift, not from the stock. On 10 Nov the 395C and 400C (27 Nov) were stopped at -$195.13 and -$165.13. Spot moved 376.29 to 375.82 (-0.1%). IV fell 47.5% to 43.6% and 47.1% to 43.3%. The postmortem books the vega part at -$116.6 and -$108.3. Both stops are the same event. | [V] | T1, n = 2 |

### 2.4 What primary sources say (fetched 2026-11-15)

| # | Finding | Tag | Tier |
|---|---|---|---|
| F30 | LULD plan. Tier 1 = all S&P 500 and Russell 1000 stocks and select ETPs. Tier 1 price band = reference price plus or minus 5% (price above $3.00). The reference is the mean price of the prior 5 minutes. Bands apply 09:30-16:00 and are doubled in the last 25 minutes. Limit state: if not cleared in 15 seconds, the primary exchange declares a 5-minute Trading Pause, extendable by 5 more minutes. If a pause is on in the last 10 minutes, the exchange does not reopen and tries the closing process. Source text from luldplan.com. TSLA is in the S&P 500 since the 21 Dec 2020 add [T3: S&P DJI announcement found by web search, page not opened]. So TSLA is Tier 1 [V by inference]. | [V] plan text; [NV] TSLA tier read from a list | T2 |
| F31 | Market-wide circuit breakers use the S&P 500 against its prior close: 7% (Level 1), 13% (Level 2), 20% (Level 3). The NYSE page says NYSE equities and options exchanges have procedures for coordinated cross-market halts (Rule 7.12). The 15-minute halt length and the 3:25 p.m. cut-off came from a search summary of SEC filings. I did not open the rule text. | [V] thresholds; [NV] 15 min and 15:25 | T2 |
| F32 | When a stock is halted, its options are halted too. A holder cannot close and cannot open (Webull FAQ 662). OIC: long halts remove the underlying price, OCC typically stops automatic exercise, and "unexercised options will expire with no value" if the holder misses the cut-off. The OIC page says nothing about closing orders in a halt. | [V] | T2 (venue FAQ, industry body) |
| F33 | Lee and Mykland (RFS 2008, author PDF text read): statistic L(i) = return from t(i-1) to t(i) divided by a local volatility from bipower variation of the previous K-2 returns. Suggested K: 16 for daily, 78 for hourly, 110 for 30-minute, 156 for 15-minute, 270 for 5-minute data. Their NYSE sample (Sep-Nov 2005) links single-stock jumps to scheduled earnings and company news. The test finds a jump when it happens. It has no lead time. | [V] | T2 |
| F34 | Cederburg, O'Doherty, Wang, Yan (JFE 2020, 103 equity strategies): volatility-managed portfolios do not systematically beat unmanaged ones in real time. In-sample alphas exist but are not implementable. Out-of-sample versions usually earn lower Sharpe ratios. Cause: structural instability. | [V] abstract | T2 |
| F35 | Nystrup, Madsen, Lindstrom (Quant. Finance 2018): hidden-Markov-model forecasts with model predictive control beat a static rule and buy-and-hold (higher return, lower risk) on major stock indices, after costs and with a one-day implementation delay. Daily data, multi-index, cash as the alternative. A trading penalty improved robustness. A 2024 arXiv paper (Shu, Yu, Mulvey) is cited in a search summary for the accuracy-versus-latency trade-off of HMMs. Not opened. | [V] abstract; [NV] 2024 paper | T2 / T3 |
| F36 | Gao, Xing, Zhang (JFQA 2018): single-stock straddles lose on average, but ATM straddles held from 3 days before an earnings announcement to the announcement date earned 3.34%. They read this as investors under-pricing earnings uncertainty. Stronger for small, high-volatility, high-cost names. The exact "announcement date" convention for after-close prints is [NV]. This does not match the repo's R17 claim of -11% (the ledger already found R17's figure is not a TSLA measurement, T08). | [V] abstract | T2 |
| F37 | Goyal and Saretto (JFE 2009): sorting stocks on historical realised vol minus ATM implied vol gives a significant monthly long-short option return. Coval and Shumway (JF 2001): zero-beta ATM straddles on the S&P lose about 3% a week; put returns sit below the risk-free rate. Broadie, Chernov, Johannes (RFS 2009): put-writing profits are statistically weak against Black-Scholes and Heston; straddle returns are explained by jump premia and estimation risk. | [V] abstracts | T2 |
| F38 | Kaminski and Lo (J. Fin. Markets 2014): stop-loss rules on index futures can raise expected return and cut volatility at longer sampling intervals. A search summary says that under a random walk a simple stop always lowers expected return and that momentum or regime switching can make it help. Israelov and Nielsen (JPM 2015, AQR): put protection is cheap or dear depending on the variance risk premium, not on the IV level (search summary: puts cut return about 2.5 points a year and the Sharpe ratio from 0.37 to 0.21, Mar 2006 to Jun 2014). Kritzman and Li (FAJ 2010): turbulence (a Mahalanobis distance) is persistent and returns to risk are lower in turbulent periods (search summary). | [V] Kaminski-Lo abstract; [NV] other details | T2 / T3 |
| F39 | Cboe publishes free daily CSVs with HTTP 200: VIX (from 1990-01-02), VIX9D (from 2011-01-04), VIX3M (from 2009-09-18), VIX1D (from 2022-05-13), VVIX (from 2006-03-06). SKEW and VIX6M also answered HTTP 200 (first dates not read). Last row 2026-11-13. `cdn.cboe.com` and `cdn-api.cboe.com` return 403 AccessDenied for `/robots.txt`, which means no robots file (RFC 9309: the crawler may fetch). Cboe terms of use were not read. A repo note says Cboe VIX data is copyrighted, so store derived values only. VIX = the 1-month expected vol of the S&P 500 from SPX options (cboe.com VIX page). It is not a TSLA measure. | [V] fetch; [NV] terms | T2 |

### 2.5 Protective actions for a long-premium bot: cost and evidence

| Action | What it costs | Evidence for it | Evidence against | Status in this bot |
|---|---|---|---|---|
| Stop new buys in a stress state | Misses rebound and crash trades, and also skips some stops. F28: in 7 sessions the rule blocks two wins (+$389.72) and two stops (-$360.26) | Stress clusters, lift 1.8 to 2.0 (F19, F20) | The lift is for big days, not for losses. No loss measurement exists. Live sample is a wash (F28) | Not built. Only per-trade refusals exist (R3, R7, R9, R10, R17) |
| Cut size (vol-managed) | Smaller wins as well as smaller losses | Moreira-Muir in-sample (cited by Cederburg) | Cederburg: out-of-sample no better (F34) | Shadow IV-inverse overlay only, 249 rows (F12) |
| Flatten before the close | Gives up carry and overnight drift | Overnight is 38.6% of variance (F13). Tesla release nights gap 3.8 to 4.5x an ordinary night (E5) | None | Done for 3 intraday strategies. `long_term` flattens only for Tesla events |
| Flatten for macro events | Loses days of `long_term` carry | CPI and jobs nights are only 1.26x ordinary (t 3.18, below the 3.3 bar, E5). FOMC open gap median 60 bp against 92 bp controls (event_study.json, n = 54) | Intraday 30-minute range after FOMC is 1.94x, CPI 2.35x, jobs 2.35x (n = 53, 73, 67) | Intraday windows are in R10/event windows. Overnight macro flatten: not justified by the data |
| Hedge with puts or spreads | Premium. Index puts return below the risk-free rate (Coval-Shumway). Verticals were 3.7x to 5.0x worse per bp in T04 | Convex payoff in a crash | The bot already owns convexity: a long call or put cannot lose more than its premium | Not built. Spreads need margin Level 3 and $2,000 (ledger U1). Equity is now $3,150, so that block may have lifted [NV]. R1 refuses spreads under $2,000. R5 wants width 15-30 |
| Widen or tighten stops | Tight stops sell noise. Wide stops hold losers | Kaminski-Lo: depends on momentum | T03: all 13 exit variants negative. F29: a premium stop fires on IV drift with no stock move | 20% stop on `long_term`, 25% on the rest. Venue stops not armed |
| Switch strategy by regime | Lag. Few episodes | Nystrup: HMM helps on multi-index daily data | M5: regime-conditioned long calls, 0 of 10 cells survive. 22 VIX episodes | Not built. Do not build |
| Protect against halts | A halt blocks entries and exits | LULD pause 5-10 min; MWCB; Webull FAQ 662 (F30-F32) | None | Flatten at 15:30-15:40 leaves 20 to 30 minutes. No halt awareness (F11) |

### 2.6 What happens to long calls and long puts (modelled, not recorded)

Black-Scholes, rate 4%, no dividend, spot $380, IV 45%. A 0.35-delta call (28 DTE, strike 403) costs $10.45. A -0.35-delta put (strike 366) costs $11.92. One calendar day of decay is included. "IV shift" = IV +8 points on a down gap and -5 points on an up gap. These are model numbers (tier T4 for the assumptions). Recorded IV moves of this size appear in F16, F26 and F29.

| Overnight gap | Call, IV same | Call, IV shift | Put, IV same | Put, IV shift |
|---|---|---|---|---|
| -15% | -94% | -86% | +281% | +298% |
| -10% | -81% | -66% | +161% | +183% |
| -5% | -53% | -30% | +66% | +92% |
| +5% | +74% | +53% | -47% | -60% |
| +10% | +179% | +159% | -73% | -82% |

The same call at 14 DTE (strike 395, $7.60) loses 68% at -5% and 92% at -10% with IV unchanged. So a 20% stop is not a loss bound in a gap. The bound is the premium. Worst observed real overnight outcome: -90% of premium (overnight note E55 [V as quoted]).

Earnings through a 7-DTE contract, IV assumed 70% before and 45% after (assumption, not a measurement; F16 shows 78% to 54% on the real print). ATM straddle costs 7.7% of spot. A flat result loses 40%. A 7.6% move (the median absolute earnings move, F14) gives +3% to +7%. A 3.1% move (the 22 Oct result) loses about 34%. A 380 call loses 94% on a -7.6% move and gains 104% on a +7.6% move. So the straddle breaks even near the median move and the call is a coin flip with heavy tails. This agrees with the ledger: straddles lose unconditionally (-$23.48 a round trip, PRD 3) and R17 already blocks the entry.

Halt: a halted stock freezes the option book. A resting limit sell cannot fill. When trading resumes the first print can be far from the last (Robinhood help text, search summary [NV]). Nothing in the bot can act inside a halt.

### 2.7 What data we store and what we would need

| Need | Stored today | Gap | Tag |
|---|---|---|---|
| TSLA option surface per minute | `option_book` parquet, 44 columns, 44 date partitions from 2026-09-16 | No partitions 20-21 Oct. 22 Oct starts 13:02. Five early partitions (16-20 Sep) lack `iv_known` (older schema). Coverage after 10 Nov looks thinner (F26) | [V] |
| TSLA ATM IV per expiry per cycle | `chain_summary` 13,908 rows with one pooled `atm_iv` | Term structure must be rebuilt offline from the book. Pooled IV cannot show crush (N2 note) | [V] |
| Realised intraday vol, VIX family, SPY and QQQ returns beside each decision | none | VIX family free from Cboe. SPY and QQQ bars already recorded (24 sessions) but not joined | [V] |
| Pre-market volume | table `premarket_volume_flag` 0 rows. `premarket_volume_provider` is `None`. Webull 1-minute bars start at 09:30 | No live pre-market volume exists | [V] |
| News | `news_item` 169,049 rows, `news_cluster` 21,266 | The PLAN Phase 0 writer now exists. The news-to-shock join was never run [NV] | [V] |
| Halt or trading status | none | Field may not exist in the Webull API [NV] | [V] absent in code |
| Sub-minute quotes for exits and shocks | one book row per 60-second cycle | PRD edge case 1 and 5: detection latency unmeasured | [V] |
| Two independent spots | Pyth 403 since 28 Sep (ledger F2 note) | PRD edge case 3 needs two. Current state [NV] | [NV] |
| Stress episodes with option P&L | 30 shock days of OPRA `cbbo-1m` and definitions, bought 28 Oct, are on disk (`tsla_definition_<date>.csv` plus hashed bins) | Two 2024 dates have empty definitions. Only one straddle was ever priced | [V] from the note |
| History of stress | Tape 2018-2026 (underlying only). Cboe CSVs free. OPRA `cbbo-1m` from 2013-04 at $2.00 per GB (ledger N1, vendor page read 16 Oct) | Price today not re-checked [NV] | [V] / [NV] |

### 2.8 Comparison of the shock detector and exits with the evidence

| # | Gap, mismatch or untested assumption | Tag | Source |
|---|---|---|---|
| F40 | **The PRD's one surviving precursor does not reproduce.** I computed pre-market volume (04:00-09:30 ET prints) against the trailing mean of 20 prior sessions, threshold 8x, on the full tape. Valid ratio on 1,992 sessions. Flagged: 8 days (0.4%). Chance of a 30-minute move of 3% or more on a flagged day: 4 of 8 (50%) against a base of 19.6%. Chance of 4% or more: 1 of 8 (12.5%) against 6.9%. The PRD says 9.8% to 42.8%. n = 8 is far below 30. At 0.4% of sessions, 30 flagged days need about 7,500 sessions (30 years). My window and baseline may differ from the PRD's [NV]. | [V] own | T1 |
| F41 | **The one winning straddle in the falsification test sits on a split artifact.** The 2020-09-01 flag is the only precursor hit among the 30 dates. Share volume is not split-adjusted. The 5-for-1 split took effect 2020-08-31. My ratio on 2020-09-01: 22.9x raw (the note says 15.6x) and 4.6x after adjusting volume for both splits. After adjustment the flag does not fire. So the +$574.76 trade came on a day the corrected rule would not flag. Across the full tape, adjusted flags drop from 8 to 7. In the clean era (2022-09-23 to 2026-09-16, 998 sessions) 2 days flag and none has a 4% move in 30 minutes. | [V] own | T1 |
| F42 | The fixed threshold is regime-blind (F23). Firing rate changes 5x across years. A vol-normalised statistic (F33) removes that. | [V] | T1 + T2 |
| F43 | Detection latency is unmeasured. The loop runs every 60 s and the trail keeps 15 to 30 minutes. The PLAN said to measure latency before trusting "81% of the move still ahead" and nobody did. F25 is one case. | [NV] | PLAN edge case 5 |
| F44 | The detector is blind to feed faults. PRD edge case 3 asks for two agreeing spots. The ledger says Pyth has returned 403 since 28 Sep, so one source. A bad print is a 2% "shock". | [NV] current | LEDGER F2 row |
| F45 | If the process or the host stalls, no bot-side stop runs. `host_gap` holds 29 stall records. A crash during a stall is not covered by anything. | [V] | F10 |
| F46 | The stop and the halt: if a halt sits across 15:30-15:40, the flatten cannot fill. Exits never gate on any halt state, which is right, but nothing raises an alarm about "cannot exit" except `EXIT NOT FILLING`. | [V] code, [NV] behaviour | exits.py:2798-2830 |
| F47 | CLAUDE.md says `long_term` flattens 3 trading days before a Tesla event. The code counts calendar days (`lead_days = (next_event_date - date).days`, and the docstring says calendar days). A weekend moves the real lead. Minor doc and code mismatch. | [V] | long_term_exits.py:33, 159-160; CLAUDE.md LONG-TERM entry |

---

## 3 Enhancement points and gaps

Ranking is by value for the operator's goal (crashes, tails, self-learning) divided by cost and risk. Every item that changes a decision starts record-only or shadow-only. Each verdict is DO, STUDY or SKIP. None of this promises profit.

**Plain answer on lead time (question a).** Every stress signal I could test is contemporaneous or persistence-based. They tell us "big days are about twice as likely in the next 5 sessions" (F20). They did not warn before the only live crash day (F24). The shock detector found the 5 Nov move 10 minutes after the open and 6% of the fall was still ahead (F25, n = 1). No tested signal predicts direction. The ledger already closed that question (section 4).

### 3.1 Ranked list of DO and STUDY items

| ID | What is missing or could improve | Evidence tier + source | Why it matters | How to close it (no code) | Data needed | Rules touched | Prior work | Effort | Risk | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| X1-1 | No market or stress state is stored beside any decision | T1: F20-F22 (lift 1.8-2.0, n = 1,918-2,008 days, 2018-09 to 2026-09, two halves agree). T2: F39 | Nothing can be learned about regimes without it. 5 Nov shows what a stress day looks like in our own data (F24-F26) | Each cycle, write a record-only stress row: prior-close VIX, VIX9D, VIX3M; TSLA ATM IV and front-versus-next-three IV gap from the book; TSLA 10-day realised-vol percentile; SPY and QQQ day move from bars already kept; shock flag; median spread and bid size of the 0.25-0.45 delta band. Mark each field None when missing | Cboe daily CSVs (free), existing book, existing bars | 2 (None, not zero). 5 (point-in-time: prior close only). Recorded and modelled data never blended. 7 (dashboard read-only) | Data-capture audit item 5; SESSION-STATUS-2026-11-11 item 6 (planned, nothing built) | S to M | Low. Cboe terms [NV]; keep derived values only | DO |
| X1-2 | The PRD precursor claim is not reproduced, and the one winning test trade rests on a split artifact | T1: F40, F41 (own, 1,992 sessions; 8 flags) | A "survived" claim drives a built-never-called feature (`premarket_volume_provider` is None; the table has 0 rows). The falsification note's "+$574.76 cleared its cost" would mislead a reader | Mark the PRD 3 claim "not reproduced; n = 8" in the PRD and the 28 Oct note. Make the baseline refuse a window that spans a split, or use split-adjusted volume. Take the pre-market feed off the backlog | A list of split dates from a corporate-action source [NV] | 2 (data honesty). 5 (30 floor; point-in-time) | PRD A.2; BACKLOG 5c.2; falsification note | S | None | DO (docs, test). The live feed: SKIP |
| X1-3 | No test of "stop new buys" or "cut size" in stress | T1: F20-F22, F28. T2: F34 | The two most common protective actions have no evidence here, and F28 shows the live sign is unknown | Freeze the rule text before reading results. Example: stress = prior-close VIX 25 or more, or TSLA 10-day vol at or above its 80th percentile. Actions: refuse, or halve size. Record what each real and shadow decision would have done. Grade with the existing 30-independent floor. Report blocked winners and blocked losers as separate lines | X1-1 rows. Tape for the 22 VIX episodes. OPRA for stress dates (X1-9) | 5 (30 floor, point-in-time). 4 (a live gate must be pinned ON for prod, paper first). Model never sets a size | M5 and M6 (regime filters 0 of 10, 0 of 8). VOL-SIZING-OVERLAY (8 Nov) | M | Over-fitting: about 12 trials already. Live sample needs years (about 3 episodes a year) | STUDY |
| X1-4 | The only TSLA earnings in the option era was lost (no 20-21 Oct partitions; 22 Oct from 13:02) | T1: F17 | The next events (Q4 deliveries, Q4 earnings; 2026-01-28 last year, 2027 dates [NV]) will be lost the same way. IV crush on TSLA has n = 1 | An event-day check that is read-only: by T-30 minutes confirm a fresh `option_book` write, host awake, free disk. Next morning report rows per hour per expiry. Show a stale banner if it fails | None new | 2 ("a 200 is not health"). 6 ("a clean exit is a failure"). 7 | earnings-capture-plan-2026-10-16 (plan existed and failed). cadence-audit (host sleep) | S | None | DO |
| X1-5 | We own 30 shock days of OPRA quotes and priced one straddle | T1 (data on disk): shock-falsification note. T4 design | It is the only recorded stress-day option data. It answers spread, IV jump and fill feasibility for single-leg longs. Direction is already closed | Pre-register. Use the causal trigger (the `read_shock` rule on the tape). Pessimistic fills and fees. Compare each day with same-minute control sessions. Report spread, quote age and IV change over 30 minutes. Do not report direction P&L as an edge | 28 usable files (2 empty definitions) | 5 (causal, next-bar fill). Recorded and modelled apart. Fees always | PRD Phase B; falsification note | M | Selection: the 30 dates were spaced by year, not drawn at random. Pre-2025 regime only | STUDY |
| X1-6 | The shock threshold is fixed and regime-blind; it feeds nothing | T1: F23. T2: F33. F2 | Fires on 8.5% of sessions in 2026 and 44% in 2020. A normalised statistic keeps one meaning | Add a second record-only reading from the Lee-Mykland form (return over bipower local vol). Compare with the fixed rule on the tape: detection minute and false alarms per session. Judge only as an input to X1-1 | 1-minute bars (kept). K for 1-minute data is not in the paper text I read [NV] | 5 (bar close, next-bar fill). 2 | PRD A.1 | M | Low | STUDY |
| X1-7 | No halt or pause awareness | T2: F30-F32. T4 | In a halt nothing can be sold. The flatten has 20-30 minutes of margin. The bot should know and say so | First check if Webull's API exposes a trading status [NV]. If not, a proxy: no new print for N seconds in session while a lot is held. Show "CANNOT EXIT" and stop new entry orders. Never gate exits | API docs | 2. 6 (degraded modes). Exits stay ungated | PRD edge case 2 | S to M | A false alarm blocks entries (low cost) | STUDY |
| X1-8 | The real loss bound of `long_term` is not shown. A 20% stop is not a bound in a gap | T4: the section 2.6 model table. T1: overnight note E55 (worst observed -90% of premium) | R21 allows $2,000 of lots. Equity is $3,150, so 63% of equity can be in overnight longs. One bad gap can take most of it | Show premium at risk overnight as a share of equity, and the gap table, on the dashboard. Ask the operator for a number. If a cap is wanted, make it a paper dial pinned low on prod | Equity (kept) | 4 (paper-only dial; prod pinned). 7 | R21; LONG-TERM entry | S | Cuts upside. A policy choice, not a measurement | STUDY (operator) |
| X1-9 | No stress-day option history beyond the 30 files | T3: ledger N1 priced $0.06-0.28 a session at $2/GB (16 Oct; today's price [NV]) | Stress episodes are the scarce input (F22: 22). Money is not | After X1-3 is frozen, buy filtered OPRA for 2020-03, 2022 and 2025-04 stress dates | Operator approval and budget | 2. 5 (never-selected hold-out). Vendor terms [NV] | data-purchase-design-2026-10-16 | M | Spend. Disk (a 22 GB cache exists) | STUDY, defer |
| X1-10 | TSLA implied move versus realised move has n = 1 | T1: F15, F16 | Needed for any crush or straddle claim. 4 events a year means about 7 years to 30 | Store the front-straddle implied move at T-1 close for each event. Meanwhile use bought history (the ledger counts 14 events since Apr 2023) | X1-4 | 5 | event-study-results; earnings-capture-analysis-plan | S | None | STUDY, low |
| X1-11 | A premium stop fires on IV drift with no stock move | T1: F29 (n = 2, one event day) | Two of 12 trades. Vega was $108-117 a position, as big as the 15% target | Add a shadow arm that measures the stop on the stock's move (delta-equivalent). Judge at 30 stops | `position_price_snapshot`, postmortem vega | 5 (30 floor). 4 | LONG-TERM-GIVEBACK-SHADOW and TREND-SHADOW pattern | S | None | STUDY, low |
| X1-12 | Text and code disagree in three places (the drawdown comment in F7, the unsettled 23 Sep kill-switch denominator note in F7, and F47) | T1 (file:line) | Wrong comments cause wrong operator beliefs | Fix the comment above `drawdown_halt_fraction` (0.50 vs 0.80). Settle the denominator note. Say "calendar days" in CLAUDE.md. Check the consecutive-loss pin (claimed 30 on 13 Oct; current state [NV]) | none | 2 | wk-diagnosis-2026-10-13 | S | None | DO |

### 3.2 Ideas with NO good evidence (plain statement)

| ID | Idea | Why not | Source |
|---|---|---|---|
| X1-13 | Directional shock trading, either way | Continuation 42.5-47.2% against 53% needed. Fade 57.5% in sample, 52.7% on holdout, refused. 316 detectors found no direction. Already tested and dead | PRD 2.1-2.3; PLAN 1.3-1.4 |
| X1-14 | A live pre-market volume feed for the 8x flag | Flags 0.4% of sessions. Not reproduced (n = 8). 30 events need about 30 years | F40 |
| X1-15 | HMM or Markov regime switching to pick a strategy | One stock, 22 VIX episodes, lag. The positive paper uses multi-index daily data with allocation to cash | F35; M5 |
| X1-16 | Tail-hedge puts or VIX calls | The book is long premium already and cannot lose more than the premium. S&P index put returns sit below the risk-free rate (Coval-Shumway). VIX options are off-venue [NV] | F37, F38 |
| X1-17 | Live volatility-targeted sizing | Out-of-sample no better than unmanaged | F34 |
| X1-18 | Flatten `long_term` before CPI, jobs or FOMC | CPI and jobs nights 1.26x ordinary (t 3.18, below the 3.3 bar). FOMC open gaps are smaller than control gaps | Overnight note E5; event_study.json |
| X1-19 | Special logic for market-wide circuit breakers | Rare and exchange-wide. The LULD and flatten logic already cover what the bot can act on. How often Level 1 fired in 2018-2026 is [NV] | F31 |
| X1-20 | Widen or tighten stops by regime | All 13 exit variants were negative. Regime-conditioned entries failed 0 of 10 and 0 of 8 | LEDGER T03, M5, M6 |
| X1-21 | Debit spreads as crash protection | Verticals were 3.7x to 5.0x worse per bp. Account rules and R1/R5 block them. Handled by agent X2 | LEDGER T04, U1 |

---

## 4 Already done or already refuted

| Idea | Result | Where |
|---|---|---|
| Detector built, record-only | First live row 2026-09-25. 23 rows on 2 days | F1-F3 |
| Directional shock trading and fade | Dead (X1-13) | PRD; PLAN |
| Unconditional straddle on shocks | -$23.48 a round trip, 12.4% of windows profitable | PRD 3 |
| Conditional straddle (Phase B) | One trade, +$574.76, on a split-artifact flag. n = 1 | Falsification note; F41 |
| Persist news (PLAN Phase 0) | Done. `news_item` has 169,049 rows. The join to shocks was never run [NV] | LEDGER-DB |
| Term-structure inversion and flow as predictors | Predict range, but priced (realised/implied 0.30 in all terciles, 8 sessions) | LEDGER T05 |
| HAR vol forecast | Beats baseline, gain sits in a few episodes, error 11-13 vol points against a -0.7 point implied-minus-realised gap | LEDGER W3 |
| TSLA variance premium | None found: -0.7 points (CI -3.8 to +1.7, 33 sessions) | LEDGER T08 |
| Regime-conditioned entries | Calls 0 of 10 cells (M5). QQQ/SPY context 0 of 8 (M6) | LEDGER |
| Exit changes | All 13 variants negative | LEDGER T03 |
| Earnings and event kink gates | R17 (same-day mode) and R10 in force. R10 would have flagged 23 Oct four days early (F18) | rules.py:783-878 |
| Halts and size | Daily kill switch, drawdown halt, losing-streak halt built (F7). IV-inverse size overlay shadow only (F12). Venue stops designed, not armed (F10) | F7, F10, F12 |

---

## 5 NOT VERIFIED

1. Cause of the missing 20-21 Oct option partitions (host sleep, disk, or a crash). Not in the files I read.
2. Cause of the thin and wide-spread rows from 10 Nov (F26).
3. Cboe terms of use for storing VIX-family values. robots.txt does not exist on the CDN hosts (403 on the file).
4. Whether Webull exposes a halt or trading-status field.
5. The 15-minute length and the 15:25 cut-off of the Level 1 and Level 2 circuit breakers (search summary of SEC filings only). Frequency of Level 1 events 2018-2026.
6. TSLA's Tier 1 status was read from the LULD plan's Tier 1 definition plus a search summary of the 2020 S&P 500 addition. I did not open an index list.
7. My pre-market window (04:00-09:30 ET, Nasdaq prints) and baseline (mean of 20 prior sessions, shifted one day) may differ from the PRD's. The note's 15.6x for 2020-09-01 against my 22.9x shows a definition gap.
8. The straddle price near $26 on 16 Oct (ledger N2 row). I did not re-measure it.
9. Whether Pyth is still 403 (PRD edge case 3 needs two spots).
10. Whether the consecutive-loss halt is still pinned at 30 by the host environment (claimed 13 Oct; I did not read the launchd plist).
11. The search-summary details for Kaminski-Lo (random-walk result), Israelov-Nielsen (2.5 points; Sharpe 0.37 to 0.21), Kritzman-Li, Shu-Yu-Mulvey and Robinhood's halt text. The abstracts I read directly are marked [V].
12. Gao, Xing, Zhang's "announcement date" convention for after-close earnings.
13. OPRA prices today. The ledger's $2 per GB is from 16 Oct.
14. Black-Scholes numbers in 2.6 are modelled. Assumed IVs (45% flat, 70% to 45% for earnings) are mine.
15. All thresholds in 2.3 were chosen by me. No multiplicity correction. Overlapping 5-day windows. Treat lifts as descriptions.
16. The overnight note was read only in part (rows E5, E7, E43, E55 and grep hits). The PRD claims "82% are fast trends" and "81% of the move still ahead at 3 minutes". I did not re-derive either.

---

## 6 Sources

Repo (all under REPO): CLAUDE.md; docs/PRD-shock-detector.md; docs/PLAN-shock-trading.md; docs/TEJAS-REVIEW.md; docs/SESSION-STATUS-2026-11-11.md; docs/audit/research/LEDGER-what-has-been-tried.md; shock-falsification-test-2026-10-28.md; data-capture-enhancement-audit-2026-11-11.md; external-best-practices-data-capture-2026-11-11.md; overnight-and-reversal.md; protect-readiness-2026-10-13.md; wk-diagnosis-2026-10-13.md; event-calendar-tesla.csv; docs/research/research.md. Code: src/tbot/compute/shock.py, regime.py, volatility.py; risk/rules.py, drawdown.py, exits.py; paper_trading/risk/long_term_exits.py; engine.py:6812-6852; app.py:1256, 3735-3884; config.py:151-172, 882, 1176-1214, 2508-2509; learning/shadow.py:278-330.

Data (read-only): DATA/event_study.json; DATA/databento_cache tape (two CSV files); DATA/tbot.sqlite3 (tables signal_reading, trade_postmortem, premarket_volume_flag, news_item, host_gap, account_snapshot, capital_event, chain_summary, shadow_sizing_overlay, long_term_sizing_overlay, rejection); DATA/parquet/option_book; DATA/bars/*.jsonl; DATA/config_cache.json.

Web (fetched 2026-11-15, robots checked, header `Mozilla/5.0 (compatible; research-check)`):
- https://www.luldplan.com/ (robots: no disallow)
- https://www.nyse.com/markets/nyse/trading-info (robots allow)
- https://www.webull.com/help/faq/662-Effects-on-Options-When-the-Underlying-Stock-Stops-Trading (robots: /help/faq not disallowed)
- https://www.optionseducation.org/news/how-trading-halts-may-impact-option-investors (robots allow)
- https://galton.uchicago.edu/~mykland/paperlinks/LeeMykland-2535.pdf (Lee and Mykland, RFS 21(6) 2008; text extracted from the PDF)
- https://econpapers.repec.org/RePEc:eee:jfinec:v:138:y:2020:i:1:p:95-117 (Cederburg et al.)
- https://econpapers.repec.org/RePEc:taf:quantf:v:18:y:2018:i:1:p:83-95 (Nystrup et al.)
- https://econpapers.repec.org/RePEc:cup:jfinqa:v:53:y:2018:i:06:p:2587-2617_00 (Gao, Xing, Zhang)
- https://econpapers.repec.org/RePEc:bla:jfinan:v:56:y:2001:i:3:p:983-1009 (Coval, Shumway)
- https://econpapers.repec.org/RePEc:eee:jfinec:v:94:y:2009:i:2:p:310-326 (Goyal, Saretto)
- https://econpapers.repec.org/RePEc:oup:rfinst:v:22:y:2009:i:11:p:4493-4529 (Broadie, Chernov, Johannes)
- https://econpapers.repec.org/RePEc:eee:finmar:v:18:y:2014:i:c:p:234-254 (Kaminski, Lo)
- https://cdn-api.cboe.com/api/global/us_indices/daily_prices/{VIX,VIX9D,VIX3M,VIX1D,VVIX}_History.csv (robots file absent)
- https://www.cboe.com/tradable_products/vix/
- Search summaries only (T3): S&P DJI release of 16 Nov 2020 on Tesla joining the S&P 500; Israelov and Nielsen JPM 2015 (AQR); Kritzman and Li FAJ 2010; Shu, Yu, Mulvey arXiv 2402.05272; NYSE Rule 7.12 filings on sec.gov (host not fetched).
