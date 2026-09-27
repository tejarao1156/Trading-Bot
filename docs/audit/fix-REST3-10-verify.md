# Independent verification: fix group REST3-10

Verifier role. I did not write this fix and treated the author's commit
message as a hypothesis, not evidence. Everything below is from commands I
ran myself in my own worktree, not from reading the report.

Commit verified: `8b8e4ee` — "Clear review finding on REST3-10: 'nothing
blocking' required only 2 of 3 gates", the head of the REST3-10 fix group
(parent `9ce9635`, "Fix REST3-10 / api-2#1: buy_state can now hear the
proposer's remaining pre-order gates"). Checked out with
`git checkout --detach 8b8e4ee` in my own worktree.

Target finding: BLIND-RUN-REST3.json `survivors[75]` (`id: api-2#1`,
`loc: src/tbot/web/buystate.py:190`) — an actionable signal under the cap on
the ask could still be one the proposer drops on "unrepriceable", "asking
above fair value" or "sized to zero" after `buy_state` had already decided to
paint BUYING.

## 1. ruff and the full suite

- `ruff check src tests scripts` — **All checks passed!** (clean, no
  findings).
- Full suite, run in the foreground and waited for to completion (286.8s):
  `.venv/bin/python -m pytest -q -p no:randomly --junitxml=<scratch>/junit-rest3-10.xml`
  — exit code 0. Parsed the XML rather than a summary line:
  **tests=5933, failures=0, errors=0, skipped=10**. This matches the
  commit's own claimed numbers exactly (5933 tests, 0 failures, 0 errors,
  10 pre-existing skips), independently confirmed.

## 2. Mutation-proving the new tests

The commit's diff touches one production line in
`src/tbot/web/buystate.py`:

```python
checked = (repriceable is not None and fair_value_ok is not None
           and sized_quantity is not None)
```

and adds four tests to
`tests/test_buystate_promised_a_buy_the_proposer_then_dropped.py`:
`test_confirming_only_two_of_three_gates_does_not_earn_nothing_blocking`,
`test_confirming_only_repriceable_does_not_earn_nothing_blocking`,
`test_confirming_only_fair_value_does_not_earn_nothing_blocking`,
`test_confirming_only_sized_quantity_does_not_earn_nothing_blocking`.

Procedure: edited the file in place to reinstate the pre-fix, defective
expression (`checked = repriceable is not None and fair_value_ok is not
None`, dropping the `sized_quantity` term), ran the test file, then restored
the file with `Edit` back to the exact original text and confirmed
`git diff src/tbot/web/buystate.py` was empty afterward (it was — the
detached-HEAD worktree shows no diff for that file).

Result with the defect reinstated (targeted run, `-k confirming_only`):

```
F...
1 failed, 3 passed, 11 deselected
```

Only `test_confirming_only_two_of_three_gates_does_not_earn_nothing_blocking`
failed, with the expected assertion message ("sized_quantity was never
checked; the row must not claim nothing is blocking it" — `'nothing
blocking'` found in the row's `why` string when it should not be there under
the mutated expression). Ran the whole test file under the same mutation to
check for any other casualty: **14 passed, 1 failed** — the same single test,
nothing else. This is genuinely mutation-proven, not decorative: it is the
only one of the four new tests that distinguishes the old two-term
expression from the new three-term one, exactly as the commit message
claims (both expressions require "at least two of three non-None" to be
false in the same places for the three 1-of-3 tests, so those three pass
under either expression by construction — that is expected, not a gap).

**Count: 1 test genuinely guards the exact mistake (mutation-proven), 3 are
requirement-zero/coverage tests that pass under both expressions by
construction (not decorative — they guard a different invariant, "an
explicit `False`/zero is still needed to downgrade", which the mutation does
not touch) — 0 decorative tests among the four.**

## 3. Call path from `tbot.app:main` to the fixed code

- `tbot.app.main` (src/tbot/app.py:5621) → `create_app` (imported at
  src/tbot/app.py:6030, from `tbot.web.api`) → Flask/FastAPI route handlers
  in `src/tbot/web/api.py` that render the week table → `_week_row`
  (src/tbot/web/api.py:1518) → `buy_state(...)` (src/tbot/web/api.py:1526,
  calling into src/tbot/web/buystate.py:132).
- Confirmed by grep that `api.py:1526` is the **only** call site of
  `buy_state(` anywhere in `src/`:
  `grep -rn "buy_state(" src/` → `src/tbot/web/buystate.py:132` (the
  definition) and `src/tbot/web/api.py:1526` (the one call).
- Read that call site directly: it passes `occ_symbol, dte, cost, ask_cost,
  friction, quote, signal, watch, held_quantity, threshold, cap, config,
  dry_run, may_open` and **none** of `repriceable`, `fair_value_ok`,
  `sized_quantity` — all three default to `None` in `buy_state`'s signature.
