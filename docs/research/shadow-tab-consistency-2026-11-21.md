# Shadow tab: numbers that disagree (read-only audit)

Written Sat 21 Nov 2026, finished 21:31 ET. Page rendered and API read at 21:13 to 21:14 ET.
Question from the operator: "in the shadow i see lots of inconsistent data right".
Rule used: CLAUDE.md section 7 (stale data is visibly stale), section 5 (independent windows, 30 floor, "insufficient"), section 2 (unknown is not zero).

## 0. How this was done

| step | what | where |
|---|---|---|
| 1 | GET of 20 routes the Shadow tab reads (all 200 OK, 21:13 ET) | `scratchpad/shadow_audit/api_get/*.json` |
| 2 | Headless Chromium render of `http://127.0.0.1:8787/#shadow`, GET only, every other method aborted (none was tried) | `scratchpad/shadow_audit/shadow_tab.txt`, `shadow_tab.png`, `sections.json` |
| 3 | Read-only copy of the ledger (SQLite backup API, `mode=ro`, `query_only=ON`), plus a copy of `lab_events.jsonl` | `scratchpad/shadow_audit/ledger_copy.sqlite3`, `lab_events_copy.jsonl` |
| 4 | Code read on `base_tsla` (live, `c621dc5e`), `ll/p21-join` (`18cc8241`, wave 2) and `ll/p21-w3-page` (`fcdebd0b`, wave 3 part 1: P3-1 escaping, P3-2 live-tier stamp, P3-5 readiness text) | exports in `scratchpad/shadow_audit/{base,join,w3}/` |

`scratchpad` = `/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad`.
The market is closed (Saturday). Every "today" on the page is Sat 21 Nov, so the last session on screen is Fri 20 Nov.
I also re-ran the repo's own `compute_eligibility` and `demotion_verdict` on the ledger copy. They gave the same numbers as the page (opening_drive 107 trades / 24 independent; macd_rsi 1; long_term 17; signal_desk 0).
Nothing was written under `~/.trading-bot`. No `.env` was read. No pytest was run.

## 1. Count

24 inconsistencies found.

| status | count | items |
|---|---|---|
| Fixed by wave 2 (`ll/p21-join`) | 5 | S2, S4, S16, S17, S18 |
| Fixed by wave 3 (`ll/p21-w3-page`) | 1 | S19 |
| NOT FIXED BY ANY BRANCH | 18 | S1, S3, S5, S6, S7, S8, S9, S10, S11, S12, S13, S14, S15, S20, S21, S22, S23, S24 |

S4, S17, S18 and S19 are fixed as wording or labels only. The numbers under them stay. S5 heals by itself at the Monday 16:00 ET tuner pass (no branch is needed). Each row says so.
Wave 3 part 1 (`ll/p21-w3-page`) has three commits: P3-1 (escaping), P3-2 (live-tier stamp on the Switches page), P3-5 (readiness text). Only P3-5 touches this tab.
The other wave 3 branches (`ll/p21-w3-learn`, `-review`, `-schema`, `-money-a`) do not change any count the Shadow tab draws.

## 2. Table

"Page shows" is copied from the rendered text. "Truth" is from the ledger copy or the API. Line numbers are on `base_tsla` unless the row says otherwise.

