# Independent verifier notes — fix group W6-9

**Target commit:** `74d010e` — "lab_schedule: the independence rule named one
book per instant; the code allows three"
**Claims to fix:** `docs/audit/BLIND-RUN-BCD-W6.json` survivors[50] (COSMETIC).
**Verifier stance:** did not write this fix, does not trust the author's report.
Everything below was run, not read.

## 1. What the diff actually is

`git show --stat 74d010e`:

```
src/tbot/research/lab_schedule.py                  | 10 +++++--
tests/test_lab_schedule_docstring_claimed_one_book_per_instant.py | 34 +++++++
```

The only change to `lab_schedule.py` is inside the module **docstring**
(triple-quoted string at the top of the file, lines 33-42). It replaces the
sentence "no two scheduled books may share an entry minute *and* a side" with
text that states the real rule enforced by the constant
`lab.MAX_SCHEDULED_PER_INSTANT = 3` and names the roster (three call books
each at 09:46, 11:00, 12:30). No control flow, no function body, no `raise`,
no new call site — confirmed by reading the full diff, not by trusting the
commit message.

## 2. `ruff check`

```
$ .venv/bin/python -m ruff check src tests scripts
All checks passed!
```

## 3. Full suite, `--junitxml`, counted from the XML (not a summary line)

```
$ .venv/bin/python -m pytest -q -p no:randomly --junitxml=.../w69-full.xml
```

`grep -o '<testsuite[^>]*' w69-full.xml`:

```
<testsuite name="pytest" errors="0" failures="0" skipped="9" tests="4511" time="173.120" ...>
```

