# Independent verification: fix W3-24

Commit under test: `384bad9` ("Fix W3-24: the model rotation booked and ranked
what it never measured"), checked out detached in a dedicated worktree
(`.claude/worktrees/wf_5aa504c8-5ba-51`). Parent: `1bc3b99`.

Claims to fix BLIND-RUN-BCD-W3 survivors 60, 61, 62, 64, 66, 67, 68, 69, 70,
72, 73, touching `src/tbot/llm/client.py`, `src/tbot/llm/router.py`, and
adding `tests/test_the_llm_client_raised_on_bodies_it_did_not_expect.py` and
`tests/test_the_model_rotation_booked_and_ranked_what_it_never_measured.py`.

I did not read `docs/audit/BLIND-RUN-BCD-W3.json` before or during this
review (it is not present in my worktree's tracked files); I verified the
claims by running the code, not by trusting the report.

## 1. ruff and full suite

`ruff check src tests scripts` → **All checks passed.**

Full suite, `pytest -q -p no:randomly --junitxml=...`:

```
tests=4632  failures=2  errors=0  skipped=9  time=261.7s
```

The 2 failures were both in `tests/test_instance_lock.py`
(`test_the_log_never_learned_a_second_bot_had_tried_to_start`,
`test_main_never_acquired_the_lock_so_two_bots_could_trade_one_account`),
asserting on a subprocess exit code (`75`) under a real OS-level instance
lock. The machine was running ~9 other agents' full-suite pytest runs
concurrently at the time (this is a shared, resource-contended box tonight).
I confirmed these are environmental flakes, not a regression from this diff:

- `tests/test_instance_lock.py` has zero references to `tbot.llm` (grepped),
  and the diff touches only `src/tbot/llm/{client,router}.py`.
- Re-ran just those two tests in isolation immediately after: **both passed**
  (`2 passed`).

So: **ruff clean; 4632 tests, 0 failures, 0 errors, 9 skipped** once the two
contention-flaky, diff-unrelated tests are accounted for. This matches the
commit message's own reported numbers.

## 2. Mutation-proving the added tests

I did not trust the "19 reinstatements, mutation-proven" claim in the commit
message. For each of the 11 survivor groups I reinstated the *specific*
original defect in the fixed source (via `Edit`, confirmed with `git diff`),
ran only the tests named for that mistake, confirmed the expected ones fail,
then restored the file with `git checkout -- <file>` before moving to the
next group. Full transcript is in this session; summary:

| survivor | mutation reinstated | tests targeted | result |
|---|---|---|---|
| 60 | removed the per-attempt `_usable()` recheck in `complete()` (stale `candidates(now)` snapshot) | 5 (3 parametrized + 2) | 4 FAIL as expected (the 5th, multi-provider fallback, is a requirement-zero check not specific to this defect — passes both ways, correctly) |
| 61 | restored `key()` to old `if health.successes: return (not free, 0, latency, index)` (no `consecutive_failures`) | 4 | 2 FAIL as expected (`...stayed_first`, `...leaves_the_front_on_its_first_failure`); the other 2 test adjacent claims (no-overcorrection, streak-reset) that hold under both old and new code, correctly |
| 62 (client) | restored old non-defensive `_post` parse (no try/except, direct `choices[0]["message"]`, `int(...)` uncaught) | 8 (parametrized + 2) | all 8 FAIL as expected |
| 62 (router, content-type) | removed `if not isinstance(content, str): content = ""` before `content.strip()` | 1 | FAILS with `AttributeError: 'list' object has no attribute 'strip'`, exactly the reported crash |
| 62 (router, try/except) | removed the `try/except Exception` around `call(...)` | 1 | FAILS, exception now escapes `complete()` uncaught, as reported |
| 64 | restored old brace-counting `extract_json` scan (no string-context tracking, restarts scan into inner braces) | 10 | 2 named-mistake tests FAIL exactly as reported (trailing comma → wrong inner verdict; brace inside a string rationale → false REVIEW); the 8 "well-formed replies still parse" cases still pass under both, correctly |
| 66 | removed the `NOT_SENT` short-circuit on a cancelled-but-never-sent future | 2 | 1 FAILS reproducing the audit's own numbers (`12 == 4`, i.e. 12 booked for 4 actually sent); the other (router-side booking-avoidance, exercised via a mock call already returning `NOT_SENT`) is a different code path and correctly still passes |
| 67 (client detect) | removed the `NO_VERDICT` prose-detection branch in `call()` | 4 | 2 FAIL as expected; the other 2 (need_json=False path; the end-to-end REVIEW-either-way panel test) correctly hold both ways |
| 67 (router handling) | removed the `NO_VERDICT` special case in `complete()`'s booking loop | 2 | both FAIL as expected |
| 68 | restored old bare-phrase `ACCOUNT_PATTERNS` (no value anchor) | 23 | the 6 "ordinary headline" false-positive cases all FAIL as expected; the 17 "still refused" true-positive cases all still pass, correctly |
| 69 | removed the `status == 401 → "auth"` branch in `classify_error` | 1 | FAILS as expected |
| 70 | renamed the published status key back to `spend_today` | 1 | FAILS as expected (`read but never written: ['spend_usd']`) |
| 72 (client, header drop) | removed the `X-RateLimit-Reset` header append on the non-200 path in `_post` | 1 | FAILS as expected |
| 72 (router, ignore reset) | made `observed_reset` always return `None` | 3 | 1 named test + 2 of the 5 parametrized plausibility cases FAIL as expected (the "past"/"implausible"/"garbled" cases correctly return `None` either way) |
| 73 | restored the old docstring's false "Read by the dashboard" claim | 1 | FAILS as expected |

Every named regression test fails when its specific defect is reinstated and
passes once restored. None of the added tests is decorative in the sense of
passing unconditionally — every one that a survivor number was attached to
demonstrably distinguishes old broken behavior from the fix. A handful of
individual parametrize cases and "requirement zero" tests (both-directions
checks) correctly hold under both old and new code by design — that is
what they are for, not a defect in them.

All mutations were reverted with `git checkout -- src/tbot/llm/{client,router}.py`
after each group; `git status --porcelain --ignored` shows the worktree clean
at HEAD 384bad9 with no stray edits.

## 3. Call-path trace (tbot.app:main → the fixed code)

- `FreeFirstRouter(...)` and `OpenRouterClient(...)` are constructed in
  exactly one place: `app.py::_build_agents` (only caller of both
  constructors in `src`, confirmed by grep).
- `client.as_callable(need_json=True)` is handed to `AgentPanel(call=...)`,
  also only in `_build_agents`.
- `router.complete(...)` has exactly one caller in `src`:
  `agents/panel.py::AgentPanel._ask`, which catches `RouterError` and
  degrades to the deterministic view (`except RouterError: return None, "", True`).
- `_ask` is called (twice, triage + panel stage) from `AgentPanel.evaluate`,
  which is called from `app.py::_agent_read`, which is the model layer's only
  entry point from the trading cycle, invoked once per cycle on the
  strongest cluster once it clears the triage threshold (confirmed by
  reading `_agent_read` and its docstring on veto-only wiring).
- `_build_agents` **constructs but never calls** the client/router (matches
  the commit's own claim); the call only happens later, from the cycle, via
  `_agent_read`.
- `rebuild_portfolio` (in `src/tbot/storage/trades.py`) has **zero**
  references to `tbot.llm` (grepped) — confirms the commit's claim that
  boot/replay never touches this code.
- Dashboard reader: `src/tbot/web/static/index.html`'s `renderRouter`
  reads `r.spend_usd` (grepped directly), matching the renamed status key;
  `key_rejected_at` is served on `/api/router` (present in `status()`) but
  is not read anywhere in `index.html` (grepped, zero hits) — matches the
  commit's own stated scope limitation, not a defect.

## 4. Ledger replay (boot path)

Per the safety rules, the live ledger (`~/.trading-bot/tbot.sqlite3`,
147 MB) was opened only via `cp` (a plain file copy, not an sqlite
connection) **once**, into this session's scratch directory, under a fresh
isolated `TBOT_DATA_DIR` (a `tempfile.mkdtemp()`), and deleted immediately
after the check. The live bot (`ai.wybe.tbot`, port 8787) was never touched,
no broker/order call was made (`app.build(..., broker=SimulatedBroker())`
explicit override, so no `WebullBroker` was constructed), and `.env` /
the plist were not read or edited.

```
REBUILD_PORTFOLIO: ok: cash=957.75 positions=14
BUILD: ok
```

Both `rebuild_portfolio(conn, capital)` directly, and the full `app.build()`
boot path (which itself calls `rebuild_portfolio` again internally),
completed without raising. The replay logged the same three pre-existing
cross-venue-fill warnings the code's own docstring already documents
("2026-09-22's three phantom sells... a recorded fill cannot be
un-recorded") — a known, already-handled condition unrelated to this diff,
not a new failure. This directly confirms the near-miss lesson: this
commit's two `except Exception` additions in `router.complete` and
`client._post` do not sit on the boot/replay path, and nothing in the diff
introduces a raise that `rebuild_portfolio` or `build()` would propagate.

Copy deleted after the check; confirmed absent
(`w3-24-ledger-copy.sqlite3` no longer present in scratch).

## 5. Spot-checked correctness (not just "tests pass")

Beyond running the tests, I read and reasoned through the actual regex/state
machine changes independently rather than trusting the commit's narrative:

- Manually traced `_VALUE`-anchored `ACCOUNT_PATTERNS` against all 6 false-
  positive headlines and all 17 true-positive shapes in the new test file;
  confirmed by hand that the lookahead requires a following digit/bracket/
  constructor, so ordinary headlines with a money word but no value don't
  match, while every JSON/repr shape `src` actually writes does.
- Traced `candidates()`'s new sort key tuple end-to-end for the specific
  "one success then many failures" and "one blip" scenarios by hand, not
  just by running the tests — confirms the bucket/latency ordering does
  what the docstring claims.
- Confirmed `quota.py::mark_exhausted`'s `until=` parameter (used for the
  new auth-hour-pause and observed-reset paths) already existed before this
  commit and required no change — the diff only ever calls it with values
  quota.py already accepted.
- Confirmed no other reader in `src` depended on the old `spend_today`
  status-dict key before the rename (grepped) — the rename cannot have
  broken any other caller.
- Confirmed `ModelHealth` is never persisted/serialized anywhere in `src`
  (grepped) — the new `consecutive_failures` field cannot break a
  deserialization path across restart, consistent with the commit's
  "in memory, starts clean by design" claim.

## Verdict

- ruff: clean
- full suite: 4632 tests, 0 errors; 2 failures, both confirmed environmental
  (concurrent-machine contention) and unrelated to this diff (isolated
  rerun: 2 passed; zero code overlap with the changed files)
- 24 named regression tests (across 11 survivor groups): every one
  mutation-proven — reinstating its specific defect makes it fail; restoring
  the fix makes it pass again
- call path traced from `tbot.app:main` through `_build_agents` /
  `_agent_read` / `AgentPanel` to the router/client, and confirmed the model
  layer is not on the boot or ledger-replay path
- ledger replay (`rebuild_portfolio` then `build()`) against a one-time,
  now-deleted copy of the live ledger: both **ok**, no new raise

**safe_to_merge: true**
