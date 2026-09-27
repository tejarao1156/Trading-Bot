# Independent verification: REST3-20 (survivors[11], app-1#14)

Commit verified: `9871889` ("Guard REST3-20 (app-1#14): prove _record_news
forwards the cycle's own confidence ceiling"), checked out detached in my own
worktree at `/Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git/.claude/worktrees/wf_06f5cc81-c86-21`.

Survivor claimed fixed (from `docs/audit/BLIND-RUN-REST3.json`, `survivors[11]`,
id `app-1#14`): "No test drives `_record_news` at a low-ceiling level and
checks the stored cluster confidence." Location named:
`src/tbot/app.py:1694-1697` (the finding's line numbers are stale relative to
current `app.py`; the live code is at `_record_news`, `app.py:1820-1875`, with
the forwarding lines at `1863-1866`).

The commit's own claim: this was a missing regression test, not a live
defect — `app.py` is unchanged, only a new test file
(`tests/test_record_news_was_never_driven_at_a_low_ceiling.py`) was added.
I did not trust that claim and re-derived every number below myself.

## 1. ruff check src tests scripts

```
All checks passed!
```
Clean, on the checked-out commit, run in this worktree.

## 2. Full suite (--junitxml, counted from the XML, not a summary line)

Ran in the foreground, waited for completion (~8 min):

```
tests   5968
failures 0
errors   0
skipped  10
```

Matches the commit message's claimed "5968 tests, 0 failures, 0 errors, 10
skipped" exactly. junit file was written to my scratchpad and deleted after
counting (see cleanup note at the end).

## 3. Mutation-proving the new tests

The commit touches **no production code** — `src/tbot/app.py` is not part of
this diff at all. `git show --stat 9871889` shows only one file changed:
`tests/test_record_news_was_never_driven_at_a_low_ceiling.py` (131 insertions,
0 deletions, new file). So the mutation target is the pre-existing code the
new test exercises, not anything this commit wrote.

I reinstated the exact historical mistake the commit's message and the
method's own docstring name — hardcode `ceiling = 1.0` and drop the
`result.level` read, replacing the block at `app.py:1863-1866`:

```python
# before (current code)
now = result.at if result is not None else dt.datetime.now(dt.UTC)
ceiling = 1.0
if result is not None and result.level is not None:
    ceiling = float(getattr(result.level, "confidence_ceiling", 1.0))

# mutant (reinstated defect)
now = dt.datetime.now(dt.UTC)
ceiling = 1.0
```

Ran both new tests against the mutant:

```
FAILED tests/test_record_news_was_never_driven_at_a_low_ceiling.py::test_record_news_was_never_driven_at_a_low_ceiling
  AssertionError: Application._record_news did not forward
  result.level.confidence_ceiling into the stored confidence
  assert 8.028061863894465e-27 == 0.0

FAILED tests/test_record_news_was_never_driven_at_a_low_ceiling.py::test_record_news_at_full_ceiling_still_files_the_uncapped_number
  assert 8.030706795651941e-27 == 1.0
2 failed in 0.90s
```

Both fail, and the first fails with exactly the assertion message that names
the defect ("did not forward result.level.confidence_ceiling"), not an
unrelated crash. **Both tests genuinely guard; zero decorative.**

Restored the original three lines by hand, then confirmed:
- `git diff --stat src/tbot/app.py` — empty output (byte-identical to the
  commit's tree, confirming a clean restore).
- Both tests pass again: `2 passed`.

## 4. Call path traced, from `tbot.app:main` to the fixed code

- `main()` (`app.py:5621`) → `acquire_for_process` (instance lock, **not**
  taken inside `build()` — confirmed by reading `app.py:5763`, which is well
  inside `main()`, after `build` is even imported as a name) → `app =
  build(...)` (`app.py:5769`) → the loop (`app.py:1388`) or the `--once` path
  (`app.py:5805`) call `app.run_once()`.
- `run_once()` (`app.py:1072`): `result = self.engine.tick(at)` (line 1176),
  then, **wrapped in `try/except Exception`** so a failure here is recorded
  rather than raised (`app.py:1183-1186`): `self._record_history(result)`.
- `_record_history()` (`app.py:1546`) calls `self._record_news(result)` at
  line 1582, after `_record_shadow_loop` and `_record_signal_readings`.
- `_record_news()` (`app.py:1820`) is the method under test. Lines
  1863-1866 read `result.at` and, if `result is not None and result.level is
  not None`, `result.level.confidence_ceiling`, and pass both into
  `news_store.record_cycle(...)`.

This matches the commit's stated writer/cycle exactly: fires every ~60s
trading cycle after `engine.tick()`, on the live path from `main`, and a
regression in the forwarding line would not raise or crash anything — it
would silently overwrite the ceiling with a hardcoded 1.0 while every other
existing test stayed green, which is precisely the gap the new test closes.

Reader side, spot-checked rather than re-derived in full: `news_cluster.confidence`
is read by `/api/blockers` and by `news_store.py`'s own module docstring as
the dashboard's news/blockers panel source — consistent with the commit's
claim; I did not independently re-trace the API/dashboard side beyond
confirming the table and column exist and are populated by
`news_store.record_cycle`, which is the one call site `_record_news` uses.

## 5. Ledger replay (rebuild_portfolio, then build())

- Copied the live ledger **once**, from the read-only source
  (`sqlite3 "file:...tbot.sqlite3?mode=ro" ".backup ..."`), into my
  scratchpad, then into a throwaway fake `$HOME/.trading-bot/tbot.sqlite3` so
  that `load_config()`'s default `data_dir` (`~/.trading-bot`, resolved at
  import time from `$HOME`) pointed at the copy and not the live file. This
  avoided writing to the live ledger and avoided the live instance lock
  (confirmed in step 4 that `acquire_for_process` lives in `main()`, not
  `build()`, so calling `build()` directly never contends with the running
  launchd process's lock).
- Ran, in a subprocess with `HOME` set to the fake home and nothing else from
  the environment (`env -i HOME=... PATH=... python ...`), so no `.env` and
  no host Webull credentials were visible (this worktree has no `.env` file
  at all — confirmed): `rebuild_portfolio(conn, float(config["capital"]))`,
  then `tbot.app.build(read_only=True)`.
- `rebuild_portfolio`: **OK**. Replayed 50 fills, cash $934.51, 15 open
  positions reconstructed, skipping 3 cross-venue fills by design (the known,
  already-guarded 2026-09-22 phantom-simulator-sell shape — logged and
  skipped, not raised, matching `test_replay_survives_a_cross_venue_close.py`'s
  documented behavior).
- `build()`: **OK** — returned an `Application` with `Engine` wired and, since
  no venue is armed against a ledger that is not flat, the desk halts by
  design at boot ("DESK HALTED AT BOOT... no venue adapter here can retake
  the check") with a `StrandedBookBroker`, rather than raising. No traceback.
  This is the correct behavior per the CLAUDE.md near-miss this task warned
  about: a raise here would relaunch every 30s under launchd; a halted,
  non-raising `Application` object is what came back.
- Deleted the ledger copy, the fake home, and every scratch script
  immediately after (`rm -rf` under my scratchpad only; verified with
  `git status --porcelain --ignored` in the worktree afterward, which shows
  only ignored cache directories, no stray files or edits).

## Verdict

- ruff: clean.
- Full suite: 5968 tests, 0 failures, 0 errors, 10 skipped — matches the
  commit's claim exactly.
- New tests: 2 added, both genuinely guard (mutation-proven: both fail on the
  reinstated historical defect, with an assertion message naming the
  defect; both pass on the restored original; the restore is byte-identical
  by `git diff`).
- Call path: traced end to end from `main()` through `run_once` →
  `_record_history` → `_record_news`, confirming this fires on the live
  ~60s cycle and that a regression here would not raise, which is exactly
  why the missing test mattered.
- Ledger replay: `rebuild_portfolio` OK, `build()` OK, no raise, no crash,
  correct halted-desk behavior on a non-flat foreign-venue book.
- The commit adds a test file only; no production code changed. Nothing here
  can degrade a legitimate trade, because nothing in the trading path
  changed.

**safe_to_merge = true**
