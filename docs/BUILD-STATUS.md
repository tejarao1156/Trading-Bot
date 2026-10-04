# Build status

**Updated 16:08:17 ET, Sun 04 Oct 2026.** Status only. The history, lessons, finished and queued lists are kept in [docs/audit/archive/](audit/archive/README.md).

<!-- COUNTS:BEGIN -->
| ✅ DONE | 🔄 RUNNING | 🟧 WAITING | ⬜ TO DO | **LEFT** | TOTAL |
|:-:|:-:|:-:|:-:|:-:|:-:|
| 177 | 6 | 2 | 70 | **78** | 255 |

**Before Monday's open: 1 to land** (MOVEMENT-GATE). The other 77 are backlog or need you (older audit findings, strategy ideas, follow-ups found by reviews, the real-money move): they do not block Monday.
<!-- COUNTS:END -->

## Your asks, checked against the code

69 distinct things you asked for since Sep 3: **27 delivered** (24 live, 3 answered), **33 partly delivered**, 3 being built, 3 queued, 1 built but switched off (the resting sell and stop at the broker), 1 refused by rule (ignoring robots.txt for X), 1 decided against (a second GEX source). **None was lost without a record.** Every one, in your words, with the evidence and what is still missing: [YOUR-REQUESTS.md](audit/archive/YOUR-REQUESTS.md).

## Merged lately

<!-- NOW:BEGIN -->
| | |
|---|---|
| Merged in the last 24 h (17) | DRIVE-EARLY-FOLLOW Sat 17:16 · UI-4 Sat 18:55 · IS-2 Sat 19:07 · ENTRY-ARMS-FOLLOW Sat 19:20 · TEST-ENV-1 Sat 19:32 · EV-1 Sat 19:46 · PROBE-WEBULL-PREMARKET Sat 19:58 · DRIVE-EARLY-FOLLOW-2 Sat 20:10 · EXV-4a-FOLLOW Sat 20:37 · NIGHT-2 Sat 21:51 · EV-2 Sat 22:29 · DRIVE-EARLY-FOLLOW-3 Sat 22:58 · LEARNING-STUDY Sun 01:17 · TEST-HYGIENE Sun 02:26 · SCRIPT-PROMOTIONS Sun 03:24 · DASH-PANELS Sun 03:37 · CAPITAL-CORE Sun 04:56 |
<!-- NOW:END -->

## Waiting to merge

Everything verified but not yet merged, everything still being built, and everything planned that is waiting on something. Read from the run journals and git every minute, so a commit cannot sit unmerged unseen.

<!-- MERGEQ:BEGIN -->
**1 verified commit(s) waiting to merge · 5 group(s) being built or verified · 9 planned · 0 refused by a verifier.** Read from the run journals and git every minute; main is at `cbebf30`.

| Verified, not merged | Commit | Run | Opus needed | Opus review | Where it is |
|---|---|---|---|---|---|
| CAPITAL-UI | `13a46b8` | 564d7eed-fee | no | - | waiting for the merge window |

| Being built or verified | Run | Stage |
|---|---|---|
| BREAKERS | acab854b-c8f | verify, last activity 20 min ago |
| EXV-FOLLOW | 19a429dd-2c5 | verify, last activity 15 min ago |
| DATA-HOUSEKEEPING | ec11603e-7ae | verify, last activity 11 min ago |
| OVN-A | 69541e2e-5dd | review, last activity 12 min ago |
| FLIP-A | 69541e2e-5dd | fix, last activity 16 min ago |

