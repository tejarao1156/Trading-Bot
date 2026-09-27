# Independent verification: fix group W3-3

Commit under review: `fc98bb6` ("Clear W3-3 review findings: suite is green;
rewrite decorative month-out test"), the head of a two-commit chain —
`b81aad9` ("Fix W3-3: compare implied and realised volatility on one clock;
pin the CHEAP factor") followed by `fc98bb6`, which only edits
`tests/test_implied_and_realised_are_compared_on_one_clock.py` (19+/3-) in
response to a prior reviewer's findings. Base for the group:
`bdfe5db` (merge base of `fc98bb6` with `base_tsla`). Checked out with
`git checkout --detach fc98bb6` in my own worktree; nothing else touched.

Claims fixed: survivors[2] and survivors[7] of
`docs/audit/BLIND-RUN-BCD-W3.json` (read from the main checkout, untracked
there, not from this worktree). Survivor 2: `VolReading.premium` subtracted a
calendar-clock implied volatility from a 252-session-clock realised
volatility (unit mismatch; RICH on a 0-DTE priced at exactly realised,
CHEAP across a weekend). Survivor 7: the CHEAP multiplier (1.10) was retyped
in `web/buystate.py` and `compute/marketview.py` instead of imported, with no
test pinning it. Both descriptions match what the diff actually does.

## 1. ruff and full suite

`ruff check src tests scripts` (the group's stated scope): **All checks
passed.** `ruff check .` (whole repo, for comparison): 33 pre-existing
findings, all in `test_selfcheck.py` at the repo root — which sits outside
`src tests scripts`, so both the commit's claim ("33 pre-existing findings
... out of scope for W3-3") and its narrower ruff invocation check out;
nothing in the group's own files is flagged either way.

Full suite, `.venv/bin/python -m pytest -q -p no:randomly --junitxml=...`:
ran once, parsed the junit XML (not the summary line) with
`xml.etree.ElementTree`:

```
tests=4522 failures=0 errors=0 skipped=9
```

Matches the commit message's own numbers exactly (4522/0/0, 9 skipped).

## 2. Mutation-proving every test the group added

12 new/rewritten tests across `tests/test_implied_and_realised_are_compared_on_one_clock.py`
(11, new file) and `tests/test_volatility.py` (1, appended). I did not trust
the commit's own mutation log — I reinstated each defect myself, in the
actual source, reran the relevant test file, confirmed the expected tests
failed, then restored the file from a pre-mutation copy and diffed it back
to identical before moving to the next mutation.

- **Mutation 1 — `clock=session_clock(stamp, e)` → `clock=1.0`** (the
  broadest form of the survivor-2 defect: no session-clock conversion at
  all). Killed 6: `test_a_zero_dte_priced_at_realised_per_session_variance_does_not_read_rich`,
  `test_a_weekend_spanning_contract_does_not_read_cheap_on_calendar_time`,
  `test_the_session_clock_never_manufactures_a_cheap_verdict`,
  `test_a_month_out_verdict_barely_moves`,
  `test_a_snapshot_whose_clock_cannot_be_read_is_unknown_not_a_raise`,
  `test_the_clock_is_the_ratio_of_the_two_year_fractions`. Matches the
  commit's own list of 6 for this mutant.
  Also independently confirmed the reviewer's finding the commit describes:
  `test_a_genuinely_rich_zero_dte_still_pays_the_penalty` and
  `test_a_genuinely_cheap_contract_on_both_clocks_still_reads_cheap` still
  **pass** under this same mutant — as the commit says they should, being
  requirement-zero guards ("CHEAP must hold on both clocks") rather than
  regression proofs of the clock fix.
- **Mutation 2 — `premium` reverted to subtract `self.paid` (calendar clock)
  instead of `self.paid_on_session_clock`.** Killed 5:
  `test_a_zero_dte_priced_at_realised_per_session_variance_does_not_read_rich`,
  `test_a_weekend_spanning_contract_does_not_read_cheap_on_calendar_time`,
  `test_the_session_clock_never_manufactures_a_cheap_verdict`,
  `test_a_snapshot_whose_clock_cannot_be_read_is_unknown_not_a_raise`,
  `test_the_clock_is_the_ratio_of_the_two_year_fractions`. Matches the
  commit's claim exactly (5, not the month-out test).
- **Mutation 3 — `sessions_to_expiry`'s in-session term reverted to drop the
  `(1 - OVERNIGHT_SHARE)` intraday scaling.** Killed 4:
  `test_a_zero_dte_priced_at_realised_per_session_variance_does_not_read_rich`,
  `test_a_genuinely_rich_zero_dte_still_pays_the_penalty`,
  `test_sessions_to_expiry_counts_only_what_is_left_of_today`, **and**
  `test_sessions_to_expiry_reads_holidays_and_half_days_from_the_calendar`
  (its Labor Day assertion carries the same intraday-scaled term, so it is
  sensitive to this mutant too). The commit's own log names only the first
  3 for this mutant and attributes the fourth to mutation 4 alone; my run
  shows it is sensitive to both. That is a finer-grained mutation log than
  the commit gives, not a problem — the test still genuinely guards, it
  simply guards more than the commit credited it for.
- **Mutation 4 — `_whole_sessions_after` reverted to count every calendar
  day, ignoring the exchange calendar.** Killed 3:
  `test_a_weekend_spanning_contract_does_not_read_cheap_on_calendar_time`,
  `test_a_month_out_verdict_barely_moves`,
  `test_sessions_to_expiry_reads_holidays_and_half_days_from_the_calendar`.
  Matches the commit's claim exactly.
- **Mutation 5 — `web/buystate.VOLATILITY_CEILING` retyped to a literal
  `1.1`** (the survivor-7 defect). Killed 1:
  `test_the_cheap_factor_is_pinned_and_nothing_retypes_it` (its token-scan
  over `buystate.py`/`marketview.py` source text for a bare `1.1` literal
  catches exactly this). Matches the commit's claim.
- **Mutation 6 (not in the commit's log; I added it) — drop the floor,
  `return max(total, floor)` → `return total`.** Killed
  `test_sessions_to_expiry_is_floored_and_refuses_a_naive_stamp`. This test
  was not mutation-proven in the commit's own writeup; I proved it
  independently.

Every one of the 12 added/rewritten tests kills on at least one reinstated
defect and none passed unconditionally across every mutant tried (the two
that pass on mutation 1 — `test_a_genuinely_rich_...` and
`test_a_genuinely_cheap_...` — are documented, deliberate requirement-zero
guards, not orphaned decoration; both are also killed by mutation 3, so they
are not vacuous). **No decorative test found among the 12.** All source
files were byte-for-byte restored after each mutation (`git diff --stat
fc98bb6 -- src tests` is empty at the end).

## 3. Call path from `tbot.app:main` to the fixed code

`main()` builds `Application` via `build()`, which wires
`propose=_make_proposer(config, dashboard, drive_log, desk_fires=desk_fires)`
into `Engine(...)` (`app.py:4994`). `Engine.tick` calls `self.propose(snapshot,
clusters, result)` inside a `try/except Exception` (`engine.py:1303-1307`) —
so even if the volatility path threw, the cycle would not raise; it already
did not throw during my runs.

Inside the `propose` closure (`app.py:3364` `_make_proposer.propose`),
`view = build_view(...)` (`app.py:2219`) calls
`marketview.build_view` (`marketview.py:756`), which calls
`vols = assess_volatility(snapshot, asof, daily_closes=daily_closes)`
(`marketview.py:845`) — the fixed function, now populating
`VolReading.clock` via `session_clock(stamp, e)`
(`volatility.py:421,426`). `view.vols` then reaches, in the same `propose`
closure: `structural_reading(vols, view.chart, accuracy, ...)`
(`app.py:3457`, which reads `front.richness`/`front.buyer_factor` and now
imports `CHEAP_FACTOR` rather than retyping `1.10`,
`marketview.py:106,331`) and `apply_volatility(signals, vols,
act_threshold=act_threshold)` (`app.py:3774`, `decision.py:824` reads
`vol.buyer_factor`). `buystate.py` (`VOLATILITY_CEILING = CHEAP_FACTOR`,
imported not retyped, `buystate.py:38,52`) is the dashboard's separate reader
of the same constant, reached from `web/api.py:4674`'s own
`assess_volatility` call for display. Both consumers of the CHEAP factor
(the gate in `decision.py`/`marketview.py` and the dashboard label in
`buystate.py`) now read the one constant `volatility.CHEAP_FACTOR` —
exactly what `test_the_cheap_factor_is_pinned_and_nothing_retypes_it`
checks statically.

`engine.py:4142-4153` (`_term_structure`, feeding R10) is a second, separate
caller of `assess_volatility`, wrapped in its own `try/except Exception`,
and uses only `.implied` — unaffected by the clock fix, so it needed no new
guard.

`sessions_to_expiry` (new) is called from exactly one place,
`volatility.session_clock`, which itself checks `now is None or now.tzinfo
is None` and returns `None` **before** calling `sessions_to_expiry` or
`years_to_expiry` — so the `ValueError` both of those raise on a naive
timestamp is never reachable from `assess_volatility`; a snapshot with a
naive or missing `snapshot_ts` degrades to `clock=None` /
`premium=None` / `Richness.UNKNOWN`, never a raise. Confirmed by
`test_a_snapshot_whose_clock_cannot_be_read_is_unknown_not_a_raise`, which
I separately reproduced failing when `clock` is hardcoded (mutation 1
above), i.e. it is exercising real behaviour, not vacuously passing.

Traced every caller of `sessions_to_expiry` and `session_clock` in `src/`
(`grep -rn` over `src/tbot`): only the one call site each, both accounted
for above. No orphaned caller, no second path that bypasses the
`tzinfo`/`None` guard.

## 4. Ledger replay

Copied the live ledger **once**, read-only at the source
(`sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True)`,
`.backup()` into a scratch file under `/tmp`; the live file was never opened
for writing and never touched with a plain `cp` while it might be
WAL-active). Confirmed first that no `WEBULL`-named variable is present in
this shell's environment and that this worktree has no real `.env` (only
`.env.example`), and read `load_dotenv`'s implementation
(`storage/postgres.py:392-411`): cwd-relative only, existing environment
variables win, so it could not have pulled in real credentials even if one
existed. Ran with `TBOT_DATA_DIR` / `TBOT_SQLITE_PATH` pointed at the
scratch copy and `TBOT_DRY_RUN=1`, and confirmed from `config.py`
(`ENV_OVERRIDES = {f"TBOT_{key.upper()}": key for key in DEFAULTS}`,
`load_config`'s `source = os.environ if env is None else env`) that passing
an explicit `env=` dict to `build()` means only those three variables are
read — `cfg["sqlite_path"]` resolved to the scratch file, not
`~/.trading-bot/tbot.sqlite3`, which I verified holds before trusting the
run.

- **Step 1, `rebuild_portfolio` directly** (lenient default read,
  `starting_cash=500.0`): no raise. `cash=457.75, open_positions=14`, with
  one `ERROR`-level log for 3 cross-venue fills refused (same 2026-09-22
  Webull-held-lots history every prior verifier on this repo has reported).
- **Step 2, `build()`** (the real boot path, `_read_ledger_at_boot` →
  `load_fills(conn, strict=True)`, which is stricter than Step 1's lenient
  default and so legitimately produces a different fill count/position
  count from the same static file — not a bug, a documented boot-vs-replay
  difference): no raise. Logged "replayed 46 fills from the ledger: cash
  $957.75, 0 open", the same 3-cross-venue-fill refusal, then "DESK HALTED
  AT BOOT ... no venue adapter here can retake the check ... set
  TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK=1" — the defined degraded mode
  documented at `storage/trades.py:662` and exercised the same way by the
  W1-6 verifier's report on an earlier point of this same ledger. `build()`
  returned a live `Application` object; nothing raised, nothing hung.
- **Result: ok.** Both the direct replay and the full `build()` boot
  completed without exception, on the actual checked-out code (so
  `assess_volatility`/`marketview`/`volatility`/`timeto`'s import graph was
  exercised — no top-level or import-time error from the new module-level
  constants `OVERNIGHT_SHARE`/`CHEAP_FACTOR`/`RICH_FLOOR` or the new
  functions). `build()` itself never calls `assess_volatility` (it only
  assembles the `Application`; a cycle would, and that path is covered in
  §3), so this replay is a boot-safety check, not a functional exercise of
  the clock fix — the functional exercise is the 12 mutation-proven tests
  in §2.
- Scratch ledger copy and scratch data dir deleted immediately after
  (`rm -rf /tmp/verify_w33_datadir ...`); confirmed gone.

## 5. Safety compliance

- Never opened the live ledger except via the one `mode=ro` URI backup;
  copy and scratch data dir deleted before finishing this report.
- No `.env` edits, no plist edits, no interaction with the running
  `ai.wybe.tbot` launchd service (no restart, stop, reconfigure; the one
  `curl` I ran earlier was a read-only `GET /api/health`).
- No order placed, previewed, cancelled or amended anywhere. `build()`'s
  replay never constructed a live `WebullBroker` — no credentials in the
  environment, no real `.env` in this worktree, `TBOT_DRY_RUN=1`, and the
  ledger it saw described Webull-held lots with no venue armed, which is
  exactly the condition that halts the desk rather than trading it.
- Did not merge, rebase, push, or move any branch other than this
  worktree's own detached HEAD.
- Repo left clean: `git status --porcelain --ignored` at the end shows only
  the standard gitignored `__pycache__`/`.pytest_cache`/`.ruff_cache`
  directories; `git diff --stat fc98bb6 -- src tests` is empty, confirming
  every mutation was fully restored.

## Summary

- ruff (`src tests scripts`): clean. Whole-repo ruff: 33 pre-existing
  findings, all outside the group's files and outside `src tests scripts`,
  matching the commit's own accounting.
- Full suite: 4522 tests, 0 failures, 0 errors, 9 skipped (junit XML,
  parsed programmatically) — matches the commit's claimed numbers exactly.
- 12/12 added or rewritten tests are mutation-proven against the actual
  reinstated defects (6 distinct mutations tried, including one — the
  floor guard — the commit itself did not mutation-test). Zero decorative
  tests found.
- Call path traced end to end: `main` → `Engine.tick` (never raises,
  wrapped) → `propose` → `build_view` → `assess_volatility` →
  `structural_reading` / `apply_volatility` → `buyer_factor`/`richness`
  reach the live decision; `buystate.py`'s dashboard copy reads the same
  `CHEAP_FACTOR` constant. `sessions_to_expiry`'s naive-timestamp raise is
  provably unreachable from any live caller.
- Ledger replay: `rebuild_portfolio` and `build()` both completed with no
  traceback against a real, once-copied, read-only-sourced live ledger; the
  boot path's cross-venue/degraded-mode guard fired exactly as documented,
  not a new failure.

**safe_to_merge: true.**
