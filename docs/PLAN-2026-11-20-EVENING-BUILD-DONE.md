# Done and history: the build plan of Fri 20 Nov 2026 (moved out on Sat 21 Nov, 19:52 ET)

His words, 21 Nov 2026: "whatever done can you remove everything from this evening build file and move it in different file so that you can look into it later? It is becoming so clustery, right? And whatever running and whatever needed can I have in this file?"
This file is the build file as it stood then, whole: nothing was deleted, and every row number is unchanged. The open items are in `docs/PLAN-2026-11-20-EVENING-BUILD.md`.

# Plan for the evening of Fri 20 Nov 2026

**Version 1, 20 Nov 2026, 14:19 ET.** Written during market hours as a plan only: nothing in it is built before 16:05
ET. His words, 14:18:05 ET: "cna you add all into the build file or plan so that we can start once market closes".
Phase A is already authorised (his words of 10:23:57, 10:40:24, 11:54:39 and 13:09:22 ET; `docs/BUILD-STATUS.md`).
Phase B and the research start at 16:05 on his "go". **Held at 14:30:02 ET by his words "once done let me know dont start building": no phase B or C item starts until his next word.** Phase C waits for his word on each item; a bare "go" takes each
item's silent result. Sections 0-6 below hold the detail of every row.

<!-- DONE-STATUS:START -->
**Finished steps, newest first** (written 2026-11-24 10:19 ET by the heartbeat)

