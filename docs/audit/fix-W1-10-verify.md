# Independent verification: fix group W1-10

**Verifier role**: independent, did not author the fix. Ran the code; did not
trust the author's report.

**Commit under test**: `10d8d82` "Test account_snapshot buying_power and the
Eastern day's friction". Checked out via `git checkout --detach 10d8d82` in an
isolated worktree.

**Target**: `docs/audit/BLIND-RUN-BCD-W1.json` `survivors[31]` (app-1 #13):
"No test asserts the buying_power column, and friction_spent_today is only
checked as 0.0 on a flat book," `src/tbot/app.py:1552 (buying_power=
book.float_equity(marks))` and `1560 (friction_spent_today=
book.friction_spent(market_date(now)))`. `defect_class: decorative-test`.

**Shape of the fix**: no production code changes (`git show 10d8d82 --stat`
shows exactly one file, `tests/test_blind_w1_s31.py`, +99 lines new file; the
writer, `Application._record_account` in `src/tbot/app.py`, is byte-identical
to `base_tsla`). The auditor's original finding was that the existing suite
could not tell `buying_power=book.float_equity(marks)` (the correct,
reserve-excluded number) from `buying_power=book.equity(marks)` (wrong, since
every existing fixture had zero swept reserve, where the two are equal), and
could not tell the correct Eastern-day friction from `0.0` or from a UTC-keyed
friction (every existing fixture recorded at a UTC-and-Eastern-agreeing hour
on a flat book). The new test books a real position (2 bought, 1 sold, $200
realised gain swept into a $198.70 reserve, one contract still open, $15 of
spread) and records at 21:34 ET / already-tomorrow UTC, so the three quantities
the mutations would corrupt are all non-degenerate, and asserts hand-computed
expected values read back through `account_curve` (the actual reader).

## 1. ruff and full suite

`ruff check src tests scripts` at `10d8d82`: **clean**, no findings.

Full suite via `--junitxml=/tmp/w110_junit.xml` (`pytest -q -p no:randomly`).
This machine was running a large number of concurrent `pytest` processes from
other agents' parallel worktrees throughout (same contention the W1-6
verification log documents); my own process was stopped by job control
shortly after starting in the background and required `kill -CONT` to resume,
then ran steadily.

**Result: 4511 tests, 0 failures, 0 errors, 9 skipped**, 933.17s wall time
(junitxml `<testsuite tests="4511" errors="0" failures="0" skipped="9"
time="933.170">`), counted from the XML, not from a summary line. Zero
`<failure>`/`<error>` elements on any `<testcase>` (verified
programmatically, not by reading pytest's own printed tally). The new test,
`tests.test_blind_w1_s31::test_account_snapshot_buying_power_was_written_as_equity_and_friction_as_zero_or_utc_keyed`,
is present in the XML with neither `<failure>` nor `<error>`. This matches
the commit message's own claimed number (4511/0/0/9) exactly, on an
independent run.

One operational note for whoever reads this: my background process was
stopped by job control (`STAT` showed `TN`, no CPU progress) a few minutes
into the run and needed `kill -CONT <pid>` to resume; after that it ran to
completion normally and produced the numbers above. This looked like a
shell/job-control artifact of running a long piped command in the
background under this harness, not anything related to the fix.

## 2. Mutation-testing the one test the fix added

`tests/test_blind_w1_s31.py` has exactly one test function,
`test_account_snapshot_buying_power_was_written_as_equity_and_friction_as_zero_or_utc_keyed`.
I reinstated each of the three mutations named in the commit message directly
in `src/tbot/app.py`'s `_record_account`, ran the new test file alone, recorded
the result, then restored with `Edit` back to the exact original text —
confirmed after every restore with `git diff --stat` (empty).

| # | mutation | expected (commit's claim) | observed |
|---|---|---|---|
| 1 | `buying_power=book.float_equity(marks)` → `buying_power=book.equity(marks)` | fails, `1273.70 != 1075.00` | **matched** — `AssertionError: buying_power must be float_equity -- equity less the swept reserve -- not equity`, `1273.6999999999998 == 1075.0 ± 0.001075` failed |
| 2 | `friction_spent_today=book.friction_spent(market_date(now))` → `friction_spent_today=0.0` | fails, `0.0 != 15.0` | **matched** — `0.0 == 15.0 ± 1.5e-05` failed |
| 3 | `friction_spent_today=book.friction_spent(market_date(now))` → `friction_spent_today=book.friction_spent(now.date())` (UTC-keyed) | fails, `0.0 != 15.0` | **matched** — same assertion failed, `0.0 == 15.0 ± 1.5e-05` (at 21:34 ET / already-tomorrow UTC, the UTC-keyed lookup finds nothing) |

After the third mutation was restored, reran the test alone: **passes clean**
against the real, unmutated writer (`git diff --stat` empty beforehand).
**Verdict: the one test added is genuinely mutation-proven against all three
mechanisms the commit claims to guard; 0 decorative.**

## 3. Call path: `tbot.app:main` → the fixed code

- `tbot.app:main` (`app.py:5071`) → `build()` (`app.py:5215`) builds an
  `Application`; `--once` → `app.run_once()` (`app.py:5250`); `--serve` →
  `_serve(app, ...)` (`app.py:5253`) → `app.run(max_cycles)` →
  `results.append(self.run_once())` (`app.py:1307`).
- `Application.run_once()` (`app.py:998`) calls
  `self._record_observability(at)` at **`app.py:1119`**, after `tick` has
  returned.
- `_record_observability` (`app.py:1480`) calls `self._record_account(now)`
  at **`app.py:1530`**, wrapped in `try/except Exception:
  log.exception("account snapshot not recorded; cycle unaffected")` — a
  failure here cannot raise out of the cycle.
- `_record_account` (`app.py:1534`) computes `book =
  self.engine.portfolio.book`, marks only when positions are open, refuses to
  write (`return False`) if any held position is unpriceable, and otherwise
  calls `record_account_snapshot(...)` (`app.py:1587`, `storage/trades.py:506`)
  with `buying_power=book.float_equity(marks)` (`app.py:1598`) and
  `friction_spent_today=book.friction_spent(market_date(now))`
  (`app.py:1604`) — the two lines the survivor named.
- Writer's storage: `record_account_snapshot` (`storage/trades.py:506`)
  upserts `ON CONFLICT(as_of) DO UPDATE`, keyed on `as_of=cycle_bucket(now)`
  passed in — idempotent on a deterministic natural key, a replayed cycle
  rewrites its row rather than appending.
- Reader: `storage.trades.account_curve` (`storage/trades.py:547`), called
  from `tbot --status` (`app.py:5517`). Read confirms it prints `equity`,
  `cash`, `unrealized_pnl` and `friction_spent_today` from the last row
  (`app.py:5520-5524`); **`buying_power` itself is stored and returned by
  `account_curve` but is not one of the fields this specific print statement
  formats.** It is still copied to the Postgres mirror as a full-row mirror
  of `account_snapshot` (confirmed by `schema.sql:356` declaring the column
  `NOT NULL` and the mirror copying the whole table — no separate
  per-column projection found). This gap in the CLI's own print statement
  predates this commit (`git diff base_tsla..10d8d82 -- src/tbot` is empty,
  confirmed below) and is not something this fix introduces, worsens, or
  claims to close; the survivor's concern was that a wrong *value* could be
  written and nothing would catch it, which the new test now does, on the
  value `account_curve` actually returns. Flagging it here as an observation
  only, not a blocker for this diff.
- `git diff base_tsla..10d8d82 -- src/tbot`: **empty.** No production code
  changed by this commit; the writer at `app.py:1534-1607` is byte-identical
  to `base_tsla`. No new `raise` anywhere in this diff, so nothing new to
  trace into `rebuild_portfolio` or any boot/replay path from this diff
  itself — checked anyway in section 4, since the writer this test now
  guards is itself upstream of every cycle after a restart.

## 4. Ledger replay

Copied the live ledger **once**, read-only at the source
(`sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True)`,
`.backup()` into `.verify_tmp/tbot.sqlite3` inside this worktree — never
opened the live file for writing, never plain-`cp`'d it). Ran against the
copy with `TBOT_DATA_DIR` pointed at that scratch dir and
`TBOT_DRY_RUN=true`; no `WEBULL`-named variable was present in my shell
environment and this worktree carries no real `.env` (only `.env.example`),
so no live credentials could have been picked up.

- **Step 1, `rebuild_portfolio` directly**: no raise. `cash=1957.75,
  reserve=110.03, open_positions=0`. Logged (expected — matches the exact
  near-miss this task's brief warned about, and the catch this repository
  added for it): "replay skipped 3 cross-venue fill(s)... refused a fill of
  -1/-2/-3 ... reported by simulator against a position held at webull...
  reconcile by hand." This is the caught `VenueMismatch`-style path inside
  `rebuild_portfolio`, not a raised exception.
- **Step 2, `build()`**: no raise. `cash=957.75, reserve=110.03,
  open_positions=0`. `build()` correctly detected the ledger describes real
  Webull-held lots with no venue adapter armed in this environment, and
  halted the desk into its defined degraded mode ("DESK HALTED AT BOOT...
  Restart with the venue armed... or set
  TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK=1") rather than raising or letting a
  simulator silently trade over a real book.
- **Result: ok.** Both the direct replay and the full boot path completed
  without a Python exception; the degraded-mode halt fired as designed. The
  `.verify_tmp` scratch directory (and the ledger copy inside it) was
  deleted immediately after with `rm -rf`, confirmed gone, and
  `git status --porcelain --ignored` afterwards showed only the standard
  ignored cache directories (`.pytest_cache`, `.ruff_cache`, `__pycache__`),
  no tracked changes, no stray files.

This step is only indirectly about the diff under test (which changed no
production code), but it is directly relevant to the writer this test now
guards: `_record_account` reads `self.engine.portfolio.book`, and
`Portfolio` is exactly what `rebuild_portfolio` reconstructs at boot from the
ledger this test's fixtures stand in for. Confirming that reconstruction
still boots cleanly on the real ledger is part of confirming nothing about
this change (or anything else at this commit) has regressed the boot path
the brief specifically warned about.

## 5. Safety compliance

- Never restarted, stopped or reconfigured `ai.wybe.tbot`; no curl to it was
  needed for this verification.
- Live ledger opened only via `mode=ro` URI for the one `.backup()` copy;
  copy and its containing scratch directory deleted before finishing.
- No `.env` or plist edited.
- No order placed, previewed, cancelled or amended anywhere — the replay
  never constructed a live `WebullBroker` (no credentials in environment, no
  real `.env` in this worktree).
- Repo left clean: `git status --porcelain --ignored` at the end shows only
  the standard ignored `__pycache__`/`.pytest_cache`/`.ruff_cache`
  directories, no tracked-file changes, no stray files.
- Did not merge, rebase onto `base_tsla`, push, or move any branch other than
  this worktree's own detached HEAD.

## Verdict

- ruff: clean.
- Full suite: 4511 tests, 0 failures, 0 errors, 9 skipped (counted from
  `--junitxml`, not a summary line), matching the commit's own claim.
- The one test the fix added is mutation-proven against all three mechanisms
  named in the commit message (`buying_power` written as `equity`,
  `friction_spent_today` written as `0.0`, `friction_spent_today` keyed by
  the UTC date); 0 decorative.
- Call path traced end to end, `main` to the writer to the storage upsert to
  the reader; one pre-existing, out-of-scope observation noted (`buying_power`
  is stored and returned by `account_curve` but not printed by the specific
  `tbot --status` print statement — predates this commit, not touched by it).
- No production code changed by this diff (`git diff base_tsla..10d8d82 --
  src/tbot` empty); no new `raise`.
- Ledger replay (`rebuild_portfolio` then `build()`) against a real,
  once-copied, read-only-sourced live ledger: both completed without
  exception, correct degraded-mode halt observed (ledger records real
  Webull-held history; no venue adapter armed in this verification
  environment).

**safe_to_merge: true.**
