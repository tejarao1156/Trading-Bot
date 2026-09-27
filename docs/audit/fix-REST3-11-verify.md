# Independent verification — fix group REST3-11

Verifier: independent session, did not author the fix. Commit under test:
`e43896c1217336eb443ce835795228adfa62992c` — "Fix REST3-11 review finding: the
unproven-vs-losing reason never reached result.errors".

Claim under review: `docs/audit/BLIND-RUN-REST3.json` survivors[73] (the
`earned_confidence` unproven-vs-losing distinction), review finding
`review-REST3-11.json` MAJOR: `earned.reason` was computed but never reached
`result.errors` or any other reader, and (a sibling bug traced by the same
finding) the unproven branch of `earned_confidence` doubled the `path:` prefix
in `verdict.reason`.

## 1. ruff and full suite

```
ruff check src tests scripts
```
Result: **All checks passed.** (no findings)

```
python -m pytest -q -p no:randomly --junitxml=.../junit-rest3-11.xml
```
Result from the junit XML root element (not a summary line):
`errors="0" failures="0" skipped="10" tests="5926"`, `time="268.417"`. Process
exit code 0. This matches the commit message's own claim (5926 tests, 0
failures, 0 errors, 10 skipped) exactly.

Full suite ran under heavy concurrent load (multiple other REST3-* verifier
processes on the same machine, several deprioritized by the shared bot_guard
renice loop). It completed to green regardless; no test was paused past
completion, no `kill -CONT` or any resume of a bot_guard-paused process was
used.

## 2. Mutation-testing the two new regression tests

**`tests/test_opening_drive.py::test_the_earned_reason_reaches_result_errors_not_just_earneds_own_field`**

- Mutation A — revert the `app.py` wiring (drop the `f" ({earned.reason})"`
  append, restoring the pre-fix `result.errors.append(...)` line verbatim).
  Ran the test alone: **FAILED** —
  `AssertionError: earned.reason (the unproven-vs-losing distinction) never
  reached result.errors; got ["opening drive +0.60% from the open: ... 0.60
  threshold this desk is acting at"]`. Restored the file; `git diff` empty
  afterward.
- Mutation B — reinstate the doubled `f"{path}: "` prefix in `earned.py`'s
  unproven branch. Ran the same test: **FAILED** —
  `AssertionError: the path prefix doubled; got [... "(opening_drive:
  opening_drive: lower bound 48.8% ...)"]`. Restored; `git diff` empty
  afterward.

This test genuinely guards both directions of the fix it claims to guard.

**`tests/test_a_demoted_path_could_never_earn_its_way_back.py::test_the_unproven_reason_does_not_double_the_path_prefix`**

- Reinstated the doubled `f"{path}: "` prefix in `earned.py` (same edit as
  Mutation B above). Ran the test alone: **FAILED** —
  `AssertionError: the path prefix doubled: "opening_drive: opening_drive:
  lower bound 48.8% ..."` (`2 == 1` on the `.count("opening_drive")`
  assertion). Restored; `git diff` empty afterward.

Both new tests are mutation-proven in both directions I could construct from
the diff (dropping the reason from `result.errors`; reinstating the doubled
prefix). Neither is decorative. After every mutate/restore cycle,
`git status --porcelain` on `src/tbot/app.py` and `src/tbot/learning/earned.py`
showed no diff, confirming the restore was exact.

I did not separately re-run the six pre-existing mutation directions the
commit message claims for the original survivors[73] fix (the confidence/
demotion logic itself) — that logic is untouched by this diff (only
`verdict.reason` string construction and one `result.errors.append` call
changed), and the full-suite green run above already re-executes those six
tests unmodified. Scope of this diff is a reason-string plumbing/cosmetic fix,
not the confidence computation, so I concentrated mutation effort on what this
diff actually changes.

## 3. Call-path trace, `tbot.app:main` to the fixed code

- `main` (`src/tbot/app.py:5633`) → `_serve`/`_run_loop`/`_supervised` →
  `Application` built by `build()` (`src/tbot/app.py:4324`).
- `build()` constructs `Engine(..., propose=_make_proposer(config, dashboard,
  drive_log, desk_fires=desk_fires), ...)` (`src/tbot/app.py:5551`).
- `_make_proposer` (`src/tbot/app.py:3617`) is a closure factory; the returned
  `propose` closure calls `_opening_drive_intents(...)` at
  `src/tbot/app.py:3772`, which is the **live, per-cycle** trading-loop stage.
- `Engine.tick()` (`src/tbot/engine.py:882`) calls `self.propose(snapshot,
  clusters, result)` at `src/tbot/engine.py:1378` — the only call site of the
  proposer, confirming `_opening_drive_intents`, and therefore the new
  `result.errors.append(... {earned.reason} ...)` line, executes once per live
  cycle when the confidence gate refuses.