| Planned, not launched | What | Trigger |
|---|---|---|
| PM-C-FOLLOW | cap the armed premarket stage; recorder sidecar files | ready, deferred on purpose: after Monday (the premarket recorder ships OFF) |
| CAL-53 | Tesla Q3 earnings date from a primary source, plus CAL-52-FOLLOW (by Thu 8 Oct) | ready, deferred on purpose: needs the operator to read ir.tesla.com |
| O-B-FOLLOW | breaker docstring wording and one extra test | ready, deferred on purpose: after Monday (no behaviour change, low value) |
| WO-E-NR2-FOLLOW | rate-limiter edge cases | ready, deferred on purpose: after Monday's first sessions (it changes the limiter that protects the data key) |
| EXV-4a-FOLLOW-2 | book max(schedule, itemised + commission x contracts); latent: no commission is set on the live bot | ready, deferred on purpose: after Monday, before any commission is configured |
| OVERNIGHT-SHADOW | OVN-0 protocol design (stronger model) Monday in the session as research; OVN-A, FLIP-A, nightly rows, OVN-B (money-class), OVN-C after Monday's close (by first live row Tue 6 Oct) | ready, deferred on purpose: after Monday's close (market-hours rule); design Monday daytime |
| WAVE-S | ALL PENDING, wave S (not on the live path, safe before Monday): dashboard panels WB-E, PM-B, A18-UI, api-1#5, MC-1-FOLLOW, TEN-SEC display, EA-2-FOLLOW-2 dashboard half (one group, api.py/index.html/verify_ui.py); the learning-study group SIG5-C, SIG-5, SIG-2, LEARN-3; test and pipeline hygiene LOAD-FLAKES, FASTER-TESTS, CP1b-F4; scripts: promote why_no_order.sh and the open-rehearsal harness; research closures HOLD-STUDY, CR-6-FOLLOW; GEX-SECOND-SOURCE research || BUILDING: A1 LEARNING-STUDY (SIG5-C only; SIG-5, SIG-2, LEARN-3 are not study-only and wait for a decision) and A2 SCRIPT-PROMOTIONS; dashboard (S1) and test hygiene (S3) orders still being drafted (by Sun about 16:00 ET) | ready, deferred on purpose: launch Sunday morning once the weekly burst has aged out of the 5-hour window; must merge before the Sunday evening restart or wait for Monday night |
| WAVE-M | ALL PENDING, wave M (Mon 16:05 onward, after the close, each money-path group with an Opus review): OVN-0 design (Monday in the session as research), OVN-A and FLIP-A, OVN-B with its table, the money follow-ups IS-2-FOLLOW, EXV-4a-FOLLOW-2, O-B-FOLLOW and REHEARSAL-FOLLOW (BRK-CONN, MODEL-WAIT, PHASE-LOCK, ORDER-UNKNOWN), PM-C-FOLLOW, WO-E-NR2-FOLLOW, G-V1-FOLLOW, G-VENUE-2b with EXV-4, app-1#4, storage-config-mirror#11, CP1-2, LOG hygiene, G-S5 boot SHA, DRIVE-EARLY-FOLLOW leftovers || DRAFTED Sun 4 Oct (docs/audit/research/launch/wave-sat/waveM_drafts.json): six work orders M1 EXITS-FOLLOW, M2 BREAKERS, M3 LOOP-TIMING, M4 BOOT-AND-DISPLAY, M5 DATA-HOUSEKEEPING, M6 VENUE, all money path (Opus review each). File overlaps to rule on before launch: src/tbot/broker/webull.py and tests/test_exv4a_commission_floor.py (M1, M6), src/tbot/data/webull_quotes.py (M1, M2), src/tbot/app.py (M3, M4, M5: serialise or split). Several items need your call (listed in each order's needs_operator) (by Mon night to Tue morning) | ready, deferred on purpose: after Monday's close (market-hours rule) |
| WAVE-T | ALL PENDING, wave T/W (Tue and Wed nights): everything wave M did not fit in the weekly quota, the resting-stop family EXITS-v2 G-C/G-F/G-G and CP1b-F1/C2-F2 (only with your decision), WB-F then WO-SPOT after two full live-bars sessions (earliest Wed 7 Oct), OVN-C panels, FINAL-40 blind audit and CHECKPOINT-3 as read-only research in a market session (by Wed 7 Oct night; leftovers after the Thursday 06:00 quota reset) | ready, deferred on purpose: Tue 6 and Wed 7 Oct nights; WB-F and WO-SPOT wait for two clean live-bars sessions |

