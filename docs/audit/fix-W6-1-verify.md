# Independent verification: fix group W6-1

**Commit verified:** `36b6461a0dc28b6ae4a7c651fb079134ffc3df98` — "Fix W6-1 review
findings: correct the Cboe lookahead claim, give the weekday test teeth"
(checked out detached in my own worktree; not merged, not rebased onto
`base_tsla`, no branch moved).

**Scope claimed:** fixes for `docs/audit/BLIND-RUN-BCD-W6.json` survivors
`replay-book` index 0-15, all in `src/tbot/research/option_book_replay.py`.
Diff range against the pre-group merge base `bdfe5db` (through the parent
commit `9698af8` which did the bulk of the work, and `36b6461` which answered
two review findings on top of it):

- `src/tbot/research/option_book_replay.py`: +451/-69 lines
- `tests/test_recorded_book_replay_clock_and_tiers.py`: new file, 606 lines, 18
  test functions
- `tests/test_option_book_replay.py`: 4-line comment fix (weekday text)

I did not read `docs/audit/W6-*-recheck-*.md` or any other agent's prose about
this group before running the checks below. What follows is what I ran and
observed.

## 1. ruff

```
python -m ruff check src tests scripts
```
Result: **All checks passed!** (clean across the whole tree, not just the two
changed files — the commit message's claim that repo-wide `ruff check .`
failures are pre-existing and unrelated to this group is moot for this
narrower `src tests scripts` invocation, which is fully clean.)

## 2. Full suite

```
python -m pytest -q -p no:randomly --junitxml=<scratch>/junit_w6_1.xml tests
```
Result (from the junitxml attributes, not a summary line):
**tests="4529" errors="0" failures="0" skipped="9"**, time 196.9s. Exit code 0.

This matches the commit message's own claim (4,529 tests, 0/0, 9 skipped, same
count as the parent commit) — independently reproduced, not taken on the
author's word.

## 3. Mutation-proof every test in the new file

All 18 tests in `tests/test_recorded_book_replay_clock_and_tiers.py` were run
against the code as committed (all pass, confirmed with a standalone run of
that file plus `test_option_book_replay.py` — 61 tests, all green). I then
reinstated each of the 16 named defects (survivors 0-15) one at a time,
directly in `src/tbot/research/option_book_replay.py` (or, for finding 15,
`tests/test_option_book_replay.py`), ran the specific named test, confirmed it
**fails**, and restored the file from a byte-exact backup before moving to the
next. After every mutation the file was diffed against the original and
confirmed identical (`diff` exit 0) before restoring.

