# M2 recheck: survivors[0], checker 1 of 2

(The requested shared-checkout path was refused by worktree isolation, so these notes are in the worktree copy of docs/audit.)

- Finding: `docs/audit/BLIND-RUN-BCD-M2.json` survivors[0] (unit engine-3, MONEY, non-idempotent-write). The exit idempotency key had no position identity. A second round trip in the same session, with the same quantity and the same 2-decimal limit, reused the first exit's FILLED key. The result was "[closed]" with the position still open, and the EXIT NOT FILLING counter was cleared.
- HEAD checked: `617604ca7b2e3c1569552bc7ba48577fe8270bc8`, in worktree `.claude/worktrees/wf_abd40cb4-5f3-1`.
- Planner's reason: the journal (`.../wf_9508a446-480/journal.jsonl`) holds only a `started` record for `plan:M2` and no result text, so I could not read the planner's reason. I checked the claim from scratch.

## Verdict: does NOT reproduce on HEAD

Commit `5f55621e8f75a51d60516f71cc225852056ed4b9` closed it ("...and a second round trip reused the first one's exit key", 2026-09-22 22:44 -0500). That commit is an ancestor of HEAD. `72db152` later hardened the restart test. The fix has two layers, both in `src/tbot/engine.py`:

1. `_idempotency_key(..., round_trip=pos.opened_at)` appends the position's `opened_at` (normalised to UTC) to exit keys. `_run_exits` passes it at the exit submit (about line 2193). `Portfolio.apply_fill` resets `opened_at` when a flat position reopens (`src/tbot/risk/portfolio.py` about line 644), so each round trip gets a distinct key.
2. There is a second defence in `_run_exits`: `already_held = bool(order.fills) and all(portfolio.has_fill(...))`. If the venue hands back an order whose fills the book already holds, the exit logs "NOT SENT", the attempt is retired, and `_count_the_non_fill` is fed an empty-fill order, so the EXIT NOT FILLING counter increments instead of clearing.

## Probe (written, run, then deleted)

`tests/test_probe_m2_recheck_0_1.py` used the finding's own harness: `tests.test_protection_engine` `PlainVenue`, `book()`, `engine_with`, bid 0.59, protective switch off (`armed(**{PROTECTIVE_ORDERS_KEY: False})`). Each test ran tick 1 at NOW, then re-held 1 lot with `apply_fill(fill_key="re")`, then ran tick 2 thirty minutes later at the same quote. pytest's `pythonpath = ["src", "."]` means the probe imported the worktree's `src/tbot` (confirmed).

- **Probe A** (the finding's scenario; the re-hold is stamped NOW+10m): on HEAD it PASSES. r2 says "[closed]", `open_positions == []`, and there were 2 distinct exit submits. The position really is closed.
- **Probe B** (adversarial; the re-hold is stamped with the *same* `opened_at` as the first round trip, which forces a key collision): on HEAD it PASSES. r2 says "[NOT SENT: the venue returned an order this book already holds ...]", the position stays open and is not reported closed, `_unfilled_exit_cycles == {sym: 1}`, and the attempt counter moved to 1, so the next cycle is a new key.

Mutation check (engine.py edited in place, then restored byte-for-byte from a backup; `git status` clean afterwards):

- **M1** (drop the `round_trip` suffix only): probe A FAILS (position still open, now caught as NOT SENT), and `test_a_second_round_trip_reused_the_first_exits_key` FAILS.
- **M2** (drop `round_trip` and also the `already_held` branch): this reinstates the finding's exact symptom, r2 reading "[closed] @fake-venue" with the position still open. Probe A, probe B, `test_a_second_round_trip_reused_the_first_exits_key` and `test_an_exit_that_booked_nothing_was_reported_closed` all FAIL.

So the probe detects the defect, and the defect is absent on HEAD.

## Guarding tests already in the repo

- `tests/test_a_second_round_trip_reused_the_first_exits_key.py::test_a_second_round_trip_reused_the_first_exits_key` guards the key-identity layer.
- `tests/test_a_second_round_trip_reused_the_first_exits_key.py::test_an_exit_that_booked_nothing_was_reported_closed` guards the already-held layer.
- In the same file, `test_the_exit_key_is_the_same_after_a_restart`, `test_a_zone_spelled_differently_on_replay_changed_the_exit_key` and `test_a_sell_the_book_refused_is_not_retried_as_a_collision` guard the reverse direction (no duplicate sell).

## Residual (not verified as a defect; noted so checker 2 can weigh it)

The finding also mentions an entry-side variant in one clause: a same-session re-entry at an identical limit is "swallowed". On HEAD, the entry key (engine.py about line 1310) still carries no round-trip identity, so on a code reading that re-entry would still get the old FILLED order back and book nothing. `_record_entry` no longer double-charges spend, and the `_record_entry` docstring treats this as dedupe. The consequence is a missed entry, not an unmanaged position. I did not probe it at runtime. It is not the MONEY exit defect this survivor was rated on.
