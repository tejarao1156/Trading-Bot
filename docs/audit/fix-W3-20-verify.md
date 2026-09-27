# Independent verification -- Fix W3-20

Commit under test: `30ff687fb1c430531bd86ff192e489ad051d2bac`
"Fix W3-20: the withdrawn drive verdict came back on noise; Webull lots
closed at simulator prices" -- checked out detached in my own worktree
(`git checkout --detach 30ff687`), parent `bdfe5db`.

Claims to fix: BLIND-RUN-BCD-W3.json survivors[50] and survivors[51].

Files touched by the commit: `src/tbot/learning/backfill.py`,
`scripts/backfill_opening_drive.py`,
`tests/test_backfill_reads_its_own_outcome.py`,
`tests/test_backfill_pairs_an_exit_with_an_entry_from_another_venue.py`
(new). No production file outside `tbot/learning/backfill.py` is touched --
`src/tbot/storage/trades.py` (`rebuild_portfolio`) and `src/tbot/app.py`
(`build`, `main`) are untouched by this diff.

## 1. ruff check

```
python -m ruff check src tests scripts
All checks passed!
```

## 2. Full suite

Ran with `--junitxml`, counted from the XML attributes, not a summary line:

```
tests=4518 failures=0 errors=0 skipped=9 time=959.2s
```

Zero failures, zero errors, on the commit as checked out (no local edits at
the time of this run -- see mutation notes below for the only file changes I
made, all reverted before this final run and before finishing).

## 3. Mutation-proof of every test the commit added/changed

Eight tests are named in the commit body as new or changed:
`test_the_replay_admits_pure_noise_as_a_direction_edge`,
`test_the_backfill_script_prints_admitted_for_the_replay`,
`test_no_caller_treats_a_replay_win_rate_as_a_direction_claim` (rewritten,
was decorative), `test_a_simulator_exit_closes_a_webull_entry`,
`test_a_multi_lot_exit_closes_only_one_lot`,
`test_a_multi_lot_entry_is_closed_whole_by_its_first_single_exit`,
`test_an_exit_of_another_strategys_lot_closes_a_drive_lot`,
`test_the_report_pools_simulator_and_webull_into_one_win_rate`.

Method: copied the fixed `src/tbot/learning/backfill.py` and
`scripts/backfill_opening_drive.py` aside, overwrote them with the
**pre-fix** content from parent `bdfe5db` (`git show bdfe5db:<path>`), ran
the specific test(s), then restored the fixed files and confirmed
`git status --porcelain` was clean again before moving on.

**a. Reverting only `backfill.py` to the pre-fix version** (script left
fixed):

