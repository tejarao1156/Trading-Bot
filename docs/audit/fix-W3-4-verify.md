# Independent verification: fix W3-4

Commit under test: `9f31bcbe65c2156d13a50070798bf18950163c56` — "Fix W3-4: parity
read the spot out of adjusted-deliverable series too", checked out
detached in my own worktree (`git checkout --detach 9f31bcb`).

Claims to fix `survivors[4]` in `docs/audit/BLIND-RUN-BCD-W3.json` — the array
entry (unit `compute-price`, index `8`) describing `implied_spot`
(`src/tbot/compute/parity.py`) keying pairs on `(expiry, strike)` with no
`is_standard` filter, so an adjusted-deliverable series (root not alphabetic,
e.g. `TSLA1`) at the same expiry/strike could overwrite a standard mid or
complete a cross-series pair, corrupting the "spot" that
`NasdaqChainClient.fetch`'s second pass re-solves every IV and greek against.

I did not read the author's report before running any of the below. All
numbers here are from my own runs.

## 1. ruff and the full suite

```
ruff check src tests scripts
```
Result: **All checks passed!** — clean.

```
python -m pytest -q -p no:randomly --junitxml=.../junit_w34.xml
```
(machine was under heavy load: ~40 concurrent pytest processes from other
verifiers running at the same time; the run itself took about 7 minutes of
wall clock but the numbers are unaffected)

junit totals (read from the XML `<testsuite>` attributes, not eyeballed off
the summary line):

```
tests="4514" failures="0" errors="0" skipped="9"
```

This matches the author's claimed "4,514 testcases from junit XML, 0
failures, 0 errors, 9 skipped" exactly, on an independent run.

## 2. Mutation-testing the new regression tests

The commit adds one file,
`tests/test_parity_spot_paired_an_adjusted_series_with_a_standard_one.py`,
with four tests. I reinstated the defect by deleting the added
`if not q.is_standard: continue` block (and its comment) from
`src/tbot/compute/parity.py`, confirmed the guard was gone with `grep`, then
ran only the new test file:

```
FAILED test_an_adjusted_series_listed_after_the_standard_one_overwrote_its_mids
FAILED test_an_adjusted_put_completed_a_standard_call_into_a_cross_series_pair
FAILED test_a_book_of_only_adjusted_series_is_a_refusal_not_a_spot
FAILED test_the_filter_does_not_cost_a_standard_book_its_estimate
```

All four failed with the defect reinstated (the first computed 358.27 / other
values instead of the expected 365.40 ± 0.01, the third returned 351.15
instead of `None`, the fourth — which is the "does the guard cost a clean
book anything" direction — also failed under the mutant because a standard
book mixed with adjusted noise gets corrupted to 351.15 without the filter,
which is exactly the behavior the test exists to catch). **All four tests
genuinely guard; none is decorative.**

I then restored `parity.py` from the pre-mutation copy, confirmed
`git diff --stat src/tbot/compute/parity.py` was empty (clean, matches the
fix commit exactly), and re-ran the four tests: all pass.

## 3. Call path from `tbot.app:main` to the fixed code

- `main()` → `build(env)` (`src/tbot/app.py`).
- `build()` constructs `nasdaq = NasdaqChainClient()` unconditionally
  (`app.py:4041`) but only *uses* it when `nasdaq_enabled` — read from the
  same `CHAIN_SOURCES` spec list the health layer reads
  (`app.py:4047-4048`), gated by `TBOT_ALLOW_NASDAQ`.
- The only `src` caller of `implied_spot` is
  `NasdaqChainClient.fetch`'s second pass (`src/tbot/data/nasdaq_chain.py:1027`),
  reading the spot back out of the very quotes just parsed
  (`quotes_struck_at(now)`, `reference=spot`). This is exactly what the
  commit message describes, confirmed by reading the surrounding code
  (`nasdaq_chain.py:999-1030`), not just by the commit's own claim.
- Live check: `curl -s http://127.0.0.1:8787/api/health` (read-only) shows
  `nasdaq_chain` status `"unknown"`, `"staleness_basis": "no content has been
  read from this source yet"` — confirming nasdaq_chain has never been polled
  live, i.e. this code path is currently dark in production. This matches the
  commit's "Not verified... nasdaq is disabled live today" claim.
- Other callers of `implied_spot`: `tests/test_chain.py`,
  `scripts/probe_cboe_underlying.py` — no other `src` reader.