| id | item | page shows | truth | cause | fixed by |
|---|---|---|---|---|---|
| S1 | "Own" W/L counts a strategy's refused picks | Glance table, All time, own: opening_drive `37W / 433L (470)`, macd_rsi `1W / 2L (3)`, THIS WEEK macd_rsi `0W / 2L`. Footnote: "What-if rows are never counted here". | Rows a risk rule allowed: opening_drive 119 resolved (27 W / 92 L), macd_rsi 2 (1 W / 1 L). 351 of the 470 opening_drive rows (R16 100, R17 278, R2 18, less unknowns) were refused. The macd_rsi `-$5` of 18 Nov was refused by R7. The same table in the "Top picks" section says "Includes 359 picks the risk rules refused". The all-trades section lists that same macd_rsi row as a what-if. | `_shadow_strategy_box` (`web/api.py:6567`) and `_shadow_pnl_window` (`web/api.py:6232`) never test `risk_allowed`. The promotion code does (`learning/tier_promotion.py:507`, "Finding #10"). Footnote text: `index.html:3078`. | **NOT FIXED.** Wave 2 (P-8) adds an outage-window clause to the footnote and keeps the sentence "What-if rows are never counted here". The table's counts do not change. |
| S2 | Glance table does not add up to the block under it | Table: 470 + 3 + 5 = 478 trades, 38 wins. Block: "All time 473 graded, 39 wins, net -$625.61". | Block = opening_drive 458 + macd_rsi 3 + mean_reversion 5 + strategy_space 7 = 473. Table keeps 12 opening_drive rows that resolved inside outage windows (470 vs 458) and does not have the removed strategy (7 rows, 5 wins). 478 - 12 + 7 = 473. | Table reads the box (all rows). Block reads `graded_by_signal`, which drops outage rows and still counted `strategy_space` (`web/api.py:6232-6250`). | **Wave 2** (P-8, `6ca06e67`; the UI-N24 row). The block stops counting `strategy_space` (466 / 34 wins) and prints "12 rows that resolved inside an outage window removed". The table's footnote says "every graded row". |
| S3 | Eight different opening_drive sample sizes, five win rates | Glance 470 rows, 37 W (7.9%). Top picks 458 rows, "8 of 33 non-overlapping holds" (24%), 9 unknown, 52 in outages. Earn-back "107 trade(s)", win rate 21.5%. Demotion "24 independent". Live-fill table "31", 32%. Box "last 28 d 5W / 9L", list 5 W / 11 L (30 d). Path table "66 lessons, 7 dropped; 5 tiered, 10 set aside". | Same strategy, different filters: all rows; all rows less outage rows; allowed rows less outage rows (107); independent windows (24 and 33); calibration windows (31 of 49 lots); closed trades in a trailing window. Only the allowed rows (119) are the strategy's own picks. | Seven readers, seven filters: `graded_by_signal`, `compute_eligibility` (`tier_promotion.py:544`), `demotion_verdict` (`parameter_tuner.py:796`), `calibrate`, `_shadow_strategy_box`. No label says which sample a figure uses. | **NOT FIXED.** Wave 2 (P-9) only relabels the live-fill table ("windows", "lots"). Proposed: one line under the glance table listing the filter of each figure, or one shared reader. |
| S4 | long_term: 9 "trades" beside 29 real trades | Glance: long_term `9` trades, `78%`, "insufficient: 9 of 30 trades". Path table `7/9`, net `$1,015.88`. | Ledger: 29 closed long_term round trips, 21 wins (strategy box `summary.all_time`, `/api/strategy_boxes`). The learner counts 9 windows over 16 lots, and "wins" means right on direction. | `calibrate` windows (`learning/calibration.py`), shown as trades by the glance table (`index.html:3236-3263`). The learner's gap (13 of 29 lessons dropped as degraded) is LEARN-2. | **Wave 2** (P-9, `445c6072`; the UI-N21 row): "9 of 30 windows right on direction (16 lots)". The numbers no longer pose as trades. The 9-of-29 gap stays. It needs his word (LEARN-2). |
| S5 | long_term independent trades: 17 and 18 in one panel | "Demotion verdicts, live": `long_term: review (17 independent trade(s))`. Below it: `long_term/long_term_target_dte: insufficient -- only 18 independent trade(s); needs 20` (same for take-profit and stop). | Two definitions. The live demotion already counts a trade only if its entry order filled (`filled_entry`, LEARN-3): 17. The proposals were written by the 20 Nov 16:00 ET pass under the old rule (every risk-allowed row): 18. I re-ran both: 17 now. | `strategy_outcomes_since_version` docstring (`tier_promotion.py:335-352`) says the break starts "Mon 23 Nov 16:00 ET", but the live code already uses the new definition. `strategy_parameter_proposal_history` keeps no definition version. The panel shows no date for a proposal. | **NOT FIXED by a branch.** It heals by itself at the Monday 16:00 ET pass: the new rows will be written under the filled-entry rule. Wave 2 (W2-LEARN, L-5 (a)) only adds the clause "N what-if row(s) had no filled entry order and are not counted" to the proposal reason (`parameter_tuner.py:599-615` on the join); it does not date the row. Proposed: print `recorded_at` on each proposal row and "live" beside the demotion line. |
| S6 | macd_rsi: 3 rows in some places, 1 in others | Box, Top picks and glance: 3 graded (1 W, 2 L; "3 of 30"). Demotion `1 independent`; proposals "only 1 independent trade(s); needs 20". | The parameter-version cut. macd_rsi is on version 2 since 18 Nov 14:19 ET (`strategy_parameter_version`). Of the 3 rows only the 20 Nov trade is after the cut and allowed (the 28 Oct win is before it; the 18 Nov row was refused by R7). | `compute_eligibility`/`strategy_outcomes_since_version` window (`tier_promotion.py:557-575`). The page does not say a window or a version exists. | **NOT FIXED.** Proposed: say "since the setting change of 18 Nov 14:19 ET" next to every "independent" count of a tuned strategy. |
| S7 | One strategy, three names; a removed strategy still listed | signal_desk (glance, boxes), `mean_reversion` (path table, live-fill table, "signal_desk 4" in "What it has learned"), "Pull-back (RSI)" (Top picks). Top picks still lists `strategy_space (removed 12 Nov 2026, history)` with 7 rows. Proposals panel hides it ("2 old row(s) ... strategy_space 2"). | They are the same five rows of 18 Sep (signal tag `mean_reversion`, path `mean_reversion`, desk strategy `signal_desk`). `strategy_space` was removed on 12 Nov. | Three display maps: `STRATEGY_TAGS` (`learning/tier_promotion.py:86`), the path key in `calibrate`, and the label map `"mean_reversion": "Pull-back (RSI)"` with `_REMOVED_SIGNALS` (`web/api.py:6044-6049`). | **NOT FIXED.** Wave 2 only removes `strategy_space` from the block (S2). The Top picks row stays (labelled). Proposed: show the strategy name first and the signal tag in brackets everywhere. |
| S8 | Strategy Lab row: NET and TRADES disagree with EQUITY | `K0946_call_hold30m`: 21 trades, NET `-$63.64`, OPEN 0, EQUITY `$5,111.27` (start capital $5,000). 12 of the 21 books that traded show a gap. Largest gap `+$174.91`. | I summed the 22 `close` events of this book in `lab_events.jsonl`: `+$111.25`; equity = 5000 + 111.25 = 5,111.25, within 2 cents of the page (5,111.27). NET leaves out the first trade (15 Sep, `+$174.91`). That trade is not `usable_for_learning` (it was opened at a degraded capability level or with no recorded level). | `trades` and `net` come from `book.metrics()`, which counts only `taken_while_healthy` (`lab.py:1896-1907`, `:1930`). `equity` is the whole portfolio (`lab.py:1871`). Both are served side by side (`web/api.py:13896-13898`). | **NOT FIXED.** No branch changes `lab.py` or the row. Proposed: add the excluded trades and their net to the row ("21 judged + 1 outage trade") or show equity over the same trades. |
| S9 | Lab: two units of "trade" in one row | Header "568 traded, 482 exited". Row `A_short`: TRADES 37, text "36 traded, 26 exited". The TRADES column adds up to 436. | `trades` counts closed trades judged healthy. `traded` and `exited` count cycles: a cycle that opens a trade records "traded" once, even for two entries, and a cycle that both opens and closes records only "traded". | `StrategyLab.run_cycle` (`shadow_learning/research/lab.py:2433-2438`) against `metrics` (`lab.py:1896`). | **NOT FIXED.** No branch touches `lab.py` or the row text. Proposed: say "cycles" in the text or drop it from the row. |
| S10 | "11 rows left out" | "11 row(s) left out because their outcome fell in a window when the bot could not act (6 window(s) in view)". | On this tab only 2 rows are left out (the 18 Nov opening_drive what-ifs). The other 9 are long_term what-ifs, shown on the Paper tab. `/api/all_trades` `degraded.excluded_rows` is the total of both tabs. | `allTradesHtml` prints `dg.excluded_rows` on both tabs (`index.html:5808`). | **NOT FIXED.** Same code on wave 2 and wave 3. Proposed: sum `excluded_degraded` of the strategies drawn on that tab. |
| S11 | What-if header contradicts the rows under it | opening_drive 11-20: "14 row(s) ... 3 independent · 2 win(s), 1 loss(es) · net $113.00" above 13 listed lines (14 rows; one line is "x2"). 10 lines are marked WIN, 3 LOSS. The lines add to $1,454. | The header counts 3 independent hold windows (2 won, 1 lost, +$113). The list shows every row. The caption says so, but the header sits right above the list. | `atDayHtml` (`index.html`, all-trades block) and `counts.independent_*` (`trades_view.py`). | **NOT FIXED.** Proposed: print "3 independent windows of 14 rows" and put the rows' own win count beside it. |
| S12 | Earn-back: "107 trade(s) over 47 trading day(s)" | Panel text as quoted. | The 107 trades happened on 15 trading days (17 Sep to 29 Oct). 47 is the number of trading days since the window started (17 Sep to today). The strategy has traded on none of the last 23 days. | `trading_days = _trading_days_elapsed(window_start, today)` (`tier_promotion.py:598`), printed as "over N trading days" (`index.html:5671`). | **NOT FIXED.** Same text on wave 2 and 3. Proposed: "107 trades on 15 days; 47 trading days since 17 Sep". |
| S13 | TSLA MACD/RSI panel says "no signal today" for a day that had signals | Header "Read 21:14:13 ET for market date 2026-11-20". Then "Signals today: No signal today.", "Paper fills today ... none", "No closed bar has been read today". The learned table directly under it lists 10 signals of 20 Nov and 2 closed shadow trades. The all-trades section lists 6 blocked MACD/RSI signals and 1 shadow trade for 20 Nov. | API `session_date` is 20 Nov; `signals`, `recent_bars` and `traded.rows` are `[]`. The view passes the last session (`day`) to the provider, but `_macd_rsi_tsla_view` uses `day` only for the fills. Signals and bars come from `/api/macd_rsi` `rows`, which is the calendar-today list (Saturday: empty). Shows on weekends, holidays and before the open. | `_macd_rsi_tsla_view` (`web/api.py:5284`, `:5329`) and `web/macd_rsi_watch_view.py:427-452`. Text: `index.html:8408`. | **NOT FIXED.** The UI-N11 row (G1) only labelled the pre-open look. Wave 2 (P-7, P-15) and wave 3 keep the same lists and the same text. Proposed: read the signal and bar rows for `day` (`session_date`), or print "no signal on Sat 21 Nov (market closed); the last session, 20 Nov, had N". |
| S14 | Two "closed shadow trades" of macd_rsi that are not the same records | TSLA panel: "Closed shadow trades 2" (`+18.6 bp`, `-134.2 bp`). Box: macd_rsi "Last 7 d 0W / 2L" (`-$15`, `-$5`). | The panel is the second profile `learned_15m` (basis points, 15-minute bars). The box is the 5-minute rule (dollars). Different trades. | Two records under one strategy name; neither says it is not the other. | **NOT FIXED.** Proposed: name the profile in the box line and in the all-trades block. |
| S15 | The same trade has two times | macd_rsi `TSLA261127C00390000`: box "last own trade 11-20 13:12 ET", Top picks "Last graded 11-20 13:12 ET". All-trades row, "Sources" and the Top picks footer: `12:12 ET`. Same for the 18 Nov R7 row: all-trades `14:37 ET`, box `15:37 ET`. | 12:12 (14:37) is the entry (`cycle_at`), 13:12 (15:37) is the exit (`exit_at`); a 1 hour hold. | Box and Top picks use the exit time; the all-trades block uses the entry (`cycle_at`). No label says which. | **NOT FIXED.** Proposed: say "entry" or "exit" in each time label. |
| S16 | A blocked signal that names a contract, with a shadow trade on the same contract | All-trades 20 Nov, blocked signals: `12:10 ET TSLA261127C00390000 ... no-contract (min_dte 5 ...)`. Same contract has the `-$15` shadow trade at 12:12. | One signal, counted twice. | `_blocked_block` read the bar's last word only. | **Wave 2**: `87e3a59d` (W2-RECORDS R-1, S-C8) adds `_has_shadow_row` to `trades_view._blocked_block`, so a bar whose contract has a macd_rsi prediction row inside its window is not listed as blocked. W2-PAGE P-7 (`74a2577b`) does the same on the MACD/RSI page. |
| S17 | Path table: "wins" with a positive net and none | `mean_reversion 0/1 ... $228.67`; `opening_drive 10/31 ... -$471.56`; `long_term 7/9 ... +$1,015.88`. | "W" is "right on direction", not money. A trade can be right and lose after costs. | Column header "W/N" (`index.html:890`). | **Wave 2** (P-9): header "Right on direction"; "3 of 4 windows right on direction". |
| S18 | Readiness: the Wilson bound's label and trial count | "Wilson 95% low 31.6% (margin 2.3 pts)"; the API served `n_trials: 1`. | The bound is computed on the promotion gate's trial count (16 paths), so z is wider than 95%. | `_readiness_view` (`web/api.py`, `n_trials=1`). | **Wave 2** (P-10 `838cd23a`, W3 `d27f8023`): one row "Wilson low bound (z = 2.948, widened for 16 configurations)" and "Configurations counted". |
| S19 | Readiness: the money base | "Maximum drawdown 48.5% beyond the 30% limit"; note "judged against the $1,000.00 float". The Float panel on the Paper tab says $2,000. | The drawdown is measured on the $1,000 capital setting. The float in force is $2,000. The note called the setting "the float". | `_readiness_view` note (`web/api.py:~3222`, base). | **Wave 3 part 1** (P3-5, `fcdebd0b`): the note says "measured against the $1,000.00 capital setting. The float in force is $2,000.00; this check does not use it." Text only. The 48.5% does not change. |
| S20 | Friday readings with no date, after the close | Strategy box macd_rsi Potential: "no signal: outside the entry window ... bar closed 16:00:00 ET" (the API says that bar is 105,161 s = 29 h old). TSLA panel "Pre-market look": "last 365.51 at 09:20:00 ET (-2.38% from the previous close)", "watcher cycle 09:26:19 ET". | Both are Friday 20 Nov readings. Only the box adds "the market is closed today". CLAUDE.md section 7: stale data is always visibly stale. | `index.html:5409` prints `etTime(e.closes_at)` with no date or age; the pre-market look has no date in its text (its own `now` is 20 Nov 09:21). | **NOT FIXED.** Same code on wave 2 and 3. Proposed: add the date or the age (`age_s` is already served). |
| S21 | "above" that is below | Strategy box, signal_desk Potential: `see "What it ranked this cycle" above for the desk's full per-signal reads`. | That section is lower on the tab (after "Top picks" and "Strategy lab"). | `index.html:5487` (`:5671` on the join, `:5682` on wave 3). | **NOT FIXED.** Proposed: say "below". |
| S22 | A raw UTC time among Eastern times | "What it has learned": "80 observation(s) recorded · last updated 2026-11-20T20:46:19.352287+00:00". Every other time on the tab is `HH:MM ET`. | 20:46 UTC is 15:46 ET. CLAUDE.md section 1: the market's clock is Eastern; every stamp is shown with its zone. | `index.html:1752` prints `lr.updated_at` unformatted. | **NOT FIXED.** Same line on wave 2 (`:1796`) and wave 3. Proposed: `etStamp(lr.updated_at)`. |
| S23 | Money sign written two ways | Earn-back: "avg P&L $-17.68" and "average P&L $-17.68 is below the $0.00 floor". Everywhere else: `-$15.00`. | Same kind of number. | JS `'$'+d.avg_pnl_dollars.toFixed(2)` (`index.html:~5672`) and `f"${avg_pnl:,.2f}"` (`learning/tier_promotion.py:611`). | **NOT FIXED.** Cosmetic. Proposed: use the page's `money()` helper and a signed format in the reason text. |
| S24 | Three net-profit figures for the live account | Path table NET: -$471.56 + $228.67 + $5.88 + $1,015.88 = $778.87. Readiness "Net after costs $696.15" (76 trips). Header strip "ALL TIME: 96 CLOSED +$1280.57". | Three populations: the calibrator's 70 lots (a different cut; its degraded lessons are dropped), the 76 trips that a usable reflection vouches for, and all 96 ledger trips (the simulator trade is held apart). The readiness note explains 76 against 96. Nothing explains the path table against the readiness figure ($82.72 apart). | `calibrate` `path_performance` (`learning/calibration.py`), `_readiness_view` (`web/api.py`), `/api/pnl`. | **NOT FIXED.** Wave 2 (P-9) signs the dropped lessons' money (`+$723.26`) but does not reconcile the two sums. Proposed: one line under the path table: "these 70 lots, $778.87; the readiness verdict uses 76 trips, $696.15; the ledger has 96, $1,280.57". |

