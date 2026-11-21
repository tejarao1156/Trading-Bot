# Plan for the evening of Fri 20 Nov 2026

**Version 1, 20 Nov 2026, 14:19 ET.** Written during market hours as a plan only: nothing in it is built before 16:05
ET. His words, 14:18:05 ET: "cna you add all into the build file or plan so that we can start once market closes".
Phase A is already authorised (his words of 10:23:57, 10:40:24, 11:54:39 and 13:09:22 ET; `docs/BUILD-STATUS.md`).
Phase B and the research start at 16:05 on his "go". **Held at 14:30:02 ET by his words "once done let me know dont start building": no phase B or C item starts until his next word.** Phase C waits for his word on each item; a bare "go" takes each
item's silent result. Sections 0-6 below hold the detail of every row.

<!-- LIVE-STATUS:START -->
**Last ping:** 2026-11-20 22:02:33 ET · **Live bot:** up (PID 62059) · **Laptop:** **on battery**, 41% · **Load:** 3.6 · **Test processes:** 0 · **Free disk:** 132 GB · **Free swap:** 0.7 GB

**Tonight: 87% complete, ETA 22:40 ET** (% and ETA are estimates: time used against each step's planned time; a running step shows at most 95% until it is done)

| # | Step | Status | % complete | ETA (ET) | Agent activity | Note |
|---|---|---|---|---|---|---|
| 4 | 3 refuters on the 69 new gaps (paper+data+operations; learning+rules; in-session page) | running | 52% | 22:19 | — | each gap kept only with evidence |
| 10 | Monday 23 Nov plan: carry every open row, tonight's findings, the gap hunt | running | 17% | 22:35 | — | master row 28 |
| 5 | Confirmed gaps into the plan (rows), each with a check for later | waiting | 0% | 22:34 | — | master rows 35, 36 |
| 11 | Commit tonight's docs (plans, record, gap register, audits) | waiting | 0% | 22:40 | — | docs only |
| 12 | Build group A: dashboard fixes (UI-N1 to UI-N24 'B' rows; rows 8, 9; N24 texts) | go needed | — | — | — | tests first, review, verifier; about 4 h with B, C in parallel |
| 13 | Build group B: record-only lines (row 10: L-C6, L-C7, S-C2/3/4/7/8, F-S8) | go needed | — | — | — | parallel with A |
| 14 | Build group C: Sell slice 2 (row 29) and the bounded post-pass wait (row 12, F-L1b) | go needed | — | — | — | money path: full gates |
| 15 | Build group D: follow-ups (rows 7, 11, 30, 31, 44, 45, 50, 55) | go needed | — | — | — | parallel |
| 16 | Join, full suite, merge, one restart while flat (after groups A-D) | go needed | — | — | — | about 3 h after the groups |
| 17 | Research rows: 14 (F-R1..F-R7, F-19a, F-L2), 47, 53, UI-N19, UI-N21, UI-N24 | go needed | — | — | — | read-only |
| 18 | Decide: 16 entry on a fresh quote (advice yes), 17 gate-first picker (yes, shadow first), 18 no opposite-side lot (yes), 19 held read through a pause (yes) | your word | — | — | — | paper changes need your word |
| 19 | Decide: 20 $500 cap + $1,000 capital (shadow first), 21 F-N4 (research a 3rd design), 46 R6 tied to take-profit, 49 the stale-price Sell path | your word | — | — | — |  |
| 20 | Decide: D1 daily step with no floor (a) or weekly with a floor (b) (advice a), D2-D7, Q2 item 30 | your word | — | — | — | the daily review process |
| 21 | Decide: Q4 VIX (advice TSLA's own volatility), UI-N15 float $1,000 vs $2,000, rows 24, 25, 34, 40, 41, 52, the open Q's | your word | — | — | — |  |
| 22 | Your action: plug in the laptop (on battery); before Monday 06:00 at the latest | your action | — | — | — | the bot misses the session if the Mac sleeps |
| 23 | Your action: Q1 .env line TBOT_STANDBY_PYTH=0; Q6 install the nightly loop; F-OPS1 ledger copy agent; Q17 alerts | your action | — | — | — | I give the exact commands |
| 24 | Your action: rows 42 (uninstall ngrok, cloudflared) and 43 (disable the Antigravity extension) | your action | — | — | — |  |
| 9 | After-action review of today: 6 lessons in docs/LESSONS.md (2 fixes applied, 4 proposed) | done | 100% | done 21:55 | — | master row 27 |
| 8 | Validation rows for Monday: Sell click to fill, warm p90 age, late cycles, no ETF request, fetched/carried; re-point the 19 Nov go-live rows | done | 100% | done 21:55 | — | V19-boot, V19-same-day pass on tonight; V20-sell/warm/late/no-etf added for Monday; master rows 26, 51 |
| 6 | Browser check of the live dashboard (GET only): 86 of 86 panels, 0 script errors, 0 non-GET; N6, N7 texts seen | done | 100% | done 21:52 | — | one open point: "PAGE NOT CURRENT" on the header (a refresh over 20 s while 3 refuters read the API); re-render after them |
| 7 | Re-check of the 21 'fixed tonight' gaps: all commits live; 11 by the suite, 3 seen tonight, 7 need Monday's session | done | 100% | done 21:52 | — | gap register updated |
| 3 | Today's rule review in the repo: docs/rules-daily/2026-11-20.md (+ folder); its 5 new gaps are master row 57 | done | 100% | done 21:45 | — | master rows 6, 39, 57 |
| 1 | Gap hunt, 6 areas: 69 new gaps (paper 6, data 11, learning 12, in-session page 17, operations 10, rules 13) | done | 100% | done 21:44 | — | master rows 35, 47 |
| 2 | Restart the helpers: plan box (refreshes VS Code each minute), validation board loops | done | 100% | done 21:44 | — | plan box each minute; both board loops; heavy test checks wait for mains power (the stale 18 Nov marker that blocked them is moved aside) |
| 25 | Go-live: restart onto 32c4ed56 (PID 62059); boot 0 Traceback, 0 ERROR; fast lane ON; watcher TSLA only | done | 100% | done 21:33 | — |  |
| 26 | Blue-green check on 8799: 2 cycles, Webull armed, replay ok, 16/16 endpoints | done | 100% | done 21:31 | — |  |
| 27 | Fast-forward base_tsla to 32c4ed56 (live docs moved into one commit, byte-checked) | done | 100% | done 21:30 | — |  |
| 28 | Docs-reading tests on 32c4ed56: 3,392 passed | done | 100% | done 21:28 | — |  |
| 29 | Rollback branch ll/n-rollback-1120 (proofs A, B) and ledger backup (integrity ok) | done | 100% | done 21:23 | — |  |
| 30 | Full suite on the join head: 19,817 passed, 1 test-environment failure (row 55) | done | 100% | done 17:01 | — |  |
| 31 | Live dashboard audit: 86 panels; 20 new issues (UI-N1..N20) + 4 from your panel (UI-N21..N24) | done | 100% | done 16:55 | — |  |
| 35 | Daily-review-process report: refuted, corrected, 30 of 30 corrections checked | done | 100% | done 15:03 | — |  |
| 32 | Validation: every item of every source in the plan (1 missing found, added) | done | 100% | done 14:46 | — |  |
| 33 | Gap register 18-20 Nov (181) and transcript check (82 asks, 29 promises) | done | 100% | done 14:44 | — |  |
| 34 | Join verifier: VERIFIED WITH NOTES; F1, F2 fixed | done | 100% | done 14:37 | — |  |
| 38 | 19 Nov rule review: docs/rules-daily/2026-11-19.md (14 gaps, 14 code items) | done | 100% | done 14:16 | — |  |
| 36 | G-chain joined without N4 (N4 cut after 2 fix rounds: F-N4) | done | 100% | done 13:59 | — |  |
| 37 | G-loop, G-page, G-spy, G-exit verified and joined; CLAUDE.md entries | done | 100% | done 12:39 | — |  |
| 39 | Five groups built, reviewed, fixed (10:28-11:20) | done | 100% | done 11:20 | — |  |
<!-- LIVE-STATUS:END -->

## Build order after the close (master table)

Rows keep their numbers; the table is in order of execution, done rows at the bottom. The live box at the top has % and ETA.

| # | Phase | Item | Detail | Needs | Starts (ET) | Status |
|---|---|---|---|---|---|---|
| | | **Now and next tonight (in order)** | | | | |
| 38 | A | **Paper-loss watch while the halts are off** (my promise of 18 Nov 12:41:21, lost from the 19 and 20 Nov plans; found by the transcript check): at every hourly review and at 16:08, run `TBOT_V_DATE=<today> python3 ~/tbot-wt/check_v_rows.py v19_money`; if the day's loss passes $300 or `long_term` reaches 5 entries, one chat line to you; the same line goes into section 1 of every `docs/rules-daily/<date>.md`. Read-only | completeness check M1 | — | resumed 14:43 (today: +$569.21, 6 closed, 7 buys: 5-entry line passed) | running daily. 20 Nov close: +$768.94, 8 entries (the 5-entry line passed; 7 on 19 Nov); lowest marked equity -$102.55; no halt |
| | | **On your go: build order** (groups A: 8, 9; B: 10, 57; C: 29, 12; D: 7, 11, 30, 31, 44, 45, 50, 55; then research rows) | | | | |
| 59 | B/C/R | The 56 confirmed gaps of the gap hunt, plus UI-N25 (the page says "PAGE NOT CURRENT" after a slow refresh): one row each in `docs/research/gap-hunt-2026-11-20/summary-table.md`. Time-sensitive: RULES-8 (bar session hours hard-coded; Fri 27 Nov closes 13:00) and DATA-4 (the macro calendar ends at the 10 Dec CPI). Decisions for you: PAPER-2 (no resting stop at Webull), OPS-5 (auto-start after a reboot against FileVault), OPS-8 (firewall), OPS-4 (an off-disk copy), DATA-5 | gap hunt | your go (B), your word (C) | Monday | to do |
| 8 | B | F-UI1 fee label, F-UI2 hide the two old `strategy_space` proposal rows, F-UI3 board columns | section 4 | — | 16:05 on go | to do |
| 9 | B | N24: the DEAD FEED and MACD/RSI page texts (brief first) | section 4 | — | 16:05 on go | to do |
| 10 | B | Record-only lines: L-C6 (the reason for each manual Sell), L-C7 (the effective R6 spread line at boot and on `/api/switches`), S-C2 (why a what-if recorder wrote nothing), S-C3 (no 400-character cut in stage text), S-C7 (why each desk signal is silent), S-C8 (a MACD/RSI signal counted once), S-C4 (the review's what-if table by move and side), F-S8 (the Sell attempt's own time) | sections 4 and 6 | — | 16:05 on go | to do |
| 57 | B | RD20-1 to RD20-5 from the 20 Nov rule review (record and report only): count paper lots by non-overlapping windows (8 called independent, 5 are); list lots with no cost breakdown (3 of 15); a per-lot excursion table; the quote age and stamp in the entry order's meta (touches the paper order meta: review and verifier); the Postgres mirror's failure windows in the daily record | `docs/rules-daily/2026-11-20.md` section 4a | — | 16:05 on go | to do |
| 29 | B | N16 slice 2: `mark_expired`, the stale-request cleanup, the reconcile-skip rule R (a stale pending Sell row can sell a later re-buy of the same contract) | section 7 | — | 16:05 on go | to do |
| 12 | B | F-L1b: bound the Sell lane's post-pass wait for the write lock (money path: review, verifier, suite) | section 4 | — | 16:05 on go | to do |
| 7 | B | F-19b: item 19's test gaps (mutant M18, a weak test name) | section 4 | test only | 16:05 on go | to do |
| 11 | B | F-SW1: StockTwits off, with the reason in code (CLAUDE.md section 8) | LF-2's silent result: off unless you say keep | — | 16:05 on go | to do |
| 30 | B | Join verifier's and group verifiers' follow-ups: `/api/positions` says "unknown" when the pending-Sell read fails (G-spy N-4); a TSLA-only symbol list on the watcher's bar lane (G-spy N-1); the E7, E10, E12 limits of the Sell lane (G-exit) as a brief | join notes | — | 16:05 on go | to do |
| 31 | B | N2b and the loop brief's follow-ups (the tail on its own thread; pre-tick reads and the held-watch tick that can still hang); N13 follow-ups (remove the 12 inert per-symbol dials; data-coverage W3; the web report's stale-flag rule) | section 7 | — | 16:05 on go | to do |
| 44 | B | Friday builds from 19 Nov section 10.3 that lost their row: N22's readers (gap audit rank 4); a record-only log of lost warm batches (rank 7); own-trade window counts (rank 10a); measure `reasoning_tokens` for the daily review's reply cap (rank 11); the page poll and route caches (rank 19); red notes in the cycle table (GA-B1); PD-2 (record of big fast moves: section 3 says no word is needed) | completeness check L4 | — | 16:05 on go | to do |
| 45 | B | Gaps with no row: GA-B13 (the order host timed out 10 times at night), GA-B14/B25 (the suite runs with the halts on and one request in flight: a canary test per area), GA-AC1 (`docs/BUILD-STATUS.md` stale since 19 Nov), GA-C4 (docs say stop 0.25 and 2 fires; live is 0.20 and 10), GA-C22 (report break-even and the manual-sale net each night), GA-C17 (exit spread 1.8 times the entry spread: report), GA-D10 (the tuner's targets use winners' medians), GA-D22 (what-if P&L carries no fees: 369 of 369 rows), GA-D17 / UI-17 (an all-unclear daily-review panel reads as NOT_TOO_STRICT: unknown read as no), GA-C13 (gain shown on the mark, not the bid), the council writes no board (ran 00:01; the paid file is 0 bytes), the candidate-test chain has no start (R9), PG-P11 (an undated-gap path in `cadence._gap_view`), the N16 slice-1 limits E6, E8, E11 (accept or fix), the review notes S4, S10, S12, L4, L7, L8, the config.py comment that still names SPY and QQQ (join verifier), R-B12/R-B13 (two after-close reports with no independent check) | gap register "open, not in plan"; completeness check M6 | — | 16:05 on go | to do |
| 50 | B | PD-5: mask the sealed TSLA tape year (after 2025-09-16) in every study's loader, by code (lesson of 19 Nov) | gap register PARTLY, section 3 | — | 16:05 on go | to do |
| 55 | B | Test-environment flake found by tonight's suite: `tests/test_rehearse_open_script.py::test_the_default_fixtures_and_out_folders` fails when HOME sits under `/tmp` (macOS resolves it to `/private/tmp`, so `ns.out` and `ns.fixtures / "out"` differ); it passes alone with a resolved HOME (76 passed). Make the test compare resolved paths | suite on 316fca0a, shard 2 | — | 16:05 on go | to do |
| 14 | R | Research, report first, no code: F-R1 (silent desk signals), F-R2 (STALE chip at 16:10), F-R3 (shadow trades with good data), F-R4 (news latency), F-R5 (continuation test), F-R7 (Tesla-SpaceX merger: R17 calendar, the TSLA literals, the non-standard-root refusal), F-19a (37% of desk what-ifs lost to drive rows), F-L2 (the Sell pass length), a refuter on the 19 Nov rule review's claims (L-C1, L-C3) | sections 4 and 6 | — | 16:05 on go | to do |
| 47 | R | Five gaps of unknown status, each with what settles it (gap register): the 126 s cycle gap of 19 Nov 11:06 (the files disagree on the measure); the cost of the 9b priority pass; the two validation boards disagreeing at one minute; test groups that run only after 16:05 (V2, V5-V8, J22) | gap register | — | after 16:05 | to do |
| 53 | R | GR-5: `long_term_prediction.risk_allowed` changed meaning at the 19 Nov restart (R7 is off for real-tier `long_term` buys), and `long_term` became same-day: every reader of `long_term` outcomes (tier promotion, the council inputs, the daily review DR-6a) must treat 19 Nov 2026 as a break, per CLAUDE.md. Check each reader and say which do | gap register GR-5 (found missing by the validation at 14:46) | — | 16:05 on go | to do |
| 33 | R | Every other carried item, one row each, with its owner: section 7 (from the 19 Nov plan, section 6) | section 7 | — | 16:05 on go | to do |
| | | **Your word (decisions)** | | | | |
| 16 | C | L-C1 + L-C2: price a `long_term` entry off a fresh read of the picked contract, re-send once on a cancel | 24 of 34 warm-band entries cancelled on 19-20 Nov. Advice: yes. Silent: not built | **your word** | — | waiting |
| 17 | C | L-C3: gate-first picker (R6, R9, R14, R15, R21 before ranking) | 287 of 302 cycles refused the one pick. Advice: yes, measured in shadow first (it buys more, not better). Silent: not built | **your word** | — | waiting |
| 18 | C | L-C4: no opposite-side lot while one is held | Advice: yes. Silent: not built | **your word** | — | waiting |
| 19 | C | L-C8 / Q11: the held read keeps working through a timeout-only pause | Advice: yes. Silent: not built | **your word** | — | waiting |
| 20 | C | LF-1: `long_term_max_cost_per_contract` 500 with `long_term_capital_dollars` 1000 | Halves the worst loss in the replay (n=3 days). Advice: shadow first (needs Q6). Silent: no change | **your word** | — | waiting |
| 21 | C | F-N4: the 16 s read wall, cut tonight: (a) never earlier than R4, no back-off in a long hang; (b) count a cut-off request as a failure; (c) study a third design | Advice: (c) research first. Silent: research only | **your word** | — | waiting |
| 22 | C | DR-5 to DR-7: build the daily review process (change ledger, 1/5/20-session look-back, no repeat of a failed change, runs after each close) | Advice: after the DR-4 report. Silent: not built | **your word** | — | waiting |
| 24 | C | S-C1: `macd_rsi_min_dte` 5 -> 0-1 | 5 DTE was your 18 Oct design. Advice: no for now. Silent: no change | **your word** | — | waiting |
| 25 | C | Carried decisions: Q2 (item 30), Q3 (N20, N19), Q4 (N21 VIX), Q5 / Q9 (more warm requests, a second feed), Q12 (N15 give-back on paper: advice shadow only), Q13 (open Sell questions), F-D1, F-D2, F-S2, W-1, F-R6 / Q26, F-L1 / Q27, LF-3, LF-5, PD-2 to PD-4, L-C5, R-B12b-4 | sections 0-4 | **your word** | — | waiting |
| 34 | C | Every open decision Q1-Q27 with its silent result: section 8 (copied from the 19 Nov plan, section 2); also LF-4 (SPY/QQQ/futures as an input only: advice not now), PD-1 (do not build sell-the-pump: your decision), C17b (every-trade view phase 2, section 4) | sections 4, 8 | **your word** | — | waiting |
| 40 | C | The shadow tuning lines of each review (my 19 Nov 00:32:21 promise "I'll apply the shadow tuning steps by hand after each close"): tonight's open line is TIGHTEN `macd_rsi_rsi_low` 45 -> 44.3 (n=1, effect nil); held by your 14:30:02 words until your word | completeness check L2; `docs/rules-daily/2026-11-19/B-shadow.md` | **your word** | — | waiting; 20 Nov (21:45): the rule's line TIGHTEN `macd_rsi_rsi_low` 45 -> 44.3 was NOT set: a no-op (0 of 23 signals ever sat in 44.3-45) that would restart the learning window. Set it only on your word |
| 41 | C | Shadow arms `long_term@stop25` (stop 0.20 -> 0.25) and `long_term@dte21`, with `long_term@floor_ride` (sell back at +8% after +12%; ride past +15% on a raised floor), registered beside Q27's arms after pre-registration; judged only once the nightly loop runs | completeness check M4, M5 | **your word** | — | waiting |
| 46 | C | G2: R6's spread line is the take-profit dial (0.15 / 4 = 3.75%); setting the dial to 0.20 switches R6 off in practice. Decouple the line, or pin the dial's bound? | rules-daily G2; completeness M6 | **your word** | — | waiting |
| 49 | C | E7 / X-N1: the one stale-priced Sell path that remains (a cycle sells a requested lot off a book quote of any age when its forced read also fails): accept it as a known limit, or have the cycle hold the lot instead | gap register PARTLY; CLAUDE.md N16 entry | **your word** | — | waiting |
| 52 | C | Six plan items that read differently from your words (the transcript check, note N1): Q24 "It should trade all day" (no shadow strategy has an own trade); Q3/Q7/Q26 the minute record and new rules (moved later); Q2 item 30 automatic daily tuning (not built); Q12 give-back "I want to avoid these kinds of things" (not built); N16 "It has to be instant" (built with a target of p50 6 s, not instant); "we have to enhance the rules" (every paper change is phase C) | completeness check A18, A40, A46, A57, A58, A76 | **your word** | — | waiting |
| | | **Your action** | | | | |
| 23 | C | Q6: install the nightly learning loop (two LaunchAgent commands you run) | Needed by LF-1, L-C5 and every shadow rule. Advice: yes | **your action** | — | waiting |
| 32 | B | B10: run the nightly learning loop once by hand (after Q6, row 23) | 19 Nov plan row B10 | 23 | after 23 | to do |
| 13 | B | F-OPS1: a scheduled read-only copy of the live ledger | needs your LaunchAgent commands | your action | 16:05 on go | to do |
| 42 | C | "remove ngrok" (your 18 Nov 21:08:02 words): ngrok and cloudflared are stopped but still installed, and an ngrok config file exists. Uninstall both and revoke the tunnel token in your account? Nothing is deleted without your word | completeness check M2 | **your word** | — | waiting |
| 43 | C | Antigravity (your 18 Nov 21:25:54 words "remove it"): `agy --hub` still runs and the VS Code extension `google.google-antigravity` is installed. Disabling the extension is your action; each night at the start of a build I stop `agy --hub` and record its CPU | completeness check M3 | **your action** | — | waiting |
| | | **Done (newest first)** | | | | |
| 56 | R | Gap hunt of tonight (his words about 21:1x ET: "just do it, dont have to wait do reaseach and find all gaps"): six read-only researchers, 69 NEW gaps (paper 6, data 11, learning 12, in-session page 17, operations 10, rules 13); three refuters check each one; the confirmed ones become rows here with a check for later | the gap register and the plan as the known list | — | 21:47 | done 22:01: 63 gaps (not 69: two areas had 9 and 14, not 11 and 17); 56 confirmed (31 with lower severity), 6 known, 1 fixed (OPS-2), 0 refuted; folder `docs/research/gap-hunt-2026-11-20/`; the work goes into row 59 |
| 58 | A | Browser check of the joined dashboard (GET only), the remainder of row 5: the fast-lane Sell chip text, the manual-close fields, the warm-priority and watcher texts, no new console error | row 5 | 5 | tonight | done 21:55: 86 of 86 panels, 0 script errors, 0 non-GET; N6 and N7 texts seen. Open: the header read "PAGE NOT CURRENT: last refresh drew no header" in two renders (a refresh over 20 s; slow routes 1-9 s while 3 refuters read the API); re-render when they are done |
| 36 | A | Re-check the gap register after tonight's restart: each "fixed tonight" gap is checked on the live bot with the row's own check (a log line, a query, a test); then again in every daily review (`docs/rules-daily/<date>.md`, section 5) | his words, the same message | 5 | after 5 | done 21:55: all 21 FIXED TONIGHT gaps are on `base_tsla`; 11 checked by the suite, 3 seen on the live page or log, 7 need Monday's session (gap register updated) |
| 26 | A | Validation board rows for each change going live tonight (the 18 Nov item 29 pattern), with acceptance lines for Mon 23 Nov: Sell click to fill, warm priority p90 age, missed cycles and their `cycle_late:` lines, no ETF request, fetched/carried written | 19 Nov plan row F0 | 5 | after 5 | done 21:55: board rows V20-sell, V20-warm, V20-late, V20-no-etf added (`~/tbot-wt/features.json`, checks in `check_v_rows.py`); each tested on 20 Nov data; they judge Mon 23 Nov. N22 fetched/carried: checked by hand Monday (no board row) |
| 51 | A | Re-point the board's date-bound go-live checks (V19-boot, V19-same-day, V19-browser) at tonight's go-live with `TBOT_V_DATE`, inside row 26 | gap register PARTLY (GR-8) | 5 | after 5 | done 21:55: V19-boot (8 of 8 boot lines) and V19-same-day (8 buys, none open) pass with `TBOT_V_DATE=2026-11-20`; V19-browser waits for the scheduled 06:10 browser run (`browser_schedule.py` is not running: Monday plan) |
| 27 | A | After-action review of today (the AAR loop): lessons to `docs/LESSONS.md` (a test built on an invented string; a verifier's here-document that ran words in the live checkout; a time I typed before reading the clock; N4's two fix rounds) | his 18 Nov ask | — | after 5 | done: 6 lessons in `docs/LESSONS.md` (2 fixes applied, 4 proposed) |
| 28 | A | The Monday 23 Nov plan: carry every open row of this file, plus tonight's findings | the daily carry-over rule | 27 | before 23:00 | done 22:03: `docs/PLAN-2026-11-23-MONDAY.md` (before the open, in session, after the close, every open row carried, the gap hunt in section 8) |
| 6 | A | The 20 Nov rule review (the daily record for today): `docs/rules-daily/2026-11-20.md`, every strategy, gaps, no setting changed without the rules in section 6 | his words 13:43:45 | after the close | 16:05 | done: written 21:33, in the repo 21:45 (`docs/rules-daily/2026-11-20.md` + folder); provisional (no refuter yet) |
| 5 | A | Fast-forward `base_tsla`, one blue-green restart, boot checks (fast lane ON with source; watcher TSLA only; warm 4 of 6; 0 Traceback), browser check (GET only), helpers restarted, a message to you | 19 Nov plan rows 36-37 | 4 | about 18:30-19:30 | done 21:33: `base_tsla` = `32c4ed56`, PID 62059, boot 0 Traceback / 0 ERROR, fast lane ON, watcher TSLA only, 6 in flight / cap 240; helpers restarted 21:40-21:46. The browser check is row 58 |
| 4 | A | Gates: bot flat (the same-day sale sells `long_term` by 15:40); mains power; time zone New York; no tunnel; ledger copy with the backup API + `PRAGMA integrity_check`; live box and board loops stopped; the live checkout's modified docs and `docs/rules-daily/` copied into one docs commit on the join branch, then removed from the live tree, so `--ff-only` cannot refuse | 19 Nov plan row 36 | 2, 3 | after 2 | done 21:2x, except mains power: merged on battery on your words "just do it, dont have to wait"; ledger copy `~/tbot-wt/ledger-backups/tbot-20261120-2123.sqlite3`, integrity ok |
| 3 | A | Rollback branch = join head + revert commits; proof A (blue-green boot of its tree), proof B (`--is-ancestor`, dry `--ff-only`) | 19 Nov plan row 35 | 2 | during 2 | done 21:23: `ll/n-rollback-1120` (`d063aa25`, code of `6a426998`); proofs A and B |
| 2 | A | Full suite on the join head, from a `git archive` export, in parts; `ruff check` | 2-3 h; nothing is cut after it starts | 1 VERIFIED | 16:05 | done 17:01: 19,817 passed, 1 test-environment failure (row 55) |
| 54 | R | Live dashboard audit (his question 20 Nov 16:39:40 ET: "i asked about some ui chanegs right did you look into it and found issues"): every tab and panel rendered in headless Chromium from the live bot (GET only, from 15:50), each empty, stale, wrong or contradictory panel traced to its cause and marked fixed tonight / plan row / NEW; every NEW one becomes a row here; repeated on the joined code after tonight's restart (row 5's browser check) | his words | — | 16:41 | done 16:55: 86 panels, 40 problems (6 fixed tonight, 14 already planned, 20 NEW: rows UI-N1 to UI-N20 in section 10); report `docs/research/ui-audit-2026-11-20.md` |
| 1 | A | Join verifier (B16v) on `ll/n-join` | `~/tbot-wt/n-join`, head `eff989ca`: all five groups (G-chain without N4) + join hunks + CLAUDE.md entries | running | 14:01 | done 14:37: VERIFIED WITH NOTES; F1, F2 fixed in `316fca0a` |
| 15 | R | DR-1 to DR-4: the daily review process research (R1 done; R2, R3 running) -> one report + an independent refuter | section 5 | — | running | done 15:03: `docs/research/daily-review-process-2026-11-20.md` (refuted, corrected) |
| 39 | A | Row 6 corrected: the day's review runs after **16:30** (the 15:00-16:00 what-if rows resolve after 16:30), runs `scripts/eod_review.py` and reads `/api/all_trades?days=1`, has a "what worked" part, is labelled provisional, and is reported to you in chat first (the 19 Nov row B7 / N18, his 12:05:09 ask); the template in `docs/rules-daily/README.md` gains a "what worked" section | completeness check L1 | — | 16:30 | done: the 20 Nov review ran after 16:30, ran `scripts/eod_review.py`, has a "what worked" part, is labelled provisional |
| 48 | A | Reports in the repo: `docs/research/gap-register-2026-11-20.md` (181 gaps, status, a check each) and `docs/research/completeness-check-2026-11-20.md` (82 asks, 29 promises, what was missing); both re-read at row 36 after the restart | — | — | 14:44 | done |
| 35 | R | Gap register 18-20 Nov: every gap found in the last three days, with its source and its status (fixed live / fixed tonight / partly / in plan / open, not in plan / closed); each open gap not in the plan becomes a row here | his words 20 Nov 14:25:45 ET: "and all the gaps ou found in last 3 days add all and check later if any fixed" | — | running | done 14:44 (181 gaps); tonight's gap hunt adds 69 (row 56) |
| 37 | R | Transcript completeness check 18-20 Nov: every ask and decision in chat, and every promise I made, against this file; each missing one becomes a row here | his words 20 Nov 14:25:04 ET: "missing items from last 3 days?" | — | running | done 14:44 (82 asks, 29 promises) |