- Traced the logic: with all three `None`, `repriceable is not None`
  evaluates `False` **before and after** this commit, so `checked` was
  already `False` from this caller under the pre-fix two-term expression
  too (`None is not None and ... = False`, short-circuiting before
  `fair_value_ok` even matters). Adding `sized_quantity is not None` to an
  already-`False` conjunction cannot change the result. This independently
  confirms the commit's claim that the live caller sees byte-for-byte the
  same output, and matches the unchanged, still-passing test
  `test_a_caller_with_no_pricing_gates_to_report_still_sees_buying` in the
  same file (asserts `s.state == "BUYING"` and the exact `"60%"`/`"44%"`
  wording, unmodified by this commit).
- This function only affects the **displayed `why` string** on a
  `BuyState` used by the read-only dashboard's week table
  (`_week_row`/`/api/...` JSON consumed by the page) — it does not touch
  order sizing, `reprice()`, `entry_limit()`, or any code in the trading
  cycle itself. Confirmed `buystate.py` imports only
  `tbot.compute.decision.ContractSignal`, `tbot.compute.volatility.
  CHEAP_FACTOR`, `tbot.risk.rules.passes_liquidity` — no broker, no order
  path.
- On the disclosed but out-of-scope MAJOR finding (the three new keywords
  have no live caller yet): independently re-confirmed by the same grep
  above — `api.py:1526` is unchanged by this commit and still passes none
  of the three. Wiring it up touches `api.py`, outside this fix group's
  assigned files (`buystate.py` + its test file), consistent with this
  repo's file-disjointness rule. Not this verifier's call to relitigate
  scope, but the claim that it is unchanged and disclosed (not concealed)
  checks out against the diff and against `buystate.py`'s own docstring
  text, which was already there before this commit and says so explicitly.

## 4. Ledger replay (boot/replay path)

Per the safety rules: copied the live ledger **once**, source opened
`mode=ro`, using `sqlite3.Connection.backup()` for a WAL-consistent copy
(not a raw file `cp`, which can race a live WAL checkpoint) into a scratch
directory under my worktree (`.verify-scratch-rest3-10/`, outside git,
never staged).

```
rebuild_portfolio(conn, 1000.0) -> cash=$934.51, 0 open   (ok)
tbot.app.build(env={"TBOT_DATA_DIR": <scratch>}, read_only=True) -> Application  (ok)
```

Both completed without raising. `build()` logged the expected, pre-existing
behavior for this ledger: 50 fills replayed, 3 cross-venue fills skipped
(the documented 2026-09-22 phantom-sell history, refused by
`VenueMismatch`, not raised), and the desk halts at boot because no venue
adapter is armed against a real venue's ledger in this read-only replay
(`DESK HALTED AT BOOT`, the intended fail-safe, not a crash). Cash figure
matches the prior REST3-6 verifier's own replay of the same ledger
(`cash=$934.51`), which is an independent cross-check of read consistency.

**Neither this commit nor its parent (`9ce9635`) touches
`src/tbot/storage/trades.py`, `rebuild_portfolio`, or anything in
`tbot.app`'s boot path** — confirmed by `git show --stat` on both commits,
which list only `src/tbot/web/buystate.py` and the one test file. So this
result also serves as a direct check against tonight's near-miss pattern
(a new raise escaping `rebuild_portfolio`): there is no new raise here to
escape, in this fix or its parent.

Deleted the copy (`tbot.sqlite3`, `-wal`, `-shm`) and the whole scratch
directory (including the `mirror_queue.db` that `build()` wrote as a side
effect of constructing the `Application`, even under `read_only=True`)
immediately after. `git status --porcelain --ignored` in the worktree shows
only ignored cache directories (`__pycache__`, `.pytest_cache`,
`.ruff_cache`) — nothing else, tracked or untracked.

## Verdict

- ruff: clean.
- Full suite: 5933 tests, 0 failures, 0 errors, 10 pre-existing skips —
  independently reproduced, not taken from the report.
- New tests: 4 added, 1 mutation-proven against the exact named mistake, 3
  guard a different (also real) invariant and pass under both expressions
  by construction — 0 decorative.
- Call path traced start to finish: the only live caller is unaffected
  (byte-for-byte, confirmed both by code trace and by the still-passing,
  unmodified regression test for that caller). The change is confined to a
  cosmetic string on the read-only dashboard's week table; it does not
  reach order sizing or the trading cycle.
- Boot/replay path: `rebuild_portfolio` then `build()` against a real copy
  of the live ledger — both **ok**, no raise, nothing this fix group
  touches sits anywhere near the boot/replay path.

**safe_to_merge = true.**
