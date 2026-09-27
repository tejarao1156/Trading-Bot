# Independent verification: fix group W6-17

Commit under review: `aeb2602dc6a0d5e07c1d3baf70cb7984c56d789d`
("Fix W6-17: a fetch failure crashed before Part 2a, and an unmeasured base
rate printed as a measured 0.0%")

Checked out with `git checkout --detach aeb2602` in this verifier's own
worktree (`/Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git/.claude/worktrees/wf_2d53f486-b0c-63`).
Everything below was run, not read from the author's commit message.

## Scope claimed

Files touched: `scripts/backfill_opening_drive.py`,
`src/tbot/learning/backfill.py`, and three new test files
(`tests/test_backfill_reports_unmeasured_base_rate_as_unknown.py`,
`tests/test_backfill_script_survives_a_bad_fetch.py`,
`tests/test_backfill_survives_a_multi_qty_simulator_exit_sequence.py`).

Survivors claimed fixed, from `docs/audit/BLIND-RUN-BCD-W6.json`
(`survivors[80]`, `survivors[81]`, `survivors[82]`):

- **[80]** (scripts#12, `unhandled-exception`): `_fetch_daily_bars` had no
  error handling and `main()` called it before Part 2a (the local, network-
  free ledger replay), so a network failure or a non-dict JSON body killed
  the whole script with a traceback before Part 2a printed anything.
- **[81]** (scripts#13, tier blending / wrong pairing): `replay_real_ledger`
  popped exactly one entry per exit fill regardless of `|qty|` or venue,
  so a simulator exit could close a Webull lot early. The author claims
  this does **not** reproduce on this branch because fix W3-20
  (`30ff687`) already closed it, and adds a new test replaying the
  survivor's own live evidence (three Webull entries, three multi-qty
  simulator exits, three later real Webull closes) as an extra regression
  lock, mutation-tested against the **pre-W3-20** code, not against this
  commit's own diff (which touches neither `replay_real_ledger` nor its
  FIFO queues).
- **[82]** (scripts#14, `unknown-as-zero`): the "no bars fetched" fallback
  set `detail["base_rate"] = 0.0` and it was printed unconditionally as
  "0.0%"; separately `main()` fed `detail.get("base_rate", 0.5)` and
  `detail.get("break_even") or 0.5` into `claim_from_real_ledger` whenever
  either was `None`, silently gating the real ledger against an invented
  50% coin flip.

## 1. ruff and full suite

```
ruff check src tests scripts   -> All checks passed!
```

Full suite, `--junitxml`, parsed programmatically (not eyeballed from the
summary line):

```
tests=5586  failures=0  errors=0  skipped=10   time=204.35s
```

Matches the author's claimed 5586/0/0/10.

## 2. Mutation-testing every new test

Each defect was reinstated **in place** (edit, run the one named test,
confirm it fails, restore the exact fixed text), then `git status --porcelain`
was checked after each restore to confirm the tree matched `aeb2602` exactly
before moving to the next.

| Test | Mutation reinstated | Result |
|---|---|---|
| `test_a_daily_bar_fetch_failure_does_not_crash_before_part_2a` (parametrized x3: `httpx.ConnectError`, `ValueError`, `AttributeError`) | Removed the `try/except` around `_fetch_daily_bars` in `main()`, restoring the bare call | **FAILED as expected** — all 3 parametrized cases raised out of `main()` uncaught, exactly the pre-fix crash |
| `test_claim_from_drive_replay_reports_none_base_rate_not_zero_on_empty_input` | Reverted `base_rate = ... if trades else None` back to `... if trades else 0.0` in `src/tbot/learning/backfill.py` | **FAILED as expected** — `assert 0.0 is None` |
| `test_an_unmeasured_base_rate_prints_as_unknown_not_zero_percent` | Reverted `_report_part_b`'s conditional "n/a" formatting back to unconditional `f"{detail['base_rate']:.1%}"`, and the `main()` fallback's `"base_rate": None` back to `"base_rate": 0.0` | **FAILED as expected** — printed `... 0.0%`, assertion caught it verbatim |
| `test_an_unmeasured_base_rate_skips_the_real_ledger_gate_instead_of_assuming_half` | Reverted the `if base_rate is None or break_even is None: SKIPPED` branch back to the old `detail.get("base_rate", 0.5)` / `detail.get("break_even") or 0.5` unconditional gate | **FAILED as expected** — `"gate would read n=1"` appeared in stdout, which the test asserts must not happen |
| `test_a_sequence_of_simulator_exits_of_qty_1_2_and_3_never_closes_webull_lots` | This is **not** a mutation of this commit's diff (this commit touches neither `replay_real_ledger` nor its FIFO logic). Verified instead by swapping in `src/tbot/learning/backfill.py` as it stood at `30ff687~1` (immediately before fix W3-20, which is what actually implements the FIFO-per-venue/per-quantity queue this test exercises) and running the test against that pre-W3-20 file | **FAILED as expected** — `webull["TSLA...402500"].exit_price == 0.62` (the simulator's price) instead of the expected `0.60` (the real Webull close), i.e. the exact survivor defect reproduced, then the file was restored to the `aeb2602` version |

All five named tests are **genuinely guarding, none decorative**: each one
fails when its target defect (or, for the fifth, the underlying W3-20 defect
whose live evidence it locks in) is put back, and passes on the fixed code.
`git status --porcelain` was empty after every restoration.

Full suite re-run after all mutation round-trips (targeted at the touched
test files plus the pre-existing `test_backfill_opening_drive.py` and
`test_backfill_reads_its_own_outcome.py`) to confirm nothing was left
mutated: 36 passed, 0 failed.

## 3. Call path from `tbot.app:main` to the fixed code

Confirmed by grep, not assumed:

- No file under `src/tbot/` imports `tbot.learning.backfill`. The only
  importers anywhere in the tree are `scripts/backfill_opening_drive.py`,
  `scripts/repair_lessons_from_the_ledger.py` (via `read_only_connect`
  only), and the test files. `src/tbot/storage/db.py`'s one match for
  "backfill" is `tbot.storage.trades.backfill_fill_limits`, an unrelated
  function with a similar name — not this module.
- `tbot.app.main` (defined at `src/tbot/app.py:5370`) never imports or
  calls anything in `scripts/` or `tbot.learning.backfill`.
- `rebuild_portfolio` (the boot/restart replay path named in the task's
  near-miss warning) lives in `src/tbot/storage/trades.py` and is called
  from `tbot.app.build()` at line 5237 — a completely separate module
  from this fix. Neither `_fetch_daily_bars` nor the new `ValueError` it
  raises is anywhere on that path.
- The one new `raise` this commit adds (`ValueError` in `_fetch_daily_bars`
  for a non-dict JSON body) has exactly one caller: `main()` in the same
  script file, five lines below, already inside the `try/except
  (httpx.HTTPError, ValueError, AttributeError)` this commit also adds.
  No other caller of `_fetch_daily_bars` exists in `src/`, `scripts/`, or
  `tests/` outside this script and its own new tests (grep-confirmed).

Conclusion: this fix is fully isolated to an offline, hand-run research
script and its one library module. It is not reachable from `tbot.app:main`,
from the trading cycle, or from the boot/replay path, so the near-miss
pattern from the W6-earlier group (a new raise escaping into
`rebuild_portfolio`) does not apply here — traced and confirmed, not assumed.

## 4. Live ledger replay (boot path)

- Took **one** read-only, WAL-consistent snapshot of the live ledger with
  `sqlite3 "file:~/.trading-bot/tbot.sqlite3?mode=ro" ".backup <copy>"`
  (a plain `cp` of just the `.sqlite3` file would have missed ~5MB of
  uncommitted WAL content still sitting beside the live file at copy time;
  `.backup` against a read-only source checkpoints it into a consistent
  snapshot without touching the live file).
- Ran, against the copy only, in this worktree's own Python (`TBOT_SQLITE_PATH`
  and `TBOT_DATA_DIR` overridden via the `env` dict passed to `build()` — no
  `.env` file touched, live `.trading-bot` directory never written to):
  1. `rebuild_portfolio(conn, 1000.0)` — returned a `Portfolio` object,
     replayed 50 fills, cash $934.51 in the direct-script run and $1000
     (float only, since `capital` isn't part of this replay's env overlay)
     reported by `build()`'s own log line "replayed 50 fills from the
     ledger: cash $934.51, 0 open". No traceback.
  2. `tbot.app.build(env=..., read_only=True)` — completed and returned an
     `Application` instance; logged (as a **recorded**, non-raising
     degraded stage, exactly per CLAUDE.md "a cycle never raises") that the
     desk would halt at boot because this ledger mixes simulator fills
     against Webull-held lots without `TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK`
     set — a pre-existing reconciliation safety behavior unrelated to this
     fix, not a crash. `application.close()` completed cleanly.
