# DEF-2 independent verification, round 2 (BLIND-RUN-DEFERRED survivors 17, 18, 34)

- **Commit verified:** `0b9ea4b` ("Merge fix DEF-2 (round 2) onto base_tsla"). Its parents are `4090b8c` (the round-2 work) and `fefe26f`.
- **Verifier worktree:** `.claude/worktrees/wf_14fd637c-078-2`, checked out with `git checkout --detach 0b9ea4be…`.
- **Date:** 2026-09-25, about 01:40 to 02:20 ET.

**Where this file is.** The harness refused a write to the shared checkout path `docs/audit/fix-DEF-2-verify.md` because this agent is isolated to its worktree. So this file is committed on the verifier's own worktree branch, `worktree-wf_14fd637c-078-2`, at `docs/audit/fix-DEF-2-verify.md`.
- The shared-checkout file of that name still holds **round 1's** notes (verifying `45d6743`), unchanged.
- What round 2 had to clear is in `docs/audit/fix-DEF-2-round2-required.md` (N1 to N4).

## Verdict: SAFE TO MERGE (0 blocking), with two time-critical open items (O1, O2)

| check | result |
|---|---|
| `ruff check src tests scripts` at 0b9ea4b | All checks passed |
| Full suite at 0b9ea4b, counted from `--junitxml` | **6170 testcases, 0 failures, 0 errors, 10 skipped**, 256 s, exit 0 |
| Trial merge onto current `base_tsla` (`2e9d3c0`) | `git merge-tree` is clean. ruff is clean on the trial tree |
| Full suite on the trial tree | **6243 testcases, 1 failure, 0 errors, 11 skipped**, 393 s. The failure was `test_dashboard_render::test_the_comment_stripper_leaves_the_page_still_parsing`: `node --check` timed out at 60 s under load. Run alone, it **passed in 3 s**. It is a timing flake in dashboard JS, which this group does not touch |
| Tests the group added or rewrote | 22: 21 new, plus 1 rewritten (the earnings "goes red" alarm) |
| Mutation-proven | **22 of 22** |
| Decorative | **0**. Round 1's decorative T2 now fails under M1b and M11 |
| New raise on a boot, replay or live path | none (section 3) |
| Suite time bombs from the new runtime alarm | none (section 2c) |
| Ledger replay (mode=ro copy, then `rebuild_portfolio`, then `build()`, then stubbed ticks) | **ok**. Cash 934.5101 with 0 open, which matches live `/api/account` (934.5100552) to the cent. The copy was deleted |
| Blocking open | 0 |

## 0. What changed (`git diff fefe26f 0b9ea4b`)

**`src/tbot/data/events.py`**
- `_schedule_coverage(now, kind, schedule, refresh_hint)` is now shared by three functions: `earnings_coverage`, and the new `deliveries_coverage` and `macro_schedule_coverage`.
- Every gap sentence now starts with `_CALENDAR_STALE_PREFIX = "CALENDAR_STALE: "`. This is N2.

**`src/tbot/engine.py`, `Engine.tick`**
- Every cycle, open or shut, it calls `deliveries_coverage(now)` and `macro_schedule_coverage(now)`.
- For each calendar that is not covered, it appends `"<deliveries|macro> calendar: <gap>"` to `result.errors`.
- Nothing else is gated on the result.

**`src/tbot/risk/rules.py`, `r10_event_guard`**
- `behind` is now built from `by_expiry.items()`, which holds one reading per distinct expiry, sorted by expiry.
- The baseline is the median IV of `behind[:3]`.
- The fix removes two older behaviours:
  - **Defect 34:** the baseline was the three lowest bare IVs.
  - **N4, pre-round-2:** the code counted curve entries instead of expiries.

**Tests**
- 5 new files.
- `tests/test_earnings_calendar.py` has one test rewritten to use a pinned clock (N1).

## 1. Lint and suite

- **ruff:** clean at 0b9ea4b and on the trial-merge tree.
- **Suite at 0b9ea4b**
  - Command: `pytest -q -p no:randomly -p no:cacheprovider --junitxml=…`.
  - Imports resolve to the worktree's `src`. The mutants in section 2 prove it, because each one changed the outcome.
  - The XML counts 6170 `<testcase>`: 0 `<failure>`, 0 `<error>`, 10 `<skipped>`.
