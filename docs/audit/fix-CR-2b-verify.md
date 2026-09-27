# Independent verification: CR-2b, ROUND 2 second attempt (four decorative tests)

**Verifier scope.** Group G2 (§8 of `docs/audit/DESIGN-controlled-replay.md`) — seams
(`research/controlled_replay/seams.py`) and the arm runner
(`research/controlled_replay/arm_runner.py`) — as re-derived by commit
`9f7e548ae99d19be657bcb36e705abdce1905e37`, checked out detached in this
worktree. That commit's own claim: four named tests in
`docs/audit/fix-CR-2b-round2-required.md` were decorative (passed with their
named defect reinstated because they asserted something already covered by
another assertion, not the property their name claims); this commit changes
only the four tests, never the implementation. I did not read the round-2
brief or trust the commit message's claim — everything below was run.

Commit under test: `9f7e548` "Fix CR-2b round 2 (second attempt): make the
four decorative tests genuine" (parent: `a4dd241` merge of `008b7af`, which
carries CR-2b's original G2 seams/arm-runner code onto `base_tsla`).

`git diff --stat` between the pre-round-2 state (`2c4384c`, main branch tip
at launch) and `9f7e548` for `research/controlled_replay/` and `tests/`
confirms the round-2-second-attempt commit itself touches only
`tests/controlled_replay/test_arm_runner.py` (+72/-... in 4 tests) and
`tests/controlled_replay/test_seams.py` (+58/-... in 4 tests) — no
implementation file changed in this commit. `src/` and `scripts/` are
untouched by the whole CR-2b lineage (`git diff --stat 2c4384c 9f7e548 --
src/ scripts/` is empty).

---

## 1. `ruff check` and full suite (real numbers, via `--junitxml`)

```
ruff check src tests scripts
All checks passed!
```

Full suite, foreground, `--junitxml`:

```
tests=6074  failures=0  errors=0  skipped=10  time=441.942s
```

Parsed from the XML `<testsuite>` attributes, not from a summary line.
10 skips is consistent with the commit message's "10 pre-existing skips."

**ruff_clean = true. 6074 tests, 0 failures, 0 errors.**

## 2. Mutation-proving the four tests this commit changed

For each of the four, I reinstated exactly the defect the commit message
names, ran only that test, confirmed it failed, then restored the file
(`git diff --stat` was empty again after every restore, confirmed
individually and at the end).

### a. `test_the_monotonic_budget_diverged_silently_resets_between_cycles`
**Defect reinstated:** removed `self._offset = 0.0` from
`MonotonicHarnessClock.__enter__` (`arm_runner.py`), so the offset leaks
between cycles instead of resetting.
**Result:** FAILED — `assert result2.monotonic_elapsed_s == pytest.approx(5.0)`
→ `10.0 == 5.0 ± 5.0e-06`, exactly the "10.0s instead of 5.0s" the commit
message describes.
**Verdict: GENUINE.**

### b. `test_boot_builds_frozen_at_the_boot_instant_and_installs_the_recorded_chain_fetch`
**Defect reinstated:** commented out `seams.install_seams(targets, adapters,
probe=probe)` inside `ArmRunner.boot` (`arm_runner.py`).
**Result:** FAILED — `run_cycle` reaches `_FakeRouter._live_fetch`, which
raises `AssertionError("the live (unreplaced) chain fetch must never be
called")`, propagating out of the test.
**Verdict: GENUINE.**

### c. `test_install_seams_raises_before_touching_anything_when_several_seams_are_missing`
**Defect reinstated:** reordered `install_seams` (`seams.py`) to install every
seam not in `probe.missing` *before* calling `probe.require()`, instead of
requiring first.
**Result:** FAILED — `assert targets.bar_intraday_client.fetch is
original_bar_fetch` fails: the present-and-adapted `bar_intraday_fetch` seam
was overwritten with the recorded adapter before the raise, exactly the
half-installed state the test's docstring describes.
**Verdict: GENUINE.**

### d. `test_build_dataclass_from_mapping_rejects_a_non_dataclass`
**Defect reinstated:** removed the explicit
`if not dataclasses.is_dataclass(cls): raise TypeError(...)` guard in
`build_dataclass_from_mapping` (`seams.py`).
**Result:** FAILED — `pytest.raises(TypeError, match=r"_AcceptsAnyKeyword.*is
not a dataclass")` does not match; the actual message is
`dataclasses.fields()`'s own "must be called with a dataclass type or
instance", not the guard's wording.
**Verdict: GENUINE.**

**4 of 4 mutation-proven genuine, 0 decorative.** The commit's own claim
("All four were mutation-proven... The code under test was correct
throughout; only the tests changed") is confirmed by an independent run, not
taken on the report's word.

After each reinstatement the file was restored and `git diff --stat` was
empty; the full `tests/controlled_replay/` suite (54 tests, all 18 of CR-2b's
G2 tests plus the inputs/support tests) was re-run clean at the end.

## 3. Matches its design section; switch OFF is unchanged

- `SEAM_NAMES` in `seams.py` is exactly §4.2's list (`ChainRouter.fetch`,
  `ChainSelection`/`ChainAttempt` shape, `dashboard.chain_router`, the two
  bar clients, the quote client, `spot_rotation.sources`,
  `engine.fetch_news`, the `SourceHealth` API, `set_rates`, the `Broker` ABC
  methods) plus F11's `run_once`/`tick`/`build`, in the design's own prose
  order.
