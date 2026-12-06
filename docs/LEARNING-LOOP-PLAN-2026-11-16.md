# Learning-loop plan for the TSLA options bot — 17 Nov 2026

## Live status (refreshed every minute; task rows updated on each change)

Snapshot of the working plan taken 2026-11-17 09:00 ET. The working copy (with a status line refreshed every minute) is `~/.claude/plans/https-github-com-tauricresearch-tradinga-stateful-zephyr.md`; the feature validation board is `docs/LEARNING-LOOP-VALIDATION-2026-11-17.md` (local, refreshed every 20 minutes).

**Operator, 17 Nov 2026 about 00:35 ET:** "Remove it from the planning mode. You can start
implementation once everything is done. So you have until 9 AM, I mean 9:15 AM to
complete everything. So plan accordingly and complete it. If you want to work in
parallel, you can do it, if consider a feature. If two features are independent of each
other, then you can do it in parallel by creating parallel work branches and creating an
intelligently merging it. If it is dependent, then you understand, right? Combine to one
feature and work on it."

**What can be finished by 09:15 ET, said plainly:** not the whole plan. It has about 40
tasks, several need the chain repaired or a decision first, and every merge needs review,
a verifier and the full suite. Tonight's target is the foundation that does not touch the
running bot (wave 1 below), and as much of wave 2 as passes every check. Anything the bot
loads waits for his OK (his merge rule, 00:28 ET), so none of it is merged tonight.

### Night summary (written 17 Nov 2026 about 08:30 ET; read with the task rows below)

| Area | Result |
|---|---|
| On `base_tsla` (the live checkout) | G0 research docs, G1 rules core, G2 statistics, G3 replay-engine fixes, G4 data cache, G5 chain measuring script, G6 live exit rules from a frozen config. Three fast-forwards (04:52, 05:06, 06:23 ET), each after a full suite on that exact commit; the last one 17,549 passed, 0 failed |
| Waiting to merge | G7 interpreter, session replay with carried lots, controls, decision parity (verified; full suite 4 running on 27036490); its follow-up f4c5bc25 (control limit test, empty bar file, late-session label) needs one more suite |
| Live bot | Restarted by its LaunchAgent at 06:00:03 ET on the merged code; no errors; both `long_term` puts held. Nothing the bot loads was changed by any merge (merge-safety check SAFE every time) |
| Review findings fixed tonight | 62 blocking findings: 49 in the three plan-review rounds (18, 13, 18) and 13 in the code reviews and verifications (G2 1, G1 5 + 1 from its verifier, G7 6). Every code fix is proven by a test that fails with the defect put back |
| What it does for you today | Nothing visible in the bot's trading yet: tonight's work is the learning loop's foundation. The new command `scripts/rule_loop.py` validates and registers custom rules, and `replay` / `parity` replay a rule on a recorded session |
| Not built (next waves) | Nightly runner and stage gates (T3.1-T3.4), the dashboard panel and red alert (T3.5), the Apply gate (T3.6), the AI proposer and council loop (T4.x), the automatic pause and switch (T5.6), the chain repair in the bot (R4, needs your OK and a flat book for R3), `signal_desk@base` and the MACD-cross count (deferred, stated) |
| Today, market hours | Webull data-quality monitor records every minute 09:28-16:06; checkpoints 09:47, 10:33, 12:03, 14:03 and a verdict at 16:08 |

