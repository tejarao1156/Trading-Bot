# Fix W5-1: independent verification (round 2)

> **Where this file is.** The requested path was `<main checkout>/docs/audit/fix-W5-1-verify.md`. Worktree isolation refused that write, so this file is at the same relative path inside the verifier's worktree, `.claude/worktrees/wf_282bf6b5-170-2/docs/audit/fix-W5-1-verify.md`.
>
> The main-checkout file of that name still holds the round-1 verdict for `d88db16`. It is byte-identical to `fix-W5-1-verify.round1.md`, so copying this file over it loses nothing.

- **Commit verified:** `fb46f46`, checked out detached in the verifier's worktree `wf_282bf6b5-170-2`.
  - This is `ae9b0cc` (fix), then `d88db16` (review fix), then three merges of `base_tsla`.
  - Merge base with `base_tsla` is `af45f07`.
  - `base_tsla` has since moved to `b0c75cf` (W2-12). That commit touches only `src/tbot/data/rates.py` and its own tests, so it does not overlap W5-1's files.
- **Diff under test:** `af45f07..fb46f46`, 21 files.
  - 5 source files: `web/api.py`, `web/static/index.html`, `compute/watchlist.py`, `learning/loop.py` and `storage/news_store.py`.
  - 16 test files, including `tests/page_harness.py`.
- **Claims:** survivors 0-3, 5-12, 16-41, 44, 46-48, 50-59, 61-63, 65 and 66 of `docs/audit/BLIND-RUN-BCD-W5.json`.
- **Method:** I ran the code. I did not rely on the author's report.

## Verdict: SAFE TO MERGE

All five checks passed. Three claimed items are not fully fixed. Each one is openly carried as a strict xfail, so the tracker must keep them open (section 5). None of the three makes the app worse.

| Check | Result |
|---|---|
| `ruff check src tests scripts` | clean ("All checks passed!") |
| Full suite, counted from `--junitxml` | **4834 tests, 0 failures, 0 errors, 12 skipped**, 274 s |
| New test functions | 124 |
| Mutation-proven | **124 of 124** |
| Decorative tests (pass both ways) | **0** |
| Call path from `tbot.app:main` | traced, and exercised by a real `run_once` on the ledger copy |
| Boot replay on a ledger copy | **ok** |

## 1. Lint and suite

- `ruff check src tests scripts` printed "All checks passed!".
- The full suite ran with `-p no:randomly --junitxml`. Totals from the junit testsuite element: tests=4834, failures=0, errors=0, skipped=12.
- The 12 skips are the 9 baseline skips plus the 3 strict xfails in this group.

## 2. Mutation testing

**Setup.** Mutations ran in private scratch copies of `src` and `tests` inside the worktree (`.zz_w51v/`, now deleted). Every copy was diffed against the worktree before use. Each mutation reinstated the defect or applied an over-fix, ran the named test files, and restored the file. Results were counted from junit.

**Whole-file reverts to `af45f07`.** Baseline: 160 cases in the group's 15 test files, 0 failed, 3 xfail.

| Reverted file | Failing tests |
|---|---|
| `news_store.py` | 2 |
| `loop.py` | 2 |
| `watchlist.py` | 3 |
| `api.py` | 61 |
| `index.html` | 39 |

**Targeted mutations.** About 110 single-defect mutations, one or more per claimed survivor. Each reinstated only that defect, or applied an over-fix for the other-direction tests.

- 121 of the 124 new tests fail under at least one targeted mutation.
- The other 3 fail when their file is reverted:
  - `test_every_leg_field_webull_serves_has_a_reader_in_the_page`
  - `test_the_loops_gap_is_what_the_panel_serves_even_when_the_quote_agrees`
  - `test_the_potential_counts_say_what_they_covered`
- Every other-direction test ("still ...") failed under an over-fix. Examples:
  - `tenor_floor=9999`
  - `lean None when cv==pv`
  - `ask*100 < 0`
  - `_lab_due` forced False
  - `Limit le=10`
  - lab miss counted on every due cycle
  - watchdog made eager
  - "api unreachable" renamed to "slow"
  - `/api/market` stale forced True
  - residual halved
  - mandate `elsewhere` counting Webull positions
  - the venue-status writer removed from the docstring
