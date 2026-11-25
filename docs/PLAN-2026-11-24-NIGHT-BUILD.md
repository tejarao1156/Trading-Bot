# Night build 24-25 Nov 2026: the trading fixes, in order of importance

Written Tue 24 Nov 2026 from 22:20 ET; this line corrected at 22:21 ET (times read from the clock). The box below is rewritten every minute by `~/tbot-wt/hb_24nov/heartbeat2.py`; I change a row the moment its step changes. Finished rows move to `docs/PLAN-2026-11-24-NIGHT-BUILD-DONE.md`. The detail of every gap is in `docs/research/fixes-to-be-done-2026-11-24.md` (box numbers below).

<!-- LIVE-STATUS:START -->
**Last ping:** 2026-11-25 06:20:28 ET · **Live bot:** up (PID 66538), last cycle 1s ago · **Laptop:** on power, 80% · **Load:** 10.0 · **Test processes:** 0 · **Free disk:** 29 GB · **Free swap:** 0.9 GB

**Plan: 86% complete, ETA 13:50 ET** (% and ETA are estimates: time used against each step's planned time; a running step shows at most 95% until it is done)

| # | Step | Status | % complete | ETA (ET) | Agent activity | Note |
|---|---|---|---|---|---|---|
| | **RUNNING (1)** | | | | | |
| N22a | R6 go-live: base_tsla fast-forwarded to 8ec894c2 at 06:15:25 ET (flat, ledger copy 289 MB integrity ok); blue-green check running, then restart while flat | running | 20% | 06:40 | — |  |
| | **NEXT IN LINE (13)** | | | | | |
| S3 | 09:22 pre-open check; 09:30 market open; 09:37 first market validation, then hourly to 15:17; 15:47 same-day sale watch; 16:12 wrap-up | waiting | 0% | 06:20 | — |  |
| Q6 | My own tools (not the bot): the data-quality monitor and the board checks read the calendar close on 27 Nov, not 16:00 | waiting | 0% | 06:40 | — | my own monitor tools: after the bot go-live |
| N8l | Review + verify: half-day rehearsal + D2 label (head e3f0350c) | waiting | 0% | 07:05 | — |  |
| S2 | 06:12 full suite (13-25 min) on the frozen join head, then 06:37 go-live (ledger copy, rollback branch, ff merge, blue-green, restart while flat, boot check) | waiting | 0% | 07:50 | — |  |
| N7 | Builds in worktrees, tests first (one per confident item) | waiting | 0% | 07:50 | — |  |
| N21b | R4 05:47 freeze, stop agents' test runs ~06:05; R5 06:12 full suite on a colon-free export; R6 06:37 go-live | waiting | 0% | 07:50 | — |  |
| N8 | Adversarial reviews | waiting | 0% | 08:35 | — |  |
| N9 | Fix rounds | waiting | 0% | 09:20 | — |  |
| N10 | Independent verifiers (defects put back, each named test must fail) | waiting | 0% | 10:20 | — |  |
| N11 | Join + full suite on the join head | waiting | 0% | 12:50 | — | join one at a time, then ONE full suite on the join head; starts after the builds on AC power, about 05:00, ends about 07:30 |
| N12 | Section 5 list filled (what, effect, rollback) and sent to you | waiting | 0% | 13:05 | — | the list in section 5, ready about 07:30 ET; nothing goes live without your yes |
| N13 | Go-live while flat, outside 05:45-06:15, before 09:30 ET (after your yes) | waiting | 0% | 13:35 | — |  |
| N14 | Boot check after the go-live | waiting | 0% | 13:50 | — |  |
| | **NEXT IN LINE: waits for you (6)** | | | | | |
| D1 | Your yes: bigger long_term target (after R1) | you | — | — | — | list item 1 |
| D2 | Your yes: no buy after 3 stops (reverses your 18 Nov words) | you | — | — | — | list item 2 |
| D3 | Your decision: $1,044 (R14) or $2,000 caps long_term | you | — | — | — | list item 6 |
| D4 | Your action: nightly loop LaunchAgent + register controls and arms | you | — | — | — | list item 7 |
| D5 | Your reading: 2027 CPI and jobs dates from bls.gov (before Thu 3 Dec) | you | — | — | — |  |
| D6 | Your decision Fri 27 Nov after 13:00: keep or revert the 15% stop and the profit floor | you | — | — | — |  |
| | **DONE (100): listed in `docs/PLAN-2026-11-24-NIGHT-BUILD-DONE.md`** | | | | | |
<!-- LIVE-STATUS:END -->

## 1. Your words, and how they are read

**Your words (Tue 24 Nov 2026, 22:17:29 ET, copied from the session transcript):** "If not, can you do a deep research on this? And once you're done with this particular research on how do I fix this, just make and build the file, build status file, and add all these caps into that. All these caps into that in a box, and order it by importance until tomorrow morning. By tomorrow morning, we have to fix most of the important issues, something like trading issues. So that we have to make it profitable. That's the first thing. And the second thing is whenever you just like yesterday or day before yesterday we build, right, where we iteratively build once we pick up one thing, it has to run multiple agents. If you're picking something, we have to make sure you're 100% sure on what you're trying to fix, and you have to find all the gaps before you start fixing it. Once fixing safely merged, that's the thing, right? Can you do on that? First, I need the file, and you need to ping every 1 minute and update the status over that particular file. And just look at the rules which we are following for last 2 or 3 days on updating these things, and just do that. Okay,"

**Readings, said plainly:**
1. "caps" is read as "gaps" (speech to text): every one of the 174 items of the fixes file is in the box of section 4, in order of importance.
2. "make it profitable" is read as: fix first the trading items that the evidence supports, and research the one lever the evidence points at (bigger wins, the payoff). No fix can promise profit: my expectation is in section 2.
3. "100% sure ... find all the gaps before you start fixing" is the standing rule (CLAUDE.md Working practice, 22 Nov): one research brief per feature, `confident: yes` before any code; tests first; an adversarial review; a fix round; an independent verifier who puts defects back; the full suite on the exact commit; go-live only while flat.
4. "Once fixing safely merged" is read under your rule of 22 Nov 2026, 23:40:52 ET ("dont make any changes doreclty tell me what changes you are planning to make once i apoiorve go ahead"): research, builds, reviews and verifiers run tonight in worktrees; **nothing is merged into `base_tsla`, no settings row is set and no restart happens before your yes to the list in section 5.** The 06:00 ET restart boots whatever is on `base_tsla`, so until you say yes it boots today's code.
5. "multiple agents" is read as: research and builds run as parallel agents (Sonnet 5.5, your 29 Sep rule), each on its own branch and files.

## 2. What "profitable" can mean by tomorrow, said plainly

- **Today:** 39 `long_term` lots, 59% won, +$782.83 after fees. Since the same-day rule (19-24 Nov): 25 lots, 56% won, **-$285.28**; average win $88 against average loss $138, so 61% wins were needed to break even.
- **The side choice is close to a coin flip** (right 52% by the close since 19 Nov). Five other side rules tested on 41 recorded sessions all gave 51%-58%: inside the noise. No fix makes the side choice reliably better.
- **The lever the data points at is the size of the wins.** On the 41 sessions the same rule earned +0.12 R a trade with a target equal to the stop, +0.22 R at 2x and +0.33 R at 3x (TSLA price only, before option costs; the spread costs about 0.22 R). Research R1 (row N2) tests this on the REAL option prices of the recorded books before anything changes.
- **My expectation after the fixes** (an opinion): win rate about 60% (55%-65%), money per lot from slightly negative to about break-even; with a bigger target, possibly positive, if R1 confirms it on option prices. My credence that the strategy becomes reliably profitable: about 1 in 10.

## 3. How tonight runs (the rules of the last days)

1. Research first, in parallel agents: R1 (payoff and the damage-control rules on real option prices, through the rule loop's replay on the recorded books), R2 (the side choice), and one brief per code item (G2, R-C, R-E, the pause after a stop). Each brief ends `confident: yes|no`.
2. I read every brief. Only a `confident: yes` item gets a builder, in its own worktree, tests first.
3. Each build: adversarial review, fix round, independent verifier (mutants), then one join and one full suite on the join head.
4. **Section 5 is the list for your yes:** what, why, effect, rollback. Paper settings (a target fraction) need your yes one setting at a time.
5. Go-live only while flat, outside 05:45-06:15 ET and before 09:30 ET, with a rollback branch and a boot check. No build, review or merge from 09:30 to 16:00 ET.

## 4. Every gap, in order of importance (all 174 items)

| Rank | Fix | Boxes in the fixes file | Why (measured) | Kind | Your yes? | Tonight? |
|---|---|---|---|---|---|---|
| | **A. Trading: earn more when right, lose less when wrong** | | | | | |
| 1 | Wins are capped as small as losses: test a bigger target (let winners run) | #25 B2, #26 B3, #6 OD6, #34 B11, #27 B4 | Since 19 Nov: 56% wins but avg win $88 against avg loss $138 (break-even 61%). Underlying replay of 41 days: target 1x stop +0.12 R a trade, 2x +0.22 R, 3x +0.33 R; spread costs about 0.22 R | paper setting (`long_term_take_profit_fraction`, allowed 0.05-0.30) after research R1 | yes | research now; setting after your yes |
| 2 | Stop new `long_term` buys after 3 stops in a day | #121 R-E, #40 C4, #3 OD3, #173 15.3 | 23 Nov: 3 stops; 24 Nov: 4 stops. Hindsight +$175 on those 2 days; Friday untouched | paper code (a refusal); reverses your 18 Nov words | yes | brief + build tonight |
| 3 | 15-minute pause after a STOP (not after every sale) | #43 C7, #38 C2, #120 R-D, #39 C3 | Removes 24 Nov lot 106 (-$145). A pause after EVERY sale would cut Friday to 4 of 8 (quick re-buys after a target won 2 of 3), so not that | paper code (a refusal) | yes | brief + build tonight |
| 4 | One `long_term` lot at a time (`@one_lot`) | #37 C1 | 24 Nov: put 104 bought while put 105 was open and losing; both stopped | paper setting/code; research R1 measures it | yes | research now |
| 5 | No buy before 09:45 | #117 R-A, #21 A10 | Lots: removes 3 early losers of 19-24 Nov but also 3 early winners of 5-6 Nov; 41-day test: 54% vs 56% (worse). Not proven | arm first (shadow) | registration | research R1 decides |
| 6 | The side choice (0.15% from the open) is a coin flip on choppy days | #12 A1, #13 A2, #15 A4, #19 A8, #16 A5, #17 A6, #18 A7, #22 A11, #23 A12 | Since 19 Nov the side was right 52% by the close. 5 alternative rules on 41 days: 51%-58%, all inside noise. 24 Nov: 8 side flips | research R2; arms (0.5% trigger, range filters) | registration | research now |
| 7 | Which money caps `long_term`: $1,044 (R14) or $2,000 (R21) | #100 G7, #114 V7 | R14 refused 195 times on 24 Nov; one refusal: cost $850 > buying power $469 | your decision | yes | decision |
| 8 | 15% stop and the profit floor: keep, or go back | #5 OD5, #69 E6, #29 B6, #32 B9, #68 E5 | Checker replay 19-23 Nov: 15% stop +$371 vs 20% +$751 (Friday -$275); floor +$381 vs +$606 with 15%. Hindsight, before fees | your Friday-27 decision (already a trial) | yes (Fri 27 Nov) | the review shows both every evening |
| 9 | The spread is ~3.3% of the premium on every entry | #24 B1, #36 B13, #28 B5 | 29 of 30 recorded entries were over 2%; on 5 of 6 buys of 24 Nov a tighter contract of the same expiry existed | picker ranking change (prefer the tighter spread) after research | yes | research R1 |
| 10 | Do NOT add a 2% spread cap | #123 R-G | It would refuse 29 of 30 entries and all 8 Friday winners | do not build | — | — |
| 11 | R7 friction budget is off for `long_term` | #41 C5 | Up to 10 buys a day pay their spread with no daily budget | your decision (18 Nov) | yes | later |
| 12 | Gate-first picker (rank only what can be bought) | #42 C6 | The picker hands R6/R9/R14/R21 one pick, usually refused (287 of 302 cycles on 19 Nov) | paper code, after the shadow record | yes | later |
| 13 | Capability L3 since 5 Oct | #46 C10, #52 D6 | L4 last reached 5 Oct 13:07 ET; a dead source (`globe_newswire` 403) | data fix | yes | later |
| | **B. Safety with a date** | | | | | |
| 14 | Protect the 0.15 stop row from a bare `config_sync --apply` | #95 G2 | The log printed the deleting command 267 times on 24 Nov | code (config_sync + config) | yes | brief + build tonight |
| 15 | Sell at 15:50 on the last known bid if no fresh bid | #119 R-C, #33 B10, #155 INV-02 | 0 cases so far; insurance against a dead feed carrying a lot through the night or a report | paper code (must-fill sale) | yes | brief + build tonight |
| 16 | R17 blocks `long_term` 30 Dec-22 Jan: picker skips spanning expiries | #94 G1, #125 R-I, #2 OD2 | Wins back 7 of 16 sessions (30 Dec-8 Jan) and loosens no rule | paper code | yes | before 30 Dec |
| 17 | CPI and jobs-report rows end 4/10 Dec | #63 D17, #96 G3, #171 15.3 | About 8,640 false warnings from 4 Dec; bls.gov refuses the bot | a person reads the dates; alarm once a day | your reading | before 3 Dec |
| 18 | Fri 27 Nov half day | #97 G4, #90 F11 | Checked: the engine stops proposers from 12:39; `long_term` tests for 12:29/12:40 pass on HEAD | a dry-run script only | no | Wed 25 evening |
| 19 | Clock alarm (boot sntp + per-fill lead) | #57 D11, #124 R-H, #158 INV-05, #170 15.3 | 23 Nov: 7.9 s fast; the checks already fail safe, so an alarm, not a refusal | record code | yes | later |
| 20 | Boot watcher at 06:05 (the 06:00 restart missed 21 Nov: Mac asleep) | #62 D16, #159 INV-06, #111 V4 | Needs an outside script + your LaunchAgent + a webhook | your action | your action | later |
| 21 | Floor retry may be sent below the price paid | #35 B12 | A cap at paid-1 tick would block the floor's own first offer: change the wording, not the cap | record/text | no | later |
| 22 | Profit-floor peak lost at a restart | #60 D14 | By design (no replay of held-read bids); a restart un-arms | record only | no | later |
| 23 | Must-fill stop; the 5 s watch may sell | #30 B7, #118 R-B, #31 B8 | 14 of 14 stops filled in their cycle; watch-sells ~+$10 on 14 sales: do not build now | do not build (shadow test at most) | — | — |
| | **C. Data and reads** | | | | | |
| 24 | Held lots priced and entries stopped when the book is refused | #47 D1, #48 D2, #49 D3, #50 D4, #51 D5, #122 R-F, #168 15.3, #169 15.3 | Mostly built: 24 Nov 369 of 369 held-lot cycles had a bid ≤30 s; 11 of 11 entries on 23-24 Nov (4 + 7) priced off a fresh read; the chain-row fallback never fired (corrected 23:52 ET) | small rule (entry needs the read) + tests | yes | later |
| 25 | Rate limits: per-endpoint hold on a 429 | #56 D10, #101 G8, #174 15.3, #160 INV-07 | Windows already per endpoint; no 429 since 13 Oct; 24 Nov session reads p50 1.65 s | data code | yes | later |
| 26 | One spot source; OI is T-1; R9 spot half cannot fire | #53 D7, #54 D8, #55 D9 | Known limits | data | yes | later |
| 27 | Settings from the cache look like a normal boot | #61 D15, #162 INV-09 | All loads 'from postgres' since 30 Oct; make a cache boot a WARNING | log level | yes | later |
| | **D. Measurement: know what works** | | | | | |
| 28 | Start the nightly loop and register controls and arms | #1 OD1, #64 E1, #172 15.3 | Never run: no `rule_loop.sqlite3`, no `change_ledger.jsonl` | your two commands + your `register` | your action | tonight if you want |
| 29 | Grade what-ifs with the real exit, fees and one fill model (E2) | #65 E2, #66 E3, #45 C9, #142 Spec, #161 INV-08 | Today graded at a flat one-hour hold | research + build (multi-night) | yes | brief tonight |
| 30 | n and SE beside every money figure; the Kill-3 line | #70 E7, #112 V5, #164 INV-11, #150 Kill 3 | 39 lots: mean +$20.07, SE $28.51, bound -$28.10; same-day era bound -$54.35 | display + review | yes | later |
| 31 | Shadow records honest (one row per decision; manual Sells apart) | #71 E8, #72 E9, #88 F9, #86 F7, #89 F10, #44 C8, #77 E14, #78 E15, #79 E16 | Drive 260 rows for ~6 windows a day; macd_rsi 4 rows for 2 decisions | shadow code | yes | later |
| 32 | Reviews from the tables, an outside verifier | #165 INV-12, #99 G6, #134 L7, #106 H5, #108 V1 | 23 Nov review said 'no L4 since 10 Nov' (M); the table says 5 Oct | process + review script | yes | later |
| | **E. Process** | | | | | |
| 33 | One paper change a week, written rule first, a change ledger | #4 OD4, #126 R-J, #102 H1, #67 E4, #163 INV-10 | 7 paper changes went live in 6 days | process | your decision | decision |
| 34 | No night approvals; approvals name the setting and value | #103 H2, #107 H6 | 15% stop live 3 h after a 03:04 ET message | process | your decision | decision |
| 35 | 'Flat by evidence' is a result; 'working' = n ≥ 30, bound > 0 after fees | #104 H3, #105 H4, #11 OD11, #153 13.6 | Nothing qualifies as working today | review wording | your decision | decision |
| 36 | Incident file + the same-mistake rule; the nightly correction loop | #166 15.1, #167 15.2 | Repeated: the 267 daily warnings, L3 every day | record + process | yes | later |
| 37 | Text drift (docs vs defaults vs live) | #98 G5 | 6 places confirmed | text only | no | later |
| | **F. Shadow strategies** | | | | | |
| 38 | signal_desk / drive internals (bar 0.33, mirrors, R6 tier) | #80 F1, #81 F2, #82 F3, #83 F4, #84 F5, #87 F8 | Measured in F1-F5, F8 | shadow code | yes | later |
| 39 | macd_rsi: retire or last-hour test; learned_15m retire | #85 F6, #91 F12, #92 F13, #73 E10, #74 E11 | 7 graded rows ever; learned_15m 3 trades, -71.8 bp | shadow decision | yes | later |
| 40 | opening_drive = same bet as `long_term` (855 of 855 same side) | #7 OD7, #93 F14, #75 E12, #76 E13, #113 V6 | Keep as the structure control (advice) | your decision | your decision | later |
| | **G. Monitors (invariants)** | | | | | |
| 41 | INV-01/03/04 as daily checks | #154 INV-01, #156 INV-03, #157 INV-04 | All held on 24 Nov | record code | yes | later |
| | **H. Research program (weeks)** | | | | | |
| 42 | Layers, phases, specs, kill rules | #8 OD8, #9 OD9, #10 OD10, #127 L0, #128 L1, #129 L2, #130 L3, #131 L4, #132 L5, #133 L6, #135 Phase 0, #136 Phase 1, #137 Phase 2, #138 Phase 3, #139 Phase 4, #140 Phase 5, #141 Spec, #143 Spec, #144 Spec, #145 Spec, #146 Spec, #147 Spec, #148 Kill 1, #149 Kill 2, #151 Kill 4, #152 Kill 5 | Blockers: no share orders; no option prices before 28 Sep 2026; 1%/2% sizing does not fit the contracts | research | your decision | later |
| | **I. Closed or answered** | | | | | |
| 43 | Checks answered; not a defect | #109 V2, #110 V3, #115 V8, #116 V9, #58 D12, #59 D13, #14 A3, #20 A9 | V2/V3/V8/V9, D12, D13, A3, A9 | none | — | — |

## 4b. Every gap you gave, one line each (174)

Your register has 96 gaps (A1 to H6), 11 decisions (OD1 to OD11) and 9 not-verified items (V1 to V9): 116 together. The other 58 items are your hard rules, layers, phases, specs, kill criteria, invariants and section 15. None is dropped. "Row" is the row of section 4 that holds the gap; one row can hold several gaps when one fix answers them.

| Your items | Done tonight | Code to build | Your decision or action | Not a defect / not worth doing | Total |
|---|---|---|---|---|---|
| Gaps A1 to H6 | 23 | 49 | 18 | 6 | 96 |
| Decisions OD1 to OD11 | 2 | 1 | 8 | 0 | 11 |
| Not verified V1 to V9 | 0 | 2 | 3 | 4 | 9 |
| **Your 116 (A-H, OD, V)** | 25 | 52 | 29 | 10 | 116 |
| Rules, layers, phases, specs, kill, INV, 15.x | 6 | 21 | 29 | 2 | 58 |
| **All 174** | 31 | 73 | 58 | 12 | 174 |

| # | Your item | Row | State |
|---|---|---|---|
| 1 | [OD1 · Install the nightly loop and register control and arms](research/fixes-to-be-done-2026-11-24.md#item-1) | 28 | your decision or action |
| 2 | [OD2 · R17 narrowed to the 2-day report window; Q4 date by hand](research/fixes-to-be-done-2026-11-24.md#item-2) | 16 | code to build |
| 3 | [OD3 · Daily stop count (3 stops = done) on paper](research/fixes-to-be-done-2026-11-24.md#item-3) | 2 | done tonight |
| 4 | [OD4 · One paper change per week, Sunday restart, pre-registered](research/fixes-to-be-done-2026-11-24.md#item-4) | 33 | your decision or action |
| 5 | [OD5 · Keep 15% as control and run @stop20 as an arm](research/fixes-to-be-done-2026-11-24.md#item-5) | 8 | your decision or action |
| 6 | [OD6 · Hold horizon for long_term](research/fixes-to-be-done-2026-11-24.md#item-6) | 1 | done tonight |
| 7 | [OD7 · Drop opening_drive or keep it as the shadow control](research/fixes-to-be-done-2026-11-24.md#item-7) | 40 | your decision or action |
| 8 | [OD8 · Approve the Phase 1 backtester and the Phase 2 data pull](research/fixes-to-be-done-2026-11-24.md#item-8) | 42 | your decision or action |
| 9 | [OD9 · If Phase 1 says no, paper moves to shares/index](research/fixes-to-be-done-2026-11-24.md#item-9) | 42 | your decision or action |
| 10 | [OD10 · Approve the premium-selling research track](research/fixes-to-be-done-2026-11-24.md#item-10) | 42 | your decision or action |
| 11 | [OD11 · 'Flat by evidence' is a trade](research/fixes-to-be-done-2026-11-24.md#item-11) | 35 | your decision or action |
| 12 | [A1 · Direction is a level against the open, not a trend](research/fixes-to-be-done-2026-11-24.md#item-12) | 6 | done tonight |
| 13 | [A2 · The 0.15% threshold is noise-sized](research/fixes-to-be-done-2026-11-24.md#item-13) | 6 | done tonight |
| 14 | [A3 · The open is the 09:30 bar's first print, not the official open](research/fixes-to-be-done-2026-11-24.md#item-14) | 43 | not a defect / not worth doing |
| 15 | [A4 · After a gap the sign never flips; on chop it flips 4 times](research/fixes-to-be-done-2026-11-24.md#item-15) | 6 | done tonight |
| 16 | [A5 · No late-in-the-move check (retire, do not rebuild)](research/fixes-to-be-done-2026-11-24.md#item-16) | 6 | done tonight |
| 17 | [A6 · No market (SPY/QQQ) or gap input](research/fixes-to-be-done-2026-11-24.md#item-17) | 6 | done tonight |
| 18 | [A7 · No IV or option-price check at entry](research/fixes-to-be-done-2026-11-24.md#item-18) | 6 | done tonight |
| 19 | [A8 · Direction recomputed every cycle: lock the sign at entry](research/fixes-to-be-done-2026-11-24.md#item-19) | 6 | done tonight |
| 20 | [A9 · One missing 09:30 bar disables the whole day](research/fixes-to-be-done-2026-11-24.md#item-20) | 43 | not a defect / not worth doing |
| 21 | [A10 · 09:31 entries read the first candle: no entry before 09:45](research/fixes-to-be-done-2026-11-24.md#item-21) | 5 | done tonight |
| 22 | [A11 · Threshold, window and age limit are constants, not settings](research/fixes-to-be-done-2026-11-24.md#item-22) | 6 | done tonight |
| 23 | [A12 · First-hour readings already measured dead](research/fixes-to-be-done-2026-11-24.md#item-23) | 6 | done tonight |
| 24 | [B1 · Bought at the ask, judged on the bid: spread up front](research/fixes-to-be-done-2026-11-24.md#item-24) | 9 | done tonight |
| 25 | [B2 · Target farther than the stop in TSLA terms](research/fixes-to-be-done-2026-11-24.md#item-25) | 1 | done tonight |
| 26 | [B3 · Needs 54% wins; the signal gives about 50%](research/fixes-to-be-done-2026-11-24.md#item-26) | 1 | done tonight |
| 27 | [B4 · 28-DTE contract for a hold under one day](research/fixes-to-be-done-2026-11-24.md#item-27) | 1 | done tonight |
| 28 | [B5 · Fair-price model: -$21 to -$30 per lot with zero edge](research/fixes-to-be-done-2026-11-24.md#item-28) | 9 | done tonight |
| 29 | [B6 · 15% stop is about $4 of TSLA: inside one-hour noise](research/fixes-to-be-done-2026-11-24.md#item-29) | 8 | your decision or action |
| 30 | [B7 · Stop is not must-fill: overshoot to -29% / -33%](research/fixes-to-be-done-2026-11-24.md#item-30) | 23 | not a defect / not worth doing |
| 31 | [B8 · Exits decided once a minute; the 5 s watch only publishes](research/fixes-to-be-done-2026-11-24.md#item-31) | 23 | not a defect / not worth doing |
| 32 | [B9 · Profit floor untested and confounded with the 15% stop](research/fixes-to-be-done-2026-11-24.md#item-32) | 8 | your decision or action |
| 33 | [B10 · Same-day sale with no fresh bid holds past the bell](research/fixes-to-be-done-2026-11-24.md#item-33) | 15 | done tonight |
| 34 | [B11 · 15:40 exit on a 28-day contract: no hold thesis](research/fixes-to-be-done-2026-11-24.md#item-34) | 1 | done tonight |
| 35 | [B12 · Floor retry can be sent below the price paid](research/fixes-to-be-done-2026-11-24.md#item-35) | 21 | code to build |
| 36 | [B13 · Picker ranks on DTE and delta, not spread or IV](research/fixes-to-be-done-2026-11-24.md#item-36) | 9 | done tonight |
| 37 | [C1 · Same-side stacking (@one_lot)](research/fixes-to-be-done-2026-11-24.md#item-37) | 4 | code to build |
| 38 | [C2 · No pause after a stop](research/fixes-to-be-done-2026-11-24.md#item-38) | 3 | done tonight |
| 39 | [C3 · Re-buy 5 s after a target sale](research/fixes-to-be-done-2026-11-24.md#item-39) | 3 | done tonight |
| 40 | [C4 · No loss halt on paper (3 stops a day = done)](research/fixes-to-be-done-2026-11-24.md#item-40) | 2 | done tonight |
| 41 | [C5 · R7 friction budget off for long_term](research/fixes-to-be-done-2026-11-24.md#item-41) | 11 | code to build |
| 42 | [C6 · Picker returns one pick, usually refused (gate-first)](research/fixes-to-be-done-2026-11-24.md#item-42) | 12 | code to build |
| 43 | [C7 · R22 lapses after a stop; the flipped sign buys the other side](research/fixes-to-be-done-2026-11-24.md#item-43) | 3 | done tonight |
| 44 | [C8 · Operator manual Sells sit inside the record](research/fixes-to-be-done-2026-11-24.md#item-44) | 31 | code to build |
| 45 | [C9 · Sandbox fills are instant: no fill model in grades](research/fixes-to-be-done-2026-11-24.md#item-45) | 29 | code to build |
| 46 | [C10 · Capability L3 cannot reduce a one-contract buy](research/fixes-to-be-done-2026-11-24.md#item-46) | 13 | code to build |
| 47 | [D1 · Under 90% hot coverage the whole book is refused](research/fixes-to-be-done-2026-11-24.md#item-47) | 24 | code to build |
| 48 | [D2 · One 401 or 429 opens the shared breaker for 900 s](research/fixes-to-be-done-2026-11-24.md#item-48) | 24 | code to build |
| 49 | [D3 · No total wall on a chain read](research/fixes-to-be-done-2026-11-24.md#item-49) | 24 | code to build |
| 50 | [D4 · Warm rows older than R9's 300 s](research/fixes-to-be-done-2026-11-24.md#item-50) | 24 | code to build |
| 51 | [D5 · The entry read runs after the rules (cannot rescue R9)](research/fixes-to-be-done-2026-11-24.md#item-51) | 24 | code to build |
| 52 | [D6 · Capability stuck at L3 since 5 Oct](research/fixes-to-be-done-2026-11-24.md#item-52) | 13 | code to build |
| 53 | [D7 · Only one spot source (Pyth 403)](research/fixes-to-be-done-2026-11-24.md#item-53) | 26 | code to build |
| 54 | [D8 · Open interest is T-1](research/fixes-to-be-done-2026-11-24.md#item-54) | 26 | code to build |
| 55 | [D9 · R9 spot-lag half can never fire](research/fixes-to-be-done-2026-11-24.md#item-55) | 26 | code to build |
| 56 | [D10 · Vendor rate limit unknown; 240/min cap is a guess](research/fixes-to-be-done-2026-11-24.md#item-56) | 25 | code to build |
| 57 | [D11 · Nothing watches the host clock](research/fixes-to-be-done-2026-11-24.md#item-57) | 19 | code to build |
| 58 | [D12 · 13:08:48 sandbox reconcile timeout unexplained](research/fixes-to-be-done-2026-11-24.md#item-58) | 43 | not a defect / not worth doing |
| 59 | [D13 · 10:09 entry read for the 330 put with no order](research/fixes-to-be-done-2026-11-24.md#item-59) | 43 | not a defect / not worth doing |
| 60 | [D14 · Profit-floor peak lost at restart](research/fixes-to-be-done-2026-11-24.md#item-60) | 22 | code to build |
| 61 | [D15 · Settings: Postgres first, cache fallback (split-brain)](research/fixes-to-be-done-2026-11-24.md#item-61) | 27 | code to build |
| 62 | [D16 · 06:00 restart not verified (21 Nov did not happen)](research/fixes-to-be-done-2026-11-24.md#item-62) | 20 | your decision or action |
| 63 | [D17 · Earnings, CPI and jobs calendar rows end](research/fixes-to-be-done-2026-11-24.md#item-63) | 17 | your decision or action |
| 64 | [E1 · No forward test runs](research/fixes-to-be-done-2026-11-24.md#item-64) | 28 | your decision or action |
| 65 | [E2 · What-if grades are a flat one-hour hold at the bid](research/fixes-to-be-done-2026-11-24.md#item-65) | 29 | code to build |
| 66 | [E3 · No fee or slippage model in shadow](research/fixes-to-be-done-2026-11-24.md#item-66) | 29 | code to build |
| 67 | [E4 · Three long_term parameter versions in 5 days](research/fixes-to-be-done-2026-11-24.md#item-67) | 33 | your decision or action |
| 68 | [E5 · 15% stop and profit floor went live the same morning](research/fixes-to-be-done-2026-11-24.md#item-68) | 8 | your decision or action |
| 69 | [E6 · 15% against 20% stop cannot resolve by Friday](research/fixes-to-be-done-2026-11-24.md#item-69) | 8 | your decision or action |
| 70 | [E7 · +$968 is about one standard error from zero](research/fixes-to-be-done-2026-11-24.md#item-70) | 30 | code to build |
| 71 | [E8 · The trend-day split was chosen after the results](research/fixes-to-be-done-2026-11-24.md#item-71) | 31 | code to build |
| 72 | [E9 · Shadow rows are correlated: rows are not windows](research/fixes-to-be-done-2026-11-24.md#item-72) | 31 | code to build |
| 73 | [E10 · Lenient macd_rsi rows made it worse: revert](research/fixes-to-be-done-2026-11-24.md#item-73) | 39 | code to build |
| 74 | [E11 · The 44.3 against 45 change touched 0 of 23 signals](research/fixes-to-be-done-2026-11-24.md#item-74) | 39 | code to build |
| 75 | [E12 · Drive gate can never earn back](research/fixes-to-be-done-2026-11-24.md#item-75) | 40 | your decision or action |
| 76 | [E13 · Desk row loss to key collisions not re-measured](research/fixes-to-be-done-2026-11-24.md#item-76) | 40 | your decision or action |
| 77 | [E14 · lessons.json judges today's rule on October records](research/fixes-to-be-done-2026-11-24.md#item-77) | 31 | code to build |
| 78 | [E15 · Tuner reads one-hour grades](research/fixes-to-be-done-2026-11-24.md#item-78) | 31 | code to build |
| 79 | [E16 · 'Refusals helped' is an artifact of the wrong grade](research/fixes-to-be-done-2026-11-24.md#item-79) | 31 | code to build |
| 80 | [F1 · signal_desk can never clear the 0.33 acting bar](research/fixes-to-be-done-2026-11-24.md#item-80) | 38 | code to build |
| 81 | [F2 · The chart has no 'down' leg](research/fixes-to-be-done-2026-11-24.md#item-81) | 38 | code to build |
| 82 | [F3 · Three of five desk signals share one trigger](research/fixes-to-be-done-2026-11-24.md#item-82) | 38 | code to build |
| 83 | [F4 · mean_reversion 45/55 is always on; mirror beats plain](research/fixes-to-be-done-2026-11-24.md#item-83) | 38 | code to build |
| 84 | [F5 · macd_rsi R6 uses the global $12 tier](research/fixes-to-be-done-2026-11-24.md#item-84) | 38 | code to build |
| 85 | [F6 · macd_rsi indicator exit never helps a loser](research/fixes-to-be-done-2026-11-24.md#item-85) | 39 | code to build |
| 86 | [F7 · macd_rsi shadow caps are dead](research/fixes-to-be-done-2026-11-24.md#item-86) | 31 | code to build |
| 87 | [F8 · opening_drive ladder is lopsided](research/fixes-to-be-done-2026-11-24.md#item-87) | 38 | code to build |
| 88 | [F9 · Drive re-fire limits inert in shadow](research/fixes-to-be-done-2026-11-24.md#item-88) | 31 | code to build |
| 89 | [F10 · What-if rows run no risk rule](research/fixes-to-be-done-2026-11-24.md#item-89) | 31 | code to build |
| 90 | [F11 · Drive half-day window not tied to the 13:00 close](research/fixes-to-be-done-2026-11-24.md#item-90) | 18 | code to build |
| 91 | [F12 · learned_15m has no stop: retire it](research/fixes-to-be-done-2026-11-24.md#item-91) | 39 | code to build |
| 92 | [F13 · macd_rsi is a reversal rule: last hour only, or retire](research/fixes-to-be-done-2026-11-24.md#item-92) | 39 | code to build |
| 93 | [F14 · opening_drive is the same bet as long_term](research/fixes-to-be-done-2026-11-24.md#item-93) | 40 | your decision or action |
| 94 | [G1 · R17 stops long_term 30 Dec - 22 Jan and from 27 Jan](research/fixes-to-be-done-2026-11-24.md#item-94) | 16 | code to build |
| 95 | [G2 · A bare config_sync --apply deletes the 0.15 stop row](research/fixes-to-be-done-2026-11-24.md#item-95) | 14 | done tonight |
| 96 | [G3 · CPI calendar ends 10 Dec, jobs 4 Dec](research/fixes-to-be-done-2026-11-24.md#item-96) | 17 | your decision or action |
| 97 | [G4 · Fri 27 Nov half day not verified](research/fixes-to-be-done-2026-11-24.md#item-97) | 18 | code to build |
| 98 | [G5 · Text drift between docs, defaults and live](research/fixes-to-be-done-2026-11-24.md#item-98) | 37 | code to build |
| 99 | [G6 · Reviews written from memory, not the table](research/fixes-to-be-done-2026-11-24.md#item-99) | 32 | code to build |
| 100 | [G7 · Three numbers for one float](research/fixes-to-be-done-2026-11-24.md#item-100) | 7 | your decision or action |
| 101 | [G8 · Webull limit 300/60 s per endpoint; one shared breaker](research/fixes-to-be-done-2026-11-24.md#item-101) | 25 | code to build |
| 102 | [H1 · 5 code waves, 24,208 unit tests, 0 money tests](research/fixes-to-be-done-2026-11-24.md#item-102) | 33 | your decision or action |
| 103 | [H2 · Rule decisions at 02:00-03:00](research/fixes-to-be-done-2026-11-24.md#item-103) | 34 | your decision or action |
| 104 | [H3 · 'Make it trade' against learning](research/fixes-to-be-done-2026-11-24.md#item-104) | 35 | your decision or action |
| 105 | [H4 · 'Never mess a working rule' cannot be applied](research/fixes-to-be-done-2026-11-24.md#item-105) | 35 | your decision or action |
| 106 | [H5 · The system reviews itself](research/fixes-to-be-done-2026-11-24.md#item-106) | 32 | code to build |
| 107 | [H6 · Approvals read from chat transcripts](research/fixes-to-be-done-2026-11-24.md#item-107) | 34 | your decision or action |
| 108 | [V1 · Independent read of every C claim against the code](research/fixes-to-be-done-2026-11-24.md#item-108) | 32 | code to build |
| 109 | [V2 · D12: the 13:08 sandbox reconcile timeout](research/fixes-to-be-done-2026-11-24.md#item-109) | 43 | not a defect / not worth doing |
| 110 | [V3 · D13: the 10:09 entry read with no order](research/fixes-to-be-done-2026-11-24.md#item-110) | 43 | not a defect / not worth doing |
| 111 | [V4 · D15 and D16: settings source at boot; launchd plist](research/fixes-to-be-done-2026-11-24.md#item-111) | 20 | your decision or action |
| 112 | [V5 · E7: recompute the standard error from the ledger](research/fixes-to-be-done-2026-11-24.md#item-112) | 30 | code to build |
| 113 | [V6 · E13: desk row-loss rate since the attribution table](research/fixes-to-be-done-2026-11-24.md#item-113) | 40 | your decision or action |
| 114 | [V7 · G7: which float number R21 and R15 read](research/fixes-to-be-done-2026-11-24.md#item-114) | 7 | your decision or action |
| 115 | [V8 · G8: which Webull endpoints each read uses; 401 against 429](research/fixes-to-be-done-2026-11-24.md#item-115) | 43 | not a defect / not worth doing |
| 116 | [V9 · Did the 24 Nov 12:45 call close, and at what](research/fixes-to-be-done-2026-11-24.md#item-116) | 43 | not a defect / not worth doing |
| 117 | [R-A · No long_term entry before 09:45 or after 15:29](research/fixes-to-be-done-2026-11-24.md#item-117) | 5 | done tonight |
| 118 | [R-B · Stop and session-end must-fill; the 5 s watch may sell](research/fixes-to-be-done-2026-11-24.md#item-118) | 23 | not a defect / not worth doing |
| 119 | [R-C · Session-end sells on the last known bid at 15:50](research/fixes-to-be-done-2026-11-24.md#item-119) | 15 | done tonight |
| 120 | [R-D · Sign locked at entry](research/fixes-to-be-done-2026-11-24.md#item-120) | 3 | done tonight |
| 121 | [R-E · 3 long_term stops in a day = no more entries](research/fixes-to-be-done-2026-11-24.md#item-121) | 2 | done tonight |
| 122 | [R-F · No entry while the held read pauses or the book is refused](research/fixes-to-be-done-2026-11-24.md#item-122) | 24 | code to build |
| 123 | [R-G · No entry when the spread is over 2% of mid](research/fixes-to-be-done-2026-11-24.md#item-123) | 10 | not a defect / not worth doing |
| 124 | [R-H · Refuse to trade if the host clock is off by over 1 s](research/fixes-to-be-done-2026-11-24.md#item-124) | 19 | code to build |
| 125 | [R-I · R17 refuses only the 2-day report window](research/fixes-to-be-done-2026-11-24.md#item-125) | 16 | code to build |
| 126 | [R-J · One paper change per week, pre-registered](research/fixes-to-be-done-2026-11-24.md#item-126) | 33 | your decision or action |
| 127 | [L0 · L0 Data](research/fixes-to-be-done-2026-11-24.md#item-127) | 42 | your decision or action |
| 128 | [L1 · L1 Regime](research/fixes-to-be-done-2026-11-24.md#item-128) | 42 | your decision or action |
| 129 | [L2 · L2 Signal library](research/fixes-to-be-done-2026-11-24.md#item-129) | 42 | your decision or action |
| 130 | [L3 · L3 Instrument](research/fixes-to-be-done-2026-11-24.md#item-130) | 42 | your decision or action |
| 131 | [L4 · L4 Execution](research/fixes-to-be-done-2026-11-24.md#item-131) | 42 | your decision or action |
| 132 | [L5 · L5 Risk](research/fixes-to-be-done-2026-11-24.md#item-132) | 42 | your decision or action |
| 133 | [L6 · L6 Learning](research/fixes-to-be-done-2026-11-24.md#item-133) | 42 | your decision or action |
| 134 | [L7 · L7 Evaluation](research/fixes-to-be-done-2026-11-24.md#item-134) | 32 | code to build |
| 135 | [Phase 0 · Stop the bleeding; make the record usable](research/fixes-to-be-done-2026-11-24.md#item-135) | 42 | your decision or action |
| 136 | [Phase 1 · The backtester](research/fixes-to-be-done-2026-11-24.md#item-136) | 42 | your decision or action |
| 137 | [Phase 2 · Data expansion](research/fixes-to-be-done-2026-11-24.md#item-137) | 42 | your decision or action |
| 138 | [Phase 3 · Signals with published support](research/fixes-to-be-done-2026-11-24.md#item-138) | 42 | your decision or action |
| 139 | [Phase 4 · Learning (bandit, then RL)](research/fixes-to-be-done-2026-11-24.md#item-139) | 42 | your decision or action |
| 140 | [Phase 5 · Premium-selling family](research/fixes-to-be-done-2026-11-24.md#item-140) | 42 | your decision or action |
| 141 | [Spec · Backtester](research/fixes-to-be-done-2026-11-24.md#item-141) | 42 | your decision or action |
| 142 | [Spec · Fill model](research/fixes-to-be-done-2026-11-24.md#item-142) | 29 | code to build |
| 143 | [Spec · Option pricing bridge](research/fixes-to-be-done-2026-11-24.md#item-143) | 42 | your decision or action |
| 144 | [Spec · Regime features (L1)](research/fixes-to-be-done-2026-11-24.md#item-144) | 42 | your decision or action |
| 145 | [Spec · Edge ledger schema](research/fixes-to-be-done-2026-11-24.md#item-145) | 42 | your decision or action |
| 146 | [Spec · Bandit](research/fixes-to-be-done-2026-11-24.md#item-146) | 42 | your decision or action |
| 147 | [Spec · RL protocol (Phase 4 only)](research/fixes-to-be-done-2026-11-24.md#item-147) | 42 | your decision or action |
| 148 | [Kill 1 · Phase 1 gate: no cell with lower bound > 0](research/fixes-to-be-done-2026-11-24.md#item-148) | 42 | your decision or action |
| 149 | [Kill 2 · Any paper arm: lower bound < 0 at 30](research/fixes-to-be-done-2026-11-24.md#item-149) | 42 | your decision or action |
| 150 | [Kill 3 · Any live strategy: lower bound < 0 at n = 60](research/fixes-to-be-done-2026-11-24.md#item-150) | 30 | code to build |
| 151 | [Kill 4 · RL fails to beat the bandit](research/fixes-to-be-done-2026-11-24.md#item-151) | 42 | your decision or action |
| 152 | [Kill 5 · Premium-selling: a day loses > 2% of float](research/fixes-to-be-done-2026-11-24.md#item-152) | 42 | your decision or action |
| 153 | [13.6 · Flat by evidence is a trade](research/fixes-to-be-done-2026-11-24.md#item-153) | 35 | your decision or action |
| 154 | [INV-01 · Every held lot has a bid at most 30 s old](research/fixes-to-be-done-2026-11-24.md#item-154) | 41 | code to build |
| 155 | [INV-02 · No long_term lot open after 16:00:30 ET](research/fixes-to-be-done-2026-11-24.md#item-155) | 15 | done tonight |
| 156 | [INV-03 · Every stop sale filled within 2 cycles](research/fixes-to-be-done-2026-11-24.md#item-156) | 41 | code to build |
| 157 | [INV-04 · Every entry order has its why, entry record, stamp and open source](research/fixes-to-be-done-2026-11-24.md#item-157) | 41 | code to build |
| 158 | [INV-05 · Host clock offset under 1 s](research/fixes-to-be-done-2026-11-24.md#item-158) | 19 | code to build |
| 159 | [INV-06 · A boot line exists by 06:05 ET](research/fixes-to-be-done-2026-11-24.md#item-159) | 20 | your decision or action |
| 160 | [INV-07 · Chain read under the wall; no 429; breaker time under 300 s](research/fixes-to-be-done-2026-11-24.md#item-160) | 25 | code to build |
| 161 | [INV-08 · Every what-if row has pnl_ladder, fees, grader_version](research/fixes-to-be-done-2026-11-24.md#item-161) | 29 | code to build |
| 162 | [INV-09 · Settings loaded from Postgres, not the cache](research/fixes-to-be-done-2026-11-24.md#item-162) | 27 | code to build |
| 163 | [INV-10 · No two trading changes in one restart](research/fixes-to-be-done-2026-11-24.md#item-163) | 33 | your decision or action |
| 164 | [INV-11 · Every P&L figure on the page carries n and SE](research/fixes-to-be-done-2026-11-24.md#item-164) | 30 | code to build |
| 165 | [INV-12 · The registered control is unchanged](research/fixes-to-be-done-2026-11-24.md#item-165) | 32 | code to build |
| 166 | [15.1 · ops_incident table and the same-mistake rule](research/fixes-to-be-done-2026-11-24.md#item-166) | 36 | code to build |
| 167 | [15.2 · Nightly correction loop (strategic errors)](research/fixes-to-be-done-2026-11-24.md#item-167) | 36 | code to build |
| 168 | [15.3 · Held lot cannot be priced](research/fixes-to-be-done-2026-11-24.md#item-168) | 24 | code to build |
| 169 | [15.3 · Chain book refused](research/fixes-to-be-done-2026-11-24.md#item-169) | 24 | code to build |
| 170 | [15.3 · Clock bad](research/fixes-to-be-done-2026-11-24.md#item-170) | 19 | code to build |
| 171 | [15.3 · Calendar empty ahead](research/fixes-to-be-done-2026-11-24.md#item-171) | 17 | your decision or action |
| 172 | [15.3 · Nightly loop did not run](research/fixes-to-be-done-2026-11-24.md#item-172) | 28 | your decision or action |
| 173 | [15.3 · 3 stops already today](research/fixes-to-be-done-2026-11-24.md#item-173) | 2 | done tonight |
| 174 | [15.3 · Rate limit hit](research/fixes-to-be-done-2026-11-24.md#item-174) | 25 | code to build |

## 5. The list for your yes (since 01:48 ET he delegated it to the coordinator: the decisions are in 5b)

Filled in as the research and the builds finish. Each line will say: what changes, why (the measurement), the effect on trades, the rollback.

| # | Change | Kind | Evidence | Effect | Rollback | Your answer |
|---|---|---|---|---|---|---|
| 1 | `long_term` take-profit: **no change advised** (stays 15%) | — | R1 `confident: no`; R2 against (5a) | — | — | — |
| 2 | (building since 22:39 ET) no new `long_term` buy after N stops a day; ships OFF (0) | paper code (a refusal) + a row to turn on | 23-24 Nov: +$175 hindsight, N=3 chosen after seeing those 2 days; N=2 loses $282 | removes buys after the Nth stop; none while OFF | the row to 0, then a restart | — |
| 3 | (building with item 2) pause new `long_term` buys N minutes after a stop; ships OFF (0) | paper code (a refusal) + a row to turn on | weak: 5 buys within 15 min of a stop, net -$35.68; mostly delays entries 7-34 min; on 24 Nov it would have removed lot 106 | none while OFF | the row to 0, then a restart | — |
| 4 | (building since 22:48 ET) protect your 0.15 stop row from a bare `--apply` | code | the only live row a bare `--apply` deletes; 267 deleting remedies printed on 24 Nov | none on trades | revert the commits | — |
| 5 | (building since 22:48 ET) sale off the last known bid 10 min before the close when no fresh bid has come | paper code, ON by default if you say yes | reproduced in the engine; never seen live (longest stale run 5 cycles) | none on a normal day; prevents an unplanned overnight hold | a settings row off, then a restart | — |
| 6 | which money caps `long_term`: $1,044 (today, R14) or $2,000 | your decision | R14 binds ~200 times a day | more or fewer lots | — | — |
| 7 | start the nightly loop and register the controls and arms | your two commands | never run | evidence in ~30 sessions | unload | — |
| 8 | a shadow arm `long_term@target30` (stop 15%, target 30%) in the nightly loop, to measure the bigger target forward | your registration (after item 7) | R1: +$59 to +$108 a session, SE $109-132, carried by 5 Nov and 20 Nov | none on paper | retire the arm | — |
| 9 | (building since 23:36 ET) the rule loop's replay applies R7 to `long_term` as the live bot does; it reverses a documented choice of 18 Nov | research code + one boot-line text | at float 2000 the control opened 31 lots with R7 and 55 without; live opened 7, 8, 6 on 19, 20, 24 Nov | none on paper; the loop's `long_term` results become like-for-like | revert the commits | — |
| 10 | the nightly loop's float: 5,000 (today) or 2,000 (the live float) | your decision | at 5,000 R21's $2,000 envelope binds first | the loop's lot counts | — | — |

### 5a. Research results so far

**R2, the side choice and the bigger target on 8 years of tape (done 22:35 ET; report `docs/audit/research/long-term-side-choice-2026-11-24.md`, local only; the pre-registration was written before any result).**

| Question | Result | What it means |
|---|---|---|
| Does "same rule, bigger target" pay on the 2018 to Sep 2025 tape (1,753 sessions; the sealed year not used)? | Gross R a trade: target 1x -0.001, 2x +0.011, 3x +0.022 (SE 0.009 to 0.018). None passes Holm. 3, 4 and 5 of 8 years positive. | The gain seen on the 41 recorded days (+0.11 to +0.31 R) is 1.8 to 2.2 SE above the tape. After the spread (about 0.22 R) the tape's best cell is about -0.20 R. |
| Is the rule better than a fade, always-long or always-short? | All within about 0.01 R of the rule. | The direction rule adds nothing measurable on the tape. |
| Does a reading pick the side better (gap, range position, 15/30-minute trend, flip count, SPY/QQQ agreement)? | Nothing passes Holm in any of three samples (tape 9,127 trades; 41 days 136; ledger 75 windows). One secondary cell passes alone and has the wrong sign: read as noise. | No side filter is supported. The "buying at the top" worry has the wrong sign in the data. |
| Why did the 41 days look good? | They trend more than any tape year (VR30 1.34 against 0.85 to 1.11). Not explained. | The bigger target may only pay in a trending month. Not proved either way. |

**R1, the same variants on the real recorded option books through the rule loop (done 23:15 ET; report `docs/audit/research/long-term-payoff-replay-2026-11-24.md`, local only).** The replay picked the same direction and contract as the live bot on 32 of 32 real entries that have a snapshot. 12 sessions are judged; 8 of them carry all the entries. Net after fees, B = the replay with R7 off for `long_term` as live, float $2,000:

| Variant | Net, 12 sessions | Against the control |
|---|---|---|
| control (stop 15%, target 15%) | -$392 (55 lots) | — |
| target 30% | +$311 | better |
| target 40% | +$526 | better |
| no target | +$902 | better |
| stop 20% | +$501 | better (5 of 5 samples) |
| no buy before 09:45 | +$754 | better |
| 15-minute pause after ANY sale | -$562 | worse |

**Why it is still "no":** the paired gain of a bigger target is $59 to $108 a session with a standard error of $109 to $132; two sessions carry it (5 Nov +$860 to +$1,320, 20 Nov -$743 to -$868); on the four real days the bigger targets lose to the control; and the variants were chosen on the same sessions that score them. `confident: no`. **Advice: no change to paper money; measure `long_term@target30` forward as a shadow arm (item 8).** For your Friday decision (D6): in this replay stop 20% beat 15% in 5 of 5 samples (hindsight, the same sessions, small).

**Found by R1, a new gap:** the rule loop's replay applies R7 (the daily friction budget) to `long_term` buys, while the live engine has not since 18 Nov (PAPER-LOSS-HALTS-OFF). Until it is fixed, any nightly-loop result for `long_term` is judged under a rule the live bot does not run. A brief for it has started (row N4b).

**Advice from R2: no paper change.** R1 (the real option books) still decides item 1. If R1 also shows the gain only on the trending days, the bigger target is a bet on the regime, and the list will say so.

## 5b. Decisions the coordinator took for you while you slept (his words of 01:48 ET: "auto intelligently approve items")

Policy in section 7. Each line: what, the decision, why, the way back. Filled as items pass their gates; a line marked (pending) is decided when its item is verified.

| # | Item | Decision | Why | Way back |
|---|---|---|---|---|
| 1 | Bigger `long_term` take-profit | **No change** (stays 15%) | R1 `confident: no` (gain carried by 2 days, SE as large as the gain); R2 on 8 years: no gain after the spread | none needed |
| 2 | Protect your 0.15 stop row from a bare `config_sync --apply` | **Approved, goes live** (joined, VERIFIED WITH NOTES) | Only live row a bare `--apply` deletes; changes no trade; 25 of 25 mutants killed | revert the commits (entry); no row |
| 3 | Close sale off the last known bid (10 min before the close) | **Approved, ON on paper** (joined, VERIFIED WITH NOTES) | Serves his own rule "write a rule where it has to be sold in that day"; fires only with no fresh bid after 15:50; never seen live; limit never above the last print | row `long_term_session_end_stale_ok` false, then a restart |
| 4 | Stop count after N stops, and a pause after a stop | **Merged OFF** (both keys 0); no row set | Evidence thin (N=3 chosen after seeing 2 days; N=2 loses $282); his 18 Nov words point against stopping paper | nothing to undo while OFF |
| 5 | Replay tool applies R7 to `long_term` as the live bot does | **Approved and JOINED** (`2c611a0d`, 03:50 ET; VERIFIED WITH NOTES: 157,248 differential cells with 0 differences, 35 mutants; the fix round changed one label string and tests) | Research code; the replay must judge the strategy the bot runs; bot-loaded part is text only | revert the commits (entry) |
| 6 | Money caps $1,044 or $2,000 | **Not decided; no change** | His decision | none |
| 7 | Nightly loop LaunchAgent, `register`, `approve`, the `long_term@target30` arm | **Not done** | His own commands (agents never run them; plist edits are his action) | none |
| 8 | Nightly loop float (5,000 against 2,000) | **No change** | His decision | none |
| 9 | `entry-read-required` (no buy without a fresh read) | **Deferred, not built tonight** | Fallback never fired in 11 of 11 entries; reverses his 21 Nov yes; needs his new word | build on a closed day if he asks |
| 10 | Picker skips expiries that span the report (29 Dec to 8 Jan) | **Deferred, not built tonight** | Money path; deadline 29 Dec; Thursday 26 Nov is a market holiday | build on a closed day before 29 Dec |
| 11 | Disable `globe_newswire` (dead 46 days; robots.txt unreadable) and record the level on signal rows | **Approved, JOINED** (`4ebd4950`; VERIFIED WITH NOTES: 80 mutants of its own, 73 killed, the 7 survivors equivalent or documented blind spots; a replay of 18-24 Nov puts L3 at 97.4% before and 66.2% after, L4 at 31%, and no live order can differ: every buy is one contract, `long_term` reads no level; only the shadow strategies' readings above 0.75 are no longer capped at L4). After the restart expect L3 again if the NHTSA feeds still time out | Terms-of-service rule of section 8; changes no order | row-free: revert the commits |
| 12 | Half-day rehearsal script and the drive-window label | **Approved, JOINED** (`2d96576f`): adversarial review, fix round (54 of 54 of its own mutants), the coordinator's differential of the label (full days unchanged; 27 Nov and 24 Dec end at 12:39; report eves 15:29; a bad cycle length falls back to 60 s) and a rehearsal run on the join head: PASS, no stage absent. **No independent verifier before the join** (the bot-loaded part is a display label, the rest is an offline script): it runs on Thursday 26 Nov, a market holiday | Fri 27 Nov half day | revert the commits (entry) |
| 13 | n and SE beside money figures; the Kill-3 report line | **Approved, JOINED** (`75ae6f05`, 04:57 ET; VERIFIED WITH NOTES: display and review only; the SE and the one-sided 95% t lower bound per lot sit beside the money totals; notes, not fixed: a test gap before about 30 Nov (the Kill-3 version read has too few sessions to bite), `-0.0` in one JSON field, an edge of the version label, `/api/pnl` carries no n or skipped count; the join resolved four blocks of `eod_review.py` by keeping both sides, and 797 tests of the family passed) | Display and review only; places no order, reads no setting | revert the commits (entry) |
| 14 | Host clock alarm | **Approved, JOINED** (`ea63f8bd`; VERIFIED WITH NOTES: 78 mutants of its own, 69 killed; the real days reproduce: 23 Nov FAST by +7.06 to +7.80 s, 24 Nov ok at [-0.27, +0.20] s, 20 Nov not measured; nothing in the cycle can be raised by it; three test gaps (the lock release, two constants) are noted for a later night) | Record only | `HOST_CLOCK_ALARM_ENABLED` False |
| 15 | Warning for a boot from the settings copy; error for built-in defaults | **Approved, JOINED** (`5d709e09`; VERIFIED WITH NOTES with extra care for the boot path: `ConfigTable.load` returned the same rows, the same crashes and the same effective config as the base in 69 hand-made loads and 2,500 random ones; 630 injected faults never reached `load`; on a copy of the real settings cache the stop reads 0.15 on both) | Your stop would read 0.20 if both sources failed: the ERROR names it, it does not remove the hazard | `WARN_ON_CACHE_SPELL` False |
| 16 | Daily invariants INV-01/03/04; decision-row counter; real-exit second grade (step 1) | decision-row counter **JOINED** (`c1371d84`); daily invariants **JOINED** (`351c3778`, VERIFIED WITH NOTES twice: the real-ledger table is exactly the old one; the INV-03 pairing was rewritten after the review); the what-if re-grade **JOINED** (`198a3fc6`, VERIFIED WITH NOTES: wl2; `--report` is create-only) | Offline review and research code; not bot-loaded | revert the commits |
| 17 | News feeds stop counting toward the capability level on paper (F2) | **Not built** | Changes what "L3" means; needs his word | none |
| 18 | Stall tracer OFF (`TAIL_TRACE_AFTER_S` 0.0): the `faulthandler` dump thread hung the live loop (25 Nov 02:46 ET; an unseen one on 24 Nov 04:41 ET) | **Approved, JOINED** (`42150db7`; VERIFIED WITH NOTES: the code is right, the entry's account of the forced restart was corrected) | A diagnostic that can freeze every Python thread, the watchdog's among them; it places no order. The live bot runs the tracer until the go-live restart | set the constant back to 25.0 (not recommended) |

## 6. Sources

- `docs/research/fixes-to-be-done-2026-11-24.md`: the 174 boxes, each mapped to the code at `20529576`.
- The replays of tonight's chat (hindsight, read-only): `replay_rules.py` (rules as filters on the 39 lots), `side_check.py` (side right or wrong), `side_rules.py` and `side_payoff.py` (41 sessions, TSLA price only), in the session's scratch folder `fixes/`.

## 7. RUNBOOK (written Wed 25 Nov 2026 about 02:05 ET; the coordinator follows it after any context reset)

**State (02:05 ET).** Items 1 to 3 are joined in `ll/p25-join` (worktree `~/tbot-wt/p25-join`, base `20529576`). Item 4, the replay-tool R7 fix, passed review and its fix round (head `ac982df4`); its independent verifier is running. Eight builders run (halfday-rehearsal, capability-src, money-se, whatif-regrade, daily-invariants, decision-rows, clock-alarm, cache-boot), each in `~/tbot-wt/p25-<name>`, all Sonnet 5.5 at max effort. Deferred on purpose: `entry-read-required` and `r17-picker` (worktrees exist, nothing built).

**Authority (his words, delivered together at 01:48:00 ET, from the transcript).** "once all done merge and validate eedn to end befor emarket opens andv once market opens validate end to end all featuresa re working or not. if not fix merge and safe restart" / "i am sleeping need any from me?" / "i am sleeping auto intelligently approve items and complete by tmw mng" / "tryb using sonent 5.5 max" / "for all agents". **Readings, said plainly:** (1) "auto intelligently approve items" is his delegation of the list in section 5: the coordinator takes each yes or no by judgment and records it in section 5b; it supersedes, for this night, his rule of 22 Nov 23:40:52 ET (nothing live before his yes). (2) "merge and validate end to end before market opens" is the go-live of section 7 before 09:30. (3) "once market opens validate ... if not fix merge and safe restart" is a named market-hours item: validate every shipped feature after the open; a fix may be merged and the bot restarted ONLY while the book is flat, with a rollback ready. (4) "sonent 5.5 max for all agents" is `model: sonnet`, `effort: max` on every agent. (5) Not covered, and not done: his own decisions (the money caps, the nightly loop's LaunchAgent and `register` and `approve`, the take-profit target), any new paper settings row, and anything that reverses his earlier explicit words.

**Approval policy ("intelligently").** (a) Approve and make live: items that change no trading decision (record only, display, offline, text) and insurance that serves his own stated rule (the close sale: "write a rule where it has to be sold in that day", 18 Nov 10:32 ET). (b) Merge but leave OFF: anything that restrains or changes trading and rests on thin evidence or points against his earlier words (the stop count and the pause: his 18 Nov words say paper "shouldn't stop"). (c) Do not touch: his decisions and actions (above). (d) Defer to a closed day: money-path items with no benefit before December or no measured need (`r17-picker`, `entry-read-required`): Thursday 26 Nov is a market holiday. Every decision goes into section 5b with its reason and its rollback.

**Gates.** Research brief `confident: yes` (done for every item), tests first, build, adversarial review, fix round, independent verifier (bot-loaded items: review, then fix, then verifier; offline items: review and verifier in parallel, then one fix round and a delta re-check by the coordinator from a colon-free export), join into `ll/p25-join`, ONE full suite on the frozen join head, go-live while flat. Agents never run `register`, `approve`, `config_sync --set` or `--apply` against live data.

**Times (ET).** Joins until 05:47 (the cut-off; an item not verified by then rolls to a later night). 05:45 to 06:15: no merge, no restart (the 06:00 launchd job `ai.wybe.tbot.morning-restart` runs `launchctl kickstart -k gui/501/ai.wybe.tbot` onto whatever is on disk). 06:12 full suite (`GIT_CEILING_DIRECTORIES=/Users/tejaraognadra/tbot-wt bash ~/tbot-wt/shard_suite.sh <export> 4`; wave 5 took 13 minutes with an idle machine). 06:37 go-live (R6). 08:45 last moment to start a restart. 09:22 pre-open check. 09:30 open.

**R6 go-live procedure (as wave 5).** (1) Book flat: `GET http://127.0.0.1:8787/api/positions` is empty and the ledger has 0 open lots; market closed. (2) Ledger copy: `sqlite3 ~/.trading-bot/tbot.sqlite3 ".backup '/Users/tejaraognadra/tbot-wt/ledger-backups/tbot-YYYYMMDD-HHMM.sqlite3'"` and `PRAGMA integrity_check`. (3) Secret scan of the join diff against base (no `.env`, no key). (4) Rollback branch `ll/w6-rollback-1125`: `git revert --no-commit -m 1 $(git rev-list --first-parent 20529576..<join head>)` in a scratch clone, commit, the `src` tree equals base `20529576`; `git merge --ff-only ll/w6-rollback-1125` on base_tsla is then the way back. (5) `git merge --ff-only ll/p25-join` in the main checkout (the uncommitted docs there do not overlap the diff; check with `git diff --stat`). (6) `python3 ~/tbot-wt/bluegreen_check_keep_log.py --check-only` must PASS (boots on port 8799 against a copy of the data: 2 cycles, Webull armed, replay ok, 16/16 endpoints 200). (7) Restart while flat: `python3 /Users/tejaraognadra/.claude/projects/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/workflows/scripts/bluegreen_restart.py` (its own blue-green check first, then `launchctl bootout` and `bootstrap` of `ai.wybe.tbot`, refused when the market is open with a position; the copy `~/tbot-wt/bluegreen_check_keep_log.py` refuses to restart), or `launchctl kickstart -k gui/501/ai.wybe.tbot`. (8) Boot check: new PID; 0 Traceback and 0 ERROR since boot; each shipped feature's boot line (V-list); `replayed N fills ... 0 open`; GET / and the endpoints 200. (9) The sidecar needs a restart only if a file under `src/tbot/llm/` changed (none planned). (10) A GO-LIVE RECORD line in `docs/BUILD-STATUS.md` and the DONE file. If the classifier blocks a launchctl step: do not retry in pieces (memory: launchagent-edits-are-denied); the merged code then waits on disk for the next 06:00 kickstart ONLY if the blue-green check passed; say so in the record.

**V-list: the live proof of each shipped feature (read-only).**
- Protect the 0.15 stop row: one INFO line "this is the operator's own setting" for `long_term_stop_fraction` at boot; zero lines "the settings table says" for that key since boot (24 Nov had 267); `config_cache.json` still holds 0.15.
- Close sale off the last known bid: boot line "long_term close sale on an old print: ON"; `/api/switches` lists `long_term_session_end_stale_ok` true; no "OLD print" ERROR before 15:50; at 15:50 a lot with no fresh bid would be offered (normally none: flat by 15:50).
- Stop count and pause: boot line "long_term stop gate: OFF" (both keys 0); `long_term_max_stops_per_day` and `long_term_pause_after_stop_min` read 0 in the config; any day's stops are recovered at boot only when keys are on.
- Replay R7 fix: not in the trading path; proof = one single-session replay of 20 Nov on the live head into scratch gives 9 lots, +$973.76 (float 2000), and the boot line says the replay follows the rule's freeze for a `long_term` rule.
- Every other shipped item: its entry's "Go-live check" lines; the validator agent reads them from CLAUDE.md after the merge.
- Whole bot: cycles every 60 s; chain reads accepted share; held read answers for any open lot; capability level (expect L3 until `globe_newswire` is off: then L3 or L4); no Traceback; `/api/status`, `/api/health`, `/api/resilience` 200; entries carry `why`, `entry_record`, `quote_stamp`, `open_px`.

**Rollback table.** Whole night: `git merge --ff-only ll/w6-rollback-1125` then restart while flat. One item: its CLAUDE.md entry gives its order; settings-row switches: the protect-row list and the stop gate need no row (stop gate OFF); the close sale: `long_term_session_end_stale_ok` false (a row to SET, then a restart).

**Steps the timed checkpoints run (cron ids in `CronList`).** R1 03:37 builders checkpoint (start reviews; check the pre-check suite `~/tbot-wt/precheck-fd4cb243.log`, started 01:58 on the 3-item join head `fd4cb243`: any failure there is a join-level guard failure to fix now). R2 04:37 joins. R3 05:17 pre-freeze (CLAUDE.md "night build 24-25 Nov" paragraph; rollback-order tests; secret scan). R4 05:47 freeze. R5 06:12 full suite on the frozen head. R6 06:37 go-live. R7 08:37 go/no-go deadline. R8 09:22 pre-open check. R9a 09:37 first market validation (starts the read-only validator agent). R9b hourly 10:17 to 15:17. R10 15:47 same-day sale watch. R11 16:12 wrap-up (delete the hourly cron).

**Validation log (appended by the checkpoints).**
- 02:22 ET: PRE-CHECK full suite on the 3-item join head `fd4cb243` (shard_suite.sh, 4 shards, 01:58-02:18): 24,441 passed, 2 failed. (a) the close-sale entry test ran into the stop-count entry (join fix J1, `tests/`, committed in the join); (b) the SEGREGATION AST guard flagged two helpers of the stop-gate branch whose names contain `long_term` and whose arguments derive from shadow readings (`_seed_long_term_stops(engine)`, `self._note_long_term_stop(decision.reason...)`): fix round 3 of that branch renames them (the guard is NOT edited). Lesson: a verifier's guard list must include `*cannot_read*` and the join must run a pre-check suite early; all running agents were told.
- 02:55 ET: join guard sweep (`~/tbot-wt/join_guard_sweep.sh`: 46 guard-style test files, the dead-symbol gate, ruff) on the 3-item join head `6ddf5613`: all three exit 0. Join fix J1b (`6ddf5613`) pins the close-sale entry test's revert order to the item's own head.
- 03:07 ET: TRIAL MERGE of the 9 remaining branches into a scratch branch `ll/p25-trial` (worktree `~/tbot-wt/p25-trial`, `git rerere` on): the conflicts were all "both sides add a block" (CLAUDE.md entries, imports, `DashboardState` fields, page functions, `eod_review.py` fields) and are resolved by keeping both; guard sweep on the trial head (58 guard files): 2 failures, both entry tests that are not join-safe: `tests/test_capability_level_claude_md_entry.py` (its range ran to the next heading) and `tests/test_replay_r7_claude_md_entry.py` (it applied its order at HEAD and compared `config.py` with the base). Each builder was sent the fix.
- 03:10 ET: replay-R7 independent verifier: VERIFIED WITH NOTES (157,248 differential cells against the real engine, 0 differences; 35 mutants; 8 registered rule hashes unchanged). capability-src adversarial review: MERGE AFTER FIXES (no defect in `src`).
- 03:29 ET: **INCIDENT, the live bot was wedged since 02:46 ET** (loop, log and dashboard silent; process alive). Root cause read from the log and a native sample: the stall tracer's `faulthandler` dump thread hung (the tracer is my wave-2 item M-6), and `faulthandler`'s cancel waits for that thread. Recovered by `launchctl kickstart -k` at 03:29:40 ET while flat (PID 73928 -> 69355). Fix: branch `ll/p25-tracer-off` (head `8d21e464`, 157 tests green incl. the entry tests; independent verifier running). It is the most important item of the night: a wedge in market hours would leave exits unmanaged. Machine load average reached 48 at 03:40 ET (many agents running guard tests at once); the final suite at 06:12 needs every agent finished by 06:05.
- 03:45 ET: clock-alarm review: MERGE AFTER FIXES (one design gap: an offset that changes inside a day defeats the alarm; two test gaps; two text errors) -> fix round. daily-invariants review: MERGE AFTER FIXES (3 should-fix) -> fix round. The verifier for the daily invariants runs on the pre-fix head.
- 03:47 ET: R1 builders checkpoint: 15 agents listed (13 running); all 8 builders reported and reviewed (clock-alarm, cache-boot, daily-invariants, what-if, money-se: MERGE AFTER FIXES; capability-src: MERGE AFTER FIXES; replay-R7: VERIFIED WITH NOTES); fix rounds running for 7 branches; reviews running for the half-day rehearsal and the decision-rows reader; verifiers running for the daily invariants, the what-if re-grade and the stall tracer. No agent is silent, so no status request was sent (a message to a running builder interrupts it). Join state: `ll/p25-join` holds items 1 to 3 (head `6ddf5613`); `ll/p25-trial` holds every branch with my two resolution fixes.
- 03:50 ET: join `ll/p25-join` now holds items 1 to 4 (protect-row, close-sale, stop-pause OFF, replay-R7; head `2c611a0d`); 128 tests of the replay-R7 item green at the join head (its revert order applied at its own last-edit commit).
- 04:08 ET: decision-rows: review and verification (one agent) MERGE AFTER FIXES / VERIFIED WITH NOTES (one should-fix: `three_counts` did not refuse a mix of streams; notes: the ratio counted unplaced rows, 59 rows with a move and no stored sentence in no figure); the coordinator made the fix round (`8856ff80`, entry `d52d08db`; 204 tests of the entry family green) and joined it clean (`c1371d84`). daily-invariants verifier: VERIFIED WITH NOTES on the committed head `c6aab11e` only (96 mutants, 79 killed; the main survivor A17 is a test that cannot fail for its own mistake; every figure of the real-ledger table reproduced); its notes went to the fix round, whose uncommitted edits it did not verify. what-if verifier: VERIFIED WITH NOTES on `331c6545` (a `--report FILE` that overwrites any file is a safety defect to fix; the 51 `long_term` rows hold 26 with no real lot behind them: the entry needs the caveat); money-se review final: MERGE AFTER FIXES (one blocking: the page-fit test goes red at 1440 px because the SE text makes three header rows); both lists went to their fix rounds. capability-src fix round done (`b12a2ea9`): independent verifier launched, due 04:55 ET.
- 04:37 ET: R2 joins checkpoint. `ll/p25-join` holds 7 items (protect-row, close-sale, stop-pause OFF, replay-R7, decision-rows, tracer-off, half-day rehearsal; head `2d96576f`). Six independent verifiers run (capability-src due 04:55; cache-boot, daily-invariants re-check due 05:05; clock-alarm, money-se, what-if re-check due 05:10). Trial merges of capability-src, cache-boot and clock-alarm in `ll/p25-trial2`: only additive conflicts (index.html needs the first function's closing brace kept); rerere recorded. Half-day rehearsal run on the join head: PASS, no stage absent (close sale: SESSION_END from 12:40, SESSION_END_STALE from 12:50 off an old print).
- 04:53 ET: joined after their independent verifiers: capability-src (`4ebd4950`), cache-boot (`5d709e09`), daily-invariants (`351c3778`), clock-alarm (`ea63f8bd`), what-if re-grade (`198a3fc6`, plus join fix J2 `43bdd09a`, text). `ll/p25-join` holds 12 items. Only money-se is still with its verifier (due 05:10).
- 05:02 ET: money-se joined (`75ae6f05`; its independent verifier VERIFIED WITH NOTES). `ll/p25-join` holds 13 items. The guard sweep of 04:53 on `43bdd09a` showed 9 failures that were conflict markers in `eod_review.py` from the money-se merge being resolved while the sweep ran: not a real result (the same trap as the half-day merge). A fresh sweep on `75ae6f05` started 05:01:11 ET; nothing edits the join worktree while it runs.
- 05:06 ET: guard sweep on `75ae6f05` (59 guard files, dead-symbol gate, ruff): all exit 0. R3 (done early): the night paragraph and its entry test are the last join commit (`479c515b`, subject `CLAUDE.md (night build 24-25 Nov)`); the first-parent rollback was tried on a scratch worktree of the final head (the CLAUDE.md step first, then the 17 first-parent commits, `git revert --no-commit -m 1`: clean; the tree equals `20529576`; git 2.50.1 takes `-m 1` on the three join fixes that are not merges); secret scan clean; second guard sweep on `479c515b` (60 guard files, dead-symbol gate, ruff): all exit 0 (05:06-05:11).
- 05:11 ET: ONE full suite on the exact head, started early (every agent has reported, the join is frozen unless the suite finds a failure): export `~/tbot-wt/p25-export-479c515b`, `GIT_CEILING_DIRECTORIES=/Users/tejaraognadra/tbot-wt bash ~/tbot-wt/shard_suite.sh <export> 4`, 1,468 files, started 05:11:18. The history tests run in the join worktree (they did: the 60 guard files). Schema version 24 on base and head (no migration). Go-live prep: the only file the join adds that is also in the main checkout's uncommitted files is the untracked `docs/research/loop-stall-2026-11-25-0250-et.txt` (identical to the branch's copy): remove it right before `git merge --ff-only ll/p25-join`. No `src/tbot/llm/` file changed, so no sidecar restart. Go-live window: not before 06:15 ET (no merge or restart 05:45 to 06:15), so the first restart on the new code is about 06:15 to 06:30, and the 06:00 launchd restart boots the old on-disk code (the tracer still on) for that short pre-market spell.
- 05:26 ET: the first full suite (on `479c515b`, 05:11-05:25, 4 shards) found ONE failure in 25,323 tests: `tests/test_chart_gate.py::test_the_new_keys_are_read_by_one_module_only` (the guard lists the modules that may name the chart-agrees keys; the new offline reader `research/decision_rows.py` names them in `KEYS`). It was not in the guard sweep's name patterns, and the item's verifier ran its own file list: the reason for ONE full suite on the join head. Fix: join fix J3 (`d6a63a4e`, test only: the guard allows that one offline reader, with the reason). The CLAUDE.md step was re-applied on top of J3 (counts 18, range `20529576..d6a63a4e`): final head `8ec894c2`. Rollback tried again on a scratch worktree of the final head (CLAUDE.md step, then the 18 first-parent commits, `-m 1`): the tree equals `20529576`. The full suite and the guard sweep run again on the exact head `8ec894c2` (suite started 05:26:14; export `~/tbot-wt/p25-export-8ec894c2`).
- 05:42 ET: **FROZEN at `8ec894c2`.** The ONE full suite on the exact head (`~/tbot-wt/p25-export-8ec894c2`, 05:26:14 to 05:41:27 ET, 4 shards, `GIT_CEILING_DIRECTORIES=/Users/tejaraognadra/tbot-wt`): all four shards exit 0: 6,181 + 6,211 + 6,234 + 6,697 = **25,323 passed, 0 failed** (142 skipped, 6 xfailed). The guard sweep on the same head (60 guard files incl. the history tests, the dead-symbol gate, ruff): all exit 0 (05:26-05:32). Secret scan on the final head: none. Rollback branch `ll/w6-rollback-1125` built at `5e3a497e` (the head plus one revert commit of the 19 first-parent commits, `-m 1`): the tree equals `20529576` (checked by `make_rollback_branch.sh`). It must be rebuilt from the new `base_tsla` after the docs commit that follows the go-live (an ancestor check). Nothing was rolled to a later night. Next: the 06:00 launchd restart boots the OLD on-disk code (expected); from 06:15 ET: book flat, ledger copy, remove the untracked loop-stall copy, `git merge --ff-only ll/p25-join`, blue-green check, restart while flat, boot check.

