# R17 same-day mode (R17-SAME-DAY)

Status: built 19 Oct 2026 after the close. Paper account only. Not merged until the lead merges it.
Written in Simplified Technical English (ASD-STE100).

## 1. What this is

R17 is the rule that stops new positions around a scheduled event.
Until 19 Oct 2026, R17 refused every new position in the earnings window.
The window runs from three days before the report to one day after it.
For the Tesla report of Wed 21 Oct 2026 (16:05 ET, after the close), the window runs from
Sun 18 Oct 16:05 ET to Thu 22 Oct 16:05 ET.

This change adds one key, `earnings_blackout_mode`, with two values:

| Value | Meaning |
|---|---|
| `full` | R17 as it was. Every new position in the earnings window is refused. |
| `same_day` | The paper default. R17 allows a new position in the window, with one exception (section 3). |

A prod profile, or any real-money venue credential, always runs `full`.
This holds for the default, for a `TBOT_*` line, and for a settings row.

## 2. The operator's words (verbatim, Mon 19 Oct 2026)

First: "fix it, make sure that everything is working good so that we can make some money tomorrow."

The lead told him that Tue 20 Oct is inside the earnings blackout (Mon to Thu).
Tesla reports Wed 21 Oct after 16:05 ET.
He chose: "Open R17 on paper, same-day only".

The option text he chose: "Paper only (prod stays blocked). New trades allowed Tue and Wed until
14:00 and Thu; every position closes by 15:40 the same day, so nothing is held through Wednesday's
report. Built with all checks tonight beside Friday mode. Losses are possible; it is not measured."

## 3. What changes, minute by minute

| Moment (Eastern) | `full` | `same_day` |
|---|---|---|
| Before Sun 18 Oct 16:05 | open, but a contract that lives through the report is refused | unchanged |
| Sun 18 Oct 16:05 to Wed 21 Oct 13:59:59 | refused | allowed |
| Wed 21 Oct 14:00:00 to the report (16:05) | refused | refused, with a named reason |
| Wed 21 Oct 16:05 to Thu 22 Oct 16:05 | refused | allowed |
| After Thu 22 Oct 16:05 | open | unchanged |

The named reason in the refusal log:
`R17: no new position after 14:00 ET on the day of Q3 2026 earnings (same-day mode; nothing is held through the report)`.

### The spanning half of R17 is lifted inside the window

R17 has a second half. It refuses a contract whose life crosses the report.
This half would have made the first change useless.
On Tue 20 Oct, a contract that expires today is a 0DTE contract, and R18 refuses it.
Every other contract expires on or after the report, so the spanning half refused all of them.
So `same_day` lifts the spanning half too, but only while `now` is inside the window.
The reason: the session-end flatten closes every lot the same day.
The contract's life is then not the position's life.
Outside the window the spanning half applies as before (test:
`test_the_spanning_half_was_lifted_before_the_window_opened`).

### What the mode does not change

- Deliveries and macro windows. Test: `test_the_mode_opened_the_deliveries_and_macro_windows_too`.
- A calendar that cannot answer. R17 still refuses everything. Test: `test_a_blind_calendar_refused_nothing_in_same_day_mode`.
- A report that lands inside the session. No cut-off can describe it, so the full blackout applies.
  Tesla reports after the close. Test: `test_a_report_inside_the_session_got_a_cutoff_it_cannot_honour`.
- R10 (a front-month volatility kink) and R18 (no 0DTE). Both still run.
  R10 can still refuse the first expiry after the report on Tue and Wed.
- The news path: `classify_timing` still colours an unclassified headline inside the window as
  scheduled news, and `explain` blocks scheduled news. This is a separate filter, not R17.

### Every reader of the window agrees with R17

`is_in_event_window` takes the effective mode. Three callers had read the wide window by default.
They now pass the same mode:

| Reader | File | Without the change |
|---|---|---|
| `build_view` (news, structure and chart thesis) | `src/tbot/compute/marketview.py` | the thesis paths stay blocked on Tue and Wed |
| the veto fallback in `propose` | `src/tbot/app.py` | the same, after an agent veto |
| `/api/news` `event_window` | `src/tbot/web/api.py` | the panel shows a blackout that R17 does not enforce |

