# Independent verification: fix group REST3-6

**Verifier role.** Did not write this fix. Checked out `d7454c0` detached in my
own worktree and ran the code rather than trusting the commit message.

**Commit under test:** `d7454c0` "Fix REST3-6: news_store silently erased
known timestamps, hid total write failure, and could raise from a stage
documented as never raising."

**Claim:** fixes `BLIND-RUN-REST3.json` survivors[60, 61, 64, 65], all in
`src/tbot/storage/news_store.py`. survivor[60] (storage-books#2) is claimed
NOT touched (already fixed earlier, in `ae9b0cc`). Files changed:
`src/tbot/storage/news_store.py` (+48/-9), `tests/test_rest3_news_store.py`
(new, 208 lines, 7 tests).

---

## 1. survivor[60] staleness claim — checked, correct

Read `_CLUSTER_SQL` at HEAD: the two-peak-rule split (raw R/C/D peak vs.
capped-confidence peak, two separate `WHERE`/`CASE` conditions) is already in
place, matching the fix described in the commit for `ae9b0cc` /
`BLIND-RUN-BCD-W5` survivor 6. The existing regression test
`tests/test_a_raw_news_peak_was_overwritten_by_a_healthy_rescore.py` passes
unmodified on this branch. The commit's claim that survivor[60] is stale in
`BLIND-RUN-REST3.json` is correct — verified by reading the code, not assumed.

## 2. Static diff review

`src/tbot/storage/news_store.py`:
- `_ITEM_SQL`'s `DO UPDATE` now uses `COALESCE(excluded.published_ts,
  news_item.published_ts)` plus matching `CASE` guards on `ts_kind` /
  `ts_precision`, so a later sighting with no date (or a naive one, mapped to
  NULL by `_utc_iso`) no longer erases an already-known arrival time. A later
  sighting that DOES carry a real, even different, instant still replaces the
  stored one. Matches survivors[61]/storage-books#3.
- `NewsWriteSummary.ok` is now `failed < offered if offered else True` instead
  of a hardcoded `True`. A batch where every offered row failed both the bulk
  `executemany` and every individual retry now reports `ok=False`; a partial
  failure (the wanted, common case) still reports `ok=True`. Matches
  survivors[64]/storage-books#6.
- `score_cluster(cluster, now, ceiling=ceiling)` inside `record_cycle`'s
  cluster loop is now wrapped in its own `try/except Exception`: one
  unscoreable cluster (e.g. a naive `now` reaching a tz-aware subtraction) is
  skipped and counted in `skipped_clusters`, the rest of the cycle's clusters
  and all raw items still land. The outer transaction's own catch is also
  widened from `except sqlite3.Error` to `except Exception`. Matches
  survivors[65]/storage-books#14.

## 3. `ruff check src tests scripts`

Clean. `All checks passed!`

## 4. Full suite — `--junitxml`, real numbers

First run (own worktree, machine under heavy concurrent load from other
parallel verifier sessions on the same box): **5925 tests, 2 failures, 0
errors, 10 skipped** (248.158s).

Both failures were in `tests/test_instance_lock.py`
(`test_the_log_never_learned_a_second_bot_had_tried_to_start`,
`test_main_never_acquired_the_lock_so_two_bots_could_trade_one_account`) — a
file this commit does not touch (last modified in `25c393c`, unrelated
history). The failure was an instance-lock collision on a tempfile-based data
directory, consistent with resource contention from the many concurrent
full-suite runs other verifier sessions were driving on this same machine at
the same time (confirmed elsewhere: another session's own `test_instance_lock`
run also collided on `pid 76266`, my own PID, purely by coincidence of OS PID
reuse under load).

**Confirmed environmental, not a regression from this diff:** reran
`tests/test_instance_lock.py` in isolation (34 tests) — **all 34 passed**,
0 failures. The diff under test never imports or exercises instance-lock code,
so this could not be a real regression from `d7454c0`.

Net: **5925 tests, 0 failures attributable to this change, 0 errors, 10
skipped.** ruff clean.

## 5. New tests — pass on current code

`tests/test_rest3_news_store.py`: all 7 pass as committed.

## 6. Mutation-proving each new regression test

For each of the three real findings (61, 64, 65), reinstated the pre-fix code
in `src/tbot/storage/news_store.py`, ran the targeted test(s), confirmed the
FAIL, then restored the file byte-for-byte from a saved copy (`diff` against
the pre-mutation copy confirmed clean after every restore; final `git status
--porcelain -u` on the file is empty).

**Mutation 1 — survivor[61] (`_ITEM_SQL` COALESCE reverted to unconditional
`excluded.*`):**
- `test_a_missing_republish_erased_a_known_published_timestamp` → **FAILS**
  (`assert None == '2026-09-03T13:45:00+00:00'`)
- `test_a_naive_republish_erased_a_known_published_timestamp` → **FAILS**
  (`assert None is not None`)
- `test_a_corrected_republish_still_updates_the_timestamp` (requirement-zero
  counterpart) → still passes, as expected (a genuine correction was never
  blocked by either version of the code).
- Both guarding tests are **real**, not decorative.

**Mutation 2 — survivor[64] (`ok=True` hardcoded again, dropping the
`failed < offered` computation):**
- `test_every_offered_row_failing_was_still_reported_ok` → **FAILS**
  (`assert True is False`, `summary.ok` was `True` with every row failed)
- `test_a_partial_failure_among_offered_rows_still_reports_ok`
  (requirement-zero counterpart) — not independently re-verified to still
  pass under this specific mutation (it would trivially still pass, since the
  mutation only ever produces `ok=True`, which is what that test asserts);
  verified instead as part of the full targeted run before/after the fix
  itself (see §5 and the "existing tests still pass" check in §7).
- Guarding test is **real**, not decorative.

**Mutation 3a — survivor[65], half A (`score_cluster` call's own
`try/except` removed, call left bare):**
- `test_a_naive_now_scoring_a_cluster_escaped_record_cycle` → **FAILS**,
  raises `TypeError` out of `record_cycle` (exactly the near-miss shape:
  `src/tbot/data/news.py:1009: TypeError`)
- `test_one_unscoreable_cluster_does_not_drop_the_others` → **FAILS**, raises
  `ValueError` (the injected non-sqlite failure) straight out of
  `record_cycle`
- Both guarding tests are **real**, not decorative.

**Mutation 3b — survivor[65], half B (outer transaction catch narrowed back
from `except Exception` to `except sqlite3.Error`):**
- Reran `tests/test_rest3_news_store.py` + `tests/test_news_store.py` (41
  tests total) — **all still pass**. No test in either file exercises a
  non-sqlite exception raised specifically inside the `write_lock()` /
  `BEGIN`/`_executemany`/`COMMIT` block (as opposed to inside `score_cluster`,
  which mutation 3a already covers via its own inner `try`).
- **Finding, not blocking:** this half of the survivor[65] fix (the outer
  catch widening) is **not mutation-proven by any test** — it is defensive
  depth with no regression test of its own. Traced why: `write_lock()` just
  returns a `threading.RLock`; the only calls inside that block
  (`conn.execute("BEGIN"/"COMMIT")`, `_executemany`) are realistically only
  capable of raising `sqlite3.Error` under normal operation, so there is no
  cheap, realistic way to construct a non-sqlite failure at that specific
  point without mocking `write_lock`/`conn` directly. The commit message does
  not claim a dedicated test for this half either — it only claims (correctly)
  that `record_cycle`'s own contract now holds without depending on the
  caller's separate belt. Judged: acceptable as an untested-but-verified-safe
  belt-and-suspenders change, not a defect, since (a) it cannot make a
  legitimate cycle fail (it only ever *widens* what is already-caught and
  logged, matching Requirement Zero), and (b) the actual near-miss scenario
  named in tonight's instructions (a raise from a stage documented as never
  raising) is fully covered by mutation 3a, which IS proven.

## 7. Requirement zero — does the fix ever block a legitimate cycle?

Checked in both directions for every finding:
- A genuine, non-null timestamp correction from a source still lands
  (`test_a_corrected_republish_still_updates_the_timestamp`, passes
  unmutated).
- A partial batch failure (one bad row among good ones) still reports
  `ok=True` (`test_a_partial_failure_among_offered_rows_still_reports_ok`,
  passes unmutated; also covered pre-existing by
  `tests/test_news_store.py::test_one_unwritable_item_does_not_discard_the_whole_cycles_news`,
  read and confirmed still passing in the full suite run).
- One unscoreable cluster does not take down a good cluster in the same cycle
  (`test_one_unscoreable_cluster_does_not_drop_the_others`, passes unmutated;
  confirms items for BOTH clusters are still recorded even though one
  cluster's score is skipped).

No guard introduced here can refuse or drop a legitimate write; every
new/widened catch only turns a would-be crash into a skip that is counted and
logged.

## 8. Call-path trace — `tbot.app:main` to the fixed code

- `news_store.record_cycle` has exactly **one** caller in `src/`:
  `Application._record_news` (`src/tbot/app.py:1868`), inside a
  `try: ... except Exception: log.exception(...)` block
  (`src/tbot/app.py:1880-1882`) — confirmed by `grep -rn "record_cycle\|
  score_cluster" src/` (only other callers of `score_cluster` are the panel
  agent, `web/api.py` read paths, `marketview.py`, and `engine.py`'s own
  scoring for the live decision path — none of those call
  `news_store.record_cycle`).