**Rules for tonight.** Phase A runs first and alone on the CPU until the suite has started; Phase B builders run at
`nice -n 19`, one test process each, from the join head `ll/n-join` (not from `base_tsla`), so they rebase on the
merged code. Every Phase B item gets tests first, an adversarial review, an independent verifier, and one more full
suite before a second merge; nothing of Phase B merges tonight unless that suite passes before 05:45 ET. The 06:00
restart runs whatever is on `base_tsla`. Every change to paper needs your word (CLAUDE.md section 5).

## 0. Carried from 19 Nov (state as of 16:43 ET on 19 Nov)

| From 19 Nov | Item | State |
|---|---|---|
| B0-B17 of 19 Nov | Only what is not live by 08:30 Fri (the 19 Nov build: N1-N7, N13, N16, N22 a, N23; N15 only if Q12 chooses it) | Here only if the morning go-live did not take it; waits for your go after 16:05 Fri |
| Section 6 (all rows) | Every item carried from 18 Nov and the 19 Nov follow-ups | Carried as listed there |
| Q2 / N11 | Item 30: automatic daily shadow tuning | Built tonight or Friday, by his answer to Q2 |
| Q3 / N20, N19 | Minute-by-minute record; the council's day range from the stored bars | Friday evening, by Q3 |
| Q4 / N21 | VIX record-only test | By Q4 |
| Q5, Q9 | More warm-band requests; a second option feed | Decided from Friday's measurement (F2) |
| Q12 / N15 | Give-back for paper `long_term` | By Q12; the evidence so far supports shadow only |
| Q13 | The open Sell questions (confirm step, a click after the close, re-buy pause, second button) | By Q13 |
| Losing-trades study (19 Nov) | Decisions LF-1 to LF-5 of `docs/research/losing-trades-fix-2026-11-19.md` ($500 cap, StockTwits off, record order-book sizes, market context, a new entry-signal track) | Each waits for your word, except LF-2: StockTwits goes off at Friday's build unless you say keep (F-SW1) |
| Any group not verified tonight | (filled in at B18) | Carried with its verifier's findings |