- **Result: ok.** No traceback in either step, matching the task's
  pass/fail criterion. (The "DESK HALTED AT BOOT" log line is the intended
  degraded-mode message, not a failure — it's logged and the call returns
  normally.)
- Deleted the one-time ledger copy and the scratch data dir immediately
  after, along with the throwaway replay script. `git status --porcelain
  --ignored` in this worktree now shows only `__pycache__`/`.pytest_cache`/
  `.ruff_cache` (all git-ignored), nothing tracked or stray.

## Verdict

**safe_to_merge = true.**

- ruff clean.
- Full suite: 5586 passed, 0 failed, 0 errors, 10 skipped (counted via
  `--junitxml`, not a summary line).
- All 5 named regression tests are mutation-proven: each fails when its
  target defect is reinstated and passes on the fixed code; none are
  decorative.
- Call path traced from `tbot.app:main`: this fix touches only an offline,
  hand-run research script and a library module with zero importers under
  `src/`. It is not on the boot path, the replay path, or the trading
  cycle. The one new `raise` is caught by its only caller, which this same
  commit wraps in a `try/except`.
- Live-ledger replay (`rebuild_portfolio` then `build()`) against a
  read-only, WAL-consistent snapshot of the real ledger: ok, no traceback.
- Requirement zero: no live decision path is touched. Both changed
  behaviors are offline-report output only.