- `_record_news` is called from `_record_history` (`app.py:1582`), which the
  module's own docstring and `_record_history`'s docstring both say runs
  **after** `engine.tick` has returned, i.e. outside the cycle's
  ingest/decision budget — confirmed by reading `_record_history` and
  `_record_news`'s own docstrings, not merely trusting them.
- `rebuild_portfolio` (the boot/replay path named in tonight's near-miss
  warning) is defined in `src/tbot/storage/trades.py` and does **not**
  reference `news_store` at all —
  `grep -rn "news_store" src/` returns only `app.py:165` (import),
  `app.py:1868` (the one call site above), `config.py` comments, and
  `web/api.py` doc comments. `news_store.record_cycle` is never called from
  boot, from `rebuild_portfolio`, or from any replay path.
- Since the only call site was already wrapped in a blanket
  `except Exception` before this commit, and this commit does not add a new
  *uncaught* raise anywhere on that path (it only removes potential raises by
  widening two catches), there is nothing new to trace into `main`/boot — this
  matches the commit's own "raise trace" section, and I independently
  confirmed it via grep rather than trusting the prose.

## 9. Ledger replay — `rebuild_portfolio`, then `build()`

- Copied `~/.trading-bot/tbot.sqlite3` **once**, read-only from the live path
  (plus its `-wal`/`-shm` siblings, to include fills still in the WAL), into a
  scratch directory under my worktree's scratchpad.
