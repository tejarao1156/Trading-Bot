# Independent verification: fix W1-5 (commit 6e8d7ea)

- **Target:** `survivors[16]` of `docs/audit/BLIND-RUN-BCD-W1.json`, unit risk-rules, index 4. R12's `OrderIntent.has_uncovered_short` let one long leg cover any number of short legs.
- **Commit:** `6e8d7ea` "Fix W1-5: R12 let one long leg cover any number of shorts". Its parent is `bdfe5db`. `base_tsla` has since moved to `e01f53e`, but I verified the commit as given.
- **Files changed:** `src/tbot/risk/order.py` (+27/-13) and a new file, `tests/test_blind_w1_order.py` (135 lines, 12 tests).
- **Verifier:** independent. I did not write this fix. I worked in worktree `wf_114a5fc3-294-5`, detached at `6e8d7ea`.
- **Location of this file:** the agent sandbox refused writes to the shared checkout. This file therefore lives at the same relative path inside the verifier worktree. Copy it to the main checkout's `docs/audit/` if wanted.

## Verdict

**SAFE TO MERGE.** Blocking findings still open: 0. One observation below is non-blocking. It concerns a malformed input that no production path can build.

| check | result |
|---|---|
| `ruff check src tests scripts` | All checks passed (rc 0) |
| Full suite, counted from the junitxml | **4522 tests, 0 failures, 0 errors, 9 skipped** (746.7 s). The new file contributes 12 of these. |
| Added tests shown to fail under a mutation | **12 of 12**. None is decorative. |
| Tests that fail when the original defect is put back | 3 of 12, including the named test |
| Call path from `tbot.app:main` | traced (section 3) |
| Boot replay on a one-time copy of the live ledger | **ok**. `rebuild_portfolio` ok, and `build()` ok. |

## 1. Lint and suite

- **Lint:** `ruff check src tests scripts --no-cache` printed "All checks passed!".
- **Suite command:** `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=<worktree>/vtmp/full.xml`
- **Counts:** I parsed them from the junitxml, not from the summary line.
  - The testsuite attributes were `tests=4522 failures=0 errors=0 skipped=9`.
  - Counting `<testcase>` elements directly gave the same figures.
  - 12 of the testcases have classname `tests.test_blind_w1_order`.
- **Import path:** pytest's `pythonpath = ["src", "."]` makes the run import the worktree's `src`. A bare interpreter would import the main checkout's editable `src` instead. I set `sys.path` explicitly for every out-of-pytest probe and asserted the path.

## 2. Mutation testing of every added test

**How the mutants were run.** The live suite was running in the worktree, so I did not edit the worktree's `src`.
- I copied `src`, `pyproject.toml`, `tests/conftest.py` and the new test file into an isolated directory, `vtmp/mut`.
- I rewrote only the body of `has_uncovered_short` there.
- For each mutant, I ran the new test file with `--rootdir=vtmp/mut -c vtmp/mut/pyproject.toml` and read the junitxml.
- **Checks on the harness:**
  - The unmutated copy passes 12/12.
  - The always-False mutant fails 6 tests, which shows the copy's `src` is the one being imported.
  - Pristine source was restored in a `finally` block, and I confirmed it byte-identical afterwards.

| mutant | tests that fail |
|---|---|
| **M0: the original pre-fix body put back (the defect)** | `test_one_long_leg_was_counted_as_covering_two_short_legs`, `test_two_longs_do_not_cover_three_shorts_split_across_legs`, `test_a_short_leg_with_a_nonpositive_ratio_cannot_cancel_another_short` |
| M1: drop the `ratio < 1` short guard | `test_a_short_leg_with_a_nonpositive_ratio_cannot_cancel_another_short` |
| M2: long ratio not clamped with `max(.,0)` | `test_a_malformed_long_ratio_does_not_make_a_long_only_order_uncovered` |
| M3: the key ignores expiry | `test_a_long_of_another_expiry_still_does_not_cover_a_short` |
| M4: the key ignores right | `test_a_long_of_the_other_right_still_does_not_cover_a_short` |
| M5: too strict, any short counts as uncovered | the 1x1 vertical, two-for-two, ratio-2 long and call+put vertical tests (4) |
| M6: too strict, long ratio capped at 1 | `test_one_long_at_ratio_two_still_covers_two_shorts` |
| M7: too strict, `v <= 0` | the 4 requirement-zero spread tests and the malformed-long test (5) |
| M8: always False | the named test, the 3-short test, the other-right test, the other-expiry test, the 1x2-by-ratio test and the malformed-long test (6) |
| M9: count legs and ignore ratio | the ratio-2 test, the 1x2-by-ratio test and the malformed-long test (3) |
| M10: always True | the plain-long test, the 4 spread tests and the malformed-long test (6) |
| M11: long legs subtract | the plain-long test and the 4 spread tests (5) |

