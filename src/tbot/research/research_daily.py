"""The daily research run: one command, after the close, that runs the research tools.

**An analysis tool, off the trading path.** ENTRY-ARMS-2, ENTRY-TRACK and the exit-arms
replay were each built, tested and verified, and nothing ran them: a component that is built,
tested and never called is not a feature. ``scripts/research_daily.py`` is the caller. It
builds no broker client, reaches no network, calls no model and places, cancels, amends and
previews nothing, and it must never run inside the trading loop.

**What it runs, in order, each as its own subprocess at ``nice 19`` with a timeout:**

1. the entry-arms replay (``scripts/replay_entry_arms.py``), its documented flags;
2. the per-entry premium tracks (``scripts/entry_track.py``) for the closed trips of the run's
   Eastern market date and the trading session before it;
3. the exit-arms replay (``scripts/replay_exit_arms.py``).

**The ledger is only ever read through a copy.** One ``sqlite3`` backup is taken from the live
file on a ``mode=ro`` connection into a temporary directory, and every step is handed THAT
file. So the three steps read one snapshot (a trip that closes between steps cannot be in one
and not another) and no path that reaches the live ledger can write to it.

**What a step's outcome means** (and the rule that an empty run is never ``ok``):

* ``ok``           it ran and measured something, at or above its own sample floor;
* ``insufficient`` it ran and measured something below the 30-window floor: a description;
* ``withheld``     it ran and its own verdict was withheld (calibration or open not trusted);
* ``no_data``      it ran, or there was nothing to run it on, and measured nothing;
* ``refused``      the script declined to run (in session, a day the market was shut, or a
                   changed registry that needs a person) and wrote nothing;
* ``failed``       a timeout, a crash, an unreadable ledger, or an exit the runner cannot
                   account for: **exit 0 with no count of what was measured is a failure**;
* ``skipped``      not run, because what it needs (the ledger copy) was not there.

A failing step is recorded and the run continues. The run never raises.

**The four things.**

* *Writer and cycle*: this module, once after the close, by a person or by whatever the
  operator's session uses to run ``scripts/research_daily.py`` after 16:05 ET. Nothing here
  installs or schedules anything, and nothing inside the bot calls it. Its inputs are written
  by the option-book recorder, the bars recorder and the ledger, once per 60-second cycle.
* *Reader*: ``GET /api/research_daily`` (``tbot.research.research_daily_report.served_view``,
  a module that cannot run or write anything) and the Learning tab's panel. They read
  ``<data_dir>/research_daily/latest.json`` and the report it names and compute nothing the
  file does not hold, except its age.
* *Across a restart*: stateless. ``YYYY-MM-DD.json`` is rewritten whole, so a second run on
  the same date replaces the first and appends nothing; ``latest.json`` moves forward only.
  ``entry_arms.json`` is the replay's own cache, replaced by key. A day's track directory
  keeps only the files of its newest run.
* *Venue*: Webull only for the arms (``venue='webull'``, ``source='webull_chain'``); a track
  carries each entry's own fill venue and never blends sources. Tiers are never merged here:
  each step records its own.

**Market hours.** The run refuses 09:20 to 16:05 ET on a weekday unless ``force``. The
replay script keeps its own refusal inside the trading day and ``force`` does not lift that
one: a forced run records the script's refusal as ``refused``.
"""

from __future__ import annotations

import ast
import contextlib
import datetime as dt
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tbot.compute.timeto import market_date
from tbot.market_calendar import ET, is_trading_day
from tbot.research.research_daily_report import (
    FAILED,
    INSUFFICIENT,
    KIND,
    LATEST_NAME,
    NO_DATA,
    OK,
    POINTER_KIND,
    REFUSED,
    REPORT_DIR,
    SCHEMA_VERSION,
    SKIPPED,
    STATUSES,
    WITHHELD,
    read_json,
)

ENTRY_ARMS_FILE = "entry_arms.json"
ENTRY_TRACK_DIR = "entry_track"

NICE = 19
"""Every child runs at this niceness: the live bot does not share its CPU with research."""

GUARD_START = dt.time(9, 20)
GUARD_END = dt.time(16, 5)
"""Refused from 09:20 up to, not including, 16:05 ET on a weekday."""

EXIT_REFUSED = 3
EXIT_STEP_FAILED = 1
EXIT_UNWRITABLE = 2

ENTRY_ARMS = "entry_arms"
ENTRY_TRACK = "entry_track"
EXIT_ARMS = "exit_arms"
STEP_ORDER = (ENTRY_ARMS, ENTRY_TRACK, EXIT_ARMS)

SCRIPTS = {ENTRY_ARMS: "replay_entry_arms.py", ENTRY_TRACK: "entry_track.py",
           EXIT_ARMS: "replay_exit_arms.py"}
