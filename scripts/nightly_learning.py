#!/usr/bin/env python
"""The nightly learning runner: one read-only run after the close, one digest per date.

Tonight's learning tools are each built and tested, and until something calls
them they are not a feature (CLAUDE.md: "a component that is built, tested and
never called is not a feature"). This runner refreshes them in a fixed order and
writes ONE digest, so "any learning?" is answered by a file instead of by hand:

    python scripts/nightly_learning.py
    python scripts/nightly_learning.py --date 2026-10-02
    python scripts/nightly_learning.py --date 2026-10-02 --out DIR [--tools-out DIR]

Writes ``~/.trading-bot/nightly/<market_date>.json`` and ``.md`` (atomically: a
temp file in the same directory, then a rename) and nothing else. A second run
for the same date replaces the same two files. The digest is built in code only:
no model, no network, no order of any kind (CLAUDE.md section 3).

**What it refuses.** Between 09:30 and 16:00 ET on a trading day, because test
suites and tools load the machine the live bot trades on, and on a date that was
not a trading day or whose session has not finished. Both come from the exchange
calendar (``tbot.market_calendar``), never a list. A refusal reads nothing,
runs nothing and writes nothing.

**The tools, in this order**, each a SUBPROCESS with its own timeout, isolated
from the rest: ``scripts/replay_open_clocks.py`` (O-A), the cost-alternatives report script
(CA-1), ``scripts/replay_exit_arms.py`` (EA-1), ``scripts/check_webull_bars_session.py``
(WB-D-2), and the three research rows added by NIGHT-2: ``scripts/replay_lot_clock.py``
(LOT-CLOCK-A), ``scripts/replay_entry_arms.py`` (ENTRY-ARMS) and
``scripts/historical_event_study.py`` (EV-1). A tool that fails or times out is recorded
(``FAILED`` with the last lines of its output, or ``TIMED OUT``) and the rest still run; a
script that is not on this branch is ``NOT INSTALLED``; nothing is retried. An exit code a tool
documents as a result (for example 4, "below the sample floor") is recorded as
the result, not as a failure: ``INSUFFICIENT`` stays ``INSUFFICIENT``. The
documented codes are listed in ``TOOLS`` below, and any other code is ``FAILED``.

**The three research rows.** Each is read-only and offline: no network, no trade client, no
credential (the row's environment has every credential-named variable removed), ledger
``mode=ro``. A row writes only what it declares and the RUNNER names that file (``--out``, under
``--tools-out``, default ``~/.trading-bot``): a row that carried a write flag of its own is refused
before it starts. The study's Markdown rendering is never asked for.

* ``lot_clock``: exit 0 ran, 4 INSUFFICIENT (results); 2 the record could not be read (failure).
  It writes no file: the report is its output and the digest keeps up to 60 lines of it.
* ``entry_arms``: 0 ran, 4 INSUFFICIENT, 5 verdict withheld (results); 3 refused and 6 the arm set
  changed since the file was written (failures; 6 means move ``entry_arms.json`` aside, which is a
  new trial). It is passed ``--allow-non-trading-day``, which lifts only the weekend refusal, so a
  Saturday run for Friday's date works; the script still refuses in session. It writes
  ``entry_arms.json`` (rows keyed by date, so a rerun replaces and never duplicates) and rewrites
  that file each night even when no date is new: the script has no UP TO DATE line of its own.
* ``event_study``: 0 ran, or ``UP TO DATE`` (its own line, with exit 0: inputs unchanged, nothing
  recomputed, nothing written; recorded as the status ``UP TO DATE``, a result), 4 INSUFFICIENT
  (result); 3 refused in session and 5 inputs missing (failures). It writes ``event_study.json``.
  An UP TO DATE night after an INSUFFICIENT one still reads UP TO DATE: the file holds the cells.

**The digest.** The day's closed Webull trades from the ledger, opened
``mode=ro``, with each trade's legs from ``trade_postmortem`` (TSLA's move,
volatility, time decay, spread, the venue's fill, fees); the running leg totals
and how many explained market dates exist against the floor (imported, not
retyped); what each tool reported; the day's data-health notes from the bot's
log (breaker openings, minutes with no chain snapshot at the open, the Webull
bars mode line); and the money-confidence line. A figure that cannot be computed
is written ``not measured`` with the reason, never 0; a sample below the floor
is a description, never a finding; refusing to conclude is a valid line.

**Exit code.** 0 only if every installed tool ran (``UP TO DATE`` and ``INSUFFICIENT`` count as ran). 1: a tool failed or timed
out (the digest is still written). 2: usage error. 3: refused, in session.
4: refused, not a trading day. 5: refused, the session has not finished.
6: an unexpected error (the runner never raises out of ``main``).

**The four things CLAUDE.md asks for.**

* Writer: this runner, once after the close, on whatever calls it (see below).
  It reads what the bot wrote: the ledger, ``trade_postmortem`` (PM-2's stage
  writes it each cycle), the log, and the tools' own outputs.
* Reader: the two digest files. A dashboard reader (``/api/nightly`` and a
  panel) is a LATER group: ``api.py`` and the page belong to UI-2, so today the
  digest has NO reader on the page. Someone opens the file.
* Across a restart: nothing is held in memory. Every run recomputes from disk,
  and a date's files are replaced whole.
* Venue: Webull rows only. Simulator, mixed and venue-less rows are excluded
  and COUNTED in the digest, never blended in.

**What calls it today: nothing.** There is no durable scheduler on this
machine. The plist below is TEXT for the operator to install. It is
NOT installed, and nothing under ``~/Library/LaunchAgents`` was touched. Until the
operator installs it (or runs the command above), this runner has no caller.
launchd reads ``StartCalendarInterval`` in the Mac's own zone, which is Central
today, so 16:20 ET is written as 15:20 below; if the Mac's zone changes, change
the hour. A wrong hour fails safe: inside 09:30 to 16:00 ET the runner refuses,
and a non-trading day is refused too (launchd fires on holidays).

    <?xml version="1.0" encoding="UTF-8"?>
    <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
    <plist version="1.0">
    <dict>
        <key>Label</key>
        <string>ai.wybe.tbot.nightly</string>
        <key>ProgramArguments</key>
        <array>
            <string>/Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git/.venv/bin/python</string>
            <string>/Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git/scripts/nightly_learning.py</string>
        </array>
        <key>WorkingDirectory</key>
        <string>/Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git</string>
        <key>EnvironmentVariables</key>
        <dict>
            <key>TBOT_DATA_DIR</key>
            <string>/Users/tejaraognadra/.trading-bot</string>
        </dict>
        <key>StartCalendarInterval</key>
        <array>
            <dict><key>Weekday</key><integer>1</integer><key>Hour</key><integer>15</integer><key>Minute</key><integer>20</integer></dict>
            <dict><key>Weekday</key><integer>2</integer><key>Hour</key><integer>15</integer><key>Minute</key><integer>20</integer></dict>
            <dict><key>Weekday</key><integer>3</integer><key>Hour</key><integer>15</integer><key>Minute</key><integer>20</integer></dict>
            <dict><key>Weekday</key><integer>4</integer><key>Hour</key><integer>15</integer><key>Minute</key><integer>20</integer></dict>
            <dict><key>Weekday</key><integer>5</integer><key>Hour</key><integer>15</integer><key>Minute</key><integer>20</integer></dict>
        </array>
        <key>RunAtLoad</key>
        <false/>
        <key>Nice</key>
        <integer>10</integer>
        <key>LowPriorityIO</key>
        <true/>
        <key>ProcessType</key>
        <string>Background</string>
        <key>StandardOutPath</key>
        <string>/Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git/logs/nightly.out.log</string>
        <key>StandardErrorPath</key>
        <string>/Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git/logs/nightly.err.log</string>
    </dict>
    </plist>

Load it with ``launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/ai.wybe.tbot.nightly.plist``
(a separate label from the live bot's ``ai.wybe.tbot``; neither affects the other).

**What it will not do.** It builds no broker client, reaches no network, and
places, cancels, amends and previews nothing. It imports nothing from the
trading adapters. The ledger is opened ``mode=ro``. The tools it runs are
themselves read-only analysis scripts; each writes its own output file (for
example the cost-alternatives report writes its own JSON under ``~/.trading-bot``), which
this runner does not.

**NIGHT-2's four things.** Writer: the three scripts, run by this runner after the close.
Reader: their output files (``entry_arms.json`` and the cost files by their existing readers,
``event_study.json`` by EV-2 when it lands) and, for the lot-clock replay, the digest itself.
Across a restart: each tool's output file is its state, and this runner holds none. Venue: none
is touched by the study; the two replays read recorded Webull rows only.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import math
import os
import re
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.compute.timeto import market_date
from tbot.config import load_config
from tbot.learning.money_confidence import (
    BELOW_BAR,
    ELIGIBLE,
    FLOOR_DAYS,
    money_confidence,
)
from tbot.learning.postmortem import COMPLETE, aggregate, trip_keys
from tbot.market_calendar import ET, session_for
from tbot.storage.postmortem import read_postmortems
from tbot.storage.roundtrips import RECORDED, read_round_trips, tier_of

SCHEMA_VERSION = "nightly-learning/1"

EXIT_TOOL_FAILED = 1
EXIT_USAGE = 2
EXIT_IN_SESSION = 3
EXIT_NOT_A_TRADING_DAY = 4
EXIT_SESSION_NOT_FINISHED = 5
EXIT_UNEXPECTED = 6

REPO = Path(__file__).resolve().parents[1]
SESSION_START = dt.time(9, 30)
SESSION_END = dt.time(16, 0)
"""CLAUDE.md's market hours. On an early-close day the runner still waits until
16:00: the rule protects the live bot's CPU, and it is written in these hours."""

