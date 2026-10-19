# Host cadence guard (CADENCE-GUARD)

Written 16 Oct 2026. Visibility and recording for a loop that stops running. It does not stop the
host sleeping, it cannot alert while the host is asleep, and it changes no entry rule, no exit
rule, no price and no order.

## 1. The problem, measured

Six of the last twelve trading sessions to 16 Oct 2026 (2, 6, 9, 12, 15 and 16 Oct) were
effectively lost because the host Mac slept with its lid shut. In `logs/tbot.err.log` the
60-second cycle ran 388-389 times on a healthy day and 5, 6, 6, 20, 104 and 5 times on the lost
ones (16 Oct: cycle starts at 09:39:58, 11:41:27, 12:42:41, 13:43:55, 15:11:38, 15:45:34). The
Mac woke for 45 seconds once an hour and the bot ran a cycle in most of those wakes. Each cycle
refreshes the heartbeat, so `/api/status` read `live: true` for about three minutes after every
one, over a session in which the loop had run five times. `caffeinate -dim` does not touch the
lid. The operator learned two days later by counting log lines. That breaks CLAUDE.md 7 ("stale
data is always visibly stale") and CLAUDE.md 6 ("supervise for silence, not only for exceptions").

The cause is the operator's: lid open, AC power, or `pmset`. **Not claimed:** that this prevents
sleep. It cannot. **Not built (operator decision):** an off-host dead-man's switch, the only thing
that can alert while the host is asleep; every detector below runs on the machine that was asleep.

## 2. What already existed (OPS-D1) and what this adds

OPS-D1 (`tbot/ops/hostclock.py`, `Engine.begin_cycle`, `host_sleep_gap_s` 20 s) already measures
wall-clock minus monotonic time inside a cycle and between two cycle starts, refuses to send an
order on a cycle that slept, forces a reconcile with the venue after a wake, and logs
`host_sleep_gap` at ERROR. First live hit 15 Oct; 40 hits on 15-16 Oct. It writes to the log, the
cycle record and the `rejection` table. This work builds on it (it reuses `hidden_seconds` and the
same `(wall, monotonic)` clock pair, so one fake host steers both in a test) and adds only what it
lacked:

| added | where |
|---|---|
| a measure of the loop's cadence in session seconds, and a state | `tbot/ops/cadence.py` `CadenceMonitor` |
| `cadence` in `/api/status`; `live`/`run_state` stop reading healthy while `asleep` | `web/api.py` |
| a banner (HOST ASLEEP / LOOP LATE / MISSED CYCLES / CADENCE UNKNOWN) on every tab, and a header chip | `web/static/index.html` |
| a critical `host_cadence` row for the capability ladder | `ops/health.py` `CadenceSource`, `app._build_cadence` |
| each closed gap written as a degraded window the learning exclusion reads | `storage/host_gap.py`, `storage/shadow.all_degraded_windows` |
| a `session_gap` WARNING naming the minutes and the open positions | `app._report_session_gap` |
| a poll thread that notices a wake within 5 s and cuts the loop's idle wait | `cadence.WakeWatcher`, `app._on_host_wake` |
| power state and lid state, read-only, cached, off the hot path | `cadence.PowerReader` |

## 3. The clocks, said plainly

`time.monotonic()` on macOS does not advance while the machine sleeps. The in-process watchdog,
the loop's own `Event.wait` and every per-cycle budget run on it, so to them a 42-hour sleep is
zero seconds long. The ladder is evaluated inside a cycle. This guard therefore judges on the
**wall clock**, and on wall-minus-monotonic where the cause matters.

## 4. Thresholds, from the record

On healthy sessions since 21 Sep, 5,425 in-session start-to-start gaps: p50 60 s, p99 61 s, p99.9
63.6 s, **maximum 72 s**, none over 90 s (the 16 Oct cadence audit, 5a; the same figures fall out of
the copy of `tbot.err.log` this work replayed). Before 21 Sep 7 of 8,910 gaps passed 90 s, so the
warn line does not go lower. Cycle wall time is p50 10 s, p99 34 s.

| class | gap (session seconds) | default | page | ladder row | effect |
|---|---|---|---|---|---|
| `ok` | up to 90 s | `cadence_late_factor` 1.5 periods | quiet | healthy | none |
| `late` | over 90 s | | amber LOOP LATE; header `live · late` | degraded | the ladder's L3 rule: half size, 0.75 ceiling, for the cycle and its recovery |
| `act` | 120 s or more | `cadence_act_factor` 2 periods | LOOP LATE and "no new entry is proposed" | dead (critical) | the ladder's L2 rule: manage and exit only |
| `asleep` | 180 s or more | `cadence_asleep_s` 180 (3 periods, the OPS-D1 between-cycle wake line) | red HOST ASLEEP; `live: false`, `run_state: asleep` | dead (critical) | as `act` |
| `outside_session` | the exchange is shut | | not judged | | |

All three are bounded keys (`config_table.BOUNDS`, `config.ENV_RANGES`): 1.5-10 periods, 1.5-10
periods and 120-3600 s. Out of range a settings row is refused, an environment value is ignored,
and the guard's own reader falls back to the default. They scale with `cycle_seconds`, and the
classes can never overlap: the asleep line is raised to at least one period past the act line.
Rollback is a row or a line: set the factors to 10 and `cadence_asleep_s` to 3600 (the guard then
speaks only for a lost hour) -- the bounds do not allow switching it off, on purpose.

The gap is judged in **session seconds** (`market_seconds_between`, the exchange calendar): a night,
a weekend, 3 July 2026 (a full closure) and the hours after an early close are not gaps; a stall
that straddles the close is judged on the session minutes it cost (15:45:34 to 16:38:24 on 16 Oct
is 866 s of session).

## 5. The order inside a cycle, and why entries cannot be proposed off a stale book

The brief assumed "exits first, then fresh data". The existing order, pinned by
`test_the_wake_up_cycle_runs_in_the_order_the_guard_relies_on`, is:

1. `Application.run_once`: `Engine.begin_cycle` (the OPS-D1 look between cycle starts; a wake sets
   `reconciled = False`), then **`_observe_cadence`** (this guard's writer).
2. `Engine.tick`: ingest a **fresh** book and news (`fetch_chain`, on a budget) -> the capability
   ladder (`evaluate`, which reads the `host_cadence` row) -> reconcile with the venue when
   `reconciled` is false -> **exits** (`_run_exits`, gated on `may_close`) -> the proposer, reached
   only if `level.may_open`.

A wake-up cycle therefore ingests a fresh book, reconciles, runs the exits on it, and does not
reach the proposer, because a gap of 120 s or more reads the critical row dead and the ladder
reads L2. Entries return through the ladder's own downgrade-at-once, upgrade-after-two-confirmations
rule: the cycle after the wake is still L2, the one after that is L4. The book age rules
(`max_chain_staleness_s`, clamped to 300 s) are untouched, so an entry can never be proposed off a
book older than they already allow; the guard only adds a reason not to propose.

`test_a_wake_up_cycle_proposed_an_entry_before_running_exits` drives this through the real
`Application._observe_cadence` and `Engine.tick`: a lot due for its time exit and a candidate
waiting, an hour of sleep between cycles. With the guard the venue is sent the sell and nothing
else, the proposer is not called, the level is L2 and names `host_cadence`; without it the same
cycle sends the sell and a buy.

## 6. Waking: cutting the leftover wait

`WakeWatcher` (a daemon thread, started once for an indefinite run) reads wall-minus-monotonic
every 5 s. A healthy poll reads under a second; the first poll after a dark wake reads about 3,600 s,
above the existing `host_sleep_gap_s` (20 s). It then (a) tells the monitor, so the gap's evidence
says the host slept and for how long, and refreshes the lid and power cache; and (b) when the loop
is idling between cycles, sets the loop's wake event so the first cycle starts at once. Without
(b) a 45-second dark wake is spent finishing a monotonic wait the host slept through, and the cycle
(10 s median, 34 s at p99) gets the seconds that are left. `Application.run` clears the shared
event at the top of the next iteration, so it is never left set (which would make every later wait
return immediately), and a stop request is never lost. A cycle that is already running is left
alone. It decides and sends nothing.

## 7. Power and lid

`PowerReader` reads `pmset -g batt` and `ioreg -r -k AppleClamshellState -d1` on a background
thread, each with a 2 s timeout, at most once every five minutes (and once after a detected wake),
and caches the answer. `read()` never blocks and never raises; a missing binary, a timeout, a
non-zero exit or unparseable output is `unknown` -- never "on AC with the lid open". Those two
read-only commands are the only subprocesses this guard starts; there is no `caffeinate` and no
write to any host setting (tested by AST). The boot logs the power state once, at WARNING if on
battery or the lid is closed. On battery the banner adds "on battery: a closed lid will put this
Mac to sleep". The 16 Oct audit found all six lost sessions were lid-closed Clamshell Sleep, AC
power included (9 Oct), so the lid is the more useful field.

## 8. Writer, reader, restart (CLAUDE.md "upstream and downstream")

| | |
|---|---|
| **Writer** | `Application._observe_cadence`, once per cycle on the loop thread, after `Engine.begin_cycle` and before `Engine.tick`. A second writer of one fact (the last wake): the `WakeWatcher` thread. |
| **Readers** | the ladder (`CadenceSource.status`, the class the cycle's start fixed); `/api/status` `cadence` (`CadenceMonitor.snapshot`, the open gap, which keeps growing while the loop is silent -- the only reading that can say "stalled" to a page served by the stalled process); the global strip and header chip; the `session_gap` WARNING; `source_health` / `source_health_event` (the row's transitions, through the existing writer); `shadow.all_degraded_windows` -> `graded_by_signal`, the exit-arms panel, `scripts/shadow_report.py`, `scripts/replay_exit_arms.py`. |
| **Restart** | instants are memory; the latest is also upserted to `heartbeat` (`component = 'cycle_loop'`, a table with no writer until now), and every closed gap is a `host_gap` row keyed on its start. `build` seeds the new process (`_build_cadence`): the first cycle is measured against the previous process's last, so a restart at 10:50 after a death at 10:05 is a recorded gap marked `after_restart`; the daily 07:00 restart is not (no session minute between). The page's notice survives the restart. |
| **Venue** | none: it reads no account and no venue. |

Idempotence: `host_gap` is keyed on `start_utc` (UTC, microseconds), so a retry rewrites one row.
Nothing on the decision path reads `host_gap` or the `cycle_loop` heartbeat
(`test_nothing_in_the_trading_path_reads_the_host_gap_tables`). A read-only process (`--status`,
`--lab`) records nothing.

## 9. Differential and structure

`test_the_guard_changed_a_decision`: the same scripted cycles (a lot due for its time exit, a
candidate every cycle) with the guard wired as the application wires it and without it. At 60, 61,
72 and 90 s the orders, levels, exits and ledger are identical. Under a long gap the sells are
identical and the guard only removes entries on the cycles the ladder is held down (at most three,
bounded by the ladder's own confirmation). By AST, no module under `engine`, `risk`, `broker` or
`compute` names the guard, its row or its tables, and the guard's modules import no decision
module. The thresholds are not in `PROD_PINNED` or `PROD_CEILINGS`: the guard applies on every
profile, prod included, because it places nothing.

What the guard does change, stated plainly: it is one more critical input to the ladder, so on the
cycle that closes a gap of 120 s or more the ladder reads L2 (no new entries) and on a gap of 90-120 s
L3 (half size). That is the ladder's rule applied to a new fact, not a new rule; it is the only
effect on the trading path.

## 10. Replay of the real cadence

`tests/fixtures/cycle_starts_20261014_20261016.json` holds the cycle start times from a read-only copy
of `logs/tbot.err.log`. `tests/test_the_real_cadence_of_14_and_16_oct.py` replays them through the
monitor; the table is the page read at each hour.

14 Oct (388 session cycles, longest gap 61 s):

| hour (ET) | state | cycles / 30 min | expected | longest gap | entries blocked |
|---|---|---|---|---|---|
| 10:00 | ok | 30 | 30 | 61 s | no |
| 11:00 | ok | 30 | 30 | 61 s | no |
| 12:00 | ok | 30 | 30 | 61 s | no |
| 13:00 | ok | 30 | 30 | 61 s | no |
| 14:00 | ok | 30 | 30 | 61 s | no |
| 15:00 | ok | 29 | 30 | 61 s | no |
| 16:00 | outside_session | | | | |

No gap recorded.

16 Oct (6 session cycles):

| hour (ET) | state | cycles / 30 min | expected | longest gap | entries blocked |
|---|---|---|---|---|---|
| 10:00 | asleep | 1 | 30 | 1,202 s | yes |
| 11:00 | asleep | 0 | 30 | 4,802 s | yes |
| 12:00 | asleep | 1 | 30 | 7,289 s | yes |
| 13:00 | asleep | 1 | 30 | 3,674 s | yes |
| 14:00 | asleep | 1 | 30 | 3,674 s | yes |
| 15:00 | asleep | 0 | 30 | 4,565 s | yes |
| 16:00 | outside_session | | | | |

Seven gaps recorded, 390 session minutes in all (a full session is 390): 08:38:44-09:39:58 (598 s of
session), 09:39:58-11:41:27 (7,289 s), 11:41:27-12:42:41, 12:42:41-13:43:55 (3,674 s each),
13:43:55-15:11:38 (5,263 s), 15:11:38-15:45:34 (2,036 s) and 15:45:34-16:38:24 (866 s of session:
the last 14 minutes before the bell, with the flatten window inside it). `expected` is the floor of
the session seconds in the window over the period, so a healthy 30-minute window can read 29 of 30.

## 11. Not verified

* The guard against a **real** sleeping Mac, a real lid, or a real `pmset`/`ioreg`: every test uses a
  fake host and injected runners. The parsers were written against the documented output of both
  commands; they were not run on the operator's machine here (no subprocess in tests).
* The live `/api/status` was not queried. The wake poll and the wait cut were exercised against
  fake clocks and a real thread, not a real dark wake. Whether a cycle that now starts at once
  finishes inside 45 seconds is a measurement for the next lost day.
* Whether `caffeinate -dims` or `pmset disablesleep 1` overrides a closed lid is **unknown** (see
  the audit, section 4); nothing here depends on it and nothing here sets either.
* The effect on a live session of the `late` class halving size for a cycle is a ladder rule applied
  to a new input; there were zero gaps over 90 s on healthy sessions since 21 Sep, so on those it
  changes nothing, and it was not run on live data.

## 12. Files

`src/tbot/ops/cadence.py` (new), `src/tbot/storage/host_gap.py` (new), `src/tbot/ops/health.py`
(`CadenceSource`), `src/tbot/app.py` (four small hunks: imports and two fields, the `run_once` call,
the `run()` wait cut, `_build_cadence`/`_observe_cadence`/`_report_session_gap`/wake handlers),
`src/tbot/web/api.py`, `src/tbot/web/static/index.html`, `src/tbot/config.py`,
`src/tbot/storage/config_table.py`, `src/tbot/storage/schema.sql` (`host_gap`),
`src/tbot/storage/shadow.py` (`all_degraded_windows`), `scripts/shadow_report.py`,
`scripts/replay_exit_arms.py`, `tests/conftest.py` (one autouse fixture stubbing `pmset`/`ioreg`),
`scripts/dead_tables_baseline.txt` (`heartbeat` now has a writer).