TIMEOUT_S = {ENTRY_ARMS: 3600.0, ENTRY_TRACK: 900.0, EXIT_ARMS: 1800.0}
"""A finite ceiling per step, so one slow tool cannot hold the run for ever. A timeout is a
recorded ``failed`` step, and the next step still runs."""

PROVENANCE: dict[str, dict[str, str]] = {
    ENTRY_ARMS: {
        "venue": "webull", "source": "webull_chain",
        "tier": "recorded quotes from the bot's own option book, replayed; not live fills"},
    ENTRY_TRACK: {
        "venue": "each entry's own fill venue", "source": "the recorded option book (parquet_dir)",
        "tier": "recorded quotes, not live fills; a track never blends sources"},
    EXIT_ARMS: {
        "venue": "webull", "source": "webull_chain",
        "tier": "recorded quotes from the bot's own option book, replayed; not live fills"},
}
"""What each tool's own documentation says it reads. A test pins ``venue`` and ``source``
against the tools' constants, so a tool that changes its source cannot do it silently."""

_TAIL_LINES = 60
_TAIL_CHARS = 6000

_WROTE_ARMS = re.compile(r"^wrote (\d+) record\(s\) and (\d+) fire\(s\) to (.+?)\s*$", re.M)
_WROTE_TIMING = re.compile(r"^wrote (\d+) timing record\(s\) and (\d+) timing fire\(s\)", re.M)
_VERDICT_LINE = re.compile(r"^VERDICT: (.+)$", re.M)
_EXIT_LOTS = re.compile(r"closed real lots:\s*(\d+)\s+trading days:\s*(\d+)")
_EXIT_WINDOWS = re.compile(r"independent windows of the real holds:\s*(\d+) of (\d+) lots")
_WROTE_FILE = re.compile(r"^wrote (.+?)\s*$", re.M)


# ------------------------------------------------------------------ the clock
def refusal(now: dt.datetime, *, force: bool = False) -> str | None:
    """Why the run must not start at ``now``, or ``None``. A naive ``now`` is an error.

    The market's clock is Eastern. The window is the whole of 09:20 to 16:05 on a weekday,
    holidays included: a run there cannot be told from one that shares the machine with the
    open, and ``force`` is one flag away for the day that is wanted.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if force:
        return None
    local = now.astimezone(ET)
    if local.weekday() < 5 and GUARD_START <= local.time() < GUARD_END:
        return (f"{local:%a %d %b %H:%M} ET is inside {GUARD_START:%H:%M} to {GUARD_END:%H:%M} "
                "ET on a weekday; market hours belong to the live bot and its CPU")
    return None


def input_dates(now: dt.datetime) -> list[dt.date]:
    """The run's Eastern market date and the trading session before it, oldest first.

    "Yesterday" is the previous TRADING day, so a Monday run covers Friday rather than an
    empty Sunday. The date comes from the exchange calendar, never from a fixed list.
    """
    today = market_date(now)
    day = today - dt.timedelta(days=1)
    for _ in range(14):
        if is_trading_day(day):
            break
        day -= dt.timedelta(days=1)
    return [day, today]


# ------------------------------------------------------------------ the ledger
class LedgerCopyError(RuntimeError):
    """The live ledger could not be copied read-only."""


SCRATCH_PREFIX = "research-daily-"
URI_UNSAFE = frozenset("#?%")
"""Characters that end or escape a ``file:`` URI's path. ``scripts/replay_exit_arms.py`` builds
``file:{path}?mode=ro`` without percent-encoding, so a ledger copy under a path holding one is
opened as a different file (or an empty one is created at the truncated name)."""


def scratch_parent(data_root: Path, preferred: str | Path | None = None) -> tuple[Path, str | None]:
    """``(directory, error)``: where the ledger copy may live.

    The system temporary directory when its whole path survives an unencoded ``file:`` URI;
    otherwise ``<data_dir>/research_daily/.scratch``; and when neither does, an error (the run
    refuses to copy the ledger) rather than a tool reading the wrong file.
    """
    system = Path(preferred) if preferred is not None else Path(tempfile.gettempdir())
    if not URI_UNSAFE & set(str(system)):
        return system, None
    own = data_root / REPORT_DIR / ".scratch"
    if URI_UNSAFE & set(str(own)):
        return system, ("neither the temporary directory nor the data directory has a path a "
                        "file: URI can carry unencoded ('#', '?' or '%' in it), and the "
                        "exit-arms replay builds one; the ledger was not copied")
    own.mkdir(parents=True, exist_ok=True)
    return own, None


STALE_SCRATCH_S = 3600.0
OWNER_FILE = "owner.pid"


def _owner_alive(directory: Path) -> bool:
    """Whether the process named in the directory's owner file is still running."""
    try:
        pid = int((directory / OWNER_FILE).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True                 # it exists, and is somebody else's
    except OSError:
        return False
    return True


def sweep_stale_scratch(parent: str | Path, *, now_epoch: float | None = None,
                        max_age_s: float = STALE_SCRATCH_S) -> list[str]:
    """Remove ledger copies a killed run left behind. Returns the names removed.

    A run killed before its cleanup leaves a ``research-daily-*`` directory holding a full
    copy of the ledger, and nothing else would ever remove it. Only entries of ``parent`` (the
    runner's own scratch parent) are considered, and only a real directory (a symlink is never
    followed), named with this runner's prefix, owned by this user, untouched for more than
    ``max_age_s``, and whose owner process is no longer running (a concurrent run keeps its
    directory, however long its step has taken).
    """
    cutoff = (time.time() if now_epoch is None else now_epoch) - max_age_s
    removed: list[str] = []
    try:
        names = sorted(os.listdir(parent))
    except OSError:
        return removed
    uid = os.getuid()
    for name in names:
        if not name.startswith(SCRATCH_PREFIX):
            continue
        path = Path(parent) / name
        try:
            st = path.lstat()
        except OSError:
            continue
        if (not stat.S_ISDIR(st.st_mode) or st.st_uid != uid or st.st_mtime > cutoff
                or _owner_alive(path)):
            continue
        shutil.rmtree(path, ignore_errors=True)
        removed.append(name)
    return removed


def snapshot_ledger(source: str | Path, dest: str | Path) -> dict[str, Any]:
    """Copy the ledger with sqlite's backup API, reading the source ``mode=ro``.

    The source connection cannot write: a read-only URI is refused any statement that
    changes the file, and ``mode=ro`` never creates a missing file. The destination is a new
    file under a directory the caller owns. Returns ``{"bytes", "seconds"}``.
    """
    started = time.monotonic()
    path = Path(source)
    try:
        src = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=30.0)
    except (OSError, sqlite3.Error) as exc:
        raise LedgerCopyError(f"{type(exc).__name__}: {exc}") from exc
    try:
        dst = sqlite3.connect(str(dest))
        try:
            src.backup(dst)
            with contextlib.suppress(sqlite3.Error):
                # A WAL file opened read-only needs its -shm beside it; a rollback-journal
                # copy needs nothing, and is what every reader below opens.
                dst.execute("PRAGMA journal_mode=DELETE")
        finally:
            dst.close()
    except (OSError, sqlite3.Error) as exc:
        raise LedgerCopyError(f"{type(exc).__name__}: {exc}") from exc
    finally:
        src.close()
    return {"bytes": Path(dest).stat().st_size, "seconds": round(time.monotonic() - started, 3)}