OPEN_WINDOW_END = dt.time(10, 0)
"""'At the open' for the no-chain-snapshot count: 09:30 to 10:00 ET."""

VENUE = "webull"
NOT_MEASURED = "not measured"

# tool statuses
OK = "OK"
RAN = "RAN"
FAILED = "FAILED"
TIMED_OUT = "TIMED OUT"
NOT_INSTALLED = "NOT INSTALLED"
UP_TO_DATE = "UP TO DATE"
RAN_STATUSES = (OK, RAN, UP_TO_DATE)

TAIL_LINES = 12
TAIL_WIDTH = 300
WRITE_FLAGS = ("--out", "--markdown", "--write-fixture")
"""Every flag any row's script has that makes it write a file. The runner adds ``--out`` itself,
from the row's declared ``output``; a row may carry no write flag of its own (see ``Tool.args``)."""

CREDENTIAL_NAME = re.compile(r"KEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL|PRIVATE", re.IGNORECASE)
"""An environment variable whose name says it holds a credential. The research rows get none."""



def default_tools_out() -> Path:
    """Where the rows' own output files live: the directory the scripts' own defaults use."""
    return Path.home() / ".trading-bot"
LEGS = (("move_usd", "TSLA's move"), ("volatility_usd", "volatility"),
        ("decay_usd", "time decay"), ("spread_usd", "spread"),
        ("venue_fill_usd", "venue fill"), ("unexplained_usd", "unexplained"))


