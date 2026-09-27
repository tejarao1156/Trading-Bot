# Independent verification: fix group W3-22

**Fix target:** survivors[57] (index 12 within its file, unit `learning-rest`)
in `docs/audit/BLIND-RUN-BCD-W3.json`. Defect: `earned_confidence` accepted a
`path_performance` record whose `wins`/`n` could not be true (`wins > n`,
negative `wins`, negative `n`), and a record with an infinite `n` or `wins`
(`json.loads` accepts `Infinity`) raised `OverflowError` out of a function
whose docstring promises it never raises.

**Commit verified (detached HEAD):** `be57fb30d6119bf1ba94ddc4fcc03a337cf104e1`
("Merge base_tsla (W3-21) into W3-22 again so the result descends from
base_tsla"). This is a re-merge chain: the substantive change is entirely in
two commits reachable from it —
`6650810f284e8fbb6912c0b9a0304324e2095f04` ("Fix W3-22: a record with more
wins than trades was admitted at the ceiling") and
`fce162cbcfe2a3b99a86a80ec4f28669733ab173` ("W3-22 re-merge: strengthen the
negative-count test's mutation proof"). Confirmed by diffing the merge lineage
(`git diff 86f6cf7 be57fb30...`) that only two files carry W3-22-specific
content: `src/tbot/learning/earned.py` and
`tests/test_a_record_with_more_wins_than_trades_was_admitted_at_the_ceiling.py`;
every other file touched between those two commits (forecast.py,
marketview.py, timeto.py, volatility.py, attribution.py, shadow.py,
buystate.py, etc.) belongs to other already-merged fix groups (W3-3, W3-14,
W3-17, W3-19, W3-21) pulled in by the two "re-merge base_tsla" commits, not to
W3-22.

I did not read this file's own earlier round, `fix-W3-22-verify.round1.md`,
or trust the authoring commit messages' claims. Everything below is from
running the code myself.

## 1. ruff and the full suite

`ruff check src tests scripts`: **all checks passed, clean.**

Full suite, `--junitxml`, counted from the XML `testsuite` attributes, not
from a summary line:

- **First attempt (discard):** I started the suite with a trailing `&`
  (backgrounding it myself instead of using the harness's supervised
  background), which orphaned the process and reparented it to launchd (pid
  1). That made `tests/test_instance_lock.py`'s two "second bot" tests
  misfire: `_restartable_by_launchd()` in
  `src/tbot/ops/instance_lock.py:769` checks `os.getppid() == 1`, my orphaned
  pytest process satisfied that, and the in-process `main(["--once"])` call
  under test took the "I am the launchd service, so a competing hand-run
  process must be the loser, exit 75" branch instead of the plain
  `LOSER_EXIT_CODE=0` branch the test expected. This is a documented false
  positive in that function's own docstring ("an orphaned hand-run process
  reparented to pid 1 exits 75"), reproduced by my own execution mistake, not
  by the W3-22 diff. Confirmed by rerunning just those two tests in the
  foreground (`getppid() != 1` there): both pass. `tests/test_instance_lock.py`
  is untouched by this diff (`git diff` on the two W3-22 commits shows no
  changes to it).
- **Second attempt (the one that counts):** re-ran under a properly supervised
  background job (not self-orphaned). Result, from the XML:
  **tests=5364, failures=0, errors=0, skipped=10.** No `test_instance_lock.py`
  failures this time.

## 2. Mutation-proving every test the fix added

`tests/test_a_record_with_more_wins_than_trades_was_admitted_at_the_ceiling.py`
adds 6 `def test_` (one parametrized ×2), 7 test IDs total, all green at
baseline. For each, I edited `src/tbot/learning/earned.py` in place,
reinstated the named defect, ran the file, confirmed the named test(s) failed
for the right reason, then restored the exact original text and confirmed
`git diff` on the file was empty before moving to the next mutation (never
ran two mutations at once).

- **Mutation A — delete the whole inconsistency guard** (`if n < 0 or wins <
  0 or wins > n: ...`, lines 93-100). Result: 3 of 7 tests fail, all for the
  right reason —
  - `test_a_record_with_more_wins_than_trades_is_not_admitted_at_the_ceiling`:
    `{"n": 30, "wins": 45}` now gives `confidence=0.95, adapted=True,
    lower_bound=1.0`, reason `"...lower bound 138.6%..."` — the exact
    pre-fix bug reproduced live.
  - `test_a_record_with_negative_wins_does_not_demote_the_strategy_to_zero`:
    `{"n": 30, "wins": -5}` now gives `confidence=0.0` — the exact pre-fix
    demotion-to-nothing bug reproduced live.
  - `test_a_record_with_a_negative_count_acts_on_its_prior`: confidence and
    `adapted` stay unchanged (still caught by the pre-existing
    `MIN_INDEPENDENT` floor at `n=-30`), but the **reason string** changes
    from `"...its record is inconsistent..."` to `"...-30 of 30 graded
    outcomes..."`, and the strengthened assertion (`"inconsistent" in
    e.reason`, added in `fce162c`) catches it. This test was flagged
    decorative in a prior round for exactly this reason (confidence/adapted
    alone can't distinguish the guard from the floor check) and the
    `fce162c` re-merge added the reason assertion to fix that — I confirmed
    here that the fix works: this is no longer decorative, it genuinely
    guards.
  - The other 4 tests (perfect record, all-losses, both infinite-count
    cases) are unaffected by this mutation, correctly — they exercise
    different code paths.
- **Mutation B — weaken the boundary, `wins > n` to `wins >= n`.** Result:
  `test_a_perfect_record_still_adapts_exactly_as_before` (`{"n": 200, "wins":
  200}`) fails: `adapted` flips from `True` to `False`, reason becomes
  `"...its record is inconsistent (wins=200, n=200)..."`. This is Requirement
  Zero's proof-in-the-other-direction: the guard does not swallow a real,
  legitimate perfect record. Correctly fails only this one test.
- **Mutation C — drop `OverflowError` from the parse `except` clause.**
  Result: both `test_an_infinite_count_in_the_record_does_not_raise[n]` and
  `[wins]` fail with an actual uncaught `OverflowError: cannot convert float
  infinity to integer` propagating out of `earned_confidence` — reproducing
  the "never raises" promise being broken, live. Verified independently in a
  bare interpreter that `json.loads('{"n": Infinity}')` really does parse to
  `float('inf')` and that `int(float('inf'))` really does raise
  `OverflowError` — the mechanism claimed is real, not asserted.

All three mutations were restored; `git diff src/tbot/learning/earned.py` is
empty and the 7-test file is green again after each restore and at the end.

**Verdict: 0 of 7 tests are decorative.** All 7 mutation-prove something, and
the one previously flagged as weak (`test_a_record_with_a_negative_count_...`)
has since been strengthened and now proves it too.

Two tests in the file (`test_a_perfect_record_still_adapts_exactly_as_before`,
`test_a_record_of_every_trade_lost_still_demotes_exactly_as_before`) are
deliberately *not* mutation-provable against the new guard — `wins=0/n=30`
and `wins=200/n=200` never touch the new `if` at all. That is correct by
design: they are Requirement Zero's "does not degrade a legitimate trade"
half, proven by the fact that Mutation B breaks the first one.

## 3. Call path: `tbot.app:main` to the fixed code

- `main()` (`app.py:5370`) → `build()` (`app.py:4208`), called once at
  process start.
- `build()` connects the ledger, then at `app.py:5237` calls
  `rebuild_portfolio(conn, ...)` — the boot replay path — **before** anything
  that could call `earned_confidence`. `rebuild_portfolio`
  (`src/tbot/storage/trades.py:662`) never imports or calls
  `earned_confidence`, `earned.py`, or `evidence.py` — confirmed by reading
  its full body. **The fixed code is not on the boot/replay path at all,
  which matters after today's near-miss:** the new guard's two `return`
  statements are ordinary early returns inside a function that already had
  early returns before this diff (`if not performance`, the parse
  `except`), and the diff adds no new `raise` anywhere — confirmed by
  reading the full `git show` diff of both commits: every changed line is
  either an f-string construction, a comment, or the boundary check. There
  is nothing here that could turn into a boot-time traceback.
- `build()` wires the per-cycle proposer via `_make_proposer(...)` at
  `app.py:5289`, which is called from the run loop each cycle. Inside it,
  `_opening_drive_intents` (`app.py:2770`) is called at `app.py:3700` on
  every cycle where `drive_log is not None`, and at `app.py:2903` it calls
  `earned_confidence(OPENING_DRIVE, OPENING_DRIVE_CONFIDENCE,
  (state.calibration.path_performance or {}).get(OPENING_DRIVE), ...)`. This
  is the one and only production call site (confirmed by
  `grep -n "earned_confidence(" -r src` — the only non-definition,
  non-comment hit is this one).
- **Writer:** `calibrate()` (`src/tbot/learning/calibration.py:529`), run by
  `LearningLoop.recalibrate` from the app's learning stage each cycle; it
  counts `wins` from the same graded rows as `n`, so a normal run cannot
  itself produce an inconsistent record — this guard is a defense against a
  corrupt or hand-edited `calibration.json`, i.e. latent, exactly as the
  author's commit message says, and I did not just take that claim on
  faith — I traced `calibrate()` far enough to see `wins` and `n` are both
  derived from iterating the same `path_performance` rows, not independently
  settable.
- **Reader:** the return value flows to `confidence = min(earned.confidence,
  float(result.level.confidence_ceiling))` at `app.py:2907-2908`, then
  compared against `act_threshold`; on refusal the reason lands in
  `result.errors`, visible in the cycle's recorded result.
- **Restart:** `Calibration.from_dict` restores `path_performance` verbatim
  from the saved calibration file at boot — the exact place a corrupt record
  would survive a restart and get re-read. The new guard holds that path on
  its prior instead of acting on the corrupt record, every time it's read,
  including right after a restart.
- **Venue:** the reader looks the record up by strategy name
  (`OPENING_DRIVE`), not by venue; this diff does not touch venue-keyed
  lookup at all.

## 4. Ledger replay

Live ledger `~/.trading-bot/tbot.sqlite3` opened only once, via
`sqlite3.connect("file:...?mode=ro", uri=True).backup(dst)` into a scratch
copy inside my scratchpad directory (never opened for writing, never a plain
`cp` against the live WAL-active file). Confirmed first that this worktree
carries no live `.env` (only `.env.example`) and no `WEBULL`/`HOOD` env vars
in my shell, so `build()` cannot reach the real venue.

- **Step 1, `rebuild_portfolio` directly** (via `tbot.storage.db.connect`,
  matching production wiring): **no raise.** `cash=769.6350341999998,
  open_positions=15`. Logged the same already-documented cross-venue-fill
  skip (3 phantom sells, `trades.py:662`'s own comment) — caught and
  reported, not raised, as designed.
- **Step 2, `build()`** with `TBOT_DATA_DIR` pointed at an isolated scratch
  temp dir, `TBOT_SQLITE_PATH` pointed at the ledger copy, `TBOT_DRY_RUN=1`,
  `read_only=True`: **no raise.** Same cash/position numbers, broker type
  `StrandedBookBroker` — correctly detected the ledger holds real
  Webull-venue lots with no venue adapter armed in this isolated environment
  and halted into the documented degraded mode ("DESK HALTED AT BOOT...")
  rather than raising or silently trading a phantom book.
- **Result: ok.** Both replay steps completed cleanly, no traceback anywhere
  in either step. Ledger copy and scratch data dir deleted immediately after
  (`rm` + `rmdir`, confirmed gone).

## 5. Safety compliance

- Live bot (`ai.wybe.tbot`, port 8787) never touched, restarted, stopped or
  reconfigured; no curl to it was used or needed for this verification.
- Live ledger opened only through the one `mode=ro` backup copy; that copy
  and every scratch helper script were written under my scratchpad directory,
  outside the repo, and the ledger copy was deleted right after the replay.
- No order was placed, cancelled, amended or previewed at any venue —
  `build()` in this isolated environment could not reach one at all
  (`StrandedBookBroker`, no credentials in the environment).
- No file inside the repo/worktree was left modified: `git status --porcelain
  --ignored` shows nothing but ignored cache directories before finishing.
- Did not merge, rebase onto `base_tsla`, push, or move any branch other than
  this detached-HEAD verification checkout in my own worktree.

## 6. Verdict

**safe_to_merge = true.**

- ruff clean.
- Full suite (clean run): 5364 tests, 0 failures, 0 errors, 10 skipped.
- All 7 of the fix's regression tests are mutation-proven, including the one
  previously flagged decorative, which the `fce162c` re-merge fixed and which
  I independently reconfirmed now genuinely distinguishes the guard from the
  pre-existing floor check.
- The changed code is provably outside `rebuild_portfolio`/boot — no raise
  was added anywhere, and the near-miss pattern from today's brief does not
  apply here.
- The fix is on a real, if latent (corrupt-record-only), path with a traced
  writer, reader, restart story, and venue-lookup note.
- Ledger replay against the real live ledger (`rebuild_portfolio` then
  `build()`) completed cleanly both times, ok.
