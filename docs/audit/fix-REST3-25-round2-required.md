# REST3-25, round 2: its new dead-symbol guard is right; the baseline must be told why (orchestrator)

The merge gate refused REST3-25 at 03:17 ET because its own new guard,
`test_the_real_tree_has_no_dead_symbols_outside_the_shipped_baseline`, found 12 symbols on the merged tree with no
caller. The orchestrator traced all 12. None is a regression:

| symbol | why it has no caller | disposition |
|---|---|---|
| `tbot.broker.webull:webull_true_leg_quantity_enabled` | exits v2 prerequisite EXV-1; wiring deferred to G-F (EXV-4 N5) | baseline, **pending G-F** |
| `tbot.risk.exits:desired_stop`, `donchian_trend_verdict`, `trail_distance`, `update_high_water_mark` | exits v2 G-A rules (EX-A); the engine wires them in G-C | baseline, **pending G-C** |
| `tbot.storage.exit_shadow:ExitShadowRow`, `count_resolved_exit_shadows`, `load_exit_shadow`, `record_exit_shadow_verdict`, `resolve_exit_shadow_verdict` | EXV-2 storage owner; G-C calls them | baseline, **pending G-C** |
| `tbot.risk.portfolio:Portfolio.has_fill` | REST2-1 (`e604503`) replaced its three engine uses with `booked_under`/`booked_delta` | **delete the dead method**, or baseline with that reason; prefer deleting (only if `portfolio.py` is free) |
| `tbot.storage.roundtrips:load_round_trips` | REST3-3 (`e48321a`) moved every dashboard caller to the stricter `read_round_trips` (an unreadable ledger is no longer shown as zero trips); `research/option_book_replay.py:799` still calls it, but not from the entry point | baseline with that reason |

**Required.**
1. Add each entry to `scripts/dead_symbols_baseline.txt` **with a one-line reason and, for the pending ones, the
   group that must remove it** ("pending G-C", "pending G-F").
2. Add a test so that the baseline cannot silently grow a pending entry forever, for example
   `test_a_pending_wiring_entry_outlived_its_owner`. A "pending" entry must name its owner group. When that group's
   wiring lands, the symbol has a caller, and the guard should then flag the stale baseline line so it gets removed.
3. Keep the guard's failure message, since it did exactly its job.

Files: `scripts/validate_requirements.py`, `scripts/dead_symbols_baseline.txt`,
`tests/test_a_guard_with_no_caller_did_not_fail_the_build.py`. Then ruff and the full suite **on current base_tsla**,
counted from junit.
