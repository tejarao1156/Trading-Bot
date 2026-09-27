# Independent verification: fix group W1-1

The requested path was in the shared checkout
(`<repo>/docs/audit/fix-W1-1-verify.md`). This agent is isolated to its worktree, so the tool refused a
write there. These notes are in the worktree copy of the same relative path, `docs/audit/fix-W1-1-verify.md`
under `.claude/worktrees/wf_114a5fc3-294-15`, and are the only file this verification leaves behind.

- Commit verified: `2d6f0ea8d576a8c4a0939cfb8e7b03315d19bf31` (detached HEAD in worktree
  `wf_114a5fc3-294-15`). Its parent is `6d47413`, and the merge-base with `base_tsla` is `bdfe5db`.
- Claim: it fixes survivors [0, 1, 2, 4, 11, 12] of `docs/audit/BLIND-RUN-BCD-W1.json`
  (E1-3, E1-6, E1-7, E1-11, engine-3#4 and engine-3#12).
- Files changed against `base_tsla`: `src/tbot/engine.py` (+234/-26), `tests/test_blind_w1_engine.py` (new,
  15 tests) and `tests/test_news_store.py` (1 test renamed and re-documented, 1 new test).
- I did not read the author's report. Everything below comes from running the code.

## 1. Lint and full suite

- `ruff check src tests scripts`: **All checks passed** (exit 0).
- The full suite was run as `pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`, and the counts
  come from the junit XML, not from the summary line:
  **tests=4526, failures=0, errors=0, skipped=9** (326.8 s on a heavily contended host).

## 2. Mutation proof of every added test

Method: I copied `src`, `tests`, `scripts` and `pyproject.toml` into a scratch directory, so that the
full-suite run was never touched. I applied one mutation at a time to the fixed `engine.py` with anchored
string replacement (each anchor asserted unique), ran the named test with the venv interpreter, captured
the `E AssertionError` line as evidence, and restored the file.

A caution for other verifiers: my first matrix resolved the venv `python` symlink to the base uv
interpreter, which has no pytest. Every "failure" in that run was `No module named pytest` rather than an
assertion. I discarded it and re-ran with the unresolved venv path. The results below are from the re-run,
and each one shows a real assertion message. A control run after all restores was green, with 42 passed
across the two files.

As a baseline, running the new tests against `bdfe5db`'s `engine.py` (the whole defect reinstated) gave
11 FAILED: the 10 regression tests and the news_store end-to-end test, plus
`test_a_shut_market_still_returns_before_reconcile` on its warm-up premise, which reads the new attribute.
The 5 requirement-zero tests PASSED there. That is expected, because they guard against over-reach and
need their own mutations, listed below.

### Defect reinstated, one survivor at a time

| mutation | test | result | evidence |
|---|---|---|---|
| S0: `hysteresis_hold = False` | `test_the_first_cycle_of_every_session_skipped_reconcile_and_exits_for_ladder_hysteresis` | FAILS | "the venue was never reconciled on the first open cycle" |
| S0 | `test_a_flapping_mark_held_the_ladder_at_L0_so_no_exit_ever_ran` | FAILS | "cycle 0: ... the exit stage never ran" |
| S1: terminal-unfilled branch disabled | `test_a_rejected_entry_was_reported_as_an_order_and_its_reason_was_lost` | FAILS | "a rejected entry was reported as an order: [PlacedOrder(rej-000001 ...)]" |
| S1 | `test_an_entry_cancelled_unfilled_was_reported_as_an_order` | FAILS | "an unfilled, cancelled entry was reported" |
| S2: dedupe hand-back branch disabled | `test_the_venues_dedupe_handed_back_the_old_filled_order_and_it_was_reported_as_new` | FAILS | "order sim-... was reported as this cycle's order" |
| S4: `last_clusters` assigned unconditionally | `test_a_news_poll_that_raised_replaced_the_news_world_with_an_empty_one` | FAILS | "a failed poll erased the last news" |
| S4 | `test_a_skipped_news_poll_replaced_the_news_world_with_an_empty_one` | FAILS | "a skipped poll erased the last news" |
| S4 | `test_news_store.py::test_a_skipped_poll_no_longer_suppresses_the_repeat_write_but_it_stays_idempotent` | FAILS | "premise (E1-11): a skip keeps the stale world, not []" |
| S11: `_release_before_exit` returns `None` when switched off | `test_switching_protection_off_let_an_exit_go_out_beside_the_stop_it_left_resting` | FAILS | "the lot was never asked about" |
| S12: replace-in-place disabled | `test_an_acknowledged_drawdown_was_written_twice_into_one_cycle` | FAILS | two DRAWDOWN ACKNOWLEDGED lines |

### Over-reach mutations (requirement zero: the guard must not refuse legitimate work)

| mutation | test | result | evidence |
|---|---|---|---|
| M3: `market_open` dropped from `hysteresis_hold` and from the halt return | `test_a_shut_market_still_returns_before_reconcile` | FAILS | "reconciled=True" on a shut market |
| release on the venue's first answer (`venue_confirmed = halt is None`) | `test_a_venue_that_answered_once_after_a_halt_still_waits_one_cycle` | FAILS | "the ladder's one-cycle confirmation was bypassed" |
| every entry classified as not reported | `test_a_filled_entry_is_still_reported_as_an_order` | FAILS | `['suppressed']` |
| an empty successful poll not believed (`if news_read and clusters`) | `test_a_poll_that_succeeds_with_nothing_does_empty_the_news_world` | FAILS | stale clusters kept |
| unknown or raised read holds the exit | `test_with_the_switch_off_an_exit_on_a_clear_or_unreadable_lot_still_goes` | FAILS | "answer None held a legitimate exit" |
| a broker with no read holds the exit | `test_a_simulator_exit_asks_nothing_and_goes` | FAILS | position still open |

**Totals: 16 added tests, all 16 mutation-proven, 0 decorative.**

The renamed pre-existing test `test_the_repeat_write_guard_skips_when_identity_and_emptiness_agree` covers
`app.py`'s guard arithmetic, which this diff does not change. It is not a regression test for this fix, so I
have not counted it either way.

## 3. Call path from `tbot.app:main`

`main` (app.py:5071) calls `build`, then `_run_loop`/`_serve`, then `_supervised` → `Application.run` (loop,
app.py:1307), or `--once` (app.py:5250). Both reach `Application.run_once` (app.py:998), which calls
`self.engine.tick(at)` (app.py:1101). Inside `Engine.tick`:

- The survivor 0 release is inline in `tick`. `venue_confirmed` and the `_venue_answered_last_cycle` write
  are at engine.py:1017-1018. `hysteresis_hold`/`acting` are at 1085-1086, the halt return at 1100, and
  `acting.may_close` gates the exits at 1223. Entries remain gated on `level.may_open` at 1346, and L0 is
  never allowed to open.
- Survivor 4: `news_read` is set only after `fetch_news` returns, and `last_clusters` is published only
  when it is set (about line 1040). The readers are `dashboard.publish_cycle` (app.py:1168),
  `publish_view` for the Strategy Lab (app.py:1420), `_record_news` (app.py:1732), and `web/api.py:908/916`.
- Survivors 1 and 2: `_not_this_cycles_order` (engine.py:4723) is called at engine.py:1510 before
  `_record_entry`, `apply_order`, `_record` and `_arm_protection`, all of which still run for every order.
  The readers of `result.orders` are `summary()`/`traded`, `app._record_refusals` (app.py:1366, the buy
  decision rows) and `app._learn` (app.py:1918). The fill keys match `Portfolio.apply_order`'s
  `f"{idempotency_key}:{i}"` (portfolio.py:~824).
- Survivor 11: `_run_exits` (engine.py:2191) → `_release_before_exit` (2406/3418) →
  `_orphaned_sell_on_the_lot` (3506) → `WebullBroker.resting_sell_on_contract` (webull.py:2250). That is
  one `list_order_open` read, which returns True, False or None.
- Survivor 12: `_drawdown_gate` (3683) is called from `tick` at 989 and 1311.

## New raises, and boot/replay reachability

- The diff adds no `raise`. Both new helpers catch every exception: `_orphaned_sell_on_the_lot` logs and
  returns None, and `_not_this_cycles_order` logs and reports the order. The set-by lookup in the
  hysteresis message has its own try.
- None of the changed functions is reachable from `rebuild_portfolio`, `_read_ledger_at_boot` or `build`.
  They run only inside `tick`. I confirmed this by grepping every caller.
- `_venue_answered_last_cycle` is a dataclass field defaulting to False. After a restart the first cycle is
  therefore held exactly as before, and a replayed `build()` printed `False`.
- Stranded-desk probe: an engine wired to `app.StrandedBookBroker`, which always reports `connected=False`,
  with a held lot and a ladder carried from the close, ran four ticks on an open market. Every tick showed
  `L0, venue_halt True, reconciled False, exits [], orders 0`, no release message, and the lot still held.
  The hysteresis release does not open a desk that boot has halted.
- The ladder's `_target` (ops/health.py:527-556) returns L0 on an open market only for `venue_halt`, and
  the release is refused whenever `halt` is not None on this cycle or the last one. So on an open market,
  L0 with a venue that answered twice in a row can only be upgrade hysteresis.

## 4. Ledger replay

- `~/.trading-bot/tbot.sqlite3` was opened once, as `file:...?mode=ro`, and copied with `sqlite3.backup()`
  into the worktree (146,202,624 bytes).
- Environment check first: no `WEBULL*` variable, and no `.env` in the cwd.
- `rebuild_portfolio(copy, capital)` returned **ok**: cash $957.75, 0 open. It logged the known "replay
  skipped 3 cross-venue fill(s)" at ERROR, which is caught and not raised.
- `build({"TBOT_DATA_DIR": copy, "TBOT_DRY_RUN": "true"})` returned **ok**: 46 fills replayed, cash
  $957.75, 0 open, level L0, broker `StrandedBookBroker`, dry_run True. "DESK HALTED AT BOOT" fired as
  designed. `app.close()` was called.
- The copy was deleted straight after the run. The live ledger was never opened for writing.
- **Result: ok.**

## Observations (non-blocking, recorded for the board)

1. With E1-11 fixed, a skipped poll now re-offers the stale batch and clusters to `_record_news`, because
   the app.py guard needs empty clusters. The only effect is some redundant upserts. `news_item`'s
   `recorded_at` is not rewritten, and the cluster peak rule (`WHERE excluded.confidence > ...`) stops a
   decayed rescore from lowering a recorded score. The author's new test documents this and leaves the
   app.py follow-up to whoever owns that file.
2. On a skipped cycle the Strategy Lab and the dashboard now receive the last-read clusters instead of `[]`.
   Staleness shows in the cycle's error ("news was not polled") and in each item's published time. No
   dashboard-level stale badge was added. This is a reporting matter, not a money path.
3. With the standing-sell switch off (the live state), every exit attempt at Webull now costs one
   `list_order_open` round trip. The switch-off path waits only on a positive True. A pending-cancel
   exit sell that is still visible in the open book could delay the next exit by one cycle, and the cycle
   says why. That is a delay, not a strand.
4. `_venue_answered_last_cycle` is declared as an annotated attribute on a `@dataclass`, so it is also an
   `__init__` keyword. This is harmless.

## Safety compliance

- The live bot, `.env`, the plists and Webull were not touched. No order was placed, previewed, cancelled or
  amended. The replay built a `StrandedBookBroker` and never a live adapter.
- All scratch files (the mutation copy, junit XML, logs, probes and the ledger copy) were deleted.
  `__pycache__` and `.ruff_cache` were removed. Apart from this notes file, `git status --porcelain
  --ignored` in the worktree prints nothing, and HEAD is still `2d6f0ea`.
- I did not merge, rebase or move any branch.

## Verdict

- ruff: clean. Suite: 4526 tests, 0 failures, 0 errors, 9 skipped (junit).
- 16 of 16 added tests are mutation-proven, and 0 are decorative.
- The call path from `main` to every fixed line is traced. No new raise was added, and none of the changed
  code is reachable from boot or replay.
- The ledger replay (`rebuild_portfolio`, then `build()`) is ok.

**safe_to_merge: true**
