# Daily rule review

One file per trading day: `docs/rules-daily/<YYYY-MM-DD>.md`, written after that day's close.

The operator's words, 20 Nov 2026, 13:43:45 ET: "1. i want you to look at all the stratgies how it perfirmed
yuesterday and make necessary enhancements to the rules 2. next you have to storage in the repo on what all gaps you
found for that day and why did you take that rule what happends. it need to happen daily"

## How it is started, and the rules decided on 21 Nov 2026 (read this first)

**Started by the operator, not by a timer.** His words, 21 Nov 2026, 19:42:31 ET: "end of the day i will ask it run the checks you
have to run it. store all rules in this git and pish it so that it oicks up when i sa yso". So: at the end of a trading day he asks
("run the checks"); the session that hears it runs this procedure. No startup job is installed for it. These rules live in this
file and in `.claude/skills/daily-review/SKILL.md`, committed and pushed, so any session can pick them up.

His decisions of 21 Nov 2026 (times ET, from the transcript; the record is in `docs/BUILD-STATUS.md`):

1. **Once a day, after the close** (19:23:24 and 19:32:37): one run after the close (about 17:15 ET; about 13:45 on a 13:00 close),
   and on Friday the same run also looks back over the week. The run judges a day only when it is FINAL, tested from data, never
   from a clock: after that day's close plus 30 minutes (from the exchange calendar), an in-session book snapshot in the last 5
   minutes of the session, no due prediction row still ungraded, every table readable. Otherwise it says "day not final", writes a
   marker, judges nothing and proposes nothing; **the NEXT "run the checks" finishes the marked day first** (there is no startup job
   to retry it by itself). From 06:15 ET of the next trading day a missing tail is a data gap that waiting cannot fix: the day is
   judged and the gap is said. It never judges a part day.
   **Correction of 21 Nov 2026 (measured).** This rule and `nightly.py` said the recorder writes a session's last snapshots "only
   at the next restart". That is false: every in-session snapshot is written as its own part file 9 to 66 seconds after its stamp
   (the last book file of 20 Nov: 15:44 to 15:58, written at their own cycle), and every reader reads part files. Only the
   COMPACTION of parts into one `book-*` file waits for a restart. Cycles after the close keep recording and write NEW parts
   stamped at the close (21:00:00.xxx UTC): those are never evidence that the session's tail is on disk. So no flush at the close is
   built; the day-final test above reads the data instead.
2. **Look back 10 trading days first** (19:23:24): before any change, read the last 10 trading days of trades of every strategy AND
   every change made in that window (the change ledger, and the earlier `docs/rules-daily/<date>.md` files).
3. **Never repeat a change that did not work** (19:23:24): "if you made a change a couple of days back ... which didn't work, you
   shouldn't be writing the same thing ... go with a different one". A step tried and failed in the last 10 days is not proposed
   again; propose a different step, or no change with the reason. The block lasts those 10 sessions, counted from the day the step
   was judged: it does not last for ever. A key whose live step is not judged yet is not stepped again; a DIFFERENT key may be.
