# C4 refuter report: prediction, crash and spread claims (X1, X3, X2, R2 turbulence)

(Saved by the orchestrator from the C4 agent's hand-back message. The C4 agent did not write the file itself. Text is the agent's own.)

## Summary

- 60 claims tested: 41 CONFIRMED, 14 PARTLY, 2 REFUTED, 3 UNVERIFIABLE.
- No MONEY finding. One SAFETY finding with a traced path (M2).
- Top corrections:
  1. X1 gives 22.9x as the raw 2020-09-01 volume ratio. The repo's own rule gives 15.58x, which matches the falsification note. The split-adjusted ratio is 4.25x. The conclusion stands: the flag does not fire.
  2. X3 says the macd_cross up-cross grade "may be a timing artifact". Regrading from final bars gives the same result. The live rows are a subset that passes the data-quality gate. They hit 77% (n=31). The other re-detected up-crosses hit 41% (n=65). A clean re-detection of all crosses gives 50%.
  3. X3 says SPY and QQQ tapes are held. All 18 cache files are missing.
  4. The bot loop was down from 19 Oct 16:02 to 22 Oct 13:00 ET. That explains the lost earnings window. The 20 and 21 Oct bars were backfilled on 22 Oct.
  5. On the 5 Nov crash day, 20.4% of option quotes were older than 30 s. The exit freshness limit is 30 s, and a stop does not fire on a stale quote.

---

## 1 Scope and method

