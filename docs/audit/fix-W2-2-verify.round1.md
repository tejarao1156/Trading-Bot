# Fix W2-2: independent verification

**Verdict: safe_to_merge = false, with 1 blocking item open.**

The blocking item is one decorative test:
- `test_the_breaker_still_probes_after_its_cooldown` passes with the DS-5 defect put back.
- It also passes under a second mutation that breaks the new code on its own path.
- A replacement that bites is in section 2.3. It changes one test only, and **no `src/` change is needed.**

Everything else checked out:
- lint is clean;
- the full suite is green;
- 20 of the 21 added tests fail when their defect is put back;
- the call path from `tbot.app:main` is traced;
- the live-ledger replay is ok.

**Where this file is.**
- These notes were meant to go to the shared checkout's `docs/audit/fix-W2-2-verify.md`.
- The harness refused that write, because this agent is isolated in worktree `wf_a5e4ae2d-f6d-21`.
- The file was written to this worktree's copy of that path instead. It is the only file in the worktree's `git status`.

## Summary

- **Commits verified:**
  - `a35e41d`: Fix W2-2.
  - `1239fe7` (HEAD, detached): round 2, which changed only one test.
  - Both sit on top of `1940b0b`.
- **Claimed targets:** survivors [2, 3, 4, 12] in `docs/audit/BLIND-RUN-BCD-W2.json`. These are audit ids DS-3, DS-4, DS-5 and DS-14.
- **Files changed:**
  - `src/tbot/data/fetch.py`
  - `src/tbot/ops/health.py`
  - 4 new test files, with 21 test functions in total

| check | result |
|---|---|
| `ruff check src tests scripts` | **All checks passed** (exit 0) |
| Full suite, counted from `--junitxml` (`-p no:randomly`) | **4,298 tests, 0 failures, 0 errors, 9 skipped** (823.4 s on a heavily loaded host) |
| Added tests in the junit file | 21 |
| Added tests that fail with their defect reinstated | **20 of 21** |
| Decorative added tests | **1**: `test_the_breaker_still_probes_after_its_cooldown` |
| Call path from `tbot.app:main` | Traced (section 3) |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **ok / ok**. 49 fill rows, cash $957.75. It matches live `/api/account` cash 957.7500342 |
| New `raise` in the diff | 1: `_DeadlineExceeded`. It is raised only in `Fetcher._send` and caught by `get()`'s `except Exception`. No boot or replay path reaches it |
| **safe_to_merge** | **false**, with 1 blocking item open (the decorative test) |

---

## 1. Lint and full suite

- `ruff check src tests scripts`: `All checks passed!`, exit 0.
- Full suite: `pytest -q -p no:randomly -p no:cacheprovider -o faulthandler_timeout=90 --junitxml=...`
  - junit `<testsuite tests="4298" failures="0" errors="0" skipped="9" time="823.400">`
  - 4,298 `<testcase>` elements, none with a `<failure>` or `<error>` child.
  - All 21 added tests appear in the junit file.

**The host was the problem, not the code.**
- My first two attempts stalled at 0 % CPU.
- `ps` showed my pytest processes, and dozens of other agents' pytest processes, in state `T`: stopped by a signal from outside.
- One faulthandler dump caught `ast.parse` in an unrelated test "hung" for 90 s. That was a suspended process, not a code hang.
- The run that completed is the one reported above.
- I resumed my own stopped process with `SIGCONT` once, for a single mutation run. I touched no other process.

## 2. Mutation proof of every added test

**Method:**
1. Copy `src/`, `pyproject.toml`, `tests/conftest.py` and the 4 new test files into a private scratch directory, so the worktree suite run was never disturbed.
2. Put the defect back by an exact string replacement, asserted to match exactly once.
3. Run the named test alone.
4. Restore the file.

- **Baseline:** 21 passed.
- **After all mutations were restored:** 21 passed.
- Every failure below is an `AssertionError` on the test's own assertion, never an import error.

### 2.1 Results