| # | Step | Status | % complete | ETA (ET) | Agent activity | Note |
|---|---|---|---|---|---|---|
| | **DONE (158)** | | | | | |
| 228 | Wave 5 LIVE: 680af31e (docs 20529576), restarted 07:04 ET while flat, PID 73928; full suite 24,208 passed 0 failed; sidecar PID 75410; rollback ll/w5-rollback-1124 (b81f0f48); pushed | done | 100% | done 07:07 | — |  |
| 223 | Check the 06:00 restart: PID 26452, 0 Traceback, 0 ERROR, flat; the settings table's long_term_stop_fraction 0.15 wins (the boot's WARNING line) | done | 100% | done 06:46 | — |  |
| 243 | Join branch ll/p24-w5-join from 55bfcecc: ten items merged, join fixes W5-A to W5-F, CLAUDE.md wave-5 commit; head 680af31e | done | 100% | done 06:46 | — |  |
| 232 | Build F6 post-mortem with a fast host clock (ll/p24-postmortem-clock) | done | 100% | done 05:32 | — | VERIFIED WITH NOTES (42/42 mutants; 101 real trips: only the 3 rows of 23 Nov change); MERGED into the join. The 3 stored rows of 23 Nov are not rewritten |
| 235 | Build F7 one give-back and trend shadow record per lot (ll/p24-per-lot-shadow) | done | 100% | done 05:00 | — | VERIFIED WITH NOTES (37/41 mutants; 14-cycle 4-lot differential identical); MERGED into ll/p24-w5-join (41586b9a) |
| 227 | Wave 5 research briefs (one per feature, each ends confident yes/no): items 5-16 | done | 100% | done 03:38 | — | all briefs done: confident yes except F9 (row 239), the macd_rsi arms and the IV percentile |
| 218 | Direction and rules review (your words 24 Nov 02:19:52): R1 readings, R2 market, R3 option economics, R4 rules and validation, R5 outside evidence; then an independent checker; report docs/research/direction-and-rules-review-2026-11-24.md | done | 100% | done 03:20 | — | report done; checker confirmed 11 of 13, corrected 3; 15% stop replay: +$371 vs +$751 for 20% on 18 lots |
| 222 | long_term stop 20% -> 15% on paper for this week (your words 24 Nov 03:04:26 ET): settings row written 03:05:51 ET and read back; long_term version 4; loads at the 06:00 restart; dated CLAUDE.md amendment written (LONG-TERM-STOP-15) | done | 100% | done 03:10 | — |  |
| 207 | Why Monday's trades failed (paper and shadow): final report DONE after the close (docs/research/day-review-2026-11-23.md; the 14:35 report was the first look); your word on each suggestion is row 210 | done | 100% | Mon done 17:08 | — |  |
| 203 | Friday rule list: CONFIRMED by you (04:2x ET): no rule change for any strategy; Monday trades on the same rules; extras 1-3 not applied unless you name them | done | 100% | Mon done 04:19 | — |  |
| 202 | Independent check of the 20 Nov review DONE: reliable with corrections (Sell latency, mirror outage counts, R21, G16) | done | 100% | Sun done 23:53 | — |  |
| 199 | Friday deep review: long_term DONE: Fri +$768.94 (8 of 8); the +15% target won 14 of 14: keep; change nothing in paper (85%) | done | 100% | Sun done 23:53 | — |  |
| 200 | Friday deep review: macd_rsi DONE: no signal-rule change advised; 44.3 changes nothing; optional cleanup of ungradeable 15:40 signals (your word) | done | 100% | Sun done 23:50 | — |  |
| 201 | Friday deep review: signal_desk DONE: no desk dial change advised (75%); its no-trade cause is the chart cap; one figure in the money check's text to correct at the join | done | 100% | Sun done 23:50 | — |  |
| 186 | Money check: READY for the join (56a5c850; verified, no blocking; 18 test gaps closed; re-check passed) | done | 100% | Sun done 23:27 | — |  |
| 22 | Laptop plugged in at 14:33 ET (on mains power); keep the lid open for Monday's session | done | 100% | Sun done 15:21 | — | the bot misses the session if the Mac sleeps |
| 161 | Item 2 (row 161): stays as built: if the drive lock cannot read its mark, opening_drive stays locked and an ERROR is logged (no change asked) | done | 100% | Sun done 15:21 | — |  |
| 135 | Opening rule for long_term: research done: change nothing (waiting would have dropped early winners, +$173 to +$434); optional shadow test long_term@wait15 on your word | done | 100% | Sun done 14:43 | — |  |
| 128 | Lines 67-69 answered: 67 (item 6, learn from trades), 68 yes (freeze before promotion), 69 SEND, widened to: every table and learning file copied to the shared database daily (row below) | done | 100% | Sun done 14:15 | — |  |
| 124 | Line 66 (item 5): answered wider, his word 13:42:54 ET: remove R17's Tesla event block for long_term on paper, trade all year (row below) | done | 100% | Sun done 13:43 | — |  |
| 188 | opening_drive ADX shadow test: VERIFIED WITH NOTES (fc3ed206; 62 of 69 mutants caught, 7 equivalent or test gaps); to the join; the pin addendum is done on the join head after items 3 and 4 | done | 100% | Sun done 13:25 | — |  |
| 175 | Item 3 (row 175): replaced by his idea (13:20:06 ET): a running copy + a protected versioned archive of every strategy's learning state (row below); as built until it is live | done | 100% | Sun done 13:21 | — |  |
| 187 | Research done: opening_drive loses on DIRECTION (right 43%, needs 54%); high-volume days worse; ADX skip +11 bp, under the cost hurdle; no enhancement has evidence; keep locked and recording | done | 100% | Sun done 12:35 | — |  |
| 159 | Item 1 (row 159): YES, keep as built (his words 22 Nov: "that looks good"): named changes protected for ever, 18 Nov trials 10 sessions | done | 100% | Sun done 12:01 | — |  |
| 110 | Section A (lines 47-65): answered 21 Nov 19:54:12 ET, "Whatever I told you, yes" (my advice on every line) | done | 100% | Sun done 11:44 | — |  |
| 97 | Wave 3 after the wave-2 join: W3-SCHEMA (v24 key with the contract, Postgres hold-off), W3-LEARN, W3-PAGE (escaping, negative age, texts), W3-MONEY (rows 16-19, drive lock); plus: remove the ~/.trading-bot fallback in 4 modules and widen the test guard | done | 100% | Sun done 09:15 | — |  |
| 103 | Wave 3 learning, approved: a code floor so opening_drive cannot unlock by accident (LEARN-6/LEARN-2); macd_rsi@base; shadow arms stop25/dte21/floor_ride; the shadow tuning line (with the nightly loop) | done | 100% | Sun done 09:15 | — |  |
| 112 | Wave 3: adversarial reviews, fix rounds and independent verifiers: done for all 10 groups | done | 100% | Sun done 09:15 | — |  |
| 113 | Wave 3: joined (6119d041), CLAUDE.md entries, full suite 22,529 passed, go-live 09:12:02 ET while flat, pushed 09:14:42 ET | done | 100% | Sun done 09:15 | — |  |
| 115 | Wave 3 W3-REVIEW (approved): daily review, ONE run after the close (~17:15; Friday adds the week); a change ledger; a 10-day look-back that never repeats a failed change; the bot writes the day's last snapshots at the close | done | 100% | Sun done 09:15 | — |  |
| 154 | Overnight (his words 02:29:56 ET): wave 3 finished through every gate and live at 09:12 ET; leftovers listed for the morning | done | 100% | Sun done 09:15 | — |  |
| 185 | Wave 3 LIVE 09:12:02 ET: base_tsla a97625df (pushed 09:14:42); rollback ll/w3-rollback-1122 d39be3d9 (code = 04a39e66); boot 0 ERROR, schema v24; long_term version 3 at 14:12:02 UTC; sidecar PID 87364 | done | 100% | Sun done 09:15 | — |  |
| 181 | Wave-3 money round DONE: R22 + gate-first and row 16 joined; join fixes L and M; all 10 wave-3 items on the join (head 6119d041) with their CLAUDE.md entries | done | 100% | Sun done 08:54 | — |  |
| 184 | Full suite on 14dc94e9: 22,353 passed, 1 failed (a calendar meta test counts a skipped test as red in an export; test-only join fix L being added) | done | 100% | Sun done 08:28 | — |  |
| 182 | Row 16 VERIFIED (e8620a6e): lost orders found again, nothing placed or booked twice in 11 of 11 cases; one lot only; off/shadow identical on 618 rows. JOINING with its CLAUDE.md entry | done | 100% | Sun done 08:22 | quiet 3000 min |  |
| 183 | Wave-3 CLAUDE.md step DONE (head 14dc94e9): 12 entries, every quote checked against the transcript, 4 readings marked for you, rollback "take wave 3 out first"; CLAUDE.md tests 426 passed, 0 failed | done | 100% | Sun done 08:12 | quiet 2965 min |  |
| 180 | Row 16 verifier: NOT VERIFIED (B1: a buy whose send outcome is unknown could no longer be re-read and booked by its own key). Everything else passed: 83 scenarios, 618 recorded rows identical in off/shadow, prod off, exit read never blocked | done | 100% | Sun done 07:23 | — |  |
| 167 | Wave-3 join round 2 DONE: rule-loop, daily review, schema v24, row 19, drive lock joined (head d5cda2cd). All 1,320 test files ran: about 22,300 passed; reds left only for money-a and the CLAUDE.md step | done | 100% | Sun done 07:09 | — |  |
| 179 | Row 16 fix round DONE (52cd8985): a zero or crossed fresh price refuses the buy; the entry read has its own path and never blocks the exit read; composes with row 19; 191 + 3,286 + 704 passed; all mutants caught; order sites unchanged | done | 100% | Sun done 06:56 | quiet 3000 min |  |
| 162 | Row 16 strict review: MERGE AFTER FIXES. Clean: no new order site, never above the $1,000 cap. To fix: a stale fresh-read could still buy at the old ask (S1); one 503 on an entry read could delay the held lot's exit read (S2) | done | 100% | Sun done 06:31 | — |  |
| 177 | Drive lock VERIFIED WITH NOTES at e99ebbc8: nothing changes on today's files; if the hand-edit case fires only opening_drive is held (long_term cannot be stopped by it); a new strategy still learns. JOINING after row 19 | done | 100% | Sun done 06:18 | quiet 2943 min |  |
| 178 | Row 19 VERIFIED at 7997051a: never worse than before row 19 in any outage case (0 of 20 cycles shut in all 27 cases); 0 held sends after a 429; R4 order identical. JOINING | done | 100% | Sun done 06:13 | quiet 3130 min |  |
| 176 | Row 19 re-verified WITH NOTES (d6226c9c): safe and no worse than before in every outage case but one narrow one; a one-line fix for that one is being added | done | 100% | Sun done 05:55 | — |  |
| 174 | Drive lock VERIFIED WITH NOTES: today unchanged (n 31, 0.186); never back to 0.55 when judged; 123 probes; but two hand-edit cases still fail open -> closing them before the join | done | 100% | Sun done 05:55 | — |  |
| 173 | Row 19 fix round 2 DONE (d6226c9c): after an outage one timeout no longer shuts the held read (0 of 20 cycles in all 9 cases, was 15); 4,579 passed; 11 of 11 mutants | done | 100% | Sun done 05:37 | quiet 3130 min |  |
| 171 | Schema v24 VERIFIED WITH NOTES: 50,445 rows kept, 8 interruptions left the old table intact, a failed rebuild writes nothing wrong and retries; the shared Postgres gets nothing of v24. Rollback note: old code over v24 cannot write parameter candidates. JOINING | done | 100% | Sun done 05:27 | — |  |
| 172 | Daily review VERIFIED WITH NOTES (e0b892ee): a change is judged from the first session after the first restart, checked against 114 real start records; desk what-ifs count; 34 of 35 mutants; 39 of 39 forged rows refused. JOINING next | done | 100% | Sun done 05:25 | — |  |
| 170 | Rule-loop VERIFIED WITH NOTES: no path to the bot (audited), hashes stable, floors and tiers right, replay R22 matches the live engine in 10 of 10 cases; 2,323 passed. JOINING (round 2) | done | 100% | Sun done 05:25 | — |  |
| 160 | Drive lock fix round DONE (head eebc5dd4): guard covers deletes and child Python; lock fails CLOSED with an ERROR; 2,174 + 17,545 passed (1 known red); 33 of 33 mutants | done | 100% | Sun done 05:22 | quiet 2943 min |  |
| 163 | Row 19 verifier: VERIFIED WITH NOTES. Safe (0 held sends after a 429 in 1,500 sequences; R4 counting identical over 116,687 requests). One residual must be fixed: after a long outage one timeout can keep the held read shut up to 900 s | done | 100% | Sun done 05:17 | — |  |
| 168 | Daily review fix round 2 DONE (e0b892ee): a step is live from the first bot start after it (read from the ledger's process-start rows); desk what-ifs count; 588 + 878 passed; 13 of 13 mutants | done | 100% | Sun done 05:10 | quiet 3189 min |  |
| 169 | Schema v24 fix round DONE (5374ec15): the test now catches the missing hold (M19 killed), M11 killed; docstrings | done | 100% | Sun done 05:04 | quiet 3196 min |  |
| 166 | Rule-loop fix round DONE (head 6da13734): both floors before any verdict, tiers apart, no bid before the pick, validator gaps closed; 1,269 + 376 passed; 13 of 13 mutants | done | 100% | Sun done 05:03 | quiet 2943 min |  |
| 156 | Schema v24 review: MERGE AFTER FIXES, no blocking in src; migration 0.72 s on a real-size copy, ids and counter kept, rollback clean on kill -9, failure never stops the boot; the shared Postgres gets nothing of v24 | done | 100% | Sun done 05:00 | — |  |
| 165 | Daily review verifier: NOT VERIFIED (V-1: a step was counted live from the latest restart, not the first one after it was written; V-2: desk what-ifs not counted). Every other rule held over 26 simulated sessions; 39 of 39 forged rows refused | done | 100% | Sun done 04:58 | — |  |
| 153 | Wave-3 join round 1 DONE: head 9e75e591 on ll/p21-w3-join (from the live 04a39e66): W3-CAL, dashboard part 1, R17 + its hunk, join fix F; every group set green (1,561 / 2,675 / 2,378 + 1,691 passed, 0 failed); CLAUDE.md files 417 passed | done | 100% | Sun done 04:42 | — |  |
| 140 | Rule-loop review: MERGE AFTER FIXES (L3-5 alone MERGE); no path to the bot, v1 hashes unchanged; to fix: the 30-trip floor, tiers blended, a bid before the pick, two rule-validator gaps | done | 100% | Sun done 04:42 | — |  |
| 157 | Daily review fix round DONE (head c9785fcb): B1-B3 and S1-S5 fixed; red 29 failed on the old code; green 564 + 878 passed (only the 2 known text reds); 18 of 18 mutants | done | 100% | Sun done 04:33 | quiet 3189 min |  |
| 155 | R22 + gate-first VERIFIED WITH NOTES (head 58e98316): orders identical with the record on or off; R22 refuses the opposite side in every case, 0 of 29 past entries; pins hold on prod; 25 of 25 mutants; cost about 18 ms a cycle worst case. READY TO JOIN (money groups join last) | done | 100% | Sun done 04:09 | — |  |
| 164 | R17 READY TO JOIN (7c15441f; follow-up tests added, 19 of 19 mutants): queued for the wave-3 join after W3-CAL and dashboard part 1 | done | 100% | Sun done 03:53 | — |  |
| 149 | Row 19 fix round DONE (head e5ccbb33): late-slice sample fixed, the held read never extends the shared pause, recovery no worse than before, texts true after rollback; 4,559 passed, 11 of 11 mutants | done | 100% | Sun done 03:38 | quiet 3130 min |  |
| 158 | R17 verifier: VERIFIED WITH NOTES. Prod 0 differences (629,392 verdicts per setup to 30 Jun 2027); paper same_day changes 7,924 verdicts, all inside 24-27 Jan 2027 as decided; exit fix only for a same-day lot opened today. READY TO JOIN after a small text/test follow-up | done | 100% | Sun done 03:38 | — |  |
| 131 | Row 16 BUILT (head 4c7409d7, on R22): a fresh price before a long_term buy + one re-send; 107 tests, 26 of 26 mutants; order sites unchanged; prod pinned off | done | 100% | Sun done 03:37 | quiet 3000 min |  |
| 152 | Drive lock review: MERGE AFTER FIXES, nothing blocking; 819 passed; 22 of 23 mutants; to fix: the test guard misses deletes, the lock must fail closed if its mark is lost, one false comment | done | 100% | Sun done 03:05 | — |  |
| 150 | R17 fix round DONE (head d5fbf1a8): prod walk 1,542 verdicts 0 differences; overnight replay rules fixed; 17 of 17 mutants; pytest R17 335, calendar 351, long_term 846, guards 380 passed | done | 100% | Sun done 02:52 | quiet 2944 min |  |
| 144 | Daily review adversarial review: DO NOT MERGE (3 blocking: a step judged from the wrong start; the streak tighten ignores failed steps; old changes re-judged). No path to switch a strategy off. 23 of 23 mutants | done | 100% | Sun done 02:45 | — |  |
| 127 | Schema v24 BUILT (4bac94e8, 399c6d12, 9f35e8ac, 25ea9382): green, 13 of 13 mutants; v24 held from the shared Postgres until your line 69 | done | 100% | Sun done 02:44 | quiet 3196 min |  |
| 151 | R22 + gate-first fix round DONE (32996893 R22, 5f454a19 gate-first): 3 reds green, the recorder never skips later steps, 2 more regressions found and fixed; order sites equal | done | 100% | Sun done 02:41 | quiet 2944 min |  |
| 121 | Drive lock + data-folder fix BUILT (6 commits, head 21a6a057): 98 passed, 15 of 15 mutants; no existing test writes under the real data folder | done | 100% | Sun done 02:30 | quiet 2943 min |  |
| 95 | Full suite on the wave-2 join head 2901ccf4: 21,319 passed, 0 failed | done | 100% | Sun done 02:27 | — |  |
| 96 | WAVE 2 LIVE 02:25:25 ET: base_tsla 04a39e66, PID 13237, 0 errors, schema 23, GR-5 done, 44.3 set, sidecar restarted; rollback ll/w2-rollback-1122 | done | 100% | Sun done 02:27 | — |  |
| 101 | PUSHED to GitHub 02:27:27 ET: base_tsla 99493c58..04a39e66 (332 commits, secret scan clean) + both rollback branches | done | 100% | Sun done 02:27 | — |  |
| 143 | Dashboard part 1 independent verifier: VERIFIED WITH NOTES (30 of 32 mutants; 0 new control or request; escaping clean on all 4 tabs). READY TO JOIN | done | 100% | Sun done 02:27 | — |  |
| 147 | Wave-2 go-live pre-checks: all six pass (no opening_drive unlock, GR-5 one row, v23 on a copy, live-copy test) | done | 100% | Sun done 02:27 | — |  |
| 145 | R22 + gate-first strict review DONE: MERGE AFTER FIXES; money path sound (order sites equal, pick_contract identical, nothing fed back); 25 of 26 mutants; to fix: 3 tests the branch turned red, the recorder guard | done | 100% | Sun done 01:38 | — |  |
| 148 | R17 strict review DONE: MERGE AFTER FIXES; prod 0 differences on 88,434 grid points; paper changes only in the allowed report window; to fix: 1 test that cannot pass (B1), the exemption must check same_day_only (S1), ruff + entry text | done | 100% | Sun done 01:34 | — |  |
| 141 | Row 19 review DONE: MERGE AFTER FIXES, no blocking; held read never reaches a 429 pause, R4 counting unchanged; to fix: a late slice sample (S1), the held backoff in a long outage (S2/S4), two texts (S3/S5) | done | 100% | Sun done 01:28 | — |  |
| 146 | Rule-loop L3-5 BUILT (14c45a9b): the replay now applies R22 like the live bot (it had bought a put beside an open call); 15 of 15 pass directly, 8 of 8 mutants caught; pytest runs queued after the full suite | done | 100% | Sun done 01:05 | quiet 2943 min |  |
| 123 | R17 same-day for every report + long_term exit fix BUILT (1ce58703, 68594808): prod unchanged (full blackout); 14 of 14 mutants caught; pytest runs queued after the full suite; line 66 NOT built | done | 100% | Sun done 01:02 | quiet 2944 min |  |
| 94 | Wave-2 CLAUDE.md step DONE (head 2901ccf4): 5 entries + dated amendments; the 20 text reds green (417 passed, 0 failed); every wave-1 revert order still applies on c621dc5e | done | 100% | Sun done 00:45 | — |  |
| 130 | R22 (a7a17a0a) + gate-first shadow (00b15ecc) BUILT: order sites unchanged, pick_contract byte-identical; 144 passed + 84 guard/named files green; 21 of 22 mutants caught (1 queued); R22 would have refused 0 of 29 past entries | done | 100% | Sun done 00:39 | quiet 2944 min |  |
| 125 | Daily review process BUILT (52d24ee5): all green except the 2 known text reds; 1058 passed earlier; two hunks for the join | done | 100% | Sun done 00:21 | quiet 3189 min |  |
| 139 | Dashboard part 1 fix round DONE (49424939): F1 LLM Council tab now guarded (8 of 8 mutants caught), F2 unknown age never "current", F3 capital text, F6, F8; 2283 passed, 1 known stale pin; no new control or request | done | 100% | Sun done 00:19 | quiet 3481 min |  |
| 142 | W3-CAL notes fixed (8f43f800): the 7 tests a January edit turns red are named, a meta test now catches a missing one; 1650 passed, 0 failed. W3-CAL is READY TO JOIN | done | 100% | Sun done 00:04 | quiet 3495 min |  |
| 129 | W3-CAL verifier DONE: VERIFIED WITH NOTES; R17 differs on 0 of 231,840 minutes; 26 mutants, 24 caught (2 known reach-guard gaps); confirming Q4 deliveries alone does not remove the 28 Jan refuse-all (the Q4 earnings date must be confirmed) | done | 100% | Sat done 23:57 | — |  |
| 132 | Row 19 held read + chain timing record BUILT: 201 passed on the final tree, 1,459 passed with guards; 10 mutants caught, 3 called equivalent; no order or request site added | done | 100% | Sat done 23:55 | quiet 3130 min |  |
| 126 | Rule-loop items BUILT (except L3-5, which waits for the R22 commit): 153 passed, 0 failed on the five changed test files; head 63a826e4 | done | 100% | Sat done 23:54 | quiet 2943 min |  |
| 133 | Dashboard part 1 review DONE: MERGE AFTER FIXES, no blocking (F1 LLM Council tab unguarded, F2 null age, F3 capital text); all 89 page_harness importers + core set run on fcdebd0b: 1 failure only, the stale H7 pin, already fixed on the join (fix E 18cc8241) | done | 100% | Sat done 23:53 | — |  |
| 138 | SAFE STOP done about 22:00 ET (progress saved: WIP commits, HANDOFF notes, VERIFY/REVIEW files); resumed on your "go" | done | 100% | Sat done 23:35 | — |  |
| 134 | SAFE STOP done 21:50 ET for everything except rows 127, 129, 133 (your words 21:46 ET: "complete which are above 90%"); every builder committed WIP + HANDOFF progress; resume file ~/tbot-wt/RESUME-2026-11-21.md; bot and sidecar running; no merge, restart or push | done | 100% | Sat done 21:47 | — |  |
| 93 | Wave-2 join DONE: head 18cc8241 on ll/p21-join; 5 merges, no conflicts; hunks H9, H-M1, H7, H-M12; fixes A-E (shared Postgres release, macd_rsi_rsi_low 44.3, J3, autouse pin, NORMAL_CYCLE_NOTES); guards and group tests green, ruff clean, dead-symbol check exit 0. Left for the CLAUDE.md step: 20 text tests in one file | done | 100% | Sat done 21:35 | — |  |
| 136 | Shadow tab audit done: 24 inconsistencies; 5 fixed by wave 2, 1 by wave 3, 18 not fixed (plan line 77) | done | 100% | Sat done 21:30 | — |  |
| 122 | Dashboard part 1 BUILT (ll/p21-w3-page, 3 commits): 7 unescaped places fixed (0 left in the hostile run), age unknown not negative, readiness text both numbers; read-only proof; review next | done | 100% | Sat done 20:50 | quiet 3481 min |  |
| 119 | All 9 feature research briefs done: every one 'confident to build: YES' (with coordination items settled) | done | 100% | Sat done 20:23 | — |  |
| 102 | Wave-3 paper changes: researched (rows 16, 17-18, 19) and scheduled as separate builds (rows 130, 131, and row 19 pending) | done | 100% | Sat done 20:22 | — |  |
| 120 | W3-CAL fix round done (57b4b382): safe-side changes disclosed, false sentence fixed, tests survive the January edit, probe tested; 1,650 passed | done | 100% | Sat done 20:21 | quiet 3495 min |  |
| 118 | Wave-3 plan cross-check done: 48 gaps (7 blocking); corrected plan ~/tbot-wt/p21-w3-map-v2.md; 3 questions for you (lines 67-69) | done | 100% | Sat done 20:19 | — |  |
| 117 | W3-CAL review: MERGE AFTER FIXES, nothing blocking; R17 identical on all 231,840 minutes to 30 Apr 2027; 3 text/test fixes | done | 100% | Sat done 20:07 | — |  |
| 98 | Shared Postgres: you said YES (19:00 ET); released at the wave-2 join | done | 100% | Sat done 19:53 | — |  |
| 89 | W2-SCHEMA round 2 VERIFIED WITH NOTES: 16/17 mutants; no test dials out (0 connects); one missing reconnect-hold test (added at the join) | done | 100% | Sat done 19:35 | — |  |
| 114 | W3-CAL built (5 commits): Tesla Q1 2027 rows + a probe past 28 Jan + the January procedure; expiry labels; F-R7 guard; DATA-4 tests; 1,644 passed, 0 failed; the 28 Jan refusal stays until Q4 is confirmed in January | done | 100% | Sat done 19:32 | — |  |
| 90 | W2-LEARN VERIFIED WITH NOTES: safe to join; 21/22 mutants; the GR-5 step exact on a ledger copy (long_term rows 29 -> 15); rollback text handled at the join | done | 100% | Sat done 19:01 | quiet 2944 min |  |
| 100 | W2-RECORDS round 2 VERIFIED WITH NOTES: 18/20 mutants; no test writes under ~/.trading-bot (381 files under a fake HOME: 0 files); the same fallback in 4 other modules goes to wave 3 | done | 100% | Sat done 19:00 | — |  |
| 76 | W2-SCHEMA second fix round done (head ff971159): shared Postgres held back (one edit releases it), httpx/httpcore lines sanitised, comments; 1,767 passed, 2 expected reds | done | 100% | Sat done 18:59 | quiet 3801 min |  |
| 107 | Wave-3 plan done (~/tbot-wt/p21-w3-map.md): 5 groups, 25 items, about 10.5 h; order SCHEMA, CAL, LEARN, PAGE, MONEY last; your lines 57-65 | done | 100% | Sat done 18:51 | — |  |
| 106 | Research done: F-N4 third design (one background read, a 25 s wait, R4 unchanged; your lines 52-56) and F-R6 (no model rule writer now; your lines 47-50) | done | 100% | Sat done 18:47 | — |  |
| 105 | Calendar research done: Q4 2026 + a new unconfirmed Q1 2027 row fix the 28 Jan refusal (wave 3); merger: no date, guard test only; expiry days: record-only label. Your lines 43-45 | done | 100% | Sat done 18:44 | — |  |
| 104 | PAPER-2 research done: Webull documents an option stop; the paper account accepted one, never seen to fire; the switched-off stop code once blocked exits 100+ cycles (not fixed); no sell-at-close order. 8 questions for you: section 12 lines 3a-3h | done | 100% | Sat done 18:42 | — |  |
| 108 | OPS-3: free swap 1.6 GB at 18:29 ET (16 GB RAM); the 1 GB gate stays (your words: the Mac has enough memory) | done | 100% | Sat done 18:30 | — |  |
| 109 | Row 24 macd_rsi min DTE: no change (my advice taken) | done | 100% | Sat done 18:30 | — |  |
| 78 | W2-RECORDS second fix round done (head c7c2ca68): stray-file cause found (a fallback to ~/.trading-bot + three tests on load_config(env={})), fallback removed, conftest guard; what-if count, coverage text, lock, missed-session count | done | 100% | Sat done 18:01 | quiet 3859 min |  |
| 91 | W2-PAGE VERIFIED WITH NOTES: safe to join; read-only unchanged (124 routes, same controls); real Chromium 0 console errors, only GETs; 21/22 mutants | done | 100% | Sat done 17:33 | quiet 3886 min |  |
| 92 | W2-MONEY VERIFIED WITH NOTES: no money-path defect; order sites unchanged; 11,087 of ~88M exit decisions differ, all at the exact cent edge; real 4-20 Nov replay identical; per-item revert orders and one label change go into the CLAUDE.md step | done | 100% | Sat done 17:32 | quiet 3887 min |  |
| 79 | W2-LEARN fix round done (head e891f117): L1 ruff opt-out, L2 reader guard by equality, L3 wider scan + stated limits, L4 GR-5 step text, L5, L6; 4,832 passed, 0 failed; L8 (8 rollback orders) goes to the join | done | 100% | Sat done 17:09 | quiet 3911 min |  |
| 86 | W2-MONEY fix round done (head f0079f2a): M1 by the join, corrected H7, operator text (the edge fix covers every ladder lot), M5 anchored stem, M7, M8, M9, M11, M12 hunk; 3,787 passed, 0 failed; order sites unchanged | done | 100% | Sat done 16:48 | quiet 2944 min |  |
| 85 | W2-PAGE fix round done (head c8cabd29): W1 live tiers, W2 chart_gate way back veto, W3 the bound's z on the label, W4 two baseline lines, W5 one poll timer, W6-W10, P-17 + H3; read-only counts unchanged | done | 100% | Sat done 16:32 | quiet 3948 min |  |
| 74 | DATA-4 verified with notes; joined (ea63d8a6) with its CLAUDE.md entry (e941d3cd) | done | 100% | Sat done 15:00 | quiet 4040 min | ~/tbot-wt/p21-data4 |
| 84 | W2-MONEY built (edc1eee5): exact edges for long_term and the shared ladder, R16 count, GA-B1, UIS-9, stall tracer, PAPER-1/3/5; hunks H-M1 v2, H7 | done | 100% | Sat done 14:59 | quiet 2944 min |  |
| 87 | Join fix: two guard collisions (moved-module guard) fixed on the join (4d15762f); lesson logged | done | 100% | Sat done 14:59 | — |  |
| 80 | W2-PAGE built (02b281bc): 16 items incl. stuck exits shown, long_term gate panel, string modes table, hidden tabs polled once a minute | done | 100% | Sat done 14:49 | quiet 3948 min |  |
| 83 | W2-LEARN built (87424e19): GR-5 reader guard, LEARN-2 text, G4/G5 test gaps, a real test-order bug fixed in conftest | done | 100% | Sat done 14:35 | quiet 3911 min |  |
| 77 | CLAUDE.md re-check: MERGE; merged into the join (dc579241) plus the R1 wording fix | done | 100% | Sat done 14:33 | quiet 4067 min | ~/tbot-wt/p21-claude |
| 82 | W2-RECORDS built: G3 test gaps, S-C8, F-19a, S-C7, DATA-3, PD-2 (31f2bb0d); hunk H9 for app.py | done | 100% | Sat done 14:22 | quiet 3859 min |  |
| 75 | CLAUDE.md review: MERGE AFTER FIXES, 6 blocking (5 rollback orders that conflict; 2 quotes wrongly called absent) | done | 100% | Sat done 14:11 | quiet 4067 min | ~/tbot-wt/p21-claude |
| 81 | W2-SCHEMA built: migration v23, DATA-2 session phase and book scope, DATA-8, D7 (229ce952) | done | 100% | Sat done 14:07 | quiet 3801 min |  |
| 56 | Full suite on the join head: 20,496 passed; 2 failed (1 environmental clock test; 1 guard fixed in 166e49a2) | done | 100% | Sat done 14:07 | — |  |
| 70 | CLAUDE.md drafted: 14 commits (entries for G1-G5, the Sell amendment, RULES-4/5/6/11/12, the 126 s correction); 32 quotes checked against the transcript | done | 100% | Sat done 13:51 | quiet 4074 min | ~/tbot-wt/p21-claude |
| 53 | G2 MONEY re-verified with notes; joined last (a447b4fc) | done | 100% | Sat done 13:32 | quiet 4128 min |  |
| 55 | Join complete: G5, G3, G4, G1, G2; hunks H1, H2, H4, H5, H5-tests, ui7-fixture applied (6c47e222) | done | 100% | Sat done 13:32 | — |  |
| 72 | Wave-2 planner: ~/tbot-wt/p21-w2-map.md (5 groups, 43 items) | done | 100% | Sat done 13:22 | quiet 4138 min | ~/tbot-wt/p21-w2-map.md |
| 59 | Wave 2 planned; four groups and money part 1 started (rows 80-84) | done | 100% | Sat done 13:22 | — |  |
| 71 | DATA-4 built: eight 2027 FOMC rows; per-family calendar alarm; 810 tests pass; R17 unchanged before 27 Jan 2027 | done | 100% | Sat done 13:20 | quiet 4075 min | ~/tbot-wt/p21-data4 |
| 51 | G2 MONEY second fix round done: the import fix (leaf module) d960fc80; guards green | done | 100% | Sat done 13:16 | quiet 4144 min | ~/tbot-wt/p21-money |
| 54 | G1 PAGE verified with notes and joined (59c1e93d) | done | 100% | Sat done 13:10 | quiet 4149 min |  |
| 73 | Tools: the board reads sessions from the exchange calendar (OPS-9: 26 Nov closed, 27 Nov 13:00); V20-sell reads the lane lines (F-L2) | done | 100% | Sat done 13:03 | — |  |
| 52 | G4 LEARN verified with notes and joined (7e1896bc) | done | 100% | Sat done 12:53 | quiet 4166 min | ~/tbot-wt/p21-learn |
| 50 | G1 PAGE fix round done: P1 (blocking) to P11, P14; head 351c4300 | done | 100% | Sat done 12:42 | quiet 4163 min | ~/tbot-wt/p21-page |
| 62 | G3 REVIEW verified with notes and joined (6f71426d) | done | 100% | Sat done 12:39 | — |  |
| 63 | Mac rebooted; bot restarted itself 12:36:21, boot clean, 0 open | done | 100% | Sat done 12:38 | — |  |
| 64 | Research R-A and R-B: 17 briefs (docs/audit/research/*-2026-11-21.md) | done | 100% | Sat done 00:31 | — |  |
| 65 | G5 DATA verified with notes and joined (fd3487ef) | done | 100% | Sat done 00:24 | — |  |
| 66 | All five groups built and reviewed (merge after fixes; G1 one blocking) | done | 100% | Sat done 00:14 | — |  |
| 88 | Final wave-1 head: full suite 20,572 tests, 4 failed (3 moved-module guard cases from my own join fix, fixed in 02ffbc17 + 6ef62f60 with the G3 rollback order; 1 environmental breaker clock); guards + CLAUDE.md files green at 6ef62f60 | done | 100% | done 10:19 | — |  |
| 57 | CLAUDE.md entries: drafted in parallel (row 70); fold in after G1 and G2 join | done | 100% | done 10:19 | — |  |
| 58 | Wave 1 LIVE 15:36:46 ET: base_tsla c621dc5e; blue-green PASSED; restart while flat (PID 63851, 0 Traceback, 0 ERROR, 192 fills, 0 open); sidecar started (PID 64573); browser 7 green 0 red; rollback ll/w1-rollback-1121 (aaddba90); GR-5 moved to wave 2 | done | 100% | done 10:19 | — |  |
| 137 | Shadow tab G1 (Lab): VERIFIED WITH NOTES (af4d551f + API hunk; 15 of 15 mutants; real data reconciles on 27 books); to the join | done | 100% | done 10:19 | — |  |
| 190 | Learning-state archive: b6e987a6 + fix round 2 ea32f13b both VERIFIED WITH NOTES (V-1 fixed: drive 0.1857 or held, never 0.55 on the tested cases); to the join | done | 100% | done 10:19 | — |  |
| 192 | Item 4 (paper): never-stop held reads: VERIFIED WITH NOTES (147fc276 + 2 app.py hunks; 68 of 77 mutants caught, survivors equivalent or no decision effect); to the join | done | 100% | done 10:19 | — |  |
| 194 | Item 6 (shadow): learn from trades: VERIFIED WITH NOTES (523f3d32; approval gate 35 of 35 probes; 1,667 passed); to the join | done | 100% | done 10:19 | — |  |
| 198 | Wave 4 LIVE: base_tsla c349e90f (code 69bb3cd6), restart 06:37:51 ET PID 17096, boot clean, pushed 06:40; rollback ll/w4-rollback-1123 = 289978cd | done | 100% | done 10:19 | — |  |
| 204 | Friday 20 Nov vs the Mon-Thu changes: docs/rules-daily/2026-11-20-compare.md (gap check: 69 rows, 17 open items added); no rule change meets the 100% bar | done | 100% | done 10:19 | — |  |
| 211 | This step table stopped moving after the 06:40 go-live: rows 207-211 added; backlog section A6 written with his words | done | 100% | done 10:19 | — |  |
| 212 | Full-day research of 23 Nov (his words 16:3x ET): data copy taken 16:39:53 ET; end-of-day review run to scratch | done | 100% | done 10:19 | — |  |
| 213 | Research A: paper long_term, every lot of the day, against the last 10 sessions | done | 100% | done 10:19 | — |  |
| 214 | Research B: shadow strategies and the gate-first record, full day | done | 100% | done 10:19 | — |  |
| 215 | Research C: data and system gaps (Webull, held and entry reads, sidecar, archive, board) | done | 100% | done 10:19 | — |  |
| 216 | Research D: earlier mistakes and the dead list; did today repeat any | done | 100% | done 10:19 | — |  |
| 217 | Synthesis: docs/research/day-review-2026-11-23.md, then the report in chat; backlog waits until he has read it | done | 100% | done 10:19 | — |  |
<!-- DONE-STATUS:END -->

## Build order after the close (master table)

Rows keep their numbers; the table is in order of execution, done rows at the bottom. The live box at the top has % and ETA.

| # | Phase | Item | Detail | Needs | Starts (ET) | Status |
|---|---|---|---|---|---|---|
| | | **Now and next tonight (in order)** | | | | |
| 38 | A | **Paper-loss watch while the halts are off** (my promise of 18 Nov 12:41:21, lost from the 19 and 20 Nov plans; found by the transcript check): at every hourly review and at 16:08, run `TBOT_V_DATE=<today> python3 ~/tbot-wt/check_v_rows.py v19_money`; if the day's loss passes $300 or `long_term` reaches 5 entries, one chat line to you; the same line goes into section 1 of every `docs/rules-daily/<date>.md`. Read-only | completeness check M1 | — | resumed 14:43 (today: +$569.21, 6 closed, 7 buys: 5-entry line passed) | running daily. 20 Nov close: +$768.94, 8 entries (the 5-entry line passed; 7 on 19 Nov); lowest marked equity -$102.55; no halt |
| | | **On your go: build order** (groups A: 8, 9; B: 10, 57; C: 29, 12; D: 7, 11, 30, 31, 44, 45, 50, 55; then research rows) | | | | |
| 59 | B/C/R | The 56 confirmed gaps of the gap hunt, plus UI-N25 (the page says "PAGE NOT CURRENT" after a slow refresh): one row each in `docs/research/gap-hunt-2026-11-20/summary-table.md`. Time-sensitive: RULES-8 (bar session hours hard-coded; Fri 27 Nov closes 13:00) and DATA-4 (the macro calendar ends at the 10 Dec CPI). Decisions for you: PAPER-2 (no resting stop at Webull), OPS-5 (auto-start after a reboot against FileVault), OPS-8 (firewall), OPS-4 (an off-disk copy), DATA-5 | gap hunt | your go (B), your word (C) | Monday | building tonight: G1-G5 (B parts; see section 11) (section 11) |
| 8 | B | F-UI1 fee label, F-UI2 hide the two old `strategy_space` proposal rows, F-UI3 board columns | section 4 | — | 16:05 on go | building tonight: G1 (section 11) |
| 9 | B | N24: the DEAD FEED and MACD/RSI page texts (brief first) | section 4 | — | 16:05 on go | building tonight: G1 (section 11) |
| 10 | B | Record-only lines: L-C6 (the reason for each manual Sell), L-C7 (the effective R6 spread line at boot and on `/api/switches`), S-C2 (why a what-if recorder wrote nothing), S-C3 (no 400-character cut in stage text), S-C7 (why each desk signal is silent), S-C8 (a MACD/RSI signal counted once), S-C4 (the review's what-if table by move and side), F-S8 (the Sell attempt's own time) | sections 4 and 6 | — | 16:05 on go | building tonight: G2 stretch (L-C6, L-C7) / G3 (S-C2, S-C3, S-C10) (section 11) |
| 57 | B | RD20-1 to RD20-5 from the 20 Nov rule review (record and report only): count paper lots by non-overlapping windows (8 called independent, 5 are); list lots with no cost breakdown (3 of 15); a per-lot excursion table; the quote age and stamp in the entry order's meta (touches the paper order meta: review and verifier); the Postgres mirror's failure windows in the daily record | `docs/rules-daily/2026-11-20.md` section 4a | — | 16:05 on go | building tonight: G3 (RD20-1..5; RD20-4 order meta in G2) (section 11) |
| 29 | B | N16 slice 2: `mark_expired`, the stale-request cleanup, the reconcile-skip rule R (a stale pending Sell row can sell a later re-buy of the same contract) | section 7 | — | 16:05 on go | building tonight: G2 (slice 2a; 2b only if its rule is written) (section 11) |
| 12 | B | F-L1b: bound the Sell lane's post-pass wait for the write lock (money path: review, verifier, suite) | section 4 | — | 16:05 on go | building tonight: G2 (section 11) |
| 7 | B | F-19b: item 19's test gaps (mutant M18, a weak test name) | section 4 | test only | 16:05 on go | building tonight: G5 (section 11) |
| 11 | B | F-SW1: StockTwits off, with the reason in code (CLAUDE.md section 8) | LF-2's silent result: off unless you say keep | — | 16:05 on go | building tonight: G5 (section 11) |
| 30 | B | Join verifier's and group verifiers' follow-ups: `/api/positions` says "unknown" when the pending-Sell read fails (G-spy N-4); a TSLA-only symbol list on the watcher's bar lane (G-spy N-1); the E7, E10, E12 limits of the Sell lane (G-exit) as a brief | join notes | — | 16:05 on go | building tonight: G1 (30a) / G5 (30b) (section 11) |
| 31 | B | N2b and the loop brief's follow-ups (the tail on its own thread; pre-tick reads and the held-watch tick that can still hang); N13 follow-ups (remove the 12 inert per-symbol dials; data-coverage W3; the web report's stale-flag rule) | section 7 | — | 16:05 on go | to do |
| 44 | B | Friday builds from 19 Nov section 10.3 that lost their row: N22's readers (gap audit rank 4); a record-only log of lost warm batches (rank 7); own-trade window counts (rank 10a); measure `reasoning_tokens` for the daily review's reply cap (rank 11); the page poll and route caches (rank 19); red notes in the cycle table (GA-B1); PD-2 (record of big fast moves: section 3 says no word is needed) | completeness check L4 | — | 16:05 on go | building tonight: G5 (rank 7); rest second wave (section 11) |
| 45 | B | Gaps with no row: GA-B13 (the order host timed out 10 times at night), GA-B14/B25 (the suite runs with the halts on and one request in flight: a canary test per area), GA-AC1 (`docs/BUILD-STATUS.md` stale since 19 Nov), GA-C4 (docs say stop 0.25 and 2 fires; live is 0.20 and 10), GA-C22 (report break-even and the manual-sale net each night), GA-C17 (exit spread 1.8 times the entry spread: report), GA-D10 (the tuner's targets use winners' medians), GA-D22 (what-if P&L carries no fees: 369 of 369 rows), GA-D17 / UI-17 (an all-unclear daily-review panel reads as NOT_TOO_STRICT: unknown read as no), GA-C13 (gain shown on the mark, not the bid), the council writes no board (ran 00:01; the paid file is 0 bytes), the candidate-test chain has no start (R9), PG-P11 (an undated-gap path in `cadence._gap_view`), the N16 slice-1 limits E6, E8, E11 (accept or fix), the review notes S4, S10, S12, L4, L7, L8, the config.py comment that still names SPY and QQQ (join verifier), R-B12/R-B13 (two after-close reports with no independent check) | gap register "open, not in plan"; completeness check M6 | — | 16:05 on go | to do |
| 50 | B | PD-5: mask the sealed TSLA tape year (after 2025-09-16) in every study's loader, by code (lesson of 19 Nov) | gap register PARTLY, section 3 | — | 16:05 on go | to do |
| 55 | B | Test-environment flake found by tonight's suite: `tests/test_rehearse_open_script.py::test_the_default_fixtures_and_out_folders` fails when HOME sits under `/tmp` (macOS resolves it to `/private/tmp`, so `ns.out` and `ns.fixtures / "out"` differ); it passes alone with a resolved HOME (76 passed). Make the test compare resolved paths | suite on 316fca0a, shard 2 | — | 16:05 on go | building tonight: G5 (section 11) |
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

## 11. Night build of 20-21 Nov (phase B; your go 22:06:19 ET, "start implementation")

Updated on each change (last 14:07 ET). File map with every item, its files and tests: `~/tbot-wt/p21-map.md`; join notes:

**SAFE STOP, Sat 21 Nov 00:37 ET** (his words: "safe stop"). Every agent, the plan box and the board loops are stopped. The live bot runs on (PID 62059, the 20 Nov build, flat, market closed). Nothing merged into `base_tsla`. Resume file: `~/tbot-wt/RESUME-2026-11-21.md`. **Resumed Sat 21 Nov 11:26 ET** on his word "continue".

**Parallel from 13:03 ET (his words "work in parallel and try completing all items"):** CLAUDE.md drafting (`~/tbot-wt/p21-claude`), DATA-4 FOMC rows (`~/tbot-wt/p21-data4`) and the wave-2 planner run beside the G1 verifier and G2's fix round. Done by the integrator: OPS-9 (the board reads sessions from the exchange calendar) and F-L2 (V20-sell reads the lane lines).

**Join head checks (13:40 ET, export `~/tbot-wt/joinrun-1332`, pytest proven to import the export):** every import and boundary guard 362 passed, 2 skipped, 0 failed; the patch tests 180 passed; `ruff check` clean; the dead-symbol check exit 0. Full suite in 4 shards started 13:40 ET.

**Full suite on the join head (14:07 ET):** 20,496 passed, 2 failed. (1) `test_the_default_breaker_clock_counts_the_time_the_machine_slept`: environmental after the reboot (fails the same at base; the two macOS clocks differ by 5.5 s). (2) `test_no_sql_select_against_the_table_exists_outside_its_own_module`: G3's per-lot excursion table (RD20-3) reads the record-only `position_price_snapshot`. Fixed by the integrator (`166e49a2`): ONE named offline research reader is allowed, pinned to its isolation guard (a weakened guard or a planted SELECT elsewhere each fail). DATA-4 review: MERGE AFTER FIXES (fix round running); it found that R17 refuses every new position from 28 Jan 2027 16:06 ET because the Tesla earnings schedule ends there (fail-closed; new earnings dates needed before then).

**Wave 2 started 13:22 ET** (map `~/tbot-wt/p21-w2-map.md`; worktrees `~/tbot-wt/p21-w2-*` from the join head `59c1e93d`):

| Group | Items | Start | State |
|---|---|---|---|
| W2-PAGE | ui7 fixture first; UIS-3 (source and age, NOT repriced off the watch on the Drawdown panel), UIS-8, UIS-10, UI-N6, UI-N16, RULES-13, S12, UI-N19, UI-N21, UI-N24, LEARN-10 display, stuck exits shown, D5 | now (H3 after G2) | building |
| W2-SCHEMA | migration v23 for the wave first; DATA-2, DATA-8, D7, rank-7 rename | now | built 14:05; review MERGE AFTER FIXES; fix round done 15:15 (head `3b3a97bc`): S1 the first boot's effect on the shared Postgres stated and pinned by a test, S2 table-count pin, S3 a filter on the `httpx` logger strips the query string (the request line stays), S5 an unknown last price is NULL and a NaN greek is not 'published', S6, R2 the `big_move_coverage` table (local only); verifier VERIFIED WITH NOTES (23 of 23 mutants killed; a copy of the live ledger migrates to v23 in 0.57 s with the old columns' checksums unchanged); second fix round: the shared Postgres gets nothing of v23 until your yes (RULES-10), one edit releases it; the httpx line loses user-info and fragments too |
| W2-RECORDS | G3's test gaps; after the migration: S-C8, F-19a, S-C7, DATA-3, PD-2 | now, staged | built 14:22 (`31f2bb0d`, hunk H9); review MERGE AFTER FIXES, 0 blocking (S-C7 moves no strategy fingerprint: 21,504 calls of the desk's proposer, 0 differences); fix round from 15:03: the three H4 no-row wiring tests, R1 text, R2 one coverage row a session (table added by W2-SCHEMA), R3 catch-up of every missed close (last 5), R4 window from the bar's close, R7 attempt cap, R8 lazy signature read, R9, R10, R12 |
| W2-LEARN | GR-5 reader guard, LEARN-2 text only, G4 and G5 verifier gaps | now | building |
| W2-MONEY | part 1: the take-profit AND stop decimal compare (a bid at exactly +15% or -20% could miss; the code is made to do what the rule says, no setting changes), PAPER-1 broker half; part 2 (R16 trades_today, GA-B1, UIS-9, N2b tracer, PAPER-5, PAPER-3 last) after G2 joins | staged | part 1 done 13:50 (exact +15% / -20% edges for `long_term`, 8 tests red first; a recovered cancelled order no longer logs a false ERROR); part 2 building, now with the same edge fix for the shared ladder |

Planner's design findings kept: PAPER-3 must not move `order_events.occurred_at` (LEARN-3 matches on it within 2 s); S12 keeps `SHADOW_SYMBOLS = ()`.
Not built in wave 2: the tail on its own thread, the pre-tick hangs (design brief first), the F1 server cache, dropping rows in DATA-2.

**WAVE 1 IS LIVE, Sat 21 Nov 15:36:46 ET.** `base_tsla` = `c621dc5e` (join `6ef62f60` + one docs commit). Full suite on `e941d3cd`: 20,572 tests, 4 failed (3 moved-module guard cases from my own join fix, fixed in `02ffbc17` with the G3 rollback order, `6ef62f60`; 1 environmental). Guards and CLAUDE.md files green at `6ef62f60`. opening_drive n stays 31 on a ledger copy (no unlock). Blue-green PASSED; restart while flat; PID 63851, 0 Traceback, 0 ERROR, 192 fills, 0 open; sidecar started (PID 64573; it had not run since the 12:33 reboot); browser 7 green, 0 red. Rollback: `ll/w1-rollback-1121` (`aaddba90`). GR-5 moves to the wave-2 go-live. Full record: `docs/BUILD-STATUS.md`.

**SECOND SAFE STOP, Sat 21 Nov 12:32 ET** (his words "save stop"). Resumed 11:25, stopped 12:32. The live bot runs on (PID 87084, booted 06:43 ET, the 20 Nov build, flat). Nothing merged into `base_tsla`. State and next steps: `~/tbot-wt/RESUME-2026-11-21.md` (section "Second safe stop").

**Resumed Sat 21 Nov 12:39 ET** on his word "continue", after a reboot of the Mac (up since about 12:33). The bot restarted itself at 12:36:21 (PID 1095): boot clean, 0 Traceback, 0 ERROR, 192 fills replayed, 0 open. On mains power.
`~/tbot-wt/JOIN-NOTES-2026-11-21.md`. Each group: build (tests first) -> adversarial review -> fix round -> independent
verifier -> join one at a time -> full suite -> merge -> one restart while flat. Phase C rows are not built (your word each).

| Group | Worktree | Core items (in build order) | Build | Review | Fix round | Verifier |
|---|---|---|---|---|---|---|
| G1 PAGE | `~/tbot-wt/p21-page` | UI-N1, UIS-1, UI-N2..N5, UI-N20, UI-N14, UIS-2, UIS-4, UIS-12, UIS-5, UI-N7, UI-N8, UI-N9, UI-N12 + F-UI2, UI-N13 + N22 + N23, N24 + UI-N11, UIS-13 (page half). Stretch: UIS-7, UIS-9 text, F-S8, row 30a, GA-B1, UIS-6 labels, UIS-14, UI-N25, F-UI1, UI-N17, UI-N18, LEARN-1 reader, RD20-1 label, PAPER-4. App hunks H1, H2 as text | done 00:12 (head `6e345021`; 19 core + 13 of 14 stretch; GA-B1 not done: needs `engine.py`; 5,048 page tests pass) | MERGE AFTER FIXES, 1 BLOCKING: P1 a healthy lot priced off a fresh held read would show 'A HELD LOT CANNOT BE SOLD NOW' (a pattern built on typed strings); P2 the mirror cell hid a missing table; P3-P6 texts; escaping, read-only and the render clean | done 12:45: head `57d4fccd`; P1 (blocking) to P11, P14 fixed, each test red first; 13 of 13 mutants killed; group A 512 passed (4 reds by design until H1/H2) | VERIFIED WITH NOTES 13:10: about 7,000 page, API and guard tests, 0 failed; 27 of 29 mutants killed; 52 of 52 browser checks; merged into `ll/p21-join` (`59c1e93d`) |
| G2 MONEY | `~/tbot-wt/p21-money` | RULES-8 (27 Nov half day) first, RULES-2, F-L1b, N16 slice 2a, RD20-4, N16 slice 2b only if its rule is written down. Stretch: L-C6, L-C7 | done 23:30 (9 commits; 6 core + L-C6, L-C7; RULES-8 makes 27 Nov and 24 Dec end at 13:00; slice 2b built from the 19 Nov brief's written rule) | MERGE AFTER FIXES, 0 blocking (M1 a failed discovery could let the next pass skip its reconcile; M4 the R6 boot line read the raw setting; M2 the 10 s reconcile skip: is a Sell on a flat contract close-only?; the extra 2a rule ACCEPTED) | done (head `dc90db32`): N16 slice 2b REVERTED (a faster Sell is not worth a sell on a contract the venue may no longer hold); M4, M5, M6, M8 | re-verified VERIFIED WITH NOTES 13:32: the 3 guards green; no import of `tbot.paper_trading` from the cost gate at any depth; behaviour byte-identical over 28 settings; order-path counts unchanged; merged LAST into `ll/p21-join` (`a447b4fc`); hunks H1, H2, H4, H5, H5-tests, ui7-fixture applied (`a7700b58`, `6c47e222`) |
| G3 REVIEW | `~/tbot-wt/p21-review` | RULES-7, S-C10, UI-N10, GA-D22, S-C3, RD20-1, S-C2, RD20-5, RD20-2, RD20-3, RD20-4 reader. Stretch: S-C4, LEARN-5, GA-C17, GA-C22. App hunks H4, H5 as text | done 23:32 (20 commits; all 11 core + 4 stretch; real-data run on 20 Nov matches the analyst) | MERGE AFTER FIXES, 0 blocking (V1 the grading break is not marked; V3, V6 weak tests; V2 merge RD20-1 with G1's label) | done 00:30: head `7c36e346`; V1, V3-V7, V9, V10 fixed (the grading break is marked; rollback `EXIT_EARLY_GRACE_S` 900) | VERIFIED WITH NOTES 12:39: 2,545 tests pass with its hunks; 62 of 69 mutants killed (7 small test gaps noted); the real 20 Nov run matches; merged into `ll/p21-join` (`6f71426d`) |
| G4 LEARN | `~/tbot-wt/p21-learn` | LEARN-9, LEARN-7, PAPER-6 + GA-C4 comments, RULES-3, LEARN-3, LEARN-1, DATA-1, S-C11 (half), GA-D17; LEARN-4 in part. NOT built: the SPY/QQQ dial removal (CLAUDE.md: rows must be cleared by name first) | done 23:13 (14 commits) | MERGE AFTER FIXES, 0 blocking (L1 council's market line: give it the last completed session; L2 the count is 18 -> 17 windows, not 12, mark the break; L3 S-C11 log text false and repeated) | done (head `0a1e6cf1`): L1 council reads the last completed session; L2 numbers and break marker; L3-L5, L8-L10 | VERIFIED WITH NOTES 12:53: 0 failed over about 9,400 tests; 220 defaults and every pin and ceiling unchanged; 42 of 49 mutants caught; merged into `ll/p21-join` (`7e1896bc`) |
| G5 DATA | `~/tbot-wt/p21-data` | OPS-1 = RULES-9 (mirror), DATA-6, F-SW1 (StockTwits off), row 30b, RULES-1, DATA-9, LINT-1, row 55, row 7, PG-P11, GA-B14/B25; stretch rank 7 | done 23:00 (13 commits; root ruff clean) | MERGE AFTER FIXES, 0 blocking (D1 server errors redialled the mirror; D4 a missing table read 0 behind; D2, D3, D10 tests) | done 23:45: head `bebc357b`; D1-D4, D8, D10, D11 fixed; D9 measured (no news cluster ever reached a decision: floor kept) | VERIFIED WITH NOTES 00:21: 1,940 tests pass, every reinstated defect caught; merged into the join branch `ll/p21-join` (`fd3487ef`) |

**Found by G3, not built (money path, needs the strongest review; 23:32 ET):** `long_term_exits.decide` compares `(bid - entry) / entry >= take_profit_fraction` in floating point, so a bid exactly at +15% can miss the target (entry 8.00, bid 9.20 gives 0.1499999999999999; on the 0.05 tick grid 42 of 95 exact-at-target cases miss). A fix makes the paper target fire at exactly +15% as its rule says; it changes when paper sells, so it goes to the second money group with full gates, and is listed for you first.

**Standing words, 23:56:30 ET:** "complete evetything dont ask for muy permission once agents are free continue with remianing work".
So the rest runs without stopping to ask: the night build to its merge, then the second wave (below), the integrator's text
rows, and the research rows. Phase C rows (each paper setting) stay listed for his word (CLAUDE.md section 5).

| Next work | What | State |
|---|---|---|
| Research R-A (read-only) | DATA-4, DATA-7, OPS-3, row 47, row 53 (GR-5), UIS-9 | done 00:23: briefs in `docs/audit/research/*-2026-11-21.md`. B for wave 2: the eight 2027 FOMC rows (read from federalreserve.gov 23:58 ET; two calendar tests must change with them); the router ceiling 300 s (UIS-9: text and a counter only, not the exit book); one `long_term` parameter-version mark dated 19 Nov 06:18:23 ET at the next restart (GR-5); the CLAUDE.md '126 s gap between two cycles' sentence is wrong (no cycle was late: two log lines while the breaker was open); the board's stale O2 result. For his word: BLS 2027 CPI and jobs dates (bls.gov refuses automated access: he reads them in a browser, or approves archive copies; needed before 10 Dec); OPS-3 memory gate (changes P23); DATA-7 tag (DR-6a); the `macd_rsi@base` seed against daily tuning (J22) |
| Research R-B (read-only) | row 14, UI-N19, UI-N21, UI-N24, LEARN-2, LEARN-6, LEARN-10, LEARN-11, UIS-11 | done 00:24: 11 briefs in `docs/audit/research/*-2026-11-21.md`. Nothing to build: F-R1 (silent signals are not a defect), F-R3, F-R4, F-R5 (null at this sample), LEARN-11, UIS-11 (0.2% of watch marks over 15 s). B for wave 2: S-C7 'why silent' count; F-19a attribution side table (record only, after S-C2); UI-N19 trail, UI-N21 words and 'insufficient: 9 of 30', UI-N24 labels (page); LEARN-10 pass the gate's trial count (stricter, display); LEARN-2 docstring and text only; tools: F-R2 browser check reads `book_age_at_least_s`, F-L2 V20-sell reads the lane lines. For his word: LEARN-2 and LEARN-6 (they change counted outcomes; **cliff: the drive's earned confidence is 0.17-0.19 at 31-33 outcomes but 0.55 at 29 or fewer, which would let `opening_drive` trade paper by itself**); F-R6 (models proposing rules: weekly, after the nightly loop runs); F-R7 (a Tesla-SpaceX `corporate_action` window in R17) |
| Wave 2, after the first join (from the merged head, so the files' owners do not clash) | W2-MONEY: PAPER-1, PAPER-3, PAPER-5, N2b, the `long_term` take-profit float compare, the two R16 observations; W2-SCHEMA: DATA-2, DATA-3, DATA-8, S-C8, PD-2 (one migration); W2-PAGE: UIS-3, UIS-8, UIS-10, UI-N6, UI-N16, RULES-13, S12, poll caches, H3, D5, G1's unbuilt stretch; W2-TEXT (integrator): RULES-4, 5, 6, 11, 12, GA-AC1; tools: OPS-6, OPS-9; plus the B items the research briefs return | waiting |

**What the merge will change for you (stated before it happens):** the sidecar needs a restart (G4 changes `src/tbot/llm/`);
the `long_term` tuner's evidence changes definition (only filled entry orders count: 18 -> 17 independent windows, 59 -> 29 rows; a break in that series from Mon 23 Nov 16:00 ET);
StockTwits is off; one news site is polled at most every 100 minutes (kept only if no decision ever used it as corroboration).

**Second wave (not tonight), from the map:** schema items DATA-2, DATA-3, DATA-8, S-C8, PD-2; a second money group PAPER-1,
PAPER-3, PAPER-5, N2b; a second page group UIS-3, UIS-8, UIS-10, UI-N6, UI-N16, RULES-13, S12, poll caches; N22 readers;
CLAUDE.md text rows RULES-4, 5, 6, 11, 12 (integrator); tools outside `src/`. **Labelled B but not built:** DATA-4 (read
the Fed and BLS pages first; due before 10 Dec), row 50 (PD-5), row 31's stale-flag rule, GA-C13, GA-D10, E6/E8/E11, rows 13
and 32 (your action first).

## 12. Your decisions, line by line (from your words of Sat 21 Nov 18:28:57 ET)

Say "yes", "no" or "wait" per line number. Nothing marked CONFIRM is acted on before your answer.

**A. Confirm my reading (nothing acted on yet)**

| # | Item | What it means | My reading / advice |
|---|---|---|---|
| 1 | Shared Postgres (row 98) | Wave 2 adds 4 empty tables, 1 index, 9 empty columns to the shared database | **ANSWERED YES 19:00:26 ET**: released at the wave-2 join |
| 2 | Capital base $2,000 (UI-N15) | R7 (the day's spread budget) and the readiness text | **DECIDED 19:13:40 ET** ("keep it whatever you think is best"): R7 unchanged ($50 a day for the shadow strategies; long_term on paper has no R7 since 18 Nov); the readiness text shows the $2,000 float (wave 3, text only) |
| 3 | PAPER-2 default stop at Webull | A stop order rests at Webull, so a lot is sold even if the laptop is off | Yes in principle. Research running; I bring 2-3 designs: the level (-20% like the bot, or a wider "disaster" stop), stop-market or stop-limit, day or good-till-cancelled, and how the bot cancels it before its own sale |
| 3a | Stop: research result | Webull documents a stop (with a price limit) that sells a held option; the paper account accepted one 3 of 3 times on 21 Sep; nobody has seen one TRIGGER yet. The bot already holds this code, switched off: armed once on 21 Sep it blocked the bot's own exits for 244, 198 and 129 cycles, and that defect is not fixed. A stop cannot do the 15:40 sale (no sell-at-close order for options) | Report: `docs/audit/research/paper2-resting-stop-2026-11-21.md` |
| 3b | Stop: test it first | — | **SKIPPED 19:16:28 ET**: no separate test; the first real use would be the test |
| 3c | Stop: level | — | **SET ASIDE 19:21:08 ET** ("Ignore this"): the stop at Webull is ON HOLD with 3d-3h until you pick a level |
| 3d | Stop: order type | a stop with a deep price limit (follows the rule "limit orders only"), or a stop that sells at any price (needs your explicit override) | Advice: with a limit |
| 3e | Stop: how long it rests | for the day now; good-till-cancelled later only if the paper account accepts it and you want overnight cover | Advice: for the day |
| 3f | Stop: the 15:40 sale | a stop cannot run it. Also look at keeping the Mac awake, an alert when the bot stops, or an always-on host? | Advice: accept, and look at the alert |
| 3g | Stop: scope | `long_term` lots only, or every strategy's real lot | Advice: `long_term` only |
| 3h | Stop: real money | pinned off on a real-money profile until tested there | Advice: yes |
| 4 | Daily review D1 | Cadence | **DECIDED 19:23:24 ET: DAILY**, shadow only; reads the last 10 trading days of trades and every change in that window first; never repeats a change that did not work (a different step, or no change with the reason) |
| 5 | Daily review D2 | When it runs | **DECIDED 19:32:37 ET: ONE run after the close** (about 17:15 ET; Friday adds the week); the bot writes the day's last snapshots at the close so the run sees the whole day; a day not yet final is finished the next morning |
| 6 | Daily review D3 | Where reports go | **DECIDED about 19:34 ET ("go with a")**: the run writes to the data folder; I copy reports and the change log into `docs/rules-daily/` (git, pushed) |
| 7 | Daily review D4 | Who makes the change | **DECIDED about 19:35 ET ("line 7: a")**: one writer: the review proposes and logs first; one separate applier applies shadow settings only |
| 8 | Daily review D5 | A change that failed before | **DECIDED 19:23:24 ET: never repeated by the automatic path** (his words: "you shouldn't be writing the same thing ... go with a different one") |
| 9 | Daily review D6 | An unproven change | **REPLACED 19:40:04 ET by your rule** ("every day check if traded or not if not change rules"): no shadow trade today -> loosen the most-blocking rule one step (never a failed step from the last 10 days); still none -> loosen a different rule; once it trades, judge 10 days. Paper: listed for you |
| 10 | Daily review D7 | How it starts | **DECIDED 19:42 ET**: no startup job; you say "run the checks" at the end of the day and I run it; rules in `docs/rules-daily/README.md`, pushed |
| 11 | Daily review D8 | 3 losing days | **DECIDED 19:44:20 ET**: never switched off; the review changes its parameters (not a failed step) and it keeps running; also a report line |
| 12 | Shadow tuning line | Tighten MACD/RSI's RSI low 45 -> 44.3 (shadow only; it rests on 1 trade, effect nil) | **ANSWERED YES 19:00:26 ET**: set at the wave-2 restart |

**B. Approved by your words; I build them in wave 3 (after wave 2), through the full pipeline**

| # | Item | What it means |
|---|---|---|
| 13 | Row 16 | `long_term` prices its buy off a fresh quote of the chosen contract, and re-sends once after a cancel (24 of 34 warm-band buys were cancelled on 19-20 Nov) |
| 14 | Row 17 | Check the risk rules first, then pick the contract: RECORDED ONLY first (the live picker does not change) |
| 15 | Row 18 | No call while a put is held, no put while a call is held (`long_term`) |
| 16 | Row 19 | The held contract's price is still read during a timeout pause, so the stop and target can act |
| 17 | LEARN-6 / LEARN-2 | A code floor so `opening_drive` can never return to trading by accident (it has 31 graded trades; at 29 or fewer its confidence would jump back to 0.55) |
| 18 | Shadow test arms and `macd_rsi@base` | Record-only versions of `long_term` (25% stop, 21 days, floor ride) and a MACD/RSI baseline for the nightly loop (needs the loop installed: line 28) |
| 19 | Follow-ups (no approval needed) | DATA-4 tests, the Postgres redial pause, a proper key for two lots in one cycle, order timing record (M-9 9b), text escaping on 3 panels, the negative-age text, the three cycle tests' own folder |
| 20 | Row 24 | MACD/RSI keeps 5 days to expiry: no change |
| 21 | OPS-3 | The 1 GB memory rule stays (free swap 1.6 GB at 18:29 ET) |

**C. Research running (report first, then a line here for you)**

| # | Item |
|---|---|
| 22 | Tesla earnings dates after 28 Jan 2027 (from 28 Jan 16:06 ET R17 refuses every new position until the calendar is extended) |
| 23 | F-R7: a possible Tesla-SpaceX merger date as a sit-out day |
| 24 | DATA-7: monthly option expiry days (next 18 Dec, quad witching) |
| 25 | F-N4: a third design for a time limit on the chain read |
| 26 | F-R6: rules written by a model, and daily tuning |

**D. Held by you (nothing done until you say)**

| # | Item |
|---|---|
| 27 | Row 20: `long_term` $500 per contract and $1,000 capital |
| 28 | Row 46: the spread check tied to the take-profit |
| 29 | Row 49: the Sell off an old price when the fresh read fails |
| 30 | Q12: a give-back exit for `long_term` |
| 31 | Q4: VIX or TSLA's own volatility |
| 32 | Row 52: six plan items that read differently from your words |

**E. Your actions (I give exact commands where needed)**

| # | Item |
|---|---|
| 33 | Plug in the laptop (on battery at 17:46 ET) |
| 34 | Read the 2027 CPI and jobs-report dates on bls.gov before 4 Dec (the calendar alarm starts then) |
| 35 | Install the nightly learning loop (two commands) |
| 36 | A startup job for the model sidecar, the board and the data monitor (so they return after a reboot) |
| 37 | A scheduled backup copy of the ledger (one startup job) |
| 38 | Alerts outside the dashboard: a webhook address |
| 39 | The `.env` line `TBOT_STANDBY_PYTH=0` (turns off a dead price source that fails every 6 minutes) |
| 40 | Uninstall ngrok and cloudflared, and revoke their token |
| 41 | Turn off the Antigravity VS Code extension |
| 42 | Known risks for your decision: after a reboot the bot waits for your login (OPS-5); the firewall is off (OPS-8); some news sources' terms are not checked (DATA-5) |

## 13. Everything you told me in this chat, Fri 20 Nov 21:00 to Sat 21 Nov 18:35 ET, and what was done

Your words are copied from the session transcript (times ET). "Discord" in your 18:35 message is read as this chat.

| When (ET) | Your words | What was done / status |
|---|---|---|
| Fri 21:05:51 | "check check" | answered |
| Fri 21:09:34 | "are you 100% cionfident and found all gaps?" | answered: no one can be 100%; the gap hunt ran |
| Fri 21:10:40 | "just do it, dont have to wait do reaseach and find all gaps" | done: gap hunt, 63 gaps, refuters (`docs/research/gap-hunt-2026-11-20/`) |
| Fri 21:24:55 | "you building anything or just iteranting over the plan?" | answered |
| Fri 21:25:57 | "and just to confirm did you add all items to plan in the box in the order. if completed move them down have them in order or exzecution in the table" | done: the box at the top |
| Fri 21:26:58 | "sort them in the order of completation" | done |
| Fri 21:27:47 | "and eta to complete, % completed and update status every 1min" | done: the heartbeat writes the box every minute |
| Fri 21:28:19 | "when updating the status in the file refresh the page so that i see updated lost in the file" | done, then replaced by your 23:08 words |
| Fri 21:29:04 | "eta to complete the plan. and get ready" | answered |
| Fri 22:05:59 | "all done?" | answered |
| Fri 22:06:19 | "start implementation" | done: phase B built (section 11) |
| Fri 22:08:18 | "can you do it in parallel just like last time" | done: parallel worktrees |
| Fri 22:22:12 | "running in paralle;" | done |
| Fri 23:08:14 | "dont refresh the page i will do it manually" | done: no VS Code refresh |
| Fri 23:29:56 | "ar eyou updating everything in the build file?" | yes |
| Fri 23:30:32 | "what all you will be wokring on today and tomw?" | answered |
| Fri 23:56:30 | "complete evetything dont ask for muy permission once agents are free continue with remianing work" | done: wave 1 and wave 2 run under these words |
| Sat 00:36:04 | "safe stop" | done (`~/tbot-wt/RESUME-2026-11-21.md`) |
| Sat 11:24:47 | "continue" | done |
| Sat 12:04:07 | "continye" | done |
| Sat 12:26:35 | "status" | answered |
| Sat 12:31:28 | "save stop" | done (second safe stop) |
| Sat 12:40:36 | "ar eyou updating the build file every 1moin?" | yes |
| Sat 13:01:52 | "work in parallel and try completing all items" | done: wave 2 in five parallel groups |
| Sat 15:54:15 | "can you sort it in the table running on the top, next in line and done" | done: the box has RUNNING / NEXT IN LINE / waits for you / DONE |
| Sat 17:48:17 | "eta to complete" | answered: wave 2 live about 21:09 ET, then the push |
| Sat 17:49:34 | "once all are done let me know push everything is remote repo and let me know" | waiting: box row 101, after the wave-2 go-live |
| Sat 17:49:34 | "dont start with other items" | done; lifted by your 18:28:57 words ("You can start on the remaining stuff") |
| Sat 17:56:51 | "can you give me what all are done and waiting to done and currently yety  done" | answered |
| Sat 17:58:47 | "what are build completed overview on the feature , overview how does irt effect app in detail" | answered |
| Sat 18:03:01 | "explian in this i didnt understand i will ask next quwestions" | answered |
| Sat 18:15:10 | "explain me on thuis" | answered |
| Sat 18:21:13 | "I see there are some that needs my approval ..." (whole message in the transcript) | answered: the approval list |
| Sat 18:28:57 | "Just hold on to 20th. ..." (whole message in `docs/BUILD-STATUS.md`) | done: section 12 and box rows 102-111 |
| Sat 18:35:47 | "... So what all I told in Discord, can you add everything into this? And if the agents are free, just start running. And remaining what all left, can you show me here?" | done: this section; agents running (box); the remaining list is in the chat reply |

**Added 21 Nov after the calendar research** (`docs/audit/research/calendar-refresh-2026-11-21.md`):

| # | Item | What it means | My advice |
|---|---|---|---|
| 43 | Same-day allowance around Tesla reports | — | **DECIDED 19:47:11 ET** ("it shouldnt stop trading it have to trade whateevr it is"): renewed on paper for EVERY report from now on; still sold the same day before the report, and no new buy on report day from 14:00 until the report; prod stays fully blocked. Wave 3 build |
| 44 | Your action: read Tesla's deliveries release (about 2-4 Jan 2027) for the earnings date | ir.tesla.com and sec.gov refuse automated reads | I give you the one line to add |
| 45 | Tesla-SpaceX merger (not announced) | — | **DECIDED about 19:50 ET** ("I'll let you know if there's a merger ... We can make changes later"): the guard test only; changes when he says |
| 46 | No word needed, wave 3: an unconfirmed Q1 2027 earnings row and deliveries pair, so R17 does not refuse everything from 28 Jan 2027; a record-only label for monthly expiry days (next 18 Dec, quad witching) | — | Building |

**Added 21 Nov after the model-rules research** (`docs/audit/research/f-r6-llm-rules-2026-11-21.md`):

| # | Item | What it means | My advice |
|---|---|---|---|
| 47 | May a model propose rule files (Q26-a)? | The nightly loop has never run (not installed, line 35); it can judge at most 14 rules to 31 Dec 2027; more candidates make judgements scarcer | Not now. Later: after the loop is installed and has 20 judged sessions |
| 48 | If yes later: how (Q26-b, c) | Weekly, 2 rule sheets of menu choices only (code writes the file), at most 6 open, cost cap $0.02 a day; a random-pick control beside each, so we can see whether the model beats chance | Yes to this form, later |
| 49b | A model in daily tuning (Q26-d, e) | Code picks every daily step; a model may only add a labelled note or object; replace the planned "council picks loosen/tighten" with the code rule "the setting must be the one that binds" | Yes |
| 50 | Daily steps and false alarms (Q26-g, ties to line 4) | A change with no real effect looks "significant" by luck 5% of the time after 1 daily look, 14% after 5, 19% after 10, 25% after 20 | Keep in mind for line 4: the safety rules of (a) exist for this |
| 51 | No word needed: correct the stale sentence "no credential" in `model_proposed_books.py` (the sidecar runs); leave the two unwired model modules unwired | — | Wave 3 text fix |

**Added 21 Nov after the read-wall research** (`docs/audit/research/f-n4-third-design-2026-11-21.md`):

| # | Item | What it means | My advice |
|---|---|---|---|
| 52 | Record the timing first (F-N4 Q9) | One night of record-only timing (worker seconds, slowest request), to learn whether the 18 Nov 104 s hang was the whole process pausing (then no wall helps) | Yes, first (no trading change) |
| 53 | Build the background read (BG-READ) | The cycle waits at most W seconds for the chain read, then goes on without a new chain; a late book is dropped, never served old; the request and pause logic of R4 is unchanged (36 requests to a hung host in 30 min, as today; the cut N4 sent 90). Needs a lock on the request counter and a dated note to the R4 entry | Yes, after line 52's data |
| 54 | The wait limit W | 25 s cuts 1 read since 17 Nov; 20 s cuts 2; 16 s cuts 5 | 25 s |
| 55 | The same limit on the held-contract read, the watch tick and the bars step | They can hang the same way; without it a DNS stall only moves to them | Second step, after line 53 |
| 56 | Rollback | A code constant (code change and restart), or a settings row `chain_read_wall_s` (0 = off, no deploy) | Settings row |

**Added 21 Nov after the wave-3 plan** (`~/tbot-wt/p21-w3-map.md`; my defaults are used in the build and you can change any before the go-live):

| # | Item | What it means | My advice / default |
|---|---|---|---|
| 57 | The 28 Jan refusal (map Q13) | — | **DECIDED about 19:45 ET ("i go with a")**: in early January (2-4 Jan) a person reads Tesla's deliveries release; I confirm the Q4 date in place; R17 is NOT loosened |
| 58 | Row 16: if the fresh quote read fails | Buy off the book quote as today, or refuse the buy | Buy off the book quote, as today |
| 59 | Row 16: switch | One setting with four modes (off, shadow, read, read + re-send), or fixed constants | One setting, so a rollback needs no deploy |
| 60 | Row 19: "timeouts only" | Connection errors do not count as timeouts (the read still pauses on them) | Yes |
| 61 | `opening_drive` lock (LEARN-6) | (a) a path once judged at 30 or more trades and refused never returns to its 0.55 starting confidence, or (b) any strategy under 30 trades has confidence 0 (this also stops any NEW strategy from learning by trading) | (a) |
| 62 | Second version mark at the wave-3 go-live | Rows 16 and 18 change what a `long_term` trade is: mark the break so learners do not mix before and after | Yes |
| 63 | Not built (planner's advice) | M-9 9b (extra order event rows would make eight readers count fills twice) | Agree: not built |
| 64 | `long_term@dte21` | The rule format has no target-days field, so the arm uses a window of 14 to 21 days | Yes |
| 65 | `floor_ride` | Needs a new version of the rule format; first item to cut if time is short | Build last |
