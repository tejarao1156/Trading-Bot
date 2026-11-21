# Verification board: what was built 15-17 Nov 2026, and tonight

Opened 17 Nov 2026, 23:06 ET, on your words: "can you create a verification batch ... for last 3
days ... create a list in a table and what time it has to verify. It has to automatically invoke
and verify."

**How it works.** Each row is checked automatically at the times in the "Verify at" column by the
validation-board script (`~/tbot-wt/validate_features.py`, the same one as yesterday), which will
rewrite this table with each result. Live checks are read-only and run in market hours. Test
groups (running a feature's tests) run only outside 09:20-16:05 ET, and never during a full test
run or the night check of R4, so they cannot slow the bot. Until the script is wired to this file
(tonight, after the tools builder's fix round), I fill the rows by hand.

🟢 verified and working · 🔴 verified, not working · 🟠 not verified yet

| # | Built | Feature | Where it runs | How it is verified | Verify at (ET) | Status | Last result |
|---|---|---|---|---|---|---|---|
| V1 | 15 Nov | Run Council Now button (global): a click asks the tuner, auto-promotion and the council to run | Bot + sidecar | Live: the route answers, a click row is consumed by all three gates. Tests: T1 group | 06:15, then 16:30 daily | 🟢 | 15:34: all 3 checks pass; W11 page carries the button template: Run Council Now template present (3 call sites: global + per-strategy sections) |
| V2 | 15 Nov | Council prompt with real trade history, TSLA's day, proposal trend; leak check | Sidecar | Live: last council board entry has the full context. Tests: T2 group | 06:15, then 16:30 daily | 🟠 | 15:34: 1 of 2 pass; … W6 council board: council ran 2026-11-20 (status ok) but has nothing to grade: all 12 proposals a… |
| V3 | 15 Nov | LLM Console, features 1-11 | Dashboard | Live: `/api/llm_console` answers with the 4 strategies. Tests: T3 group | 06:15, 10:33, 14:03 | 🟢 | 15:34: all 2 checks pass; W7 GET /api/llm_console: llm_console: 4 strategies ['long_term', 'macd_rsi', 'opening_drive', 'signal_de… |
| V4 | 16 Nov | Run Council Now buttons per strategy (paper and shadow sections) | Dashboard + bot | Live: the page shows both sections; a scoped click is consumed. Tests: T1 group | 06:15, 16:30 | 🟢 | 15:34: all 2 checks pass; W11 page carries the button template: Run Council Now template present (3 call sites: global + per-strategy sections) |
| V5 | 13-16 Nov | Strategies page win/loss; per-decision data for all 4 strategies | Dashboard + bot | Live: decision rows written in session. Tests: T5, T6 groups | 10:33, 14:03 | 🟠 | 15:34: 1 of 4 pass; … W10 today's decision rows: shadow_prediction 0, decision 0, shadow_decision_features 0, long_term_decision…; not run yet: T5 its tests on the live commit, T6 its tests on the live commit |
| V6 | 16 Nov | API paths under namespaces; earn-back panel; trend and give-back shadows | Bot | Live: every route answers at old and new path. Tests: T7 group | 06:15 | 🟠 | 15:34: 2 of 3 pass; not run yet: T7 its tests on the live commit |
| V7 | 17 Nov night | Learning loop foundation: rule format, statistics, replay fixes, data cache, frozen exit rules, interpreter (G0-G7) | Scripts, not the bot | Tests: each group's tests; `scripts/rule_loop.py validate` on the seed rules | 06:15 | 🟠 | — |
| V8 | 17 Nov 16:11 | Learning-loop panel, red failure banner, live strategy tier on the page (G9) | Dashboard | Live: `/api/shadow_learning/rule_loop` answers; the page renders with no script error | 06:15, 10:33, 14:03 | 🟠 | 15:34: 1 of 2 pass; not run yet: W12 scripts/verify_ui.py |
| V9 | 17 Nov 16:11 | A mid-day Run Council Now click no longer uses up the after-close pass (G11) | Bot + sidecar | Live: the tuner and auto-promotion state files show today's after-close run | 16:30 tomorrow | 🟢 | 15:29: all 1 checks pass; V9 tuner and auto-promotion ran after the latest close: both ran after the 2026-11-20 close: parameter tuner 11-20 16:00, shadow auto-p… |
| V10 | Tonight | **R4: 6 option-price requests at once, retries** (the data fix) | Bot | Live: boot line `in flight 6, retries 2, cap 240 a minute`; usable minutes; 0 rate-limit lines; pauses; held-put reads | At go-live (about 03:35); 04:00-04:30 night check; 06:07; 09:46; 10:33; 12:03; 14:03; 16:08 | 🔴 | 15:25: 3 of 5 pass; ✘ R4b r4_usable: 0 usable minutes of 216 cycle minutes so far (0%); the line is 70% (today 2%, yesterday 1…; … R4e r4_held_reads: fewer than 5 minutes with a held-watch line (no held lot, or the watch is off) |
| V11 | Tonight | Batch B: nightly learning loop (G8), old price shown as old (G13), Apply gate (G10), signal_desk copies (G12) | Bot + scripts | Live: no old price shown as fresh; Apply refuses a `long_term` proposal; the nightly runs after the close. Tests: its groups | Tonight if it joins R4; else after it goes live tomorrow evening | 🟠 | 15:29: 1 of 2 pass; … W15 cycle mark vs its book's age: outside the session: the chain book is not expected to be fresh |
| V12 | Tonight, live tomorrow evening | L2: stop and target act on the watcher's prices | Bot (money path) | Live: a fresh watch bid reaches the exit decision when the chain is refused. Tests: its group | After it goes live (tomorrow evening), then 10:33 and 14:03 daily | 🟠 | 15:25: 0 of 2 pass; … W13 GET /api/data/positions: outside the session: marks are only expected while the chain is read; … V12 a fresh watch bid reaches the exit decision when the chain is refused: no read-only check is defined yet for 'a fresh watch bid reaches the exit decis… |
| V13 | Tonight, live tomorrow evening | L3: daily LLM review with a paid fallback | Sidecar | Live: a daily review entry after the close; spend under $0.10 | 16:30 after it goes live | 🟠 | 15:29: 1 of 2 pass; … V13 daily review spend under $0.10: no read-only check is defined yet for 'daily review spend under $0.10': define … |
| V14 | Tonight | Tomorrow's tools: monitor and verdict file, safety timer, board time gate, wake-up timers | Scripts | Self-tests; the verdict file is written at 09:46 and every 5 minutes | 23:30 tonight (self-tests); 09:47 (verdict file fresh) | 🔴 | 15:34: 0 of 3 pass; ✘ O2 monitor process: exit 1; ✘ V14 verdict file written under 10 minutes ago (09:46-16:06): no verdict file for 2026-11-21: the monitor is not writing; … O2 monitor process (time-aware): outside 09:00-16:06 ET on a weekday (Sat 15:34): the monitor is not expected to…; not run yet: V14 the four tools' self-tests |
| V15 | Every check | The live bot is up; the dashboard loads; the sidecar is up; both puts held | Bot, dashboard | Live | Every 20 minutes; never 09:30-09:46 | 🔴 | 15:29: 4 of 5 pass; ✘ L4 sidecar process: exit 1 |

Last automatic update: 2026-11-21 15:34 ET by `~/tbot-wt/validate_features.py --verify-loop`.
