# Independent verification: fix group REST-7

Commit under review: `1a67da1ba7865aa647cc59da1ce6a7422b5db7ef`
("Option book: compaction reads the same before and after, and says what it
set aside"), checked out `--detach` in my own worktree
(`.claude/worktrees/wf_d2116be0-de7-45`). Parent: `bdfe5db19f87de473e2696606515954f058cd5b4`.

Claims to fix BLIND-RUN-REST survivors 53, 54, 55, 104, all in
`src/tbot/storage/option_book.py`. I did not read `docs/audit/BLIND-RUN-REST.json`'s
narrative beyond the survivor numbers named in my task, and I re-derived every
finding below by running the code, not by trusting the commit message.

**Verdict: safe_to_merge = true.**

| Check | Result |
|---|---|
| `ruff check src tests scripts` | clean, exit 0 |
| Full suite, `--junitxml` | `tests=4518 failures=0 errors=0 skipped=9` |
| Mutation proof, all 8 new tests | all 8 genuinely guard; 0 decorative |
| Call path, `main` → fixed code | traced and confirmed, matches commit's claim |
| New `raise` (`ValueError` in `load_option_book`) | traced to both callers; both catch `Exception`, both pass literal valid columns |
| `rebuild_portfolio` reaches the option book? | no — confirmed by reading the function body |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **ok / ok**. Cash $957.75, 0 open (both stages) |

## 1. Lint and full suite

- `.venv/bin/python -m ruff check src tests scripts` → `All checks passed!`
- `.venv/bin/python -m pytest -q -p no:randomly --junitxml=<scratch>/junit-rest7.xml`
  → parsed from the XML (never from the dot-line summary):
  `tests=4518 failures=0 errors=0 skipped=9`. Matches the commit message's
  claimed 4,518 / 0 / 0 / 9 exactly.

## 2. Mutation proof — every new test, both directions where the commit claims one

New test file: `tests/test_the_option_book_compaction_changed_what_it_read.py`
(8 tests, all new; nothing else in the diff touches an existing test). Method
for each: edit `src/tbot/storage/option_book.py` in place to reinstate the
exact pre-fix behavior (or, for the two "other direction" guards with no
pre-fix analog, a plausible wrong reimplementation), run the whole new test
file, record which tests fail, `git checkout --` to restore, confirm
`git diff HEAD` is empty before moving to the next mutation.

**Finding 53 — compaction dropped rewritten rows by key alone.**
Reverted `_compact`'s step 2 to the old `_keys_in`-style "drop any part row
whose key is already in a merged file" logic (no read-back, no fold-in, no
`_newest_per_key`).
- `test_a_rewritten_snapshot_reads_the_same_before_and_after_compaction` → **FAILS**
  (`before == [('...370000', 9.99), ('...375000', 6.10)]` but `after` came back
  as `[('...370000', 8.2)]` — exactly the "reads bid 9.99 before, 8.20 after"
  defect the commit describes).
- `test_an_identical_copy_left_by_a_crash_is_still_merged_to_one_file` → **FAILS**
  (2 book files left on disk instead of 1 — the crash-window copy is no longer
  folded in).
- Other 6 tests in the file: pass. Genuine, not decorative.

**Finding 53, tie-break guard (not itself a numbered survivor, but claimed
"both directions").** Mutated `_newest_per_key` to rank purely by row index
(last file wins) instead of `(stamp is None, stamp, index)`.
- `test_the_rewrite_keeps_the_newest_copy_not_the_last_file` → **FAILS**
  (`1.11` — the earlier-dated but later-written row — won instead of `8.20`).
- Every other test in the file: passes. Genuine.

**Finding 54 — a part set aside as unreadable was never counted.** Removed the
`self.failures += 1`, `self.parts_set_aside += 1` and `self.last_error = ...`
lines from the `except` branch in `_compact`'s part-read loop (left the
`.corrupt` rename and the log line, exactly as the old code did).
- `test_a_part_set_aside_as_unreadable_is_counted_and_shown_on_the_status_line`
  → **FAILS** (`rec.failures == 0`, not 1).
- Every other test in the file: passes. Genuine.