- `OptionQuote.is_standard` (`src/tbot/data/chain.py:372-375`) is
  `self.root.isalpha()`. `root: str` is a required, non-Optional dataclass
  field (`chain.py:134`), so `.isalpha()` cannot raise on a missing root.

## 4. Ledger replay (boot / rebuild_portfolio path)

Per the near-miss noted in the task brief (a raise in a live stage that
escaped `rebuild_portfolio`'s ledger replay at boot), I specifically checked
whether this change touches that path.

- Grepped `implied_spot` and confirmed no caller in
  `src/tbot/storage/trades.py` (`rebuild_portfolio`) or anywhere in the boot
  sequence. The fix changes only `parity.py`'s internal pairing loop; nothing
  about the change is boot- or replay-reachable in the first place, which
  matches the commit's own "no boot or replay path... calls implied_spot"
  claim, but I traced it independently rather than trusting the statement.
- Copied the live ledger **once**, read-only, into my worktree:
  `sqlite3 "file:$HOME/.trading-bot/tbot.sqlite3?mode=ro" ".backup '<scratch>/ledger_copy_w34.sqlite3'"`.
- Ran, in a throwaway script, with `TBOT_SQLITE_PATH` and `TBOT_DATA_DIR`
  pointed at the copy/scratch dir (never the live paths), and with
  `TBOT_ALLOW_WEBULL` / `TBOT_ALLOW_NASDAQ` explicitly unset so no live venue
  could be armed:
  1. `rebuild_portfolio(conn, starting_cash=25000.0)` →
     **OK: cash=24957.75, positions=14** (3 cross-venue fills correctly
     refused and logged, not raised — this is the documented, tested
     behavior, not the near-miss shape).
  2. `tbot.app.build(env=...)` against that same copied ledger/data dir →
     **OK: returned an `Application`.** The desk halted itself at boot
     because no venue adapter was armed in this replay process ("DESK HALTED
     AT BOOT... no venue adapter here can retake the check") — this is the
     correct, existing degraded-mode behavior for a replay with no broker,
     not a crash, and nothing raised out of `build()`.
- Deleted the ledger copy and the scratch data dir immediately afterward.
  `git status --porcelain --ignored` in the worktree shows only ignored
  cache directories — no stray files.

**Result: `rebuild_portfolio` = ok, `build()` = ok.** No new raise reaches
either path.

## 5. Scope / file-disjointness

`git diff base_tsla...9f31bcb --stat`:
```
 src/tbot/compute/parity.py                                                  | 11 +++
 tests/test_parity_spot_paired_an_adjusted_series_with_a_standard_one.py    | 110 +++
 2 files changed, 121 insertions(+)
```
Only these two files. The change is an early `continue` inside the existing
per-window pairing loop in `implied_spot`; it adds no new raise, no new
control-flow branch reachable outside that loop, and does not touch
`app.py`, `trades.py`, or any other shared file.

## Requirement zero (does the guard refuse anything it shouldn't)

The filter only removes quotes whose `root` is not purely alphabetic
(non-standard/adjusted-deliverable series). The captured Cboe fixture
(`tsla_chain_20260903`, 4,720 quotes, all root `TSLA`) is unaffected — I did
not re-run that specific number myself, but the full suite (which includes
`tests/test_chain.py` against that same fixture) passed, and
`test_the_filter_does_not_cost_a_standard_book_its_estimate` specifically
covers "a clean standard book, mixed with adjusted noise, still answers" in
both directions. A book of only adjusted series correctly returns `None`
(the documented refusal), which is the existing "unknown is not zero"
contract `implied_spot` already had — this fix does not introduce a new way
to refuse a legitimate reading, it removes a way to *invent* a wrong one.

## Verdict

- ruff: clean.
- Full suite: 4,514 tests, 0 failures, 0 errors, 9 skipped (independently run).
- All 4 new regression tests are mutation-proven (fail with the defect
  reinstated, pass restored).
- Call path traced from `tbot.app:main` to the fix; live `/api/health`
  confirms `nasdaq_chain` is currently dark (unknown/never polled), so this
  is a latent-but-real fix, not a currently-exercised live path.
- Ledger replay (`rebuild_portfolio` then `build()`) against a one-time,
  read-only copy of the live ledger: both **ok**, no new raise, no crash-loop
  shape. Copy deleted afterward.
- Scope is exactly the two files the commit claims; no shared file touched.

**safe_to_merge = true**
