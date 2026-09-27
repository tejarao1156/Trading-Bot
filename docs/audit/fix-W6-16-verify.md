# Independent verification: fix W6-16

Commit under test: `2e0a91e8546d87c711d4be280f2026a53efe76cf` — "The Webull
comparison scored a one-sided quote and a stale chain as disagreement".
Checked out detached in my own worktree with `git checkout --detach 2e0a91e`
on top of parent `adf4f1c` (`Merge fix W2-5: ...`). Claims to fix
survivors[78, 79] of `docs/audit/BLIND-RUN-BCD-W6.json`.

Files touched by the commit: `scripts/compare_webull_chain.py` (95 lines
changed) and a new test file,
`tests/test_the_webull_comparison_scored_a_one_sided_quote_and_a_stale_chain_as_disagreement.py`
(231 lines, 10 test cases including a 2-way parametrize).

I did not read the author's own report/commit prose as evidence — everything
below is from running the code myself.

## 1. ruff and full suite

```
python -m ruff check src tests scripts
  -> All checks passed!

python -m pytest -q -p no:randomly --junitxml=junit_out.xml
  -> 4649 tests, 0 failures, 0 errors, 9 skipped, 175.5s
```

(junitxml counted programmatically from the `testsuite` attributes, not by
reading the dot summary line.) This matches the commit message's own claimed
numbers exactly (4649/0/0/9), and I ran it fresh myself rather than trusting
that claim. `junit_out.xml` was deleted after counting; it is not part of the
diff.

## 2. Mutation-testing every new test

For each guard the fix adds, I reinstated the pre-fix defect in
`scripts/compare_webull_chain.py`, re-ran only the new test file, confirmed
the expected test(s) failed, then restored the file from an unmodified copy
(`/tmp/compare_webull_chain.py.orig`, deleted at the end) before the next
mutation. All mutations and results:

1. **Drop the one-sided/crossed guard entirely** (`if False:` instead of
   `if q.bid <= 0 or q.ask <= 0 or q.ask < q.bid:`) →
   `test_a_one_sided_webull_quote_is_not_compared_as_if_its_mid_were_half_the_ask`
   and `test_a_crossed_webull_quote_is_not_reported_as_the_tightest_spread`
   both FAIL, as expected (median $1.900 instead of $0.000; tightest spread
   reported as `$-0.100`).
2. **Narrow the guard to catch only crossed, not one-sided** (`if q.ask <
   q.bid:`) → only the one-sided test FAILS (median $1.900); the crossed test
   still passes, exactly the asymmetric result the mutation should produce.
3. **Widen the guard to also drop a locked book** (`q.ask <= q.bid`) →
   `test_a_two_sided_quote_is_still_compared` FAILS (drops from "over 2
   contracts" to "over 1 contracts"), proving that test actually exercises the
   both-directions requirement (Requirement Zero) rather than being
   decorative.
4. **Ignore `realtime_spot`, fall through to `spot` first** →
   `test_the_ladder_is_centred_on_the_realtime_spot_not_the_delayed_chain_spot`
   FAILS (ladder asks about strike 380.0 instead of 377.5, i.e. centred on the
   delayed chain).
5. **Drop the "delayed chain"/"STALE or age unknown" label on the spot
   fallback** (`return float(v), "spot"`) →
   `test_a_chain_spot_fallback_is_named_as_the_delayed_chain` FAILS (`"delayed
   chain"` no longer in output).
6. **Make `_chain_comparable` always return `True`** (bypass the `stale`
   check entirely) →
   `test_a_stale_bot_chain_is_not_scored_as_agreement_with_a_fresh_webull_mid`
   and `test_an_unknown_chain_age_is_not_read_as_fresh` both FAIL (a median
   line appears where there should be none).
7. **Make `_chain_comparable` always return `False`** (score nothing, ever) →
   `test_a_one_sided_webull_quote_is_not_compared_as_if_its_mid_were_half_the_ask`,
   `test_a_two_sided_quote_is_still_compared`, and
   `test_a_fresh_bot_chain_is_still_scored` all FAIL — proves the "fresh chain
   is still scored" direction of Requirement Zero is real, not assumed.

Every guard the commit adds has at least one test that provably depends on
it; none of the ten test functions in the new file are decorative. (I did not
separately mutate `test_no_spot_from_the_dashboard_still_exits_cleanly`,
which the commit itself says is pre-existing coverage of the early-return
path, not a new guard — reading the diff confirms that branch (`if spot is
None`) is unchanged by this commit.)

`scripts/compare_webull_chain.py` was byte-for-byte restored to the commit's
version after the last mutation (`git status --porcelain` shows no diff
against `HEAD`); the `.orig` scratch copy was deleted.

## 3. Call path from `tbot.app:main` to the fixed code

```
grep -rn "compare_webull_chain" src/ tests/
  src/tbot/data/webull_quotes.py:278   -- a comment only, referencing the script by name
  src/tbot/data/webull_quotes.py:533   -- a comment only
  tests/test_a_configured_endpoint_is_not_a_dialled_endpoint.py:201 -- a comment
  tests/test_the_webull_comparison_scored_a_one_sided_quote_and_a_stale_chain_as_disagreement.py -- this commit's own test, imports the script by path via importlib

grep -rn "import scripts|from scripts|scripts\." src/
  (no import of this script anywhere in src/)
```

`scripts/compare_webull_chain.py` is a standalone operator tool invoked
directly (`./.venv/bin/python scripts/compare_webull_chain.py`). It is never
imported by `tbot.app`, `tbot.engine`, or anything under `src/`. `main()` in
`tbot/app.py` (line 5071) has no reference to it, directly or transitively.
The commit message's own claim — "No raise was added... nothing on a boot or
replay path imports it" — checks out: I traced every caller myself via grep
and found only the operator's own shell invocation and this commit's test.

This matters for the near-miss lesson in tonight's brief (a raise escaping
`rebuild_portfolio` at boot): this fix touches a script with **zero** callers
inside `src/`, so there is no path by which a change here could reach boot or
replay. I still checked §4 to be sure `rebuild_portfolio`/`build()` are
unaffected as a sanity check, not because the diff suggested a risk.