```
FAILED test_the_replay_admits_pure_noise_as_a_direction_edge
FAILED test_a_simulator_exit_closes_a_webull_entry
FAILED test_a_multi_lot_exit_closes_only_one_lot
FAILED test_a_multi_lot_entry_is_closed_whole_by_its_first_single_exit
FAILED test_an_exit_of_another_strategys_lot_closes_a_drive_lot
5 failed, 1 passed in 1.04s
```
(the 1 passed was `test_no_caller_...`, which does not depend on
`backfill.py`'s body -- see (c) below.) All five genuinely guard: reinstating
the old FIFO-by-`occ_symbol`-only queue and the old `claim_from_drive_replay`
that returned a real `Claim` broke exactly the tests named after them.

**b. Reverting only `scripts/backfill_opening_drive.py`** (backfill.py left
fixed): `test_the_report_pools_simulator_and_webull_into_one_win_rate` FAILED
(pooled `win rate: 1/2` reappeared, per-venue lines gone) --
confirmed a genuine guard.
`test_the_backfill_script_prints_admitted_for_the_replay` **passed** in this
half-reverted state, because with the fixed `backfill.py`,
`claim_from_drive_replay` already always returns `(None, detail)`, so even
the old script's `if claim is None: ... return` branch fires and it never
reaches `admits()`. This is not decoration -- the defect this test targets
required *both* files to regress together (the old script calling `admits()`
on a real `Claim` that the old `backfill.py` still produced).

**c. Reverting `backfill.py` AND the script together** (the actual pre-fix
state): `test_the_backfill_script_prints_admitted_for_the_replay` now FAILS,
reproducing the commit's own reported number almost exactly:
```
'ADMITTED' is contained here:
   verdict: ADMITTED
    opening_drive (10y daily-bar replay): lower bound 79.8% clears both the
    75.9% base rate and the 7.2% break-even, over 2331 independent
    observations at k=1
```
Confirms this test is a genuine, non-decorative regression test for the
joint defect, and independently reproduces the random-walk-admitted bug the
commit describes.

Also with the script alone reverted (state (b)),
`test_no_caller_treats_a_replay_win_rate_as_a_direction_claim` FAILS:
```
AssertionError: ['scripts/backfill_opening_drive.py'] build an evidence
Claim from the replay, whose direction is decided by the price it exits at
```
confirming the rewritten scan (now over `src/` + `scripts/` from the repo
root, not the old `parents[1]` of `backfill.py`, which was `src/tbot` and
never read `scripts/`) genuinely catches the offending caller. This is the
test the commit says "was decorative" -- verified it is decorative no
longer.

All files restored to the fixed (post-30ff687) content after each check;
`git status --porcelain` was clean before the final full-suite run in
section 2.

**Result: 8/8 named tests are mutation-proven genuine guards** (two of them,
(b)+(c), guard a joint two-file regression and only fail when both halves are
reverted together, which is the actual historical defect).

## 4. Call path from `tbot.app:main` to the fixed code

```
grep -rn "claim_from_drive_replay|replay_real_ledger|claim_from_real_ledger|replay_drive_history" src/ scripts/
```
Every call site of these four functions is inside `src/tbot/learning/backfill.py`
itself (definitions, `__all__`, docstrings) except four call sites in
`scripts/backfill_opening_drive.py` (`replay_drive_history`,
`claim_from_drive_replay`, `replay_real_ledger`, `claim_from_real_ledger`).

`grep -n "backfill" src/tbot/app.py` finds **zero** references (the only
"backfill" hit anywhere in `src/tbot` outside the module itself is an
unrelated comment in `config.py:814` about LLM budget). `tbot.app` imports
about 100 names at module scope and none of them is
`tbot.learning.backfill` or anything from `scripts/`.

**Conclusion: `tbot.app:main` cannot reach this code.** The only caller of
every function this commit changed is `scripts/backfill_opening_drive.py`, a
standalone offline script never imported by the live process. This matches
the commit message's own claim ("Neither feeds an order: the only consumer
is scripts/backfill_opening_drive.py") -- verified by grep/import trace, not
taken on the author's word.

## 5. Boot replay against the live ledger

Copied `~/.trading-bot/tbot.sqlite3` **once** (146,025,920 bytes) into my
worktree's scratchpad as `ledger-copy.sqlite3`. Ran, against the copy only:

```
rebuild_portfolio(conn, starting_cash=1000.0)
  -> OK: cash=957.75, open_positions=0
     (logs the same pre-existing "replay skipped 3 cross-venue fill(s) ...
     reconcile by hand" ERROR this repo already carries permanently for the
     2026-09-22 simulator/webull cross-venue fills -- unrelated to this
     commit, and not a raise: VenueMismatch is caught inside
     rebuild_portfolio and recorded, not raised, in the code as checked out)

tbot.app.build(env={TBOT_SQLITE_PATH: <copy>, TBOT_DRY_RUN: 1,
                    TBOT_ALLOW_WEBULL: 0, ...os.environ})
  -> OK: returned an Application instance. Desk halts at boot
     (StrandedBookBroker, "THIS DESK IS SHUT AND WILL NOT REOPEN BY ITSELF")
     because the ledger's real Webull lots exist and no venue is armed in
     this env -- a policy decision already documented in
     docs/audit/PREMORTEM-2026-09-23.raw.md, not a crash, not a traceback,
     not this commit's doing (it touches neither app.py nor trades.py).
```

No exception escaped either call. **Boot replay: ok.**

Per the safety rules: the ledger copy (`ledger-copy.sqlite3` and any
`-wal`/`-shm` siblings) and the scratch data dir it produced were deleted
immediately after this check. The original `~/.trading-bot/tbot.sqlite3`
was never opened for write, only `cp`'d once.

## 6. Requirement zero -- does anything here degrade a legitimate trade?

No. Every changed function's only caller is the offline backfill script.
`claim_from_drive_replay` now always returns `(None, detail)` instead of
sometimes a `Claim` -- but that `Claim` was never handed to anything but
`admits()` inside the script's own report; no order-producing path reads it.
`replay_real_ledger`'s new per-venue FIFO changes which historical rows the
*offline report* attributes to which venue; it does not touch order
placement, sizing, or any risk gate. Both directions were tested in section
3: the fix does not silently swallow a legitimate simulator round trip
(`test_the_same_contract_at_two_venues_is_two_positions`, pre-existing,
still green) and it does correctly stop misattributing a Webull close to the
simulator.

## Verdict

- ruff: clean
- full suite: 4518 tests, 0 failures, 0 errors (9 skipped), 959s
- all 8 named regression tests: mutation-proven genuine (none decorative)
- call path: fixed code is unreachable from `tbot.app:main` / the live loop
- boot replay (`rebuild_portfolio` then `build()`) against a real, once-copied,
  now-deleted ledger copy: ok, no raise, no traceback
- requirement zero: no trade-producing path is touched

**safe_to_merge = true**
