# Independent verification — fix group W1-7

Commit under review: `70ca1aa` — "Test the flatten-window entry gate on a
tick, not only on its helper (W1-7)", detached-checked-out in worktree
`wf_114a5fc3-294-7`.

Claim: closes survivor 6 (`E1-14`) of `docs/audit/BLIND-RUN-BCD-W1.json` —
"No tick-level test covers the session-end flatten-window entry gate, and no
risk rule backs it up" — by adding a test that drives `Engine.tick` across
the flatten window in both directions, rather than only exercising the
`too_late_to_open` helper. **No source file is touched.** Diff is one new
file: `tests/test_blind_w1_s06.py` (+114 lines).

## 0. Survivor cross-check

Read `docs/audit/BLIND-RUN-BCD-W1.json` (the real repo copy, since it is
untracked and this detached worktree does not carry it) and pulled
`survivors[6]`:

- id `E1-14`, location `src/tbot/engine.py:1198-1202` (line numbers have
  since shifted; the live gate is now at `src/tbot/engine.py:1297`),
  trigger "Change `if too_late_to_open(now, self.exit_rules):` to
  `if False:`."
- Matches the commit message's description of the gap exactly.

## 1. ruff + full suite (run here, not read from the commit message)

```
ruff check src tests scripts   -> All checks passed!
```

Full suite via `--junitxml`, counted from the XML attributes, not a summary
line:

```
{'name': 'pytest', 'errors': '0', 'failures': '0', 'skipped': '9',
 'tests': '4514', 'time': '567.476s', ...}
```

**4514 tests, 0 failures, 0 errors, 9 skipped.** Matches the commit's claim
(4514/0/0/9) exactly.