- The two formerly decorative page tests now fail on the triage's own mutations:
  - `test_the_restatement_renderer_was_guarded_by_a_substring_only` fails when the element id is renamed to `learnrestate2`.
  - `test_the_provenance_cell_was_guarded_by_a_substring_only` fails when the provenance cell is made constant.

**The 3 strict xfails.** Each was checked by applying the missing fix. Each xfail then fails as a strict XPASS, and a test outside the group that pins the old value fails too:

| Survivor | Missing fix applied | The xfail that fails | Outside test that fails |
|---|---|---|---|
| 1, delta band | R4 band applied in `_blocker_flow` | `test_the_flow_factor_was_read_off_a_contract_outside_the_delta_band` | `test_watchlist.py::test_the_flow_factor_on_the_blockers_panel_was_a_hardcoded_constant`, plus 2 in `test_the_blockers_panel_names_the_source_list_not_the_story.py` |
| 8 | `remaining = capital - committed - elsewhere` | `test_positions_at_another_venue_were_left_in_the_remaining_float` | `test_webull_panel.py::test_a_simulator_position_is_counted_against_the_webull_mandate` |
| 63 | `connected = None` | `test_a_venue_nobody_checked_was_served_as_measured_disconnected` | `test_webull_panel.py::test_a_venue_nobody_has_checked_reads_as_connected` |

**Decorative tests: 0.** Every new test fails against at least one mutation.

## 3. Call path from `tbot.app:main`

`pyproject [project.scripts] tbot = "tbot.app:main"`, and `--serve` is the launchd path.

1. `main` (app.py:5071) calls `build()` (app.py:3978).
   - `build()` calls `LearningLoop.load()` (loop.py:1447).
   - `load()` calls `restate_path_performance` (loop.py:1554). This is the new ran/why report.
2. `main` calls `_serve` (app.py:5252-5253 and 5356).
   - The worker thread runs `_supervised(...).supervise`, which calls `Application.run_once` (app.py:1307, then 998).
   - `run_once` calls `self.dashboard.publish_cycle(result, marks=..., snapshot=..., clusters=...)` (app.py:1164). This is `DashboardState.publish_cycle`, with the new signals-identity witness and the lab witness via `_lab_due`.
   - The same cycle publishes `dashboard.protection` (app.py:1180) and `dashboard.mirror_status = self.mirror.status()` (app.py:1895). The mirror status feeds the derived "Postgres storage" row.
   - It also calls `_record_news` (app.py:1475), which calls `news_store.record_cycle` and then `_CLUSTER_SQL`. This is the new two-peak upsert.
3. The foreground runs `uvicorn.run(create_app(app.dashboard))` (app.py:5379).
   - Every changed endpoint, including `/api/watchlist`, calls `build_two_sided_watchlist`, then `build_watchlist(..., act_threshold=_threshold_in_force)`, then `_binding_constraint`.
   - `index.html` is served at `/` (api.py:6252). Its bootstrap is now `tick(); setInterval(watchRefresh, 1000)`.

**Raises.** No new `raise` statements. The two diff lines that contain the word are docstring text. No boot or replay path gains a raise.

## 4. Live-ledger replay

**Copy.** `~/.trading-bot/tbot.sqlite3` was opened `mode=ro` and copied once with the sqlite backup API into the worktree scratch directory.
- `lessons.json`, `calibration.json` and `opening_drive.json` were copied read-only beside it, so that `restate_path_performance` would take its real path.

**Isolation.**
- In-process sockets were blocked (`connect`, `create_connection` and `getaddrinfo` raise).
- `dotenv.load_dotenv` and `tbot.app.load_dotenv` were no-ops.
- `TBOT_*` and venue, database and LLM variables were stripped from the environment.
- `TBOT_DATA_DIR` pointed at the copy, with `TBOT_DRY_RUN=true`.
- `tbot` was imported from the worktree's `src`, which the harness asserted.

**Results.**
- `rebuild_portfolio(conn, 1000.0)`: ok.
  - cash 957.7500341999998, 0 open, realised -40.00, fees 2.2499658.
  - This matches the live read-only `/api/account` (cash 957.7500341999998, 0 open) to the cent.
- `build()`: ok in 0.1 s.
  - The only ERROR lines are the known pre-existing ones: "replay skipped 3 cross-venue fill(s)" and "DESK HALTED AT BOOT" (no venue adapter in the harness).
  - No traceback.
