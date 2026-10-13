# The daily research run: one command, and a page that shows it (RESEARCH-RUNNER, 13 Oct 2026)

How `scripts/research_daily.py` is started, what it runs, what each outcome means and what it does not do. Its own document, so it does not share an end-of-file with the open-gaps list in `docs/gaps.md`.

**What this closes.** ENTRY-ARMS-2, ENTRY-TRACK and the exit-arms replay were built, tested
and verified, and nothing ran them and no page showed their output ("a component that is
built, tested and never called is not a feature"). `scripts/research_daily.py` is the one
caller, and `GET /api/research_daily` with the Learning tab's "Daily research run" panel is
the reader. **Nothing is installed or scheduled**: launchd is refused on this machine and the
runner must never run inside the trading loop, so a person, or the lead's in-session
scheduler, runs it.

**How to run it** (from the repository root, after the 16:05 ET close, on a trading day):

    ./.venv/bin/python scripts/research_daily.py

It reads the data directory from the repository's own loader (`load_config` `data_dir`);
`--data-dir`, `--parquet` and `--sqlite` override, and `--allow-non-trading-day` is passed to
the entry-arms replay (which otherwise refuses a day the market was shut). It **refuses
09:20 to 16:05 ET on a weekday** and says so, reading and writing nothing; `--force` lifts
only that refusal, not the replay script's own (a forced run in session records the replay as
`refused`). Exit codes: 0 written and no step failed, 1 a step failed (or the ledger could not
be copied), 2 the report could not be written, 3 refused.

**What it runs, in order** (each its own subprocess at `nice 19` with a ceiling of 60, 15 and
30 minutes, and a recorded outcome; a failing step is recorded and the next still runs):

| step | tool | reads | writes |
|---|---|---|---|
| `entry_arms` | `scripts/replay_entry_arms.py` | option book, bars book, the ledger copy | `<data_dir>/entry_arms.json` (its own cache, replaced by key) |
| `entry_track` | `scripts/entry_track.py` | the closed trips of the run's Eastern date and the trading session before it (from the ledger copy), the option book | `<data_dir>/research_daily/entry_track/<date>/` (only the newest run's pair) |
| `exit_arms` | `scripts/replay_exit_arms.py` | option book, the ledger copy | nothing of its own: its printed table is kept in the report |

The live ledger is opened once, on a `mode=ro` connection, and copied with sqlite's backup API
into a temporary directory that is removed afterwards; **every step reads that copy**, so the
three steps see one snapshot and none can write the live file. (A read-only open of a
WAL-mode ledger with no other process attached can leave empty `-wal`/`-shm` files beside it;
the database file itself is never touched. The live bot holds them open anyway.)

The copy lives in the system temporary directory (`research-daily-*`) when its whole path is
safe for an unencoded `file:` URI, which `scripts/replay_exit_arms.py` builds; if the path holds
`#`, `?` or `%` it lives under `<data_dir>/research_daily/.scratch` instead, and if that is
unsafe too the ledger is not copied, every step is `skipped` with the reason and the run fails.
A run killed before its cleanup leaves its copy behind, so each run first sweeps the
`research-daily-*` directories of that same parent that are real directories (a symlink is
never followed), this user's, untouched for over an hour and whose owning process (named in
`owner.pid`) is no longer running; the names removed are in the report's
`ledger.stale_copies_removed`.

**What a step's status means.** `ok` measured something at or above its floor;
`insufficient` measured something below the 30-window floor (a description, not a finding);
`withheld` its own verdict was withheld; `no_data` measured nothing, or had nothing to run on
(the tracker is not started on an empty list); `refused` the script declined to run and wrote
nothing; `failed` a timeout, a crash, an unreadable ledger, or **exit 0 with no count of what
was measured**; `skipped` the ledger copy was not there. `ok` is never reported on an empty
step. The overall state is `failed` > `incomplete` (a step with no data, refused or skipped)
> `insufficient` > `ok`.

**What it writes.** `<data_dir>/research_daily/YYYY-MM-DD.json` (the run's Eastern market
date; rewritten whole, so a second run the same day replaces it and appends nothing) and a
`latest.json` pointer that only moves forward. Each step carries its venue, source and tier,
the exact command, exit code, seconds, input date span, the facts it printed and the tail of
its output. The page serves it with its age, the date it covers and NOT CURRENT when no run
has been written since the last close, with absolute paths reduced to file names (the page is
reachable through a tunnel).

**The four things.** Writer: this command, once after the close (its inputs are written by the
recorders once per 60-second cycle). Reader: `/api/research_daily` and the panel; the module
the endpoint imports (`tbot.research.research_daily_report`) cannot start a process or open a
database, by test. Across a restart: stateless, rebuilt from the book and the ledger. Venue:
Webull only for the arms; a track carries each entry's own fill venue; tiers are never blended.

**Not run, not verified.**

* `scripts/replay_tier.py` (TRAIN-FF) is not part of it: it needs a registry a person has
  registered, and no run can supply one.
* **Not run against the live data directory or the live ledger.** Everything above was run
  on synthetic books and ledgers built from the repository's own schema (real child
  processes, real exit codes); how long a replay takes on the real book, and what the real
  ledger's copy weighs, are unmeasured. Each step's ceiling is a guess, not a measurement.
* The entry-arms replay keeps its own clock, so no automated test of the runner can
  assert that step's `ok` at an hour inside the trading day; the classification of its real
  output is tested by running the script in-process with its clock injected.
* `scripts/replay_exit_arms.py` builds its read-only URI without percent-encoding. The runner
  does not rely on that being fixed: it never places the copy under a path holding `#`, `?` or
  `%` (above). The script itself is unchanged and would still misbehave if run by hand on such
  a path.
* A track directory is pruned to the newest run of its date. A trade that closes after a
  run therefore replaces that date's files on the next run, as intended; nothing is kept
  of the earlier pair.

**Rollback.** Stop calling it. Nothing in the bot, the loop or the dashboard's other panels
depends on it, and the page shows "not produced yet" when no report exists.
