# Fix A2-16: independent verification

- **Commit under test:** `306b0c3`, checked out detached in worktree `wf_b82cd86a-f33-65`.
- **Branch history:** two commits on top of merge-base `617604c`:
  - `bda6d5b` adds the test file
  - `306b0c3` strengthens the old test
- **Claims to fix:** `survivors[78]` in `BLIND-RUN-A-2026-09-22.json`. That entry is a decorative test: `test_only_the_side_the_reading_expresses_is_ranked` stayed green with the signal desk's side filter deleted. It was graded COSMETIC.
- **Verifier:** independent. I did not write this fix. I ran the code; I did not rely on the author's report.
- **Location of these notes:** the requested path was the shared checkout's `docs/audit/fix-A2-16-verify.md`. This agent is isolated to its worktree and the harness refused that write, so the notes are in the worktree's `docs/audit/fix-A2-16-verify.md`. This file is the only untracked file in the worktree.

## Verdict

| check | result |
|---|---|
| `ruff check src tests scripts` | All checks passed |
| full suite (junitxml) | tests=3937, failures=0, errors=0, skipped=9 (3,937 `<testcase>` elements) |
| new or changed tests that fail when the defect is put back | 2 of 2 test functions (3 of 3 test ids) |
| decorative tests | 0 |
| call path from `tbot.app:main` | traced (see section 3) |
| live-ledger replay (`rebuild_portfolio`, then `build()`) | ok (see the caveat in section 4) |
| trial merge onto current `base_tsla` (`3e079e0`) | `git merge-tree --write-tree` is clean, rc=0 |
| **safe_to_merge** | **true** |

## What changed

The diff from `617604c` to `306b0c3` touches only tests. No file under `src/` changed.

- **`tests/test_signal_desk.py`**, `test_only_the_side_the_reading_expresses_is_ranked`:
  - The original assertions are kept.
  - The test now also calls `propose_signal_desk` with only the calls, then with only the puts.
  - For each run it asserts three things:
    - every leg is on the side its tag expresses;
    - a tag whose side is missing proposes nothing;
    - every cleared tag whose side is present still proposes (requirement zero).
- **New file `tests/test_the_side_filter_is_what_keeps_a_better_wrong_side_contract_out.py`:**
  - It is parametrized over `better` in {P, C}.
  - In its chain the wrong-side contract beats the right-side one on everything except side.
  - It pins its own premise: with the flow penalty alone, the wrong side would still be actionable. It then makes the same three assertions.

The files that the new test and the desk depend on did not change between `617604c` and `base_tsla`:
- `signal_desk.py`
- `decision.py`
- `lab_signals.py`
- `marketview.py`
- `test_conviction.py`
- `test_strategy_lab.py`

`git diff --stat` over those paths is empty.

## 1. Lint and suite

- **Lint:** `.venv/bin/python -m ruff check src tests scripts` printed "All checks passed!" (rc 0).
- **Suite command:** `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`, run from the worktree.
- **Result:** rc 0.
  - The junitxml `testsuite` reports tests=3937, failures=0, errors=0, skipped=9, time 156.8 s.
  - I counted the `<testcase>` elements myself: 3,937, with 0 failure, 0 error and 9 skipped.
  - The three target test ids are present and passing:
    - `test_only_the_side_the_reading_expresses_is_ranked`
    - `test_the_side_filter_is_what_keeps_a_better_wrong_side_contract_out[P]`
    - `test_the_side_filter_is_what_keeps_a_better_wrong_side_contract_out[C]`
- This matches the author's figure of 3,937.

## 2. Mutation proof

### Method

- All mutation runs used an isolated copy of `src/`, `tests/` and `pyproject.toml` in the scratchpad, so the worktree was never edited. The copy was deleted afterwards.
- For each mutation, the script rewrote `src/tbot/compute/signal_desk.py` in the copy and ran the target tests with junitxml. It then restored the file and checked that it was byte-identical to the worktree's copy (True).
- As well as the tests under verification, I ran the pre-fix version of the old test (`git show 617604c:tests/test_signal_desk.py`, saved as a separate module). This confirms the original finding.

### Results

The last column is the pre-fix old test, which is the survivor.

| mutation in `_best_intent` | old test, fixed | new [P] | new [C] | pre-fix old test |
|---|---|---|---|---|
| M0: control, unmutated | pass | pass | pass | pass |
| M1: `side_rows = list(rows)` (the defect) | **FAIL** | **FAIL** | **FAIL** | pass (decorative, as reported) |
| M2: `[...want...] or list(rows)` (fall back to the other side) | **FAIL** | **FAIL** | **FAIL** | pass |
| M3: `side_rows = []` (over-refusal) | **FAIL** (KeyError) | **FAIL** (requirement-zero assert) | **FAIL** (requirement-zero assert) | FAIL |
| M4: `want` inverted | **FAIL** | **FAIL** | **FAIL** | FAIL |
| M5: filter keeps the opposite side | **FAIL** | **FAIL** | **FAIL** | FAIL |

Failure messages under M1, quoted from the run:
- The fixed old test: "conviction_inverted expresses P and bought C with only C in the book".
- New [P]: "conviction reads up and bought a P".
- New [C]: "conviction_inverted reads down and bought a C".