## 3. Details

### S1 and S3: what the glance table counts

The ledger has 519 `opening_drive` rows in `shadow_prediction`, all resolved.

| rows | count | W | L | unknown | note |
|---|---|---|---|---|---|
| `risk_allowed = 1` | 123 | 27 | 92 | 4 | the strategy's own picks (15 trading days, 17 Sep to 29 Oct) |
| `risk_allowed = 0` (R16 100, R17 278, R2 18) | 396 | 10 | 341 | 45 | refused picks (what-ifs) |
| all | 519 | 37 | 433 | 49 | 37 + 433 = 470 = the glance cell |

Query: `select signal, risk_allowed, resolution, count(*) from shadow_prediction ... group by 1,2,3` on the ledger copy.
`compute_eligibility` (the promotion code) drops the refused rows and the outage rows: 107 (23 W / 84 L). This is the earn-back panel.
So the page is not wrong in each place. It uses a different rule in each place and never names the rule.

### S2: why 478 and 473

Table (box summaries): 470 + 3 + 5 = 478. Block (`/api/shadow_pnl.all_time`): 458 + 3 + 5 + 7 = 473.
The 12 rows are opening_drive rows that resolved inside an outage window: 470 - 458 (33 W + 425 L = 458; the ledger has 37 W + 433 L = 470).
Wave 2 (P-8) prints both causes on the page, so after it the pair reads: table 478, block 466 (473 - 7), difference 12 = "outage rows removed". I checked this on the numbers; I did not run the join page.