A guard test fails the build if any new caller asks the window without the mode
(`test_every_reader_of_the_event_window_passes_the_mode`).

### One reader of the key

`tbot.data.events.earnings_blackout_mode(config)` is the only reader.
It returns `same_day` only when the config names the `paper` profile and holds the exact string
`same_day`. Everything else is `full`: a missing key, a missing profile, a prod profile,
`Same_Day`, `True`, `None`. Unknown is not permission.
`enforce_profile` pins a prod profile's key to `full` as well. Two locks hold one door.

## 4. Proof that nothing is held through the report

Read this section with `tests/test_r17_same_day_nothing_held.py`.

### 4.1 The entry side has one door

Every order that can reach a venue is sent by `src/tbot/engine.py`.
The Strategy Lab sends to its own paper books, not to the venue.
The entry is sent at `engine.py:2243`, after `evaluate(intent, ctx)` at `engine.py:2173`
and after the refusal `continue`. R17 is one of the rules in `evaluate`.
The opening drive, the signal desk and the MACD/RSI strategy all return intents to this loop.
Tests: `test_an_order_reached_a_venue_without_passing_through_the_engine`,
`test_an_entry_was_submitted_before_the_risk_rules_ran`.

### 4.2 Who closes a same-day lot, and when

| Path | Where | When it closes the lot | Test |
|---|---|---|---|
| Session-end flatten | `exits.py:2277` (`should_exit`, step 4) | From 20 minutes before the close (15:40). From 30 minutes before (15:30) on the two calendar days before a release (Mon 19 and Tue 20 Oct). It comes before every price rung and before the hold. | `test_a_lot_opened_at_13_59_on_the_report_day_was_carried_past_15_40_by_the_trend_extension` |
| Hold limit and trend extension | `exits.py:2687` | One hour (paper). A favourable trend extends it to four hours, but only after the flatten has declined to fire. A lot opened at 13:59 cannot reach four hours before the bell. | `test_the_hold_extension_outlived_its_ceiling_on_the_report_day` |
| Unpriceable lot | `exits.py:2254` | A missing or broken mark returns `UNPRICEABLE` (urgent, must-fill). It is still a close. | `test_an_input_to_the_ladder_answered_hold_after_the_flatten_started` |
| Every input to `should_exit` | `exits.py:2036` onward | Marks from `None` to 9.99, times from 15:40 to 16:30: the answer is always a close. | the same test |
| Profit rungs, stop, give-back, MACD/RSI indicator exit, trail, trend, loser cut | after step 4 | They can close earlier. None can hold past the flatten. | `test_the_flatten_was_outranked_by_a_profit_rung_a_stop_or_a_hook` |
| Opening drive lot, signal desk lot | `engine.py:4032` (`_run_exits`) | The exit stage reads the position, not its author. | `test_a_lot_of_one_proposer_was_left_open_by_the_flatten` |
| MACD/RSI lot | `engine.py:3568` (`_rules_for_position`) | Its $30 target replaces the quick-profit fields only. The flatten lead is untouched. Both hooks are asked after the flatten. | `test_the_macd_rsi_target_changed_the_flatten`, `test_the_exit_stage_branched_on_who_opened_a_lot`, and the whole-application twin in `tests/test_macd_rsi_wiring.py` |
| Whole flow through the engine | `engine.py:1929`, `2173`, `4283` | R17 admits an entry at 13:59:30. The lot is held at 15:39 by the trend extension. At 15:40:05 the sell is sent and the book is flat. | `test_a_lot_opened_at_13_59_on_the_report_day_was_still_open_after_the_flatten` |
| Entry inside the flatten window | `engine.py:2088`, `exits.py:3067` | Refused. No lot is opened after 15:39 on the report day (60 s cycle margin). | `test_an_entry_was_opened_inside_the_flatten_window_on_the_report_day` |

The tick runs the exit stage on every level that is not the shut market or a dead venue
(`ops/health.py:92`, `engine.py:1929`). The kill switch is a ban on new risk, not on closing.

