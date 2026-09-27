# Independent verification: fix group W6-10

Commit under test: `87dfaf6c246f5101d1e7451019fc5c8ae08afc25` — "Stop the lab's
control book claiming desk parity it does not have (W6-10)", checked out
detached in my own worktree at
`.claude/worktrees/wf_2d53f486-b0c-53`. Claims to fix `survivors[51]` in
`docs/audit/BLIND-RUN-BCD-W6.json` (`lab-parts` unit index 12, COSMETIC,
`src/tbot/research/lab_signals.py:116-117`, "conviction default
chart_cap=1.0 and 'combined exactly as the desk combines it'").

Files touched by the commit: `src/tbot/research/lab.py`,
`src/tbot/research/lab_signals.py`,
`tests/test_the_lab_control_claimed_desk_parity_while_its_chart_ran_uncapped.py`
(new, 92 lines).

I did not read the author's own report before running any of the below.

## 1. ruff and full suite

- `ruff check src tests scripts` — **All checks passed!**
- Full suite via `--junitxml` (run properly backgrounded via the harness, not
  a manual `&`, after an earlier manual-`&` attempt gave two false failures —
  see note below): **4,515 tests, 0 failures, 0 errors, 9 skipped.** Matches
  the author's claimed numbers exactly.

**False-failure note, not a defect in the fix.** My first attempt ran pytest
with a bare `command &` in the Bash tool. Two `tests/test_instance_lock.py`
tests then failed:
`test_main_never_acquired_the_lock_so_two_bots_could_trade_one_account` and
`test_the_log_never_learned_a_second_bot_had_tried_to_start`, both because
`main(["--once"])` exited 75 instead of the expected `LOSER_EXIT_CODE` (0).
Cause: `_restartable_by_launchd()` in `src/tbot/ops/instance_lock.py` treats
`os.getppid() == 1` as "this is the launchd service," and my backgrounded
shell had been reparented to pid 1 when its parent returned control to me.
Rerunning those two tests in the foreground passed immediately, and the full
suite rerun through the harness's own backgrounding (which does not orphan
the process) reproduced the author's clean 4,515/0/0/9 result. Neither
`lab.py` nor `lab_signals.py` nor `instance_lock.py` interacts with this
fix's code, so this was purely an artifact of how I invoked pytest the first
time, not something the fix broke.

## 2. Mutation-testing every test the commit added

File: `tests/test_the_lab_control_claimed_desk_parity_while_its_chart_ran_uncapped.py`,
4 test functions (5 cases counting the `@pytest.mark.parametrize`). For each,
I reinstated the pre-fix code by hand, ran the single named test, confirmed
it failed with an assertion tied to the reinstated defect, then restored the
file and confirmed `git diff --stat` was empty before moving to the next.

1. **`test_the_conviction_control_claimed_to_combine_exactly_as_the_desk_while_its_chart_ran_uncapped`**
   — reinstated the old `_SIGNAL_RULES["conviction"]` rule text
   ("...combined with the chart path exactly as the desk combines them...").
   Test failed: `AssertionError: lab._SIGNAL_RULES['conviction'] still claims
   desk parity it does not have`. Restored, then reinstated the old
   `lab_signals.conviction` docstring alone (rule text left fixed). Test
   failed again: `AssertionError: lab_signals.conviction docstring still
   claims desk parity it does not have`. Restored. **Genuinely guards, both
   legs.**

2. **`test_the_conviction_signal_defaulted_its_chart_cap_to_uncapped`** —
   reinstated `chart_cap: float = 1.0` (the old default). Test failed:
   `AssertionError: conviction() defaults chart_cap to 1.0`. Restored to the
   required-keyword form. **Genuinely guards.**

