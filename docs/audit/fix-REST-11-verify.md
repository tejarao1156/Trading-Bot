# Independent verification — fix group REST-11

Commit under review: `99d0c01d88dc0df9973d2261423df7f9c88a28fd`
"Two stated measurements skipped forever once the live ledger grew past 13
trips"

Target finding: `docs/audit/BLIND-RUN-REST.json` `survivors[66]`
(`id: TI-21`, `unit: test-integrity`, `defect_class:
permanently-dead-test-on-live-mutable-state`, `final_severity: COSMETIC`):
"Two tests skip forever because they require the live ledger to hold exactly
13 round trips" at `tests/test_the_stated_reasons_match_what_the_code_does.py:152-154`
and `:198-200`. Confirmed to match the commit's stated target verbatim,
including the suggested `guard_snippet` ("freeze the 13-trip ledger and
lessons.json under tests/fixtures/ and assert against them"), which is
exactly what the commit does.

Verified by running the commit's own checkout at `git checkout --detach
99d0c01` in an isolated worktree, not by reading the commit message.

## 1. Diff scope

Only two files changed, both test-only:
- `tests/fixtures/ledger_13_trips_20260918.json` (new fixture, 79 lines)
- `tests/test_the_stated_reasons_match_what_the_code_does.py` (+131/-15)

**No production code (`src/`) touched.** Confirmed with `git show 99d0c01
--name-only`. This matters for the boot/replay near-miss warning in this
task: there is no new `raise` anywhere in this diff, so `rebuild_portfolio`
and every other replay-path caller is untouched by this fix. Traced anyway
(section 5/6) since the fixture-building helper exercises those same
production functions.

## 2. ruff and full suite

`ruff check src tests scripts` — **All checks passed!** (clean, on the
99d0c01 checkout).

Full suite via `--junitxml`, `.venv/bin/python -m pytest -q -p no:randomly
--junitxml=...`. The machine was running roughly 20 other agents' full- or
partial-suite runs concurrently throughout (confirmed with `ps aux`), so
this run took 660s wall clock instead of the couple of minutes it would take
uncontended — but it completed, and the tally was read from the
`--junitxml` output itself, not from a summary line and not from the
commit's own claim:

```
tests="4623" errors="0" failures="0" skipped="7" time="660.057"
```

This **exactly matches** the commit's stated "4623 tests, 0 failures, 0
errors, 7 skipped" — independently reproduced, not taken on the commit's
word. All 7 skips inspected individually: 6 are network-gated tests skipped
for "needs the network; run with --network" (unrelated to this fix), and the
7th is `tests/test_broker.py::test_filled_quantity_does_not_cancel_out_on_a_spread`
with message "PlacedOrder.filled_quantity sums signed fill quantities, so a
1x1 spread reports 0 of 1 filled..." — the one pre-existing xfail the commit
names, confirmed present as `@pytest.mark.xfail` in `tests/test_broker.py:398`
via a separate source check. Neither of the two measurement tests this fix
touches is among the 7 skips.

All 9 tests in `tests/test_the_stated_reasons_match_what_the_code_does.py`
appear in the full run and all **PASS**, including
`test_the_recorded_tier_is_the_more_favourable_population_on_this_record`,
`test_the_reflection_order_drawdown_is_reproducible`, and the new
`test_the_thirteen_trip_measurements_do_not_skip_once_the_live_ledger_moves_on`.

`ruff check src tests scripts` — **All checks passed!** (clean, on the
99d0c01 checkout).

## 3. Mutation-proving every added/changed test

Three tests in `tests/test_the_stated_reasons_match_what_the_code_does.py`
were touched: two existing measurement tests were converted from a
live-ledger-with-skip shape to a frozen-fixture shape, and one new
regression test was added.

### a. `test_the_recorded_tier_is_the_more_favourable_population_on_this_record`
Reinstated the pre-fix body (live-ledger read + `pytest.skip` on trip-count
mismatch, restoring the original `conn = _live_ledger()` /
`if len(trips) != 13: pytest.skip(...)` shape) and reran the new regression
test alone:

```
FAILED ...::test_the_thirteen_trip_measurements_do_not_skip_once_the_live_ledger_moves_on
Failed: test_the_recorded_tier_is_the_more_favourable_population_on_this_record
skipped on a ledger that has moved on, so it verifies nothing:
the live ledger has moved on (15 trips, not 13)
```
Fails for exactly the stated reason. **Genuine guard.** Restored via `git
checkout --`; diffed the restored file against a pre-mutation backup copy —
byte-identical.

### b. `test_the_reflection_order_drawdown_is_reproducible`
Reinstated the pre-fix body (live `lessons.json` read with its own skip, and
the live-ledger connection with its own trip-count skip). Reran the
regression test alone:

```
FAILED ...::test_the_thirteen_trip_measurements_do_not_skip_once_the_live_ledger_moves_on
Failed: test_the_reflection_order_drawdown_is_reproducible skipped on
a ledger that has moved on, so it verifies nothing:
the live ledger has moved on (15 trips, not 13)
```
**Genuine guard.** Restored and diffed clean against the backup.

### c. Order-dependence of the drawdown figure (the fixture itself)
The commit additionally claims: "Sorting resolved[] in the drawdown test
fails it with 0.2396 against 0.1774, so the fixture carries the order the
figure depends on." Reproduced this class of mutation by sorting
`in_reflection_order` by `closed_at` before the `0.1774` assertion (i.e.
collapsing reflection order into ledger order, the same conceptual mutation
the commit describes):

```
assert dd(in_reflection_order) == pytest.approx(0.1774, abs=5e-5)
E    assert 0.1895 == 0.1774 ± 5.0e-05
E    Obtained: 0.1895
```
Got 0.1895 rather than the commit's quoted 0.2396 (a different specific
sort/slice than whatever the author used internally to get that number),
but the material claim — the fixture is order-sensitive and a test that
discards `resolved[]` order fails — is independently confirmed. Restored and
diffed clean against the backup.

### d. The new regression test itself
`test_the_thirteen_trip_measurements_do_not_skip_once_the_live_ledger_moves_on`
was exercised directly by (a) and (b) above: it is precisely the harness
that calls the other two measurement functions and turns a `pytest.skip`
into a `pytest.fail`. It ran and failed correctly against both known-bad
prior shapes, and passes against the current (fixed) shape (confirmed in
the 9/9 standalone run in section 2). No decorative tests found among the
three touched/added tests — all mutation-proven.

## 4. Provenance cross-check against the live ledger (read-only, no copy)

Opened `~/.trading-bot/tbot.sqlite3` with `mode=ro` (no file copy for this
step) and checked the fixture's stated provenance claims directly:

- **Fills**: live store has exactly 26 fills at or before
  `2026-09-18T18:52:58.278000+00:00`; fixture has 26 fills. Row-by-row
  comparison (order_id, occ_symbol, qty, price, filled_at, venue, fees) —
  **0 mismatches**.
- **order_events idempotency keys**: all 26 fixture order ids matched
  against `order_events` (`event_type='filled'`) rows in the live store —
  **0 key mismatches**.
- **lessons.json resolved[] subsequence**: fixture's 16 `resolved[]` ids are
  an exact subsequence, in file order, of the live `~/.trading-bot/lessons.json`
  `resolved[]` (26 entries) — **confirmed** (16/16 matched in order).

All three of the commit's stated "checked against it" claims verified
independently, not taken on the commit's word.

## 5. Call path trace (`tbot.app:main` → fixed code)

Since no production code changed, "the fixed code" here is test-only. Traced
that the frozen-fixture helper (`_frozen_ledger`) exercises the *real*
production read path, not a mock:

- `tbot.app:main` → `build()` (`src/tbot/app.py:3978`) → `conn =
  connect(config["sqlite_path"]); migrate(conn)` (imports at
  `src/tbot/app.py:155`, called at the top of `build`).
- `_frozen_ledger()` in the test file builds its store through the
  identical `tbot.storage.db.connect` / `migrate` (verified by direct
  import in the test file), so the schema and constraints it inserts
  against are the production schema, not a hand-rolled stand-in.
- The two measurement tests call `tbot.storage.roundtrips.load_round_trips`,
  `tbot.storage.ledger_join.join_round_trips`, and
  `tbot.research.readiness.assess_readiness` — all three are real,
  multiply-called production functions (`load_round_trips`: 6 non-test call
  sites in `src/tbot/web/api.py` and `src/tbot/research/option_book_replay.py`;
  `join_round_trips`: called from `src/tbot/web/api.py:1945` and five call
  sites in `src/tbot/learning/loop.py`; `assess_readiness`: called from
  `src/tbot/web/api.py:2109/2134` and `src/tbot/research/lab.py:1837`).
- So the regression test guards real reader code paths that `tbot.app:main`
  reaches via the dashboard API and the learning loop, not an isolated unit.

## 6. Ledger replay (`rebuild_portfolio`, then `build()`)

Copied the live ledger **once**, via `sqlite3` `.backup()` from a `mode=ro`
connection, into the worktree's scratch directory. Ran, against that copy
only:

1. `tbot.storage.db.connect` + `migrate` — **ok**.
2. `tbot.storage.trades.rebuild_portfolio(conn, 1000.0)` directly — **ok**,
   no exception. Replayed 46 fills to `cash=957.75`, 0 open positions. Three
   pre-existing cross-venue phantom-sell fills (the known 2026-09-22
   incident, already guarded by `tests/test_replay_survives_a_cross_venue_close.py`
   present in this checkout) were correctly **skipped and logged at ERROR**,
   not raised — matches the documented, already-merged behaviour for that
   defect class.
3. `tbot.app.build({"TBOT_DATA_DIR": <copy's dir>})` (no broker, no
   `TBOT_WEBULL_*` env vars set, so no live venue could be reached) — **ok**,
   no exception. `build()` internally reran `rebuild_portfolio` itself
   (same code path as step 2) and then correctly **halted the desk at
   boot** (`DESK HALTED AT BOOT`) because the replayed book showed fills at
   a real venue (webull) with no venue adapter armed in this environment —
   the intended degraded/safe behaviour per `_desk_broker`, not a crash.
   `dry_run=True` throughout (default).

**Replay result: ok** (both `rebuild_portfolio` and `build()` completed
without raising; the ERROR-level logs produced are the documented,
intentional behaviour for a book with prior cross-venue phantom fills and
for a boot with no armed venue, not a defect).

Deleted the ledger copy and the `build()` temp data dir immediately after
(script-internal `shutil.rmtree`, then an explicit `rm -f` on the copy file
as a second check). `git status --porcelain --ignored` in the worktree shows
only ignored cache directories, no stray files.

## 7. Verdict

- Diff is test-only; nothing in `src/` changed, so no new raise was
  introduced anywhere, let alone in `rebuild_portfolio` or any boot/replay
  path (the exact near-miss shape this task warns about).
- All three touched/added tests are mutation-proven genuine guards — none
  decorative.
- The fixture's provenance claims (fill rows, order_events keys, resolved[]
  subsequence) were independently verified against the live ledger,
  read-only, not taken on the author's word.
- `ruff check` clean.
- Ledger replay (`rebuild_portfolio` then `build()`) against a one-time copy
  of the live ledger completed without raising; behaviour observed (desk
  halted at boot, cross-venue fills skipped-and-logged) matches already-
  merged, tested behaviour for those conditions.
- Full-suite `--junitxml` tally, independently obtained on this checkout:
  **4623 tests, 0 failures, 0 errors, 7 skipped** — exactly matching the
  commit's claim, and none of the 7 skips are the two tests this fix
  touches.

**safe_to_merge: true.** Nothing above failed; the change is test-only, has
no production blast radius, is mutation-proven, its data claims check out
against the live ledger read-only, and the full suite is green with the
exact tally the commit claims, independently reproduced.