### 4.3 When the venue does not confirm the exit

| Case | What the code does | Test |
|---|---|---|
| The venue takes the sell and does not fill it | The next cycle offers it again, lower. Three cycles raise `EXIT NOT FILLING` on the cycle record. | `test_an_unconfirmed_flatten_was_not_offered_again_on_the_next_cycle`, `test_a_flatten_the_venue_never_confirmed_was_reported_as_closed` |
| The submit raises, and the outcome is unknown | The engine does not send a second sell beside one that may be live. It asks the venue what rests. When nothing rests, it sends again. | `test_a_flatten_with_an_unknown_outcome_was_never_sent_again` |
| The submit raises, and the venue cannot be asked | The lot stays open. From cycle three the record says `EXIT NOT SENT`. This is a known limit, not a fix. | `test_a_flatten_the_venue_could_not_be_asked_about_was_reported_as_sent` |
| Protective standing sell cannot be cancelled | Only with `protective_orders_enabled`. It is False in the defaults and in the live settings copy read on 19 Oct. Not in play. | none (switch is off) |

### 4.4 Known limits (no software path fixes these)

These are the ways a lot can be open after 15:40. None is a defect in the new code.
Each one was already true before this change. This change makes each one matter on the report day.

| Cause | Evidence | What the operator sees | Mitigation outside the code |
|---|---|---|---|
| The host sleeps or the process is down from 15:40 to 16:00 | 6 Oct 2026: a Mac slept at 15:47, woke at 15:59:51, and the position was carried overnight (-$52.12). The project notes record that on 16 Oct the host lost 6 of 10 sessions to Maintenance Sleep (not re-checked in this build). | nothing, until the host wakes | Keep the Mac awake on mains power with the lid open from 13:30 to 16:10 on Wed 21 Oct. Check the heartbeat at 15:30. |
| The venue is unreachable (ladder L0) | `engine.py:1799`: no exits run when the venue is halted. | `venue unreachable` in the cycle record | Check the Webull paper account by hand at 15:45. |
| No quote for the held contract in any layer | `engine.py:4434`: `no quote to sell against`. | `EXIT NOT SENT` from cycle three | Same. |
| The limit order is not filled by 16:00 | The bot sends limit orders only. There is no order after the bell (`_clear_to_send`, `engine.py:2442`). | `EXIT NOT FILLING` from cycle three | Same. |
| The exit is `NOT SENT` because an earlier submit raised and the venue cannot be read | Section 4.3. | `EXIT NOT SENT` | Same. |

The report-day flatten has no extra margin. `event_aware_rules` (`exits.py:1166`,
`PRE_RELEASE_DAYS = (1, 2)`) starts the flatten at 15:30 on Mon 19 and Tue 20 Oct.
It leaves the report day itself at 15:40, so Wednesday has 20 cycles to close a lot and Tuesday has 30.
A test pins this (`test_the_flatten_started_at_the_normal_time_on_the_day_before_the_report`).
**Recommendation:** add the report day to the earlier flatten for an earnings release when the mode
is `same_day`. This needs an edit in `risk/exits.py`, which the Friday-mode builder also edits,
so this build does not make it. The lead decides.

## 5. Configuration, boot line and dashboard

| Item | Where |
|---|---|
| Key | `earnings_blackout_mode`, default `same_day`, in `src/tbot/config.py` after `deliveries_blackout_intraday` |
| Values | `EARNINGS_BLACKOUT_MODES = ("full", "same_day")` |
| Prod pin | `R17_PINNED` (a separate dict from `PROD_PINNED`). Applied by `enforce_profile`, after the environment and after the settings table. |
| Rollback row | `R17_ROLLBACK`. `standing_rollback_rows` keeps it through a bare `config_sync --apply`. |
| Environment line | `TBOT_EARNINGS_BLACKOUT_MODE`. A value that is not a mode is refused at ERROR and `full` stands. |
| Settings row | A row that is not a mode is refused by `validate_overlay` (`config_table.FORMATS`). |
| Boot line | `R17 earnings blackout: ...` (WARNING when the window is open or a source was overruled, INFO otherwise). Built by `src/tbot/risk/r17_report.py`, called once from `app.build`. It names the mode, the source, the next report with its confirmation, and the cut-off. |
| Dashboard | `/api/switches`: the `detail` of the `deliveries_blackout_intraday` row carries the same sentence. The page draws it. The page stays read-only. |