Conclusions:
- **Both test functions guard the filter.** Both parametrized cases of the new test fail under every mutation.
- **The M3 row checks the refusal direction** (requirement zero). A "fix" that makes the desk propose nothing fails the new file, through its `fed <= set(by_tag)` assertion.
- **Decorative tests found: 0.**

### Checking the fixture's stated premise

The docstring makes two claims about the fixture. I checked both with a probe in the isolated copy.

- **Claim: the flow penalty alone lets the wrong side through.** Confirmed.
  - With `better="P"`, only a put reaches the desk.
  - `rank_contracts` without the filter scores that put at 0.2635 for `conviction` (reading "up"; flow_factor 0.35), and marks it actionable at bar 0.20.
  - It scores 0.7151 for `conviction_inverted` (reading "down"; flow_factor 0.95).
- **Claim: with the filter in place, each tag buys on its own side.** Confirmed.
  - With `better="P"`, the desk proposes `conviction_inverted`/P, `momentum_inverted`/P and `mean_reversion`/P.
  - With `better="C"`, it proposes `conviction`/C, `momentum`/C and `mean_reversion_inverted`/C.
  - No tag proposes on the wrong side.

## 3. Call path from `tbot.app:main`

1. `tbot.app.main` (app.py:4779) calls `app = build()`. It then calls `app.run_once()` for `--once`, or starts the serve loop for `--serve`.
2. `build()` (app.py:3724) constructs `Engine(... propose=_make_proposer(config, dashboard, drive_log) ...)` at app.py:4680 and 4704.
3. Each cycle, `Engine.tick` (engine.py:797) calls `intents = self.propose(snapshot, clusters, result)` at engine.py:1242.
4. The closure returned by `_make_proposer` (app.py:3108) calls `propose_signal_desk(view=..., rows=rows, ...)` at app.py:3307, inside a `try/except`.
5. `propose_signal_desk`, in its per-signal `try/except`, calls `_best_intent`. The filter under test is there: `side_rows = [r for r in rows if r.right == want]` at signal_desk.py:272.

The change does not reach boot or replay:
- No `src` file changed and no new `raise` was added.
- `rebuild_portfolio` and `build()` never call `propose_signal_desk`.

Upstream and downstream:
- **Writer:** `_candidate_universe` supplies `rows` on every cycle, and `lab_signals.reading_for` supplies the reading inside the desk.
- **Reader:** the risk engine, which receives the intents through `_make_proposer`. The note goes into `result.errors`, which the dashboard shows.
- **Restart:** the filter persists nothing, so a restart does not change it.
- **Venue:** the filter does not depend on the venue. The tests pass `venue_is_remote=None`.

None of this changed in this group.

## 4. Live-ledger replay

### Procedure

- The script ran with its working directory set to the worktree, which has no `.env`. I removed the `TBOT_*`, `WEBULL*` and `PG*` variables from its environment, then set `TBOT_DATA_DIR` to `<worktree>/_replay_a216`.
- I copied the ledger **once** from `~/.trading-bot/tbot.sqlite3`, opened as `mode=ro` through the sqlite backup API: 120,643,584 bytes.
- I confirmed that `tbot` was imported from the worktree's `src`.

### Results

- **`build()`: ok.** It returned an `Application` without raising. Inside it, the call `rebuild_portfolio(conn, capital)` at app.py:4659, which opens the ledger through `tbot.storage.db.connect` (row_factory `sqlite3.Row`), logged "replayed 46 fills from the ledger: cash $957.75, 0 open".
- **Known 2026-09-22 cross-venue fills:** it logged the 3 simulator fills and skipped them, as expected. It did not raise.
- **Boot halt:** it logged the expected "DESK HALTED AT BOOT" line. This process had no Webull armed, so the venue-book guard refused the simulator. That is correct behaviour.

### Caveat: my first standalone `rebuild_portfolio` call failed

- The error was `TypeError: tuple indices must be integers or slices, not str` in `load_fills`.
- The cause was my harness, not the code: my script opened the copy with a bare `sqlite3.connect`, which has no `row_factory`. The production path always opens it through `connect()`, which sets `sqlite3.Row` (db.py:87).
- I did not re-copy the ledger, because the instructions allow one copy.
- The `rebuild_portfolio` evidence therefore comes from the production call inside `build()`: 46 fills, $957.75, 0 open, no traceback.
- That matches the figures the A-5 verifier recorded for this ledger. This change touches no `src` file, so it cannot alter them.

**Replay result: ok.**

The copy directory `_replay_a216/` was deleted by the script's `finally` block (confirmed: "copy deleted: True").

## 5. Safety and cleanup

- The live bot, launchd, `.env` and the plists were not touched.
- No order was placed, cancelled, amended or previewed.
- I opened the live ledger only with `mode=ro`, and only once.
- I deleted:
  - the isolated mutation copy;
  - my scratch scripts (`suite.sh`, `mutate.py`, `replay.py`);
  - the junitxml and log files;
  - the worktree's `.ruff_cache` and every `__pycache__`.
- `git status --porcelain --ignored` in the worktree shows only this notes file at `306b0c3`.
- Scratchpad files belonging to other agents were left alone.