| finding | test | mutation reinstated | result |
|---|---|---|---|
| 0 | `test_a_cboe_row_lands_on_the_same_instant_however_its_duplicate_key_is_kept` | `effective_at` subtracts from `taken_at` instead of `ingest_ts` (the double-subtraction) | FAILS: placed -30s off true, as predicted |
| 1 | `test_what_live_had_in_hand_is_indexed_on_ingest_not_on_the_vendor_stamp` | `live_view` keyed on `taken_at` instead of `ingest_ts` | FAILS: 10 moves instead of 8 |
| 2 | `test_a_recording_that_stops_before_the_flatten_is_data_end_not_an_overnight_exit` | removed the `market_date(at) != session: continue` guard | FAILS: ladder closes on Friday's bid instead of DATA_END (companion direction test `test_a_session_recorded_to_the_close_still_closes_that_session` stayed green under the same mutation) |
| 3 | `test_the_per_arm_ladder_stats_say_they_include_degraded_windows` | forced `flagged = []` in `verdict()` | FAILS: the INCLUDES/excluding-DEGRADED blocks vanish from the text |
| 4 | `test_an_unrecorded_hour_right_after_the_entry_is_a_degraded_window` | gaps measured only between observations, entry stamp dropped | FAILS: max_gap_s 60.0 instead of 5340.0 |
| 5 | `test_the_paired_headline_never_subtracts_a_simulator_exit_from_a_venue_one` | `_headline()` always returns every closed trip regardless of tier | FAILS: paired.n == 4 instead of 2 (companion `test_a_single_tier_study_keeps_its_headline` stayed green) |
| 6 | `test_a_simulator_fill_is_not_scored_as_an_out_of_sample_clock_check` | removed `_real_venue` filter in `alignment_check` (own.n 6 vs 3) **and** separately in `RecordedExitStudy.clock_check` (n=3 vs n=2 on each side) | FAILS both times, tested as two separate mutations |
| 7 | `test_a_leave_one_out_total_of_zero_does_not_keep_a_negative_sign` | reinstated `(low>0)==(high>0)` | FAILS: sign_survives_one_trip True instead of False |
| 8 | `test_a_refused_row_is_counted_once_however_many_trips_read_it` | summed `observations_undateable`/`observations_out_of_order` per trip instead of once per (occ_symbol, session_date) | FAILS: "2 row(s) refused" instead of "1" |
| 9 | `test_a_venue_line_counts_the_same_trips_its_dollars_come_from` | printed `arm.covered` instead of `arm.ladder_closed` beside the dollar figure | FAILS: "1 closed by the ladder" instead of "0" |
| 10 | `test_an_unreadable_book_file_is_reported_and_degrades_its_day` | removed the `skipped.append(...)` call in `iter_book_snapshots` | FAILS: `skipped` list stays empty (companion `test_a_clean_book_marks_nothing_degraded_for_lost_files` stayed green) |
| 11 | `test_the_clock_check_reads_the_book_at_the_fill_and_not_after_it` | removed the `at <= trip.opened_at` / `at <= trip.closed_at` time guards on `entry_view`/`exit_view` | FAILS: book_ask_at_entry reads a later price (1.6 instead of 1.12) — this is the finding that was previously a **decorative-test gap** (no assertions existed at all); the new test now genuinely guards it |
| 12 | `test_a_trip_row_that_crosses_a_session_prints_the_date_it_sold_on` | `_when()` always formats `%H:%M:%S`, dropping the date branch | FAILS: "2026-09-22" missing from the bot/ladder lines |
| 13 | `test_a_ledger_path_with_a_hash_is_opened_read_only_and_not_truncated` | reverted to unencoded `f"file:{path}?mode=ro"` | FAILS: `pytest.raises(OperationalError)` — DID NOT RAISE, i.e. the '#'-truncated path was opened read-write |
| 14 | `test_a_study_with_no_closed_trip_does_not_claim_a_blend_of_zero_tiers` | removed the `"" if not venues` branch | FAILS: "(entries BLEND 0 venue tiers: )" reappears |
| 15 | `test_the_fixture_session_comment_names_the_right_weekday` | reverted the fixture comment to "2026-09-18 is a Thursday" | FAILS on the source-text half of the assertion |

**16 of 16 claimed survivors mutation-proven. Zero decorative tests found** —
every test that guards a specific finding genuinely fails when that finding's
code is reinstated, and every "other direction" companion test (2, 5, 9, 10)
stayed green under the same mutation, confirming the guard doesn't
over-trigger. Finding 11 is notable: it converts a previously-absent
assertion (a real decorative-test gap per the survivor list) into a test that
now actually fails on the lookahead it claims to guard.

All mutations were applied to a copy-verified original (`diff` against a
pre-mutation backup, exit 0, after every restore). The worktree's tracked
files are unmodified from the commit as checked out.

## 4. Call path trace from `tbot.app:main`

```
grep -rln "from tbot.research.option_book_replay|import tbot.research.option_book_replay" src scripts tests
  -> scripts/replay_recorded_book_exits.py
  -> tests/test_recorded_book_replay_clock_and_tiers.py
  -> tests/test_option_book_replay.py
```

