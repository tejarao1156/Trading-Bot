# Fix W5-2: independent verification

**Verdict: NOT SAFE TO MERGE as it stands. One blocking item is open (B1).**

B1: the fix to survivor 60 stops at the server string. The page legend that every operator reads beside the table still says CLOSE means "within one volatility re-weight of" the bar. The new CLOSE case also contradicts the legend's own definition of CLOSE as "under" the bar. No test covers the legend.

The production code change passed every other check:

- ruff is clean and the full suite is green.
- All 5 added tests fail when their defect is put back. None is decorative.
- The changed code is reached from `tbot.app:main` on every `/api/contracts` and `/api/potential` request.
- The live-ledger replay is ok, and it matches the live bot to the cent.

The diff adds no `raise`.

**What was verified**
- **Commit:** `72dee19`, one commit on `base_tsla` = `1940b0b`. HEAD was detached at `72dee19` in worktree `wf_dab13733-e67-12`.
- **Claimed targets:** survivors [42, 60] in `docs/audit/BLIND-RUN-BCD-W5.json`.
- **Files changed:**
  - `src/tbot/web/buystate.py`: +44/-10
  - `tests/test_buystate_engine_agreement.py`: new, 5 test functions
- **Where this file is:** the worktree. The worktree isolation refused a write to the main checkout's `docs/audit/`, so this is `<worktree>/docs/audit/fix-W5-2-verify.md`.

| check | result |
|---|---|
| `ruff check src tests scripts` | **All checks passed!** (exit 0) |
| Full suite (`-p no:randomly`), counted from `--junitxml` | **4,282 testcases, 0 failures, 0 errors, 9 skipped** (364.5 s, exit 0) |
| Added tests that fail with their defect reinstated | **5 of 5** |
| Decorative added tests | **0** |
| Call path from `tbot.app:main` | traced (section 3) |
| New `raise` in the diff | none |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **ok / ok**. Cash $957.75, 0 open, 0 shorts, 0 non-int quantities. `/api/contracts` and `/api/potential` return 200 on the booted state |
| **blocking open** | **1** (B1) |
| **safe_to_merge** | **false** |

## 1. Lint and suite

- **Interpreter:** `.venv/bin/python`, called by a relative path from the worktree.
- **Which code the tests ran:** `pyproject` sets `pythonpath = ["src", "."]`, so pytest imports the worktree's `src`.
  - A plain `python -c "import tbot"` resolves to the **main checkout's** `src`. That is why the replay script ran with `PYTHONPATH=src` and asserted the module path.
  - The mutation runs below prove that pytest used the worktree source: changing the worktree file changed the results.
- **Suite result:** 4,282 `<testcase>` elements, 0 `<failure>`, 0 `<error>`, 9 `<skipped>`, counted by parsing the junit XML. The five new tests are present in it.

## 2. Mutation proof

For each mutant I rewrote `src/tbot/web/buystate.py` from a saved original, applied the mutant, and ran three files: `tests/test_buystate_engine_agreement.py`, `tests/test_buystate.py` and `tests/test_web.py`. I then restored the original. `cmp` against the saved original confirmed the restore, and the restored source passed 63 of 63 tests in those files (counted by junit).

| mutant | what it reinstates | tests that FAIL |
|---|---|---|
| M1 | finding 42: the `conf >= threshold and not signal.is_actionable` gate replaced by `if False:` | `test_a_hold_lifted_over_the_bar_by_a_volatility_reweight_is_never_painted_buying`, `test_a_hold_that_reads_over_the_bar_only_after_rounding_is_never_painted_buying`, `test_buying_agrees_with_the_proposers_own_gate_on_every_published_signal`, `test_close_never_claims_a_volatility_reweight_could_carry_a_hold_over_the_bar` |
| M2 | finding 60: both the old CLOSE ("within one volatility re-weight") and the old NO ("out of reach of a favourable volatility read") wordings | `test_close_never_claims_a_volatility_reweight_could_carry_a_hold_over_the_bar` |
| M2c | the old CLOSE wording only | same test |
| M2n | the old NO wording only | same test |
| M3 | an over-broad guard, `if conf >= threshold:`, which withdraws BUYING from every signal (requirement zero) | `test_an_actionable_signal_over_the_bar_still_reads_buying`, `test_buying_agrees_with_...`, plus 3 pre-existing tests in `test_buystate.py` and 2 in `test_web.py` |
| M4 | the guard keyed on `not signal.quantity` instead of `is_actionable` | **none** (see below) |

