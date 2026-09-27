# Independent verification: fix REST3-2

Commit verified: `6f62831c8898a34aab76c270ee1545e5cf69ad49` ("Fix REST3-2 review
findings: wire the learning arms into `_learn`"), checked out detached in
worktree `wf_06f5cc81-c86-12`.

Claimed target: survivors[18, 21, 24, 25, 26, 27] in
`docs/audit/BLIND-RUN-REST3.json`
(`compute-price#9`, `learning-core#6`, `learning-core#10`, `learning-core#11`,
`learning-core#12`, `learning-core#13`).

**Scope correction (verified from the commit body itself, not asserted):**
the commit does **not** claim to close all six. It closes four
(`learning-core#6`, `learning-core#10`, `learning-core#12`,
`learning-core#13`) and explicitly leaves two as a stated hand-off
(`compute-price#9`'s READ side, and `learning-core#11`), with reasons given
in the commit message and as inline comments at the relevant call sites in
`app.py`. This matches what survivors 18 and 25 actually say (both describe
a caller/prior that this fix group does not own). The task's framing that it
"claims to fix" all six is not what the commit claims; the four it does
claim are real, and the two it doesn't are honestly labelled rather than
silently dropped.

## 1. Ruff + full suite (real numbers, from this run)

```
.venv/bin/python -m ruff check src tests scripts
-> All checks passed!
```

```
.venv/bin/python -m pytest -q -p no:randomly --junitxml=<scratch>/junit_full.xml
-> testsuite: tests=6076 failures=0 errors=0 skipped=10  (288.5s)
```

Matches the commit message's claimed numbers (6076 tests, 0 failures, 0
errors, 10 skipped, ruff clean) exactly. No `bot_guard` pauses were observed
during this run; it completed straight through.

New test file alone: `tests/test_rest3_learning_arms_never_fed.py`, 20 tests
collected, 20 passed.

## 2. Mutation-proving every new test

Two layers of mutation, both run by reinstating the pre-fix code, running the
new test file, confirming the expected named test(s) fail (and only those),
then restoring with `git checkout HEAD -- <file>` and re-diffing against HEAD
to confirm a byte-exact restore before moving on.

**A. Whole-file reverts** (`git checkout HEAD~1 -- <file>`, i.e. the state
immediately before this fix), one production file at a time:

| file reverted | tests failing | notes |
|---|---|---|
| `src/tbot/app.py` | 5 | the two `news_sources` tests + the 3 full-stack `_learn`-wiring/model-price tests |
| `src/tbot/learning/loop.py` | 16 | every test that exercises `record`/`settle`/`recalibrate`'s new parameters or the new IV-trail helpers; reverting `loop.py` alone also breaks `app.py`'s call to `record(..., model_price=...)` with a `TypeError` (unexpected keyword) -- the two files are genuinely coupled, not independently "fixed on paper" |
| `src/tbot/learning/reflection.py` | 9 | every test exercising `impaired=` on `resolve()`, plus everything downstream of `settle()` that depends on `resolve()` succeeding (the old signature's `TypeError` propagates through `_settle_one`'s guarded `except Exception`, so those lessons never resolve and the assertions on them fail) |

Exact failing-test list for the `app.py` revert:
`test_learn_passes_the_repriced_model_price_to_the_loop`,
`test_learn_records_real_news_source_names_not_confidence_factor_names`,
`test_learn_records_no_sources_for_a_path_with_no_news_cluster_behind_it`,
`test_learn_wires_the_cycle_level_into_settle_across_cycles`,
`test_learn_wires_a_live_iv_mark_into_settle_so_vega_is_measured`.

All three file-level reverts were restored (`git checkout HEAD -- <file>`)
and each restore verified with `git diff HEAD -- <file>` returning nothing.

**B. Targeted single-point mutations**, each restored the same way, to prove
the granular unit tests (the ones a whole-file revert doesn't isolate) are
not decorative:

1. `_iv_at`: removed the `best_gap > _SPOT_TRAIL_TOLERANCE_S` tolerance check
   -> only `test_iv_at_refuses_a_reading_too_far_from_the_moment_asked` fails
   (19/20 still pass).
2. `_mark_impaired_pending`: made it a no-op (`return` before the guard) ->
   `test_impairment_during_the_hold_survives_a_recovery_before_settle` and
   `test_learn_wires_the_cycle_level_into_settle_across_cycles` fail (the
   only two that actually watch a mid-hold degrade).
3. `_mark_impaired_pending`: removed the healthy-level early return (so it
   marks every pending decision impaired every cycle regardless of level) ->
   only `test_a_healthy_hold_throughout_is_not_marked_impaired` fails --
   this is the requirement-zero direction (a guard that could refuse a
   legitimate trade), proven in both directions as the task asked.
4. `ReflectionLog.resolve`: changed
   `entry_impaired if impaired is None else (entry_impaired or impaired)` to
   `entry_impaired if impaired is None else impaired` (replace instead of OR)
   -> only
   `test_resolve_impaired_override_ors_with_a_bad_entry_level_not_replaces_it`
   fails -- exactly the "a caller passing `impaired=False` must not launder a
   bad entry" case the docstring and CLAUDE.md's "nothing may degrade the
   app" rule care about.
5. `app.py`: reverted the `sources = tuple(sorted(meta.get("news_sources") or
   ()))` line back to `tuple(sorted(meta.get("factors", {})))` -> both
   `learning-core#10` tests fail, nothing else.
6. `LearningLoop.recalibrate`: changed `fill_errors=self._fill_errors()` to
   `fill_errors=[]` -> only
   `test_recalibrate_learns_the_repricer_error_once_the_sample_is_met` fails.

Every mutation above was reverted immediately after observing the expected
failure, and `git diff HEAD --stat` was empty before moving to the next one.

**Verdict on the 20 new tests: none are decorative.** Every one was shown to
fail under at least one realistic reinstatement of the defect it names, and
no mutation above caused an unrelated test to fail, which argues the tests
are also narrowly targeted rather than incidentally overlapping.

`src/tbot/learning/attribution.py`'s change in this commit is comment-only
(no behaviour change) -- correctly not paired with its own test.

## 3. Call path: `tbot.app:main` -> the fixed code

Traced statically, not assumed:

`main()` (`app.py:5692`) -> `build()` (`app.py:4383`, constructs the
`Application`, replays the ledger via `rebuild_portfolio`) -> for the live
service path, `_supervised()` builds a `Supervisor` whose `run` closure
(`app.py:6032`) calls `Application.run()` (`app.py:1362`) -> each iteration
calls `self.run_once()` (`app.py:1072`), itself guarded by the outer
`try/except Exception` in `run()` ("a cycle must never take the process
down") -> `run_once()` calls `self._learn(at, result)` at `app.py:1216`,
itself *also* wrapped in its own `try: ... except Exception:
log.exception("learning failed; trading unaffected")` -- doubly guarded, so
nothing this fix touches can raise the process down, consistent with
CLAUDE.md's "a cycle never raises."

Inside `_learn` (`app.py:2023`): the new `sources`/`model_price` computation
feeds `loop.record(...)`; the new `iv_marks`/`level` computation feeds
`loop.settle(...)`; the newly-added `fill_errors=self._fill_errors()` feeds
`loop.recalibrate(...)`. `grep` confirms `Application._learn` is the only
production caller of `LearningLoop.record`, `.settle`, and `.recalibrate`
under `src/` or `scripts/` (the same claim the commit message makes), and
this run traced that caller all the way from `main`.

This is the same call path that was checked for the earlier bug the task's
near-miss warning refers to (a raise escaping `rebuild_portfolio` at boot) --
distinct code, `rebuild_portfolio` runs at `build()` time before `run()`
ever starts, `_learn` runs once per cycle after -- but the same discipline
(trace every caller, including boot) was applied to both in this
verification.

## 4. Ledger replay

Live ledger `~/.trading-bot/tbot.sqlite3` (mode=ro source) was copied
**once**, via the sqlite backup API (`sqlite3.connect("file:...?mode=ro",
uri=True).backup(dst)` -- a WAL-consistent snapshot, not a raw file `cp`),
into a scratch directory under this session's scratchpad, never into the
worktree's tracked tree.

Two replays against that copy, both succeeded with no exception:

* `rebuild_portfolio(conn, 1000.0, fills=boot_fills)` directly:
  `unreadable=None`, 15 open positions, cash $934.51.
* `tbot.app.build(env={"TBOT_DATA_DIR": <copy dir>, "TBOT_CAPITAL":
  "1000.0"}, broker=SimulatedBroker(), read_only=True)` (an explicit
  `SimulatedBroker` was passed so `build()`'s `broker or _live_broker(...) or
  _desk_broker(...)` short-circuits before any live-venue construction is
  even attempted, regardless of how this shell's environment happens to be
  armed; `read_only=True` so nothing service-side was rewritten): same 15
  positions, same $934.51 cash as the direct call -- consistent.
  `application.close()` was called immediately afterward; `run()` /
  `run_once()` were never invoked, so no cycle, no proposer call, and no
  order path ran against the copy.

One `ERROR`-level log line fired during both replays: "replay skipped 3
cross-venue fill(s) ... reconcile by hand" for three contracts recorded at
both `simulator` and `webull` venues in the ledger's own history. This is
pre-existing ledger content (a known historical simulator/webull mix
predating this fix group, per the "2026-09-22 incident" comments already in
`app.py`), logged and handled without raising -- exactly the "a cycle never
raises" / "reconcile with the venue, never silently" behavior CLAUDE.md asks
for -- and unrelated to anything this commit changed (this fix group touches
`_learn`'s learning arms, not `rebuild_portfolio` or cross-venue
reconciliation).

**Result: ok** (`rebuild_portfolio`, then `build()`, both against the real
live ledger copy, no traceback).

The copy was deleted immediately after
(`rm -rf <scratchpad>/ledger_replay_REST3-2`); confirmed gone. The live
process at `127.0.0.1:8787` was checked read-only (`/api/status`) before and
after this run and was never touched, restarted, or reconfigured; its
`~/.trading-bot/tbot.sqlite3` was opened only via the `mode=ro` URI for the
one backup copy above.

## 5. Cleanliness

`git status --porcelain --ignored` in the worktree is empty of anything but
`__pycache__` directories generated by running pytest/ruff, which were
deleted after every run. `git diff HEAD --stat` is empty -- the worktree's
tracked tree is byte-identical to commit `6f62831`. No file was left in the
shared scratchpad beyond what existed before this session (the one script
and the one ledger copy this session created were both deleted).

## Verdict

* ruff: clean.
* Full suite: 6076 tests, 0 failures, 0 errors, 10 skipped -- matches the
  commit's claim exactly.
* All 20 new tests: real, mutation-proven in both directions where the fix
  is a guard (requirement zero honoured for `learning-core#6`'s impairment
  stamping and for the `impaired=` override semantics).
* Call path traced from `main` to every changed line; both production
  callers of `_learn` (`run_once` -> `run` -> the supervised loop -> `main`)
  are guarded so nothing here can raise the process down, and this fix does
  not touch the boot/`rebuild_portfolio` path the task's near-miss warning
  is about (confirmed by reading it, not assumed).
* Ledger replay against the real live ledger: ok, twice, consistently.
* The commit is honest about scope: it closes 4 of the 6 named survivors and
  explicitly hands off the other 2 rather than claiming them.

**safe_to_merge: true**
