# The daily review process: research report (DR-4)

Written Fri 20 Nov 2026, 14:38 ET (clock read with `date`). Report only. No code, setting, row or process was changed.
Inputs: R1 (inventory), R2 (change ledger), R3 (published practice), the repo, and a read-only look at the ledger.
No `.env`, no network, no subagent, no skill. The ledger was opened `mode=ro` with `query_only`.

His words, 20 Nov 2026, 14:06:47 ET: "every day whenever before we start everything, we have to understand what went
wrong, what went good, and what enhancement we did for the day. ... if we did changes, in the previous week, why did
you do those changes, and what changes do I need to make so that the strategy and rules are good? Because if we just
take one day, the previous day's just data and did wrong, we might do the same mistake as couple of days back, right?
... if possible whenever say one of market closes, it has to take in these rules and just do it."
14:10:56 ET: "don't start implementing this. Add to the evening build."

## How to read this report

Labels: **M** measured. **I** inferred from measured facts. **O** opinion (mine).
Source tags: **[R1]** [R2] [R3] the three research inputs. **[V]** I checked it against the repo, the ledger or a
man page in this session. **[SIM]** I simulated it in this session (`dr-synth/peek.py` in the scratchpad).
Under 30 independent observations a figure is "insufficient". Under 10 it is "noisy" (CLAUDE.md section 5).
Nothing here claims an edge.

---

## 0. The answer

1. **Build one process with three runs.** A *close pass* (about 16:45 ET) reads facts and finds faults. A *final pass*
   (about 06:20 ET on the next trading day, after the 06:00 restart) writes every verdict and a one-page brief. A
   *Friday pass* (about 16:50 ET) takes the weekly parameter step. (O)
2. **Build the change ledger first (DR-5).** Every path that changes a setting writes a row before the change:
   reason, expected effect, pass rule, check date, rollback. Today nothing can check an earlier change, because
   nothing records it. The 19 Nov review listed no changes while at least 10 rows had changed in 36 hours. (M, [R1], [V])
3. **Look back 1, 5 and 20 usable sessions and over all history.** The short windows warn. Only the long window
   judges, and only above the floors (10 noisy, 30 finding). Count usable sessions, not calendar days: in the last 20
   sessions only 6 to 10 had a working chain feed. (I, [R2])
4. **Faults daily, parameters weekly.** A fault check needs no statistics. A daily parameter look is a repeated test:
   ten looks give a 19% false alarm on a change that does nothing. (M, [R3], [SIM])
5. **Nine rules stop the repeats we measured:** the stale-row check at every boot, direction proved from the code,
   a cooling-off period per key, one change at a time per strategy, no retry of a failed change without new
   evidence, part-way moves, a weekly budget, "the dial must bind", and a pre-set pass rule. (section 4)
6. **Code writes every verdict. A model never grades.** Paper changes keep his yes, one setting at a time. A shadow
   step runs alone only inside the rules, and only through one writer. (section 5)
7. **It runs from one LaunchAgent that he installs** (one file, three times of day). Until then the agent runs the
   same script by hand each evening. (O)
8. **What it fixes:** the five "yesterday only" traps, stale rows that outrank a new default, the empty change
   record, the wrong-way row, raw sums read as results, and a failed change that nothing blocks. (section 1)
9. **What it cannot fix:** small samples (25 `long_term` lots; 0 own graded shadow trades in 14 sessions), the
   absence of an edge, and verdicts bound to one regime. Most weeks it will say "insufficient". (section 7)
10. **It narrows one thing he asked for.** On 18 Nov he asked for a daily shadow step with no floor
    (SHADOW-DAILY-TUNING). Evidence says a daily step is a daily look. The proposal keeps daily review and daily
    fault fixes, and limits parameter steps to a weekly budget. This needs his word (decision D1).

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
| Do lessons reach the review? | No. `LESSONS.md` has 7 entries, 5 tagged `fix-proposed`, and no entry names a key or a strategy | M [R1], [V] |

`config_sync --set` keeps only the latest value, note and time of each key. It prints old and new on the console and
then forgets them. The version-bump reason is one fixed text with no key. (M, [R1], [V] `config_sync.py:948`, `:1128`)

### 1.2 The five "yesterday only" traps

Each row: what the one-day view said, what a longer view showed, and which rule in section 4 would have stopped it.

| # | Day | One-day view said | Longer view showed | Rule that stops it |
|---|---|---|---|---|
| 1 | Wed 18 Nov | "Overnight holding is the problem" (-$540.26, 2 lots, 0 wins) | 5 sessions: +$344.34. The two lots could not stop on 17 Nov (chain 2%, 69 blind cycles); a fix for that blind stop was live before the day. About $191 of the $540 was that blind stop. About $75 remained, on n=6. The overnight group was the weaker group by construction (I) | Name the cause; 5-session window; pre-set test |
| 2 | Thu 19 Nov | "KEEP, KEEP, KEEP" for three shadow strategies, because n=0 | 20 sessions: the drive placed no order since 29 Oct, `macd_rsi` none since 28 Oct. The sign of the paper result flips with the window: -$98 (1 day), -$638 (5), +$970 (all) | n=0 is not a verdict; look-back table |
| 3 | Mon 2 Nov | "Lower the act bar 0.40 to 0.33; the drive sits near 0.19" | The drive's learned confidence is 0.186 on 450 of 450 refused fires. No bar between 0.19 and 0.40 can unlock it. The refusals were not even recorded until 10 Nov | "The dial must bind"; instrument first |
| 4 | Wed 4 Nov | "Hot band 45 to 21 days: chain 80% next day, fixed" | 5 sessions: 35, 56, 80, 51, 58%. Then 8% on 10 Nov. The cause (fetch loop out of budget) was named on 4 Nov and fixed on 18 Nov | Judge after the long window; one cause at a time |
| 5 | Thu 12 Nov | "+$884.60: the 15% target works" | The bid jumped at 15:41. The held quote was 1,927 s old at 15:40. Only 17% of held cycles had a fresh quote. The profit was the late-day move, not the target rule | Regime and data tag; instrument check |

