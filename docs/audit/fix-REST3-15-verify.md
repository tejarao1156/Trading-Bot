# Independent verification — fix group REST3-15

Commit under review: `b0ab106852ff7e437ccf5407c87867823e7713b3`
"Fix llm-agents#7: status() reported an invented calls_today, not a measured one"

Claims to fix `BLIND-RUN-REST3.json` survivors[80]. Verifier did not write this
fix and read no report before running the code.

## What the commit changes

`src/tbot/agents/panel.py`: adds `AgentPanel._requests_booked_today(now)`,
which sums `QuotaLedger.usage(provider, now)[0]` across every configured
provider on the router's ledger, and changes `AgentPanel.status()` to report
that sum under `calls_today` instead of the in-process pacer field
(`self.calls_today`), falling back to the old field only when there is no
router/ledger to read (`booked is None`). `_budget_ok` and `calls_today`
itself are untouched — this is a read path change only.

`tests/test_calls_today_miscounted_booked_attempts.py` (new, 3 tests).

## 1. ruff + full suite

```
ruff check src tests scripts        -> All checks passed!
pytest -q -p no:randomly --junitxml -> tests=5929 failures=0 errors=0 skipped=10
                                        (exit code 0, run in the foreground,
                                        wall time ~248s)
```

No `test_instance_lock.py` failures on this run (the author's commit message
flagged 2 as a load artifact from concurrent worktrees; none reproduced here).
Full run was not truncated or interrupted by `bot_guard`; process stayed `RN`
throughout (checked via `ps -o stat=`), never `T`.

## 2. Mutation-proof on all 3 new tests

Reinstated the defect by reverting `status()`'s one changed line back to
`"calls_today": self.calls_today` (the pre-fix behavior — always report the
in-process pacer, never the ledger), leaving `_requests_booked_today` in place
but unused. Ran only the new test file:

```
test_a_router_error_still_shows_in_calls_today_after_it_books_requests  FAILED (assert 0 == <booked>)
test_a_multi_attempt_success_credits_every_attempt_it_booked            FAILED (assert 1 == 2)
test_a_restart_does_not_zero_out_what_status_reports                    FAILED (assert 0 == 1)
```

All 3 failed with the defect reinstated. Restored via `git checkout --
src/tbot/agents/panel.py` (working tree was clean before and after; `git
status --porcelain` empty both times); re-ran the same 3 tests green.

**Verdict: all 3 tests genuinely guard the regression. Zero decorative.**

## 3. Call path, `tbot.app:main` → the fixed code

- `main()` (`src/tbot/app.py:5621`) → `build(read_only=not trading_path)`
  (`app.py:5770`).
- `build()` (`app.py:4312`) → `_build_agents(config)` (`app.py:2558`), which
  constructs `ledger = QuotaLedger(...)`, `router = FreeFirstRouter(ledger=
  ledger, ...)` (`app.py:2595`), then `panel = AgentPanel(router=router, ...)`
  (`app.py:2612`).
- `build()` sets `dashboard.agents = panel` (`app.py:5367`), and later
  `_serve()` (`app.py:6001`) calls `create_app(app.dashboard)` (`app.py:6038`),
  which is the FastAPI `state` object `api.py` closes over.
- Reader: `GET /api/router` (`src/tbot/web/api.py:6102`) does
  `panel = getattr(state, "agents", None)`; if not `None`, calls
  `panel.status(dt.datetime.now(dt.UTC))` inside a `try/except Exception`
  that degrades to `{"available": False, ...}` rather than raising
  (`api.py:6100-6104`).
- Writer of the number the fix now reads: `FreeFirstRouter.complete()` →
  `self.ledger.record(model.provider, now, ...)` (`src/tbot/llm/router.py:461`),
  booked once per attempt regardless of success — confirmed by reading
  `router.py:375-528`.
- Rendered by `src/tbot/web/static/index.html:1177`:
  `` `${d.calls_today??"—"} of ${d.call_cap??"—"}` `` under "calls today" —
  confirmed present, unchanged reader.

Nothing in this call path is on the trading/order/replay path. `status()` is
read by exactly one production caller (`GET /api/router`), which is
read-only, and the dashboard has no route back into the panel or the risk
engine (design invariant, enforced elsewhere by test).

**Requirement zero:** `_requests_booked_today` cannot raise into a caller
that isn't already prepared — it uses `getattr(..., None)` at every step and
returns `None` on any missing router/ledger/quotas, never propagating an
exception; `status()`'s only caller wraps the whole call in `try/except
Exception`. This is a read-only reporting fix; nothing in the guard/order
path changed, so there is no direction in which it could newly refuse (or
newly admit) a trade. Confirmed by reading, not just by the author's
description.

## 4. Ledger replay (boot path)

Per the safety brief: copied the live ledger from `~/.trading-bot/` (source
opened only implicitly via `cp`, never opened `mode=rw` against the live
path; also copied the `-wal`/`-shm` siblings for a consistent snapshot) into
a directory inside this worktree (`.replay-rest3-15/`, not the shared
scratchpad), exactly once, and deleted the whole directory (and everything in
it) immediately after this check — confirmed gone by `find` and
`git status --porcelain --ignored` afterward (only pre-existing ignored
`__pycache__`/`.pytest_cache`/`.ruff_cache` directories remain).

Ran against the copy:

1. `tbot.storage.db.connect()` + `migrate()` on the copy — ok.
2. `rebuild_portfolio(conn, starting_cash=25000.0)` — **ok**. Replayed 50
   fills, cash $24,934.51, 0 open positions; 3 cross-venue fills correctly
   skipped-and-logged (not raised) per the existing `VenueMismatch` handling
   in `rebuild_portfolio` (`src/tbot/storage/trades.py`) — this is
   pre-existing, documented behavior unrelated to REST3-15, and confirms the
   near-miss lesson (a stray raise on this path would have shown up here as
   a traceback; none occurred).
3. `tbot.app.build({"TBOT_DATA_DIR": ".replay-rest3-15", "TBOT_DRY_RUN":
   "true"}, read_only=True)` — **ok**, returned cleanly. `dashboard.agents`
   was `None` in this replay environment because no `OPENROUTER_API_KEY` is
   set outside the live process (expected, logged: "the agent layer stays
   off"), so the fixed code path inside `AgentPanel.status()` was not
   exercised a second time through the full boot sequence — it was already
   exercised directly, with a real `QuotaLedger` and `FreeFirstRouter`, by
   the mutation-proven regression tests in §2. What this step does confirm is
   what the near-miss note asked for: `build()` and `rebuild_portfolio()`
   both complete without raising against a real, current production ledger
   with this commit applied — the boot/replay path is not broken by REST3-15.
   The desk-halted-at-boot guard fired as designed (this replay's ledger
   records real Webull fills; the guard refuses to let a simulator trade
   over that book) and was logged, not raised.

**Boot replay on ledger copy: ok.**

## Verdict

- ruff: clean.
- Full suite: 5929 tests, 0 failures, 0 errors, 10 skipped, run to completion
  in the foreground.
- All 3 new regression tests are mutation-proven (fail with the defect
  reinstated, pass restored) — none decorative.
- Call path traced end to end: writer (`router.py:461`) → panel
  (`status()`) → sole production reader (`api.py:6102`, read-only,
  exception-safe) → dashboard (`index.html:1177`, unchanged, already wired).
  Not on the order/trading path.
- Ledger replay (`rebuild_portfolio` then `build()`) against a real copy of
  the live production ledger: both completed without raising.

**safe_to_merge = true**