- **Trial merge**
  - `git merge-tree --write-tree base_tsla 0b9ea4b` produced tree `a36a853` with no conflicts.
  - I wrapped that tree in an **unreferenced** commit object, `96d61ab`, which has no branch. I checked it out detached, ran the suite, then returned.
  - Result: 6243 testcases, with the 1 flake described in the verdict table.
- **What `base_tsla` changed since fefe26f:** app.py and api.py. Neither diff touches `_refusal_code`, any reader of `result.errors`, or any calendar code.

## 2. Mutation testing

**Method**
- A driver applies exact-string mutants in place. Each edit is asserted to match exactly once.
- Each run covers all 22 tests plus the rest of `test_earnings_calendar.py`: 35 testcases, with junit output.
- After each run the driver restores the file and asserts it is byte-identical.
- Baseline: 35 of 35 pass. After the final restore: 35 of 35 pass.

**Test key**

- **R10 file**
  - T1 `test_r10_baselined_on_the_lowest_ivs_not_the_next_expiries`
  - T2 `test_r10_still_rejects_a_genuine_kink_in_the_next_three_expiries`
  - T3 `test_duplicate_readings_for_one_expiry_counted_as_three_expiries`
- **Deliveries file**
  - D1 `…coverage_says_why_it_cannot_answer`
  - D2 `…steps_over_a_confirmed_announcement`
  - D3 `…reads_todays_real_calendar_correctly`
  - D4 `…running_out_does_not_change_what_r17_refuses`
  - D5 `test_the_deliveries_calendar_goes_red_before_it_runs_out`
  - D6 `…alarm_is_not_vacuous`
- **Macro file**
  - X1 `…reports_when_the_2026_calendar_has_run_out`
  - X2 `…says_where_to_look_to_fix_it`
  - X3 `…is_covered_while_a_2026_entry_is_still_ahead`
  - X4 `…running_out_does_not_change_what_r17_refuses`
  - X5 `test_the_macro_calendar_goes_red_before_it_runs_out`
  - X6 `…alarm_is_not_vacuous`
- **Wiring file**
  - W1 `test_the_real_macro_calendar_running_out_reaches_a_live_cycle`
  - W2 `…real_deliveries_…`
  - W3 `test_the_calendar_alarm_does_not_masquerade_as_no_candidate`
  - W4 `test_a_calendar_that_still_covers_the_present_records_no_alarm`
  - W5 `test_the_calendar_alarm_does_not_change_what_the_cycle_does`
- **Earnings and N1**
  - E1 `test_the_earnings_calendar_goes_red_before_r17_starts_refusing_everything` (rewritten)
  - N1 `test_the_suite_went_red_on_a_calendar_date_not_a_code_change`

### 2a. Results

| mutant | what it reinstates | the group's tests that FAILED |
|---|---|---|
| **M1** | **defect 34**: `sorted(iv for e, iv in curve …)`, median of the lowest three | T1, T3 |
| **M1c** | **N4**: sorted by expiry but counting curve entries (the round-1 code) | T3 |
| M1b | own-expiry refusal disabled | T2 |
| M10 | fallback front-kink refusal disabled | none (expected; see below) |
| M11 | R10 never refuses | T2 |
| M12 | over-swing: the baseline comes from the *farthest* three expiries | T1 |
| **M2a** | **defect 18, blind**: deliveries always "covered" by its first entry | D1, D2, D6, W2, W3 |
| M2b | the shared helper steps over a passed unconfirmed guess | D6, W2, W3, plus 3 existing earnings tests |
| M2c | `deliveries_coverage` reads the earnings half | D1, D2, D3, D5, D6, W2, W3, N1 |
| M2d | false alarm: deliveries never covered | D1, D2, D3, D5, W3, W4, N1 |
| **M3a** | **defect 17, blind**: macro always covered | X1, X2, X6, W1 |
| M3b | macro coverage reads `TSLA_SCHEDULE` | X1, X3, W4 |
| M3c | false alarm: macro never covered | X1, X2, X3, X5, W4, N1 |
| ME1 | `earnings_coverage` reads the deliveries half (a refactor regression) | E1, N1, plus 3 existing earnings tests |
| **M4** | **no caller**: the engine's append disabled | W1, W2, W3, W5 |
| M5 | the alarm gains a second effect: `self.dry_run = True` | W5 |
| M5b | the alarm gains a second effect: `tick` returns early | W1, W5 |
| M6 | `deliveries_coverage` referenced inside R17 | D4 (a source-text check) |
| M7 | `is_in_event_window` returns an event past the list's end | X4, plus 2 existing earnings tests |
| M8 | data: the Q3 deliveries guess moved to 2026-09-26 | none of the group's tests. One unrelated existing test failed (`test_no_scheduled_events_source_cites_another_events_dates`) |
| **MN2** | **N2**: `_CALENDAR_STALE_PREFIX = ""` | W3 |
| **MN1a** | **N1**: D5 rewritten back to `dt.datetime.now(ET)` and the real Q3 deliveries date | N1 |
| **MN1b** | **N1**: E1 rewritten back to the wall clock and the real Q3 earnings date | N1 |
| MN1c | N1: X5 rewritten back to the wall clock and the real last macro date | none (see O3) |

