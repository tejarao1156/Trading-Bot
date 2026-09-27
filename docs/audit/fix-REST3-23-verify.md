# Independent verification: fix group REST3-23

Commit under test: `dbf21ee99f244ac866c60dc642b3b74bf24e5cec` — "Test REST3-23
(BLIND-RUN-REST3 ops-time-config#19): pin sparse=True on the real nasdaq_halts
spec." Checked out detached in my own worktree
(`/Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git/.claude/worktrees/wf_06f5cc81-c86-36`).
I did not write this fix and did not read the BLIND-RUN-REST3.json entry
before running the code, per instructions.

## What the commit actually changes

`git show --stat` / `git diff HEAD~1 HEAD -- src/`: **zero production code
changed.** The only file touched is a new test:
`tests/test_the_real_halts_spec_could_lose_its_sparse_flag_unseen.py` (142
lines added, additive only). Confirmed `git diff HEAD~1 HEAD -- src/` is empty.

The new file adds two tests:
- `test_the_real_halts_spec_could_lose_its_sparse_flag_unseen` — pulls the
  actual `SourceSpec` for `nasdaq_halts` out of the real
  `tbot.data.sources.NEWS_SOURCES` list (not a hand-built copy), asserts
  `spec.sparse is True`, then drives `SourceHealth` directly off the real
  spec's own `sparse`/`expected_gap_s` through three answering-but-unusable
  polls and asserts `Status.HEALTHY`.
- `test_a_real_nasdaq_halts_poll_with_no_tsla_halts_stays_healthy` — same real
  spec, driven end-to-end through `fetch_news`/`Fetcher` with `respx` against
  a real (non-TSLA) nasdaqtrader.com halt body, asserts the resulting health
  status is `HEALTHY`.

## 1. ruff + full suite (real numbers, from --junitxml, not a summary line)

- `ruff check src tests scripts` → **All checks passed.**
- Full suite: `pytest -q -p no:randomly --junitxml=...` run in the foreground,
  waited out (elapsed ~4m20s on a heavily loaded shared machine with several
  other concurrent worktree pytest runs). Exit code 0. Parsed the junitxml
  programmatically:

  **tests=5968, failures=0, errors=0, skipped=10.**

  This is a cleaner result than the author's own report, which claimed 2
  failures in `tests/test_instance_lock.py` attributed to a reparented-process
  false positive on this shared machine under concurrent load. In my run,
  under the load present at the time, that file's two named tests
  (`test_the_log_never_learned_a_second_bot_had_tried_to_start`,
  `test_main_never_acquired_the_lock_so_two_bots_could_trade_one_account`,
  both confirmed present in `tests/test_instance_lock.py` by name) passed
  cleanly. Consistent with the author's own diagnosis that this is a
  load-sensitive, environment-only flake unrelated to this change (the file
  is untouched by this commit).

## 2. Mutation-proof of every test this commit added

Only one test file was added; it holds the two tests above. For both:

1. Reinstated the defect: edited (uncommitted, in-place)
   `src/tbot/data/sources.py` line 1565, flipping the real `nasdaq_halts`
   `SourceSpec`'s `sparse=True` to `sparse=False` (verified via a Python
   string-replace that asserted exactly one occurrence, so nothing else in
   the 2000+ line file was touched).
2. Ran `pytest tests/test_the_real_halts_spec_could_lose_its_sparse_flag_unseen.py`
   with the defect in place: **both tests FAILED**, as expected —
   - `test_the_real_halts_spec_could_lose_its_sparse_flag_unseen`:
     `AssertionError: ... no longer sets sparse=True ... assert False is True`
   - `test_a_real_nasdaq_halts_poll_with_no_tsla_halts_stays_healthy`:
     `AssertionError: a working, market-wide halt feed with no Tesla halts
     reported <Status.DEGRADED> instead of healthy`
3. Restored the flag to `sparse=True`. `git diff --stat src/tbot/data/sources.py`
   and `git status --porcelain -- src/tbot/data/sources.py` both empty —
   confirmed byte-identical to HEAD after restore.
4. Re-ran the same two tests with the restore in place: both **PASS**.

**Verdict: 2 of 2 new tests genuinely guard the regression (mutation-proven);
0 decorative.**

## 3. Call-path trace, `tbot.app:main` → the code these tests exercise

- `main()` (src/tbot/app.py:5621) calls `build(read_only=not trading_path)` at
  line 5770.
- `build()` (src/tbot/app.py:4312) calls `_register_sources(registry, env)` at
  line 4412.