**Results.**
- **Every one of the 12 added tests fails under at least one mutant**, so none is decorative. This includes `test_a_plain_long_single_leg_still_has_no_uncovered_short`, which fails under M10 and M11.
- **The named regression test fails when the real defect is put back (M0).** It passes on the fix.
- **Scope of M0.**
  - Only 3 tests fail under M0. These are the defect guards.
  - The other 9 pass under M0 by design. They guard the new code in the other direction: covered spreads must still pass (requirement zero), and the existing boundaries must not loosen. Each of the 9 is mutation-proven against its own mutant above.
- **Requirement zero, tested both ways.**
  - Every shape that really is covered still passes R12 through `evaluate`: a plain long, a 1x1 vertical, two longs for two shorts, one long at ratio 2 for two shorts, and a call vertical beside a put vertical.
  - All 4 spread tests fail under M5, M7, M10 and M11 (the too-strict mutants), and the plain-long test fails under M10 and M11.
  - A fix that refused legitimate spreads would be caught.
- **Production shape.** Every production intent is a single BUY leg (`app.py:2854`, `app.py:3856`, `signal_desk.py:403`, `lab.py:2671`). That shape gives `net = {key: +1}`, which yields `False`, the same as before. The plain-long test proves this, and it is mutation-proven.

## 3. Call path from `tbot.app:main` to the fixed code

`tbot.app:main` (app.py:5071)
-> `_serve` (5356) or `_run_loop` (5349)
-> `_supervised(...)` (5307) -> `Supervisor.supervise` -> `app.run` (5331)
-> `Application.run_once` (998, called at 1307)
-> `self.engine.tick(at)` (app.py:1101)
-> `Engine.tick` (engine.py:860) -> `evaluate(intent, ctx)` (engine.py:1361)
-> `r12_defined_risk_only` (rules.py:531) -> `OrderIntent.has_uncovered_short` (order.py:67).

**Other callers of `evaluate`:**
- the strategy lab (`research/lab.py:2683`, via `Application.run_once` -> `self.lab.run_cycle` at app.py:1436)
- `research/intraday_exit_replay.py:1101`

**`has_uncovered_short` has exactly one caller in `src`:** R12, at rules.py:531.

**Exits bypass R12.**
- The single-leg SELL exits (engine.py:2266, lab.py:2296) are built without calling `evaluate`.
- The legs that `broker/webull.py:3145` rebuilds from venue orders are not evaluated either.
- Neither path's behaviour changes.

**Raise safety.**
- The new body does only dict arithmetic over `leg.quote.right`, `leg.quote.expiry` and `leg.ratio`. `Leg` and `OptionQuote` always carry these fields.
- It adds no raise. So no cycle, boot path or replay path can newly raise because of it.
- `rebuild_portfolio` and `build()` never call it. They replay fills, not intents.

**Upstream and downstream.**
- **Writer:** the engine's proposers, which build intents every tick inside `Engine.tick`. The lab builds them inside `lab.run_cycle` on the same cycle.
- **Reader:** R12's verdict goes into `Decision.verdicts`. That lands in `result.decisions` and `priced_candidates`, and the rejection table and dashboard show it.
- **Across a restart:** this is a pure property with no state, so nothing persists.
- **Venue:** the check does not depend on the venue. The same geometry is judged identically for simulator and Webull.