## 6. Rollback and deployment order

Rollback needs no deploy. It is one row to **set**, not to clear:

1. Set the settings row `earnings_blackout_mode` to `full`, or set `TBOT_EARNINGS_BLACKOUT_MODE=full`.
2. Restart.

A bare `python -m tbot.storage.config_sync --apply` keeps the row.
Deleting the row re-seeds `same_day`, because the built-in default is the paper decision.

Deployment order: the key is new, so no stale row can hold it off. Nothing needs to be cleared by name.
Merge, then restart while flat.

## 7. NOT CLAIMED

- No measurement exists for same-day trades before a report. None is claimed.
- The repository measured the opposite case: buying premium into a report loses about 11% (t = 19.55,
  de Silva, Smith and So, 32,758 announcements). That result is for premium held through the report.
  This change holds nothing through the report, so the result does not apply directly. It also does not
  clear this change.
- The days before a report are the days the front-month volatility premium builds. A same-day lot
  pays that premium on entry and sells before it collapses. Whether that is a loss or a gain is not measured.
- No profit is promised. Losses are possible. The operator chose this knowing it.
- The new tests prove that the bot tries to close every lot from 15:40 to the bell. They do not prove
  that the venue fills the sell.

## 8. Tests and mutants

| Id | Defect reinstated | File | Result | Tests that failed | Named test |
|---|---|---|---|---|---|
| M01 | cutoff removed: the whole window open on the report day | `tbot/data/events.py` | killed | 7 | `test_the_report_day_cutoff_was_not_at_14_00_sharp` |
| M02 | cutoff at 15:00 instead of 14:00 | `tbot/data/events.py` | killed | 10 | `test_the_report_day_cutoff_was_not_at_14_00_sharp` |
| M03 | cutoff read on the UTC clock | `tbot/data/events.py` | killed | 9 | `test_the_cutoff_was_read_on_the_utc_clock` |
| M04 | mode ignored: R17 always asks the window as same_day | `tbot/risk/rules.py` | killed | 11 | `test_a_prod_profile_opened_the_earnings_window` |
| M05 | prod pin removed from enforce_profile | `tbot/config.py` | killed | 22 | `test_a_prod_profile_ran_the_open_window_through_the_loader` |
| M06 | reader's profile lock removed (a prod profile reads same_day) | `tbot/data/events.py` | killed | 2 | `test_a_prod_profile_opened_the_earnings_window` |
| M07 | reader accepts a mode by case-folding (Same_Day opens it) | `tbot/data/events.py` | killed | 1 | `test_a_prod_profile_opened_the_earnings_window` |
| M08 | deliveries opened: the kind test in the loop AND in `same_day_cutoff` removed | `tbot/data/events.py` | survived (equivalent) | 0 | `(equivalent: two other locks hold, see note 1)` |
| M08a | deliveries opened: the kind test in the loop removed | `tbot/data/events.py` | survived (equivalent) | 0 | `(equivalent: two other locks hold, see note 1)` |
| M08b | deliveries window opened too (the loop skips any kind with no cut-off) | `tbot/data/events.py` | killed | 3 | `test_the_mode_opened_the_deliveries_and_macro_windows_too` |
| M09 | an open earnings window hides an overlapping macro window (return instead of go on) | `tbot/data/events.py` | killed | 1 | `test_an_overlapping_macro_window_was_hidden_by_the_open_earnings_window` |
| M10 | spanning half not lifted inside the window | `tbot/risk/rules.py` | killed | 10 | `test_the_window_opened_but_the_spanning_half_still_refused_every_contract` |
| M11 | spanning half lifted outside the window as well | `tbot/risk/rules.py` | killed | 1 | `test_the_spanning_half_was_lifted_before_the_window_opened` |
| M12 | a report inside the session gets a cutoff (the session check removed) | `tbot/data/events.py` | killed | 2 | `test_a_report_inside_the_session_got_a_cutoff_it_cannot_honour` |
| M13 | the market view reads the bare (wide) window | `tbot/compute/marketview.py` | killed | 3 | `test_the_thesis_paths_blackout_disagreed_with_r17` |
| M14 | the news panel reads the bare (wide) window | `tbot/web/api.py` | killed | 3 | `test_every_reader_of_the_event_window_passes_the_mode` |
| M15 | the veto fallback reads the bare window (app.py) | `tbot/app.py` | killed | 2 | `test_every_reader_of_the_event_window_passes_the_mode` |
| M16 | build_view call loses the mode (app.py) | `tbot/app.py` | killed | 1 | `test_the_proposer_hands_the_view_the_mode_r17_reads` |
| M17 | the flatten disabled (fires only at the bell) | `tbot/risk/exits.py` | killed | 13 | `test_a_lot_opened_at_13_59_on_the_report_day_was_carried_past_15_40_by_the_trend_extension` |
| M18 | the flatten waits for a favourable trend to end | `tbot/risk/exits.py` | killed | 5 | `test_a_lot_opened_at_13_59_on_the_report_day_was_carried_past_15_40_by_the_trend_extension` |
| M19 | a MACD/RSI lot gets rules with no flatten | `tbot/risk/exits.py` | killed | 2 | `test_a_lot_of_one_proposer_was_left_open_by_the_flatten[MACD/RSI]` |
| M20 | the day-before release flatten lead dropped | `tbot/risk/exits.py` | killed | 9 | `test_the_flatten_started_at_the_normal_time_on_the_day_before_the_report` |
| M21 | settings row door accepts any text | `tbot/storage/config_table.py` | killed | 12 | `test_a_row_that_is_not_a_mode_was_accepted` |
| M22 | environment door reads an unreadable line as the nearest mode (same_day) | `tbot/config.py` | killed | 8 | `test_a_line_that_is_not_a_mode_was_read_as_the_nearest_one` |
| M23 | the rollback row not kept by the sync tool | `tbot/config.py` | killed | 1 | `test_the_rollback_row_was_deleted_by_the_sync_tool` |
| M24 | the boot line not called | `tbot/app.py` | killed | 3 | `test_a_paper_host_booted_without_the_open_window` |
| M25 | the Switches detail dropped | `tbot/web/api.py` | killed | 2 | `test_the_switches_page_did_not_show_the_r17_mode` |
| M26 | the boot line hides the pin (asked value shown as obeyed) | `tbot/risk/r17_report.py` | killed | 3 | `test_the_boot_line_showed_a_pinned_value_as_obeyed` |
| M27 | cutoff message lost its wording (falls to the full-mode sentence) | `tbot/risk/rules.py` | killed | 3 | `test_the_cutoff_reason_did_not_say_why_the_entry_was_refused` |