# ------------------------------------------------------------------ the tools
@dataclass(frozen=True)
class Tool:
    """One analysis script the runner calls."""

    key: str
    title: str
    script: str
    outcomes: Mapping[int, str]
    """The exit codes this tool documents as RESULTS, each with its meaning. Code 0
    is always ``OK``; any code not listed is a failure, never a guess."""
    timeout_s: float
    takes_date: bool = False
    """Does the tool take the market date as its one positional argument?"""
    notes: str = field(default="", compare=False)
    args: tuple[str, ...] = ()
    """Fixed read-only flags, after the date. Never a write flag (``WRITE_FLAGS``): the only file a
    row writes is its declared ``output``, named by the runner, not by the row."""
    output: str | None = None
    """The one file the script writes, by name, inside the tools directory (``--tools-out``). The
    runner passes it as ``--out``. ``None``: the script writes no file; its report is its output
    and is kept in the digest."""
    failures: Mapping[int, str] = field(default_factory=dict, compare=False)
    """Exit codes the script documents that are NOT results (inputs missing, refused): recorded as
    FAILED with this reason in the digest, where a bare 'undocumented code' would say less."""
    reports_up_to_date: bool = False
    """Does the script print a line starting ``UP TO DATE`` (and exit 0) when its inputs have not
    changed and it has done nothing? Then that is a result of its own, not a plain ``OK``."""
    tail_lines: int = TAIL_LINES
    """How many trailing lines of output the digest keeps."""
    no_credentials: bool = False
    """Run with every credential-named variable removed from the environment (``child_env``)."""


TOOLS: tuple[Tool, ...] = (
    Tool("open_clocks", "Open-clock replay (O-A)", "replay_open_clocks.py",
         {0: "ran", 4: "INSUFFICIENT: below the sample floor",
          5: "verdict withheld: a rationale-sourced open is a look-ahead"}, 900.0),
    # Started as a subprocess, never imported. CA-1's guard test scans other scripts for the
    # script's name and so fails on this line; the exemption belongs in that test (see report).
    Tool("cost_alternatives", "Cost alternatives (CA-1)", "cost_alternatives_report.py",
         {0: "ran", 4: "nothing to record (no drive entry or no recorded book)"}, 900.0),
    Tool("exit_arms", "Exit arms replay (EA-1)", "replay_exit_arms.py",
         {0: "ran", 4: "INSUFFICIENT: below the sample floor"}, 900.0),
    Tool("webull_bars_gate", "WB-D live-session gate (WB-D-2)", "check_webull_bars_session.py",
         {0: "PASS", 1: "did not pass (a result, not a failure to run)"}, 600.0,
         takes_date=True,
         notes="exit codes as the WB-D-2 branch documents them; unmerged when this was written"),
    # NIGHT-2: the three research tools. Each reads recorded data and the ledger (mode=ro) or the
    # cached tape, has no network and no trade client, and gets no credential in its environment.
    Tool("lot_clock", "Lot-clock replay (LOT-CLOCK-A)", "replay_lot_clock.py",
         {0: "ran", 4: "INSUFFICIENT: below the sample floor"}, 900.0,
         failures={2: "refused: the record could not be read; nothing was measured"},
         tail_lines=60, no_credentials=True,
         notes="writes no file; the report is the output and the digest keeps it"),
    Tool("entry_arms", "Entry-arms replay (ENTRY-ARMS)", "replay_entry_arms.py",
         {0: "ran", 4: "INSUFFICIENT: below the sample floor, or nothing recorded to replay",
          5: "verdict withheld: the control does not reproduce the real orders, or an open "
             "that is not the bars book's was used"}, 900.0,
         args=("--allow-non-trading-day",), output="entry_arms.json",
         failures={3: "refused: in session, or not a trading day",
                   6: "the arm set or trigger changed since the file was written; nothing was "
                      "written; move entry_arms.json aside to start a new trial"},
         no_credentials=True,
         notes="--allow-non-trading-day only lifts the weekend refusal, so a Saturday run for "
               "Friday's date works; the script still refuses in session"),
    Tool("event_study", "Historical event study (EV-1)", "historical_event_study.py",
         {0: "ran", 4: "INSUFFICIENT: no pre-registered test reached the sample floor"}, 1200.0,
         output="event_study.json", reports_up_to_date=True,
         failures={3: "refused: the study does not recompute in session",
                   5: "inputs missing: no cached tape; nothing was measured"},
         no_credentials=True,
         notes="its Markdown rendering (--markdown) is never asked for here"),
)
"""The fixed order. A tool absent from ``scripts/`` is recorded, not skipped silently."""


