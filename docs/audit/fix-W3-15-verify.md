# Independent verification: fix group W3-15

Commit verified: `83984eaf469879ba855819e9643f70132653a57f` — "Test the shock
detector's in-window thinness guard, which no test reached" (checked out
detached in worktree `wf_5aa504c8-5ba-47`, base `bdfe5db`).

Claim under test: `read_shock` (`src/tbot/compute/shock.py`) has two thinness
checks — `len(points) < 3` over the whole trail, then `len(window) < 3` over
the ten-minute window — and every existing thin-trail test in
`test_shock_detector.py` had fewer than three points total, so the first
check always returned before the second was reached. The fix adds
`tests/test_shock_in_window_thinness.py` (two tests) to close that gap. No
source file is touched by this commit.

## 1. ruff and full suite

- `ruff check src tests scripts` → **All checks passed!**
- Full suite, `.venv/bin/python -m pytest -q -p no:randomly --junitxml=...`:
  counted from the junit XML `<testsuite>` attributes (not a summary line):
  **tests=4512, failures=0, errors=0, skipped=9**. Matches the commit
  message's claimed numbers exactly (4,512 / 0 / 0 / 9 skipped).

## 2. Mutation-proving the two added tests

Confirmed `git diff --stat src/tbot/compute/shock.py` was empty before and
after (file restored byte-for-byte from a saved copy after each mutation;
`git status --porcelain` clean at the end).

Source, for reference (line 108: whole-trail guard `< 3`; line 112: in-window
guard `< 3`):

```
107  points = list(getattr(trail, "_points", ()) or ())
108  if len(points) < 3:
109      return None
110  cutoff = now - dt.timedelta(minutes=float(window_min))
111  window = [(at, px) for at, px in points if at >= cutoff and px > 0]
112  if len(window) < 3:
113      return None
```

Ran only `tests/test_shock_in_window_thinness.py` under each mutant:

| mutant | `test_a_shock_is_not_declared_from_two_fresh_ticks_after_a_stall` | `test_three_fresh_ticks_after_a_stall_are_still_read` |
|---|---|---|
| unmutated (`< 3`) | PASS | PASS |
| guard loosened to `< 2` | **FAILS** (reads `shock_up +3%` instead of `None`) | PASS |
| guard deleted entirely | **FAILS** (same assertion, same reading) | PASS |
| guard tightened to `< 4` | PASS | **FAILS** (`assert None is not None`) |

Both tests are genuinely load-bearing in both directions, exactly as the
commit message claims. Neither is decorative. (The commit message also notes
a third candidate test — one fresh tick after a stall — was written and
dropped because a single tick has zero move by construction and passed under
every mutant; I did not need to re-derive that, it is consistent with the
guard's arithmetic.)

Also ran the full pre-existing `test_shock_detector.py` (13 tests) together
with the new file under the unmutated source: 15/15 pass, confirming no
collision or regression against the existing shock tests.

## 3. Call path, `tbot.app:main` to the fixed code

- `src/tbot/app.py:81` imports `read_shock` from `tbot.compute.shock`.
- `src/tbot/app.py:1474`, inside `Application.run_once`/cycle handling, calls
  `self._record_signal_readings(result, snap)` every cycle.
- `_record_signal_readings` (line 1609) calls `read_shock(self.engine.spot_trail,
  result.at)` at line 1645, **wrapped in a bare `try/except Exception:
  log.exception(...)`** (lines 1642-1655) — a failure here is recorded, not
  raised, consistent with "a cycle never raises."
- The reading, if any, is appended to `result.signal_readings` and graded via
  `signal_reading.record_reading` (never an order), and separately published
  to `self.dashboard.shock` every cycle (including `None`, which clears a
  stale chip) — matches the commit's stated writer/reader/restart/venue
  summary. `main()` (line 5071) runs the loop that reaches `run_once` each
  cycle, confirmed by grep; I did not find any other call site.

No raise was added by this commit (it is test-only), so there is nothing new
on the boot or replay path to trace — verified by inspecting the diff (single
new test file, zero source lines changed) rather than taking the commit
message's word for it.

## 4. Ledger replay

- Copied the live ledger **once**, via `cp -p` (a byte-level copy, not an
  sqlite connection) from `~/.trading-bot/tbot.sqlite3` (147,025,920 bytes)
  into `<worktree>/.replay_w315/data/tbot.sqlite3`. The live file was never
  opened read-write and nothing was ever written back to it.
- `rebuild_portfolio(conn, 25000.0)` on the copy: completed without raising.
  Logged (as ERROR, not raised) the same three known cross-venue phantom
  sells this repo's own `trades.py` docstring describes (2026-09-22
  contradiction) and correctly refused to absorb them. Result: cash=$24,957.75
  (arbitrary starting_cash I supplied), 14 positions in the replayed book.
- `build({"TBOT_DATA_DIR": ".../.replay_w315/data"})`: completed without
  raising and returned a built `Application`. Internally it replayed 46 fills
  ($957.75 cash, 0 open before the cross-venue refusal step), hit the same 3
  cross-venue refusals, and correctly declared `DESK HALTED AT BOOT` because
  the ledger records real Webull fills and no venue adapter/credentials are
  armed in this verification environment — the documented, intentional
  degraded-mode behavior (`TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK` gate), not a
  crash. `app.engine.portfolio` reflected cash=$957.75, 14 positions. No
  traceback anywhere in the run.
- Result: **ok** for both `rebuild_portfolio` and `build()`.
- Deleted the copy afterward: `rm -rf .replay_w315`. Confirmed
  `git status --porcelain` and `git status --porcelain --ignored` in the
  worktree show nothing but ignored cache directories (`.pytest_cache`,
  `.ruff_cache`, `__pycache__`) — no stray files, no tracked diff. The live
  ledger file (`~/.trading-bot/tbot.sqlite3`) still exists untouched.

## Verdict

Everything asked of this verification passed: ruff clean, full suite green
at the exact counts the commit claims, both added tests are genuinely
mutation-proven in both directions (not decorative), the call path is traced
and confirms the reading is non-blocking and non-trading, and both
`rebuild_portfolio` and `build()` replay the real ledger cleanly with no
raise anywhere in the boot path — directly addressing tonight's near-miss
concern, since this commit does not touch source at all.

**safe_to_merge = true**