| # | Step (tonight) | Status | Started (ET) | ETA (ET) | Note |
|---|---|---|---|---|---|
| 1 | Round 3 statistics review (c) | done | 00:13 | 00:40 | 6 blocking, all in Phases 3 and 5 (not built tonight); registered in section 11 |
| 2 | Decisions P24-P26 (pause rule, trial run, alert style) | done | 00:40 | 00:40 | recorded in section 5 |
| 3 | Draft 5 (fold the round 3 registers into sections 3-6) and round 4 | to do | — | after wave 1 | Phase 3/5 text only; wave 1 tasks were reviewed clean of blockers in rounds 2-3 and follow the registers |
| 4 | S skeleton: empty `rules/` package + boundary-test exemption | **done** | 00:41 | 00:44 | commit 4a617155 on `ll/int`; guard mutation-checked |
| 5 | Baseline full suite on `ll/int` (skeleton) | **done** | 00:46 | 03:37 | 16,400 passed, 2 failed, 21 skipped, 6 xfailed (2 h 48 min at load 15-36). Both failures are timing bounds under load, in areas the skeleton cannot touch: `test_research_daily.py::test_the_research_report_was_served_with_no_age` (also fails at the base commit) and `test_the_chain_router_vouched_for_what_it_never_compared.py::test_one_slow_partner_let_the_cross_check_ask_the_next_one_too` (0.14 s against a 0.10 s bound; passes 3 of 3 alone). Merge rule from here: a staging suite may fail only these two, and each must pass when re-run alone |
| 6 | G0 docs: T0.3 research, dead-family list, ledger | **merged into `ll/int`** | 00:45 | 01:02 | 17 reports in `docs/research/money-research-2026-11-16.md` (commit 4754b218, merge d0a65a2f); the ledger's Wave 8 and `dead-families.json` written to the local-only `docs/audit/research/` (git-ignored on purpose); old ledger kept at `~/tbot-wt/LEDGER-before-wave8.md.bak` |
| 7 | G1 rules core: T1.0, T1.1, T1.2 | building | 00:45 | — | worktree `~/tbot-wt/g1` |
| 8 | G2 statistics: T1.6 | building | 00:45 | — | worktree `~/tbot-wt/g2` |
| 9 | G3 replay-engine fixes: T1.4 part A | building | 00:45 | — | worktree `~/tbot-wt/g3`; not loaded by the bot |
| 10 | G4 data cache: T2.1 | built, in review | 00:45 | 01:31 | 371 targeted tests pass; 22 of 22 mutations caught; not loaded by the bot |
| 10a | G6 live exit rules from a frozen config + drift test (T1.4 part B, first piece) | building | 01:32 | — | worktree `~/tbot-wt/g6`; independent of the other groups |
| 11 | G5 chain repair: R1 (read-only), R2 (script option) | building | 00:45 | — | worktree `~/tbot-wt/g5`; R3 waits (two lots open) |
| 12 | Each group: adversarial review → fix → independent verifier | running | 01:27 | — | at 02:23 ET: G5 fixed (3 survivors caught) → verifying; G3 fixed (7 survivors caught) → verifying; G2 reviewed MERGE AFTER FIXES → fixing; G4 reviewed MERGE AFTER FIXES → fixing; G6 built → in review; G1 still building. No review found a blocking defect in source code |
| 12a | Validation board (🟢 / 🔴 / 🟠), re-checked every 20 min, open in VS Code | running | 01:27 | — | `docs/LEARNING-LOOP-VALIDATION-2026-11-17.md` (main checkout, not committed); live app L1-L4 🟢 at 01:27 |
| 12b | Market-hours authorisation recorded | done | 01:25 | — | `docs/BUILD-STATUS.md`, "In-session authorisations": full speed for learning-loop work; bot-loaded changes still wait for the operator |
| 13 | Integration: merge verified groups into `ll/int` one at a time; full suite on the head; fast-forward `base_tsla` | to do | — | batch 1 before 05:45 | none 05:45-06:15 ET; last merge 09:00 ET |
| 13a | Staging branch `ll/stage` (merges land here; full suites run on pinned commits) | running | 02:42 | — | G3 merged (2a4bc828, 230 tests pass after merge); G5 merged (f60852fd); G6 merged (360f9ee9, 87 tests pass after merge) |
| 13b | Full suite 1 on pinned staging 360f9ee9 (G0, G3, G5, G6) | **done → `base_tsla` fast-forwarded to 360f9ee9 at 04:52 ET** | 03:05 | 04:50 | 16,548 passed, 1 failed (`test_research_daily.py::test_the_research_report_was_served_with_no_age`: a timing bound; passes 2 of 3 alone on this commit, fails 1 of 2 on the untouched base a90263d6; tonight's diff touches neither the test nor its module). Bot, API and sidecar modules import cleanly from the main checkout; nothing the bot loads changed. The 06:00 restart boots this commit |
| 13e | Full suite 3 on pinned staging 2c9704a8 (adds G1) | **done → `base_tsla` fast-forwarded to 2c9704a8 at 06:23 ET** | 04:54 | 06:22 | **17,549 passed, 0 failed**, exit 0. Bot, API, sidecar import cleanly. The rule CLI from the main checkout validates the seed rules against the real settings cache and dead-family list and writes nothing |
| 14b | G7 fix round done (head 27036490) → independent verifier (stronger model) + full suite 4 on the pinned head | running | 07:21 | about 08:50 | parity re-run on entry days: 11 of 12 comparable, all 11 same direction and contract (#11 has no entry stamp). Deferred and said: `signal_desk@base` copy and the MACD-cross hit-rate count |
| 14a | G7 review (stronger model): DO NOT MERGE, 6 blocking → fix round | done | 06:24 | 07:20 | the parity report used the trip's close date for overnight entries (true result: 11 of 12 comparable); rerun could drop carried lots; one rule's stale lot degraded another's; a back-dated close at an old bid; an unreadable bar file did not fail the run; two weak tests |
| 13c | Full suite 2 on pinned staging 1ab571b9 (G0, G2, G3, G4, G5, G6 — all verified) | **done → `base_tsla` fast-forwarded to 1ab571b9 at 05:06 ET** | 03:28 | 05:05 | 16,916 passed, 2 failed, both timing bounds under load in code tonight did not change: the research-daily test above, and `test_an_unknown_greek_is_not_a_confident_zero.py::test_the_solved_book_is_not_slower_for_carrying_a_vega` (a speed ratio of `compute.greeks`; passes 3 of 3 alone). Bot, API and sidecar import cleanly |
| 13d | G1 rules core: review said DO NOT MERGE (5 blocking) → fix round | running | 03:21 | — | goes in batch 2 (after 06:15) with G7 |
| 14 | Wave 2, G7: interpreter, features, adapters, session loop with carried lots, controls, decision parity | built → in review (stronger model) | 02:51 | 05:45 | head ea0bbe57; 668 targeted tests pass; real-data replays of 28-29 Oct and 4 Nov; decision parity: 7 of 12 real long_term entries comparable, all 7 same direction and contract, 5 have no recorded snapshot at the entry (report `~/tbot-wt/reports/decision-parity-long-term.md`, "wiring check, n=12, not evidence") |
| 15 | Boot check after the 06:00 restart | **done: healthy** | 06:07 | 06:08 | New PID 31724 started 06:00:03 ET on HEAD `1ab571b9` (all merged groups); 0 Traceback / ImportError in the log since 06:00; config, exit ladder, R17 same-day and venue (Webull paper sandbox) lines as usual; 68 cycle lines; both `long_term` puts still held (TSLA261204P00360000, TSLA261204P00350000 via `/api/data/positions`); GET / is 200. "No mark for the two puts" at 06:01 is expected before the open (no session chain) |
| 16 | Pre-open check | scheduled | — | 09:07 | bot, HEAD, Webull health before the open |
| 17 | All building stops | — | — | 09:15 | market opens 09:30 |
| 18 | Webull data-quality monitor (read-only, every minute 09:28-16:06) | waiting for 09:28 | 00:58 | — | `~/tbot-wt/webull_quality_monitor.py`; CSV in `~/tbot-wt/webull-quality/` |
| 19 | Market checkpoints (read-only summaries into `docs/audit/research/webull-data-quality-2026-11-17.md`) | scheduled | — | 09:47, 10:33, 12:03, 14:03 | chain minutes, refusals, timeouts, requests a minute |
| 20 | End-of-session verdict on Webull data quality; next wave | scheduled | — | 16:08 | building resumes after 16:00 |

**Draft 4. Plan only.** Nothing in this file is built. No code, setting or live process
was changed while it was written. Draft 4 applies review round 2 (13 blocking, 59
should-fix, 28 notes) and the operator's decisions of 16-17 Nov (section 5). It
supersedes `docs/SHADOW-FIRST-PLAN-2026-11-16.md` where they differ.

## 0. Read this first

| Question | Answer | Kind of statement |
|---|---|---|
| Will this make constant profit? | **Not supported by evidence.** No rule tested so far makes money after costs. | Measured (F1-F5) |
| Chance that a durable profitable rule exists in this scope | **About 3-5% (range 1-8%).** | Opinion, kind S (the true mean is above zero); the prior decides it |
| What the loop can find | **Only very large edges:** a Sharpe of 0.2-0.3 a session (3-5 a year). For a one-lot `long_term`-type rule: about $80-120 a session for an even chance of finding it, $110-175 for an 80% chance. Double that if lots stack. A smaller edge will probably be missed. | Simulated (section 6); the dollars depend on the spread estimate |
| Most likely result by 31 Dec 2027 | **No rule proposed for promotion: about 92-98%.** That result does not prove there is no edge. | Opinion (section 6) |
| What a real edge looks like | Even a real edge of Sharpe 0.2 loses about 1 week in 3 and 1 month in 5. Steady profit is not what a real edge looks like. | Simulated |
| What the loop depends on | **The option-chain repair (Phase R).** Only **11** recorded sessions have ever reached 90% coverage (28 Sep-29 Oct); **none since 29 Oct**. Until the repair works, almost every session is "degraded": its virtual trades are shown, labelled "not counted". | Measured (section 2, F4) |
| What you see each evening | A new panel: for each rule and control, virtual trades and net, or the named reason for none; retirements; the mistake report; the council's question and answer. **The existing shadow-strategy boxes do not change and will still show no trades.** | Design |
| What "keeps learning" means in 2027 | Retirements, mistake reports, new watched rules, council suggestions. A rule made or changed after about 10 Aug 2027 cannot be judged before 31 Dec 2027. | Computed (section 6) |
| Paper trading | No loop code runs in the trading cycle. Nine tasks change what the bot loads; each is listed in section 3 and needs a review. Two of them act by themselves after the close, by your decisions P16-P17: an automatic pause and an automatic switch (T5.6). | Design |

## 1. Context

The operator asked (16 Nov 2026): find why the bot does not make money; say what must be
enhanced; build a **learning loop** that tries rules, learns from its mistakes and keeps
updating **custom rules**; keep paper trading stable and test everything in shadow first;
entries whenever a rule finds one, intelligent exits from measured values; profit as the
measure; an LLM council that says how to enhance a strategy that does not trade and asks
again the next day; a daily report; all four strategies covered.

His decisions (verbatim in section 5): TSLA single-leg long options only; bought data
inside the $100 guard ($33.00 counted, $67.00 left); rules from him, Claude and an AI
model; paper never changed directly — **except** the automatic switch and pause he chose
on 16-17 Nov (P16-P17) and the dashboard alert (P18).

Research behind the plan: six research reports, two design reports, three reviews of the
earlier plan, and two review rounds of this plan (six reviews). The reports exist only in
the session transcript until T0.3 writes them into the repo.

## 2. Findings that shape the plan

| # | Finding | Evidence |
|---|---|---|
| F1 | No measured direction skill at the size needed. | About 40 ideas tested on 8 years of TSLA minute data (2,014 sessions) and bought option quotes; no survivor. `docs/audit/research/LEDGER-what-has-been-tried.md` lines 20-30, 163, 198-208. |
| F2 | The instrument costs more than the best signal earns. | A random-time TSLA option buyer loses about $4.58 a trade at the $250 cost cap (more at `long_term` size, average $828). A cheap contract needs a 10-16 bp stock move to break even; the best reading (`macd_cross`, 56 of 93 = 60.2%) averages +5.3 bp. |
| F3 | The real profit is narrow. | `trade_postmortem`: 79 Webull paper trades, +$1,149.80 (plus one simulator trade, -$65.08). All of it is 12 `long_term` trades (+$1,608.37) in 7 sessions of a rally; 4 of the 12 were held overnight. Without the best five trades: -$354.52. |
| F4 | Infrastructure blocks learning; it did not cause the losses. | Recorded `webull_chain` sessions with 90% or more of 390 minutes: 11 (28, 29, 30 Sep; 1, 5, 8, 13, 14, 19, 28, 29 Oct); none since. Days with real `long_term` trades (4-12 Nov): 8-79%. `opening_drive` lost -$693.12 on 62 Webull trades before the outage. |
| F5 | Published studies agree. | Retail single-leg short-dated option buying loses mostly to costs; intraday technical rules fail honest testing; long options earn intraday and lose overnight. |
| F6 | Small samples cannot prove an edge. | 55% wins at equal sizes with 80% power: about 620 trades (one-sided) to 780 (two-sided). With 30 trades: 20 wins (one-sided) or 21 (two-sided). About 7 settings on 2 years at a yearly Sharpe of 1.0 (Bailey's exact formula; the repo's `minimum_backtest_length` gives about 3). |
| F7 | The loop's parts exist but nothing connects them. | The research replay engine with the live exit function (`research/intraday_exit_replay.py`), the recorded option book and bar book, the trial counter (86 trials), a nightly runner that never ran. No rule file an operator can edit. |
| F8 | More option history is cheap; disk is the tighter limit. | OPRA `cbbo-1m`: $0.35 counted and about 225 MB a full-chain 2026 session; $0.26-0.30 for 2023-24. 33 GiB free. Bought quotes carry no open interest, implied volatility or delta. |
| F9 | Chance of a durable profitable rule here: **about 3-5% (range 1-8%)**, opinion, kind S. | Ledger: overall 3% (1-7); long premium 5-8%. |

Consequence: the loop cannot create an edge. Its job is to search honestly, reject almost
everything, protect paper trading, and say early and clearly when an idea is dead.

## 3. Task table (everything to implement, line by line)

"Bot loads?" = does the task change code or settings the running bot (`tbot --serve`,
which also serves the dashboard) loads?

| ID | Task | Feature | Bot loads? | Needs | Done when |
|---|---|---|---|---|---|
| **Phase 0 — records and safety (no code)** |
| T0.1 | Plan into the repo; correct the wrong times in the old plan | Docs | No | — | Files written; times read from the clock |
| T0.2 | Back up the live database with the backup API | Safety | No | — | Integrity check passes |
| T0.3 | Research and all six reviews into the repo; ledger update; dead-family list | Docs | No | — | Saved; list is machine-readable |
| T0.4 | Record the decisions P1-P23 in the operator's words | Docs | No | Operator | Each written |
| T0.5 | Save the standing instructions to memory | Docs | No | — | Entries exist |
| T0.6 | Confirm the auto-merge pause file stays in place | Safety | No | — | Checked before each build session |
| **Phase R — option-chain repair (critical path)** |
| R1 | Read-only search for a local cause of the slow fetch | Data | No | — | Cause named or ruled out |
| R2 | Concurrency option in the measuring script | Data | No | P3 | Option exists with a test |
| R3 | Measured run | Data | **Yes (shares the bot's request limit)** | P3, P4 or a flat book, R2 | No rate-limit error; times recorded |
| R4 | Three parallel batches, one counted retry | Data | **Yes (paper path)** | P3, clean R3 | 90% coverage on at least 8 of 10 consecutive sessions |
| **Phase 1 — custom rules and the replay engine** |
| T1.0 | Isolation tests, written and run first | Safety | No | — | Tests fail on a planted bad import; pass on the empty package |
| T1.1 | Rule file format, vocabulary, validator | Custom rules | No | T0.3 | Valid rule accepted; bad one refused with a reason |
| T1.2 | Store, log, trial count, commands, the operator's workflow | Custom rules | No | T1.1 | Hashes; count never falls; `validate` answers |
| T1.3 | Interpreter, features, per-base pickers | Custom rules | No | T1.1 | One evaluator serves every replay |
| T1.4 | Replay engine: own-book session loop, carried lots, exit and risk fixes | Backtest | No | T1.3, T1.0 | Decision parity on the 12 real entries |
| T1.5 | Controls: matched random arms; copies of the four strategies | Backtest | No | T1.4 | Controls replay on every session |
| T1.6 | Statistics module and canary | Learning loop | No | — | Parity with existing helpers; canary passes |
| **Phase 2 — data** |
| T2.1 | Cache groundwork: compression, disk floor, per-session identity | Data | No | — | Compressed session reads back equal; purchase under the floor refused |
| T2.2 | Free estimates for three request forms; terms | Data | No | P2 | Three numbers shown to the operator |
| T2.3 | Pre-registration: rules, tests, lists A, B, C hashed | Protocol | No | T1.1, T2.2 | Hash recorded before any purchase row |
| T2.4 | Purchases, in order, inside the guard | Data | No | P2, T2.1, T2.3 | On disk; spend rows settled |
| T2.5 | Cost surface | Measurement | No | T1.4, T2.4 | One table |
| T2.6 | History screen | Backtest | No | T1.4-T1.6, T2.4 | Result with the smallest effect it could detect |
| **Phase 3 — the nightly learning loop** |
| T3.1 | Nightly replay, frozen input, carried lots, exit value record | Shadow | No | T1.4, T1.5 | Each night: lots and net, or the reason for none |
| T3.2 | Stage gates S0-S7 and the loop's database | Learning loop | No | T1.2, T1.6, T3.1, T2.1, T2.4 | A rule moves through the stages with a stored reason |
| T3.3 | Learn-from-mistakes analyser (monthly) | Learning loop | No | T3.1, T3.2 | A finding fitted and confirmed on different sessions |
| T3.4 | Nightly runner: its own LaunchAgent | Learning loop | No | P10, T3.2 | Runs after the close; a missing run shows as stale |
| T3.5 | Report, read-only panel, failure alert | Visibility | **Yes (GET only)** | T3.2 | Panel and alert shown; lock tests pass |
| T3.6 | Apply gate | Boundary | **Yes (restricts only)** | P5, T3.2 | Apply refuses without an approved pass; five tests updated |
| T3.7 | First rules | Custom rules | No | T1.5, T3.2 | Each has a stated reason and a kill rule |
| T3.8 | Tier drift check | Data quality | No | T1.4, T2.4 | Difference reported, or "insufficient" |
| **Phase 4 — models (sidecar)** |
| T4.1 | AI rule proposer, weekly | Learning loop | Sidecar | P7, T1.2, T3.4 | It cannot write a number; a bad file becomes a review row |
| T4.2 | Council "why did it not trade", daily | LLM council | Sidecar; **Yes (GET only)** for its panel | P7, P20, T3.1, T3.5 | Tonight's brief carries last night's suggestion and what changed |
| **Phase 5 — paper side (each on the operator's word, full money-path review)** |
| T5.1 | Paper `long_term` while the chain fails | Paper | **Yes (a setting)** | P4 | His choice applied |
| T5.2 | Broken shadow parts | Shadow | **Yes** | Each approved | VRP gate called; review fallback; dead modules decided |
| T5.3 | Other paper-side items | Paper | **Yes** | Each approved | Listed in section 4 |
| T5.4 | Promotion path for a rule with no `paper_setting`; demotion | Paper | **Yes** | First S6 pass | Designed only then |
| T5.5 | Merge and restart check | Operations | **Yes** | P9 | His choice applied |
| T5.6 | Automatic pause and automatic switch | Paper | **Yes (writes paper settings by itself)** | P16-P18, T3.2, T3.5, T1.6 | Each behaviour proved by a test named after the mistake |

## 4. Detailed description of each task

### Phase 0

**T0.1 Plan into the repo.** Copy this plan to `docs/LEARNING-LOOP-PLAN-2026-11-16.md`.
Add a first line to `docs/SHADOW-FIRST-PLAN-2026-11-16.md` pointing to it. In that
file's change log, replace the evening times ("about 23:00" to "00:40"), which were not
read from the clock, with "16 Nov, evening" in order.

**T0.2 Backup.** The live database is in WAL mode. Use `research_daily.snapshot_ledger`
(`src/tbot/research/research_daily.py:268`, backup API on a read-only connection), then
`PRAGMA integrity_check`. Compare row counts only for tables not written since the copy.
The real database is `~/.trading-bot/tbot.sqlite3` (`ledger.sqlite3` is empty).

**T0.3 Research into the repo.**
- Write the six research reports, two design reports and the six plan reviews to
  `docs/research/money-research-2026-11-16.md`, copied from the session transcript
  (`~/.claude/projects/.../bac5f3c9-f843-4f92-9562-e6d5652e3ae0.jsonl`), not rewritten.
- Update `docs/audit/research/LEDGER-what-has-been-tried.md` (it stops at 29 Oct).
- Write the **dead-family list** as JSON beside the ledger. Dead until a new data tier or
  a `stated_reason`: direction filters on the tape; every MACD/RSI threshold form;
  price-bar regime classifiers; realised-volatility regime; time of day alone;
  longer-dated, in-the-money and vertical structures; passive limit orders;
  `opening_drive` on longer contracts; exit tuning on the current entries.

**T0.4 Decisions.** Write P1-P23 with the operator's words copied from the transcript.

**T0.5 Memory.** Paper is never changed directly, except P16-P17; shadow first; evidence
before a plan; everything discussed goes into the plan; the scope decisions; the $100
guard; read the clock before writing a time.

**T0.6 Auto-merge pause.** A process (`auto_merge.py`, PID 85940 on 17 Nov, running for
44 days) can merge finished work into `base_tsla`. The file `auto_merge.pause` (present
since 4 Oct) holds it. It stays in place while this plan is built; each build session
starts by checking it. Stopping the process is the operator's decision.

### Phase R — option-chain repair (critical path)

The nightly judges a session only when the recorded book covers it, so the repair decides
whether the loop judges anything.

- **R1 (read-only).** Look for a local cause. Lead: the held-position watch made 102
  option requests in session on 16 Nov and none on 13 Nov.
- **R2.** Concurrency option in `scripts/measure_webull_chain.py`.
- **R3 (measured run; touches the bot).** The script uses the bot's own request ledger
  (`~/.trading-bot/webull-rate`, `webull_chain.py:487-499`), so each of its requests is
  one the bot cannot make. It runs only when the paper ledger and the venue both show no
  open lot, or while option B of P4 is in force. In session it needs a named
  authorisation recorded in `docs/BUILD-STATUS.md`. It stops at the first cycle in which
  the bot's own chain request count drops.
- **R4 (paper path).** Three parallel batches and one retry in `webull_chain.py:_ask`
  (lines 2293-2340; `BUDGET_S = 10.0` at line 170). Risks named: the breaker opens after
  3 failures (`webull_chain.py:201`), so three batches failing together open it in one
  cycle (900 s with no option book); retries spend the same 60-a-minute window, which
  has no margin; the limiter and its ledger must be safe under threads (the vendor SDK's
  thread safety is not verified). Required: retries counted in the window; ledger writes
  serialised; a module constant to set concurrency back to 1, as the rollback.
  Modelled recovery 92-95% of lost cycles (a model, not a measurement).

### Phase 1 — custom rules and the replay engine

Layout: `src/tbot/shadow_learning/rules/` (schema, vocabulary, features, interpreter,
store, intake, stats) and `src/tbot/shadow_learning/rules/research/` (every module that
imports `intraday_exit_replay`, `opra_cache` or `opra_symbols`: a guard test,
`tests/test_intraday_exit_replay.py:1551`, fails such an import outside a directory named
`research`). One script: `scripts/rule_loop.py`. Nothing in `tbot.app` or `tbot.engine`
imports the package.

**T1.0 Isolation tests (first).**
- Fresh interpreter: importing every module of the package loads no `tbot.engine`,
  `tbot.app`, `tbot.capital`, `tbot.storage.config_sync` and no broker module other than
  `tbot.broker.base` and `tbot.broker.fees` (checked on `sys.modules`, as
  `tests/research/test_replay_tier.py` does; a static walk reaches `tbot.engine` through
  storage modules and is not the test).
- `tbot.app`, `tbot.engine` and `tbot.web` import no module of the package (static).
- A nightly run on fixtures opens no socket, changes no byte of a fixture live database,
  and writes only its three locations.
- The nightly refuses to start in its forbidden hours.
- No `src` module imports `tbot.research.replay_tier` or names it as a string
  (`tests/research/test_replay_tier.py:746`).

**T1.1 Rule file, vocabulary, validator.** A rule is one JSON file.

| Block | Fields |
|---|---|
| header | `rule_id`, `version`, `parent`, `origin` (operator, claude, model, learner, council), `hypothesis`, `stated_reason` (required for a dead family), `status_wanted` (candidate or observed), `operator_words` (his words, verbatim, for `origin: operator`), `paper_setting` (optional `{key, value}`: the one settings change that makes the coded paper strategy equal this rule) |
| entry | `base` (`none`, `clock`, `opening_drive`, `macd_rsi`, `long_term`, `signal_desk:momentum`, `signal_desk:mean_reversion`, `signal_desk:macd_cross`), `direction`, time window, up to 3 conditions `{feature, op, value}` |
| instrument | side, days-to-expiry band, delta band, cost cap per contract, largest spread share |
| exit | `stop_fraction` (required), longest hold, overnight yes or no, up to 3 of trend turn, give-back, decay budget, target; how many must agree; `on_target`: `sell` or `hold_while(<condition>)` |
| risk | largest number of open lots, entries a day, cool-off minutes |
| frozen_config | written by the validator: the whole resolved config at registration (see below) |

- No field exists for a price, a quantity, a contract or capital.
- A rule with origin `model` or `council` has no instrument and no risk block; code fills
  them from the base's values.
- `signal_desk:conviction` and `signal_desk:negative_gamma` are refused: they need news
  and gamma readings the bot does not record.
- **frozen_config** = DEFAULTS + `~/.trading-bot/config_cache.json` + the `TBOT_*` values
  of the bot's LaunchAgent (no secrets), stored with its source. The interpreter reads it
  through a read-only mapping that raises on a missing key. It is passed to every
  function and to `ReplayConfig(..., live=frozen)` directly (never `from_live_config`,
  which falls back to the current config). It carries `profile` (a missing profile reads
  as prod and refuses: `compute/money_gate.py:55`), `learning_mode` and `dry_run`.
- Canonical form and hash: own code (sorted keys, no NaN, its own duplicate-key refusal).
  The hash covers entry, instrument, exit, risk and frozen_config.
- Vocabulary: each feature has a source, a grid, a default, and where it can be computed
  (bars only, or bars and book). From existing code: 5-minute RSI, MACD histogram and
  slope, ADX (`shadow_learning/compute/macd_rsi.py:read_five`, :423); momentum regime
  (`compute/regime.py:read_regime`, :234); implied volatility and delta from the book,
  or computed for bought data (`compute/greeks.py`: `implied_vol` :244, `bs_delta` :115).
  New: move from the open, minute of day, position in the session range, spot against
  session VWAP. No feature reads a forming bar. **Adding a feature** is a code task (its
  source, grid and test); a new vocabulary version counts as a trial.
- Validator (`validate_rule`), modelled on `validate_proposal`
  (`shadow_learning/learning/model_proposed_books.py:119`): it returns a rule or a
  refusal with the reason; it never clamps. A `paper_setting` must sit inside
  `storage/config_table.BOUNDS` (numeric) or pass the type check (bool or text).

**T1.2 Store, log, trial count, commands, workflow.**
- Files: `~/.trading-bot/rules/inbox/`, immutable `registered/<rule_id>.v<N>.<hash>.json`,
  append-only `registry_log.jsonl`; seeds in the repo under `rules/seed/`. Temp file and
  rename on write; re-validation on every read.
- Trial count = the 86 rows of `~/.trading-bot/trials.json` (read only; the bot writes
  it) + the loop's own count file + one line per ledger idea not already counted. It
  never resets.
- Caps (P12): 7 candidates at a time; 20 observed; **14 judgements in the period by any
  route** (section 6). At a full cap, a registration is refused with the reason.
- Commands: `new <name>` (template), `validate <file>`, `try <file>` (replays on recorded
  days; labelled "seen data, not evidence"; counts as a trial; refused 09:20-16:05 ET),
  `register <file>`, `status`, `approve <rule> --words "..."` (T3.6).
- **The operator's workflow (P22).** He states the idea in words. Claude drafts the file
  with `origin: operator` and his words copied exactly into `operator_words`, runs
  `validate` and `try`, and reads the result back to him in plain words. He runs
  `register` himself. Agents never run `register` for an operator rule and never run `approve`.

**T1.3 Interpreter, features, pickers.** One evaluator for every replay.

| Base | Entry reading | Contract picker | Exit decision | Status |
|---|---|---|---|---|
| `long_term` | `read_direction(series, now, config, venue_is_remote)` (`paper_trading/compute/long_term.py:253`) | `pick_contract` (:397) per rule book (`held`, `cooled_off` differ per book) | `long_term_exits.decide` (`paper_trading/risk/long_term_exits.py:121`) through the ladder's new decision parameter; `next_event_date` from `research/event_calendar.py` | As live, except the named gaps |
| `opening_drive` | `read_drive(now=, series=, config=, drive_log=None)` (`shadow_learning/compute/opening_drive.py:1157`); 28-minute window; the risk block reimplements the fire log's per-day block | `select_contract` (`compute/contract_selection.py:752`) with the drive reading, `vols=None`, `offered=None` | `should_exit` (`risk/exits.py:2096`) with `exit_rules_from_config` | Not as live: no repricing, no volatility surface, confidence gate dropped |
| `macd_rsi` | `evaluate_bars(one_minute, profile_from_config(frozen), now)` (`macd_rsi.py:553`, :242) | `select_contract` with a synthetic `DriveReading`, as `app.py:7130` does | `should_exit` plus the MACD/RSI exit reading (`exit_reading`, :687) passed through | Not as live: no repricing |
| `signal_desk:*` (3 signals) | `lab_signals.momentum`, `mean_reversion`, `macd_cross` (`shadow_learning/research/lab_signals.py:193-325`) on a view built with chart and accuracy only | The picker the live desk uses, if it needs only the book; else `select_contract` with a synthetic reading, labelled | `should_exit` | Not as live: accuracy is a declared divergence. If a view cannot be built from bars alone, observed only |
| `none`, `clock` | The rule's own conditions | `pick_contract` with a profile built from the instrument block (side, DTE band, delta band, cost cap, spread cap) | `should_exit` with the exit block mapped onto `exit_rules_from_config`; trend turn from `donchian_trend_verdict`; give-back from `risk/exit_arms.giveback_step` | — |

- `venue_is_remote`: the value the live call site passes for the paper venue; the builder
  reads the call in `app.py` and records it as a declared constant (the two round-2
  reviewers disagreed, False against True).
- **Shared entry reading only.** Rules with the same base share the entry reading; the
  picker, risk block and virtual book are per rule.
- **`long_term` guard test** (`tests/test_long_term_cannot_read_a_shadow_strategys_decision.py`):
  calls into `long_term` code sit in one function whose arguments come only from
  `long_term` readings, the frozen config and plain lot values. No local, attribute or
  helper there is named with `opening_drive`, `macd_rsi`, `signal_desk`, `strategy_lab`,
  `signals` or `lab`; no helper is named with `long_term` unless its arguments are clean.
  `on_target: hold_while(...)` computes its condition apart and combines the verdicts in
  interpreter code. Precedent for calling `decide` with a hypothetical config:
  `learning/parameter_candidates.py:69-73`.
- One table per base, kept with the code: each live gate marked replayed, dropped or
  approximated (earned confidence, capability ceiling, kill switch, drawdown gate,
  cooling-off, losing-streak halt, R14 buying power, accuracy).

**T1.4 Replay engine** (`rules/research/replay.py`, `snapshots.py`, `bought.py`).
- **Reuses** `ExitLadder` (`intraday_exit_replay.py:507`), `_ReplayBook` (:1172),
  `_risk_verdict` (:1276), `round_trip_fees`, `ReplayTrade` (tests already import these
  private names). **Writes a third session loop**: own-book snapshots, rule-driven
  entries, lots carried night to night. `Backtester` is not used (a guard forbids a
  caller: `tests/test_run_option_backtest_script.py:123`).
- **ExitLadder changes (additive):** a `decide_fn` parameter (for `long_term`); pass
  `printed_bid`, `quote_age_s`, `peak_bid`, the give-back step and the MACD/RSI verdict
  to `should_exit` (today the quick-profit, give-back, MACD/RSI and loser-cut rungs never
  act in the replay). Existing tests stay unchanged.
- **`exit_rules_from_config`** in the package: a copy of the live construction at
  `app.py:11243`, with a test that compares its output with the live one on the same
  config (drift check). Until it exists, every `@base` control is labelled "exit ladder
  not as live".
- **Risk rules:** `_intent` gains `meta={"strategy": "long_term"}` for `long_term` rules
  (R20 and R21 act only on that tag: `risk/rules.py:1036`, `:1072`; without it R2's cap
  refuses every `long_term`-sized lot). `_ReplayBook.account_state` gains
  `long_term_trades_today`, `long_term_open_cost` and `held_cost_by_occ`, summed from the
  loop's open lots across nights (a guard fails an `AccountState(` without
  `held_cost_by_occ`). R17 on history: `event_calendar.EVENTS` injected; every history
  result says "R17 not applied before 2026-10-02" where it cannot be. Own-book results
  carry their own list of rules not applied; the existing texts are not edited (a test
  pins them).
- **Sources, one per result, never pooled:** own book `webull_chain` (judging tier);
  `nasdaq_chain` and `cboe_delayed` rows (16-25 Sep, age not measured) excluded by name;
  bought OPRA `cbbo-1m`.
- **Own book:** `option_book_replay.iter_book_snapshots` (:634), `observations_for`
  (:801); `BOOK_COLUMNS`/`BookQuote` extended (additive) with `open_interest`,
  `open_interest_known`, `iv`, `iv_known`, `delta`, `gamma`, `vega`, `vega_known`,
  `quoted_at`, `publisher_stamped`, passing the flags as `_recorded_quote` does. Bars:
  `BarBook.load_bars(symbol, interval, source, as_of=, sessions=)` (`storage/bar_book.py:480`).
  For 28 Sep-1 Oct the bars became final 13-79 hours late: those days use `final_at` at
  their real time and are labelled "not point-in-time".
- **Bought minutes:** `opra_cache.iter_minutes` (:466) split by `market_date`; identity
  from `research/opra_symbols.build_symbol_map` (:288), built per session; implied
  volatility and delta computed only for the picker's band at decision minutes, labelled computed.
- **Open interest on bought data:** from the OPRA `statistics` data if bought (T2.2);
  otherwise a declared deviation, "open-interest floor not applied", labelled "not as
  live". Never invented. On own-book days the engine reports how often the floor changes the pick.
- Clock: rows placed at `effective_at`; a decision reads only rows at or before it; the
  fill uses the next observation; buy at the ask (a buy limit never fills above it:
  `intraday_exit_replay.py:1478`), sell at the bid, fees charged, one contract a lot.
- **Acceptance (gates every S4 figure):** (a) **decision parity** at each of the 12 real
  `long_term` entries: at the entry's own recorded snapshot, with the ledger's open lots
  and that day's fill count injected, the interpreter gives the same direction and the
  same contract. All 12 rows listed, labelled "wiring check, n=12, not evidence". (b)
  Fill and exit parity reported, not gated, with the count of limit refusals. (c) If (a)
  fails, no S4 figure is shown until it is fixed.

**T1.5 Controls.** Not counted as rules.
- **Matched random arms:** for each rule lot, 24 control lots at random minutes in
  [entry, entry + 30 min] (only minutes with an observation), seeded by hash(rule id,
  session date, lot number). Arm S: the rule's side. Arm R: a random side. Same picker
  and exit. Control lots are marked on every exposure session of the rule; the paired
  score is per exposure session; they get no exit value record and are left out of the
  close-mark test.
- **Copies:** `long_term@base`, `opening_drive@base (confidence gate dropped)`,
  `macd_rsi@base (no repricing)`, `signal_desk@base (3 bar signals, accuracy approximated)`.
  Only `long_term@base` is held to the T1.4 acceptance.
- **MACD-cross count** from the bars: a hit-rate record with no slot. "Undecided" is the
  likely outcome (about 4,000 windows to settle it).

**T1.6 Statistics** (`rules/stats.py`).
- **S6 statistic:** studentised bootstrap-t, at least 20,000 resamples, one-sided.
- **Canary** (before the first S6 judgement): on left-skewed, right-skewed and
  stacked-lot null series, false pass under 0.36% a look.
- Lag-1 autocorrelation reported; above 0.1, a Newey-West t (lag 5).
- **Definitions:** session net (T3.1); "Sharpe a session" = mean / SD of session net over
  exposure sessions; net per lot-session reported when lots stack.
- Always-valid confidence sequence (normal mixture; Howard, Ramdas, McAuliffe, Sekhon
  2021), two-sided 95%, mixture parameter 10 session variances, written into the registration.
- Smallest detectable effect printed with every result, with the z of the test it serves
  (2.69 for S6; 1.28 for S2).
- `holm_adjust` from `tbot.research.event_study` (:684); `MIN_INDEPENDENT` (30) from
  `tbot.learning.evidence`; `MIN_TRADING_DAYS` (15) from `tbot.research.readiness`;
  `deflated_sharpe` (`research/trials.py:115`) shown, never a gate.
- Parity test in `tests/` against the existing helpers.

### Phase 2 — data

**T2.1 Cache groundwork.** Compress each new download after it settles (standard
library). Teach every reader: `opra_cache.discover`, `_bounds`, `iter_minute_quotes`,
`iter_underlying_bars`, `CachedSlice.size_bytes`, and the vendor module's
`_path`/`_cached`/`_store` (`databento.py:468-486`), or a cached query is bought again.
Never add a parameter to a query already bought. Refuse a download that would leave under
15 GB free. Build the symbol map per session (OPRA id reuse across years is not
verified). The 2024-01-16 and 2024-08-05 definition files are header-only: those days are excluded.

**T2.2 Free estimates and terms.** `python -m tbot.data.databento_cli price` gives the
estimate and the reserve (x 1.25). It needs no purchase switch, but it needs the vendor
key and the network, and it opens the live ledger read-write and runs migrations
(`databento_cli.py:75-76`): it is run deliberately, named as such. Three forms: the full
chain; a filtered list (the band `long_term` can pick plus every contract a lot could
hold; whether the vendor accepts a long list is not verified); the `statistics` data.
Record the vendor's licence terms for local research use.

**T2.3 Pre-registration** (hashed before new data is read).
- Rule versions, tests, error rates, session lists.
- Lists A and B: single sessions, April 2023-August 2026, drawn by a hash, strata by year
  (in proportion to months) and by quartile of the prior 20 sessions' realised
  volatility; held or studied sessions excluded. They test flat-by-15:40 rules only.
- **List C: three blocks of 10 consecutive sessions**, drawn the same way. Lots open at a
  block's end are marked at the last bid and labelled "block end". A rule whose hold
  limit exceeds 10 sessions reads "list C not applicable"; its S6 row says so.
- The overnight question is measured on the 59 consecutive sessions (24 Aug-13 Nov 2026),
  labelled seen data; it cannot pass any gate.

**T2.4 Purchases** (counted dollars; $0.35 a 2026 session, $0.26-0.30 for 2023-24; one
session a request; no automatic retry; downloads 16:05-09:00 ET; the operator arms each).

| Order | What | Counted cost | Rule |
|---|---|---|---|
| 1 | Recent block, 12 Oct-13 Nov 2026 (25 sessions) | about $8.80 | Gives 59 sessions in a row |
| 2 | List C (30 sessions in 3 blocks) | about $9-11 | When a candidate reaches its first S6 judgement |
| 3 | Lists A and B | about $20 | Only if the counted price is $0.12 a session or less (80 or more a list). Not at the full price: 26 a list is under the 30 floor |
| 4 | Drift check and degraded days | about $14.70, plus row 3's money if unused | T3.8 |
| — | Failed requests / never spent | $5 / $7 | — |

**T2.5 Cost surface.** From the 59 consecutive sessions (and list A if bought): the stock
move needed to break even, by delta, days to expiry, time of day, intraday against overnight.

**T2.6 History screen.** Every seed rule and control replayed on all held history, one
tier at a time, labelled seen data: report only, never a pass. If lists A and B are
bought: explore on A (at most 6 cells a family), freeze at most 3 rules, run B once;
Holm at 0.10 across the frozen rules; a pass means about 5-35% that the rule is real
(opinion, kind S). A fail retires that family only.

### Phase 3 — the nightly learning loop

**T3.1 Nightly replay.** After the close, every active rule and control is replayed on
the session's recorded book and bars (T1.4).
- **Frozen input:** rows recorded no later than the close + 5 minutes; the file list and
  sizes stored with the result; a skipped or unreadable file fails the run; no run from
  05:45 to 06:15 ET (files are compacted at the 06:00 restart). Re-runs on the same
  frozen input write the same rows.
- **Judged session:** the judging tier covers at least the P14 share of the 390 session
  minutes (recommended 90%), and every open lot has a bid no older than its band's own
  measured 90th-percentile quote age (CLAUDE.md section 2). Warm-band contracts (45-90
  days) have older quotes (median 183 s on 19 Oct); the threshold follows the band.
- **Degraded session:** not judged and adds nothing to the clock, but **no P&L is
  dropped.** Open lots keep their last valid bid; the change across a degraded session is
  carried into the next judged session's net; a lot that closes in a degraded session is
  counted in the next judged session. The report shows the share of net carried this way.
  Its virtual trades are shown, labelled "not counted".
- **Session net** = net of lots closed in the session + change in the bid mark of open
  lots, one contract a lot, fees charged. Marking is a valuation, not a lesson (CLAUDE.md
  section 5): only the learner draws lessons, from closed lots only. S6 also shows the
  closed-lot-only net.
- **Carried lots:** un-replayed sessions are replayed in date order; a lot that leaves
  the recorded band for 3 sessions closes at its last bid, labelled; at expiry it settles
  at intrinsic value from the recorded spot, labelled "modelled"; lots of an old rule
  version run out under that version; a retire never closes a lot early.
- **Exit value record**, per lot per observation: bid, peak bid, gain and give-back from
  the peak, RSI, MACD histogram and change, ADX, stock move since entry, implied
  volatility, delta, decay cost per hour, days to expiry, minutes held; best and worst
  point. After a virtual sale it continues to the session close, and later nights extend
  it up to the hold limit while the book carries the contract.
- **Memory:** stream by day and contract set; stop if free swap is under 1 GB (16 GB RAM,
  749 MB swap free on 16 Nov); a growth estimate per 100 sessions in the report.
- Keys: (rule, version, tier, session date, lot number). Report per rule and control:
  lots and net, or the reason for none (no signal, refused by a named condition,
  degraded: coverage N%).

**T3.2 Stage gates and the loop's database.** The nightly writes only
`~/.trading-bot/rule_loop.sqlite3`, `~/.trading-bot/rule_loop/` and `~/.trading-bot/rules/`,
and reads the live ledger only through a backup copy.

| Stage | What happens | Rule |
|---|---|---|
| S0 Register | Validated, hashed, counted | A refusal stored with its reason |
| S1 Tape screen | Bars only, tape to 16 Sep 2025 (the final year stays sealed); runs once T2.5 exists | Move over the rule's own hold; retire when 30 windows over 15 sessions are met and the upper 95% bound is under the T2.5 hurdle. Rules with a book feature read "not screenable on bars" |
| S2 History | T2.6 | On held data: report only. On list B: Holm at 0.10 |
| S3 Slot | A free candidate slot is filled automatically: the operator's rules first, then the watched rule with the best record on sessions after its registration and at least 30 exposure sessions, then by registration date | — |
| S4 Forward | T3.1, sessions after registration only | At most 7 candidates at a time |
| S5 Early retire | Futility at 50 exposure sessions: mean session net at or below zero; safety net: the confidence sequence's upper bound under zero (any time, false retire at most 2.5%); inactive: 60 judged sessions with fewer than 15 of exposure | Under 30 exposure sessions every figure reads "insufficient" |
| S6 Promotion proposal | At 100 exposure sessions and at least 30 closed lots; once more at 200 if not passed and t is 1.28 or more | All of: one-sided bootstrap p at or below 0.05/14; mean above zero in rising and in falling stretches, 20 or more sessions each (fewer: "stretch insufficient", goes to the second look); list C with mean above zero, or "not applicable" (a list C fail is final). Rule minus arm S and minus arm R reported, not gates |
| S7 Demotion | After promotion | T5.4 / T5.6 |

Definitions: session of exposure = a judged session with a lot held or entered; rising or
falling stretch = sign of TSLA's close-to-close return over the 20 sessions ending the
day before; family = same base and same entry features; **the period** = to 31 Dec 2027,
**at most 14 judgements by any route** (a refill uses judgements its predecessor did not
spend; once 14 are spent, nothing more is judged in the period). One family-wise error
budget of 5% is spent only at S6. The loop writes a proposal row; it writes no setting.

**T3.3 Learn-from-mistakes analyser** (code, never a model; monthly).
- Each night a **mistake report** per rule; below the floors, "insufficient".
- Monthly on a frozen split: fit on the oldest 60% of sessions (Holm p under 0.05 over
  every split tried, on every run so far); confirm on the newest 40% (one-sided p under
  0.05, same sign, at least half the size). 30 lots a side; closed lots whose outcome
  window has ended; dead-family features excluded; exit-grid replays need a
  `stated_reason` (exit tuning is a dead family).
- It needs about 150 closed lots before any finding. A finding is a new version, origin
  `learner`, moved one third of the way toward the evidence (`parameter_tuner.py:654`;
  the grid snap is new code), registered as observed, judged only on later sessions. At
  most one a month. A version registered after about 10 Aug 2027 cannot be judged in the period.

**T3.4 Nightly runner.** Its own LaunchAgent (the operator installs it; template in a new
folder `docs/ops/`, two commands) starts `scripts/rule_loop.py nightly` at the lowest
priority with a 45-minute budget. `research_daily` is not changed and its three
never-run steps stay unrun (P21). It may start 16:20-05:30 ET on a trading day; never
05:45-06:15 ET; it stops by 09:00 ET (deadline checked between steps); after midnight it
uses `research_daily.input_dates` for the session date. Switch `rule_loop_enabled`.

**T3.5 Report, panel and failure alert (bot process, read-only).**
- `rule_loop/<date>.json` (size cap) and one route, `GET /api/rule_loop`, in the
  `SHADOW_LEARNING` bucket of `API_NAMESPACE` (`web/api_namespace.py:48-105`); the page
  reads the namespaced path. The handler reads one file, cached by its modified time,
  with no shared connection and no lock.
- Panel, labelled "virtual replay, not paper": registry and trial counts; funnel S0-S7;
  per-rule table (stage, exposure sessions, session net, against arm S and R, next
  judgement); retirements and the mistake report; coverage per session; spend.
- **Failure alert (P18):** a large red alert fixed across the top of every tab while any
  of these stands: the automatic pause (T5.6); the losing-streak halt; a pause set by
  hand (`long_term_mode` not `act`). It says which strategy failed; "No new trades. Open
  trades keep their exits."; the check and its numbers; when it fired (Eastern time); how
  trading resumes. A smaller part lists the shadow rules retired that night. **No close
  button** (the lock test forbids any new control,
  `tests/test_no_control_exists_anywhere_on_the_page.py`); it disappears when trading
  resumes. If the report is stale, it says so.
- Guards: a real reader call in the page (`tests/test_dashboard_render.py:677`); no new
  button, form, input or POST. Tests named after the mistake: the alert shows on every
  tab, for each of the three causes, with no control, and "stale" when the report is old.

**T3.6 Apply gate (bot process, restricts only).** In
`tbot.learning.long_term_proposal_resolution.resolve_proposal` (:125): Apply refuses
unless the loop's database holds an **approved** S6 row whose `paper_setting` equals the
proposal's key and value (approved only by `rule_loop.py approve <rule> --words "..."`).
- The loop database is opened with `sqlite3.connect("file:...?mode=ro", uri=True,
  timeout=0.5)` and `query_only`, before and outside `write_lock`, by path from
  `config["data_dir"]`, with plain `sqlite3` (as `tbot/llm/run_now_inputs.py` does). The
  module never imports the rules package, `config_sync` or the order path, and the route
  signature stays `["key"]`. A missing, locked or unreadable file is a refusal with its
  reason; one test each.
- Five tests change: `tests/test_long_term_council_proposal_endpoints.py:136`, `:159`;
  `tests/test_long_term_proposal_resolution.py:133`, `:162`, `:174`. Routes: `apply`, `dismiss`.
- The `config_sync --set` command-line `main()` logs a warning when a `long_term_*` key
  or a `<strategy>_mode` row is set by hand without an approved row (only the command
  line, not `apply_tuned_row`, which runs inside the bot).
- Effect, in plain words (P5): **Apply refuses every `long_term` proposal until a loop
  rule passes S6, 2027 at the earliest.** Today Apply has had nothing to apply (all 12
  proposals `insufficient`).
- A dated CLAUDE.md section 7 entry documents Apply, Reject and Sell (none has one today)
  and this gate; TRADE-LEARNING-LOOP and SHADOW-AUTO-PROMOTE are amended where they
  describe promotion. Switch `rule_promotion_gate_enabled`: on for every profile (Apply
  is refused off paper already).

**T3.7 First rules** (seed files with `stated_reason`).

| Rule | Status | What it tests | Stated reason |
|---|---|---|---|
| The four `@base` copies | Control | The strategies, as labelled in T1.5 | — |
| `long_term@flat1540` | Candidate 1 | The live rule, closed by 15:40 | A hold-structure test, not a direction claim. No `paper_setting` (needs new paper code, T5.4) |
| `long_term@one_a_day` | Candidate 2 | One entry a day | Better in 4 of 4 replay sets (n=47); `paper_setting`: `long_term_max_fires_per_day` = 1 |
| `long_term@trendhold` | Candidate 3 | `on_target: hold_while(5-minute trend holds)` | His stated exit rule |
| His own rule | Candidate 4 | Set when written | His words; enters S4 directly, labelled |
| Candidates 5-7 | Open | Filled by S3 | — |
| `opening_drive@trendhold`, `macd_rsi@trendhold`, `signal_desk@trendhold` | Observed | The intelligent exit on each shadow strategy | His stated exit rule |

Candidates 1-3 enter S4 without S1-S3 (copies of a live rule); each row says so. They
share one entry stream, so their results are correlated. Left out, with the reason: more
RSI or MACD thresholds (dead family); move caps and a wider stop for `long_term` (the
sign flips across replay sets); puts-only `opening_drive` (n=12).

**T3.8 Tier drift check.** On sessions held in both the own book and bought data (about 8
usable, 28 Sep-9 Oct), replay the controls on both and report the difference. Under 30
sessions it reads "insufficient"; it grows as row 4 of T2.4 is bought.

### Phase 4 — models (sidecar)

Both need a dated CLAUDE.md section 3 entry with the operator's words (P7), naming
exactly what a model may choose: shadow only, no number, no instrument or risk field. A
parse failure is a REVIEW row, never a rule. Prompts are redacted.

- `tbot.llm` may import only stdlib, `httpx`, `tbot.market_calendar`,
  `tbot.compute.timeto`, `tbot.agents.schemas` and `tbot.llm`
  (`tests/test_model_layer_import_boundary.py`). The vocabulary and level lists travel in
  the brief file; paths come from `Shadow.data_dir`.
- Admission: `admit_council_call` (`llm/gate.py:735`, free roster, not limited to market
  hours), with a paid fallback only through its own spend ledger, as
  `daily_review_paid_spend.py` does. Call sites in `Shadow.run_pass` (`llm/shadow.py:730`).

**T4.1 AI rule proposer (weekly).** `src/tbot/llm/rule_proposer.py`; its own weekly state
file modelled on `_read_council_state`. Input: a brief the nightly writes only when
`rule_proposer_enabled` is true and the profile is paper — feature names, level labels,
structures tried, summary tables of retired rules; no dates, symbol, dollars, list B or C
results or live results; the brief writer enforces this with its own test
(`leaks_account_state` is a backstop). Output: choices from fixed lists and one text
field; levels "low", "standard", "high"; entry and exit blocks only. Hand-off by file to
`rule_loop/model_inbox/`; `intake.py` registers it as observed or writes a review row.
Spend ceiling $0.05 a day, $1.00 a month.

**T4.2 Council "why did it not trade" (daily, every session).**
- For each rule or strategy with no virtual entry, code builds the **gate histogram**
  (minutes failing each named condition) and the nearest miss per condition as a level label.
- Closed questions; one choice from a fixed list (loosen condition k by one grid step;
  widen the window by one step; remove condition k; a data repair is needed; no change,
  the market was quiet) and one text reason. On a degraded session the brief carries the
  coverage and only "data repair needed" or "no change" are allowed.
- Code turns the choice into a version, registered as observed: at most one council
  version a rule a week; refused, with the reason, when the observed cap is full.
- **The next night's brief carries last night's suggestion, whether it was registered,
  and how the gate counts changed, and asks why it still did not trade.**
- A read-only panel on the LLM Council tab (a GET route in `API_NAMESPACE` and a page
  reader). The in-bot strategies keep their existing daily review (`tbot.llm.daily_review`).
- Switch `rule_council_enabled`; ceilings as T4.1. More trades are not better trades.

### Phase 5 — paper side

**T5.1 Paper `long_term` while the chain fails (P4).** The -20% stop cannot see a price in
62-93% of cycles; stacked lots can lose most of the $2,000 envelope on a gap. (A) leave
as is; (B) pause new entries (`long_term_mode` = `shadow`; exits keep running;
recommended); (C) one entry a day and one open lot; (D) agree now the rule for pausing.
**Never set `long_term_enabled` to false while lots are open:** after a restart the
shared ladder sells them on the first priced cycle.

**T5.2 Broken shadow parts.** Each with its risk and rollback: call
`_safe_to_open_structure` (`vrp_shadow.py:376`) in `Application._run_vrp_shadow`
(app.py:2938, inside the cycle); daily review falls back to the paid panel when no free
model is usable (own ceiling and CLAUDE.md entry); decide `gex_greeks_summary.py` and
`strategy_rulebooks.py`; investigate which real `long_term` lessons the learner discards.

**T5.3 Other paper-side items** (each with a risk and a rollback, each on his word): the
engine sends an order for an unknown strategy tag; the dead `globe_newswire` source; a
second spot source; the deliveries date stored as a Saturday; the single give-back and
trend shadow slot; log rotation; keeping partial chain data.

**T5.4 Promotion with no `paper_setting`; demotion.** A rule such as `@flat1540` needs new
paper code with the full money-path review. Demotion: a one-sided confidence sequence set
for at most 10% false demotion at a **shrunk** S6 estimate (the S6 estimate is inflated
about 1.4-1.9 times). Designed only after a first S6 pass.

**T5.5 Merge and restart check (P9).** The bot restarts at 06:00 ET daily from the main
checkout without a flat check, so a merge that touches what the bot loads goes live at
06:00 with lots open. Recommended: a boot check that compares a deployed-commit file with
HEAD and warns loudly when it moved without approval. The auto-merge process (T0.6) is
named here.

**T5.6 Automatic pause and automatic switch (P16-P18; paper path).**
- **Where it runs:** inside the bot, as a nightly step after the close beside the existing
  nightly steps in `Application` (the SHADOW-AUTO-PROMOTE precedent). The nightly loop
  process cannot do it: it writes no setting and opens no socket. The step reads the
  loop's database read-only (as T3.6) and requires today's verdict row, re-validated.
- **Failure check** (computed by the loop on the paper ledger copy): after at least 30
  sessions with an open `long_term` lot, the upper bound of the confidence sequence of its
  paper session net is under zero. It cannot fire for months. The losing-streak halt
  stays as it is; the alert shows it.
- **Switch:** when the check holds and a rule has passed S6 with a `paper_setting`, the
  step writes that setting through `config_sync.apply_tuned_row` (whether it accepts every
  key a rule may name is not verified), logs a warning, writes a permanent row, and the
  alert and report show it. Effect at the next restart (06:00 ET); which `long_term` keys
  are read live is not verified.
- **Pause (P17):** when the check holds and no rule has passed S6, the step sets
  `long_term_mode` to `shadow` (exits keep running; the tier is re-read live,
  `engine.py:2362-2368`). It never sets `long_term_enabled` to false. Resume: the
  operator's command, or a switch once a rule passes S6.
- **Limits:** only a rule with a `paper_setting`; at most one switch in 20 sessions;
  never back to a rule that failed its own check; after 16:05 ET only; open lots keep
  their exits.
- **Switch `paper_auto_switch_enabled`:** on for the paper profile, pinned off on a prod
  profile or real-money credentials (`enforce_profile`). Pattern: `DEFAULTS`,
  `X_PINNED`, `X_ROLLBACK`, `__all__`, the rollback-row function (`config.py:3824`), the
  `enforce_profile` loop; the key appears as a string in its reader. A boot line, and a
  dated CLAUDE.md entry with his words (P16-P18) that states it supersedes, for this
  mechanism only, his rule "paper is never changed directly" and SHADOW-AUTO-PROMOTE's
  sentence that `long_term`'s promotion "stays a human pop-up".
- Tests named after the mistake: a stale verdict row changes nothing; a missing or locked
  loop database changes nothing; the pause never touches `long_term_enabled`; the switch
  refuses a rule without `paper_setting`; prod is pinned off.
- **Not claimed:** that a switch will happen. Section 6 expects no S6 pass by 31 Dec 2027;
  the part that can act is the pause.

### Writer, reader, restart, venue (CLAUDE.md working practice)

| Feature | Writer and cycle | Reader and where visible | Across a restart | Venue |
|---|---|---|---|---|
| Rule files | Operator (via Claude's draft), Claude, learner, council, model; on demand | Nightly; `status`; panel | Files; re-validated on read | Paper profile |
| Nightly rows, carried lots, exit record | Nightly process, after the close | Gates, learner, report | Deterministic on frozen input | Own book of the paper venue |
| Trial count file | Nightly | Gates (S6), report | File | — |
| Learner and council inbox | Nightly (learner), sidecar (council, model) | `intake.py` | Files | Paper |
| Report and alert data | Nightly | `GET /api/rule_loop`, panel, alert | File; stale date shown | — |
| Verdict and promotion rows | Nightly; `approve` by the operator | `resolve_proposal`; T5.6 step | Loop database | Paper only |
| Council chain | Sidecar | Its GET route and panel | Files | Paper |
| Ledger copy | Nightly (backup API) | Nightly | Replaced each night | — |
| `config_sync` warning | Command line | Terminal log | — | — |

## 5. Decisions

| # | Decision (plain words) | Status or recommendation |
|---|---|---|
| P1 | Start Phase 0 and the Phase 1 build (no bot code) | Recommend yes |
| P2 | Data: run the free estimates; then buy in the order of T2.4; you arm each purchase | Recommend yes |
| P3 | Chain repair: R1-R2 now; R3 only when no position is open (it uses the bot's own request limit); R4 after a clean R3 | Recommend yes. The loop depends on it |
| P4 | Paper `long_term` while the chain fails: A, B, C or D (T5.1) | Recommend B. Your word only |
| P5 | Apply gate: **Apply refuses every `long_term` proposal until a loop rule passes all tests (2027 at the earliest)** | Recommend yes |
| P6 | Judging design; fallback if the repair fails: judge on bought data (full chain about $35 per 100 sessions, over the guard; filtered about $8-9 per 100, not verified that the vendor accepts it) | Agree the design; decide the fallback after R3 |
| P7 | Models (T4.1, T4.2): CLAUDE.md entry, a key, the ceilings | Recommend yes |
| P8 | `shadow_auto_promotion` may change a shadow strategy's own setting after 5 trades. The loop's copies use frozen settings, so it cannot change the loop; the in-bot strategy and its copy will drift apart | Recommend leave as is |
| P9 | Merges and the 06:00 restart (T5.5) | Recommend the boot check |
| P10 | Install the nightly LaunchAgent (two commands), or run it by hand | Recommend install |
| P11 | How the daily report reaches you: dashboard, plus a dated file in `~/.trading-bot/rule_loop/reports/`, or a notification | Recommend dashboard and file |
| P12 | Caps: 7 candidates at a time, 20 watched, 14 judgements to 31 Dec 2027 | Recommend agree |
| P13 | Delete the duplicate CSV copies in the data cache (about 6.5-7 GB) | Your explicit word needed |
| P14 | Coverage line for a judged session: 90% (11 recorded sessions ever) or 75% (13) | Recommend 90%. The repair, not the line, is the lever |
| P15 | CLAUDE.md corrections: "-11% into earnings" is a published figure; the repo holds the 8-year tape; old module paths | Recommend approve |
| P16 | When a paper strategy stops working | **Decided 16 Nov 2026, about 23:58 ET: "Fully automatic switch".** Option text he read: "Paper switches by itself to the best rule that passed all shadow tests. Goes against your rule 'paper is never changed directly'; needs a dated CLAUDE.md entry. The new rule must still pass every test first." |
| P17 | If paper fails and no rule has passed | **Decided 17 Nov 2026, about 00:00 ET: "Pause new entries (Recommended)".** Option text: "Paper stops opening new trades by itself; open trades keep their exits. It resumes when you say so, or switches by itself once a rule passes all tests." |
| P18 | The failure alert | **Stated 17 Nov 2026, about 00:03 ET:** "So it has to give a pop-up, big pop-up on the dashboard saying that these are failing. And no more trades." Built as a fixed alert with no close button (the dashboard lock forbids a new control) |
| P19 | `signal_desk` in scope (its 3 bar-only signals) | Recommend yes |
| P20 | Council asks on degraded days too, with limited answers | Recommend yes |
| P21 | `research_daily`'s three never-run steps | Recommend do not run them |
| P22 | Your rules: Claude drafts from your words; you register | Recommend yes |
| P23 | Memory limit: stop the nightly if free swap is under 1 GB | Recommend agree |

**Recorded 17 Nov 2026, about 00:24 ET.** Asked when to start, the operator chose "Wait
for round 3 (Recommended)". Asked about the open decisions, he chose "Accept all
recommended". The option text he read: "Covers P1-P3, P5-P12, P14-P15 and P19-P23: start
the build, data purchases (you still arm each one), chain repair test only with no open
positions, the Apply gate, models, caps, and the rest as recommended." So P1-P3, P5-P12,
P14-P15 and P19-P23 are **decided as recommended** (P6: the design is agreed; the
fallback is decided after R3). **Still open: P4** (paper `long_term` while the chain
fails) **and P13** (delete the duplicate CSV copies); each is asked separately, and
P13 needs his explicit word. Building starts only after round 3 is clean and he approves
the final plan; P7 still needs a model key on the host, and P10 needs him to install the
LaunchAgent.

**Recorded 17 Nov 2026, about 00:27 ET.** His words: "can you start implementating one
by one once all research done and before that make sure all are added to plan and ready.
and ping every 1min into the plan and update the status". Read as: when round 3 is clean
and every finding is in the plan, build the tasks one at a time in the section 7 order;
keep a live status table in the plan and refresh it every minute.

**Recorded 17 Nov 2026, about 00:40 ET (three answers; option labels and the texts he read):**
- **P24, what pauses paper `long_term` by itself:** "Dollar limit + statistic
  (Recommended)" — "Pause new long_term entries when its paper loss since the last resume
  reaches $500 (a quarter of its $2,000 budget), OR when the slow statistical check fires.
  Open trades keep their exits." The $500 limit counts realised net plus the bid mark of
  open `long_term` lots, Webull venue only, from the latest of deployment, his last resume
  and the last automatic switch. It is a risk control, not evidence (CLAUDE.md section 5).
- **P25, trial run:** "Act from day one" — "It pauses or switches paper by itself as soon
  as it is merged." No report-only phase. (Round 3 b-S8 recommended one; his choice stands.)
- **P26, alert style:** "Big red banner (Recommended)" — "A large red strip across the top
  of every tab, in the alert strip the dashboard already has. It cannot be closed; it
  disappears when trading resumes."

**Raised 17 Nov 2026 from G10's review (decisions P27 and P28; both open, neither put to him yet):**

| # | Decision (plain words) | Status or recommendation |
|---|---|---|
| P27 | The Apply gate never opens for `long_term` with today's code: Apply takes only `long_term_stop_fraction`, `long_term_take_profit_fraction`, `long_term_target_dte`; a rule's `paper_setting` may hold only `long_term_min_dte`, `long_term_max_dte`, `long_term_max_fires_per_day` (R3b-B2 forbids exit keys). Keep, or change one list by a reviewed code change | **Open.** Raised 17 Nov 2026 from G10's review; recommended: keep |
| P28 | The degraded-session carry rule of T3.1 (built and labelled, never put to him; R3b-S12 asks for a dated decision) | **Open.** Raised 17 Nov 2026 from G10's review |

### 5a. Build execution and live status (how "one by one" and "ping every 1 min" work)

1. **Gate to start:** round 3 returns no blocking finding (or its findings are applied and
   re-checked); the operator approves the final plan; then plan mode ends.
2. **First action after approval:** copy this plan to
   `docs/LEARNING-LOOP-PLAN-2026-11-16.md` (T0.1) with a **status table at the top**:

   | ID | Task | Status | Started (ET) | ETA (ET) | Note |
   |---|---|---|---|---|---|

   Status values: to do, building, in review, in verification, waiting for you, ready to
   merge, merged, held. Every time is read from `date` in the same command.
3. **Every 1 minute:** a small heartbeat script (in the scratchpad, started in the
   background) rewrites only the marked block at the top of that file: "Last ping" (the
   clock), whether the live bot process is up, which build agents are running (from
   their output files' write times), and the free disk. It never touches the task rows.
   **I update the task rows myself the moment a task changes state**, and post one line in
   chat at each change. A task row does not change every minute; the ping line does.
4. **One by one:** one task (or one file-disjoint group of tasks the section 7 order
   allows together) at a time: a worktree; tests first; build; an adversarial reviewer; a
   fix pass; an independent verifier who runs the code and mutation-tests the regression
   tests; `ruff check`; the full suite from a path with no colon, exit code captured.
5. **Merges (decided 17 Nov 2026, about 00:28 ET):** he chose "Merge safe ones, ask for
   the rest (Recommended)". The option text he read: "Tasks the running bot does not load
   (docs, the new rules package, the nightly script) are merged after all checks pass.
   Anything the bot loads (chain repair, dashboard panel and alert, Apply gate, automatic
   pause/switch, any change to existing bot modules) waits for your OK." So: a task
   merges into `base_tsla` by itself only when no file the bot imports changes (checked
   by a fresh-interpreter import of `tbot.app` before and after: the set of loaded
   `tbot` modules must not gain a changed file). The `ExitLadder` and `BOOK_COLUMNS`
   edits count as bot-loaded if round 3 shows the bot imports those modules. Nothing is
   pushed to GitHub. Never while the 06:00 ET restart window is open (05:45-06:15); never in market
   hours (09:30-16:00 ET) without a named authorisation; the auto-merge pause file stays.
6. **Market hours:** at 09:30 ET building stops; read-only research for the next task
   continues; building resumes after 16:00 ET.

## 6. Confidence, timeline and stop rule

Notation: f = the share of sessions from 1 Dec 2026 that are judged and carry exposure.
NYSE sessions from 1 Dec 2026: 166 to 31 Jul 2027; 273 to 31 Dec 2027.

| Result | Meaning | When |
|---|---|---|
| History-screen pass (only if lists A and B are bought) | About 5-35% that the rule is real. Opinion, kind S | Weeks after the purchase |
| S6 pass | About 30-90% that the rule is real: 75-90% if a real edge is Sharpe 0.2 or more and both judgements happen; 30-60% if about 0.1. Opinion, kind S (the prior and the edge size decide it). Not the repo's 70% kind-P bar; promotion needs P16's mechanism or your word | 100th exposure session: 26 Apr 2027 at f = 1; 1 Jun at 0.8; 2 Aug at 0.6; 17 Sep at 0.5. Below f = 0.37 nothing is judged in 2027. 200th: 17 Sep 2027 at f = 1; 29 Nov at 0.8; in 2028 below f = 0.73 |

Simulated (session nets normal; rising and falling labels from real TSLA windows
2018-2026; 40,000-60,000 runs):
- Chance that a real edge passes S6 at a Sharpe of 0.1 / 0.2 / 0.3 a session: **7% /
  45% / 87%** if both judgements happen; **3% / 17% / 48%** with the first only.
- Chance that a rule with no edge is proposed: about 0.3% a rule; about 2.2% for 7 rules
  with normal nets; up to about 4.7% with left-skewed nets (hence the bootstrap and the canary).
- "Bought calls in a rally": TSLA's own drift reaches the S6 t in about 1-2% of 100- or
  200-session windows (all in 2020); with list C the false proposal is 0.03-0.43% a rule.
- Dollars: one-lot session spread about $400 (range $250-850) for a `long_term`-type rule
  ($64 for `opening_drive`). Even chance at about $80-120 a session; 80% at $110-175;
  about $15-30 for an `opening_drive`-size rule.
- Deflated Sharpe at the full trial count needs 0.45-0.53 a session at 100 sessions and
  0.31-0.36 at 200: shown, not a gate. The multiplicity that applies is every forward
  judgement by any route, capped at 14. A forward pass is one regime path, not proof.
- No proposal by 31 Dec 2027: about 92-98% (opinion).
- A real edge of Sharpe 0.2 loses about 1 week in 3 and 1 month in 5; 0.1 loses about 2
  weeks in 5 and 1 month in 3.

Stop rule: a history-screen fail retires that family only. Reviews on 31 Jul 2027 and
31 Dec 2027, each stating f. If no rule has been proposed by 31 Dec 2027: "No rule
cleared the bar. With this data the loop could detect only an edge of about Sharpe
0.2-0.3 a session. A smaller edge is neither shown nor excluded." The choices then are
those declined on 16 Nov (SPY/QQQ, defined-risk structures, trading the stock), a larger
data budget, or stopping.

Not promised: profit; that a paper result transfers to real money; that the loop finds anything.

## 7. Rules for any agent that builds from this plan

1. Read `CLAUDE.md` first; its rules win. Read `docs/LESSONS.md`, the ledger and the
   dead-family list before proposing any rule.
2. Do not change `long_term`'s code, settings, exits, risk rules, order path, the engine
   or the chain fetch, except an approved item of Phase R or Phase 5.
3. The loop never builds a venue client, never calls a submit function, never writes a
   setting, never writes the live database. A rule id is never a strategy tag.
4. A virtual trade needs a real recorded ask and bid from the session's own tier. Tiers
   are never pooled. Computed values are labelled computed.
5. The isolation tests of T1.0 are written and run before any other Phase 1 code.
6. Each new switch (`rule_loop_enabled`, `rule_promotion_gate_enabled`,
   `rule_proposer_enabled`, `rule_council_enabled`, `paper_auto_switch_enabled`, and any
   item of T5.2 or T5.5) needs a dated CLAUDE.md entry with the operator's words, the
   config pattern of T5.6 (a bool has no `BOUNDS` entry; it is type-checked against
   `DEFAULTS`), a boot line and a "not claimed" line. R4's concurrency is a module
   constant with a stated rollback.
7. Guards: public symbols need a typed call from `scripts/` or a line in
   `scripts/dead_symbols_baseline.txt`; the loop's tables live in its own database; a
   figure from the live store quoted in a docstring near "option_book" carries an ISO
   instant (`tests/test_a_figure_from_the_live_store_carries_the_instant_it_was_measured.py`).
8. Worktree; file-disjoint groups (`app.py` to one group: T5.6, and T5.2 if approved);
   tests first; `ruff check` and the full suite pass; tests from a path with no colon,
   printing `tbot.__file__`; do not add `-q` (the project already sets it).
9. No build, review or merge from 09:30 to 16:00 ET without a named authorisation. The
   operator arms every purchase. The auto-merge pause file stays in place.
10. Adversarial review and an independent verifier before any merge. No merge, restart or
    purchase without the operator's approval.
11. Under 30 independent observations or 15 sessions is "insufficient". Every time
    written is read from the clock. Long runs print progress lines and keep the live
    tracking table with ETAs.
12. Build order: T1.0; T1.1-T1.3 and T1.6; T1.4-T1.5; T2.1, T3.1-T3.2; T3.3-T3.5 and
    T3.7-T3.8; T3.6; T5.6; Phase 4. Phase R and T2.2-T2.4 run beside them.

## 8. Changes from the earlier plans

- Draft 3 to Draft 4: the replay engine's real limits (exit rungs, R20/R21, pickers,
  carried lots) are fixed in T1.4; acceptance is decision parity; package layout follows
  the guard; the coverage facts (11 sessions) are stated; degraded sessions drop no P&L;
  list C is in blocks; S5 has a futility check; S6 uses a bootstrap and a 14-judgement
  cap; `signal_desk` is added; the operator's workflow is written; T5.6 and the alert
  are added; dollar figures and the timeline are recomputed.
- Draft 2 to Draft 3: the in-bot recorder hook removed; shadow trading is a replay after
  the close; the existing engine, not `Backtester`; the promotion bar rebuilt.
- From `docs/SHADOW-FIRST-PLAN-2026-11-16.md`: its recorder design is not built; its gap
  register G1-G34, chain-repair steps and builder rules are kept.

## 9. Verification

- Phase 0: the backup passes the integrity check; the pause file is present.
- Phase 1: T1.0 tests first; targeted tests per task; T1.4 decision parity on the 12
  entries; the canary; `ruff check`; the full suite with its exit code captured.
- Phase 2: the pre-registration hash predates every new row in `databento_spend`; a
  compressed session reads back equal.
- Phase 3: on a covered session the nightly writes lots for each control; a re-run on the
  same frozen input writes identical rows; `GET /api/positions` and the paper ledger are
  unchanged by a nightly run; the alert tests and the dashboard lock tests pass.
- T5.6: each named test; a dry run on a fixture ledger shows the pause written and read back.
- Phase R: coverage per session from the cycle log before and after; no rate-limit error.

## 10. Not verified

Why Webull requests are slower in session. The chain-repair recovery (a model). The F3
replay figure (produced once). Whether the vendor accepts a filtered contract list, and
older-year prices. The vendor SDK's thread safety. Whether OPRA instrument ids are reused
across years. Which `venue_is_remote` value the live call passes. Whether a `signal_desk`
view can be built from bars alone, and which picker the live desk uses. Whether
`apply_tuned_row` accepts every key a rule may name, including `long_term_mode`. Which
`long_term` keys are read live and which at boot. The simulated power and error figures
(round 3 may recheck the inputs).

Settled since Draft 3: arming is not needed for the free estimate; the model key is
`OPENROUTER_SHADOW_KEY` from the process environment; 11 sessions reach 90% coverage;
the guard on `intraday_exit_replay` imports exists; R20 and R21 do not bind in the
existing replay.

## 11. Review log

| Draft | Review | Result |
|---|---|---|
| 1 | — | Written before the architecture report arrived |
| 2 | Round 1, 16 Nov 23:08-23:36 ET: code facts; isolation and rules; statistics and coverage | NOT READY: 18 blocking, 55 should-fix, 18 notes. All applied in Draft 3 |
| 3 | Round 2, 16 Nov 23:42 - 17 Nov 00:10 ET: code facts and buildability; faithfulness, isolation, rules, requests; full statistics recomputation | NOT READY: 13 blocking (5 + 3 + 5), 59 should-fix, 28 notes. I confirmed in the source: the `research` directory guard, R20/R21 not binding, the shared rate ledger, the three bar-only `signal_desk` signals, the auto-merge process. All applied in Draft 4 |
| 4 | Round 3, started 17 Nov 2026 00:13 ET: (a) new and changed code claims, buildability; (b) T5.6 automatic pause and switch, the alert, isolation, CLAUDE.md rules, requests; (c) recomputation of the changed statistics and the paper failure check | (a) returned about 00:30 ET: NOT READY, 6 blocking (all plan-text fixes), 12 should-fix, 4 notes. (b) returned about 00:35 ET: NOT READY, 6 blocking (5 in T5.6), 17 should-fix, 9 notes. (c) running |

Loop rule: each round's findings are applied as a new draft; a new round reviews it; the
loop ends when a round returns no blocking finding. A review removes defects; it cannot
prove the plan free of them, and it does not change F9. The full text of every review is
in the session transcript and is written into the repo by T0.3.

### Round 3 findings register (to be applied in Draft 5; where this differs from sections 3-4, this is right)

**(a) Code and buildability, returned 17 Nov 2026 about 00:30 ET: NOT READY, 6 blocking
(all plan-text fixes), 12 should-fix, 4 notes.** I confirmed F1, F3 and F5 in the source.
The T1.0 fresh-interpreter check passes: importing every module the package needs loads
no `tbot.engine`, `tbot.app`, `tbot.capital`, `config_sync`, `tbot.llm`, `tbot.web`, or
any broker module but `base` and `fees`.

| ID | Sev. | Task | Defect | Correction |
|---|---|---|---|---|
| R3a-F1 | Blocking | Phase 1 layout | `tests/test_a_boundary_test_kept_guarding_a_shadow_module_path_after_it_moved.py:239-249` fails on any new `.py` under `shadow_learning/` that is not in `MOVED`. | T1.0 adds an explicit exemption set (`OWN_NEW_PACKAGES = ("rules",)`) to that test for `shadow_learning/rules/**`; `MOVED` is not touched; its docstring is fixed. |
| R3a-F2 | Blocking | T3.5, T4.2 | A route trips a pinned set and a one-URL-per-route page test. | Five edits per route: the `api_namespace.py` entry; the test's `SHADOW` set (`tests/test_every_api_route_answers_at_its_old_path_and_its_namespaced_path.py:46`); one page fetch of `/api/shadow_learning/rule_loop`; a handler that answers 200 "no report" when the file is missing; T4.2's route in the same bucket. |
| R3a-F3 | Blocking | T3.5 alert | The alert element already exists: `<div class="gstrip" id="gstrip" role="alert">` (`index.html:455`), painted by `globalAlerts(D)` (`:6362`), which already shows LOSING-STREAK HALT (`:6412`) from `/api/drawdown`. A new panel id needs a row in `scripts/verify_ui.py` `PANELS` or `EXCUSED`. | The alert is new items inside `globalAlerts(D)`, no new element, existing `.gs` markup and a `data-tab` link. New panel ids get a `PANELS` row. |
| R3a-F4 | Blocking | T3.5 alert | No endpoint serves the live tier; the dashboard's config is the boot copy (`app.py:11013`). A hand pause or resume would not show until 06:00. | The cycle publishes `engine.promoted_strategies` into a `DashboardState` field served by an existing GET route (a bot-loaded change, so it waits for his OK). |
| R3a-F5 | Blocking | T5.6 | The existing nightly gate marks the day done on the first cycle after the close (`shadow_auto_promotion.py:653-659`); the loop writes its verdict later (16:20 or after), so a copied gate would never act. | Its own gate: poll each cycle after the close until a verdict row for the latest session exists; mark the day done only after a real evaluation; "latest session D" = read the evening of D or before the open of D+1. Test: "a verdict written after the close-time check still acts". |
| R3a-F6 | Blocking | T3.6 | Seven tests change, not five: also `tests/test_long_term_council_proposal_endpoints.py:118-130` and `tests/test_long_term_proposal_resolution.py:149-156`. | Insert the gate between the dismiss branch (`long_term_proposal_resolution.py:182-189`) and `apply_row` (`:191`), apply only; the two extra tests get a fixture with an approved row. |
| R3a-F7 | Should-fix | T1.1 | The real config chain: `load_config(env)` → settings (Postgres, else cache) → `apply_overlay` (validate rows, drop rows the environment pins, then `enforce_profile`). `dry_run`, `learning_mode` are never shared. | frozen_config is built in that order (`validate_overlay` from `config_table`, minus `env_set_keys(env)`, then `enforce_profile`), with a parity test against `config_sync.apply_overlay` in `tests/`. Never-shared keys are left out of the stored copy and the hash. |
| R3a-F8 | Should-fix | T1.1 | `Mapping.get` swallows a missing key; two rules read keys outside DEFAULTS; `ReplayConfig.rule_config()` makes a plain dict. | Override `__getitem__` only; declare `capital_record_unknown` and `event_iv_kink_threshold` as constants; the guard ends at `rule_config()`; supply the six required `ReplayConfig` fields. |
| R3a-F9 | Should-fix | T1.3 | Call texts incomplete: `read_drive` also needs `venue_is_remote`, `final_only=True`, `source="webull"`, `chart=` (`app.py:4857`); `profile_from_config(config, symbol)`; `select_contract` needs `budget`, `held`, `cooled_off`, `float_in_force`. No adapter turns `BookQuote` into `OptionQuote` or `ChainSnapshot`. MACD/RSI lots carry a per-lot take-profit (`profit_target_rules`, `exits.py:2062`). | Full call texts; a named adapter task (`BookQuote` → `OptionQuote`, a snapshot builder); the per-lot take-profit applied or labelled. |
| R3a-F10 | Should-fix | T1.3 `signal_desk` | Settled: the three signals read only `view.chart` and `view.accuracy`; chart = `read_regime(series5, now=, source="webull")` (buildable from bars); accuracy needs a `ChainSnapshot` (`assess_data`); the live picker `_best_intent` is not book-only; the desk also fires an `_inverted` mirror of each signal. | Picker: `select_contract`, labelled not as live; accuracy: a declared constant (score at or above 0.60) unless a snapshot is rebuilt; add the three `_inverted` mirrors to `signal_desk@base`. |
| R3a-F11 | Should-fix | T1.3 | Settled: the live value is `bool(venue_status.remote)`, True for the paper broker; `None` refuses when `dry_run` is off. | `venue_is_remote=True`, asserted never `None`. |
| R3a-F12 | Should-fix | T1.4 | Give-back needs an `ArmState` per lot and `process_started_at <= opened_at`; `peak_bid` needs `loser_cut.PeakState`, which gives no cut across gaps over 300 s; the MACD verdict is `MacdRsiExitVerdict`. | State these inputs; pin `process_started_at` to the lot's open; say the loser cut is withheld across gaps over 300 s. |
| R3a-F13 | Should-fix | T1.4 | Live exit rules have three layers: the build (`app.py:11243-11299`, config only), `event_aware_rules` (`exits.py:1189`), `profit_target_rules` (`engine.py:3838`). Bare `ExitRules()` reads `load_config()`. | `exit_rules_from_config` covers all three; rules and config are passed explicitly everywhere; drift test against `engine.exit_rules` after `app.build(...)` in `tests/`. |
| R3a-F14 | Should-fix | T1.4, T3.1 | A guard (`tests/test_an_exit_was_aged_over_the_neighbours_of_an_unstamped_row.py:244-355`) fails a new `quote_age_for` call unless classified. | Compute age from `BookQuote.quote_age_s`; never call `quote_age_for` in the package. |
| R3a-F15 | Should-fix | T3.6 | Open pattern is `path.resolve().as_uri() + "?mode=ro"` (`run_now_inputs.py:39`); `config_sync` may not spell a DEFAULTS key literally (`tests/test_config_sync.py:336`); the CLI prints, it does not log. | Use that pattern; use `tier_promotion.STRATEGY_MODE_KEYS` or a prefix; "print a notice in `_notes`". |
| R3a-F16 | Should-fix | T5.6 | Settled: `apply_tuned_row(table, key, value, *, note, now=None)` accepts text keys such as `long_term_mode`, does no version bump, and returns `written=False` when Postgres is unreachable. | The alert and the permanent record key on `written is True`; test "write refused ⇒ the alert says PAUSE NOT APPLIED, never 'No new trades'". The step lives in a named new module under `tbot.paper_trading` (not the rules package); the record is a JSON state file beside `shadow_auto_promotion_nightly.json`. Expect a boot-time drift warning for the pause row. |
| R3a-F17 | Should-fix | T5.6 | Settled: only the four `*_mode` keys are read live; every other `long_term_*` key takes effect at the 06:00 restart. | Section 10 updated; the switch's effect is stated as "next 06:00 restart". |
| R3a-F18 | Should-fix | T3.4, T4.1, T4.2 | Each switch is a `DEFAULTS` key the bot loads; `tests/test_config.py` needs a literal-string reader in `src/tbot`. | Those rows read "Yes (config.py)"; each switch has a reader in `src/tbot`. |
| R3a-N | Notes | — | `parameter_candidates.py` calls are at `:792-797`, `:849`, `:912`; the page treats a missing loop route as silent, not "HALT STATE UNKNOWN"; section 0 wording "no loop code runs before a trading decision"; do not import `research.entry_track` from the package. | Applied in Draft 5. |

**(b) T5.6, the alert, isolation, rules, requests; returned 17 Nov 2026 about 00:35 ET:
NOT READY, 6 blocking (5 in T5.6, 1 in R3), 17 should-fix, 9 notes.** I confirmed B1 in
the source (`config_sync.py:1238-1250`; the SHADOW-AUTO-PROMOTE-STALE test of 10 Nov).
Found sound: a `long_term_mode` = `shadow` pause stops entries only and exits keep running;
no other reader of `long_term_mode` changes behaviour; the replay modules are not imported
by the bot at runtime (so T1.4 and T2.1 edits to them are not bot-loaded); the in-bot
nightly steps sit in their own try/except after the tick.

| ID | Sev. | Task | Defect | Correction |
|---|---|---|---|---|
| R3b-B1 | Blocking | T5.6, T5.1 | Any row T5.6 writes differs from the default, so `config_sync` reports it as stale, prints a remedy that deletes it, and a bare `config_sync --apply` deletes it (the SHADOW-AUTO-PROMOTE-STALE bug of 10 Nov). The hand pause of P4-B has the same exposure. | Every automatic write is recorded in an audit table; `config_sync` (`_auto_promoted`/`describe`) and `standing_rollback_rows` keep those rows and never print a deleting remedy; a hand-set `long_term_mode` = `shadow` gets the same protection. Tests: "a pause row survives a bare --apply", "is not reported stale". |
| R3b-B2 | Blocking | T1.1, T5.6 | Any in-bounds key can be a `paper_setting` and be written unattended: `opening_drive_mode` = `act` and `long_term_capital_dollars` = 5000 both pass validation. Exit keys reach open lots at 06:00. Model-, council- and learner-made versions could reach paper with no person. | An allow-list of `long_term` entry-side keys only: never a `*_mode` key, never a risk, halt, kill, capital or exit key, never a `NEVER_LOOSENED` category. An equivalence check: `long_term@base` replayed with the setting applied reproduces the rule's own lots exactly. A rule with any model or council ancestor is never switched automatically. A test per refusal. |
| R3b-B3 | Blocking | T5.6 | The failure window never resets: after a pause the statistic freezes, so a resume is undone the next night, and a switch is followed by a pause. | The window counts sessions after the latest of: deployment, the operator's last resume, the last automatic switch; `long_term`'s parameter version is bumped at each. Tests: "a resume was undone the next night", "a switch was followed by a pause". |
| R3b-B4 | Blocking | T5.6, P17 | After a pause, a switch writes only the setting, so paper stays paused; if it also writes `long_term_mode` = `act`, it can lift the operator's own hand pause (same key). | A switch writes the setting, then `long_term_mode` = `act` **only if** the standing `shadow` row is one T5.6 wrote (checked against its audit row); it never lifts a hand pause; it re-reads the current value before writing. Test: "the step lifted the operator's own pause". |
| R3b-B5 | Blocking | T5.6 | Same as R3a-F5 (timing), plus: "today" across midnight, and a write cut by the 06:00 restart. | The step polls each cycle from close + 5 min to 05:30 ET; it acts only on a verdict for the latest completed session (exchange calendar) and only after the loop's "run complete" marker; it marks the day done only after reading a verdict. Test: "the step ran before the loop and never acted". |
| R3b-B6 | Blocking | R3, P3 | Under P4-B lots stay open and their exits need the chain; R3 draws on the same window. Two `long_term` puts are open now (expiry 4 Dec). | R3 runs only when the ledger and the venue show **no open lot at all**. The "or P4-B" clause is removed. |
| R3b-S1 | Should-fix | T3.5 | The live tier is not on the page (boot copy); the alert strip already exists. | Same as R3a-F3/F4: publish the live tier and T5.6 state from the cycle; add items to `globalAlerts`; this touches `app.py`, so rule 8's file groups change. |
| R3b-S2 | Should-fix | T3.5, P18 | The text misleads: a hand pause would read "failing"; "No new trades" is not strictly true (shadow and replay continue; untagged intents are not tier-gated); the streak halt stops the whole bot; "big pop-up" became a banner without asking. | One text per cause: "Paused by you"; "No new long_term paper trades; shadow and replay tests continue"; the streak halt's own scope. Banner or pop-up is a decision for him (P26). |
| R3b-S3 | Should-fix | T5.6, P10 | If the loop dies the pause can never fire, and nothing says so. | An alert item "Automatic failure check not run since <session>"; section 0 and P17 state that it fails open; P10 is linked to P16-P17. |
| R3b-S4 | Should-fix | T5.6 | "Re-validated" undefined; the bot cannot import the validator. | One transaction with a completion marker, a schema-version check, the frozen-input hash, the rule hash present in `registered/`; then the allow-list and bounds checked in the bot. |
| R3b-S5 | Should-fix | T5.6 | A `TBOT_LONG_TERM_MODE` variable outranks the row; with Postgres down nothing is written. | After a write, re-read through `refresh_overlay`/`promoted_strategies` and require `long_term` = `shadow`; otherwise retry each cycle and raise an alert item. |
| R3b-S6 | Should-fix | T5.6 | `apply_tuned_row` never bumps the version; `long_term_max_fires_per_day` = 1 equals `LONG_TERM_ROLLBACK`, so the boot would call it his rollback. | Bump `long_term`'s version on every automatic write; label automatic rows by their own source in `describe`. |
| R3b-S7 | Should-fix | T5.6 | The copied gate has an on-demand bypass (Run Council Now), a second path to paper. | No on-demand bypass; a test. |
| R3b-S8 | Should-fix | T5.6 | It writes to paper from day one with no record-only phase, against "shadow first". | A report mode first ("would pause" in the log and the alert) on the live ledger for N sessions, then act on his word (P24). |
| R3b-S9 | Should-fix | T5.6 | The failure check's inputs undefined; "cannot fire for months" not derived (9 sessions with a lot so far; the 30-session floor can be met about 17 Dec 2026). | Split T5.6a (loop side, verdict) and T5.6b (in-bot step); stale-mark rule from `quote_age_s`; `venue='webull'`; the B3 window; state the floor date and the loss size needed to fire. |
| R3b-S10 | Should-fix | T5.6 | The CLAUDE.md entry falls short of the file's convention; one switch for pause and switch. | Two switches (pause, switch), each with pin, rollback and boot line; rollback sets the switch false **and** `long_term_mode` `act` and restores a switched key; deployment order; supersede the SHADOW-AUTO-PROMOTE heading, the `apply_tuned_row` docstring and the `config.py` comment. |
| R3b-S11 | Should-fix | Section 3, T2.4 | Switches are `DEFAULTS` keys (bot-loaded); purchases open the live ledger read-write and run migrations. | Those rows "Yes (config)"; purchases run only from the main checkout, after a schema-version equality check, outside 09:30-16:00 — the named exception to rule 3. |
| R3b-S12 | Should-fix | T3.1 | "Close at its last bid" after 3 sessions out of band uses a stale price as a fill; carrying degraded P&L conflicts with "degraded periods are excluded"; a lot opened in a degraded session is undefined. | Out-of-band out-of-the-money lots marked at a conservative floor, labelled modelled; the share of net from modelled and stale prices shown; the carry rule is a dated operator decision with a CLAUDE.md note (P25); a lot opened in a degraded session is "not counted" with all its P&L. |
| R3b-S13 | Should-fix | T4.2 | For the in-bot strategies the live reason (the confidence gate) is dropped in the copies. | For the four in-bot strategies the histogram comes from the bot's own refusal records (`shadow_prediction`, 75 `opening_drive_confidence_refused` rows since 2 Nov); the copies serve rules only. |
| R3b-S14 | Should-fix | Section 0, P16 | No date for when the panel, alert and council appear; P16 can only switch to `long_term@one_a_day` (the one seed rule with a `paper_setting`). | A "when you will see it" row; P16 names the one candidate and says the trend-hold rule needs T5.4 code. |
| R3b-S15 | Should-fix | Section 5 | Missing decisions. | P24-P29: report mode first; the degraded-carry rule; banner or pop-up; the one resume command (`python -m tbot.storage.config_sync --set long_term_mode='"act"'`); whether a resume resets the window; separate pause and switch switches. |
| R3b-S16, S17 | Should-fix | Section 4 table, T5.6 | Missing writer/reader rows; "best rule" undefined; the permanent record has no location or key. | Add the rows; rank by S6 one-sided p, then by registration date; the audit table in the live database through a named migration, unique key (session date, action). |
| R3b-N | Notes | — | `validate_overlay` accepts `long_term_mode` = `shadow`; only `long_term_mode` is read live; the tier re-read is `engine.py:7749-7759` and `app.py:11314-11323`; recount "Yes" rows (11 or more); P4-C "one open lot" has no setting (new code or a capital-cap approximation); T3.5 and T4.2 share files (one group); P16-P18 times should be copied from the transcript; say why `parameter_tuner.demotion_verdict` (:796) is not reused. | Applied in Draft 5. |

**(c) Statistics and consistency, returned 17 Nov 2026 about 00:40 ET: NOT READY, 6
blocking, 17 should-fix, 10 notes.** All six are in Phases 3 and 5 (none in tonight's
wave 1). Recomputed and correct: session counts and dates; S6 power with both looks
7.4 / 45.5 / 86.5% at Sharpe 0.1 / 0.2 / 0.3, first look only 3.0 / 19.2 / 52.5%;
futility costs under 1 point of power and none of the error budget; Bonferroni over 14
holds under any correlation if each look is valid; the carry rule is calibrated under the
null; budget rows total $64.50-66.50 against $67.00.

| ID | Sev. | Task | Defect | Correction |
|---|---|---|---|---|
| R3c-B1 | Blocking | T3.2 S3-S6 | A refill chosen by its watched record is then judged on a window that includes that record: null pass 3.2-5.7% at the first look against 0.357%. | A rule's S5 and S6 clock starts the session after it fills a slot; its watched record is shown and never pooled into S5 or S6. Same for learner and council versions. |
| R3c-B2 | Blocking | T5.6, section 0, P17 | The statistical failure check is far too slow to protect paper: at Sharpe -0.2 a session the median firing is 181 sessions (about $14,500 of paper lost against a $2,000 envelope); at -0.1 it rarely fires in 2027. False firing on skewed nets 3.3-6.7% over 273 sessions. | Operator decision P24 (asked 17 Nov about 00:42 ET): a dollar risk trigger, the statistic, or both. State plainly: "the statistical pause is a slow backstop; the losing-streak and drawdown halts act within days." |
| R3c-B3 | Blocking | Section 3 | Circular: T3.2 needs T2.4 complete, but list C (row 2) is bought only when S6 is near. | T3.2 and T2.5 need "T2.4 row 1"; S6 needs "row 2"; T3.8 grows with row 4. |
| R3c-B4 | Blocking | T2.3, T3.7, section 6 | `long_term_max_hold_days` = 45, so list C is "not applicable" for `@one_a_day`, `@trendhold` and probably his rule; without list C the drift false proposal for overnight holders is 1-2% a window, outside the budget. | Power and error stated per rule type. Overnight holders: either a hold limit of 10 sessions or fewer for the candidate, or the plain statement "no out-of-sample regime check; drift false proposal 1-2% a window". Rules flat by the close use 30 single stratified sessions. |
| R3c-B5 | Blocking | T3.2 S5 | The "any time" confidence sequence with a plug-in SD falsely retires 8.5% (28.6% on skewed nets). | Safety net from the 30th exposure session, variance max(plug-in, a pre-registered floor) or an empirical-Bernstein sequence. Futility plus safety net retires about 24% of Sharpe-0.1 and 8% of Sharpe-0.2 rules; the 2.5% is the safety net alone. |
| R3c-B6 | Blocking | T3.1 | For rules flat by the close, degraded-day trades are not counted, so if chain failures follow load the judged sample leans to calm days (one model: an all-day mean of -0.027 SD read as +0.055, S6 pass 2.1%). | S6 reports the judged and calendar mix by realised-volatility quartile and a quartile-weighted mean, which must be above zero for rules flat by the close; degraded-day trades reported as a sensitivity. |
| R3c-S1-S17 | Should-fix | Several | Headline should expect only the first judgement in 2027 (even chance at about $120 a session at a $400 spread); S6 pass means about 10-45% real (central about 25%), not 30-90%; "92-98%" decomposed (about 96-99% with B1, B4, B6 fixed; about 100% if Phase R fails); a look with under 30 closed lots waits with no judgement spent; each slot carries 2 judgements; buy list C only at p ≤ 0.05/14 or t ≥ 1.28; canary = 10,000 null series per shape, pass at 46 or fewer false passes; above lag-1 autocorrelation 0.1 use the larger p of iid and a moving-block bootstrap (block 5); T5.6 is a risk control, not evidence; three alert wordings ("Paused by you", "Risk halt — not evidence the strategy failed", "Failure check fired"); the learner cannot deliver a judged rule this period and needs a defined split; last-registration dates by f; f must include the build and repair delay (judging from 1 Feb 2027 at 80%: 100th session about 30 Jul 2027); list C costs $7.80-10.50 and A/B are skipped at full price for power, not the floor; S2 z = 1.83 one-sided; define units for carried P&L; define "stretch insufficient" at the second look; T5.6 needs T3.4 and P10. | Applied in Draft 5. |
| R3c-N1-N10 | Notes | Several | f cut-offs 0.366 and 0.733; recount "Yes" rows; map every decision to a task; define terms (close-mark test, frozen split, outcome window, verdict row, paper session net, judgement; "watched" = "observed"; rename "family" to "rule group"); S6 inflation 1.2-3.1x; state the N in deflated Sharpe; T2.3 needs T1.6; spend alpha by look (optional); label list C's tier risk; use t quantiles, not z, where a plain t is shown. | Applied in Draft 5. |

### Requirements found during the build (17 Nov 2026, about 04:20 ET) — carry into the named tasks

| From | Requirement | Goes to |
|---|---|---|
| G1 verifier V3 | The rule's `paper_setting` is judged tighten-only and equal-to-the-strategy against the freeze taken when the rule was REGISTERED. The automatic switch must re-check both against the LIVE paper config at switch time before it writes (example: the operator's rollback row is fires = 1; a rule registered under fires 10 with value 5 would loosen paper). Test named after it. | T5.6 |
| G1 verifier V6 | A rule file's `origin` is self-declared. Ancestry (no machine-made lineage reaches paper) holds only if the AI proposer's and the council's intake stamp the origin from the inbox the file arrived through, never from the file. | T4.1, T4.2 |
| G5 reviewer | The bot's request limiter (`webull_chain._RollingRequestLimiter`) is not safe under threads. Preferred R4 design: only the dispatcher thread touches the limiter; workers only call the reader. A lock, if added, must cover `remaining` and `_absorb_ledger` too, and two lock levels need an `RLock`. | R4 |
| G4 verifier | The new conftest fixture keeps every test off the host's real free disk; a floor test opts out with `real_disk_floor`. | Any test touching purchases |
| Baseline suite | Two timing tests fail under load and pass alone; a staging suite may fail only these, each re-run alone. | All merges |

### Where the round 2 blocking findings were applied

| Finding | Applied in |
|---|---|
| Package location against the `research` guard | Phase 1 layout, T1.0 |
| R20/R21 never bind in the replay | T1.4 risk rules |
| Exit ladder skips live rungs; no config-to-rules function | T1.4 ladder changes, `exit_rules_from_config` |
| Pickers that do not exist or cannot take the instrument block | T1.3 table |
| Acceptance cannot be met | T1.4 acceptance (decision parity) |
| R3 shares the bot's request window | R3, P3 |
| `signal_desk` missing | T1.1, T1.3, T1.5, T3.7, T4.2, P19 |
| 200-session judgement depends on coverage; timeline | Sections 0 and 6 (f) |
| Dollar meaning of the detectable edge | Sections 0 and 6 |
| List C cannot test overnight rules | T2.3 (three blocks) |
| Degraded sessions dropped P&L | T3.1 (carry rule) |
| Family-wise count and skew | T3.2 (14 judgements), T1.6 (bootstrap, canary) |