**Per test:**
1. `test_a_hold_lifted_over_the_bar_by_a_volatility_reweight_is_never_painted_buying`: fails under M1. **Guards.**
2. `test_a_hold_that_reads_over_the_bar_only_after_rounding_is_never_painted_buying`: fails under M1. **Guards.**
3. `test_an_actionable_signal_over_the_bar_still_reads_buying`: passes under M1, which is expected because it is the other-direction test. It fails under M3, the over-reach it exists to catch. **Guards.**
4. `test_buying_agrees_with_the_proposers_own_gate_on_every_published_signal`: fails under M1 and M3, so it guards both directions. **Guards.**
5. `test_close_never_claims_a_volatility_reweight_could_carry_a_hold_over_the_bar`: fails under M2, M2c, M2n and M1. **Guards** the server strings only. It does not see the page legend (B1).

**Survivor M4, not blocking.** It differs from the fix only for a signal where `action="buy"` and `quantity == 0`, which the proposer drops anyway as "sized to zero", or a hold with `quantity > 0`, which does not occur. It is effectively an equivalent mutant.

## 3. Call path from `tbot.app:main`

The bot runs the trading loop and the web server together.

**The writer, which runs every cycle:**
1. `pyproject [project.scripts] tbot = "tbot.app:main"`.
2. `main` (app.py:4779) calls `build()` (app.py:3724). `build()` gives the engine `propose=_make_proposer(config, dashboard, drive_log)` (app.py:4704).
3. With `--serve`, `main` calls `_serve` (app.py:5064). `_serve` starts the supervised `tbot-loop` thread and then runs `uvicorn.run(create_app(app.dashboard))`.
4. Each cycle, `run_once` leads to `Engine` calling `self.propose(...)` (engine.py:1305).
5. `propose` (app.py:3140) calls `rank_contracts(..., act_threshold=)` and then `apply_volatility(..., act_threshold=)`. It then publishes `state.signals`, `state.signals_threshold = act_threshold` and `state.signals_cap` (app.py:3536-3539).
6. The proposer's own first gate is `if not sig.is_actionable: dropped["below threshold"]` (app.py:3562). The fix reads that same predicate (`ContractSignal.is_actionable`, decision.py:510) instead of re-deriving it.

**The reader, which runs on every request:**
1. `create_app` (api.py:3384) serves `/api/contracts` (api.py:4466) and `/api/potential` (api.py:3981).
2. Both call `_buy_context` (api.py:1297), which reads the published signals, threshold and cap together from one `CycleView`, and then `_week_row` (api.py:1246).
3. `_week_row` calls `buy_state` (buystate.py), which reaches the new guard at buystate.py:185.

The threshold is the same `act_threshold` the engine decided with. The fallback `_threshold_in_force` applies only when no cycle has published, and then `signals` is empty too.

**Where the reader is visible:**
- `index.html` fetches both endpoints (lines 2514 and 2524).
- `buyCell` renders `b.label` with `b.why` as the tooltip (line 1716).
- The potential and contracts tables print `b.why` (lines 2135 and 2201).
- The legend is `buyLegend` (lines 1800-1823).

**Across a restart:** `state.signals` is memory-only. At boot, `/api/contracts` returns `{"available": false}` and `/api/potential` returns `no chain yet` until the first cycle publishes. I observed both on the replayed build.

**Which venue is asking:** not applicable. The function is dashboard-only and reads no per-venue state. Nothing that places an order reads `BuyState`, so this change is not on the trading path.

**New raises:** none. `buy_state` gained one extra `return`. The diff touches no boot or replay path.

## 4. Live-ledger replay