- `last_restatement`: `ran=True, why=None`, unchanged `[opening_drive, mean_reversion]`, `saved=False`.
- `create_app(app.dashboard)`: all 34 parameterless GET `/api/*` routes returned 200.
  - `/api/cycles?limit=0` and `/api/closed?limit=-2` returned 422.
  - `/api/closed?limit=200`, which is what the page sends, returned 200.
  - `/api/status` `market_open` = None before any cycle.
- `/api/webull`: 44 legs, residuals sum to $832.00.
- `_CLUSTER_SQL`: re-offering all 2,521 stored `news_cluster` rows changed 0 rows, so the upsert is idempotent on the real table.
- Two real `app.run_once()` cycles on the copy (network blocked, L0), with no traceback:
  - After each cycle, `_view` was published.
  - `signals_current` was True, then False, because at L0 `propose` was not called. That is the survivor-44 witness working.
  - `lab_due` was False and `lab_missed` was 0, so the halted-desk lab reads idle rather than DOWN.
  - All 34 routes still returned 200.
  - `/api/blockers` served `current_best=None` with the "no chain snapshot" verdict (survivor 51).
- The copy and every scratch file were deleted before finishing.

## 5. Open items: none blocking, but recorded

1. **Claimed but not fixed.**
   - **Survivor 8** is in the claim list, but `remaining` still ignores `committed_elsewhere`. It is a strict xfail, pinned the other way by `tests/test_webull_panel.py`.
   - **Survivor 1** is fixed except for R4's delta band. That part is a strict xfail, pinned by `test_watchlist.py` and `test_the_blockers_panel_names_the_source_list_not_the_story.py`.
   - **Survivor 63** is not fixed and is also a strict xfail.
   - The tracker should keep 8, 1 (delta band) and 63 open. They need the owner of the outside tests.
2. **Page renderings with no test.** Removing any of these fails nothing, across 84-126 cases including `test_dashboard_render.py`. The API halves are pinned.
   - the stranded "(its venue was never recorded)" suffix (survivor 0);
   - the "Counted N of M ... truncated" note on the potential box (survivor 53);
   - the DOWN colour and the DOWN count in the features title (survivor 10).
3. **Other-direction gaps with no test.**
   - Forcing `/api/confidence` `tradeable` to be always withheld (`too_old=True`) fails none of 122 cases. This is display only, not a trade gate.
   - `universe.truncated` constant False fails nothing.
   - Muting a non-simulated cross-venue row in the account split is unpinned. The label is pinned.
4. **`if(refreshing) return;` in `tick()` is dead code.** `tick` is the only caller and reschedules only in `finally`, so removing the line fails nothing. The no-overlap property is structural and is pinned through the bootstrap: `test_refreshes_cannot_overlap` fails when `refresh(); setInterval(refresh, 5000)` is restored.
5. **Partial news mutation.** Letting only `r_component` follow the capped peak is not detected, because the test's re-score differs in C/D. The full reinstatement, with all of R, C and D following the capped peak, fails both news tests.
6. **Cost not measured.** `/api/blockers` now walks the whole chain (`limit=len(snap.quotes)`, `admit_unknown_volume=True`) on each request before stopping at 400 candidates. I did not measure its latency on a full live chain.
7. **Process.** The session scratchpad is shared across agents. Another agent overwrote one of this verifier's driver scripts there and later wiped the directory mid-run. The whole mutation run was redone from a private directory inside the worktree, with a clean-copy diff before each use.

## Upstream and downstream

**Writers.**
- `publish_cycle` runs once per cycle from `run_once` and carries the signals and lab witnesses.
- `mirror_status`, `protection` and `venue_status` are also written by `run_once`.
- `_record_news` calls `record_cycle`, after the tick.
- `LearningLoop.load` calls `restate_path_performance` once at boot.

**Readers.**
- The changed endpoints are drawn by `index.html` on the refresh started by `tick()`, and the page header is checked every second by `watchRefresh`.
- `last_restatement` goes through `/api/learning` to `#learnrestate`.
- The raw news peak goes through `_recorded_news_ceiling` to `/api/blockers`.

**Across a restart.**
- The witnesses are memory only. They start as None / 0 / (), which means "treated as current", and the replay confirms a clean first publish.
- News peaks persist on disk.
- The restatement report is recomputed on every boot.

**Which venue is asking.**
- Protection rows and the mandate are per venue.
- A position with an unrecorded venue is now UNKNOWN and an alarm. It is no longer treated as the simulator.
- A compound venue label is split into its parts.
