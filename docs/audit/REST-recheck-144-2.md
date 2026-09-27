# REST survivor 144: recheck 2 of 2

Finding: `BLIND-RUN-REST.json` survivors[144] (rest_from INT#0, unit
integration-live-log, severity OPERATIONAL). It claims the first cycle on the
32fa71d process took 162s against a 60s budget, and that the 08:00 ET process
ran three cycles over budget and was force-restarted twice by the stall
watchdog. It blames machine load from concurrent test runs, not any merged fix.

Planner (plan:REST, `not_reproducible`): "Not a code defect ... nothing in the
source to change or reproduce."

Checked on 2026-09-23, about 12:00-12:05 ET. HEAD = main = `bdfe5db`, committed
10:09 CDT. The live bot (pid 64217, lock acquired 11:13:41 ET) started after
that commit, so it runs HEAD code.

(The worktree isolation refused a write to the shared-checkout path
`docs/audit/REST-recheck-144-2.md`, so this note sits at the same relative path
inside worktree `wf_03ae1ee3-de7-4`.)

## Verdict

- **Does not reproduce on HEAD.** The symptom is absent on the live HEAD
  process, even under heavier machine load than the finding describes.
- **No commit closed it.** Nothing touching loop timing has changed since
  32fa71d.
- **No test guards it.** No test can guard it as written, because the finding
  names no code defect. It should not count as a closed fix. It is an
  environmental condition that is currently absent.

I agree with the planner's disposition (there is nothing in the source to fix)
with two corrections, set out under "Where the planner's reason is incomplete"
below.

## Evidence

1. **The live HEAD process runs cycles well under budget.** I paired each
   `HH:MM:SS Ln` summary with its log timestamp in `logs/tbot.err.log` (read
   only):

   | window (ET)  | cycles | median | max | over 60s |
   |---|---|---|---|---|
   | 08:41-09:30  | 49 | 4s | 10s | 0 |
   | 09:30-10:30  | 60 | 8s | 13s | 0 |
   | 10:30-11:13  | 43 | 7s | 14s | 0 |
   | 11:13-12:04 (HEAD process) | ~50 | 5s | 27s (12:02:57) | 0 |

   The HEAD process's **first** cycle, which is the case the finding singles
   out, took 5s: stamped 11:13:49, summary at 11:13:54, with the CBOE chain
   returning 200 in about 1s. The 32fa71d first cycle took 162s.

2. **The watchdog has not fired since 08:27:13 ET** (log line 500300). No
   `loop stalled` line appears after the HEAD boot.

3. **SQLite (opened with mode=ro), `rejection` rows with rule_code
   INGEST_SLOW.** 16 rows on 09-23. The last one is 12:21:44Z (08:21 ET), and
   there are none since the HEAD boot at 15:13Z.

4. **The load was higher during my check than in the finding.** `uptime`
   sampled every 30s from 11:00 to 11:05 CDT reported 1-minute load averages
   of 16.0 to 34.5 and 15-minute averages of 6.5 to 11.2. That is caused by
   this audit workflow's concurrent agents. The finding quotes 2.74 / 2.92 /
   6.37. Cycles in that same window: 4, 4, 27, 9 seconds. None went over 60s.

5. **The code on the loop path is unchanged.**
   `git diff --stat 32fa71d HEAD -- src/tbot/app.py src/tbot/engine.py src/tbot/ops/supervisor.py`
   shows only `supervisor.py` (+26/-1), and that change is `Checkpoint.save`
   temp-file cleanup (74970d2), not the watchdog or the cycle budget. The
   watchdog timeout (300s, `Watchdog.__init__`) and the check interval (30s,
   `WATCHDOG_CHECK_S`) are unchanged. No commit in 32fa71d..HEAD (25 commits)
   could have closed this.

## Where the planner's reason is incomplete

- **The finding's cause is not established.** Load average alone does not
  reproduce the symptom. Today the load is 5 to 10 times higher and cycles
  stay at or under 27s. In the 08:36 first cycle, the time went into gaps
  around network fetches:
  - 08:37:08 treasury, then 08:37:47 stockanalysis 429 (39s)
  - 08:37:57 spot, then 08:39:02 CBOE chain 200 (65s)

  Those gaps fit IO or network starvation from the concurrent full-suite runs,
  or slow upstreams. CPU load is a weaker fit. The log cannot tell these
  apart. "Load from test runs" is a plausible hypothesis, not a measurement.
- **"Not reproducible" means absent now, not fixed.** Nothing structural
  bounds a whole cycle's wall-clock time against a starved host. The per-stage
  caps are the news cap (5s), the ingest budget (15s) and the broker's
  `set_cycle_budget`. The only backstop is the 300s watchdog restart. If the
  same starvation returns during a session, the failure scenario applies
  unchanged: exits evaluated late, plus replay and reconcile under load. One
  mitigation is visible on HEAD: the venue holds resting STOP_LOSS_LIMIT sells
  (3 seen at 12:00 ET), so protective exits do not depend on the loop's
  cadence.

## Probe

I did not add a unit test. The finding names no code path, and a test that
fakes a slow clock would only exercise the existing watchdog tests again. The
probe I used is the runtime check in evidence items 1 to 3 (log pairing, stall
grep, INGEST_SLOW count). It would have failed if any HEAD-process cycle went
over 60s or the watchdog had fired. Neither happened.

Existing tests cover *detection* of a stall, not its cause:
- `tests/test_supervisor.py::test_a_stalled_loop_is_detected_without_any_exception`
- `tests/test_ops_resilience.py::test_a_forced_restart_after_a_stall_is_not_reported_as_a_clean_exit`
- `tests/test_news_concurrency.py::test_a_stalled_feed_held_the_whole_stage_past_its_budget`

None of them guards "a cycle stays under 60s on a loaded host", so there is
nothing to mutation-check.

## Out of scope, not investigated

Every HEAD-process cycle since 11:14:52 ET logs
`cycle error: L2 forbids opening: critical source down: cboe_delayed (confirmed 2x)`.
In the same period the CBOE chain answers 304 and the summary shows chain 4612.
Source health moved cboe_delayed healthy -> degraded at 10:00:41 ET and
degraded -> dead at 10:45:39 ET. It may be worth checking against the rule
"a 304 means unchanged, not empty/stale". I have not verified whether it is a
defect.

No files were created other than this note. No tests were run. I placed,
cancelled and previewed no order.