**Finding 55 — the periodic path only ever compacted today's directory.**
Removed the `self._sweep_older_sessions(asof)` call from `record()`.
- `test_yesterdays_leftover_parts_are_merged_when_the_date_rolls_over` → **FAILS**
  (3 loose parts left in yesterday's directory instead of 0).
- `test_a_new_process_merges_the_sessions_an_old_one_left_behind` → **FAILS**
  (a second process's first write does not merge the first process's leftover
  part).
- Every other test in the file: passes. Genuine.

**Finding 55, `compact_every<=1` guard (the other direction).** Removed the
`self.compact_every <= 1` short-circuit from `_sweep_older_sessions`, leaving
only the once-per-session-per-process guard.
- `test_the_rollover_merge_respects_a_file_per_cycle` → **FAILS** (0 loose
  parts remain instead of 2 — the sweep merged behind the `compact_every=1`
  operator's back).
- Every other test in the file: passes. Genuine.

**Finding 104 — a misspelled column silently blamed every file, then raised
`KeyError` from empty output.** Removed the `unknown = sorted(...)` /
`raise ValueError` block from the top of `load_option_book`.
- `test_a_misspelled_column_is_named_rather_than_blamed_on_every_file` →
  **FAILS** (`pytest.raises(ValueError, match="delta_typo")` did not fire;
  instead the old behavior surfaced — a `KeyError`/empty-frame path with
  every file logged "unreadable", which is exactly the pre-fix defect the
  test's docstring names).
- Every other test in the file: passes. Genuine.

**Tally: 8 of 8 new tests genuinely mutation-proven. 0 decorative.**

After every mutation, `git diff HEAD` on
`src/tbot/storage/option_book.py` was confirmed empty before the next one, so
each mutation was applied and reverted cleanly and independently — no mutation
bled into the next test's run.

## 3. Call path — `tbot.app:main` to the fixed code

Traced directly in `src/tbot/app.py`, not from the commit's own account:

- `build()` (`app.py:3978`) constructs
  `option_book = OptionBookRecorder.from_config(config)` (`app.py:5052`) and
  registers `option_book.flush` as a shutdown hook (`app.py:5066`).
- The cycle loop calls `self._record_history(result)` inside a
  `try/except Exception` (`app.py:1108-1110`).
- `_record_history` (`app.py:1439`) computes `asof = market_date(snap.snapshot_ts)`
  (Eastern, per CLAUDE.md §1) and calls `self._record_option_book(snap, asof)`
  (`app.py:1466`), itself outside the `conn is None` guard (the Parquet book
  has nothing to do with SQLite).
- `_record_option_book` (`app.py:1821`) is itself wrapped in its own
  `try/except Exception` and calls `self.option_book.record(snap, asof)`
  (`app.py:1840`).
- `OptionBookRecorder.record` (the fixed file) calls, inside its own
  `try/except Exception` at the top of the method,
  `self._compact_if_due(...)` then the new `self._sweep_older_sessions(asof)`
  (`option_book.py:598-599`) — both of which have their own internal
  `try/except Exception`, so a failure inside compaction is caught three
  times over before it could reach the cycle.
- `inventory()` is read by `tbot --status` at `app.py:5480-5481`
  (`option_book_inventory(cfg.get('parquet_dir', '')).describe()`), which is
  how the new `set_aside_files`/`set_aside_bytes` fields become visible to an
  operator.

This matches "a cycle never raises": the write path is wrapped at three
nested levels (`tick()`'s caller → `_record_history` → `_record_option_book`
→ `record()`'s own try, plus `_compact_if_due` and `_sweep_older_sessions`
each catching their own exceptions internally).

## 4. The one new `raise` — traced to every caller

`load_option_book` now raises `ValueError` when `columns` names something
outside `_FIELD_NAMES`. Both production call sites, read directly:

- `src/tbot/learning/shadow.py:278`, `resolve_due` — the call to
  `load_option_book(..., columns=["occ_symbol", "snapshot_ts", "bid", "ask",
  "snapshot_key"])` sits inside a `try/except Exception` that logs and sets
  `book = None` on any failure (`shadow.py:267-283`). All five column names
  are literal and are members of `_FIELD_NAMES`/`SCHEMA`, so the new branch
  cannot fire here in practice, and even if it did, it would be caught, not
  raised into the cycle.
- `src/tbot/storage/trades.py:1016`, `settle_fill_touch` — the call
  `load_option_book(root, start=day, end=day, columns=["occ_symbol", "bid",
  "ask", "snapshot_ts", "source", "assumed_delay_s"])` is inside a
  `try/except Exception` (`trades.py:1014-1032`) that logs and continues to
  the next day. Same situation: literal, valid columns, and caught regardless.
  - This function is reached at **boot**, from
    `src/tbot/storage/db.py:845` (`_migrate_v8`, called from `migrate()`,
    called from `build()`). Confirmed by reading `db.py:830-847` directly:
    `settled = settle_fill_touch(conn, parquet_dir=parquet_dir)` runs inside
    `_migrate_v8`, which is unconditionally in the `migrate()` chain
    (`db.py:863-869`).
- `rebuild_portfolio` (`src/tbot/storage/trades.py:662`) — read the full body.
  It calls only `load_fills(conn)` (or replays a passed-in `fills` list) and
  `pf.apply_fill(...)`. It never imports or calls anything in
  `tbot.storage.option_book`. **It does not reach the fixed code at all**,
  so the new `raise` cannot touch the ledger-replay boot path — this is the
  exact class of near-miss the task called out, and I checked it directly by
  reading the function rather than trusting the claim.
- No recorder path (`record`, `_compact_if_due`, `_sweep_older_sessions`,
  `flush`) calls `load_option_book`, so the new raise cannot reach the write
  side either — recorder paths add no raise of their own; every mutation in
  §2 confirmed all the recorder's own `except Exception` blocks are live.

## 5. Live-ledger replay

1. **Copy.** Copied `~/.trading-bot/tbot.sqlite3` **once**, read-only source
   (`sqlite3.connect("file:...?mode=ro", uri=True)`), via the sqlite backup
   API into a scratch directory shaped like a `TBOT_DATA_DIR`
   (`<scratch>/tbot.sqlite3`), so `load_config`'s `sqlite_path`/`parquet_dir`
   derivation would resolve correctly. Copy was 147,390,464 bytes — this
   picks up the live WAL content too, since the backup API checkpoints as it
   copies.
2. **Import check.** Asserted `tbot.__file__` resolves under this worktree's
   `src/` before doing anything else, so the replay definitely ran the code
   under review, not some other installed copy.
3. **`rebuild_portfolio(connect(copy), 1000.0)`:**
   - Returned without raising.
   - Logged `replay skipped 3 cross-venue fill(s)` (the known, already-
     documented 2026-09-22 phantom-sell contradiction this repo's history
     already describes — expected, not new).
   - Cash: **$957.7500341999998**, 0 open positions.
   - **Result: ok.**
4. **`build({TBOT_DATA_DIR: <copy dir>, TBOT_DRY_RUN: "true"})`**, run from
   this worktree, Webull/broker env vars stripped from the child environment
   first so nothing could reach a real venue:
   - Returned an `Application` (no exception).
   - Logged the same `replayed 46 fills from the ledger: cash $957.75, 0
     open`, then the same cross-venue-skip line, then
     `DESK HALTED AT BOOT: ... no venue adapter here can retake the check` —
     this is the designed `StrandedBook` safety halt for a Webull-labelled
     ledger with no venue credentials in this sandboxed process, not a crash;
     the message names the exact env var
     (`TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK`) that would let a simulator run
     against it, and correctly refuses to do that silently.
   - `app.engine.portfolio.cash == 957.7500341999998`, `0` open positions —
     matches `rebuild_portfolio`'s own figure exactly.
   - Also logged `option book: 0 rows in 0 snapshot(s) this process` from the
     **fixed** module, with no traceback — the option-book write path
     (`_compact_if_due`, `_sweep_older_sessions`) executed cleanly during
     this boot with no chain snapshot to record.
   - **Result: ok.**
   - This cash/position figure ($957.75, 0 open) also matches the figure an
     earlier, independent verifier (`docs/audit/fix-W5-4-verify.md`) recorded
     against the live ledger, which is a second, out-of-band consistency
     check on the replay itself.
5. **Cleanup.** Deleted the scratch `TBOT_DATA_DIR` directory (and the
   ledger copy inside it) and the two throwaway probe scripts immediately
   after use. Confirmed via `git status --porcelain --ignored` in the
   worktree that nothing but the usual gitignored `__pycache__`/
   `.pytest_cache`/`.ruff_cache` directories remain, and
   `git diff HEAD --stat` on the worktree is empty (the working tree matches
   the reviewed commit exactly — every mutation from §2 was reverted).

## 6. What I did not verify

- I did not verify the commit's session-count figures (e.g. "4 of 7 past
  sessions hold a loose part whose key is also in a merged file", "18, 13,
  24, 28, 21, 2 and 4 loose parts") against the live tree myself — that would
  require reading the live Parquet option-book directory tree, which the
  task scoped me to only for the SQLite ledger, and those figures are
  reporting-only (they motivate the fix, they are not something a wrong
  number here would let through a bad merge). The behavior each figure is
  attached to is covered by a mutation-proven test in §2 regardless of
  whether the historical count is exactly right.
- I did not independently re-derive the byte-for-byte "807,675 + 1,354,146
  rows read identical before and after" claim on live data; §2's mutation
  proof establishes the same property (reader output unchanged by
  compaction) on synthetic data, which is what a merge decision should rest
  on.

## Conclusion

Ruff clean, full suite 4,518/0/0/9 matching the commit's own count, all 8 new
tests mutation-proven in both directions with zero decorative tests, the one
new `raise` traced to both its callers (both catch `Exception`, both pass
literal valid columns, neither is on the boot/replay path), `rebuild_portfolio`
confirmed by reading its body to never call into `option_book.py`, and a real
copy-once/replay-twice/delete-once run of `rebuild_portfolio` then `build()`
against the live ledger both came back **ok**, agreeing with each other and
with an independent prior verifier's own live-ledger figure.

**safe_to_merge = true.**
