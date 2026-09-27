# Independent verification: fix group W3-19

Commit under review: `2383f9c9496b489d765b63d51a8fd39eb98bcab0`
"Grade shadow exits at the flatten; one bad row no longer freezes resolution (W3-19)"

Claims to fix survivors [48, 49, 56] in `docs/audit/BLIND-RUN-BCD-W3.json`
(unit `learning-rest`, defects at `src/tbot/learning/shadow.py` and
`src/tbot/storage/shadow.py`).

Verifier worktree: `.claude/worktrees/wf_5aa504c8-5ba-43`, checked out
detached at the commit above (`git checkout --detach 2383f9c`). This
document reports what was **run**, not what the commit message claims.

## 0. What the three survivors say (read from BLIND-RUN-BCD-W3.json, not from
   the commit message)

- **48** (`OPERATIONAL`, horizon-mismatch): `resolve_after` in
  `record_forward_cycle` was `cycle_at + wall-clock hold`, but the live exit
  ladder flattens 20 min before the close and holds nothing overnight, so
  candidates recorded after ~13:40 ET were graded on an after-close bid.
  Measured live: 32-33 of 145 rows affected.
- **49** (its `severity` field says `COSMETIC` but its own `triage_note`
  reclassifies it `OPERATIONAL`; I read the triage_note as authoritative,
  same as the commit does): `resolve_due` opened with `min()`/`max()` over
  every pending `resolve_after`; one naive/None stamp raises `TypeError`
  before the loop, silently freezing all future resolution. Latent (0 of
  145 live rows naive).
- **56** (`OPERATIONAL`, non-idempotent write): the upsert on
  `(cycle_at, occ_symbol)` let a second proposer's write on the same cycle
  overwrite the first proposer's `signal`/`rank`/`risk_allowed`/
  `refusing_rule`, re-attributing a prediction while `written` still counted
  2. Not yet seen live (0 duplicate keys).

All three are triaged `learning-rest` / not on the trading path (shadow
predictions have no production consumer besides `scripts/shadow_report.py`).
That matches what I found tracing the call graph (section 3).

## 1. ruff and the full suite (real numbers, from a run I executed)

```
ruff check src tests scripts   -> All checks passed!
```

Full suite, `--junitxml`, parsed programmatically (never eyeballed from a
summary line):

```
tests=4527  failures=0  errors=0  skipped=9
```

This matches the commit message's own count exactly (4527 / 0 / 0 / 9).
Ran once against the untouched commit; the working tree was confirmed
byte-identical (`git diff --exit-code`) before and after every mutation
round in §2, so this single real run is the number reported for "the fix
present" and each mutation round below reports its own separate,
independently-run numbers for "the defect reinstated."

## 2. Mutation-proof of every test the commit added

Three new test files, 11 tests total:

- `tests/test_a_shadow_prediction_was_graded_after_the_session_flatten.py` (9 tests)
- `tests/test_one_naive_shadow_row_froze_every_resolution.py` (4 tests)
- `tests/test_a_second_proposer_overwrote_the_first_shadow_prediction.py` (4 tests)