Every mutant was reinstated by an edit to the file, the tests were run, the file was written back,
and its sha256 was compared with the value taken before the edit. In every run the file matched
(`restored` is True in every row of the run log). The worktree was clean after each run.

Test files run for each mutant: the three new files (`tests/test_r17_same_day.py`,
`tests/test_r17_same_day_config.py`, `tests/test_r17_same_day_nothing_held.py`). M10, M17, M19 and M20
also ran `tests/test_macd_rsi_wiring.py` or `tests/test_the_flatten_lead_ignored_the_release.py`.

Notes:

1. M08 and M08a survive on purpose. The deliveries window is protected by three independent locks:
   the kind test in `is_in_event_window`, the kind test in `same_day_cutoff`, and the in-session test
   in `same_day_cutoff` (a 09:01 release is inside the session, so it gets no cut-off). Removing one
   or two locks changes nothing, so those mutants are equivalent. M08b removes the lock that
   matters (the loop skips any kind that has no cut-off) and is killed.
2. M19 survived the first run. The engine-level test for the MACD/RSI lot passed because the
   one-hour hold limit sold the lot before the flatten mattered. The test now holds the lot with
   the trend extension, so only the flatten can sell it. M19 is killed after the fix
   (`test_a_lot_of_one_proposer_was_left_open_by_the_flatten[MACD/RSI]`).