def child_env(tool: Tool, environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """The environment a row's script starts with: this process's, minus credentials if the row
    says so. A research script has no use for a key, and one that cannot see it cannot send it."""
    env = dict(os.environ if environ is None else environ)
    if tool.no_credentials:
        env = {k: v for k, v in env.items() if not CREDENTIAL_NAME.search(k)}
    return env


def undeclared_write(tool: Tool) -> str | None:
    """The first argument of the row that would make its script write a file the row does not
    declare, or ``None``. The declared output is added by ``tool_argv``, never carried in ``args``."""
    for arg in tool.args:
        if arg.split("=", 1)[0] in WRITE_FLAGS:
            return arg
    return None


def tool_argv(tool: Tool, path: Path, day: dt.date, tools_out: Path | None = None) -> list[str]:
    """The command line: the interpreter, the script, the date if it takes one, the row's fixed
    read-only flags, and (only if the row declares an output) ``--out`` naming that file."""
    argv = [sys.executable, str(path)]
    if tool.takes_date:
        argv.append(day.isoformat())
    argv.extend(tool.args)
    if tool.output:
        argv.extend(["--out", str((tools_out or default_tools_out()) / tool.output)])
    return argv


def run_tool(tool: Tool, scripts_dir: Path, day: dt.date,
             tools_out: Path | None = None) -> dict[str, Any]:
    """Run one tool as a subprocess with its own timeout. Never raises, never retries."""
    out: dict[str, Any] = {"key": tool.key, "title": tool.title, "script": tool.script,
                           "status": None, "exit_code": None, "meaning": None,
                           "seconds": None, "reported_insufficient": None, "tail": []}
    path = Path(scripts_dir) / tool.script
    if not path.is_file():
        out.update(status=NOT_INSTALLED,
                   meaning=f"{tool.script} is not on this branch; nothing was run")
        return out
    stray = undeclared_write(tool)
    if stray is not None:
        out.update(status=FAILED,
                   meaning=f"refused to start: {stray} would write outside the row's declared "
                           "output; nothing was run")
        return out
    argv = tool_argv(tool, path, day, tools_out)
    started = time.monotonic()
    text = ""
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                errors="replace", cwd=str(REPO), start_new_session=True,
                                env=child_env(tool))
    except OSError as exc:
        out.update(status=FAILED, meaning=f"could not start: {type(exc).__name__}: {exc}")
        return out
    try:
        text, _ = proc.communicate(timeout=tool.timeout_s)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
        try:
            text, _ = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            text = ""
        out.update(status=TIMED_OUT, meaning=f"killed after {tool.timeout_s:.0f}s; not retried")
    except Exception as exc:  # a broken pipe or decode problem must not stop the night
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
        out.update(status=FAILED, meaning=f"{type(exc).__name__}: {exc}")
    out["seconds"] = round(time.monotonic() - started, 1)
    lines = [ln[:TAIL_WIDTH] for ln in (text or "").splitlines() if ln.strip()]
    out["tail"] = lines[-tool.tail_lines:]
    out["reported_insufficient"] = False
    if out["status"] is None:
        code = proc.returncode
        out["exit_code"] = code
        # INSUFFICIENT is the tool's documented exit code, never a word found in its output: a
        # successful study prints "6 FINDING, 3 DESCRIPTION, 6 INSUFFICIENT" and exits 0.
        out["reported_insufficient"] = str(tool.outcomes.get(code, "")).startswith("INSUFFICIENT")
        if code == 0 and tool.reports_up_to_date and re.search(
                r"^UP TO DATE\b", text or "", re.MULTILINE):
            out.update(status=UP_TO_DATE,
                       meaning="UP TO DATE: the inputs have not changed since the file was "
                               "written; nothing was recomputed and nothing was written")
        elif code == 0:
            out.update(status=OK, meaning=tool.outcomes.get(0, "ran"))
        elif code in tool.outcomes:
            out.update(status=RAN, meaning=tool.outcomes[code])
        elif code in tool.failures:
            out.update(status=FAILED, meaning=f"exit code {code}, {tool.failures[code]}")
        else:
            out.update(status=FAILED, meaning=f"exit code {code}, which the tool does not "
                                              "document as a result")
    return out


# ------------------------------------------------------------------ the clock
def in_session(now: dt.datetime) -> bool:
    """Is ``now`` inside 09:30 to 16:00 ET of a trading day? A naive ``now`` is an error."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    local = now.astimezone(ET)
    session = session_for(local.date())
    if session is None:
        return False
    start = local.replace(hour=SESSION_START.hour, minute=SESSION_START.minute,
                          second=0, microsecond=0)
    end = local.replace(hour=SESSION_END.hour, minute=SESSION_END.minute,
                        second=0, microsecond=0)
    return start <= local < max(end, session.close)


def last_finished_session(now: dt.datetime) -> dt.date | None:
    """The most recent trading day whose session had closed at ``now``."""
    day = now.astimezone(ET).date()
    for _ in range(14):
        session = session_for(day)
        if session is not None and now >= session.close:
            return day
        day -= dt.timedelta(days=1)
    return None


def refusal(now: dt.datetime, day: dt.date | None) -> tuple[int, str] | None:
    """Why the run must not start, or ``None``. Reads nothing; the calendar decides."""
    if in_session(now):
        return (EXIT_IN_SESSION,
                f"REFUSED: {now.astimezone(ET):%a %d %b %H:%M} ET is inside the trading day "
                "(09:30 to 16:00). This runner runs after the close, never in session; "
                "nothing was read, run or written.")
    if day is None:
        return (EXIT_NOT_A_TRADING_DAY, "REFUSED: no finished trading session in the last "
                "two weeks to report on; nothing was read, run or written.")
    session = session_for(day)
    if session is None:
        return (EXIT_NOT_A_TRADING_DAY,
                f"REFUSED: {day} was not a trading day (the exchange calendar has no session); "
                "nothing was read, run or written.")
    if now < session.close:
        return (EXIT_SESSION_NOT_FINISHED,
                f"REFUSED: the {day} session closes at {session.close:%H:%M} ET and had not "
                "finished; nothing was read, run or written.")
    return None


# ------------------------------------------------------------------ small helpers
def not_measured(reason: str) -> dict[str, Any]:
    """An item that cannot be computed. Never a number, and never 0."""
    return {"status": NOT_MEASURED, "reason": reason}


def _num(x: Any) -> float | None:
    if x is None or isinstance(x, bool):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def usd(x: Any) -> str:
    v = _num(x)
    return NOT_MEASURED if v is None else f"{'-' if v < 0 else '+'}${abs(v):,.2f}"


def _clean(obj: Any) -> Any:
    """JSON-safe: a non-finite float is ``None`` (unknown), never a number."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, Mapping):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (dt.date, dt.datetime)):
        return obj.isoformat()
    return obj


