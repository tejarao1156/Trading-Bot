---
name: daily-review
description: Run the end-of-day review of every strategy and change the shadow rules. Use when the operator says "run the checks", "end of day", "daily review", "review today" or asks at the end of a trading day what worked and what to change.
---

# Daily review ("run the checks")

The operator starts this himself at the end of a trading day (his words, 21 Nov 2026, 19:42:31 ET: "end of the day i will ask it
run the checks you have to run it"). There is no startup job. These are two commands, run from the repository root outside market hours.

1. Read `docs/rules-daily/README.md` in full, especially "How it is started, and the rules decided on 21 Nov 2026" and "Procedure".
   Its rules win over anything here. Read `CLAUDE.md` sections 4 and 5 (paper changes need his word, one setting at a time;
   SHADOW-DAILY-TUNING; the daily review entries, including the money verdict and the profit lock of 22 Nov 2026).
2. Run the review: `./.venv/bin/python scripts/daily_rule_review.py` (add `--date YYYY-MM-DD` for a named session).
   - It reads the last 10 trading days of every strategy and every change in the change ledger first, then judges the day.
   - If it prints `day not final: <why>`, stop: nothing was judged, a marker was written, and the NEXT run finishes that day first.
   - It writes `<data_dir>/rules-daily/<date>.md` and `.json` and the ledger `<data_dir>/change_ledger.jsonl`. It never writes a setting.
3. Read the day file. For each shadow strategy it says what refused it, and either one proposed step (a ledger row, `proposed`) or
   "no step" with every reason. A condition with **no dial** is reported as "no lever": do not invent a step for it. Never type a
   value: you cannot, and the applier would refuse it.
   - **Money (his words, 22 Nov 2026, 11:55:47 ET: "if a rule is working and making money never mess it").** Read section 1b (the
     money of the last 10 sessions, with its basis, "before fees", n and the noise label) and the "Profit lock" line of each
     strategy in section 3. A strategy in profit over the clean sessions of its last 10 (the file says how many) gets no step after
     three losing sessions: on every basis that has data (own, what-if) the net is above zero, in the independent windows and in the raw
     rows. The file says so and still names the losses. Do not step it by hand. By default the lock does not stop the loosening of a
     no-trade day. Section 1 (blended) and section 1b (money) can disagree in sign: the file says so; the money is the one that counts.
   - **A step that lost money.** Section 2 shows two verdicts for a loosening: the first (`worked` or `no_effect`: did it trade?)
     and the money verdict (`money_ok` or `money_lost`, written once when its window of 5 clean sessions, or the next change of the
     same strategy, closes; `money_lost` = a net below zero AND worse per trade than before it). A `money_lost` step blocks its key and its direction for the 10 sessions of the look-back; the
     review tries a different step. The review never undoes a step: show the rollback line the file gives and leave the decision to him.
   - Say what a figure is. Every money figure is modelled and before fees. Under 10 trades is "noisy", under 30 "still noisy". A
     money verdict is a hypothesis, not a finding. Own and what-if rows are never added together; the desk's mirror rows are not counted.
4. For each proposed step: `./.venv/bin/python scripts/apply_shadow_step.py <change id> --dry-run`, then the same without `--dry-run`.
   This is the ONE applier. It takes a change id and no value. It refuses a prod profile, a paper or denied key, a `*_mode` or
   `*_enabled` key, a strategy whose mode is not `shadow`, and a stale proposal. The row takes effect at the next start of the bot.
   Never switch a shadow strategy off (his 19:44:20 words: "Not stopping it").
5. List every proposed PAPER (`long_term`) change by name for his one-word yes. Never apply one, never write one as a ledger row.
   The rows he holds (20, 46, 49, Q12, VIX, 52) are not proposed again until he raises them.
6. Copy the record into the repo, and commit and push with the night's docs only when he says so:
   `./.venv/bin/python scripts/daily_rule_review.py --export-to docs/rules-daily` (copies the day files and `ledger.jsonl`).
7. Read the clock with `date` for every time you write. Report what was run, what was proposed and applied, what has no lever, which
   strategy the profit lock left alone, which step was `money_lost`, and what needs his yes. Say what you could not verify.