All M [R2] (section 4 of R2). I checked the paper totals against the ledger: 25 lots, 17 wins, +$1,389.67, and the
per-day sums (4 Nov -25.27 ... 20 Nov +419.47) reproduce from `trade_postmortem`. (V)

What the five have in common: one-day window; no test fixed before the change; a feed or a gate other than the dial
decided the outcome. (I)

### 1.3 Stale rows: a new default did not take effect

A settings row outranked a new default in six cases in 24 days. Five were unintended. (M, [R2] section 3 R1)

| Key | Row held | Wanted | Wrong value in force | Found by |
|---|---|---|---|---|
| FRIDAY-MODE keys (`max_cost_per_contract`, `daily_trading_budget`, `max_dte`, `option_book_max_dte`) | 250 / 900 / 45 / 60 | 1500 / 1500 / 90 / 105 | 19 Oct (likely) to 3 Nov 11:53 | Boot ERROR, 13 times |
| `max_cost_per_contract` | 1000 | 1500 | 3 Nov to 4 Nov 10:33 | Boot WARNING |
| `learning_act_threshold` | 0.40 | 0.33 | 2 Nov 14:28 to 14:30 | Boot WARNING |
| `long_term_max_fires_per_day` | 2 | 10 | 6 Nov until 17:03 | Boot WARNING |
| `max_trades_per_day` and two fire caps | 15 | 1 | 22 Oct to 20 Nov (the 1 was probably never live) | Boot lines read 15 `[settings row]` |

The boot already prints a WARNING or ERROR for each of these (`config_sync.drift`/`describe`, [V]). Nobody owned the
line. FRIDAY-MODE reached the live bot 15 to 16 days late. The first week of `long_term` ran with this open. (M, [R2])

### 1.4 The learning layer made zero changes in four weeks

All 29 changes in R2's ledger were made by hand or by the builder. The tuner holds 12 proposals, all
"insufficient" (0 to 24 trades). Auto-promotion wrote 0 rows. The rule loop never ran (no database, no LaunchAgent).
The cause: every learner reads its own strategy's real fills, and no shadow strategy has any. (M, [R1], [R2] R9)

### 1.5 The wrong-way row, and the review that kept it

On 18 Nov at 14:19 ET, `signal_desk_macd_cross_floor` went 0.20 to 0.0 as a "lenient" change. The code ADDS the
floor to a cross's strength, so 0.0 is the strictest value. The 18 Nov review listed it as "H4 Keep". A code reading
(item 18, a direction check) found it about 8 hours later. The fix went live 19 Nov 06:18. The wrong value stood
15 h 55 min and bumped the desk's parameter version twice. (M, [R2] R4, [V] `LOOSER_SIGN` comment, `eod_review.py:1102`)
The review judged the row by "was there data", not by "which way did it move". (I)

### 1.6 Raw sums were read as results, and two counters disagree

| Day | What-if raw sum | Independent windows / wins / net |
|---|---|---|
| 12 Nov drive | +$2,956 (31 rows) | 4 / 1 / -$57 |
| 18 Nov drive | -$2,237 (100 rows) | 5 / 0 / -$112 |
| 19 Nov drive | +$5,801 (260 rows) | 6 / 4 / -$9 |
| 18 Nov `long_term` what-if | -$16,232 | 6 / 1 / -$465 |
| 20 Nov `long_term` what-if | +$10,462 | 4 / 3 / +$305 |

Source: [R2] R5. The raw sum counts the same move many times. One more trap: R2's independent count (-$9 for the 19
Nov drive) and the review script's count (-$178, degraded minutes left out) differ for the same day. (M, [R2] section 0)
The script's rule is the repo's rule. The day record must use one counter and name it. All what-if grades are also
provisional: on 19 Nov, 78.7% of `long_term` what-if exit bids were carried copies, and 14.2% of those grades flip
win or loss on the next fresh bid (plan item N22, `LESSONS.md` 19 Nov). (M, [R2], [V])

### 1.7 Nothing blocks a repeat, and the same shapes come back

| Repeated shape | Times | Source |
|---|---|---|
| A dial loosened where another stage bound (2 Nov bar, 4 Nov hot band, 18 Nov RSI 45/55) | 3 | M [R2] R3 |
| A fix judged on the next day; the cause came back (chain; the R9 quote-age gate) | 2 | M [R2] R8 |
| Changes in bundles: one restart carried 4 changes (18 Nov), one carried 7 (19 Nov) | 2 | M [R2] R7 |
| A change with no instrument on its day (2 Nov bar; the desk had no what-if rows until 19 Nov) | 3 | M [R2] R12 |
| A builder's reading of his words became the authority: 8 of 29 rows | 8 | M [R2] R11 |
| The loosening of 18 Nov changed the desk's volume about 7 times and its hit rate (46% to 47%) by nothing | 1 | M [R2] section 1.2 |

Today a failed change can be repeated. `Change.retire_rule` is a text label that no code reads. `_already_applied`
refuses only the exact same auto write. `dead-families.json` guards rule registration only. (M, [R1] G5, [V])

---

## 2. The proposed daily process

### 2.1 When it runs: three runs, and why

| Option | Time | Is the data final? | Good for | Weak point |
|---|---|---|---|---|
| A. After the close only | about 16:45 ET | No. The last snapshots are written at the next restart. Rows from 15:00 to 16:00 grade after 16:30 | Facts and faults for the evening build. A row set now loads at 06:00 | It judges an unfinished day |
| B. Before the session only | 06:20 ET next trading day | Yes, by evidence (see F1) | Verdicts, the boot check, the "before we start" brief | A row set now loads 24 hours later. The evening build gets no fresh faults |
| C. Both, plus a weekly step | 16:45 and 06:20; Friday 16:50 | Decisions use final data only | Both of his sentences | Three jobs to supervise |

**Recommendation: C.** (O) Reasons:
1. He asked for both: "before we start everything" (the morning) and "whenever the market closes" (the close).
2. Every verdict uses final data. R1 says the data is final only after the 06:00 restart, and the rule loop was
   designed the same way: a session is final at 06:15 ET on the next trading day, after a restart that follows the
   close. (M, [R1] G6, [V] `docs/ops/README.md`)
