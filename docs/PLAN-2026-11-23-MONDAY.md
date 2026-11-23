# Plan for Monday 23 Nov 2026

Written Fri 20 Nov 2026, 21:56 ET (clock read with `date`). This plan carries every open row of
`docs/PLAN-2026-11-20-EVENING-BUILD.md` (the operator's standing way of working: each day's plan carries yesterday's open
items, then adds the after-close findings). Sections 5 to 10 of the 20 Nov plan stay the detail for the rows they name.
Nothing here is built without the operator's word: his 20 Nov 14:30:02 ET words "once done let me know dont start building"
hold phases B and C.

## Update of Mon 23 Nov 2026, 04:50 ET (read this first; the text below stays as written on 20 Nov)

A read-only gap check of this morning (`docs/audit/research/friday-gap-status-2026-11-23.md`, local) found this plan stale:

1. **What is live now.** Waves 1, 2 and 3 went live on 21 and 22 Nov (`base_tsla` `973d15e3`, wave 3 at 22 Nov 09:12 ET). So rows 7, 10, 11,
   12, 16 to 19, 22, 29, 30 and 57, listed below as "to do" or "waiting", are LIVE. Monday is their first session. Wave 4 (six items) goes live
   this morning before the open only if every item passes every gate (his words, 04:34:27 ET: "make sure make no misyakes nefore market opens
   restart and make sure all are worlimng and bit is started"); an item that is not ready goes live after 16:05.
2. **S1, corrected baseline (refuter W1).** "24-44 s" is click to the `applied_at` stamp. Click to FILL was 35 s and 13 s on 20 Nov and 41, 50 and 58 s
   on 19 Nov. The board's V20-sell already reads `seconds_to_fill`. The venue's own order-to-fill time (11 to 13 s on 20 Nov) is not cut by the lane.
3. **S4.** Row 19 (the held read through a timeout-only pause) is LIVE, not "your word". Baseline 1 of 19 held reads sent (20 Nov).
4. **New in-session checks (the wave-3 records, no baseline yet):** the `long_term` entry read (`long_term: entry read ON, read_resend.` at boot;
   `entry read (read_resend): ...` lines; `meta.long_term.entry_read` on each entry order; cancels per fill against 2.0); R22 refusals in
   `long_term_prediction`; `long_term_gate_first` rows; the held read through a timeout-only pause (its INFO line); the desk's
   `signal_desk_silence` and `shadow_prediction_also` rows (first data today). Section 2 and 4 of the gap file give each check.
5. **Morning steps done:** M4 at 04:49 ET (`agy --hub` was at 0% CPU; it was stopped and the Antigravity app relaunched it at once: left
   running, 0% CPU, no language server); M3 browser schedule started 04:49 (06:10, 10:00, 13:00, 15:50, 16:10); M5 Webull monitor started
   04:49 (it records from 09:28). M1: the Mac is on mains power (90% at 04:45); keep the lid open (a closed lid sleeps the Mac, which stops
   the bot; `caffeinate -dim` prevents idle sleep only).
6. **Open with no plan:** 17 items, listed in section 8 of the gap file and in `docs/rules-daily/2026-11-20-compare.md` section 4. They are
   added to the plan as research rows after the go-live; none is built in market hours.

## 0. State at hand-off (20 Nov, evening)

| Item | State |
|---|---|
| Live bot | `base_tsla` = `32c4ed56` (tonight's join), PID 62059, restarted 21:33:09 ET. Boot: 0 Traceback, 0 ERROR; fast lane ON; watcher TSLA only; held read act; 6 in flight, 2 retries, cap 240 |
| Rollback | `ll/n-rollback-1120` = `909fc4c9` (rebuilt 22:04 on top of the docs commit `99493c58`; code = `6a426998`): fast-forward, then restart. After ANY commit on `base_tsla`, check `git merge-base --is-ancestor base_tsla ll/n-rollback-1120` first; if false, cherry-pick its revert onto the new tip |
| Ledger copy | `~/tbot-wt/ledger-backups/tbot-20261120-2123.sqlite3`, integrity ok (same disk: OPS-4) |
| Paper book | flat; 20 Nov: 8 lots, 8 wins, +$768.94 (5 independent windows) |
| Laptop | **on battery, about 48% at 21:45 ET, about 2.5 h left**. If it dies, the bot stops, and after a restart FileVault waits for your login (OPS-5) |
| Next sessions | Mon 23, Tue 24, Wed 25 Nov 09:30-16:00; **Thu 26 Nov closed; Fri 27 Nov closes 13:00** (the bot's own calendar, read tonight) |

## 1. Before the open, Monday (in order)

| # | Step | Who | By (ET) | Pass line |
|---|---|---|---|---|
| M1 | Mac on mains power, lid open, logged in (after any reboot, your login starts the bot) | **you** | Mon 06:00 | `pmset -g batt` says AC; the bot PID answers |
| M2 | The 06:00 restart booted `32c4ed56`: boot lines as on 20 Nov 21:33, 0 Traceback, 0 ERROR; the Mac's zone is New York (`date +%Z` is EST) | me | 06:10 | board V19-boot green |
| M3 | Start the scheduled browser check (`~/tbot-wt/browser_schedule.py`), so V19-browser has a 06:10 run | me | 06:05 | a run is recorded for 23 Nov |
| M4 | Stop `agy --hub` (Antigravity) and record its CPU (master row 43) | me | 06:15 | process gone |
| M5 | Webull data monitor started (`webull_quality_monitor.py --date 2026-11-23 ...`) | me | 09:28 | its CSV grows each minute |
| M6 | First watcher request is TSLA only; no SPY/QQQ bars file appears (board V20-no-etf) | board | 08:10 | V20-no-etf green |

## 2. In the session (read-only; the board and the hourly reviews)

| # | What is measured | Baseline | Pass line or what is reported | Board row |
|---|---|---|---|---|
| S1 | Sell click to fill (N16 fast lane) | 24-44 s (19-20 Nov) | p50 <= 6 s, max <= 12 s (plan Q13 default) | V20-sell |
| S2 | Warm priority window: median of per-read p90 age (N5 4/2, N23 P3); reads asking 0 priority symbols; `warm rows held H of T` | 248 s, 9% (20 Nov, 3/3) | under 300 s is green; above is reported, not a defect | V20-warm |
| S3 | Late cycles: each writes one `cycle_late:` line naming the slow step (N2, N3a) | 5 gaps on 18 Nov, none named | every late cycle named | V20-late |
| S4 | Held reads sent against skipped; breaker pauses | 1 of 19 sent (20 Nov) | reported (row 19 is the fix, your word) | none |
| S5 | `long_term` entry cancels per fill, by band | 2.0 (warm 16 of 23) | reported (rows 16, 57) | none |
| S6 | R21 refusal share; lots at once | 24% | reported | none |
| S7 | N22: `fetched_at` and `carried` written in the option book for Webull rows | new | both columns filled; `carried` None for other sources | by hand |
| S8 | Paper-loss watch (row 38): one chat line if the day's loss passes $300 or `long_term` reaches 5 entries | 7 and 8 entries on 19-20 Nov | the line is sent | `v19_money` with `TBOT_V_DATE` |
| S9 | The first trend-up or range day under the same-day rule (the paper record so far is two trend-down days) | none | regime tag in the daily record | rules-daily |
| S10 | The dashboard header after the restart: re-render (GET only) with no agent load; is "PAGE NOT CURRENT" gone? | seen twice on 20 Nov 21:4x under load | gone, or a cause named | row 58 |

## 3. After the close, Monday

1. The daily rule review of 23 Nov (`docs/rules-daily/2026-11-23.md`, README template, after 16:30), with section 5 checking each
   change of 19-20 Nov and the first session of the 20 Nov build.
2. The board's V20 rows and the 21 re-checked gaps (7 need this session): update the gap register.
3. The operator's decisions below, if he gives them; a build only on his "go".

## 4. Carried from 20 Nov: on your go (build order)

| 20 Nov # | Phase | Item | Detail | Needs | Status on 20 Nov |
|---|---|---|---|---|---|
| 8 | B | F-UI1 fee label, F-UI2 hide the two old `strategy_space` proposal rows, F-UI3 board columns | section 4 | — | to do |
| 9 | B | N24: the DEAD FEED and MACD/RSI page texts (brief first) | section 4 | — | to do |
| 10 | B | Record-only lines: L-C6 (the reason for each manual Sell), L-C7 (the effective R6 spread line at boot and on `/api/switches`), S-C2 (why a what-if recorder wrote nothing), S-C3 (no 400-character cut in stage text), S-C7 (why each desk signal is silent), S-C8 (a MACD/RSI signal counted once), S-C4 (the review's what-if table by move and side), F-S8 (the Sell attempt's own time) | sections 4 and 6 | — | to do |
| 57 | B | RD20-1 to RD20-5 from the 20 Nov rule review (record and report only): count paper lots by non-overlapping windows (8 called independent, 5 are); list lots with no cost breakdown (3 of 15); a per-lot excursion table; the quote age and stamp in the entry order's meta (touches the paper order meta: review and verifier); the Postgres mirror's failure windows in the daily record | `docs/rules-daily/2026-11-20.md` section 4a | — | to do |
| 29 | B | N16 slice 2: `mark_expired`, the stale-request cleanup, the reconcile-skip rule R (a stale pending Sell row can sell a later re-buy of the same contract) | section 7 | — | to do |
| 12 | B | F-L1b: bound the Sell lane's post-pass wait for the write lock (money path: review, verifier, suite) | section 4 | — | to do |
| 7 | B | F-19b: item 19's test gaps (mutant M18, a weak test name) | section 4 | test only | to do |
| 11 | B | F-SW1: StockTwits off, with the reason in code (CLAUDE.md section 8) | LF-2's silent result: off unless you say keep | — | to do |
| 30 | B | Join verifier's and group verifiers' follow-ups: `/api/positions` says "unknown" when the pending-Sell read fails (G-spy N-4); a TSLA-only symbol list on the watcher's bar lane (G-spy N-1); the E7, E10, E12 limits of the Sell lane (G-exit) as a brief | join notes | — | to do |
| 31 | B | N2b and the loop brief's follow-ups (the tail on its own thread; pre-tick reads and the held-watch tick that can still hang); N13 follow-ups (remove the 12 inert per-symbol dials; data-coverage W3; the web report's stale-flag rule) | section 7 | — | to do |
| 44 | B | Friday builds from 19 Nov section 10.3 that lost their row: N22's readers (gap audit rank 4); a record-only log of lost warm batches (rank 7); own-trade window counts (rank 10a); measure `reasoning_tokens` for the daily review's reply cap (rank 11); the page poll and route caches (rank 19); red notes in the cycle table (GA-B1); PD-2 (record of big fast moves: section 3 says no word is needed) | completeness check L4 | — | to do |
| 45 | B | Gaps with no row: GA-B13 (the order host timed out 10 times at night), GA-B14/B25 (the suite runs with the halts on and one request in flight: a canary test per area), GA-AC1 (`docs/BUILD-STATUS.md` stale since 19 Nov), GA-C4 (docs say stop 0.25 and 2 fires; live is 0.20 and 10), GA-C22 (report break-even and the manual-sale net each night), GA-C17 (exit spread 1.8 times the entry spread: report), GA-D10 (the tuner's targets use winners' medians), GA-D22 (what-if P&L carries no fees: 369 of 369 rows), GA-D17 / UI-17 (an all-unclear daily-review panel reads as NOT_TOO_STRICT: unknown read as no), GA-C13 (gain shown on the mark, not the bid), the council writes no board (ran 00:01; the paid file is 0 bytes), the candidate-test chain has no start (R9), PG-P11 (an undated-gap path in `cadence._gap_view`), the N16 slice-1 limits E6, E8, E11 (accept or fix), the review notes S4, S10, S12, L4, L7, L8, the config.py comment that still names SPY and QQQ (join verifier), R-B12/R-B13 (two after-close reports with no independent check) | gap register "open, not in plan"; completeness check M6 | — | to do |
| 50 | B | PD-5: mask the sealed TSLA tape year (after 2025-09-16) in every study's loader, by code (lesson of 19 Nov) | gap register PARTLY, section 3 | — | to do |
| 55 | B | Test-environment flake found by tonight's suite: `tests/test_rehearse_open_script.py::test_the_default_fixtures_and_out_folders` fails when HOME sits under `/tmp` (macOS resolves it to `/private/tmp`, so `ns.out` and `ns.fixtures / "out"` differ); it passes alone with a resolved HOME (76 passed). Make the test compare resolved paths | suite on 316fca0a, shard 2 | — | to do |
| 14 | R | Research, report first, no code: F-R1 (silent desk signals), F-R2 (STALE chip at 16:10), F-R3 (shadow trades with good data), F-R4 (news latency), F-R5 (continuation test), F-R7 (Tesla-SpaceX merger: R17 calendar, the TSLA literals, the non-standard-root refusal), F-19a (37% of desk what-ifs lost to drive rows), F-L2 (the Sell pass length), a refuter on the 19 Nov rule review's claims (L-C1, L-C3) | sections 4 and 6 | — | to do |
| 47 | R | Five gaps of unknown status, each with what settles it (gap register): the 126 s cycle gap of 19 Nov 11:06 (the files disagree on the measure); the cost of the 9b priority pass; the two validation boards disagreeing at one minute; test groups that run only after 16:05 (V2, V5-V8, J22) | gap register | — | to do |
| 53 | R | GR-5: `long_term_prediction.risk_allowed` changed meaning at the 19 Nov restart (R7 is off for real-tier `long_term` buys), and `long_term` became same-day: every reader of `long_term` outcomes (tier promotion, the council inputs, the daily review DR-6a) must treat 19 Nov 2026 as a break, per CLAUDE.md. Check each reader and say which do | gap register GR-5 (found missing by the validation at 14:46) | — | to do |
| 33 | R | Every other carried item, one row each, with its owner: section 7 (from the 19 Nov plan, section 6) | section 7 | — | to do |

## 5. Carried from 20 Nov: your word (decisions)

| 20 Nov # | Phase | Item | Detail | Needs | Status on 20 Nov |
|---|---|---|---|---|---|
| 16 | C | L-C1 + L-C2: price a `long_term` entry off a fresh read of the picked contract, re-send once on a cancel | 24 of 34 warm-band entries cancelled on 19-20 Nov. Advice: yes. Silent: not built | **your word** | waiting |
| 17 | C | L-C3: gate-first picker (R6, R9, R14, R15, R21 before ranking) | 287 of 302 cycles refused the one pick. Advice: yes, measured in shadow first (it buys more, not better). Silent: not built | **your word** | waiting |
| 18 | C | L-C4: no opposite-side lot while one is held | Advice: yes. Silent: not built | **your word** | waiting |
| 19 | C | L-C8 / Q11: the held read keeps working through a timeout-only pause | Advice: yes. Silent: not built | **your word** | waiting |
| 20 | C | LF-1: `long_term_max_cost_per_contract` 500 with `long_term_capital_dollars` 1000 | Halves the worst loss in the replay (n=3 days). Advice: shadow first (needs Q6). Silent: no change | **your word** | waiting |
| 21 | C | F-N4: the 16 s read wall, cut tonight: (a) never earlier than R4, no back-off in a long hang; (b) count a cut-off request as a failure; (c) study a third design | Advice: (c) research first. Silent: research only | **your word** | waiting |
| 22 | C | DR-5 to DR-7: build the daily review process (change ledger, 1/5/20-session look-back, no repeat of a failed change, runs after each close) | Advice: after the DR-4 report. Silent: not built | **your word** | waiting |
| 24 | C | S-C1: `macd_rsi_min_dte` 5 -> 0-1 | 5 DTE was your 18 Oct design. Advice: no for now. Silent: no change | **your word** | waiting |
| 25 | C | Carried decisions: Q2 (item 30), Q3 (N20, N19), Q4 (N21 VIX), Q5 / Q9 (more warm requests, a second feed), Q12 (N15 give-back on paper: advice shadow only), Q13 (open Sell questions), F-D1, F-D2, F-S2, W-1, F-R6 / Q26, F-L1 / Q27, LF-3, LF-5, PD-2 to PD-4, L-C5, R-B12b-4 | sections 0-4 | **your word** | waiting |
| 34 | C | Every open decision Q1-Q27 with its silent result: section 8 (copied from the 19 Nov plan, section 2); also LF-4 (SPY/QQQ/futures as an input only: advice not now), PD-1 (do not build sell-the-pump: your decision), C17b (every-trade view phase 2, section 4) | sections 4, 8 | **your word** | waiting |
| 40 | C | The shadow tuning lines of each review (my 19 Nov 00:32:21 promise "I'll apply the shadow tuning steps by hand after each close"): tonight's open line is TIGHTEN `macd_rsi_rsi_low` 45 -> 44.3 (n=1, effect nil); held by your 14:30:02 words until your word | completeness check L2; `docs/rules-daily/2026-11-19/B-shadow.md` | **your word** | waiting; 20 Nov (21:45): the rule's line TIGHTEN `macd_rsi_rsi_low` 45 -> 44.3 was NOT set: a no-op (0 of 23 signals ever sat in 44.3-45) that would restart the learning window. Set it only on your word |
| 41 | C | Shadow arms `long_term@stop25` (stop 0.20 -> 0.25) and `long_term@dte21`, with `long_term@floor_ride` (sell back at +8% after +12%; ride past +15% on a raised floor), registered beside Q27's arms after pre-registration; judged only once the nightly loop runs | completeness check M4, M5 | **your word** | waiting |
| 46 | C | G2: R6's spread line is the take-profit dial (0.15 / 4 = 3.75%); setting the dial to 0.20 switches R6 off in practice. Decouple the line, or pin the dial's bound? | rules-daily G2; completeness M6 | **your word** | waiting |
| 49 | C | E7 / X-N1: the one stale-priced Sell path that remains (a cycle sells a requested lot off a book quote of any age when its forced read also fails): accept it as a known limit, or have the cycle hold the lot instead | gap register PARTLY; CLAUDE.md N16 entry | **your word** | waiting |
| 52 | C | Six plan items that read differently from your words (the transcript check, note N1): Q24 "It should trade all day" (no shadow strategy has an own trade); Q3/Q7/Q26 the minute record and new rules (moved later); Q2 item 30 automatic daily tuning (not built); Q12 give-back "I want to avoid these kinds of things" (not built); N16 "It has to be instant" (built with a target of p50 6 s, not instant); "we have to enhance the rules" (every paper change is phase C) | completeness check A18, A40, A46, A57, A58, A76 | **your word** | waiting |

## 6. Carried from 20 Nov: your action

| 20 Nov # | Phase | Item | Detail | Needs | Status on 20 Nov |
|---|---|---|---|---|---|
| 23 | C | Q6: install the nightly learning loop (two LaunchAgent commands you run) | Needed by LF-1, L-C5 and every shadow rule. Advice: yes | **your action** | waiting |
| 32 | B | B10: run the nightly learning loop once by hand (after Q6, row 23) | 19 Nov plan row B10 | 23 | to do |
| 13 | B | F-OPS1: a scheduled read-only copy of the live ledger | needs your LaunchAgent commands | your action | to do |
| 42 | C | "remove ngrok" (your 18 Nov 21:08:02 words): ngrok and cloudflared are stopped but still installed, and an ngrok config file exists. Uninstall both and revoke the tunnel token in your account? Nothing is deleted without your word | completeness check M2 | **your word** | waiting |
| 43 | C | Antigravity (your 18 Nov 21:25:54 words "remove it"): `agy --hub` still runs and the VS Code extension `google.google-antigravity` is installed. Disabling the extension is your action; each night at the start of a build I stop `agy --hub` and record its CPU | completeness check M3 | **your action** | waiting |

## 7. Carried from 20 Nov: running

| 20 Nov # | Phase | Item | Detail | Needs | Status on 20 Nov |
|---|---|---|---|---|---|
| 56 | R | Gap hunt of tonight (his words about 21:1x ET: "just do it, dont have to wait do reaseach and find all gaps"): six read-only researchers, 69 NEW gaps (paper 6, data 11, learning 12, in-session page 17, operations 10, rules 13); three refuters check each one; the confirmed ones become rows here with a check for later | the gap register and the plan as the known list | — | running: refuters |
| 38 | A | **Paper-loss watch while the halts are off** (my promise of 18 Nov 12:41:21, lost from the 19 and 20 Nov plans; found by the transcript check): at every hourly review and at 16:08, run `TBOT_V_DATE=<today> python3 ~/tbot-wt/check_v_rows.py v19_money`; if the day's loss passes $300 or `long_term` reaches 5 entries, one chat line to you; the same line goes into section 1 of every `docs/rules-daily/<date>.md`. Read-only | completeness check M1 | — | running daily. 20 Nov close: +$768.94, 8 entries (the 5-entry line passed; 7 on 19 Nov); lowest marked equity -$102.55; no halt |
| 27 | A | After-action review of today (the AAR loop): lessons to `docs/LESSONS.md` (a test built on an invented string; a verifier's here-document that ran words in the live checkout; a time I typed before reading the clock; N4's two fix rounds) | his 18 Nov ask | — | to do |
| 28 | A | The Monday 23 Nov plan: carry every open row of this file, plus tonight's findings | the daily carry-over rule | 27 | to do |

## 8. Tonight's gap hunt: confirmed gaps (20 Nov plan row 59)

63 gaps from six read-only researchers, each checked by an independent refuter against the live code (`32c4ed56`): 56 confirmed
(31 with a lower severity than reported), 6 already known, 1 fixed tonight, 0 refuted. None confirmed changes a real or paper order.
One row a gap: `docs/research/gap-hunt-2026-11-20/summary-table.md`; summary and evidence: the same folder. Added 22:02 ET.

**Time-sensitive (before Fri 27 Nov):**

| Id | Gap | Phase |
|---|---|---|
| RULES-8 | `Bar.is_regular_session` hard-codes 09:30-16:00 (CLAUDE.md section 1 says never). On Fri 27 Nov (13:00 close) a 14:00 bar reads as in session. Live today is inert because Webull tags every row; nine modules read it | B, before 27 Nov |
| DATA-4 | The macro event calendar ends at the CPI of 10 Dec 2026 (20 days); no row owns its extension | R (primary sources), then B |
| OPS-9 | The board's scripts use weekdays and fixed hours: a false red on Thu 26 Nov, a wrong "after the close" on Fri 27 Nov | B (tool) |

**Your word (decisions):**

| Id | Gap | Note |
|---|---|---|
| PAPER-2 | No resting stop at Webull: if the bot process stops, nothing closes an open lot (known: BUILD-STATUS row 72, EXITS-v2 G-C) | money path; it matters most when the laptop may sleep or die |
| OPS-5 | After a reboot (FileVault on, no auto-login) the bot stays down until you log in | a fix trades away a security setting |
| OPS-8 | The Mac's firewall is off; another project's services listen on all interfaces | the bot itself listens on 127.0.0.1 only |
| OPS-4 | No copy of the ledger off this disk (the mirror holds 13 of 59 tables; no Time Machine destination) | known as F-OPS1 / row 13 |
| DATA-5 | Terms of use of some news sources not verified (known since 20 Sep) | |

**Build on your go (phase B), by family:**

| Family | Ids | What |
|---|---|---|
| Postgres mirror | OPS-1 = RULES-9 = UIS-13, RULES-10 | close a dead connection on any error (5 nights stalled for hours); `connected` must mean the last write worked; `gex_levels` is never copied, so `behind_rows` never reaches 0 |
| Restart seeding | RULES-2 | the restart counts `long_term` fills in R16's day budget: a mid-session restart on a `long_term` day refuses the shadow proposers (shadow rows only; latent) |
| Eastern dates | DATA-1, DATA-2, LEARN-9 | the daily review's inputs use UTC-date windows (on 19 Nov the GEX sign flips); partial pre-open and after-close books read as "the day" |
| Learning grades | LEARN-1 to LEARN-8, LEARN-10 | lots dropped by the `impaired` stamp; resolution at entry + 60 min; cancelled orders graded as trades; manual Sells not marked; three definitions of a degraded session; empty answers counted; `n_trials=1` |
| Page | UIS-1 to UIS-14, PAPER-4, UI-N25 | a held lot's mark and age the same on every panel; blind exits shown; the Paper tab explains the news path while `long_term` trades; the per-trade cap shows $800 while `long_term`'s is $1,000; "PAGE NOT CURRENT" after a slow refresh |
| Rule loop | RULES-3, OPS-3 | the frozen config replays R9 at 1,200 s (live 300 s); the 1 GB swap floor (before you install the loop, Q6) |
| CLAUDE.md text | RULES-1, RULES-4 to RULES-7, RULES-11, RULES-12, PAPER-6 | five live overrides with no entry; 10 cited paths gone; quotes not verbatim or dated wrong; FRIDAY-MODE still says $5,000 |
| Records | PAPER-1, PAPER-3, PAPER-5, DATA-3, DATA-6, DATA-8, DATA-9, RULES-13, OPS-6, OPS-10 | a false ERROR line; no send or cancel instant in the order record; news stamped late; polite polling; the Switches page lacks the string modes |

**Research first (phase R):** DATA-7 (the monthly expiry day as a regime tag), LEARN-11, UIS-11, and the R parts of OPS-3, LEARN-2,
LEARN-6, LEARN-10 and UIS-9.

## 9. Not claimed

No row here is shown to make money. The 20 Nov build's effects are not measured until the Monday session; every model figure
in the CLAUDE.md entries (warm age 265-480 s, the Sell estimate 5-7 s) is a model.
