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
   - **Every trade and why no trade (his words, 22 Nov 2026: 14:02:51 "... decrease wrong trades yyou look at previous trades and chanegs adn
     do based on it. main goal it to make it better"; 14:04:48 "yes, if no trades it have to look why no trades and try enhcing how and better
     we can do"; 14:07:37 "all the trades have to be looked by every day eod"; 14:07:58 "this rule applies to all stargtegies").** Read section 1c
     (the trade book: a card for every paper lot and every practice window of all four strategies, paper AFTER fees, practice BEFORE fees,
     one sentence of what the recorded prices show went right or wrong) and, for each strategy, the block "Why no trade (or why few)":
     what refused it, the nearest miss, the data gaps. A no-trade day is stepped only when the refusing rule has a dial with room and at
     least one recorded near-miss that the step would let through (reach >= 1); never step for a data refusal, a re-fire block or a data gap.
   - **The fixed split list (S1 to S9).** Each strategy's section 3 prints every split with its n, sessions, means, t and first failed
     condition, and "K = n splits tested". A step from the list needs 5 independent windows on 3 sessions a side, t >= 2.0, the sign held with
     any one session removed and in both halves; the first pass of the fixed order wins, one step a day. Say that a step is a hypothesis, "better"
     is fewer wrong trades on the recorded evidence and not more money, and the constants were set by a simulation of noise.
   - **Frozen for promotion.** A frozen strategy gets no step (the file says "frozen for promotion"); its progress toward the bar (30 trades, 5
     days, 80% wins, an average of $0 or better) is in every strategy's block, and "FREEZE BROKEN" means its parameter version moved. Only
     `./.venv/bin/python scripts/review_freeze.py freeze <strategy> --words "<his words>"` (dry run, then `--apply`) writes the freeze, and only
     when he says so. Never write the freeze file by hand. List `shadow_auto_promotion_enabled` false for his one-row yes (frozen or not, since 23 Nov 2026: it is put to him as a proposal; nothing changes it without his word).
4. **Propose the day's list and stop** (his words, Sun 22 Nov 2026, 23:40:52 ET: "dont make any changes doreclty tell me what changes
   you are planning to make once i apoiorve go ahead"). Show him every proposed step (change id, key, old -> new, reason, rollback),
   every paper proposal (step 5), any freeze item, and, as a proposal, the row `shadow_auto_promotion_enabled` false (shadow
   auto-promotion writes a shadow value with no human step). Apply NOTHING before his go-ahead for that list. He records it himself, in
   his own terminal: `./.venv/bin/python scripts/approve_shadow_steps.py <change id> ... --words "<his words>"` (it needs a terminal
   and his typed confirmation; never run it for him). Only after that, for each approved step:
   `./.venv/bin/python scripts/apply_shadow_step.py <change id> --dry-run`, then the same without `--dry-run`. This is the ONE
   applier. It takes a change id and no value. It refuses a row with no approval of his, a prod profile, a paper or denied key, a
   `*_mode` or `*_enabled` key, a strategy whose mode is not `shadow`, and a stale proposal. The row takes effect at the next start of
   the bot. Never switch a shadow strategy off (his 19:44:20 words: "Not stopping it"). A value he named (his 44.3) is never stepped,
   in either direction.
5. List every proposed PAPER (`long_term`) change by name for his one-word yes: section 5 of the day file prints each proposal (only
   `long_term_stop_fraction` and `long_term_target_dte` can appear) with its evidence, its replay (hindsight on recorded bids: not a fill model),
   its rollback and the `config_sync` command to run if he says yes. Never apply one, never write one as a ledger row.
   The rows he holds (20, 46, 49, Q12, VIX, 52) are not proposed again until he raises them.
6. Copy the record into the repo, and commit and push with the night's docs only when he says so:
   `./.venv/bin/python scripts/daily_rule_review.py --export-to docs/rules-daily` (copies the day files and `ledger.jsonl`).
7. Read the clock with `date` for every time you write. Report what was run, what was proposed (and, only after his go-ahead for the
   list, what was applied), what has no lever, which strategy the profit lock left alone, which step was `money_lost`, and what needs
   his yes. Say what you could not verify.