**4511 tests, 0 failures, 0 errors, 9 skipped.** Full suite ran to completion
(the author's own report says their run did NOT complete — mine did, in ~173s).

## 4. Mutation-proving the added test

Added test: `tests/test_lab_schedule_docstring_claimed_one_book_per_instant.py::test_lab_schedule_docstring_claimed_one_book_per_instant_and_side`.

Procedure: edited `src/tbot/research/lab_schedule.py` in place, replacing the
fixed paragraph with the **original, defective** text ("no two scheduled books
may share an entry minute *and* a side, because two books buying the same
side at the same instant with the same gates are one trade written down
twice." — i.e. the pre-fix wording, byte for byte from `git show` above), ran
the test alone, then restored with `git checkout -- src/tbot/research/lab_schedule.py`
and re-ran to confirm green.

Defect reinstated → test result:

```
FAILED tests/test_lab_schedule_docstring_claimed_one_book_per_instant.py::test_lab_schedule_docstring_claimed_one_book_per_instant_and_side
AssertionError: lab_schedule's docstring claims one book per instant and side,
but the roster puts 3 books on one instant
```

Fix restored (`git checkout --`) → test result: `1 passed`.

**Verdict: genuinely guards.** 1 test added, 1 test mutation-proven, 0 decorative.

(The test's first assertion — `assert 1 < busiest <= MAX_SCHEDULED_PER_INSTANT`,
computed from `SCHEDULED_BOOKS` in `lab.py`, not from the docstring text — also
means the test is not purely a string-match on the docstring; it independently
re-derives that the roster really does put 3 books on one (minute, side) before
checking the prose. That guards against the docstring being "fixed" by simply
deleting the sentence without checking it against the roster.)

## 5. Call path — is the fixed text reachable from anything that runs?

```
tbot.app:main → build() → ... imports tbot.research.lab.StrategyLab
tbot.app: `from tbot.research.lab import StrategyLab` (line 127)
tbot.app: `self._run_lab(at)` called every cycle from the trading loop (line 1133)
tbot.research.lab: `from tbot.research.lab_schedule import ScheduledEntry` (line 140)
```

`lab.py` imports exactly one symbol from `lab_schedule.py` at runtime:
`ScheduledEntry`, a frozen dataclass used to declare the scheduled books'
(minute, side, window). Nothing in the call path — `app.py`, `lab.py`,
`_run_lab`, `StrategyLab.build`, `assess_readiness` — reads
`lab_schedule.__doc__` or does anything with the module's docstring text.
`grep -rn "lab_schedule" src/` shows only three other references, all in
*other* docstrings/comments pointing a human reader at `lab_schedule` for
context, not runtime reads.

`MAX_SCHEDULED_PER_INSTANT` itself (`lab.py:1171`, value `3`) is also never
read by any validation/assertion in the source tree — it is a documented
constant, not an enforced one (confirmed by grep; the only other appearance is
a cross-reference in a docstring). So neither before nor after this commit
does any code path branch on the text that changed. This matches the commit's
own "writer: none at runtime; the text is static" claim, and I confirmed it by
tracing rather than by reading that claim.

**Conclusion: this fix cannot degrade the app.** There is no code path for it
to degrade — it changes a comment that nothing evaluates. Requirement zero
("nothing may degrade the app") is trivially satisfied because there is no
guard here that could refuse a legitimate trade; the "regression" in section 4
is the whole risk surface, and it is proven both ways.

## 6. Ledger replay (`rebuild_portfolio` then `build()`)

Copied the live ledger **once**, read-only source, into the worktree:

```
cp ~/.trading-bot/tbot.sqlite3 ./w69_ledger_replay_copy.sqlite3   # source opened ro by cp
```

(the source file itself was never opened for write — `cp` reads it read-only;
the copy, which is mine, is what gets touched.)

Ran, from a script under the scratchpad:

1. `tbot.storage.db.connect` + `migrate` on the copy, then
   `tbot.storage.trades.rebuild_portfolio(conn, 100000.0)` directly — this is
   the exact call `app.build()` makes at boot (`app.py:4947`).
   → `rebuild_portfolio OK: cash=99934.51 open_positions=0`, no exception.

2. `tbot.app.build(env={"TBOT_SQLITE_PATH": <copy>, "TBOT_DATA_DIR": <temp
   dir>, "TBOT_PROFILE": "paper"})` — the full boot path, no live credentials
   in the environment so no venue adapter can arm and no Webull call can be
   made.
   → Logged the known, expected boot sequence for this ledger: 50 fills
   replayed from the ledger, 3 cross-venue fills correctly skipped and
   reported as ONE summary ERROR line (the WB-3/W6-4 guard behavior from
   `test_replay_survives_a_cross_venue_close.py`, confirmed still working),
   the desk correctly HALTED AT BOOT because the ledger shows real webull
   fills and no venue was armed in this replay's environment (expected —
   this is the safety guard doing its job, not a fault of the ledger or of
   this fix), then `build() OK: Application` — **`build()` returned an
   `Application` object without raising.**

Both replay stages completed: **ok**.

Deleted the copy immediately after:

```
rm -f w69_ledger_replay_copy.sqlite3
```

Confirmed gone (`ls` → "No such file or directory") and confirmed
`git status --porcelain --ignored` shows nothing for it afterward.

## 7. Working tree hygiene

`git status --porcelain` (tracked files) is empty; `git status --porcelain
--ignored` shows only pre-existing `__pycache__`/`.pytest_cache`/`.ruff_cache`
directories, nothing from this verification session. No `.env` or plist
touched. The live launchd bot (`ai.wybe.tbot`, port 8787) was never
restarted, stopped, or queried in a way that could act on it — only a
read-only file copy and a purely local `build()` construction in a throwaway
temp data dir with no venue credentials in its environment. No order was
placed, previewed, cancelled or amended at Webull.

## 8. Verdict

- ruff: clean.
- Full suite: 4511 tests, 0 failures, 0 errors, 9 skipped — ran to completion
  (the author's own run did not).
- Added test: 1/1 mutation-proven to genuinely guard (fails with the defect
  reinstated, passes with the fix restored). 0 decorative tests.
- Call path traced: the changed text is a module docstring reachable from no
  runtime code path in `tbot.app:main → build → StrategyLab → lab_schedule`;
  only `ScheduledEntry` is imported at runtime. Requirement zero holds because
  there is no guard here that could refuse a legitimate trade — there is no
  code path at all.
- Ledger replay: `rebuild_portfolio` then `build()` both completed without
  raising against a one-time read-only copy of the live ledger, which has
  since been deleted.

**safe_to_merge = true.**