# ------------------------------------------------------------------ the ledger (mode=ro)
def _ro_connect(path: str | Path) -> sqlite3.Connection:
    """The ledger, read-only. A digest must not be able to write what it describes."""
    conn = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def read_ledger(path: str | Path) -> dict[str, Any]:
    """Round trips and post-mortems, each ``None`` when it could not be read."""
    out: dict[str, Any] = {"trips": None, "postmortems": None, "error": None}
    try:
        conn = _ro_connect(path)
    except (OSError, sqlite3.Error) as exc:
        out["error"] = f"the ledger {path} could not be opened read-only ({type(exc).__name__}: {exc})"
        return out
    try:
        read = read_round_trips(conn)
        if read is not None:
            out["trips"] = list(read[0])
        out["postmortems"] = read_postmortems(conn)
    except Exception as exc:
        out["error"] = f"the ledger could not be read ({type(exc).__name__}: {exc})"
    finally:
        conn.close()
    return out


def _is_webull_trip(trip: Any) -> bool:
    try:
        return tier_of(trip) == RECORDED and (trip.entry_venue or "").strip().lower() == VENUE
    except Exception:
        return False


def _closed_on(trip: Any) -> dt.date | None:
    try:
        return market_date(trip.closed_at)
    except Exception:
        return None


# ------------------------------------------------------------------ the sections
def trades_section(day: dt.date, pms: Mapping[str, Mapping] | None,
                   trips: Sequence[Any] | None) -> dict[str, Any]:
    """Today's closed Webull trades with their legs. Webull only; the rest is counted."""
    if pms is None:
        return not_measured("the trade_postmortem table could not be read, so today's "
                            "trades and their legs are unknown, not zero")
    rows = [r for r in pms.values() if str(r.get("market_date")) == day.isoformat()]
    webull = [r for r in rows if str(r.get("venue") or "").strip().lower() == VENUE]
    excluded = Counter(str(r.get("venue") or "no venue recorded") for r in rows
                       if str(r.get("venue") or "").strip().lower() != VENUE)
    items = []
    for r in sorted(webull, key=lambda r: str(r.get("closed_at"))):
        why = [str(w) for w in (r.get("why") or [])]
        legs, leg_reasons = {}, {}
        for key, _label in LEGS:
            legs[key] = _num(r.get(key))
            if legs[key] is None:
                leg_reasons[key] = why[0] if why else "the post-mortem row holds no value for this leg"
        items.append({
            "trip_key": r.get("trip_key"), "occ_symbol": r.get("occ_symbol"),
            "quantity": r.get("quantity"), "strategy": r.get("strategy") or "unattributed",
            "status": r.get("status"), "closed_at": r.get("closed_at"),
            "net": _num(r.get("net")), "fees": _num(r.get("fees")),
            "legs": legs, "legs_not_measured": leg_reasons, "why": why})
    out: dict[str, Any] = {
        "status": "measured", "venue": VENUE, "count": len(items), "items": items,
        "excluded_other_venue": dict(excluded),
    }
    if trips is None:
        out["closed_round_trips"] = not_measured("the ledger's round trips could not be read")
        out["without_postmortem"] = not_measured("the ledger's round trips could not be read")
        return out
    keys = trip_keys(trips)
    todays = [(k, t) for k, t in zip(keys, trips, strict=True) if _closed_on(t) == day]
    real = [(k, t) for k, t in todays if _is_webull_trip(t)]
    out["closed_round_trips"] = len(real)
    out["excluded_round_trips"] = len(todays) - len(real)
    out["without_postmortem"] = [
        {"trip_key": k, "occ_symbol": t.occ_symbol, "quantity": t.quantity,
         "net": _num(t.net), "reason": "no post-mortem row yet (the book may not have caught up)"}
        for k, t in real if k not in pms]
    return out


def totals_section(day: dt.date, pms: Mapping[str, Mapping] | None) -> dict[str, Any]:
    """Running leg totals and the explained-dates count against the floor.

    Point-in-time: only rows that closed on or before ``day``. Only ``complete``
    rows are summed (a partial row has an unknown leg), and the others are counted.
    """
    if pms is None:
        reason = "the trade_postmortem table could not be read"
        return {"leg_totals": not_measured(reason), "explained_dates": not_measured(reason),
                "status_counts": not_measured(reason)}
    upto = [r for r in pms.values()
            if str(r.get("market_date")) <= day.isoformat()
            and str(r.get("venue") or "").strip().lower() == VENUE]
    counts = Counter(str(r.get("status")) for r in upto)
    complete = [r for r in upto if r.get("status") == COMPLETE]
    pooled = aggregate({**r, "strategy": "all"} for r in complete).get("all")
    n_days = pooled["n_days"] if pooled else 0
    if pooled is None:
        legs: dict[str, Any] = not_measured("no complete post-mortem exists yet; a total of "
                                            "nothing is not zero")
    else:
        legs = {"status": "measured", "n_trades": pooled["n_trades"],
                "description": pooled["description"], "unit": "USD, summed over complete rows"}
    if n_days < FLOOR_DAYS:
        explained = {"status": "insufficient", "kind": "description", "n_days": n_days,
                     "floor_days": FLOOR_DAYS, "needed": FLOOR_DAYS - n_days, "lesson": None,
                     "text": f"{n_days} of {FLOOR_DAYS} explained market dates "
                             f"({FLOOR_DAYS - n_days} more needed). Description only, "
                             "not a finding."}
    else:
        lesson = pooled.get("lesson") if pooled else None
        explained = {"status": "sufficient", "kind": "finding" if lesson else "description",
                     "n_days": n_days, "floor_days": FLOOR_DAYS, "needed": 0, "lesson": lesson,
                     "text": f"{n_days} explained market dates, floor of {FLOOR_DAYS} met. "
                             + (lesson or "No lesson sentence was produced.")}
    by_strategy = {name: {"n_days": e["n_days"], "status": e["status"], "needed": e["needed"],
                          "description": e["description"]}
                   for name, e in aggregate(complete).items()}
    return {"leg_totals": legs, "explained_dates": explained, "by_strategy": by_strategy,
            "status_counts": dict(counts)}