`src/tbot/research/intraday_exit_replay.py` **mentions** the module only in
docstrings (three hits), and does not import it. Grepping `src/tbot/app.py`
for any reference to `option_book_replay` or the script: no hits. `tbot.app`'s
only relevant entry points are `main()` (line 5071) and `build()` (line 3978);
neither imports, calls, or transitively reaches
`tbot.research.option_book_replay`. **This module has no path from
`tbot.app:main` to production code, live or boot.** It is reached only by
`scripts/replay_recorded_book_exits.py` (a manual research tool) and the two
test files. This matches the commit's own claim and the survivor list's
provenance note ("Research only... the module is imported only by
scripts/replay_recorded_book_exits.py and tests").

Given that, the CLAUDE.md instruction to trace every caller "especially boot
and replay paths" is satisfied by the negative result: there is no caller in
`app.py`, so this fix cannot affect `rebuild_portfolio` or `build()` through
any import chain. I verified `rebuild_portfolio`/`build()` directly anyway
(step 5) rather than relying on the absence of an import chain alone.

## 5. Live ledger replay (`rebuild_portfolio` then `build()`)

Copied `~/.trading-bot/tbot.sqlite3` (live, mode=ro source) **once** into
`<scratch>/replay_data_dir/tbot.sqlite3`, pointed a fresh `python -m tbot.app`
invocation at it via `TBOT_DATA_DIR=<scratch>/replay_data_dir`,
`TBOT_DRY_RUN=true`, and ran:

1. `app.load_config(env)` + `connect`/`migrate` on the copy
2. `app._read_ledger_at_boot(conn)` then `app.rebuild_portfolio(conn,
   capital, fills=boot_fills)` — the exact boot sequence at `app.py:4946-4948`
3. `app.build(env)` — the full assembly

No Webull env vars were present in this process's environment (verified with
`env | grep -i webull` before running), so `_WEBULL_ARMED_AT_START` (a
module-level constant frozen at import time, before `build()`'s own
`load_dotenv()` call) evaluated `False` for this process, and `_live_broker`
never attempted a network connection — no order path was touched, consistent
with the safety constraints.

**Result: both steps completed without raising.**

```
REBUILD_PORTFOLIO: ledger_unreadable = None
REBUILD_PORTFOLIO: ok, cash = 934.5100551999999 positions = 15
BUILD: ok, portfolio cash = 934.5100551999999
```

The replay reproduced the known, already-documented 2026-09-22 cross-venue
mismatch (3 simulator fills refused against webull-held lots, logged and
skipped per the existing "reconcile by hand" path) and the expected
DESK-HALTED-AT-BOOT state (no venue armed in this process, by design) — both
pre-existing, expected behaviours of this ledger and unrelated to the W6-1
diff. Neither is a traceback; both are the documented degraded-mode paths
(`_desk_broker`, "never raise, always halt and report"). No exception
propagated out of `rebuild_portfolio` or `build()`.

The ledger copy and its containing scratch directory were deleted
immediately after this step (`rm -f .../ledger_copy_w6_1.sqlite3` and `rm -rf
.../replay_data_dir`), confirmed absent by directory listing.

## 6. Worktree hygiene

`git -C <worktree> status --porcelain --ignored` after all mutation
round-trips and the ledger replay: only ignored cache directories
(`.pytest_cache/`, `.ruff_cache/`, `**/__pycache__/`) — no stray tracked-file
changes, no leftover probes, no ledger copy. HEAD remains detached at
`36b6461a0dc28b6ae4a7c651fb079134ffc3df98`, unmodified, not merged, not
rebased, no branch moved.

## Verdict

- ruff: clean (`src tests scripts`)
- full suite: 4,529 tests, 0 failures, 0 errors, 9 skipped, exit 0
- 16/16 claimed survivors (replay-book 0-15) mutation-proven; 0 decorative
- call path: no production caller exists (`tbot.app:main` never reaches this
  module); confirmed by grep across src/scripts, not asserted
- ledger replay (`rebuild_portfolio` then `build()`) against a real copy of
  the live ledger: both **ok**, no raise
- worktree left clean

**safe_to_merge = true**
