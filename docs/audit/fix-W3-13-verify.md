# Independent verification: fix W3-13

Commit verified: `709a2d81f3346dac96bd57663f3307dd354326db` ("Fix W3-13: gex
stops inventing flips, walls and exposure from empty or expired books"),
checked out detached in my own worktree
(`.claude/worktrees/wf_5aa504c8-5ba-41`). I did not write this fix and read
none of the author's own claims as evidence -- every number below was produced
by running the code myself.

Claimed to fix survivors 30, 31, 33, 34 of
`docs/audit/BLIND-RUN-BCD-W3.json`. Confirmed against that file: those four
indices are `compute-market` unit indices 4, 5, 7, 8 --
`gex.py:864-866 zero_gamma_level`, `gex.py:612-623 call_wall/put_wall`,
`gex.py:452 priced_rows live filter`, `gex.py:1041-1047 read_gamma_regime
drops N` respectively -- an exact match to the four defects the commit
message describes.

## 1. ruff and the full suite

`ruff check` against this worktree's `src tests scripts`: **all checks
passed**, zero findings.

Full suite, run twice for a trustworthy number (see "Environment note"
below for why the first two attempts produced unusable output):

    tests: 4522, failures: 0, errors: 0, skipped: 9, time: 859.3s

Collected module count (267) matches `ls tests/test_*.py | wc -l` (267)
exactly, so this is the whole suite, not a partial collection.

The 9 skips are all pre-existing and unrelated to this fix: 7 are
`needs the network; run with --network` (robots.txt, live chain fetch, cache
freshness, user-agent, conditional-GET checks), 1 is a documented broker
`filled_quantity` decision, and 2 are `test_the_stated_reasons_match_what_
the_code_does` skips reading "the live ledger has moved on (23 trips, not
13)" -- a live-ledger-state dependency, nothing to do with gex.py.

**Environment note, for the record.** This machine had ~20-30 concurrent
verifier agents running full suites at once tonight. Background pytest runs
launched through the harness's `run_in_background` repeatedly landed in
state `T` (SIGTSTP'd) with zero CPU progress for many minutes at a stretch;
`kill -CONT <pid>` on my own process reliably resumed it, and repeating that
every ~20s got the run to completion. Separately, my first two attempts
wrote `--junitxml` into the *shared* scratchpad directory
(`/private/tmp/.../scratchpad/`), which turned out to be shared across the
concurrently-running verifier subagents in this batch, not private to this
session as advertised -- one write was silently overwritten by another
agent's run targeting a different fix (267 files on disk but only 94 modules
and none of my 4 new test files in the resulting XML). I redid the run with
`--junitxml` written **inside my own worktree** instead, which is process-
isolated, and deleted it after reading it. The 4522/0/0/9 numbers above are
from that run. Any other verifier reading a `docs/audit/*recheck*` or
scratch file from tonight should be aware of the same hazard.

## 2. Mutation-proving all four new regression tests

For each, I reinstated the exact defect the diff removed, ran only that
test file, confirmed the named test fails (and captured the failure numbers
to cross-check them against the commit's own measured figures), then
restored the file and confirmed `git diff` against 709a2d8 was empty again
before moving to the next one. All four are genuine, none decorative.

**30 -- `test_an_empty_book_publishes_no_invented_gamma_flip`**
Removed the `if all(g == 0 ...): return None` guard in `zero_gamma_level`.
Result: `assert zero_gamma_level(profile) is None` failed with
`328.0684 is None` -- reproduces the commit's own measured $328.07 exactly.
`test_an_all_zero_profile_has_no_zero_crossing` also failed
(`300.0 is None`). Restored; both pass again.

**31 -- `test_a_gamma_wall_is_never_named_at_a_strike_with_no_exposure`**
Reverted `call_wall`/`put_wall` to the old unconditional
`max/min(self.by_strike, key=...)`. Result:
`assert puts_only.call_wall is None` failed with `5.0 is None` -- reproduces
the commit's own measured $5.00 phantom wall exactly. Restored; passes.

**33 -- `test_an_expired_contract_carries_no_gamma_exposure_after_the_close`**
Reverted `live = [q for q in held if expiry_moment(q.expiry) > at]` to
`live = held`. Result: `g.total == pytest.approx(reference.total)` failed
with `741836360.9 != 377412464.2` -- reproduces the commit's own $741.8M vs
$377.4M exactly. Restored; passes.

**34 -- `test_a_flip_band_that_drops_the_floors_with_no_flip_is_not_a_
determined_regime`**
Removed the `if regime is not GammaRegime.UNKNOWN and any(_one_signed_
regime(...) is not regime for floor in no_flip): regime = GammaRegime.UNKNOWN`
block. Result: `assert read.regime is GammaRegime.UNKNOWN` failed, got
`GammaRegime.POSITIVE` -- reproduces the "3 of 4 floors dropped, contradicted
regime published as determined" defect exactly. Restored; passes.

After all four mutate/restore cycles, `git diff` against 709a2d8 is empty
and the full suite (section 1) is green including all 12 new tests
individually listed as PASS.

## 3. Call path, `tbot.app:main` to the fixed code

Traced by reading, not assuming:

    main() (app.py:5071)
      -> build() (app.py:3978; app = build() at app.py:5215)
           -> Engine(propose=_make_proposer(config, dashboard, ...), ...)
              (app.py:4994, inside build())
      -> Application.run()/run_once() -> self.engine.tick(at) (app.py:1101)
      -> Engine.tick -> self.propose(snapshot, clusters, result)
         (engine.py:1305)
      -> the `propose` closure (app.py:3364)
           -> publish_view(state, snapshot, clusters, ...) (app.py:3391)
      -> build_view(...) (app.py:2219, calls into marketview.py)
      -> read_gamma_regime(snapshot, asof, spot=gamma_spot)
         (marketview.py:843)
      -> the fixed code: zero_gamma_level, priced_rows (the expired-contract
         filter), GexResult.call_wall/put_wall, and the no-flip-floors logic
         in read_gamma_regime, all in src/tbot/compute/gex.py.

Also checked wiring of the new fields, not just their existence: `decision.
py:414` (`_gamma_factor`) calls `gamma.describe()`, which is `RegimeRead.
describe()` and includes `no_flip_floors`/`floors_examined` when populated
-- this reaches the dashboard's per-candidate reasons text on every cycle's
proposer path. `Coverage.describe()`'s new `"N expired..."` line reaches
`/api/market` through `GexResult.assumptions` -> `api.py:4332
"assumptions": list(g.assumptions)`. Neither new field is a built-and-
never-called component.

Also confirmed `_gamma_factor`'s requirement-zero claim directly in
decision.py: `UNKNOWN` returns `1.0` (neutral), strictly better than the
`GAMMA_DAMPED_FACTOR = 0.90` a certain `POSITIVE` reading is charged. A
regime this fix downgrades to UNKNOWN therefore cannot be charged worse than
before; it can only stop being charged the 0.90 discount it should never
have received while contradicted.

## 4. Boot / replay path

`grep` for `gex`/`gamma` imports across `src/tbot/storage/trades.py` (where
`rebuild_portfolio` lives): none. Its only imports are `broker.base`,
`compute.timeto`, and `storage.db`. `build()`'s own body (app.py:3978-5070)
contains no `gex`/`gamma` reference either -- gex.py is reached only from
inside a cycle's `propose()` call, never from boot or from ledger replay.
This matches the still-live risk named in tonight's brief (a new raise
escaping `rebuild_portfolio` at boot) -- this diff adds no raise on that
path because that path never imports the changed module.

