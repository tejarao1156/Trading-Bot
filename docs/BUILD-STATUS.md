# Build status

**Updated 23:05:19 ET, Mon 12 Oct 2026.** Status only. The history, lessons, finished and queued lists are kept in [docs/audit/archive/](audit/archive/README.md).

<!-- COUNTS:BEGIN -->
| ✅ DONE | 🔄 RUNNING | 🟧 WAITING | ⬜ TO DO | **LEFT** | TOTAL |
|:-:|:-:|:-:|:-:|:-:|:-:|
| 189 | 0 | 3 | 87 | **90** | 279 |

**Before Monday's open: 0 to land** (). The other 90 are backlog or need you (older audit findings, strategy ideas, follow-ups found by reviews, the real-money move): they do not block Monday.
<!-- COUNTS:END -->

## Antigravity: what each builder is doing now

<!-- AGY:BEGIN -->
_Read live from each builder's clone, message queue and run log at 23:05:21 ET; refreshed with this page every minute. Antigravity builds on its own quota; Claude validates and the gate merges._

| Task | State | Doing now (the builder's own words) | Commits ahead of base | Files changed (not committed) | Last activity |
|---|---|---|---|---|---|
| **AUDIT-LEARN** | built: report ready | started / no tests yet / reading code | none | none | 190 h ago |
| **AUDIT-RISK** | built: report ready, commit 42290f1 | environment verified, starting read-only audit of risk, engine, exits and broker / 0/0 / auditing src/tbot/risk/ | `42290f1 docs: add audit findings` | none | 190 h ago |
| **LLM-SHADOW** | built: report ready, commit f9c1e6d | H1d committed (362a485): breaker admits single probe on half-open / 113/113 gate tests passing / H1e: verifier test gaps F1-F5 | `f9c1e6d Add config switches for jev lower and raise`<br>`c97e58f Update dead symbols baseline`<br>`df4b659 Fix LLM budget and hours issues` | none | 167 h ago |
| **NEWS-SWITCH-TESTFIX** | built: report ready | log: {"event":"result","result":{"conversation_id":"3041365c-d42c-4ef7-8223-6a14efa234cc","status":"SUCCESS","response":"","duration_seconds":169.818863,"num_turns":1,"us | `d096345 NEWS-SWITCH-TESTFIX: the switch's default-off tests no longer ` | `tests/test_news_widened_direction_enabled_config.py` | 186 h ago |
| **AUDIT-DATA** | HELD: paused Mon 5 Oct 05:0x: Gemini allowance goes to LLM-SHADOW (the Jev work) and NEWS-SWITCH-TESTFIX first; resume later if quota remains | Read rules and verified environment / 0/0 / Start blind audit of src/tbot/data/, src/tbot/compute/, src/tbot/storage/ | none | none | 186 h ago |
| **AUDIT-WEB** | HELD: paused Mon 5 Oct 05:0x: Gemini allowance goes to LLM-SHADOW (the Jev work) and NEWS-SWITCH-TESTFIX first; resume later if quota remains | Started reading task and rules / N/A / Next: auditing src/tbot/web/api.py and static/index.html | none | none | 190 h ago |
| **FASTER-TESTS** | HELD: paused Mon 5 Oct 05:0x: Gemini allowance goes to LLM-SHADOW (the Jev work) and NEWS-SWITCH-TESTFIX first; resume later if quota remains | started; read AGENT-TASK/CLAUDE.md; STEP0 + import path OK / n/a (measurement task) / baseline serial run, then static parallel-safety read | none | none | 186 h ago |
| **LOAD-FLAKES** | idle (no activity for 11555 min) | queue round-trip test / 0/0 / nothing | `c4de70a LOAD-FLAKES: wrap fixed subprocess timeouts in test_exit_arms_` | none | 192 h ago |

_Prepared clones with no work yet: NEWS-SWITCH, OVN-A-FIX, REVIEW-NEWS-FIXES._
<!-- AGY:END -->

## <span style="color:#d4002a">🔴 IMPORTANT: do these first</span>

<!-- PRIO:BEGIN -->
<span style="color:#d4002a">**Only what is running or waiting to merge is listed here.** Claude writes the requirements and validates every commit (independent reviews, a verifier that reinstates each defect, an Opus review on money-path code) whoever built it.</span> Order and reasons: [docs/audit/priorities.json](audit/priorities.json).

| # | | ID | Why it matters | Built by | State | ETA (ET) |
|--:|:-:|---|---|---|---|---|
| 20 | 🟠 | **`WAVE-OVN-A`** | Looking for a strategy with an edge, because the opening drive loses about 7.6 basis points a fire after costs: the overnight shadow. | Claude (built); Antigravity (test fix, queued) | merge gate refused 02:01: CONFLICT against current base_tsla — need... | est. Tue 01:20 |
| 21 | 🟠 | **`OVN-A-FIX`** | One decorative test makes the merge gate refuse the overnight shadow; this rewrites it so the shadow can merge Monday evening. | Antigravity (ready: waits for the paste) | merge gate refused 02:01: CONFLICT against current base_tsla — need... | est. Tue 01:20 |

_21 more important item(s) are queued next: they head the 'Still to do' list below, marked 🔴. 8 important item(s) are finished and kept at the bottom of the board for reference._
<!-- PRIO:END -->

## Your asks, checked against the code

69 distinct things you asked for since Sep 3: **27 delivered** (24 live, 3 answered), **33 partly delivered**, 3 being built, 3 queued, 1 built but switched off (the resting sell and stop at the broker), 1 refused by rule (ignoring robots.txt for X), 1 decided against (a second GEX source). **None was lost without a record.** Every one, in your words, with the evidence and what is still missing: [YOUR-REQUESTS.md](audit/archive/YOUR-REQUESTS.md).

## Waiting to merge

Everything verified but not yet merged, everything still being built, and everything planned that is waiting on something. Read from the run journals and git every minute, so a commit cannot sit unmerged unseen.

<!-- MERGEQ:BEGIN -->
**1 verified commit(s) waiting to merge · 0 group(s) being built or verified · 9 planned · 0 refused by a verifier.** Read from the run journals and git every minute; main is at `7764ab8`.

| Verified, not merged | Commit | Run | Opus needed | Opus review | Where it is |
|---|---|---|---|---|---|
| OVN-A | `9f40a01` | 808aa019-e77 | no | - | waiting for the merge window |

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
| Account | cash **$519.99** · equity $519.99 · open positions **0** |
| Agents and quota | **AUTH** · 5-hour window 0% (resets Fri 14:00 ET) · week 0% (resets Thu 06:00 ET) · everything stops at 95% · work owed after a limit: 0 · pinged 60 s ago |
| Trades | **today: 0 bought** (0 open now, 0 closed today) · all time: webull 54 round trips (net $-480.01) · simulator 1 round trips (net $-65.08) |
| Option data | webull_chain **healthy** · book age 25344s (measured) |
| Antigravity | `AUDIT-DATA` 0 commit(s), no report · `AUDIT-LEARN` 0 commit(s), report · `AUDIT-RISK` 1 commit(s), report · `AUDIT-WEB` 0 commit(s), no report · `FASTER-TESTS` 0 commit(s), no report · `LLM-SHADOW` 11 commit(s), report · `LOAD-FLAKES` 1 commit(s), report · `NEWS-SWITCH-TESTFIX` 1 commit(s), no report · `NEWS-SWITCH` 0 commit(s), no report · `OVN-A-FIX` 0 commit(s), no report · `REVIEW-NEWS-FIXES` 0 commit(s), no report · supervisor **running** · it builds in its own clone and never merges; Claude validates and the gate merges |
| Code | `main` 7764ab8 = `base_tsla` 7764ab8 · the running bot booted on `7764ab8` (same code) |
<!-- BOT:END -->

## What is left

<!-- BOARD:BEGIN -->
### 🔄 Running now: 0 run(s), 0 agent(s) working

_nothing is running_

### 🟧 Waiting to merge or another round: 3

| ETA (ET) | ID | What | Built by | State |
|---|---|---|---|---|
| est. Tue 01:20 | 🔴 `WAVE-OVN-A` | OVN-A overnight shadow replay (not money path): at 15:45 the bot's own picker cho... | Claude (built); Antigravity (test fix, queued) | merge gate refused 02:01: CONFLICT against current ba... |
| est. Tue 01:20 | 🔴 `OVN-A-FIX` | Rewrite the one decorative test the verifier found in OVN-A (test_a_look_taken_wi... | Antigravity (ready: waits for the paste) | merge gate refused 02:01: CONFLICT against current ba... |
| — | `RM-E` | Real-money wave 2: Webull adapter live-account reader, LIVE_ENDPOINTS, allowed_en... | Claude | merged 56b3770 |

### <span style="color:#d4002a">🔴 Important, queued next (21)</span>

| # | ID | What | Built by |
|---|---|---|---|
| 1 | **`ENTRY-TIMING`** | Entry timing: the drive buys after the move. Test fading, waiting for confirmation and pre-move entries on the record... | Antigravity or Claude (quota) |
| 2 | **`LLM-GATE`** | Wave L1 LLM-GATE (money path by file rule, restrictive only): hours from the exchange calendar, pinned model and pric... | Claude built it (86b0f9c); Antigravity applies the fixes inside the sidecar branch |
| 3 | **`LLM-SHADOW`** | Wave L2 LLM-SHADOW (money path because it opens the live ledger read-only): separate sidecar process with its own llm... | Antigravity (ready: waits for the paste in window 1) |
| 4 | **`REVIEW-NEWS-FIXES`** | Independent Opus-grade money-path review of the headline fixes (1a937f8), read-only, run on Antigravity's quota with ... | Antigravity (Claude Opus 5.5 through Antigravity; read-only) |
| 5 | **`LLM-VIEW`** | Wave L3 LLM-VIEW (display only): model panel on /api/router and the page, unknown shown as unknown | Antigravity (planned) |
| 6 | **`LLM-OPS`** | Wave L6 LLM-OPS (F17): alerts once a day without prompt text, a silence watcher for a dead sidecar, the scheduler for... | Antigravity (planned) |
| 7 | **`REHEARSAL-FOLLOW`** | From the Monday rehearsal, one bundled row (details in docs/audit/research/monday-rehearsal.md section 6): money-path... | Claude |
| 8 | **`SMART-EXIT`** | Smart exit (operator, 29 Sep): replace the fixed +50% target and the 2-hour clock with a real-time decision every min... | Claude |
| 9 | **`EXITS-v2 G-C`** | Resting stop at Webull (restores venue-side protection, V6) | Claude |
| 10 | **`LEARN-SPEEDUP`** | Learning speed-up L3-L6 (L1 and L2 are building now: see their own rows) | Claude |
| 11 | **`CONFIDENCE-MODEL`** | Confidence number that decides when to trade, replacing fixed timers (operator, 29 Sep): chance TSLA is higher/lower ... | Claude |
| 12 | **`SIG-2`** | Switch on the formal per-signal pass/fail study (L4: reading_prior has 0 verdicts, no caller outside tests); first jo... | Claude |
| 13 | **`AUDIT-RISK`** | Second-model blind audit of the order path: risk rules R1 to R17, the engine tick, exits and the broker adapters; rea... | Antigravity (ready; read-only audit, a second model family's opinion) |
| 14 | **`AUDIT-DATA`** | Second-model blind audit of the data layer: Webull chain and bars, quotes, news, calendars, breakers, rate limiter, t... | Antigravity (ready; read-only audit, a second model family's opinion) |
| 15 | **`AUDIT-LEARN`** | Second-model blind audit of learning and decisions: calibration, reflection, shadow, sample floors, point-in-time gat... | Antigravity (ready; read-only audit, a second model family's opinion) |
| 16 | **`LLM-CLOCK`** | Wave L7a LLM-CLOCK (F18 to F20, behind a switch): the 15-minute tape view, the would-cancel ledger (display only) and... | Antigravity (planned) |
| 17 | **`LLM-NEWS-PLUS`** | Wave L7b LLM-NEWS-PLUS (F21 to F23, behind a switch): the news outcome ledger (the baseline the models must beat), th... | Antigravity (planned) |
| 18 | **`LLM-REGEX-GAP`** | Wave L7c LLM-REGEX-GAP (F24, behind a switch): finds headlines the keyword reader misses; a human merges any fix as p... | Antigravity (planned) |
| 19 | **`NEWS-RULES-2`** | Wave L5b NEWS-RULES-2 (F26, money path): more plain-code news rules; caps that only lower a score go live, new direct... | Antigravity builds, Claude and Opus validate (planned) |
| 20 | **`CONF-RECORD`** | Wave L8 CONF-RECORD (F27, money path): record the full confidence breakdown and the story id with every order, so you... | Antigravity builds, Claude and Opus validate (planned) |
| 21 | **`LLM-CHIPS`** | Wave L3b LLM-CHIPS (F28, behind a switch): model chips beside the bot's own news, drive and signal readings; counts a... | Antigravity (planned) |

### <span style="color:#7a7f87">⚪ Later: take these up once the important items are done (66)</span>

| # | ID | What | Built by |
|---|---|---|---|
| 1 | `EXV-4` | lot_is_clear fail-closed; persist fee_basis; commission object | Claude |
| 2 | `CP1b-F1` | Exits are not protected at Webull: the resting stop is off (since the 21 Sep decision). If the bot process dies holdi... | Claude |
| 3 | `G-S5` | Recording survives a feed freeze + code version (SHA) logged at boot (release gates 6, 7) | Claude |
| 4 | `EXITS-v2 G-F` | Trailing stop, venue side: move a resting stop up at Webull (the in-process trailing stop is TRAIL-LIVE, building now) | Claude |
| 5 | `EXITS-v2 G-G` | Trend exit | Claude |
| 6 | `SIG-5` | SIG5-R: MACD view rule, crossing age and bar-source vocabulary (design done 18:25); SIG5-L (the lab) follows on a lat... | Claude |
| 7 | `G-V1-FOLLOW` | G-V1 verifier follow-ups (non-blocking): N1 app._venues_of still spells the real-desk rule itself (design says call r... | Claude |
| 8 | `api-1#5` | A held contract that is expired, has no bid, or has no mark this cycle. | Claude |
| 9 | `app-1#4` | A held contract is expired or bidless for STRANDED_AFTER_CYCLES. Engine.tick writes it down to 0.0 in a local `marks`... | Claude |
| 10 | `LEARN-1` | DESIGN: should each strategy's own graded record gate its own decisions (today only the opening drive's does) | Claude |
| 11 | `A18-UI` | Second half of A18 (first half merged): a dedicated balance-age field on /api/webull and the venue panel | Claude |
| 12 | `LOG-CYCLE-ERRORS` | The cycle log line counts 'nothing to trade' notes as errors: 'errors 2' on every healthy cycle (28 Sep 10:00-16:00: ... | Claude |
| 13 | `LOG-SPLIT-VENUE-SPAM` | Six 21-Sep lessons correctly set aside as split-venue are re-announced as a WARNING on every calibration read: 2,724 ... | Claude |
| 14 | `LEARN-3` | Empty reflection table with no writer (lessons.json is the real store): remove or wire | Claude |
| 15 | `CP1-2` | Checkpoint 1: every boot logs the same ERROR for 3 legacy 'simulator' fills from 22 Sep (correctly excluded, cash exa... | Claude |
| 16 | `storage-config-mirror#11` | A TBOT_* key that is present only in .env, not in the launchd or host environment, also has a settings row. | Claude |
| 17 | `HOLD-STUDY` | The old-vs-new 'shorter hold?' replay study. Limit found by CR-6: on 25 Sep the rebuilt bars' open (385.37) disagrees... | Claude |
| 18 | `CR-6-FOLLOW` | CR-6 follow-ups (verifier, non-blocking): the loader has no caller yet (scripts/controlled_replay.py must call load_s... | Claude |
| 19 | `G-VENUE-2b` | Engine half of V7 (fill-less discovered orders get an order record, engine.py:1712) building now; fee_basis persisten... | Claude |
| 20 | `REAL-MONEY-SWITCH` | Real-money switch waves 2-6 (RM-C..RM-K); wave 1 (RM-A, RM-B) has its own rows | Claude |
| 21 | `RM-C` | RM-C: real-money refusals in money_gate.py, opening_drive.py, signal_desk.py | Claude |
| 22 | `RM-D` | RM-D: the production venue row in broker/registry.py (unarmed) | Claude |
| 23 | `RM-F` | RM-F: real-money config keys and bounds (config.py) | Claude |
| 24 | `RM-G` | RM-G: engine.py _account_state reads the venue's account figures; first builds RM-E's missing piece (broker/base.py a... | Claude |
| 25 | `CHECKPOINT-3` | Checkpoint 3 (read-only): upstream/downstream sync of the 15 groups merged Mon evening (writer, reader, restart, per-... | Claude |
| 26 | `FINAL-40` | Blind line-by-line re-audit of the finished code, fix survivors | Claude |
| 27 | `ACCURACY-FEATURES` | Accuracy features (proposal, operator's decision): live data everywhere, a graded direction signal, smarter contracts... | Claude |
| 28 | `CAPITAL-POLICY` | Capital policy (operator requirement): high-water mark; 90% of profit above the mark swept to the operator, 10% kept ... | Claude |
| 29 | `DAILY-TARGET` | Daily profit ceiling (operator: aim $500): a stop-for-the-day rule beside the $30 daily loss cap and the 3-losing-day... | Claude |
| 30 | `DATA-NEEDS` | Operator: know where TSLA is going (calls if up, puts if down); consolidate the data needed and real-time sources. In... | Claude |
| 31 | `EXV-FOLLOW-3` | From the EXV-FOLLOW Opus review (none blocks): fee_basis is stored and replayed but nothing shows it (api.py leg() dr... | Antigravity (planned) |
| 32 | `HIST-QUOTES` | Operator decision: buy a bounded slice of historical option quotes (about $25-40 estimated) to answer the early-clock... | Claude |
| 33 | `HK-FOLLOW` | From the DATA-HOUSEKEEPING Opus review (none blocks): the log names the wrong cause during the 60 s blind minute (say... | Antigravity (planned) |
| 34 | `IBKR-MIGRATION` | Operator plan: move from Webull to IBKR later, once results are proven. Changes: a new IBKR adapter behind the broker... | Claude |
| 35 | `LLM-INTEGRATION` | Operator ask (Sun 4 Oct): integrate MiMo 2.6 Pro, with detailed reasoning, every place it can be used, all edge cases... | Claude |
| 36 | `NEWS-SWITCH-FOLLOW` | From the Opus review of the headline fixes (SAFE TO MERGE, none blocks): (1) the widened reading is only a log line p... | Claude |
| 37 | `NEWS-SWITCH-TESTFIX` | Follow-up (2) and (3) from the Opus review of the headline fixes, test-only: the switch's config tests no longer depe... | Antigravity |
| 38 | `OVERNIGHT-SHADOW` | The integration plan for your overnight and flip ask, ONE row for five steps (docs/audit/research/overnight-and-rever... | Claude |
| 39 | `PUT-SPREADS` | Defined-risk put/call debit spreads as the cost-side alternative to a single long option (lesson 12): buy the option,... | Claude |
| 40 | `REAL-MONEY-CRITERION` | Operator's real-money criterion: 10 trading days of paper profits plus the money confidence showing it makes money. S... | Claude |
| 41 | `SCALPER-MODE` | Minute-scale scalping mode (operator, accepted into the backlog Wed 30 Sep): buy a dip, sell the bounce within 1-3 mi... | Claude |
| 42 | `TRADE-POSTMORTEM` | Operator (29 Sep): 'try ways; if losing money understand, if making money understand, so that in future you make no m... | Claude |
| 43 | `UI-ARM-BUTTON` | UI button to arm/disarm a paper strategy (operator ask). Conflicts with CLAUDE.md section 7 (dashboard read-only, tes... | Claude |
| 44 | `UI-COCKPIT` | UI revamp (proposal, operator's decision): a cockpit that answers 'any trades / why not / profit today' at a glance: ... | Claude |
| 45 | `WB-F` | WB-F: remove the stockanalysis.com bars once Webull bars are verified live | Claude |
| 46 | `WO-SPOT` | Remove the other price sources Webull now replaces: stockanalysis.com (bars + spot) and Pyth spot (operator 22:3x: 'i... | Claude |
| 47 | `CAL-52-FOLLOW` | From the CAL-52 Opus review: the code comment says the 8-K was 'accepted 13:04:26 UTC' but the raw SEC field read 17:... | Claude |
| 48 | `CP1b-F4` | Release gate 2 flags RL-1: merged as a clean copy byte-identical (src + tests) to the verified 613e16b, minus the ver... | Claude |
| 49 | `MC-1-FOLLOW` | Add the money-confidence banner to scripts/verify_ui.py's PANELS so the browser check covers it; store each trade's c... | Claude |
| 50 | `OB-RESIDUAL` | Disclosed residual of the O-B breaker (Opus and verifier agree; nothing to build): when endpoints fail independently ... | Claude |
| 51 | `PYTH-403` | Pyth refuses ONLY its price endpoint (/v2/updates/price/latest) with HTTP 403 since Mon 28 Sep 01:14 ET (200 before; ... | Claude |
| 52 | `CAL-53` | Confirm Tesla's Q3 2026 EARNINGS date from a primary source and edit its calendar entry. Today it says Wed 21 Oct 16:... | Claude |
| 53 | `EA-2-FOLLOW-2` | From the EA-2-FOLLOW-1 Opus review (none blocks): the ledger-wait bound is '0.10 s plus one write operation' not 'plu... | Claude |
| 54 | `GEX-SECOND-SOURCE` | A second GEX source or cross-check (you asked for multiple GEX sources on Sep 3 and 9): the single source costs the d... | Claude |
| 55 | `IS-2-FOLLOW` | From the IS-2 Opus review (SAFE TO MERGE; none blocks): (1) the capability-event write has no time bound: if another ... | Claude |
| 56 | `MARKETDATA-FLAG` | TBOT_ALLOW_MARKETDATA is set in .env but read by nothing (no marketdata.app client exists): either build the switch y... | Claude |
| 57 | `O-B-FOLLOW` | From the O-B third Opus review (none blocks): (C1) the breaker_deadline docstring, the module docstring and the prope... | Claude |
| 58 | `PM-C-FOLLOW` | From the PM-C Opus review (none blocks; it ships OFF): the armed stage costs time in proportion to the news-cluster c... | Claude |
| 59 | `TUNNEL-URL` | The public dashboard URL you asked for on Sep 22 is recorded nowhere, the Cloudflare quick tunnel holds no connection... | Claude |
| 60 | `WO-E-NR2-FOLLOW` | From the WO-E-NR2 Opus review (none blocks): (C1) a wall-clock jump forward of 180 s or more then back within a minut... | Claude |
| 61 | `EXV-4a-FOLLOW-2` | From the EXV-4a-FOLLOW Opus review (SAFE TO MERGE; latent, never reached with no commission): max(schedule fee, venue... | Claude |
| 62 | `SIG-3` | DECISION: may RSI/MACD alone open a trade? Today no (chart-only cap 0.32 vs 0.40 bar). Recommended: keep the cap unti... | Claude |
| 63 | `SIG-4` | DECISION: trade the inverted RSI rule? Live record 62/59 (51%, coin flip). Recommended: no | Claude |
| 64 | `C2-F2` | Webull resting stop still off while Webull is the only data source (design D2 said turn it on with the Webull-only go... | Claude |
| 65 | `DRIVE-REFUSAL-DETAIL` | When the drive fires but select_contract returns nothing, log and serve WHICH filter emptied the list, with counts (p... | Claude |
| 66 | `FASTER-TESTS` | Speed up every build (operator: why so slow in parallel?): the full suite (~7,700 tests, 7-12 min) runs ~5 times per ... | Antigravity (ready: waits for the paste in window 3; timings wait for load below 6) |

<span style="color:#2e7d32">✅ **189 items are finished and merged.** They are kept on their own page: [docs/audit/DONE-NOW.md](audit/DONE-NOW.md). The 19 Sep record is [docs/DONE.md](DONE.md); the full list is in [docs/audit/archive/COMPLETED.md](audit/archive/COMPLETED.md).</span>

_Finished work: [docs/audit/archive/COMPLETED.md](audit/archive/COMPLETED.md)._
<!-- BOARD:END -->

## Needs you

| # | What | If you say nothing |
|---|---|---|
| A1 | **Antigravity, up to 6 tasks ready.** The easy way: in a terminal run `bash docs/audit/handoff/agy_start.sh` (queues them all and starts the supervisor; it runs 3 at a time, sleeps and resumes by itself when Antigravity's quota is hit, and stops 09:20 to 16:05 on weekdays). The manual way: one VS Code window per folder in `~/agy-worktrees/` (LLM-SHADOW, OVN-A-FIX, AUDIT-RISK, AUDIT-DATA, AUDIT-LEARN, FASTER-TESTS) and paste its `docs/audit/handoff/paste-<TASK>.txt`. Never open the main folder in Antigravity: it holds `.env` | nothing builds; the sidecar and the overnight shadow wait |
| A2 | **Type `TBOT_LLM_ENABLED=false` in `.env`** (exactly that; any other value stops the bot booting). Your funded OpenRouter key is in `.env`, and until this line is there the old in-bot model layer could use it at the next restart. The 07:10 check looks for the boot line `agent layer disabled by config` | the old layer stays enabled (it has made 0 calls in 24 days) |
| A3 | **Create a NEW OpenRouter key for the sidecar** with a $5 limit and auto top-up off; put it in `~/.trading-bot/llm.env` as `OPENROUTER_SHADOW_KEY=...` (chmod 600) and `TBOT_LLM_ARMS=canary`; then say "Keys done: shadow key in llm.env, limit $5" | no model runs live; the sidecar waits |
| A4 | **Why the supervisor needs your hand:** Claude Code's safety layer will not let me start an unattended agent; `agy_start.sh` is the one command that does it. Or add a Claude Code permission rule for `agy_supervisor.py` and I start it | you paste per window |
| A5 | **One decision, data-housekeeping (C2):** accept a 60 second blind start of the rate limiter after a failed first ledger read? | yes (the default) |
| A6 | **GitHub:** set the default branch of tejarao1156/Trading-Bot to `base_tsla` (Settings > Branches) so the page shows the code | repo looks empty |
| A7 | **Decision: the headline fixes' direction widening ('topping expectations', 'beating/exceeding/surpassing estimates' read as beats).** Live as built (measured effect: 3 clusters, none near the 0.40 floor, but a future 4-outlet headline of that kind could carry the news path, the first news trade ever, on a reader whose accuracy was never measured) or record-only behind a switch (recommended; the wire cap stays live either way). Say "live" or "record-only" | record-only (NEWS-SWITCH is built before the merge) |
| A8 | **Merges are running (started by you at 22:58): CAPITAL-UI is merged (23:28); EXV-FOLLOW, BREAKERS and DATA-HOUSEKEEPING follow, one at a time, each with ruff, the full suite and a live-ledger replay.** Nothing for you to do until it finishes; I tell you when, then restart the bot while flat and check the book. The overnight shadow and the headline fixes merge after, once their verifiers and reviews are clean | the chain finishes by itself |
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