Note on the run environment: this machine had a large number of concurrent
pytest processes from other parallel audit workers (worktrees `wf_*`
elsewhere on disk) competing for CPU, and background jobs were repeatedly
job-control-stopped (`T` state) by the shell under that load. I resumed my
own backgrounded jobs with `kill -CONT` via a small watcher script when this
happened; this did not touch any other agent's files or processes, only the
PIDs I had started. No test files or source were shared with other workers
(file-disjoint per CLAUDE.md's own guidance), so this is a resource-
contention artifact, not a correctness concern.

## 2. Mutation-proof every test the commit added

The new file adds two parametrized test functions (4 cases total). Both
mutations named in the commit message were reinstated by hand, run, and
restored — `git status --porcelain` was clean before and after each, and
`git diff HEAD` is empty now.

**Mutation A — `if too_late_to_open(now, self.exit_rules):` -> `if False:`**
(the actual audited defect). Ran `tests/test_blind_w1_s06.py` against the
mutated `src/tbot/engine.py`:

```
FAILED ...test_an_entry_inside_the_flatten_window_...[full-day-15:45]
FAILED ...test_an_entry_inside_the_flatten_window_...[early-close-12:45]
AssertionError: [] 
assert 'inside the session-end flatten window; no new positions' in []
```

Both "inside the window" cases fail, for the right reason: the flatten
refusal message is absent from `CycleResult.errors` once the gate is
defeated. Confirmed genuinely guarding, not decorative.

**Mutation B — `if too_late_to_open(...)` -> `if True:`** (over-broad gate,
requirement-zero direction — a gate that also refuses a legitimate
before-the-window entry is a degradation, not a control). Ran the same file
against this mutation:

```
FAILED ...test_the_flatten_gate_does_not_refuse_an_entry_before_the_window[full-day-15:30]
FAILED ...test_the_flatten_gate_does_not_refuse_an_entry_before_the_window[early-close-12:30]
AssertionError: ['inside the session-end flatten window; no new positions']
assert '...' not in ['...']
```

Both "outside the window" cases fail, correctly: the gate now refuses an
entry it should not.

Both directions of both parametrized tests are mutation-proven: **4 of 4
assertions in the new file genuinely guard the gate; 0 decorative.** File
was restored from a plain `cp` backup after each mutation and confirmed via
`git diff --stat` / `git status --porcelain` (clean both times).

## 3. Call-path trace, `tbot.app:main` -> the gate

Traced by reading, not assumed:

- `main()` (`src/tbot/app.py:5071`) parses args, and on the serve/loop paths
  calls `build(env)` (`src/tbot/app.py:3978`), which constructs
  `Application` with `self.engine = Engine(...)` (constructed at
  `app.py:4969`, `Engine` class in `src/tbot/engine.py`).
- `_run_loop` / `_serve` (`app.py:5349`, `5356`) each call
  `_supervised(app, ...)` -> `Supervisor.supervise()`
  (`src/tbot/ops/supervisor.py:267`) -> `self.run()` each attempt.
- `Application.run()` (`app.py:1287`) loops calling `self.run_once()` every
  cycle.
- `Application.run_once()` (`app.py:998`) calls `self.engine.tick(at)` at
  `app.py:1101`.
- Inside `Engine.tick`, the flatten-window gate is the `if
  too_late_to_open(now, self.exit_rules):` at `src/tbot/engine.py:1297`
  (confirmed by `grep`; only one call site in the whole source tree besides
  the helper's own module).

This is exactly what the new test exercises directly (`eng.tick(now)`), so
the test sits on the real call path from boot to the gate, not beside it.

## 4. Ledger replay (real live ledger, copied once, mode=ro source, deleted after)

- Copied `~/.trading-bot/tbot.sqlite3` (145,735,680 bytes) once, read-only
  source, into the worktree scratchpad as `w17_ledger_copy.sqlite3`.
- Ran `rebuild_portfolio(connect(copy), 2000.0)` directly:
  `REBUILD_PORTFOLIO_OK cash=1957.75 positions=14`. No exception.
- Ran `tbot.app.build(env={"TBOT_SQLITE_PATH": copy, "TBOT_PROFILE":
  "paper"})` (the real boot path, same function `main` calls):
  `BUILD_OK engine=Engine dry_run=True cash=957.75 positions=14`. No
  exception, no traceback.
- The boot correctly recognised this as a real venue-held book (fills
  recorded at webull) with no venue adapter configured in this environment,
  and halted the desk at boot rather than letting the simulator write fake
  fills into a real ledger — the documented, intended degraded behaviour,
  not a bug. Three pre-existing cross-venue fills were refused and logged
  for hand reconciliation, also documented, pre-existing ledger content
  unrelated to this change.
- **Result: ok.** This is the exact near-miss class named in the task
  brief (a raise escaping `rebuild_portfolio` at boot) — and there is none
  here, because this commit adds no source change and no raise at all.
- Deleted the copy (and any `-wal`/`-shm`/`-journal` siblings) immediately
  after. Confirmed gone.

## 5. Working tree hygiene

`git status --porcelain --ignored` before finishing shows only gitignored
cache directories (`__pycache__`, `.pytest_cache`, `.ruff_cache`) — no
stray files, no uncommitted edits, `git diff --stat HEAD` is empty. Scratch
files created under `/private/tmp/.../scratchpad` and the two `/tmp` engine
backups were all removed.

## Verdict

- ruff: clean.
- Full suite: 4514 tests, 0 failures, 0 errors, 9 skipped — independently
  run and counted from junitxml, matches the claim.
- Every test the commit added is mutation-proven in both directions (4/4
  genuinely guard; 0 decorative).
- Call path from `tbot.app:main` to the fixed test target is real and
  traced line by line.
- Ledger replay against the actual live ledger (`rebuild_portfolio` then
  `build()`) completes cleanly: ok.
- No source file changed, so there is no new raise and nothing new for a
  boot/replay caller to trip over — the near-miss class named in the task
  brief does not apply here.
- Working tree is clean; no artifacts left behind.

**safe_to_merge = true.**