3. The evening build needs the day's faults at about 16:45. The agent does this by hand today.
4. The apply lag disappears if parameter steps are weekly. A row set on Friday evening is loaded by the next 06:00
   restart, before Monday's open. (I, [V] plist: `Hour 6`, every day)
5. If he wants one job only, take B. The close pass is the cheap one. (O)

Two cautions on the final pass. First, on 19 Nov the last 7 snapshots of 18 Nov were written at 07:33, 75 minutes
after the restart. Nobody found what triggers that write. (M, [R1], item 30 brief M5) So the final pass must test
for data, not trust the clock (step F1). Second, launchd runs a missed calendar time when the Mac wakes, and
coalesces several missed times into one. (V, `man launchd.plist`) A 16:45 job can therefore fire at 06:10. The script
must decide by its own clock and state file which job is owed. The rule-loop runner already does this. (V)

### 2.2 The three runs, step by step

**Close pass C: about 16:45 ET, every trading day. Reads only. Writes a PROVISIONAL file.**

| # | Step | Reads | Writes |
|---|---|---|---|
| C1 | Check the clock and the state file. Skip if this session is done. Refuse 09:20 to 16:05 (the EOD review's own gate) | clock, `latest.json` | nothing |
| C2 | Read the ledger: rows `written` or `live`, check dates due, open faults | ledger | nothing |
| C3 | Fault pass (table in 2.5) | ledger, log, API (GET) | fault list |
| C4 | Facts per strategy: independent n first, raw sum labelled "overcount" | ledger (`mode=ro`) | facts |
| C5 | Write the provisional day file. Say what is unfinished (last minutes, ungraded rows) | | data dir |
| C6 | Hand the fault list to the evening plan (the existing carry-over step) | | plan, by the agent |

**Final pass F: 06:20 ET next trading day. Retry every 10 minutes until 08:30. Writes the final record.**

| # | Step | Detail |
|---|---|---|
| F1 | Test "final" | All three must hold: it is 06:15 ET or later on a later trading day; `tbot.lock` is newer than the session's close; the session's last book snapshot is at or after 15:59 ET (the first two are the rule loop's own test; the third is my addition, O). At 08:30 run anyway and name the gap. The review already drops minutes with no snapshot |
| F2 | Boot check | Compare this morning's start with the ledger: each row `written` becomes `live` (with the boot time) or `not_live`. Diff the settings, day over day: key, row, built-in default, effective value. Any key that changed with no ledger row is an "undocumented change". A new default with an old row on top is a "stale row" (red until cleared by name) |
| F3 | Re-read the facts on final data. List what differs from the close pass |
| F4 | Tag the day (2.4) |
| F5 | Look-back table per strategy: 1, 5, 20 usable sessions, all history (2.3) |
| F6 | Verdicts for every ledger row whose check date has come (2.6) |
| F7 | Repeat faults: for each fault key, count the days in a row. Three in a row is a "repeat fault" and goes to the top of the brief |
| F8 | Write the final day file, the ledger events and `latest.md` (the one-page brief, 2.7) |
| F9 | Write `latest.json`. The bot logs a WARNING at boot if it is older than one trading day (supervise for silence) |

**Friday pass W: about 16:50 ET, Friday or the last trading day of the week. Uses final records through Thursday.**

| # | Step | Detail |
|---|---|---|
| W1 | Read the final day records through Thursday, and Friday's facts labelled provisional | |
| W2 | Budget: count the variants examined this week (N) and the change slots left | section 4, rule 7 |
| W3 | For each shadow strategy, build the candidate step with the review's own arithmetic, then run the rule gate | section 4 |
| W4 | A step that passes is written as `proposed` with its pass rule. If the applier switch is on and he has said yes to Q2, the single writer applies it. Otherwise it is listed | section 5 |
| W5 | Paper: list at most one proposal by name for his yes. Apply nothing | CLAUDE.md section 5 |
| W6 | Weekly look-back: verdicts against expectations, lessons that repeated, changes that flipped, changes past three times their check date | |
| W7 | Write the weekly section into Friday's file | |

The proposer (W3) and the grader (F6) are separate modules. The grader may not import the proposer. One pass never
writes a hypothesis and grades it. (R3 section 8, I)

### 2.3 Look-back windows

Count windows in usable sessions. A session is usable if the review's own 50% rule holds and the chain feed worked.
The last 20 calendar sessions (26 Oct to 20 Nov) hold 10 sessions above 50% chain-usable and 6 above 80%. (I, from
[R2] section 2.1; the review's "usable minutes" is a different count from chain %, so these are approximate)

| Window | Job | May do | May not do | Evidence |
|---|---|---|---|---|
| 1 session | Faults and facts | Open a flag; open a check | Decide a parameter | The 18 Nov and 19 Nov traps |
| 5 usable sessions | Early warning | Say whether a change shows up in week one; raise a check | Confirm a change | 5-session paper +$344 against 1-session -$540 |
| 20 usable sessions | Judge | Confirm or not confirm, if n reaches the floors | Judge a window below the floor | The paper sign flips with the window |
| All history since the key's last change | Context and prior | Show the trend; shrink toward "no edge" | Override a long-window verdict | Pesaran and Timmermann: keep older data, weight it ([R3] section 2) |

How much a window can carry (own arithmetic, [SIM] with [R3] formulas, at `long_term`'s rate of 25 lots in 13
sessions, about 1.9 a day):

| True edge per trade (in standard deviations) | Trades for one test, 80% power | Sessions at 1.9 a day |
|---|---|---|
| 0.5 | 25 | 13 |
| 0.3 | 69 | 36 |
| 0.2 | 155 | 82 |
| 0.1 | 619 | 326 |

A real edge for single-leg options is likely below 0.2. (O) So no window can tune `long_term` by profit in months.
It can only find faults. (I)

### 2.4 Regime tags (fixed by code, registered before use)

The tag rule is written down before any outcome is read. A model never tags. (R3 section 6)

| Tag | Rule (starter, mine) | Source of the input | Why |
|---|---|---|---|
| Trend or range | `abs(close-open) / (high-low)` at 0.6 or more is trend; at 0.3 or less is range; between is mixed | TSLA bars; the `price_action` door | The mirror signal won on the trend days 9, 19 and 20 Nov, and split on 18 Nov (M, [R2] 2.5) |
| Volatility | Realised volatility of 5-minute returns against the last 60 usable days, in thirds | bars | Long single-leg options earn on realised against implied volatility ([R3]) |
| Gap | Open against the prior close, in buckets | bars | 19 and 20 Nov were two one-way down days (-3.97%, and -5.45% by 13:47) (M, 19 Nov record) |
| Event | Earnings, deliveries, macro (the R17 calendar) yes or no | `tbot.data.events` | R17 windows change what trades at all |
| Data quality | Chain usable %, cycles in session, host asleep | log, ledger | 10 to 17 Nov: chain 2 to 21%. Every result from those days sits on a blind feed (M, [R2] R8) |

The thresholds above are starters (O). Register the final ones in code before the first verdict, and log the rule
version with every tag.

**Use of tags.** A verdict needs evidence in at least two values of "trend or range", and a day with bad data quality
is facts only. One tag only gives `regime_bound`, never `confirmed`. (Rule from [R3] section 6, I)

### 2.5 The daily fault checks (no statistics)

| # | Check | Past case |
|---|---|---|
| F-a | A setting in force differs from the ledger's intent (stale row, wrong value) | Six stale-row cases (section 1.3) |
| F-b | A day with chain usable under the line, host asleep, or few cycles | 10 to 17 Nov; 26, 27, 30 Oct |
| F-c | A held lot with no fresh quote at its exit stage (blind exit) | 17 Nov: 69 cycles; 25 of 30 held reads skipped on 19 Nov |
| F-d | A stop sold more than 5 points past its line | 7 of 7 stops: average -25.7% against -20% ([V] from the 7 values) |
| F-e | Entry orders cancelled; cancel rate by tier | 24 of 34 warm-band entries on 19-20 Nov |
| F-f | A recorder wrote nothing while its strategy fired | Drive what-ifs absent 2-9 Nov; silent from 11:37 on 20 Nov |
| F-g | A dial changed that is not the stage that stopped the last 5 fires | Section 1.7, three times |
| F-h | A hand-set row moved against its stated intent | 18 Nov floor row |
| F-i | The day's `changes` list is empty while the settings diff is not | 19 Nov |
| F-j | A strategy with no own graded trade for 5 sessions in a row | `macd_rsi`, desk, drive |

Each fault has a key. The same key on three days in a row is a repeat fault. Faults feed code items and the gap
register (plan rows 35 and 36). One register is enough: give the ledger a `kind` of `code` and a `gap_id`, and the
gap register becomes a view of it. (O)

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
6. Write one verdict: `confirmed`, `not_confirmed`, `insufficient`, `regime_bound` or `not_live`. Code writes it.
7. Show the independent n first, the Wilson interval, and the number of variants examined.

Floors: under 10 independent trades is "noisy". Under 30 is "insufficient". Above 30 in two or more tag values, a
verdict can be `confirmed`. These are the repo's floors. (V, CLAUDE.md section 5)

### 2.7 The one-page brief (`latest.md`)

Order: (1) data quality and regime of yesterday; (2) went wrong: faults, with repeat faults first; (3) went well;
(4) what changed and what each change has shown so far; (5) what is open and due; (6) what needs his yes. One screen.
His four questions map to it: what went wrong, what went good, what enhancement was made, and why earlier changes were made.
The agent reads it at session start, as it reads `LESSONS.md` today (a CLAUDE.md line; part of DR-9).

---

## 3. The change ledger

### 3.1 Fields

"Must" means the automated writers refuse a row without it. The hand path needs only the starred fields. The rest
have defaults.

| Group | Field | Must | Source |
|---|---|---|---|
| Identity | `change_id`, `bundle_id`, `kind` (setting, default, code, capital, ops), `strategy`, `key`, `old`, `new`* | yes | [R2] section 5; SR 11-7 |
| | `intent` (looser, stricter, fault_fix, other)* and `looser_sign` with its code citation | yes for shadow keys | `LOOSER_SIGN`; the 18 Nov row |
| Who, when | `proposed_at`, `made_at`, `live_at` (from the boot check), `by`, `approver` (auto, shadow, operator), `words` (verbatim with time) or `reading` flag | yes | [R2] R11 |
| Why | `reason`* written before; `gap_id`, `lesson_id`; the funnel stage that stopped the last 5 fires; the no-op check (would the new value have flipped any recorded decision in 20 sessions?) | reason yes | Nosek 2018 ([R3]); [R2] R3 |
| Evidence then | `n_independent`, window, tags, data quality, `variants_examined` (N), label M/I/O, counter version | yes | Bailey et al.; Harvey and Liu ([R3]) |
| Expected effect | `kind`*, direction, size, `instrument` (the table and column that measure it, and since when), `pass_rule`, `min_n`, `check_after`* (date or n, later of the two) | yes | [R3] section 5; [R2] R12 |
| Test | Comparison arm (the old value in shadow); tags needed | no | SR 11-7 parallel outcomes |
| Exit | `rollback` (auto-filled: the reverse command), `reopen_condition` | rollback yes | ML Test Score |
| Outcome | `status`, verdict date, verdict n, measure, grader version, `superseded_by` | written by code | Nygard ADR |

If the `instrument` does not exist yet, the row cannot be `planned`. The status is `unmeasurable`: build the
record-only instrument first. This would have caught the 2 Nov change. (I, [R2] R12)

### 3.2 Where it lives

| Layer | Place | Why |
|---|---|---|
| Primary | `~/.trading-bot/change_ledger.sqlite3`: tables `change` (immutable) and `change_event` (append-only). Natural key `change_id` | Local disk is primary (CLAUDE.md section 6). The LLM ledgers (`llm.sqlite3`, `llm_*_paid.sqlite3`) and the rule loop's planned `rule_loop.sqlite3` already use their own files. No change to the main schema |
| Readable | `docs/rules-daily/<date>.md` and `<date>.json`: the day record. The JSON holds every ledger row touched that day | He asked for the repo (13:43) |
| Backup | `docs/rules-daily/ledger.jsonl`: a full export each run | Survives the loss of the local file |
| Seed | R2's 29 rows, marked `retro`, with its M/I/O labels and the 8 rows that rest on a reading | The first load, so day one has history |

Do not let the runner write into the live checkout. The live tree's modified docs already had to be moved into a
docs commit so that `--ff-only` would not refuse (plan row 4). So the runner writes into the data dir. The agent
copies the files into `docs/rules-daily/` in the evening docs commit. (O, decision D3)

### 3.3 Who writes, and in what order

Order: the row is written BEFORE the change. A lesson written after the outcome is a postdiction (Nosek 2018, [R3]).

1. Commit `planned` (reason, effect, pass rule, check date, rollback, direction proof).
2. Write the setting.
3. Read it back.
4. Append the event `written`.
5. At the next boot, append `live` (with the boot time) or `not_live`.

| Path that changes a setting | How it writes the ledger |
|---|---|
| `python -m tbot.storage.config_sync --set` (a hand edit) | A hook in `_set_rows`: `--reason`, `--intent`, `--expect`, `--check-in`. With none given it writes a row marked `undocumented`, which turns red in the next record. It never blocks him. It warns |
| `apply_tuned_row` (auto-promotion, and any future applier) | The caller passes the fields. A missing field is a refusal. A failed ledger write is a refusal |
| The review's own proposals | `proposed` rows, written by the Friday pass |
| A default changed in code | The go-live step of the build adds a `kind: default` row before the merge. The settings diff (F2) is the safety net for anything missed |
| A hand edit that bypasses all of these (a database console) | Caught by the day-over-day settings diff (F2) as an "undocumented change" |

A design limit from the code (V): `config_sync.py` "names no config key except `data_dir`" and must not import
`parameter_tuner`, because it is reachable from the order path through `tbot.capital`. So the hook in `config_sync`
stays generic: it calls `plan()` and `confirm()` on a small module (`tbot.ops.change_ledger`) that imports nothing
from the order path. The key-specific checks (direction, stage, no-op) live in a separate module outside the order
path (`tbot.research.change_gate`) and run in the review and in a wrapper command. The agent uses the wrapper for
shadow keys. A test fails the build if the ledger module reaches the order path (import closure, the same pattern as
the repo's other "cannot reach the live desk" tests).

### 3.4 States

`proposed` then `planned` then `written` then `live` or `not_live`. After the check date: `confirmed`,
`not_confirmed`, `insufficient` or `regime_bound`. Then `kept`, `reversed` or `superseded`. A reversal is a new
row that points back. Nothing is deleted.

### 3.5 Two worked examples (what the ledger would have caught)

**Example 1: the wrong-way row, 18 Nov 14:19.** The command says `--intent looser` for
`signal_desk_macd_cross_floor` 0.20 to 0.0. The wrapper reads `LOOSER_SIGN` (+1: a higher value loosens). The move
is -0.20, so the move is stricter. The wrapper refuses before the write. The error would have been caught at 14:19, not
at 22:35. The desk would not have had the second version bump (v3) or 16 hours of the strictest value. (I)

**Example 2: the act bar, 2 Nov.** The ledger asks for the stage that stopped the last 5 drive fires and for the
no-op check. The refusal rows record the drive's confidence: 0.186. Both 0.40 and 0.33 are above 0.186. The change
would have flipped 0 of the recorded refusals. The row would have been `no_op`: do not change the dial; name the stage.
Where the refusal row does not record the number the dial tests, the no-op check says "unmeasurable" and does not
guess. (I, [R2] R3)

---

## 4. The rules that stop repeated mistakes

Numbers marked (O) are mine. They are starters to register in code before first use. Each rule is a code check in the
Friday gate, not advice.

| # | Rule | What it stops | Number (O) | Reuse |
|---|---|---|---|---|
| 1 | **Stale-row check at every boot.** Day-over-day diff of key, row, built-in default, effective value. A ledger row is `live` only when its value is the effective one. A new default with an old row on top is red until cleared by name | Six stale-row cases ([R2] R1) | Every boot | `config_sync.drift`; the cache; `config_cache.json` |
| 2 | **Direction proof.** Every key the review may touch has a looser sign and a code citation. The wrapper refuses a move against the stated intent. A key with no sign cannot be stepped | The 18 Nov floor row | A test pins every key | `LOOSER_SIGN`, `tests/test_eod_review_directions.py` |
| 3 | **Cooling-off per key.** No new step on key K until the later of 5 usable sessions and the row's `min_n`. After a reversal: 10 sessions. A fault fix is exempt, and is ledgered | A change judged before it has data; flip-flop | 5 and 10 sessions | New |
| 4 | **Dead zone.** A step under 2% of the key's range is logged, not applied | Noise steps | 2% | `DEAD_ZONE_FRACTION` |
| 5 | **One change at a time per strategy.** While a row of strategy S is `written` or `live` with no verdict, no new step for S. A bundle counts as one change and needs his word. Compare only across a single bundle edge | Four and seven changes in one restart ([R2] R7) | 1 per strategy | New |
| 6 | **Same-sign veto, and hysteresis.** A step needs the 5- and 20-session windows not to disagree in sign (n of at least 1 each). A window with no trades has no sign. A step that reverses an earlier step needs the long window to show the opposite sign with n of at least 10 independent trades | One-day verdicts that the next days contradicted ([R2] R6) | Veto only, never proof ([R3] section 4: with no edge, 3 of 3 blocks agree in sign 25% of the time) | `judge_change` |
| 7 | **Weekly change budget.** At most 1 shadow step per strategy and 3 in all per week. At most 1 paper proposal. A step spends a slot whether or not it is kept. A reversal spends a slot. Every variant looked at counts toward N and goes in the ledger. The pass rule uses a Bonferroni z over the week's N | Daily looks as repeated tests; the best of N looking good by luck | Slots 1 and 3; z 1.64 / 2.13 / 2.33 for 1 / 3 / 5 tests | `trial_count.json` precedent ([R1] 94 high-water) |
| 8 | **No retry of a failed change without new evidence.** See the table below | `exit_tuning` and similar repeats; a value that a human reverted | See below | `dead-families.json` fields |
| 9 | **The dial must bind.** Name the funnel stage that stopped the last 5 fires. If it is not this dial's stage, no dial change. Route it to a code item or to his yes. Run the no-op check on recorded refusals | Three dials loosened where they could not bind ([R2] R3) | Last 5 fires; last 20 sessions for the no-op check | `rejection`, `macd_rsi_bar.outcome`, `shadow_prediction.refusing_rule` |
| 10 | **Pre-set pass rule.** The rule and its check date are in the row before the change. A change with an unmeasurable effect is not planned | A test that cannot fail | Row field | Nosek 2018 |
| 11 | **One counter, independent n first.** The raw sum is shown only as a labelled overcount | Section 1.6 | | `independent_rows` |
| 12 | **Part-way moves.** Keep the repo's one-step (2% of range) and one-third-toward-target rules. Show the effect shrunk toward "no edge": weight n/(n+m), with m of 20 as a starter (O) | A lucky week moving a setting all the way | n/(n+m) | Tuner; [R3] table E |

**Rule 8 in detail.** A change has "failed" if its verdict is `not_confirmed`, or it was reversed within its cooling-off
period, or it was a wrong-way fault. It may be tried again only when the ledger row's `reopen_condition` is met. The
condition is one of:

| Counts as new evidence | Does not count |
|---|---|
| At least as many new independent trades as the failed test had, and not fewer than 10, after the failed verdict | One more day. The same rows read again |
| A new regime tag value that the failed test did not contain, with its own n | A different window length over the same rows |
| The stage that bound has been fixed in code (the ledger names the fix and its live time) | A new name for a variant of a dead family |
| A new data tier, or a data fault that made the first test invalid (for example the chain at 10% on 10 to 17 Nov) | A model's opinion |

The operator can override. For a hand edit the override is a note, not a refusal (the repo's `--set` note pattern),
and the ledger stores `override: operator` with his words. For the automatic path the same case is a refusal. (O)
Note the audit table's unique index on (strategy, key, value): it also forbids revisiting a value after a human
reverted it. The gate must use the ledger, not that index. (I, [R1] R4)

### 4.1 The multiple-testing problem, with numbers

| Days watched, one change with no effect | Chance of one false "significant" look |
|---|---|
| 1 | 4.9% |
| 5 | 14.3% |
| 10 | 19.4% |
| 20 | 25.0% |
| 4 weekly looks over 20 days | 12.5% |

[SIM], 20,000 runs, 4 trades a day, |z| above 1.96. [R3] table D gives 5.3, 13.8, 19.2, 25.1. Both agree. Weekly
looks cost less than daily looks. They still cost something, which is why the budget counts N.

Trades needed to detect a true effect of d standard deviations (80% power, one-sided, Bonferroni over K tests a week):

| K | z | d = 0.5 | d = 0.3 | d = 0.2 |
|---|---|---|---|---|
| 1 | 1.64 | 25 | 69 | 155 |
| 3 | 2.13 | 35 | 98 | 220 |
| 5 | 2.33 | 40 | 112 | 251 |

[SIM] agrees with [R3] table C to within one trade. Against the rates in section 2.3, no `long_term` test finishes in
under 36 sessions.

---

## 5. What runs by itself, and what keeps his yes

### 5.1 The split

| Class | Examples | Why |
|---|---|---|
| Always unattended | Read data; run fault checks; compute metrics; tag the day; write the record; write `proposed` rows; compute verdicts for due rows; raise alerts | Routine monitoring; it writes only its own files |
| Unattended, tightening only, shadow only | Set `<strategy>_enabled` false for a shadow strategy that met its pre-set rule (3 losing traded sessions in a row, a default he can change); lower a shadow limit | Safe direction; the review already defines the rule |
| Unattended, shadow step inside the rules | One grid step on an allow-listed shadow key, after every rule in section 4 passes, through ONE writer | SHADOW-DAILY-TUNING reading; needs his yes to Q2 |
| His yes | Any paper setting, one at a time, listed by name; any loosening of a risk limit, cost gate or kill threshold; any change to the evaluation code, a pass rule or a budget number; any code merge; reopening a failed change against the rule; installing the LaunchAgent | CLAUDE.md section 5; SR 11-7; Knight Capital |
| Never | A number from a model used as a value or a verdict; any change to a prod-pinned key | CLAUDE.md sections 3 and 4 |

There is no automatic tightening on paper. On 18 Nov he turned off the loss halts on paper on purpose
(PAPER-LOSS-HALTS-OFF). An automatic pause would reverse that. (V, CLAUDE.md section 4)

**One writer.** Item 30 (the automatic daily shadow applier) is a different build with its own open question, Q2. The
daily review must not add a second writer. The review proposes and runs the rule gate. Item 30's applier, once he
says yes, applies through that gate. Until then the agent sets shadow rows by hand through the wrapper, as today.
CLAUDE.md calls `shadow_auto_promotion` "the ONE mechanism" that writes without a human; item 30 would make two, and the
entry must say so. (V, item 30 brief; CLAUDE.md section 5)

### 5.2 How it runs

| Option | For | Against | Verdict |
|---|---|---|---|
| In-bot nightly gate (the `maybe_run_nightly` idiom) | No install step | Fires at 16:00 on unfinished data. Shares the bot's CPU. The review is a 2,207-line module. The item 30 brief says do not run it in the bot | No |
| LaunchAgent he installs | Own process; `nice 19`; own clock; the pattern exists (`docs/ops/` template, two commands) | An agent cannot install it (the permission classifier); he must run two commands | **Yes** |
| The agent, by hand each evening | Works tonight | Depends on the agent; the morning run does not happen | Until the LaunchAgent is installed |

One plist can carry three calendar times: 16:45 daily, 06:20 daily and Friday 16:50. launchd accepts an array of
intervals. (V) The script decides which job is owed from its clock and its state file. It reuses the rule-loop
runner's guards: a start window, the `tbot.lock` test, a swap check, a 45-minute budget and a switch row. A missing
switch means off.

Silence is a failure. The bot reads `latest.json` at boot and logs a WARNING if it is older than one trading day. The
final pass states in the brief whether the close pass ran. (O)

---

## 6. The build, as items for the evening plan

Sizes: **S** one file, 1 to 3 tests. **M** 2 to 4 files, 5 to 10 tests. **L** extends a large module, 15 or more tests.
(O) Nothing here is built before his go (plan section 5).

| ID | Item | Maps to | Files (new unless noted) | Tests, named after the mistake | Size |
|---|---|---|---|---|---|
| DR-5a | Daily settings snapshot and day-over-day diff; stale-row and undocumented-change checks. Read-only, no hooks. **Do this first: it gives value with no change to any write path** | DR-5 | `src/tbot/research/settings_snapshot.py` | `test_a_stale_settings_row_outranked_a_new_default_and_nobody_saw_it`; `test_a_hand_set_row_left_no_trace`; `test_a_default_changed_in_code_with_an_old_row_on_top_was_called_live` | S |
| DR-5b | The ledger store and its command (`add`, `plan`, `confirm`, `verdict`, `list`); the states; the export | DR-5 | `src/tbot/ops/change_ledger.py`; schema in the module | `test_a_change_was_written_after_the_row`; `test_a_reversal_deleted_the_record`; `test_the_ledger_module_reached_the_order_path` (import closure) | M |
| DR-5c | Hooks in `config_sync._set_rows` and `apply_tuned_row`; the change id in the version-bump reason | DR-5 | `src/tbot/storage/config_sync.py` (edit) | `test_the_ledger_hook_made_config_sync_name_a_config_key`; `test_a_failed_ledger_write_blocked_the_operators_hand_edit` (must not); `test_a_missing_reason_was_accepted_on_the_auto_path`; `test_the_version_bump_reason_named_no_change` | M |
| DR-5d | Seed the ledger from R2's 29 rows, `retro`, with labels and the 8 readings | DR-5 | a one-off loader | `test_the_seed_lost_a_row_or_a_label` | S |
| DR-6a | Windows (1, 5, 20 usable, all), regime tags, fault checks, facts; extend the EOD review, do not rewrite it | DR-6 | `src/tbot/research/eod_review.py` (edit): `DaySample`, `strategy_samples`; new `regime.py` | `test_a_one_day_n_zero_line_said_keep_for_the_fourth_day`; `test_a_blind_feed_day_was_judged`; `test_raw_row_sum_was_read_as_a_result`; `test_two_counters_gave_two_answers_for_one_day` | L |
| DR-6b | The verdict engine and the rule gate (rules 2 to 12), with the proposer and grader as separate modules | DR-6 | `src/tbot/research/change_gate.py`, `change_verdict.py` | `test_a_lenient_row_moved_the_strict_way_and_the_review_kept_it`; `test_a_dial_was_changed_where_another_stage_bound`; `test_a_failed_change_was_made_again_with_no_new_evidence`; `test_a_verdict_was_written_by_the_pass_that_proposed_it`; `test_a_model_graded_a_change`; `test_two_changes_in_one_bundle_were_judged_as_two` | L |
| DR-6c | The day record, the JSON, the one-page brief; the lesson links | DR-6 | `scripts/daily_review.py`; `docs/rules-daily/README.md` (edit) | `test_the_brief_was_longer_than_one_screen`; `test_the_record_wrote_a_number_a_model_made` | M |
| DR-6d | The Friday pass: budget, proposals, weekly look-back | DR-6 | same script | `test_a_daily_look_spent_the_weekly_budget`; `test_a_reversal_did_not_spend_a_slot` | M |
| DR-7 | The runner: clock and state logic, guards, `latest.json`, the silence warning, the plist template, a CLAUDE.md entry, a boot line, a switch row `daily_review_enabled` with a prod pin and a rollback row | DR-7 | `scripts/daily_review.py`; `docs/ops/ai.wybe.tbot.daily-review.plist.template`; `src/tbot/config.py`; `src/tbot/app.py` (boot line) | `test_the_runner_ran_at_the_wrong_time_after_a_sleep_wake`; `test_the_runner_read_a_day_before_the_book_was_final`; `test_a_missing_review_was_silent`; `test_the_review_wrote_a_setting_it_may_not` | M; his action: two commands |
| DR-9 | Lessons tagged by key, strategy and change; the record lists open `fix-proposed` lessons that match a changed key. A CLAUDE.md line to read the newest brief at session start | new (R1 G10) | `.claude/skills/aar-loop/scripts/append_lesson.py` (edit); `CLAUDE.md` | `test_a_lesson_named_no_key_so_the_review_could_not_show_it` | S |
| DR-10 | Record `variants_examined` in the ledger; show the "lucky best" bar beside every best-of | new (R3) | ledger, review | `test_a_best_of_n_was_shown_without_n` | S |
| DR-11 | A dated CLAUDE.md entry for each new automatic behaviour, and the SHADOW-DAILY-TUNING amendment if D1 says yes | convention | `CLAUDE.md` | the wording pin, as in `test_evening_18_nov_claude_md_entries.py` | S |

Suggested order: DR-5a, DR-5b, DR-5c, DR-5d, then DR-6a, DR-6b, DR-6c, DR-7, then DR-6d, DR-9, DR-10, DR-11. DR-5a
and DR-5b alone would have caught the stale rows, the empty change record and the wrong-way row. (I)

**Risks.**

| Risk | Handling |
|---|---|
| The `config_sync` hook breaks the settings write path on the live host | Tests first; review; verifier; one full suite; a hand-path ledger failure warns and continues (never blocks him) |
| The review adds more output that nobody reads | The one-page brief; repeat faults first; a length test |
| False confidence: "confirmed" after many variants | N in every row; Bonferroni z; the two-tag rule; the floors |
| Daily bumps starve the windows (item 30 M3) | Weekly steps; the change id in the bump reason so readers can tell writers apart |
| A second automatic writer | One writer; D4 |
| The runner dirties the live tree and blocks `--ff-only` | It writes the data dir; the agent copies in the docs commit (D3) |
| My regime thresholds are untested | Register before the first verdict; log the rule version; treat tags as labels, not evidence |
| CPU load near the open | `nice 19`; the 06:20 start window ends at 08:30; the swap guard |

### 6.1 Decisions for him, with the go

| # | Decision | My advice (O) |
|---|---|---|
| D1 | Parameter steps at most weekly (budget 1 per strategy, 3 in all), instead of daily. This narrows SHADOW-DAILY-TUNING and "just do it" | Yes. Daily review and daily fault fixes stay |
| D2 | Run C (close pass, final pass, Friday pass), or B only | C. B only if he wants one job |
| D3 | The runner writes the data dir and the agent copies into the repo, or the runner commits to its own worktree and branch | The first: simple, no new git risk |
| D4 | One writer: the review proposes; item 30's applier applies after Q2 | Yes |
| D5 | A failed-change override is a note for a hand edit and a refusal for the automatic path | Yes |
| D6 | A change that stays `insufficient` at three times its check date: a shadow step is reverted by the next Friday pass; a paper change is listed for his yes | Yes |
| D7 | Install the LaunchAgent (two commands) | Yes, after DR-7 is verified |

---

## 7. What it cannot do

| Limit | Evidence | Label |
|---|---|---|
| It cannot tune by profit on current samples. `long_term` has 25 lots in 13 sessions. One test for an edge of 0.2 per trade needs about 155 trades, about 82 sessions | Section 2.3 | I [R2], [SIM] |
| Shadow strategies have almost no own trades: 0 graded in 14 sessions; `macd_rsi` 3 rows in 20 sessions | [R1], [R2] | M |
| It finds faults well and parameters badly. Most of the 14 gaps of 19 Nov are faults or code items, not parameters | `docs/rules-daily/2026-11-19.md` | M [V] |
| It creates no edge. The repo's own research gives `long_term` about 5% credence and finds random entries lose | CLAUDE.md section 4 | M |
| Only 6 to 10 of the last 20 sessions had a working feed. A 20-session window is really a 6- to 10-session window | [R2] section 2.1 | I |
| What-if grades are provisional (carried copies; 14.2% flip). Every what-if verdict inherits that until N22 is fixed | [R2], `LESSONS.md` | M |
| Verdicts are regime-bound. 19 and 20 Nov were two one-way down days. The same-day rule's +$419 on 20 Nov is not evidence | [R2] section 6 | M |
| It cannot stop a human making a bad change. It records, warns and checks later | Rule 8 | design |
| It cannot check his words. 8 of 29 changes rest on a reading | [R2] R11 | M |
| A process of this kind can itself overfit: every rule and threshold here is a trial | [R3] | I |

On most weeks the Friday pass will report "insufficient" and propose nothing. That is a correct result. (O)

---

## 8. Not verified, and checks made

### 8.1 Checks I made on the inputs

| Input claim | Check | Result |
|---|---|---|
| 25 lots, 17 wins, +$1,389.67 since 4 Nov | `trade_postmortem`, read-only | Same (V) |
| The per-day sums in R2 section 2.2 | Summed the rows by date | Same, including 12 Nov +$884.60 and 19 Nov -$97.91 |
| 7 stops, -$1,470.91, average -25.7%, 106% of net | Recomputed from the 7 lots and the 7 stop values | Same. (One more loser, -$20.13 on 19 Nov, is not a stop) |
| Ten daily looks give about 19% false alarms | Own simulation, 20,000 runs | 19.4% |
| Sample sizes in [R3] table C | Recomputed | Same to within one trade |
| `retire_rule` is text only; `Change` is shadow-only; `_upsert` keeps only the latest; the bump reason has no key | Read `eod_review.py` and `config_sync.py` | Same |
| The 19 Nov `changes` block was `[]` | Read `docs/research/eod/2026-11-19.md` | Same |
| Only two LaunchAgents exist for this project; the restart is at 06:00 | `ls ~/Library/LaunchAgents`; the plist | Same |
| launchd runs missed calendar times on wake and coalesces them; one plist may hold an array of intervals | `man launchd.plist` | Same |
| LESSONS.md: 7 entries, 5 `fix-proposed` | Read the file | Same |

### 8.2 Not verified

1. What triggers the write of a session's last book snapshots. One case (19 Nov, 75 minutes after the restart). Step F1
   handles this by testing the data, and the 08:30 fallback runs anyway. (M, [R1])
2. Whether the 06:00 restart runs on weekends. Some weekend log lines exist (24 and 25 Oct, 31 Oct, 1 Nov, 7 Nov), but
   not for every weekend. The Friday-evening step relies only on the Monday 06:00 restart, and `live_at` comes from
   the boot, not from the clock.
3. Whether `config_cache.json` equals the settings table at boot. The EOD review reads the cache. The settings diff
   (F2) should read the boot's own effective values if the code can return them; I did not find a function that returns
   them for all keys.
4. Whether a recorded refusal row holds the number each dial tests (the no-op check). It does for the drive's
   confidence. For RSI and ADX I did not check.
5. R2's counts of independent what-if windows and the 20-session usable-session count. R2's counter keeps degraded
   minutes; the script's does not. I did not re-run `independent_rows`. The usable-session figures (10 and 6 of 20)
   use chain % as a stand-in for the review's usable minutes.
6. All regime thresholds, the budget numbers, the cooling-off lengths and the "new evidence" size are mine. No source
   gives them. [R3] says so for cooling-off.
7. The Strategy Lab, the LLM boards and the council. I did not read them. The design keeps models out of v1.
8. [R3]'s claims from abstracts and secondary text (tagged [A] and [S] there). I rely on them only for direction
   (shrink, hysteresis, budgets), not for numbers. The numbers I use are my own simulation.
9. That a `config_sync` hook can be added without a path to the order module. The design says it can, and a test
   would prove it; I did not build or run it.
10. The time of day when the Mac is awake. The host slept through 6 of 10 sessions in October (memory note). The
    process reports a sleeping host as a fault; it cannot prevent it.

Not claimed: any edge; that these thresholds are right; that the weekly cadence is better than the daily one he asked
for. It is the better-supported reading of the evidence, and the choice is his (D1).