## 1. Friday's measurements (19 Nov plan rows F0-F3)

The validation board section F0 judges each change that went live tonight, from the open. If nothing went
live tonight, F0-F2 measure the 19 Nov code, and the go-live moves to Friday evening.

## 2. New candidates from the 19 Nov gap audit (proposals; each waits for his word)

From `docs/research/gap-audit-2026-11-19.md` section 4 (READY at 17:09 on 19 Nov). Ranks 1-2 are tonight's N23 P1/P2 and N16; rank 3 is done; the rest wait here, each for your word where marked. Gaps outside the ranked list: GA-B13, B14/B25, B15, B26, AC1, C4, C22 (report sections 2-3). Also carried: the decisions Q14-Q27, LF-1 to LF-5 and PD-1 to PD-5 of the 19 Nov plan.

| Rank | ID | Enhancement | Your word | Status |
|---|---|---|---|---|
| 1 | GA-C1 + N23 P1/P2 | Held read through its own timeout-only pause (P2); pause after 8 timeouts, not 3 (P1) | yes (Q11) | in plan: B3, Q11. Leads by the money-path rule, not by stronger evidence than ranks 3-5 |
| 2 | GA-A50 N16 | Sell fast lane | read as yes; target Q13 | in plan: B1, B5b |
| 3 | GA-B10, R-B12b R9 | Label tonight's EOD review, loop report and tuning notes provisional | no | fits tonight (a note); in plan B10 |
| 4 | R-B12b-1, -2, -3 | After the N22 flag: `resolve_due`, the replay and the EOD review use only fetched rows | no; tell you | Friday, after N22 a |
| 5 | R-B12c S3 (N23 P3), S2, S1; R-B12c D3 | Warm pass: affordable-only priority (P3); a lost batch keeps its place (S2); warm in every read (S1); picker ranks only rows R9 passes (R-B12c D3) | S1 yes (request volume, R4 class); D3 yes; S2 and S3 no, tell you | P3 in plan (B3); S2 Friday; S1 and D3 later |
| 6 | R-B12b-4 | Repricer uses the contract's own quote age | **yes** | later (design, verifier, your word) |
| 7 | R-B12c R1 | Record-only log: answered and lost warm batches per class, the pick's age and survivors | no | Friday (`webull_chain.py` is G-chain's; needs a brief) |
| 8 | GA-C23 | Count skipped exit retries (record only), then decide | later | later |
| 9 | GA-D2 (plan Q6) | Install the nightly loop (two LaunchAgent commands) | your action | by hand tonight (B10); install when you can |
| 10 | GA-D15, D16, D13 | Count independent windows. (a) own-trade counts in earn-back readiness and the review: no word. (b) independent what-if windows in the review: your word and a CLAUDE.md entry | (a) tell you; (b) yes | Friday |
| 11 | GA-D5, D13 | Review: measure `reasoning_tokens` first, then fix the cap; skip a funnel question at count 0 | no | Friday |
| 12 | GA-D8, C18 | Grade what-if rows with the live exit rules as a second column | yes (plan C18) | later |
| 13 | GA-C2, R-B13 E4 | Offline daily report per held lot: fresh-bid share, first crossing to sale (CRASH-13) | no | outside every group; carried to 20 Nov by the plan |
| 14 | GA-C19 | Grade what-if rows by DTE bucket with the strategy's own exits | no | later |
| 15 | GA-B24 | Copy the ledger before go-live with the SQLite backup call (not a plain copy while the bot runs) | no | fits tonight; in plan B16b |
| 16 | GA-B3, B5 | Supervise the sidecar; quarantine a model after one 403 or 404 | your action (LaunchAgent); ask whether the quarantine is inside your Jev hold (section 5) | Friday |
| 17 | GA-B4 | Arm the Notifier: late heartbeat, low battery, review failed, sidecar absent | yes (a URL) | later |
| 18 | R-B12b-5, R-B13 E5 | Per-row age or copy marker on the page; fresh-bid share of held lots on the page | no | later (`api.py` G-spy, `index.html` G-page) |
| 19 | R-B12 F2, F1, F3 | Slow the page poll when closed or hidden (F2); cache `lab` and `strategy_boxes` (F1); fetch only the shown tab (F3, largest) | no | Friday |
| 20 | GA-C11 | Show the effective envelope on the `long_term` panel | no | later |
| 21 | GA-B1, B2, B8, B9 | Hygiene: red notes, drift log, board columns | no | Friday |
| 22 | GA-D9, D12 | Silence line per signal; persist recorder counters | no | later |
| 23 | R-B12 F5 | Align CLAUDE.md section 7 (it says the dashboard is a separate process) with the code: the dashboard runs in the bot's process | yes | later |
| 24 | GA-B11 | Split dated entries out of `CLAUDE.md` | yes | later |
| 25 | GA-B6, D4 | Jev clock fix (uncommitted edit in `~/tbot-wt/clk`) | yes (on hold, plan C25) | on hold |
| 26 | Q9 | Second option feed trial | yes | Friday (F2) |