**Every one of the 22 fails under at least one mutant.**

- **Named defects**
  - Defect 34: T1 and T3.
  - N4: T3.
  - Defect 18: D1, D2, D6, W2 and W3.
  - Defect 17: X1, X2, X6 and W1.
  - The missing caller: W1, W2, W3 and W5.
  - N2: W3.
  - The N1 time bomb: N1.
- **Requirement zero and the false-alarm direction**
  - D3, D5, X3, X5, W4 and E1 fail on a false alarm.
  - W5 fails if the alarm gains a second effect.
  - D4 and X4 fail if R17 over-reaches.

**Decorative: 0.**

**Caveats, none of which makes a test decorative**

- **T2 cannot fail under M1 or M10, by construction.**
  - Under M1 the lowest-three baseline is lower, so R10 refuses *more*. T2's kink is refused either way.
  - T2 now uses `front_iv=None`, so the fallback is never reached and disabling it changes nothing.
  - The round-2 requirement "fails under M1, M1b and M10" can therefore only be met for M1b.
  - T2 does guard what its docstring claims: the own-expiry path must still refuse a genuine kink. It fails under M1b and M11, so round 1's decorative finding is cleared.
- **D4 is a text check on R17's source.** D4 and X4 also passed before the fix, because they pin invariants the fix must not break.
- **D5, X5 and E1 now guard only the false-alarm direction.**
  - After N1, each builds a synthetic event 25 or 50 days ahead of a fixed `now` and asserts that it is covered. That is the same shape as D3 and X3.
  - They no longer warn about the real calendar at all. See O1.

### 2b. Is N1 cleared?

**Yes.**
- In every test file that references the calendars, I grepped for `datetime.now(`, `date.today(`, `utcnow` and `time.time()`. No hit is live code; every match is in a comment.
- MN1a and MN1b show that N1 goes red if either time bomb is reinstated.

### 2c. Does the new runtime alarm plant a time bomb in the suite?

**Method.** I re-ran the **full suite** with `Engine.tick`'s alarm forced on for every tick (`if True:`), then restored the file byte-identically. This simulates the real calendar being stale for every test that ticks the engine.

**Result: 6170 testcases, 4 failures.**
- W4, which is expected.
- `test_a_blank_contract_…::test_the_trend_hold_reaches_the_desk_through_tick`, which ticks at 2026-09-14.
- `test_engine::test_a_broken_proposer_does_not_stop_the_cycle`, which ticks at 2026-09-03.
- `test_venue_discovery::test_a_venue_that_will_not_answer_leaves_the_book_as_it_was`, which ticks at 2026-09-03.

The three unrelated tests all tick at pinned dates that both real calendars cover. **None ticks at the wall clock**, so none goes red on 2026-10-02 or 2026-12-10. **There is no time bomb.**

## 3. Call path from `tbot.app:main`, and the four sync questions

### Deliveries and macro alarm (survivors 17 and 18)

**Writer, and the cycle it runs on**
1. `main` (app.py:5621) calls `build()` (app.py:5770).
2. `build()` constructs `Engine` (app.py:5514).
3. The service loop, or `--once` (app.py:5805), calls `Application.run_once` (app.py:1072).
4. `run_once` calls `self.engine.tick(at)` (app.py:1176), which is `Engine.tick` (engine.py:884).
5. `Engine.tick` calls `deliveries_coverage(now)` and `macro_schedule_coverage(now)` (engine.py:1020-1025).
   - This runs on **every cycle**, market open or shut, at the service cadence.
   - Both functions delegate to `events._schedule_coverage`.