_Hold list (money-path groups that merge only after a clean Opus review): BREAKERS, DATA-HOUSEKEEPING, DRIVE-EARLY-FOLLOW, EXV-FOLLOW, IDENT-1-FOLLOW._

_5 older unmerged attempt(s) belong to groups the gate has since merged under another commit (superseded, not missing): DRIVE-EARLY-FOLLOW@98abaa2, REST3-25@783d623, REST3-25@de3cb89, REST3-26@d46de53, REST3-26@e9bc92b._
<!-- MERGEQ:END -->

## The bot

<!-- BOT:BEGIN -->
| | |
|---|---|
| Bot | live · loop live · level **L0** · market_open=False · profile paper · dry_run=False |
| Account | cash **$864.19** · equity $864.19 · open positions **0** |
| Agents and quota | **ONLINE** · 5-hour window 23% (resets Sun 17:00 ET) · week 77% (resets Thu 06:00 ET) · everything stops at 98% · at this week's pace 98% is crossed Mon 14:31 ET · work owed after a limit: 0 · pinged 42 s ago |
| Trades | **today: 0 bought** (0 open now, 0 closed today) · all time: webull 44 round trips (net $-135.81) · simulator 1 round trips (net $-65.08) |
| Option data | webull_chain **healthy** · book age 172944s (measured) |
| Code | `main` 852e636 ≠ `base_tsla` cbebf30 · the running bot booted on `f98a6f6` (**newer code merged, restart pending**) |
<!-- BOT:END -->

## What is left

<!-- BOARD:BEGIN -->
### 🔄 Running now: 6 run(s), 0 agent(s) working

