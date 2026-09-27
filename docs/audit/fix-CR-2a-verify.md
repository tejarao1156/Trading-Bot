# Independent verification — CR-2a (G2 isolation guards)

**Verifier**: independent session, worktree `wf_a4e635d2-9eb-10`.
**Commit verified**: `e58acc5` ("Fix CR-2a review finding: dotenv_disabled() patched
the wrong load_dotenv"), checked out detached with
`git checkout --detach e58acc5b65dcd25c87f5e2a328c41e4f67c41e3e`.
**Base**: `bea9100` (HEAD of `base_tsla` at launch).
**Scope claimed**: isolation guards ONLY — `research/controlled_replay/isolation.py`
(H1-H8 guards of DESIGN §2, plus the §4.3 replay clock). Seams and the arm
runner are a later wave. No `__init__.py` files (owned by group CR-1).

## 0. Verdict

**safe_to_merge = true.** Every check passed: `ruff check` clean, the full
suite (5,932 tests) has 0 real failures and 0 errors (the one failure the
run initially reported is a confirmed timing flake, unrelated to this diff —
see §3), every regression test named in DESIGN §8's "Isolation:" list is
present and mutation-proven (plus every supplementary test in the file, 13
mutations total, zero decorative), the diff touches nothing outside
`research/controlled_replay/isolation.py` and its test file, the call-path
trace shows no route from Webull DATA credentials to any order call (the
module isn't imported from anywhere in `src/` at all yet), and the ledger
replay (`rebuild_portfolio` then `build()`) completed cleanly with zero
network attempts.

The full-suite run took much longer than normal (897s vs. a typical ~5-10
min) because this machine had roughly 26 concurrent `pytest` processes
running at once — other groups' build/review/verify agents each running
their own full suites in their own worktrees — and the process was
repeatedly suspended by the OS (`STAT=T`), needing `kill -CONT` several times
to keep moving. That contention is almost certainly also why the one flaky
test failed (see §3); it is not evidence against this diff.

## 1. Diff shape

```
git diff --stat bea9100 HEAD
 research/controlled_replay/isolation.py   | 531 ++++++++++++++++++++++++++++++
 tests/test_controlled_replay_isolation.py | 449 +++++++++++++++++++++++++
 2 files changed, 980 insertions(+)
```

Only these two files changed — confirmed with
`git diff --stat bea9100 HEAD -- . ':(exclude)research/controlled_replay/isolation.py' ':(exclude)tests/test_controlled_replay_isolation.py'`
returning empty. `src/`, `app.py`, `engine.py`, `pyproject.toml` and every
other file are byte-identical to `bea9100`. **This means "requirement zero"
(nothing may degrade the app; with the switch off, behaviour is unchanged) is
trivially satisfied for this commit**: there is no switch yet, and the live
app is completely untouched. No `__init__.py` was created anywhere under
`research/` or `tests/` (`git ls-files research` shows only
`research/controlled_replay/isolation.py`).

Scope note: the module's own docstring says it owns "H1-H8, the write half of
H9, the ledger guard, and the §4.3 wall clock" — a superset of the design
table's literal row ("H2-H5 and H7 guards, clock", DESIGN §8 line 337) and
matching the broader restatement in the verification brief ("the H1-H8 guards
of §2 and the replay clock of §4.3"). Since `isolation.py` is this group's
sole file and nothing else touches it, this is not a file-disjointness
violation — just the author completing the isolation story more fully than
the table's shorthand implied. Not a blocking finding.

## 2. `ruff check`

```
ruff check src tests scripts   -> All checks passed!
ruff check research            -> All checks passed!
```

## 3. Full suite

```
pytest -q -p no:randomly --junitxml=... (full repo)
tests=5932  failures=1  errors=0  skipped=10  time=897.1s
```

The isolation module's own test file, run directly, is fully green:

```
pytest -q -p no:randomly tests/test_controlled_replay_isolation.py
..............                                                           [100%]
14 passed
```

**The one full-suite failure is a confirmed timing flake, unrelated to this
diff:**

```
tests.test_postgres_mirror_statement_bound
  test_a_slow_answer_inside_the_bound_is_not_severed
  AssertionError: assert False  (assert finished)  [tests/test_postgres_mirror_statement_bound.py:243]
```

This test starts a `FakePostgres` that answers after a 0.4s delay against a
2.0s statement-timeout bound, three cycles running, each waited on with a
15s ceiling (`_run_bounded(..., wait=15.0)`). Under the ~26-way CPU
contention this run happened under, real wall-clock delay past those bounds
is exactly the kind of false failure a timing-bound test produces under load
— and it has nothing to do with `research/controlled_replay/isolation.py` or
anything this diff touches (Postgres mirroring, not isolation guards).
Re-ran it alone, immediately after:

```
pytest -q -p no:randomly tests/test_postgres_mirror_statement_bound.py -k test_a_slow_answer_inside_the_bound_is_not_severed
.                                                                        [100%]
```

Passes cleanly with no contention. Treated as a pre-existing, load-induced
flake, not a regression from this commit.

## 4. Mutation-proving every named test

DESIGN §8's "Isolation:" list has 7 tests; all 7 are present in the diff, and
all 7 were mutation-tested by reinstating the exact defect the test's
docstring names, confirming the test fails, then restoring the original file
(verified clean afterward with `git diff --stat` showing no residue). I also
mutation-tested every supplementary test in the file (H2, H3, and the two
clock tests) for full coverage, 13 mutations total:

| test | defect reinstated | result |
|---|---|---|
| `test_an_arm_worktree_was_created_inside_the_repo` | `assert_export_outside_repo` never raises | FAILED as expected (`DID NOT RAISE WorktreeInsideRepo`) |
| `test_the_replay_loaded_the_live_env_file` | `dotenv_disabled()` reverted to only patching the `dotenv` package, not `tbot.storage.postgres.load_dotenv` — i.e. exactly the bug this same commit already fixed (`783fa86`-style finding) | FAILED as expected, at the exact assertion documented as "the part that used to leak even with the (old, package-only) guard active" |
| `test_the_replay_reached_the_network` | `network_guard()` stopped patching `socket.socket.connect` | FAILED as expected (`assert socket.socket.connect is not original_connect`) |
| `test_an_arm_imported_the_other_arms_code` (+ its `_default_import_matches_this_interpreter` sibling) | `assert_tbot_imported_from` never raises | Both FAILED as expected (`DID NOT RAISE ForeignCodeImported`) |
| `test_the_replay_wrote_outside_its_scratch_directory` | `ScratchWriteGuard.__exit__` never raises on offenders | FAILED as expected |
| `test_the_live_ledger_was_opened_writable` | `open_live_ledger_readonly` reverted to a plain (writable) `sqlite3.connect` | FAILED as expected (`DID NOT RAISE OperationalError` on the write probe) |
| `test_an_arm_process_held_data_from_after_its_clock` | `assert_no_future_data`'s `visible_at > at` check disabled | FAILED as expected |
| `test_an_arm_process_held_data_from_after_its_clock_rejects_naive_timestamps` + `test_frozen_clock_rejects_a_naive_instant` | `assert_replay_instant`'s tz-aware check disabled | Both FAILED as expected |
| `test_environment_allowlist_rejects_a_key_outside_the_pinned_set` | `assert_environment_allowlisted`'s `extra` check disabled | FAILED as expected |
| `test_home_and_data_dir_guard_rejects_paths_outside_scratch` | `assert_home_and_data_dir_in_scratch`'s scratch-containment check disabled | FAILED as expected |
| `test_frozen_clock_freezes_every_wall_clock_read_to_the_given_instant` | `frozen_clock` stopped calling `freeze_time` | FAILED as expected (`dt.datetime.now(UTC)` returned the real wall clock, not `at`) |

**Zero decorative tests.** Every named regression test fails when its named
defect is reinstated, and passes when restored. File was restored to the
original (`cp` from a saved backup) after each mutation; `git diff --stat`
confirmed clean before moving to the next.

## 5. Call-path trace from `tbot.app:main` — Webull DATA credentials to any order call

`grep -rln "controlled_replay" src/ scripts/` returns **nothing**: no file in
`src/` or `scripts/` imports `research.controlled_replay` at all, so nothing
in this commit is reachable from `main()` (`src/tbot/app.py:5621`) or the live
trading loop. `isolation.py` itself only ever imports `tbot` locally, in two
places, for narrow reasons that never touch broker/order code:

- `import tbot.storage.postgres as postgres_module` inside `dotenv_disabled()`,
  purely to monkeypatch its `load_dotenv` attribute for the duration of the
  context manager.
- `import tbot as tbot_module` inside `assert_tbot_imported_from()`, purely to
  read `tbot.__file__`.

Neither touches `tbot.broker`, `tbot.data.webull_quotes`, or any order/trade
path. Separately confirmed (pre-existing, unrelated to this diff, spot-checked
as background context): `src/tbot/data/webull_quotes.py` does not import
`TradeClient` or anything from `webull.trade` — only `tbot.data.chain` and
`tbot.data.quote_overlay`. `TradeClient`/`webull.trade` references exist only
in `src/tbot/broker/webull.py` and `src/tbot/web/api.py`, neither reached from
this commit. **No path exists, in this diff, from Webull DATA credentials to
any order call** — trivially, since the diff adds a completely unwired,
standalone module.

## 6. Ledger replay (`rebuild_portfolio`, then `build()`)

Per the safety rules: copied the live ledger **once**, opened only via this
commit's own `iso.open_live_ledger_readonly()` (`mode=ro` URI, proven
read-only by the module's own write-probe) and `sqlite3.Connection.backup()`
into a scratch file inside `.replay_tmp/` in this worktree — never opened the
live file writable, and the raw file itself was never `cp`'d directly.

Replay was wrapped in the module's own `iso.dotenv_disabled()` and
`iso.network_guard()` for defense in depth, since the real repo root's `.env`
(with live Supabase/OpenRouter/Webull-paper keys) sits two directories above
this worktree and `build()` calls an unguarded `load_dotenv()` by default —
exactly the H1/H4 scenario this module exists to prevent. `build()` was
called with an explicit `env=` dict (never `os.environ`) pointing
`TBOT_DATA_DIR`/`TBOT_SQLITE_PATH` at scratch, with no Webull/Supabase/
OpenRouter keys, so `_live_broker` cannot arm and nothing reaches Postgres.

```
rebuild_portfolio: ok=true, cash=$934.51, open_positions=0
build():           ok=true, type=Application
network_attempts:  0
```

Both calls completed without raising — **replay is pure, as required**. As a
bonus correctness signal (unrelated to this commit, pre-existing behaviour):
`build()` correctly refused to let a simulator broker silently trade against a
book that shows real Webull fills ("DESK HALTED AT BOOT... set
TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK=1..."), which is the desk-halt guard
working as designed rather than a defect.

**Cleanup**: `.replay_tmp/` (script + ledger copy + scratch data dir) was
deleted before finishing. `git status --porcelain --ignored` at the end of
the session shows only gitignored cache directories (`.pytest_cache/`,
`.ruff_cache/`, `__pycache__/` under various packages) — no tracked or
untracked files left behind.

## 7. Design match

`isolation.py`'s docstring maps each guard to its DESIGN §2 citation and to
CLAUDE.md's live-ledger and timestamp rules; spot-checked against the design
document and found accurate (H1 worktree location, H2 env allowlist, H3
HOME/TBOT_DATA_DIR, H4 dotenv no-op — including the two-call-path nuance
`build()` actually uses (`tbot.storage.postgres.load_dotenv`, not the
`dotenv` package) — H5 network guard, H7 one-interpreter, H8 no-future-data,
H9's write half, the live-ledger `mode=ro` rule, and the §4.3 frozen clock).

## 8. Blocking items

None. Every check passed: ruff, full suite (1 confirmed-flaky, unrelated
failure investigated and cleared, 0 errors), every named + supplementary test
mutation-proven, diff-shape/scope check, call-path/safety trace, and the
ledger replay.

**safe_to_merge = true.**
