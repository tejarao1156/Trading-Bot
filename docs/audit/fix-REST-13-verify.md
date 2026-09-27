# Independent verification: fix REST-13

**Commit under test:** `1b02b04c3e59c781c5392433e16c5b097b72f489` — "Lab LIVE drift
detector checked two of eight gates: compare all eight with DEFAULTS"
**Claims to fix:** survivors[69] in `docs/audit/BLIND-RUN-REST.json` (W7#69).
**Verifier:** independent (did not author the fix). Verified in a detached
worktree checkout of the commit (`git checkout --detach 1b02b04`), not by
reading `fix-REST-13*` prose.

**Verdict: safe_to_merge = true.**

---

## 1. What the commit actually touches

```
src/tbot/research/lab_gates.py |  8 +++++---   (comment only — no LIVE value changed)
tests/test_strategy_lab.py     | 27 +++++++++++++++++++++++++++  (one new test)
```

`LIVE`'s eight field values are byte-identical before and after this commit.
Only the module comment above it changed (it now names the new test), and one
new test was added: `test_the_live_lab_profile_drift_detector_checked_two_of_eight_gates`.
No production behavior moves. This is a test-strength fix, not a logic fix.

## 2. ruff and full suite — real numbers, run twice

`ruff check src tests scripts`: **All checks passed!** (clean)

First full-suite run (nohup+disown, backgrounded from an ephemeral shell):
4640 tests, **2 failures**, 0 errors, 9 skipped, 172–183s.

The 2 failures were **not a regression in this commit**. Both are in
`tests/test_instance_lock.py`
(`test_the_log_never_learned_a_second_bot_had_tried_to_start` and
`test_main_never_acquired_the_lock_so_two_bots_could_trade_one_account`), and
both failed with `assert 75 == 0` — the process saw itself as
`_restartable_by_launchd()` (`os.getppid() == 1`) because my `nohup ... &
disown` launch, once its parent shell exited, was reparented to `launchd`
(pid 1) by the OS. `instance_lock.py`'s own docstring names this exact false
positive: *"an orphaned hand-run process reparented to pid 1 exits 75 to a
shell that has gone."* This is an artifact of how *I* launched the runner, not
of the code under test, and it is outside anything `lab_gates.py` or
`test_strategy_lab.py` touch.

I reran the full suite a second time, launched so its parent stays this
session's own subprocess supervisor (not reparented to init) — confirmed via
`ps -o pid,ppid` before and during the run (`ppid` stayed a live, non-1
process throughout):

**Second full-suite run: 4640 tests, 0 failures, 0 errors, 9 skipped, 172.645s.**
Matches the commit message's own reported numbers exactly (4640 / 0 / 0 / 9).

Junit XML for both runs kept at:
- `/private/tmp/.../scratchpad/rest13-full.xml` (first run, 2 env-artifact failures, for the record)
- `/private/tmp/.../scratchpad/rest13-full2.xml` (second run, clean — authoritative)

**ruff_clean: true. tests=4640, failures=0, errors=0 (second, authoritative run).**

## 3. The one added test — mutation-proven, not decorative

Only one test was added:
`test_the_live_lab_profile_drift_detector_checked_two_of_eight_gates` in
`tests/test_strategy_lab.py`. It compares all 8 non-`name` fields of
`lab_gates.LIVE` against `config.DEFAULTS` (via a `learning_act_threshold`
alias for `act_threshold`) and pins the field count at 8.

Mutation-tested each of the 8 fields independently: edited
`src/tbot/research/lab_gates.py`'s `LIVE = LabGates(...)` block one field at a
time to the "drifted" value the commit measured (the value that the *old*
two-field detector would have missed), ran only this test, confirmed it FAILS,
then `git checkout --` restored the file before the next mutation (confirmed
clean via `git status --porcelain -- src/tbot/research/lab_gates.py` after the
loop).

| field | original | drifted (defect reinstated) | test result |
|---|---|---|---|
| act_threshold | 0.40 | 0.44 | FAILED (rc=1) ✓ |
| single_leg_delta_min | 0.08 | 0.10 | FAILED (rc=1) ✓ |
| single_leg_delta_max | 0.65 | 0.70 | FAILED (rc=1) ✓ |
| min_open_interest | 200 | 150 | FAILED (rc=1) ✓ |
| min_premium | 0.50 | 0.25 | FAILED (rc=1) ✓ |
| max_concurrent_positions | 5 | 3 | FAILED (rc=1) ✓ |
| max_total_exposure_fraction | 0.95 | 0.60 | FAILED (rc=1) ✓ |
| daily_friction_budget_fraction | 0.05 | 0.10 | FAILED (rc=1) ✓ |

All 8/8 mutations were caught. **1 of 1 added test is genuinely
mutation-proven; 0 decorative.** File restored to the committed state after
each mutation and at the end of the loop (verified with `git status
--porcelain`, no diff).

I did not separately mutate the dataclass to add a 9th untracked field (that
would require editing both the dataclass and the desk-key map, a more
invasive change than a value literal); the `assert len(fields) == 8` line is a
plain, direct assertion exercised every normal run, not something that needs
its own defect-reinstatement.

## 4. Call-path trace: `tbot.app:main` → the fixed code

- `tbot/app.py` imports `from tbot.research.lab import StrategyLab` (only
  consumer of `StrategyLab` in `src/`) and builds it in `build()`:
  `lab = StrategyLab.build(...)` around line 4858, stored on `Application.lab`.
- Every cycle, `Application._run_lab_cycle` (around line 1406) calls
  `self.lab.run_cycle(view, now=now, capability_level=...)` — this **is** on
  the live cycle path, called from `run_once`/the main loop.
- `tbot/research/lab.py` is the only importer of `lab_gates`
  (`from tbot.research.lab_gates import EXPLORE, LIVE, SCHEDULED, LabGates,
  gates_for`, line 129). `BookSpec.gates()` (line 562) calls `gates_for(self.gates)`,
  which does a dict lookup in `PROFILES` (`{"live": LIVE, "explore": EXPLORE,
  "scheduled": SCHEDULED}`) — a book declaring `gates="live"` gets the `LIVE`
  profile whose values this commit's test now protects.
- **Every `LabBook`, regardless of its gates profile, is built with
  `broker=SimulatedBroker()`** (`LabBook.build`, line ~1653) — there is no
  code path from any lab book, including a `gates="live"` control book, to the
  real Webull broker or `Application`'s own order-submission path
  (`tbot.risk.order`, `OrderIntent`, the real `Engine`). Grepped
  `src/tbot/app.py` for `lab_gates` directly: zero hits — `app.py` never
  imports or reads `lab_gates` at all, only `StrategyLab`.
- Net: the fixed test protects a comparison constant (`lab_gates.LIVE`) that
  is read by exactly one place (`LabGates.config()`, called only from inside
  `StrategyLab`'s simulated-broker book construction) and by nothing on the
  real order path. "No order path reads LIVE" (the commit's own claim) is
  confirmed by trace, not merely trusted.
- `gates_for` raises `KeyError` on an unknown profile name, but this is
  pre-existing code untouched by this commit, and it did not fire during
  either the full suite or the live-ledger `build()` replay below (the lab
  built all 24 books without exception both times — see the boot log line
  `strategy lab: 24 books, 0 rows replayed from the journal`).

## 5. Live-ledger replay: `rebuild_portfolio`, then `build()`

Copied the live ledger **once**, source opened read-only (plain `cp`, no
write to the source): `~/.trading-bot/tbot.sqlite3` plus its `-wal`/`-shm`
sidecars, into an isolated scratchpad data directory (never
`~/.trading-bot` itself — every write from this replay landed in the copy's
directory, via `TBOT_DATA_DIR`/`TBOT_SQLITE_PATH` env overrides, so nothing
about the running live bot, its `.env`, or its plist was touched).

- **`rebuild_portfolio(conn, capital)` standalone:** ok. Replayed 46 fills,
  correctly skipped 3 pre-existing cross-venue fills (already-known, already
  documented `VenueMismatch` history from 2026-09-22 — logged, not raised, as
  designed), ending state `cash=$957.75, open_positions=0`. No exception.
- **`tbot.app.build(env=...)` (the full boot path, which itself calls
  `rebuild_portfolio` internally at line 4947):** ok — returned an
  `Application` instance, no exception, no traceback. It logged `strategy lab:
  24 books, 0 rows replayed from the journal` (lab construction — the
  `lab_gates` path — succeeded) and then logged `DESK HALTED AT BOOT`, an
  **existing, deliberate safety guard** (`SimulatedBroker` refusing to attach
  to a ledger that records real Webull fills unless
  `TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK=1` is set) — this is expected behavior
  for a replay run with no broker armed, is unrelated to `lab_gates.py`, and
  is logged as `ERROR`, not raised. `build()` still returned normally.

**boot_replay_on_ledger_copy: ok.**

The copied ledger (db + wal + shm, ~152MB) was deleted after the replay
(`rm -rf` on the scratchpad `ledger_replay` directory) — confirmed gone.

## 6. Today's near-miss — traced specifically

The near-miss note is about a new `raise` escaping into `rebuild_portfolio`/boot.
This commit adds **no new raise** anywhere (it only tightens a test
assertion and a comment). I still traced `rebuild_portfolio`'s own
`VenueMismatch` handling (pre-existing, not touched by REST-13) end to end in
the live-ledger replay above and confirmed it is caught inside
`rebuild_portfolio` (`except VenueMismatch as exc: refused.append(...)`) and
never escapes to `build()` — consistent with the comment already in that
function describing exactly this scenario.

## 7. Worktree hygiene

- `git status --porcelain --ignored` at the end of verification shows only
  ignored cache directories (`.pytest_cache/`, `.ruff_cache/`, `__pycache__/`
  dirs) — no stray tracked or untracked changes from this verification.
- `src/tbot/research/lab_gates.py` was mutated and restored 8 times during
  mutation testing; confirmed byte-identical to the committed version after
  the loop and again at time of writing this report.
- No branch was moved, merged, or rebased. HEAD stays detached at `1b02b04`.
- No order, cancel, amend, or preview was sent to Webull. No `.env`/plist
  edited. The live launchd service (port 8787) was not restarted, stopped, or
  reconfigured — only read-only `cp` of its ledger file, deleted afterward.

## Summary

| check | result |
|---|---|
| ruff check src tests scripts | clean |
| full suite (authoritative run, junitxml) | 4640 tests, 0 failures, 0 errors, 9 skipped |
| added tests, mutation-proven | 1 / 1 (0 decorative) |
| call path traced to boot/cycle entry | yes — lab-only, simulated broker only, no real order path reads LIVE |
| live-ledger replay (rebuild_portfolio, build()) | both ok, no raise |
| requirement zero (no legitimate trade can be refused) | not applicable — no behavior changed; LIVE's values are unchanged, this only strengthens a test |

**safe_to_merge: true.**
