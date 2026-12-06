# The daily review process: research report (DR-4), version 2

Written 20 Nov 2026, 14:38 ET. Revised Fri 20 Nov 2026, 15:01 ET (clock read with `date`) after the independent refuter
(`refute.md`: STANDS WITH CORRECTIONS). The first version is kept as `daily-review-process-2026-11-20.v1.md`.
Section 9 lists every correction. Report only. No code, setting, row or process was changed.
Inputs: R1 (inventory), R2 (change ledger), R3 (published practice), the refuter's report, the repo, and a
read-only look at the ledger. No `.env`, no network, no subagent, no skill. The ledger was opened `mode=ro`
with `query_only`.

His words, 20 Nov 2026, 14:06:47 ET: "every day whenever before we start everything, we have to understand what went
wrong, what went good, and what enhancement we did for the day. ... if we did changes, in the previous week, why did
you do those changes, and what changes do I need to make so that the strategy and rules are good? Because if we just
take one day, the previous day's just data and did wrong, we might do the same mistake as couple of days back, right?
... if possible whenever say one of market closes, it has to take in these rules and just do it."
14:10:56 ET: "don't start implementing this. Add to the evening build."

## How to read this report

Labels: **M** measured. **I** inferred from measured facts. **O** opinion (mine).
Source tags: **[R1]** [R2] [R3] the three research inputs. **[RF]** the refuter's report. **[V]** I checked it
against the repo, the ledger, the exchange calendar or a man page in this session. **[SIM]** I simulated or
computed it in this session (`dr-synth/peek.py` in the scratchpad, and plain arithmetic).
Under 30 independent observations a figure is "insufficient". Under 10 it is "noisy" (CLAUDE.md section 5).
Nothing here claims an edge.
The D-numbers (D1 to D8) in this report are its own. Item 30's brief has its own D1 to D8. This report calls
those "item 30 D1" and so on.

---

## 0. The answer

1. **Build one process with three runs.** A *close pass* (about 16:45 ET) reads facts and finds faults. A *final
   pass* (about 06:20 ET on the next trading day, once the 06:00 restart has settled) writes every verdict and a
   one-page brief. A *Friday pass* (about 16:50 ET) is the weekly look-back. The times come from the exchange
   calendar, not from fixed clock literals. (O)
2. **Build the change ledger first (DR-5).** Every path that changes a setting writes a row before the change:
   reason, expected effect, pass rule, check date, rollback. Code and capital changes get rows too, found from
   `git log` and `capital_event`. Today nothing can check an earlier change. The 19 Nov review listed none while 11
   rows had changed in 26 hours. (M, [R1], [RF])
3. **Look back 1, 5 and 20 usable sessions and over all history.** The short windows warn. Only the long window
   judges, and only above the floors (10 noisy, 30 finding). Count usable sessions: of the last 20, between 4 and 10
   had a working chain feed, depending on the line (90% floor or 50%). (I, [R2], [RF])
4. **Faults daily. Parameter steps: the cadence is his choice (D1), and I now say plainly what it costs.**
   Option (a) keeps his 18 Nov rule: one step a day, no count floor, with the safety rules that need no count.
   Option (b) is one step a week and adds a count floor (n of at least 10) on reversing a step and on reopening a
   failed one. A daily look at a change with no effect gives a 19.4% false "significant" result over ten days
   (two-sided, [SIM]); (b) is safer statistically and costs the floor he asked to remove.
5. **Rules stop the repeats we measured:** the stale-row check, direction proved from the code, a time-only
   cooling-off, a dead zone, one key per strategy, no retry of a failed change without new evidence, part-way
   moves, "the dial must bind", and a pre-set pass rule with a check date (never a count). (section 4)