### S4 and S5: long_term on the Shadow tab

long_term is a paper strategy. The strategy-box code says it is never drawn here. The Shadow tab still shows it in three places (live-fill table, demotion list, three proposal rows) with three numbers (9, 17, 18). The Paper tab shows 29.
The 29 on the Paper tab (21 W) comes from the real ledger. `compute_eligibility('long_term')` on the copy gives 29 trades, 16 W / 13 L (modelled P&L of the prediction rows). Neither number appears on the Shadow tab.

### S8: the Strategy Lab row (checked against the journal)

`K0946_call_hold30m` has 22 `close` events. Their nets add to `+$111.25`.
Page: 21 trades, NET `-$63.64` (= 111.25 - 174.91), EQUITY `$5,111.27`.
The excluded trade is the first one (15 Sep, `TSLA260923C00367500`, `+$174.91`, target). `metrics()` counts only `taken_while_healthy()`, the trades with `usable_for_learning` (`lab.py:1930-1945`; CLAUDE.md section 5: degraded periods are excluded). The book's cash and equity still contain that trade.
Gap per book (equity - 5000 - net): the nine older and wallavoid books (A, C, C_inv, D, D_inv, H, B, K_wallavoid, K_wallavoid_inv) 0; K1230_call_dte1_7 `-76.08`; K0946_put `+19.91`; K0946_call_hold30m and K0946_call `+174.91`; K0946_call_hold3h `+169.91`; K1230_call `-70.09`; K1430_put `+29.92`; K1430_call `-80.09`; K1100_call `+84.91`; K1100_call_delta15 `+42.91`; K1100_call_delta50 `+134.90`; K1230_call_dte22_45 `-65.09`.