`Engine.tick` has exactly one caller in `src`, at app.py:1176. No lab, backtest, replay or boot path calls it.

**Readers, and where they are visible**
- `run_once` logs each line as `cycle error:` at WARNING (app.py:1178-1179).
- `_record_refusals` writes each line to the `rejection` table (app.py:1469-1472), and `/api/refusals` serves it.
- `/api/cycles` serves each line under `errors`, painted red, not under `notes` (api.py:5971).

**Classifiers, checked against the real lines** at 2026-10-02 09:01:01, 2026-12-10 and 2026-10-21 16:06:

| classifier | result |
|---|---|
| `_refusal_code` | **NO_CANDIDATE** (see O2) |
| `looks_like_a_raised_stage` | False, so the line is not relabelled as STAGE_ERROR |
| `_is_normal_cycle_note` | False, so the line stays red |
| `_news_was_polled` | True, so the news panel is unaffected |

**Across a restart:** the check is stateless. It is recomputed from the wall clock on the first cycle. Only the rejection rows persist, and they are idempotent on the natural key.

**Which venue is asking:** none. These are TSLA and macro calendars and do not depend on the venue.

### Earnings (the refactor)

- R17 (rules.py:957) calls `earnings_coverage(ctx.now)` for every entry intent, through `evaluate` (engine.py:1459).
- **Old against new.** I compared fefe26f's `earnings_coverage` with the new one every hour from 2026-09-01 to 2027-03-01.
  - Three schedules: the real one, an empty one, and a synthetic mix of confirmed and unconfirmed dates.
  - 13,032 comparisons, **0 differences** once the new `CALENDAR_STALE: ` prefix is stripped.
- R17's refusal text changes only by that prefix, which now appears mid-sentence. The rule code stays `R17`, and no reader parses the detail.

### R10 (survivor 34)

**Writer**
- `Engine.tick` calls `_term_structure` (engine.py:1414, defined at 4540). It produces one `(expiry, iv)` per expiry, in ascending order.
- The curve reaches the rules through `_rule_context(iv_curve=curve)` (engine.py:4629).

**Reader**
- `evaluate` (engine.py:1459) runs `RULES` (rules.py:1040), which includes `r10_event_guard`.
- A refusal is visible as an R10 rejection row.

**Other callers of `evaluate`**
- `research/lab.py:2687` and `research/intraday_exit_replay.py:1158` also call it.
- Neither passes `iv_curve`, so the changed branch cannot run there.

**The fix can only loosen R10**
- The median of the next three expiries is never below the median of the three lowest IVs.
- Counting distinct expiries changes nothing for `_term_structure`'s output, which already has one entry per expiry.
- So the fix cannot refuse a trade that the old code passed.

### Audit for new raises (today's near-miss rule)

**`_schedule_coverage`**
- The only new way to raise is comparing against a naive `now`.
- That cannot happen: `Engine.tick` already calls `market_date(now)` at about engine.py:896, before line 1020, and that raises `ValueError` on a naive timestamp.
- It is not on `rebuild_portfolio`, `build()` or any other boot or replay path.
- The replay in section 4 ran `build()` and three ticks without a raise.

**R10**
- `sorted(dict.items(), key=date)` and `statistics.median(generator)` both sit behind `len(behind) >= 2`.
- No new exception type is reachable.

## 4. Live-ledger replay

1. **Environment check.** None of `WEBULL*`, `PG*`, `DATABASE*`, `TBOT_*` or `OPENROUTER*` was set.
2. **Copy.** I opened `~/.trading-bot/tbot.sqlite3` **once**, with `mode=ro`. I copied it with the SQLite backup API to `<worktree>/.vtmp_def2v_ledger/tbot.sqlite3` (164,589,568 bytes).
3. **Import.** I changed into the copy's folder, which has no `.env`. `tbot` was imported from the worktree's `src`, confirmed from `tbot.__file__`.
4. **`load_fills(strict=True)`:** 53 rows.
5. **`rebuild_portfolio(connect(copy), 1000.0)`: ok.** Cash 934.5101, 15 position entries, 0 open.
6. **`build(env={TBOT_DATA_DIR, TBOT_SQLITE_PATH, TBOT_PROFILE=paper}, read_only=True)`: ok.**
   - The broker was `StrandedBookBroker`, so no venue was armed.
   - It logged "replayed 50 fills from the ledger: cash $934.51, 0 open".
   - It logged the known ERROR lines: 3 cross-venue simulator fills skipped, and DESK HALTED AT BOOT because no venue was armed. These are the same lines round 1 and the DEF-6 verifier recorded.
