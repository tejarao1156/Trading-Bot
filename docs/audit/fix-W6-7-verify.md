# Independent verification: fix group W6-7

Commit under review: `1ae243a` — "Lab heartbeat: a restart inside a written
bucket no longer loses its cycles; the panel's read is locked"

Claims to fix W6 survivors 46 and 47 in
`docs/audit/BLIND-RUN-BCD-W6.json` (`research/lab_heartbeat.py`):
46. A graceful-stop flush key collision on restart drops every post-restart
    cycle from a bucket already written.
47. `pending()` iterating `_open` counters while `record()` mutates them from
    another thread raises `RuntimeError: dictionary changed size during
    iteration`, surfaced as a 500 or a false "no heartbeat" on `/api/lab`.

This verifier did not read the author's own report before running the code.
All findings below come from running the suite, reinstating each defect
against each new test, tracing the call graph by hand, and replaying a copy
of the live ledger and lab journal.

## 1. ruff and full suite

```
ruff check src tests scripts   -> All checks passed!
pytest -q -p no:randomly --junitxml=...
```
Counted from the junit XML (not from the summary line):
**tests=4516, failures=0, errors=0, skipped=9.**

Matches the number the commit message itself claims, independently
recomputed here from a fresh run's XML rather than trusted from the message.

## 2. Mutation-proving every test the group added

File: `tests/test_lab_heartbeat_restart_and_race.py` (6 new tests).
For each, the corresponding line(s) in `src/tbot/research/lab_heartbeat.py`
were reverted to the pre-fix behavior, the single test was run, the failure
was observed, and the file was restored byte-for-byte from a saved copy
(verified with `diff` after every restore — no lingering edits at any point).

| test | defect reinstated | result |
|---|---|---|
| `test_a_restart_inside_a_flushed_bucket_loses_every_post_restart_cycle` | key dropped the `first`-cycle suffix (old two-part key) | **FAILS**: `assert [False] == [True]` — post-restart row refused, exactly the reported symptom |
| `test_the_cycle_count_goes_backwards_when_a_post_restart_bucket_closes` | same key mutation | **FAILS**: `assert 3 == 5` — cycle count goes backwards on close, exactly as described |
| `test_a_partial_bucket_row_states_where_its_coverage_began` | `"first"` field removed from the emitted row | **FAILS**: `assert None == '2026-09-08T14:33:25+00:00'` |
| `test_reading_pending_while_the_loop_records_raises_dictionary_changed_size` | lock removed from `pending()` only (kept in `record`/`flush`) | **FAILS in 5/5 runs** with errors recorded — reproduces the reported race |
| `test_an_exact_rerun_of_a_written_segment_is_still_refused_on_its_key` | (the "other direction" test — run against the key mutation above) | **still PASSES**, correctly, since a same-instant rerun still collides even under the reverted key; this test guards idempotency, not defect 46, and does so correctly |
| `test_the_lock_does_not_change_what_a_single_thread_records` | `_Bucket.add` mutated to `self.cycles += 2` (i.e. the lock silently double-counted) | **FAILS**: `assert 2 == 1` — confirms this test is a real guard, not decorative |

All 6 new tests are genuine, mutation-proven regression tests. None are
decorative (none passed with their target defect reinstated).

