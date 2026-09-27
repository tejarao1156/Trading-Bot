# Independent verification: W6-20

Commit under review: `8bfa91d` ("Fix W6-20: review_blockR_refutations crashed
on the rewritten guard and printed REFUTED whatever it measured"), checked out
detached in an isolated worktree. Parent: `e01f53e`. Files touched:
`scripts/review_blockR_refutations.py`, `tests/test_review_blockR_refutations_script.py`.

I did not read the author's own claims before running anything; everything
below is from running the code myself.

## 1. Lint and full suite

- `ruff check src tests scripts` -> **All checks passed!**
- Full suite, `pytest -q -p no:randomly --junitxml=...`:
  **5,061 tests, 0 failures, 0 errors, 12 skipped**, 163.12s. Matches the
  commit message's own numbers exactly.

Working tree was clean before and after every step (`git status --porcelain`
empty at both ends; only ignored `__pycache__`/`.pytest_cache`/`.ruff_cache`
directories present, none of it new to this commit).

## 2. Mutation-testing every test the fix added

`tests/test_review_blockR_refutations_script.py` has 12 tests (6 plain +
`test_the_exit_code_says_whether_a_refutation_stands` parametrized 6 ways). For
each of the five defects the commit message names, I reinstated the exact
defect in `scripts/review_blockR_refutations.py`, ran the file's tests, then
`git checkout --` to restore before the next mutation. Every mutation was run
and reverted individually; `git diff --stat` was empty after every restore.

| defect reinstated | tests that caught it | result |
|---|---|---|
| `guard.WATCHED`/`guard.CHAIN_SUMMARY_TOTAL` read directly, no shape detection | `test_..._does_not_crash_on_the_guard_it_reads_having_been_rewritten`, `test_an_unrecognised_guard_shape_is_unchecked_not_refuted`, `test_two_totals_in_the_tree_are_still_reported_as_refuted` | 3 FAILED (AttributeError on `guard.WATCHED`) |
| section 1 prints/returns REFUTED unconditionally | `test_the_script_does_not_print_refuted_when_every_solved_at_is_absent` | FAILED |
| section 2 prints/returns REFUTED unconditionally | `test_the_script_does_not_crash_on_the_guard_it_reads_having_been_rewritten` | FAILED |
| `main()` returns 0 unconditionally | `test_the_exit_code_says_whether_a_refutation_stands` | 5 of 6 parametrizations FAILED |
| missing book folded into `False` instead of `None` | `test_a_missing_book_is_unchecked_and_not_a_clean_result` | FAILED |
| unrecognised guard shape folded into `False` instead of `None` | `test_an_unrecognised_guard_shape_is_unchecked_not_refuted` | FAILED |

I additionally mutated the two "other direction" branches (section 1's
`if nonnull:` and section 2's `if len(totals) > 1:`, each forced to `False`
instead of the correct condition) to make sure the two tests that check "a
real refutation is still reported as one" are not decorative:

- `test_the_script_still_prints_refuted_when_a_solved_at_is_present` -> FAILED
  under that mutation.
- `test_two_totals_in_the_tree_are_still_reported_as_refuted` -> FAILED under
  that mutation.

**All 12 tests are genuine regression guards. None are decorative** (none
passed with the mutation reinstated). Full test file re-run after the last
restore: 12/12 pass, file byte-identical to HEAD (`git diff` empty).

## 3. Call path from `tbot.app:main` to the fixed code

`grep -rln "review_blockR" .` (whole repo, excluding `.git`) returns exactly
one file: the new test, `tests/test_review_blockR_refutations_script.py`.
Nothing in `src/`, no Makefile, no `.plist`, no CI workflow, no other script
references `review_blockR_refutations.py`. `src/tbot/app.py` has no import of
`scripts` (the one hit for the string "scripts" there is a comment, not code).

**Conclusion: there is no call path from `tbot.app:main` (or from any boot or
replay path) to this script.** It is a standalone, operator-run diagnostic
(`python scripts/review_blockR_refutations.py`, read-only against
`~/.trading-bot/parquet/option_book` and a guard test file) with zero callers
besides its own test. This matches the commit's own "Reader: an operator runs
this script by hand" claim, and I confirmed it independently rather than
trusting the claim.

Given that, the file's exception-handling changes cannot affect the trading
loop, boot, or replay in any way — there is nothing upstream of it to break.

I also diffed the commit for any added `raise` statement (the near-miss this
task warned about): `git show HEAD -- scripts/... tests/...` has zero added
lines containing an actual `raise` statement. The three hits for the substring
"raise" in the diff are all in docstrings/comments ("...raised AttributeError
on it", "...must return a verdict, not raise..."). **No raise was added
anywhere in this diff**, consistent with the commit message, and irrelevant to
boot/replay regardless since nothing calls this script from there.

## 4. Ledger replay (pure, read-only source, one-time copy)

Confirmed the live bot was running before touching anything:
`curl http://127.0.0.1:8787/api/status` -> `"live":true`, `"run_state":"live"`,
cycles=77. `launchctl list` shows `ai.wybe.tbot` present. I did not restart,
stop, or reconfigure it, and made no HTTP calls besides that one read-only
status check.

Copied `~/.trading-bot/tbot.sqlite3` **once**, opened `mode=ro` as the source,
via `sqlite3.Connection.backup()` into a scratch path outside the repo
(`/private/tmp/.../scratchpad/ledger_replay/ledger_copy.sqlite3`). All
subsequent reads/writes were against that copy only; the original was never
reopened.

Ran, against the copy:
1. `tbot.storage.trades.rebuild_portfolio(conn, 1000.0)` directly ->
   **OK**. Replayed 50 fills; cash $934.51; 15 open positions after replay
   (`rebuild_portfolio` itself logs "replayed 50 fills from the ledger: cash
   $934.51, 0 open" for its own internal accounting step, then the surrounding
   `build()` call also logged 3 cross-venue fills skipped and reconciled by
   hand, which is expected, logged behavior from the guard added for the
   2026-09-22 near-miss — not new to this diff, not a raise, not silent).
2. `tbot.app.build(env, broker=SimulatedBroker())` with
   `TBOT_SQLITE_PATH` pointed at the same copy and `TBOT_DATA_DIR` pointed at
   a scratch dir, `broker=SimulatedBroker()` passed explicitly so the
   `broker or _live_broker(...)` short-circuit never constructs a live Webull
   adapter and no `.env` exists in this worktree for `load_dotenv()` to read
   anyway -> **OK**, returned an `Application` instance, no exception, no
   traceback.

**Result: ok.** Both `rebuild_portfolio` and `build()` completed without
raising against a real copy of the live ledger. This directly exercises the
boot/replay path the task's "near-miss" warning was about, and it passed.

Deleted the copy and its scratch directory immediately after
(`rm -rf .../ledger_replay`). Confirmed via `ls` that the copy no longer
exists and no ledger artifacts remain outside the scratchpad.

## 5. Repo hygiene

`git status --porcelain --ignored` in the worktree shows only the pre-existing
ignored cache directories (`__pycache__`, `.pytest_cache`, `.ruff_cache`) and
zero tracked-file changes; nothing was left staged or modified. No `.env` was
read, written, or created. No order was placed, cancelled, amended, or
previewed at Webull. The live bot's ledger file itself was opened exactly once
in this session, `mode=ro`.

## Verdict

- `ruff check`: clean.
- Full suite: 5,061 tests, 0 failures, 0 errors, 12 skipped.
- All 12 new/changed tests are mutation-proven guards; none decorative.
- No call path from `tbot.app:main` or any boot/replay path to the fixed
  script; it is a standalone operator tool with no other callers in the repo.
- No `raise` was added anywhere in the diff.
- Ledger replay (`rebuild_portfolio` then `build()`) against a real copy of
  the live ledger: **ok**, no raise, no traceback.
- Worktree left clean; ledger copy deleted; live bot untouched.

**safe_to_merge = true.**
