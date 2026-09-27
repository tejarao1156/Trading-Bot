# Independent verification: fix group W6-14

Commit under review: `9a9324b481e4bb711383c994e859e9628739d394`
"The preview gate certified 'placed nothing' on reads that never measured it"

Claims to fix survivors[71, 72, 73, 74, 85, 86] in
`docs/audit/BLIND-RUN-BCD-W6.json` (array positions; the JSON's own `index`
field is not unique across units and restarts per unit, so position 71-86 in
the flat `survivors` array is what the task meant). All six are in the
`scripts` unit and land in one file:

- pos 71 (index 1): a 200 with an error envelope (`{"code":"SESSION_EXPIRED"}`)
  fingerprinted as an empty book via `_order_rows` returning `[]` for an
  unrecognised mapping.
- pos 72 (index 3): only `list_order_open` page one was compared; an order
  that filled/rejected/cancelled between the two reads left no open row and
  was certified "placed nothing".
- pos 73 (index 4): the fingerprint covers the whole account, so the launchd
  bot's own DAY orders moving between the two reads would falsely read as
  BOOK_CHANGED (or mask a real change), with no lock check before running.
- pos 74 (index 5): `protective_prices` rounded the stop DOWN; the body
  `protect()` actually sends (`_protective_payload`) rounds it UP -- P1
  previewed a different price from the one that would be placed.
- pos 85 (index 18): a `finally` block re-read the book after a `BaseException`
  (e.g. Ctrl-C) and then let the exception propagate before printing anything,
  discarding the one verdict that matters.
- pos 86 (index 19): `--limit inf` raised `OverflowError` out of
  `round_to_tick`; `--stop 0.004 --stop-limit 0.003` passed the pre-rounding
  positivity check and rounded to `0.00`; `--quantity 0` was never checked.