4. **A shadow strategy with no trade gets a looser rule** (19:40:04): "every day check if traded or not if not change rules". For
   each shadow strategy (`opening_drive`, `macd_rsi`, `signal_desk`): no practice trade that day -> loosen one rule one step,
   starting with the condition that refused most of that day's signals (from the refusal records), never a failed step from the
   last 10 days, every setting inside its allowed range (`config_table.BOUNDS`); still no trade the next day -> keep that change,
   mark it "did not work", and loosen a DIFFERENT rule; once it trades -> judge its last 10 days and loosen, tighten or keep.
   *A step is live from the FIRST start of the bot after it was applied, not from the time the review ran and not from the bot's latest
   start. The bot writes a durable record of each start (the first `capability_event` row of a process says `process start;`), and the
   review reads it, so a later restart, a day that was not final, an evening with no run, a run made on a Saturday or a gap of many
   sessions do not move the stamp. With no such row the review says so and falls back to the next scheduled 06:00 ET restart of a trading
   day (or the lock file's time when that is earlier): an assumption, written in the event. Its first judged session is the first full
   session after that start; a step whose first session is older than the 10-session window is `expired`, not judged.*
   *How the code reads it (`tbot.research.rule_review`, 21 Nov 2026):*
   - **A practice trade** is a graded `shadow_prediction` row of the strategy that was risk-allowed ("own"). For the drive and the
     desk, whose own rows cannot exist while the act bar stands (0 own rows in the 10 sessions 9 to 20 Nov), a graded what-if row
     counts too, LABELLED "what-if" and counted by independent windows, never by raw rows. For the desk these are its
     `<tag>_below_bar` rows (DESK-SHADOW-BAR). For `macd_rsi` a what-if row is not its trade.
   - **One step a day for a strategy.** A strategy that already has a step applied for this day gets no second one (a run made the next
     morning for the day before adds nothing); a different rule is loosened the next day.
   - **The step** is one grid step of one key from `eod_review.next_value`: 2% of the key's BOUNDS range, at most 10% of the value, in
     the direction `LOOSER_SIGN` gives (read from the code that uses the key). Conditions are walked most-refusing first. A condition
     with **no shadow dial is reported as "no lever", never replaced by an unrelated dial** (the confidence gate, the act bar, the cost
     gate and the MACD turn rule have no shadow dial; they are on the deny list because they also guard paper). Those lines go to
     "needs code, or your word".
   - A key is skipped, with the reason, when it has no room (at its bound), when the same key in the same direction was tried and did
     not work in the last 10 sessions, when a live step of that key is not judged yet, when the strategy has a change written but not
     yet live (no second step on that strategy until a boot has read it), or when a step could turn none of the day's bars into a
     signal. The desk's "no view, reason not recorded" has no dial (an unknown is not the rule saying no).
   - **A day with no practice trade loosens; it never tightens.** The step aimed at the losses (rule 6) is only for the day a strategy
     TRADES and that day completes or extends a losing streak of its last three traded sessions. A day that traded and has no such
     streak is a "keep". *Not built, said plainly:* a loosen step on a day that traded (his words say "loosens, tightens or keeps"; his
     rules do not say which dial, or on what evidence, so the code keeps).
   - **This review never reverses a change he decided by name, for ever; the 18 Nov lenient trial rows get the normal 10-session
     window** (21 Nov 2026 with the build; the split is the coordinator's reading of 22 Nov, built as option B, **for the operator to
     confirm in the morning**; one constant, `rule_review.TRIAL_ROWS_PROTECTED_FOR_EVER`, puts everything back to "for ever").
     *For ever:* his 44.3 of 21 Nov 19:00:26 ET (his line 12: "Okay, I approve 1. ... Okay, you can do it."), and any later change he makes
     by hand (a `hand` row: a change the settings record shows with no ledger row of its own). From 44.3 the only looser step is 45.0,
     which would undo his change: it is never taken. *The 10-session window:* the 18 Nov 14:19 ET rows and the 19 Nov 06:17 ET rows
     (the bot set them under his 14:18 ET words "and just try making the rules more lenient so that it trades will know which is good
     and which is bad, right?" and "every day at the end of the day we'll make sure that we tune it", so they are meant to be tuned
     daily) and shadow auto-promotion's writes. The LATEST protected change of a key decides, and only the OPPOSITE of its direction is
     blocked. A value standing in `ACKNOWLEDGED_SHADOW_ROWS` with a dated reason and NO ledger row at all is also treated as his decision
     (both directions blocked); a key that has any ledger row never falls back to it. A rollback he runs by hand (a step's own
     `rollback` line) is read from the settings record the next run: a `hand` row is written (so the direction he turned away from is
     blocked for ever), and the step is marked `reversed` (a failed step for its 10 sessions).
   - **Verdicts (the first verdict: did it trade?):** a loosening is `worked` if the strategy traded on the first full session after the
     step went live, else `no_effect` ("did not work"); a tightening is `worse` if the net per independent trade after it is below the
     net before it. **A verdict is written once**, with its session, and kept: a later run never writes a second one. A session that was degraded (an outage, most of
     its minutes in a degraded window, or all of the strategy's rows dropped as degraded) is not a "no trade" day: the step waits for the
     first full session. A change whose first session is older than the 10-session window is `expired`: not judged again. A tighten
     verdict shows its n before and after and a noise label (`eod_review.noise_label`: "noisy" under 10, "still noisy" under 30); a loosen
     verdict shows the session it was judged on and whether the strategy's practice trade was its own or a what-if row (it has no n: it
     asks one question, "did it trade"). A change that is written but not live is never judged.
   - **The second verdict: did the trades after it lose money? (22 Nov 2026).** His words, 22 Nov 2026, 11:55:47 ET: "you can check how
     market performed if that st=rategy is working or not if working good else if not worked and you already made that change and it
     didnt work you can try in a diffeent way. and if a rule is working and making money never mess it." A loosening that is `worked`
     also gets a money verdict, written ONCE, when its money window closes: after `MONEY_WINDOW_SESSIONS` (5) clean sessions from its
     first session, or sooner, when the next change of the same strategy is in force. A degraded session is skipped and not counted. Until
     the window closes the verdict is `pending`: nothing is written. The words are `money_ok` and `money_lost` (a `verdict` event with a
     new word; the first verdict is never rewritten, and the code of before this change skips the new word). **`money_lost` = the trades
     after the step lost money (net below zero) AND did worse per trade than the trades before it, or nothing is before it.** Strictly
     worse: after exactly $0.00, after a smaller loss per trade than before, or after an EQUAL loss per trade, it is `money_ok`. "Before" =
     the clean sessions of the look-back before the step. If the look-back holds no clean session before the step, "before" is unknown, not
     "no trade": `insufficient`. No trade on the money basis: `insufficient`, nothing written, no key held. A step whose first session is older than the 10-session look-back: `expired`, no block. **A row with no money
     event is never read as `money_ok`.** A `money_lost` step blocks its key and its direction for the 10 sessions of the look-back
     (counted from the last session of its window); the review then tries a different step, and it shows the step's rollback line. **The
     review never undoes a step: undoing it is his decision.** While a money window is `pending`, only a second LOOSER step on that key
     waits; the tighter direction stays free, so rule 6 can tighten what the step just loosened. A tighten verdict (`worse`) reads the same
     money sample.
   - **The money sample.** It is a second record (`DayPractice.money`), not `DayPractice.n` and `.net` (those answer "did it trade", and
     they count the desk's mirror rows, the drive's experiment arms and rows graded by the old window, and they blend own and what-if
     rows). The money sample: graded rows outside degraded windows; own rows and what-if rows are **never added together**, and **both
     are always shown** (a verdict reads one basis: own if there is any own trade, else what-if for the drive and the desk; one own trade
     does not hide the what-if windows); the desk's `_inverted` mirror rows are the opposite bet and are shown apart, never counted; the
     drive's experiment arms and rich-lifted rows are left out by name; rows with `graded_before_hold_ended` (the old grading window,
     LEARN-5) are cut FIRST, then the independent windows are swept, and the rows cut are counted ("N row(s) graded by the old rule left
     out"); a what-if row is never a `macd_rsi` trade. Every figure says its basis, "before fees" (no modelled row holds a fee), n
     (independent windows), the raw counted rows and their sum beside it, the noise label, how many CLEAN sessions of the last 10 it
     reads, and what was left out. Under 10 trades is "noisy", under 30 "still noisy". One regime, modelled dollars: a money verdict is a
     hypothesis, not a finding. The sweep is fragile (one early row moves a day by hundreds of dollars): read the raw rows beside it.
5. **One writer** (line 7): the review proposes and writes a change-log row BEFORE the change (reason, expected effect, check,
   rollback); then the change is applied with `config_sync --set` (dry run first). Shadow settings only.
6. **A shadow strategy is never switched off** (19:44:20): "update the parameters and rerun it again. Not stopping it." Three losing days in a
   row (read on the money sample, the same rows as the lock) is a report line AND a trigger to change its parameters (a step aimed at the losses, never a failed step from the last 10 days,
   never a key whose step is not judged yet). It fires on the day the third losing traded session is completed, not on later no-trade days.
   The code has no `off` action and no `<strategy>_enabled` key on the allow-list (removed 21 Nov 2026; before it, the review
   switched a strategy off after three losing sessions). Promotion to paper stays blocked while daily tuning runs (the operator's
   plan line 68: a strategy whose settings change every day cannot show 30 trades over 5 days on one version); the 10-day look-back
   reads trades across versions with each change marked from the ledger.
   **The profit lock (22 Nov 2026, amends this rule; his 11:55:47 ET words: "if a rule is working and making money never mess it").**
   A strategy in profit over the clean sessions of its last 10 gets NO step after three losing traded sessions. In profit = **on every
   basis that has data** (own, what-if), at least one independent trade and a net above zero, in the independent windows AND in the raw
   counted rows (net exactly $0.00 is not in profit; a basis with no trade neither locks nor unlocks; a degraded session is skipped, and
   the day file says how many clean sessions it read; an unknown money sample, or no clean session, is no lock). It has no floor: one
   clean session with a net of $0.01 locks. The three losing sessions stay a report line: the day file names them and the profit. "Not stopping it" stands:
   the lock does not stop a strategy, it leaves its rules alone. By default the lock stops only this step. The constant
   `PROFIT_LOCK_COVERS_LOOSEN` (False) would also stop the loosening of a no-trade day (rule 4): it is False because `macd_rsi` trades
   about once in ten sessions, and one lucky winner would stop its loosening for good. The day file and the JSON show the lock for every
   strategy, with its figures. The older report `scripts/eod_review.py` prints its own tighten line after any losing day and does not know
   the lock: this review decides.
7. **Paper is never changed by the review**: each proposed paper (`long_term`) change is listed by name for his one-word yes (CLAUDE.md
   section 5). Held by him, do not propose again until he raises them: rows 20, 46, 49, Q12, VIX, row 52.
8. **Where the record goes** (line 6): the run's files go to the data folder; the day's file `docs/rules-daily/<date>.md` and the
   change log are copied into this folder, committed, and pushed with the night's docs.

Not claimed: that looser rules give good trades. Practice trades from looser rules are judged by their 10-day results.

## Procedure ("run the checks": the session runs these, after the close)

The session that hears "run the checks" runs, from the repository root, at `nice 19`, outside market hours (the scripts refuse from 09:20 ET
to five minutes after that day's own close, from the exchange calendar):

1. `./.venv/bin/python scripts/daily_rule_review.py` (add `--date YYYY-MM-DD` for a named session). It reads the ledger `mode=ro`, the
   option book, the bar record and the log. It writes only the data folder: `<data_dir>/rules-daily/<date>.md` and `.json`, and the
   change ledger `<data_dir>/change_ledger.jsonl` (the change row BEFORE any change, the verdicts, the boot check of earlier rows). It
   **never writes a setting**. If the day is not final it says so and writes a marker; run it again later.
2. Read the day file. For each `proposed` step the file names, look at it first:
   `./.venv/bin/python scripts/apply_shadow_step.py <change id> --dry-run`, then without `--dry-run`. This is the ONE applier (his line 7: "a").
   It takes a change ID and no value: it recomputes the value, refuses a prod profile, a real-money credential, a paper or denied key, a
   `*_mode` or `*_enabled` key, a strategy whose mode is not `shadow` (read fresh from the table), and a stale proposal, and it runs
   `config_sync --set` (dry run first). The row takes effect at the next start of the bot (the 06:00 restart), never mid-session.
   The day file also shows the money of the last 10 sessions (section 1b), the money verdict of each step (section 2, with the rollback
   line of a `money_lost` step: his decision, never run by the review) and the profit lock of each strategy (section 3).
3. Paper (`long_term`) changes are listed in section 5 of the day file for his one-word yes, one setting at a time. The review never
   applies one, and never writes one as a ledger row. The rows he holds (20, 46, 49, Q12, VIX, 52) are not proposed again until he raises them.
4. Copy the files into the repo when he says so: `./.venv/bin/python scripts/daily_rule_review.py --export-to docs/rules-daily` (it
   copies the day files and `ledger.jsonl`), then commit and push with the night's docs.
5. On a Friday (or the last session of a week by the exchange calendar) the same run adds the week.
6. The next run's section 2 checks what happened after each earlier change.

What each part does and why is in `docs/audit/research/w3-daily-review-process-2026-11-21.md` (local) and the CLAUDE.md entry "The daily review
process" (section 5).

## Template

```
# Rule review, <weekday> <date>

Written <time> ET. Data: <what was read>.

## 1. What happened (per strategy)
| Strategy | Trades or what-if rows | Wins / losses | Net | Note |

## 1b. What worked
| # | What worked | Why (traced) | Keep doing |

## 2. Gaps found
| # | Gap | Cause (traced) | Evidence |

## 3. Rule changes
| # | Strategy | Key | Old -> new | Why | Evidence (n, label) | Expected effect | Rollback | Status |
Status: applied <time> / waiting for his word / shadow first / not changed (reason).

## 4. Changes that need code (into tonight's plan)

## 5. What happened after earlier changes
| Change (date) | What was expected | What happened | Keep / undo |

## 6. Not claimed
```

Labels: M measured, I inferred, O opinion (with a credence). Under 30 independent observations a figure is
"insufficient"; under 10 it is "noisy" (CLAUDE.md section 5). No change here claims an edge unless it was measured.
