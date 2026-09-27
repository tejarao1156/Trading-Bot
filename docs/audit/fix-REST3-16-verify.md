# Independent verification: fix group REST3-16

Commit under test: `99c624d5e54f2d72db41cdb97b605155946b92e6`
"Fix REST3-16 review: read_error's missing consumer is a named, tracked gap"
(response to `review-REST3-16.json`, a MAJOR finding against the original fix
`a6c5d9e` "Fix REST3-16 (lab-parts#8): an unreadable lab journal read as a
fresh one").

Verified from a fresh `git checkout --detach 99c624d` in an isolated
worktree, without reading `docs/audit/fix-REST3-16*` or trusting the commit
message's own numbers. All commands were run; nothing below is assumed.

## 0. What this commit actually is

`git show --stat 99c624d`: **one file changed, 18 insertions, 0 deletions,
all in a module docstring** — `src/tbot/research/lab_journal.py`. No
production code changed, no test file changed, no test added or removed.

The parent commit `a6c5d9e` (not itself in scope here, but re-verified as
part of "no regression") added the `read_error` flag to `LabJournal` plus
four tests in `tests/test_an_unreadable_lab_journal_read_as_a_fresh_one.py`.
The reviewer's MAJOR finding was that `read_error` has zero callers anywhere
in the codebase, so a live journal read failure still silently reports a
flat book at `/api/lab` — the exact misreport the module exists to prevent.
99c624d does not wire a caller. It adds a docstring paragraph naming the gap
explicitly (file:line citations to the three call sites that would need to
consult the flag) and explains why a caller cannot land in this commit
without violating this repo's file-disjointness rule.

**This is a documentation-only change with no behavioral surface**, so most
of the standard verification questions (mutation-proof new tests, trace a
new code path) have a degenerate but still-checked answer: there is nothing
new to mutate, and the call path is unchanged from `a6c5d9e`.

## 1. ruff check src tests scripts

```
All checks passed!
```
Clean.

## 2. Full suite (--junitxml, counted from the XML, not a summary line)

```
tests=5944 failures=0 errors=0 skipped=10   (268.99s)
```
Parsed directly from `<testsuite ...>` attributes in the junit XML — matches
the commit message's own claim exactly (5944/0/0/10), independently
reproduced.

## 3. Tests this commit added

**None.** `git show --stat` confirms zero test files touched. There is
nothing to reinstate-and-watch-fail for this commit's own diff.

As a check that the commit did not silently weaken the *existing* guard from
`a6c5d9e` (also re-verified here since the commit message claims a
re-verification of it), I mutated the producer line directly:

- Reinstated the original defect: commented out `self._read_error = True` on
  the `OSError` branch in `lab_journal.py:146` (the exact line the bug
  fixed), leaving the rest of the `except OSError` handling (the `log.error`
  call and `return 0`) untouched.
- Ran `tests/test_an_unreadable_lab_journal_read_as_a_fresh_one.py`:
  **2 of 4 tests fail** against the reinstated defect —
  `test_an_unreadable_lab_journal_read_as_a_fresh_one` and
  `test_a_later_successful_load_clears_a_stale_read_error`, both asserting
  `journal.read_error is True` after a monkeypatched `OSError` on
  `Path.read_bytes`. The other two (`test_a_genuinely_fresh_journal_has_no_read_error`,
  `test_an_in_memory_journal_with_no_path_has_no_read_error`) correctly keep
  passing — they assert the *negative* case, which the mutation does not
  touch. This is the expected split, not a decorative test: 2 genuine
  guards, 2 correctly-inert negative-case tests, 0 decorative.
- Restored the line; `git diff --stat src/tbot/research/lab_journal.py`
  showed no diff afterward, and all 4 tests pass again.

**Decorative test count for this commit: 0** (0 tests added, 0 decorative
among the 4 pre-existing ones re-checked).

## 4. Call path trace, tbot.app:main -> the fixed code

`tbot.app:main` (line 5621) -> `build()` (called at line ~5726 via
`app = build(read_only=not trading_path)`, itself line 4312) ->
`StrategyLab.build(...)` (called at app.py:5398) -> `LabJournal.__post_init__`
-> `load()`, which sets `self._read_error` on the `OSError` branch
(`lab_journal.py:146`).

This confirms `LabJournal` and its `read_error` flag sit squarely on the
live boot path (`main -> build -> StrategyLab.build`), not an offline-only
research tool — which is exactly why the reviewer's finding matters.

Independently re-checked the reviewer's central factual claim, on the
checked-out commit:

```
grep -rn "read_error" src/ tests/ scripts/ | grep -v "lab_journal.py\|test_an_unreadable_lab_journal"
```
returns **zero hits** — confirmed still true after 99c624d. `read_error` has
no caller anywhere outside its own producer file and its own test file.
`diagnosis()`/`book_diagnosis()` at `lab.py:2966-2977` and `cycles_run`/
`replay` at `lab.py:2043-2078` (line numbers checked directly against the
current file and match the docstring's citations) read `self.journal.rows`
and `self.heartbeat.pending()` only, never `.read_error`. `/api/lab` at
`web/api.py:6108` likewise never touches it. So the commit's own docstring
claim — "read_error has no caller yet" — is verified true today, not merely
asserted.

**One factual error found in the commit's justification, checked
independently and not itself a safety problem:** the commit message states
`REST3-3 (e48321a, not an ancestor of base_tsla)` as one of two reasons
`web/api.py` is currently off-limits (an in-flight, unmerged, file-disjoint
fix group). `git merge-base --is-ancestor e48321a base_tsla` returns **true**
— e48321a is in fact already merged into `base_tsla` (visible in this
session's own git-status header: "Merge fix REST3-3: verified safe by an
independent verifier..."). The commit got this citation backwards. It does
not change the outcome: the commit's own fallback reasoning for `web/api.py`
("dozens of other `worktree-wf_*` branches share this repo and edit it
concurrently tonight, and this fix group's own file scope was set to
`lab_journal.py` plus its test file") stands on its own and is the actual
operative constraint, and the `lab.py` citation (`REST3-4`, `4dbb6f0`) is
independently confirmed correct (`4dbb6f0` is genuinely not an ancestor of
`base_tsla`, i.e. genuinely unmerged and in-flight, with a 289-line diff
spanning both cited `lab.py` regions). So: a real error in the report, worth
naming since "trusting an agent's own report" is exactly what this process
exists to catch, but not one that changes whether deferring the fix here was
the right call — it would still have been correct to defer touching
`web/api.py`, just for the "many concurrent worktrees" reason alone rather
than "REST3-3 is also unmerged."

## 5. Ledger replay (rebuild_portfolio + build())

Copied `~/.trading-bot/tbot.sqlite3` **once**, opening the source strictly
`mode=ro` via the sqlite3 backup API (`sqlite3.connect("file:...?mode=ro",
uri=True)` -> `.backup(dst)`, not a plain file copy of a live WAL db), into
a file under the shared scratchpad, and deleted that copy (plus the small
helper script) immediately after this step, confirmed gone with `ls`.

- `tbot.app._read_ledger_at_boot(conn)` then
  `rebuild_portfolio(conn, 1000.0, fills=boot_fills)`:
  **REBUILD_PORTFOLIO_OK**, `unreadable=None`, `n_fills=53`, 15 positions,
  cash $934.51.
- `tbot.app.build(env={..., "TBOT_SQLITE_PATH": <copy>}, broker=SimulatedBroker(),
  read_only=True)` against the same copy: **BUILD_OK**, no exception.
  Logged: "strategy lab: 24 books, 14778 rows replayed from the journal",
  "replayed 50 fills from the ledger: cash $934.51, 0 open".

One `ERROR`-level log line was emitted during replay, identical in shape to
the one the REST3-8 verifier also saw and explained: "replay skipped 3
cross-venue fill(s) ... refused a fill of -N `<OCC>` reported by simulator
against a position of N held at webull ... reconcile by hand." Expected: the
ledger's fills are recorded against the `webull` venue and this replay
deliberately forces `SimulatedBroker()`, so the cross-venue-fill guard
correctly refuses to silently absorb them. Not a defect and not introduced
by this commit.

No exception propagated from either step. **Verdict: ok.**

This also directly answers the brief's "near-miss" instruction: a new
`raise` reaching `rebuild_portfolio`/replay at boot would have surfaced here
as `REBUILD_PORTFOLIO_FAILED`/`BUILD_FAILED`. Neither happened. This
commit's diff touches only a docstring in `lab_journal.py`'s module-level
docstring block, which is imported and executed at class-definition time
regardless (Python always parses docstrings), so there is no code path by
which this specific change could newly raise at boot — confirmed by running
it rather than assumed.

## Verdict

**safe_to_merge: true.**

1. `ruff check src tests scripts` clean; full suite 5944 tests, 0 failures,
   0 errors, 10 skipped (--junitxml, counted from the XML), matching the
   commit's own claim independently.
2. This commit adds zero tests (docstring-only diff). Re-checked the four
   pre-existing tests its message cites as "re-verified": mutating the
   producer line they guard reproduces the original defect and 2 of them
   (the two that assert the positive case) fail as expected; both restored
   clean. 0 decorative among them.
3. Call path traced end-to-end, `tbot.app:main -> build -> StrategyLab.build
   -> LabJournal.__post_init__ -> load()`, confirming `LabJournal` sits on
   the live boot path and that `read_error` genuinely still has zero
   consumers today (independently re-run grep, not taken from the commit).
   One factual error found and documented in section 4 (a mis-cited merge
   status for REST3-3) — it does not change the safety verdict, since the
   commit's actual operative reason for not touching `web/api.py` (many
   concurrent in-flight worktrees) holds regardless, and the `lab.py`
   citation (REST3-4, genuinely unmerged) is correct.
4. Ledger replay (`rebuild_portfolio` then `build()`) against a read-only,
   once-copied, since-deleted snapshot of the live ledger completed without
   raising, both steps producing 15 positions / $934.51 cash, consistent
   with the ledger's own recent history. No traceback, no unexpected raise
   reaching boot or replay.

This is the lowest-risk kind of change this process handles: it changes no
runtime behavior at all, only names an already-honestly-disclosed gap more
precisely and points the next owner of `lab.py`/`web/api.py` at exactly
where to wire the consumer. The underlying MAJOR finding (`read_error` has
no reader) is **not closed** by this commit and should not be reported as
closed — it is explicitly deferred, correctly, to whichever fix group next
legitimately owns `lab.py` or `web/api.py`. That is a tracking note for
whoever plans the next REST3-4/REST3-3-successor work, not a blocker on
merging this specific, behavior-free commit.
