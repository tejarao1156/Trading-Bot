# Plan for the evening of Wed 18 Nov 2026: long_term same-day sale, sell intelligently, learning

> **Superseded on 19 Nov 2026:** every open item of this plan is carried in `docs/PLAN-2026-11-19-EVENING-BUILD.md` (section 6). This file's live box stopped updating at 10:43 ET on 19 Nov.

**Version 6, written 18 Nov 2026, 12:40 ET.** It applies review rounds 4 (12:14-12:25) and 5
(12:27-12:39). Round 5 found that a "ride" rule left switched off cannot learn from live trades, so item
14 is not built tonight (6.14). Item 4 is being built since 12:27; items 5 and the rest follow round 6
(section 6.5 only). Versions 1-5 are saved in `~/tbot-wt/PLAN-2026-11-18-EVENING-v*.md`.

## Live status (refreshed every minute)

<!-- LIVE-STATUS:START -->
**Last ping:** 2026-11-19 10:43:54 ET · **Live bot:** up (PID 18397) · **Laptop:** **on battery**, 100% · **Load:** 2.4 · **Test processes:** 0 · **Free disk:** 144 GB · **Free swap:** 0.0 GB

**Overall: 91% complete, ETA 16:12 ET** (% and ETA are estimates: time used against each step's planned time; a running step shows at most 95% until it is done)

| # | Step | Status | % complete | ETA (ET) | Agent activity | Note |
|---|---|---|---|---|---|---|
| H1 | Hourly validation review 10:15 (board updated 10:11, fresh) | done | 100% | done 10:19 | — | 8 red. O1 false red: its check read the 17 Nov plan (heartbeat stopped 01:15); pointed at this file, passes. O2/W14/J14: Webull data monitor was not started after the laptop restart; started 10:16 (PID 44612, --restart-allowed no), verdict KEEP (0 rate-limit, 14/15 usable). V19-data/J37: item 9b warm-priority p90 age median 368 s over the 300 s line: rotation, not a frozen stamp (fetched p90 tracks it); 60 of ~210 symbols a read. W5/J09: 18 Nov review failed on OLD code (fix 69fd761b/c5c6ced5 not in fcef0c2c); fix live since 06:18 (sidecar 18516); first test about 16:15. Laptop ON BATTERY since about 10:15. |
| DX | Dashboard alerts and shadow numbers: read-only diagnosis (report docs/research/dashboard-alerts-missed-cycles-2026-11-19.md) | done | 100% | done 10:19 | — | MISSED CYCLES = 18 Nov gap shown 24 h without its date (0 gaps today). Loop report missing: nightly loop not installed; no automatic pause exists (T5.6 not built). Shadow numbers empty: all 52 rows today are what-ifs (not counted in boxes by design), first result due 10:33. Fixes A-E, H proposed for tonight, wait for his word. |
| WCH | Read-only watches today: CPU sampler (to 16:10), what-if grading check 10:37, sale window 15:27-15:50 | running | 9% | 16:12 | — | ~/tbot-wt/cpu-2026-11-19.csv; one long_term lot open (TSLA261218P00355000, paid 9.15) due for the same-day sale from 15:40. |
| V | Tomorrow's validation board (V-rows) and runbook; board loops restarted after the restart | running | 95% | 10:58 | — | Board loops and browser schedule started 06:19 (runs at 10:00, 13:00, 15:50, 16:10 ET; the 06:10 run was done by hand at 06:20). Same-day sale watch 15:40-15:50 ET. |
| CLK | Jev clock-check fix: build, review, verify, then base_tsla fast-forward + sidecar-only restart BEFORE 04:00 ET | held | — | — | — | Parked 22:43 by his word ("worry about jev later complete what all in build pipeline"): builders stopped, branches ll/clk and ll/jev kept; nothing live, no model call. |
| G | Restart bot and sidecar (flat, before 05:45); item 7 setting; end-to-end test | done | 100% | done 06:22 | — | LIVE 06:18 ET on 0514e49d (his 01:09 "go live before open"): blue-green PASSED (14/14); settings rows 400 and 0.20 written and read back; bot restarted PID 18397 (API 200 after 30 s), every new switch in the boot log, 0 errors; sidecar PID 18516; 8 rules registered (trials 94); 110/110 GET routes 200; real-browser check 8 green, 0 red, 1 orange (no lot open), 0 JS errors, minute-24 fixed. Rollback ready: ll/m-rollback-tonight ad8618b8. |
| T19 | Item 19: a shadow-only act bar for the signal desk (H1), and the drive's what-if row cap (H2) | done | 100% | done 05:45 | — | Joined. Verifier cut short by the shutdown; review (no path to an order; on/off identical in 96 configs; cycle <1%), fix round (8 mutants caught) and both full suites stand. |
| J2 | Join: K + B + C + A + items 17/18 + 19 on ll/m; full suite in 3 parallel parts (~1 h); rollback branch and proofs | done | 100% | done 05:45 | — | ll/m 0514e49d. Full suite 2 (05:33-05:45): 19,428 passed, 1 failed = the known sandbox path test (fails the same on today's code in a /tmp sandbox). Suite 1 found 5 guard failures, fixed. Rollback branch ll/m-rollback-tonight to be rebuilt on 0514e49d at go-live. |
| A | Group A: item 4 (own commit), then item 5 after round 6 (item 14 not tonight) | done | 100% | done 00:51 | — | VERIFIED WITH NOTES 00:51 (Opus): nothing unsafe; same-day sale at 15:40:00 and hold-and-retry with no fresh bid; late-entry cut 15:29 / 15:19; prod keeps every halt, R7 and same-day by 7 routes; R7 fix works incl. restart; 22 of 22 mutants killed; 8,156 tests pass. Joined (ee7ec742 in ll/m). Later: a test for a restart after the UTC rollover (F10). |
| T18 | Item 18: end-of-day review script (facts, why-not funnel, opportunities, hypotheses) - research done, building | done | 100% | done 00:12 | — | VERIFIED WITH NOTES 23:58; joined ll/m 00:12 (071f8fa9). Later: pin tests for 5 survivor mutants, a sticky retire, one report sentence. |
| R1 | Research: long_term same-day sale and other rules (read-only) | done | 100% | done 10:56 | — | Done 10:56: same-day sale on the 6 overnight trades -$15.80 vs -$280.80; replay mixed; target +25%/+20% and 7-21 DTE held in most sets; build design ready |
| R2 | Research: automatic parameter learning, safe for production (read-only) | done | 100% | done 10:55 | — | Done 10:55: nothing learns today (data and outcomes never meet; 12 proposals all insufficient); design: one learner via pre-registered arms in the rule loop; 8 decisions for you |
| R3 | Design: items 5, 6, 7, 9a, 9b (read-only) | done | 100% | done 11:06 | — | Done: designs for 5, 6, 7, 9a, 9b; corrections (halt needs 30 days here; band is 22-58 days; 9a not safe at 20 s) |
| R4 | Design: item 14 (sell intelligently: give-back and trend-turn for long_term) and tonight's shadow arms (read-only) | done | 100% | done 11:49 | — | Done: give-back and trend-turn cut winners in the replay (-$20 to -$434); give-back on at 5%, trend off; shadow-capture defect found |
| W3 | Web research: new rules for the strategies (your 11:51 ask) | done | 100% | done 12:10 | — | In; folded into 6.14 and 6.15 |
| W2 | Web research: practitioner methods and backtests on exits | done | 100% | done 12:10 | — | In; folded into 6.14 and 6.15 |
| W1 | Web research: academic evidence on intelligent exits (your about 11:50 ask) | done | 100% | done 12:10 | — | In; folded into 6.14 and 6.15 |
| P2 | Plan version 2: one section per item from the three briefs | done | 100% | done 11:09 | — | Version 2 written 11:09 |
| RV | Review rounds: two fresh reviewers a round until the stop rule holds | done | 100% | done 12:52 | — | Rounds 1-6 done; round 6 (item 5) found nothing blocking; the stop rule holds for every item built tonight |
| D | 16:08 day verdict; fix the board's stale section | done | 100% | done 16:10 | — | 16:08 verdict KEEP R4 (94% usable minutes, 0 rate-limit, 0 errors, 23 short pauses). Board's not-built list corrected (features.json). 16:12 first end-of-day review by hand: docs/research/eod/2026-11-18-by-hand.md |
| S1 | Step 1: docs commit D2; R4 rollback re-pointed | done | 100% | done 11:58 | — | D2 fcef0c2c (proof 1 ok); ll/r4-rollback -> e8e571bd (D2 + D's code; proofs 4, 5, 6 ok; one-liner tested on a clone) |
| S2 | Step 2: staging K = D2 + L2 + L3 + L8 group 1 + group 2; their tests through the guard | done | 100% | done 12:09 | — | K 0613ef92; 863 passed (11:59-12:09, through the guard) |
| B | Group B: items 9b, 13 - build, review, fix, verify | done | 100% | done 16:52 | — | READY e4a6d544: independent verifier VERIFIED WITH NOTES (16:52). Item 13: 6,534 send sequences old vs new, breaker state equal in all; after a 429 the new code sends nothing (old did in 1,412); in-flight rows kept. Item 9b: old vs new equal with no window; warm priority as designed; unstamped quotes left out of the percentiles; Eastern dates. 14 of 14 mutants killed; 327 tests pass (16:06-16:08). Notes for the join: (a) the CLAUDE.md entries for 9b and 13 are not written yet: the integrator writes them; (b) the priority pass costs about 0.11 ms a warm row (about 100 ms a read live, unmeasured): watch it on the first live reads. |
| C | Group C: item 8 seed arms and item 10 phase 1 (report script, pre-registration note) | done | 100% | done 14:47 | — | READY a08199c8: verifier VERIFIED WITH NOTES (21 mutants killed; 74 tests pass; read-only confirmed). Note for Thursday: 'a bid existed and was not recorded' is an inference (a simulated paper fill is another explanation) |
| T17 | Item 17: every trade in the bot's own dashboard (design review, then build after group A) | done | 100% | done 23:07 | — | VERIFIED 23:05 (7 of 7 fix mutants caught; 2,323 page tests pass incl. real browser; live route 0.07 s, 101 KB; 18 Nov numbers correct). Merged into ll/m 23:07 (30325b9b). |
<!-- LIVE-STATUS:END -->

## 00. LIVE, 19 Nov 2026 06:18 ET (written 06:22 ET)

| Check | Result |
|---|---|
| Code | `base_tsla` fast-forwarded to `0514e49d` (items 4, 5, 8, 9b, 10, 13, 17, 18, 19 and the CLAUDE.md entries) at 06:16 ET, his word at 01:09 ET ("go live before open") |
| Full suite | 19,428 passed; 1 failed = a sandbox path test that fails the same on the old code (suite 1 found 5 guard failures from items 18 and 19, fixed in 0514e49d) |
| Blue-green | PASSED: boots, 2 cycles, Webull armed, replay ok, 14/14 endpoints |
| Restart | bot PID 18397 at 06:18, API 200 after 30 s; 0 error lines; boot lines: same-day sale ON, paper loss halts OFF, paper R7 for long_term OFF, desk shadow bar ON, rule loop ON, Apply gate ON, held watch ON, warm priority read working; all times ET |
| Sidecar | started 06:19 (PID 18516), first model call 200 |
| Settings rows | drive what-if cap 400, desk floor 0.20 (back from my 0.0 mistake): written, read back, in effect |
| New rules | the 8 approved shadow rules registered (trials 86 to 94) |
| End-to-end | 110 of 110 GET routes 200, none slow; the trades view serves today and 4 earlier days |
| Browser | real Chromium: 8 green, 0 red, 1 orange (no long_term lot open to read), 0 JS errors, minute-24 times correct; screenshots `~/tbot-wt/reports/browser-check/0620/` |
| Validation | board loops and the browser schedule running (10:00, 13:00, 15:50, 16:10 ET); the same-day sale watch at 15:40-15:50 ET |
| Rollback | `ll/m-rollback-tonight` = ad8618b8 (proofs A and B): `git merge --ff-only ll/m-rollback-tonight` + `launchctl kickstart -k gui/501/ai.wybe.tbot`, only on his word or a failed check before 08:30 |
| Not done | item 19's independent verifier was cut short by the shutdown (review, fix round and both suites stand); the Jev items are parked; the nightly loop is not installed |

## 0. Safe stop, 18 Nov 2026 17:05 ET (your words: "safe stop")

All build work is stopped: the four builders, every test run, the two validation board loops and five old wait loops. Nothing was merged, restarted or set. Still running: the live bot (PID 96651, the 14:22 code with the lenient shadow rows; no position open), the LLM sidecar, and the two heartbeats that write the status line. The 06:00 restart boots `base_tsla` fcef0c2c, the code that runs now.

| Branch | Head | State |
|---|---|---|
| `ll/ga` (items 4, 5) | 7a8798c9 | Item 4 reviewed (MERGE) and its fixes done; item 5 checks and review not finished |
| `ll/gb` (items 9b, 13) | e4a6d544 | Verified; ready to join |
| `ll/gc` (items 8, 10) | a08199c8 | Verified; ready to join |
| `ll/i17` (every trade on the dashboard) | 51768bac + 2 uncommitted files | Code done; tests, review, verifier not finished |
| `ll/i18` (end-of-day review script) | f785f4d3 + 5 uncommitted files | Tests and the live trial not finished |
| `ll/i19` (desk shadow what-if rows) | 7a8798c9 | Nothing built yet |

To resume: restart the builders from these heads, then the join (notes in `~/tbot-wt/JOIN-NOTES-2026-11-18.md`). 

**Resumed at 20:46 ET (your word: "continue").** The four builders were resumed with their context; their stopped test runs are run again. Item 5 has its adversarial review now (Opus, under your "Opus for A"). The validation board loops stay off until the join's full suite is done, then they are restarted for tomorrow's hourly reviews. **Answered (a) at 22:50 ET:** "can you push the long term changes for paper aswell?" Items 4 and 5 go live on paper with tonight's restart (after item 5's fixes are re-verified and the full suite passes); no rollback rows. (Recorded in docs/BUILD-STATUS.md, In-session authorisations.) **If your answer had been (b):** items 17, 18 and 19 are built on top of group A's commits, so the code is joined anyway, and items 4 and 5 are switched off at the restart by their rollback rows (`long_term_same_day_only` false; `paper_loss_halts_enabled` true and `paper_friction_budget_enabled` true, which keep the halts and R7 on): paper then runs as today. Your (a)/(b) answer is still needed before items 4 and 5 go live.

## 0b. Travel, 18 Nov 23:36 ET (his words: "trvalling with me for sfo", "i will be in sfo in next 3 hrs")

The laptop that runs the bot is in the air with him, landing about 02:40 ET. Rules for tonight and tomorrow:
- If the laptop sleeps, every agent and test pauses; nothing is half-live (`base_tsla` moves only at go-live). The bot keeps today's code; the book is flat.
- Go-live (fast-forward, blue-green check, restart of the bot and sidecar) only if it can finish by 05:45 ET. If the laptop is not back online by about 04:30 ET, go-live moves to Thursday after 16:05 ET; the bot runs today's code on Thursday (the same-day sale and paper changes wait a day). No restart near the open.
- He was asked to set the Mac's time zone to New York by hand (the 06:00 morning restart uses the Mac's local time: on Pacific time it would run at 09:00 ET).
- A 12-hour `caffeinate -dimsu` keep-awake was started at 23:36 ET (it cannot stop sleep with the lid closed).
- Thursday: the laptop must stay open, plugged in and online 09:30-16:00 ET (06:30-13:00 PT); the stop and the 15:40 ET same-day sale need the bot running.

## 0c. Saved for the laptop restart, 19 Nov 00:56 ET (his words: "i might have to restart my lcapotp for ime cahnes to get applied so safe save all items so that when i say go you can start")

- Everything is on disk: the join branch `ll/m` 071f8fa9 holds every item (A, B, C, 17, 18, 19, CLAUDE.md entries); all verified except item 19 (its verifier was still running).
- The session scratch (status data, heartbeats, research files, the verifiers' probes) was copied to `~/tbot-wt/saved-2026-11-19/` because a restart clears /private/tmp.
- On "go": `~/tbot-wt/RESUME-2026-11-19.md`, step 0 the time zone (New York), then item 19's verifier and the full suite. **Go-live window changed by his word at 01:09 ET ("go live before open"): 06:15-08:30 ET**, checks done by 08:30, a manual rollback by 08:30 if any check fails; nothing after 08:30 (docs/BUILD-STATUS.md).
- After the restart the bot starts by itself on today's code (flat book); the LLM sidecar must be started by hand.

## 1. Your words today, and what each one covers

Copied from the session transcript; Eastern times.

| Time | Your words | Covers | Does not cover |
|---|---|---|---|
| 10:23 | "So in the paper trading in the shadow trading, can you tweak the values and restart it because it is losing some money, right? Can you understand why it is losing money? Don't change in paper trading. Change in shadow trading. And none of the other strategies are doing any trading, right? Can you see why they are not trading? Today as well," | Item 7 (shadow values, set at the restart); the answers in section 3 | A paper change. Your later words (10:30, 10:32, 11:22, 11:24) ask for paper changes by name: items 4, 5 and 14 |
| 10:32 | "In the long term, what I have identified is, if you're doing overnight trading, if you're not selling by the end of the day, next day morning it is not able to predict where the market is going. So what you can do is, you can ignore, write a rule where it has to be sold in that day. That's the one of the rule. And can do a research where what we can enhance in a long term trade. What rules we can write for better efficient trading. And you can say to start trading again." | Item 4 (paper); item 8 (research) | "you can say to start trading again" is read as "say when trading starts again": nothing has halted the bot; R7 blocked new buys today; trading resumes at tomorrow's open |
| 10:33 | "And other thing is that paper trading is just for trading, right? It shouldn't stop. When we can remove that particular rule saying that two consecutive days something, right? Losing or some money," | Item 5 (paper) | The drawdown halt and the daily kill switch, which you did not name (decision 2) |
| 10:47 | "This looks good. Did you plan anything for the learning? The above ones can add to a plan and do a research on this. How do we automatically make it learn so that it gets the best parameters out of it, and so that in your production it doesn't make any issue?" | The table shown at 10:45; item 10 | Four items of that table changed since, and item 14 is new (section 2). At 10:49 I told you I read it as yes to items 6, 7 and 9b; item 6 is now changed to "not built unless you choose" (section 2, decision 1) |
| 10:50 | "you write everything into the plan, and did you iterate it? To make sure you're 100% sure. Before you start building it." | The rounds (section 9) | — |
| 10:51 | "make sure if something is missed from yesterday's plan, you can add everything here." | Section 5 | — |
| 10:55 | "Okay, so what you can do is if something is missing from yesterday's and for yesterday's items, you can add to the plan and still iterate it until you're confident. Just like every day." | The rounds run until the stop rule holds; then building | — |
| 11:00 | "Give me a pop-up once everything is done. Okay." | A notification when the rounds end, and when the build is live | — |
| 11:01 | "So you can start building during the trading hours. Not an issue." | Building, with targeted tests, before 16:05, once the rounds end | A full suite, a merge of bot-loaded code, a restart or a settings change before 16:05 |
| 11:22 | "but my question is, if you're holding overnight, you should be able to predict next day's turn, right? But you're not able to do it. And you have to intelligently sell. These are two rules. So you're saying that overnight trading made money, right?" | Item 4 (rule 1); item 14 (rule 2) | — |
| 11:24 | "Cool. So we are making those changes, right? If I'm not wrong. And a learning loop as well. You can add that to a plan as just iterate, find the gaps and add to a plan. Okay." | Read at first as "Build it" for item 14; after the three briefs and round 5, item 14 is not built tonight (6.14, told to you); item 10 in phases | "ride on" asks for it on a later night |
| 11:38 | "try completing fast" | Shorter rounds; groups B and C first | It does not relax the stop rule (your 10:50 "100% sure") |
| about 11:50 | "Similarly, why don't you do a deep research in the internet on how we can enhance this particular thing?" | Three web research briefs (section 6.15) | They inform shadow arms; they do not hold tonight's build |
| 11:51 | "In the strategies, adding new rules or something like that." | The third brief: new strategy rules | — |
| about 14:38 | "This is for you who do not show any of those things. Which are done today. From today, can you make changes or add to the backlog where do a research and add to a backlog where whatever trade it has done, it has to show in the UI. This my trade, good trades, bad trades, and at the end of the day, you can assist on what all trades and you can update the strategy. Okay," | Items 17 and 18 | Paper changes still need your word |
| about 14:55 | "... by the end of the day it has to go and look into all the traits and see why did it do these traits and why didn't it do more traits, and look at all the opportunities of current data and just think on why didn't it do any traits, and write those rules and everything in the strategy so that it does traits and if you're doing wrong trait and how we can enhance it." | Item 18 (consolidation, why not, opportunities, rules) | — |
| about 15:00 | "Can you looks I have to see all the traits for each and every shadow trading is doing in the we have a UI which the trading UI, right? I have to see everything into that, not the Claude's UI. ... By the end of the day, it has to consolidate what did wrong, what did correct, and if it's not doing, why didn't it do it? And it need to find just tighten the loosen the restrictions so that it trades good for whatever data it has ..." | Item 17 in the bot's own dashboard (not an artifact); item 18 | The snapshot artifact stays only until item 17 is live |
| about 15:01 | "Add everything into the plan and into that, and just keep on running. Do a research before you add it." | Research first for item 18 (running since 15:01, due 16:15); its findings go into this plan | — |
| about 12:00 | "I've told you in paper trading we don't need to write all these rules, but maybe for the real money we can have these rules. For learning, I think it should be good, right? think if the paper money fails, why is shadow learning stopped? Because it is anyway not reading anything. Why did it stop?" | Read as: on paper the four rules that stop trading come off (the two-losing-days halt, the drawdown halt, the daily kill switch, R7); real money keeps them, pinned (item 5). The shadow question: answered in 6.16 | The per-trade limits stay on paper: the -20% stop, the same-day sale, the target, $1,000 a contract, the $2,000 envelope (R21), R6, R9, buying power. Told to you at 12:02; say if the reading is too wide or narrow |

**L2 (item 1) changes paper exits.** It rests on your 17 Nov "yes to all" (row L2). At 10:29 today I
asked "keep L2 tonight, or hold it?"; you did not answer. I keep it unless you say "hold L2", or "L2
shadow first" (one session of logging, no sale).

## 2. What changed since the table you approved at 10:45

| Item | At 10:45 | Now | Why |
|---|---|---|---|
| 6 (R7) | "Needs your yes"; at 10:49 I read it as yes | Not built unless you choose (decision 1) | With item 4 both halves of a trip fall on the same day, so R7 counts the round trip as designed; today's block came from lots bought two days earlier. **The cost:** with a $50 budget and round trips of $40-45, R7 allows about one `long_term` entry a day under any of A, B or C. R7 refused buys on 9, 11, 12 and 18 Nov (169, 34, 13 and 64 refusals) |
| 5 (the halts) | "To build tonight" (the two-losing-days halt) | All four stopping rules off on paper (6.5) | Your 12:00 words. Version 4 had changed the default to "leave it" and did not tell you; version 5 withdraws that |
| 8 (more rules) | Paper, one yes per rule | Shadow arms first | About 60 variants were tried on 20 days (about 3 independent looks), all in-sample |
| 9a (read every 20-30 s) | "Approved; goes in tonight if the afternoon stays clean" | Not tonight | Reads take 9.8 s median and 45% are over the 10 s budget; only the page would gain |
| 9b (one band first) | "45-to-90-day contracts" | The 22-58 day band | The hot band is 0-21 days; the listing has no expiry from 59 to 92 days |
| 14 (new) | — | Not built tonight; evidence first (6.14) | The three briefs advise against tonight's paper use; round 5: a switched-off ride cannot learn from live trades |

## 3. Your 10:23 questions: why paper lost, why the shadow strategies do not trade

Notes: `docs/audit/research/shadow-not-trading-2026-11-18.md`. Every count is under the 30 floor.

- `long_term` (the only strategy with paper orders): 14 trades, 9 wins, +$1,068.11. This week 2
  trades, both stop sales, -$540.26: the 4 Dec puts bought 16 Nov on a down reading; TSLA rose; the
  stop was blind on 17 Nov, so it sold at -29% and -33% of the price paid (the trigger bids were -32% and
  -36%), not -20%.
- `opening_drive` (shadow): it picks contracts (8 today); its own confidence gate (0.19, fixed by its
  record of 62 trades, -$693) refuses them; they are still graded in shadow. No change.
- `macd_rsi` (shadow): 12 signals in 20 sessions. 6 blocked on bad-data days (capability level 2),
  2 blocked when the engine returned before the proposer at capability level 3 (the cause was not traced), 2 no
  contract, 1 dropped as late, 1 traded (+$5.88, 28 Oct). Item 7 widens its RSI lines.
- `signal_desk` (shadow): only `macd_cross` gives a view, at confidence 0.21-0.30, under the 0.33 act
  threshold. The threshold is not lowered: it is shared, and it also gates intents with no strategy
  tag, which are not tier-gated, so a lower value could reach paper.

## 4. The changes

| # | Change | Paper or shadow | Prod profile | Group | State |
|---|---|---|---|---|---|
| 1 | L2: the `long_term` stop and target act on one in-cycle read of the held contract when the chain has no fresh quote for it | Paper exits | Pinned off | built | Built, verified (66dd5c2e) |
| 2 | L3: daily LLM review paid fallback (at most $0.10 a day) and the sidecar breaker fix | Sidecar | — | built | Built, verified (21ff7851) |
| 3 | L8: learner, first rules, drift check, pre-registration | Shadow | Pinned off | built | Built, verified (91271d02, b04932b3) |
| 4 | `long_term` sells every lot the same day; no new `long_term` entry in the last 10 minutes before the flatten | Paper | Same-day too (pinned True; moot while `long_term` is off on prod) | A | **Joined (ll/m 071f8fa9), goes live tonight on his (a) (22:50).** Reviewed MERGE; fixes 7a8798c9, 58429b4f; group A verifier (Opus) running (as of 00:18) |
| 5 | **No loss-triggered halt on paper:** the two-losing-days halt, the drawdown halt and the daily kill switch off; R7 off for real-tier `long_term` buys | Paper | The new switches pinned on (see 6.5 for what the host's environment does) | A | **Joined (ll/m 071f8fa9), goes live tonight on his (a).** Review MERGE AFTER FIXES; fixes ee7ec742 (long_term friction left out of the others' R7 budget); group A verifier (Opus) running (as of 00:18) |
| 6 | R7 and forced exits | Paper | — | — | Overtaken: item 5 turns R7 off on paper |
| 7 | MACD/RSI RSI lines 30/70 to 35/65 | Shadow | — | rows | **Correction 22:35: one of the 14:19 rows was backwards.** `signal_desk_macd_cross_floor` 0.0 is the STRICTEST value (the code adds the floor to a cross's strength; strengths fell from 0.20-0.26 to 0.01 after 14:19), found by item 18's direction check; set back to its default 0.20 at tonight's restart. **Overtaken at 14:19:** nine lenient shadow rows set (MACD/RSI 45/55, ADX 5, to 15:55, no cool-off, 15 a day; signal desk 45/55, floor 0) and live since the 14:22 restart. Kept tonight (16:12 review, H4) |
| 8 | More `long_term` rules: target +20% or +25%; expiry 7-21 days | Shadow arms | — | A (seed files) | Seed rules only |
| 9a | Read the chain every 20-30 s | Data | — | — | Not tonight |
| 9b | Read the 22-58 day band first | Data | — | B | **Done and joined** (e4a6d544, verified) (as of 00:18) |
| 10 | Automatic learning, phase 1 (nothing the bot loads) | Shadow | — | C | To build |
| 11 | The rest of the learning loop (T5.6, T4.x, T2.x, T0.2, T5.1-T5.5) | Mixed | Pinned | — | Later nights |
| 12 | Keep the Webull connection open; a timeout above 3 s | Data | — | — | Thursday, with a brief |
| 13 | A 429 stops new requests at once; a tighter thread-pool guard | Data | — | B | **Done and joined** (e4a6d544, verified) (as of 00:18) |
| 14 | Sell intelligently | — | — | — | **Not built tonight** (6.14): evidence first from what each lot's price did after its sale |
| 15 | Web research: exits (academic, practice) and new strategy rules | Research | — | — | All three briefs in (12:04-12:08) (6.15) |
| 17 | **Every trade on the dashboard:** one read-only "Trades" view per strategy and kind (paper; shadow; what-if refused by a gate, kept apart; signals blocked before a trade, with the reason), with good and bad trades and per-kind totals | UI (read-only) | — | own branch `ll/i17` (hunks clear of group A's) | **Verified and joined** (a33f3cd1; 2,323 page tests incl. real browser; fixes the page-wide :24 time bug) (as of 00:18) |
| 18 | **End-of-day review, every trading day** (research done 15:35: `docs/audit/research/daily-review-loop-2026-11-18.md`): after 16:05 a per-strategy summary of the day's trades, wins, net, the why-not funnel, the day's opportunities and the tuning hypotheses; shadow rows set after the close; paper only with your word | Shadow (script, not loaded by the bot) | — | own branch `ll/i18` | **Verified and joined** (5d3810c3, 00:12); runs after each close (by me, or a scheduled job you install) (as of 00:18) |
| 19 | **The signal desk trades in shadow (H1)** and **the drive's what-if record runs all day (H2)**: a shadow-only act bar for the desk (new key, pinned off on prod, never read by an order path), because the 0.33 bar is shared with paper; H2 raises the 100-row daily cap | Shadow | H1 pinned off | after the join (touches `config.py`, `app.py`) | **Joined** (07770ba5 after review fixes); independent verifier running; live tonight only if it passes (as of 00:18) |
| 20 | **Open questions from the 16:12 review:** H5 re-check a MACD/RSI "no contract" signal on the next cycle (Thursday); H7 MACD/RSI's contracts fail the cost gate ($5.00 friction against $3.00): a shadow-only cost gate needs code and goes against CLAUDE.md section 4 | Shadow | — | — | H5 Thursday; H7 needs your word |
| 21 | **A Sell button in the dashboard** (your ask, about 20:50: "i shoukd be able yo click on sell button in the ui to sell the orders"). A Sell control was built on 14 Nov (CLAUDE.md section 7: it queues a manual close that the bot sells through its own exit path), so first: is it on the page, is it switched on, has it ever worked, and what is missing. **Requirement (about 20:55): "sell button have to be for each contract"**: one button for every open contract | Paper (a control) | Pinned off | — | Research done 21:01 (`docs/audit/research/sell-button-2026-11-18.md`): the Sell button EXISTS (built 14 Nov), one per open contract, in the Paper tab's "Open positions" table, switched on (boot line 14:23); not visible today because nothing is open since 09:31; never used live (0 requests ever). Backlog SB-1..SB-7: put it where you look (also "Current trades" at the top), a confirm step, a status that stays, clicks after the close, one observed live run, re-buy pause (your decision). **SB-4 urgent: the Sell, Apply and Run-now routes have no login, and two public tunnels (cloudflared 11 days, ngrok 12 days) point at port 8787**: anyone with a tunnel URL can click them. Your decision: stop the tunnels when not needed, or add a login (SB-4) |
| 22 | **No 30-trade floor for shadow tuning: tune daily with what it got.** His words, 18 Nov 20:56 ET: "i have asked you to remove 30 trade limit right it have to do it daily with what it got"; 16 Nov evening: "No, you don't look at the 30 trades. It is not even trading. How do I get 30 trades?"; 9 Nov: "Don't wait on 20-30 trades for now." Each evening the review gives every shadow strategy one action from that day's trades: loosen one step, tighten one step, keep, or switch off (default: after 3 losing sessions in a row), with its sample and a noise label. I set the shadow rows after the close and report them. Paper: unchanged, every paper change needs your word | Shadow | Pinned off | item 18 | **Conflicts with CLAUDE.md section 5** ("Nothing adapts below its sample floor. Thirty observations minimum"): your decision, recorded as a dated CLAUDE.md entry at the join, like SHADOW-AUTO-PROMOTE (9 Nov, floor 5). Not claimed: one day of 5 trades can point either way; a change made on it is a decision, not a finding. Degraded days still give facts only |
| 23 | **New shadow rules that trade every day** (his words about 21:00: "also write new rules to make thetrades"): 6-8 rule files, origin claude, observed, built from the 18 Nov research briefs and today's causal triggers, chosen to fire on most sessions | Shadow (rule loop, virtual trades) | — | — | Drafting and validation started about 21:00 (read-only; `docs/audit/research/new-rules-2026-11-18/`); the report went to him at about 22:10; **his word at 22:02 ET: "yes add them"**. Registered right after tonight's join, from the main checkout at the new HEAD (so each rule's frozen settings match the code the bot runs), with `scripts/rule_loop.py register`; observed slots 15 of 20, trial count 86 to 94; they trade only when the nightly loop runs (his two install commands, or a run by hand on his word) |
| 24 | **Finding: R7 (paper's daily cost budget) also refuses shadow picks.** After the 14:22 restart the one MACD/RSI shadow trade (14:37) was refused by R7, used up by the 09:31 paper stop sales. Item 5 turns R7 off only for real-tier `long_term` | Shadow | — | — | Research the fix (a shadow pick should not be stopped by paper's budget, or should be counted apart) before building; Thursday unless it is a settings row |
| 25 | **ON HOLD by his word (22:28 ET: "jev one hold until my apporval"): no model call, no deploy of the clock fix, until he approves.** **Jev-assisted selling** (his words about 21:55 and 22:00: use Jev to decide when to sell; check Jev on all past trades). Reported to him 22:04 (`docs/audit/research/jev-assisted-sell-2026-11-18.md`): Jev was never asked about selling; its 104 past opinions were all about entries, none scorable (15% reply rate, all late, asked at 04:00); a sell price from a model and a model-triggered sale conflict with CLAUDE.md section 3; a closed sell/hold/unsure shadow arm fits the rules | Shadow (sidecar) | — | — | **His word about 22:09 ET: "can you give data of that day consider if you have send to sell or hold can you send how the price movement after the market opens and ask the model?"**, read as yes to the pilot (about 670 calls, about $0.03). Order: (1) research the clock-check refusal (started 22:09, read-only); (2) fix it with a test; (3) a pilot script outside the bot: at each decision minute of each of the 14 real lots, send EVERYTHING up to that minute and nothing after (his words about 22:10: "if youy want to sell trade for that particular time can you send all the data how the stokc moved until that time and ask it"): TSLA's whole path since the open in 5-minute steps as % from the open, the option's gain path since the buy, the peak, time left; no date, symbol or price; a closed sell/hold/unsure answer; cost re-estimated (longer prompts: about $0.05-0.10) and confirmed to him before the run; (4) a one-run ceiling raise; (5) report Jev against what happened. **His word about 22:12: "validate now and check if this works we can make more storing of the tsla movement"**: a validation tonight on ONE lot, at most 20 decision minutes, under $0.01, through the repo's own gate and spend ledger (builder started 22:12 on `ll/jev`, outside the bot and the sidecar); if our gate refuses (clock check), nothing is bypassed. The full 14-lot run only after he sees the validation |
| 28 | **Store finer TSLA movement** (his words about 22:12: "we can make more storing of the tsla movement"): today TSLA is stored as 1-minute bars; finer moves (every few seconds) would give the Jev test and the chart rules more to read | Data | — | — | **His word 23:16 ET: "great great i want this"** (after being told TSLA is stored only as 1-minute bars). Research started 23:16 (read-only, `docs/audit/research/finer-tsla-storage-2026-11-18.md`): snapshots every 1-10 s vs streaming vs storing what the bot already receives; requests against the cap, disk, cycle risk, where it runs. **Report in 23:29, sent to him** (`docs/audit/research/finer-tsla-storage-2026-11-18.md`): recommend STOCK-TAPE, record only: (1) store every print already received with receive time and vendor stamps; (2) a TSLA snapshot every 5 s on its own request lane and breaker (12 a minute; the stock endpoint has its own counter). About one night with the gates. **Waiting for his word** (new vendor traffic, bot-loaded); Thursday evening build |
| 26 | **Defect: the paid Jev model is refused every session since 13 Nov by a clock-difference check** (skews of 71-246 s reported). The host clock was checked at 22:04: +0.3 s against time.apple.com, and equal to an HTTP Date header, so the check is wrong, not the clock | Sidecar | — | — | Research done 22:21 (`docs/audit/research/jev-clock-check-2026-11-18.md`): the check compares the time a reply FINISHED with its `Date` header (stamped when the headers are sent), so slow free-model replies at about 04:00 ET read as 71-246 s of skew and pause the paid route for the whole market date; the host clock is right. Fix (about 6 lines in `src/tbot/llm/egress.py`, sidecar-only; the bot never reaches it): take the time when the headers arrive. Builder started 22:21 on `ll/clk` (from base_tsla). It must be live BEFORE 04:00 ET or the 04:00 batch pauses the paid route again: review, verify, fast-forward base_tsla to it, restart the sidecar only (target before 01:00); the join then merges the new base_tsla |
| 27 | **Item 5 review finding (fix in progress):** with R7 off for long_term, long_term's friction still counts in the budget every other strategy's R7 sees, so after 2-3 long_term trades every shadow candidate is refused and drops out of learning | Shadow learning | — | A | Fix sent to group A 22:04 (mirror F1: leave R7-exempt long_term friction out of the others' budget); with item 24 |
| 29 | **Validate tomorrow what worked and what did not** (his words about 23:20 ET: "how confident are you that tmw all will work? can you plan for a jobs where you validate what all worked and what all didn work"). A board section "Thu 19 Nov" with one live read-only row per change (boot lines and settings, data, the trades view, the drive and desk what-ifs, R7 not blocking shadow, no halts, no entry after 15:29, every long_term lot sold by 15:45, the review file, the loop), checked through the day; a pop-up for any red row and for an open long_term lot at 15:50; runbook `~/tbot-wt/RUNBOOK-2026-11-19.md`. Confidence stated to him (opinion): safe start about 90%; same-day sale about 75%; desk what-if rows about 65-75%; everything with no surprise about 60-70% Widened at 23:21 (his words: "have a table with all jobs that needed to be validated from three days look at alljobs and make sure you vlaidate those asell and make sure all are working"): one table at the top of the board with EVERY job of 16, 17 and 18 Nov, its board check and its status now; held/parked jobs marked as such | Tooling | — | — | Checks being written 23:20 (outside the bot); board loops restarted after tonight's restart |
| 30 | **Apply the daily shadow tuning automatically** (his words 19 Nov about 00:32 ET: "we can builkd that tmw not today", after: should a scheduled job run the review and apply its shadow steps itself). A scheduled job after the close runs the end-of-day review and applies its shadow steps through the validated settings write (allow-list only, one step per strategy a day, never paper or a pinned/never-loosened/risk key, prod pinned off, logged, one-row rollback); extends the SHADOW-AUTO-PROMOTE pattern | Shadow | Pinned off | — | **Thursday 19 Nov evening:** research first, report to him, then build with the usual gates. Until then I apply the steps by hand each evening |
| 16 | Shadow learning keeps running when a risk halt stops buying | Shadow | Same | — | Thursday: with item 5, paper never halts, so it matters only where a halt is on (6.16) |

## 5. Carried over from the 17 Nov night plan (your ask at 10:51)

Sources: `docs/PLAN-2026-11-17-NIGHT-REVIEW-AND-NEXT.md` sections 6 and 7, its live rows L1-L12 and
U1; the learning-loop plan's task table.

| From | Item | State now | Tonight? |
|---|---|---|---|
| Row A, L1 | R4 and batch B | Live since 02:02 ET; 09:46 verdict KEEP; 10:33 checkpoint passed | Done |
| Row B, L2 (D3) | Stop and target on a held-contract read | Built, verified | Item 1 |
| D11, L3 | Daily LLM review paid fallback | Built, verified | Item 2 |
| Row K, L8 | Learner, first rules, drift check, pre-registration | Built, verified | Item 3 |
| Row K | The rest of the learning loop | Not built | Item 11. T5.6 is redesigned so it never pauses paper without your word |
| P17, P18 (16-17 Nov) | "Pause new entries" when paper fails; "no more trades" in the alert | Decided then; built in no code yet (T5.6) | Conflicts with your 10:32 "It shouldn't stop": decision 4 |
| Row G, L5 (D14) | Chain every 20-30 s; a cap above 240 | Approved after one clean day | Not tonight (item 9a); the cap stays 240 |
| Rows D, E (D15), L6 | A narrower band; estimate then confirm | Asked at 16:08 | Item 9b only. Row E is not built: it needs a dated CLAUDE.md entry with your words (section 2, "missing data must never become invented data") |
| Row L | Keep the connection open; a timeout above 3 s | After R4 is measured | Item 12, Thursday |
| L12 | A 429 stops new requests at once; "3 test gaps" (named in no tracked file; only "one test gap" in night-plan 4.2); the monitor pattern; the thread-pool guard | Found by R4's review; the monitor pattern was fixed last night | Item 13 (the 429 stop and the guard); the unnamed test gaps are dropped |
| L11 | The per-trade advisory panel uses 64 free model requests a day against a cap of 50 | Needs your word | Not tonight (ask) |
| Row C, L4 (D2) | Webull streaming test | Connected at night; no data | Needs a market-hours run and your word |
| Row F, L7 (D12) | A second data provider | Your decision, Fri 20 Nov | Not tonight |
| Row J | Lower the 90% rule | Not advised | Not built |
| Rows H, I, L9 | Research: the contract list; Webull history | Done | — |
| D17 | **Your actions:** the lid stays open and on power tonight; quit Antigravity (its language server still uses about 3.5 cores at the lowest priority) | Waits for you | — |
| U1 (D10) | **Your action:** install the nightly learning loop's LaunchAgent (night plan 5.4b) | Waits for you | Items 3, 8 and 10 run only after it |
| D20 | **Your action, optional:** a LaunchAgent that starts the board and the monitor each day | Waits for you | I start them each night |
| L10 (D16) | **Your action:** ask Webull support what changed on 10 Nov, and your key's rate tier | Waits for you | — |
| D7 | **Your action by Tue 24 Nov:** check that "OPRA Real-Time Non-Display" renews on 25 Nov | Waits for you | The permission on your app page that ends 18 Nov may lapse at the end of the day; the first test is 19 Nov 09:31, and I report it |
| D6 | Delete about 6.5-7 GB of duplicate data files | Waits for your yes or no | Disk 10.5 GB free; checked before the suite |
| D9 | Run the learning loop's canary | Waits (advice: wait) | Not tonight |
| D13 | "Main branch" is `base_tsla`; nothing is pushed | Stays | — |
| D18 (P4) | What paper `long_term` does while the chain fails | Open, lower priority: R4 has one clean morning; T5.1 is not built | Item 4 removes the overnight exposure; the question stays open |
| D21, D22 | Your two puts; the restart on R4's first open | Moot: the puts were sold at 09:31; R4 went live last night | Closed |
| Pre-registration | **Your calls:** list C as blocks or singles; the row-4 session file | Wait for you | Not tonight |
| Found today | Pyth (second stock price) refuses every request since 28 Sep (403); bing_news, globe_newswire and teslarati are down (capability L3) | Known (T5.3) | Not tonight |
| Found today | The validation board's "Plan tasks not built" section is out of date | — | Fixed after 16:05 (row D) |
| Learning-loop plan | Its task table still shows P27 and P28 as open; CLAUDE.md (LEARNING-LOOP-D4-D5) decided them on 17 Nov | `tests/test_learning_loop_claude_md_entry.py:133-144` pins the old text | Thursday, with the test change (not in the docs commit) |

## 6. Each item

Briefs: R1 = `docs/audit/research/long-term-same-day-and-rules-2026-11-18.md`; R2 =
`docs/research/auto-parameter-learning-2026-11-18.md`; R3 = `docs/audit/research/evening-items-design-2026-11-18.md`;
R4b = `docs/audit/research/item14-and-shadow-arms-2026-11-18.md` (due 14:00). The briefs hold the file
and line facts and the risks; this section holds what is decided.

**Readings are said plainly in the entries:** your 12:00 words read as the three loss-triggered halts
and R7 (told to you at 12:02); item 14 left in shadow by default after the briefs, although your 11:24
answer was read as "build it" (told to you, decision 3); "This looks good" read as yes to items 7 and 9b; item
13 has no word of yours beyond your 10:55 "add to the plan ... iterate" (L12 was outside the L1-L10 you
answered "yes to all"); L2 is kept after your 10:23 "Don't change in paper trading" and no answer to my
10:29 question, on your 17 Nov "yes to all". New keys need nothing cleared by name at deployment. The
independent verifiers run on Sonnet 5.5, including the money-path verdict (no Opus without your yes).

**Every dated CLAUDE.md entry is written by the integrator after the join, one per item**, so the
groups do not conflict on the same file: item 4 (LONG-TERM-SAME-DAY, also amending LONG-TERM's "its OWN
exit function -- never `should_exit`, whose overnight flatten ..."), item 5 (PAPER-LOSS-HALTS-OFF),
item 7 (MACD-RSI-LINES, with your 10:23 words and the note that the ledger lists MACD/RSI thresholds as
a dead family), item 9b, item 13, item 14 (with your 11:22 and 11:24 words), and an update of the R4
entry's rollback text (section 7). Each has a "Not claimed" line. Each entry gets its pinned test.

### 6.1-6.3 Items 1-3 (L2, L3, L8)

- Built and verified last night. Nothing new is designed.
- L2 is one in-cycle read per cycle, only for a `long_term` lot short of a fresh quote, in session
  only, blocking up to 5 s (CLAUDE.md HELD-WATCH-ACT). It is not the 5-second watch.
- `git merge-tree` shows no conflict between L2, L3, L8 group 1 and L8 group 2 (round 1 checked all six
  pairs). L8 group 2 was verified without group 1's four fix-round commits, so group 2's own tests run
  again on the joined staging branch K.
- L3 needs the sidecar restarted.

### 6.4 Item 4: `long_term` sells every lot the same day (group A; first priority)

**Review, 15:22 ET (commit 9466f6ba): MERGE, no blocking defect.** 15 planted defects, 14 caught. The one
that survived: no test checks the entry cut-off on the day before an after-the-close report at the engine
level (the code is right; the test does not tell). Should fix: that test; and the learning loop's
hypothetical `long_term` lots are still carried overnight (two callers pass no same-day window), which is
the wrong rule for that evidence (no effect tonight: Apply refuses every `long_term` proposal). Notes: the
rollback makes two loop seeds unregisterable (to be said in the rollback text); the positions panel still
says "multi-week lot". Fix list: `~/tbot-wt/ga-item4-fixes.md`, run after item 5's review.

- Design (R1 section 4): a last rung `SESSION_END` in `long_term_exits.decide`, after the target and the
  stop. Due when the lot opened on an earlier Eastern day, or when now is inside the flatten window
  (`_rules_at(now).close_before_end_min`: 15:40; 15:30 before a release; 12:40 on a half day). A due
  lot with no fresh printed bid holds; the cycle record says so.
- No new `long_term` entry in the last 10 minutes before the flatten, as the replay did. Without it a
  lot bought at 15:35 is sold minutes later for a round trip of spread. Where: the engine's `long_term`
  entry path (it can read `_rules_at(now)`; `compute/long_term.py` cannot), as a module constant
  `LONG_TERM_LAST_ENTRY_BUFFER_MIN = 10` added to `close_before_end_min` (minutes before the close: 20
  normally gives 15:40, so entries stop at 15:30; 30 before a release gives 15:30 and 15:20; on a
  half day 12:40 and 12:30). `too_late_to_open` (`exits.py:3180`) adds one cycle (`cycle_seconds / 60`),
  so with 60 s cycles the existing gate refuses from 15:39 and this one from 15:29:00. The engine's
  existing gate (`engine.py:2265`) runs before `propose`, so the new one is per intent in the candidate
  loop (the strategy read with `_strategy_group_of`, after `_profit_cooloff`), and only while
  `long_term_same_day_only` is True. A refused candidate is dropped before `priced_candidates`, so it
  leaves no `long_term_prediction` row (said in the entry). R1's test 10 changes from 15:39 to 15:29, and
  its release-eve case to 15:19.
- Switch `long_term_same_day_only`: paper True; `LONG_TERM_SAME_DAY_PINNED` holds a prod profile at
  **True** (judged with `is not True`), as R1's test 8 does: the rule only adds a sale and removes
  overnight gap risk, so it is the safer value for any real money; moot while `long_term_enabled` is
  pinned off on prod. Rollback one row set to False; `standing_rollback_rows`; a boot line in its own
  module, one call line in `app.py`. The new `LongTermProfile` field defaults to False when a profile
  is built directly (three tests build it by keyword), and reads True from the paper config.
- `decide` has other callers: `parameter_candidates.py:849` and `:912` pass no
  `close_before_end_min`. The new argument is None-safe (None means "no window").
- Tests that pin the old rule change, with the reason: `tests/test_long_term_exits_decide.py:151`,
  `tests/test_long_term_exit_isolation.py:65-130` ("no SESSION_END, ever"), and the module docstring.
- The learning loop follows the key: `bases.py:122` (`overnight: True`); the seed control
  `rules/seed/long_term@base.json`; the schema checks at `schema.py:913` and `:732`;
  `interpret.long_term_profile_for` (`interpret.py:688-702`) takes `same_day_only` from
  `not plan.exit.overnight`, not from the frozen config, so a rule with `overnight: true` still
  replays overnight; `intraday_exit_replay.long_term_decide_fn` (`:811-868`). `long_term@flat1540`
  becomes a copy of the base. Seeds are files, not registered rules (no loop database exists), so it
  cannot be "retired": its file is deleted, with `tests/test_rule_seeds.py` (:31 names, :69 counts,
  :83 total), `tests/test_rule_seed_notes.py` (:26, :181) and `rules/seed/NOTES.md` changed with the
  reason. Group A owns every seed file and these tests (section 7).
- To check: the rung uses the same fresh-bid source as the stop, so with L2 the in-cycle read can sell.
  The test reads `_held_read_picks`.
- What it gives up and its residual risk: the evidence is your 6 real overnight trades, re-priced at
  their recorded 15:40 bids (a counterfactual, not real sales: $265 better; about $191 of it is the blind stop that L2 fixes on its own, so about $75 is left, n=6).
  The replay on 20 days has no stable sign: with R7 modelled, overnight holding came out ahead (all days
  +$1,939 against -$56; dense days +$1,276 against +$611); paired on the lots the rule changes, same-day
  is $1,916 worse on all days and $304 better on dense days. It cuts overnight winners too (11 Nov call
  +$394.86). A due lot with no fresh bid, or an unfilled limit order, is carried and sold at the next
  fresh bid (3 of 88 replay lots). Spreads near the close were not studied. **This is your risk rule,
  not a measured edge.**
- Tests: R1 section 4 lists 11, each named after the mistake, plus the late-entry cut-off, the
  None-safe argument, `test_a_fault_in_the_new_rung_skipped_the_stop` (a raising rung cannot stop the
  -20% stop or another lot's exit) and `test_a_lot_bought_at_20_05_utc_read_as_an_earlier_day` (the
  "earlier Eastern day" uses the Eastern date, CLAUDE.md section 1).
- Its CLAUDE.md entry also says it supersedes, for paper `long_term`, your 27 Oct "from 2 weeks to 1
  month" hold.
- A must-fill sale: `exit_concession_ticks` (`exits.py:2823`, `:2870`) doubles the concession only for
  `MUST_FILL_REASONS` (module level in `risk/exits.py`, added to group A's files); `LongTermExitReason.SESSION_END`
  is not a member, so the 15:40 sale would be offered at 3 ticks, not 6. SESSION_END alone joins it (the
  -20% stop keeps its 3 ticks, so no other paper exit changes), with
  `test_the_1540_sale_was_offered_at_the_small_concession`; the three engine call sites follow.
- Gate: item 4 is not live without item 1. If you say "hold L2" or "L2 shadow first", the go-live also
  sets `long_term_same_day_only` to False, and item 4 waits.
- If a `long_term` lot is open at go-live (R7 blocks buys today, so the book should be flat), item 4's
  row is set to False at go-live and I tell you; it goes live on the next flat night.
- Pooling risk: a learner that reads `long_term` outcomes would blend overnight lots with same-day lots
  (CLAUDE.md section 5). Nothing bumps the parameter version for these keys (`bump_parameter_version`
  runs only for tunable keys, auto-promotion and Apply), and `strategy_parameter_version` has 0 rows. No
  learner acts on `long_term` tonight (every proposal is "insufficient"; Apply refuses every proposal),
  so the risk is nil tonight; the code-level version marker (L-D8) closes it on Thursday.
- `long_term@overnight` keeps your overnight question testable only after you install the nightly
  LaunchAgent (U1).

### 6.5 Item 5: the loss-triggered halts and R7 off on paper (group A, after item 4)

- Your words (about 12:00): "in paper trading we don't need to write all these rules, but maybe for
  the real money we can have these rules." Read as the four rules that stop trading altogether, not
  the per-trade limits.
- **A settings row cannot do it:** `storage/config_table.py` BOUNDS put zero outside the allowed range
  for all four (`kill_switch_daily_loss_fraction` 0.005-0.50, `drawdown_halt_fraction` 0.05-0.95,
  `daily_friction_budget_fraction` 0.001-0.25, `consecutive_loss_day_fraction` 0.02-0.50). So it is code.
- Design: two switches, so R7 can come back on its own: `paper_loss_halts_enabled` (the kill switch, the
  drawdown halt, the two-losing-days halt) and `paper_friction_budget_enabled` (R7), both paper False;
  `PAPER_LOSS_HALTS_PINNED` and `PAPER_FRICTION_BUDGET_PINNED` hold a prod profile, or any real-money
  venue's credentials, at True (judged with `is not True`); rollback one row each set to True; `standing_rollback_rows`; a boot line that names the four rules and says "off
  on paper" or "on". When False: `Engine._kill_switch`, `_drawdown_gate` and `_consecutive_loss_gate`
  return "not halted"; R7 (`rules.py:557-636`) passes. Each still computes and logs its reading, so
  `/api/drawdown` and the page show the numbers with "off on paper" instead of a halt alert. A latch
  file left armed is ignored while the switch is False and obeyed again when it is True.
- R7 off reaches only real-tier `long_term` buys in the live engine. The predicate, exactly: the intent's
  `meta.strategy` is `long_term` (`meta` may be None: read with `or {}`), it is a buy, it is not
  tier-blocked, the R7 switch is off and the profile is paper. A new `RuleContext` field (`r7_enforced`,
  default True) is set False only in `Engine._rule_context`, which gains an optional `intent` keyword
  (`tests/test_halts_book_exits.py:570` calls it without one); the tier check is computed once per
  candidate. A promoted `opening_drive` or `macd_rsi`, and the untagged news path, keep R7. R7's pass
  carries the detail "not enforced on paper", like the existing "not evaluated: ..." verdicts. Shadow-tier intents keep R7, so `shadow_prediction.risk_allowed`
  (`learning/shadow.py:268`), which `tier_promotion.py:359` and `param_council_inputs` read, keeps its
  meaning: no shadow trade becomes "allowed" because R7 is off. The other three producers of
  `RuleContext` (`lab.py:3051`, `replay.py:782`, `intraday_exit_replay.py:1734`) never set it, so the
  Strategy Lab and the replays keep the old gate (said in the entry). For real-tier `long_term`, the
  `risk_allowed` column of `long_term_prediction` does change meaning at the restart (candidates R7 would
  have refused are recorded as allowed): the entry says so, and no learner pools across that date.
- One fail-closed reader function (`paper_loss_halts_off(config)` and `paper_r7_off(config)`) serves the
  engine, `api.py` and the boot line: off only when the value `is False` and the profile is paper; a
  missing profile reads as not paper.
- Off means off: while a switch is False, the halts compute their readings and show them in the log,
  the API and the page only (never in `result.errors`, which `record_rejection` turns into refusal rows,
  `app.py` about 2818); they do not arm or write a latch; `expire_acknowledgement` keeps running. The boot
  "starting HALTED" line, the `--clear-halt` text and the "armed by accident" refusal (`capital.py` about
  451) say "off on paper" instead. Turning a switch back on with a book already past a limit arms it on the first cycle,
  as designed. The consumer reads it fail-closed: off only
  when the value `is False` and the profile is paper (a second lock, as `_held_read_mode` does).
  `/api/drawdown` and `/api/account` serve an explicit field (`paper_halts_off: true`,
  `paper_r7_off: true`), and the page uses it in every spot that reads the halts: the red strip (about
  6666-6677), the rows and bar coloured by `d.breached` (about 6195-6227), the "Not halted ... would stop
  new positions until you run" texts (about 6275-6278, 6308-6316), the limits chip (about 5936), and the
  friction bar (about 6071, which divides by `friction_budget`). The existing "a reading, not a control"
  wording is reused. One test per spot. `drawdown.py`, `losing_streak.py` and `capital.py` change only their notes and the "armed by
  accident" refusal text, which say "off on paper".
- Existing tests build the paper config with `load_config(env={})` (`test_float_and_reserve.py:41` and
  about 60 files), which would now carry False: `tests/conftest.py` patches the two DEFAULTS to True for
  every test unless a test asks otherwise. `test_the_paper_default_still_halted_paper_trading` reads the
  UNPATCHED shipped default (False) so a mutant default of True is caught; plus a boot-line test.
- Files: `config.py`, `engine.py`, `risk/rules.py`, `losing_streak.py`, `drawdown.py`, `capital.py`, `tests/conftest.py`,
  `api.py`, `index.html` (the alert text), `app.py` (`:11317`, `:12317` and the boot call), a boot
  module, tests. Not changed: `shadow_learning/research/lab_gates.py` (the Strategy Lab keeps grading
  books against the live desk's prod-style gates, stated in the entry).
- Tests named after the mistake: `test_a_shadow_tier_long_term_buy_lost_r7`, `test_a_promoted_drive_lost_r7`,
  `test_prod_lost_r7`, `test_the_reader_read_zero_or_a_string_as_off`, `test_a_missing_profile_read_as_paper`,
  `test_the_api_hid_that_the_halts_are_off`, `test_a_halt_reading_became_a_refusal_row`, `test_a_paper_halt_stopped_paper_trading`,
  `test_the_prod_profile_lost_its_kill_switch`, `test_an_armed_latch_file_halted_paper`,
  `test_r7_refused_a_paper_buy`, `test_the_page_showed_a_halt_that_is_off_on_paper`,
  `test_a_rollback_row_did_not_bring_the_stops_back`.
- **What it costs, said plainly (paper money):**
  - Paper already runs loose brakes: the kill switch at 0.50 fires at k/(1+k), about one third of the
    day's starting float equity (`config.py` about 1217-1224; about $487 on $1,460); the drawdown halt at
    0.80 is cumulative; the streak halt needs 30 days here. With all three off, a bad day is bounded only
    by the account's cash.
  - **R7 is the bigger change in trade count.** It held `long_term` to about one entry a day ($50 budget,
    round trips $40-45). Without it, R20's 10 a day becomes reachable for the first time: up to about
    $450 a day of spread on trades with no measured edge (credence about 5%, an opinion).
  - A bad day: each lot's loss is its -20% stop plus overshoot (the 17 Nov stops sold at -29% and -33%);
    R21 caps the open cost at $2,000 at any moment; 10 entries of $1,000 each losing 33% is about $3,300
    plus spread. The hard bound is the account's cash (about $1,460 of float equity now).
  - The halt settings themselves are unchanged, so a switch set back to True restores them.
  - What real money keeps, said exactly: the new switches are pinned on for prod; the streak halt stays
    inert on this host until decision 8 (so on paper item 5 changes nothing for the streak halt you named
    at 10:33). The settings stay as
    the host sets them: here `TBOT_CONSECUTIVE_LOSS_DAYS=30` makes the two-losing-days halt unable to
    arm on any profile, and a zero in `TBOT_DRAWDOWN_HALT_FRACTION` or the kill-switch fraction would also
    switch that brake off on prod (`config.py` about 3458-3470, 4267). Prod ceilings for them need your word
    (decision 8). R20, R21, R14, R16, the capability ladder and the flatten window still stop trading on paper.
  - Paper no longer rehearses the halts that prod keeps.
- CLAUDE.md entry PAPER-LOSS-HALTS-OFF (the only name) with your 10:33 and 12:00 words; it says it
  supersedes, on paper only, section 4's halts and R7, the learning plan's P17 and P24 (your 17 Nov "pause
  new entries" and $500 limit, not built), and the config.py note of your earlier ask ("if you
  lose $250 two consecutive days, wait for my approval to start again"); real money keeps all four.

### 6.6 Item 6: R7 and forced exits (overtaken by item 5; kept for the record)

- Fact: R7 counts exit friction (`rules.py:557-636`). The $85 of 18 Nov is the spread of the two stop
  sales of lots bought on 16 Nov.
- With item 4 a trip's entry and exit fall on the same day, so R7 counting both is the budget working
  as designed. Only a lot that fails to flatten (3 of 88 in the replay) carries exit friction into the
  next day.
- Choices: (A) exit friction never counts: real daily spread spend can reach about twice the $50
  budget; at today's round trips of $40-45 it gives no extra entry, at $25 it gives 3 instead of 2. (B)
  charge each entry at twice its entry half and never charge the exit: the same capacity as today, and
  no carried block. (C) nothing: my advice, because item 4 removes almost every case.
- If A or B: `tests/test_blind_w1_portfolio.py:215` is a strict xfail that expects R7 to read
  `friction_committed`; B makes it pass unexpectedly and fails the build, so the marker and its
  docstring change in the same commit. `Portfolio.friction_committed` and `friction_reserved` have no
  caller outside tests, while the R7 docstring says R7 uses them: the docstring is corrected either way.
- **What any choice gives:** with round trips of $40-45 and a $50 budget, A, B and C all allow about
  one `long_term` entry a day (A: n <= 2 x budget / round trip - 1; B and C: n <= budget / round trip).
  At a $25 round trip A gives 3, B and C give 2.
- (Removed in version 5: an earlier version named the `capital` settings row as a lever. That is wrong:
  `capital.py` says never change it, because the ledger replay is opening capital plus fills plus
  events, so a change re-bases the whole history; deposits are ledger events. With item 5, R7 is off on
  paper anyway.)

### 6.7 Item 7: MACD/RSI 30/70 to 35/65 (settings rows at the restart)

- A settings row exists (30/70 in `config_cache.json`), so a DEFAULTS change would do nothing. At the
  restart: `python -m tbot.storage.config_sync --set macd_rsi_rsi_low=35 macd_rsi_rsi_high=65`.
  Rollback: the same command with 30 and 70.
- `macd_rsi_mode` is "shadow": never ordered. The SPY and QQQ record-only watchers follow the TSLA
  lines (their own keys are 0, meaning "use TSLA's"), so they move to 35/65 too; the strategy's
  parameter version moves.
- Not claimed: the repository's ledger lists MACD/RSI thresholds as a dead family (no edge found).
  This is a shadow experiment for more signals to grade, not a fix. Whether bad-data days will be fewer
  is not shown: today the bot sat at level L3 because three news sources are down.

### 6.8 Item 8: more `long_term` rules (shadow arms, group C)

- Held in most replay sets under the same-day sale: target +25% or +20%; expiry 7-21 days, target 14.
  About 60 variants were tried on the same 20 days; the nine sets are about three independent looks;
  all in-sample. Your 27 Oct words named "10 or 20% profit" and "from 2 weeks to 1 month, or more":
  the 7-21 day band is shorter than that, so it is a shadow test only. The rule format has no
  target-expiry field (`vocabulary.py:191`): the pick goes to the expiry nearest 28 days inside 7-21,
  so in practice the longest up to 21 days, not the study's target 14. The arm's hypothesis says so.
- Tonight only `long_term@overnight` (with item 4) and `long_term@target20` are written as seed files; the
  other arms (`@dte7_21`, item 14's, the web briefs') need code and come on a later night. No paper change.

### 6.9 Items 9b and 13: the price fetch (group B)

- 9b (R3 section 5): the 22-58 day band is read in rotation; the brief's model (942 symbols, about 95
  answered a read, so rows up to about 10 minutes old) is a model, not a measurement. Another cause is
  possible: a vendor stamp that stops moving. Fix: read `long_term`'s window (218 symbols) first with a
  quota, at no extra request; the hot band stays first. Split 3/3 first (R3's advice; 4/2 is the
  fallback). Group B gets the one hunk of `app.py:10835-10895` that passes the predicate; group A's
  `app.py` edits are boot-call lines in other hunks. R9's text is not changed tonight (that touches
  risk files); the chain log records the priority rows' age instead. The `webull_chain: hot ... warm
  a/b ... requests in Ns, age Ns` line keeps its exact format (the monitor's pattern,
  `webull_quality_monitor.py:88`). Acceptance tomorrow: the 90th percentile of the priority rows' age
  under 300 s; it may not clear R9. The builder first traces what GEX and the volatility surface read
  from the warm rows.
- 13: today a 429 on request k is counted only after the earlier requests return, and the dispatcher
  keeps sending meanwhile. Fix: when a finished attempt is a rate-limit answer, stop sending at once and
  retry nothing; the counting order stays as it is. Plus a tighter thread-pool guard (a
  `from tbot import broker`, a relative import, or a second class named `_pool` must fail it).
- Tests named after the mistake: `test_a_rate_limit_answer_did_not_stop_the_dispatcher`,
  `test_a_rate_limit_answer_was_retried`, `test_a_relative_broker_import_slipped_past_the_pool_guard`,
  `test_the_priority_band_was_not_read_first`, `test_the_hot_band_lost_its_place_to_the_priority_band`,
  `test_the_chain_log_line_no_longer_matches_the_monitor` (pins the `webull_chain: hot ... warm` format
  against `webull_quality_monitor.py:88`).
- Their CLAUDE.md entries say what the R4 entry says: not locked to paper in code; they apply to any
  credentials; the rollback is the branch only.

### 6.10 Item 10: automatic learning, phase 1 (group C; nothing the bot loads)

- `scripts/param_evidence_report.py`: for each of the 14 real `long_term` lots, its best and worst
  point while held and its path for two days after the exit; inputs: `trade_postmortem`, `held_watch`
  files, the recorded book (`mode=ro`); output: `~/tbot-wt/reports/param-evidence-2026-11-18.md`,
  labelled "seen data, not evidence", recorded and modelled prices apart; tests on a fixture database.
- The pre-registration note for the arms (`docs/research/arms-preregistration-2026-11-18.md`): the
  arms of item 8 and item 14, their control, the floors, the test (always-valid sequence with Holm),
  the caps, before any result is read.
- Not tonight (bot-loaded, each with your word): R2's decisions D1-D8, listed here as L-D1 to L-D8 so
  they are not confused with yesterday's D-numbers: L-D1 count the refused `opening_drive` picks and the
  `macd_rsi` signals as evidence (advice yes); L-D2 the rule loop becomes the only parameter learner and
  the tuner's "median of winners" targets are frozen (yes); L-D3 install the nightly LaunchAgent (your
  action); L-D4 cool-off, probation and automatic revert for shadow auto-apply (yes); L-D5 apply a
  learned `long_term` stop or target without your `approve` (advice no); L-D6 the floor for an automatic
  change, 5 or 30 (advice 30); L-D7 caps on arms (3 values a key, 7 slots, 14 judgements); L-D8 a
  code-level version marker.
- How production would stay safe (R2 section 5; a design, not built yet): every learned value is a proposal row first; prod profiles
  pin every learning switch off (`enforce_profile`); no automatic change may loosen a risk rule
  (`NEVER_LOOSENED`); at most one change per strategy per 20 sessions; probation and an automatic revert
  on a measured drop; an audit row for every write; AST import-closure tests keep the learners away
  from the order path; the dashboard stays read-only.
- Phase 2 (Thursday night, bot-loaded): L-D1, L-D2, L-D4, L-D8. Phase 3 (later): the AI proposer and
  the council's "why no trade" (T4.x), the automatic pause redesigned per decision 4.

### 6.14 Item 14: sell intelligently (group A, after items 4 and 5)

**His words, 18 Nov about 21:09 ET:** "it shouldnt sell if it reaches 20% or 15% it have to be intelligent enought to understand when selling happening shouldnt be fixed right., what is happening for exampke it mihht go above 15% or 20% or if the market might go 14% profit 15% migh not touch you have to intelligent eniugh to understand and sell". Read as: replace the fixed +15% target / -20% stop of paper `long_term` with a sell that (1) protects a profit that peaks below +15% and turns back, and (2) lets a lot run past +15% / +20% while the trend holds. **His words about 21:15: "give me report befor eadding": the research report (`docs/audit/research/intelligent-sell-2026-11-18.md`, running) goes to him first; no backlog entry, design or build until he has seen it.** Same night (21:09): ngrok tunnel stopped on his word ("remove ngrok"); cloudflared still running.

Sources: R4b (`docs/audit/research/item14-and-shadow-arms-2026-11-18.md`), the practice brief
(`docs/research/intelligent-exits-practice-2026-11-18.md`), the academic brief
(`docs/research/intelligent-exits-academic-2026-11-18.md`). Everything is under n=30.

- **The evidence:** on your 14 real lots replayed with the same-day sale on (baseline +$953.50; the
  replay fills at the next tick and averages 12 start offsets, so it differs from the real +$1,068.11):
  a give-back on the other strategies' keys ($5 gate) changes the total by -$434; a 5% gate by -$20 (worse
  in 12 of 12 start offsets; by day 4 better, 2 worse, 1 flat; 12 Nov -$360); a 10% gate by -$80; the
  trend-turn rung by -$135 to -$325 (at an 8% gate it fires on none of the 14 lots). "Ride after the
  target" made +$275 on 3 lots of one day, and that figure is one-sided: a ride that loses after a
  target-time sale cannot be seen in the replay. The practice brief (its section 6) says do not promote
  on three lots of one day; the academic brief says 3 lots of one day is not a test; the new-rules brief
  says no arm moves to paper (the 16 Oct 70% rule stands). By the practice brief's arithmetic, a give-back
  at its gate fires on a fall smaller than one bid-ask width.
- **Against your words:** your 27 Oct "once you make profit of 10 or 20% profit from there, you can sell
  it" and 13 Oct "Doesn't matter if it is 10% or 5% profit. We don't have to lose money" favour taking the
  profit. A ride can sell below +15% (from a +15% peak at the +10% floor).
- **Not built tonight (round 5).** A ride rule left switched off cannot learn from live trades: the
  live +15% target sells the lot on the very cycle the ride would first act, so nothing is left to track
  (`risk/exit_arms.py` puts such arms in `OFFLINE_ARMS`). And switched on, it rests on 3 lots of one day.
  So tonight nothing about item 14 touches the money path.
- **Where the evidence comes from instead:** what each lot's price did after its sale (group C's report
  tonight, from the recorded bids; and the trades' post-exit traces), and the nightly replay arms
  (`@ride_40`, `@ride_50`, `@giveback_floor`) once the replay can express them (Thursday).
- **The shadow-capture defect** (with 2-3 `long_term` lots open, only the last lot's give-back and trend
  readings are kept: `engine.py:4674`, `:4692`, `:4650`) is fixed on Thursday with its tests.
- If you say "ride on", the ride is designed again with round 5's points (a one-cycle touch of +15%
  arms nothing under `update_high_water_mark` and so loses the old target sale; the +10% floor is a
  trigger, not a fill; the floor check applies only when on) and built on a later night after its own review.

### 6.15 Item 15: the web research on exits and new rules (your 11:50 and 11:51 asks)

- Three read-only briefs (each agent was told: no identifier in any request, a neutral client, robots.txt
  and site terms honoured, no sign-up): `docs/research/intelligent-exits-academic-2026-11-18.md`,
  `docs/research/intelligent-exits-practice-2026-11-18.md`, `docs/research/new-strategy-rules-2026-11-18.md`.
  The third first reads the ledger and the dead-family list, so it does not bring back a dead idea.
- Each ends with at most six rules to run as shadow arms, with exact parameters and a retire rule.
  They become seed rules on a later night, and reach paper only with your yes per rule.
- **New strategy rules (in at 12:04, `docs/research/new-strategy-rules-2026-11-18.md`):** published
  intraday edges are 2-6 basis points a day gross; `long_term` needs about 18-24 bp of TSLA to break
  even, so no direction rule clears it (the direction families' credences are 1-3%; the best, 7%, is
  ST-DTE3, an expiry floor; all opinions). 10 of 15 families are dead in the
  ledger or need data the bot lacks. Shadow shortlist (each judged against its `@base` control after 30
  trips and 15 sessions; Holm over 11 trials): ST-DTE3 (expiry at least 3 days for `opening_drive` and
  `macd_cross`); LT-COST (`long_term` spread share 3% instead of 5%; expiry bands 21-35 and 35-60);
  LT-LATE (no `long_term` entry after 13:30; post hoc: all 3 entries at or after 12:50 lost); LT-IV50;
  GEX-STATE (a new feature; `gex_levels` is recorded, 14,127 rows); RVOL5 (record first). Found: the
  loop's refusal text says gamma is not recorded; the brief calls this out of date, or meant as
  point-in-time use, and did not check the 51 dates.
- **Exits, practice (in at 12:04):** see 6.14. Ranked arms: `@ride_40`, `@ride_50`, `@giveback_floor`,
  `@ratchet_R`, `@vwap_loss`, `@chandelier`, an exit-limit record, and a per-lot peak and dip record.
- **Exits, academic (in at 12:08):** arms V1 ride after the target (g 0.40, 0.50); V2 a wider stop
  (-35%) and no stop (only the 15:40 sale), which goes against your -20% stop and is shadow only; V3 a
  volatility-scaled stop later; four free measurements (TSLA spreads by minute 15:00-15:59; the overnight
  gap on the 6 overnight lots; the path after each -20% stop; the high after each +15% sale).

### 6.16 Item 16: why shadow learning stops when paper stops (your 12:00 question)

- Each minute one cycle serves every strategy. The shadow strategies are graded from the candidates
  of the proposer stage (`app.py:4114`, `result.priced_candidates`). The engine returns before that
  stage on: the drawdown halt or the two-losing-days halt (`engine.py:2216`), the kill switch (`:2227`),
  a capability level that may not open (`:2241`, for example a dead critical data source), and the
  flatten window (`:2265`). So when paper stops for a risk halt, shadow learning stops too, although it
  places no order. R7 refuses inside the entry loop, after the proposer, so it does not stop shadow.
- This is read from the code, not observed: no halt day is in today's record.
- With item 5, paper never halts, so on paper shadow learning no longer stops for a risk halt.
- A bad-data level still stops it, as it should: CLAUDE.md section 5 excludes degraded periods from
  learning. (6 of `macd_rsi`'s 12 signals were lost on such days.)
- The general fix (the proposer still runs shadow-tier strategies when a risk halt stops buying, and
  never orders) matters only where a halt is on, so it is designed and built on Thursday.

### 6.17-6.18 Items 17 and 18: every trade on the dashboard; the end-of-day review

Brief: `docs/audit/research/all-trades-ui-2026-11-18.md` (in at 14:47 ET; counts at 14:46).

- Four of 14 trade records have no reader on the page, three more show only part: `long_term_prediction`
  (250 rows today, 5 independent: 1 win, -$400) and the drive's what-if rows (100 today) have none; the
  give-back and trend shadows of today's two paper losses have none.
- **Correction:** the drive's 100 what-if rows are 17 contracts and 4 independent trades: 0 wins, -$90.00.
  The raw sum (-$1,696 over 83 graded rows; I told you -$1,353 at 14:35 from 74 rows) counts the same
  trade many times, the overlap mistake this repo already paid for.
- A display defect: the Shadow headline "Open (not yet graded)" adds the what-if rows to the shadow total
  (`index.html:2955`): live, 23 shown where 1 is real.
- Design (phase 1, tonight after group A): one read-only route `/api/all_trades?days=5` (DATA bucket),
  built by a new `src/tbot/web/trades_view.py`; four kinds never blended (paper, shadow, what-if with the
  named gate, blocked); each row with its P&L basis and a result (win, loss, open, ungraded); raw and
  independent totals side by side; capped writers show their ceiling; a failed read says so, never zero;
  today open and the 4 prior sessions in `<details>` blocks (the page lock forbids a date picker); the
  open-total defect fixed with it. `scripts/eod_review.py` uses the same builder after 16:05 and writes
  `docs/research/eod/<date>.md`: trades by kind, what blocked most, data flags, hypotheses for tuning,
  no proposed values and no model. Phase 2 (Thursday): a fifth tab, what-if exits on paper rows, Lab opens.
- Size: medium (about 450 lines of view code, 150 page, 300 tests, 120 script). It shares `api.py` and
  `index.html` with group A, so it is built after group A, from A's head, and gets its own review round
  first (the standing rule). If it is not verified by 00:30 ET it goes live on Thursday.
- Tonight at 16:10 the first end-of-day review is done by hand from the same tables. Your words (about
  14:55): "by the end of the day it has to go and look into all the traits and see why did it do these traits
  and why didn't it do more traits, and look at all the opportunities of current data and just think on why
  didn't it do any traits, and write those rules and everything in the strategy so that it does traits and if
  you're doing wrong trait and how we can enhance it." So the review has three parts: (1) every trade and why it
  was made, good or bad; (2) the day's opportunities: each move in TSLA's recorded bars that a strategy could
  have traded, and the rule or gate that stopped it; (3) the rules to write: shadow rules that would have taken
  those trades, and fixes for the bad ones, set after the close in shadow (paper only with your word).
- A snapshot page of today's trades (read-only, 14:52 ET) is published for you now:
  https://claude.ai/artifact/PSRmjkU2RYv3RNcLNyLLAQ. The bot's own live panel comes with item 17.
- Decisions (defaults): a panel in the Shadow pane, not a new tab (default); a strategy's own pick
  refused by a risk rule is listed as what-if with that rule (default); the 100-row cap on the drive's
  what-if rows stays (default); the label "MACD/RSI (paper)" on the page becomes "MACD/RSI (shadow)"
  (default).
- **Design review, 15:22 ET: READY AFTER FIXES.** 3 blocking defects that would have failed when built:
  the page key `D.at` is already the refresh clock; the paper read takes the write lock inside the
  read-only lock (a known pile-up); the browser tests' route fixture lacks the new route. 15 more changes.
  All 18 are binding in the brief's section 7. The changes to this section's design: no `<details>` (an
  opened block would snap shut on each refresh), so prior days are plain sections; `long_term` rows are
  drawn in the Paper pane and the shadow strategies in the Shadow pane, from one read; the signal desk's
  readings are a count line, not trades; degraded windows are excluded, as everywhere else; rows are capped
  and repeats collapsed; no raw total on the page; the end-of-day script moves to item 18.
- **Order changed, 15:27 ET, to finish faster:** the builder started now on its own branch `ll/i17`, from
  group A's item 5 commit (7cabbfbb), not after group A finishes. The reviewer mapped every hunk: item 17's
  edits in `api.py` and `index.html` do not overlap group A's ranges, and the builder is told not to enter
  them. This departs from the one-group-per-shared-file rule; the join merges group A first, then item 17,
  with the full suite after. Code now; its tests run after 16:05 through the guard.
- **Item 18 research, in at 15:35 ET** (`docs/audit/research/daily-review-loop-2026-11-18.md`). What it found
  today (counts at 15:25, they move):
  - Shadow did not trade for structural reasons, not for want of signals. The signal desk: 71 of 80 views
    sit under the shared 0.33 bar on their own strength, and the chart cap holds the other 9 at 0.26. The
    drive: its earned confidence 0.19 refuses every fire, and its what-if record stopped at the 100-row
    cap at 14:09. `long_term` (paper): R7 stopped 281 of 281 proposals; R7 alone stopped 73.
  - Loosening would not have made money today. The drive's direction was right in 33% of readings today
    and 49% over 37 recorded sessions (mean +3.2 bp against a cost bar of 17.6-23.7 bp). In 4 of the 5
    largest moves (1.2-2.2%) it pointed the wrong way at the start. A causal stop-and-reverse rule on the
    same bars made -0.5 to -10 bp a trade gross at four sizes: noise, so it is not registered as a rule.
  - The 73 `long_term` proposals that R7 alone stopped (what item 5 frees) graded at one hour: 4 independent
    trades, 0 wins, -$305. Not the live exit, and below every floor, but no reason to expect a gain.
  - The design: one review per evening after 16:05 with four parts (facts per strategy, the why-not funnel
    with sole-blocker counts, opportunities with causal triggers kept apart from hindsight legs, and
    hypothesis lines with their floor). No model, no value. A shadow change is set by
    `config_sync --set` from an allow-list (never `long_term`, never a pinned or never-loosened key),
    judged only on trades after its version bump; a failed shadow strategy is switched off by its
    `*_enabled` row, never deleted. Paper items go to "needs your word". No second learner: the tuner,
    auto-promotion, the council and the rule loop keep their jobs.
  - Build tonight (outside the bot): `src/tbot/research/eod_review.py` and `scripts/eod_review.py`
    (named so, because `tbot.llm.daily_review` already exists). Builder started 15:41 ET on `ll/i18`.
- **Item 19 (new, from that research): let the signal desk trade in shadow.** H1: a shadow-only act bar for
  the desk (a new key, pinned off on a prod profile, never read by an order path), because the 0.33 bar is
  shared with paper and the chart cap is never loosened. It touches `config.py` (group A) and `app.py`
  (group B), so it is built from the join head if time allows, else Thursday. H2: the drive's what-if row
  cap (100 a day) is a shadow settings row; it is raised at tonight's restart with the item 7 rows, so the
  drive's what-if record runs all day. H5 (re-check a `no-contract` bar on the next cycle) is Thursday.

## 7. Order and gates

The brief files under `docs/audit/research/` are git-ignored (`.gitignore:71`): builders read them by
absolute path in the main checkout (`/Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git/docs/audit/research/...`).

1. **Docs commit D2 on `base_tsla`** (documents only): this plan, `docs/BUILD-STATUS.md`, the night plan,
   `docs/research/auto-parameter-learning-2026-11-18.md`. Never `docs/MONDAY-VALIDATION-CHECKLIST-2026-11-16.md`.
   Proof 1: `git diff --name-only 01e42846 D2` lists only `docs/` files. No other commit on `base_tsla`
   until the fast-forward in step 8.
   **Done 11:59 ET:** D2 = `fcef0c2c`; proof 1 passed (only `docs/` files). Because `base_tsla` moved from J
   to D2, the R4 rollback line of the night plan (5.3) would no longer fast-forward, so `ll/r4-rollback`
   now points at `e8e571bd` = D2 plus D's code (non-docs only). Proofs 4, 5 and 6 pass, and the one-liner
   was run on a throw-away clone with dirty docs files: it fast-forwards, the code equals D, and a second
   run does nothing. The old target `c701e67e` stays as `ll/j-rollback`.
2. **Staging branch K** from D2: merge L2, L3, L8 group 1, L8 group 2 (round 2 simulated it: no
   conflict); each group's own tests run on K, L8 group 2's again (it was verified without group 1's
   four fix-round commits). Line numbers move on K (for example L2 adds 278 lines to `engine.py`).
3. **Builders from K**, once the rounds end (even before 16:05):
   - Group A, one builder, from K after K's tests passed (863 passed, 12:09): item 4 as its own
     reviewed and verified commit first (so M can take item 4 alone), then 5, then 14 (b). Files: `config.py`,
     `storage/config_table.py`, `engine.py`, `long_term_exits.py`, `paper_trading/compute/long_term.py`,
     `app.py` (boot-call lines; item 5's hunks `:11317`, `:12317`; item 14's `:1933-1950`, `:3010-3050`,
     `:8036-8056`), `risk/rules.py` (R7), `research/replay.py`, `shadow_learning/rules/research/parity.py`,
     `paper_trading/learning/long_term_giveback_shadow.py`, `long_term_trend_shadow.py`, `docs/long-term.md`,
     `losing_streak.py`, `drawdown.py`, `capital.py`, `api.py`, `index.html`, `tests/conftest.py`, `bases.py`, `schema.py`, `interpret.py`,
     `intraday_exit_replay.py`, `parameter_candidates.py`, every file under `rules/seed/` and its tests
     (`tests/test_rule_seeds.py`, `tests/test_rule_seed_notes.py`, `rules/seed/NOTES.md`), new boot modules,
     and the tests named in 6.4 and 6.14.
   - Group B, items 9b and 13: `webull_chain.py`, `webull_quotes.py`, the one `app.py` hunk at
     `:10835-10895`, and their tests.
   - Group C, item 10: `scripts/param_evidence_report.py` and its tests, the pre-registration note.
   - No group edits CLAUDE.md. Group A starts after round 3 clears 6.14; B and C may start after round
     3 clears their sections.
4. **Market-hours guard:** every pytest runs through `~/tbot-wt/guarded_pytest.sh <export> <args>`. It
   waits while the 1-minute load is over 12, the system-wide free memory is under 20%
   (`kern.memorystatus_level`; not the swap "free" figure, which stays under 1 GB here all day as macOS
   grows swap files), another pytest runs, the newest chain line is a refused read (`webull_chain: hot
   coverage ... below the 90% floor`; an accepted read is `webull_chain: hot N/N warm`), the bot's log is
   more than 5 minutes old (the bot is silent), or it is 09:15-09:46. One run at a time (an atomic lock
   that records its PID and is cleared when that PID is gone). Each run gets HOME and `TBOT_DATA_DIR`
   pointed at a fresh temp folder; it runs from a `git archive` export with no colon in its path and
   stops unless `tbot.__file__` is under that export; `nice -n 19`. It checks only before each run, so a
   builder keeps each run short (one test file or one group's tests). Every run is logged to
   `~/tbot-wt/reports/builder-test-minutes-2026-11-18.log`, so the 16:08 verdict can be read against it.
5. **Each group:** an adversarial review, a fix round, an independent verifier who runs the code and
   mutation-tests the new tests (mutants with HOME and every data folder redirected to a temp folder).
6. **After 16:05, the join:** the integrator joins A, B and C onto K as commit M and writes every
   CLAUDE.md entry and its pinned test, keeping the name `ll/r4-rollback` in the R4 entry as history and
   adding the new branch (`tests/test_r4_claude_md_entry.py:75` and the `webull_chain.py` notes at :271
   and :354 name it). Proofs 2 and 2b: each file of M that only one group touched equals that group's
   reviewed file; for a file two groups touched (`app.py`), M's diff against K equals the union of the two
   reviewed diffs. A narrow verifier reviews and mutation-tests the integrator's CLAUDE.md entries and
   tests. Proof 6: `git diff --name-only D2 M` shares no path with `git status --porcelain` of the main
   checkout (M must not touch the evening plan, BUILD-STATUS or the night plan). Then one full suite on M
   and ruff.
7. **Two rollback branches**, each = M plus one commit that restores the NON-docs paths only (so the
   dirty docs files never block the fast-forward): `git checkout <J or D> --` the changed and deleted
   paths, and `git rm` the paths M added (`git diff --no-renames --diff-filter=A`), as for `e8e571bd`.
   After a rollback, the new settings rows log "config row refused: unknown" warnings; that is expected:
   - `ll/m-rollback-tonight`: the code of J `01e42846` (takes back tonight; R4 and batch B stay).
   - `ll/m-rollback-r4`: the code of D `4353467e` (takes back tonight, R4 and batch B; the same code as
     `c701e67e`).
   Proofs for each: 4 (`git diff --exit-code <J or D> <branch> -- . ':(exclude)docs'`), 5 (M is an
   ancestor of the branch), 6 (its diff from M shares no path with the dirty files). The old
   `ll/r4-rollback` cannot fast-forward from M; the night plan's 5.3 line and the runbook name the new
   branch. A rollback of L3 also restarts the sidecar.
8. **Go-live, while flat, before 05:45 ET** (the 06:00 LaunchAgent restart boots whatever is on disk;
   if go-live is not done by 05:45, `base_tsla` stays at D2 and 06:00 boots J's code):
   1. Check `base_tsla` equals D2 and the book is flat (`/api/data/positions` empty); re-run proof 6.
      Note cash and the realised P&L from `/api/account`. If a `long_term` lot is open, remember it: the
      row `long_term_same_day_only` False is set after step 2 (the old code refuses unknown keys) and
      before step 5, and I tell you (item 4 goes live on the next flat night).
   2. `git merge --ff-only M` in the main checkout.
   3. `bluegreen_restart.py --check-only` (path in the runbook; it boots the main checkout, so it checks
      M only after step 2).
   4. Item 7's rows: `python -m tbot.storage.config_sync --set macd_rsi_rsi_low=35 macd_rsi_rsi_high=65`.
   5. Restart the bot: `launchctl kickstart -k gui/501/ai.wybe.tbot`.
   6. Restart the sidecar: re-read its PID (`pgrep -f 'llm_shadow.py --serve'`; 44861 now) and stop it;
      wait until `ps -p <pid>` shows it gone (it holds an flock in
      `llm.lock`; the file stays, and exit 75 means the lock is still held); then from the repo root
      `nohup .venv/bin/python scripts/llm_shadow.py --serve >> logs/llm_sidecar.out.log 2>&1 & disown`
      (it loads its own key).
   7. Boot checks: every new boot line; no error-list line; cash, realised P&L and open lots equal to
      the cent with step 1; the R4 line; the sidecar's first pass.
   8. The end-to-end test: every API route answers 200; the page renders with no script error; every
      boot line; cash, realised P&L and open lots equal to the cent with step 1; `held_read_mode` is
      "act" (item 4 needs L2); `paper_halts_off` and `paper_r7_off` read true in `/api/drawdown` and
      `/api/account`; a `decide` grid on the live config gives the expected reason for each
      case; the boards pass. Then `m-checked.ok` and the pop-up. The first real same-day sale is
      tomorrow at 15:40.
   **If any check in 2-8 fails:** fast-forward to `ll/m-rollback-tonight`; restart the bot only if it was
   already restarted (a failure in steps 2-3 needs no restart, as night-plan 5.3 says), and the sidecar
   only if it was restarted; set item 7's rows back to 30 and 70; if the R4 part is at fault,
   `ll/m-rollback-r4`. Tell you at once. If the permission check refuses a git or launchctl command, I
   give you the exact command to run.
   **Safety timer:** before step 2, dry-run it, then start `~/tbot-wt/safety_timer.py --live-ref <M's SHA>
   --rollback-ref ll/m-rollback-tonight --ok-file ~/tbot-wt/m-checked.ok` (the default ok file,
   `r4-checked.ok`, names J and would make it roll a good go-live back). It acts only 05:30-05:45, when the
   ok file is missing, names another commit, or its `checked_at` is not after the bot's start: it
   fast-forwards to the rollback without a restart, and the 06:00 LaunchAgent restart boots the rollback.
   After step 8.8: `write_r4_checked.py --commit <M's SHA> --out ~/tbot-wt/m-checked.ok`. Both need the full
   40-character SHA. The dry run uses the runbook's `--fake-now "2026-11-19 05:31:00" --date 2026-11-19
   --log /dev/null` after step 2. Any bot restart after the check (other than the 06:00 one, which comes after
   05:45) would make `checked_at` older than the start and the timer would roll a good go-live back, so no
   restart follows the check. The latest start of step 2 is 05:00 ET.
9. **Cut-offs:** a group not verified by 00:30 ET stays out (room for a second full suite); M is built
   without it. Item 4 does not go live without item 1; item 14 not without item 4.
10. **Tomorrow, Thu 19 Nov, rollback triggers** (decision 6 asks for one in-market restart, while flat):
    any 429 line; chain pauses in 5 or more of the first 15 minutes; fewer than 8 usable minutes in
    09:30-09:44; a program error from the new code. A permission (401/403) or clock-skew answer is
    reported, not rolled back (the 17 Nov rule). The branch: `ll/m-rollback-tonight`; if the R4 part is
    at fault, `ll/m-rollback-r4`. A `long_term` lot still open at 15:45 with a fresh bid is not a restart
    case: it is closed by hand (`python -m tbot.ops.manual_close` or the dashboard's Sell). Without your
    yes to decision 6, a bad sign waits until 16:05: up to one session of paper trades on the new code.
    With the halts off, these triggers are data and program errors only. No automatic loss tripwire is
    built tonight (it would be untested code). Instead I read the day's realised P&L and `long_term`'s
    entries (fills, including open lots) at each checkpoint (09:46, 10:33, 12:03, 14:03, 15:45) and send you
    a pop-up if the loss passes $300 or `long_term` has made 5 entries. The only levers in session are the
    dashboard's Sell (it closes a lot and stops no new entry) and the one restart of decision 6. The monitor and the wake-up timers are re-dated for 19 Nov. Watch
    points: 09:46 the data verdict; 15:30-15:40 the first same-day sale; 16:08 the day verdict.

## 8. Decisions for you

Defaults apply if you do not answer before the item is built (group A started item 4 at 12:27).

1. **Item 5 reading:** the four stopping rules come off on paper (default, from your 12:00 words); say
   which to keep if you want any.
2. (Item 6 is overtaken: R7 comes off on paper with item 5.)
3. **Item 14:** not built tonight (6.14). "ride on" asks for it on a later night, after its own review.
4. **P17/P18 against "It shouldn't stop":** the automatic pause (T5.6, not built) never pauses paper by
   itself; it only raises the red alert and proposes (the default). To let it pause paper, say so.
5. **L2:** keep (default), "hold L2" or "L2 shadow first" (item 4 then waits too).
6. **Thu 19 Nov:** may I restart once in market hours, while flat, to roll back tonight's changes on
   the triggers of section 7 step 10? Default: no restart in market hours; a bad sign is reported and
   rolled back after the close.
7. **The 10-minute entry cut-off before 15:40** (6.4): default yes.
8. Later, not tonight: L-D1 to L-D8 (6.10); prod ceilings for the streak halt.
9. **R7 for `long_term`'s paper buys:** off (default, as told at 12:02) or kept on (about one `long_term`
   entry a day). Without it, up to 10 entries a day and about $450 a day of spread are possible. A
   promoted `opening_drive` or `macd_rsi` keeps R7 either way.
10. **The verifier model for group A (items 4, 5, 14 touch the money path):** CLAUDE.md keeps the stronger
   model for money-path verdicts; your standing rule is Sonnet unless you say yes for an item. Default:
   Sonnet 5.5. Say "Opus for A" to use the stronger model for that verifier.

## 9. How this plan is checked

- Rounds: two fresh reviewers (Sonnet 5.5) a round: (a) steps, code facts, mechanics; (b) your asks,
  CLAUDE.md, honesty. They read the code, run no tests, change nothing.
- Every finding is applied as a new version, with the table in section 10.
- **Stop rule:** a fresh reviewer finds nothing that would fail or mislead, and every real risk has a
  stated control. Then building starts, also in market hours (your 11:01 words), under step 4's guard.
- If the rounds have not ended by about 20:00 ET, unclear items move to Thursday night, in this order
  of priority: 4 and 1 first, then 5, 14, 13, 9b, 7, 8, 10.
- 100% is not possible. A review removes mistakes; it cannot prove there are none.

## 10. Review rounds

| Round | On | Verdicts | Blocking | Should fix | Notes |
|---|---|---|---|---|---|
| 1 (11:11-11:27) | Version 2 | (a) ready after fixes; (b) ready after fixes | 3 | 21 | about 10 |
| 2 (11:39-11:53) | Version 3 | (a) ready after fixes; (b) ready after fixes | 2 | 26 | about 8 |
| 3 (11:57-12:13) | Version 4 | (a) ready after fixes; (b) ready after fixes | 2 | 20 | about 8 |
| 4 (12:14-12:25) | Version 5 (changed sections) | (a) ready after fixes; (b) ready after fixes | 5 | 16 | about 8 |
| 5 (12:27-12:39) | 6.5, 6.14, 7 steps 7-10, 8 | ready after fixes | 1 | 9 | 2 |
| 6 (12:41-12:52) | 6.5 only (item 5) | ready after fixes | 0 | 6 | 4 |

Round 1 findings and where each is applied:

| # | Kind | Finding | Applied in |
|---|---|---|---|
| b1 | Blocking | The replay row said the same-day rule came out ahead with R7; the brief says overnight came out ahead. You were told the wrong sentence at 10:56 | 6.4; corrected to you at 11:20 |
| b2 | Blocking | Your 10:23 message was missing, with no per-item cover for the paper changes | Section 1 (table), 3; BUILD-STATUS row |
| a1 | Blocking | The R4 rollback branch cannot fast-forward from M; "M plus a revert to J" keeps R4 | Section 7 step 7 (two rollback branches; CLAUDE.md and 5.3 updated) |
| b3 | Should | The 10:45 table differs from tonight's; no defaults | Sections 2 and 8 |
| b4, a7 | Should | Item 5: I told you it would stop paper tomorrow; only the switch is pinned; the kill switch number | 6.5 |
| b5, a5 | Should | Item 6: no money terms; design was option A's; coupling overstated; the strict xfail; the `capital` lever | 6.6 |
| b6, a3, a4, a6 | Should | Item 4: L2's real mechanism; L2 gate; late entries; prod pin; what it gives up; the overnight arm | 6.4, 6.8, section 7 step 9 |
| a2 | Should | Item 4's footprint in the learning loop (seeds, schema, interpret, replay, other `decide` callers, tests that pin the old rule) | 6.4; group A's file list |
| b7, a10 | Should | CLAUDE.md entries for items 5, 7, 9b, 13; written once, by the integrator | Section 6 (start) |
| b8, a8 | Should | Item 9b: model figures; another cause; the `app.py` hunk; R9 files; the split; acceptance; the log format | 6.9 |
| a9 | Should | Item 13 had no design or tests | 6.9 |
| b9 | Should | Item 7: unsupported claim; SPY/QQQ; version; dead family | 6.7, section 3 |
| b10 | Should | Item 8: the multiple-look caveat | 6.8 |
| b11 | Should | Carry-over gaps: D17, "L2 shadow first", the pop-up, "start trading again", D18, D7, P17/P18 | Sections 1, 5, 8 |
| b12 | Should | The market-hours guard had no mechanism; swap; contamination of the verdict | Section 7 step 4 |
| a11 | Should | No real conflict in `rule_loop.py`; L8 group 2 verified without group 1's fixes; docs commit before K; proofs 2/2b; blue-green; ledger replay; sidecar recipe; cut-off | Sections 6.1-6.3 and 7 |
| b13, a-notes | Notes | Colon rule; times; stale text; item 13's gaps; P27/P28 in the learning plan; line numbers move after L2 | Sections 1, 5, 6, 7 |

Round 2 findings and where each is applied (round 1's are above; round 2 found round 1's b2, b12, b13,
a6, a10 only partly applied, and section 10 no longer says "all applied"):

| # | Kind | Finding | Applied in |
|---|---|---|---|
| a-B1 | Blocking | The blue-green check boots the main checkout, so before the fast-forward it checks D2, not M | 7 step 8 (fast-forward, then the check, then the restart; a failure branch) |
| a-B2 | Blocking | A rollback that reverts docs cannot fast-forward over the dirty docs files | 7 step 7 (non-docs revert only; proof 6) and step 6 (M touches no dirty file) |
| a3 | Should | The P27/P28 docs fix breaks a pinned test; proof 1 missing; two briefs are git-ignored | 5 (Thursday); 7 steps 1 and the paths note |
| a4, b7 | Should | `tests/test_r4_claude_md_entry.py` pins the name `ll/r4-rollback` | 7 step 6 (keep the old name as history) |
| a5 | Should | Seed files and their tests edited by two groups; a seed cannot be "retired" | 6.4; 7 step 3 (group A owns every seed) |
| a6, b6 | Should | Prod pin and the profile field default | 6.4 (pinned True, with the reason; field default False) |
| a7 | Should | The entry cut-off had no design | 6.4 (engine path, constant, minutes, R1 test 10) |
| a8 | Should | "Ledger replay to the cent" named no command | 7 step 8.1 and 8.7 (cash, realised P&L, open lots before and after) |
| a9 | Should | The sidecar recipe (nohup, log, disown; the flock) | 7 step 8.6 |
| a10, b5 | Should | Holding L2 leaves item 4 alone; a lot open at go-live; no triggers for tomorrow | 6.4; 7 steps 8-10; decision 6 |
| a11 | Should | Proofs 2/2b for a file two groups touch; the integrator's entries unreviewed | 7 step 6 |
| a12, b8 | Should | The guard text, the refused-read pattern, the lock, HOME, `tbot.__file__`, a silent bot | 7 step 4; `~/tbot-wt/guarded_pytest.sh` updated and smoke-tested at 11:56 |
| a13 | Should | `@dte7_21` cannot express target 14 | 6.8 |
| b1 | Should | BUILD-STATUS rows for the 10:23 and 11:38 words | BUILD-STATUS (rows added) |
| b2 | Should | The item 6 flip and its cost (about one entry a day) | Sections 1, 2, 6.6, 8 |
| b3 | Should | "try completing fast" not recorded; speed against the stop rule; ETAs | Header; section 1 |
| b4 | Should | Decision 3 lacked the cost shown at 11:22 and R1's "do not build" | 6.14; decision 3 |
| b9 | Should | Items 9b and 13 had no named tests; their entries' wording | 6.9 |
| b10 | Should | The learning answer was only in chat; the version bump | 6.10; 6.4 |
| b11 | Note | The halt is dormant on prod too; offer "leave it" | 6.5; decision 2 (default leave it) |
| b12-b15, a14-a15 | Notes | Times; -29%/-33%; "level 2/3" against items L2/L3; 7-21 against "2 weeks to 1 month, or more"; U1 caveat; the 15:30 cut-off as a decision; the unnamed test gaps; minutes, not clock times; splitting item 5 off (done: default leave it) | Sections 1, 3, 5, 6.4, 6.8, 6.9; decision 7 |

Round 3 findings and where each is applied (round 2's a5 and a7 were only partly applied; now fixed):

| # | Kind | Finding | Applied in |
|---|---|---|---|
| b-B1 | Blocking | Version 4 flipped item 5 to "leave it" and did not tell you | Section 2; 6.5 (your 12:00 words: build); BUILD-STATUS row |
| b-B2 | Blocking | The `capital` row is not a lever (it re-bases the ledger) | 6.6 (the lever removed) |
| b3 | Should | Item 6's cost in money terms | Overtaken: R7 off on paper (item 5) |
| b4, b5, a2, a4, a6 | Should | Item 14: hidden facts; the shadow entries; files; key names; four mechanics; the control drifts | 6.14 (default now (b) ride after the target; give-back and trend not built) |
| b6 | Should | The parameter-version bump had no writer | 6.4 (stated as a Thursday gap; nil risk tonight) |
| b7 | Should | Tomorrow's triggers: manual close; the permission exception; the R4 branch; money terms | 7 step 10 |
| b8, a9 | Should | Missing tests (a raising rung; the UTC date); the end-to-end test undefined | 6.4; 7 step 8.8 |
| b9 | Should | Readings not said in the entries | Section 6 (start) |
| b10 | Should | Staging K ran before the stop rule | BUILD-STATUS row (a reading of "try completing fast"; K joins already-verified branches only) |
| b11 | Should | The web agents' rules | 6.15 |
| a1 | Should | No safety timer at go-live; the latest start; refused commands | 7 step 8 |
| a3 | Should | Item 4 as its own commit; builders after K's tests | 7 step 3 |
| a5 | Should | The seed owner; missing files and tests | Section 4 row 8; 6.14; 7 step 3 |
| a7 | Should | The entry cut-off minute and its place | 6.4 (15:29:00; per intent in the candidate loop) |
| a8 | Should | The 15:40 sale at the small concession | 6.14 (a `long_term` must-fill set) |
| a10 | Should | The PID; the failure branch; item 7 rows; `git rm` in the rollback; proof 6 again | 7 steps 7 and 8 |
| a11 | Note | The guard: a START line; temp homes; the `pytest` pattern; a run deadline | `~/tbot-wt/guarded_pytest.sh` (updated) |
| notes | Notes | Times; decision 4's wording; 6.10 is a design; $265 is a counterfactual; the 27 Oct hold superseded; D2 done; nothing to clear by name; the verifier model | Sections 1, 6, 7, 8 |

Round 4 findings and where each is applied:

| # | Kind | Finding | Applied in |
|---|---|---|---|
| b-B1 | Blocking | Item 14 (b) on paper by default goes against all three briefs and his 27 Oct and 13 Oct words; the +$275 is one-sided | 6.14 (default shadow; decision 3); told to you at 12:23 |
| b-B2, a-B2 | Blocking | Stale give-back text in sections 2, 4 and 6.14 | Sections 2, 4; 6.14 rewritten |
| a-B1 | Blocking | The safety timer's default ok file names J; "M" is not a ref; the writer's flags | 7 step 8 (`--ok-file`, SHA, `write_r4_checked.py --commit --out`, a dry run) |
| a-B3 | Blocking | An R7 bypass through the config reaches the Strategy Lab and the replays | 6.5 (the live engine path only; lab and replay configs pin both switches True) |
| b3, a5f | Should | Item 5's money terms | 6.5 |
| b4 | Should | R7 was never named by you | 6.5 (its own switch); decision 9 |
| b5 | Should | "No rule that stops trading" is false; two entry names | 6.5 title and entry name |
| b6 | Should | No P&L tripwire with the halts off | 7 step 10 (read-only pop-up tripwire) |
| b7, a6 | Should | The ride's confirmation, state, peak, floor coupling, three bound places | 6.14 |
| b8, a7 | Should | The must-fill set under item 14; the stop's concession change; the cool-off sites | 6.4 (SESSION_END only); 6.14 |
| b9 | Should | The ride's CLAUDE.md compliance | 6.14 |
| b10 | Should | Brief wording | 6.14, 6.15 |
| b11 | Should | The verifier model for money-path code | Decision 10 |
| a4, a5 | Should | The test harness default; arming while off; the fail-closed read; the page and API masks; the three modules' changes | 6.5 |
| a9 | Should | The cut-off's details; a lot open at go-live | 6.4; 7 step 8.1 |
| notes | Notes | 6.16 from code; section 10 counts; readings; V2 arm; the brief's arithmetic; line numbers on K; `--no-renames`; the refused-row warnings after a rollback | 6, 6.14, 6.15, 6.16, 7 |

Rounds 5 and 6 findings and where each is applied:

| # | Kind | Finding | Applied in |
|---|---|---|---|
| r5-1 | Blocking | A switched-off ride cannot learn from live trades | 6.14 (item 14 not built tonight) |
| r5-2 | Should | The ride's one-cycle touch and floor | 6.14 (for a later night) |
| r5-3, r6-1, r6-7, r6-8 | Should | R7 off must not turn shadow refusals into allowed trades; the exact predicate; `long_term_prediction`'s meaning; the tier read once | 6.5 |
| r5-4 | Should | The R7 flag mechanism; one fail-closed reader | 6.5 |
| r5-5 | Should | The page reads the halts in more places | 6.5 |
| r5-6, r6-3 | Should | "Real money keeps all four" is not true on this host | 6.5; section 4 row 5 |
| r5-7 | Should | The conftest patch; a test of the shipped default | 6.5 |
| r5-8 | Should | A new-key row set before the merge is refused | 7 step 8.1 |
| r5-9 | Should | The tripwire was untested code | 7 step 10 (checks at the checkpoints instead) |
| r5-10 | Note | The timer flags and the full SHA; the dry run; no restart after the check | 7 step 8 |
| r5-11, r5-12, r6-9 | Notes | Stale text; "starts clean"; the HALTED texts; section 10 tables; step 8.8 | Header; 1; 6.5; 7 |
| r6-2 | Should | The kill switch's real threshold | 6.5 |
| r6-4 | Should | Readings must not become refusal rows | 6.5 |
| r6-5 | Should | Tests for the narrow scope | 6.5 |
| r6-6 | Should | File lists disagreed (the lab pin) | 6.5; 7 step 3 |
| r6-10 | Note | P17 and P24 superseded | 6.5 |

## Not claimed

No edge and no profit. Every count is under the 30-observation floor. Item 4 is your risk rule; the
replay neither supports nor rules it out. Items 7, 8 and 14 are hypotheses to measure.
