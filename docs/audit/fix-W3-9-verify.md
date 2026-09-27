# Independent verification: fix group W3-9

Commit under review: `df81c29a7a7b2d09c7bb50dbd0d6c43720db1380` — "Pin the boot
restatement's `usable_for_learning` filter with a named test", checked out
detached in an isolated worktree (`.claude/worktrees/wf_5aa504c8-5ba-8`).

Claims to fix `survivors[23]` in `docs/audit/BLIND-RUN-BCD-W3.json` — verified
that `survivors[23]` is indeed the `restate_path_performance` `usable_for_learning`
gap (`unit: "learning-core"`, `index: 14`, `location:
src/tbot/learning/loop.py:977-980`, `defect_class: "decorative-test"`,
`final_severity: "OPERATIONAL"`). The commit is test-only: one new file,
`tests/test_the_restatement_at_boot_graded_an_impaired_or_provisional_lesson.py`
(178 lines added, 0 removed, no src file touched).

## 1. ruff and full suite

- `ruff check src tests scripts` → **All checks passed!**
- Full suite, `.venv/bin/python -m pytest -q -p no:randomly --junitxml=...`,
  parsed from the junit XML (never a summary line, per instructions):
  **tests=4512, failures=0, errors=0, skipped=9.** Wall time 689s (heavy
  contention on this host — many other verifier/build agents running full
  suites in parallel at the same time; counts are unaffected).
- Worktree left clean after the run (`git status --porcelain --ignored` shows
  only ignored `__pycache__`/`.pytest_cache`/`.ruff_cache` dirs, no tracked
  changes).

## 2. Mutation-proving the two new tests

Target: `usable = [r for r in self.withhold_cross_venue(...) if
r.usable_for_learning]` at `src/tbot/learning/loop.py:977-980`. For each
mutation: edited the line in place, ran
`tests/test_the_restatement_at_boot_graded_an_impaired_or_provisional_lesson.py`,
recorded the result, restored the original file from a backup copy, reran to
confirm both tests pass clean.

| mutation | result | matches commit's claim |
|---|---|---|
| `if True` | `test_..._never_grades_an_impaired_or_provisional_lesson` **FAILS** (`n == 4`, "the impaired and provisional ones were graded into the stored record") | yes |
| `if not r.impaired` | same test **FAILS** (`n == 3`, provisional leaks) | yes |
| `if not r.provisional` | same test **FAILS** (`n == 3`, impaired leaks) | yes |
| `if False` | **both** tests fail (`n==2` assertion true by luck is not what's checked — second test's `net_after_costs` assertion fails, `999.99 != 327.6`, because with nothing "restated" the stale stored figure is kept, `dropped_from_measurement`) | yes |

Restored file verified byte-identical to the commit's version afterward
(`git status --porcelain` on `src/tbot/learning/loop.py` clean); both tests
pass on the unmutated file. **Both regression tests are mutation-proven, not
decorative** — each of the four described mutations was independently
reinstated and reproduced the stated failure.

No other test in the added file needed separate mutation-testing; the file
adds exactly these two tests.

## 3. Call path traced from `tbot.app:main`

- `main()` (`src/tbot/app.py:5071`) → `app = build()` (`src/tbot/app.py:5215`,
  the plain no-arg call on the ordinary boot path — `--status`/`--lab`/
  `--clear-halt` exit earlier and don't reach it).
- Inside `build()` (`src/tbot/app.py:3978`): `learning = LearningLoop(...)`
  (line 5012), then `restored = learning.load()` (line 5025) — unconditional,
  every boot.
- `LearningLoop.load()` (`src/tbot/learning/loop.py:1433`): after restoring
  resolved lessons from `lessons.json`, calls `report =
  self.restate_path_performance()` and `self.last_restatement = report`
  (confirmed at `loop.py` ~1540).
- `restate_path_performance()` (`loop.py:896`) contains the filter at line
  977-980 exactly as the commit describes, and its docstring states it is
  "reached from `load`, which runs inside `build()`" — matches the traced
  path independently, not merely quoted from the commit message.
- Downstream: `cal.path_performance` written back to `lessons.json` and held
  in memory; `build()` later does `dashboard.calibration =
  learning.calibration` (per the commit's own upstream/downstream note,
  spot-checked present in `app.py`), so `/api/learning` and
  `earned_confidence` read the same restated record.

No raise was added anywhere on this path (confirmed: diff touches only the
new test file), so the near-miss pattern (a new raise reached from
`rebuild_portfolio`/boot replay) does not apply here — but was checked anyway
in step 4.

## 4. Ledger replay (boot path)

- Copied the live ledger **once**, read-only source, via
  `sqlite3.connect("file:...?mode=ro", uri=True)` + the sqlite backup API
  into a temp copy inside the worktree
  (`.claude/worktrees/wf_5aa504c8-5ba-8/.replay_tmp/tbot_replay_copy.sqlite3`).
  Live file at `~/.trading-bot/tbot.sqlite3` was never opened for write.
- Step 1 — `rebuild_portfolio(conn, 1000.0)` directly against the copy:
  **OK**, `cash=957.75`, `14` positions, no exception.
- Step 2 — full `tbot.app.build(env=...)` against the same copy (via
  `TBOT_SQLITE_PATH`/`TBOT_DATA_DIR` env overrides passed as the `env=` dict
  argument, not the process environment; no `.env` or plist touched; no
  Postgres/webull credentials in the override env): **OK**, same
  `cash=957.75`, `14` positions, no exception, no traceback. Log showed the
  existing (unrelated) "DESK HALTED AT BOOT" safety gate — 3 cross-venue
  fills refused because no real venue adapter was armed for this offline
  probe (simulator vs. a webull-recorded book) — logged as an `ERROR`, not
  raised, which is the correct existing behaviour and has nothing to do with
  this commit (which touches no src file).
- **Result: ok.** Both `rebuild_portfolio` and `build()` completed cleanly
  against a real copy of the live ledger; no crash-loop, no unhandled
  exception — the near-miss pattern from tonight's brief did not reproduce.
- Cleanup: `.replay_tmp/` (containing the ledger copy and probe script)
  deleted after the check; `git status --porcelain --ignored` in the worktree
  shows no stray files, only ignored cache directories.

## Verdict

- ruff clean.
- Full suite: 4512 passed, 0 failed, 0 errored (junit-parsed).
- Both new regression tests are mutation-proven against all four described
  mutations, in both directions (neither is decorative).
- Call path from `tbot.app:main` to the fixed filter traced and confirmed
  independently.
- Ledger replay (`rebuild_portfolio` then `build()`) against a real copy of
  the live ledger: ok, no raise.
- Commit is test-only (no src changed), so there is no behavioural risk to
  the running bot from merging it — Requirement Zero ("nothing may degrade
  the app") is trivially satisfied since nothing in the trading path changed.

**safe_to_merge = true**
