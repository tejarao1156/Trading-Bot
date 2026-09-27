# Independent verification — fix group REST3-24

Commit under test: `9a4fa3b50d69fa52072adaca54292c23fdeea7d1` "Fix REST3-24
test-integrity#13: pin the drawdown halt to cost, not marks" (checked out
detached in a dedicated worktree). Claims to fix `survivors[71]` in
`docs/audit/BLIND-RUN-REST3.json` (test-integrity#13: a mutant changing
`realised_float_equity=portfolio.equity() - reserve` to
`portfolio.equity(marks) - reserve` in `src/tbot/risk/drawdown.py` survived
the full suite). The commit is **test-only**: it adds
`tests/test_the_drawdown_halt_could_trip_on_marked_equity.py` (127 lines);
`src/tbot/risk/drawdown.py` and every other source file are unchanged from
`base_tsla`. The author's claim is that current code was already correct and
this was a missing regression test, not a live bug.

## 1. ruff and full suite (real numbers, not the author's report)

- `ruff check src tests scripts`: **All checks passed.**
- Full suite, `.venv/bin/python -m pytest -q -p no:randomly --junitxml=...`
  run to completion in the foreground (machine was heavily loaded with many
  other concurrent verifier/build pytest processes; this run alone took
  ~2m40s of CPU-contended wall time):
  - **tests: 5969, failures: 0, errors: 0, skipped: 10** (counted from the
    junitxml `testsuite` attributes, not from the printed summary line).
  - Matches the author's reported 5,969 / 0 / 0 / 10 exactly.

## 2. Mutation-proof of every test the commit added

The commit adds exactly one test file with three tests, all three built
around the single line in `src/tbot/risk/drawdown.py::float_state`:

```
realised_float_equity=portfolio.equity() - reserve,
```

Reinstated the described mutant by hand (`portfolio.equity()` →
`portfolio.equity(marks)` on that line), ran only the new file:

```
tests/test_the_drawdown_halt_could_trip_on_marked_equity.py
  test_realised_float_equity_is_the_same_whatever_marks_are_handed_in   FAILED
  test_the_drawdown_halt_could_trip_on_marked_equity                    FAILED
  test_a_marked_up_position_does_not_paper_over_a_realised_drawdown     FAILED
```

All three failed on the reinstated defect (obtained 210.0 vs expected
350.0; obtained 700.0 vs expected 250.0, etc. — the marked figure leaking
into the field the halt is supposed to read at cost). Restored the file and
confirmed `git status --porcelain -- src/tbot/risk/drawdown.py` and
`git diff -- src/tbot/risk/drawdown.py` are both empty (byte-identical to
the commit under test), matching the author's stated restore step.

**Count: 3 of 3 added tests genuinely guard the described mutant. 0
decorative.** (No test in this commit passed both with and without the
defect — I did not find any test that needed to be discounted.)

## 3. Call path, `tbot.app:main` → the touched code

No source line changed, so this traces the pre-existing wiring the new
tests pin, to confirm `float_state` is really the function the live cycle
uses (not a parallel/unused copy):

- `src/tbot/app.py::build()` constructs `Engine(..., drawdown_halt=drawdown,
  ...)` (around line 5514), with `drawdown = DrawdownHalt(Path(config["data_dir"])
  / FILENAME)` built earlier in `build()` from the same `rebuild_portfolio`d
  `portfolio`.
- `src/tbot/engine.py::Engine._drawdown_gate()` (line 3783) is called every
  cycle from the engine's run path (`result.drawdown_halt =
  self._drawdown_gate(marks, result)`, lines 989 and 1311) and calls
  `float_state(self.portfolio, self.config, marks)` at line 3812 — the exact
  function and the exact field (`realised_float_equity`) the new tests pin.
- `state.breached` (built from `realised_float_equity` vs `halt_level`)
  drives `self.drawdown_halt.arm(...)` / `.expire_acknowledgement(...)`
  immediately after.
- Readers: `DrawdownHalt.arm()`/`expire_acknowledgement()` off the same
  state, and the read-only `/api/drawdown` and `/api/account` dashboard
  endpoints in `src/tbot/web/api.py`, which serve `realised_float_equity`
  and `float_equity` side by side (confirmed present, not re-verified
  line-by-line since neither file changed in this commit).

This is a live, wired path: `float_state` is not orphaned, and
`realised_float_equity` is the exact figure `_drawdown_gate` uses to decide
`breached`. No raise was introduced anywhere on this path (no source
changed), so there is nothing new to trace into `rebuild_portfolio` or boot
— consistent with the author's claim — and I additionally ran the boot/replay
path directly (see §4) rather than taking that claim on trust.

## 4. Live ledger replay (rebuild_portfolio, then build())

- Copied `~/.trading-bot/tbot.sqlite3` **once**, opened as `mode=ro`, via
  `sqlite3.Connection.backup()` into a throwaway file under this session's
  scratchpad (`.../scratchpad/ledger-copy-rest3-24/tbot.sqlite3`). The live
  file was never opened for writing.
- Step 1 — `tbot.storage.trades.rebuild_portfolio(conn, 1000.0)` directly
  against the copy: **OK**. `equity()=934.51`, cash `934.51`, 15 open
  positions, "replayed 50 fills from the ledger: cash $934.51, 0 open" (the
  0-open text there is the ledger-order log's own wording, not the final
  book state), and 3 cross-venue fills correctly skipped-and-logged rather
  than raised (a pre-existing, documented 2026-09-22 condition unrelated to
  this commit — see the long comment in `rebuild_portfolio`).
- Step 2 — `tbot.app.build(env, read_only=True)` with `TBOT_DATA_DIR` /
  `TBOT_SQLITE_PATH` pointed at the same copy, no venue armed: **OK**.
  Completed without raising, logged the expected
  `DESK HALTED AT BOOT: THIS DESK IS SHUT AND WILL NOT REOPEN BY ITSELF`
  (the documented, correct behaviour for a real venue-held book replayed
  with no venue adapter present — not a crash), and returned a working
  `Application` with `engine.portfolio.equity()=934.51`.
- Neither step raised. No new `raise` exists anywhere in this commit's diff
  (test-only), so this replay is confirming the *pre-existing* boot/replay
  path stays clean, matching the "near-miss" instruction in this task: I
  traced every caller of anything the commit makes raise — there is none,
  since nothing in `src/` changed.
- Deleted the ledger copy directory and my scratch scripts afterward;
  `~/.trading-bot/tbot.sqlite3` was not modified (only ever opened
  `mode=ro`).

## Verdict

- ruff: clean.
- Full suite: 5,969 tests, 0 failures, 0 errors, 10 skipped — independently
  reproduced.
- All 3 added tests are mutation-proven against the exact mutant described in
  `BLIND-RUN-REST3.json` survivors[71]; none are decorative.
- Call path confirmed live and wired (no orphaned code, no new raise on any
  boot/replay path).
- Live ledger replay (rebuild_portfolio then build()) against a one-time,
  read-only copy: both steps completed without raising; copy deleted.
- The commit changes no source file — it is a pure regression-test addition
  over already-correct code, exactly as claimed, and adds no risk to
  boot/replay/live paths because it touches none of them.

**safe_to_merge = true**