## 4. Ledger replay

Copied the live ledger **once**, via a read-only SQLite connection
(`file:...?mode=ro`) backed up into a fresh local file with Python's
`sqlite3.Connection.backup()` (this captures WAL-resident rows that a plain
`cp` of just the `.sqlite3` file would have missed — the live file had an
active 5 MB `-wal`). Copy lived at
`<scratchpad>/tbot_replay_copy.sqlite3`, deleted immediately after the test
completed.

Ran a small script (also deleted after use) that:
- set `TBOT_SQLITE_PATH` to the scratch copy and `TBOT_DATA_DIR` to a fresh
  scratch directory (so `checkpoint.json`, `lessons.json`, `config_cache.json`
  etc. never touch the real `~/.trading-bot`),
- forced `TBOT_WEBULL_QUOTES=""` before calling `build()` so a later
  `load_dotenv()` inside `build()` (which does walk up to the real repo-root
  `.env`, confirmed present) cannot arm anything, since `load_dotenv()`
  defaults to `override=False`,
- imported `tbot.app` fresh in this subprocess (so `_WEBULL_ARMED_AT_START`,
  a module-level constant frozen at import time, reads this process's own
  clean environment, not whatever the real `.env` sets) and called
  `app.build()`.

Result:

```
replayed 50 fills from the ledger: cash $934.51, 0 open
ERROR  replay skipped 3 cross-venue fill(s); ... reconcile by hand ...
ERROR  DESK HALTED AT BOOT: ... A simulator running against it would write
       fills that never happened ... set TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK=1
MODULE-LEVEL ARMED FLAGS AT IMPORT: False
build() OK: Application
broker: StrandedBookBroker
portfolio cash: 934.5100551999999
portfolio positions: 15
```

`rebuild_portfolio` then `build()` completed without raising. The halt is the
*designed* outcome for replaying a real Webull-venue ledger with the venue
unarmed in this throwaway process (`_desk_broker` refuses to hand a
real desk's book to a simulator) — not a defect, and unrelated to this
commit; `StrandedBookBroker` never places an order, it only halts and
explains why on every cycle. No order was placed, no fill was invented, and
nothing was written back to the real ledger (`TBOT_SQLITE_PATH` pointed only
at the scratch copy throughout).

I double-checked I had not touched the live bot: `curl -s
http://127.0.0.1:8787/api/status` after the replay still shows the live
process running normally (`"live":true`, `cycles:75`, `cycle_at` advancing).
A `~/.trading-bot/checkpoint.json` mtime that looked suspiciously close to my
test's wall-clock time turned out to be the live bot's own concurrent cycle
(`cycle_at` in `/api/status` matched it to the second) — coincidence of the
live bot's own ~60s cadence, not my script; I did not touch `TBOT_DATA_DIR`'s
default in that process because I always overrode it explicitly.

Boot-replay verdict: **ok**.

## 5. Cleanup

Deleted: `tbot_replay_copy.sqlite3`, the scratch `replay_data_dir`, the
one-off replay script, `compare_webull_chain.py.orig`, `junit_out.xml`, and
all `__pycache__` directories created by the test runs.
`git status --porcelain --ignored` in this worktree shows nothing outstanding
beyond this verify file itself.

## Verdict

- ruff: clean.
- Full suite: 4649 tests, 0 failures, 0 errors, 9 skipped — matches the
  commit's own claim, independently reproduced.
- All new tests are mutation-proven; none are decorative.
- Call path: the changed script has no caller anywhere in `src/`, so boot and
  replay (`tbot.app:main` → `build()` → `rebuild_portfolio`) cannot be
  affected by this change — confirmed by grep, not assumed from the commit
  message.
- Ledger replay against a real (copied, then deleted) live ledger: ok, no
  raise, no order placed, live bot undisturbed.

**safe_to_merge: true**