- **Assigned:** X1, X3, X2, and the turbulence claims in R2.
- **Own sources:** the 1-minute tape (two CSV files in databento_cache); tbot.sqlite3 (`-readonly`); option_book parquet; the bars/*.jsonl files; lab_events.jsonl; the repo code.
- **External sources:** Cboe VIX, VIX9D and VIX3M CSV files; the SEC submissions JSON; the Webull developer pages and help FAQs; the luldplan page and the NYSE trading-info page; EconPapers and OpenAlex abstracts.
- **Method:** All computing with `python3 -I` on stdin. Nothing was written to disk.
- **Tape facts [V]:**
  - 1,730,015 rows.
  - 2,019 regular sessions with prints.
  - 2,014 sessions with 300 or more minutes. The other 5 are early closes.
  - 2,018 close-to-close returns when split-adjusted.
  - Prices are NOT split-adjusted. Two split nights exist: 2020-08-31 (5:1) and 2022-08-25 (3:1).
  - 4 rows carry an undefined price (9.22e9). All are after hours.
  - A 16:00 bar exists and is post-close. Whether it is included moves a count by 1 to 3.
  - Worst day is -20.51% if the 16:00 bar is included, and -21.05% with the 15:59 close.
  - Intraday statistics are unaffected by splits. Volume-ratio statistics are affected.

---

## 2 Claim table

Severity classes: NONE, REPORTING, DOC, STATISTICAL, SAFETY. No claim reached MONEY.

### X1 claims

| ID | Source | Claim | Evidence (C4's own) | Verdict | Correct statement | Sev |
|---|---|---|---|---|---|---|
| C01 | X1 F13 | n=2,011; 311/146/55 days at 5/7/10%; sd 3.97%; worst day -21.05% (2020-09-08); worst gap -14.89% | Split-adjusted, 15:59 close, n=2,018: 315/149/57, sd 3.99. n=2,011 with the 16:00 bar: 310/145/55, sd 3.97. Worst days and gaps match exactly. | CONFIRMED | Counts move by 1 to 3 with the close rule. Use the 15:59 close. | NONE |
| C02 | X1 F13 | Overnight share of variance 38.6% | 38.4% (log and squared forms). I3 gives 38.4%. | PARTLY | Say 38.4%. | NONE |
| C03 | X1 F23 | 24.3% of sessions have a 2% move in 10 minutes. Yearly shares given. | 490 of 2,019 = 24.27%. By year: 26.8 (2018), 9.9, 44.3, 19.0, 41.0, 17.2, 27.0, 21.6, 8.5 (2026). | CONFIRMED | Same. | NONE |
| C04 | I3 F30 | 28 sessions with 5% in 10 minutes | 28. Down: 17. Up: 14. Three sessions have both. | CONFIRMED | "17 down" means sessions with a down move. | NONE |
| C05 | X1 §2.2 | Tape is unadjusted; the split nights were removed | Confirmed (2212.90 to 444.55; 889.32 to 302.38). | CONFIRMED | Dropping the nights also drops a real +12.6% day (2020-08-31). I3 adjusts instead. | NONE |
| C06 | X1 F40 | 8 flags in 1,992 sessions; 4 of 8 hit 3% in 30 min | Repo rule (20 prior valid sessions, 04:00-09:30 ET prints, 8x): 1,999 valid sessions. Raw: 9 flags, 5/9 hit 3%, 2/9 hit 4%. Adjusted: 7 flags, 3/7 hit 3%, 0/7 hit 4%. | PARTLY | "Not reproduced" stands. Wilson upper bound for 0 of 7 is 35%, below the PRD's 42.8%. | DOC |
| C07 | X1 F41 | 2020-09-01 ratio is 22.9x raw | Raw ratio is 15.58x, which matches the note's 15.6x. | **REFUTED** | Raw is 15.6x. X1's 22.9x is wrong. | DOC |
| C08 | X1 F41 | 4.6x after adjustment, so the flag does not fire. The +$574.76 trade is a split artefact. | Adjusted ratio is 4.25x (the baseline includes the post-split 8/31 session). Simple division by 5 gives 3.1x. All are below 8x. Trade arithmetic: (19.20+23.25) x100 = 4,245; (11.40+36.80) x100 = 4,820; fees 0.24; net 574.76. | PARTLY | Conclusion holds. Number is 4.25x. | DOC |
| C09 | X1 F41 | Clean era (998 sessions): 2 flags, none with 4% | Flags on 2024-07-02 and 2025-09-15. Moves of 3.78% and 2.31%. | CONFIRMED | Same. | NONE |
| C10 | X1 F20 | "Every signal has lift near 1.8 to 2.0" | X1's own table spans 1.26 to 2.74. C4's replication spans 1.29 to 3.02. VIX>=25 gives 1.99. | PARTLY | Say "1.3 to 3.0". Lift is for big days, not losses. | STATISTICAL |
| C11 | X1 F22 | VIX>=25: 22 episodes; VIX>=30: 15 | 22 and 15 exactly (runs more than 10 sessions apart). Days: 358 and 151 on tape days. | CONFIRMED | Episode count depends on the 10-session gap. | NONE |
| C12 | X1 F20 | Lift holds in both halves (55.5 vs 31.7; 30.2 vs 18.9) | 55.9 vs 31.1, then 29.2 vs 18.8. | CONFIRMED | Same. | NONE |
| C13 | X1 F21 | Prior VIX>=25 on 7 of the 15 worst non-earnings days. Values 12.4, 17.6, 16.1. | 7 of 15. Values 12.41, 17.61, 16.05. | CONFIRMED | Same. | NONE |
| C14 | X1 F19 | Next day is a 7% day 13.1% of the time (n=130) vs 6.6% | 13.3% (n=128) vs 6.4%. | CONFIRMED | Same. | NONE |
| C15 | X1 F24 | 5 Nov: -10.77%; VIX 16.61 on 4 Nov and 28.18 on 5 Nov; VIX9D 32.66; ratios 1.16, 1.10, 0.92, 0.88 | Webull bars: cc -10.77%, range 10.67%. Cboe CSV confirms the VIX values. 4 Nov VIX9D/VIX is 15.19/16.61 = 0.914. | CONFIRMED | 0.91, not 0.92. | NONE |
| C16 | X1 F25, F3 | 23 shock rows on 2 days, all down; first fire 09:35:03 ET at 365.65; close 343.69; low 338.15 | DB: 23 rows (9 on 25 Sep, 14 on 5 Nov). Correct: 2 and 13. First row 14:35:03 UTC = 09:35:03 ET (EST). | CONFIRMED | Same. | NONE |
| C17 | X1 F27 | 12 long_term trades, +$1,608.37 (complete 1,024.04; partial 259.46; unavailable 324.87) | trade_postmortem sums match to the cent. | CONFIRMED | The week gain is mostly call buying into the rebound. The two crash-day puts earned +$324.72. | NONE |
| C18 | X1 F28 | A VIX>=25 gate blocks 4 trades. Net effect -$29.46. | Prior-close VIX on 6 Nov was 28.18; on 9 Nov it was 25.64. Blocked: +164.86, +224.86, -195.13, -165.13. Sum +29.46. | CONFIRMED | Arithmetic only. n=4 trades, 2 days. | NONE |
| C19 | X1 F29 | The two 10 Nov stops came from IV drift, not the stock | Spot 376.29 to 375.82. IV 47.5 to 43.6. Attribution: vol -116.6 / -108.3. Stock only -15.9 / -29.0. | CONFIRMED | Vega is about 60% of the loss. Decay -39 / -36 is about 20%. Spread -30 / -20. | NONE |
| C20 | X1 F15-F17 | Earnings after close 21 Oct. Gap -3.22%, cc -3.08%. IV 77.9 to 53.5. No 20 or 21 Oct partitions. 22 Oct starts 13:02. | SEC JSON: 8-K Item 2.02 accepted 2026-10-21 20:41:42 UTC (16:41 ET); 10-Q at 20:12 ET. Bars confirm the gap and cc. IV medians 77.9 to 53.5; 56.3 to 42.6; 50.1 to 41.4; 45.0 to 39.8. The first 22 Oct row is 13:02:39. | CONFIRMED | Cause is now known (see M1). Acceptance time is an upper bound on release time. | NONE |
| C21 | X1 F14 | 32 earnings events: median gap 6.6%, median cc 7.6%, mean 7.7%, 31% at 10% or more, 9.15% since 2023-04 | 32; 6.6; 7.61; 7.73; 31.2%; 9.15 (n=14). | CONFIRMED | Up share is 41% (13 of 32), not 47%. | NONE |
| C22 | X1 F26 | 5 Nov option market: ATM IV 62.1%; spread $0.25; bid size 11; thin 10-13 Nov | IV 60.5; spread 0.25; bid size 11 (24 on 6 Nov); relative spread 2.65%. 10-13 Nov: 4.95 to 8.06% on 1,158 to 3,750 rows. | CONFIRMED | IV depends on the delta band. | NONE |
| C23 | X1 F2, F6 | The shock reading has no consumer in the money path. No VIX in src. | The only caller is app.py:3758 (appends to signal_readings, sets a chip). Grep for "vix" in src: 0 hits. | CONFIRMED | Same. | NONE |
| C24 | X1 F9 | A stop sells only off a fresh printed bid. Otherwise HOLD. | Path: engine.py:4575 → long_term_exits.decide (193-195) → fresh_printed_bid (exits.py:1988-1999) → age above trail_max_quote_age_s (30.0, exits.py:596) → HOLD. Live config confirms. Stale share on 5 Nov: see M2. | CONFIRMED | Design is as described. The size of the hole is measured in M2. | SAFETY |
| C25 | X1 F47 | CLAUDE.md says 3 trading days; the code counts calendar days | CLAUDE.md:491 "3-trading-day". Code: long_term_exits.py:33, 159-160 "calendar days". | CONFIRMED | Same. | DOC |
| C26 | X1 F7 | Comment says "half the float" while the value is 0.80 | config.py:151-172: comment says 0.50; value 0.80. Kill switch 0.50, losing-streak 0.10 x 2, 5 positions, 0.95 exposure all match. | CONFIRMED | Same. | DOC |
| C27 | X1 §2.6 | Black-Scholes gap table | Reproduced exactly (e.g. call -94/-86%, put +281/+298% at -15%). | CONFIRMED | Modelled numbers, as stated. | NONE |
| C28 | X1 F30-F32 | LULD 5% Tier 1, 15 s, 5-minute pause. MWCB 7/13/20%. Webull: halted stock halts its options. | luldplan text matches. The NYSE page gives 7/13/20%. Webull FAQ 662: "you won't be able to close that position unless the stock begins trading again". | CONFIRMED | 15 min and 15:25 for MWCB not opened (NV). | NONE |
| C29 | X1 F34, F36, F39 | Cederburg: 103 strategies. Gao-Xing-Zhang: 3.34%. Cboe CSVs free. | EconPapers abstracts match. CSVs return 200; last row 2026-11-13. | CONFIRMED | Same. | NONE |
| C30 | X1 F10, F45 | host_gap has 29 rows. Venue stops not armed. | 29 rows: 26 asleep (104 h wall, 42 h in session, 22-30 Oct), 3 late, 0 act. protective_orders_enabled False. | CONFIRMED | No gap since 4 Nov exceeds 2 minutes. | NONE |

### R2 claims

| ID | Source | Claim | Evidence (C4's own) | Verdict | Correct statement | Sev |
|---|---|---|---|---|---|---|
| C31 | R2 §3.4.1 | For one name the turbulence index equals z squared | Clone preprocessors.py:295-347: window of 252 prior rows, `cov()` (ddof=1), `pinv`. For 1x1 this is (r-mean)^2/var. | CONFIRMED | Same. | NONE |
| C32 | R2 §3.4.2 | 1,762 sessions; 32 flags, all at 7% or more; repeat 9%; lift 2.03; recall 3.7%; 21-25 episodes | 1,759-1,761 defined. 32-33 flags, all at 8.57% or more. 3 of 33 repeat. Lag-1 corr 0.101 (R2 0.104). Lift 2.02 with n=32 (2.18 with 33). Recall 3.7%. Episodes 22-24. | CONFIRMED | Same, within 1. | NONE |
| C33 | R2 R2-1 | "Lift 2.03 is no better than controls 1.46-1.54" | Controls depend on definition: C4's 1.13 (10-day vol above its 250-day p80, 288 flags) and 1.61 (7% today). At equal flag count, the top 32 by absolute return is the same set (2.02). The top 32 by 10-day vol gives 2.34. | PARTLY | Conclusion holds: no information beyond "today was big". The wording is wrong: 2.03 is above 1.5. | STATISTICAL |
| C34 | R2 §3.4.2 | Sell at next open, forgone +3.47% (t 1.5, n=25) | n=26, mean 3.0 to 3.7%, t 1.4 to 1.7. Unconditional mean 1.1 to 1.3%. | CONFIRMED | Same. | NONE |
| C35 | R2 §4.2 | VIX at 70 or more on 11 of 9,316 days. Max Jan-Mar 2026 is 29.49. | 11 days (Oct-Nov 2008; 12-19 Mar 2020). Max 29.49 on 2026-03-06. | CONFIRMED | Same. | NONE |

### X3 claims

| ID | Source | Claim | Evidence (C4's own) | Verdict | Correct statement | Sev |
|---|---|---|---|---|---|---|
| C36 | X3 F6 | macd_cross: 42/71 (59.2%); up 26/34 (76.5%); down 16/37 (43.2%). Base 49.6%. | DB, webull_chain, 5-min, de-overlapped: exactly 71, 42, 26/34, 16/37. One extra row is unresolved ("stale"). Base up-rate 49.6%. | CONFIRMED | P(X>=26 of 34 | 0.5) = 0.0015. About 0.012 over 8 cells. | NONE |
| C37 | X3 F6, X3-1 | "May be a timing artifact" | Regrade from recorded final bars: up 71.0% raw (live 69.3%); de-overlapped 25 of 33 for both. Median lag 38 s after bar close. A clean re-detection of all MACD crosses (12-26-9, 5-min, same sessions) gives up 50.0% (n=84) and down 48.8% (n=82). Of 96 re-detected up-crosses, 31 have a live row (hit 77.4%); the other 65 hit 41.5%. The live rows are gated by chain data quality of 0.60 or more (confidence.py:384). | PARTLY | No look-ahead found. The grade is not an artifact. The live subset is selected or lucky. | STATISTICAL |
| C38 | X3 F2 | Option book complete on 15 of 38 dates | 38 dates with regular-hours rows; 15 with 300 or more minutes; 21 with 200 or more; 25 with 100 or more. All reproduce. | PARTLY | The count mixes 3 sources. Webull-only: 13 dates. At 370 or more minutes: 9 dates. | REPORTING |
| C39 | X3 F7 | Lab: 547 closed trades, -$15,265.66, mean -$27.91, 29 books, 6 never opened | Exact. Dead books: F_macd, F_macd_inv, G_neggamma, G_neggamma_inv (2,248 beats each); J_rsimacd_loose and inverse (230). | CONFIRMED | "Cycles" are 5-minute beats. | NONE |
| C40 | X3 F7 | Dealer-gamma idea "never exercised live" | The gate opened often. GEX was negative in 1,307 of 6,643 webull snapshots, including 326 of 328 on 5 Nov. The book is momentum AND short-gamma. Momentum has no down leg. Reasons logged: "regime allows it but the chart has no direction". F_macd did get a view 512 times (below_bar). | PARTLY | The idea was never tested because the second condition never fires. | STATISTICAL |
| C41 | X3 F5, F28 | "HAR beats the bot's own 21-day window, n=1,172" | W3 note: L1 n=1,172; p 0.0008; R2 0.225. L2 (n=1,168) fails the strict reading (1.0). Baseline N2 is a 21-session mean of 5-minute intraday RV. The bot uses a 21-day close-to-close stdev (volatility.py:332, 406; includes overnight). | PARTLY | A forecast gain exists for a similar input, not the same input. | STATISTICAL |
| C42 | X3 F1 | SPY and QQQ prints run 2018-09-04 to Oct 2026 | databento_spend shows 18 SETTLED requests (about $2.48). All 18 cache files are MISSING. | **REFUTED** | The tapes were bought but are not on disk. Only the Webull bars (24 sessions) exist. | REPORTING |
| C43 | X3 F3, F6 | 34 sessions with 390 bars; base up-rate 49.6% | 34 sessions with 390; 28 Sep has 30. Base 49.6%; mean 0.39 bp. | CONFIRMED | Same. | NONE |
| C44 | X3 F8 | Kronos: no live record; replay 34.0% and 43.0%; worse than lazy | No kronos file in ~/.trading-bot. Replay numbers match docs/kronos-shadow.md. | CONFIRMED | Same. | NONE |
| C45 | X3 §3C | Tests PR-A to PR-F | See the PR table below. | PARTLY | See below. | STATISTICAL |
| C46 | X3 F12-F21 | McLean-Pontiff 97 variables, 26%/58%; Cremers-Weinbaum 50 bp per week; Muravyev-Ni; Gao-Xing-Zhang | OpenAlex and EconPapers abstracts match. | CONFIRMED | Abstract level only. | NONE |
| C47 | X3-14 | MAE and MFE are not stored | position_price_snapshot holds per-cycle bid, ask and mark for every lot: 2,319 rows, 29 Oct to 12 Nov. For the 12 long_term lots there are 170 to 380 samples each (the 5 Nov puts have 3 to 5). | PARTLY | Excursions can be derived offline. No new recorder is needed. CLAUDE.md:796 is stale. | DOC |

### X2 claims

| ID | Source | Claim | Evidence (C4's own) | Verdict | Correct statement | Sev |
|---|---|---|---|---|---|---|
| C48 | X2 F11 | R6 pass, 1-3 DTE: single 73/39/13/4%; vertical 26/8/2/0% | 3 sessions (2026-09-30, 10-14, 10-29), repo rules (multiple 4, $12 tier, 4% fraction, 50% ladder; live config matches). Single 96/57/10/2%. Vertical 40/10/1/0%. By delta bands .08-.20, .20-.30, .30-.45, .45-.65. | PARTLY | The direction holds. Levels move by session, so give a range. The "vertical R6" is hypothetical: the code needs a stated target and raises otherwise (cost_gate.py:216-222). | STATISTICAL |
| C49 | X2 F11 | Friction per unit delta: 4.8x to 7.5x at 1-3 DTE (W=5) | 4.2, 4.4, 4.4, 6.4 by band. | CONFIRMED | Higher DTE not tested. | NONE |
| C50 | X2 F12 | Break-even 4.4/5.4 bp single; 19.6/23.8 bp vertical W=5 | Single 4.2 bp. Vertical 19.1 bp (.15-.27) and 20.6 bp (.27-.40). | CONFIRMED | Same. | NONE |
| C51 | X2 F10 | S4 arm opens at 00:00 ET and on weekends; `_safe_to_open_structure` never called; 0 of 7 dates valid | app.py:2938-2982 has no session or freshness check. The function is called only in tests. Its docstring says "nothing in tbot.app calls this today". DB: 56 rows, 7 dates. Opens: 07:40 UTC (09 Nov), then 05:00 UTC daily (all EST) on 10, 11, 12, 13, 14 (Sat), 15 (Sun). FLATTEN on 10, 12, 14, 15; UNRESOLVABLE on 9, 11, 13. | CONFIRMED | Rows keep arriving daily. The storage docstring says nothing reads them. | REPORTING |
| C52 | X2 F5 | Adapter refuses multi-leg at webull.py:2720-2740 | `if len(intent.legs) > 1:` raises BrokerError at line 2720. | CONFIRMED | The comment says "the account is $1,000". Equity is $3,150. | DOC |
| C53 | X2 F1-F6 | Webull docs and help pages | options.md lists the 12 strategies. MASTER/STOP_PROFIT/STOP_LOSS are for "single-leg" cases only. OTO/OCO/OTOCO are "equity-only". The trade FAQ says "Options do not support MARKET", but options.md lists MARKET. Help FAQ 10980: "A margin account with Level 3 options approval; A minimum start-of-day margin equity of $2,000". FAQ 10614: "Single-leg options cannot be opened after 3:40 PM ET, and multi-leg strategies cannot be opened after 3:00 PM ET". FAQ 662: stock halted means options halted. Iron-condor example text says 175/185 call spread, but legs show 185. | CONFIRMED | FAQ 657 defines the $2,000 as NAV minus non-marginable positions, "such as options" (see M9). | NONE |
| C54 | X2 F7 | Rate limits: sandbox 30/60 s; production Place 600/60 s, Preview 150/10 s | rate-limits.md lines 266-270 match. | CONFIRMED | Production order queries are 2/2 s. | NONE |
| C55 | X2 F9 | R1 floor $2,000; R5 width 15-30; net_debit x quantity; BOOK SHORT | rules.py:107-119, 443-456; order.py:55-64; engine.py:4477-4498 (and live config 15/30). | CONFIRMED | Same. | NONE |
| C56 | X2 F17 | Equity $3,149.80; R1's premise may be stale | account_snapshot: equity 3,149.80, buying_power 2,000.00. R1 reads float equity (order.py:105-139: equity minus reserve). | PARTLY | Float is likely about $2,000, exactly at the floor [NV]. Any unrealised loss would refuse spreads. | NONE |
| C57 | X2-3 | Snapshots on 10-13 Nov: 39, 90, 87, 44 | Distinct snapshots, all hours: 39, 90, 87, 44. In regular hours: 31, 82, 78, 34. | PARTLY | Say "all hours", and give the regular-hours counts. | REPORTING |

### UNVERIFIABLE

| ID | Claim | What is missing | Verdict |
|---|---|---|---|
| C58 | X2 F8: paper multi-leg fill model, closing rules, option level; a Webull halt field | Not in the docs. llms.txt has no halt field. | UNVERIFIABLE |
| C59 | X1 F39: Cboe terms for storing VIX values | The CDN returns 403 for /robots.txt. The terms are not read. | UNVERIFIABLE |
| C60 | X1 F30-F31: TSLA is Tier 1; MWCB 15-minute length and 15:25 cut | No index list and no rule text opened. | UNVERIFIABLE |

### PR-A to PR-F: power and look-ahead

| Test | n now | n for 30 independent | Look-ahead | Power note |
|---|---|---|---|---|
| PR-A | 71 windows on 17-20 sessions | 30 windows met; 30 sessions not met | None | It regrades the same windows. The regrade already equals the live grade, so "the gap closes" would show by construction. Better test: re-detect all crosses, then compare with the live subset. |
| PR-B | At most 32 pairs; the OPRA file ranges hold 34 weekdays vs 33 sessions (not reconciled) | Barely 30; 28 if weekends are split out | None if snapshots are 15:59 and 09:31 | No sd. MDE cannot be computed. |
| PR-C | 120 sessions | 120 for the forecast test | Risk. The implied-variance snapshot time is not fixed. W3 T-E used 10:00, which already contains the gap. | MDE: 2,072 sessions for $5 and 518 for $10 at sd $33.19 reproduce (6·σ²·(z)²/δ², 80% power). |
| PR-D | 14 events (32 on tape) | About 7 years at 4 a year | None | Descriptive only. |
| PR-E | 279 qualify of 1,997 (14.0%) | 30 forward qualifying sessions take about 43 weeks (X3: 30 weeks at 1-in-5) | None, but volume is not split-adjusted (15 of 279 qualify inside the 20 sessions after the two splits; adjusted count 268) | Measured sd of 60-min return is 181 bp (X3 assumed 150). MDE about 35 bp at α=0.05/3, not 29. |
| PR-F | 15 of 38 dates at 300+ minutes; 13 Webull-only; 9 at 370+ | 38 more dates at the 39.5% rate ((30-15)/0.395) | None | Holm over 8 with n=30: smallest detectable rank correlation is about 0.60. Published effects are far smaller. A null is certain. |

### (k) The DO items

| Item | Verdict |
|---|---|
| X1-1 stress row | PARTLY. Keep. Change the lift wording (C10). Cboe terms are UNVERIFIABLE. |
| X1-2 PRD precursor note | CONFIRMED, with the C07 and C08 numbers. |
| X1-4 event-day check | CONFIRMED. The cause is now known (M1). |
| X1-12 text and code | CONFIRMED (C25, C26). |
| X3-1 macd audit | PARTLY. Redefine the test (C37). |
| X3-2 retire dead books | PARTLY. Retire or redesign. The reason is the conjunction and the missing down leg (C40). |
| X3-3 recorder uptime | CONFIRMED. Use the 13 and 9 counts (C38). |
| X3-4 store HAR forecast | PARTLY. The evidence is for intraday RV (C41). Record-only is safe. |
| X3-14 MAE/MFE | PARTLY (C47). |
| X2-1 gate S4 | CONFIRMED (C51). |
| X2-2 preview and 2-lot test | CONFIRMED. The docs are silent (C53, C58). |
| X2-3 coverage | CONFIRMED. See M1 for the cause on 20-21 Oct. |
| X2-12 expiry policy | CONFIRMED. FAQ 10614 supports it. Applies only if an overnight arm is approved. |

---

## 3 Missed by the authors

| # | Finding | Evidence | Sev |
|---|---|---|---|
| M1 | The trading loop was down from Mon 19 Oct 16:02 ET to Thu 22 Oct 13:00 ET (about 2.9 days). This is the cause of the lost earnings window. | [V] account_snapshot has 0 rows on 20 and 21 Oct. chain_summary and signal_reading have none either. The bar files for 20 and 21 Oct have no "serve" records and were written 22 Oct 13:02 (file mtime): a backfill, not a live capture. No fill exists between 16 Oct and 23 Oct, so no position was exposed. X1 said the cause was unrecorded and called the stock path complete. | SAFETY (exposure only; no open position) |
| M2 | On stress days a large share of quotes fail the exit freshness limit. A long_term stop then holds. | [V] Rows with delta 0.25-0.45 and DTE 7-32. Share of quote_age_s above 30: 5 Nov 20.4% (p90 361 s); 9 Nov 16.1%; 6 Nov 8.8%; calm days 0.0-0.1%. Path: C24. Scope: long_term lots on paper; venue stops not armed. | SAFETY |
| M3 | The live up-cross edge is tied to the data-quality gate. 31 of 96 re-detected up-crosses have live rows. | C37. Fisher exact test of 24/31 vs 8/18 gives p of about 0.03. | STATISTICAL |
| M4 | The live record has no down signals from momentum or conviction (263 and 293 rows, all "up"). The dealer-gamma test is calls-only. | [V] signal_reading by direction; regime.py docstring: "no down leg". | STATISTICAL |
| M5 | SPY and QQQ 1-minute tapes are not on disk. Any plan that needs them must re-buy (about $2.48 per the ledger) or use the 24-session Webull bars. | C42. | REPORTING |
| M6 | Option-book completeness mixes sources. Before 28 Sep there are zero Webull rows. Strictly complete (370 or more minutes) is 9 dates. | C38. | REPORTING |
| M7 | The bars used for earnings do not show a LULD pause. In the recorded era there are 0 zero-volume 1-minute bars of 13,290. 28 sessions in 8 years had 5% or more in 10 minutes, which is LULD-band territory. The exit "cannot fire in a pause" case has never been tested live. | [V] bars scan; luldplan. | NONE |
| M8 | PR-E has a split artefact in its volume baseline. It also assumes an sd of 150 bp, but 181 is measured. | C45 table. | STATISTICAL |
| M9 | The Webull $2,000 test is NAV minus non-marginable positions "such as options". R1 reads float equity of about $2,000. A real account holding up to 63% of equity in long options (R21 allows $2,000 of $3,150) could fail the venue test while R1 passes. | [V] FAQ 657 text; config long_term_capital_dollars 2,000.0. Paper venue behaviour is NV. | DOC |
| M10 | S4 keeps writing a junk row daily, including Sat 14 and Sun 15 Nov (identical -$240 sums). | [V] DB rows for 11-14 and 11-15. | REPORTING |
| M11 | The tape has 4 undefined-price rows, all after hours. | [V] 2021-07-07 (3 rows) and 2021-10-26. No effect on regular-session results. | NONE |

---

## 4 Numbers that disagree between reports

| Item | Values | Right number |
|---|---|---|
| Sessions | X1 2,014 (300+ min) and 2,011 returns; I3 2,019 sessions and 2,018 returns; X3 "2,002" (ledger) | 2,019 sessions; 2,014 at 300+ minutes; 2,018 adjusted returns |
| Days at 5/7/10% | X1 311/146/55 (n=2,011); I3 142 + 173 = 315 at 5% | 315/149/57 on n=2,018 |
| 2020-09-01 volume ratio | Note 15.6x; X1 22.9x raw | 15.58x raw; 4.25x adjusted |
| Flags, 8x premarket | X1 8 (raw) and 7 (adjusted) in 1,992 sessions | 9 and 7 in 1,999 sessions |
| "10-day vol above its 250-day p80" lift | X1 1.82; R2 1.46; C4 1.13 | Definition-dependent. Do not cite as a control. |
| Option-book partitions | X1 and X3 44; X2 45 | 44 |
| Snapshots on 10-13 Nov | X2 39/90/87/44; X3 30 (10 Nov) and 32 (13 Nov) | Depends on hours and minutes; see C57 |
| news_item rows | X1 169,049; X3 169,046; now 169,054 | The table grows. Cite the date. |
| Overnight variance share | X1 38.6%; I3 38.4%; ledger 38.1% | 38.4% |
| macd_cross rows | X3 71 | 72 incl. 1 unresolved ("stale") |
| Earnings up share | X1 "47% in the note" | 40.6% (13 of 32) |
| Turbulence flags | R2 32; C4 32-33 | 32 (with n=32 after trimming the last 5 days) |

---

## 5 Recommendations that must change

1. **X1-2 / F41:** Replace "22.9x raw" with 15.6x. Replace "4.6x" with 4.25x. State that the 8x flag does not fire after adjustment. Keep the live feed on SKIP.
2. **X3-1 / PR-A:** Do not test only the grade. Re-detect all crosses from final bars and compare with the live subset. Treat the 76.5% up-cross rate as unexplained, not as an artifact. Keep it away from any trading rule.
3. **X3-14:** Drop the new recorder. Derive MAE and MFE from position_price_snapshot. Fix CLAUDE.md:796.
4. **X3-2:** Say why the books are dead: momentum has no down leg and G_neggamma needs it. A redesign needs a down leg.
5. **X1-4, X3-3, X2-3:** Merge into one task: loop uptime plus a per-session completeness report (Webull-only, 370 or more minutes). M1 is the evidence.
6. **X1 F9:** Count the days when a held lot's quote is older than 30 s, as a record-only metric. M2 is the evidence. The operator decides on any action.
7. **X2-1:** Gate S4. Label the 7 dates invalid. Say that rows continue each day, including weekends.
8. **R2-1:** SKIP stands. Change "no better than controls" to "no information beyond today's big move".
9. **X3 F1:** Mark SPY and QQQ tapes as "bought, not on disk".
10. **PR-E:** Adjust volume for the two splits. Use MDE 35 bp. State 43 weeks of forward accrual. Fix the unit of PR-A (sessions, not windows).
11. **PR-C:** Fix the implied-variance snapshot at the prior day's 15:59.
12. **X1-1:** Use the lift range 1.3 to 3.0. Cboe terms stay open.

---

## 6 NOT VERIFIED

- Cboe terms of use.
- Webull paper-venue multi-leg fills, closing rules and option level.
- Any Webull halt or trading-status field.
- TSLA Tier-1 status and the MWCB 15-minute and 15:25 details.
- Whether the OPRA cache holds 33 or 34 sessions (the 7 GB files were not scanned).
- X3's LEDGER-quoted results not opened: T01 (1,173 sessions), T05 and T10 counts.
- Paper full texts (abstracts only).
- Official TSLA closes (the Nasdaq-print tape only).
- X2 results for DTE above 3 days, W=20, and F13-F16.
- R2 FinRL claims outside turbulence.
- Why `view.accuracy` gating selects winning up-crosses.
- Whether R1's float equity is exactly $2,000.
- The IR release time on 21 Oct (the SEC acceptance time was used as an upper bound).

Process note. C4 wrote no file. All computing went through `python3 -I` on stdin and `sqlite3 -readonly`. One request to the SEC data host with the neutral header. No name, email or account id was sent.