def tracked_entries(ledger_copy: str | Path, dates: Sequence[dt.date]) -> dict[str, Any]:
    """The closed trips of ``dates`` as the entry tracker's JSON, and what the ledger holds.

    Read through the tracker's own ledger reader (the pairing ``/api/trades`` serves from) on
    the COPY. A trip belongs to the Eastern date its entry was filled; the book it is tracked
    in is that date's. Raises whatever the reader raises (``LedgerUnreadable``) so a broken
    ledger is a failed step and never "no trades".
    """
    from tbot.research.entry_track import entries_from_ledger

    entries, notes = entries_from_ledger(ledger_copy)
    wanted = set(dates)
    dated = [(market_date(e.opened_at), e) for e in entries]
    chosen = [e for d, e in dated if d in wanted]
    all_dates = sorted(d for d, _ in dated)
    return {
        "entries": [{"occ_symbol": e.occ_symbol, "opened_at": e.opened_at.isoformat(),
                     "entry_price": e.entry_price, "quantity": e.quantity, "venue": e.venue}
                    for e in chosen],
        "ledger_entries": len(entries),
        "first_entry_date": all_dates[0].isoformat() if all_dates else None,
        "last_entry_date": all_dates[-1].isoformat() if all_dates else None,
        "notes": list(notes),
    }


# ------------------------------------------------------------------ children
@dataclass(frozen=True, slots=True)
class Child:
    """What one subprocess did. ``exit_code`` is ``None`` when it never exited by itself."""

    exit_code: int | None
    stdout: str
    stderr: str
    seconds: float
    error: str | None = None


def _renice() -> None:
    """Runs in the child between fork and exec: the whole tool runs at niceness 19."""
    with contextlib.suppress(OSError):
        os.setpriority(os.PRIO_PROCESS, 0, NICE)


def _text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def run_child(argv: Sequence[str], *, timeout_s: float, cwd: str | Path | None = None) -> Child:
    """Run one tool, niced, with a timeout. Never raises: a failure is the return value."""
    started = time.monotonic()
    try:
        proc = subprocess.run(
            list(argv), capture_output=True, text=True, errors="replace", timeout=timeout_s,
            cwd=None if cwd is None else str(cwd), stdin=subprocess.DEVNULL,
            preexec_fn=_renice, check=False)
    except subprocess.TimeoutExpired as exc:
        return Child(None, _text(exc.stdout), _text(exc.stderr), time.monotonic() - started,
                     f"timed out after {timeout_s:g} s and was stopped")
    except (OSError, ValueError) as exc:
        return Child(None, "", "", time.monotonic() - started,
                     f"could not be started ({type(exc).__name__}: {exc})")
    return Child(proc.returncode, proc.stdout or "", proc.stderr or "", time.monotonic() - started)