3. **`test_the_lab_and_the_desk_caps_really_do_split_the_same_chart_only_cycle`**
   — this test doesn't touch docstrings or the signature, so I mutated the
   behaviour it actually depends on: changed
   `paths.append(chart_path(view.chart, cap=chart_cap))` to hardcode
   `cap=1.0`, i.e. reintroduced "always uncapped" underneath a signature that
   still demands the keyword. Test failed:
   `AssertionError: the fixture must be one the desk refuses and the uncapped
   lab clears` (desk reading came back at 0.776, well past the 0.40 bar, once
   its cap stopped doing anything). Restored. **Genuinely guards** — it is
   the one test in this group that would have caught a "fixed the label, not
   the number" regression, which is exactly the risk on a text-only fix.

4. **`test_reading_for_still_hands_the_callers_cap_to_the_control`**
   (parametrized `[1.0, DESK_CAP]`) — unaffected by the cap=1.0 mutation
   above (both sides of its comparison go through the same mutated
   `conviction`, so they stayed equal to each other). Tested its actual
   claim instead: changed `reading_for`'s conviction branch from
   `fn(view, chart_cap=chart_cap)` to `fn(view, chart_cap=1.0)`, i.e. broke
   the forwarding of the caller's cap. The `DESK_CAP` case failed:
   `AssertionError: ... confidence: 0.776 != 0.32` (registry path silently
   ran uncapped while the direct call used the real cap). The `1.0` case
   passed (no observable difference at that cap), which is expected and not
   a gap — the failing case is the one that matters. Restored. **Genuinely
   guards.**

All four tests (five cases) are load-bearing, not decorative. None of them
passed with its target defect reinstated.

## 3. Call path, `tbot.app:main` to the fixed code

- `main` → `--once`/`--serve`/service path → `build(env)` (line ~3978) →
  (if `config.get("lab_enabled", True)`) `StrategyLab.build(config, ...,
  chart_cap=1.0 if config.get("learning_mode", True) else
  CHART_CAP_WHEN_LIVE)` at `app.py:4858-4861`. Confirmed the `chart_cap=`
  keyword is passed explicitly at this one call site — no default is relied
  on here.
- `StrategyLab.build` (lab.py:2013) stores `chart_cap` on the instance and
  calls `lab.replay()` only. **`replay()` (lab.py:2067-2139) never calls
  `_run_entries` or `reading_for` or `conviction`** — I read the full body:
  it walks `self.journal.rows` and applies `Fill`s directly through
  `book.portfolio.apply_fill`, nothing else. `_run_entries` (which calls
  `reading_for(..., chart_cap=self.chart_cap, ...)` at lab.py:2465-2467) is
  only reached from `run_cycle` (lab.py:2141+), which is a live-cycle method,
  never called from `build`/`replay`. This is the exact path the commit
  message claims and it is correct: **boot/replay cannot hit the new
  `TypeError`.**
- The other production caller of `reading_for` is
  `signal_desk.propose_signal_desk` (signal_desk.py:183), which itself
  requires `chart_cap` as a keyword-only parameter with no default
  (signal_desk.py:130) and is called from `app.py:3555-3557` with
  `chart_cap=chart_cap`, itself computed at `app.py:3324` via
  `effective_chart_cap(...)`, inside the live per-cycle path, wrapped in its
  own `try/except` (app.py:3553-3572) so a raise there is caught and logged,
  never propagated to the cycle.
- Grepped every call site of `reading_for(` and `lab_signals.conviction(` /
  `SIGNALS[` in `src/` and `tests/`: the only two production callers are the
  two named above, both pass `chart_cap` explicitly. The only place
  `reading_for` is called without `chart_cap` is in tests
  (`tests/test_strategy_lab.py`, `tests/test_lab_signal_provenance.py`), and
  `reading_for` itself still defaults `chart_cap=1.0` unchanged (the commit
  says this is deliberately out of scope for this group), so those calls
  keep working exactly as before — `reading_for`'s own default absorbs them,
  then it always forwards the keyword explicitly into `conviction`.