I also checked the one place this diff *does* add a new comparison that
could raise (`expiry_moment(q.expiry) > at`, TypeError on a naive `at`):
`priced_rows`'s `at` comes from `compute_gex(now=...)`, and both of that
function's two production callers (`storage/history.py:171`,
`web/api.py:4262`) call it with `now=None`, so `at = snap.snapshot_ts`,
which is a repo-wide invariant (every timestamp aware). The one basis
(`GammaBasis.VENDOR`) where this filter is newly reached un-conditionally
(it used to skip the whole `at`-dependent path) is explicitly documented as
"never the default" and has zero production callers -- only appears in
`gex.py`'s own docstring and in tests.

## 5. Ledger replay

Copied `~/.trading-bot/tbot.sqlite3` **once**, via a plain filesystem `cp`
(the source was never opened as a database connection, so this is a
passive, read-only copy -- no lock ever taken against the live file) into
`<worktree>/.replay-scratch/ledger-copy.sqlite3`.

Ran, against the copy only, with `TBOT_DATA_DIR`/`TBOT_SQLITE_PATH`
pointed at the copy (no real `.env`, no `os.environ` mutation, no armed
broker credentials in this process's environment):

    rebuild_portfolio(conn, 1000.0)  -> REBUILD_PORTFOLIO_OK
        cash=957.75, open_positions=0
    tbot.app.build(env)               -> BUILD_OK
        cycles=0, cash=957.75, open_positions=0

No traceback either way. The log shows the desk correctly refusing 3
cross-venue fills reported by "simulator" against Webull-held lots and then
halting at boot with "THIS DESK IS SHUT AND WILL NOT REOPEN BY ITSELF" --
that is the existing, deliberate venue-reconciliation guard (unrelated to
this diff) doing its job against a real desk ledger replayed with no venue
armed, not a crash. **Replay result: ok.**

Deleted `<worktree>/.replay-scratch/` immediately after. `git status
--porcelain --ignored` in the worktree now shows only ignored cache
directories (`.pytest_cache/`, `.ruff_cache/`, `__pycache__/` and friends) --
no stray tracked or untracked files, `git diff 709a2d8` is empty.

## Verdict

safe_to_merge = true.

- ruff: clean.
- Full suite: 4522 tests, 0 failures, 0 errors, 9 pre-existing/unrelated
  skips.
- All 4 named regression tests are mutation-proven genuine (reinstate ->
  fails with the exact figures the commit reports -> restore -> passes),
  plus a passing "other direction" test for each, all verified in the full
  run too.
- Call path traced end to end from `main()`; new fields are wired to real
  readers, not built-and-uncalled.
- Boot/replay path (`rebuild_portfolio`, `build()`) does not import gex.py,
  directly or transitively; the one new raise risk this diff introduces is
  confined to a basis no production caller uses.
- Live ledger replay (`rebuild_portfolio` then `build()`) completed with no
  raise.
- Worktree left clean; live ledger touched only via a passive filesystem
  copy, deleted before finishing; nothing placed, cancelled or amended at
  Webull; launchd's `ai.wybe.tbot` was never touched.