6. **Code writes every verdict. A model never grades.** The review never writes a settings row. The only automatic
   writer is one separate applier (item 30's, after his yes to Q2), through the rule gate. Hand edits are ledgered.
   Paper changes keep his yes, one setting at a time. (section 5)
7. **It runs from one LaunchAgent that he installs, shared with item 30's step.** D1 and Q2 (item 30) must be
   decided together. Until then the agent runs the script by hand each evening. (O)
8. **What it fixes:** the five "yesterday only" traps, stale rows that outrank a new default, the empty change
   record, the wrong-way row, raw sums read as results, and a failed change that nothing blocks. (section 1)
9. **What it cannot fix:** small samples (25 `long_term` lots; 0 own graded shadow trades in 14 sessions), the
   absence of an edge, and verdicts bound to one regime. Most weeks it will say "insufficient". (section 7)
10. **My lean on D1 (O, changed after the refuter): option (a), with a tether.** He asked for it three times, shadow
    steps move no money, and the n floor in (b) bites where the data are thinnest. The cost is that it follows noise.
    The ledger labels every such step "exploration, not a finding". The choice is his. (section 4.1)

---

## 1. What goes wrong today

### 1.1 What exists, in six lines

| Question | Answer today | Label |
|---|---|---|
| Which mechanisms move a number by themselves? | Two: `calibrate` (global, every cycle) and `shadow_auto_promotion` (nightly). The second has never written a row: 0 rows, 0 candidates | M [R1] |
| Which record WHY a setting changed? | `shadow_auto_promotion` only, with 0 rows. Hand edits sit in six places, in prose and in different shapes | M [R1] |
| Which check what happened after a change? | The EOD review, and only for a change someone recorded. On 19 Nov its `changes` block was `[]` | M [R1], [V] |
| Which blocks a repeat of a failed change? | None for a hand-set row. `_already_applied` blocks only the exact same auto write | M [R1] |
| Which runs by itself after the close? | The in-bot gates at 16:00 sharp, on unfinished data. The EOD review and the rule loop do not run by themselves | M [R1] |
| Do lessons reach the review? | No. `LESSONS.md` has 7 entries, 5 tagged `fix-proposed`. No entry carries a key or a change id. Two carry a strategy tag (`long_term`, `shadow`) | M [R1], [RF] |

`config_sync --set` keeps only the latest value, note and time of each key. It prints old and new on the console and
then forgets them. The version-bump reason is one fixed text with no key. (M, [R1], [V] `config_sync.py:948`, `:1128`)

### 1.2 The five "yesterday only" traps

Each row: what the one-day view said, what a longer view showed, and which rule would have stopped it.

| # | Day | One-day view said | Longer view showed | Rule that stops it |
|---|---|---|---|---|
| 1 | Wed 18 Nov | "Overnight holding is the problem" (-$540.26, 2 lots, 0 wins) | The two lots could not stop on 17 Nov (chain 2%, 69 blind cycles). A fix for that blind stop was live before the day. CLAUDE.md re-prices the six overnight lots at their 15:40 bids: -$15.80 against -$280.80, a $265 gain. About $191 of that $265 is the blind stop, so about $75 is left, on n=6. The 5-session figure (12 to 18 Nov, +$344.34) is no better evidence: it holds 12 Nov's +$884.60. Without 12 Nov it is -$540.26 on 2 lots. Both are under n=10 (I, [RF]) | Name the cause; pre-set test; look-back table |
| 2 | Thu 19 Nov | "KEEP, KEEP, KEEP" for three shadow strategies, because n=0 | 20 sessions: the drive placed no order since 29 Oct, `macd_rsi` none since 28 Oct. The sign of the paper result flips with the window: -$98 (1 day), -$638 (5), +$970 (all) | n=0 is not a verdict; look-back table |
| 3 | Mon 2 Nov | "Lower the act bar 0.40 to 0.33; the drive sits near 0.19" | The drive's learned confidence is 0.186 on 450 of 450 refused fires (451 rows, one distinct value, [RF]). No bar between 0.19 and 0.40 can unlock it. The refusals were not recorded until 10 Nov | "The dial must bind"; instrument first |
| 4 | Wed 4 Nov | "Hot band 45 to 21 days: chain 80% next day, fixed" | 5 sessions: 35, 56, 80, 51, 58%. Then 8% on 10 Nov. The cause (fetch loop out of budget) was named on 4 Nov and fixed on 18 Nov | Judge on the long window; name the cause |
| 5 | Thu 12 Nov | "+$884.60: the 15% target works" | The bid jumped at 15:41. The held quote was 1,927 s old at 15:40. Only 17% of held cycles had a fresh quote. The profit was the late-day move, not the target rule | Regime and data tag; instrument check |

All M [R2] (R2 section 4), except where marked. I checked the paper totals against the ledger: 25 lots, 17 wins,
+$1,389.67, and the per-day sums (4 Nov -25.27 ... 20 Nov +419.47) reproduce from `trade_postmortem`. (V, [RF])

What the five have in common: one-day window; no test fixed before the change; a feed or a gate other than the dial
decided the outcome. (I)

### 1.3 Stale rows: a new default did not take effect

R2 lists six incidents in 24 days. They cover 11 keys. Five were unintended or arguable. #6 was intended. #5
(`max_trades_per_day` 15 against FRIDAY-MODE's 1) is inferred, and it ended the way he asked on 27 Oct (CAP-REVERT).
(M for the rows, I for #5, [R2] section 3 R1, [RF])

| Key | Row held | Wanted | Wrong value in force | Found by |
|---|---|---|---|---|
| FRIDAY-MODE keys (`max_cost_per_contract`, `daily_trading_budget`, `max_dte`, `option_book_max_dte`) | 250 / 900 / 45 / 60 | 1500 / 1500 / 90 / 105 | 28 Oct 08:13 (first logged) to 3 Nov 11:53 (M). Likely from 19 Oct (I: the 20 and 21 Oct boots are not in the log) | Boot ERROR, 13 times |
| `max_cost_per_contract` | 1000 | 1500 | 3 Nov to 4 Nov 10:33 | Boot WARNING |
| `learning_act_threshold` | 0.40 | 0.33 | 2 Nov 14:28 to 14:30 | Boot WARNING |
| `long_term_max_fires_per_day` | 2 | 10 | 6 Nov until 17:03 | Boot WARNING |
| `max_trades_per_day` and two fire caps | 15 | 1 | 22 Oct to 20 Nov (the 1 was probably never live) | Boot lines read 15 `[settings row]` |

The boot already printed a WARNING or ERROR for each of these (`config_sync.drift`/`describe`, [V]). Nobody owned the
line. FRIDAY-MODE reached the live bot at least 6 to 7 days late (M: the first logged ERROR is 28 Oct, the last 3 Nov)
and probably 15 to 16 days late (I: counted from 19 Oct). The first week of `long_term` ran with this open. (R2, [RF])

### 1.4 The learning layer made zero changes in four weeks

All 29 rows in R2's ledger were made by hand or by the builder. (Two of the 29 are not changes the bot loaded: a
script, C23, and a request, C24. So 27 real changes.) The tuner holds 12 proposals, all "insufficient" (0 to 24
trades). Auto-promotion wrote 0 rows. The rule loop never ran (no database, no LaunchAgent). (M, [R1], [R2] R9, [RF])
Two causes, both inferred (I):
1. Every learner reads its own strategy's real fills, and no shadow strategy has any. (R2 R9 labels this I.)
2. No measured-target method exists for any key. `opening_drive_move_threshold` has 24 independent trades, above the
   20 floor, and is still `insufficient`: "the measured-target method found nothing to measure in this sample". (M, [V]
   `strategy_parameter_proposal`; CLAUDE.md TRADE-LEARNING-LOOP)

### 1.5 The wrong-way row, and the review that kept it

On 18 Nov at 14:19 ET, `signal_desk_macd_cross_floor` went 0.20 to 0.0 as a "lenient" change. The code ADDS the
floor to a cross's strength, so 0.0 is the strictest value. The 18 Nov review listed it as "H4 Keep". A code reading
(item 18, a direction check) found it about 8 hours later. The fix went live 19 Nov 06:18. The wrong value stood
15 h 55 min and bumped the desk's parameter version twice in 16 hours. (M, [R2] R4, [V] `LOOSER_SIGN` comment,
`eod_review.py:1102`) The review judged the row by "was there data", not by "which way did it move". (I)

### 1.6 Raw sums were read as results, and two counters disagree

| Day | What-if raw sum | Independent windows / wins / net |
|---|---|---|
| 12 Nov drive | +$2,956 (31 rows) | 4 / 1 / -$57 |
| 18 Nov drive | -$2,237 (100 rows) | 5 / 0 / -$112 |
| 19 Nov drive | +$5,801 (260 rows) | 6 / 4 / -$9 |
| 18 Nov `long_term` what-if | -$16,232 | 6 / 1 / -$465 |
| 20 Nov `long_term` what-if | +$10,462 | 4 / 3 / +$305 |

Source: [R2] R5. The refuter re-implemented `independent_rows` and matched these to the dollar. (M, [RF]) The raw
sum counts the same move many times. One more trap: R2's count (-$9 for the 19 Nov drive) and the review script's
count (-$178, degraded minutes left out) differ for the same day. The script's rule is the repo's rule. The day
record must use one counter and name it. All what-if grades are also provisional: on 19 Nov, 78.7% of `long_term`
what-if exit bids were carried copies, and 14.2% of those grades flip win or loss on the next fresh bid (plan item
N22, `LESSONS.md` 19 Nov). (M, [R2], [V])

### 1.7 Nothing blocks a repeat, and the same shapes come back

| Repeated shape | Times | Source |
|---|---|---|
| A dial loosened where another stage bound (2 Nov bar, 4 Nov hot band, 18 Nov RSI 45/55) | 3 | M [R2] R3 |
| A fix judged on the next day; the cause came back (chain; the R9 quote-age gate) | 2 | M [R2] R8 |
| Changes in bundles: one restart carried 4 changes (18 Nov), one carried 7 (19 Nov) | 2 | M [R2] R7 |
| A change with no instrument on its day (2 Nov bar; the desk had no what-if rows until 19 Nov) | 3 | M [R2] R12 |
| A builder's reading of his words became the authority: R2 counts 8 of 29; the refuter adds C21b and C03, so at least 10 of 27 real changes | 10 or more | M [R2], I [RF] |
| The loosening of 18 Nov changed the desk's volume about 7 times and its hit rate (46% to 47%) by nothing | 1 | M [R2] section 1.2 |

Today a failed change can be repeated. `Change.retire_rule` is a text label that no code reads. `_already_applied`
refuses only the exact same auto write. `dead-families.json` guards rule registration only. (M, [R1] G5, [V])

---

## 2. The proposed daily process

### 2.1 When it runs: three runs, and why

| Option | Time | Is the data final? | Good for | Weak point |
|---|---|---|---|---|
| A. After the close only | about 16:45 ET | No. The last snapshots are written at the next restart. Rows from 15:00 to 16:00 grade after 16:30 | Facts and faults for the evening build. A row set now loads at 06:00 | It judges an unfinished day |
| B. Before the session only | about 06:20 ET next trading day | Yes, by evidence (see F1) | Verdicts, the boot check, the "before we start" brief | A row set now loads 24 hours later. The evening build gets no fresh faults |
| C. Both, plus a weekly look-back | 16:45 and 06:20; Friday 16:50 | Verdicts use final data only | Both of his sentences | Three jobs to supervise |

**Recommendation: C.** (O) Reasons:
1. He asked for both: "before we start everything" (the morning) and "whenever the market closes" (the close).
2. Every verdict uses final data. R1 says the data is final only after the 06:00 restart, and the rule loop was
   designed the same way: a session is final at 06:15 ET on the next trading day, after a restart that follows the
   close. (M, [R1] G6, [V] `docs/ops/README.md`)
3. The evening build needs the day's faults at about 16:45. The agent does this by hand today.
4. When a row takes effect depends on D1. Under option (b) (weekly) a row set on Friday evening is loaded by the next
   06:00 restart, before Monday's open (I, [V] plist: `Hour 6`, every day). Under option (a) (daily) the step is
   taken in the evening by item 30's applier (its plan: 16:40 and 18:00), on the day's data with item 30's own
   "pending rows" rule, and the final pass at 06:20 judges it. The 06:20 pass never sets a row, because a row set
   then would load 24 hours late.
5. If he wants one job only, take B. The close pass is the cheap one. (O)

Four cautions on the final pass.
- **The data may not be final even after the restart.** On 19 Nov the last 7 snapshots of 18 Nov were written at
  07:33, 75 minutes after the restart. Nobody found what triggers that write. (M, [R1], item 30 brief M5) So the
  pass tests the data (step F1) and does not trust the clock.
- **A go-live restart can land in the window.** On 19 Nov the restart was at 06:17:57 to 06:18:24. The plan's own
  go-live window is 06:15 to 08:30. The rule loop forbids 05:45 to 06:15 because the book files are compacted at the
  06:00 restart (`nightly.py:9-12`, [V]). A restart at 06:18 moves that compaction to 06:18 or later. So the pass
  needs a "settled" test (step F1). (I, [RF])
- **Sleep and wake.** launchd runs a missed calendar time when the Mac wakes, and coalesces several missed times into
  one. (V, `man launchd.plist`) A 16:45 job can fire at 06:10. The script must decide by its own clock and state file
  which job is owed. The rule-loop runner already does this. (V)
- **No fixed clock literals.** CLAUDE.md section 1 says early closes come from the exchange calendar. The calendar
  gives a 13:00 close on Fri 27 Nov 2026 and Thu 24 Dec 2026, and no session on Thu 26 Nov. (M, [V]
  `tbot.market_calendar.session_for`, run read-only with the repo's Python) Every time in this report ("16:05",
  "15:59", "16:45") is the normal-day case. The script derives them from the calendar.

### 2.2 The three runs, step by step

**Close pass C: about 45 minutes after the close, every trading day. Reads only. Writes a PROVISIONAL file.**

| # | Step | Reads | Writes |
|---|---|---|---|
| C1 | Check the clock and the state file. Skip if this session is done. Refuse from 10 minutes before the open to 5 minutes after the close (the EOD review's own gate is 09:20 to 16:05 on a normal day) | calendar, `latest.json` | nothing |
| C2 | Read the ledger: rows `written` or `live`, check dates due, open faults | ledger | nothing |
| C3 | Fault pass (table in 2.5) | ledger, log, API (GET) | fault list |
| C3b | Code and capital changes: list the commits merged on the live branch since the last pass (from `git log`), each with the first boot after it, and the `capital_event` rows. A commit or capital row with no ledger row is an "undocumented change" | `git log`, `capital_event` | change list |
| C4 | Facts per strategy: independent n first, raw sum labelled "overcount" | ledger copy | facts |
| C5 | Write the provisional day file. Say what is unfinished (last minutes, ungraded rows) | | data dir |
| C6 | Hand the fault list to the evening plan (the existing carry-over step) | | plan, by the agent |
| C7 | Under D1 option (a) only: the day's step line goes to item 30's applier through the rule gate. The review itself sets nothing | | by the applier |

**Final pass F: about 06:20 ET on the next trading day. Retry every 10 minutes until 08:30. Writes the final record.**

| # | Step | Detail |
|---|---|---|
| F1 | Test "final" and "settled" | All must hold. (1) It is 06:15 ET or later on a later trading day. (2) `tbot.lock` is newer than the session's close. (3) The lock is at least 15 minutes old and no restart happened in the last 15 minutes (a go-live restart in the window defers the run). (4) The recorder's last snapshot of the session is at or after the session's close minus one minute, using the close from `session_for`. The first two are the rule loop's own tests; (3) and (4) are my additions (O, [RF]). On a degraded day the last snapshot can be much earlier (17 Nov: 15:32), so test (4) cannot hold: the run records the last snapshot time and treats the day as facts only. At 08:30 run anyway and name the gap. I did not verify which store "recorder snapshot" means: the parquet book files, which flush late, or the `chain_summary` table, which the refuter used as a proxy |
| F2 | Boot check | Reuse the rule loop's resolver (`nightly._resolved_values`: defaults, `TBOT_*`, cached rows, profile clamp) and `eod_review.load_effective_settings`. Compare this morning's start with the ledger: each row `written` becomes `live` (with the boot time) or `not_live`. Diff the settings day over day: key, row, built-in default, effective value. Any key that changed with no ledger row is an "undocumented change". A new default with an old row on top is a "stale row" (red until cleared by name). Each boot is recorded (boot time and a hash of the effective settings), so a mid-day restart is seen too. The `*_mode` keys are re-read live (`app.py:11694`, TIER-PROMOTION-LIVE), so their `live_at` is not a boot: they are snapshotted at each pass |
| F3 | Re-read the facts on final data. List what differs from the close pass | |
| F4 | Tag the day (2.4) | |
| F5 | Look-back table per strategy: 1, 5, 20 usable sessions, all history (2.3) | |
| F6 | Verdicts for every ledger row whose check date has come (2.6) | |
| F7 | Repeat faults: for each fault key, show the dates in the last 5 usable sessions. 2 of 5 is a "repeat fault" (A-B-A counts) and goes to the top of the brief | |
| F8 | Write the final day file, the ledger events, and `latest.md` (the one-page brief, 2.7) | |
| F9 | Write `latest.json` and a read-only staleness field (see 5.2). The agent checks the age of `latest.json` at session start | |

The final pass reads a backup copy of the ledger made with the sqlite backup API, as the rule loop does and as plan row
4 does. A 2,207-line review reading a 282 MB WAL database during the bot's boot is the case that rule was made for.
(O, [RF])

**Friday pass W: Friday or the last trading day of the week, about 16:50 ET. Uses final records through the previous trading day.**

| # | Step | Detail |
|---|---|---|
| W1 | Read the final day records through the previous trading day, and the day's own facts labelled provisional | |
| W2 | Weekly look-back: verdicts against expectations, lessons that repeated, changes that flipped, changes past three times their check date | |
| W3 | Paper: list at most one proposal by name for his yes. Apply nothing | CLAUDE.md section 5 |
| W4 | Under D1 option (b) only: the budget (variants examined N, slots left); the candidate step for each shadow strategy; the rule gate; a passing step is written as `proposed` and applied by item 30's applier if he said yes to Q2, otherwise listed | section 4 |
| W5 | Write the weekly section into the day file | |

The proposer and the grader are separate modules. The grader may not import the proposer. One pass never writes a
hypothesis and grades it. (R3 section 8, I)

### 2.3 Look-back windows

Count windows in usable sessions. A session is usable if the review's own 50% rule holds and the chain feed worked.
Of the last 20 calendar sessions (26 Oct to 20 Nov), 10 are above 50% chain-usable, 5 are strictly above 80% (5 Nov is
exactly 80%), and 4 are at the bot's own 90% coverage floor (28 and 29 Oct, 18 and 20 Nov; 19 Nov is 88%). So the
usable count is 4 to 10, depending on the line. 20 Nov is partial. (I, from [R2] section 2.1 and [RF]; the review's
"usable minutes" is a different count from chain %, so these are approximate)

| Window | Job | May do | May not do | Evidence |
|---|---|---|---|---|
| 1 session | Faults and facts | Open a flag; open a check | Decide a parameter | The 18 and 19 Nov traps |
| 5 usable sessions | Early warning | Say whether a change shows up in week one; raise a check; show the memory of "a couple of days back" | Confirm a change | 19 Nov paper: -$98 (1), -$638 (5), +$970 (all): the sign flips |
| 20 usable sessions | Judge | Confirm or not confirm, if n reaches the floors | Judge a window below the floor | The same flip |
| All history since the key's last change | Context and prior | Show the trend; shrink toward "no edge" | Override a long-window verdict | P&T: older data can still help when a break is small, and windows can be combined ([R3] section 2; a result about forecasting, used here as an analogy) |

How much a window can carry (arithmetic [SIM] with [R3] formulas; one test, 80% power). The lot rate is not stable:
1.9 a day is 25 lots in 13 sessions since 4 Nov. Since 19 Nov (after the same-day rule and the loss halts went off) it
is about 5.5 a day (7 lots on 19 Nov, 4 or more on 20 Nov). Lots on one TSLA move are not independent, so the
independent rate is lower than either figure. I did not measure it. (I, [RF])

| True edge per trade (standard deviations) | Trades for one test | Sessions at 1.9 a day | Sessions at 5.5 a day |
|---|---|---|---|
| 0.5 | 25 | 13 | 5 |
| 0.3 | 69 | 36 | 13 |
| 0.2 | 155 | 82 | 28 |
| 0.1 | 619 | 326 | 113 |

A real edge for single-leg options is likely below 0.2. (O) So no window can tune `long_term` by profit within weeks
at the slower rate, and only an edge of 0.3 or more shows up in a month at the faster rate. Even then the lots are not
independent. The windows find faults. (I)

### 2.4 Regime tags (fixed by code, registered before use)

The tag rule is written down before any outcome is read. A model never tags. (R3 section 6)

| Tag | Rule (starter, mine) | Source of the input | Why |
|---|---|---|---|
| Trend or range | `abs(close-open) / (high-low)` at 0.6 or more is trend; at 0.3 or less is range; between is mixed | TSLA bars; the `price_action` door | The mirror signal won on the trend days 9, 19 and 20 Nov, and split on 18 Nov (M, [R2] 2.5). The starter rule reproduces R2's labels (9, 19, 20 Nov trend at 0.73, 0.71, 0.72; 18 Nov mixed at 0.42) [RF] |
| Volatility | Realised volatility of 5-minute returns against a baseline of past usable days, in thirds | bars | Long single-leg options earn on realised against implied volatility ([R3]) |
| Gap | Open against the prior close, in buckets | bars | 19 and 20 Nov were two one-way down days (-3.97%, and -5.45% by 13:47) (M, 19 Nov record) |
| Event | Earnings, deliveries, macro (the R17 calendar) yes or no | `tbot.data.events` | R17 windows change what trades at all |
| Data quality | Chain usable %, cycles in session, host asleep | log, ledger | 10 to 17 Nov: chain 2 to 21%. Every result from those days sits on a blind feed (M, [R2] R8) |

Two cautions from the refuter (M, [RF]). On the 15 sessions that have spot data, the starter ratio gives 8 days at 0.6
or more, 6 between, and 1 at or below 0.3. So the "range" bucket is nearly empty. And only 40 TSLA bar days exist (28
Sep to 20 Nov), so a "last 60 usable days" baseline cannot be computed yet. Older tape exists but must be masked
(LESSONS.md 19 Nov: the final year is sealed). So: pick the bucket edges from the histogram of the day features
(never from outcomes), register them in code, then freeze them. Use a shorter baseline now, and say so in the record.

**Use of tags.** A day with bad data quality is facts only. A verdict is `regime_bound`, never `confirmed`, if all its
evidence sits in one value of a tag that is populated enough to split. The rule that evidence must cover two tag values
is R3's inference, not a repo floor. If the range bucket stays nearly empty, the rule would make `confirmed` almost
unreachable, and that is a reason to choose the edges carefully. (I, [R3], [RF])

### 2.5 The daily fault checks (no statistics)

| # | Check | Past case |
|---|---|---|
| F-a | A setting in force differs from the ledger's intent (stale row, wrong value) | Six stale-row incidents (section 1.3) |
| F-b | A day with chain usable under the line, host asleep, or few cycles | 10 to 17 Nov; 26, 27, 30 Oct |
| F-c | A held lot with no fresh quote at its exit stage (blind exit) | 17 Nov: 69 cycles; 25 of 30 held reads skipped on 19 Nov |
| F-d | Stop overshoot: report the average points past the line and the count more than 5 points past | 7 stops. The trigger bid was -22.0, -22.2, -22.4, -31.8, -36.4, -24.2, -21.0 against -20%. Only 2 of 7 are more than 5 points past (both 18 Nov). Four are 1.0 to 2.4 past and one is 4.2. The mean of 25.7 is carried by the two gap stops. The figures are the trigger bid against the price paid, not the sale fill (M, [V], [RF]) |
| F-e | Entry orders cancelled; cancel rate by tier | 24 of 34 warm-band entries on 19-20 Nov |
| F-f | A recorder wrote nothing while its strategy fired | Drive what-ifs absent 2-9 Nov; silent from 11:37 on 20 Nov |
| F-g | A dial changed that is not the stage that stopped the last 5 fires | Section 1.7, three times |
| F-h | A hand-set row moved against its stated intent | 18 Nov floor row |
| F-i | The day's `changes` list is empty while the settings diff or `git log` is not | 19 Nov |
| F-j | A strategy with no own graded trade for 5 sessions in a row | `macd_rsi`, desk, drive |

Each fault has a key. Two of the last five usable sessions on the same key is a repeat fault. Faults feed code items
and the gap register (plan rows 35 and 36). One register is enough: give the ledger a `kind` of `code` and a `gap_id`,
and the gap register becomes a view of it. (O)

### 2.6 How an earlier change is checked

1. Read the ledger row. Find its `live_at` from the boot check (F2). A row that is `not_live` gets no verdict.
2. Take only rows after `live_at`. Drop degraded minutes and bad-data days.
3. Match tags (2.4). Count independent trades with the repo's `independent_rows`.
4. Measure by the row's own kind of effect:

| Kind of effect | Measure | Example |
|---|---|---|
| volume | Graded rows or trades per usable session | The 18 Nov loosening: about 7 times the readings |
| information | Hit rate, with the Wilson interval | `mean_reversion`: 46% before, 47% after (no change) |
| money | Net per independent trade after costs | `long_term` rule changes |
| safety | Count of the bad event | Blind exits; stops past the line |
| fault_fix | The fault does not recur in N sessions. Exact, no statistics | Stale row cleared; wrong-way row restored |

5. Compare with the pass rule written before the change. If a comparison arm exists (the old value running in
   shadow on the same days), use a paired difference. A before-and-after view is weak because time itself changes
   the metric. (R3 sections 4 and 5)
6. Write one verdict at the check date: `confirmed`, `not_confirmed`, `insufficient`, `regime_bound` or `not_live`.
   Code writes it. **`insufficient` is a live state.** It is a verdict. It releases the cooling-off and the
   one-change lock (section 4), and the change stays marked "unproven".
7. Show the independent n first, the Wilson interval, and the number of variants examined.

**Floors label verdicts. They never set the check date.** Under 10 independent trades the label is "noisy". Under 30 it
is "insufficient". At 30 or more it can be `confirmed`. (V, CLAUDE.md section 5) The check date is a date in usable
sessions (the default is 5), never a trade count.

### 2.7 The one-page brief (`latest.md`)

Order: (1) data quality and regime of yesterday; (2) went wrong: faults, with repeat faults first; (3) went well (2.8);
(4) what changed and what each change has shown so far; (5) what is open and due; (6) what needs his yes. One screen.
His four questions map to it: what went wrong, what went good, what enhancement was made, and why earlier changes
were made. The agent reads it at session start, as it reads `LESSONS.md` today (a CLAUDE.md line; part of DR-9).

### 2.8 "What went well", in code terms

His ask has "what went good". R1 gap G11 says no mechanism produces it. Each line below is a check that code can make:

| # | Positive | Check |
|---|---|---|
| P-a | A ledger change was confirmed | A verdict `confirmed` written today |
| P-b | The feed worked | Chain usable at or above the bot's 90% coverage floor |
| P-c | Exits had fresh quotes | Share of exit-stage cycles with a fresh quote at or above a line registered in code |
| P-d | The same-day sale filled before the flatten | Every `long_term` lot closed before the close minus the flatten window |
| P-e | Stops held to their line | No stop more than 5 points past the line |
| P-f | A fault from earlier did not return | A fault key with zero hits in the last 5 usable sessions |
| P-g | A strategy reached a contract | At least one signal that cleared every stage |
| P-h | Money: the day's net by strategy, after fees, with the independent n beside it | The ledger |

The record lists these as facts. It never says a positive is a cause or a skill. (O)

---

## 3. The change ledger

### 3.1 Fields

"Must" means the automated writers refuse a row without it. The hand path needs only the starred fields. The rest
have defaults.

| Group | Field | Must | Source |
|---|---|---|---|
| Identity | `change_id`, `bundle_id`, `kind` (setting, default, code, capital, ops), `strategy`, `key`, `old`, `new`*; for `code`, the commit id | yes | [R2] section 5; SR 11-7 |
| | `intent` (looser, stricter, fault_fix, other)* and `looser_sign` with its code citation | yes for shadow keys | `LOOSER_SIGN`; the 18 Nov row |
| Who, when | `proposed_at`, `made_at`, `live_at` (from the boot check), `by`, `approver` (auto, shadow, operator), `words` (verbatim with time) or `reading` flag | yes | [R2] R11 |
| Why | `reason`* written before; `gap_id`, `lesson_id`; the funnel stage that stopped the last 5 fires; the no-op check (would the new value have flipped any recorded decision in 20 sessions?) | reason yes | Nosek 2018 ([R3]; an analogy); [R2] R3 |
| Evidence then | `n_independent`, window, tags, data quality, `variants_examined` (N), label M/I/O, counter version | yes | Bailey et al.; Harvey and Liu ([R3]) |
| Expected effect | `kind`*, direction, size, `instrument` (the table and column that measure it, and since when), `pass_rule`, `check_after`* (a date in usable sessions, never a count), `verdict_floor` (used only to label the verdict) | yes | [R3] section 5; [R2] R12 |
| Test | Comparison arm (the old value in shadow); tags needed | no | SR 11-7 parallel outcomes |
| Exit | `rollback` (auto-filled: the reverse command), `reopen_condition` | rollback yes | ML Test Score |
| Outcome | `status`, verdict date, verdict n, measure, grader version, `superseded_by` | written by code | Nygard ADR |

Source note. R3 cites SR 11-7 as the detailed older text. R3 says SR 11-7 was replaced by SR 26-2 (17 Apr 2026), which
excludes generative and agentic AI models. I could not check SR 26-2 or any external source (no network). Neither is a
rule for this bot. They are bank guidance, used here as analogies. (R3 sections 5 and 12)

If the `instrument` does not exist yet, the row cannot be `planned`. The status is `unmeasurable`: build the
record-only instrument first. This would have caught the 2 Nov change. (I, [R2] R12)

### 3.2 Where it lives

| Layer | Place | Why |
|---|---|---|
| Primary | `~/.trading-bot/change_ledger.sqlite3`: tables `change` (immutable) and `change_event` (append-only). Natural key `change_id` | Local disk is primary (CLAUDE.md section 6). The LLM ledgers (`llm.sqlite3`, `llm_*_paid.sqlite3`) and the rule loop's planned `rule_loop.sqlite3` already use their own files. No change to the main schema |
| Readable | `docs/rules-daily/<date>.md` and `<date>.json`: the day record. The JSON holds every ledger row touched that day | He asked for the repo (13:43) |
| Backup | `docs/rules-daily/ledger.jsonl`: a full export each run | Survives the loss of the local file |
| Seed | R2's 29 rows, marked `retro`, with its M/I/O labels and the rows that rest on a reading (at least 10). Fix R2's slip first: it labels C03 "Superseded by C19 (240)"; the 240 cap is C18 | The first load, so day one has history |

Do not let the runner write into the live checkout. The live tree's modified docs already had to be moved into a
docs commit so that `--ff-only` would not refuse (plan row 4). So the runner writes into the data dir. The agent
copies the files into `docs/rules-daily/` in the evening docs commit. (O, decision D3)

### 3.3 Who writes, and in what order

Order: the row is written BEFORE the change. A lesson written after the outcome is a postdiction (Nosek 2018, [R3]).

1. Validate the change (the existing `--set` checks). If it is refused, or it is a `--dry-run`, write no row.
2. Commit `planned` (reason, effect, pass rule, check date, rollback, direction proof).
3. Write the setting.
4. Read it back.
5. Append the event `written`.
6. At the next boot, append `live` (with the boot time) or `not_live`.

The ledger and the settings table are two stores. Steps 2 to 5 are not one transaction. A crash between 2 and 3 leaves
a `planned` row with no write. A crash between 3 and 5 leaves a write with no event. So there is a state
`stuck_planned`. The next pass compares each `planned` row with the effective value: if the new value is in force the
row becomes `written`; if not it becomes `abandoned`. A test names this.

| Path that changes a setting | How it writes the ledger |
|---|---|
| `python -m tbot.storage.config_sync --set` (a hand edit) | A hook in `_set_rows`, after validation: `--reason`, `--intent`, `--expect`, `--check-in`. With none given it writes a row marked `undocumented`, which turns red in the next record. It never blocks him. It warns |
| `apply_tuned_row` (auto-promotion, and item 30's applier) | The caller passes the fields. A missing field is a refusal. A failed ledger write is a refusal. The one caller today is `shadow_auto_promotion`; its code and tests change |
| The review's own proposals | `proposed` rows |
| A default changed in code, or any other merged code | The go-live step of the build adds a `kind: default` or `kind: code` row (with the commit id) before the merge. The close pass (C3b) reads `git log` and flags any commit with no row |
| Capital | The `capital_event` rows are read by C3b; a `kind: capital` row is written from them |
| A hand edit that bypasses all of these (a database console) | Caught by the day-over-day settings diff (F2) as an "undocumented change" |

Most of R2's 29 changes were code, not settings rows (C01, C03, C06, C10 to C19, C21c to C21e). The settings diff
cannot see them. `git log` is R1's record R11, and v1 never read it. (M, [RF])

Design limits from the code (V):
- `config_sync.py` "names no config key except `data_dir`" and must not import `parameter_tuner`, because it is
  reachable from the order path through `tbot.capital`. So the hook stays generic: it calls `plan()` and `confirm()`
  on a small module (`tbot.ops.change_ledger`) that imports nothing from the order path.
- The key-specific checks (direction, stage, no-op) live in `tbot.research.change_gate`. That module must NOT import
  `config_sync`: `tests/test_eod_review_cannot_reach_the_live_desk.py` forbids `eod_review` from reaching
  `tbot.storage.config_sync` or `tbot.capital`, and DR-6a edits `eod_review` and uses the gate. So the wrapper command
  that calls both lives in `scripts/`, not in `change_gate`.
- `tests/test_config_sync_set.py` has 65 tests. Some assert that no statement reaches the table and that nothing is
  dialled before a refusal (`pg.writes == []`, `pg.connect_calls == 0`). The hook must run only after validation and
  never on `--dry-run`.
- A ledger path read from `load_config()` inside `config_sync` tests could write into the real data dir. The ledger
  path must be injected.

A test fails the build if the ledger module reaches the order path (import closure, the same pattern as the repo's
other "cannot reach the live desk" tests).

### 3.4 States

`proposed` then `planned` then `written` then `live` or `not_live`. (`stuck_planned` and `abandoned` are the
crash states.) After the check date: `confirmed`, `not_confirmed`, `insufficient`, `regime_bound`. `insufficient` is a
live state. Then `kept`, `reversed` or `superseded`. A reversal is a new row that points back. Nothing is deleted.

### 3.5 Two worked examples (what the ledger would have caught)

**Example 1: the wrong-way row, 18 Nov 14:19.** The command goes through the wrapper in `scripts/` with `--intent
looser` for `signal_desk_macd_cross_floor` 0.20 to 0.0. The wrapper reads `LOOSER_SIGN` (+1: a higher value loosens).
The move is -0.20, so the move is stricter. The wrapper refuses before the write. This works only through the wrapper
and only if the builder states an intent; a plain `config_sync --set` still writes, and the hook only marks the row
"undocumented". On 18 Nov the builder believed the change was lenient, so he would have said "looser", and the wrapper
would have caught it at 14:19, not at 22:35. The desk would not have had the second version bump (v3) or 16 hours of
the strictest value. (I, [RF])

**Example 2: the act bar, 2 Nov.** The ledger asks for the stage that stopped the last 5 drive fires and for the
no-op check. The refusal rows record the drive's confidence: 0.186. Both 0.40 and 0.33 are above 0.186. The change
would have flipped 0 of the recorded refusals. The row would have been `no_op`: do not change the dial; name the stage.
Where the refusal row does not record the number the dial tests, the no-op check says "unmeasurable" and does not
guess. (I, [R2] R3)

---

## 4. The rules that stop repeated mistakes

### 4.1 D1: the cadence and the floor. Two options, side by side

This is the choice that the first version of this report hid. He asked, on 18 Nov at 20:56: "i have asked you to
remove 30 trade limit right it have to do it daily with what it got". CLAUDE.md SHADOW-DAILY-TUNING says: "No count
blocks a line." Version 1 of this report proposed a weekly step and rules that wait for a verdict and for n of at
least 10. That is a count floor. With 0 to 3 own trades per 20 sessions for the shadow strategies, a floor like that
can block a strategy for months. Version 2 makes the check date a date, makes `insufficient` a live state (which
releases the locks), and puts the choice to him.

**What stays in BOTH options (none needs a trade count):**
- the stale-row check (F2) and the ledger;
- direction proof from the code, the dead zone (2% of range) and the one-grid-step move;
- an allow-list and a deny-list, with a fresh read of the `*_mode` key at write time;
- a tether (item 30 D5: at most 5 grid steps or 50% of the anchor, whichever is smaller);
- a time-only cooling-off: a step that reverses an earlier step on the same key waits 5 usable sessions;
- the pre-set pass rule with a check date (in sessions);
- the "dial must bind" and no-op check. This one uses recorded refusals, not trades. It can stop a step on a day with
  few recorded refusals, so he may want to waive it for the loosening he asked for;
- verdict labels with their floors. A label never blocks a step.

| | (a) His rule: one step a day, no count floor | (b) One step a week, with a floor on reversing and reopening |
|---|---|---|
| Cadence | At most 1 key per strategy per usable session. No weekly budget | At most 1 step per strategy and 3 in all per week. A step or a reversal spends a slot |
| One change at a time | Weakened to "one key per strategy per day". Several steps can be in flight, so a verdict on one step includes the later ones. The ledger marks this "attribution: overlapping steps". A paired arm fixes it only where one exists | One change per strategy at a time. At its check date the change gets a verdict, `insufficient` included, and the lock releases |
| Count floors | None on any step | n of at least 10 independent trades to reverse a step on evidence, and n of at least 10 new trades to reopen a failed change (unless a non-count condition is met). `not_confirmed` needs n of at least 10 before it counts as "failed" |
| A failed change | A wrong-way fault, a failed safety-kind check, or a reversal within the cooling-off | The same, plus `not_confirmed` on n of at least 10 |
| No retry | The same value is not stepped again within 10 sessions, unless a non-count new-evidence condition holds (a new regime value, a fixed stage, a data fix) | The same, plus the count condition in 4.3 |
| Time-based retire (D6) | A change still `insufficient` at 3 times its check date is reverted by the applier (same allow-list and a fresh mode read) | The same |
| Where the step is taken | The close pass hands the step line to item 30's applier (its plan: 16:40 and 18:00). The step uses the day's data with item 30's pending-rows rule | The Friday pass. The row loads at the next 06:00 restart |
| What it risks | It follows noise. A step from 0 to 5 trades is a step on noise (SHADOW-DAILY-TUNING says so). A daily look at a change with no effect gives a false "significant" result 19.4% of the time over 10 days and 25.0% over 20 (two-sided, [SIM]; R3 table D gives 17.3% one-sided at 10). Daily version bumps restart every learning window (3 bumps in 2 days already; the "off" rule becomes unreachable; the promotion window stays under 2 days) (item 30 M3, F5). It can revisit values (45.7, 45.0, 45.7). The tether and the time-only cooling-off limit the last two. The cost is bounded: shadow only, no order | It adds the floor he asked to remove, where the data are thinnest. A bad step can be undone on evidence only after about 10 trades, which may take months. It can still be undone by fault checks, safety checks and the time-based retire. Slower learning (3 steps a week at most). Weekly looks cost less than daily ones: 12.5% false alarms over 20 days against 25.0% (4 looks against 20, [SIM]) |
| What he gets | What he asked for on 9, 16 and 18 Nov | The statistically safer path |

**My lean (O, changed after the refuter): option (a), with the tether and the time-only cooling-off.** Reasons: he asked
for it three times; shadow steps move no money; the harm of (a) is lost learning windows and false lessons, which the
tether and the "exploration, not a finding" label bound; and the count floor in (b) bites where the data are thinnest.
This reverses the weekly advice in version 1. The review never calls a daily step a finding. The choice is his.

**D1 and Q2 must be decided together.** Item 30 (plan Q2, brief section 7.6) is a DAILY step. Its default mode is `act`
(item 30 D2) and it has its own LaunchAgent (`ai.wybe.tbot.eod-tune`, 16:40 and 18:00). Option (a) matches item 30. Option
(b) would turn item 30 into a weekly step and override its cadence. Item 30 D3 already recommends that "off" is a
report line only. The decisions overlap, so he should answer them as one.

### 4.2 The rules

Numbers marked (O) are mine. They are starters to register in code before first use. Each rule is a code check in the
gate, not advice. The "Both / a / b" column says where the rule applies.

| # | Rule | What it stops | Number (O) | Reuse | Applies |
|---|---|---|---|---|---|
| 1 | **Stale-row check, once a day over all boots.** Day-over-day diff of key, row, built-in default, effective value; each boot recorded (time and settings hash). A ledger row is `live` only when its value is the effective one. A new default with an old row on top is red until cleared by name. The `*_mode` keys are re-read live, so they are snapshotted, not boot-checked | Six stale-row incidents ([R2] R1). A mid-day restart is seen at the next pass, up to 24 hours later | One pass a day | The rule loop's resolver; `load_effective_settings`; `config_sync.drift` | Both |
| 2 | **Direction proof.** Every key the gate may touch has a looser sign and a code citation. The wrapper refuses a move against the stated intent. A key with no sign cannot be stepped | The 18 Nov floor row | A test pins every key | `LOOSER_SIGN`, `tests/test_eod_review_directions.py` | Both |
| 3 | **Cooling-off per key, time only.** A step that reverses an earlier step on the same key waits 5 usable sessions. After a reversal, 10. A fault fix is exempt and is ledgered. No count is part of this rule | Flip-flop | 5 and 10 sessions | New | Both |
| 4 | **Dead zone.** A step under 2% of the key's range is logged, not applied | Noise steps | 2% | `DEAD_ZONE_FRACTION` | Both |
| 5 | **One change at a time per strategy.** (b): while a row of strategy S waits for its check date, no new step for S. At the check date it gets a verdict (`insufficient` counts) and the lock releases. A bundle counts as one change and needs his word. Compare only across a single bundle edge. (a): one key per strategy per day, and the ledger marks overlapping steps | Four and seven changes in one restart ([R2] R7) | 1 per strategy | New | (b) full; (a) weak |
| 6 | **Same-sign check on non-overlapping blocks.** Use 5-session blocks (sessions 1 to 5, 6 to 10, ...). A block with fewer than 3 trades has no sign and cannot veto. For a chosen direction, 3 or more of 4 independent blocks agree 31% of the time with no edge (5/16, [SIM]). The nested 5- and 20-session windows are not independent: they agree in sign 67% of the time with no edge (0.5 plus arcsin(0.5) over pi), so a veto on them removes only a third of the noise ([RF]). A veto is never proof | One-day verdicts that the next days contradicted ([R2] R6) | Veto only | `judge_change` | Both |
| 7 | **Weekly budget and multiple testing.** (b) only: at most 1 step per strategy and 3 in all per week; 1 paper proposal. A step or a reversal spends a slot. Every variant looked at counts toward N and goes in the ledger. The pass rule uses a Bonferroni z over the week's N (one-sided 1.64 / 2.13 / 2.33 for 1 / 3 / 5 tests). (a): no budget; N is still recorded and shown | The best of N looking good by luck | Slots 1 and 3 | `trial_count.json` precedent ([R1] 94 high-water) | (b); N in both |
| 8 | **No retry of a failed change without new evidence.** See 4.3 | Repeats; a value that a human reverted | See 4.3 | `dead-families.json` fields | Both, with different conditions |
| 9 | **The dial must bind.** Name the funnel stage that stopped the last 5 fires. If it is not this dial's stage, no dial change. Route it to a code item or to his yes. Run the no-op check on recorded refusals | Three dials loosened where they could not bind ([R2] R3) | Last 5 fires; last 20 sessions for the no-op check | `rejection`, `macd_rsi_bar.outcome`, `shadow_prediction.refusing_rule` | Both |
| 10 | **Pre-set pass rule and check date.** The rule and its check date (a date in sessions) are in the row before the change. A change with an unmeasurable effect is not planned | A test that cannot fail | Row field | Nosek 2018 (analogy) | Both |
| 11 | **One counter, independent n first.** The raw sum is shown only as a labelled overcount | Section 1.6 | | `independent_rows` | Both |
| 12 | **Part-way moves and a tether.** Keep the repo's one-step (2% of range) and one-third-toward-target rules. Cap the total drift at 5 grid steps or 50% of the anchor (item 30 D5). Show the effect shrunk toward "no edge": weight n/(n+m), m of 20 as a starter (O) | A run of daily steps moving a setting all the way | n/(n+m) | Tuner; item 30 D5; [R3] table E | Both |

### 4.3 What counts as new evidence (rule 8)

A change has "failed" if its verdict is `not_confirmed` (option (b): on n of at least 10), or it was reversed within its
cooling-off period, or it was a wrong-way fault, or a safety-kind check failed. It may be tried again only when the
ledger row's `reopen_condition` is met.

| Counts as new evidence | Does not count |
|---|---|
| A new regime tag value that the failed test did not contain, with its own n | One more day. The same rows read again |
| The stage that bound has been fixed in code (the ledger names the fix and its live time) | A different window length over the same rows |
| A new data tier, or a data fault that made the first test invalid (for example the chain at 10% on 10 to 17 Nov) | A new name for a variant of a dead family |
| Option (b) only: at least as many new independent trades as the failed test had, and not fewer than 10, after the failed verdict | A model's opinion |

The operator can override. For a hand edit the override is a note, not a refusal (the repo's `--set` note pattern),
and the ledger stores `override: operator` with his words. For the automatic path the same case is a refusal. (O)
Note the audit table's unique index on (strategy, key, value): it also forbids revisiting a value after a human
reverted it. The gate must use the ledger, not that index. (I, [R1] R4)

### 4.4 The multiple-testing problem, with numbers

| Days watched, one change with no effect | Chance of one false "significant" look |
|---|---|
| 1 | 4.9% |
| 5 | 14.3% |
| 10 | 19.4% |
| 20 | 25.0% |
| 4 weekly looks over 20 days | 12.5% |

[SIM], 20,000 runs, 4 trades a day, two-sided |z| above 1.96. [R3] table D gives 5.3, 13.8, 19.2, 25.1. The refuter ran
other seeds and rates: 19.1%, 19.7% and 19.2% at ten looks. Rule 7 uses one-sided thresholds. For one-sided at ten
looks [R3] gives 17.3%. Weekly looks cost less than daily looks. They still cost something, which is why the ledger
records N.

Trades needed to detect a true effect of d standard deviations (80% power, one-sided, Bonferroni over K tests):

| K | z | d = 0.5 | d = 0.3 | d = 0.2 |
|---|---|---|---|---|
| 1 | 1.64 | 25 | 69 | 155 |
| 3 | 2.13 | 35 | 98 | 220 |
| 5 | 2.33 | 40 | 112 | 251 |

[SIM] agrees with [R3] table C to within one trade. For an edge of 0.3 or less (K = 1), no `long_term` test finishes in
under 13 sessions at the faster lot rate or 36 at the slower one (table in 2.3). For an edge of 0.5 it can finish in
13 sessions or 5.

---

## 5. What runs by itself, and what keeps his yes

### 5.1 The split

| Class | Examples | Why |
|---|---|---|
| The review runs unattended and sets nothing | Read data; run fault checks; compute metrics; tag the day; write the record; write `proposed` ledger rows; compute verdicts for due rows; raise alerts | SHADOW-DAILY-TUNING: "This review sets nothing"; it writes only its own files |
| One applier writes a settings row, shadow only | One grid step on an allow-listed shadow key, after the rule gate passes, with a fresh read of the `*_mode` key at write time. This is item 30's applier (the review proposes; the applier applies). Not built until he says yes to Q2 | One writer. CLAUDE.md calls `shadow_auto_promotion` "the ONE mechanism" that writes without a human; item 30 would make two, and the entry must say so |
| `<strategy>_enabled` false for a shadow strategy that lost 3 traded sessions in a row | A report line only until he says otherwise. Item 30 D3 recommends the same. Under the same applier and allow-list if he agrees. The strategy's mode may have changed during the day, since `*_mode` keys are re-read live (`app.py:11694`), so the mode is read fresh at write time | The "off" rule needs the allow-list, the mode check and the same applier. It is not a separate unattended write |
| Time-based retire (D6) | The same applier and checks as a step | Same |
| His yes | Any paper setting, one at a time, listed by name; any loosening of a risk limit, cost gate or kill threshold; any change to the evaluation code, a pass rule or a budget number; any code merge; reopening a failed change against the rule; installing the LaunchAgent | CLAUDE.md section 5. Approvals scaled to the change (SR 11-7 and FINRA 15-09, via [R3]; analogies for a paper bot) |
| Never | A number from a model used as a value or a verdict; any change to a prod-pinned key | CLAUDE.md sections 3 and 4 |

There is no automatic tightening on paper. On 18 Nov he turned off the loss halts on paper on purpose
(PAPER-LOSS-HALTS-OFF). An automatic pause would reverse that. (V, CLAUDE.md section 4) Version 1 listed "lower a
shadow limit" with no key. That is dropped.

### 5.2 How it runs

| Option | For | Against | Verdict |
|---|---|---|---|
| In-bot nightly gate (the `maybe_run_nightly` idiom) | No install step | Fires at 16:00 on unfinished data. Shares the bot's CPU. The review is a 2,207-line module. The item 30 brief says do not run it in the bot | No |
| LaunchAgent he installs | Own process; `nice 19`; own clock; the pattern exists (`docs/ops/` template, two commands) | An agent cannot install it (the permission classifier); he must run two commands | **Yes** |
| The agent, by hand each evening | Works tonight | Depends on the agent; the morning run does not happen | Until the LaunchAgent is installed |

Today's plan would have him install three agents and six commands: the rule loop (16:25), item 30 (`eod-tune`, 16:40 and
18:00), and a daily-review agent (16:45, 06:20, Friday 16:50). Three agents start after the close within 20 minutes. I
propose **one runner for the daily review and item 30's step**, in one plist with several calendar times (launchd
accepts an array of intervals, V). The script decides which job is owed from its clock and state file. The rule loop
stays its own agent (his Q6). That is two agents and four commands. It reuses the rule-loop runner's guards: a start
window, the lock test, a swap check, a 45-minute budget and a switch row. A missing switch means off.

**Silence is a failure, and a boot WARNING is not a supervisor.** Section 1.3 shows the boot printed a WARNING or ERROR
13 times and nobody owned the line. So:
1. The runner writes `latest.json`. A read-only staleness field on an existing GET endpoint shows its age (which
   endpoint is for the builder to choose; the dashboard stays read-only, CLAUDE.md section 7).
2. The agent checks the age of `latest.json` at session start (DR-9).
3. The boot line says "daily review: not installed" while the state file is absent, so it does not claim a running
   job. R1 gap G15 records that the `rule_loop ON` boot line prints every boot while no LaunchAgent exists.
4. The final pass states in the brief whether the close pass ran.

---

## 6. The build, as items for the evening plan

Sizes: **S** one file, 1 to 3 tests. **M** 2 to 4 files, 5 to 10 tests. **L** extends a large module, 15 or more tests.
(O) Nothing here is built before his go (plan section 5).

| ID | Item | Maps to | Files (new unless noted) | Tests, named after the mistake | Size |
|---|---|---|---|---|---|
| DR-5a | Daily settings snapshot and day-over-day diff, each boot recorded; stale-row and undocumented-change checks. Reuse `nightly._resolved_values` and `load_effective_settings`; do not write a third resolver. The boot record is either one record-only call in `app.build` (app.py goes to one group only) or a read of boot lines by date. **Do this first: it needs no change to any settings write path** | DR-5 | `src/tbot/research/settings_snapshot.py`; `src/tbot/app.py` (one call, optional) | `test_a_stale_settings_row_outranked_a_new_default_and_nobody_saw_it`; `test_a_hand_set_row_left_no_trace`; `test_a_default_changed_in_code_with_an_old_row_on_top_was_called_live`; `test_a_mid_day_restart_was_seen_a_day_late`; `test_a_mode_key_reread_live_was_called_a_boot_change` | S to M |
| DR-5b | The ledger store and its command (`add`, `plan`, `confirm`, `verdict`, `list`); the states; the export; the readers for `git log` and `capital_event`; writers for `code`, `capital` and `ops` rows | DR-5 | `src/tbot/ops/change_ledger.py` | `test_a_change_was_written_after_the_row`; `test_a_reversal_deleted_the_record`; `test_the_ledger_module_reached_the_order_path` (import closure); `test_a_code_change_merged_with_no_ledger_row_was_not_flagged`; `test_a_crash_between_plan_and_write_left_a_stuck_row` | M |
| DR-5c | Hooks in `config_sync._set_rows` and `apply_tuned_row`; the change id in the version-bump reason. Callers and tests of `apply_tuned_row` change too: `shadow_auto_promotion.py`, `test_config_sync_apply_tuned_row.py`, `test_shadow_auto_promotion.py`. The hook runs after validation and never on `--dry-run`; the ledger path is injected | DR-5 | `src/tbot/storage/config_sync.py`, `src/tbot/shadow_learning/learning/shadow_auto_promotion.py` (edits); the 65 tests of `test_config_sync_set.py` must still pass | `test_the_ledger_hook_made_config_sync_name_a_config_key`; `test_a_failed_ledger_write_blocked_the_operators_hand_edit` (must not); `test_a_missing_reason_was_accepted_on_the_auto_path`; `test_the_version_bump_reason_named_no_change`; `test_a_dry_run_left_a_planned_row`; `test_a_refused_set_left_a_planned_row`; `test_the_ledger_path_followed_the_real_data_dir_in_a_test`; `test_the_gate_module_imported_config_sync` | M to L |
| DR-5d | Seed the ledger from R2's 29 rows, `retro`, with labels and the rows that rest on a reading; fix R2's C03/C18 slip first | DR-5 | a one-off loader | `test_the_seed_lost_a_row_or_a_label` | S |
| DR-6a | Windows (1, 5, 20 usable, all), regime tags, fault checks, the "went well" checks, facts; repeat faults as k of the last n sessions. Extend the EOD review, do not rewrite it | DR-6 | `src/tbot/research/eod_review.py` (edit): `DaySample`, `strategy_samples`; new `regime.py` | `test_a_one_day_n_zero_line_said_keep_for_the_fourth_day`; `test_a_blind_feed_day_was_judged`; `test_raw_row_sum_was_read_as_a_result`; `test_two_counters_gave_two_answers_for_one_day`; `test_a_fault_on_monday_and_wednesday_was_not_a_repeat`; `test_a_half_day_never_reached_final`; `test_a_go_live_restart_at_0618_collided_with_the_final_pass` | L |
| DR-6b | The verdict engine and the rule gate (rules 2 to 12 as set by D1), with the proposer and grader as separate modules. The gate does not import `config_sync` | DR-6 | `src/tbot/research/change_gate.py`, `change_verdict.py` | `test_a_lenient_row_moved_the_strict_way_and_the_review_kept_it`; `test_a_dial_was_changed_where_another_stage_bound`; `test_a_failed_change_was_made_again_with_no_new_evidence`; `test_a_verdict_was_written_by_the_pass_that_proposed_it`; `test_a_model_graded_a_change`; `test_two_changes_in_one_bundle_were_judged_as_two`; `test_an_insufficient_verdict_kept_the_lock_shut` | L |
| DR-6c | The day record, the JSON, the one-page brief; the lesson links | DR-6 | `scripts/daily_review.py`; `docs/rules-daily/README.md` (edit) | `test_the_brief_was_longer_than_one_screen`; `test_the_record_wrote_a_number_a_model_made` | M |
| DR-6d | The Friday pass: weekly look-back, paper list; under option (b) the budget and the step | DR-6 | same script | `test_a_daily_look_spent_the_weekly_budget`; `test_a_reversal_did_not_spend_a_slot` | M |
| DR-7 | The runner: clock and state logic from the exchange calendar, the "final" and "settled" tests, guards, the backup-copy read, `latest.json`, the read-only staleness field, the plist template (one runner shared with item 30), a CLAUDE.md entry, a boot line that says "not installed" while absent, a switch row `daily_review_enabled` with a prod pin and a rollback row | DR-7 | `scripts/daily_review.py`; `docs/ops/` template; `src/tbot/config.py`; `src/tbot/app.py` (boot line); an existing GET endpoint in `src/tbot/web/api.py` (one field) | `test_the_runner_ran_at_the_wrong_time_after_a_sleep_wake`; `test_the_runner_read_a_day_before_the_book_was_final`; `test_a_missing_review_was_silent`; `test_the_review_wrote_a_setting_it_may_not`; `test_the_boot_line_said_running_while_nothing_was_installed` | M; his action: two commands |
| DR-9 | Lessons tagged by key, strategy and change id; the record lists open `fix-proposed` lessons that match a changed key. A CLAUDE.md line to read the newest brief at session start | new (R1 G10) | `.claude/skills/aar-loop/scripts/append_lesson.py` (edit); `CLAUDE.md` | `test_a_lesson_named_no_key_so_the_review_could_not_show_it` | S |
| DR-10 | Record `variants_examined` in the ledger; show the "lucky best" bar beside every best-of | new (R3) | ledger, review | `test_a_best_of_n_was_shown_without_n` | S |
| DR-11 | A dated CLAUDE.md entry for each new automatic behaviour, and the SHADOW-DAILY-TUNING amendment if D1 says (b) | convention | `CLAUDE.md` | the wording pin, as in `test_evening_18_nov_claude_md_entries.py` | S |

Suggested order: DR-5a, DR-5b, DR-5c, DR-5d, then DR-6a, DR-6b, DR-6c, DR-7, then DR-6d, DR-9, DR-10, DR-11.
**What each slice would have caught (I, [RF]).** DR-5a and DR-5b would have caught the stale rows and the empty change
record. The wrong-way row is caught by the direction check in DR-6b (and DR-5c's hook through the wrapper), not by
DR-5a or DR-5b alone.

**Risks.**

| Risk | Handling |
|---|---|
| The `config_sync` hook breaks the settings write path on the live host | Tests first; review; verifier; one full suite; a hand-path ledger failure warns and continues (never blocks him); no row on refusal or dry run |
| Two stores can disagree after a crash | The `stuck_planned` state and its reconcile step |
| The review adds more output that nobody reads | The one-page brief; repeat faults first; a length test |
| False confidence: "confirmed" after many variants | N in every row; the floors; verdict labels only |
| Daily bumps starve the windows (item 30 M3) | The change id in the bump reason; under (b), weekly steps |
| A second automatic writer | One applier, item 30's, with the same gate; D4 |
| The runner dirties the live tree and blocks `--ff-only` | It writes the data dir; the agent copies in the docs commit (D3) |
| The 06:20 pass collides with a go-live restart | The "settled" test and the 08:30 fallback |
| My regime thresholds are untested | Register after looking at the feature histogram (not outcomes); log the rule version; treat tags as labels, not evidence |
| CPU load near the open | `nice 19`; the start window ends at 08:30; the swap guard; a backup copy of the ledger |

### 6.1 Replacement wording for the plan rows (the plan is not edited here)

The plan's rows DR-6 and DR-7 (20 Nov plan, section 5) would, with his "your word", authorise things this report
rejects. Proposed text:

| Row | Now says | Should say |
|---|---|---|
| DR-5 | "a change ledger in the repo ... read before every decision" | "a change ledger in the data dir with a daily export into the repo (`docs/rules-daily/ledger.jsonl`); rows for settings, defaults, code and capital; written before the change" |
| DR-6 | "applies shadow rows by itself and lists paper rows for your yes" | "proposes shadow steps through a rule gate; applies nothing itself; a settings row is written only by item 30's applier after Q2; paper rows are listed by name for your yes" |
| DR-7 | "a LaunchAgent you install, or a nightly step in the bot for shadow rows only" | "a LaunchAgent you install (one runner shared with item 30); not a step in the bot" |
| Q2 / item 30 | "a daily step, default `act`" | "decided together with D1 (cadence and floor)" |

### 6.2 Decisions for him, with the go

| # | Decision | My advice (O) |
|---|---|---|
| D1 | The cadence and the floor: (a) daily step, no count floor, with the no-floor safety rules and a tether; or (b) weekly, with a floor of n of at least 10 on reversing and reopening. Section 4.1 | (a), changed from version 1. He chooses |
| D2 | Run C (close pass, final pass, Friday look-back), or B only | C. B only if he wants one job |
| D3 | The runner writes the data dir and the agent copies into the repo, or the runner commits to its own worktree and branch | The first: simple, no new git risk |
| D4 | One writer: the review proposes; item 30's applier applies. Decided together with Q2 and D1 | Yes |
| D5 | A failed-change override is a note for a hand edit and a refusal for the automatic path | Yes |
| D6 | A change still `insufficient` at three times its check date: a shadow step is reverted by the applier (same allow-list and fresh mode read); a paper change is listed for his yes. This is time-based and adds no count floor | Yes |
| D7 | Install the LaunchAgent (two commands), one runner shared with item 30 | Yes, after DR-7 is verified |
| D8 | Does the "off" rule (3 losing traded sessions) apply by itself, or is it a report line? (item 30 D3) | A report line |

---

## 7. What it cannot do

| Limit | Evidence | Label |
|---|---|---|
| It cannot tune by profit on current samples. `long_term` has 25 lots in 13 sessions. One test for an edge of 0.2 per trade needs about 155 trades: about 82 sessions at 1.9 lots a day, about 28 at 5.5 (and the lots are not independent) | Section 2.3 | I [R2], [SIM], [RF] |
| Shadow strategies have almost no own trades: 0 graded in 14 sessions; `macd_rsi` 3 rows in 20 sessions | [R1], [R2] | M |
| It finds faults well and parameters badly. Most of the 14 gaps of 19 Nov are faults or code items, not parameters | `docs/rules-daily/2026-11-19.md` | M [V] |
| Learners have two blockers, not one: no own fills, and no measured-target method for any key (`opening_drive_move_threshold` has 24 trades and is still insufficient) | Section 1.4 | I [V], [RF] |
| It creates no edge. The repo's own research gives `long_term` about 5% credence and finds random entries lose | CLAUDE.md section 4 | M |
| Only 4 to 10 of the last 20 sessions had a working feed. A 20-session window is really a 4- to 10-session window | [R2] section 2.1, [RF] | I |
| What-if grades are provisional (carried copies; 14.2% of those grades flip). Every what-if verdict inherits that until N22 is fixed | [R2], `LESSONS.md` | M |
| Verdicts are regime-bound. 19 and 20 Nov were two one-way down days. The same-day rule's +$419 on 20 Nov is not evidence | [R2] section 6 | M |
| It cannot stop a human making a bad change. It records, warns and checks later | Rule 8 | design |
| It cannot check his words. At least 10 of 27 real changes rest on a reading | [R2] R11, [RF] | M |
| Under option (a), steps overlap, so a verdict on one step cannot be cleanly separated from the next | Section 4.1 | design |
| A process of this kind can itself overfit: every rule and threshold here is a trial | [R3] | I |

On most weeks the review will report "insufficient". That is a correct result. (O)

---

## 8. Not verified, and checks made

### 8.1 Checks I made on the inputs

| Input claim | Check | Result |
|---|---|---|
| 25 lots, 17 wins, +$1,389.67 since 4 Nov | `trade_postmortem`, read-only (me and [RF]) | Same (V) |
| The per-day sums in R2 section 2.2 | Summed the rows by date | Same, including 12 Nov +$884.60 and 19 Nov -$97.91 |
| 7 stops, -$1,470.91, 106% of net | Recomputed from the 7 lots | Same. Average past the line 25.7 points, carried by 2 of 7 |
| Ten daily looks give about 19% false alarms | Own simulation, 20,000 runs; the refuter's other seeds | 19.4%; 19.1 to 19.7% |
| Sample sizes in [R3] table C | Recomputed | Same to within one trade |
| `retire_rule` is text only; `Change` is shadow-only; `_upsert` keeps only the latest; the bump reason has no key | Read `eod_review.py` and `config_sync.py` | Same |
| The 19 Nov `changes` block was `[]` | Read `docs/research/eod/2026-11-19.md` | Same; 11 rows in 26 hours ([RF]) |
| Only two LaunchAgents exist for this project; the restart is at 06:00 daily | `ls ~/Library/LaunchAgents`; the plist | Same |
| launchd runs missed calendar times on wake and coalesces them; one plist may hold an array of intervals | `man launchd.plist` | Same |
| 13:00 closes on 27 Nov and 24 Dec 2026; no session on 26 Nov | `tbot.market_calendar.session_for` with the repo's Python | Same |
| `*_mode` keys are re-read live | `app.py:11694-11702` | Same |
| The rule loop's resolver and `load_effective_settings` exist | `nightly.py:277`, `eod_review.py:1928` | Same |
| `opening_drive_move_threshold`: 24 independent trades, still insufficient | `strategy_parameter_proposal`, read-only | Same |
| The guard test forbids `eod_review` reaching `config_sync`; `test_config_sync_set.py` has 65 tests | Read the tests | Same |
| LESSONS.md: 7 entries, 5 `fix-proposed` | Read the file | Same |

### 8.2 Not verified

1. What triggers the write of a session's last book snapshots. One case (19 Nov, 75 minutes after the restart). Step F1
   tests the data, and the 08:30 fallback runs anyway. I also did not verify which store ("book files" or the
   `chain_summary` table) F1's test should read. (M, [R1], [RF])
2. Whether the Mac is awake at 16:45 or 06:20, and whether the 06:00 restart runs on every weekend. Some weekend log
   lines exist (24 and 25 Oct, 31 Oct, 1 Nov, 7 Nov), but not for every weekend. The Friday-evening step relies only on
   the Monday 06:00 restart, and `live_at` comes from the boot record, not from the clock.
3. Whether `config_cache.json` equals the settings table at boot. The rule loop's resolver reads the cache too. The
   boot record (DR-5a) is meant to fix this; I did not build or test it.
4. Whether a recorded refusal row holds the number each dial tests (the no-op check). It does for the drive's
   confidence. For RSI and ADX I did not check.
5. R2's counts of independent what-if windows and the usable-session count. The refuter re-implemented
   `independent_rows` and matched R2. R2's counter keeps degraded minutes; the script's does not. The usable-session
   figures use chain % as a stand-in for the review's usable minutes.
6. All regime thresholds, the cooling-off lengths, the 5-point stop line, the tether size and the "new evidence" size
   are mine or item 30's. No source gives them. [R3] says so for cooling-off.
7. The Strategy Lab, the LLM boards, the council, Postgres `bot_config`, and item 30's decisions in full. I did not read
   them. The design keeps models out of v1.
8. SR 26-2 and every external source in [R3]. No network. [R3]'s claims from abstracts and secondary text (tagged [A]
   and [S] there) are used only for direction (shrink, hysteresis, budgets), not for numbers. The numbers are my own
   simulation. SR 11-7, SR 26-2, FINRA, Knight and Nosek are analogies for a paper bot, not rules for it.
9. That a `config_sync` hook can be added without a path to the order module, and that the guard tests stay green. The
   design says it can, and the guard tests would prove it; I did not build or run it.
10. The independent lot rate. Lots on one TSLA move are not independent. I did not measure the independent rate.
11. The host slept through 6 of 10 sessions in October (memory note). The process reports a sleeping host as a fault;
    it cannot prevent it.

Not claimed: any edge; that these thresholds are right; that option (a) or (b) is better. Option (b) is the safer
reading of the statistics. Option (a) is what he asked for. The choice is his (D1).

---

## 9. Corrections after the refuter

The refuter's verdict: STANDS WITH CORRECTIONS. Version 1 is `daily-review-process-2026-11-20.v1.md`.

| Finding | What changed |
|---|---|
| X1 (blocking) | D1 is now a two-option choice (4.1), side by side, with what each risks and the 19.4% figure. Version 1's rules 3, 5, 6, 8 and D6 added a count floor; version 2 says so. `check_after` is a date in usable sessions, never a count. `insufficient` is a live state that releases the locks (2.6, 3.4). Floors only label verdicts. My lean changed to (a), and I say it reverses version 1 |
| X2 | F-d now reports average points past the line and the count over 5 points (2 of 7), says the figure is the trigger bid, and drops "7 of 7" |
| X3 | Trap 1 now says $191 of the $265 re-price gain (CLAUDE.md), not of the $540. The 5-session +$344.34 is shown with and without 12 Nov (-$540.26 on 2 lots), both under n=10. The window table uses the 19 Nov paper flip instead |
| X4 | F1 and C1 use the exchange calendar, not 15:59 or 16:05. Notes the 13:00 closes on 27 Nov and 24 Dec and the closed 26 Nov. W reads "the previous trading day". A half-day test is named. Blind-feed days are facts only. The store for "last snapshot" is flagged unverified |
| X5 | F1 adds a "settled" test (lock at least 15 minutes old, no restart in the last 15). A go-live restart defers the run. The 06:18 case is cited |
| X6 | "Unattended tightening" is merged into "one applier" (5.1). `<strategy>_enabled` is a report line until he says otherwise. "Lower a shadow limit" is dropped. A fresh mode read is required at write time because `*_mode` keys are re-read live. D6's revert uses the same allow-list and mode check. The review sets nothing |
| X7 | D1 and Q2 (item 30) are tied together (4.1, D4). One runner for the review and item 30 (5.2). Replacement wording for plan rows DR-5, DR-6, DR-7 and Q2 (6.1). The D-numbering collision with item 30 is explained |
| X8 | "What each slice would have caught" now says the wrong-way row is caught by DR-6b's direction check and DR-5c's hook through the wrapper, not by DR-5a or DR-5b alone. Example 1 says it works only through the wrapper |
| X9 | A writer for `code`, `capital` and `ops` rows, and a close-pass step (C3b) that reads `git log` and `capital_event` (3.1, 3.3, DR-5b) |
| X10 | Section 2.8 defines "what went well" as eight code checks |
| X11 | F7 uses "2 of the last 5 usable sessions" and shows dates, so A-B-A counts. The 5-session window is the memory of "a couple of days back" |
| X12 | The cause in 1.4 is labelled I. A second cause is added (no measured-target method; the drive has 24 trades and is still insufficient). Section 7 follows |
| X13 | DR-5c's scope now lists `apply_tuned_row`'s caller and tests, the 65-test file, the two-store crash states, no row on refusal or dry run, the wrapper in `scripts/` so the gate does not import `config_sync`, and an injected ledger path. Four tests added |
| X14 | The staleness has a read-only field on an existing GET endpoint, an agent check at session start, and a boot line that says "not installed" (5.2) |
| X15 | 1.3 says six incidents over 11 keys, five unintended or arguable, #5 inferred and ended as he asked. The "15 to 16 days" is labelled I; the measured length is 6 to 7 days |
| Numbers | "11 rows in 26 hours" (not "10 in 36"). "4 to 10 of 20 sessions" (not "6 to 10"; 5 strictly above 80%, 4 at the 90% floor). The "36 sessions" line now applies to an edge of 0.3 or less, with the 5.5-a-day rate beside 1.9. "At least 10 of 27" changes rest on a reading (was "8 of 29"). The LESSONS claim now says no entry carries a key or change id, and two carry a strategy tag |
| N1 | Same as "Numbers" (usable sessions 4 to 10) |
| N2 | 2.3 and 4.4 show both lot rates and say the independent rate is lower |
| N3 | The two-tag-value rule is marked as R3's, not the repo's. Bucket edges come from the feature histogram. The volatility baseline has a fallback (only 40 bar days exist) |
| N4 | Rule 6 uses non-overlapping blocks, notes that nested windows agree 67% of the time with no edge, and says a block under 3 trades has no sign |
| N5 | SR 11-7 is cited beside SR 26-2 as R3 states, with "I could not verify it". P&T, Knight and Nosek are softened to analogies |
| N6 | See "Numbers" |
| N7 | See "Numbers". R2's C03/C18 slip is to be fixed before DR-5d seeds the ledger |
| N8 | Rule 1 is "once a day over all boots", with each boot recorded. `*_mode` keys are snapshotted, not boot-checked |
| N9 | F2 and DR-5a reuse the rule loop's resolver and `load_effective_settings` (both exist) |
| N10 | The final pass reads a backup copy of the ledger |
| N11 | The 19.4% figure is labelled two-sided, with the one-sided 17.3% beside it |