# ------------------------------------------------------------------ outcomes
@dataclass(frozen=True, slots=True)
class Outcome:
    status: str
    why: str
    facts: dict[str, Any] = field(default_factory=dict)


def _line_with(text: str, prefix: str) -> str | None:
    for line in text.splitlines():
        if line.strip().startswith(prefix):
            return line.strip()
    return None


def _last_line(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return lines[-1] if lines else ""


def _tail(text: str) -> str:
    lines = text.splitlines()[-_TAIL_LINES:]
    return "\n".join(lines)[-_TAIL_CHARS:]


def _child_failure(child: Child) -> Outcome | None:
    """The outcome of a child that never exited by itself, or one killed by a signal."""
    if child.error is not None:
        return Outcome(FAILED, f"the tool {child.error}")
    if child.exit_code is None or child.exit_code < 0:
        return Outcome(FAILED, f"the tool was killed by signal {-(child.exit_code or 0)}")
    return None


def _crash_why(child: Child) -> str:
    err = _last_line(child.stderr) or _last_line(child.stdout) or "no output"
    return f"exit {child.exit_code} that the runner has no account of: {err[:300]}"


def classify_entry_arms(child: Child, out_file: str | Path | None = None) -> Outcome:
    """Map the entry-arms replay's exit code and report to a status.

    The script's exit codes (its docstring): 0 verdict given, 3 refused, 4 INSUFFICIENT or
    nothing to replay, 5 verdict withheld, 6 the registry changed and the file must be moved
    aside. 0 and 5 and 4 are believed only with the ``wrote N record(s)`` line it prints
    after writing the file, which is also what proves the file was written this run.
    """
    bad = _child_failure(child)
    if bad is not None:
        return bad
    code, out = child.exit_code, child.stdout
    if code in (3, 6):
        line = _line_with(out, "REFUSED:") or "the replay refused to run"
        return Outcome(REFUSED, line[:400])
    if code == 4 and (line := _line_with(out, "NO FINDING:")) is not None:
        return Outcome(NO_DATA, line[:400])
    wrote = _WROTE_ARMS.search(out)
    if code not in (0, 4, 5):
        return Outcome(FAILED, _crash_why(child))
    if wrote is None:
        return Outcome(FAILED, f"exit {code} without a 'wrote N record(s)' line, so what it "
                       "measured is unknown and nothing is believed")
    records, fires = int(wrote.group(1)), int(wrote.group(2))
    facts: dict[str, Any] = {"records": records, "fires": fires}
    timing = _WROTE_TIMING.search(out)
    if timing:
        facts["timing_records"] = int(timing.group(1))
        facts["timing_fires"] = int(timing.group(2))
    verdict = _VERDICT_LINE.search(out)
    if verdict:
        facts["verdict_line"] = verdict.group(1)[:240]
    doc = read_json(out_file) if out_file is not None else None
    if isinstance(doc, dict) and isinstance(doc.get("sessions"), dict):
        done = sorted(d for d, s in doc["sessions"].items()
                      if isinstance(s, dict) and s.get("status") == "computed")
        facts["sessions_computed"] = len(done)
        facts["first_session"] = done[0] if done else None
        facts["last_session"] = done[-1] if done else None
    if records == 0:
        return Outcome(NO_DATA, f"it ran and replayed {facts.get('sessions_computed', 'some')} "
                       f"session(s) but wrote 0 records ({fires} fire(s)): nothing was measured",
                       facts)
    if code == 0:
        return Outcome(OK, f"{records} record(s) from {fires} fire(s), at or above its floor", facts)
    if code == 4:
        return Outcome(INSUFFICIENT, f"{records} record(s) from {fires} fire(s), below its "
                       "sample floor: a description, not a finding", facts)
    return Outcome(WITHHELD, f"{records} record(s) from {fires} fire(s); its verdict was "
                   "withheld (calibration did not reproduce the real orders, or an open was "
                   "not the bars book's)", facts)


def classify_exit_arms(child: Child) -> Outcome:
    """Map the exit-arms replay's exit code and printed report to a status.

    Its exit codes: 0 every arm is at the floor, 4 INSUFFICIENT or no round trips recorded.
    The lot count is read from its own first line; without it nothing is called measured.
    """
    bad = _child_failure(child)
    if bad is not None:
        return bad
    code, out = child.exit_code, child.stdout
    lots_m = _EXIT_LOTS.search(out)
    facts: dict[str, Any] = {}
    if lots_m:
        facts["closed_lots"] = int(lots_m.group(1))
        facts["trading_days"] = int(lots_m.group(2))
    win_m = _EXIT_WINDOWS.search(out)
    if win_m:
        facts["independent_windows"] = int(win_m.group(1))
    if code not in (0, 4):
        return Outcome(FAILED, _crash_why(child))
    if "NO CLOSED WEBULL ROUND TRIPS WERE RECORDED" in out or (
            lots_m and int(lots_m.group(1)) == 0):
        return Outcome(NO_DATA, "no closed Webull round trip was recorded, so nothing was "
                       "measured", facts)
    if lots_m is None:
        return Outcome(FAILED, f"exit {code} with no count of the lots it measured, so "
                       "nothing is believed")
    lots = facts["closed_lots"]
    if code == 0:
        return Outcome(OK, f"{lots} closed lot(s) over {facts['trading_days']} trading day(s), "
                       "every arm at its floor", facts)
    return Outcome(INSUFFICIENT, f"{lots} closed lot(s) over {facts['trading_days']} trading "
                   "day(s), below the floor: a description of the recorded paths, not a "
                   "finding", facts)


def classify_entry_track(child: Child, *, entries_fed: int) -> Outcome:
    """Map the entry tracker's exit and its JSONL to a status.

    It has one exit code for success. Whether it measured anything is read from the JSONL it
    wrote: an entry with a track and at least one minute present in the recorded book.
    """
    bad = _child_failure(child)
    if bad is not None:
        return bad
    if child.exit_code != 0:
        return Outcome(FAILED, _crash_why(child))
    wrote = [Path(m) for m in _WROTE_FILE.findall(child.stdout)]
    jsonl = next((p for p in wrote if p.suffix == ".jsonl"), None)
    if jsonl is None:
        return Outcome(FAILED, "exit 0 but it named no file it wrote, so what it measured is "
                       "unknown")
    quoted: set[str] = set()
    unquoted: set[str] = set()
    refused_keys: set[str] = set()
    try:
        for line in jsonl.read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            if not isinstance(rec, dict) or rec.get("kind") != "entry":
                continue
            key = str(rec.get("entry_key"))
            if rec.get("refused") is not None:
                refused_keys.add(key)
                continue
            summary = rec.get("summary") if isinstance(rec.get("summary"), dict) else {}
            # A split track is one entry with two sources: it is quoted if either was.
            (quoted if (summary.get("minutes_present") or 0) > 0 else unquoted).add(key)
    except (OSError, ValueError) as exc:
        return Outcome(FAILED, f"exit 0 but the JSONL it wrote could not be read "
                       f"({type(exc).__name__})")
    tracked, missing, refused = len(quoted), len(unquoted - quoted), len(refused_keys)
    facts = {"entries_fed": entries_fed, "entries_with_quotes": tracked,
             "entries_with_no_quote": missing, "entries_refused": refused,
             "files": [p.name for p in wrote]}
    if tracked == 0:
        return Outcome(NO_DATA, f"{entries_fed} entr{'y' if entries_fed == 1 else 'ies'} fed, "
                       "none with a recorded quote in the minutes after its fill "
                       f"({missing} with no quote, {refused} refused): nothing was measured",
                       facts)
    return Outcome(OK, f"{tracked} of {entries_fed} entr{'y' if entries_fed == 1 else 'ies'} "
                   "tracked on recorded quotes", facts)


# ------------------------------------------------------------------ the run
@dataclass(slots=True)
class DailyResult:
    """What ``run_daily`` did: a report and where it went, or the reason it did not run."""

    report: dict[str, Any] | None
    report_path: Path | None
    refused: str | None
    exit_code: int
    error: str | None = None


def _iso(ts: dt.datetime) -> str:
    return ts.astimezone(dt.UTC).isoformat()


def _since_default(script: Path) -> str | None:
    """The exit-arms script's own default start, read from its source and never executed."""
    try:
        tree = ast.parse(script.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return None
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == "WEBULL_SINCE"):
            with contextlib.suppress(ValueError):
                value = ast.literal_eval(node.value)
                if isinstance(value, str):
                    return value
    return None


def _write_json_atomic(path: Path, doc: Mapping[str, Any]) -> None:
    """Whole file or nothing: a temporary name in the same directory, then ``os.replace``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(doc, indent=2, sort_keys=True, allow_nan=False) + "\n"
    tmp = path.parent / f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _overall(steps: Sequence[Mapping[str, Any]]) -> str:
    statuses = {s["status"] for s in steps}
    if FAILED in statuses:
        return FAILED
    if statuses & {NO_DATA, REFUSED, SKIPPED}:
        return "incomplete"
    if statuses & {INSUFFICIENT, WITHHELD}:
        return INSUFFICIENT
    return OK


def _step_record(name: str, outcome: Outcome, *, command: Sequence[str] | None,
                 child: Child | None, timeout_s: float, span: Mapping[str, Any]) -> dict[str, Any]:
    prov = PROVENANCE[name]
    return {
        "name": name, "status": outcome.status, "why": outcome.why,
        "exit_code": None if child is None else child.exit_code,
        "seconds": None if child is None else round(child.seconds, 2),
        "timeout_s": timeout_s, "nice": NICE,
        "command": None if command is None else [str(c) for c in command],
        "ran": child is not None,
        "venue": prov["venue"], "source": prov["source"], "tier": prov["tier"],
        "input_span": dict(span), "facts": dict(outcome.facts),
        "output_tail": "" if child is None else _tail(child.stdout),
        "error_tail": "" if child is None else _tail(child.stderr)[-1500:],
    }


def _prune_track_dir(directory: Path, keep: Sequence[str]) -> list[str]:
    """Delete the runner's own earlier track files of this date that this run replaced."""
    removed: list[str] = []
    for path in sorted(directory.glob("entry_track-*")):
        if path.is_file() and path.suffix in (".jsonl", ".txt") and path.name not in keep:
            with contextlib.suppress(OSError):
                path.unlink()
                removed.append(path.name)
    return removed


def run_daily(*, now: dt.datetime, data_dir: str | Path, parquet_dir: str | Path,
              sqlite_path: str | Path, scripts_dir: str | Path | None = None,
              python: str | None = None, force: bool = False,
              allow_non_trading_day: bool = False,
              timeout_s: Mapping[str, float] | float | None = None,
              scratch_dir: str | Path | None = None) -> DailyResult:
    """Run the three research tools once and write the day's report. Never raises.

    ``now`` is the start instant (aware). The report is
    ``<data_dir>/research_daily/<Eastern date>.json`` plus ``latest.json``.
    """
    why = refusal(now, force=force)
    if why is not None:
        return DailyResult(None, None, why, EXIT_REFUSED)

    started = time.monotonic()
    root = Path(data_dir).expanduser()
    base = root / REPORT_DIR
    scripts = (Path(scripts_dir) if scripts_dir is not None
               else Path(__file__).resolve().parents[3] / "scripts")
    exe = python or sys.executable
    today = market_date(now)
    dates = input_dates(now)
    forced = bool(force and refusal(now) is not None)
    limits = {n: (float(timeout_s) if isinstance(timeout_s, (int, float))
                  else float((timeout_s or {}).get(n, TIMEOUT_S[n]))) for n in STEP_ORDER}
    steps: list[dict[str, Any]] = []
    ledger: dict[str, Any] = {
        "read": "a sqlite backup of the ledger taken on a mode=ro connection, into a temporary "
                "directory removed afterwards; every step reads that copy, never the live file",
        "copied": False, "bytes": None, "seconds": None, "error": None,
        "closed_entries": None, "first_entry_date": None, "last_entry_date": None,
        "entries_in_input_dates": None, "notes": [], "stale_copies_removed": []}

    def record(name: str, outcome: Outcome, **kw: Any) -> None:
        kw.setdefault("command", None)
        kw.setdefault("child", None)
        kw.setdefault("span", {})
        steps.append(_step_record(name, outcome, timeout_s=limits[name], **kw))

    scratch_error: str | None = None
    try:
        scratch, scratch_error = scratch_parent(root, scratch_dir)
    except OSError as exc:
        scratch = Path(tempfile.gettempdir())
        scratch_error = f"no directory for the ledger copy ({type(exc).__name__}: {exc})"
    ledger["stale_copies_removed"] = sweep_stale_scratch(scratch)
    try:
        holder = tempfile.TemporaryDirectory(prefix=SCRATCH_PREFIX, dir=scratch)
    except OSError as exc:
        return DailyResult(None, None, None, EXIT_UNWRITABLE,
                           f"no scratch directory could be made ({type(exc).__name__}: {exc})")
    with holder as tmp:
        tmpdir = Path(tmp)
        with contextlib.suppress(OSError):
            (tmpdir / OWNER_FILE).write_text(str(os.getpid()), encoding="utf-8")
        copy = tmpdir / "ledger.sqlite3"
        entries: list[dict[str, Any]] | None = None
        ledger_error: str | None = None
        try:
            if scratch_error is not None:
                raise LedgerCopyError(scratch_error)
            ledger.update(snapshot_ledger(sqlite_path, copy))
            ledger["copied"] = True
        except LedgerCopyError as exc:
            ledger_error = f"the ledger could not be copied read-only ({exc})"
        except Exception as exc:  # the run never raises
            ledger_error = f"the ledger copy failed unexpectedly ({type(exc).__name__}: {exc})"
        if ledger["copied"]:
            try:
                got = tracked_entries(copy, dates)
                entries = got["entries"]
                ledger.update(closed_entries=got["ledger_entries"],
                              first_entry_date=got["first_entry_date"],
                              last_entry_date=got["last_entry_date"],
                              entries_in_input_dates=len(entries), notes=got["notes"])
            except Exception as exc:  # an unreadable ledger is a failed step, not "no trades"
                ledger_error = (f"the ledger copy could not be read as a ledger "
                                f"({type(exc).__name__}: {exc})")
        ledger["error"] = ledger_error

        # ---- 1. the entry-arms replay
        arms_out = root / ENTRY_ARMS_FILE
        if ledger_error is not None:
            record(ENTRY_ARMS, Outcome(SKIPPED, ledger_error))
        else:
            argv = [exe, str(scripts / SCRIPTS[ENTRY_ARMS]), "--parquet", str(parquet_dir),
                    "--sqlite", str(copy), "--data-dir", str(root), "--out", str(arms_out)]
            if allow_non_trading_day:
                argv.append("--allow-non-trading-day")
            try:
                child = run_child(argv, timeout_s=limits[ENTRY_ARMS], cwd=scripts.parent)
                outcome = classify_entry_arms(child, arms_out)
                span = {k: outcome.facts.get(k) for k in ("first_session", "last_session")}
                record(ENTRY_ARMS, outcome, command=argv, child=child, span=span)
            except Exception as exc:
                record(ENTRY_ARMS, Outcome(FAILED, f"{type(exc).__name__}: {exc}"), command=argv)

        # ---- 2. the per-entry premium tracks
        track_dir = base / ENTRY_TRACK_DIR / today.isoformat()
        span = {"dates": [d.isoformat() for d in dates],
                "basis": "closed trips whose entry was filled on the run's Eastern market "
                         "date or the trading session before it"}
        if ledger_error is not None:
            record(ENTRY_TRACK, Outcome(SKIPPED, ledger_error), span=span)
        elif not entries:
            record(ENTRY_TRACK, Outcome(
                NO_DATA, f"no closed round trip with an entry on {' or '.join(span['dates'])} "
                "is in the ledger, so there is nothing to track (the tool was not run)",
                {"entries_fed": 0, "ledger_entries": ledger["closed_entries"]}), span=span)
        else:
            entries_file = tmpdir / "entries.json"
            argv = []
            try:
                entries_file.write_text(json.dumps(entries), encoding="utf-8")
                argv = [exe, str(scripts / SCRIPTS[ENTRY_TRACK]), "--entries", str(entries_file),
                        "--book-dir", str(parquet_dir), "--out", str(track_dir)]
                child = run_child(argv, timeout_s=limits[ENTRY_TRACK], cwd=scripts.parent)
                outcome = classify_entry_track(child, entries_fed=len(entries))
                if outcome.status in (OK, NO_DATA) and child.exit_code == 0:
                    keep = outcome.facts.get("files") or []
                    if keep:
                        outcome.facts["superseded_files_removed"] = _prune_track_dir(
                            track_dir, keep)
                record(ENTRY_TRACK, outcome, command=argv, child=child, span=span)
            except Exception as exc:
                record(ENTRY_TRACK, Outcome(FAILED, f"{type(exc).__name__}: {exc}"),
                       command=argv or None, span=span)

        # ---- 3. the exit-arms replay
        since = _since_default(scripts / SCRIPTS[EXIT_ARMS])
        span = {"from": since, "from_basis": "the script's own default start (its WEBULL_SINCE)"
                if since else "the script's own default start; it could not be read",
                "to": today.isoformat(),
                "ledger_first_entry_date": ledger["first_entry_date"],
                "ledger_last_entry_date": ledger["last_entry_date"]}
        if ledger_error is not None:
            record(EXIT_ARMS, Outcome(SKIPPED, ledger_error), span=span)
        else:
            argv = [exe, str(scripts / SCRIPTS[EXIT_ARMS]), "--parquet", str(parquet_dir),
                    "--sqlite", str(copy)]
            try:
                child = run_child(argv, timeout_s=limits[EXIT_ARMS], cwd=scripts.parent)
                record(EXIT_ARMS, classify_exit_arms(child), command=argv, child=child, span=span)
            except Exception as exc:
                record(EXIT_ARMS, Outcome(FAILED, f"{type(exc).__name__}: {exc}"), command=argv,
                       span=span)

    elapsed = time.monotonic() - started
    finished = now + dt.timedelta(seconds=elapsed)
    counts = {s: sum(1 for st in steps if st["status"] == s) for s in STATUSES}
    report: dict[str, Any] = {
        "schema": SCHEMA_VERSION, "kind": KIND, "market_date": today.isoformat(),
        "started_at": _iso(now), "generated_at": _iso(finished),
        "seconds": round(elapsed, 2), "nice": NICE,
        "input_dates": [d.isoformat() for d in dates],
        "forced_inside_market_hours": forced,
        "overall": FAILED if ledger_error is not None else _overall(steps),
        "counts": counts, "ledger": ledger, "steps": steps,
        "not_run": "scripts/replay_tier.py (TRAIN-FF) is not run here: it needs a registry a "
                   "person has registered",
        "not_a_recommendation": "measured on recorded quotes; nothing here promotes, demotes "
                                "or sizes anything",
    }
    name = f"{today.isoformat()}.json"
    try:
        _write_json_atomic(base / name, report)
        _move_pointer(base, name, today, report["generated_at"])
    except (OSError, ValueError, TypeError) as exc:
        return DailyResult(report, None, None, EXIT_UNWRITABLE,
                           f"the report could not be written ({type(exc).__name__}: {exc})")
    code = EXIT_STEP_FAILED if (counts[FAILED] or ledger_error is not None) else 0
    return DailyResult(report, base / name, None, code)


def _move_pointer(base: Path, name: str, day: dt.date, generated_at: str) -> None:
    """Point ``latest.json`` at this report unless it already names a later date."""
    pointer = base / LATEST_NAME
    held = read_json(pointer)
    held_day = held.get("market_date") if isinstance(held, dict) else None
    if isinstance(held_day, str) and held_day > day.isoformat():
        return
    _write_json_atomic(pointer, {"schema": SCHEMA_VERSION, "kind": POINTER_KIND,
                                 "report": name, "market_date": day.isoformat(),
                                 "generated_at": generated_at})


# ------------------------------------------------------------------ the command
def main(argv: Sequence[str] | None = None, *, now: dt.datetime | None = None) -> int:
    """The command's body. Exit 0 ran and nothing failed, 1 a step failed, 2 the report was
    not written, 3 refused (market hours, or a naive clock)."""
    import argparse

    ap = argparse.ArgumentParser(
        prog="python scripts/research_daily.py",
        description="Run the research tools once after the close and write one report.")
    ap.add_argument("--data-dir", default=None, help="data_dir (default: the config's)")
    ap.add_argument("--parquet", default=None, help="parquet_dir holding option_book/")
    ap.add_argument("--sqlite", default=None, help="the ledger; it is only read, through a copy")
    ap.add_argument("--force", action="store_true",
                    help="lift this runner's 09:20-16:05 ET weekday refusal (the replay "
                         "script keeps its own)")
    ap.add_argument("--allow-non-trading-day", action="store_true",
                    help="pass through to the entry-arms replay, which refuses a day the "
                         "market was shut")
    ap.add_argument("--step-timeout", type=float, default=None,
                    help="seconds for every step (default: per step, see TIMEOUT_S)")
    args = ap.parse_args(argv)

    from tbot.config import load_config

    cfg = load_config()
    data_dir = Path(args.data_dir or cfg["data_dir"])
    if args.data_dir:
        parquet = Path(args.parquet or data_dir / "parquet")
        sqlite_path = Path(args.sqlite or data_dir / "tbot.sqlite3")
    else:
        parquet = Path(args.parquet or cfg["parquet_dir"])
        sqlite_path = Path(args.sqlite or cfg["sqlite_path"])
    clock = now or dt.datetime.now(dt.UTC)
    result = run_daily(now=clock, data_dir=data_dir, parquet_dir=parquet, sqlite_path=sqlite_path,
                       force=args.force, allow_non_trading_day=args.allow_non_trading_day,
                       timeout_s=args.step_timeout)
    if result.refused is not None:
        print(f"REFUSED: {result.refused}. Nothing was read or written. Run it after 16:05 ET, "
              "or pass --force.")
        return result.exit_code
    if result.report is None:                       # no scratch directory could be made
        if result.error:
            print(f"ERROR: {result.error}")
        return result.exit_code
    print(render(result.report))
    if result.error:
        print(f"ERROR: {result.error}")
    elif result.report_path is not None:
        print(f"wrote {result.report_path}")
    return result.exit_code


def render(report: Mapping[str, Any]) -> str:
    """The run as text: one line per step, then the overall state."""
    lines = [f"research_daily {report['market_date']}  overall: {report['overall']}  "
             f"inputs {', '.join(report['input_dates'])}"]
    ledger = report["ledger"]
    if ledger["copied"]:
        lines.append(f"ledger: read-only copy, {ledger['bytes']} bytes, {ledger['closed_entries']} "
                     f"closed entries ({ledger['entries_in_input_dates']} in the input dates)")
    else:
        lines.append(f"ledger: NOT COPIED - {ledger['error']}")
    for s in report["steps"]:
        code = "-" if s["exit_code"] is None else s["exit_code"]
        secs = "-" if s["seconds"] is None else f"{s['seconds']:.1f}s"
        lines.append(f"  {s['name']:<12} {s['status']:<12} exit {code!s:<4} {secs:<8} {s['why']}")
    return "\n".join(lines)
