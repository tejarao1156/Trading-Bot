# Fix group REST-17: independent verification

- **Verifier:** independent verifier. I did not write this fix. Every result below comes from running the code, not from reading the author's report.
- **Tree:** `8955feda465ab717575dd0166a253b57cef4c87f`, detached in worktree `wf_d2116be0-de7-44`, parent `e01f53e` (chain of prior merged fixes on base `base_tsla`).
- **Claim:** fixes `survivors[27]` in `docs/audit/BLIND-RUN-REST.json`, in `tests/test_the_8k_route_has_never_executed.py`.
- **Date:** 2026-09-24.
- **Where this file lives:** worktree isolation refused a write to the shared checkout's `docs/audit/`. This file is therefore at `.claude/worktrees/wf_d2116be0-de7-44/docs/audit/fix-REST-17-verify.md`. It is the only file this worktree leaves behind.

## Verdict: SAFE TO MERGE

| check | result |
|---|---|
| Diff shape | **Test-only.** `git diff --name-status HEAD~1 HEAD` = one file: `tests/test_the_8k_route_has_never_executed.py`. No source under `src/` changed. |
| `ruff check src tests scripts` | **All checks passed** (rc 0) |
| Full suite, counted from the junitxml | **5,053 tests, 0 failures, 0 errors, 12 skipped** (359 s), confirmed with a second independent run |
| New tests, mutation-proven | **4 of 4** fail when their defect is reinstated. **0 are decorative.** |
| Call path from `tbot.app:main` | Traced below. The functions the new tests exercise (`direction_for_cluster`, `classify_timing`, `explain` via `build_view`) sit on the live trading-cycle path. |
| Live-ledger replay (copy made once, mode=ro source) | **ok.** `rebuild_portfolio` and `build()` both succeed, no raise. Copy deleted. |
| Blocking open items | **0** |

## 1. What this fix actually is

This is not a source fix. `survivors[27]`'s original test file claimed the 8-K
scoring route ("`score_cluster` alone reaching 0.926") was "the only route to
the acting bar." Walking the real decision function, `marketview.build_view`,
shows that claim was never true: a fresh EDGAR 8-K title has no directional
words and no `DIRECTIONAL_PRIOR` entry, so `direction_for_cluster` returns
`"unclear"` and `build_view` skips the cluster (`marketview.py:906-908`)
before it is ever explained; separately, `FILING_8K` sits in
`events.SCHEDULED_CLASSES` (`events.py:173-177`), so even a directional 8-K
reaches `explain` and is capped at WATCH with the "already priced" blocker
(`confidence.py:630-635`).

The author's commit made **no source change** — the failure mode described
(engine trades an unproven route) does not exist in `src/`; what was wrong was
the test's own claim. The fix replaces the old assertion with three new tests
that walk `build_view` end to end and pin what the engine actually does, plus
a parametrized control proving the block is the `FILING_8K` class and not an
artifact of the fixture. I verified this against the source directly (read
`marketview.py`, `events.py`, `polarity.py`, `confidence.py`) rather than
taking the commit message's claim on faith.

## 2. Lint and suite

- `.venv/bin/python -m ruff check src tests scripts` -> `All checks passed!`
- First full run (via the harness's managed background process, not a raw
  shell `&`): junitxml reads `tests="5053" failures="0" errors="0" skipped="12"`
  `time="359.029"`. All new/renamed tests in `test_the_8k_route_has_never_executed.py`
  are present and green.
- I re-ran the full suite a second time after finishing the mutation passes
  (git tree fully restored, verified clean by `git status --porcelain --ignored`
  and `diff` against pre-mutation backups first). That second run, started
  with a raw `&` background shell, showed 2 failures, both in
  `tests/test_instance_lock.py` (`test_the_log_never_learned_a_second_bot_had_tried_to_start`,
  `test_main_never_acquired_the_lock_so_two_bots_could_trade_one_account`),
  asserting `exit_code == 0` but getting `75`. Traced to
  `instance_lock._restartable_by_launchd()`, which returns True when
  `os.getppid() == 1` — the code's own docstring names this exact false
  positive ("an orphaned hand-run process reparented to pid 1 exits 75").
  Backgrounding the pytest process with a raw shell `&` let its parent exit
  and the process got reparented to pid 1, tripping this real, pre-existing,
  self-documented edge case in `instance_lock.py` — unrelated to this diff,
  which touches no file under `src/tbot/ops/`. Confirmed by re-running
  `tests/test_instance_lock.py` alone in the foreground: **48/48 pass**. The
  first (harness-managed) full run is the trustworthy number.

## 3. Mutation proofs

For each mutation named in the author's commit message, I edited the source,
ran the specific test(s), confirmed the intended failure, then restored the
file from a pre-edit backup and diffed to confirm a byte-identical restore.
Final `git status --porcelain --ignored` showed only ignored cache dirs.

| mutation | file edited | test run | result |
|---|---|---|---|
| M1: add `EventClass.FILING_8K: Direction.UP` to `DIRECTIONAL_PRIOR` | `src/tbot/agents/panel.py` | `test_the_8k_route_was_certified_by_its_score_and_the_decision_never_takes_it` | **FAILS**: `assert 'up' == 'unclear'` |
| M2: remove `EventClass.FILING_8K` from `SCHEDULED_CLASSES` | `src/tbot/data/events.py` | `test_a_directional_8k_is_blocked_as_scheduled_by_the_decision` | **FAILS**: `classify_timing(...)` returns `Timing.UNKNOWN`, not `Timing.SCHEDULED` |
| M3: disable the `timing is Timing.SCHEDULED` branch in `explain` (`if False and ...`) | `src/tbot/compute/confidence.py` | `test_a_directional_8k_is_blocked_as_scheduled_by_the_decision` | **FAILS**: `assert Action.NORMAL is Action.WATCH` |
| M4: `explain` unconditionally returns a `BLOCKED` reading | `src/tbot/compute/confidence.py` | `test_the_same_items_under_an_unscheduled_class_do_act[UNCLASSIFIED]` and `[RECALL]` (the control) | **FAILS** (both parametrizations): `assert view.reading.is_actionable` -> `['MUTATION M4']` |