| mutation | reinstated defect | test | result |
|---|---|---|---|
| DS3-a | 429/503 sleeps `min(Retry-After,30)` before each retry (**the original code**) | `test_a_retry_after_was_honoured_by_sleeping_on_the_trading_loop` | **FAIL**: `slept [30.0, 30.0]` |
| DS3-a | same | `test_an_http_date_retry_after_is_read_rather_than_ignored` | **FAIL** |
| DS3-b | HTTP-date form not parsed | `test_an_http_date_retry_after_is_read_rather_than_ignored` | **FAIL** |
| DS3-c | Retry-After hold never expires | `test_a_retry_after_that_has_elapsed_lets_the_host_be_asked_again` | **FAIL** |
| DS3-c | same | `test_an_enormous_retry_after_cannot_retire_a_source_for_the_day` | **FAIL** |
| DS3-d | hold not capped at the breaker cooldown | `test_an_enormous_retry_after_cannot_retire_a_source_for_the_day` | **FAIL** |
| DS3-e | unreadable header read as a 900 s wait | `test_an_unreadable_retry_after_is_not_read_as_a_long_wait` | **FAIL** |
| DS3-f | any positive slot wait refuses the retry | `test_a_short_retry_after_still_gets_its_retry` | **FAIL** |
| DS4-a | no wall-clock check on the body (**the original behaviour**) | `test_a_dripping_host_was_not_bounded_by_the_timeout` | **FAIL**: `spent < 2.75` violated [1] |
| DS4-b | deadline already past at send time | `test_a_body_that_arrives_steadily_is_still_read_whole` | **FAIL** |
| DS4-c | `iter_raw()` (undecoded) in place of `iter_bytes()` | `test_a_gzip_body_is_still_handed_back_decoded` | **FAIL** |
| DS5-a | open breaker calls `record_failure` and returns status 0 (**the original code**) | `test_an_open_breaker_recorded_failures_for_requests_never_sent` | **FAIL**: `15 consecutive failures for 3 requests sent` |
| DS5-a | same | `test_a_breaker_refusal_is_a_skip_that_replays_the_last_body` | **FAIL** |
| DS5-a | same | `test_the_breaker_still_probes_after_its_cooldown` | **PASS**: decorative |
| DS5-b | breaker refusal leaves a permanent `_not_before` hold | `test_the_breaker_still_probes_after_its_cooldown` | **PASS**: decorative |
| DS5-c | error-rate rule reads the lifetime ratio only (**the original code**) | `test_a_recovered_outage_does_not_keep_a_source_degraded_for_ever` | **FAIL** |
| DS5-c | same | `test_five_clean_recent_attempts_do_clear_the_lifetime_rate` | **FAIL** |
| DS5-d | the window always clears | `test_errors_inside_the_last_hour_still_degrade` | **FAIL** |
| DS5-d | same | `test_too_few_recent_attempts_defers_to_the_lifetime_rate` | **FAIL** |
| DS5-e | the window can ADD a DEGRADED verdict | `test_the_window_never_degrades_what_the_lifetime_rate_passes` | **FAIL** |
| DS5-f | floor lowered to 4 | `test_too_few_recent_attempts_defers_to_the_lifetime_rate` | **FAIL** |
| DS5-g | floor removed (>= 1) | `test_too_few_recent_attempts_defers_to_the_lifetime_rate` | **FAIL** |
| DS5-h | floor raised to 6 | `test_five_clean_recent_attempts_do_clear_the_lifetime_rate` | **FAIL** |
| DS14-a | retry skips the slot claim (**the original code**) | `test_retries_ignored_the_hosts_crawl_delay` | **FAIL**: `3 requests inside one get() against a 600 s crawl delay` |
| DS14-a | same | `test_a_503_is_not_retried_inside_the_hosts_floor` | **FAIL**: `assert 3 == 1` |
| DS14-b | `_NOT_SENT = ()`, so connect failures count as having reached the host | `test_a_request_that_never_reached_the_host_is_still_retried` | **FAIL** |
| DS14-c | no retry at all after a request the host received | `test_a_host_with_no_floor_still_gets_its_retries` | **FAIL** |

[1] DS4-a timed out three times inside the driver because the process was stopped from outside.
- I re-ran it by hand, sent `SIGCONT` to my own process, and it failed with `a 1.0 s timeout let one request run 1022.16s`.
- The elapsed figure includes the suspension. The failure is the assertion.

### 2.2 Count

- **Genuinely guarding: 20.**
- **Decorative: 1.**

### 2.3 The decorative test, and a replacement that bites (BLOCKING)

**The test:** `test_the_breaker_still_probes_after_its_cooldown`, in `tests/test_an_open_breaker_recorded_failures_for_requests_never_sent.py`.

**Why it cannot fail:**
- It makes three requests, which open the breaker, and then probes after the cooldown.
- It never calls `get()` while the breaker is open.
- So the new refusal branch, the code this group changed, is never on its route.
- It passes against the original code (DS5-a), and it passes when the refusal branch is broken so that it leaves a permanent hold (DS5-b).

**A replacement,** run in the scratch copy:
- It passes unmodified.
- It **fails under DS5-b** at the probe assertion.
- It **fails under DS5-a** at `refused.not_due`.