## 3. Pump-and-dump study (19 Nov; report `docs/research/pump-and-dump-2026-11-19.md`)

Your ask at about 19:01 ET on 19 Nov: when TSLA's moves up and back down happen, how to spot them, and whether selling
the pump at a small profit and buying again on the next leg pays. Answers (each checked): on average, no time of day has more up-and-back-down swings than its volatility predicts
(this test cannot see whether real pump-and-dumps occur); none of the four tested turn detectors pays the option cost; sell-the-pump, buy-again loses
about $27 a trade. One lead: very large, fast moves partly reverse (post hoc).

| # | Item | Kind | Your word |
|---|---|---|---|
| PD-1 | Do not build a sell-the-pump, buy-again loop on paper | My recommendation | Yes (your decision) |
| PD-2 | Shadow record of big fast moves (3-sigma 5-minute moves; 5% moves within 30 minutes) with the next 30 minutes and what `long_term` did | Record only | No |
| PD-3 | Only after PD-2 has data: shadow rule "no `long_term` buy in the direction of a 5% move within the last 30 minutes" (a from-the-open cap was proposed as `long_term@ext2` and is not registered) | Shadow test; dead family `direction_filters_on_tape` | Yes |
| PD-4 | Shadow exit arm: sell a held lot after a large fast move in its favour | Dead family `exit_tuning_on_current_entries` | Yes, even for the shadow arm |
| PD-5 | Mask the sealed tape year in every study's loader | Process | — |

## 4. Added on 19 Nov evening (section 10 of the 19 Nov plan)

