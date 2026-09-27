# Independent verification — Fix W6-11

**Commit verified:** `767630c568ceb7cdd6d12426ff43bc66e5e5a9b7` ("Fix W6-11: trades_needed
said zero for an edge nothing can detect, and nothing called it"), checked out
detached in worktree `wf_2d53f486-b0c-50`. Claims to fix survivors[52] in
`docs/audit/BLIND-RUN-BCD-W6.json`.

**Files touched by the commit:** `src/tbot/research/readiness.py` (28 lines)
and `tests/test_trades_needed_said_zero_for_never_detectable.py` (new, 113
lines, 12 test functions/cases). No other files changed.

**Verdict: SAFE TO MERGE.**

| check | result |
|---|---|
| `ruff check src tests scripts` | clean |
| Full suite (correct invocation, `testpaths=["tests"]`) | 4,522 tests, 0 failures, 0 errors, 9 skipped |
| New tests mutation-proven | 5 of 5 mutations caught (12 test cases across the file) |
| Decorative tests | 0 |
| Call path from `tbot.app:main` | traced end to end |
| New `raise` statements | none |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **ok / ok** — cash $934.5100551999999, 0 open, matches live `/api/account` exactly |

## 1. Lint and full suite

- `ruff check src tests scripts` (all three dirs, absolute paths into the
  worktree): `All checks passed!`.
- First full-suite run passed the whole worktree directory as an explicit
  pytest argument, which collects a stray root-level `test_selfcheck.py`
  outside `tests/` (it uses a `snapshot` fixture defined only in
  `tests/conftest.py`, which is not visible to a root-level file). That run
  showed `errors=1`. This is **not** caused by the commit under test — the
  file is untouched by this diff (`git show --stat 767630c` lists only the
  two files above) and is identical before and after the commit.
- Re-run with the invocation the task actually specifies
  (`python -m pytest -q -p no:randomly`, no path argument, relying on
  `pyproject.toml`'s `testpaths = ["tests"]`) from inside the worktree:
  junit reported `tests=4522 failures=0 errors=0 skipped=9 time=169.1s`.
  This matches the commit message's own numbers exactly (4,522 / 0 / 0 / 9).

## 2. Mutation proof (reinstate the defect, watch the named test fail, restore)

All five mutations the commit message claims were run here, one at a time,
against the live file (`src/tbot/research/readiness.py`), with the full
test file (`tests/test_trades_needed_said_zero_for_never_detectable.py`, 12
cases) run after each:

| # | mutation | result |
|---|---|---|
| M1 | `trades_needed`: `return None` → `return 0` on the undetectable branch | **FAILS** — all 7 parametrised cases in `test_trades_needed_returned_zero_for_an_edge_that_can_never_be_detected` (0.5/0.5, 0.55/0.55, 1.0/0.5, 0.0/0.5, 0.55/0.0, 0.55/1.0, nan/0.5) |
| M2 | `assess_readiness`: disable the call site (`if False and breakeven is not None and win_rate > breakeven:`) | **FAILS** — `test_trades_needed_had_no_caller_so_the_sample_size_argument_never_reached_the_verdict`, `test_the_sample_size_note_never_refuses_a_verdict_that_was_ready`, `test_the_sample_size_note_uses_the_same_multiplicity_as_the_bound` (3 tests) |
| M3 | note becomes a failure (`notes.append` → `failures.append`) | **FAILS** — `test_the_sample_size_note_never_refuses_a_verdict_that_was_ready` (the 25/35 sample flips `ready` from `True` to `False`); this cascades to break the no-caller and multiplicity tests too, since they read `notes` and find it moved to `failures` |
| M4 | drop the Sidak alpha (`trades_needed(win_rate, breakeven)` with default `alpha=0.05` instead of the corrected one) | **FAILS** — `test_the_sample_size_note_uses_the_same_multiplicity_as_the_bound` (194 vs the expected 393-trade Sidak-corrected figure at k=30) |
| M5 | fire the note regardless of sample size (`if needed is not None:` drops `and n < needed`) | **FAILS** — `test_the_sample_size_note_is_silent_when_the_sample_is_already_large_enough` |

After each mutation the file was restored to the exact commit text. Final
`git status --porcelain` / `git diff --stat` on `src/tbot/research/readiness.py`
show no drift from the committed version.

**Count: 12 of 12 added test cases genuinely guard something** (7
parametrised cases in one function catch M1; the remaining 5 named tests each
catch at least one of M2–M5, several catching more than one). **0 decorative
tests** — every test that exists failed on at least one reinstated defect and
none of the failures were coincidental (each failure message matched the
mutation, not an unrelated assertion).

## 3. Call path from `tbot.app:main`

```
tbot.app:main()
  -> tbot.app:build()  (line 5365: `from tbot.web.api import create_app`)
  -> uvicorn.run(create_app(app.dashboard), ...)   (app.py:5379)
  -> GET /api/learning   (web/api.py:5145)
       -> _readiness_view(state)   (web/api.py:5153/5160)
            -> assess_readiness(...)   (web/api.py:2109, 2134; readiness.py:369-378)
                 -> trades_needed(win_rate, breakeven, alpha=sidak)  [only src caller]
       -> Readiness.notes
  -> JSON `readiness.notes`
  -> static/index.html: `renderReadiness(v)` (line 1735) reads `v.notes`
       (line 1794) -> writes into `#readynotes` (line 561, 1737)
```

Second reader path: `StrategyLab.leaderboard()` (`research/lab.py:2888`) calls
`book.readiness(n_trials=n, ...)` → `assess_readiness` for every book on every
leaderboard build; that leaderboard is served by `web/api.py:5475`. Confirmed
by grep; not independently exercised here since the live bot's Strategy Lab
runs a separate, unaffected code path (`assess_readiness`'s new block is a
pure `list.append`, structurally incapable of raising into either caller —
see below).

**No boot or replay path calls `assess_readiness` or `trades_needed`.**
`build()`'s boot log shows `strategy lab: 24 books, 0 rows replayed from the
journal` — that is `LabBook` trade-journal replay, a different mechanism from
`leaderboard()`/`readiness()`, and it does not call the changed code. Grepping
`rebuild_portfolio` and everything it calls in `storage/trades.py` and
`risk/portfolio.py` turns up no reference to `readiness` or `trades_needed`.

**New-`raise` check (this week's near-miss):** the diff adds zero `raise`
statements. `git show 767630c -- src/tbot/research/readiness.py | grep raise`
matches only the commit-message prose ("Nothing here raises."), not code. The
new block in `assess_readiness` is an `if`/`if` guarding a single
`list.append`; `trades_needed`'s changed line replaces `return 0` with
`return None` — strictly fewer ways to fail, not more. `k = max(1, int(n_trials))`
cannot go non-positive. Confirmed empirically too: `build()` ran to
completion against the copied live ledger without a traceback (see §4).

## 4. Live-ledger replay

1. **Copy, once.** Opened `~/.trading-bot/tbot.sqlite3` as
   `mode=ro` and used `sqlite3.Connection.backup()` to write a single copy to
   `<worktree>/.ledger_replay_tmp/tbot.sqlite3` (152,580,096 bytes). No second
   read of the live path.
2. **Import check.** The replay script asserted `tbot.__file__` resolves under
   this worktree's `src/`; it did.
3. **`rebuild_portfolio(connect(copy), starting_cash=1000.0)`:**
   - Returned (no exception).
   - Logged one `ERROR`-level reconciliation note about 3 cross-venue fills
     (simulator fills reported against webull-held lots) — this is the
     designed `VenueMismatch` refusal path in `Portfolio`/`rebuild_portfolio`,
     unrelated to this diff, and it is a log line, not a raise.
   - `cash = 934.5100551999999`, `open_positions = 0`.
   - **Result: ok.**
4. **`build()`** with `TBOT_DATA_DIR` pointed at the copy's directory and
   `TBOT_DRY_RUN=true`, run from a worktree containing only `.env.example`
   (no real credentials):
   - Returned an `Application`.
   - Logged `replayed 50 fills from the ledger: cash $934.51, 0 open`, then
     the same cross-venue reconciliation `ERROR`, then `DESK HALTED AT BOOT`
     — the designed boot guard (`StrandedBookBroker`) for a Webull ledger
     replayed without venue credentials. This is a logged, designed degraded
     mode, not an exception.
   - `application.engine.portfolio.cash = 934.5100551999999`,
     `open_positions = 0`.
   - **Result: ok.**
5. **Cross-check against the live bot.** Read-only `curl
   http://127.0.0.1:8787/api/account` returned `cash: 934.5100551999999`
   — an exact match to both replays.
6. **Cleanup.** Deleted `<worktree>/.ledger_replay_tmp/` and every scratch
   script. `git status --porcelain --ignored` in the worktree shows nothing
   but ignored `__pycache__`/`.pytest_cache`/`.ruff_cache` directories, which
   were also removed.

## 5. Sanity check against live data (informational, not a merge blocker)

The commit message quotes a live figure from 2026-09-23 (22 trades, 22.7%
vs 21.5% breakeven, needing 9,572 trades). Reading `GET /api/learning` live
just now (2026-09-24) shows different numbers — 24 trades, 20.8% vs 17.3%
breakeven — and, importantly, **no** "trades at 80% power" note in the
response, even though `win_rate (0.208) > breakeven (0.173)` should trigger
one. This is expected, not a defect: the running `launchd` bot (port 8787) is
serving whatever was last merged to the deployed line (`26292ef`, "Merge fix
W6-5"), which predates this unmerged candidate commit. Computing
`trades_needed` directly against today's live numbers in this worktree's code
gives `needed = 955 > n = 24`, so the note would correctly fire once this
fix is actually deployed. This is not something the verifier can make the
live bot reflect without restarting it, which is out of scope and forbidden
by the safety rules for this task.

## 6. Requirement zero, both directions

- **Never wrongly refuses:** `test_the_sample_size_note_never_refuses_a_verdict_that_was_ready`
  passed on the real code (25-of-35 sample: `ready=True`, `failures=[]`, note
  present) and failed under mutation M3, which is the direction that matters —
  a caveat that could turn READY into NOT READY.
- **Never wrongly silent:** `test_trades_needed_had_no_caller_so_the_sample_size_argument_never_reached_the_verdict`
  and `test_the_sample_size_note_uses_the_same_multiplicity_as_the_bound`
  confirm the note fires and carries the right, Sidak-corrected number when it
  should; `test_the_sample_size_note_is_silent_when_the_sample_is_already_large_enough`
  confirms it stays silent once the sample is big enough or the book is
  already losing.

## Conclusion

`safe_to_merge = true`. Lint clean, full suite green at the numbers the
commit message claims, all 12 added test cases genuinely guard (mutation
kills confirmed on all 5 named mutations), the call path is traced end to end
with no boot/replay coupling, no new `raise` was introduced, and both
`rebuild_portfolio` and `build()` replay the live ledger cleanly to the exact
live cash figure.
