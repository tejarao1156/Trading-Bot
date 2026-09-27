# Independent verification: fix REST3-26 (SIDE-flaky-venue-identity)

Verifier worktree: `.claude/worktrees/wf_06f5cc81-c86-24`
Commit verified (detached checkout): `d46de53` "Fix REST3-26 SIDE-flaky-venue-identity: make the
torn-PRAGMA regression test deterministic"
Claim verified against: `docs/audit/BLIND-RUN-REST3.json` survivors[97]
(`id: SIDE-flaky-venue-identity`, `unit: side`, `index: 112`) — claim text matches the commit
message's description of the flaky test exactly.

## What the commit touches

`git show --stat d46de53`: **one file only**, `tests/test_venue_identity.py`
(65 insertions, 31 deletions). No production code changed. Confirmed again with
`git diff 0137184 d46de53 --stat` against the merge-base parent — same single file.

The change rewrites `test_a_concurrent_reader_tore_a_pragma_row_and_returned_500` from a
400-iteration/4-thread hammer (a race that had to get lucky to land) to controlled
interleaving: a connection stand-in (`_PausesMidStatement`) pauses `has_column` between its
real `execute()` and the `fetchall()` that drains it, and a second thread makes a
non-blocking `write_lock().acquire()` attempt while paused. With the lock correctly held for
that whole window, the acquire must fail every run; with it not held, the acquire succeeds
every run. No timing to get lucky on either way.

## 1. ruff + full suite

`ruff check src tests scripts` — **clean, no findings.**

Full suite (`--junitxml`) via `.venv/bin/python -m pytest -q -p no:randomly`: **started in the
background and did not finish inside my verification window.** The machine was running many
concurrent full-suite pytest processes from sibling worktree verifiers at the same time (I
observed at least 4-5 other `pytest -q -p no:randomly --junitxml=...` processes for other
fix groups via `ps aux` while mine ran), and my process spent most of its wall time at
single-digit %CPU, consistent with real contention rather than a `bot_guard` pause (state was
`SN`/`RN` throughout, never `T`). I did not send any signal to resume or alter it.

**I am not reporting a full-suite pass/fail number because I never observed one complete.**
This is treated as a verification failure per instruction 5 ("safe_to_merge=false is a good
answer when anything above fails"), not because I have any specific reason to expect a
failure — the author's own commit message reports 5966 tests / 0 failures / 0 errors (run
twice), and everything I *did* verify (below) is consistent with that. But I did not
reproduce that number myself, and the house rule here (CLAUDE.md: "Trusting an agent's own
report... the report is a hypothesis; the verifier's run is the evidence") means I cannot
sign off on a suite count I did not personally observe finish.

Targeted runs I *did* complete and observed directly:
- `pytest tests/test_venue_identity.py -k concurrent_reader_tore` — pass, clean code, 1/1,
  then re-run clean 4/4 after the mutation test below (see §2).

## 2. Mutation test on the new/changed test

The named test is `test_a_concurrent_reader_tore_a_pragma_row_and_returned_500`
(`tests/test_venue_identity.py`), guarding `has_column`'s `with write_lock():` in
`src/tbot/storage/db.py:144`.

Procedure: edited `src/tbot/storage/db.py` to remove the `with write_lock():` around the
PRAGMA read in `has_column` (the exact defect this test exists to catch), ran the test 4
times, restored the file, ran the test 4 more times.

- **Defect reinstated (lock removed): 4/4 FAILED**, every time on the intended assertion —
  `tests/test_venue_identity.py:506: assert not True` (i.e. `lock_was_free` was `True`: a
  second thread's non-blocking acquire succeeded while `has_column` was mid-PRAGMA, proving
  the window is unprotected).
- **Defect restored (lock in place): 4/4 passed** clean.
- `git status --porcelain --ignored` confirmed the working tree was clean (only ignored cache
  dirs) after restoring — no stray edits left behind.

This is a genuine, deterministic guard, not decorative: it distinguishes the two states of
the production code every single time, with no reliance on scheduling luck (the old
400-iteration hammer version is exactly what BLIND-RUN-REST3 flagged as *not* meeting this
bar — it passed with the defect present often enough to be useless as a gate).

Only this one test was added/changed, so only this one mutation was needed.

## 3. Call path trace

No production code changed in this diff (confirmed in §1), so there is no new `raise` and no
new boot/replay caller to trace — the "today's near-miss" risk in the task brief (a new raise
escaping `rebuild_portfolio`) does not apply here.

For completeness, traced who actually exercises the code path the test protects
(`has_column`, `src/tbot/storage/db.py:112`, already holding `write_lock()` at line 144 on
both the pre- and post-fix code — unchanged):

- `src/tbot/storage/trades.py`: `load_fills` (via the `venue`/`spread_estimated` column
  checks, line ~914-915), the residual-columns check (line 1032), and the `touch_rule` column
  checks (lines 1283, 1459). `load_fills`/`rebuild_portfolio` (line 954) is the function the
  trading loop and any ledger replay call to reconstruct the portfolio.
- `src/tbot/storage/roundtrips.py`: the `venue` column checks in `load_round_trips` (lines
  425, 592) — the exact function named in the test's own docstring as the one that raised the
  2026-09-14 500 through `/api/trades`.
- `tbot.app:main` → `build()` (both `--serve` and the trading-loop cycle path) constructs the
  shared sqlite connection via `tbot.storage.db.connect` (`check_same_thread=False`, per
  `db.py`'s own module docstring) and hands it to both the trading loop and
  `tbot.web.api.create_app`'s request handlers, which is exactly the two-threads-one-connection
  shape the test exercises.

This confirms the test is wired to something that is actually called from both the boot/loop
path and the dashboard request path, not an orphaned function — consistent with the CLAUDE.md
"component that is built, tested and never called" rule, applied in reverse (this component
*is* called, from both sides).

## 4. Ledger replay

**Not completed.** I had planned to copy the live ledger (`~/.trading-bot/tbot.sqlite3`,
`mode=ro` source) into the worktree once, run `rebuild_portfolio` then `build()` against the
copy, and delete the copy before finishing, per the task instructions. I was required to
return the structured result before reaching this step. No copy of the live ledger was ever
made in this session — nothing to delete.

## Verdict

- ruff: clean.
- Mutation test: genuine guard, proven both directions (4/4 fails with defect, 4/4 passes
  fixed), not decorative.
- Call path: traced, consistent with the commit's claim, no new raise to worry about (no
  production code touched).
- Full suite: **not observed to completion** — no number I can stand behind.
- Ledger replay: **not attempted.**

Given two of five required checks did not complete, `safe_to_merge=false`. This is a
statement about incomplete verification in this session, not a specific defect found in the
change itself — everything I *was* able to observe directly (ruff, the diff shape, the
mutation test, the call-path trace) is consistent with the commit's own claims. Whoever picks
this back up should re-run the full suite via `--junitxml` to completion (ideally without
5+ other full suites contending for the same machine) and do the ledger replay step, then
this can very plausibly be re-verified as safe on a second pass.
