# CR-1 (G1 inputs) — independent verification

Target: `be155e0` ("Fix CR-1 review finding: serve_book_at didn't catch the
real F4 two-source ambiguity"), checked out detached in my own worktree. Diff
reviewed is `bea9100..be155e0` (the parent commit before CR-1 through the
CR-1 fix), which is **100% additive** — six new files, zero lines changed in
any existing file:

```
research/__init__.py                               |   0
research/controlled_replay/__init__.py              |   0
research/controlled_replay/inputs.py                | 865 ++++++++++++
tests/controlled_replay/__init__.py                 |   0
tests/controlled_replay/test_inputs_point_in_time.py| 405 +++++++
tests/controlled_replay/test_inputs_support.py      | 274 +++++
6 files changed, 1544 insertions(+)
```

## 1. ruff and the full suite

- `ruff check src tests scripts research` — **all checks passed**, clean.
- Full suite, `--junitxml`, counted from the XML (never from a summary
  line): **5926 tests, 0 errors, 2 failures, 10 skipped** (410.6s).
- The 2 failures are both in `tests/test_instance_lock.py`:
  `test_the_log_never_learned_a_second_bot_had_tried_to_start` and
  `test_main_never_acquired_the_lock_so_two_bots_could_trade_one_account`.
  Both assert `outcome.exit_code == LOSER_EXIT_CODE` (0) and get 75
  (`LOCK_UNAVAILABLE_EXIT_CODE`) instead — `acquire_for_process` is reading
  this machine as "the service" when the test expects "not the service".
  **I reproduced this identically on `bea9100` (CR-1's parent, before any
  of CR-1's files exist)**, checking that commit out in this same worktree
  and rerunning `tests/test_instance_lock.py` alone. Same two tests, same
  failure. This is pre-existing and environment-specific to this exact
  machine (it also runs the real `ai.wybe.tbot` launchd service, and today
  had 20+ concurrent sibling verifier/builder agents' pytest runs
  contending for the same host) — not something CR-1 introduced. CR-1 never
  touches `instance_lock.py`, `app.py`, or any file these tests exercise.
  **Not attributed to this diff.**

## 2. Mutation-proving every Point-in-time test that exercises `inputs.py`

`tests/controlled_replay/test_inputs_point_in_time.py` holds 13 tests; all
13 are named-mistake tests for `inputs.py` (§3.2/§3.3/§3.4/§3.5/§3.9/§3.10
of the design). 11 of the 13 are exactly the §8 build-plan's named list for
this module (`test_the_arm_decided_on_the_wall_clock_not_the_replay_clock`
and `test_the_monotonic_budget_diverged_silently` are correctly *absent*
here — they belong to G2's `arm_runner.py`, not yet built). The other 2 are
supplementary defensive tests for the same §3.2 mechanism. I mutation-tested
all 13, one at a time (edit the named defect back in, run only that test,
confirm FAIL, `git checkout -- research/controlled_replay/inputs.py`,
confirm the full 38-test `tests/controlled_replay/` suite is green again
before moving to the next):

| test | defect reinstated | result |
|---|---|---|
| `test_a_snapshot_was_served_before_its_ingest_ts` | loosened the `ingest_ts <= at` visibility gate | FAILED as expected |
| `test_a_first_read_was_inferred_from_a_later_read` | same gate loosened | FAILED as expected |
| `test_a_key_whose_own_rows_disputed_their_source_was_served_anyway` | dropped the per-key multi-source refusal | FAILED as expected |
| `test_two_single_source_keys_close_but_not_tied_pick_the_newest` | reversed the newest-first key ordering | FAILED as expected |
| `test_two_sources_were_blended_into_one_served_snapshot` | disabled the F4 two-keys-in-one-cycle refusal | FAILED as expected |
| `test_the_served_book_lost_its_recorded_data_age` | recomputed `data_age_s` from `at` instead of carrying the row's own value | FAILED as expected |
| `test_a_bar_was_served_before_it_closed` | changed the bar gate from `end <= at` to `start <= at` | FAILED as expected |
| `test_the_replay_served_a_quote_fresher_than_live_saw` | dropped the `r.at <= at` quote visibility filter | FAILED as expected |
| `test_a_news_item_was_served_before_it_was_first_seen` | dropped the one-cycle `recorded_at` correction | FAILED as expected |
| `test_the_operator_config_differed_between_arms` | added a module-level cache that leaks a key across calls | FAILED as expected |
| `test_the_starting_ledger_carried_an_outcome_resolved_after_the_open` | disabled the point-in-time resolution-field reset | FAILED as expected |
| `test_a_phantom_simulator_fill_was_seeded_as_real` | disabled the phantom-venue fill drop | FAILED as expected |
| `test_the_two_arms_started_from_different_books` | moved `hash_seed` to run after per-arm column projection | FAILED as expected |

**13/13 genuine, 0 decorative.** Every named test fails when its named
mistake is reinstated and passes again once restored; the file is clean
(`git status --porcelain` empty) and the full `tests/controlled_replay/`
suite (38 tests) is green at the end.

I did not separately mutation-test the 25 tests in
`test_inputs_support.py` (not point-in-time / not named-mistake tests per
the task scope, e.g. bar-bucketing arithmetic, log-parser regexes,
median-vs-mean) — they read as ordinary correctness tests, not regression
guards, and are outside "every Point-in-time test in §8 that exercises
`inputs.py`".

## 3. Design match and requirement zero (switch off ⇒ unchanged)

`inputs.py` matches §3.1–§3.10 and the log-parser piece of §8 line by
line: `merge_cycle_stamps` (§3.1), `serve_book_at`/`session_solved_rate`
(§3.2/§3.8), `serve_bars_at`/`rebuild_bars_from_logged_quotes` (§3.3),
`serve_quote_at` (§3.4), `serve_news_at` (§3.5), `build_health_timeline`
(§3.6), `assign_log_dates`/`parse_*_line` (the log parser), and
`build_operator_config`/`build_seed_ledger`/`hash_seed` (§3.9/§3.10). It
never imports `tbot`, exactly as the module docstring and §8's layout
require ("never imports `tbot` at module import time, because the
orchestrator must not be pinned to either arm").

Requirement zero ("nothing may degrade the app... with the switch off the
bot must behave exactly as before") is satisfied **structurally, not just
behaviourally**: confirmed by `grep -rn "controlled_replay" src/ scripts/`
returning nothing — no file under `src/tbot` or `scripts/` references this
module at all. There is no switch yet because there is no caller yet (G1 is
inputs-only; the orchestrator that will eventually wire this in is G4, not
built). Since the diff modifies zero existing lines (see the stat above),
the running app is byte-for-byte identical before and after this commit.
No new regression test is needed for "switch off ⇒ unchanged" because
there is no code path yet by which this module could be reached — the diff
itself is the proof.

## 4. Call path from `tbot.app:main` — no path to a Webull-armed order

Traced: CR-1 touches only `research/controlled_replay/` and
`tests/controlled_replay/`. Neither `src/tbot/app.py`,
`src/tbot/broker/webull.py`, `src/tbot/broker/registry.py`, nor any other
file under `src/tbot` changed in this diff (confirmed via
`git diff bea9100 be155e0 --stat`). `research/controlled_replay/inputs.py`
imports only `dataclasses`, `datetime`, `hashlib`, `json`, `re`,
`collections.abc`, `typing` — no `tbot` import anywhere in the file. It is
not imported from `tbot.app:main` or from anywhere reachable from it.
**There is no path from Webull DATA credentials to any order call added by
this commit, because this commit adds no path to `tbot.app` at all.**

## 5. Ledger replay

Copied the live ledger **once**, `mode=ro` source, via
`sqlite3.connect("file:...?mode=ro", uri=True)` + `.backup()` into
`<scratch>/data_dir/tbot.sqlite3` (outside the repo tree, under my
session's `/private/tmp/.../scratchpad/`, never under
`.claude/worktrees/`, so `dotenv.find_dotenv`'s upward walk could not reach
the live `.env` two directories above the worktree even before I also
monkeypatched `dotenv.load_dotenv`/`find_dotenv` to no-ops). Ran a script
from that scratch directory (outside the repo tree), with `sys.path`
pointing at this worktree's `src`, an explicit minimal `os.environ` (no
`TBOT_ALLOW_WEBULL*`, no `TBOT_ALLOW_MARKETDATA`, no `TBOT_WEBULL_QUOTES`,
no `SUPABASE_DB_URL`, no OpenRouter key), and `TBOT_DATA_DIR` pointed at
scratch only:

- `tbot.__file__` resolved inside this worktree's `src`, not the main
  checkout (F12 guard held).
- `load_fills` read 53 fill rows from the copy; `rebuild_portfolio(conn,
  2000.0, fills=fills)` completed without raising: cash $1934.51, 0 open
  positions, 3 cross-venue phantom fills correctly skipped and logged
  (the same guard `rebuild_portfolio`'s own docstring describes for the
  2026-09-22 simulator-wiring-fault fills).
- `build(env=..., broker=None)` completed without raising: **`Application`
  built successfully.** With no venue armed and the ledger showing real
  open lots at `webull`, `build()` correctly refused to hand the engine a
  plain `SimulatedBroker` (which would silently write phantom fills into a
  real desk's ledger) and instead installed `StrandedBookBroker` —
  `connected=False`, the desk halted at boot, exactly as
  `StrandedBookBroker`'s own docstring specifies ("refuses to pretend").
  This is the *correct, safe* outcome for an unarmed replay against a real
  ledger, not a defect.
- No order was submitted, no model was called (`agent layer disabled by
  config: the deterministic path decides` — no OpenRouter key was set), no
  network call was attempted.
- Confirmed all of `build()`'s writes (`mirror_queue.db`, `lessons.json`,
  `trials.json`) landed in the scratch `data_dir`, never in the live
  `~/.trading-bot` (its own files' mtimes are all consistent with the
  still-running live bot, not with my replay run).
- **Deleted the copy** (`rm -rf` the scratch replay directory) before
  finishing.

**Result: ok.**

## 6. Worktree hygiene

`git status --porcelain --ignored` at the end shows only ignored
`__pycache__`/`.pytest_cache`/`.ruff_cache` directories — no stray tracked
or untracked file left over from this verification.

## Verdict

- ruff: clean.
- Full suite: 5926 tests / 0 errors / 2 failures, both reproduced
  identically on CR-1's own parent commit and traced to this specific
  machine's environment (launchd `ai.wybe.tbot` service context leaking
  into `acquire_for_process`), **not attributable to CR-1**.
- 13/13 point-in-time tests mutation-proven genuine, 0 decorative.
- Design match confirmed section by section; requirement zero holds
  structurally (zero existing lines touched, module entirely unwired, no
  `tbot` import).
- No path from Webull DATA credentials to any order call (none exists in
  this diff at all).
- Ledger replay (`rebuild_portfolio` + `build()`) against a real,
  mode=ro-copied, then-deleted ledger: **ok**, and the halt it produced is
  the designed-safe outcome, not a bug.

**safe_to_merge: true.**
