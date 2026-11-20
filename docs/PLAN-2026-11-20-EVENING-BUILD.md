# Plan for the evening of Fri 20 Nov 2026 (draft)

**Draft started 19 Nov 2026, 16:43 ET** by the end-of-day review (item N18). It is finished after tonight's
go-live (19 Nov plan, row B18): every item of `docs/PLAN-2026-11-19-EVENING-BUILD.md` that is not built and
verified tonight moves here with its state. Nothing in this file is built before the operator says "go"
(his rule, 19 Nov 15:36:49 ET).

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
