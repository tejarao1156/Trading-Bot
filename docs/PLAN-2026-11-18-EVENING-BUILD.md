# Plan for the evening of Wed 18 Nov 2026: long_term same-day sale, sell intelligently, learning

**Version 4, written 18 Nov 2026, 11:54 ET.** It applies review round 2 (two reviewers on version 3,
11:39-11:53 ET; both "ready after fixes"; 2 blocking, 26 should-fix; section 10) and adds section
6.14 (item 14) from its brief. Versions 1-3 are saved as `~/tbot-wt/PLAN-2026-11-18-EVENING-v1.md`,
`-v2.md`, `-v3.md`. Next: round 3 on version 4. Nothing is built before the rounds meet the stop rule
(section 9). Your 11:38 "try completing fast" makes the rounds shorter (one round may cover only what
changed); it does not relax the stop rule.

## Live status (refreshed every minute)

<!-- LIVE-STATUS:START -->
**Last ping:** 2026-11-18 11:57:57 ET · **Live bot:** up (PID 12225) · **Laptop:** **on battery**, 74% · **Load:** 9.3 · **Test processes:** 0 · **Free disk:** 10 GB · **Free swap:** 0.8 GB

**Overall: 43% complete, ETA 21:26 ET** (% and ETA are estimates: time used against each step's planned time; a running step shows at most 95% until it is done)

| # | Step | Status | % complete | ETA (ET) | Agent activity | Note |
|---|---|---|---|---|---|---|
| R1 | Research: long_term same-day sale and other rules (read-only) | done | 100% | done 10:56 | — | Done 10:56: same-day sale on the 6 overnight trades -$15.80 vs -$280.80; replay mixed; target +25%/+20% and 7-21 DTE held in most sets; build design ready |
| R2 | Research: automatic parameter learning, safe for production (read-only) | done | 100% | done 10:55 | — | Done 10:55: nothing learns today (data and outcomes never meet; 12 proposals all insufficient); design: one learner via pre-registered arms in the rule loop; 8 decisions for you |
| R3 | Design: items 5, 6, 7, 9a, 9b (read-only) | done | 100% | done 11:06 | — | Done: designs for 5, 6, 7, 9a, 9b; corrections (halt needs 30 days here; band is 22-58 days; 9a not safe at 20 s) |
| R4 | Design: item 14 (sell intelligently: give-back and trend-turn for long_term) and tonight's shadow arms (read-only) | done | 100% | done 11:49 | — | Done: give-back and trend-turn cut winners in the replay (-$20 to -$434); give-back on at 5%, trend off; shadow-capture defect found |
| W3 | Web research: new rules for the strategies (your 11:51 ask) | running | 4% | 14:22 | — | Checked against the ledger's dead families; does not hold the build |
| W2 | Web research: practitioner methods and backtests on exits | running | 4% | 14:12 | — | Informs shadow arms; does not hold the build |
| W1 | Web research: academic evidence on intelligent exits (your about 11:50 ask) | running | 4% | 14:12 | — | Informs shadow arms; does not hold the build |
| P2 | Plan version 2: one section per item from the three briefs | done | 100% | done 11:09 | — | Version 2 written 11:09 |
| RV | Review rounds: two fresh reviewers a round until the stop rule holds | running | 26% | 14:11 | — | Round 2: reviewer (asks, rules) READY AFTER FIXES, 0 blocking, 15 findings; reviewer (steps, code) running. Then version 4 and a short round on 6.14 |
| D | 16:08 day verdict; fix the board's stale section | waiting | 0% | 12:12 | — | At 16:08 |
| A | Group A: items 4, 5, 14 - build, review, fix, verify | waiting | 0% | 18:11 | — | Only after the stop rule holds |
| B | Group B: items 9b, 13 - build, review, fix, verify | waiting | 0% | 18:11 | — | 9a only if the afternoon stays clean |
| C | Group C: item 8 seed arms and item 10 phase 1 (report script, pre-registration note) | waiting | 0% | 16:41 | — | Nothing the bot loads |
| J2 | Join L2, L3, L8, A, B; full suite; rollback branch and proofs 4, 5 | waiting | 0% | 20:41 | — |  |
| G | Restart bot and sidecar (flat, before 05:45); item 7 setting; end-to-end test | waiting | 0% | 21:26 | — |  |
<!-- LIVE-STATUS:END -->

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
| 11:24 | "Cool. So we are making those changes, right? If I'm not wrong. And a learning loop as well. You can add that to a plan as just iterate, find the gaps and add to a plan. Okay." | Read as "Build it" for item 14 (paper, prod pinned); item 10 in phases | You can still say "shadow first" for item 14 |
| 11:38 | "try completing fast" | Shorter rounds; groups B and C first | It does not relax the stop rule (your 10:50 "100% sure") |
| about 11:50 | "Similarly, why don't you do a deep research in the internet on how we can enhance this particular thing?" | Three web research briefs (section 6.15) | They inform shadow arms; they do not hold tonight's build |
| 11:51 | "In the strategies, adding new rules or something like that." | The third brief: new strategy rules | — |

**L2 (item 1) changes paper exits.** It rests on your 17 Nov "yes to all" (row L2). At 10:29 today I
asked "keep L2 tonight, or hold it?"; you did not answer. I keep it unless you say "hold L2", or "L2
shadow first" (one session of logging, no sale).

## 2. What changed since the table you approved at 10:45

| Item | At 10:45 | Now | Why |
|---|---|---|---|
| 6 (R7) | "Needs your yes"; at 10:49 I read it as yes | Not built unless you choose (decision 1) | With item 4 both halves of a trip fall on the same day, so R7 counts the round trip as designed; today's block came from lots bought two days earlier. **The cost:** with a $50 budget and round trips of $40-45, R7 allows about one `long_term` entry a day under any of A, B or C. R7 refused buys on 9, 11, 12 and 18 Nov (169, 34, 13 and 64 refusals) |
| 8 (more rules) | Paper, one yes per rule | Shadow arms first | About 60 variants were tried on 20 days (about 3 independent looks), all in-sample |
| 9a (read every 20-30 s) | "Approved; goes in tonight if the afternoon stays clean" | Not tonight | Reads take 9.8 s median and 45% are over the 10 s budget; only the page would gain |
| 9b (one band first) | "45-to-90-day contracts" | The 22-58 day band | The hot band is 0-21 days; the listing has no expiry from 59 to 92 days |
| 14 (new) | — | Give-back and trend-turn exits for `long_term` | Your 11:22 and 11:24 words |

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
| 4 | `long_term` sells every lot the same day; no new `long_term` entry in the last 10 minutes before the flatten | Paper | Same-day too (pinned True; moot while `long_term` is off on prod) | A | To build; live only with item 1 |
| 5 | The two-losing-days halt switched off on paper | Paper | Keeps the halt (pinned); dormant there too while the environment sets 30 days | A | Default: **leave it tonight** (decision 2) |
| 6 | R7 and forced exits | Paper | — | — | Decision 1 (default: not built) |
| 7 | MACD/RSI RSI lines 30/70 to 35/65 | Shadow | — | rows | Two settings rows at the restart |
| 8 | More `long_term` rules: target +20% or +25%; expiry 7-21 days | Shadow arms | — | C | Seed rules only |
| 9a | Read the chain every 20-30 s | Data | — | — | Not tonight |
| 9b | Read the 22-58 day band first | Data | — | B | To build |
| 10 | Automatic learning, phase 1 (nothing the bot loads) | Shadow | — | C | To build |
| 11 | The rest of the learning loop (T5.6, T4.x, T2.x, T0.2, T5.1-T5.5) | Mixed | Pinned | — | Later nights |
| 12 | Keep the Webull connection open; a timeout above 3 s | Data | — | — | Thursday, with a brief |
| 13 | A 429 stops new requests at once; a tighter thread-pool guard | Data | — | B | To build |
| 14 | Sell intelligently: give-back (on) and trend-turn (built, off) for `long_term`, profit only | Paper | Pinned off | A | Section 6.14; its own review in round 3 |
| 15 | Web research: exits (academic, practice) and new strategy rules | Research | — | — | Due 14:15-14:30; feeds shadow arms (6.15) |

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

**Every dated CLAUDE.md entry is written by the integrator after the join, one per item**, so the
groups do not conflict on the same file: item 4 (LONG-TERM-SAME-DAY, also amending LONG-TERM's "its OWN
exit function -- never `should_exit`, whose overnight flatten ..."), item 5 (LOSING-STREAK-PAPER-OFF),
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

- Design (R1 section 4): a last rung `SESSION_END` in `long_term_exits.decide`, after the target and the
  stop. Due when the lot opened on an earlier Eastern day, or when now is inside the flatten window
  (`_rules_at(now).close_before_end_min`: 15:40; 15:30 before a release; 12:40 on a half day). A due
  lot with no fresh printed bid holds; the cycle record says so.
- No new `long_term` entry in the last 10 minutes before the flatten, as the replay did. Without it a
  lot bought at 15:35 is sold minutes later for a round trip of spread. Where: the engine's `long_term`
  entry path (it can read `_rules_at(now)`; `compute/long_term.py` cannot), as a module constant
  `LONG_TERM_LAST_ENTRY_BUFFER_MIN = 10` added to `close_before_end_min` (minutes before the close: 20
  normally gives 15:40, so entries stop at 15:30; 30 before a release gives 15:30 and 15:20; on a
  half day 12:40 and 12:30). The engine's existing gate (`too_late_to_open`, `exits.py:3180`,
  `engine.py:2265`) stays; R1's test 10, which pins 15:39, changes to 15:30 with this reason.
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
- What it gives up and its residual risk: the evidence is your 6 real overnight trades ($265 better
  sold at 15:40; about $191 of it is the blind stop that L2 fixes on its own, so about $75 is left, n=6).
  The replay on 20 days has no stable sign: with R7 modelled, overnight holding came out ahead (all days
  +$1,939 against -$56; dense days +$1,276 against +$611); paired on the lots the rule changes, same-day
  is $1,916 worse on all days and $304 better on dense days. It cuts overnight winners too (11 Nov call
  +$394.86). A due lot with no fresh bid, or an unfilled limit order, is carried and sold at the next
  fresh bid (3 of 88 replay lots). Spreads near the close were not studied. **This is your risk rule,
  not a measured edge.**
- Tests: R1 section 4 lists 11, each named after the mistake, plus the late-entry cut-off and the
  None-safe argument.
- Gate: item 4 is not live without item 1. If you say "hold L2" or "L2 shadow first", the go-live also
  sets `long_term_same_day_only` to False, and item 4 waits.
- If a `long_term` lot is open at go-live (R7 blocks buys today, so the book should be flat), item 4's
  row is set to False at go-live and I tell you; it goes live on the next flat night.
- `long_term`'s parameter version is bumped at go-live, so no learner pools overnight lots with
  same-day lots (R2; `strategy_parameter_version` has 0 rows today; CLAUDE.md section 5: tiers are
  never blended).
- `long_term@overnight` keeps your overnight question testable only after you install the nightly
  LaunchAgent (U1).

### 6.5 Item 5: the two-losing-days halt (decision 2; default: leave it tonight)

- **Correction of what I told you at 10:35:** I said the halt would stop paper tomorrow if the loss
  passed $200. That was wrong. On this host the environment sets `consecutive_loss_days` to 30 (boot
  warnings 9 Oct to 3 Nov; `/api/drawdown` shows `required: 30` today), so it needs 30 losing days in a
  row and cannot stop paper soon. It last armed 7-9 Oct. Prod's halt is dormant the same way.
- **Default: leave it tonight.** Removing it changes nothing today, while it touches at least 7 files
  on the money path (`engine.py`, `config.py`, `app.py`, `api.py`, `index.html`, `capital.py`,
  `lab_gates.py`, `losing_streak.py`). Say "remove 5" and it is built in group A after items 4 and 14,
  as R3 section 1 designs it: a bool `losing_streak_halt_enabled` (paper False; prod pinned True;
  rollback row; a boot line that prints the day count in force and its source; `_consecutive_loss_gate`
  returns at once when off; `app.py:11317` and `:12317` change, which are not boot-call lines).
- **The real stoppers on paper:** R7 (about one `long_term` entry a day, section 2) and the daily kill
  switch. The kill switch compares the day's realised loss with the current float equity, so on a
  $2,000 float it trips at about $667 of realised loss in one day; today is -$540, about $127 short (round
  1's computation). It stops new buys for the rest of that day; exits still run. The drawdown halt
  stops new buys if the trading money falls to $400 ($1,060 away now). Both stay.

### 6.6 Item 6: R7 and forced exits (decision 1; default not built)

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
- A separate lever: the $50 is 5% of the `capital` settings row ($1,000), while the trading money is
  $2,000. Setting `capital` to 2,000 would double the budget to $100 (about two entries a day). Not
  proposed; your call (decision 1).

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
- Tonight they are only seed rules of the nightly loop: `long_term@overnight`, `@target20`, `@dte7_21`
  (and item 14's arms); R4b says which the rule format can express today. No paper change.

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
- How production stays safe (R2 section 5): every learned value is a proposal row first; prod profiles
  pin every learning switch off (`enforce_profile`); no automatic change may loosen a risk rule
  (`NEVER_LOOSENED`); at most one change per strategy per 20 sessions; probation and an automatic revert
  on a measured drop; an audit row for every write; AST import-closure tests keep the learners away
  from the order path; the dashboard stays read-only.
- Phase 2 (Thursday night, bot-loaded): L-D1, L-D2, L-D4, L-D8. Phase 3 (later): the AI proposer and
  the council's "why no trade" (T4.x), the automatic pause redesigned per decision 4.

### 6.14 Item 14: sell intelligently (group A, the same builder as item 4, after item 4)

Brief R4b (in by 11:49 ET). Everything below is under n=30.

- **What the evidence says, plainly:** on your 14 real lots (replayed on the held-watch prices with
  the same-day sale on; baseline +$953.50), an intraday give-back with the other strategies' keys
  ($5 gate, 0.25) loses $434; with a gate of 5% of the price paid it changes the total by -$20; 10%
  by -$80; the trend-turn rung by -$135 to -$325. They cut winners: on 12 Nov three lots peaked at
  +68% to +81%, and a give-back sells them at +$20 to +$25 where the ladder sold at +$90 to +$215. The
  one variant that gained, "ride after the target" (no sale at +15%; sell when the lot gives back 40-50%
  of its peak gain; the 15:40 sale still applies), made +$275, on 3 lots of one day only. The 20-day
  replay also favours no fixed target.
- **Design:** two profit-only rungs in `long_term_exits.decide`, after the stop and before item 4's
  `SESSION_END`; each needs a fresh printed bid at or above the price paid; new reasons
  `long_term_giveback` and `long_term_trend`, both in the re-buy cool-off sets; the same sell path. The
  engine already computes both readings per lot each cycle (`engine.py:4613-4617`); `decide` gets two
  keyword inputs; the engine computes `is_long_term` before the readings and calls `_giveback_reading`
  with `long_term`'s own gate. L2's held read sets the quote age before the rungs run.
- **Keys (`long_term`'s own; prod pinned off; rollback rows to set; one boot module):**
  `long_term_giveback_enabled`, `long_term_giveback_gate_fraction` (default 0.05 of the price paid;
  bounds 0.02-0.30), `long_term_giveback_fraction` (0.25; bounds 0.10-0.50),
  `long_term_trend_turn_enabled`, `long_term_trend_gate_fraction` (0.08). The bounds go in
  `storage/config_table.py` (added to group A's files).
- **Defaults (decision 3):** give-back ON at 5% and 0.25 (about no change on the replay; it keeps a lot
  from giving back a peak gain inside the day); trend-turn built but OFF until 30 lots are measured.
  "Ride after the target" is not built on paper tonight: it is a shadow arm first (item 8), because it
  rests on 3 lots.
- **Defect found and fixed with it:** the shadow capture of both readings keeps one slot, so the last
  lot wins (`engine.py:4674`, `:4692`; the comment at `:4645` says "at most one long_term lot is ever
  open", but the ledger shows 3 open on 12 Nov and 2 on 9 Nov and 16-18 Nov). Item 14 captures per lot.
- **Restart:** the give-back reading is blind for a lot opened before the process started; the trend
  reading is not. With item 4 only a mid-session restart can matter.
- **Shadow arms (group C, with item 4's code):** `long_term@target20` needs no code;
  `long_term@overnight` needs item 4's two learning-loop changes (`bases.base_blocks` follows the key;
  `interpret.long_term_profile_for` takes the flag from the rule's `exit.overnight`) and must be
  "observed", not a control. `@giveback` with a scaled gate, `@trendturn`, `@ride_after_target` and
  `@dte7_21` (the format has no `target_dte`) need small code changes in `research/replay.py`,
  `interpret.py` and the trend hook: Thursday. The candidate cap is 7. Rules are registered after the
  merge (the freeze uses the command's own defaults), and a rule replays only sessions after its
  registration: the first replay is the evening of Fri 20 Nov, and only once you install the nightly
  LaunchAgent (`docs/ops/README.md`).
- Tests: R4b lists them, each named after the mistake (a rung that sold at a loss; a rung that sold
  on a stale bid; a give-back on the global $5 gate; a reading of another lot; prod pinned off).
- Also known, and told to you at 11:22: in shadow the give-back would have sold two winners at +$25
  instead of +$395 and +$15 instead of +$325 (both gains came overnight, which item 4 removes). R1
  section 3 said "do not build" the give-back (its 15% gate: 5 better days, 9 worse). "Profit only" is
  narrower than your 11 Nov words (LONG-TERM-TREND-SHADOW), which also named the loss side; the loss
  side stays the -20% stop tonight.

### 6.15 Item 15: the web research on exits and new rules (your 11:50 and 11:51 asks)

- Three read-only briefs, due 14:15-14:30: `docs/research/intelligent-exits-academic-2026-11-18.md`,
  `docs/research/intelligent-exits-practice-2026-11-18.md`, `docs/research/new-strategy-rules-2026-11-18.md`.
  The third first reads the ledger and the dead-family list, so it does not bring back a dead idea.
- Each ends with at most six rules to run as shadow arms, with exact parameters and a retire rule.
  They become seed rules on a later night, and reach paper only with your yes per rule.

## 7. Order and gates

The brief files under `docs/audit/research/` are git-ignored (`.gitignore:71`): builders read them by
absolute path in the main checkout (`/Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git/docs/audit/research/...`).

1. **Docs commit D2 on `base_tsla`** (documents only): this plan, `docs/BUILD-STATUS.md`, the night plan,
   `docs/research/auto-parameter-learning-2026-11-18.md`. Never `docs/MONDAY-VALIDATION-CHECKLIST-2026-11-16.md`.
   Proof 1: `git diff --name-only 01e42846 D2` lists only `docs/` files. No other commit on `base_tsla`
   until the fast-forward in step 8.
2. **Staging branch K** from D2: merge L2, L3, L8 group 1, L8 group 2 (round 2 simulated it: no
   conflict); each group's own tests run on K, L8 group 2's again (it was verified without group 1's
   four fix-round commits). Line numbers move on K (for example L2 adds 278 lines to `engine.py`).
3. **Builders from K**, once the rounds end (even before 16:05):
   - Group A, one builder, items 4 then 14 (then 5 only if you say "remove 5"): `config.py`,
     `storage/config_table.py`, `engine.py`, `long_term_exits.py`, `paper_trading/compute/long_term.py`,
     `app.py` (boot-call lines; item 5's two hunks if built), `bases.py`, `schema.py`, `interpret.py`,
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
   dirty docs files never block the fast-forward):
   - `ll/m-rollback-tonight`: the code of J `01e42846` (takes back tonight; R4 and batch B stay).
   - `ll/m-rollback-r4`: the code of D `4353467e` (takes back tonight, R4 and batch B; the same code as
     `c701e67e`).
   Proofs for each: 4 (`git diff --exit-code <J or D> <branch> -- . ':(exclude)docs'`), 5 (M is an
   ancestor of the branch), 6 (its diff from M shares no path with the dirty files). The old
   `ll/r4-rollback` cannot fast-forward from M; the night plan's 5.3 line and the runbook name the new
   branch. A rollback of L3 also restarts the sidecar.
8. **Go-live, while flat, before 05:45 ET** (the 06:00 LaunchAgent restart boots whatever is on disk;
   if go-live is not done by 05:45, `base_tsla` stays at D2 and 06:00 boots J's code):
   1. Check `base_tsla` equals D2 and the book is flat (`/api/data/positions` empty). Note cash and the
      realised P&L from `/api/account`.
   2. `git merge --ff-only M` in the main checkout.
   3. `bluegreen_restart.py --check-only` (path in the runbook; it boots the main checkout, so it checks
      M only after step 2).
   4. Item 7's rows: `python -m tbot.storage.config_sync --set macd_rsi_rsi_low=35 macd_rsi_rsi_high=65`.
   5. Restart the bot: `launchctl kickstart -k gui/501/ai.wybe.tbot`.
   6. Restart the sidecar: `kill 44861`; wait until `ps -p 44861` shows it gone (it holds an flock in
      `llm.lock`; the file stays, and exit 75 means the lock is still held); then from the repo root
      `nohup .venv/bin/python scripts/llm_shadow.py --serve >> logs/llm_sidecar.out.log 2>&1 & disown`
      (it loads its own key).
   7. Boot checks: every new boot line; no error-list line; cash, realised P&L and open lots equal to
      the cent with step 1; the R4 line; the sidecar's first pass.
   8. The end-to-end test, then the pop-up.
   **If any check in 2-8 fails:** fast-forward to `ll/m-rollback-tonight` and restart (and the sidecar);
   if the R4 part is at fault, `ll/m-rollback-r4`. Tell you at once.
9. **Cut-offs:** a group not verified by 00:30 ET stays out (room for a second full suite); M is built
   without it. Item 4 does not go live without item 1; item 14 not without item 4.
10. **Tomorrow, Thu 19 Nov, rollback triggers** (decision 6 asks for one in-market restart, while flat):
    a `long_term` lot still open at 15:45 with a fresh bid; any 429 line; chain pauses in 5 or more of the
    first 15 minutes; fewer than 8 usable minutes in 09:30-09:44; a program error from the new code. The
    branch: `ll/m-rollback-tonight`. The monitor and the wake-up timers are re-dated for 19 Nov. Watch
    points: 09:46 the data verdict; 15:30-15:40 the first same-day sale; 16:08 the day verdict.

## 8. Decisions for you

Defaults apply if you do not answer before group A starts.

1. **Item 6 (R7):** A, B or C; or set the `capital` row to 2,000 (budget $100). Default and advice: C.
   Any of A, B, C gives about one `long_term` entry a day at today's round trips.
2. **Item 5:** default **leave it tonight** (it needs 30 losing days here and cannot stop paper). Say
   "remove 5" to build it. The drawdown halt and the daily kill switch stay (default).
3. **Item 14:** give-back on and trend-turn off (default), both on, or both shadow first. The cost and
   the "do not build" advice are in 6.14.
4. **P17/P18 against "It shouldn't stop":** the automatic pause (T5.6, not built) never pauses paper by
   itself; it only raises the red alert and proposes. Default: yes. Your word is needed to change it.
5. **L2:** keep (default), "hold L2" or "L2 shadow first" (item 4 then waits too).
6. **Thu 19 Nov:** may I restart once in market hours, while flat, to roll back tonight's changes on
   the triggers of section 7 step 10? Default: no restart in market hours; a bad sign is reported and
   rolled back after the close.
7. **The 10-minute entry cut-off before 15:40** (6.4): default yes.
8. Later, not tonight: L-D1 to L-D8 (6.10); prod ceilings for the streak halt; the `capital` row.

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
| 3 | Version 4 (all of it; 6.14, 6.15, 7 and 8 new or rewritten) | — | — | — | — |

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

## Not claimed

No edge and no profit. Every count is under the 30-observation floor. Item 4 is your risk rule; the
replay neither supports nor rules it out. Items 7, 8 and 14 are hypotheses to measure.
