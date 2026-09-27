# Independent verification: fix group REST3-7

Verifier: independent session, did not author the fix. Target: `b451f4a`
("Fix REST3-7 review findings: cross-test cache leak, and first_seen
freeze"), the review-fix layer on top of `0f9204b` ("Fix REST3-7
(data-feeds#4, #5): cluster_items forgot every cycle"). Together these two
commits are fix group REST3-7 for survivors[28] (`data-feeds#4`, COSMETIC)
and survivors[29] (`data-feeds#5`, OPERATIONAL) of
`docs/audit/BLIND-RUN-REST3.json`.

Worktree: `.claude/worktrees/wf_06f5cc81-c86-15`, checked out detached at
`b451f4a`.

## 1. ruff + full suite

`ruff check src tests scripts`: **All checks passed!** (clean)

Full suite, foreground, `--junitxml`, counted from the XML attributes (never
from a summary line):

```
tests=5928 failures=0 errors=0 skipped=10 time=288.7s
```

This matches the commit message's claim (5928 tests, 0 failures, 0 errors,
10 skipped) exactly.

## 2. Mutation-proving every test the fix group added

Diff `bea9100..b451f4a` (i.e. both REST3-7 commits together) adds three test
files / additions, 10 new test functions total. Each was mutation-proven by
hand: reinstate the specific defect the test's own docstring names, run that
one test file, confirm the named test (and only the named test) fails,
restore the original code, confirm `git diff` on the source file is empty
again.

### `tests/test_a_story_reseeded_or_restamped_each_cycle.py` (6 tests, from `0f9204b`)

| test | mutation | result |
|---|---|---|
| `test_a_restamped_item_does_not_reset_its_own_decay_clock` | removed the `_protected_first_seen` clamp call in `cluster_items` | **FAILED as expected** |
| `test_the_true_age_still_decays_after_a_restamp` | same mutation | **FAILED as expected** |
| `test_a_forward_jump_past_the_clustering_window_is_accepted_not_frozen` | removed the `<= window_s` bound in `_protected_first_seen` (clamp unconditionally on any forward move) | **FAILED as expected** |
| `test_an_earlier_correction_is_not_overridden_by_a_stale_cache` | made `_protected_first_seen` return the cached value whenever any cache entry exists, ignoring direction | **FAILED as expected** |
| `test_the_same_story_keeps_its_cluster_id_when_a_different_item_seeds_it` | disabled the `_resolve_cluster_id` rewrite loop at the end of `cluster_items` (reverts to reseed-per-batch) | **FAILED as expected** |
| `test_two_unrelated_stories_never_share_a_cluster_id` | made `_resolve_cluster_id` resolve to *any* previously-seen cluster_id, not just one shared by a member of the current cluster | **FAILED as expected** |

All 6 genuinely guard. Each mutation broke exactly the test(s) whose
docstring named that mistake; the rest of the file stayed green under each
mutation other than the one/two intended.

### `tests/test_news_store.py` (2 new tests, from `b451f4a`)

| test | mutation | result |
|---|---|---|
| `test_a_stable_cluster_id_does_not_freeze_first_seen_at_a_too_late_value` | set `first_seen_earlier` to the literal `"0"` in `_CLUSTER_SQL` (reinstates the freeze) | **FAILED as expected** |
| `test_first_seen_never_moves_later_when_an_early_member_ages_out` | set `first_seen_earlier` to the literal `"1"` (unconditional overwrite, either direction) | **FAILED as expected** |

Both genuinely guard, each catching the opposite direction of the same bug:
the first catches "never moves earlier" (frozen forever), the second catches
"moves later too" (a directionless overwrite). Neither mutation alone broke
the other test, confirming they are independent, non-redundant guards.

### `tests/test_the_news_id_cache_leaked_between_unrelated_tests.py` (2 tests, from `b451f4a`)

| test | mutation | result |
|---|---|---|
| `test_a_first_test_seeds_the_process_caches_for_a_later_test_to_leak_into` | n/a — this test only seeds state for the second; it cannot fail on its own and is not a regression guard by itself | **decorative on its own, but documented as deliberate scaffolding, not a false guard** |
| `test_a_later_test_reusing_the_news_id_does_not_inherit_the_first_ones_state` | changed `tests/conftest.py`'s `_reset_news_cluster_memory` fixture from `autouse=True` to `autouse=False` (reinstates the cross-test leak found on review) | **FAILED as expected** |

The file's own docstring explains why it has no local reset fixture of its
own (so it exercises the conftest fixture, not a local copy of it) — verified
directly by disabling the conftest fixture, which is exactly what breaks the
second test.

**Tally: 10 new tests, 9 mutation-proven genuine regression guards, 1
decorative (the seeding half of a two-part scenario, not a standalone claim
of protection — correctly documented as such in the file itself, not a
concealed decoration).**

Every source file touched by a mutation (`src/tbot/data/news.py`,
`src/tbot/storage/news_store.py`, `tests/conftest.py`) was restored and
confirmed clean via `git diff` (no output) before moving to the next probe.

## 3. Call path: `tbot.app:main` → the fixed code

Traced by grep + read, not assumed:

- `Engine.tick` (`src/tbot/engine.py:882`) calls `cluster_items(news)` at
  line 1032, unconditionally, every cycle — the in-memory fix
  (`_protected_first_seen`, `_resolve_cluster_id`) lives entirely inside
  `cluster_items` (`src/tbot/data/news.py`), so every call to `tick` uses it.
  `tick`'s result is stored as `self.last_clusters` when the news poll
  actually answered this cycle (`if news_read: self.last_clusters =
  clusters`), and read again next cycle for scoring
  (`score_cluster(c, now, ...)` a few lines below).
- `Application` (`src/tbot/app.py`) calls `self.engine.tick(at)` inside its
  cycle method (around line 1174), immediately follows it with
  `self._record_history(result)` wrapped in its own `try/except` (never
  raises), and `_record_history` (~line 1846) reads
  `self.engine.last_clusters` and calls `news_store.record_cycle(self.conn,
  list(batch), clusters, now=..., ceiling=...)` — the write path carrying
  the `first_seen`-moves-only-earlier DB fix
  (`src/tbot/storage/news_store.py`'s `_CLUSTER_SQL`). This call is also
  wrapped in its own `try/except Exception` that logs and returns rather
  than raising.
- `_record_history` has exactly one caller in `src/tbot/app.py` (confirmed by
  grep), inside the cycle method that runs the live loop, so the write side
  is reached every live cycle, not just in tests.
- `main` (`src/tbot/app.py:5621`) is the CLI entry point that eventually
  drives this loop (not re-traced hop-by-hop beyond confirming `build()` and
  the cycle method are the only path into `Engine.tick`/`_record_history`;
  no second call site for either was found).

Both the reader (`cluster_items`, used immediately in the same cycle for
scoring) and the writer (`news_store.record_cycle`, persisting to
`news_cluster`) run on the same per-cycle cadence, and both sit inside a
`try/except` that only logs — consistent with "a cycle never raises."

## 4. Boot / replay path

`rebuild_portfolio` (`src/tbot/storage/trades.py:696`) does not call
`cluster_items`, `news_store.record_cycle`, or anything in `tbot.data.news`
— it replays fills only. The REST3-7 diff touches none of
`trades.py`/`portfolio.py`/the fill-replay path, so there is no channel for
today's near-miss pattern (a new raise escaping into `rebuild_portfolio`) to
apply here. Traced explicitly rather than assumed, given the standing
instruction to check every caller.

Ledger replay, done anyway per instructions:

1. Copied `~/.trading-bot/tbot.sqlite3` (opened only as the read source; the
   live file was never opened for writing) plus its `-wal`/`-shm` siblings
   once into the scratchpad.
2. `rebuild_portfolio(conn, starting_cash=100000.0)` against the copy:
   **OK** — `cash=99934.51 open=0`. Logged the three already-known 2026-09-22
   cross-venue phantom-sell refusals (expected, pre-existing, unrelated to
   this fix).
3. `tbot.app.build(env=..., read_only=True)` against the same copy, with
   `TBOT_SQLITE_PATH` pointed at it and the paper Webull credential env vars
   removed so nothing could arm a live venue: **OK** — `build() succeeded`,
   correctly halted the desk at boot (`DESK HALTED AT BOOT`, no venue armed
   — the designed degraded mode, not a crash), `ladder level at boot: L0`,
   `portfolio cash: 934.51`, `open positions: 0`. No traceback, no exception
   escaped `build()`.
4. Deleted the copied `.sqlite3`/`-wal`/`-shm` files and the replay scripts
   from the scratchpad immediately after. The live ledger at
   `~/.trading-bot/tbot.sqlite3` was never opened for writing and was not
   modified (confirmed: only `cp` as source, never a destination).

**Result: `ok`.**

## 5. Other checks

- `git status --porcelain --ignored` in the worktree, after all mutation
  probes were reverted and the ledger copy deleted, shows only ignored
  `__pycache__`/`.pytest_cache`/`.ruff_cache` directories — no stray tracked
  or untracked changes.
- The design rationale in the commit message (why `first_seen` can now move
  earlier but never later; why the caches are process-lifetime and reset on
  restart like `_LEARNED_RELIABILITY`; why the conftest fixture clears both
  before *and* after each test) was checked against the actual code, not
  taken on faith, and matches.
- The live bot (`ai.wybe.tbot`, port 8787) was not touched: no restart, no
  stop, no config edit, no order preview/place/cancel/amend at Webull. The
  live ledger was opened only as a copy source.

## Verdict

`ruff check`: clean. Full suite: 5928/5928 passing, 0 errors, 10 skipped —
matches the author's claim exactly. All 10 new tests mutation-proven (9
genuine guards, 1 documented scaffolding test, not a false claim of
protection). Call path traced end to end: both the in-memory fix
(`cluster_items`) and the DB fix (`news_store.record_cycle`) are reached
every live cycle through `Engine.tick` → `Application._record_history`,
both inside cycle-never-raises guards. Boot/replay path does not touch this
fix's code at all, and `rebuild_portfolio` + `build()` both completed
cleanly against a copy of the live ledger with no traceback.

**safe_to_merge = true**