1. **Copy.** I copied `~/.trading-bot/tbot.sqlite3` once, from a `mode=ro` URI connection through `sqlite3.backup`, to `<worktree>/_replay_data/`. The copy was 122,339,328 bytes.
2. **Import check.** The script asserted that `tbot.__file__` is under the worktree's `src/`.
3. **`rebuild_portfolio(tdb.connect(copy), 1000.0)`: ok.**
   - It logged `replayed 46 fills from the ledger: cash $957.75, 0 open`.
   - Cash was 957.75, with 0 open, 0 shorts and 0 non-int quantities.
   - It also logged the 3 known cross-venue simulator fills as refused. That is pre-existing.
4. **`build({TBOT_DATA_DIR: copy dir, TBOT_DRY_RUN: true})`: ok.**
   - It returned an `Application` whose broker was `StrandedBookBroker`, with `DESK HALTED AT BOOT`. That is the designed guard for a Webull ledger with no credentials.
   - `TestClient(create_app(app.dashboard))` returned 200 for `/api/contracts` and 200 for `/api/potential`.
5. **Cross-check.** A read-only `GET :8787/api/account` gave cash 957.7500342, which matches to the cent.
6. **Cleanup.** The copy and its directory were deleted.

## 5. Blocking item

**B1: finding 60 is fixed on the server string and left in place on the page the operator reads.**

`src/tbot/web/static/index.html:1807` (`buyLegend`) still renders:

    ["CLOSE",  "CLOSE", `under ${t}, but within one volatility re-weight of it`],

- **Why it matters.** The survivor's stated consequence is that "the operator is told a favourable volatility read could produce an order". That consequence is unchanged, because the legend makes exactly that claim on every render of the contracts table.
- **The fix adds a second contradiction.** It creates a new CLOSE case where the score reads at or over the bar: a hold lifted to 42% against a 40% bar. The legend defines CLOSE as "under ${t}", so a CLOSE row at 42% sits beside a legend that says CLOSE means under 40%.
- **No test catches it.** No test reads the legend text, so it would survive any future change the same way.
- **Remedy.**
  - Reword the legend line to match the new server wording. For example: "near the bar, or reading over it while the engine holds; needs its own score to clear on a later cycle".
  - Add a test named after the mistake that asserts the served `index.html` has no "volatility re-weight" claim in the CLOSE legend.
  - No change to `buystate.py` is needed.
- **File ownership.** If `index.html` belongs to another group in this wave, the item must be handed to that group rather than dropped.

## 6. Non-blocking observations

1. `tests/test_buystate.py:73-76`: the docstring of `test_just_under_the_bar_reads_as_close_not_as_no` still states the refuted premise, "the weakest score a favourable volatility read could still carry over the bar". The assertions are still valid because the numeric boundary did not change. The prose is now wrong.
2. **Rows withdrawn by the new guard are still listed.** The hold-over-the-bar case returns CLOSE, and CLOSE is in `CONSIDERED`, so these rows stay in the potential box. That is defensible, because they are near the bar, and it matches the survivor's own suggested guard.
3. **Not checked on live data.** A read-only `GET /api/signals` on the live bot returned an empty body within 5 s (pre-market, 07:32 ET), so I did not count how often a hold reads at or over the bar on today's live data.

## 7. Hygiene

- The source was restored after every mutation (`cmp` against the saved original), and `git diff` is empty.
- I deleted:
  - the ledger copy and `_replay_data/`;
  - the mutation script and the saved original;
  - the junit files;
  - `.ruff_cache`, `.pytest_cache` and every `__pycache__` in the worktree.
- After cleanup, `git status --porcelain --ignored` shows only this notes file.
- Other agents share the session scratchpad. While I worked, another agent overwrote the three files I had put there: `mutate.py`, `replay.py` and `full.xml`.
  - The `full.xml` there now reads `tests="4332"` with a different timestamp. My own parse had been taken earlier, from my run (`tests="4282"`, timestamp 06:30:26, with the five new tests present).
  - I left those three files in place because they now belong to that agent.
  - The replay output above came from my own script: its print markers were in the output.
- Nothing was placed, cancelled, amended or previewed at any venue. The live bot was only read, with GET requests to `/api/account` and `/api/signals`.