7. **Stubbed ticks on the built app**, with `fetch_chain` returning `None` and `fetch_news` returning an empty list. None raised, and every tick ran at level L0 with 0 orders.

   | tick at | calendar lines recorded |
   |---|---|
   | 2026-09-25 | none |
   | 2026-10-05 | `deliveries calendar: CALENDAR_STALE: Q3 2026 deliveries was pencilled in for 2026-10-02 …`, which `_refusal_code` files as NO_CANDIDATE |
   | 2026-12-11 | the deliveries line, plus `macro calendar: CALENDAR_STALE: the calendar ends at CPI Dec on 2026-12-10 …` |

8. **Live comparison.** One read-only curl to `/api/account` returned cash 934.5100552, which matches to the cent.
9. **Cleanup.** I deleted the copy directory, including every file `build()` wrote beside it.

**boot_replay_on_ledger_copy: ok**

## 5. Open items (not blocking)

**O1. Time-critical: the earnings calendar now has no advance warning anywhere.**
- E1 used to read the wall clock, which would have turned the suite red on 2026-10-07. That was 14 days before the unconfirmed `Q3 2026 earnings` entry goes blind at 2026-10-21 16:05 ET. The entry's own source line says "the aggregators say 2026-10-28".
- From that moment, R17 refuses **every** entry intent until `TSLA_SCHEDULE` is refreshed.
- N1 was right to take the time bomb out of the merge gate, but nothing replaced the lead time:
  - `Engine.tick`'s runtime check covers deliveries and macro only, and fires only *after* a calendar has run out.
  - R17's refusal appears on the day itself.
- **Action:** before 2026-10-21 16:05 ET, someone must either refresh or confirm the Q3 earnings entry, or add a non-failing lead-time runtime warning.
- **Not verified:** Tesla's announced date.

**O2. Time-critical: from 2026-10-02 09:01 ET the live process writes one NO_CANDIDATE `rejection` row every cycle** (confirmed on the real line).
- From 2026-12-10 08:30 ET it writes two per cycle.
- This continues until `TSLA_SCHEDULE`'s Q3 deliveries entry is replaced or confirmed.
- The prefix N2 asked for is present. Mapping it in `_refusal_code` to `CALENDAR_STALE` is an app.py follow-up for the group that owns app.py.
- W3's name ("does_not_masquerade_as_no_candidate") overstates what it proves today. It proves the prefix exists; the row is still filed as NO_CANDIDATE.
- No trading decision reads these rows.

**O3. N1 does not catch the macro alarm being put back on the wall clock (MN1c).**
- N1 names three tests explicitly rather than scanning for them.
- Its pinned dates, 2026-09-28 and 2026-10-08, fall before the macro lead window, which opens about 2026-11-10.
- This is harmless until November.

**O4. T2 cannot satisfy "fails under M1 and M10", by construction** (section 2a). It is genuine for the direction its name claims.

## 6. Hygiene

- **The live bot.** I did not stop, restart or reconfigure it. My only contact was one read-only curl to `/api/account`. I opened no `.env` and no plist.
- **Orders and processes.** I placed, cancelled, amended and previewed no order. I resumed no process.
- **Git.** I did not merge, rebase or push.
  - The worktree went detached to 0b9ea4b, then to the unreferenced trial commit `96d61ab`, then back to 0b9ea4b.
  - Finally I switched it to its own branch, `worktree-wf_14fd637c-078-2`, to commit this file.
  - `96d61ab` has no ref, so git will garbage-collect it.
- **Mutants.** Every mutant was restored byte-identically, and the driver asserted this.
- **Deleted.**
  - The ledger copy directory.
  - Every `__pycache__`, `.ruff_cache` and `.pytest_cache` directory in the worktree.
  - My scratchpad files (`def2v_*`).
- **Shared checkout.** I briefly made a byte-identical copy of round 1's notes there, as `fix-DEF-2-verify.round1.md`. When the harness refused the shared-path write, I removed that copy. The shared checkout is as I found it.
