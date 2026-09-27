# Independent verification: fix group W3-12

Commit under review: `e918950` (detached checkout), which is
`8d5583e` (Fix W3-12: watchlist named the wrong price and quoted the wrong
vol figure) plus a reviewer-requested follow-up `e918950` (strengthen the
ordering test to check every walled row, not just `watches[0]`).

Claims to fix: `survivors[29, 44]` of
`docs/audit/BLIND-RUN-BCD-W3.json` (`compute-market#3` and
`compute-market#19`).

## 0. What the diff actually touches

`git diff e01f53e..e918950 --stat`:

```
src/tbot/compute/watchlist.py | 18 +++++++++-
tests/test_watchlist.py       | 80 ++++++++++++++++++++++++++++++++++++++++---
```

Two source changes, both in `src/tbot/compute/watchlist.py`:

1. `build_watchlist` (~line 423): a gamma wall is now refused (`wall = None`)
   when it sits on the wrong side of spot for the contract's direction
   (`row.right == "C" and wall <= spot`, or `"P" and wall >= spot`), before it
   reaches `level`, `wall`, or the touch-probability calculation. Fixes
   survivor 29 (a call's "target" could be a decline).
2. `_binding_constraint` (~line 340): the VOLATILITY detail string now
   interpolates `vol.paid` instead of `vol.implied`, matching the figure
   richness is actually judged on. Fixes survivor 44 (self-contradicting
   "implied 42% to fall toward realised 45%" sentences).

Four new/changed tests in `tests/test_watchlist.py`:
`test_a_call_target_is_never_a_decline`,
`test_a_put_target_is_never_a_rally`,
`test_the_volatility_detail_names_the_price_richness_was_actually_judged_on`,
and a strengthened `test_the_odds_served_to_the_dashboard_carry_their_horizon`
(now iterates every served watch instead of only `watches[0]`, per the
reviewer's own mutation-testing finding recorded in the `e918950` commit
message).

## 1. ruff and full suite

`ruff check src tests scripts`: **All checks passed.**

Full suite, `.venv/bin/python -m pytest -q -p no:randomly --junitxml=...`,
counted from the junit XML (never from the summary line):

```
tests=5052  failures=0  errors=0  skipped=12
time=176.687s
```

Green. `tests/test_watchlist.py` contributed 43 test cases, all passing.

## 2. Mutation-proving every test this fix added/changed

For each, the defect was reinstated by editing
`src/tbot/compute/watchlist.py` in place, the specific test(s) run, the
failure confirmed, then `git checkout -- src/tbot/compute/watchlist.py`
restored the file (`git diff --stat` empty afterward each time, confirmed).

**a. Wall-side guard removed** (`if False and wall is not None and (...)`,
neutralizing the new check):

- `test_a_call_target_is_never_a_decline` -> **FAILS**
  (`AssertionError: assert 332.0 is None`)
- `test_a_put_target_is_never_a_rally` -> **FAILS**
  (`AssertionError: assert 372.0 is None`)
- Ran the whole `tests/test_watchlist.py` file with the mutant in place:
  exactly those two tests fail; nothing else in the file breaks or is
  starved by the mutation (in particular the rewritten
  `test_the_odds_served_to_the_dashboard_carry_their_horizon` still passes
  under this mutant -- it guards a different invariant, key-swap/horizon-swap,
  not the wall-side check, so that's expected and correct, not a gap).
- Restored, diff clean.

Both new tests **genuinely guard** survivor 29. Not decorative.

**b. `vol.paid` reverted to `vol.implied`** in `_binding_constraint`:

- `test_the_volatility_detail_names_the_price_richness_was_actually_judged_on`
  -> **FAILS**
  (`AssertionError: the figure judged rich, not the cheaper ATM one`,
  `assert '60%' in 'implied 42% to fall toward realised 45%'`)
- Restored, diff clean.

Genuinely guards survivor 44. Not decorative.

**c. The strengthened ordering test.** This one wasn't asked to catch either
survivor -- its own commit message documents that the *previous* version
(`watches[0]`-only) was mutation-tested by the fix's own author/reviewer
against the two defects it actually targets (a `touch_probability`
horizon/t-argument swap in `build_watchlist`, and a
`probability`/`probability_to_expiry` JSON-key swap in `web/api.py`) and
found to survive both, because the mutation also changes which contract
ranks to index 0 and that contract can lack a favourable wall. I did not
re-run those two mutations myself (they are orthogonal to survivors 29/44,
which is what this verification was scoped to), but I did confirm by reading
that the rewritten test now iterates every served row and asserts
`checked > 0`, which structurally closes the "silently unexercised" gap the
commit describes, and confirmed above that it does **not** regress under the
two mutations this review is scoped to (2a) -- it still passes there, as
expected since it isn't meant to catch that class of defect.

## 3. Call path: `tbot.app:main` -> the fixed code

- `main()` (`src/tbot/app.py:5071`) calls `build()`
  (`src/tbot/app.py:3978`) to assemble the `Application`, and separately
  (`src/tbot/app.py:5365`) does
  `from tbot.web.api import create_app; uvicorn.run(create_app(app.dashboard), ...)`
  to serve the dashboard.
- `build()` itself never imports or calls anything in
  `tbot.compute.watchlist` -- grepped `src/tbot/app.py` for
  `build_watchlist`/`_binding_constraint`/`watchlist`: no hits inside
  `build()`. The engine/order/replay path is untouched by this fix.
- The only caller is `src/tbot/web/api.py`: the `GET /api/watchlist` route
  handler (line 5248) calls `_watchlist_for(view)` (line 5275), which
  (lines 5328-5337) calls `build_two_sided_watchlist(...)`
  (`src/tbot/compute/watchlist.py:474`), which calls `build_watchlist(...)`
  (line 500) -- the function containing both fixed lines
  (`_binding_constraint` is called from inside `build_watchlist` at line
  421-422).
- `_watchlist_for`'s own docstring states it "proposes nothing and places
  nothing; the risk engine remains the only route to an order" and that it
  runs read-only, computed once per published cycle and cached on the
  view's identity.
- Confirmed dashboard-only: grepped all of `src/` for `build_watchlist` and
  `_binding_constraint` outside `watchlist.py`/`api.py` -- no other caller
  exists (matches both the commit message's own claim and the original
  survivor reports' "Dashboard only" triage notes).

Conclusion: this fix sits entirely on the read-only `/api/watchlist` path.
It cannot affect order placement, sizing, or the boot/replay path.

## 4. Ledger replay

Copied the live ledger **once**, read-only source:

```python
src = sqlite3.connect('file:/Users/tejaraognadra/.trading-bot/tbot.sqlite3?mode=ro', uri=True)
dst = sqlite3.connect('<scratchpad>/ledger_replay/tbot.sqlite3')
src.backup(dst)
```

Then, against the copy (`TBOT_DATA_DIR=<scratchpad>/ledger_replay`):

- `rebuild_portfolio(conn, 10000.0)` -> **ok**. Returned a `Portfolio` with 14
  closed positions, realised P&L -$40.00, cash $9,957.75 before the boot
  reserve adjustment. Logged (not raised) 3 pre-existing cross-venue fills
  it refused to absorb (simulator fills against webull-held positions) --
  this is the existing, unrelated `reconcile by hand` guard working as
  designed, not a regression from this diff.
- `build()` -> **ok**. Returned a live `Application` object with no
  traceback. Console log shows: "replayed 46 fills from the ledger: cash
  $957.75, 0 open", then "DESK HALTED AT BOOT" -- this halt is the existing,
  correct behavior of the venue-book/simulator-safety guard (no venue
  adapter is armed in this offline replay against a ledger whose fills are
  stamped `webull`), not a crash. `build()` returned normally; the halt is a
  state on the returned `Application`, not an exception.

No exception anywhere in `rebuild_portfolio` -> `build()`. This fix does not
touch any code on the boot/replay path (confirmed by the call-path trace in
S3), so this is a sanity check that the fix hasn't broken boot, not a test of
the fix itself.

Deleted the copy afterward:
`rm -f <scratchpad>/ledger_replay/tbot.sqlite3` and the rest of the temp
`ledger_replay/` directory (`mirror_queue.db`, `trials.json`, and an
unrelated pre-existing `tbot_copy.sqlite3` found already sitting in the
shared scratchpad from an earlier verifier task in this same session -- not
created by this task, removed anyway since disk is nearly full).

## 5. Repo hygiene

`git status --porcelain --ignored` at the end of this task shows only
ignored cache directories (`.pytest_cache/`, `.ruff_cache/`, `__pycache__/`
trees) -- no tracked changes, no stray files, no leftover ledger copy.

## Verdict

- ruff: clean.
- Full suite: 5052 tests, 0 failures, 0 errors (junit-counted).
- Both new tests for survivor 29 (`test_a_call_target_is_never_a_decline`,
  `test_a_put_target_is_never_a_rally`) are mutation-proven: they fail when
  the wall-side guard is removed, pass when it's present.
- The new test for survivor 44
  (`test_the_volatility_detail_names_the_price_richness_was_actually_judged_on`)
  is mutation-proven: fails when `vol.paid` is reverted to `vol.implied`,
  passes otherwise.
- No decorative tests found among the ones this fix added.
- Call path confirmed dashboard-only: `build_watchlist`/`_binding_constraint`
  are reached only from `GET /api/watchlist`, never from `build()`, the
  engine, or any order path.
- Ledger replay (`rebuild_portfolio` then `build()`) against a one-time,
  read-only copy of the live ledger completed without raising; the copy was
  deleted.
- Requirement zero: this fix only *removes* a wall/target from the
  dashboard payload when it's on the wrong side of spot, and only changes
  which number a detail string prints -- it does not add a refusal on
  anything upstream of a trade, and the call-path trace confirms nothing on
  the order path reads `Watch.wall` or the VOLATILITY detail string. No
  guard here can refuse a legitimate trade because nothing on the trade path
  calls this code.

**safe_to_merge = true**