- `install_seams` is fail-closed exactly as §4.2 requires ("A missing seam
  makes the segment INVALID... never replaced by a guess... nothing is
  installed at all"), and mutation test (c) above proves the fail-closed
  ordering is load-bearing, not decorative.
- `ArmRunner.boot` matches §4.2/§3.1: probes `build` first, builds
  *inside* `isolation.frozen_clock(at)` (so `_seed_todays_spend` sees the
  boot instant, per §3.1), then probes and installs everything else before
  returning a runner.
- `ArmRunner.run_cycle` matches §4.3 (freezes the clock for the whole call,
  rejects `visible_at > at` before the clock is even frozen — H8) and §4.4
  (`MonotonicHarnessClock` entered *after* `frozen_clock`, patching over
  freezegun's own `monotonic`/`perf_counter`, for the reason the module's
  own docstring gives: entering it first would let freezegun's later
  `freeze_time` silently overwrite the harness clock's patch).

**Requirement zero (nothing may degrade the app; switch OFF behaves exactly
as before).** `research/controlled_replay/` is a standalone package that:
  - is **never imported anywhere in `src/` or `scripts/`**
    (`grep -rn "research.controlled_replay\|import research" src/ scripts/`
    → no matches), and
  - **never imports `tbot`** itself (`grep -n "^import tbot\|^from tbot"
    research/controlled_replay/{arm_runner,seams}.py` → no matches, matching
    both files' own module docstrings).
  `git diff --stat 2c4384c 9f7e548 -- src/ scripts/` is empty — not one byte
  of `app.py`, `engine.py` or anything else the live bot runs was touched by
  this commit or by the CR-2b lineage that led to it. There is no "switch" to
  turn off because the harness has no wire into the running app at all; the
  full suite (including every `src/`-path test) passing unchanged **is** the
  switch-off proof, and it is stronger than a flag defaulting to off would
  be.

## 4. Call path from `tbot.app:main` — no path to any order call

- `tbot.app:main` is at `src/tbot/app.py:5621`. Nothing under `src/` or
  `scripts/` references `research.controlled_replay` (§3 above), so there is
  no forward path from `main()` into this commit's code.
- The reverse direction is equally closed: neither `arm_runner.py` nor
  `seams.py` mentions `webull` at all (`grep -in webull
  research/controlled_replay/{arm_runner,seams}.py` → no matches), and
  neither imports `tbot`, so there is no path from this code to
  `WebullBroker`, `webull.trade`/`TradeClient`, or any `submit`/`cancel`
  order call.
- Within `seams.py` itself, `SeamTargets.broker_cls` and the `_probe_broker_abc`
  probe only use `getattr`/`callable` introspection against the ABC's method
  *names* (`submit`, `cancel`, `get_order`, `reconcile`) — nothing ever
  calls one. `_install_broker_abc` is a documented no-op ("The ReplayBroker
  is already built... nothing to install here").
- Confirmed live: my own process's environment had no
  `TBOT_ALLOW_WEBULL*` set (checked before running anything), so
  `_WEBULL_ARMED_AT_START` (fixed at `tbot.app` import time, per F13) was
  `False` for every run in this verification, including the ledger replay in
  §5 below; `_live_broker` returned `None` and the boot chose
  `StrandedBookBroker` (see §5's log), never a live venue adapter.

**No path from Webull DATA credentials to any order call, in either
direction, through this commit's code.**

## 5. Live ledger replay: rebuild_portfolio, then build()

Copied `~/.trading-bot/tbot.sqlite3` **once**, via SQLite's backup API against
a `mode=ro` source connection (`sqlite3.connect("file:...?mode=ro", uri=True)`
→ `.backup(dst_conn)`), into a scratch data dir inside this worktree
(`.replay_scratch/tbot.sqlite3`), never opening the live file for writing.

- **`rebuild_portfolio` (direct, standalone read):** ran clean —
  0 open positions, cash $24,934.51 (25,000 starting minus the day's
  committed premium). No raise.
- **`build({"TBOT_DATA_DIR": ".replay_scratch", "TBOT_DRY_RUN": "true"})`:**
  ran clean to completion, no traceback. Log output shows exactly the
  documented degraded-mode path: the venue guard (CLAUDE.md §6 "reconcile
  with the venue before any new decision") skipped 3 cross-venue fills (the
  known 2026-09-22 simulator/webull shape from `DEF-5`/F14), then correctly
  refused to let a simulator trade a book with real webull-held lots and
  **halted the desk at boot** (`StrandedBookBroker`), rather than silently
  booking phantom fills or crashing. This is a cycle-never-raises,
  reconcile-before-deciding outcome, not a failure of the replay.
  `app.close()` also completed cleanly.

**Replay result: ok** (both stages completed without raising; the halt is
the correct, documented degraded mode for a stranded book, not an error).

**Cleanup:** `.replay_scratch/` (containing the one-time copy) was deleted
with `rm -rf` before finishing. `git status --porcelain --ignored` in this
worktree shows nothing after cleanup (pycache/ruff-cache generated by this
session's own runs were also removed).

## 6. Verdict

| check | result |
|---|---|
| ruff check | clean |
| full suite | 6074 tests, 0 failures, 0 errors, 10 skips |
| 4 changed tests mutation-proven | 4/4 genuine, 0 decorative |
| matches design §8 G2 | yes |
| switch OFF / requirement zero | yes — code has zero reach into `src/`, `src/` diff is empty |
| Webull DATA → order call path | none, either direction |
| ledger replay (rebuild_portfolio, build()) | ok |

**safe_to_merge = true.**

No blocking findings. The round-2 second attempt genuinely closes the four
decorative tests named in the round-2 brief; nothing else in scope regressed.