def confidence_section(day: dt.date, trips: Sequence[Any] | None) -> dict[str, Any]:
    """The money-confidence line, from closed real-venue round trips up to ``day``."""
    if trips is None:
        return {**not_measured("the ledger's round trips could not be read"),
                "line": f"Money confidence: {NOT_MEASURED} (the ledger's round trips could not be read)."}
    upto = [t for t in trips if (d := _closed_on(t)) is not None and d <= day]
    mc = money_confidence(upto)
    if mc.get("error"):
        return {**not_measured(f"money_confidence failed ({mc['error']})"),
                "line": f"Money confidence: {NOT_MEASURED} ({mc['error']})."}
    e = mc["all"]
    n, floor, p = e["n_days"], e["floor_days"], e["p"]
    if p is None:
        line = (f"Money confidence: {NOT_MEASURED}. {n} trading day(s) at a real venue; a "
                f"probability needs at least 2 and a finding needs {floor}.")
    elif e["status"] == ELIGIBLE:
        line = (f"Money confidence: p={p:.0%} that the true average day is positive after fees, "
                f"from {n} days, at or above the bar of {mc['bar']:.0%}: eligible for the "
                "operator's review. This line enables nothing.")
    elif e["status"] == BELOW_BAR:
        line = (f"Money confidence: p={p:.0%} from {n} days, below the bar of {mc['bar']:.0%}.")
    else:
        line = (f"Money confidence: p={p:.0%} from {n} of {floor} trading days. Below the "
                "floor: a reading, not a finding.")
    return {"status": "measured", "n_days": n, "floor_days": floor, "p": p,
            "result": e["status"], "skipped": mc.get("skipped"), "line": line}


_STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}):(\d{2}):\d{2} ET ")
_BREAKER_OPEN = re.compile(r"(\S+) breaker open for (\d+)s after (\d+) failures")
# The Webull host breakers word their opening differently (src/tbot/data/webull_quotes.py,
# ``_record_failure`` for the chain and quotes, ``_record_bar_failure`` for bars):
#   "webull quotes: 3 consecutive failures against api.webull.com; not asking again for 900s."
#   "webull quotes: rate limited (HTTP 429) against api.webull.com; not asking again for 900s."
#   "webull quotes: bars 3 consecutive failures against api.webull.com; not asking again ..."
#   "webull quotes: 3 consecutive timeouts against api.webull.com; not asking again for 30s."  (group O-B)
# This is the breaker that blinded the 1 Oct open, so it is counted by name, not skipped.
_WEBULL_BREAKER_OPEN = re.compile(
    r"webull quotes: (bars )?(?:rate limited \(HTTP \d+\)|\d+ consecutive (?:failures|timeouts)) "
    r"against (\S+?); not asking again for (\d+)s")
_BARS_MODE = re.compile(r"webull bars: mode=(\w+)")


def log_section(path: str | Path | None, day: dt.date) -> dict[str, Any]:
    """Data-health notes from the day's log. An unreadable log is unknown, never clean."""
    if path is None or not Path(path).is_file():
        return not_measured(f"the bot's log {path} is not there")
    prefix = day.isoformat() + " "
    seen = 0
    breakers: Counter[str] = Counter()
    closed = 0
    open_minutes: set[str] = set()
    all_minutes: set[str] = set()
    modes: Counter[str] = Counter()
    last_mode_line: str | None = None
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.startswith(prefix):
                    continue
                m = _STAMP.match(line)
                if not m:
                    continue
                seen += 1
                hhmm = f"{m.group(2)}:{m.group(3)}"
                if "no chain snapshot" in line:
                    all_minutes.add(hhmm)
                    t = dt.time(int(m.group(2)), int(m.group(3)))
                    if SESSION_START <= t < OPEN_WINDOW_END:
                        open_minutes.add(hhmm)
                b = _BREAKER_OPEN.search(line)
                if b:
                    breakers[b.group(1)] += 1
                w = _WEBULL_BREAKER_OPEN.search(line)
                if w:
                    breakers[f"webull {'bars' if w.group(1) else 'quotes'} ({w.group(2)})"] += 1
                if "breaker closed" in line:
                    closed += 1
                bm = _BARS_MODE.search(line)
                if bm:
                    modes[bm.group(1)] += 1
                    last_mode_line = line.rstrip()[:TAIL_WIDTH]
    except OSError as exc:
        return not_measured(f"the bot's log could not be read ({type(exc).__name__}: {exc})")
    if seen == 0:
        return not_measured(f"the bot's log holds no line stamped {day}")
    return {
        "status": "measured", "log_lines_for_date": seen,
        "breaker_openings": {"total": sum(breakers.values()), "by_breaker": dict(breakers),
                             "closings": closed},
        "no_chain_snapshot_minutes_at_open": {
            "window": f"{SESSION_START:%H:%M} to {OPEN_WINDOW_END:%H:%M} ET",
            "minutes": len(open_minutes), "which": sorted(open_minutes)},
        "no_chain_snapshot_minutes_all_day": len(all_minutes),
        "webull_bars_mode": (
            {"modes": dict(modes), "last_line": last_mode_line} if modes else
            not_measured("no 'webull bars: mode=' line in the day's log (it is written at "
                         "boot, so a day without a restart has none)")),
    }


