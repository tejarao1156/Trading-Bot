# Build plan of Fri 20 Nov 2026: what is running and what still needs you

Everything done or decided was moved on Sat 21 Nov at 19:52 ET (your words) to `docs/PLAN-2026-11-20-EVENING-BUILD-DONE.md`: nothing
deleted, row numbers unchanged. Older open rows are carried in `docs/PLAN-2026-11-23-MONDAY.md`. Every decision and authorisation is
recorded with your words in `docs/BUILD-STATUS.md`.

<!-- LIVE-STATUS:START -->
**Last ping:** 2026-11-24 10:19:33 ET · **Live bot:** up (PID 73928), last cycle 33s ago · **Laptop:** on power, 100% · **Load:** 2.6 · **Test processes:** 0 · **Free disk:** 44 GB · **Free swap:** 1.6 GB

**Plan: 100% complete, ETA 10:19 ET** (% and ETA are estimates: time used against each step's planned time; a running step shows at most 95% until it is done)

| # | Step | Status | % complete | ETA (ET) | Agent activity | Note |
|---|---|---|---|---|---|---|
| | **NEXT IN LINE: waits for you (35)** | | | | | |
| 23 | Your actions: section C of this file (.env line, nightly loop, ledger backup job, alerts, startup jobs) | your action | — | — | — | I give the exact commands |
| 24 | Your action: rows 42 (uninstall ngrok, cloudflared) and 43 (disable the Antigravity extension) | your action | — | — | — |  |
| 60 | Your action: read the 2027 CPI and jobs-report dates on bls.gov in a browser (the site refuses automated reading); before Fri 4 Dec (the jobs-report calendar ends at 08:30 ET that day; CPI on 10 Dec) | your action | — | — | — |  |
| 99 | Your action: a startup job (LaunchAgent) for the model sidecar scripts/llm_shadow.py --serve; it does not restart after a reboot (I give the exact commands) | your action | — | — | — |  |
| 111 | HELD by you (18:28 ET): row 20 $500 cap + $1,000 capital; row 46 R6 vs take-profit; row 49 stale-price Sell; Q12 give-back; Q4 VIX; row 52 the six readings | held | — | — | — |  |
| 116 | PAPER-2 default stop at Webull: ON HOLD by you (3b skipped, 3c set aside) until you pick a level | held | — | — | — |  |
| 189 | Mon 23 Nov evening update: NOT DONE. The daily review was not run (it starts on your 'run the checks'); nothing registered (0 of 9 controls, no ADX arm, no fade v2); the nightly loop not run (no rule_loop.sqlite3). Before any registration: step 0 again (the freeze must equal the pinned one) | waits for you | — | — | — | checked 02:50 ET 24 Nov |
| 191 | opening_drive way back: research done; 2 safety gaps found (no prod pin on opening_drive's mode; auto-promotion can tune a strategy that trades on paper); the pass bar needs your word before Mon evening's registration | your word | — | — | — |  |
| 193 | Item 5 (paper, line 66): long_term not blocked by R17 all year (your words 22 Nov 13:42:54; risk yes 14:10:43). NOT STARTED: queued until after the wave-4 go-live (done 23 Nov 06:37). Must be live before Tue 29 Dec 2026, the first session it changes. I start the build on your go (your 23 Nov 14:16:42 words: don't start implementing right away) | approved, not started | — | — | — | build outside market hours, every gate |
| 195 | All data in the shared database: research done; needs your answer: which service hosts it and its size limit (default 500 MB free plan); option-book files and logs not copied (defaults) | your word | — | — | — |  |
| 196 | BACKLOG (his word 14:5x ET): the bot records every refused shadow signal (item 6 part 2); research done, confident yes; start only on his go | backlog | — | — | — |  |
| 197 | Selling between cycles (design B): not built; the same offline test re-runs about Wed 3 Dec (about 8 more sessions) | later | — | — | — |  |
| 205 | Desk day file: print plain and mirror what-if rows apart (gap C1): NOT STARTED (no brief, no branch); research brief first, then the build with every gate | to do | — | — | — |  |
| 206 | 17 open gaps of the Friday check (O1-O17, compare file section 4): NOT STARTED (0 of 17 briefs written); one research brief each; none built in market hours | to do | — | — | — |  |
| 208 | long_term stop 20% -> 10%, take-profit stays 15% (his words 13:50:17 ET). Evidence: the 18 Nov 20-day replay -$1,094 with the sign flipping between halves; the 18-lot replay of 23 Nov -$575 against the 20% stop (day-review 6.3). NOT applied: waits for your go | waits for you | — | — | — |  |
| 209 | long_term take-profit band +13% to +18%: research DONE (docs/audit/research/long-term-exit-band-2026-11-23.md): no band variant beats today's rule over 18 lots; the 8 lots that missed +15% never reached +13%; riding past 15% (floor_ride) made more on one trend day. Your word; a shadow test first | waits for you | — | — | — |  |
| 210 | Every enhancement the research finds, with evidence, size and risk: first list DONE (docs/research/day-review-2026-11-23.md section 6: R1-R12, D1-D6, S1-S5); the wider review of 24 Nov is row 218; then your word on each | waits for you | — | — | — |  |
| 219 | Chain read wall, step 2 (lines 53-56: the background read with a 25 s wait): NOT built. The first measured session exists (23 Nov: 563 timing lines, 0 late wakes). Next: read those lines, then a research brief; your word before the build | to do | — | — | — |  |
| 220 | Shadow tab groups G2 and G3 (approved 22 Nov; queued after wave 4): NOT STARTED. G1 (Lab: S8, S9, N4) is live since 23 Nov 06:37 | approved, not started | — | — | — |  |
| 221 | Schema v24 to the shared Postgres (your 22 Nov 14:15:00 words, read as yes): NOT built; the code still holds it back (HELD_BACK_FROM_SHARED_DATABASE). It is one bot-loaded change plus a restart while flat; row 195 (host and size) still needs your answer | approved, not started | — | — | — |  |
| 224 | Item 2: install the nightly learning loop (your action: two commands I give you) | your action | — | — | — |  |
| 225 | Item 3: register 9 controls and the arms: the pin step on the live freeze right before, then register (your terminal step by the prep's design); first counted session Wed 25 Nov | tonight, your terminal | — | — | — |  |
| 226 | Item 4: the daily review each evening (you say 'run the checks'; it proposes, you approve the day's list) | your word | — | — | — |  |
| 229 | Item 17: long_term trades all year through the R17 windows (approved 22 Nov): not started; must be live before Tue 29 Dec; your word on when | your word | — | — | — |  |
| 230 | Your actions: set the Mac's clock to automatic (it was 7.9 s fast); plug in the laptop (on battery) | your action | — | — | — |  |
| 231 | long_term profit floor (paper; your words about 03:15 ET): once a lot's fresh bid reaches +10%, sell if it falls back to the price paid (defaults +10% / break-even; your word to change). Brief + replay on all lots now; then tests, build, review, verifier, full suite; live only when every gate passes (target: before 09:15 today; else after the 16:05 close, live Wed open) | done (verified, joined) | — | — | — | build done; review running (re-buy churn first); then fix, verifier, join, full suite, restart 08:30-09:15 |
| 233 | Build F5 long_term entry record (ll/p24-entry-record; app.py as a hunk) | done (verified, joined) | — | — | — | fix round done 72b618b5 (lock bounded to 0.2 s; 11/11 new mutants); verifier running |
| 234 | Build F16 SPY/QQQ record-only bars lane (ll/p24-market-bars; app.py as a hunk) | done (verified, joined) | — | — | — | fix round done edff6510 (68/68 mutants; 8,355 passed); verifier running |
| 236 | Build F8 opening-drive test variants record while refused (ll/p24-drive-arms-refused) | done (verified, joined) | — | — | — | review MERGE AFTER FIXES (0 blocking; arm rows must not count as the drive's practice trade); fix round running |
| 237 | Build F10 signal-desk reading fates (ll/p24-desk-fates) | done (verified, joined) | — | — | — | fix round done b9ffcb36 (35/35 mutants); verifier running |
| 238 | Build the long_term profit floor (ll/p24-profit-floor) | done (verified, joined) | — | — | — | fix round done 75d7d21c: same-contract hold + 15-trading-minute pause after a floor sale (churn sim 5 -> 4 entries, none within 15 min); 17/17 mutants; verifier running (critical path) |
| 239 | F9 macd_rsi priced what-if rows: brief says confident NO (the budget stopped only 2 of 22 signals; the cost gate stopped 8). Your choice: lift the cost gate and the rich-expiry skip too for the what-if row only (variant B, shadow only), or build nothing | waits for you | — | — | — |  |
| 240 | Build vocabulary 4 rule features: 15- and 30-minute returns, overnight gap (ll/p24-vocab4; not loaded by the bot); IV percentile dropped (too little history) | done (verified, joined) | — | — | — | fix round done 020b873e; joint verifier with registration prep running |
| 241 | Prepare registration: seeds re-based on the 15% control, @stop20, @one_lot, the long_term pre-registration, the pin-step script, the LaunchAgent commands (ll/p24-reg-prep) | done (verified, joined) | — | — | — | fix round done 132a7177 (all review items; 10/10 mutants); verifier after vocabulary 4's fix (one verifier for both) |
| 242 | Build F11 401 text, F15 header chip, F13 desk plain and mirror apart, F12 fair-price benchmark, F14 15%-vs-20% daily table (ll/p24-texts-review) | done (verified, joined) | — | — | — | built 6d7417fe (152 new tests); in review |
| | **DONE (158): listed in `docs/PLAN-2026-11-20-EVENING-BUILD-DONE.md`** | | | | | |
<!-- LIVE-STATUS:END -->

## A. Answered 19:54:12 ET: "Whatever I told you, yes" = my advice on every line below (47 not now; 52-56 yes; 58-65 defaults)

Status column checked on Tue 24 Nov 2026, about 03:00 ET, against git, CLAUDE.md and a ledger copy.

| # | Question | My advice | Status (24 Nov) |
|---|---|---|---|
| 47 | Let a model write trading rules for the shadow strategies now? | Not now: after the nightly loop is installed and has judged 20 sessions | Not built (as advised); the nightly loop is still not installed |
| 48 | Only if 47 is "now": weekly, menu choices only, at most 6 open, $0.02 a day, with a random-pick comparison | Yes, later | Not built (later) |
| 49b | In daily tuning a model may only add notes; code chooses every step | Yes | Built: the daily review chooses every step in code (live 22 Nov) |
| 50 | (information) A change with no real effect looks "significant" by luck 5% after 1 daily check, 25% after 20 | — | — |
| 52 | Time limit on the chain read: record one night of timing data first | Yes | **Done**: the timing record is live since 22 Nov; 23 Nov was the first measured session (563 timing lines, 0 late wakes) |
| 53 | Then build the background read (a cycle waits at most W seconds for the chain) | Yes | **Not built** (row 219): next, read the 23 Nov timing lines, then a brief |
| 54 | The wait limit W: 25 s, 20 s or 16 s | 25 s | Decided: 25 s (for row 53) |
| 55 | The same limit on the held read, the watch and the bars, as a second step | Yes | Not built (after row 53) |
| 56 | Roll back by a setting (0 = off) | Yes | Not built (part of row 53) |
| 58 | Row 16: if the fresh price read fails, buy off the normal price as today | Yes (built this way unless you say) | **Live** since 22 Nov (wave 3) |
| 59 | Row 16: one setting with four modes, so a rollback needs no deploy | Yes | **Live** since 22 Nov (`long_term_entry_read_mode`) |
| 60 | Row 19: connection errors do not count as timeouts | Yes | **Live** since 22 Nov (wave 3) |
| 61 | `opening_drive` lock: (a) judged on 30+ trades and refused stays refused; (b) every strategy under 30 trades gets 0 | (a) | **Live** since 22 Nov: (a) built (DRIVE-LOCK) |
| 62 | A second version mark at the wave-3 go-live | Yes | **Done** 22 Nov (`long_term` version 3 at 14:12:02 UTC) |
| 63 | Do not build the extra order event rows (they would double-count fills) | Agree | Done (not built, on purpose) |
| 64 | The 21-day practice version uses a 14-21-day window | Yes | Built as a seed rule (`long_term@dte21`); **not registered**, so it records nothing yet |
| 65 | `floor_ride` built last, cut first if time is short | Yes | Built as a seed rule (`long_term@floor_ride`); **not registered** |

## A2. New questions from the feature research (21 Nov, after 20:00 ET)

| # | Question | My advice | Status (24 Nov) |
|---|---|---|---|
| 66 | R17's "spanning" rule refuses a contract that EXPIRES after a Tesla report, for about 16 trading days before it (30 Dec - 22 Jan for the January report). `long_term` always picks a contract about 28 days out, so it cannot trade on those days. With the same-day sale, it never holds a contract through the report. Allow `long_term` (paper only) on those days? | Yes, as its own change | Widened by your 22 Nov 13:42:54 words to "trade all year" (item 5, row 193); research done, risk yes given 14:10:43. **Not started.** It must be live before Tue 29 Dec 2026 |
| (told) | Renewing R17 alone does not let `long_term` trade around a report: its own 3-day event exit would sell a lot bought that day at the next cycle (about $40-45 of spread each time, up to 10 a day; it already happens before a deliveries report). The build changes it: a lot bought TODAY is not sold early by the 3-day rule while the same-day sale is on; it is still sold the same day at 15:30. Default yes under your words "it have to trade whatever it is" | Building with that default | **Live** since 22 Nov (R17-EVERY-REPORT item 2) |

## A3. From the cross-check of the whole wave-3 plan (`~/tbot-wt/p21-w3-map-v2.md`: 48 gaps, 7 blocking)

Settled without you (defaults from your earlier words): `long_term` may buy inside the event lead, with the exit fix (line 43); the
`opening_drive` lock is a STORED mark (line 61); the readiness text shows both numbers (line 2); the background read merges only after
one measured session (lines 52-53); daily-review rows are acknowledged from the change ledger, so the bot does not warn about them every
cycle; the close-time snapshot flush is NOT needed (the recorder already writes every cycle; checked again at Monday's close).

| # | Question | My advice | Status (24 Nov) |
|---|---|---|---|
| 67 | Your rule "no trade -> loosen" does nothing today: 8 of the 10 settings the review may loosen are already at their loosest, and what blocks the shadow strategies most (the confidence gate, the spread rule R6, the act bar) is on the review's do-not-touch list because those rules also guard paper. Allow (a) wider ranges for the SHADOW-only settings, (b) a shadow-only "record practice trades below the bar" setting the review may loosen (like the signal desk's existing what-if bar), or (c) accept "no change possible" lines? | (b), then (a) | Your 22 Nov item-6 words chose (b), not (a). The review part is **live** since 23 Nov (DR-LEARN: "why no trade" first, a step only with a reach). The bot-side record of every refused signal is row 196 (backlog, waits for your go). (a) not built. On 23 Nov no shadow dial had both room to move and a recorded near-miss it would let through, so no step was possible |
| 68 | A strategy whose settings change every day can never prove itself for paper (promotion needs 30 trades over 5 days on ONE version). Accept that the daily tuning blocks promotion to paper while it runs, and the 10-day look-back reads trades across versions with each change marked? | Yes | **Live** since 22 Nov (W3-REVIEW); the freeze command is live since 23 Nov |
| 69 | Wave 3 changes a table key (schema v24). Your yes to the shared Postgres was for wave 2's tables. Send v24 to the shared Postgres too, or hold it back until you say? | Hold until you say | Held as advised. Your 22 Nov 14:15:00 words are read as yes to send it; **not built yet** (row 221): the code still holds v24 back |

## A4. Added 21 Nov about 21:10 ET (your question about sudden moves at the open)

Today `long_term` reads its direction from 09:31 ET: a move of 0.15% from the open price is enough for a buy, so a spike in the
first minutes can trigger one. No opening rule exists. These are ideas, not decisions: each gets a research brief first (upstream and
downstream, the recorded opens of past sessions), then comes to you, because it changes paper trading.

| # | Idea | Status |
|---|---|---|
| 70 | Wait N minutes after the open before `long_term` buys (for example until 09:45) | **Researched 22 Nov** (`docs/audit/research/long-term-opening-rule-2026-11-22.md`): no pass (Holm p 0.06 to 0.21, credence 5%); waiting would have dropped early winners. Your word; an optional shadow arm `long_term@wait15` needs the nightly loop |
| 71 | The move must HOLD (for example stay past 0.15% for several minutes), not just touch the line once | **Researched 22 Nov** (same brief): no pass. Your word |
| 72 | Use the big-move record (wave 2, PD-2) to measure what `long_term` did after fast moves at the open | **Running** (record only) since wave 2: 2 sessions recorded (20 and 23 Nov). It has no gap trigger yet (day-review 23 Nov, item R6) |

## A5. The UI (your words, 21 Nov about 21:15 ET: "once done i have a plan how it need to be enhanced or optimized the ui we can work on it")

| # | Item | Status |
|---|---|---|
| 73 | Shadow tab consistency audit: every number that disagrees, and which wave fixes it | **Done 21:2x ET**: 24 found; 5 fixed by wave 2, 1 by wave 3, 18 not fixed (report `docs/research/shadow-tab-consistency-2026-11-21.md`) |
| 77 | The 18 not fixed (S1, S3, S5-S15, S20-S24): counts that mix refused picks and own trades, 8 unlabelled sample sizes, totals that disagree (three account nets), one strategy under three names, dates and times (UTC, weekend "No signal today", entry vs exit time), wording | Research done 22 Nov. Group G1 (the Lab: S8, S9, N4) is **live** since 23 Nov 06:37. Groups G2 and G3 are approved and **not started** (row 220) |
| 74 | Your UI enhancement and optimisation plan | Waiting for you, after the audit; each item then gets research (upstream and downstream) before it is built |
| 75 | A Sell button in the "Current trades" table for each contract (your 19 Nov words) | Waiting: the four Q13 questions, then research |
| 76 | Every-trade view phase 2 (a fifth tab; what-if exits on paper rows) | To research |

## A6. Backlog added Mon 23 Nov 2026, 14:18 ET (your words; nothing here is built until you say go)

Your words, copied from the session transcript (Eastern time):
- 13:05:13: "dont make any changes understand and how we can ehnaxwe it"
- 13:50:17: "Just to make note, maybe once the market closes, you need to understand what failed and how we can fix it. Second thing is that so we have the loss percentage of 20%, right? We have to get down to 10%. And the profit will be same 15%."
- 14:16:42: "Can you look into why today's streets are filled in paper trading and shadow trading, and what do you suggest? And I have seen that it is not touching 15%, right? What you can do is 15% is can you remove that 15%, and what we can do is we can have a spread from 13% to 18%. So once in about 30% range, it can sell anytime. So it has to intelligently look and see if it's going up or down. If it thinks that it is going down, after that it has to sell, or if it's going up, then it can wait until it hits 17 or 18% before it sells. What do you think of it? Can you add this to the backlog? And I see plan, build, evening, (11:20) evening build, it is not getting updated. Can you update that and add this to the backlog? Then once added to a backlog, then research on what all enhancements we can do. And what all I have told you, can you add everything into a backlog? Don't start implementing right away."

Readings, said plainly: "streets are filled" is read as "trades failed" (speech to text). "about 30% range" is read as "the 13% to 18% range". "Don't start implementing right away" is read as covering every row below, the 10% stop included: it is no longer applied after today's close; it waits for your go like the rest.

| # | Item | Status |
|---|---|---|
| 207 | Why today's trades failed, paper and shadow, and what to do: the read-only diagnosis of 13:06 ET (paper: bought after a +3.5% opening run; falling implied volatility; the stop sells on the bid in a wide spread; the fast-open fill) plus the shadow strategies' trades and what-if rows; final after the 16:00 close with the whole day | **Done** 23 Nov after the close: `docs/research/day-review-2026-11-23.md`. Your word on each suggestion: row 210 |
| 208 | `long_term` stop 20% -> 10%, take-profit stays 15% (your 13:50:17 words). Replay shown at 13:52 ET (18 lots of 19-23 Nov, hindsight, before fees): +$8 at 10% against +$133 at 20%; better today, worse on 19 and 20 Nov. To settle before it goes in: the settings route that keeps the row, the version bump, a dated CLAUDE.md entry with your words, the rollback row | **waits for your go**. Checked against the earlier tests (day-review 23 Nov, section 6.3): the 18 Nov 20-day replay gave -$1,094 at 10%, with the sign flipping between halves; the 18-lot replay gave $575 less than the 20% stop |
| 209 | `long_term` take-profit band instead of the fixed +15% (your 14:16:42 words): once the bid is +13% or more, sell when the price turns down; while it is rising, wait for +17-18%, then sell. Research: replay on the recorded bids of every `long_term` lot (19 Nov on, and the older ones apart); which signal says "turning down" (the give-back from the peak, the 10-bar trend verdict already recorded for `long_term` lots, a 5-minute turn); what is already built that is close (the shadow arm `long_term@floor_ride`, not registered: +12% arms a floor at +8%, +15% arms a ride sold at +10% or on a 5-minute turn); **a coupling:** the cost gate R6 reads the take-profit (the spread line is 15% / 4 = 3.75% of the premium), so a band changes which contracts can be bought | **Research done** 23 Nov 14:33 ET (row 209r); your word, a shadow test first |
| 210 | Every enhancement the research finds for `long_term` and the shadow strategies, each with its evidence, size and risk; includes rows 70 and 71 (wait after the open; the move must hold), the stop confirmed over two reads or judged on the mid when the spread is wide, and the contract's delta (blocked by the $1,000 cap, row 20, held by you) | **First list done** (`docs/research/day-review-2026-11-23.md` section 6: R1-R12, D1-D6, S1-S5). The wider review of 24 Nov (direction readings, market, every rule) is running: row 218. Then your word on each |
| 209r | **Research done 14:33 ET** (`docs/audit/research/long-term-exit-band-2026-11-23.md`, local; hindsight on recorded bids, before fees; 18 same-day lots, 3 sessions: insufficient). Rule against rule, the bot's own rules with no hand Sells: stop 20 / target 15 +$751; stop 10 / target 15 +$176 (better only on 23 Nov); band 13-18 with the trend-turn signal +$726, with a fall back below 13% +$496, with a 25% give-back +$556; the `floor_ride` arm (rides past 15%, no cap) +$1,881, of which about $725 is one lot of the 20 Nov trend day. The 8 lots that missed +15% never reached +13% (best +11.9%). Of 10 lots that reached +15%, 3 first fell 10%. R6 reads the take-profit: at 13% only 8 of the 19 real entries pass the cost check (all 19 pass at 15%) | your word on each; a shadow test first |
| 207r | **Research done 14:35 ET (data to about 14:25 ET; final look after the close)** (`docs/audit/research/failure-2026-11-23.md`, local). Today was a gap day: TSLA closed Fri at about 346 and opened Mon at about 376 (+8.6%, checked). `long_term` reads its direction from today's open, so it bought calls at about 387-389, 12% above Friday's close. The -$540.39 splits about: stock move 38%, fall in implied volatility 31% (IV at entry was at the top of each contract's day range), exit and entry spread 21%, the rest small. Held to 14:19 with no stop, the lots would still be down 13-15% with TSLA back at its entry price. Execution was fine (7 orders filled, no cancel). Shadow: `opening_drive` 94 what-if rows, all calls, all refused by its confidence gate, modelled -$1,588 before fees, but that is 4 independent windows; `macd_rsi` 2 put signals, no contract (the cheapest put cost more than its shadow budget); `signal_desk` 16 below-bar rows, modelled -$199. Suggestions (all insufficient, his word on each, shadow first): record the IV level and the overnight gap at entry and test 'not at the top of the IV range'; a first sale near +10% helps today but the 18-lot replay (row 209r) says early sales cost money on trend days; do not change the stop on one day | Superseded by the final report (row 207). Corrections there: the day total is -$530.53 on 4 lots; the open was 374.84 and the gap +8.39%; its IV rank used later readings (hindsight) |
| 211 | This file's step table stopped moving after the 06:40 go-live (the ping line kept running, the rows did not): rows 207-211 added at 14:18 ET | done |
| 212-217 | The full-day research of 23 Nov (four researchers and the synthesis) | done 23 Nov |
| 218 | Your words of 24 Nov 2026, 02:19:52 ET: the direction reading, the market against TSLA, every rule, how to validate it, what to integrate (report `docs/research/direction-and-rules-review-2026-11-24.md`) | research running (read-only) |
| 219-221 | Found stale on 24 Nov: the chain read wall step 2, the Shadow-tab groups G2 and G3, schema v24 to the shared Postgres | not started (see the step table) |

Note, 24 Nov 2026, about 02:52 ET: this section disappeared from the file while it was being updated (an older copy of the file was written over it; the cause was not found: not the heartbeat, git or a stash). It was restored word for word from the copy read at 02:48 ET; only the status cells changed.

## A7. Decided Tue 24 Nov 2026, 02:19-03:05 ET: the 15% stop, wave 5 and the rule tests

Your words, copied from the session transcript (Eastern time):
- 02:19:52: "Can you do a detailed research on what is going on? Because you're buying calls, but a market is going up, but the Tesla was not going up, right? This is one of the issue. I'm not able to understand what is exactly wrong with this thing, because market is going up, but we were not able to make money, right? So there are multiple things. So you have a thing which shows you it is bullish or bearish. Can you look into everything, and can you look into all the rules and how we can validate and how we can enhance those? And if we need something that need to be integrated, also do that research, do that end-to-end, make no mistake, and then suggest me what changes we have to make. In terms of code and everything, all the new features, and as well as strategies and rules. Make no mistakes."
- 02:58:33: "So I want to go with the 10% stop loss. And let's try it for this week of 10% stop loss, and later what all rules we are changing. For the strategies, what all we are adding or updating. Can you give me an overview?"
- 02:59:14: "Once I confirm, you can start making those changes. And it has to be ready by tomorrow morning before the market opens."
- 03:01:29: "Just tell me all the things that you are planning to apply and how will that affect the application. Just give me all those here. So that once I give approval, then you can start implementing."
- 03:04:26: "Maybe let's have the stop loss of 15%, not 20%. And one more thing, I asked you depending upon the yesterday's trades it was not working right. I asked what all enhancement the rules or strategies will be doing. I'm good with what all you suggested. I want to know about those as well. And can you add these to the build plan? Friday 20, that particular file. Build plan 2026 11:20 evening build file."

Readings, said plainly: 03:04:26 replaces the 10% with 15% and approves the list of 03:0x ET (items 2 to 16 below); item 17 stays for a later word. "tomorrow morning" is read as the open of Tue 24 Nov for the stop, and of Wed 25 Nov for the code (code cannot pass every gate before 09:30 today). The research report: `docs/research/direction-and-rules-review-2026-11-24.md`.

| # | Item | What it does to the application | Status (24 Nov) |
|---|---|---|---|
| 1 | `long_term` stop 20% -> 15%, this week only (Tue, Wed, Fri half day) | Paper exits only: a lot is sold at -15% on a fresh bid. More stops, smaller losses per stop (about a $3.5 TSLA move fires it, against about $5). One WARNING line per cycle about the row. `long_term` learning restarts at version 4 | **Done** 03:05:51 ET (row read back); loads at the 06:00 restart (row 223 checks it); decide after the Fri 13:00 close; rollback `config_sync --set long_term_stop_fraction=0.2` |
| 2 | Install the nightly learning loop | Replays each recorded day after the close; no orders | Your action (two commands) |
| 3 | Register the controls and the comparison rules under one freeze | Practice trades only, judged against each strategy's current rule | Tonight after 16:20 ET (row 225) |
| 4 | The daily review each evening | Proposes steps; you approve the day's list | Your word each evening |
| 5 | Record at every `long_term` buy: gap, minutes since open, share of the day's move done, move needed for the target and the stop, IV against the same clock, call-put IV gap, what the other readings said | Larger records; no decision changes | Wave 5 (research brief now) |
| 6 | Post-mortem cost split no longer blank when the host clock is off | Records only | Wave 5 |
| 7 | One give-back and one trend shadow record per lot | Records only | Wave 5 |
| 8 | Opening-drive test variants record while the drive is refused | Shadow rows only | Wave 5 |
| 9 | `macd_rsi` practice trades priced with a budget that can buy a contract | Shadow rows only | Wave 5 |
| 10 | The signal desk stores why a reading left no row | Records only | Wave 5 |
| 11 | The 401 text says what happened, not "fix the key" | Text only | Wave 5 |
| 12 | Fair-price benchmark and break-even drift in the daily report | Review script only | Wave 5 |
| 13 | Desk plain and mirror rows printed apart (row 205) | Review script only | Wave 5 |
| 14 | Daily table: this week's 15% stop against 20% on the same lots | Review script only | Wave 5 (by hand tonight until built) |
| 15 | Header chip says "above today's open +x%" and "vs Friday close +y%" | Page text only | Wave 5 |
| 16 | SPY and QQQ reading, record only (about one request a minute, its own breaker) | One new request lane; no orders; partly reverses the 19 Nov removal (N13), said before building | Wave 5 (research brief first) |
| 17 | `long_term` trades all year through the R17 windows (item 5, line 66) | Paper: buys allowed in report windows | Approved 22 Nov; not started; before 29 Dec; your word on when |

Rule and strategy tests (shadow first, one change each against the current rule; nothing reaches paper without your word):

| Strategy | Test | What it changes | Needs |
|---|---|---|---|
| `long_term` | `@stop20` | The old 20% stop, to judge this week's 15% | Registration (item 3) |
| `long_term` | one open lot at a time | No second lot while one is held | Registration |
| `long_term` | `@floor_ride` | +12% arms a floor sold at +8%; +15% lets the lot ride with a floor | Registration (built) |
| `long_term` | `@dte21` | Contracts of 14 to 21 days instead of about 28 | Registration (built) |
| `long_term` | trend must agree | A call needs TSLA rising over the last 15 to 30 minutes, not only above the open | A short-return rule feature (wave 5) |
| `long_term` | skip expensive options | No buy when IV is above every earlier session at that clock | Item 5 records, then a feature |
| `long_term` | market must agree | A call needs QQQ above its own open | Item 16, then a feature |
| `long_term` | stop judged on the mid | The stop reads the mid price, sells at the bid | A replay first |
| `opening_drive` | ADX 20 and the fade (pre-registered 22-23 Nov) | Entry filter; the opposite side | Pin step, registration |
| `macd_rsi` | the default lines (30/70) against the lenient rows | Since the 18 Nov loosening 3 of 11 signals were right, against 8 of 12 before | Registration |
| `signal_desk` | plain and mirror judged apart | The mean-reversion signal measured below chance | Item 13 |
| all | chain-derived direction (IV skew, ATM IV change, GEX), pre-registered | A new data tier, not a dead family | About 9 more sessions of data |

## A8. Hourly reviews of the board, Tue 24 Nov 2026 (read-only; times read from the clock)

| # | Time (ET) | Board | Red rows new or changed | Diagnosis | Action |
|---|---|---|---|---|---|
| HR1 | 10:15 | updated 10:11 (4 min old); 7 red, 90 green, 25 orange; loops up (PIDs 17867, 17868) | **V20-no-etf (new):** "SPY/QQQ bars written after the 21:33 go-live" | False red. The files are the wave-5 market lane (item 16, F16), by design: its first request at 09:31 backfilled 20 and 23 Nov (390 bars each, a full session) and today's files grow each minute. SPY and QQQ: 47 of 47 asked cycles answered, no problem, no 429. The watcher still asks TSLA only (its boot line; no other SPY or QQQ line in the log) | re-point the check to the watcher after 16:05 (board tool, not the bot) |
| HR1 | 10:15 | | **V19-data, J37 (known, evidence changed):** the only failure now is the warm-priority age (median p90 366 s, line 300 s) | Data, reported (S2 of the Monday plan: above 300 s is reported, not a defect). The rest is better than any day this month: 39 of 39 minutes usable, 0 rate-limit lines, 0 breaker pauses. **R4b, R4d, J15 are green** (yesterday 67% usable, pauses in 25% of minutes) | none |
| HR1 | 10:15 | | **V19-boot, J49 (known, evidence changed):** "base_tsla is now 20529576, not the boot commit" | Not a defect. 680af31e..20529576 changes 5 docs files and nothing the bot loads. The row is still pinned to the 20 Nov go-live; the 07:02:44 boot was checked by hand (0 Traceback, 0 ERROR since) | re-point or retire after 16:05 |
| HR1 | 10:15 | | Known, unchanged: V19-sidecar, J31 (pinned to the 19 Nov review; the sidecar is up, its board 3 s old, the 23 Nov review ok). **W5, J09 green** | stale date pin | after 16:05 |
| HR1 | 10:15 | | Wave 5 live, read-only checks | Level L3 from 09:31 (L0 at 09:30 as on Mon). Entry record on both buys (09:34, 10:14) with gap -0.41%, IV rank 0.76 and 0.875 (24-25 sessions), the move needed. Desk fates 82 = 82 readings. Drive arms: 6 rows while the drive is refused. Post-mortem of the 10:07 sale `complete`, host lead -0.3 s and -1.5 s (sntp at about 10:19: +0.015 s, so the clock of row 230 is fixed). Profit floor shown on the open lot (arms at $9.85). 0 Traceback, 0 ERROR since 07:02 | none |
| HR1 | 10:15 | | Paper-loss watch (row 38) | 10:07 the 15% stop sold the 18 Dec 415 call (bought 09:34 at $10.00) on a fresh bid of $8.20 (-18%): realised -$185.13. A 20% stop ($8.00) would still hold it. 10:14 an 18 Dec 350 put bought at $8.95 (bid $8.65 at 10:16). 2 buys, 1 lot open: under both lines | none |

## B. Held by you (nothing is done until you say)

Row 20 ($500 a contract, $1,000 capital) · row 46 (the spread check tied to the take-profit) · row 49 (the Sell off an old price) ·
Q12 (a give-back exit) · Q4 (VIX) · row 52 (six readings) · PAPER-2, the default stop at Webull (no level chosen; 3d-3h wait).

## C. Your actions (checked on this Mac on Tue 24 Nov 2026, about 02:52 ET, read only)

| # | Action | Status (24 Nov) |
|---|---|---|
| 33 | Plug in the laptop (it was on battery) | Still on battery: 53% at 02:52 ET |
| 34 | Read the 2027 CPI and jobs-report dates on bls.gov before 4 Dec | Open (the jobs-report calendar ends Fri 4 Dec at 08:30 ET) |
| 44 | About 2-4 Jan 2027: read Tesla's deliveries release for the Q4 earnings date (else the bot refuses all trades from 28 Jan) | Open (January) |
| 35 | Install the nightly learning loop (two commands I give you) | Not done: no `rule_loop.sqlite3`, no LaunchAgent for it |
| 36 | Startup jobs for the model sidecar, the board and the data monitor | Not done: only the bot and its 06:00 restart have one |
| 37 | A scheduled backup copy of the ledger | Not done: no backup job found |
| 38 | An alerts webhook | Not checked (it would be in `.env`, which I do not read) |
| 39 | The `.env` line `TBOT_STANDBY_PYTH=0` | Not checked (`.env`) |
| 40 | Uninstall ngrok and cloudflared, revoke their token | Not done: both are still in `/opt/homebrew/bin` |
| 41 | Turn off the Antigravity extension | Not done: `google.google-antigravity` is still installed in VS Code |
| 42 | Decide the known risks: login after a reboot, the firewall, news sources' terms | Open |

## D. Decided on 21 Nov and built: status on 24 Nov

- Paper (`long_term`): row 16 fresh-quote buy + one re-send; row 17 rules before the pick (recorded only first); row 18 no call
  while a put is held and the reverse; row 19 held read through a timeout pause; R17's same-day exception for every Tesla report
  (sold the same day; no buy on report day from 14:00 until the report; real money stays blocked). **All live since 22 Nov 09:12 ET
  (wave 3).** The held read that keeps trying came with wave 4 (live 23 Nov 06:37 ET).
- Learning: the `opening_drive` lock is **live** since 22 Nov. The practice versions of `long_term` and a MACD/RSI baseline are
  **built as seed rules and not running**: they need the nightly loop (C35) and their registration (row 189).
- Daily review: **built and live** since 22 Nov (the money check and the review that learns from trades since 23 Nov). It has **never
  run**: no change-ledger row exists. It starts when you say "run the checks". Since your 22 Nov 23:40:52 ET words it only proposes;
  nothing is applied before your approval of the day's list. A no-trade day now says why first, and a rule is loosened only when the
  step would let a recorded near-miss through. Rules: `docs/rules-daily/README.md`.
- Calendar (W3-CAL): **live** since 22 Nov: Tesla Q1 2027 rows, the January step, expiry-day labels, the merger guard test.
- Small fixes: **live** since 22 Nov: text escaping on three panels, a negative age text, the data-folder fallback in four modules,
  the Postgres redial pause, a proper key for two lots in one cycle, the readiness text shows $2,000.

## E. Done since this file was written

Wave 2 went live on 22 Nov at 02:25 ET and was pushed to GitHub at 02:27 ET (wave 2's tables went to the shared Postgres; MACD/RSI's
RSI low 45 -> 44.3 was set). Wave 3 went live on 22 Nov at 09:12 ET. Wave 4 went live on 23 Nov at 06:37 ET (rollback branch
`ll/w4-rollback-1123`). The open work is in the step table at the top and in section A6.