Also checked the one test edited outside this group's stated file list,
`tests/test_strategy_lab.py::test_a_replayed_bucket_is_not_counted_twice`
(changed from re-running at `NOW + 10s` to re-running at exactly `NOW`,
which the commit says is required because the old assertion was defect 46
written as a requirement). Confirmed:
- Passes on the fixed code.
- Still passes even with the key-suffix mutation reinstated (expected: a
  same-instant rerun collides on either key format, so this assertion is
  an idempotency check, not a defect-46 detector — consistent with the
  commit's own explanation of why the edit was necessary and sufficient).

## 3. Call-path trace from `tbot.app:main`

Traced by hand, not from the commit message:

- **Writer**: `tbot.app:main` → `Application` cycle loop → (via
  `StrategyLab`) `StrategyLab.run_cycle` → `self._beat(book, beat, at)` →
  `Heartbeat.record(...)` → rows appended to `self.journal`
  (`lab.py:2211-2222`). `_beat` wraps the call in `try/except Exception`,
  logs, and never raises — consistent with "a cycle never raises."
- **Shutdown flush**: `Application.close()` (`app.py:2044`) calls
  `self.lab.flush_heartbeat()` inside its own `try/except Exception`
  (`app.py:2058-2063`) — a double-guarded path, so a flush failure cannot
  block the rest of `close()` (fetcher, closers, etc.).
- **Reader**: `/api/lab` (`web/api.py:5379`) reads
  `StrategyLab.diagnosis` / `book_diagnosis` / `cycles_run`, which read
  `Heartbeat.pending()` and the journal rows, rendered on the dashboard's
  lab panel.
- **Boot / replay**: `StrategyLab.build()` (`lab.py:2009-2031`) calls
  `lab.replay()`, which iterates `self.journal.rows` and applies `open`/
  `close` fills to each book's `Portfolio` — it **never touches
  `self.heartbeat`**, confirmed by reading `replay()` in full
  (`lab.py:2064-2141`): no reference to `Heartbeat`, `_beat`, `record`,
  `flush`, or `pending` anywhere in the method. Per this repo's stated
  near-miss lesson (a raise reaching `rebuild_portfolio`/boot replay would
  crash-loop under launchd), this fix's lock and key change are outside
  that path entirely — there is nothing in `Heartbeat` for `replay()` to
  call.
- No new `raise` was introduced anywhere in the diff (confirmed by reading
  the full diff hunk by hand); the added lock is a plain
  `threading.Lock`, not re-entered (`record`, `flush`, `pending` each
  acquire it once and call only `_Bucket.row`/`_Bucket.add`, which take no
  lock of their own).

## 4. Ledger + lab-journal replay against a copy of live state

Live bot confirmed running (`launchd ai.wybe.tbot`, port 8787, read-only
`curl /api/health` returned 200 with per-source health, not touched or
restarted).

Copied **once**, from the live paths opened only as sources (never opened
read-write live):
- `~/.trading-bot/tbot.sqlite3` (+ `-wal`/`-shm` for WAL consistency)
- `~/.trading-bot/lab_events.jsonl` (the live lab journal — the exact file
  `Heartbeat` rows land in)

into `.verify_tmp/` inside this worktree, then ran, against the copies only:

```
rebuild_portfolio(conn, starting_cash=100000.0, fills=load_fills(conn))
  -> ok: loaded 53 fills, cash=99934.51, open_positions=0
     (3 cross-venue fills correctly recorded-and-skipped per the venue-
      authoritative rule, not raised)

StrategyLab.build({}, journal_path=<copy of lab_events.jsonl>, now=...)
  -> ok: books=24, cycles_run=2926, no exception

beat rows in the live journal: 14424, all old-format (two-part) keys,
0 new-format keys -- read and replayed without error, consistent with the
commit's claim that a post-deploy segment gets a new key while every
existing row keeps reading under the old one.
cycles_recorded == summarise(...)["cycles"] == 2926, no divergence.
```

Both `rebuild_portfolio` and `StrategyLab.build` (which runs `replay()`)
completed without raising. **Result: ok.**

The `.verify_tmp/` copy (sqlite + wal/shm + jsonl) and the throwaway replay
script were deleted after the check; `git status --porcelain --ignored`
in this worktree shows only ignored cache directories, no tracked or
untracked changes outside this notes file.

## 5. Requirement zero — could this guard refuse a legitimate trade?

No. `lab_heartbeat` is read-only reporting for the research lab
(`"No order reads a beat row"`, confirmed by grep: the only callers of
`Heartbeat`/`BookBeat`/`summarise` are in `lab.py`'s diagnosis/heartbeat
plumbing and `/api/lab`; nothing in the risk, portfolio, or order-placement
paths reads a beat row). The added lock only ever guards `_open`, a
dict local to `Heartbeat`; both directions (record vs. read) were tested
under real thread contention and the single-thread-count test proves the
lock changes no counts. There is no path by which this change could refuse
or delay a trade.

## Verdict

- ruff: clean.
- Full suite: 4516 tests, 0 failures, 0 errors, 9 skipped (recomputed
  independently from junit XML).
- All 6 new regression tests are mutation-proven; none decorative.
- Call path traced end to end; boot/replay path (`StrategyLab.build` ->
  `replay()`) does not touch the heartbeat at all, and no new `raise` was
  added anywhere in the diff.
- Ledger + live lab-journal replay against a one-time read-only copy
  succeeded for both `rebuild_portfolio` and `StrategyLab.build`.
- No live-trading risk: the lab heartbeat is reporting-only.

**safe_to_merge = true**
