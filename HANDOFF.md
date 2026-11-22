# HANDOFF: the daily review judges a step by money, and leaves a strategy in profit alone (DR-MONEY, 22 Nov 2026)

Branch `ll/p22-money-verdict`, from `973d15e3` (the live `base_tsla`). Worktree `~/tbot-wt/p22-money-verdict`. Shadow only. No bot
module, no setting, no order site, no paper (`long_term`) key is touched. The brief is `hunks/brief.md` (a copy of
`docs/audit/research/daily-review-money-verdict-2026-11-22.md`; untracked, not committed). I followed it. The deviations are in section 7.

Head commit: see `git log -1` (the last commit is this file). Code head: `92e38677`. The entry commit is `fc594b5f`.

## 1. What was built, file by file

| File | What changed |
|---|---|
| `src/tbot/research/rule_review.py` | `DayMoney` and `DayPractice.money` (default `None` = not computed). `day_money` builds it inside `window_practice`. `window_money` (one basis; the before side takes the after side's basis), `money_text`, `money_noise`, `MoneySample`. `MoneyVerdict`, `judge_money`, `_stored_money`, `_next_change_session`, `money_event_detail`. `ProfitLock`, `profit_lock`. Constants `MONEY_WINDOW_SESSIONS` 5, `PROFIT_LOCK_COVERS_LOOSEN` False, `PROFIT_LOCK_MIN_TRADES` 1, `MONEY_TERMINAL`, `MONEY_FAILED`, `EXPERIMENT_SIGNALS`. `StepContext` gains `money` and `degraded_days`. `NoStep` gains `profit_lock`. `_failed_in_window` reads `money_lost`; `_pending_money_keys` holds only the (key, looser) pair; `_why_not_this_key` says "lost money" and "money not judged yet". `decide` applies the lock after the three old refusals and before `choose_step` and `choose_tighten`. The tighten branch of `judge_changes` reads `window_money`. `DayPractice.n`, `.net`, `.traded`, `label` are unchanged. |
| `src/tbot/research/rule_review_record.py` | Section 1b (money of the look-back), a Money column in section 2 with the rollback line of a `money_lost` step, a lock line per strategy in section 3. JSON: `money_verdicts`, `strategies[].money` (`ten_sessions`, `lock`), `window[].money`, `decision.profit_lock`. All additive. `StrategyDay` gets `lock` and `ten`; `DayRecord` gets `money`. `NOT_CLAIMED` extended. |
| `scripts/daily_rule_review.py` | Calls `judge_money` after the trade verdicts. Writes each `money_ok` or `money_lost` once (skips a stored one and any change that already has a money word). Passes `money` and `degraded_days` to `StepContext`. Builds the lock per strategy. Prints money in `_week_lines`. Docstring says it. |
| `docs/rules-daily/README.md` | Rule 4 (verdicts: the second verdict; the money sample) and rule 6 (the profit lock) updated in place. Procedure step 2 names sections 1b, 2 and 3. "Not stopping it", "never reverses", "no lever" and the other words the old README test reads stay. |
| `hunks/daily-review-SKILL.md` | The proposed text of the git-ignored `.claude/skills/daily-review/SKILL.md`. The coordinator copies it. I did not touch `.claude/`. |
| `CLAUDE.md` | A dated pointer at the end of the W3-REVIEW entry. A new entry after it, "The daily review judges a step by money too, and leaves a strategy in profit alone (DR-MONEY)". His three messages (11:55:47, 12:00:48, 12:03:10 ET) are quoted whole. Readings, what changes, the three defaults, the real-data finding, not claimed, rollback, files, tests. |
| `tests/test_learn_rich_shadow.py` | One sentence in the `KNOWN_READERS` description of `scripts/daily_rule_review.py` (the money sample). No new reader of the shadow table: the guard stays green. |
| New tests | `test_daily_review_money_sample.py`, `..._money_verdict.py`, `..._profit_lock.py`, `..._money_script.py`, `..._money_claude_md_entry.py`. |

Not touched (as ordered): `app.py`, `engine.py`, `storage/*`, `learning/*`, `config.py`, `config_sync.py`, `eod_review.py`, broker, risk, web, llm,
`scripts/apply_shadow_step.py`, `change_ledger.py`, `change_ledger_door.py`, any setting.

## 2. Tests: red, then green

Red run (commit `b2fcfb6b`, before any code): **55 of the new tests failed**, for the right reason: 24 `AttributeError: module
'tbot.research.rule_review' has no attribute 'DayMoney'`, 8 `'DayPractice' object has no attribute 'money'`, 3 no `window_money`, 1 no
`PROFIT_LOCK_COVERS_LOOSEN`, 4 `KeyError: 'money'` (the day JSON), and the rest by behaviour (the old tighten verdict said `worked` on a blend of
n=8 and n=12; the script gave `step` where the lock says `no_step`; one `verdict` event where two are expected; the day file had no "Profit
lock" and no "money_lost"). The control case `test_the_script_stepped_a_strategy_in_profit[not_in_profit]` passed at red, as it should.
After the code, all pass. Two tests were added later: `test_a_what_if_figure_was_counted_for_macd_rsi_by_the_window_sum` (found by a surviving
mutant) and the nine tests of the entry file.

| Test file | Tests (each named after the mistake) |
|---|---|
| `test_daily_review_money_sample.py` (16) | `test_the_desks_mirror_rows_made_the_desk_look_profitable`, `test_a_desk_signal_with_only_mirror_rows_counted_as_a_trade_in_the_money_sample`, `test_a_row_graded_by_the_old_window_counted_in_a_money_sum`, `test_an_old_window_row_was_dropped_from_the_own_sample_too`, `test_an_experiment_arm_counted_as_the_drives_trade`, `test_the_drive_risk_refused_rows_stay_in_its_money_sample`, `test_own_and_what_if_rows_were_added_into_one_net`, `test_the_before_side_was_read_on_another_basis_than_the_after_side`, `test_a_what_if_row_counted_as_a_macd_rsi_trade`, `test_a_row_inside_a_degraded_window_counted_in_the_money_sample`, `test_a_degraded_session_was_added_into_the_window_money`, `test_an_unknown_money_sample_was_read_as_a_sample_of_zero`, `test_a_money_figure_said_nothing_about_fees_or_its_basis`, `test_a_two_sided_noise_label_used_the_larger_side`, `test_the_day_file_lost_the_money_label`, `test_a_what_if_figure_was_counted_for_macd_rsi_by_the_window_sum` |
| `test_daily_review_money_verdict.py` (16) | The ten of the brief, plus `test_a_money_lost_block_outlasted_the_look_back`, `test_a_zero_net_was_called_a_loss`, `test_a_profit_after_a_worse_before_was_called_a_loss`, `test_a_money_window_ran_past_a_hand_change_of_the_same_strategy`, `test_a_tightening_verdict_on_one_basis_says_it`, `test_a_tightening_verdict_with_no_money_record_was_read_as_zero` |
| `test_daily_review_profit_lock.py` (10) | The six of the brief (the loosening test runs the constant off and on), plus `test_the_lock_needs_one_trade_and_a_net_above_zero`, `test_the_lock_read_a_session_after_the_run_day_as_the_look_back`, `test_the_lock_spoke_before_the_old_refusals` (2 cases) |
| `test_daily_review_money_script.py` (16 cases) | The real script over several sessions: `test_a_money_verdict_was_written_twice`, `test_a_money_verdict_rewrote_the_first_verdict`, `test_a_money_lost_step_was_proposed_again_by_the_script`, `test_a_no_propose_run_wrote_a_money_verdict`, `test_an_older_code_reader_failed_on_a_money_event`, `test_the_bot_side_door_ignored_the_verdict_words`, and five lock/day-file/JSON tests, each run for an "in profit" and a "not in profit" world (10 cases) |
| `test_daily_review_money_claude_md_entry.py` (9) | His three messages found in the transcript at the stated Eastern times (a mutant time fails it); the entry quotes them exactly; every constant, function, default, file and test name the entry gives exists; no promise of profit; the pointer and the entry are filed in the right place; the revert order is APPLIED in a throwaway clone and the four files are the text of `973d15e3` afterwards |

`test_an_older_code_reader_failed_on_a_money_event` loads `src/tbot/research/rule_review.py` as it is at `973d15e3` (via `git show`), reads a ledger
that holds a `money_lost` event, and shows: the old `_stored_terminal` returns the first verdict, the old `_failed_in_window` is empty, the door reads
0 bad lines, and the live bot's own `config_sync._ledgered` answers the same before and after the money event. (The suite stubs the door unless a
module sets `REAL_CHANGE_LEDGER_DOOR = True`: my first version compared two stubbed answers. Fixed.)

**Mutants** (my own, scratch runner `mutants.py` in the session scratchpad; each applied alone to the source, one named test run, file restored): 25
defects, such as: `money_lost` ignoring "before"; a zero net called a loss; degraded sessions counted; a window of 3; the next change ignored; the lock
at `>= 0`; mirror rows counted; the old-window cut removed; arms kept; a pending window holding both directions; the script writing the money verdict
twice; the lock default on; unknown read as profit; the tighten verdict on another basis; a `money_lost` that does not block; a stored money
verdict ignored; an expired step judged; degraded days in the lock; the lock not applied; own plus what-if added; `macd_rsi` what-if counted; a
noise label of the larger side. **24 were caught at once. One survived** (`window_money` taking the what-if basis for `macd_rsi` on its own: `day_money` never
fills it, so the guard was redundant); I added `test_a_what_if_figure_was_counted_for_macd_rsi_by_the_window_sum`, which catches it. The independent
verifier should still run its own mutants.

## 3. Test runs (through `~/tbot-wt/guarded_pytest.sh`, one at a time)

One run at head `fc594b5f` (the code is `92e38677`), `TBOT_TRANSCRIPT` set to this session's transcript so that the quotation tests are not skipped:
**95 test files, 1,337 passed, 4 skipped, 0 failed (354.6 s).** The files: the five new files; every file under `tests/` whose name contains `rule_review`,
`daily_review`, `rules_daily`, `eod_review`, `claude_md`, `cannot_reach`, `boundary`, `import`, `daily_rule_review` or `profit_lock` (89 files, which include the
five new ones); and `test_learn_rich_shadow.py`, `test_apply_shadow_step.py`, `test_change_ledger.py`, `test_config_sync_ledger_acknowledgement.py`,
`test_long_term_prediction_readers.py`, `test_a_guard_with_no_caller_did_not_fail_the_build.py`. The list is the scratch file `final_list.txt`. The 4 skips are
not mine: two empty parametrisations of the moved-shadow-module guard and two "no live store on this machine". Before the first code commit I also ran
the 120 tests of the existing review files at base: all passed. Not run: the full suite (the coordinator runs it on the exact commit that goes live).

## 4. The bot does not load what I changed

```
HOME=<scratch> TBOT_DATA_DIR=<scratch>/data PYTHONPATH=$PWD/src <venv python> - <<'EOF'
import sys, tbot.app, tbot
print("tbot.__file__ =", tbot.__file__)
for needle in ("tbot.research.rule_review", "tbot.research.rule_review_record", "rule_review", "daily_rule_review", "tbot.research.eod_review"):
    print(needle, "in sys.modules:", needle in sys.modules, [m for m in sys.modules if needle in m][:3])
EOF
```
Output: `tbot.__file__ = /Users/tejaraognadra/tbot-wt/p22-money-verdict/src/tbot/__init__.py`; 192 `tbot` modules loaded by `import tbot.app`;
`tbot.research.rule_review`, `tbot.research.rule_review_record`, `rule_review`, `daily_rule_review` and `tbot.research.eod_review`: all `False`, no module
name contains them. The `tbot.research` modules `import tbot.app` does load are `big_moves`, `metrics`, `readiness`, `strategy`, `trials`. Also
imported `tbot.llm.shadow`, `tbot.web.api`, `tbot.storage.config_sync`, `tbot.engine`: no `rule_review` in `sys.modules`. The import-closure guards
`tests/test_rule_review_cannot_reach_the_live_desk.py` and `tests/test_learn_rich_shadow.py` pass. `scripts/validate_requirements.py --dead` exits 0.

`ruff check .` at the worktree root: `All checks passed!`. `ruff check` on the changed files: clean.

## 5. Real data (read only, `eod_review.open_readonly`, 22 Nov 2026 about 12:35 ET; one regime; modelled rows; nothing written under `~/.trading-bot`)

The 10 sessions 9 to 20 Nov, 1,845 rows, through the new code:

| | old blended (`DayPractice`) | money sample, windows only (the brief's reading) | money sample, plus the whole-day degraded skip (what the script does) |
|---|---|---|---|
| `opening_drive` | 21 windows, +$9 | **17 windows, 5 wins, -$371.00** (matches the brief) | 14 windows, 5 wins, -$177.00, 4 sessions |
| `signal_desk` | 12 windows, +$59 | **12 windows, 2 wins, -$62.00**; mirror apart 8 windows +$474 (the brief: -$73 and +$547 add to the same +$474) | 12 windows, -$62.00, 4 sessions |
| `macd_rsi` | 1 trade, -$15 | same | same |

Lock: none of the three is in profit on the money sample. With the blended counts the drive (+$9) and the desk (+$59) would have been "in profit".
I also ran the whole script `--no-propose --out-dir <scratch>` on the real ledger for 20 Nov: the day file shows section 1b and the lock lines; the
live host has no `change_ledger.jsonl` or `rules-daily` folder and I made none.

## 6. Commits (newest first) and the tested revert order

```
(this file)  HANDOFF
fc594b5f  CLAUDE.md: the entry, the W3-REVIEW pointer, the entry test
92e38677  test: window_money refuses a what-if figure for macd_rsi (surviving mutant)
156be424  test: the older-reader test reads the bot-side door for real
f4b9b35f  README rules 4 and 6; proposed skill text (hunks/daily-review-SKILL.md)
55e47aff  record: the lock in three words; the day file test renders the record
10c4884a  code: DayMoney, window_money, judge_money, profit_lock, the record, the script, test_learn_rich_shadow sentence
b2fcfb6b  tests (red)
```
Revert order, newest first: `git revert --no-commit 92e38677 156be424 f4b9b35f 55e47aff 10c4884a b2fcfb6b`. It applies clean on a scratch clone at the
branch head (the entry test does it on every run) and leaves `rule_review.py`, `rule_review_record.py`, `scripts/daily_rule_review.py`,
`docs/rules-daily/README.md`, `hunks/daily-review-SKILL.md` and `tests/test_learn_rich_shadow.py` equal to `973d15e3`; the four new test files are removed.
`fc594b5f` (CLAUDE.md and the entry test) and this file are text: revert them too (`git log --oneline -- tests/test_daily_review_money_claude_md_entry.py`).
No settings row. The ledger keeps any `money_*` event; the old code skips the word.

## 7. Where I deviated from the brief, or it was unclear: look at these first

1. **Desk figure.** The brief prints the desk at -$332 (12 windows, 1 win). With every row rule of its section 3.1 applied, the desk reads -$62 (12 windows, 2
   wins). The -$332 is the plain rows WITHOUT the old-window cut (one 19 Nov desk row was graded early: -$170 without the cut, +$100 with it; I checked both). I
   built the rule as written (the cut applies to every row) and wrote -$62 in the CLAUDE.md entry, with the brief's figure named. The conclusion (not in
   profit) does not change.
2. **"N windows graded by the old rule left out".** The brief's example says 4 (21 minus 17 windows). I count the independent windows the old rule carried
   (`old_window_n`, 6 on the drive over the 10 sessions) and keep the raw rows too (`old_window_rows`). The two numbers answer different questions. The
   text says "window(s) graded by the old rule left out".
3. **Whole-day degraded skip.** The brief says a degraded session is skipped. On the real data the review's own whole-day rule marks 6 of the 10 sessions
   degraded, so the money sample and the lock read 4 sessions. That is the brief's rule, but it makes the lock read less than it looks. Your call whether
   that is wanted.
4. **Desk what-if = the plain `<tag>_below_bar` rows only** (the brief's words). `DayPractice` also counts the desk's risk-refused own-tag rows; the money
   sample does not. There were none on the real data.
5. **The third question is not a constant.** The brief says each of the three questions is one constant; its constant list has two. "Lost AND worse than
   before" is one expression in `judge_money`. I did not add a constant. The CLAUDE.md entry says so.
6. **An unknown money sample in the tighten verdict gives `insufficient`** (unknown is not zero). The brief says the tighten verdict moves to the money
   sample with the same words; it says nothing on this case. Production always fills `money`.
7. **The next change closes the window when its time is at or after this step's `live` time** (ties count as "next": the window is then empty and the
   verdict `insufficient`, nothing written). A `hand` row is dated at the time the review found it (the brief says so).
8. **The skill text.** The tracked `hunks/daily-review-SKILL.md` was the newer text from the wave-3 build (2,808 bytes); `hunks/daily-review-SKILL.md.current` (1,514
   bytes, 21 Nov 19:43) is older. I based the new text on the tracked one. `.current` stays untracked; so does `hunks/brief.md`. The README template of the
   hand-written day file already has a "1b. What worked" heading; the script's day file has its own "1b. Money". Different files; I did not rename.
9. **A mistake of mine, undone.** I ran `git stash` (which saved nothing: no tracked change) and then `git stash pop`, which popped an OLD stash of another
   agent (`stash@{0}: On base_tsla: agent-wip`) into this worktree and conflicted in `src/tbot/web/api.py` and `src/tbot/web/static/index.html`. The pop
   failed and the stash entry is still in the list, unchanged. I ran `git checkout HEAD -- src/tbot/web/api.py src/tbot/web/static/index.html` (the only changed
   paths; none was mine). The tree is back to my commits. Whoever owns `agent-wip` should check the stash is intact (`git stash list` shows it; I did not drop it).
10. `scripts/eod_review.py` (its own tighten line after any losing day) is not changed (the brief's risk 10). The day file says it does not know the lock.

## 8. Not built (per the brief), and open questions

Not built: a trigger that steps a strategy that traded and lost with no three-session streak (S6); a floor for the lock; per-trade attribution to a step; a
rollback proposal for a `money_lost` step; retiring the `eod_review.py` tighten line. Open questions for the operator are the brief's three
(`PROFIT_LOCK_COVERS_LOOSEN`, `MONEY_WINDOW_SESSIONS`, "lost and worse than before"); each has a default and none blocks. For the coordinator: point 1, 3 and 9 above.
