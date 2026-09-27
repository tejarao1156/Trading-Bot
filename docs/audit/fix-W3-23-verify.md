# Independent verification: fix group W3-23

Verifier: independent session, did not author the fix. Ran the code; did not
read `docs/audit/BLIND-RUN-BCD-W3.json`'s `triage_note`/severity opinions as
conclusions -- treated them only as pointers to what to check.

Commit under test: `8c9d7d1` ("Fix W3-23 review finding: a horizon switch no
longer refuses a learned rate forever"), on top of its own parent `d22a6f2`
("Fix W3-23: a learned rate no longer pools two horizons, and the boot-only
citation stops naming a drifted line"). Both commits' true parent is `1bc3b99`.

**Important scoping note.** `base_tsla` has moved on since this fix group's
branch point -- it is now at `1495cc8`, many merges ahead (REST-6, REST-4,
REST-8, W1-2, W1-3, ...). `git diff base_tsla..HEAD` therefore shows hundreds
of unrelated lines (features present on `base_tsla` that this old branch never
had) and is NOT the fix's diff. I isolated the real change with
`git diff 1bc3b99..8c9d7d1` (`git merge-base --is-ancestor base_tsla HEAD`
returns false, confirming `base_tsla` is not an ancestor of HEAD, and
`1bc3b99` is this branch's own true parent). The real change touches only:
  - `src/tbot/learning/learned_rate.py`
  - `src/tbot/storage/signal_reading.py`
  - `tests/test_a_five_minute_direction_rate_is_not_an_option_outcome.py`
  - `tests/test_a_learned_rate_pooled_a_five_minute_and_a_sixty_minute_claim.py` (new)

## What survivors[58, 59] actually said

Read `BLIND-RUN-BCD-W3.json` `.survivors[58]` and `[59]` (both `unit:
learning-rest`, `final_severity: COSMETIC`):

- **[58]**: `score_by_tag` grouped by tag alone, so `learned_rates` could pool
  a 5-minute and a 60-minute direction claim into one `ready` `LearnedRate`,
  while `tag_eligibility` already refused exactly that shape. Triaged
  COSMETIC only because the live store happened to hold one horizon at audit
  time -- correctly flagged as a live-data artifact, not a reason to skip the
  fix.
- **[59]**: the docstring cited `settings.load` at `app.py:3141`; the real
  call site had drifted to `app.py:3692` (then 4023 by the time this was
  fixed), and the old regression test asserted the STALE string was present,
  which is a decorative-test / self-defeating-guard shape.

Both match the commit's stated intent exactly.

## 1. ruff and full suite

```
ruff check src tests scripts   -> All checks passed!
pytest -q -p no:randomly --junitxml=...  -> testsuite tests=4567 failures=0 errors=0 skipped=9, time=173.964s
```
Matches the commit message's claimed numbers (4567/0/0/9) exactly, verified
by parsing the junit XML `<testsuite>` attributes, not a summary line.

## 2. Mutation-proving every test the commits added or rewrote

All mutations applied with `Edit`, run against the two owning test files, then
reverted with `git checkout -- <file>` and re-confirmed clean
(`git status --porcelain --ignored`, `git diff --stat`) before the next one.
Baseline (no mutation): 25/25 pass in the two files.

| Mutation | Defect reinstated | Test(s) that must fail | Result |
|---|---|---|---|
| 1 | `learned_rate.py`: `ready = n >= MIN_INDEPENDENT and len(s.horizons) == 1` -> `ready = n >= MIN_INDEPENDENT` (the original pre-d22a6f2 pooling bug) | `test_a_learned_rate_pooled_a_five_minute_and_a_sixty_minute_claim`, `test_a_horizon_switch_still_visible_in_the_recent_window_is_not_recovered_early` | **FAILED as expected** (both) |
| 2 | `signal_reading.py`: disabled the `horizon_window` recovery block (`if False and horizon_window and ...`) -- reinstates the exact defect 8c9d7d1 fixed (permanent refusal after a horizon switch) | `test_a_horizon_switch_does_not_refuse_a_tag_forever`, `test_a_stray_reading_at_a_retired_horizon_did_not_block_a_rate_forever` | **FAILED as expected** (both) |
| 3 | `learned_rate.py` docstring: restored the drifted `app.py:3141` citation | `test_the_boot_only_citation_named_a_line_that_had_drifted` | **FAILED as expected** |
| 4 | `learned_rate.py` `describe()`: removed the `if h is not None` guard, forcing `f"{h:g}"` on a possible `None` | `test_describing_a_ready_rate_with_no_horizon_raised_in_the_panel` | **FAILED as expected** (raised `TypeError`, matching the test's own name) |
| 5 | `signal_reading.py`: `score_by_tag` always returns `horizons=()` | `test_the_score_carries_the_horizons_its_counted_rows_were_graded_at` | **FAILED as expected** |
| 6 | `learned_rate.py`: flipped `len(s.horizons) == 1` to `!= 1` (a "requirement zero" probe: does a single-horizon tag that earned its rate stay ready?) | `test_a_tag_graded_at_one_horizon_is_as_ready_as_it_ever_was` | **FAILED as expected** |

8 of 8 named tests genuinely guard their named mistake: each fails when its
defect is reinstated and passes when it is restored. **Zero decorative
tests** found in this fix. Final state: `git diff --stat` empty, working tree
identical to the commit under test.

Mutation 6 in particular exercises the task's Requirement Zero explicitly: a
guard meant to refuse a two-horizon pool must not, as a side effect, refuse a
legitimate single-horizon rate that has genuinely earned readiness -- proven
in both directions (test passes clean, fails when the guard's polarity is
broken).

## 3. Call path, `tbot.app:main` to the fixed code

- `settings.load(config)` -- the citation `learned_rate.py`'s docstring now
  names by function -- is called at `src/tbot/app.py:4023`, inside `build()`
  (`def build(...)` at line 3978), confirmed by grep: it is the ONLY call site
  of `settings.load(` in `app.py`. `build()` is a distinct function from
  `main()` (line 5071); the docstring's claim ("inside `tbot.app.build`") is
  correct.
- Writer side (per-cycle): the cycle loop's grading stage calls
  `signal_reading.due_readings` / `signal_reading.resolve_reading`, which
  write `signal_reading` rows that `score_by_tag` later reads. (Unrelated to
  this fix's own diff -- confirmed present and unchanged.)
- Reader side (the actual bug's surface): `learned_rates` is called from
  exactly one production call site outside the module itself:
  `src/tbot/web/api.py:3192`, inside `_learned_block(state)` (defined at
  `api.py:3162`), called with `hypotheses_tested=10` and **no `market_date`**
  -- confirmed this is the "scans a tag's whole history every cycle" claim in
  the commit message, not an assumption. `_learned_block` is spread
  (`**_learned_block(state)`) into the dict returned by the
  `@app.get("/api/potential")` route handler (`api.py:3981`, confirmed via an
  `awk` scan for the nearest preceding `def`/`@app.get`). `static/index.html`
  references the `"learned"` key, confirming a live reader renders it
  (dashboard is read-only per CLAUDE.md section 7; this fix only changes what
  number that read-only surface reports, never what it can do). Live-checked
  with a read-only curl to the running bot:
  `curl http://127.0.0.1:8787/api/potential` returned `"learned_ready": 0`
  and per-tag rows shaped exactly like `_learned_block`'s output (e.g.
  `{"tag": "macd_cross", "independent": 17, ..., "text": "learning — 17 of
  30"}`), confirming the endpoint is live and wired, not dead code.
- `tag_eligibility` (the other consumer of `score_by_tag`'s `horizons`) has
  **no production caller** in `src/tbot/` -- only test callers. This is
  consistent with (not contradicted by) `TAG_ELIGIBILITY_KEY`'s own docstring,
  which already states plainly that the gate is OFF, takes effect at boot
  only, and "today it cannot be set at all" (the key is not in
  `tbot.config.DEFAULTS`). That is documented, pre-existing, out-of-scope
  state -- not something this fix introduced or represented as wired in.

## 4. Ledger replay (`rebuild_portfolio`, then `build()`)

Copied the live ledger **once**, via a read-only SQLite connection
(`sqlite3.connect('file:...?mode=ro', uri=True)`) as the source of a
`.backup()` into a scratch copy under my session scratchpad (never opened the
live file in any other mode). Ran, with `cwd` = worktree root (which has no
real `.env`, only `.env.example`, so `tbot.app`'s relative-path
`load_dotenv()` cannot load live credentials) and a confirmed-clean shell
environment (`env | grep -i "WEBULL\|TBOT_"` -> 0 matches, so
`_WEBULL_ARMED_AT_START`, read once at module import from raw `os.environ`
before any `.env` merge, is `False`):

```
STEP 1: rebuild_portfolio standalone
  load_fills: 50 fills read
  rebuild_portfolio OK: cash=854.6925341999998 open_lots=0

STEP 2: tbot.app.build() -- full boot path (calls rebuild_portfolio internally too)
  build() OK: Application constructed
  broker=StrandedBookBroker
  close() OK

RESULT: ok
```

No traceback in either step. `build()` correctly resolved to
`StrandedBookBroker` (not a live venue, not a bare `SimulatedBroker`) because
the replayed ledger's real production state has an open lot
(`TSLA260928C00395000 x1`) recorded at `webull` with no venue adapter armed in
this process -- exactly the desk-halt behaviour CLAUDE.md and `_desk_broker`'s
own docstring describe, and it is pre-existing live account state, not
something this fix touched. Also observed (and unrelated to W3-23): 3
cross-venue fills the replay refuses to absorb into the book, logged as an
ERROR needing manual reconciliation -- pre-existing ledger content, out of
this fix's scope, noted here only because the task asked me to report ok or
failed, not to silently drop what boot logging says.

Deleted the copy and its scratch data dir immediately after
(`rm -rf .../ledger_replay`), confirmed removed
(`find ... -iname "*replay*"` shows no `.sqlite3` under my session's
scratchpad afterward), and confirmed via a final read-only
`curl http://127.0.0.1:8787/api/status` that the live bot (`running: true`,
`cycles: 200`, heartbeat ~15s old) was never touched.

## Worktree hygiene

`git status --porcelain --ignored` after every mutation-revert and at the end
shows nothing outside standard `__pycache__`/`.pytest_cache`/`.ruff_cache`
directories. No file was left uncommitted or unrestored.

## Verdict

- ruff: clean.
- Full suite: 4567 tests, 0 failures, 0 errors, 9 skipped.
- All 8 tests the fix commits added or rewrote are mutation-proven genuine
  guards (fail when their named defect is reinstated, pass when restored).
  Zero decorative tests.
- Call path from `tbot.app:main`/`build` to the fixed code traced and
  confirmed live and wired (the dashboard's `/api/potential` -> `_learned_block`
  -> `learned_rates` -> `score_by_tag` path; live-curl-confirmed).
- Ledger replay (`rebuild_portfolio` standalone, then full `tbot.app.build()`)
  against a real copy of the production ledger: **ok**, no raise, in either
  step.
- No safety rule violated: no order was placed/cancelled/amended/previewed at
  Webull, the live ledger was opened only `mode=ro` and copied exactly once
  then deleted, `.env` was never read (real credentials never entered this
  process), and the live bot process was left running and unmodified
  throughout.

**safe_to_merge: true**
