# Build status

**Updated 10:06:40 ET, Sat 03 Oct 2026.** Status only. The history, lessons, finished and queued lists are kept in [docs/audit/archive/](audit/archive/README.md).

<!-- COUNTS:BEGIN -->
| ✅ DONE | 🔄 RUNNING | 🟧 WAITING | ⬜ TO DO | **LEFT** | TOTAL |
|:-:|:-:|:-:|:-:|:-:|:-:|
| 144 | 9 | 1 | 76 | **86** | 230 |
<!-- COUNTS:END -->

## Your asks, checked against the code

69 distinct things you asked for since Sep 3: **27 delivered** (24 live, 3 answered), **33 partly delivered**, 3 being built, 3 queued, 1 built but switched off (the resting sell and stop at the broker), 1 refused by rule (ignoring robots.txt for X), 1 decided against (a second GEX source). **None was lost without a record.** Every one, in your words, with the evidence and what is still missing: [YOUR-REQUESTS.md](audit/archive/YOUR-REQUESTS.md).

## Merged lately

<!-- NOW:BEGIN -->
| | |
|---|---|
| Merged in the last 24 h (16) | EA-2 Fri 23:07 · UI-2b Fri 23:45 · WB-D-2 Sat 00:01 · WB-D-2-FOLLOW Sat 06:59 · LOT-CLOCK-A Sat 07:08 · EXV-4a Sat 07:19 · WO-E-NR2 Sat 07:28 · DRIVE-EARLY Sat 07:36 · EA-2-FOLLOW-1 Sat 07:44 · IDENT-1 Sat 07:52 · PM-C Sat 08:02 · O-B Sat 08:38 · FOLLOW-TESTS Sat 09:04 · CAL-52 Sat 09:22 · ENTRY-ARMS Sat 09:33 · IDENT-1-FOLLOW Sat 09:45 |
| Next scheduled (ET) | **16:05** RESUME AFTER THE CLOSE · **16:10** RELEASE EA-2 · **16:16** RELEASE THE OTHER HELD RUNS, one gate at a time |
<!-- NOW:END -->

## The bot

<!-- BOT:BEGIN -->
| | |
|---|---|
| Bot | live · loop live · level **L0** · market_open=False · profile paper · dry_run=False |
| Account | cash **$864.19** · equity $864.19 · open positions **0** |
| Trades | **today: 0 bought** (0 open now, 0 closed today) · all time: webull 44 round trips (net $-135.81) · simulator 1 round trips (net $-65.08) |
| Option data | webull_chain **healthy** · book age 64862s (measured) |
| Code | `main` a851a16 = `base_tsla` a851a16 · the running bot booted on `5f031dc` (**newer code merged, restart pending**) |
<!-- BOT:END -->

## What is left

<!-- BOARD:BEGIN -->
### 🔄 Running now: 9 run(s), 0 agent(s) working