# ------------------------------------------------------------------ the digest
def build_digest(day: dt.date, now: dt.datetime, tool_results: Sequence[dict[str, Any]],
                 ledger: Mapping[str, Any], log_path: str | Path | None) -> dict[str, Any]:
    pms, trips = ledger.get("postmortems"), ledger.get("trips")
    trades = trades_section(day, pms, trips)
    totals = totals_section(day, pms)
    confidence = confidence_section(day, trips)
    health = log_section(log_path, day)
    conclusions: list[str] = []
    ex = totals["explained_dates"]
    if ex.get("status") == "insufficient":
        conclusions.append(f"Refusing to conclude on where the money went: {ex['n_days']} of "
                           f"{ex['floor_days']} explained market dates.")
    elif ex.get("status") == NOT_MEASURED:
        conclusions.append(f"Refusing to conclude on where the money went: {ex['reason']}.")
    if confidence.get("result") == "insufficient" or confidence.get("status") == NOT_MEASURED:
        conclusions.append("Refusing to conclude that the strategy makes money: money "
                           "confidence is below its floor or not measured.")
    for t in tool_results:
        if t.get("reported_insufficient"):
            conclusions.append(f"{t['title']}: INSUFFICIENT, as the tool reported.")
        if t["status"] in (FAILED, TIMED_OUT):
            conclusions.append(f"{t['title']}: {t['status']}; nothing from it is in tonight's digest.")
    ran = all(t["status"] in RAN_STATUSES or t["status"] == NOT_INSTALLED for t in tool_results)
    return _clean({
        "schema": SCHEMA_VERSION, "market_date": day.isoformat(),
        "generated_at": now.astimezone(dt.UTC).isoformat(), "venue": VENUE,
        "provenance": "recorded Webull paper fills; simulator, mixed and venue-less rows are "
                      "excluded and counted, never blended; built in code, no model",
        "ledger_error": ledger.get("error"),
        "tools": list(tool_results), "trades": trades, "leg_totals": totals["leg_totals"],
        "explained_dates": totals["explained_dates"],
        "by_strategy": totals.get("by_strategy", {}),
        "postmortem_status_counts": totals["status_counts"],
        "money_confidence": confidence, "data_health": health,
        "conclusions": conclusions, "every_installed_tool_ran": ran,
    })


def render_markdown(d: Mapping[str, Any]) -> str:
    """The one page. Every unmeasured item says so and why."""
    w: list[str] = []
    w.append(f"# Nightly learning digest, {d['market_date']}")
    w.append(f"_Generated {d['generated_at']}. Webull rows only; built in code, no model. "
             "A sample below its floor is a description, never a finding._")
    w.append("")
    w.append("## Conclusions")
    w.extend(f"- {c}" for c in d["conclusions"] or ["Nothing to flag."])
    w.append("")
    w.append("## Tools")
    for t in d["tools"]:
        code = "" if t["exit_code"] is None else f" (exit {t['exit_code']})"
        w.append(f"- **{t['title']}**: {t['status']}{code}. {t['meaning'] or ''}".rstrip())
        if t["status"] in (FAILED, TIMED_OUT) or t.get("reported_insufficient"):
            w.extend(f"    > {ln}" for ln in t["tail"])
    w.append("")
    tr = d["trades"]
    w.append(f"## Closed Webull trades on {d['market_date']}")
    if tr.get("status") == NOT_MEASURED:
        w.append(f"- {NOT_MEASURED}: {tr['reason']}.")
    else:
        w.append(f"- {tr['count']} explained; excluded by venue (counted, not blended): "
                 f"{tr['excluded_other_venue'] or 'none'}.")
        crt = tr.get("closed_round_trips")
        if isinstance(crt, dict):
            w.append(f"- Closed round trips on this date: {NOT_MEASURED} ({crt['reason']}).")
        else:
            w.append(f"- Closed Webull round trips in the ledger on this date: {crt}; "
                     f"{len(tr['without_postmortem'])} without a post-mortem row yet.")
        for it in tr["items"]:
            legs = ", ".join(f"{label} {usd(it['legs'][key])}" for key, label in LEGS)
            fees = NOT_MEASURED if it["fees"] is None else f"${it['fees']:,.2f}"
            w.append(f"- `{it['occ_symbol']}` x{it['quantity']} ({it['strategy']}, "
                     f"{it['status']}): net {usd(it['net'])}, fees {fees}. {legs}.")
            for key, why in it["legs_not_measured"].items():
                w.append(f"    - {key}: {NOT_MEASURED} ({why})")
        if not isinstance(crt, dict):
            for u in tr["without_postmortem"]:
                w.append(f"- `{u['occ_symbol']}` x{u['quantity']}: net {usd(u['net'])}; "
                         f"{u['reason']}.")
    w.append("")
    w.append("## Running totals")
    lt = d["leg_totals"]
    if lt.get("status") == NOT_MEASURED:
        w.append(f"- Leg totals: {NOT_MEASURED} ({lt['reason']}).")
    else:
        desc = lt["description"]
        w.append(f"- Over {lt['n_trades']} complete trades: move {usd(desc['move'])}, "
                 f"volatility {usd(desc['volatility'])}, decay {usd(desc['decay'])}, "
                 f"spread {usd(desc['spread'])}, venue fill {usd(desc['venue_fill'])}, "
                 f"unexplained {usd(desc['unexplained'])}, fees {usd(desc['fees'])}, "
                 f"net {usd(desc['net'])}.")
    counts = d["postmortem_status_counts"]
    if counts.get("status") == NOT_MEASURED:
        w.append(f"- Post-mortem rows by status: {NOT_MEASURED} ({counts['reason']}).")
    else:
        w.append(f"- Post-mortem rows up to this date, by status: {counts or 'none'}. Only "
                 "'complete' rows are summed; the rest are counted, not blended.")
    ex = d["explained_dates"]
    if ex.get("status") == NOT_MEASURED:
        w.append(f"- Explained market dates: {NOT_MEASURED} ({ex['reason']}).")
    else:
        w.append(f"- Explained market dates: {ex['text']}")
    w.append(f"- {d['money_confidence']['line']}")
    w.append("")
    w.append("## Data health")
    h = d["data_health"]
    if h.get("status") == NOT_MEASURED:
        w.append(f"- {NOT_MEASURED}: {h['reason']}.")
    else:
        b = h["breaker_openings"]
        w.append(f"- Breaker openings: {b['total']} {b['by_breaker'] or ''} "
                 f"({b['closings']} closings).")
        o = h["no_chain_snapshot_minutes_at_open"]
        w.append(f"- 'No chain snapshot' minutes at the open ({o['window']}): {o['minutes']} "
                 f"{o['which'] or ''}; all day: {h['no_chain_snapshot_minutes_all_day']}.")
        m = h["webull_bars_mode"]
        w.append(f"- WB-D bars mode: {m['modes']}." if m.get("modes") is not None else
                 f"- WB-D bars mode: {NOT_MEASURED} ({m['reason']}).")
    w.append("")
    return "\n".join(w)


