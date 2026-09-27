# REST#144 recheck, checker 1 of 2

**Finding:** survivors[144] in BLIND-RUN-REST.json (from INT#0, severity OPERATIONAL).
The first cycle on the 32fa71d process took 162s against a 60s budget. The 08:00
process (3d91b9e) went over budget 3 times, and the stall watchdog force-restarted
it twice (537s, 335s). The finding blames machine load from concurrent test runs,
not a merged fix. `fixes_involved: none`.

**The planner's claim** (plan:REST, `not_reproducible`): "Not a code defect ... there
is nothing in the source to change or reproduce."

**Checker HEAD:** bdfe5db. The live process booted 11:13:49 ET (10:13:38 CDT), after
bdfe5db was committed at 10:09 CDT, so the live process is running HEAD.

## Verdict

- **reproduces_on_head: false.** Nothing slowed the HEAD process, even with load
  similar to or heavier than the 08:xx episode.
- **fixed_by_commit: none.** No commit closed this. Nothing in 32fa71d..HEAD (25
  commits) changes the loop budget, the watchdog, or where stages run. The
  supervisor.py diff only touches `Checkpoint.save` and `Checkpoint.load`.
- **Guarding test: none.** No test checks that a cycle stays within budget when
  the machine is loaded, and no code fix exists for a test to check. So this is
  **not closed**: the planner's word "not reproducible" is really "not a code
  defect". The operating hazard stays open. Heavy test waves on the bot's machine
  during a session can slow cycles and force restarts, because every stage,
  including the Postgres mirror, runs synchronously on the loop thread.

## Evidence (measured, read-only)

1. **The cited log lines check out.** My parser pairs each `HH:MM:SS L<n>` summary
   with its log stamp. It gives: 08:07:46 took 224s, 08:21:44 took 200s, 08:27:32
   took 65s, and 08:36:31 took 162s. The stalls are at tbot.err.log:500288 (537s)
   and :500300 (335s). The pre-merge code also stalled, at :495777 (303s),
   :495799 (418s), :496397 (357s) and :496418 (392s). Cycles over 60s per hour
   (ET) on 09-23: 02h 8, 03h 5, 04h 4, 05h 3, 07h 8, 08h 4, then 0 from 09h on.
2. **The HEAD process under load.** I wrote a probe in the scratchpad
   (`probe_144.py`, deleted afterwards). It reads every cycle since the 11:13:49
   boot, watches live for 5 more minutes, and asserts no cycle over 60s and no
   stall. Result: 60 cycles, median 5s, max 27s, 0 over 60s, 0 stalls, **PASS**.
   An earlier 5.5-minute live watch saw cycles of 4, 4, 27, 9, 8 and 10s. During
   those watches the 1-minute load average ranged from 9.2 to 36.7 on an 8-core
   machine, with 63 pytest-related processes running (the 12:00 ET waves the
   finding warned about).
3. **Load average alone does not explain the 08:xx episode.** The finding cites
   load of 2.74 / 2.92 / 6.37 at 09:17 ET. Load now is 3 to 5 times higher, and
   cycles stay at 4-27s. Swap now stands at 4.29 GB used of 5.12 GB, with 1.07M
   pageouts since boot, which fits memory or swap starvation better than CPU. In
   the stall windows, single HTTP GETs took about 57s (08:21:52 to 08:22:49), and
   the watchdog's own "restart requested" came 55s after its ERROR line (08:20:48
   to 08:21:43). The whole process was starved, which is consistent with the
   finding's explanation (machine, not code). I cannot tell CPU starvation from
   swap starvation after the fact: the load or swap level at 08:00-08:36 ET was
   not recorded.
4. **Something the finding did not mention.** Both stall windows contain a
   Postgres-mirror event on the loop thread:
   - 08:17:57 "statement exceeded 10s; connection cut", after a 5.5-minute gap
     with no log lines following the 08:12:25 summary.
   - 08:26:55 "mirror lost (ConnectionTimeout)".

   `_record_history` calls `_mirror_ledger` synchronously on the loop thread
   (app.py about line 1478). But the 10s statement cut (bd0c281), the 15s wait
   backstop (ceab1e3) and TCP keepalive (377f609) are all ancestors of 3d91b9e,
   so they were live on the 08:00 process. With the whole process starved (see
   3), these lines look like symptoms rather than the cause. This is **not
   verified**. It belongs with the Postgres group (REST 92-100, 146), not here.
5. **I did not deliberately load the machine to reproduce it.** Loading the CPU
   or memory on purpose would slow the live bot, and the rules forbid that.

## Related tests (not guards for this finding)

These guard the mechanisms involved, not the cycle-under-load property:
tests/test_supervisor.py, tests/test_ops_resilience.py (watchdog, restart) and
tests/test_the_chain_router_cannot_eat_the_cycle.py, tests/test_news_concurrency.py
(stage and ingest caps). I did not mutation-test them, because no fix exists to
reverse.

Note: the harness blocked writes to the shared-checkout path, so this file is in
the checker's worktree at docs/audit/REST-recheck-144-1.md.