## 4. Boot replay on a one-time copy of the live ledger

1. **Copy.** I opened `~/.trading-bot/tbot.sqlite3` as `file:...?mode=ro` and copied it once with `sqlite3.backup` to `<worktree>/vtmp/ledger/tbot.sqlite3` (145,195,008 bytes).
2. **Isolation.**
   - I stripped `TBOT_*`, `WEBULL_*`, `ALPACA_*`, `OPENROUTER_*` and `SUPABASE_*` from the environment.
   - I blocked non-unix `socket.connect`, `create_connection` and `getaddrinfo`.
   - I made `load_dotenv` a no-op in `tbot.app` and `tbot.storage.postgres`.
   - I asserted that `_WEBULL_ARMED_AT_START` was False and that `tbot` was imported from the worktree `src`.
3. **`rebuild_portfolio(connect(copy), 1000.0)`: ok.** Cash was 957.7500341999998 and `len(positions)` was 14.
4. **`build({TBOT_DATA_DIR: copy dir, TBOT_DRY_RUN: "true"})`: ok.** It returned an `Application`.
   - It logged "replayed 46 fills from the ledger: cash $957.75, 0 open".
   - It logged the 3 cross-venue simulator fills it refuses, which is already known.
   - It came up in "DESK HALTED AT BOOT", the designed state for a Webull ledger with no venue armed.
5. **Cross-check.** A read-only `curl http://127.0.0.1:8787/api/account` returned cash 957.7500341999998 and realised_pnl -40.00, which matches the replay.
6. **Cleanup.** A `finally` block removed the copy, and the script printed "copy removed: True".

## 5. Non-blocking observation (NOT a production defect; recorded for the author)

**A NaN ratio now reads as covered.** The docstring says "a short leg whose ratio is below one is malformed and is read as uncovered", but `leg.ratio < 1` is False for NaN. I probed the worktree code directly:

| probe | result |
|---|---|
| `[SELL C390 ratio=nan]` | `has_uncovered_short` **False**. The pre-fix code returned True. |
| `[BUY C380 ratio=nan, SELL C390]` | **False**. The pre-fix code returned True. |
| `[BUY C380, SELL C390 ratio=1.5]` | True, which is correct |
| `[BUY C390, SELL C390]` (same OCC) | False. It is a wash, not naked risk. The triage's secondary suggestion ("refuse a BUY and a SELL of the same OCC") was not implemented. That does not affect R12's stated purpose. |

**Why it does not block.**
- `Leg.ratio` is typed `int`.
- Every constructor in `src` passes the default of 1, or `max(1, int(...))` (webull.py:3163).
- No production or replay path can produce a NaN ratio.
- The original finding was itself latent, with final_severity COSMETIC.

**Suggested hardening.** A one-line change, `if not leg.ratio >= 1: return True` for shorts and `max(leg.ratio, 0) if leg.ratio >= 0 else 0` for longs, would make the fail-closed claim hold for NaN too. A NaN case added to `test_a_short_leg_with_a_nonpositive_ratio_cannot_cancel_another_short` would guard it.

## 6. Housekeeping

- **Deleted.** Everything I created in the worktree went under `<worktree>/vtmp/`: the replay and mutation scripts, the isolated mutation copy, the junitxml files, the logs and the ledger copy. I deleted it all, along with `__pycache__`, `.pytest_cache` and `.ruff_cache`.
- **Clean worktree.** After cleanup, and before this notes file was written, `git status --porcelain --ignored` in the worktree printed nothing. The only file this verifier leaves behind is this notes file. The worktree is still detached at `6e8d7ea`, and tracked files are unmodified.
- **What I did not do.**
  - I did not edit tracked `src` or `tests`.
  - I did not restart, stop or reconfigure the live bot.
  - I did not touch `.env` or any plist.
  - I placed, cancelled, amended and previewed nothing at Webull.
- **Load on the host.** Suite timing was slowed by heavy memory pressure: many concurrent verifier suites were running and swap was about 2.4 GB used. No test timed out or failed.