```python
def test_the_breaker_still_probes_after_its_cooldown():
    sent: list[httpx.Request] = []

    def handler(request):
        sent.append(request)
        return httpx.Response(500) if len(sent) <= 3 else httpx.Response(200, content=b"<rss/>")

    f, _ = _fetcher(handler)
    for i in range(3):
        f.get(URL, source="pr_newswire", now=T0 + i * MIN)
    # The breaker must refuse at least once inside the cooldown, or the new
    # refusal path is not on this test's route and the test cannot fail.
    refused = f.get(URL, source="pr_newswire", now=T0 + 4 * MIN)
    assert refused.not_due and len(sent) == 3
    after = T0 + dt.timedelta(seconds=f.breaker.cooldown_s) + 3 * MIN
    assert f.get(URL, source="pr_newswire", now=after).ok
    assert len(sent) == 4
    assert not f.breaker.is_open("feeds.example.test", after)
```

## 3. Call path from `tbot.app:main`

### 3.1 The fetcher

- `main()` (app.py:4779) calls `build()` (app.py:4923).
- `build()` creates `Fetcher(registry=registry)` (app.py:3773).
- `_run_loop` / `Application.run` call `Engine.tick`.

**The chain:**
- `Engine.tick` calls `fetch_chain`, which is `get_chain` (app.py:4703 and 4450).
- `get_chain` calls `ChainRouter.fetch`, which calls `_cboe` or `_nasdaq` (app.py:4212 and 4268).
- Those call `sources.fetch_chain`, which calls `Fetcher.get` (sources.py:2375).

**The news:**
- `Engine.tick` calls `fetch_news`, which is `_CapturingNewsPoller(fetcher)` (app.py:3809 and 4702).
- That calls `sources.fetch_news`, which calls `_poll_one` on a pool thread, which calls `Fetcher.get` (sources.py:2066).

**Inside `Fetcher.get`:** the new code is `_send` (the streamed body against a deadline), `_hold_off` and `_retry_after_s` (Retry-After as a floor), `_may_retry` (a retry claims a slot), and the breaker-open branch, which is now a not-due skip.

### 3.2 Health

- **Writers:** `SourceHealth.record_success` and `record_failure` are the only writers of `attempts_1h` and `errors_1h`. Both now also feed `_note_attempt`.
- **Reader:** `SourceHealth.status` is read by `SourceRegistry.statuses` and `critical_dead`, which feed `CapabilityLadder._target` on every tick. It is also read by `/api/health`, where the new `circuit open for <host>; last error: ...` detail appears.

### 3.3 How callers read the new breaker-open skip

- **`fetch_chain`:** it replays with `replayed=True`, or raises `SourceNotDue`. That is the path a crawl-delay skip already took.
- **`app._cboe`:** it checks the breaker itself before calling `fetch_chain`, so the Cboe path is unchanged.
- **`_nasdaq`:** it no longer returns `None` ("no data") for a breaker-open host.
- **`_poll_one`:** it replays the last items, as it did before.
- **Contended-host rotation:** the turn is held, not moved on. The breaker is per-host, so every member of that host is refused alike.

### 3.4 Upstream and downstream

- **Writer and cycle:** `Fetcher.get`, once per chain fetch (60 s loop) and once per news feed per stage.
- **Reader and where it is visible:** `SourceHealth.status` is read by the capability ladder every tick and shown on `/api/health`.
- **Across a restart:** `_not_before`, `_recent` and `_recent_errors` are in memory only. A restart forgets a Retry-After hold, and the host's next 429 sets it again. The window starts empty, so the lifetime verdict decides until 5 attempts land, which is the pre-fix behaviour. No boot code restores `attempts_1h` or `errors_1h`.
- **Which venue is asking:** not applicable. These are data sources, not per-venue state.

### 3.5 Boot and replay

- `rebuild_portfolio` does not touch the fetcher or health.
- `build()` only constructs `Fetcher`. The new field has a default factory, and `build()` succeeded on the ledger copy.
- `_DeadlineExceeded` is raised only inside `Fetcher._send`, and the only caller of `_send` in `data/` is `get()`, inside its `try`.
- `_hold_off(_retry_after_s(...))` sits outside that `try`. I fuzzed `_retry_after_s` with 200,000 random and adversarial strings (`1e400`, `nan`, year 99999, bad months, `+9999` zones): **0 raised**.

## 4. Live-ledger replay