| # | Item | Kind | Your word |
|---|---|---|---|
| F-UI1 | The fee label on `/api/account` says "inferred $0.02"; show the venue's own itemised fees | Page fix | No |
| F-UI2 | Filter the two old `strategy_space` rows out of the proposals panel (delete only on your explicit go, Q21) | API fix | No for the filter |
| F-UI3 | The validation board: refresh the hand-typed columns on 9 rows; give V12, V13 a check | Board fix | No |
| F-R1 | Research: why three desk signals are silent (conviction and momentum since 12 Nov; negative_gamma never) | Research | No |
| F-R2 | Research: why the 16:10 browser check saw a STALE chain chip while the book was under 120 s old | Research | No |
| F-R3 | Research: how many trades the shadow strategies would make with good data (your 17 Nov 19:46:57 question) | Research | No |
| C17b | Every-trade view phase 2: a fifth tab, what-if exits on paper rows | Build | No |
| N24 | Two page texts: DEAD FEED says why and what it stops ("new buys stop; a held lot is sold only off a fresh bid; if that read fails it holds"); the MACD/RSI block says shadow, by `macd_rsi_mode`; a brief first (data from `/api/blockers`; the pinned sentence in `tests/test_macd_rsi_dashboard.py:384`) | Page build | No |
| F-OPS1 | A scheduled read-only copy of the live ledger (the one-off copy is in the go-live) | Operations | No |
| F-R4 | Research: the news-arrival latency test on stored rows ($0) | Research | No |
| F-R5 | Research: the free continuation test on stored bars (data-refute) | Research | No |
| F-D1 | Signed option prints as an input (a vendor or a purchase) | Decision | Yes |
| F-D2 | The StockTwits parser fix (keep the sentiment tag), only if LF-2 keeps StockTwits on | Decision | Yes |
| F-S2 | Gap audit rank 5's S2: a lost warm batch keeps its place in the rotation | Chain build | Yes (data path) |
| F-SW1 | Switch off StockTwits (LF-2's silent result), with the reason stated in code (CLAUDE.md section 8), unless you say keep | Source change | Your "keep" stops it |
| F-R6 | Research, report first: LLM-written rules and daily tuning (Q26) | Research | Q26 |
| F-L1 | Register tonight's shadow arms in the nightly loop (Q27), after Q6 | Rule loop | Q27 |
| W-1 | Change E (compute from the greeks): a question to you, with its CLAUDE.md blocker named | Decision | Yes |
| F-19a | Item 19 verifier (20 Nov 10:50) note 3: 67 of 181 desk what-if attempts (37%) lost their row to an `opening_drive_confidence_refused` row on the same cycle and contract (one row per contract a cycle). Research first: which key collides, and whether a what-if row may share a contract with the drive's row | Research, record-only fix | No |
| F-19b | Item 19 verifier notes 1-2: a test that `1` and `"true"` read the recorder switch as off (mutant M18 survived); strengthen `test_the_shadow_bar_changed_the_set_of_real_intents` so its fixture stages a what-if | Test only (join tonight if time) | No |
| F-S8 | G-spy review S8 (20 Nov): the Sell chip cannot date a `sent` or `failed` attempt (only the request time is served); serve the attempt's own time and show it | API + page | No |
| F-L1b | G-loop verifier N-1 (20 Nov): the post-pass resolve waits unbounded on the shared write lock (+1.6 to +4.5 s late with a 10 s hold); bound it at 0.2 s and resolve the closed symbols at the top of the next cycle on a miss (prototype in the verifier's scratch `verify-loop/alt/`); the cycle's own pre-tick pickup has the same unbounded wait on 6a426998 | Loop (money path) | No |
| F-L2 | G-loop verifier N-2: the 8 s room rule bounds a slow Sell pass but does not remove it (98 of 1,000 swept cases ended the gap after the deadline, at most by 8 s); measure the real pass length on Friday | Measure | No |
| F-R7 | His question 20 Nov ~13:5x ET: a Tesla-SpaceX merger (not announced as of 20 Nov; reports say December or 2027). Research, report first: (a) add a known corporate-action date (announcement, vote, closing) to R17's event calendar so the bot sits out that day; (b) list the 45 "TSLA" literals in 27 files and what a ticker change would need; (c) confirm the non-standard-root refusal (`broker/webull.py:2690`, `storage/option_book.py:444`) covers every buy and every held lot | Research | No |
| F-N4 | N4 (the 16 s chain read wall) was CUT from the 20 Nov join after two fix rounds (VERIFY.md NOT VERIFIED; VERIFY-2.md VERIFIED WITH NOTES). The design choice for you: with requests abandoned at the wall, either (a) keep R4's "never earlier" breaker rule, which drops failure counting for abandoned requests and removes R4's back-off in a persistent hang (90 requests to a hung host in 30 min against R4's 36; an abandoned half-open probe closes the breaker optimistically), or (b) count an abandoned request as a failure (conservative, keeps the back-off), which can open the breaker earlier than R4 (cycles with no book). The full branch `ll/n-chain` (a2a08ba2) is kept. A third option to study: a wall that stops WAITING but keeps counting the abandoned request's real outcome when it ends, with the breaker ladder unchanged | Decision + design | **Yes** |

## 5. The daily review process (his words, 20 Nov 2026; research first, build on his go)

His words, 14:06:47 ET: "Don't just add, okay, yeah, what I wanted is doing a research on this thing, right? Where first
thing is every day whenever before we start everything, we have to understand what went wrong, what went good, and what
enhancement we did for the day. Using, if we are having a previous day's data, if we did changes, in the previous week,
why did you do those changes, and what changes do I need to make so that the strategy and rules are good? Because if we
just take one day, the previous day's just data and did wrong, we might do the same mistake as couple of days back,
right? So we wanted to fix that. So can you do a research on this? And how we can do that? if possible whenever say one
of market closes, it has to take in these rules and just do it."
His words, 14:10:56 ET: "Son, don't start implementing this. Add to the evening build. We have a build file and add to
that."
Earlier the same day, 13:43:45 ET: "... storage in the repo on what all gaps you found for that day and why did you take
that rule what happends. it need to happen daily".

Nothing in this section is built before his go. The research runs now (read-only, no code).

| # | Item | Kind | State | Your word |
|---|---|---|---|---|
| DR-1 | Research R1: inventory of every existing review, tuning and lesson mechanism (EOD review, parameter tuner, shadow auto-promotion, nightly rule loop, council, daily LLM review, LESSONS.md, AAR), what each reads and over what window, whether it records why and checks what happened after; the gaps | Research | running (started 14:07) | No |
| DR-2 | Research R2: a retroactive change ledger, 23 Oct to 20 Nov: every rule or settings change, who made it, why, what happened after, kept or reversed; the repeated and reversed mistakes; what a one-day look-back got wrong against a 5- and 20-session one | Research | running | No |
| DR-3 | Research R3: published practice: look-back windows and walk-forward, overfitting from frequent re-tuning, anti-flip-flop rules (dead zone, cooling-off per key, same sign over several windows, part-way moves), change records (reason, evidence, expected effect, check date, rollback), regime matching, what may run unattended | Research | running | No |
| DR-4 | Report `docs/research/daily-review-process-2026-11-20.md` (version 2), checked by an independent refuter (STANDS WITH CORRECTIONS) and corrected; every correction checked against the text (30 of 30); version 1, the refuter's findings and R1-R3 are in `docs/research/daily-review-process-2026-11-20/` | Report | done | No |
| DR-5 | Build: a change ledger in the data dir with a daily export into the repo (`docs/rules-daily/ledger.jsonl`); rows for settings, defaults, code and capital; written before the change; read before every decision (items DR-5a to DR-5d) | Build | waits for your go | **Yes** |
| DR-6 | Build: the review that reads the ledger and the last 1, 5 and 20 usable sessions, refuses a change that failed recently unless the evidence is new, writes `docs/rules-daily/<date>.md`, proposes shadow steps through a rule gate and applies nothing itself (a settings row is written only by item 30's applier after Q2); paper rows are listed by name for your yes (items DR-6a to DR-6d) | Build | waits for your go | **Yes** |
| DR-7 | Build: run it by itself (about 16:45 facts and faults; about 06:20 verdicts and a one-page brief, after a settled-restart test; a Friday weekly look-back; times from the exchange calendar) from a LaunchAgent you install, one runner shared with item 30; not a step in the bot | Build + your action | waits for your go | **Yes** |
| DR-8 | Today's first record `docs/rules-daily/2026-11-19.md` from the 13:43 review (written as a document; no settings changed: the shadow lines are keep, keep, keep; paper changes listed by name for your yes) | Document | after the long_term analyst returns | No |
| DR-5a | Daily settings snapshot and day-over-day diff, with stale-row and undocumented-change checks; read-only, no hooks (first: value with no change to any write path) | Build | waits for your go | **Yes** |
| DR-5b | The change ledger store and its command (add, plan, confirm, verdict, list) | Build | waits for your go | **Yes** |
| DR-5c | Hooks in `config_sync._set_rows` and `apply_tuned_row`; the change id in the version-bump reason (`config_sync` must stay generic) | Build | waits for your go | **Yes** |
| DR-5d | Seed the ledger with the 29 changes of 27 Oct to 20 Nov (research R2) | Build | waits for your go | **Yes** |
| DR-6a | Windows (1, 5, 20 usable sessions, all), regime tags, fault checks; extend the EOD review | Build | waits for your go | **Yes** |
| DR-6b | The verdict engine and the rule gate (cooling-off, one change at a time, no re-try without new evidence, direction proof, dead zone, weekly budget) | Build | waits for your go | **Yes** |
| DR-6c | The day record, its JSON and a one-page brief, with lesson links | Build | waits for your go | **Yes** |
| DR-6d | The Friday pass: budget, proposals, weekly look-back | Build | waits for your go | **Yes** |
| DR-9 | Lessons tagged by key, strategy and change; the record lists open lessons that match a changed key | Build | waits for your go | **Yes** |
| DR-10 | Record how many variants were examined; show the "lucky best" bar beside every best-of | Build | waits for your go | **Yes** |
| DR-11 | A dated CLAUDE.md entry for each new automatic behaviour, and the SHADOW-DAILY-TUNING amendment if D1 is yes | Docs | waits for your go | **Yes** |
| D1 | The cadence and the floor: (a) one step a day, no count floor (your 18 Nov rule), with the safety rules that need no count (direction proof, dead zone, a tether, time-only cooling-off); or (b) one step a week with a floor of at least 10 trades on reversing and reopening. Ten daily looks at a change with no effect give a 19.4% false result. Decided together with Q2 (item 30). The report now leans (a) | Decision | advice (a) | **Yes** |
| D2 | Three runs (16:45 facts, 06:20 verdicts and brief, Friday step) or the morning run only | Decision | advice three runs | **Yes** |
| D3 | The runner writes the data dir and an agent copies into the repo (no new git risk) | Decision | advice yes | **Yes** |
| D4 | One writer: the review proposes; item 30's applier applies after Q2 | Decision | advice yes | **Yes** |
| D5 | A failed-change override is a note for a hand edit and a refusal for the automatic path | Decision | advice yes | **Yes** |
| D6 | A change still "insufficient" at three times its check date: a shadow step is reverted on Friday; a paper change is listed for your yes | Decision | advice yes | **Yes** |
| D7 | Install the review's LaunchAgent (two commands), after DR-7 is verified | Your action | advice yes | **Yes** |

## 6. Code items from the 19 Nov rule review (`docs/rules-daily/2026-11-19.md`; each waits for your go)

The review changed no setting. These are the gaps that need code. Each needs a refuter on its claim, then a brief,
before it is built.

| # | Item | Strategy | Kind | Your word |
|---|---|---|---|---|
| L-C1 | Price a `long_term` entry off a fresh read of the picked contract; send the limit at that ask (24 of 34 warm-band entries cancelled on 19-20 Nov) | `long_term` | Build (paper path) | **Yes** |
| L-C2 | Re-send once on a cancel at a fresh ask, capped attempts | `long_term` | Build (paper path) | **Yes** |
| L-C3 | Gate-first picker (R6, R9, R14, R15, R21 before ranking) | `long_term` | Build (paper path) | **Yes** |
| L-C4 | No opposite-side lot while one is held, or a direction hysteresis | `long_term` | Build (paper path) | **Yes** |
| L-C5 | Shadow arm `long_term@skip15` | `long_term` shadow | Rule loop (Q6 installed first) | Yes (dead family) |
| L-C6 | Log the reason for each manual Sell beside the rule's verdict | `long_term` | Build (record only) | No |
| L-C7 | Boot line and `/api/switches` row for the effective R6 spread line | `long_term` | Build (record only) | No |
| L-C8 | Held read through a timeout-only pause (N23 P2, Q11) | `long_term` | Build (paper path) | **Yes** (Q11) |
| LF-1 | `long_term_max_cost_per_contract` 500 with `long_term_capital_dollars` 1000, shadow first | `long_term` | Settings, shadow test | **Yes** |
| S-C1 | `macd_rsi_min_dte` 5 -> 0-1 | `macd_rsi` | Settings + allow-list | **Yes** |
| S-C2 | Record why a what-if recorder wrote nothing | shadow | Build (record only) | No |
| S-C3 | Stop cutting stage text at 400 characters | shadow | Build (record only) | No |
| S-C4 | What-if table by size of move and side in the review | shadow | Build (report) | No |
| S-C7 | "Why silent" line per desk signal | `signal_desk` | Build (record only) | No |
| S-C8 | Count a MACD/RSI signal once | `macd_rsi` | Build | No |
| S-C5 | Decide the sample for shadow strategies with no own trades: (a) own trades only (the line stays KEEP for the drive and the desk), or (b) the line reads the labelled what-if windows (needs a CLAUDE.md entry) | shadow | Decision | **Yes** |
| S-C6 | Decide the step size after a sustained miss (for example three same-direction lines in a row allow a larger step, or a one-time reset to the default; RSI 45 back to 30 takes 21 nights at one step) | shadow | Decision | **Yes** |
| S-C9 | Align `macd_rsi_last_signal_min` with the flatten (signals after 15:40, or 15:30 before a release, cannot be ordered) | `macd_rsi` | Setting or a code guard | **Yes** |
| S-C10 | Refresh the review's desk sentence (the shadow bar exists as record-only) | review | Build (text) | No |
| S-C11 | Name deliberate shadow rows once at boot, not every cycle (10 lines a cycle today) | config | Build (log) | No |
| S-C12 | Record-only what-if arms for the drive at a 0.5% and a 1.0% move, only if S-C4 is not enough | `opening_drive` | Build (record only) | No |

## 7. Carried from the 19 Nov plan, section 6 (copied whole; each row is open unless it says closed)

| # (18 Nov) | Item | State tonight |
|---|---|---|
| 12 | Keep the Webull connection open; a timeout above 3 s | Not built: the G-chain brief's evidence |
| 14 | Sell intelligently | Partly N15 and N17; evidence from what each lot's price did after its sale |
| 16 | Shadow learning keeps running when a risk halt stops buying | Matters only where a halt is on (paper halts are off) |
| 20 | H5 re-check a MACD/RSI "no contract" signal next cycle; H7 MACD/RSI contracts fail the cost gate ($5-7 friction against $3.00; today's 10:45 signal too) | Open; a brief if time allows |
| 25, 26 | Jev selling; the Jev clock fix | On hold by your word |
| 28 | Store finer TSLA movement | Q7 |
| 30 | Apply the daily shadow tuning automatically | N11 (Q2) |
| 11 | The rest of the learning loop (T5.6, the automatic pause, and others) | Later nights |
| SB-4 | The dashboard's write routes (Apply, Reject, Sell, Run Council Now) have no login. No `cloudflared` or `ngrok` process ran at 15:31 or 15:51 ET and the bot listens on 127.0.0.1 only, so they are not reachable from the internet now; a tunnel started later would expose them | Open; re-checked before each restart (B16b gate); a login or a route restriction needs your decision |
| — | Backlog offered on 18 Nov: an RSI-turn shadow arm; grading shadow trades with the real exits; order-flow research | Open; each waits for your yes |
| 10 (phase 2) | Automatic learning phase 2: L-D1, L-D2, L-D4, L-D8 ("Thursday night, bot-loaded") and L-D3, L-D5, L-D6, L-D7 | **Not tonight** (six groups already); carried to the 20 Nov plan; each needs its brief |
| 17 (phase 2) | Every-trade view phase 2: a fifth tab; what-if exits | Carried to the 20 Nov plan |
| 24 | R7 refusing shadow picks | **Closed:** fixed by item 27 (`ee7ec742`, R7 friction of long_term kept out of the shared budget) |
| — | Web-research shadow arms (ST-DTE3, LT-COST, LT-LATE, LT-IV50, GEX-STATE, RVOL5, @ride_40 and others) and the four free measurements | Carried; each an observed rule or arm, after its pre-registration |
| 9a | Item 9a, and a request cap above 240 | Carried; the cap is a Q5/Q9 question after Friday's measurement |
| L11 | The per-trade advisory panel books 64 free-tier requests a day against a 50 allowance | Carried |
| — | Learning-loop plan: stale P27/P28 text and the test pin `tests/test_learning_loop_claude_md_entry.py:133-144`; pre-registration calls | Carried |
| D6 | Delete the duplicate CSV copies in the data cache (about 6.5-7 GB) | Needs your explicit word (a bulk delete) |
| — | Dead feeds behind the capability level L3 (globe_newswire and others) | Carried; a brief |
| — | VIX report steps 5-7 (pre-registration; TSLA's own IV against the vega part of P&L; ask Cboe) | With N21 (Q4) |
| — | Minute-data sub-phases: P1b back-fill, P2-2 graphs, P2-3 the review's "tape of the day" | With N20 (Q3) |
| 28 | Store finer TSLA movement ("great great i want this", 18 Nov 23:16, then a Thursday build) | Moved after N20 (Q7): the minute record comes first; both touch `app.py`, which has one owner tonight |
| — | The AI rule proposer (18 Nov plan, learning-loop phase 3, line 515) | Carried; later, after phase 2 |
| AG2 | A daily check of each shadow rule against paper (my promise, 18 Nov 22:55) | Not built; carried to 20 Nov; the nightly loop's report (Q6) and the end-of-day review are where it would go |
| — | The daily LLM review's reply-length cap: 38 of 68 paid replies came back empty at the cap (cause not measured; gap audit rank 11) | Carried to 20 Nov: measure, then fit the cap |
| Q24 | Shadow strategies trade all day | Decision Q24; (b) carried to 20 Nov with a brief |
| — | Gaps outside the ranked list (gap audit GA-B13, B14/B25, B15, B26, AC1, C4, C22) | Carried to the 20 Nov plan section 2 |
| GA | The gap audit's ranked enhancements (`docs/research/gap-audit-2026-11-19.md` section 4, revised 17:05 ET, one ranking): rank 1 is tonight's N23 P1/P2 (Q11), rank 2 N16 (Q13), rank 3 is done in the end-of-day review and will be in B10's loop report (provisional labels), rank 5's P3 is in B3 (its S2 is Friday F-S2, its S1 and D3 are Q15), rank 15 is in B16b (ledger copy); ranks 4, 6-14 and 16-26 | Carried to the 20 Nov plan section 2; each waits for your word where marked |
| — | Test gaps: F10 (restart after the UTC rollover), item 18 survivor mutants (M19, M27, M28, M39, M47), item 18 sticky retire | If time allows |
| 19 | Item 19's independent verifier (cut short 19 Nov 01:06 ET) | **Tonight, before the join (B16a); not a GO gate: row B19v** |
| 14 (18 Nov §6.14) | The give-back and trend shadow records keep one slot per strategy (the last lot overwrites the others) | Open; confirmed by the give-back brief (fact 2); carried to 20 Nov with a test |
| L4 | Webull option streaming test | Carried; after Friday's measurement (Q9) |
| D18 / P4 | What paper `long_term` does while the chain fails | Partly answered by HELD-WATCH-ACT and N23 P2; carried as a decision |
| D9 | The learning loop's canary run (about 1 h, outside market hours) | Carried |
| D20 | Install the nightly LaunchAgent | Q6 (yours) |
| E | Estimate first, then confirm (18 Nov row E) | Carried |
| D17 | Quit Antigravity at the start of a night build | Standing: checked at B0 |
| 18 Nov decision 8 | Prod ceilings for the loss halts | Needs your word; carried |
| — | N15: the nightly loop's control `long_term@base` and `rules/research/parity.py:52` no longer match the live strategy once the give-back sells | **Carried to 20 Nov, owner: the learning loop**; said in the N15 CLAUDE.md entry |
| — | N16 later list: a lane thread (the only hard time bound), N2 `_step` checkpoints, a route-to-loop call; the four open Sell questions (Q13) | Carried |
| — | N16 slice 2: `mark_expired`, the stale-request cleanup and the reconcile-skip rule R. Hazard (brief §3.6): a stale pending Sell row can sell a later re-buy of the same contract | Carried to 20 Nov; until then each Sell request is resolved when its lot closes, as today |
| — | N19 the council's day range from the stored bars | Friday with N20 (Q3) |
| — | Loop brief follow-ups: T2 the tail on its own thread; the pre-tick reads and the held-watch tick that can still hang while a lot is open; optional N2b faulthandler | Carried to 20 Nov |
| — | Data-coverage items that need Friday's data: W4 hedged requests, smaller batches, a longer timeout, a decision tier, a refresh between cycles | Decided at F2/F3 from Friday's numbers |
| — | Minute record: P3 (1-minute RSI/MACD, a drift check, each lot's best and worst point) and a back-up of `minute_features/` | With N20 (Q3) |
| — | N13 follow-ups: remove the 12 inert per-symbol dials; data-coverage W3 ("tell him"); the web report's stale-flag rule (§9 item 4) | Carried to 20 Nov |

## 8. Decisions Q1-Q27 (copied whole from the 19 Nov plan, section 2; Q11 is now master row 19, Q6 row 23)

| # | Decision | My recommendation | Detail |
|---|---|---|---|
| Q1 | **Your `.env` line, before tonight's restart:** `TBOT_STANDBY_PYTH=0` (pyth off). Phase 1 is dropped (the 14:30 cut-off passed with a lot open, on battery, and no go): the watcher row and this line are applied at the single go-live (B16b). **Also: keep the laptop plugged in and the lid open from tonight to Fri 16:00** (on battery 62% at 15:17; a sleeping laptop lost 6 of 10 sessions in October) | Yes | `docs/PLAN-2026-11-19-REMOVE-SPY-QQQ-PYTH.md` S1 |
| Q2 | **Item 30 (automatic daily shadow tuning): build it tonight or Friday, and D1-D8.** No silent default. Your words at 00:32:09 ET: "we can builkd that tmw not today" (read as tonight, 19 Nov). The report sizes it at about 600 lines of code and 1,000 of tests with a schema change, and tonight already has six groups, so my advice is Friday evening. D1-D8 and the report's recommendations (§7.6): D1 where it runs (today the end-of-day review itself is not scheduled: it runs only in a session): by hand now (c); a LaunchAgent when you install one (b); if you refuse the LaunchAgent, the bot starts the script as a separate child process after the close (a2); never inside the bot's own process (a1: the import guard `tests/test_eod_review_cannot_reach_the_live_desk.py` forbids it); D2 the paper default mode `act` (shadow rows only; `shadow` is the one-row middle way); D3 "off" is never applied by itself (a report line only); D4 `opening_drive_move_threshold` and `macd_rsi_enabled` stay out for v1; D5 a tether: at most 5 grid steps or 50% of the anchor value, whichever is smaller; D6 an 80% floor of usable minutes before it writes; D7 accept that daily version bumps starve the promotion and tuner windows (said in the entry); D8 the first act night is the evening after it is built and restarted (Fri 20 Nov if built tonight; Mon 23 Nov if built Friday). **If you are silent: not built tonight** | **Yours** (asked in the GO message): "item 30 tonight" or "item 30 Friday", and "D1-D8 as listed" or your changes | `docs/research/auto-shadow-tuning-item30-2026-11-19.md` §7.6-7.7 |
| Q3 | **Minute-by-minute record (N20):** D1-D4 | **Cost of Friday:** no minute rows for Thu 19 and Fri 20 Nov; the strategies' reads and gate values of those days are lost; only the bar-derived blocks can be back-filled (P1b). The other option, "tonight in G-loop", conflicts with tonight's `app.py` work. Defaults: build Fri 20 Nov after the close (first rows Mon 23 Nov), regular session only, also on prod (record-only), add 1-minute RSI/MACD later, labelled | `docs/research/minute-indicator-store-2026-11-19.md` section D |
| Q4 | **VIX (N21):** a record-only test | The report's next step suggests adding VIXY and SPY to the watcher; I advise against, because you asked to remove non-TSLA requests (N13). Test with TSLA's own option IV (already recorded, no new request); not VIXY (a new non-TSLA request); or neither | `docs/research/vix-signal-research-2026-11-19.md` |
| Q5 | **Warm band:** more option requests per read, beyond the 4/2 split (N5) | Not tonight: measure 4/2 on Friday first | G-chain brief |
| Q6 | **Nightly learning loop:** install its LaunchAgent (your two commands) or I run it by hand | By hand tonight (N8); install when you can | `docs/ops/README.md` |
| Q7 | **Item 28:** store finer TSLA movement (seconds) | After the minute record (N20); your "yes stock tape" | minute-data report section 9 |
| Q8 | **Verifier model** for the money-path items N15 and N16 | Sonnet unless you say "Opus for N15/N16" | standing rule |
| Q9 | **Data feed:** if Webull's option prices stay slow after tonight's N4/N5, a one-month trial of a second option feed (17 Nov research `docs/research/technical-webull-option-chain-latency-and-alternat-2026-11-17/`: Massive/Polygon Options Advanced about $199 a month; runner-up Alpaca about $99) | Decide on Fri 20 Nov after measuring N4/N5 (the 17 Nov plan's own deadline). Today (end of session): about 44 of 279 chain reads refused, 76 R9 (stale-quote) cycles, 23 cycles over the ingest budget, the warm priority age median of p90 about 424 s, 25 of 30 held-price reads skipped. **If you are silent: decided Friday**. Nothing is bought without your word | 17 Nov research |
| Q10 | **Webull account checks (yours, from the data research)**: (a) on the Webull website, avatar → Advanced Quotes → OpenAPI Advanced Quotes: the API data subscription's status, end date (is that the "25th"?) **and its price** (your 01:03:09 question), and the OPRA Real-Time line; (b) confirm with Webull which rate limit holds for your key on the option-contract list: their public page says 60 a minute, the bot allows 240, your plan page showed 1,500 on 17 Nov; (c) optional: send Webull Market Data support the 3 concrete examples in the report and ask what changed on 10 Nov (your 17 Nov idea, plan D16); (d) later, on your word: the report's cheap side-by-side test of one contract in the Webull app against the API (§8 item 3) and the parity-lag test (§9 1b) | Do (a) and (b) when you can; a 429 would pause option prices for 15 minutes | `docs/research/webull-frozen-quotes-web-2026-11-19.md` sections 7-9 |
| Q11 | **The pause rule (N23 P1, P2).** P1: Webull requests pause only after 8 timeouts in a row instead of 3. P2: while the shared pause is open **for timeouts only**, the held-contract read may still go (`_open_transient` is a flag on the shared breaker, set when the open came from timeouts only; `held_hold_reason` lets the held read go then; its own pause stays the existing watch breaker; no new breaker); a 429 or a 5xx keeps today's rules and blocks it. So P2 sends **more** requests during a pause, not fewer. Not locked to paper in code: module constants, so a prod profile would inherit 8, as R4 does. No silent default: **if you are silent, P1 and P2 are not built** | **Yours.** My advice: yes. Today the 3-in-a-row rule caused 45 pauses and 25 of 30 held-price reads were skipped; the risk is asking a struggling host a little harder; rollback is a branch and a restart | `docs/research/data-coverage-fix-2026-11-19.md` §W1-W2 |
| Q12 | **N15: should paper long_term sell when a gain falls back, and at what setting?** (you asked for this selling behaviour three times: 18 Nov 21:08:02 and 21:42:40 ET, and 19 Nov 11:57:05 ET, "I want to avoid these kinds of things"; at 11:58:44 ET I told you "Plan: item N15, built tonight after the close". It needs your explicit answer now for two reasons: the evidence came after that promise (15:34 ET: on 12 lots every setting made less than no rule; the gap audit's check of the shared dials on 7 lots: +$447 cut to +$154), and your 18 Nov 21:09:55 ET rule, "give me report befor eadding". **If you are silent on Q12, N16 builds and N15 does not**). Replay on 12 closed lots (bid to bid, before fees, in-sample, n=12): no give-back +$415; **A** arm at +$5, sell after losing 25% of the peak gain +$25; **B** arm at +10% of the price paid +$65; **A35** arm at +$5, sell after losing 35% +$360. Every setting made less than no rule. Today's 360 put: the rule would have sold at $8.35 (+$75) at 11:54; your 12:02 sale made +$145. **Build sizes:** A reuses the shared PROFIT-TURN dials (small; the brief's default). A35 needs its own key, because the shared `giveback_fraction` (0.25) also steers the shadow ladders: `long_term_giveback_fraction` 0.35 in DEFAULTS, `LONG_TERM_RANGES` (0.10, 0.60), `config_table.BOUNDS`, `compute/long_term._RANGES`; `Engine._giveback_reading` takes a `fraction` argument and the long_term branch (`engine.py` near 4748) passes the new key; the long_term give-back shadow table then records the 35% reading (its meaning changes, stated in the CLAUDE.md entry); tests `test_the_long_term_giveback_used_the_shared_fraction` and `test_a_shadow_ladders_giveback_moved_with_the_long_term_fraction`; boot line names it. B adds `long_term_giveback_gate_fraction` (brief §9). **S** keeps it shadow only: no paper change, no build | **Yours, no silent default.** Say "A35", "A", "B" or "shadow only". **My advice: shadow only** (corrected 16:26 ET by the gap audit's check, `docs/research/gap-audit-2026-11-19/C-refute.md`): the 12-lot replay above uses overnight outcomes that the same-day sale (live since 19 Nov) no longer allows; re-based to same-day on all 21 lots, every give-back setting makes $184 to $687 less than no give-back, A35 is the worst, and the three 12 Nov winners cause all of it (without them +$98 to -$332); on 19 Nov alone A costs $12 and B $159. A second study (`docs/research/stale-candidates-and-between-cycle-exits-2026-11-19.md`) found a give-back on the held watch's ticks loses $864 on 21 lots. All in-sample, 5-8 days: no setting is shown to help. My earlier "A35 gave back the least" rested on one overnight lot and was wrong | give-back brief §1.3, §9, D1 |
| Q13 | **N16 Sell target and the Sell button's open questions.** Your word was "instant"; the plan said under 5 s. The brief's estimate is 5-7 s when the click lands while the loop waits, 1-4 s after a cycle, and longer when it lands inside a long step; only a separate lane thread gives a hard bound (not tonight). Also open (brief D3-D5, SB-1): a confirm step (it slows "instant"); a click after the close (refuse, or queue for the open); a pause on re-buying after a manual sale; a second Sell button in "Current trades" (your 10:23:12 words: "i dont see sell button in ui") | Default: measure Friday against p50 at most 6 s and max at most 12 s, each click's six stamps logged. The four open questions: not tonight unless you say so | instant-sell brief §4.3, §9 |
| Q14 | **Independent window counts** (gap audit rank 10): (a) count the strategies' own trades by independent windows in the review and in the earn-back readiness; (b) also count the what-if windows in the review | (a) no word needed, I tell you; (b) needs your word and a CLAUDE.md entry (what-if rows are kept out of the learners by design); advice: (a) Friday; (b) a labelled read-only field only. **Silent: (a) only, Friday** | gap audit section 5 |
| Q15 | **Fresh picks for `long_term`** (rank 5): the picker ranks only rows R9 would pass (D3), and warm rows in every read (S1) | Paper change and more requests: advice Friday, after N5 and P3 are measured. **Silent: not built** | gap audit section 5 |
| Q16 | **A 30-s entry bound** for `long_term` (GA-C3) | Advice no: it would refuse most warm picks (76% were older than 30 s). **Silent: not built** | gap audit section 5 |
| Q17 | **Alerts outside the dashboard and a supervised sidecar:** arm the existing Notifier with a webhook URL (no identity in it), and install LaunchAgents for the LLM sidecar, the validation board, the Webull data monitor and the browser check, so they start by themselves after a restart (your 17 Nov 01:00, 09:06 and 23:01 asks; your commands; I may not edit LaunchAgents) | Advice yes, both. **Silent: nothing changes** | gap audit section 5 |
| Q18 | **Is quarantining the two LLM models that answer 403/404 inside your Jev hold?** | My reading: outside (it touches the free advisory panel, not Jev selling). **Silent: treated as inside, nothing built** | gap audit section 5 |
| Q19 | **The Jev clock fix** (6 lines, uncommitted in `~/tbot-wt/clk`; on hold by your 18 Nov 22:27:53 words) | Keep the hold or lift it. Advice keep. **Silent: kept** | gap audit section 5 |
| Q20 | **CLAUDE.md section 7 against the code** (rank 23: section 7 says the dashboard is a separate process; the code serves it inside the bot's own process) | Edit the text later. **Silent: nothing** | gap audit section 5 |
| Q21 | **Deletes:** the two stale `strategy_space` rows (GA-B26) and the duplicate CSV copies (plan D6, about 6.5-7 GB) | Delete only on your explicit go; advice: filter the API now, delete later. **Silent: nothing deleted** | gap audit section 5 |
| Q22 | **End-of-day fix plan 1:** add to CLAUDE.md section 5: a replay used to advise a decision is re-based to the rules live on the decision day | Advice yes (it would have stopped tonight's wrong 35% advice). **Silent: not applied** | gap audit section 5 |
| Q23 | **End-of-day fix plan 2:** add to my memory file on quoting you: read my own reply in the 5 minutes after your message before writing a reading of it | Advice yes. **Silent: not applied** | gap audit section 5 |
| Q24 | **Shadow strategies should trade all day** (your asks of 18 Nov at 14:18:06, "It should trade all day, with whatever data, whatever rules it can be", and at 14:53:33, 15:11:58 and 20:58:31). No shadow strategy has traded on its own in 14 sessions: the drive is held by its confidence gate, the desk by its bar, macd_rsi by the cost gate ($6-7 against $3.00 on 5-day-plus contracts). Options: (a) lower `macd_rsi_min_dte` from 5 (a shadow row; the gap audit calls it "the cheaper question" behind macd_rsi's "no contract" [GA-D7, D-refute]; whether a shorter contract passes the $3.00 cost gate is not measured), so macd_rsi may produce priced what-if rows; the value is set by dry run first and only on your word; (b) a shadow-only act threshold, so the drive's and desk's picks count as their own shadow trades (code and a CLAUDE.md entry; it reverses the DESK-SHADOW-BAR rule that what-if rows never count as a strategy's record); (c) leave | Advice: (a) as a shadow row after your go, judged by tomorrow's review; (b) Friday with a brief. **Silent: nothing changes** | gap audit section 5 |
| Q25 | **Buy 12 months of Databento TSLA trade-and-quote history** (about $199 a month; above the $100 data guard) to test order-flow inputs at once | Not now (credence 2-6% that order flow helps). **Silent: nothing bought** | data report, data-refute |
| Q26 | **Research first, then report: should your LLMs write rules and propose tuning every day by themselves?** (your 18 Nov 23:16:45 question; my 23:18:14 question back was never answered) | Yes, research only, Friday. **Silent: not researched** | asks ledger A1 |
| Q27 | **Register tonight's shadow arms** (`long_term@cap500`, `@ext2`, `@ext3`, `@skip30`) in the nightly loop (your report-first rule) | Yes, after Q6. **Silent: not registered** | losing-trades report |
| LF, PD | The losing-trades decisions LF-1 to LF-5 and the pump-and-dump items PD-1 to PD-5 | See sections 9 and 10.2 | reports |

## 9. Rows of the 19 Nov master table that are still open (copied whole)
| Order | ID | What | When (ET) | Group and files | After | Your word | Brief or report | Done when |
|---|---|---|---|---|---|---|---|---|
| 29 | B6 | **G-llm build** (gates: your go; mains power; only if Q12 builds N15, else none): only N15's rulebook sentence and its pin (only if Q12 builds N15; otherwise no G-llm build and no sidecar restart). **N19 moved to Friday with N20** (no build brief yet; the report puts its read side under "your word, following build night") | after N15 (B5a), only if built | `src/tbot/llm/strategy_rulebooks.py`, `tests/test_strategy_rulebooks.py` | B5 (N15 part) | — | give-back brief §10.2 | as B1; sidecar restart at go-live |
| 48 | C18 | Backlog: RSI-turn shadow arm; grading shadow trades with the real exits; order-flow research | later | — | — | yours | — | — |
| 49 | C14 | Carried: sell intelligently (item 14); shadow learning under a halt (16); MACD/RSI cost-gate questions H5, H7 (20); learning loop T5.6 (11); test gaps F10 and item 18 mutants | later | — | — | — | 18 Nov plan | — |

## 10. Dashboard issues found by the live audit of 20 Nov (16:41-16:55 ET), not in any earlier row

Source: `docs/research/ui-audit-2026-11-20.md` (86 panels in 4 tabs, rendered in headless Chromium from the live bot,
GET only; the live and the join page scripts compared on the same payloads). None is fixed by tonight's join. Page
file: `src/tbot/web/static/index.html` unless noted. Each B row needs no decision; it waits for your "go".

| # | Issue | Phase | Fix |
|---|---|---|---|
| UI-N1 | **Strategy Lab NET loses its minus sign:** all 21 books that traded are losses, shown as plain dollars (API `-1683.0`, cell `$1683.00` in red) | B | Print `-$` for a negative net (`renderLab`, about line 5954); test `test_a_losing_lab_book_net_was_shown_without_its_minus_sign` |
| UI-N2 | **Raw JSON in a strategy box's "Potential" line** (`potentialLineHtml`, line 5074, `JSON.stringify`) | B | Draw a sentence from `status` and `reason` |
| UI-N3 | The Webull trades and positions tables show only the last 9 characters of the contract: a 300 put of 18 Dec and a 300 put of 15 Jan both read `P00300000` | B | Use `occLabel` (lines 3151, 3373, 3422) |
| UI-N4 | The "Losing trade" list on the Paper tab is oldest first in a small box: it shows September; the 18-19 Nov losses are about 50 rows down | B | Newest first |
| UI-N5 | "What is stopping a trade right now" ignores the market being closed (after the close it says "Binding now: news ..." as if live) | B | Say the session is over |
| UI-N6 | Data tab: a 42-minute-old chain is called "from the live chain snapshot" with no age or stale mark; put/call ratio and call premium share show a bare "-" with no reason; the chain table draws the 0DTE expiry that ended at 16:00 | B | Age and stale mark; say why a value is missing; hide expired expiries |
| UI-N7 | Stale texts: the Feature catalogue (`api.py:9381`) and the long-term caption say `long_term` is a "2 to 4+ weeks" hold (it is sold the same day); the catalogue marks `opening_drive` and `macd_rsi` "LIVE" though their tier is shadow | B | Correct the texts; read the tier |
| UI-N8 | The MACD/RSI switch text (`api.py:8808-8821`) hard-codes "09:35 to 15:00 ET", "10 entries a day" and "R17 guards the Tesla report of 21 Oct" (live: 09:35-15:55, 15) | B | Build the text from the settings |
| UI-N9 | 19 switches say "no description has been written for this switch yet" (`long_term_enabled`, `long_term_same_day_only`, `paper_loss_halts_enabled`, `paper_friction_budget_enabled`, `manual_close_enabled`, `rule_loop_enabled`, `shadow_auto_promotion_enabled` and others) | B | Write each description |
| UI-N10 | After the close the MACD/RSI reading says "before the 09:35 ET window" (`compute/macd_rsi.py:585-587`) | B | Say the session is over |
| UI-N11 | The TSLA MACD/RSI page mixes two clocks (the 09:26 pre-open look and today's bars) and misword "-5.1 points above the CALL line" | B | With row 9 (one edit of that page) |
| UI-N12 | "Top picks, graded" still lists the removed `strategy_space` (7 rows) and a dead "Pull-back (RSI)" (last graded 1,517 h ago) | B | Hide removed and dead strategies (row 8 covers only the proposals) |
| UI-N13 | Win/loss trend percentages look like returns ("5L (+150%)") but are count changes; the window is 28 days while the list says 30; one trade shown "at or above the 80% bar" | B | Label them as counts; one window |
| UI-N14 | Two labels that claim more than they know: Webull "Realised ... $1,292.00" is gross before fees (Account says $1,280.57 after fees); "largest correction $0.00 on one held contract" with nothing held | B | Say gross / net; hide when nothing is held |
| UI-N15 | The readiness text says "against the $1,000.00 float" and R7 says "5% of $1,000", while the Float panel says $2,000: which base do you want? R7's budget is a money rule; the silent result changes only the text | **C** | **Your word** |
| UI-N16 | The LLM history table says 9 Nov "No data" while the Daily review and Console tables show four reviewed rows for that date | B | Read the same source |
| UI-N17 | Unparsed model replies (`{"": "..."}`, `{}`) shown as discussion text in the LLM Console | B | Show "reply did not parse" (with gap audit rank 11) |
| UI-N18 | Cosmetic: the strategy box "Changes" column clipped at 150 px; the "LLM Console" link blue on dark; the `chart` factor "105%" is a multiplier (x1.05) | B | Fix the three |
| UI-N19 | The 12:05 MACD/RSI call reads "no-contract" on the Paper tab, yet the Shadow box lists a closed shadow trade of `TSLA261127C00390000` (-$15) from that bar: the shadow path may skip the cost gate on purpose; no panel says so | R | Research first |
| UI-N20 | "Paper trading, at a glance" counts 97 round trips; the header and "Every trade" count 96 (the 97 includes the simulator trade); the table under it shows `long_term` at 29 | B | One count, the simulator trade labelled |
| UI-N21 | "Shadow / learning, at a glance": the live-fill table (calibration's `path_performance`) shows `long_term` 9 trades, 78%, while the ledger holds 29 closed `long_term` trades with 21 wins (72%): the learner counts 9 of 29 real trades (a data gap, not only text; the known T5.2 item "which real long_term lessons the learner discards") | R then B | Trace why 20 trades are missing from `path_performance`; then fix the source |
| UI-N22 | The same table judges 1 trade against the 80% promotion bar ("`macd_rsi` 1 trade, 100%, at or above the 80% bar"); under 30 a result is "insufficient" (CLAUDE.md section 5) | B | Every row says "insufficient: n of 30" until n reaches 30 (extends UI-N13) |
| UI-N23 | Its footnote says "This table reads the same per-strategy grading the table below already shows", false after tonight's N7 (two records); still in the joined code | B | Remove or correct the sentence |
| UI-N24 | Its totals disagree: the first table sums to 478 trades and 38 wins (470 + 3 + 5; 37 + 1 + 0) while the block says "All time 473 graded, 39 wins" | R | Trace the two sources, then make them agree or say why they differ |