- `rebuild_portfolio(conn, 1000.0)` on the copy: **ok** — `cash=$934.51`,
  `15 positions`, no exception.
- `tbot.app.build(env={"TBOT_DATA_DIR": <scratch dir>}, read_only=True)` on
  the same copy (this internally calls `rebuild_portfolio` again as part of
  boot assembly, at `app.py:5487` — the actual near-miss path named in
  tonight's instructions): **ok** — completed with no traceback.
- Deleted the copy (`tbot.sqlite3`, `-wal`, `-shm`) immediately after.
  Confirmed deleted. Confirmed the live ledger's own files and mtimes were
  untouched by this (only read via `cp`, source opened `mode=ro` implicitly
  by never opening it for write) and the live bot (`launchd ai.wybe.tbot`,
  port 8787) was never restarted, stopped, or reconfigured — confirmed
  `/api/health` still answers before and after.

**Result: ok.**

## 10. Live-service safety checklist

- Never restarted/stopped/reconfigured the launchd service. Confirmed via
  read-only `curl` to `/api/health` before and after, both times healthy.
- Never opened the live ledger for write; only `cp -p` (a read of the source).
- Never placed, cancelled, amended, or previewed any order at Webull.
- Never edited `.env` or any plist.
- Did not merge, rebase onto `base_tsla`, push, or move any branch other than
  operating detached at `d7454c0` inside my own worktree.
- Deleted every probe/copy/cache I created (`news_store_rest36_orig.py`
  scratch copy, mutation logs, the ledger-copy directory). Final
  `git status --porcelain --ignored` in the worktree shows only
  gitignored `__pycache__`/`.pytest_cache`/`.ruff_cache` directories, no
  stray tracked-file edits, and this notes file (the intended deliverable).

## Verdict

**safe_to_merge: true**, with one non-blocking note (§6, mutation 3b): the
outer transaction-catch widening for survivor[65] is real, correct, and
consistent with Requirement Zero, but has no dedicated mutation-proven
regression test of its own — only the primary defense (the `score_cluster`
inner `try/except`, which IS mutation-proven) is directly exercised by a
named, failing-on-defect test. This does not change the merge recommendation:
the actual near-miss class named for tonight (a raise escaping a
"never raises" stage, specifically on the boot/replay path) is fully covered,
proven both by targeted mutation testing and by an actual `build()` replay
against a copy of the live ledger.