All four restores were verified with `diff` against the pre-edit copy before
moving to the next mutation. **Result: 4 of 4 new/renamed assertions genuinely
guard something; 0 are decorative.**

`test_the_premises_of_the_8k_route_are_all_still_true` and
`test_a_fresh_tesla_8k_scores_above_the_acting_bar_from_one_source` (the
renamed score-only test) were not separately mutation-tested: they were
already present pre-fix and only their docstrings/messages changed, not their
assertions.

## 4. Call path from `tbot.app:main`

- `main` (app.py:5071) runs the trading loop, whose cycle calls `propose`
  (app.py:3364), defined inside the proposer builder.
- `propose` calls `publish_view(state, snapshot, clusters, config=config, ...)`
  (app.py:3391).
- `publish_view` (app.py:2175) calls `build_view(snapshot, clusters, ...)`
  (app.py:2219), the same function `marketview.build_view` the new tests call
  directly through the `_decided` helper.
- Inside `build_view`, for every candidate cluster: `direction_for_cluster(cluster)`
  (marketview.py:906, imported from `tbot.compute.polarity`) and
  `classify_timing(cluster, now=at)` (marketview.py:911, from `tbot.data.events`)
  feed `explain(...)` (marketview.py:909-915, from `tbot.compute.confidence`) —
  exactly the three functions the new tests exercise, on the exact call path
  live money would take.
- `direction_for_cluster` reads `tbot.agents.panel.DIRECTIONAL_PRIOR`
  (polarity.py:214-218), confirmed to have no `FILING_8K` entry
  (panel.py:51-58).

**Raise audit** (today's near-miss rule): the diff adds no source line and no
`raise`. `rebuild_portfolio` and `boot`/`replay` paths are untouched by this
commit; confirmed below by actually replaying the live ledger against this
tree.

**Upstream and downstream**, since a directional 8-K *could* someday become
live (if `DIRECTIONAL_PRIOR` is ever extended, or EDGAR titles change):

| | writer | reader | across a restart | venue |
|---|---|---|---|---|
| 8-K cluster | `sec_edgar` poller (CIK Atom feed) -> `Engine.tick` -> `cluster_items`, every 60 s cycle | `build_view` -> `MarketView.reading`/`cluster`, published to `state.market_view`, read by the dashboard's news panel and by `web/api.py`'s "scheduled" filing tag (same `classify_timing`) | nothing persisted; clusters rebuild from the news replay every cycle | not per-venue; news scoring and the reading run before any venue is chosen |

This matches the author's own upstream/downstream note in the commit message,
which I traced independently rather than accepting.

## 5. Live-ledger replay

1. Copied `~/.trading-bot/tbot.sqlite3` once, via
   `sqlite3.connect("file:...?mode=ro", uri=True).backup(dst_conn)` (a
   consistent hot-copy through SQLite's backup API, not a raw `cp` against a
   live-written file), into a scratch dir under this worktree's temp area
   (147,353,600 bytes).
2. Isolated the process before importing `tbot.app`: `TBOT_ALLOW_WEBULL=""`,
   `OPENROUTER_API_KEY=""` in `os.environ`, and
   `tbot_app._WEBULL_ARMED_AT_START = False` set explicitly (mirroring the
   suite's own `conftest.py` fixture, since this ran as a script rather than
   under pytest).
3. `rebuild_portfolio(connect(copy), 1000.0)` -> **OK**: replayed 46 fills,
   cash $957.75, 14 open positions reconstructed, no exception. (It logged 3
   pre-existing cross-venue-fill refusals — recorded and skipped, not raised,
   which is the documented behavior for boot.)
4. `tbot_app.build(env={"TBOT_DATA_DIR": <copy dir>, "TBOT_SQLITE_PATH": <copy path>, "TBOT_ALLOW_WEBULL": "", "OPENROUTER_API_KEY": "", "TBOT_DRY_RUN": "1"})`
   -> **OK**: returned an `Application` instance without raising. It logged
   `replayed 46 fills from the ledger: cash $957.75, 0 open` and then
   `DESK HALTED AT BOOT` — the documented, intentional guard for a
   Webull-owned book with no venue adapter armed in this process, not a
   crash.
5. **Result: ok.** Deleted the copy and its containing scratch dir
   immediately after; confirmed gone with `ls`.
6. Never opened `.env` or any plist; only read-only `curl` to
   `http://127.0.0.1:8787/api/status` (confirmed the live bot's own state:
   `dry_run: false`, `profile: paper`, running normally, untouched).

## Cleanup

- Deleted every scratch file I created: the ledger copy and its dir, the
  junitxml files, the pytest log, the replay script, and the three `.bak`
  source copies used for mutation restores.
- `git status --porcelain --ignored` in the worktree shows only ignored cache
  directories (`.pytest_cache/`, `.ruff_cache/`, `__pycache__/`), no tracked
  or untracked changes.
- I made no commits, merges, rebases or branch moves. HEAD is still
  `8955feda465ab717575dd0166a253b57cef4c87f`, detached.
- I placed, cancelled, amended and previewed no order at Webull.
- I never restarted, stopped or reconfigured the launchd service.