- No boot or replay path reaches the new required keyword. Confirmed by
  reading, not by running app.build under a fault-injection harness — see
  §4 for the actual-ledger check, which is a stronger confirmation than a
  static trace alone.

## 4. Ledger replay against a real copy

- Copied the live ledger **once**, read-only source:
  `sqlite3 "file:~/.trading-bot/tbot.sqlite3?mode=ro" ".backup ...”` into a
  file under my worktree (`.verify_tmp/`, deleted afterward — see below).
  Never opened the live file itself in any other mode.
- Ran, against the copy only, with `TBOT_DATA_DIR` pointed at a directory
  holding the copy (never `TBOT_ALLOW_WEBULL`, so no venue adapter was
  constructed and nothing could reach Webull):
  1. `tbot.storage.trades.rebuild_portfolio(conn, capital)` directly —
     **OK**: replayed 50 fills, cash $934.51, 15 open positions, 3
     cross-venue fills correctly recorded-and-skipped (the documented
     "reconcile by hand" behaviour for fills the venue never had, not a
     crash).
  2. `tbot.app.build(env)` (the full boot path) — **OK**: built 24 lab
     books, dashboard constructed, and it logged the intended
     `DESK HALTED AT BOOT` guard (no venue adapter armed against a ledger
     that records webull fills — a documented, deliberate safety halt, not
     an exception) and returned a live `Application`. `application.close()`
     also completed cleanly.
  - No traceback anywhere in this path, in particular nothing out of
    `StrategyLab.build`/`replay` or `conviction`, which is the specific
    near-miss this session was warned about (a new raise escaping
    `rebuild_portfolio` at boot). **boot_replay_on_ledger_copy: ok.**
- Cleanup: deleted `.verify_tmp/` (the ledger copy and the throwaway replay
  script) before finishing. `git status --porcelain --ignored` in the
  worktree now shows nothing but this one new file
  (`docs/audit/fix-W6-10-verify.md`) plus ordinary `__pycache__` /
  `.pytest_cache` / `.ruff_cache` directories, which I also removed. The
  live ledger at `~/.trading-bot/tbot.sqlite3` was never opened except
  through the one `mode=ro` backup call above, and the live bot
  (`ai.wybe.tbot`, port 8787) was never touched, restarted or queried in any
  way that could act on it.

## 5. Requirement zero and scope

- The commit is a text/claim fix plus tightening `conviction`'s `chart_cap`
  from a permissive default to a required keyword. It does not change any
  number `conviction` returns for a given `chart_cap` — verified directly by
  test 4 above (mutation-tested) and by reading `conviction`'s body, which is
  unchanged apart from comments.
  - "Not done here" is honest: `reading_for` and `StrategyLab.build` both
    still default `chart_cap=1.0`. I confirmed every actual call site in
    `src/` passes it explicitly, so this is inert in production; it is only
    reachable from tests that predate this group and are out of its file
    scope, exactly as the commit message says.
- One cosmetic issue, not blocking: the `conviction` docstring in
  `lab_signals.py` has a duplicated word — "**It It** returns the
  **combined** conviction..." (line 131 of the current file). Harmless typo,
  does not affect behaviour or the test suite; noting it for whoever next
  touches that docstring.

## Verdict

Ruff clean. Full suite 4,515/0/0/9, matching the author's numbers once run
without the pid-1-reparenting artifact from my own first invocation. All 4
added tests (5 cases) are mutation-proven, none decorative. Call path traced
end to end: the only two production callers of `reading_for` pass
`chart_cap` explicitly, and `StrategyLab.build`/`replay()` — the boot/restart
path — never reaches `conviction` at all, confirmed both by reading the code
and by actually replaying a copy of the live ledger through
`rebuild_portfolio` and `app.build()` with no exception raised. No
degradation to any real decision path: the signal desk's cap and the
required-keyword change are both already satisfied at every real call site.

**safe_to_merge: true**