### S13: the MACD/RSI panel

API (`/api/watch_macd_rsi?symbol=all`, TSLA): `session_date "2026-11-20"`, `market_open_today false`, `signals []`, `recent_bars []`, `traded.rows []`, `traded.params.window "no session today"`, `live.cycle_at 2026-11-20T09:26:19`.
The page prints the date 20 Nov in the header and "today" under each table. The header is the last session. The tables are Saturday's, so they are empty.
The learned table (from the same payload, key `learned`) is for 20 Nov, so it is full. This is why the same panel says both "no signal" and lists 10 signals.

## 4. Checked and consistent (so you need not look again)

- Header "42 live-fill trades graded, across 4 paths" = 31 + 1 + 1 + 9.
- All-trades day headers: 20 Nov 1 + 119 + 6; 19 Nov 370 + 4; 18 Nov 99 + 1 (opening_drive 98 + 2 left out = 100 refusals written). 119 = 14 + 105.
- Day blocks of what-ifs match the ledger: below-bar rows 182 + 28 + 3 + 2 = 215 = 105 + 110; confidence refusals on 11-18/19/20: 100 / 260 / 14.
- Exit arms: better + worse + same equals lots for all 8 arms (47, 47, 44, 48, 37, 38, 38, 36). "Fired" equals better + worse.
- "What it has learned": 80 observations = 100 graded lessons - 20 dropped as degraded (7 opening_drive + 13 long_term).
- Top picks ages: 64 days / 1545 h (Pull-back); 563 h 35 min (opening_drive; one hour longer than 23 days 10 h 36 min because the clock went back on 1 Nov, so the page is right).
- Strategy box windows: macd_rsi 28 d `1W / 2L` equals its list; opening_drive 28 d `5W / 9L` and 30-day list `5 W / 11 L` differ by the two 23 Oct trades (28 vs 30 days; the box says so).
- Feature catalogue: 4 live + 6 built/off/record-only + 1 not built = 11 rows.
- Lab: 27 rows, 21 with trades. Per-row `-$` signs are present (UI-N1 is fixed on the live page).
- Earn-back 107 = 119 allowed rows - 12 outage rows (reproduced with `compute_eligibility`).