# ------------------------------------------------------------------ writing
def write_atomically(out_dir: Path, day: dt.date, digest: Mapping[str, Any],
                     markdown: str) -> list[Path]:
    """``<day>.json`` and ``<day>.md`` in ``out_dir``: temp files there, then renames.

    A reader sees the old pair or the new one; a failure leaves no temp file
    behind. The same date always names the same two files, so a rerun replaces.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    payloads = {out_dir / f"{day.isoformat()}.json":
                json.dumps(digest, indent=1, allow_nan=False, default=str) + "\n",
                out_dir / f"{day.isoformat()}.md": markdown.rstrip("\n") + "\n"}
    pending: list[tuple[str, Path]] = []
    try:
        for final, text in payloads.items():
            fd, tmp = tempfile.mkstemp(prefix=f".{final.name}.", suffix=".tmp", dir=out_dir)
            pending.append((tmp, final))
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(tmp, 0o644)
        while pending:
            tmp, final = pending[0]
            os.replace(tmp, final)
            pending.pop(0)
    finally:
        for tmp, _ in pending:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
    return list(payloads)


# ------------------------------------------------------------------ main
def _date_arg(text: str) -> dt.date:
    try:
        return dt.date.fromisoformat(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"{text!r} is not a YYYY-MM-DD date") from exc


def _run(argv: Sequence[str] | None, now: dt.datetime | None,
         tools: Iterable[Tool] | None, scripts_dir: Path | None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--date", type=_date_arg, default=None,
                    help="the Eastern market date to report (default: the last finished session)")
    ap.add_argument("--out", default=None, help="the directory for the digest "
                    "(default: ~/.trading-bot/nightly)")
    ap.add_argument("--tools-out", default=None, help="the directory the research rows write their "
                    "own output files in (default: ~/.trading-bot, where the scripts already write)")
    ap.add_argument("--sqlite", default=None, help="the ledger, opened read-only (default: config)")
    ap.add_argument("--log", default=None,
                    help="the bot's log (default: logs/tbot.err.log in the repository)")
    args = ap.parse_args(argv)

    clock = now if now is not None else dt.datetime.now(dt.UTC)
    if clock.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    day = args.date if args.date is not None else last_finished_session(clock)
    refused = refusal(clock, day)
    if refused is not None:
        print(refused[1])
        return refused[0]
    if day is None:  # refusal() has already returned for this; keeps the type honest
        return EXIT_NOT_A_TRADING_DAY

    sqlite_path = Path(args.sqlite) if args.sqlite else Path(load_config()["sqlite_path"])
    log_path = Path(args.log) if args.log else REPO / "logs" / "tbot.err.log"
    out_dir = Path(args.out) if args.out else Path.home() / ".trading-bot" / "nightly"
    tools_out = Path(args.tools_out) if args.tools_out else default_tools_out()
    where = Path(scripts_dir) if scripts_dir is not None else Path(__file__).resolve().parent

    results = []
    for tool in (TOOLS if tools is None else tuple(tools)):
        result = run_tool(tool, where, day, tools_out)
        print(f"{tool.title}: {result['status']}"
              + ("" if result["exit_code"] is None else f" (exit {result['exit_code']})"))
        results.append(result)

    ledger = read_ledger(sqlite_path)
    digest = build_digest(day, clock, results, ledger, log_path)
    paths = write_atomically(out_dir, day, digest, render_markdown(digest))
    for p in paths:
        print(f"wrote {p}")
    return 0 if digest["every_installed_tool_ran"] else EXIT_TOOL_FAILED


def main(argv: Sequence[str] | None = None, *, now: dt.datetime | None = None,
         tools: Iterable[Tool] | None = None, scripts_dir: Path | None = None) -> int:
    """Run the night. Never raises: an unexpected error is printed and returned as 6."""
    try:
        return _run(argv, now, tools, scripts_dir)
    except SystemExit as exc:  # argparse's own exit
        return exc.code if isinstance(exc.code, int) else EXIT_USAGE
    except Exception as exc:
        print(f"nightly learning: unexpected {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_UNEXPECTED


if __name__ == "__main__":
    raise SystemExit(main())