1. **Copy.** I copied `~/.trading-bot/tbot.sqlite3` once, via `sqlite3.connect("file:...?mode=ro", uri=True).backup(...)`, into `<worktree>/.vw22-ledger/`. The copy was 129,458,176 bytes.
2. **Import check.** The script asserted that `tbot.__file__` is under this worktree's `src/`.
3. **`rebuild_portfolio(connect(copy), 1000.0)`:**
   - 49 `fill` rows, cash **$957.75**.
   - It logged the 3 already-known cross-venue simulator fills as refused. That is pre-existing.
   - **Result: ok.**
4. **`build({TBOT_DATA_DIR: <copy dir>, TBOT_DRY_RUN: "true"})`:**
   - It returned an `Application`.
   - It logged `replayed 46 fills from the ledger: cash $957.75, 0 open`.
   - It logged `DESK HALTED AT BOOT`, the designed guard for a Webull ledger with no credentials.
   - The engine portfolio cash was 957.75.
   - **Result: ok.**
5. **Cross-check.** A read-only `curl :8787/api/account` gave cash `957.7500342`, which matches to the cent.
6. **Cleanup.** The copy directory was deleted.

## 5. The triager's own probes, re-run against HEAD

| probe | before (audit evidence) | HEAD |
|---|---|---|
| DS-3, 429 with `Retry-After: 120` | sleeps `[30.0, 30.0]` | sleeps `[]`, 1 request sent, next `get()` is `not_due` |
| DS-3, HTTP-date `Retry-After` | jitter only, retried | sleeps `[]`, 1 request sent, next `get()` is `not_due` |
| DS-4, dripping host | 200 after 5.55 s at `timeout_s=1.0` | the named test bounds it under 2.75 s and returns not-ok |
| DS-5, 500 for 15 one-minute stages | consecutive 15, errors 15, attempts 15 | 3 sent; consecutive 3, errors 3, attempts 3; status `dead`; detail `circuit open for feeds.example; last error: HTTP 500` |
| DS-14 with **ReadTimeout**, 600 s floor | 3 requests | **1 request** |
| DS-14 **as the triager ran it** (ConnectTimeout, 600 s floor) | 3 requests | **still 3 requests**, by design (see 6.1) |

**Live measurement for requirement zero.**
- The new wall-clock deadline is `timeout_s` = 10 s per attempt.
- One live GET of the Cboe TSLA chain through the fixed `Fetcher` returned 200, 2,067,973 bytes, in **0.43 s**. That is 23x headroom.
- Nasdaq was not measured. Its robots.txt disallows it, and it is off unless `TBOT_ALLOW_NASDAQ` is set.

## 6. Non-blocking observations

1. **Survivor 12 (DS-14) is fixed for requests the host received, not for connect-phase failures.**
   - The audit's own reproduction used `ConnectTimeout`, and it still sends 3 requests inside one `get()` against a 600 s floor.
   - The author states this in the commit and in the test docstring: no HTTP request reached the host, so no crawl budget was spent. I think that reading is defensible.
   - But the triager's exact probe is unchanged, and whoever closes the finding should know.
2. **A ReadTimeout, 429 or 503 on a host with a floor is no longer retried inside the cycle.**
   - Cboe's floor is 60 s, so a transient read timeout on the critical chain now records one failure (DEGRADED) where an in-cycle retry might have rescued it.
   - The next cycle asks again, and Nasdaq or the replay path covers the gap.
   - The live `source_health_event` log (2026-09-19 to 2026-09-23, 488 transitions) shows no Cboe timeout transitions. ReadTimeouts appear only for news feeds (pr_newswire 3, teslarati 3, benzinga 2).
   - Recorded as a trade-off, not a defect.
3. **`test_a_dripping_host_was_not_bounded_by_the_timeout` is wall-clock based (`spent < 2.75`).**
   - It passed in the full suite.
   - On a host that suspends processes, as this one does, it could flake in the unmutated state.
4. **`status()` reads `len(self._recent)` and `_recent_errors` without the fetcher's lock.**
   - A reader on another thread can see the pair momentarily inconsistent.
   - The effect is at most one tick's verdict on the 20 % rule. I did not probe it further.

## 7. Hygiene

- The worktree is detached at `1239fe7`. `git diff` is empty.
- `git status --porcelain --ignored` shows only this notes file.
- Source files were never edited in the worktree. Every mutation ran on a scratch copy, which was deleted.
- I deleted:
  - the ledger copy and its directory;
  - `.ruff_cache`;
  - every `__pycache__`;
  - my scratch scripts and logs.
- Nothing was placed, cancelled, amended or previewed at any venue.
- The live bot was only read, with GETs to `/api/health` and `/api/account`.
- One outbound GET went to the Cboe chain CDN, for the timing measurement.