| ETA (ET) | ID | What | State |
|---|---|---|---|
| est. Sat 10:21 | `DRIVE-EARLY-FOLLOW` | From the DRIVE-EARLY Opus review (none blocks): (C1) book_captured_at treats a We... | in the merge gate since 09:53 |
| est. Sat 10:46 | `IS-2` | Capability ladder held at L3 (half size) after 09:31:49; why not L4 unconfirmed (... | running: verify |
| est. Sat 10:46 | `EXV-4a-FOLLOW` | From the EXV-4a Opus review (none blocks; unreachable at the live default of no c... | running: verify |
| est. Sat 11:21 | `PROBE-WEBULL-PREMARKET` | Read-only probe of the Webull data key for pre-market price fields and SPY/QQQ (d... | running: fix |
| est. Sat 12:06 | `UI-7-FOLLOW` | UI-7 verifier follow-ups (non-blocking): G-1 /api/account.mandate_basis not_count... | running: review |
| est. Sat 12:06 | `UI-3-FOLLOW` | Six cosmetic items seen on the verified UI-3 page, none blocking: (1) the Trades ... | running: review |
| est. Sat 12:06 | `UI-2b-FOLLOW` | From the UI-2b verifier (none blocks): (1) the endpoint-level 'never raises' wrap... | running: review |
| est. Sat 13:06 | `EV-1` | Historical event study, stage 2: the tracked calendar module, the study module (e... | running: build |
| est. Sat 14:06 | `REQUESTS-LEDGER` | Your asks, line by line: every distinct thing you asked for since Sep 3 (69), eac... | running: starting |

### 🟧 Waiting to merge or another round: 1

| ETA (ET) | ID | What | State |
|---|---|---|---|
| — | `RM-E` | Real-money wave 2: Webull adapter live-account reader, LIVE_ENDPOINTS, allowed_en... | merged 56b3770 |

### ⬜ Next up: 12 of 76 still to do

| # | ID | What |
|---|---|---|
| 1 | `TEST-ENV-1` | A test that starts a fresh Python inside a build worktree imports the MAIN checkout's code (the venv is an ... |
| 2 | `EXITS-v2 G-C` | Resting stop at Webull (restores venue-side protection, V6) |
| 3 | `EXV-4` | lot_is_clear fail-closed; persist fee_basis; commission object |
| 4 | `CP1b-F1` | Exits are not protected at Webull: the resting stop is off (since the 21 Sep decision). If the bot process ... |
| 5 | `G-S5` | Recording survives a feed freeze + code version (SHA) logged at boot (release gates 6, 7) |
| 6 | `EXITS-v2 G-F` | Trailing stop, venue side: move a resting stop up at Webull (the in-process trailing stop is TRAIL-LIVE, bu... |
| 7 | `EXITS-v2 G-G` | Trend exit |
| 8 | `SIG5-C` | SIG5-C: study hygiene in learning/reading_prior.py (_previous stays within one study) |
| 9 | `SIG-5` | SIG5-R: MACD view rule, crossing age and bar-source vocabulary (design done 18:25); SIG5-L (the lab) follow... |
| 10 | `SIG-2` | Switch on the formal per-signal pass/fail study (L4: reading_prior has 0 verdicts, no caller outside tests)... |
| 11 | `LOAD-FLAKES` | Two tests time out only under heavy machine load (test_webull_chain_suite_isolation inner pytest at 300 s; ... |
| 12 | `G-V1-FOLLOW` | G-V1 verifier follow-ups (non-blocking): N1 app._venues_of still spells the real-desk rule itself (design s... |

_64 more: [docs/audit/archive/TODO.md](audit/archive/TODO.md). Finished work: [docs/audit/archive/COMPLETED.md](audit/archive/COMPLETED.md)._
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

## In-session authorisations

The rule (CLAUDE.md): on a trading day, 09:30 to 16:00 ET, nothing is built, reviewed, verified or merged unless the operator names one item. The authorisation, its time and the operator's words are recorded here, and it covers only that item; every other gate still applies.

| When | Item | The operator's words | Scope |
|---|---|---|---|
| Thu 1 Oct 23:32 ET | **UI-3, the tabbed dashboard** | "it has to get deployed before market opens" | Merge through the gate in the 07:10 to 08:30 ET window on Fri 2 Oct, and only if it verifies after 08:30 with the in-session switch until 09:15 ET; restart through the blue-green script while flat. Done (merged 01:41 ET Fri) |
| Thu 1 Oct 09:27 ET | **R17D** (deliveries blackout intraday-only, the drive's budget share, the earlier flatten) | "start and safe merge even" | Build, review, verify and merge during that session; every gate applies; restart only while flat. Done |

Nothing is authorised now. On Fri 2 Oct 02:02 ET the operator wrote "This is not just research, it is implementation as well."; it named no item, so builds froze at 09:20 as the rule says.

---

Where the rest is: [finished work](audit/archive/COMPLETED.md) · [everything still to do](audit/archive/TODO.md) · [the weekend and Monday plan](audit/research/launch/MONDAY-RUNBOOK.md) · [numbered plan and log](audit/TRACKER.md) · [the journal](audit/archive/JOURNAL.md) · [the old page, split by heading](audit/archive/build-status-2026-10-03/README.md)
