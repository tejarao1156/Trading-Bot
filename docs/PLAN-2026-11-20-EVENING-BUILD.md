# Build plan of Fri 20 Nov 2026: what is running and what still needs you

Everything done or decided was moved on Sat 21 Nov at 19:52 ET (your words) to `docs/PLAN-2026-11-20-EVENING-BUILD-DONE.md`: nothing
deleted, row numbers unchanged. Older open rows are carried in `docs/PLAN-2026-11-23-MONDAY.md`. Every decision and authorisation is
recorded with your words in `docs/BUILD-STATUS.md`.

<!-- LIVE-STATUS:START -->
**Last ping:** 2026-11-22 02:21:25 ET · **Live bot:** up (PID 63851), last cycle 5s ago · **Laptop:** on power, 80% · **Load:** 2.9 · **Test processes:** 10 · **Free disk:** 97 GB · **Free swap:** 1.4 GB

**Plan: 84% complete, ETA 06:21 ET** (% and ETA are estimates: time used against each step's planned time; a running step shows at most 95% until it is done)

| # | Step | Status | % complete | ETA (ET) | Agent activity | Note |
|---|---|---|---|---|---|---|
| | **RUNNING (11)** | | | | | |
| 121 | BUILD drive lock + data-folder fix (brief: confident YES; stored judged mark; fallback removed in 4 modules; wider test guard) from the wave-2 head [resumed on your "go" from its saved commit] | running | 95% | 02:36 | quiet 6 min |  |
| 127 | BUILD schema v24 (brief: confident YES): candidate key with the contract, held from the shared Postgres until your line 69, the Postgres probe hold-off [resumed on your "go" from its saved commit] | running | 95% | 02:36 | working now |  |
| 140 | W3-LEARN adversarial review (no shadow result may reach paper; hash stability; floor_ride uses closed bars; m = 23; mutants) | running | 95% | 02:36 | — |  |
| 143 | Dashboard part 1 independent verifier (read-only proof, escaping on all four tabs, 10+ mutants, the readiness numbers unchanged on a ledger copy) | running | 95% | 02:36 | — |  |
| 144 | Daily review adversarial review (can it ever write a paper or pinned setting, repeat a failed change, reverse a hand change, or switch a shadow strategy off?) | running | 95% | 02:36 | — |  |
| 147 | Wave-2 go-live pre-checks on ledger COPIES (opening_drive cliff n, GR-5 dry run, v23 migration on a copy, no stray file) | running | 95% | 02:36 | — |  |
| 151 | R22 + gate-first fix round (3 reds, the recorder never skips later steps, cost stated 12-17 ms) | running | 71% | 02:38 | working now |  |
| 149 | Row 19 fix round (S1 late slice, S2/S4 held backoff bounded and a held 503 not extending the pause, S3/S5 texts, T10 test gap) | running | 71% | 02:43 | quiet 2 min |  |
| 95 | Full suite on the wave-2 join head 2901ccf4 (4 shards); builders wait for it (the lock is reserved) | running | 80% | 02:45 | — |  |
| 150 | R17 fix round (B1 the walk bound, S1 same_day_only check, ruff, entry text, 2 UTC-date tests) + its first real pytest runs | running | 63% | 02:49 | working now |  |
| 131 | BUILD row 16: fresh price before a long_term buy + one re-send (brief: confident YES; key long_term_entry_read_mode, paper read_resend, prod off); starts on top of the R22 build (same engine.py) [building now on top of R22] | running | 68% | 03:09 | quiet 3 min |  |
| | **NEXT IN LINE (9)** | | | | | |
| 135 | Research (to start): an opening rule for long_term (lines 70-71: wait N minutes after the open; the move must hold), on past sessions' recorded opens; then your word | waiting | 0% | 03:01 | — |  |
| 97 | Wave 3 after the wave-2 join: W3-SCHEMA (v24 key with the contract, Postgres hold-off), W3-LEARN, W3-PAGE (escaping, negative age, texts), W3-MONEY (rows 16-19, drive lock); plus: remove the ~/.trading-bot fallback in 4 modules and widen the test guard | waiting | 0% | 03:21 | — |  |
| 96 | Wave-2 go-live: opening_drive cliff check on a ledger copy, docs commit, rollback branch, ff base_tsla, blue-green, restart while flat, GR-5 version mark once, sidecar restart, boot + browser checks; the J1 rollback-order conflicts in CLAUDE.md after the wave-2 merges | waiting | 0% | 03:30 | — |  |
| 101 | After wave 2 is live: secret check on 99493c58..HEAD, then git push origin base_tsla (fast-forward; origin is at 99493c58) and the rollback branches; tell him (his words 17:49 ET) | waiting | 0% | 03:40 | — |  |
| 103 | Wave 3 learning, approved: a code floor so opening_drive cannot unlock by accident (LEARN-6/LEARN-2); macd_rsi@base; shadow arms stop25/dte21/floor_ride; the shadow tuning line (with the nightly loop) | waiting | 0% | 03:51 | — |  |
| 112 | Wave 3: adversarial reviews, fix rounds and independent verifiers (money-path group strictest) | waiting | 0% | 04:21 | — |  |
| 137 | Dashboard part 2: the 18 Shadow tab inconsistencies + your UI plan (line 74): research, then build | waiting | 0% | 04:21 | — |  |
| 115 | Wave 3 W3-REVIEW (approved): daily review, ONE run after the close (~17:15; Friday adds the week); a change ledger; a 10-day look-back that never repeats a failed change; the bot writes the day's last snapshots at the close | waiting | 0% | 04:51 | — |  |
| 113 | Wave 3: join, CLAUDE.md entries, full suite, go-live while flat (before Mon 05:45 ET or after Mon 16:05 ET), push to GitHub | waiting | 0% | 06:21 | — |  |
| | **NEXT IN LINE: waits for you (10)** | | | | | |
| 22 | Your action: plug in the laptop (on battery); the restart and the push need it awake | your action | — | — | — | the bot misses the session if the Mac sleeps |
| 23 | Your actions: section C of this file (.env line, nightly loop, ledger backup job, alerts, startup jobs) | your action | — | — | — | I give the exact commands |
| 24 | Your action: rows 42 (uninstall ngrok, cloudflared) and 43 (disable the Antigravity extension) | your action | — | — | — |  |
| 60 | Your action: read the 2027 CPI and jobs-report dates on bls.gov in a browser (the site refuses automated reading); before 10 Dec | your action | — | — | — |  |
| 99 | Your action: a startup job (LaunchAgent) for the model sidecar scripts/llm_shadow.py --serve; it does not restart after a reboot (I give the exact commands) | your action | — | — | — |  |
| 110 | Your answers still needed: section A of this file (lines 47-65) | your word | — | — | — |  |
| 111 | HELD by you (18:28 ET): row 20 $500 cap + $1,000 capital; row 46 R6 vs take-profit; row 49 stale-price Sell; Q12 give-back; Q4 VIX; row 52 the six readings | held | — | — | — |  |
| 116 | PAPER-2 default stop at Webull: ON HOLD by you (3b skipped, 3c set aside) until you pick a level | held | — | — | — |  |
| 124 | Your word, line 66: allow long_term (paper) on the ~16 days before a report when its contract expires after the report? | your word | — | — | — |  |
| 128 | Your words, lines 67-69: shadow loosening blocked (67), daily tuning vs promotion (68), v24 to the shared Postgres (69) | your word | — | — | — |  |
| | **DONE (71): listed in `docs/PLAN-2026-11-20-EVENING-BUILD-DONE.md`** | | | | | |
<!-- LIVE-STATUS:END -->

## A. Answered 19:54:12 ET: "Whatever I told you, yes" = my advice on every line below (47 not now; 52-56 yes; 58-65 defaults)

| # | Question | My advice |
|---|---|---|
| 47 | Let a model write trading rules for the shadow strategies now? | Not now: after the nightly loop is installed and has judged 20 sessions |
| 48 | Only if 47 is "now": weekly, menu choices only, at most 6 open, $0.02 a day, with a random-pick comparison | Yes, later |
| 49b | In daily tuning a model may only add notes; code chooses every step | Yes |
| 50 | (information) A change with no real effect looks "significant" by luck 5% after 1 daily check, 25% after 20 | — |
| 52 | Time limit on the chain read: record one night of timing data first | Yes |
| 53 | Then build the background read (a cycle waits at most W seconds for the chain) | Yes |
| 54 | The wait limit W: 25 s, 20 s or 16 s | 25 s |
| 55 | The same limit on the held read, the watch and the bars, as a second step | Yes |
| 56 | Roll back by a setting (0 = off) | Yes |
| 58 | Row 16: if the fresh price read fails, buy off the normal price as today | Yes (built this way unless you say) |
| 59 | Row 16: one setting with four modes, so a rollback needs no deploy | Yes |
| 60 | Row 19: connection errors do not count as timeouts | Yes |
| 61 | `opening_drive` lock: (a) judged on 30+ trades and refused stays refused; (b) every strategy under 30 trades gets 0 | (a) |
| 62 | A second version mark at the wave-3 go-live | Yes |
| 63 | Do not build the extra order event rows (they would double-count fills) | Agree |
| 64 | The 21-day practice version uses a 14-21-day window | Yes |
| 65 | `floor_ride` built last, cut first if time is short | Yes |

## A2. New questions from the feature research (21 Nov, after 20:00 ET)

| # | Question | My advice |
|---|---|---|
| 66 | R17's "spanning" rule refuses a contract that EXPIRES after a Tesla report, for about 16 trading days before it (30 Dec - 22 Jan for the January report). `long_term` always picks a contract about 28 days out, so it cannot trade on those days. With the same-day sale, it never holds a contract through the report. Allow `long_term` (paper only) on those days? | Yes, as its own change |
| (told) | Renewing R17 alone does not let `long_term` trade around a report: its own 3-day event exit would sell a lot bought that day at the next cycle (about $40-45 of spread each time, up to 10 a day; it already happens before a deliveries report). The build changes it: a lot bought TODAY is not sold early by the 3-day rule while the same-day sale is on; it is still sold the same day at 15:30. Default yes under your words "it have to trade whatever it is" | Building with that default |

## A3. From the cross-check of the whole wave-3 plan (`~/tbot-wt/p21-w3-map-v2.md`: 48 gaps, 7 blocking)

Settled without you (defaults from your earlier words): `long_term` may buy inside the event lead, with the exit fix (line 43); the
`opening_drive` lock is a STORED mark (line 61); the readiness text shows both numbers (line 2); the background read merges only after
one measured session (lines 52-53); daily-review rows are acknowledged from the change ledger, so the bot does not warn about them every
cycle; the close-time snapshot flush is NOT needed (the recorder already writes every cycle; checked again at Monday's close).

| # | Question | My advice |
|---|---|---|
| 67 | Your rule "no trade -> loosen" does nothing today: 8 of the 10 settings the review may loosen are already at their loosest, and what blocks the shadow strategies most (the confidence gate, the spread rule R6, the act bar) is on the review's do-not-touch list because those rules also guard paper. Allow (a) wider ranges for the SHADOW-only settings, (b) a shadow-only "record practice trades below the bar" setting the review may loosen (like the signal desk's existing what-if bar), or (c) accept "no change possible" lines? | (b), then (a) |
| 68 | A strategy whose settings change every day can never prove itself for paper (promotion needs 30 trades over 5 days on ONE version). Accept that the daily tuning blocks promotion to paper while it runs, and the 10-day look-back reads trades across versions with each change marked? | Yes |
| 69 | Wave 3 changes a table key (schema v24). Your yes to the shared Postgres was for wave 2's tables. Send v24 to the shared Postgres too, or hold it back until you say? | Hold until you say |

## A4. Added 21 Nov about 21:10 ET (your question about sudden moves at the open)

Today `long_term` reads its direction from 09:31 ET: a move of 0.15% from the open price is enough for a buy, so a spike in the
first minutes can trigger one. No opening rule exists. These are ideas, not decisions: each gets a research brief first (upstream and
downstream, the recorded opens of past sessions), then comes to you, because it changes paper trading.

| # | Idea | Status |
|---|---|---|
| 70 | Wait N minutes after the open before `long_term` buys (for example until 09:45) | To research, then your word |
| 71 | The move must HOLD (for example stay past 0.15% for several minutes), not just touch the line once | To research, then your word |
| 72 | Use the big-move record (wave 2, PD-2) to measure what `long_term` did after fast moves at the open | Automatic once wave 2 is live (record only) |

## A5. The UI (your words, 21 Nov about 21:15 ET: "once done i have a plan how it need to be enhanced or optimized the ui we can work on it")

| # | Item | Status |
|---|---|---|
| 73 | Shadow tab consistency audit: every number that disagrees, and which wave fixes it | **Done 21:2x ET**: 24 found; 5 fixed by wave 2, 1 by wave 3, 18 not fixed (report `docs/research/shadow-tab-consistency-2026-11-21.md`) |
| 77 | The 18 not fixed (S1, S3, S5-S15, S20-S24): counts that mix refused picks and own trades, 8 unlabelled sample sizes, totals that disagree (three account nets), one strategy under three names, dates and times (UTC, weekend "No signal today", entry vs exit time), wording | Display only: research, then build as dashboard part 2 |
| 74 | Your UI enhancement and optimisation plan | Waiting for you, after the audit; each item then gets research (upstream and downstream) before it is built |
| 75 | A Sell button in the "Current trades" table for each contract (your 19 Nov words) | Waiting: the four Q13 questions, then research |
| 76 | Every-trade view phase 2 (a fifth tab; what-if exits on paper rows) | To research |

## B. Held by you (nothing is done until you say)

Row 20 ($500 a contract, $1,000 capital) · row 46 (the spread check tied to the take-profit) · row 49 (the Sell off an old price) ·
Q12 (a give-back exit) · Q4 (VIX) · row 52 (six readings) · PAPER-2, the default stop at Webull (no level chosen; 3d-3h wait).

## C. Your actions

| # | Action |
|---|---|
| 33 | Plug in the laptop (it was on battery) |
| 34 | Read the 2027 CPI and jobs-report dates on bls.gov before 4 Dec |
| 44 | About 2-4 Jan 2027: read Tesla's deliveries release for the Q4 earnings date (else the bot refuses all trades from 28 Jan) |
| 35 | Install the nightly learning loop (two commands I give you) |
| 36 | Startup jobs for the model sidecar, the board and the data monitor |
| 37 | A scheduled backup copy of the ledger |
| 38 | An alerts webhook |
| 39 | The `.env` line `TBOT_STANDBY_PYTH=0` |
| 40 | Uninstall ngrok and cloudflared, revoke their token |
| 41 | Turn off the Antigravity extension |
| 42 | Decide the known risks: login after a reboot, the firewall, news sources' terms |

## D. Decided today and being built (wave 3, after wave 2 is live)

- Paper (`long_term`): row 16 fresh-quote buy + one re-send; row 17 rules before the pick (recorded only first); row 18 no call
  while a put is held and the reverse; row 19 held read through a timeout pause; R17's same-day exception for every Tesla report
  (sold the same day; no buy on report day from 14:00 until the report; real money stays blocked).
- Learning: the `opening_drive` lock; practice versions of `long_term` and a MACD/RSI baseline (need the nightly loop, line 35).
- Daily review: you say "run the checks" at the end of the day; one run after the close (Friday adds the week); it reads the last
  10 trading days and every earlier change first; it never repeats a failed change; a shadow strategy with no trade gets its
  most-blocking rule loosened one step; a shadow strategy is never stopped; paper changes come to you. Rules:
  `docs/rules-daily/README.md`.
- Calendar (W3-CAL, built, in review): Tesla Q1 2027 rows, the January step, expiry-day labels, the merger guard test.
- Small fixes: text escaping on three panels, a negative age text, the data-folder fallback in four modules, the Postgres redial
  pause, a proper key for two lots in one cycle, the readiness text shows $2,000.

## E. Tonight

Wave 2 joins, then the CLAUDE.md entries, the full test suite, the go-live while flat, and the push to GitHub (your words 17:49 ET).
Decided for it: wave 2's tables go to the shared Postgres (line 1); MACD/RSI's RSI low 45 -> 44.3 (line 12).