| ETA (ET) | ID | What | State |
|---|---|---|---|
| est. Sun 16:48 | `WAVE-M-BREAKERS` | Wave M build A (money path): a DNS or connection-error burst at the open costs th... | running: verify |
| est. Sun 16:48 | `WAVE-M-EXV` | Wave M build: EXV-FOLLOW (money path): the exits follow-ups (IS-2-FOLLOW, EXV-4a-... | running: verify |
| est. Sun 16:48 | `WAVE-M-HK` | Wave M build: DATA-HOUSEKEEPING (money path): PM-C-FOLLOW, WO-E-NR2-FOLLOW (the l... | running: verify |
| est. Sun 17:23 | `WAVE-FLIP-A` | FLIP-A reversal shadow replay (not money path), built in parallel with OVN-A and ... | running: fix |
| est. Sun 18:08 | `WAVE-OVN-A` | OVN-A overnight shadow replay (not money path): at 15:45 the bot's own picker cho... | running: review |
| est. Sun 20:08 | `MOVEMENT-GATE` | Movement/catalyst gate (operator: make sure it moves up or down; no news yet mean... | running: planning |

### 🟧 Waiting to merge or another round: 2

| ETA (ET) | ID | What | State |
|---|---|---|---|
| est. Sun 16:48 | `CAPITAL-UI` | The display half of the capital ledger: a running balance column in the Trades li... | verified safe, in the merge queue |
| — | `RM-E` | Real-money wave 2: Webull adapter live-account reader, LIVE_ENDPOINTS, allowed_en... | merged 56b3770 |

### ⬜ Still to do, line by line: 70

| # | ID | What |
|---|---|---|
| 1 | `EXITS-v2 G-C` | Resting stop at Webull (restores venue-side protection, V6) |
| 2 | `EXV-4` | lot_is_clear fail-closed; persist fee_basis; commission object |
| 3 | `CP1b-F1` | Exits are not protected at Webull: the resting stop is off (since the 21 Sep decision). If the bot process dies holdi... |
| 4 | `G-S5` | Recording survives a feed freeze + code version (SHA) logged at boot (release gates 6, 7) |
| 5 | `EXITS-v2 G-F` | Trailing stop, venue side: move a resting stop up at Webull (the in-process trailing stop is TRAIL-LIVE, building now) |
| 6 | `EXITS-v2 G-G` | Trend exit |
| 7 | `SIG-5` | SIG5-R: MACD view rule, crossing age and bar-source vocabulary (design done 18:25); SIG5-L (the lab) follows on a lat... |
| 8 | `SIG-2` | Switch on the formal per-signal pass/fail study (L4: reading_prior has 0 verdicts, no caller outside tests); first jo... |
| 9 | `LOAD-FLAKES` | Two tests time out only under heavy machine load (test_webull_chain_suite_isolation inner pytest at 300 s; the node -... |
| 10 | `G-V1-FOLLOW` | G-V1 verifier follow-ups (non-blocking): N1 app._venues_of still spells the real-desk rule itself (design says call r... |
| 11 | `api-1#5` | A held contract that is expired, has no bid, or has no mark this cycle. |
| 12 | `app-1#4` | A held contract is expired or bidless for STRANDED_AFTER_CYCLES. Engine.tick writes it down to 0.0 in a local `marks`... |
| 13 | `LEARN-SPEEDUP` | Learning speed-up L3-L6 (L1 and L2 are building now: see their own rows) |
| 14 | `LEARN-1` | DESIGN: should each strategy's own graded record gate its own decisions (today only the opening drive's does) |
| 15 | `A18-UI` | Second half of A18 (first half merged): a dedicated balance-age field on /api/webull and the venue panel |
| 16 | `LOG-CYCLE-ERRORS` | The cycle log line counts 'nothing to trade' notes as errors: 'errors 2' on every healthy cycle (28 Sep 10:00-16:00: ... |
| 17 | `LOG-SPLIT-VENUE-SPAM` | Six 21-Sep lessons correctly set aside as split-venue are re-announced as a WARNING on every calibration read: 2,724 ... |
| 18 | `LEARN-3` | Empty reflection table with no writer (lessons.json is the real store): remove or wire |
| 19 | `CP1-2` | Checkpoint 1: every boot logs the same ERROR for 3 legacy 'simulator' fills from 22 Sep (correctly excluded, cash exa... |
| 20 | `storage-config-mirror#11` | A TBOT_* key that is present only in .env, not in the launchd or host environment, also has a settings row. |
| 21 | `HOLD-STUDY` | The old-vs-new 'shorter hold?' replay study. Limit found by CR-6: on 25 Sep the rebuilt bars' open (385.37) disagrees... |
| 22 | `CR-6-FOLLOW` | CR-6 follow-ups (verifier, non-blocking): the loader has no caller yet (scripts/controlled_replay.py must call load_s... |
| 23 | `G-VENUE-2b` | Engine half of V7 (fill-less discovered orders get an order record, engine.py:1712) building now; fee_basis persisten... |
| 24 | `REAL-MONEY-SWITCH` | Real-money switch waves 2-6 (RM-C..RM-K); wave 1 (RM-A, RM-B) has its own rows |
| 25 | `RM-C` | RM-C: real-money refusals in money_gate.py, opening_drive.py, signal_desk.py |
| 26 | `RM-D` | RM-D: the production venue row in broker/registry.py (unarmed) |
| 27 | `RM-F` | RM-F: real-money config keys and bounds (config.py) |
| 28 | `RM-G` | RM-G: engine.py _account_state reads the venue's account figures; first builds RM-E's missing piece (broker/base.py a... |
| 29 | `CHECKPOINT-3` | Checkpoint 3 (read-only): upstream/downstream sync of the 15 groups merged Mon evening (writer, reader, restart, per-... |
| 30 | `FINAL-40` | Blind line-by-line re-audit of the finished code, fix survivors |
| 31 | `ACCURACY-FEATURES` | Accuracy features (proposal, operator's decision): live data everywhere, a graded direction signal, smarter contracts... |
| 32 | `CAPITAL-POLICY` | Capital policy (operator requirement): high-water mark; 90% of profit above the mark swept to the operator, 10% kept ... |
| 33 | `CONFIDENCE-MODEL` | Confidence number that decides when to trade, replacing fixed timers (operator, 29 Sep): chance TSLA is higher/lower ... |
| 34 | `DAILY-TARGET` | Daily profit ceiling (operator: aim $500): a stop-for-the-day rule beside the $30 daily loss cap and the 3-losing-day... |
| 35 | `DATA-NEEDS` | Operator: know where TSLA is going (calls if up, puts if down); consolidate the data needed and real-time sources. In... |
| 36 | `HIST-QUOTES` | Operator decision: buy a bounded slice of historical option quotes (about $25-40 estimated) to answer the early-clock... |
| 37 | `IBKR-MIGRATION` | Operator plan: move from Webull to IBKR later, once results are proven. Changes: a new IBKR adapter behind the broker... |
| 38 | `LLM-INTEGRATION` | Operator ask (Sun 4 Oct): integrate MiMo 2.6 Pro, with detailed reasoning, every place it can be used, all edge cases... |
| 39 | `LLM-VALUE-STUDY` | Operator ask (Sun 4 Oct): does an LLM add value in predicting, picking trades and exits, and what would the live inte... |
| 40 | `OVERNIGHT-SHADOW` | The integration plan for your overnight and flip ask, ONE row for five steps (docs/audit/research/overnight-and-rever... |
| 41 | `PUT-SPREADS` | Defined-risk put/call debit spreads as the cost-side alternative to a single long option (lesson 12): buy the option,... |
| 42 | `REAL-MONEY-CRITERION` | Operator's real-money criterion: 10 trading days of paper profits plus the money confidence showing it makes money. S... |
| 43 | `SCALPER-MODE` | Minute-scale scalping mode (operator, accepted into the backlog Wed 30 Sep): buy a dip, sell the bounce within 1-3 mi... |
| 44 | `SMART-EXIT` | Smart exit (operator, 29 Sep): replace the fixed +50% target and the 2-hour clock with a real-time decision every min... |
| 45 | `TRADE-POSTMORTEM` | Operator (29 Sep): 'try ways; if losing money understand, if making money understand, so that in future you make no m... |
| 46 | `UI-ARM-BUTTON` | UI button to arm/disarm a paper strategy (operator ask). Conflicts with CLAUDE.md section 7 (dashboard read-only, tes... |
| 47 | `UI-COCKPIT` | UI revamp (proposal, operator's decision): a cockpit that answers 'any trades / why not / profit today' at a glance: ... |
| 48 | `WB-F` | WB-F: remove the stockanalysis.com bars once Webull bars are verified live |
| 49 | `WO-SPOT` | Remove the other price sources Webull now replaces: stockanalysis.com (bars + spot) and Pyth spot (operator 22:3x: 'i... |
| 50 | `CAL-52-FOLLOW` | From the CAL-52 Opus review: the code comment says the 8-K was 'accepted 13:04:26 UTC' but the raw SEC field read 17:... |
| 51 | `CP1b-F4` | Release gate 2 flags RL-1: merged as a clean copy byte-identical (src + tests) to the verified 613e16b, minus the ver... |
| 52 | `MC-1-FOLLOW` | Add the money-confidence banner to scripts/verify_ui.py's PANELS so the browser check covers it; store each trade's c... |
| 53 | `OB-RESIDUAL` | Disclosed residual of the O-B breaker (Opus and verifier agree; nothing to build): when endpoints fail independently ... |
| 54 | `PYTH-403` | Pyth refuses ONLY its price endpoint (/v2/updates/price/latest) with HTTP 403 since Mon 28 Sep 01:14 ET (200 before; ... |
| 55 | `CAL-53` | Confirm Tesla's Q3 2026 EARNINGS date from a primary source and edit its calendar entry. Today it says Wed 21 Oct 16:... |
| 56 | `EA-2-FOLLOW-2` | From the EA-2-FOLLOW-1 Opus review (none blocks): the ledger-wait bound is '0.10 s plus one write operation' not 'plu... |
| 57 | `GEX-SECOND-SOURCE` | A second GEX source or cross-check (you asked for multiple GEX sources on Sep 3 and 9): the single source costs the d... |
| 58 | `IS-2-FOLLOW` | From the IS-2 Opus review (SAFE TO MERGE; none blocks): (1) the capability-event write has no time bound: if another ... |
| 59 | `MARKETDATA-FLAG` | TBOT_ALLOW_MARKETDATA is set in .env but read by nothing (no marketdata.app client exists): either build the switch y... |
| 60 | `O-B-FOLLOW` | From the O-B third Opus review (none blocks): (C1) the breaker_deadline docstring, the module docstring and the prope... |
| 61 | `PM-C-FOLLOW` | From the PM-C Opus review (none blocks; it ships OFF): the armed stage costs time in proportion to the news-cluster c... |
| 62 | `REHEARSAL-FOLLOW` | From the Monday rehearsal, one bundled row (details in docs/audit/research/monday-rehearsal.md section 6): money-path... |
| 63 | `TUNNEL-URL` | The public dashboard URL you asked for on Sep 22 is recorded nowhere, the Cloudflare quick tunnel holds no connection... |
| 64 | `WO-E-NR2-FOLLOW` | From the WO-E-NR2 Opus review (none blocks): (C1) a wall-clock jump forward of 180 s or more then back within a minut... |
| 65 | `EXV-4a-FOLLOW-2` | From the EXV-4a-FOLLOW Opus review (SAFE TO MERGE; latent, never reached with no commission): max(schedule fee, venue... |
| 66 | `SIG-3` | DECISION: may RSI/MACD alone open a trade? Today no (chart-only cap 0.32 vs 0.40 bar). Recommended: keep the cap unti... |
| 67 | `SIG-4` | DECISION: trade the inverted RSI rule? Live record 62/59 (51%, coin flip). Recommended: no |
| 68 | `C2-F2` | Webull resting stop still off while Webull is the only data source (design D2 said turn it on with the Webull-only go... |
| 69 | `DRIVE-REFUSAL-DETAIL` | When the drive fires but select_contract returns nothing, log and serve WHICH filter emptied the list, with counts (p... |
| 70 | `FASTER-TESTS` | Speed up every build (operator: why so slow in parallel?): the full suite (~7,700 tests, 7-12 min) runs ~5 times per ... |

_Finished work: [docs/audit/archive/COMPLETED.md](audit/archive/COMPLETED.md)._
<!-- BOARD:END -->

## Needs you

| # | What | If you say nothing |
|---|---|---|
| 1 | **Keep the Mac plugged in with the lid OPEN: tonight, all weekend and Monday 07:00 to 16:00 ET.** A closed lid sleeps it even with `caffeinate` running; that is why the bot did not run on Friday, and it would also freeze every build and timer | it must be awake |
| 2 | **Tesla's Q3 earnings date.** The calendar says Wed 21 Oct after the close, not verified at source (ir.tesla.com refuses automated access; aggregators say 21 or 28 Oct). Please open Tesla's investor-relations page in a browser and tell me the announced date before Thu 8 Oct | if the date passes unconfirmed the earnings alarm fires on 21 Oct |
| 3 | `.env` lines that are yours to set: `TBOT_NOTIFY_WEBHOOK_URL=` (push alerts); install the nightly learning job (launchd; nothing schedules it today); `TBOT_EXIT_ARMS_ENABLED=true` only after EA-2-FOLLOW is fixed | all stay off |
| 4 | Webull's own resting stop order stays **off** (the default since 21 Sep) | stays off |
| 5 | Real-money broker, Webull or IBKR? Above $1,000 and under $25,000 a cash account is needed. Real-money design choices D1 to D9 are defaulted to the design's recommendations; change any before real money is ever switched on | decide before any real-money work |
| 6 | A UI button to arm or disarm a strategy, and the $500-a-day aim | no button; switches stay settings that I change |
| 7 | Historical option quotes (about $25 to $40): a purchase from your Databento grant. The read-only Webull data-key probe (pre-market price, SPY/QQQ; data requests only, no orders) runs Mon 5 Oct 04:05 ET without asking | no purchase |
| 8 | Rotate the credentials that were pasted into chat (Supabase, OpenRouter, Cloudflare) | not blocking |
| 9 | X's official paid API is the only allowed route to X posts (its robots.txt forbids scraping and CLAUDE.md section 8 stops me); say "X API" and I price it | no X data |
| 10 | Profit-sharing rule (your 29 Sep description): three settings, built as paper bookkeeping that records only: settlement period weekly (Friday close), realised profit only, run on paper now | I build it with those three defaults |
| 11 | A second GEX source (you asked on Sep 3 and 9) | I build a cross-check from the Webull chain's own greeks |
| 12 | Pyth (the second stock-price source) has refused its price endpoint with HTTP 403 since Mon 28 Sep while its directory still answers: check the Pyth API key (expired, revoked or plan change); until then the spot price runs on one source | I look at replacing Pyth |
| 13 | **Capital: YOU run two commands (merged and live; the safety layer would not let me write your live ledger).** From the repository folder, any time the market is closed: `./.venv/bin/python -m tbot.capital release-reserve 175.11` then `./.venv/bin/python -m tbot.capital add 135.82`, then `./.venv/bin/python -m tbot.capital status` to see the result. They count from Monday's session. Dry run first if you like: add `--dry-run`. Result measured on a copy: book $1,000.01, reserve 0, per-trade cap $250.00. What a $1,000 base loosens: losing-day limit $100 to $131.09; daily kill switch $344.54 to $500; rule R7 $34.45 to $50; buying power $689 to $1,000; profit is set aside again only at a base of $1,310.93. Same verb, amount and day twice needs `--again` | nothing changes: Monday trades at the $172 cap |

## In-session authorisations

The rule (CLAUDE.md): on a trading day, 09:30 to 16:00 ET, nothing is built, reviewed, verified or merged unless the operator names one item. The authorisation, its time and the operator's words are recorded here, and it covers only that item; every other gate still applies.

| When | Item | The operator's words | Scope |
|---|---|---|---|
| Thu 1 Oct 23:32 ET | **UI-3, the tabbed dashboard** | "it has to get deployed before market opens" | Merge through the gate in the 07:10 to 08:30 ET window on Fri 2 Oct, and only if it verifies after 08:30 with the in-session switch until 09:15 ET; restart through the blue-green script while flat. Done (merged 01:41 ET Fri) |
| Thu 1 Oct 09:27 ET | **R17D** (deliveries blackout intraday-only, the drive's budget share, the earlier flatten) | "start and safe merge even" | Build, review, verify and merge during that session; every gate applies; restart only while flat. Done |

Nothing is authorised now. On Fri 2 Oct 02:02 ET the operator wrote "This is not just research, it is implementation as well."; it named no item, so builds froze at 09:20 as the rule says.

---

Where the rest is: [finished work](audit/archive/COMPLETED.md) · [everything still to do](audit/archive/TODO.md) · [the weekend and Monday plan](audit/research/launch/MONDAY-RUNBOOK.md) · [numbered plan and log](audit/TRACKER.md) · [the journal](audit/archive/JOURNAL.md) · [the old page, split by heading](audit/archive/build-status-2026-10-03/README.md)
