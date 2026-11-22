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
   and on Friday the same run also looks back over the week. If the day's data is not yet complete (the last option-book snapshots
   reach disk at the next restart until the build makes the bot write them at the close), the run says "day not final" and
   finishes the next morning. It never judges a part day.
2. **Look back 10 trading days first** (19:23:24): before any change, read the last 10 trading days of trades of every strategy AND
   every change made in that window (the change ledger, and the earlier `docs/rules-daily/<date>.md` files).
3. **Never repeat a change that did not work** (19:23:24): "if you made a change a couple of days back ... which didn't work, you
   shouldn't be writing the same thing ... go with a different one". A step tried and failed in the last 10 days is not proposed
   again; propose a different step, or no change with the reason.
4. **A shadow strategy with no trade gets a looser rule** (19:40:04): "every day check if traded or not if not change rules". For
   each shadow strategy (`opening_drive`, `macd_rsi`, `signal_desk`): no practice trade that day -> loosen one rule one step,
   starting with the condition that refused most of that day's signals (from the refusal records), never a failed step from the
   last 10 days, every setting inside its allowed range (`config_table.BOUNDS`); still no trade the next day -> keep that change,
   mark it "did not work", and loosen a DIFFERENT rule; once it trades -> judge its last 10 days and loosen, tighten or keep.
5. **One writer** (line 7): the review proposes and writes a change-log row BEFORE the change (reason, expected effect, check,
   rollback); then the change is applied with `config_sync --set` (dry run first). Shadow settings only.
6. **A shadow strategy is never switched off** (19:44:20): "update the parameters and rerun it again. Not stopping it." Three losing days in a
   row is a report line AND a trigger to change its parameters (a step aimed at the losses, never a failed step from the last 10 days).
7. **Paper is never changed by the review**: each proposed paper (`long_term`) change is listed by name for his one-word yes (CLAUDE.md
   section 5). Held by him, do not propose again until he raises them: rows 20, 46, 49, Q12, VIX, row 52.
8. **Where the record goes** (line 6): the run's files go to the data folder; the day's file `docs/rules-daily/<date>.md` and the
   change log are copied into this folder, committed, and pushed with the night's docs.

Not claimed: that looser rules give good trades. Practice trades from looser rules are judged by their 10-day results.

## Procedure (every trading day, after 16:05 ET)

1. Review every strategy for the day: `long_term` (paper), `opening_drive`, `macd_rsi`, `signal_desk` (shadow), and
   the what-if rows. Read-only: the ledger with `mode=ro` and `PRAGMA query_only=ON`, the API with GET only.
2. Write down every gap, with its cause traced in the data.
3. Decide the rule changes:
   - Shadow settings rows: changed under CLAUDE.md section 5, SHADOW-DAILY-TUNING (one step, allow-listed keys only,
     the direction read from the code).
   - Paper settings rows: CLAUDE.md section 5 says "Every paper change needs his word, one setting at a time". Each
     proposed paper change is listed by name for his yes. It is applied only after that yes.
   - Changes that need code: they go into that night's plan and through the normal build gates.
4. Apply the settings rows with `python -m tbot.storage.config_sync --set` (dry run first). They take effect at the
   next restart.
5. Write the day's file (template below) and commit it with the day's docs.
6. The next day's file first checks what happened after each earlier change.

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