Diff scope confirmed by `git show HEAD --name-only`: only
`scripts/webull_preview.py` and the new
`tests/test_webull_preview_certifies_only_what_it_measured.py` changed.
(`git diff base_tsla HEAD --stat` shows ~200 unrelated files because
`base_tsla` has moved forward with several other merged fix groups -- W6-4,
W6-5, W6-7, WB-3 -- since this branch's parent commit `4c16b46`; that is a
pre-existing divergence between this branch and the current tip of
`base_tsla`, not something introduced by 9a9324b, and is worth the merge
operator's attention when this is actually merged.)

## 1. ruff and full suite

```
ruff check src tests scripts       -> All checks passed!
pytest -q -p no:randomly --junitxml -> 4622 tests, 0 failures, 0 errors, 9 skipped
```

Counted from the junitxml, not from a summary line (summed `tests`,
`failures`, `errors` across all `<testsuite>` elements). Matches the numbers
claimed in the commit message exactly.

## 2. Mutation-testing every added regression test

Backed up `scripts/webull_preview.py`, reinstated each described defect one at
a time by editing the fixed file directly (not the test), ran the specific
test(s), confirmed the failure, then restored the file byte-for-byte from the
backup before the next mutation. `git status --porcelain --ignored` was clean
(showed only gitignored `__pycache__`/`.pytest_cache`/`.ruff_cache`) after
restoring, confirming no stray edit survived.

| # | Mutation | Test(s) | Result |
|---|---|---|---|
| 71 | `_is_order_list` forced to always return `True` (any body treated as an order list) | `test_an_error_envelope_on_a_200_was_read_as_an_empty_book` | **FAILS** as expected (`assert () is None` — the guard no longer catches the SESSION_EXPIRED envelope) |
| 72a | `Experiment`'s history field hard-coded to `BOOK_UNCHANGED` regardless of the real comparison | `test_an_order_that_filled_between_the_reads_was_certified_as_never_placed`, `test_the_placed_nothing_claim_survived_an_unreadable_order_history` | **Both FAIL** as expected |
| 72b | `_read_orders` short-circuited to return after the first page (pagination ignored) | `test_the_second_page_of_open_orders_was_never_read`, `test_a_paging_loop_was_read_as_a_complete_book` | **Both FAIL** as expected |
| 73 | `bot_holding_the_account(dirs)` call in `main` replaced with a hard-coded `None` | `test_the_probe_ran_while_the_bot_was_trading_the_same_account`, `test_an_unreadable_lock_was_taken_to_mean_the_bot_was_not_running` | **Both FAIL** as expected |
| 74a | `protective_prices`'s `round_to_tick(stop, "up")` reverted to `"down"` | `test_the_previewed_stop_was_rounded_the_other_way_from_the_one_protect_sends` | **FAILS** as expected (`'0.71' == '0.72'` assertion fails) |
| 74b | `main`'s `drift = drift_from_protect(...)` gate replaced with `drift = set()` (the field-for-field P1-vs-protect() check disabled) | full new test file | **All 20 tests still pass** — see finding below |
| 85 | `run_experiment`'s `try/except BaseException: ... print verdict ... raise` reverted to a plain `try/finally` that re-reads the book but never prints | `test_an_interrupted_probe_run_threw_away_the_book_it_had_just_read` | **FAILS** as expected (`"INTERRUPTED during P1" not in out`) |
| 86a | Post-rounding `_require_price` re-checks on `stop` and `stop_limit` removed (only the pre-rounding check remains) | `test_a_sub_tick_stop_rounded_to_zero_and_was_called_a_price` | **FAILS** as expected (`DID NOT RAISE ValueError`) |
| 86b | `if args.quantity < 1: raise ValueError(...)` removed from `main` | `test_an_unusable_price_escaped_as_a_traceback_instead_of_exit_5` (8 parametrised cases incl. `--quantity 0`, `--quantity -1`) | **All 8 still pass** — see finding below |

Every test that is the *primary*, named regression for one of the six
survivors genuinely guards it: reinstating the described defect made the
named test fail, and restoring the fix made it pass again. None of the eight
core assertions is decorative.

### Two gaps found (both non-blocking, reported for the record)

1. **74b — the `drift_from_protect` gate inside `main()` has no test that
   exercises it through `main`.** `drift_from_protect()` itself is unit-tested
   directly (`test_a_probe_body_that_drifted_from_protect_was_previewed_anyway`)
   and that test correctly fails/passes on its own mutations. But no test in
   the new file calls `main()` with a body engineered to drift and asserts
   `EXIT_PROBE_DRIFT` (7) comes back. Disabling the wiring in `main` (setting
   `drift = set()` unconditionally) left all 20 tests in the file green. The
   commit message describes this wiring as part of the fix ("P1 is compared
   field for field with it before anything is sent (exit 7 on any drift)"),
   so this is a real coverage gap on the *integration* of an otherwise
   correctly-tested unit, in the same shape CLAUDE.md's "component that is
   built, tested and never called" warns about — except here it *is* called,
   just not proven to be called by any test. Not blocking: the underlying
   rounding-direction defect that this script's docstring is most worried
   about (`--stop 0.715` -> 0.71 vs 0.72) is independently and correctly
   caught by test 74a's target line (`protective_prices` itself), so the
   operator-facing bug described in survivor 74 is genuinely fixed and
   genuinely guarded. Only the second-layer defence (the drift check as a
   backstop against a *future* divergence between the two builders) is
   unverified by test.
2. **86b — the explicit `quantity < 1` guard in `main()` is redundant with,
   and currently masked by, `WebullBroker._order_payload`'s own check**
   (`src/tbot/broker/webull.py:1358-1359`, `if intent.quantity <= 0: raise
   BrokerError(...)`), which fires a few lines later in `main` inside
   `build_bodies` and is caught by the same `except (..., BrokerError)` block,
   producing the same `EXIT_UNUSABLE_PRICES` exit code. Removing the new
   `quantity < 1` check left all 8 parametrised cases in
   `test_an_unusable_price_escaped_as_a_traceback_instead_of_exit_5` green,
   including the two quantity cases, because the broker-level check catches
   them anyway before anything is sent. Behaviourally harmless (both paths
   fail closed with the documented exit code and nothing sent) and not a
   safety concern, but the specific line the commit message credits with
   fixing "`--quantity 0` was never checked" is not uniquely proven by any
   test — the safety property it restates was already true one layer down.

Both gaps are documentation/coverage nitpicks on defences that are otherwise
redundant or independently covered elsewhere in the same commit; neither
leaves an actual hole in the operator-facing safety claims the script makes.

## 3. Call path from `tbot.app:main` to the fixed code

```
grep -rn "webull_preview" src/ scripts/ tests/
```

Nothing under `src/` imports `scripts/webull_preview.py` — the only
references are a prose mention in a `broker/webull.py` docstring and the two
test files that load it via `importlib.util.spec_from_file_location` (a
standalone exec, not an import of a module on the app's import graph).

**There is no call path from `tbot.app:main` (or from `Engine`, the trading
loop, `rebuild_portfolio`, or any boot/replay path) to this file.**
`scripts/webull_preview.py` is a standalone, hand-run operator CLI: it builds
its own `WebullBroker`, reads/previews against the venue directly, and is
invoked only as `python scripts/webull_preview.py ...`. This matches the
commit message's own claim ("git grep: nothing in src/ imports this script,
so no boot, replay or cycle path can reach any of them") and I independently
confirmed it by grep rather than trusting the report. Given that, this fix
cannot reproduce the "near-miss" pattern called out in the task (a new raise
escaping into `rebuild_portfolio`'s boot replay): none of the six fixes touch
`src/`, `rebuild_portfolio`, or anything on the boot path at all.

I also checked that the new raises the commit introduces are all contained
within this file's own error handling: `_next_page`'s `ValueError` is caught
inside `_read_orders`'s `except Exception`; `_require_price`'s `ValueError`
is caught by `main`'s `except (ValueError, OverflowError)` around
`protective_prices` and by `except (ValueError, OverflowError, BrokerError)`
around `build_bodies`; the held-and-re-raised `BaseException` in
`run_experiment` was already propagating before this change (per the commit
message) and only reaches `sys.exit(main())` at the bottom of this
standalone script, never a production entry point.

## 4. Ledger replay (`rebuild_portfolio` then `build()`)

Copied the live ledger **once**, read-only source, via
`sqlite3 "file:~/.trading-bot/tbot.sqlite3?mode=ro" ".backup ..."` into a
scratch directory, then pointed `TBOT_DATA_DIR` at that copy (env stripped of
all `WEBULL_*`, `DATABENTO_*`, `POSTGRES_*`/`PG*`, and `TBOT_ALLOW_*`
variables so nothing could reach a real venue, vendor or Postgres).

```
rebuild_portfolio ok: cash=934.51 positions=15   (replayed 50 fills from the ledger)
build() ok: Application
```

Both completed with no traceback. `build()` logged a `DESK HALTED AT BOOT`
message and three skipped cross-venue-fill warnings — both are pre-existing,
expected degraded-mode behaviour unrelated to this fix (the halt fires
because I deliberately removed the Webull credentials from the scratch env,
so no venue adapter could retake the "is the venue still there" check against
a ledger that records real webull fills; the skipped fills are simulator/webull
cross-venue rows the ledger already contained). Since this fix touches
neither `src/tbot/app.py`, `src/tbot/storage/trades.py`, nor any file on the
boot/replay path (see section 3), this result is exactly what was expected:
replay behaviour is unaffected by this commit either way.

Deleted the ledger copy and the scratch data directory immediately after
(`rm -rf /tmp/w614_ledger_copy`), confirmed the live
`~/.trading-bot/tbot.sqlite3` was only ever opened `mode=ro`, and confirmed
the live bot (`launchd ai.wybe.tbot`, port 8787) was untouched throughout —
`curl -s http://127.0.0.1:8787/api/status` after the replay still reports
`"live":true` and normal cycle counts.

## 5. Working tree hygiene

`git status --porcelain --ignored` at the end shows only gitignored cache
directories (`.pytest_cache/`, `.ruff_cache/`, `__pycache__/`), no tracked or
untracked files left behind from probing.

## Verdict

- ruff: clean.
- Full suite: 4622 tests, 0 failures, 0 errors, 9 skipped — matches the
  commit's own claim, verified independently via junitxml, not a summary line.
- All eight primary regression-test assertions for survivors 71, 72
  (including the pagination sub-cases), 73, 74, 85 and 86 are genuinely
  mutation-proven: each failed when its described defect was reinstated in
  the fixed file and passed again once restored.
- Two secondary defences described in the commit message (the `main()`-level
  drift gate for 74, and the explicit `quantity < 1` check for 86) are not
  uniquely exercised by any test, because in both cases a different,
  already-existing check in the same commit or in `WebullBroker` catches the
  same bad input first. This does not leave the two named survivors
  unguarded — their described symptoms are independently caught by other,
  genuinely mutation-proven tests in this same file — so I am treating it as
  a coverage note rather than a blocking gap.
- No call path exists from `tbot.app:main`, `Engine`, or `rebuild_portfolio`
  to any of the changed code; this is a standalone operator script never
  imported from `src/`. Confirmed by `grep`, not by trusting the commit
  message.
- Ledger replay (`rebuild_portfolio` then `build()`) against a one-time,
  read-only copy of the live ledger completed with no exception. Copy
  deleted; live bot confirmed still running afterward.

**safe_to_merge = true**, with the two coverage notes above worth a follow-up
(not a blocker): add a `main()`-level test for `EXIT_PROBE_DRIFT`, and either
drop the redundant `quantity < 1` check in `webull_preview.py` or add a test
that isolates it from the broker's own guard (e.g. by stubbing
`build_bodies`).
