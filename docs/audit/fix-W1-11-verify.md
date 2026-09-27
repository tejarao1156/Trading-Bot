# Independent verification: fix group W1-11

Commit under review: `73363c9a1871e7a35372bb6e01872e203d03ed93` — "test: guard
build()'s corrected_marks wiring with a fill, not a substring". Checked out
detached in worktree `wf_114a5fc3-294-16`. Claims to fix `survivors[41]`
(app-3-12) in `docs/audit/BLIND-RUN-BCD-W1.json`.

Diff for the commit: `tests/test_blind_w1_s41.py` only, 166 insertions, 0
deletions, 1 file changed. **No `src/` change.** Confirmed with
`git show --stat`.

## 1. ruff and full suite (measured, not read from the commit message)

- `ruff check src tests scripts` → `All checks passed!`
- Full suite, `.venv/bin/python -m pytest -q -p no:randomly --junitxml=...`:
  counted from the junitxml root attributes (not a printed summary line):

  ```
  tests="4513" failures="0" errors="0" skipped="9"
  ```

  This matches the commit message's claimed numbers (4513/0/0/9), and here it
  was independently produced from a fresh run's junitxml, not copied from the
  report.

## 2. Mutation-proving every test the commit added

`tests/test_blind_w1_s41.py` adds three tests. Baseline: all three pass
standalone (`3 passed in 0.80s`).

The lambda under test lives in `src/tbot/app.py`, inside `build()`:

```python
corrected_marks=lambda: {
    occ: m.value
    for occ, m in (latest.get("marks_detail") or {}).items()
    if getattr(m, "basis", "") == "shifted"}),
```

Four one-token/filter regressions were reinstated in `app.py`, one at a time,
each run against `tests/test_blind_w1_s41.py`, then reverted with `git diff`
confirmed empty (`git status --porcelain --ignored` shows only ignored cache
dirs afterward — no stray edit survived):

| mutation | result |
|---|---|
| `"shifted"` → `"NEVER"` (the basis literal) | `test_a_simulator_desk_filled_a_corrected_exit_at_the_stale_bid` **FAILS** (`corrected_marks()` returns `{}` instead of the shifted mark) |
| `"marks_detail"` → `"marks_details"` (the dict key) | same test **FAILS**, same way |
| `m.value` → `m.recorded` | same test **FAILS** (asserted value `1.1 ± 1.1e-06` not produced; the mid `2.2` is offered instead) |
| filter (`if getattr(m, "basis", "") == "shifted"`) deleted | **both** `test_a_simulator_desk_filled_a_corrected_exit_at_the_stale_bid` **and** `test_a_recorded_mark_was_offered_to_the_simulator_as_a_correction` **FAIL** — stronger than the commit message claims (it names only the second test as the guard for this mutation; in fact the first test's exact-dict assertion catches it too, which is not a contradiction, just a wider net) |

All four reinstated-defect runs were followed by restoring the exact original
text and re-running the file to confirm 3/3 pass again, and by `git diff` to
confirm byte-for-byte restoration.

**Genuinely guarding: 2 of 3 tests**
(`test_a_simulator_desk_filled_a_corrected_exit_at_the_stale_bid`,
`test_a_recorded_mark_was_offered_to_the_simulator_as_a_correction`) — both
independently caught every mutation tried against them.

**Decorative: 0.** The third test,
`test_a_fresh_process_offered_a_correction_it_had_not_computed`, was not
mutation-tested against any of the four `build()`-lambda regressions because
it does not reach that code path differently from the other two (it pins the
empty-`latest` / cold-process direction, which none of the four mutations
touch — mutating the lambda's filter/key/attribute has no effect before
`get_marks()` has ever populated `latest["marks_detail"]`). The commit message
says the same thing explicitly ("is not the guard for a reproduced defect").
It is not decorative in the "passes both ways with the defect present" sense
used elsewhere in this repo's history — it simply targets a different
invariant (restart behaviour) than the other two. I did not find a mutation
that this test alone would need to catch, so I make no claim beyond: it
currently passes, and it is not carrying the weight of proving the fix.

## 3. Call path traced, from `tbot.app:main` to the fixed code

- `main()` (src/tbot/app.py, argument parsing) → `app = build()` — verified by
  grep: `build()` is called once, unconditionally, in `main`'s run path,
  before any cycle runs.
- `build()` constructs `Engine(... broker=broker or _live_broker(...) or
  _desk_broker(portfolio, ..., corrected_marks=lambda: {...}))` — the lambda
  under test (src/tbot/app.py lines 4969–4990).
- `_desk_broker` (src/tbot/app.py:751) returns a plain `SimulatedBroker(
  corrected_marks=corrected_marks)` when the book is flat and this store has
  no venue history — exactly the fixture's premise (`tmp_path`, fresh store,
  `TBOT_ALLOW_WEBULL` disarmed by the autouse `conftest.py` fixture). Verified
  by reading `_desk_broker`'s body: `stranded_book(portfolio)` is `None` on a
  flat book and `traded_at` is empty on a fresh ledger, so the `stranded is
  None` branch fires and a bare `SimulatedBroker` is returned — matching the
  test's own assertion `assert type(broker) is SimulatedBroker`.
