# Independent verification: W6-18 (blind-run W6, survivor 83)

Commit under test: `21b75593e4c03f33f0ca213f10ea8770a2c55b2a` — "measure_lab_session:
refuse a zero step and a live chain on a past session", checked out detached
in my own worktree (`git checkout --detach 21b7559`) on top of parent
`adf4f1c` (Merge fix W2-5).

Survivor claimed fixed: `docs/audit/BLIND-RUN-BCD-W6.json` `survivors[83]`
(`unit: scripts`, `index: 16`, `location: scripts/measure_lab_session.py:76-78,
83-99, 121-127`, `final_severity: COSMETIC`, `severity: OPERATIONAL`),
concerning `scripts/measure_lab_session.py`: (a) `--step 0`/negative never
advances the `while at < session.close` replay loop, so it hangs forever; (b)
without `--chain`, the script fetches the *current* Cboe payload and
`_restamp` only rewrites `snapshot_ts`/`ingest_ts`, so `--day 2026-09-14` run
today silently replays today's spot/expiries onto a past session — exactly
the docstring's own example.

Files touched by the commit: `scripts/measure_lab_session.py` (modified) and
`tests/test_the_lab_session_script_hung_on_a_zero_step_and_restamped_todays_chain_onto_a_past_day.py`
(new, 15 test cases). No other file is touched.

## 1. ruff + full suite

- `ruff check src tests scripts` — **all checks passed**, matches the commit's
  claim.
- Full suite via `--junitxml` (`.venv/bin/python -m pytest -q -p no:randomly
  --junitxml=...`), counted by parsing the XML, not a summary line:
  **4654 tests, 0 failures, 0 errors, 9 skipped.** Matches the commit message's
  own numbers exactly.

## 2. Mutation-proving every added test

Ran only the new test file first (`pytest -q -p no:randomly
tests/test_the_lab_session_script_hung_on_a_zero_step_and_restamped_todays_chain_onto_a_past_day.py`):
15 passed as written.

Then, one defect at a time, edited `scripts/measure_lab_session.py` in place
(saving/restoring the original with `cp`), reran the relevant test(s), and
confirmed the file diffed clean back to the original afterwards:

1. **Step type reverted to plain `int`** (drop `_positive_int`): killed —
   `test_a_zero_or_negative_step_is_refused_before_it_can_loop_forever[0]`,
   `[-1]`, `[-15]` all fail (the mutated script reaches `_fetch` instead of
   exiting 2).
2. **Live-chain-on-a-past-session guard removed entirely**: killed —
   `test_a_live_chain_is_not_restamped_onto_a_past_session` and
   `..._onto_a_future_session` both fail (reach `_fetch` instead of exiting 2).
3. **Docstring example reinstated without `--chain`**: killed —
   `test_the_docstring_example_no_longer_replays_a_live_chain_onto_a_past_day`
   fails on the reinstated line.
4. **Over-strict guard** (refuse *any* explicit `--day`, even one naming
   today's or the weekend's own session): killed — 3 of the 5
   `test_a_live_chain_still_replays_onto_the_session_it_belongs_to` cases fail
   (today named explicitly, and both weekend cases that name Friday
   explicitly).

All 4 reinstated-defect mutations were caught by name-matched tests; restored
file diffed identical to the pre-mutation original each time (`diff
/tmp/measure_lab_session.py.orig scripts/measure_lab_session.py` empty,
confirmed after the last mutation). None of the 15 new tests are decorative —
every one of the four defect classes the commit claims to fix is killed by a
real assertion, not a tautology.

Decorative tests found: **0**.

## 3. Call-path trace from `tbot.app:main` to the fixed code

`grep -rn "measure_lab_session" src tests scripts` (excluding the new test
file itself) finds only the two docstring invocation lines inside
`scripts/measure_lab_session.py` itself. Nothing under `src/` or elsewhere in
`scripts/` imports it. `tbot.app.main` (src/tbot/app.py:5071) and `tbot.app.build`
(src/tbot/app.py:3978, which calls `rebuild_portfolio` at line 4947) have no
edge to this script at all — it is never imported, only ever run standalone
via `if __name__ == "__main__": raise SystemExit(main())`, and its own test
file loads it via `importlib.util.spec_from_file_location`, a separate module
object that plays no part in the production import graph.

This matters directly against tonight's near-miss instruction: the commit's
new raises (`argparse.ArgumentTypeError` inside `_positive_int`, and
`ap.error(...)` which itself calls `sys.exit(2)`) live entirely inside
`measure_lab_session.main`'s own `parse_args` call. Traced forward: nothing in
`src/`, `tests/`, or the rest of `scripts/` calls this module's `main`, so
there is no route from `tbot.app:main`, boot, or `rebuild_portfolio`'s replay
path through this code. The new raises cannot reach boot or a live cycle.

## 4. Live ledger replay (`rebuild_portfolio`, then `build()`)

Copied the live ledger **once**, from a `mode=ro` connection
(`sqlite3.connect("file:...tbot.sqlite3?mode=ro", uri=True)`) via
`Connection.backup()` into a scratch copy, then into a scratch
`TBOT_DATA_DIR` as `tbot.sqlite3`. Ran, in order:

- `tbot.storage.trades.rebuild_portfolio(conn, capital)` directly — **ok**:
  replayed 50 fills, cash $934.51, 0 open positions, no exception.
- `tbot.app.build({"TBOT_DATA_DIR": <scratch dir>})` — **ok**: returned an
  `Application` instance, no exception. The build logged (not raised) the
  system's own intended boot halt — `DESK HALTED AT BOOT` and "replay skipped
  3 cross-venue fill(s)" — which is existing, documented behavior for a
  Webull-held book replayed without `TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK=1`;
  it is unrelated to this commit's diff (`scripts/measure_lab_session.py` is
  not on this path at all, per §3) and is exactly the halt-not-substitute
  behavior the surrounding code comments describe as intentional.

Both replay steps completed with **no traceback**. Scratch copy of the ledger
(`.../scratchpad/tbot-replay-copy.sqlite3` and
`.../scratchpad/replay-data/tbot.sqlite3`) and the one-off replay script were
deleted immediately after. `git status --porcelain --ignored` in the worktree
afterward shows only ignored cache directories — no stray files.

## Verdict

- ruff: clean.
- Full suite: 4654 tests, 0 failures, 0 errors, 9 skipped.
- All 15 new tests are mutation-proven (4 distinct defect classes each killed
  by name-matched assertions); 0 decorative.
- Call path: `measure_lab_session.py` has no caller anywhere in `src/`,
  `tests/`, or the rest of `scripts/` other than its own `__main__` guard and
  its own test file's `importlib` load. The commit's new raises
  (`ArgumentTypeError`, `ap.error`→`SystemExit(2)`) are confined to that
  script's own `parse_args` and cannot reach `tbot.app:main`, boot, or
  `rebuild_portfolio`'s replay path.
- Live-ledger replay: `rebuild_portfolio` ok, `build()` ok, no traceback in
  either.

**safe_to_merge = true.**

No blocking findings.
