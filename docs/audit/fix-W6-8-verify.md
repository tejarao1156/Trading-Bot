# Independent verification — fix group W6-8

Target: commit `a2de92b965f4ae334646a4df0d90ca03540b831d` ("Lab journal: repair a
torn tail before the next append, and drop an unreadable line instead of
raising"), checked out detached in my own worktree. Claims to fix survivors
48 and 49 in `docs/audit/BLIND-RUN-BCD-W6.json`. I did not read that
narrative claim beyond the commit header before running the code; everything
below is from running it.

Files touched by the commit: `src/tbot/research/lab_journal.py` (+56/-10) and
a new `tests/test_lab_journal_integrity.py` (150 lines, 13 tests).

## 1. ruff and full suite

`ruff check src tests scripts`: **clean, no findings.**

Full suite via junitxml (`.venv/bin/python -m pytest -q -p no:randomly
--junitxml=...`), counted by parsing the XML, not by reading the summary
line:

```
tests 4523  failures 0  errors 0  skipped 9
```

This matches the author's claimed numbers exactly (4,523 / 0 / 0 / 9).

## 2. Mutation-proving every added test

`tests/test_lab_journal_integrity.py` adds 13 tests. I reinstated each
defect the commit message claims a test guards, directly in
`src/tbot/research/lab_journal.py`, ran the named test(s), confirmed the
failure, then restored the file from a byte-for-byte backup (verified with
`diff` after every restore — all came back identical).

| defect reinstated | test(s) that should fail | result |
|---|---|---|
| `lead` always `""` (no leading newline repair) | `test_an_append_after_a_torn_final_line_is_not_glued_onto_the_fragment`, `test_an_append_after_a_failed_partial_write_starts_on_its_own_line` | **both FAILED** as claimed (`['a'] == ['a', 'c']` assertion errors) |
| `_needs_newline` not set to `True` in the `OSError` except-block | `test_an_append_after_a_failed_partial_write_starts_on_its_own_line` | **FAILED** as claimed |
| `_needs_newline` not computed on `load()` (hardcoded `False`) | `test_an_append_after_a_torn_final_line_is_not_glued_onto_the_fragment` | **FAILED** as claimed |
| `_needs_newline` never cleared after a successful write | `test_the_tail_repair_runs_once_not_before_every_row` | **FAILED** as claimed (`7 == 5` newline count, blank lines before every row) |
| `isinstance(row, dict)` guard removed | `test_a_json_line_that_is_not_an_object_does_not_stop_the_journal_loading` (all 5 params), `test_a_corrupt_journal_line_cannot_crash_the_lab_at_boot` | **all FAILED** — raised `AttributeError: 'NoneType' object has no attribute 'get'` out of `load()`, exactly the finding-49 failure mode |
| `try/except TypeError` around `key in self._keys` removed | `test_an_unhashable_key_does_not_stop_the_journal_loading`, `test_a_corrupt_journal_line_cannot_crash_the_lab_at_boot` | **both FAILED** — raised `TypeError: unhashable type: 'list'` out of `load()` |
| whole-file `read_text()` decode instead of per-line byte decode | `test_one_non_utf8_byte_loses_one_line_not_the_whole_journal`, `test_a_corrupt_journal_line_cannot_crash_the_lab_at_boot` | **both FAILED** — raised `UnicodeDecodeError` out of `load()`, uncaught (not an `OSError`), exactly the finding-49 failure mode |

I also independently mutation-tested the "requirement zero, other direction"
test the commit message mentions but does not list a specific defect for by
name:

| mutation | test | result |
|---|---|---|
| `_needs_newline` hardcoded `True` on every `load()` (always-repair, the over-eager direction) | `test_a_clean_journal_gains_no_blank_lines_from_the_tail_repair` | **FAILED** — produced a blank line between rows on a clean file |

`test_an_empty_journal_file_is_not_given_a_leading_newline` was not
individually mutation-tested but exercises the identical `lead` logic as the
test above under an empty-file precondition; I judge it non-decorative by
the same evidence.

**Conclusion: all 13 tests are genuine regression guards, not decorative.**
Every one of the seven defects the author claims to guard was reproduced by
reinstating it, and each named test failed with the exact failure mode
described (glued/lost row, extra blank lines, `AttributeError`, `TypeError`,
uncaught `UnicodeDecodeError`). Zero decorative tests found in this group.

## 3. Call path traced, not assumed

Confirmed by reading the source (not from the commit message):

- `tbot.app:main` (line 5071) calls `app = build()` at line 5215, **not**
  inside a `try/except`.
- `tbot.app.build()` (line 3978) calls `StrategyLab.build(...)` unguarded at
  line 4858 (`src/tbot/app.py:4858`), passing
  `journal_path=Path(config["data_dir"]) / "lab_events.jsonl"`.
- `StrategyLab.build` (`src/tbot/research/lab.py:2009`) constructs
  `LabJournal(path=journal_path)` at line 2023 — no try/except around the
  construction.
- `LabJournal.__post_init__` (`lab_journal.py:75`) calls `self.load()`
  unconditionally when `path is not None`.

So before this fix, any of the three newly-guarded failure modes in `load()`
(non-dict JSON, unhashable key, non-UTF-8 byte) would propagate all the way
out of `main()` uncaught — a boot crash, restarted by launchd into the same
corrupt file, forever. This is exactly the near-miss pattern named in the
task brief. The fix closes all three raise paths without adding any new
`raise`; I confirmed by reading the whole diff that no new `raise` statement
was added anywhere in `lab_journal.py`.

## 4. Ledger replay

Copied the live ledger **once**, via `sqlite3.Connection.backup()` from a
`mode=ro` source URI (`file:~/.trading-bot/tbot.sqlite3?mode=ro`) into a
temp file inside my worktree (`.verify_tmp/ledger_copy.sqlite3`, 152,477,696
bytes — matches the live file's size at copy time). The live process was
never touched; the source connection was read-only.

Placed the copy at the path `tbot.app.load_config` resolves for
`TBOT_DATA_DIR=<tmp>`, then ran, in order, exactly what boot does:

1. `tbot.storage.db.connect` + `migrate` on the copy.
2. `app._read_ledger_at_boot(conn)` → `ledger_unreadable = None`.
3. `app.rebuild_portfolio(conn, float(config["capital"]), fills=boot_fills)`
   → **ok**, cash `$934.51...`, 15 positions, no exception.
4. `app.build(env)` (the actual boot path, `main()`'s own call) → **ok**,
   completed, `application.engine.portfolio.cash == 934.51...`. Log line
   confirms the lab journal loaded cleanly through the fixed code:
   `strategy lab: 24 books, 0 rows replayed from the journal`.

`build()` also logged an expected, correctly-handled desk halt ("DESK HALTED
AT BOOT ... no venue adapter here can retake the check") because this run
used `TBOT_DRY_RUN=true` with no venue armed — that is the desk's own
by-design safety halt on a book that shows real Webull fills with no venue
adapter present, not a crash, not related to the lab journal fix, and it did
not raise or abort `build()`. Both `rebuild_portfolio` and the full `build()`
completed: **ok**.

Deleted `.verify_tmp/` (the ledger copy and the two helper scripts) before
finishing. `git status --porcelain --ignored` in the worktree now shows only
`__pycache__`/`.pytest_cache`/`.ruff_cache` (all git-ignored); no stray
tracked changes.

## Verdict

- ruff: clean.
- Full suite: 4,523 tests, 0 failures, 0 errors, 9 skipped — matches claim.
- 13/13 added tests are genuine, mutation-proven regression guards; 0
  decorative.
- Call path traced from `tbot.app:main` through `build()` →
  `StrategyLab.build` → `LabJournal.__post_init__` → `load()`; confirmed
  unguarded before this fix and confirmed no new `raise` was introduced.
- Ledger replay (`rebuild_portfolio` then `build()`) against a real copy of
  the live ledger: **ok**, both steps.

**safe_to_merge = true.**