## 5. Other things seen (not number conflicts)

- Weekend host sleep. 20 `STAGE_ERROR` refusal rows were written since Friday's close (18 on Sat 21 Nov). The newest says `host_sleep_gap: the host slept 209s between cycles`. The all-trades "Sources" line therefore says refusals are "newest 11-21 16:01 ET (5h old)" while every other source says "1d old". This is a real record, not a page fault. It can look like a refusal on a closed day.
- "What-if rows open today: not read" is correct on a Saturday (no row for today). It is not a zero.
- After wave 2 the tab shows two trial counts: Lab "N = 86 configurations ever evaluated" and readiness "Configurations counted 16". They count different things (lab books against the desk's paths; the wave 2 test says the readiness count is deliberately not the lab's). Watch that the operator does not read them as one number.

- Wave 2 (P-16) adds a line on the Shadow tab that says how old its figures are (`tab-age-shadow`). It does not change any number.

## 6. Method limits

- I did not run the wave 2 or wave 3 page. Their status is from the code on the branches (`git show`) and from each group's hand-off (`~/tbot-wt/p21-w2-page/HANDOFF.md`). For S2 I checked the numbers by hand: 470 + 3 + 5 = 478, 458 + 3 + 5 + 7 = 473, difference 5 = 12 outage rows - 7 removed.
- The page was rendered once (21:14 ET). Every figure is the Saturday state.
- The 18 not-fixed items are findings about display. I changed no code and no setting.
