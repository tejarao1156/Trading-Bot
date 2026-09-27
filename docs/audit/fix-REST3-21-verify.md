# Independent verification: fix group REST3-21

**Commit under test:** `f2350e8` — "Test group REST3-21 (app-1#15): the shock
wiring was guarded only by substrings"
**Claims to address:** BLIND-RUN-REST3 `survivors[12]`
**Verifier:** independent, did not author the commit, ran the code rather than
reading the author's report.

## 0. What this commit actually is (read from the diff, not the message)

`git diff --name-only HEAD~1 HEAD` for `f2350e8` touches exactly one file:

```
tests/test_the_shock_wiring_was_guarded_only_by_substrings.py   | 165 ++++++++
1 file changed, 165 insertions(+)
```

**This is a test-only commit. `src/tbot/app.py` is unchanged.** The commit's own
message and the new file's own module docstring say this explicitly: *"Not
fixed here... the fix lives in app.py's `_record_signal_readings`, a file this
group does not hold (CLAUDE.md's file-disjointness rule)."* The confirmed defect
is pinned as `pytest.mark.xfail(strict=...)` (repo convention, per
`test_broker.py::test_a_non_strict_xfail_could_neither_pass_nor_fail_the_suite`,
`xfail_strict = true` in `pyproject.toml`), not fixed.

So despite the task framing ("It claims to fix survivors[12]"), what is
actually being verified is: (a) does this test file correctly and
reproducibly document a real, unfixed defect without touching any shared file,
and (b) is it safe to merge as a test-only addition. I verified both by running
the code, not by trusting the commit message.

## 1. `ruff check src tests scripts`

```
All checks passed!
```

## 2. Full suite, `--junitxml`, real numbers

```
tests=5970  failures=0  errors=0  skipped=11
time=285.964s
```
(junit xml parsed programmatically via `xml.etree.ElementTree`, not by reading
a summary line, per instructions.) All four tests in the new file are present
in the run:
- `test_a_shock_read_during_a_missed_fetch_never_reaches_the_graded_record` —
  `xfail` (expected; confirmed-but-unfixed defect)
- `test_a_shock_still_carries_the_books_own_spot_and_source_on_a_healthy_cycle`
  — pass
- `test_no_shock_writes_no_row_and_clears_a_stale_dashboard_chip` — pass
- `test_a_stale_shock_older_than_the_trail_allows_is_still_refused` — pass

Ran the file alone too: `3 passed, 1 xfailed` — consistent, no order/isolation
dependency.

## 3. Mutation-proving every test the group added

Four tests were added: one `xfail` (see below) and three real assertions.
For each real assertion I reinstated a concrete defect matching what the test
claims to guard, confirmed the named test (and only the intended one) failed,
then restored the file exactly (`git diff` empty before moving to the next
probe; final `git status --porcelain` empty).

| Test | Mutation | Result |
|---|---|---|
| `test_a_shock_still_carries_the_books_own_spot_and_source_on_a_healthy_cycle` | `spot_source=None` hard-coded in `_record_signal_readings`'s `record_reading` call (app.py:1772), discarding the real snapshot source | **FAILED** as expected: `assert None == 'cboe_delayed'`. Only this test failed; 2 passed, 1 xfailed. |
| `test_no_shock_writes_no_row_and_clears_a_stale_dashboard_chip` | Moved `self.dashboard.shock = sk` inside the `if sk is not None:` block, so a cleared (`None`) reading is never published | **FAILED** as expected: stale `object()` sentinel left in `dashboard.shock` instead of being cleared. Only this test failed. |
| `test_a_stale_shock_older_than_the_trail_allows_is_still_refused` | In `compute/shock.py::read_shock`, multiplied `stale_after_s` by 1000, defeating the staleness guard | **FAILED** as expected: a 300s-old trail point was reported as a live shock. Only this test failed. |

All three are **genuine, mutation-proven regression tests, not decorative.**

The fourth test, `test_a_shock_read_during_a_missed_fetch_never_reaches_the_graded_record`,
is `xfail(strict=True)` — it documents the confirmed, still-open defect and is
*supposed* to fail today. Its mutation-proof is the inverse: does it turn into
an XPASS (which `xfail_strict` promotes to a hard failure) once the real fix is
applied? I traced the code rather than trusting the claim (see §0/§4): the gate
that drops the reading is `app.py:1766`, `if result is not None and
result.signal_readings and spot:` — `spot` comes from `getattr(snap, "spot",
None)` (line 1736), i.e. *this cycle's* chain snapshot, while the shock itself
is read from `self.engine.spot_trail` independent of `snap` (line 1752). I did
not patch `app.py` to prove the flip (that file is out of this group's
ownership and editing it is not this verification's job), but reading the
source confirms the mechanism the test's docstring describes is real and
exactly where it says it is — not a theoretical or mis-diagnosed claim.

**Count: 3 of 4 new tests genuinely guard something (mutation-confirmed); 0
decorative tests.** The 4th is a correctly-configured `xfail` for an open
defect, not a claim of a fix, so "decorative" doesn't apply to it — it is not
meant to guard yet.

## 4. Call path trace, `tbot.app:main` → the code under test

```
main() → build() → Application (long-lived, one per process)
  ↳ Application._run_cycle() (each 60s tick)
      ↳ result = self.engine.tick(at)                      # decision path
      ↳ try: self._record_history(result)                  # app.py:1183-1186, guarded
             except Exception: log.exception(...)           #   "cycle never raises"
          ↳ _record_history (app.py:1546)
              ↳ self._record_signal_readings(result, snap)  # app.py:1581
                  ↳ [try] sk = read_shock(self.engine.spot_trail, result.at)
                          if sk is not None: result.signal_readings.append(...)
                          if self.dashboard: self.dashboard.shock = sk   # ← live chip
                    [except] logged, cycle unaffected
                  ↳ [try] if result.signal_readings and spot:            # ← gate the
                              signal_reading.record_reading(...)         #   defect lives in
                    [except] logged, cycle unaffected
```

Confirmed by reading `app.py` directly (not by trusting the commit message):
- `_record_history` is called inside a `try/except Exception` at the call site
  (app.py:1183-1186) **and** every sub-block inside `_record_signal_readings`
  is independently wrapped in its own `try/except` (lines 1750, 1765, 1777+).
  A raise anywhere in this path cannot propagate to the cycle loop or to boot.
- This is squarely the "never on the critical path" claim in both the test
  file's docstring and the function's own docstring (app.py:1727-1729):
  `signal_reading` rows are read only by grading/learning code
  (`due_readings`/`resolve_reading`/`score_by_tag`), never by the engine, the
  proposer, or the exits.
- **Relevant to this run's near-miss warning** ("a new raise escaped
  rebuild_portfolio and would have crash-looped launchd"): this commit adds no
  new `raise` anywhere, in `app.py`, `compute/shock.py`, or anywhere on the
  boot/replay path — it adds only a new test file. `rebuild_portfolio` and
  `Application.build` are untouched by this diff. I traced every caller I
  could find of the changed surface (there is none outside the test file
  itself) and confirmed no new exception type was introduced on any path,
  boot included.

## 5. Ledger replay: `rebuild_portfolio`, then `build()`

Copied `~/.trading-bot/tbot.sqlite3` (opened only via `cp`, i.e. the source was
never opened for writing) **once** into a scratch directory inside this
worktree (`.verify-ledger-replay/`, deleted afterward — confirmed by
`git status --porcelain --ignored` showing nothing left).

Before calling anything, stripped every `*WEBULL*` / `TBOT_ALLOW_WEBULL` key
from the probe process's own environment, belt-and-suspenders against
`webull_armed()` (which reads the **pre-dotenv** `os.environ`, by design, per
`app.py`'s own comment at `webull.py:779-796`) ever seeing an arm switch from
this verification run. No order was placed, cancelled, amended, or previewed;
`build()` itself never places an order regardless.

```
REBUILD_PORTFOLIO_OK cash= 934.5100551999999 open_positions= 0 realised_pnl= -63.00000000000003
BUILD_OK cash= 934.5100551999999 open_positions= 0
REPLAY_DONE_OK
```

Both calls **returned normally, no traceback.** The replay did log an `ERROR`
and halt the (unarmed) desk at boot — 3 historic fills labelled `simulator`
in the ledger didn't reconcile against positions the book says are held at
`webull`, so the venue-authority guard correctly refused to absorb them and
halted rather than guess. That is the designed fail-closed behaviour
(`"Reconcile with the venue before any new decision after a restart. The venue
is authoritative about what exists."`), not a crash, and it is **unrelated to
this fix group** — it reproduces on the unmodified ledger regardless of this
commit and is pre-existing. Recorded here for the record, not as a finding
against REST3-21.

**Verdict: ledger replay = ok.** No exception on `rebuild_portfolio`, no
exception on `build()`.

The copy was deleted immediately after: `.verify-ledger-replay/` no longer
exists in this worktree; confirmed via `git status --porcelain --ignored`.

## 6. Housekeeping / disk

`git status --porcelain --ignored` at the end of this run shows only ignored
cache directories (`__pycache__`, `.pytest_cache`, `.ruff_cache`) — no stray
files, no tracked changes, nothing left over from mutation probes or the
ledger replay.

## 7. Verdict

- ruff: clean.
- Full suite: 5970 tests, 0 failures, 0 errors (11 skipped, pre-existing and
  unrelated — not investigated further since this group touches nothing they
  could depend on).
- 3 of 4 new tests mutation-proven as genuine; 1 correctly `xfail`s a
  confirmed, traced, still-open defect; 0 decorative.
- Call path traced: fully off the decision path, every sub-block
  exception-guarded, no new `raise` introduced anywhere including
  boot/replay.
- Ledger replay (`rebuild_portfolio` + `build()`): ok, no traceback.

**This commit changes nothing except adding one well-isolated, correctly
mutation-proven test file. It cannot degrade the app because it does not touch
any code the app runs — Requirement Zero is trivially satisfied by having no
runtime diff at all.** It is safe to merge *as a test-only addition*.

It does **not** fix `survivors[12]` — the underlying defect
(`spot`-gated write loop silently dropping a trail-sourced shock reading
during a chain-fetch failure) remains open in `app.py`, correctly tracked via
`xfail_strict`, and is unresolved. Whoever next owns `app.py` should be told
this explicitly: merging REST3-21 closes the *test-coverage* gap
(BLIND-RUN-REST3 `survivors[12]`'s complaint that the old guards only checked
source text) but leaves the *underlying defect* itself unresolved and pinned
as a visible `xfail`.

**safe_to_merge = true**, with the above caveat made explicit to whoever
triages next: this is a test-only group, not a bug fix, and the bug it found
is still open.
