# The rule loop's nightly runner: how to install it

Task T3.4 of the learning-loop plan. Plan decision P10: install it, or run it by hand.
Nothing in this repository installs or loads this file. You do it. Two commands.

## What it does

Each evening it replays every registered rule and control on each final session that it has not
replayed. It then applies the stage gates and writes one report for each session. It trades
nothing. It writes no setting.

**A session is replayed only when it is final.** It is final when both of these hold:

1. It is 06:15 Eastern or later on the next trading day after the session. Friday's session waits
   for Monday.
2. The bot has restarted since the session's close. The nightly reads the modified time of
   `~/.trading-bot/tbot.lock`, which the bot rewrites at every start.

The bot's recorder writes each snapshot as its own part file at its own cycle, 9 to 66 s after its
stamp. Only the compaction of a session's parts into one book file waits for its next restart, and a
compaction that runs while the nightly lists the folder can hide snapshots (corrected 21 Nov 2026,
W3-REVIEW, measured: this sentence used to say the last snapshots reach disk only at the restart). So
the nightly waits for that restart, and on Tuesday evening it replays Monday.
It replays Friday's session on Monday evening, not on Saturday. If the lock file is missing, the
nightly prints `WAITING` and writes nothing. It tries again the next evening.

It writes only these places, under `~/.trading-bot/`:

| Place | What |
|---|---|
| `rule_loop.sqlite3` | the loop's database (results, lots, stages, judgements, promotions) |
| `rule_loop/` | the daily report (`<date>.json`, `latest.json`), the carried state, a ledger copy |
| `rules/registry_log.jsonl` | one `retired` line when a rule is retired |

It reads the live ledger only through a backup copy. It opens no network connection.

## Limits it keeps by itself

| Limit | Value |
|---|---|
| Start window | 16:20 to 05:30 Eastern. Never from 05:45 to 06:15 (the bot restarts at 06:00) |
| Stop | 09:00 Eastern, checked between sessions |
| Budget | 45 minutes, checked between sessions |
| Memory | stops when free swap is under 1 GB (decision P23) |
| Priority | `Nice` 19, low-priority disk I/O, background process type |
| Switch | does nothing unless the setting `rule_loop_enabled` is true. A missing setting means off |

A run that starts outside its window prints why and writes nothing.

## Install (two commands)

Run both from the repository folder.

1. Fill in the template and put it in your LaunchAgents folder:

```
REPO="$PWD"; mkdir -p "$REPO/logs"; sed -e "s#__REPO__#$REPO#g" -e "s#__PYTHON__#$REPO/.venv/bin/python#g" -e "s#__LOGS__#$REPO/logs#g" docs/ops/ai.wybe.tbot.rule-loop-nightly.plist.template > ~/Library/LaunchAgents/ai.wybe.tbot.rule-loop-nightly.plist
```

2. Load it:

```
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/ai.wybe.tbot.rule-loop-nightly.plist
```

It then starts at 16:25 every day. It finds nothing to do on a day with no new session.

## Before it does any work

The runner does nothing until the switch is on. The switch is the setting `rule_loop_enabled`
(its default row is added with the dashboard and Apply-gate work of the same plan). Set it the
usual way, with `python -m tbot.storage.config_sync --set rule_loop_enabled true`, then wait for
the next evening.

## Check that it ran

* `~/.trading-bot/rule_loop/latest.json`: the newest report. Its `session_date` is the session
  it replayed: normally the session before the day it ran, and Friday's on Monday evening. If that
  date is older than that, the nightly did not run, or it is WAITING (see the log).
* `<repo>/logs/rule-loop-nightly.log`: what it printed, including why it stopped.
* `python scripts/rule_loop.py status`: the rules, the caps and the trial count.

## Run it by hand

```
python scripts/rule_loop.py nightly
```

Use `--max-sessions 1` to replay one session only. Use `--rerun YYYY-MM-DD` to run the newest
replayed session again (the same input writes the same rows).

## The two commands only you run

* `python scripts/rule_loop.py canary` runs the S6 canary once. It takes about an hour at full
  size, so run it outside market hours. Stage S6 is not available until it has passed.
* `python scripts/rule_loop.py approve RULE_ID --words "your words"` approves a rule that
  passed S6. It stores your words as you typed them. The Apply gate reads this row.

## Remove it

```
launchctl bootout gui/$(id -u)/ai.wybe.tbot.rule-loop-nightly
rm ~/Library/LaunchAgents/ai.wybe.tbot.rule-loop-nightly.plist
```

The data it wrote stays. Nothing else changes.