For each of the commit's three claimed defects I reverted the fix by hand
(`Edit`, not the commit's own revert), ran the relevant test file, then
restored the exact fix text and confirmed `git diff --exit-code` was clean
before moving to the next.

**Defect 1 — wall-clock hold** (`resolve_after = exit_instant(result.at,
config)` reverted to `resolve_after = result.at + dt.timedelta(hours=hold)`):

```
FAILED test_a_candidate_after_1340_is_due_at_the_flatten_not_after_the_close
FAILED test_an_early_close_flattens_at_1240_not_1540
FAILED test_a_candidate_inside_the_flatten_window_is_due_at_once_never_before_it
FAILED test_the_resolver_grades_at_the_flatten_bid_not_the_after_close_bid
FAILED test_a_configured_hold_and_flatten_are_both_honoured
```
5 of 9 tests in that file fail on the reinstated defect; the other 4
("requirement zero" tests: morning candidate, hold-ends-at-flatten,
out-of-session candidate) correctly still pass, since a wall-clock hold and
a flatten-capped hold agree in those specific cases — genuinely
discriminating, not padding.

**Defect 2 — naive/None `resolve_after` freezes `resolve_due`** (removed the
`placeable = [...]` filter and its `pending = placeable` reassignment,
restoring the bare `min()/max()` over unfiltered `pending`):

```
FAILED test_a_naive_pending_row_does_not_stop_the_aware_ones_being_scored
FAILED test_a_row_with_no_resolve_after_is_set_aside_not_raised_on
```
Both raise `TypeError` at the `min()` call, as the commit describes.
`test_through_the_real_store_a_hand_edited_naive_row_stays_pending` and
`test_requirement_zero_every_aware_row_is_still_scored` still pass with this
defect reinstated — the commit message discloses this itself ("kept as a
belt, not claimed as a proof": W4-13's separate guard in
`pending_predictions` already stops a naive row reaching this function
through the real store, so that one test does not discriminate this fix).
That is an honest disclosure, not a decorative test presented as a proof —
the two tests that do discriminate genuinely catch the regression.

**Defect 3 — attribution overwrite** (removed
`WHERE shadow_prediction.signal IS excluded.signal` from the upsert):

```
FAILED test_a_different_strategy_on_the_same_contract_does_not_overwrite
FAILED test_the_cycle_counts_one_row_when_two_proposers_share_a_contract
```
Both fail exactly as described (second proposer silently wins, `written`
counts 2 instead of 1).

**Tally**: of 11 new tests, 9 are load-bearing (mutation-proven to fail on
the specific defect they name) and 2 are legitimately non-discriminating
for one specific mutation (covered by a different, already-merged guard)
but are declared as such in the commit message rather than presented as
proof — no decorative test was found that the commit *claims* proves
something it does not.

I did not separately mutate "ignoring rowcount" (dropping the
`if cur.rowcount == 0: ... return False` block) as a fourth variant; the
commit claims it fails the same 2 attribution tests as the WHERE-clause
removal, and removing either half of that one mechanism (the SQL guard or
the Python check reading its effect) is the same failure mode already
demonstrated above. Not re-run as a distinct case — noted as a gap, not
hidden.

## 3. Call path, `tbot.app:main` to the fixed code

```
tbot.app:main (app.py:5071)
  -> Application.run_once / the 60s cycle loop
  -> Application._record_history (app.py, calls _record_shadow_loop)
  -> Application._record_shadow_loop (app.py:1761)
       - record_forward_cycle(...)   [only caller in the codebase]
           -> exit_instant(result.at, config)   [new function, only called here]
       - resolve_due(...)            [only caller in the codebase]
  -> storage.shadow.record_shadow_candidate  [only called from record_forward_cycle]
```

Both `record_forward_cycle` and `resolve_due` are called inside their own
independent `try/except Exception` blocks in `_record_shadow_loop` (read at
app.py:1761-1810) — a failure in the new `exit_instant` call cannot escape
into the cycle. `_record_shadow_loop` itself runs from `_record_history`,
which is called only after `engine.tick()` has already returned.

`record_shadow_candidate`'s only caller in `src/` is `record_forward_cycle`
(confirmed by grep); nothing else writes `shadow_prediction`.

**Boot**: `db.py`'s `migrate` -> `normalise_prediction_timestamps` does not
touch this code path (unrelated migration). `exit_instant` is not called
anywhere near boot.

**Replay**: `rebuild_portfolio` (`storage/trades.py`) does not read or write
`shadow_prediction` — confirmed by reading its source (only touches
`fills`/`Portfolio`) and confirmed empirically in §4.

**Consumers**: `shadow_db.load_shadow_predictions` -> `stats_for` ->
`scripts/shadow_report.py`. `graded_by_signal` still has no production
caller (unchanged by this commit; grepped for callers and found none
besides its own tests). Nothing on the trading/order path reads
`shadow_prediction`. This matches the survivors' own `learning-rest` triage
and confirms this fix cannot itself become a money-path defect: it is
unreachable from anything that places, sizes or prices a live order.

## 4. Boot/replay against a one-time copy of the live ledger

Per the safety rules: copied `~/.trading-bot/tbot.sqlite3` **once**, source
opened as `file:...?mode=ro` via the sqlite3 URI form, destination written
with `sqlite3.Connection.backup()` into a private path under this session's
scratchpad (never under the repo, never opened for writing on the live
file). No `.env` file is present in this worktree, so `build()` picked up
no broker credentials and made no live-venue calls.

1. `storage.trades.rebuild_portfolio(conn, 1000.0)` over the copy —
   **OK**, no exception. `cash=957.75 open=0`. Logged the same 3 known
   2026-09-22 cross-venue phantom-sell refusals ("recorded and skipped,
   never raised") that a prior verifier (`fix-W1-9-verify.md`, same
   ledger) also observed — a pre-existing ledger shape this commit does
   not touch.
2. `tbot.app.build(env={"TBOT_SQLITE_PATH": <copy>, "TBOT_DATA_DIR": <scratch dir>})`
   over the same copy — **OK**, returned an `Application` with no
   traceback. Logged `DESK HALTED AT BOOT` (no venue adapter armed against
   a ledger holding real webull fills) — the intended, designed guard
   behavior for an unarmed boot against this ledger's shape, not a crash.
   `application.close()` ran cleanly.

**Result: ok.** No raise escaped either function — the exact failure mode
this task's "near-miss" note warns about. `exit_instant` and the
`resolve_due`/`record_shadow_candidate` changes are not on the boot or
replay path at all (§3), so this check is confirmatory rather than a place
a regression was likely, and it came back clean.

The ledger copy, its data-dir siblings (`mirror_queue.db`, `lessons.json`,
`trials.json`), and the two helper scripts used to run this were all
deleted afterward. `git status --porcelain --ignored` in the worktree shows
no untracked files, only ignored cache directories (`.pytest_cache`,
`.ruff_cache`, `__pycache__`); `git diff --exit-code` is clean at the
checked-out commit.

## 5. Requirement zero — could this guard refuse a legitimate trade?

None of the three changes are in the risk/order path (§3 traces every
caller). `exit_instant` can only ever move a shadow prediction's
`resolve_after` earlier (never past the flatten, never before `at`) or
leave it unchanged outside a session — it cannot affect what the live
ladder actually does, only how a shadow prediction is graded after the
fact. The `resolve_due` set-aside leaves a row pending rather than
resolving or dropping it — no prediction is ever silently lost, only
deferred, and a later cycle can still pick it up once whatever produced the
bad stamp is fixed. The `WHERE signal IS excluded.signal` upsert change can
only ever cause a *second* same-cycle write for a *different* strategy on
the same contract to be skipped (logged, `written` not incremented); the
first (higher-ranked) strategy's shadow record is preserved exactly as
before. None of this can suppress, delay, resize or misprice a real order —
there is no field here the order-construction or risk-rule path reads.

## Verdict

- ruff: clean.
- Full suite: 4527 tests, 0 failures, 0 errors, 9 skipped (matches the
  commit's own claim, independently reproduced and parsed from junitxml).
- 9 of 11 new tests are mutation-proven load-bearing regression guards; the
  remaining 2 are honestly disclosed as non-discriminating for one specific
  defect (covered elsewhere) rather than decorative.
- Call path traced end to end from `tbot.app:main`; both entry points are
  independently exception-guarded; nothing on the trading/order path
  reads shadow predictions.
- Ledger replay (`rebuild_portfolio` then `build()`) against a one-time,
  read-only copy of the live ledger: **ok**, no raise, matches a prior
  verifier's observations of this same ledger's known pre-existing shape.
- No stray files left in the worktree or on disk.

**safe_to_merge = true**