### Test results (19 Oct 2026, evening)

| Run | Result |
|---|---|
| New tests | 123 in three files (31 rule, 67 configuration and dashboard, 25 nothing-held) and 1 whole-application test in `tests/test_macd_rsi_wiring.py` |
| Existing tests changed | 5, in 4 files: each one asserted the old full window with the default configuration, so each now pins `earnings_blackout_mode` to `full` and says why (`tests/test_risk_rules.py`, `tests/test_the_deliveries_window_blocked_three_sessions.py` (two), `tests/test_the_q3_earnings_date_stayed_a_guess_after_tesla_announced_it.py`, `tests/test_macd_rsi_wiring.py`) |
| Focused: every test that mentions R17, the event window, `earnings_coverage` or `build_view` | 60 files, 0 failures after the 4 changes above |
| Focused: exits, flatten, session end, hold, money-path bound guard, dashboard read-only and endpoint-reader guards, prod profile, config, sync | 0 failures after the MACD/RSI switch words were corrected (a guard test pins their dates and sentence length) |
| `ruff check src tests scripts` | clean |
| Full suite, one run, `nice -n 10`, `--junitxml` | 14153 tests, 0 failures, 0 errors, 24 skipped, 3395 s |

## 9. Text for CLAUDE.md section 4 (the lead inserts it)

Insert this paragraph in CLAUDE.md section 4 ("Risk and money"), after the PROFIT-TURN paragraph.
It follows the style of the paragraphs around it.

```text
  *R17 same-day, 2026-10-19 (R17-SAME-DAY), paper account only:* Tesla reports Q3 2026 on Wed
  21 Oct 2026 after the close, and R17 refused every new position from Sun 18 Oct 16:05 to Thu
  22 Oct 16:05 ET. The operator, told that Tue 20 Oct sat inside it, chose "Open R17 on paper,
  same-day only" (his words, 19 Oct 2026; the option text he chose: "Paper only (prod stays
  blocked). New trades allowed Tue and Wed until 14:00 and Thu; every position closes by 15:40
  the same day, so nothing is held through Wednesday's report. Built with all checks tonight
  beside Friday mode. Losses are possible; it is not measured."). What changes: the key
  `earnings_blackout_mode`. `full` is R17 as it was. `same_day` (the paper default) allows a new
  position inside an EARNINGS window except on the report's own Eastern trading day from 14:00 ET
  until the report, and lifts the "contract lives through the report" half of R17 for those
  entries only, because the session-end flatten closes every lot the same day (15:40 ET; 15:30
  ET on the two calendar days before a release). Without the lift nothing could be bought on Tue
  or Wed: a contract that expires today is R18's, and every other one lives through the report.
  Deliveries and macro windows, a calendar that cannot answer, R10 and R18 are untouched; a
  report that lands inside the session keeps the full blackout. Every reader of the window
  (R17, `build_view`, the veto fallback, `/api/news`) takes the same mode. **Paper only, and
  enforced:** a prod profile, or any real-money venue's credentials, runs `full` whatever a row
  or a line says (`R17_PINNED`, applied after the environment and the settings table; the one
  reader `tbot.data.events.earnings_blackout_mode` also returns `full` for anything it cannot
  prove is paper and `same_day`). Rollback needs no deploy and is one row to **set**, not clear:
  `earnings_blackout_mode` `full` (or `TBOT_EARNINGS_BLACKOUT_MODE=full`), then a restart;
  `standing_rollback_rows` keeps it through a bare `config_sync --apply`. The key is new, so no
  stale row needs clearing. The boot logs the mode, its source, the next report and the cut-off,
  and the Switches page shows the same sentence. **Not claimed:** no measurement exists for
  same-day trades before a report. The repository measured buying premium INTO a report at -11%
  (t=19.55); this holds nothing through the report, so that result does not apply directly and
  does not clear it either, and the days before a report are when the front-month premium
  builds. A hypothesis acted on by decision. **Known limits:** the allowance rests on the
  flatten completing. It cannot if the host sleeps, the venue is unreachable, no quote exists for
  the contract or the limit order is not filled by 16:00; each is said on the cycle record
  (`EXIT NOT FILLING`, `EXIT NOT SENT`) and no code can fill a sell after the bell. The report
  day keeps the 15:40 flatten (the earlier 15:30 lead covers only the two days before), a margin
  of 20 cycles. Detail, trace and tests: `docs/r17-same-day.md`.
```