- `_register_sources()` (src/tbot/app.py:2382) does, at line 2414:
  `for spec in NEWS_SOURCES + CHAIN_SOURCES: registry.register(spec.name,
  ..., sparse=spec.sparse, ...)` — this is the exact `NEWS_SOURCES` list
  object the new test reads `nasdaq_halts`'s spec out of by name, and the
  exact `.sparse` attribute the test pins. Confirmed the real spec entry at
  `src/tbot/data/sources.py:1563-1565`
  (`SourceSpec("nasdaq_halts", ..., sparse=True, ...)`), with the comment
  above it warning it is easy to edit unnoticed — exactly the risk the new
  test targets.
- Downstream reader: `SourceHealth.status()` (src/tbot/ops/health.py:384) is
  the method both new tests call/exercise; its `if not self.sparse:` branch
  is what the `sparse` flag gates. That status feeds the capability ladder
  and is served at `/api/health` / `/api/blockers`, read by the (read-only)
  dashboard — not independently re-verified line-by-line here, but the
  registration and status-computation code paths were read directly and
  match the commit's own account.
- No production code changed, so there is nothing new to trace into a boot
  or replay path beyond confirming `_register_sources` (called from `build()`,
  called from `main()`) is the sole writer of `sparse` into the running
  `SourceRegistry`, and it reads it from the same `NEWS_SOURCES` object the
  new tests read. This closes the gap the commit message describes (existing
  tests all used hand-built specs that could drift from the real one
  unnoticed).

## 4. Ledger replay (boot path), copied ledger, deleted after

- Copied `~/.trading-bot/tbot.sqlite3` (opened only via `cp`, source never
  opened for write) **once** into a scratch dir under the session
  scratchpad. Verified `md5` of source and copy matched before use.
- `rebuild_portfolio(conn, 100_000.0)` against the copy directly: completed
  without raising. Result: cash $99,934.51 (after 50 replayed fills, 3
  cross-venue fills logged and *skipped* rather than raised — this is the
  documented, deliberate degraded-mode behavior in `rebuild_portfolio`'s own
  docstring/comments, the exact near-miss CLAUDE.md's task brief warns about:
  a `VenueMismatch` raise is caught inside `rebuild_portfolio` and never
  escapes to `build()`), 0 open positions after replay.
- `app.build(read_only=True)` pointed at the same scratch copy (via
  `tbot.config.DEFAULTS["data_dir"]`, never touching the live data dir):
  completed without raising. Logged the expected read-only-mode messages
  (no Supabase, no Pyth key, no OpenRouter key, "DESK HALTED AT BOOT" because
  this ledger's fills are stamped `webull` and no venue adapter is armed in
  this replay — expected, correct behavior for a simulator-vs-real-venue
  ledger, not a bug). No traceback anywhere in either step.
- **Result: ok** (not failed). Deleted the copied ledger and the replay
  script from the scratchpad immediately after
  (`rm -rf .../ledger_replay_rest3_23`, `rm -f .../replay_rest3_23.py`).
  Live ledger at `~/.trading-bot/tbot.sqlite3` was never opened for write —
  only `cp` was ever invoked against the path, and the live bot (launchd
  `ai.wybe.tbot`) was left untouched throughout (no curl, no restart, no
  order actions were performed as part of this verification).

## Cleanup / hygiene

- `git status --porcelain --ignored` in the worktree shows only ignored
  `__pycache__`/`.pytest_cache`/`.ruff_cache` entries — no stray files, no
  uncommitted edits (the mutation-test edit to `sources.py` was restored and
  verified byte-identical before moving on).
- No file outside the scratchpad was created and left behind by this
  verification.

## Verdict

- ruff: clean.
- Full suite: 5968 tests, 0 failures, 0 errors (10 skipped) — clean, in the
  foreground, via junitxml.
- Both new tests are mutation-proven regression guards (fail with the defect
  reinstated, pass restored); zero decorative tests.
- Call path traced from `main()` → `build()` → `_register_sources()` →
  `registry.register(..., sparse=spec.sparse)`, confirmed to read the exact
  `NEWS_SOURCES` entry the new tests pin.
- Ledger replay (`rebuild_portfolio` then `build()`) against a one-time,
  now-deleted read-only copy of the live ledger: **ok**, no raise anywhere,
  consistent with CLAUDE.md's "a cycle never raises / replay is pure" rule
  and with the specific near-miss the task brief called out (a `VenueMismatch`
  raise correctly stays caught inside `rebuild_portfolio`).
- This commit is test-only (zero production code changed), so there is no
  production-code risk surface beyond the new test file itself, and that file
  adds only assertions — nothing it does can degrade a legitimate trade
  (requirement zero is satisfied trivially: no code path a real cycle runs
  was touched).

**safe_to_merge: true**