- Inside `_opening_drive_intents` (`src/tbot/app.py:2830`), the fixed lines
  are at `src/tbot/app.py:2969-2986`: `earned = earned_confidence(...)`, then
  on refusal the `result.errors.append` line that now appends
  `f"({earned.reason})"`.
- `earned_confidence` (`src/tbot/learning/earned.py`), the function whose
  unproven branch had the doubled prefix, is called from exactly this one
  production call site (confirmed by grep: no other call to
  `earned_confidence` in `src/` outside its own tests).
- **This is a live per-cycle stage, not boot or replay.** Traced separately
  (see §4): `rebuild_portfolio` (`src/tbot/storage/trades.py:696`) — the boot
  replay path the near-miss warning is about — has zero references to
  `earned`, `opening_drive`, or `_opening_drive_intents` (grepped, no hits).
  The new code this diff adds is a `result.errors.append` (a list append,
  never raises) and an f-string interpolation of `earned.reason`, which is
  always a `str` (every `Earned(...)` construction in `earned.py` passes a
  string literal/f-string for `reason`, never `None` or an unformatted
  object) — no new exception type was introduced anywhere in this diff, in
  either boot, replay, or live-cycle code.

## 4. Ledger replay

Copied the live ledger **once**, read-only source
(`~/.trading-bot/tbot.sqlite3`), into the worktree's scratch directory, then:

1. `tbot.storage.db.connect(copy_path)` + `migrate(conn)` +
   `tbot.storage.trades.rebuild_portfolio(conn, starting_cash=1000.0)` — ran
   to completion, no exception. Output: `replayed 50 fills from the ledger:
   cash $934.51, 0 open`, plus the expected/documented `ERROR` log line for 3
   cross-venue fills (a **designed degraded mode** per the docstring on
   `rebuild_portfolio` — "recorded and skipped, never raised" — not a crash;
   see the comment block at `src/tbot/storage/trades.py:711-741`).
2. `tbot.app.build(env={"TBOT_SQLITE_PATH": copy_path, "TBOT_DATA_DIR":
   <scratch dir>, "TBOT_DRY_RUN": "true"}, broker=SimulatedBroker(),
   read_only=True)` — ran to completion, no exception, no live-venue or
   credential access (broker injected short-circuits `_live_broker`).
   `application.engine.portfolio.cash == 934.51`, matching step 1 exactly,
   `application.close()` clean.

**Result: ledger replay ok** — no traceback out of either `rebuild_portfolio`
or `build()`. This directly checks the near-miss's own failure mode (a new
`raise` escaping into the boot/replay path): confirmed above by both the grep
(no `earned`/`opening_drive` reference in `trades.py`) and by actually running
`rebuild_portfolio` against the real, current live ledger and having it
complete without a traceback.

Deleted the copied ledger file and the scratch data dir immediately after
(`rest3-11-ledger-copy.sqlite3`, `rest3-11-replay.py`,
`rest3-11-data-dir/`). Confirmed absent afterward.

## 5. Requirement zero — nothing may degrade the app

This diff changes only: (a) what string is appended to `result.errors` on an
existing refusal path (adds detail, does not change *whether* it refuses —
the `if confidence < act_threshold:` condition and the `return []` are
untouched), and (b) a cosmetic double-prefix in a reason string nothing in
`src/` outside tests previously read. A guard that could refuse a legitimate
trade is unchanged: the confidence/demotion arithmetic in `earned_confidence`
(the `lower`, `upper`, `break_even` comparisons and the `Earned(...)`
`confidence`/`demoted` values) is byte-for-byte identical before and after
this diff — only the `reason` string's construction changed. Verified by
`git show HEAD -- src/tbot/learning/earned.py`: the only line touched in the
unproven branch is the f-string prefix.

## 6. Working-tree hygiene

`git status --porcelain --ignored` at the end of this session shows only
ignored cache directories (`.pytest_cache/`, `.ruff_cache/`,
`**/__pycache__/`) — no stray files, no uncommitted edits. The mutation edits
to `src/tbot/app.py` and `src/tbot/learning/earned.py` were each restored
immediately after their test run and `git diff` confirmed empty before moving
to the next mutation.

## Verdict

- ruff: clean.
- Full suite: 5926 tests, 0 failures, 0 errors, 10 skipped (matches the
  commit's own claim).
- Both new regression tests are mutation-proven in both directions
  constructible from this diff; neither is decorative.
- Call path traced from `tbot.app:main` through `Engine.tick` to
  `_opening_drive_intents` to `earned_confidence`; confirmed live-cycle only,
  no boot/replay overlap (grep-confirmed and replay-confirmed).
- Ledger replay (`rebuild_portfolio` then `build()`) against the live ledger:
  **ok**, no traceback, cash reconciles between the two steps.
- Copied ledger and scratch artifacts deleted; working tree clean.

**safe_to_merge = true.**