- `SimulatedBroker._fill_price` (src/tbot/broker/simulator.py:165) calls
  `self._corrected_mid(occ)` (line 195), which calls `self.corrected_marks()`
  — the exact lambda `build()` constructed — and takes the worse of the
  recorded and corrected prices (`max` on a buy, `min` on a sell). This is the
  reader the fix is guarding: a real `SimulatedBroker.submit()` → `_fill_price`
  → `_corrected_mid` → `corrected_marks()` round trip, not a mock.

The test does not stub any of this: it calls the real `build()`, monkeypatches
only `tbot.app.shift_marks` (which reads the wall clock and is separately unit
tested in `test_freshmark.py`, per the commit message — confirmed
`tests/test_freshmark.py` exists, 1846 lines), and drives a real
`ChainSnapshot`/`ChainSelection` through `app.engine.fetch_chain` and
`app.engine.marks()`. This reaches production code, not a re-implementation of
it.

## 4. Ledger replay (boot path)

Per the task's "near-miss" warning (a new raise escaping `rebuild_portfolio`
at boot), and because this commit touches `build()`'s neighbourhood even
though it adds no `src/` line:

- Copied `~/.trading-bot/tbot.sqlite3` **once** (source opened only implicitly
  read via `cp`, no write) into a scratch directory outside the repo.
- Step 1: `tbot.storage.trades.rebuild_portfolio(conn, 20000.0)` against the
  copy directly → **OK**, no raise (`cash=19957.75 open=0`, 46 fills applied,
  3 cross-venue fills correctly refused-and-logged rather than raised — the
  guarded `except VenueMismatch` path in `rebuild_portfolio` line ~708-712).
- Step 2: the real `tbot.app.build({"TBOT_DATA_DIR": <copy dir>, ...})` against
  the same copied ledger → **OK**, no raise. It correctly halted the
  simulated desk at boot (`StrandedBookBroker`) because the ledger records
  fills at Webull and no venue is armed here — exactly the guard `_desk_broker`
  documents, and precisely the kind of behavior the "near-miss" warning is
  about not silently breaking. Neither step raised; both completed and
  returned/closed cleanly.
- Deleted the copied ledger and its scratch directory immediately after.
  Confirmed the live ledger file is untouched and the live bot's `/api/status`
  still answers `"live": true` after the check.

`boot_replay_on_ledger_copy: ok`

## 5. Requirement zero / upstream-downstream

No `src/` change means no behavior can degrade — this commit is pure test
addition. The upstream/downstream account in the commit message was checked
against the code, not trusted:

- writer: `get_marks` inside `build()`, called every `Engine.tick` cycle;
  writes `latest["marks_detail"]` on the first `get_marks()` call of a cycle
  (guarded by the `stamp != now_.replace(microsecond=0)` check at line 4406,
  read directly) — confirmed.
- reader: `SimulatedBroker._corrected_mid`, called from `_fill_price`, called
  from every `submit()` — confirmed by reading `simulator.py`.
- restart: `latest` is a local dict inside `build()`'s closure, so it is
  process-local and starts empty; confirmed by the ledger-replay run above,
  where a fresh `build()` naturally has no `marks_detail` until a cycle runs
  `get_marks()` (the third added test pins this same behavior at the unit
  level).
- venue: only `_desk_broker`'s `SimulatedBroker` receives the lambda;
  `_live_broker` (Webull) is constructed separately and never passed
  `corrected_marks` — confirmed by reading `_live_broker`'s signature and the
  `or`-chain in `build()`; Webull fills are never priced through this path.

## Verdict

- ruff: clean.
- Full suite: 4513 tests, 0 failures, 0 errors, 9 skipped (measured from
  junitxml, this run).
- All 3 added tests pass at baseline; 2 of the 3 are proven, by reinstating
  each of 4 distinct one-token/filter regressions in `app.py` and confirming
  the target test(s) fail, then confirming a clean revert. 0 were found
  decorative (pass-both-ways). The 3rd test targets a different invariant
  (restart/cold-process) not exercised by these mutations, exactly as the
  commit message itself discloses; it was not asked to guard the reproduced
  defect.
- Call path from `tbot.app:main` → `build()` → `Engine`/`_desk_broker` →
  `SimulatedBroker._fill_price`/`_corrected_mid`/`corrected_marks()` traced
  and confirmed to be the real production path, not a mock.
- Ledger replay (`rebuild_portfolio`, then `build()`) against a one-time copy
  of the live ledger completed without raising in either step; copy deleted;
  live bot confirmed still up afterward.
- No `src/` change in this commit, so requirement zero (nothing may degrade
  the app) is trivially satisfied — there is nothing here that can refuse a
  legitimate trade, because nothing production changed.

**safe_to_merge: true**