## 10. Renewed for every report (R17-EVERY-REPORT, 21 Nov 2026)

Written in Simplified Technical English (ASD-STE100). Paper account only.

The operator, Sat 21 Nov 2026, 19:47:11 ET, answering a question about the Q4 2026 report
(Wed 27 Jan 2027): "anyway we look at all the values right it shouldnt stop trading it have to
trade whateevr it is". The question said: "(a) Renew the exception: `long_term` may trade Mon 25 -
Wed 27 Jan, selling the same day, before the report."

Reading (a reading, told to him for correction): renew the allowance for every Tesla earnings
report from now on, and keep what makes it same-day.

| What | Before | After |
|---|---|---|
| `SAME_DAY_AUTHORISED_THROUGH` (22 Oct 2026) | ended the allowance after the Q3 2026 report | deleted |
| `same_day_cutoff` for a report after 22 Oct 2026 | `None`: the full blackout, on paper too | 14:00 ET of the report's date, as for Q3 |
| A report inside the session | full blackout | full blackout (unchanged) |
| Deliveries and macro windows | untouched | untouched |
| A calendar that cannot answer (the 27 Jan 2027 cliff) | refuses every position | refuses every position (unchanged) |
| A prod profile | `full` (`R17_PINNED`) | `full` (unchanged; a walk over every window minute proves it) |
| Release-aware flatten (15:30 on the eve and the report day) | already covered every row | unchanged |
| `long_term` event flatten (rung 3) for a lot opened today | sold a lot bought on the eve at the next cycle | skipped while the same-day sale is ON and `earnings_blackout_mode` is `same_day`; the 15:30 sale sells it |

The `long_term` change is needed because its own exit function sells any lot inside three calendar
days of a Tesla report "regardless of profit or loss". Without it the allowance let `long_term` buy
and the next cycle sold the lot for a round trip of spread.

Rollback: the row `earnings_blackout_mode` `full`, then a restart. It restores R17's refusal and the
`long_term` event flatten for a lot opened today.

Not changed, and waiting for his word: the "contract lives through the report" half of R17 outside
the window. On the 16 sessions from Wed 30 Dec 2026 to Fri 22 Jan 2027 the contract `long_term`
picks (28 days out) lives through the 27 Jan report, so R17 still refuses it.

The one-report text above (sections 1 to 9) stays as the record of 19 Oct 2026. Tests:
`tests/test_r17_every_report.py`, `tests/test_r17_texts_follow_the_rule.py`,
`tests/test_long_term_event_flatten_same_day_lot.py`.

## Amended 7 Dec 2026 (R17-SPAN-LIFT): the spanning half is lifted for a buy that passed the F2 gate

The paragraph above, "Not changed, and waiting for his word", is closed by his answers of 6 Dec 2026
("there should be no blocking override" at 19:32:13 ET and "Yes, no blocking" at 19:33:01 ET). A `long_term`
buy that carries the F2 gate's record (`meta["long_term"]["rule"]`), on a paper profile, while
`long_term_same_day_only` is on and `earnings_blackout_mode` is `same_day`, is no longer refused because its
contract lives through the next report. One key, `long_term_r17_span_lift` (True on paper, pinned False on
prod). The 14:00 ET report-day cut-off, the deliveries and FOMC windows and the refusal when the calendar
cannot answer are as before. The calendar cliff of 28 Jan 2027 is a separate item. Rollback: the row
`long_term_r17_span_lift` false, then a restart while flat. The CLAUDE.md entry R17-SPAN-LIFT has the rest.
