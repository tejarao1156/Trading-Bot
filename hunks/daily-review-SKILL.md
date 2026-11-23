---
name: daily-review
description: Run the end-of-day review of every strategy and change the shadow rules. Use when the operator says "run the checks", "end of day", "daily review", "review today" or asks at the end of a trading day what worked and what to change.
---

# Daily review ("run the checks")

The operator starts this himself at the end of a trading day (his words, 21 Nov 2026, 19:42:31 ET: "end of the day i will ask it
run the checks you have to run it"). There is no startup job. These are two commands, run from the repository root outside market hours.

1. Read `docs/rules-daily/README.md` in full, especially "How it is started, and the rules decided on 21 Nov 2026" and "Procedure".
   Its rules win over anything here. Read `CLAUDE.md` sections 4 and 5 (paper changes need his word, one setting at a time;
   SHADOW-DAILY-TUNING; the daily review entry).
2. Run the review: `./.venv/bin/python scripts/daily_rule_review.py` (add `--date YYYY-MM-DD` for a named session).
   - It reads the last 10 trading days of every strategy and every change in the change ledger first, then judges the day.
   - If it prints `day not final: <why>`, stop: nothing was judged, a marker was written, and the NEXT run finishes that day first.
   - It writes `<data_dir>/rules-daily/<date>.md` and `.json` and the ledger `<data_dir>/change_ledger.jsonl`. It never writes a setting.
3. Read the day file. For each shadow strategy it says what refused it, and either one proposed step (a ledger row, `proposed`) or
   "no step" with every reason. A condition with **no dial** is reported as "no lever": do not invent a step for it. Never type a
   value: you cannot, and the applier would refuse it.
4. For each proposed step: `./.venv/bin/python scripts/apply_shadow_step.py <change id> --dry-run`, then the same without `--dry-run`.
   This is the ONE applier. It takes a change id and no value. It refuses a prod profile, a paper or denied key, a `*_mode` or
   `*_enabled` key, a strategy whose mode is not `shadow`, and a stale proposal. The row takes effect at the next start of the bot.
   Never switch a shadow strategy off (his 19:44:20 words: "Not stopping it").
5. List every proposed PAPER (`long_term`) change by name for his one-word yes. Never apply one, never write one as a ledger row.
   The rows he holds (20, 46, 49, Q12, VIX, 52) are not proposed again until he raises them.
6. Copy the record into the repo, and commit and push with the night's docs only when he says so:
   `./.venv/bin/python scripts/daily_rule_review.py --export-to docs/rules-daily` (copies the day files and `ledger.jsonl`).
7. Read the clock with `date` for every time you write. Report what was run, what was proposed and applied, what has no lever, and
   what needs his yes. Say what you could not verify.
