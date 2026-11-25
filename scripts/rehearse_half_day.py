#!/usr/bin/env python
"""The half-day rehearsal: every stage of a 13:00 early close, on the real ``Engine.tick``, before the day.

READ-ONLY and PAPER-ONLY. It places no order at any venue: the engine is built with the in-process simulator as its only broker
(``dry_run=False`` so that a SALE is shown; a sale here is a row in a Python list, and the run prints how many it made). Its two
modules import no adapter, no network library, no environment reader, no dynamic import and nothing that starts a process; it reads no
``.env`` and no credential and makes no network call. ``tests/test_rehearse_half_day_script.py`` proves each of those by AST.

What it does read, said exactly. (1) The live settings cache, only as a COPY made into ``--out``. (2) The live ledger
``~/.trading-bot/tbot.sqlite3``, READ-ONLY (``mode=ro`` and ``PRAGMA query_only``: ``config_sync.read_auto_promotions``, reached
through ``rehearsal.rehearse_config.live_config``), only to name the rows that shadow auto-promotion wrote; nothing is written there.
(3) ``rehearse_config.py`` (shared with ``rehearse_open.py``) imports ``tbot.app`` for one constant, and that loads
``tbot.broker.webull``, ``tbot.llm.*`` and ``tbot.storage.postgres`` as MODULES: nothing is built, connected or written from them.
It writes only under ``--out``, which is refused inside this repository and inside the live data directory.

Why it exists: 2026 has two 13:00 closes, Fri 27 Nov and Thu 24 Dec. Every gate that decides on the close reads the exchange
calendar, and the code was read for that (``docs/audit/research/friday-half-day-2026-11-27-rehearsal-2026-11-24.md``), but a
reading is not a run. This tool runs it: the real engine, a synthetic day, a fake clock, one lot and one candidate, at the clocks
that matter (12:28 to 13:05, then 16:00 and 16:30, and a closed Thursday).

**The commands** (from a colon-free export of the commit that goes live; the main checkout's path has a colon)::

    python scripts/rehearse_half_day.py check --date 2026-11-27                      # about 4 s: the pure readers only
    python scripts/rehearse_half_day.py run   --date 2026-11-27 --edges --require-stages --out "$HOME/tbot-wt/half-day-out"   # about 5 s

``check`` reads the calendar and asks every reader what it says at each clock; ``run`` does that and then builds the real
engine for every (stage, clock) and prints what the engine DID. Every expected value is computed from the calendar's close
(``session_for(date).close``), never typed: the flatten window, the cycle and the long-term buffer are subtracted from it.
A reader that answers with a 16:00-based time differs from its expectation and is named. In the S1 rows the only INDEPENDENT reading
of the close is "session seconds" (the calendar's second function against close minus open): "close (ET)" compares the calendar's
close with itself, and "early close" cannot differ once ``execute`` has refused a date that is not an early close.

**The verdict line** is the one line that starts ``PASS:`` or ``FAIL:``. It is NOT the last line of the output (a summary of the log
lines at WARNING or above follows it). It reads ``<verdict>: N row(s) differ from the calendar's expectation; M known defect row(s)``
and then, only when they exist, ``; K settings row(s) refused`` (rows of the settings cache that the bot's own loader refuses; the
bot runs without them and so does this tool, and the rows are printed above) and ``; N stage cell(s) ABSENT, not rehearsed:
S8, S8d, S9``. An ABSENT stage is one this build does not have (the stop-count gate and the close sale off an old print are branches
of 24 Nov): not a failure by itself, but NOT REHEARSED, and the line says so. ``--require-stages`` makes it a failure (exit 1,
``FAIL:``): use it on the build that goes live. ``--strict`` is another question: it makes a known, unfixed defect (D1: three Lab
books) a failure. The log lines are the engine's own text and are not judged: on a build with the close-sale branch the long-term
exit rung writes two ERROR lines ("long_term session end on an OLD print ...") in the scene that has no fresh printed bid, and the
run still reads PASS.

**Exit codes.** 0 every row as expected; 1 a row differs from its expectation (the rows are named), or ``--require-stages`` and a
stage was ABSENT, or ``--strict`` and a known defect is present; 2 usage; 3 the date is not an early close, or an input is missing
or unusable: the settings cache (for ``run``: missing, empty, not valid JSON, not an object of rows, holding no row, or with no row
accepted by the bot's own loader; for ``check`` a missing file or an empty object is the shipped defaults, said, but a file that is
not valid JSON, not an object, or whose every row was refused is exit 3 too).

**Known, unfixed defects are printed, not hidden.** ``D1``: the Lab's three ``K1230`` books are scheduled 180 minutes after the
open; on a 13:00 close that is 12:30, ten minutes before the flatten, so each is a ten-minute trade labelled one hour. Record
only. It is to be fixed before Thu 24 Dec 2026.

**The four things.** Writer: this tool, per run, into ``--out``. Reader: the operator, by eye and by exit code. Across a restart:
nothing is held; every figure is recomputed. Venue: none.
"""
from __future__ import annotations

import argparse
import ast
import collections
import contextlib
import dataclasses
import datetime as dt
import json
import logging
import shutil
import sys
import tempfile
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
ROOT = SCRIPTS_DIR.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(SCRIPTS_DIR))

from rehearsal import half_day_world as W  # noqa: E402

import tbot  # noqa: E402
from tbot.market_calendar import ET, regular_session_seconds, session_for  # noqa: E402

EXIT_DIFFERENT = 1
EXIT_USAGE = 2
EXIT_MISSING = 3

DEFAULT_TIMES = ("12:28", "12:29", "12:39", "12:40", "12:50", "12:59", "13:00", "13:05", "16:00", "16:30")
EDGE_TIMES = ("12:28:59", "12:38:59", "12:49:59")
THURSDAY_TIMES = ("09:31", "12:00", "12:40", "15:45", "16:30")

LIVE_CACHE = Path.home() / ".trading-bot" / "config_cache.json"
LIVE_DATA_DIR = Path.home() / ".trading-bot"


# ----------------------------------------------------------------------------- the command line
def check_out_dir(out, *, data_dir) -> Path:
    """``out`` resolved, or ValueError: never inside this repository, and never inside the live data directory."""
    out = Path(out).expanduser().resolve()
    root = ROOT.resolve()
    if out == root or root in out.parents:
        raise ValueError(f"--out {out} is inside the repository checkout; results never go there")
    data = Path(data_dir).expanduser().resolve()
    if out == data or data in out.parents:
        raise ValueError(f"--out {out} is inside the live data directory {data}; use another folder")
    return out


def _date(text: str) -> dt.date:
    try:
        return dt.date.fromisoformat(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"{text!r} is not a date (YYYY-MM-DD)") from exc


def parse_clock(day: dt.date, text: str) -> dt.datetime:
    """``HH:MM`` or ``HH:MM:SS`` on ``day``, Eastern, aware."""
    parts = text.split(":")
    try:
        nums = [int(p) for p in parts]
        if len(nums) not in (2, 3) or not all(len(p) == 2 for p in parts):
            raise ValueError
        return dt.datetime(day.year, day.month, day.day, *nums, tzinfo=ET)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"{text!r} is not a clock (HH:MM or HH:MM:SS)") from exc


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--date", type=_date, default=dt.date(2026, 11, 27),
                        help="the early-close day to rehearse (default 2026-11-27; 2026-12-24 is the other 13:00 close of 2026)")
    common.add_argument("--times", default=",".join(DEFAULT_TIMES), metavar="HH:MM[:SS],...",
                        help="the clocks, Eastern (default " + ",".join(DEFAULT_TIMES) + ")")
    common.add_argument("--edges", action="store_true", help="also the second before each boundary (12:28:59, 12:38:59 and 12:49:59)")
    common.add_argument("--out", type=Path, default=None, metavar="DIR",
                        help="the folder this tool writes into (default <system temp dir>/tbot-half-day-rehearsal); refused inside "
                             "the repository and inside ~/.trading-bot")
    common.add_argument("--json", type=Path, default=None, metavar="NAME",
                        help="write the result as JSON to <out>/NAME (a plain file name)")
    common.add_argument("--config-cache", type=Path, default=LIVE_CACHE, metavar="FILE",
                        help="the settings cache to compose the configuration from, copied into --out first "
                             "(default ~/.trading-bot/config_cache.json; for check a missing file means the shipped defaults, "
                             "for run it is an error)")
    common.add_argument("--strict", action="store_true", help="a known unfixed defect (D1: three Lab books) is a failure")
    common.add_argument("--verbose", action="store_true", help="print every distinct log line at WARNING or above, not the first eight")
    parser = argparse.ArgumentParser(prog="rehearse_half_day.py", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", parents=[common], help="the pure readers at every clock (about 4 s)")
    run = sub.add_parser("run", parents=[common], help="the real engine at every clock, the once-a-day passes, and the pure readers (about 5 s)")
    run.add_argument("--float", type=float, default=W.FLOAT_IN_FORCE, dest="float_cash", metavar="DOLLARS",
                     help="the float of the synthetic book (default the float in force, 2000)")
    run.add_argument("--no-closed-day", action="store_true", dest="no_closed_day",
                     help="leave out the closed day next door (S17: Thu 26 Nov for Fri 27 Nov)")
    run.add_argument("--require-stages", action="store_true", dest="require_stages",
                     help="a stage this build does not have (ABSENT: the stop-count gate, the close sale) is a failure, exit 1; use it on "
                          "the build that goes live. Without it the verdict line names the ABSENT stages and the run still passes")
    return parser


def parse_args(argv=None, *, data_dir=LIVE_DATA_DIR) -> argparse.Namespace:
    parser = build_parser()
    ns = parser.parse_args(argv)
    ns.times = [t for t in (p.strip() for p in str(ns.times).split(",")) if t]
    if ns.edges:
        ns.times = [*ns.times, *EDGE_TIMES]
    try:
        parsed = {parse_clock(ns.date, t): t for t in ns.times}
    except argparse.ArgumentTypeError as exc:
        parser.error(str(exc))
    ns.clocks = sorted(parsed)
    ns.times = [parsed[c] for c in ns.clocks]
    if not ns.clocks:
        parser.error("--times named no clock: give at least one clock (HH:MM or HH:MM:SS); a run that asked nothing is not a rehearsal")
    if ns.json is not None and (ns.json.name != str(ns.json) or str(ns.json) in ("", ".", "..")):
        parser.error("--json takes a plain file name; it is written inside --out")
    try:
        ns.out = check_out_dir(ns.out if ns.out is not None else Path(tempfile.gettempdir()) / "tbot-half-day-rehearsal",
                               data_dir=data_dir)
    except ValueError as exc:
        parser.error(str(exc))
    return ns


# ----------------------------------------------------------------------------- the readers (pure)
@dataclasses.dataclass(frozen=True)
class Reader:
    """One thing that decides on the close: what it says at a clock, and what the calendar says it should."""

    id: str
    name: str
    ask: object        # (world, now) -> a printable, comparable value
    expect: object     # (world, edges, now) -> the same kind of value


def _yn(b: bool) -> str:
    return "yes" if b else "no"


def _rules_at(now: dt.datetime, world: W.World):
    from tbot.risk.exits import ExitRules, event_aware_rules

    return event_aware_rules(now, ExitRules(cycle_seconds=float(world.cfg["cycle_seconds"])))


def _ask_too_late(world, now):
    from tbot.risk.exits import too_late_to_open

    return _yn(too_late_to_open(now, _rules_at(now, world)))


def _ask_lt_cutoff(world, now):
    from tbot.paper_trading.risk import long_term_exits as lte

    return _yn(lte.too_late_for_a_long_term_entry(now, _rules_at(now, world), world.cfg))


def _ask_sale_due(world, now):
    from tbot.paper_trading.compute.long_term import profile_from_config
    from tbot.paper_trading.risk import long_term_exits as lte

    opened = W.at(world.day, *W.OPENED_AT)
    return _yn(lte._same_day_due(profile_from_config(world.cfg), now, opened, _rules_at(now, world).close_before_end_min) is not None)


def _ask_in_session(_world, now):
    from tbot.app import _in_session

    return _yn(_in_session(now))


def _ask_watch_note(_world, now):
    from tbot.app import _watch_exchange_note

    return _yn(_watch_exchange_note(now) is None)


def _ask_lane(_world, now):
    from tbot.data.market_lane import MarketLane

    return _yn(MarketLane.in_window(now))


def _ask_phase(_world, now):
    from tbot.data.session_phase import session_phase

    return str(session_phase(now))


def _ask_bar(_world, now):
    from tbot.data.bars import Bar

    return _yn(Bar(now - dt.timedelta(minutes=1), 1.0, 1.0, 1.0, 1.0, 1.0).is_regular_session)


def _ask_eod_refusal(_world, now):
    from tbot.research import eod_review

    return _yn(eod_review.refusal(now) is not None)


def _ask_postmortem_over(world, now):
    from tbot.storage.postmortem import _session_over

    return _yn(_session_over(world.day, now))


def _ask_big_moves(world, now):
    from tbot.research.big_moves import _closed_sessions

    prev = world.day - dt.timedelta(days=1)
    while session_for(prev) is None:
        prev -= dt.timedelta(days=1)
    return ",".join(str(d) for d in _closed_sessions(prev, now) if d == world.day) or "none"


def _ask_watcher(world, now):
    import logging
    import tempfile as _tf

    from tbot.shadow_learning.research.macd_rsi_watcher import MacdRsiWatcher

    world.scratch.mkdir(parents=True, exist_ok=True)

    class _NoRequests:
        def __init__(self) -> None:
            self.calls: list = []

        def shadow_bars_fetch(self, *args, **kwargs):
            self.calls.append((args, kwargs))
            return None

    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        with _tf.TemporaryDirectory(prefix="watcher-", dir=world.scratch) as folder:
            watcher = MacdRsiWatcher(quotes=_NoRequests(), data_dir=folder, config=world.cfg, env={}, bars_deadline_s=None)
            summary = watcher.run_cycle(now)
    finally:
        logging.disable(previous)
    return "runs" if summary.get("ran") else "stopped"


def _ask_chain_due(world, now):
    scene = W.build_engine(world, now, lot=False, strategy=None, scratch_name="chain-due")
    last = W.at(world.day, 12, 59, 8)
    scene.engine._last_chain_at = last
    session = session_for(world.day)
    market_open = session is not None and session.open <= now < session.close
    return _yn(scene.engine._chain_due(now, market_open=market_open))


def sidecar_delay_after_close() -> dt.timedelta | None:
    """The model sidecar's wait after the close, READ FROM ITS SOURCE and not imported: the model layer is imported only by the modules
    ``tests/test_model_layer_import_boundary.py`` names, and this tool is not one of them. ``None`` when the source no longer has the
    assignment in the shape ``DAILY_REVIEW_DELAY_AFTER_CLOSE = dt.timedelta(minutes=N)``."""
    path = Path(tbot.__file__).resolve().parent / "llm" / "shadow.py"
    try:
        for node in ast.walk(ast.parse(path.read_text())):
            if (isinstance(node, ast.Assign) and any(isinstance(x, ast.Name) and x.id == "DAILY_REVIEW_DELAY_AFTER_CLOSE" for x in node.targets)
                    and isinstance(node.value, ast.Call) and not node.value.args):
                return dt.timedelta(**{k.arg: ast.literal_eval(k.value) for k in node.value.keywords})
    except (OSError, SyntaxError, ValueError, TypeError):
        return None
    return None


def _ask_sidecar(world, _now):
    delay = sidecar_delay_after_close()
    if delay is None:
        return "unreadable (the source of the sidecar's delay changed shape)"
    return f"{(session_for(world.day).close + delay).astimezone(ET):%H:%M} (close + {delay.total_seconds() / 60:g} min)"


def _ask_rule_review(world, _now):
    from tbot.research.rule_review import minimum_run_time

    return f"{minimum_run_time(world.day):%H:%M}"


def _ask_archive_set(_world, _now):
    from tbot.ops import state_archive

    return f"{state_archive.DAILY_SET_FROM_ET:%H:%M}"


def _ask_rule_loop(_world, _now):
    from tbot.shadow_learning.rules.research import nightly

    return f"{nightly.START_FROM:%H:%M}"


def _pin(delta: dt.timedelta, e: W.Edges) -> str:
    return f"{(e.close + delta).astimezone(ET):%H:%M}"


def readers() -> tuple[Reader, ...]:
    """The pure readers, each with the value the calendar says it must give. Constants come from the owning module only where the
    code's own delay is the thing being added to the close (a margin, a lead); the CLOSE always comes from the calendar."""
    from tbot.data import market_lane
    from tbot.engine import Engine
    from tbot.research import eod_review, rule_review
    from tbot.shadow_learning.research import macd_rsi_watcher
    from tbot.storage import postmortem

    lane_after = dt.timedelta(seconds=float(market_lane._LATE_AFTER_CLOSE_S))
    margin = dt.timedelta(seconds=float(postmortem.SESSION_OVER_MARGIN_CYCLES) * 60.0)
    watcher_after = macd_rsi_watcher._AFTER_CLOSE
    watcher_from = macd_rsi_watcher.PREMARKET_FROM
    chain_poll_s = float(Engine.closed_chain_poll_s)

    def in_session(e, n):
        return e.open <= n < e.close

    return (
        Reader("R1", "too_late_to_open (no new position, any proposer)", _ask_too_late,
               lambda w, e, n: _yn(e.window_from <= n <= e.close)),
        Reader("R2", "long_term entry cutoff", _ask_lt_cutoff, lambda w, e, n: _yn(e.buffer_from <= n <= e.close)),
        Reader("R3", "long_term same-day sale due", _ask_sale_due, lambda w, e, n: _yn(e.sale_from <= n <= e.close)),
        Reader("R4", "exchange in session (held read, Sell lane)", _ask_in_session, lambda w, e, n: _yn(in_session(e, n))),
        Reader("R5", "watch reads the exchange as open", _ask_watch_note, lambda w, e, n: _yn(in_session(e, n))),
        Reader("R6", "market lane window", _ask_lane, lambda w, e, n: _yn(e.open <= n < e.close + lane_after)),
        Reader("R7", "session phase", _ask_phase,
               lambda w, e, n: "session" if in_session(e, n) else ("post" if e.close <= n < e.close + dt.timedelta(hours=4) else "-")),
        Reader("R8", "bar opening one minute earlier is regular session", _ask_bar,
               lambda w, e, n: _yn(in_session(e, n - dt.timedelta(minutes=1)))),
        Reader("R9", "end-of-day review refused", _ask_eod_refusal,
               lambda w, e, n: _yn(n.time() >= eod_review.GUARD_START and n < e.close + eod_review.GUARD_AFTER_CLOSE)),
        Reader("R10", "post-mortem session over", _ask_postmortem_over, lambda w, e, n: _yn(n >= e.close + margin)),
        Reader("R11", "big moves: the day is a closed session", _ask_big_moves,
               lambda w, e, n: str(w.day) if n >= e.close else "none"),
        Reader("R12", "MACD/RSI watcher runs", _ask_watcher,
               lambda w, e, n: "runs" if watcher_from <= n.time() and n < e.close + watcher_after else "stopped"),
        Reader("R13", "chain read due (last read 12:59:08)", _ask_chain_due,
               lambda w, e, n: _yn(in_session(e, n) or (n - W.at(w.day, 12, 59, 8)).total_seconds() >= chain_poll_s)),
        Reader("R15", "rule review earliest run", _ask_rule_review, lambda w, e, n: _pin(rule_review.FINAL_AFTER_CLOSE, e)),
    )


FIXED_CLOCKS = (
    ("F1", "learning archive daily set from", _ask_archive_set, "fixed 16:30, not the calendar (a pin on today's clock; later than needed, not wrong)"),
    ("F2", "rule loop nightly start from", _ask_rule_loop, "fixed 16:20, not the calendar (late only)"),
    ("F3", "sidecar daily review due", _ask_sidecar, "the calendar's close plus a delay read from the sidecar's source; the sidecar is not imported here"),
)


# ----------------------------------------------------------------------------- the calendar rows (S1)
def calendar_rows(world: W.World) -> list[dict]:
    """S1: the day's own session, and the flatten window the engine reads for it. Said plainly, which rows can differ: "session seconds"
    is the only independent reading of the close (a second calendar function against close minus open); "close (ET)" compares the
    session's close with itself, "early close" cannot differ once ``execute`` has refused a date that is not an early close, and the
    flatten row reads one rule twice (the event-aware reading at 12:00 against the plain one)."""
    from tbot.risk.exits import ExitRules

    s = world.session
    e = W.edges_of(world)
    rows = []

    def row(name, actual, expected):
        rows.append({"stage": "S1", "name": name, "actual": actual, "expected": expected, "ok": actual == expected})

    row("close (ET)", f"{s.close.astimezone(ET):%H:%M}", f"{e.close:%H:%M}")
    row("early close", _yn(s.is_early_close), "yes")
    row("session seconds", f"{regular_session_seconds(world.day):.0f}", f"{(e.close - e.open).total_seconds():.0f}")
    row("flatten window (min)", f"{_rules_at(W.at(world.day, 12, 0), world).close_before_end_min:g}", f"{ExitRules().close_before_end_min:g}")
    return rows


# ----------------------------------------------------------------------------- the lab (S16, known defect D1)
def lab_rows(world: W.World) -> list[dict]:
    """S16: each scheduled Lab book and the minutes it can really be held before the flatten on this day. A book held for LESS
    THAN HALF of what it declares is the known defect D1 (record only; to be fixed before 24 Dec); a book held for less than it
    declares but for at least half of it is only trimmed. Both are printed; only D1 fails a ``--strict`` run."""
    from tbot.shadow_learning.research.lab import SCHEDULED_BOOKS

    e = W.edges_of(world)
    out = []
    for book in SCHEDULED_BOOKS:
        window = book.schedule.window(world.day) if book.schedule is not None else None
        declared = float(book.max_hold_hours) * 60.0
        if window is None:
            out.append({"stage": "S16", "book": book.book_id, "window": "none", "declared_min": declared, "possible_min": None,
                        "cut": False, "trimmed": False})
            continue
        start = window[0].astimezone(ET)
        possible = max(0.0, min(declared, (e.sale_from - start).total_seconds() / 60.0))
        short = possible + 1e-9 < declared
        out.append({"stage": "S16", "book": book.book_id, "window": f"{start:%H:%M}", "declared_min": declared,
                    "possible_min": round(possible, 1), "cut": short and possible < declared / 2.0,
                    "trimmed": short and possible >= declared / 2.0})
    return out


# ----------------------------------------------------------------------------- running
@dataclasses.dataclass
class Result:
    day: dt.date
    clocks: list[str]
    reader_rows: list[dict]
    stage_rows: list[dict]
    calendar: list[dict]
    fixed: list[dict]
    lab: list[dict]
    thursday: list[dict]
    closed_day: dt.date | None = None
    settings: dict = dataclasses.field(default_factory=lambda: {"source": "none", "file_rows": 0, "accepted": 0, "complaints": []})
    orders_sent: int = 0

    @property
    def absent_cells(self) -> list[dict]:
        """The stage cells that read ABSENT: a stage this build does not have, so it was NOT rehearsed."""
        return [r for r in self.stage_rows if r["actual"] == W.ABSENT]

    @property
    def absent_stages(self) -> list[str]:
        ids: list[str] = []
        for r in self.absent_cells:
            if r["stage"] not in ids:
                ids.append(r["stage"])
        return ids

    @property
    def failures(self) -> list[dict]:
        bad = [r for r in self.calendar if not r["ok"]]
        bad += [r for r in self.reader_rows if not r["ok"]]
        bad += [r for r in self.stage_rows if not r["ok"]]
        bad += [r for r in self.thursday if not r["ok"]]
        return bad

    @property
    def known_defects(self) -> list[dict]:
        return [r for r in self.lab if r["cut"]]

    def as_json(self) -> dict:
        return {"day": str(self.day), "clocks": self.clocks, "calendar": self.calendar, "readers": self.reader_rows,
                "stages": self.stage_rows, "fixed_clocks": self.fixed, "lab": self.lab, "thursday": self.thursday,
                "failures": [f"{r.get('stage', r.get('id'))} {r.get('name', '')} at {r.get('clock', '')}" for r in self.failures],
                "known_defects": [r["book"] for r in self.known_defects],
                "absent_stages": self.absent_stages, "absent_cells": len(self.absent_cells),
                "settings": self.settings, "orders_sent": self.orders_sent}


def _label(now: dt.datetime) -> str:
    return f"{now:%H:%M:%S}" if now.second else f"{now:%H:%M}"


def run_readers(world: W.World, clocks: list[dt.datetime]) -> list[dict]:
    e = W.edges_of(world)
    rows = []
    for reader in readers():
        for now in clocks:
            expected = reader.expect(world, e, now)
            try:
                actual = reader.ask(world, now)
            except Exception as exc:       # a reader that raises is a result, not a crash of the tool
                actual = f"RAISED {type(exc).__name__}: {exc}"[:80]
            ok = expected == "-" or actual == expected
            rows.append({"id": reader.id, "name": reader.name, "clock": _label(now), "actual": actual, "expected": expected, "ok": ok})
    return rows


def run_stages(world: W.World, clocks: list[dt.datetime]) -> list[dict]:
    rows = []
    for stage in W.STAGES:
        for now in clocks:
            expected = stage.expect(world, now)
            handed_before = W.RecordingBroker.handed
            try:
                cell = stage.run(world, now)
            except Exception as exc:
                cell = W.Cell("RAISED", f"{type(exc).__name__}: {exc}"[:110])
            ok = cell.code == expected or (expected == "N/A" and cell.code == "N/A")
            rows.append({"stage": stage.id, "name": stage.name, "clock": _label(now), "actual": cell.code, "expected": expected,
                         "text": cell.text, "ok": ok, "orders": W.RecordingBroker.handed - handed_before})
    return rows


def run_thursday(world_thu: W.World, clocks: list[dt.datetime]) -> list[dict]:
    rows = []
    for now in clocks:
        handed_before = W.RecordingBroker.handed
        try:
            cell = W.stage_thursday(world_thu, now)
        except Exception as exc:
            cell = W.Cell("RAISED", f"{type(exc).__name__}: {exc}"[:110])
        rows.append({"stage": "S17", "name": "a closed day: a held lot, a candidate", "clock": _label(now),
                     "actual": cell.code, "expected": W.CODES_CLOSED, "text": cell.text, "ok": cell.code == W.CODES_CLOSED,
                     "orders": W.RecordingBroker.handed - handed_before})
    return rows


def read_settings_copy(copy: Path) -> tuple[dict, str | None]:
    """``(rows, None)`` when the cache copy is a JSON object of settings rows, else ``({}, why)``. The loader the bot uses reads a cut file
    as no file (one WARNING, the shipped defaults) and crashes on a JSON list; a rehearsal on either is not a rehearsal of the live
    configuration, so this is read first and the run stops (exit 3) with a sentence."""
    try:
        raw = json.loads(copy.read_text())
    except (OSError, ValueError) as exc:
        return {}, f"is not valid JSON ({type(exc).__name__}: {str(exc)[:70]})"
    if not isinstance(raw, dict):
        return {}, f"is a JSON {type(raw).__name__}, not an object of settings rows"
    return raw, None


def execute(ns: argparse.Namespace) -> tuple[Result | None, int]:
    """Run what ``ns`` asks. Returns the result and an exit code (the code is 0 or 3 here; the caller judges the rows)."""
    session = session_for(ns.date)
    if session is None:
        print(f"rehearse_half_day: {ns.date} is not a trading day; there is no session to rehearse", file=sys.stderr)
        return None, EXIT_MISSING
    if not session.is_early_close:
        print(f"rehearse_half_day: {ns.date} closes at {session.close.astimezone(ET):%H:%M} ET, not early; this tool rehearses a "
              f"13:00 close (Fri 2026-11-27 and Thu 2026-12-24)", file=sys.stderr)
        return None, EXIT_MISSING
    ns.out.mkdir(parents=True, exist_ok=True)
    cache = Path(ns.config_cache).expanduser()
    copy = ns.out / "config_cache.copy.json"
    have_cache = cache.is_file() and cache.stat().st_size > 0
    if ns.command == "run" and not have_cache:
        print(f"rehearse_half_day: the settings cache {cache} is missing or empty; the run would not be the configuration "
              f"that is live (pass --config-cache)", file=sys.stderr)
        return None, EXIT_MISSING
    rows: dict = {}
    if have_cache:
        shutil.copyfile(cache, copy)          # the original is only READ; everything below reads the copy
        rows, why = read_settings_copy(copy)
        if why is not None:
            print(f"rehearse_half_day: the settings cache {cache} {why}; the rehearsal would not be the configuration that is live "
                  f"(pass --config-cache with a good copy)", file=sys.stderr)
            return None, EXIT_MISSING
        if ns.command == "run" and not rows:
            print(f"rehearse_half_day: the settings cache {cache} holds no row; the run would be the shipped defaults, not the "
                  f"configuration that is live (pass --config-cache)", file=sys.stderr)
            return None, EXIT_MISSING
    else:
        copy.write_text("{}")                 # check only: no cache to read, so the shipped defaults are the configuration
    float_cash = getattr(ns, "float_cash", W.FLOAT_IN_FORCE)
    world = W.make_world(ns.date, copy, ns.out / "scratch_state", float_cash=float_cash)
    if rows and not world.settings_accepted:
        print(f"rehearse_half_day: the settings cache {cache} holds {len(rows)} row(s) and none was accepted by the bot's own loader "
              f"({world.settings_complaints[0] if world.settings_complaints else 'no reason given'}); the rehearsal would be the shipped "
              f"defaults, not the configuration that is live", file=sys.stderr)
        return None, EXIT_MISSING
    settings = {"source": str(cache) if have_cache else "none (a missing file: the shipped defaults)", "file_rows": len(rows),
                "accepted": world.settings_accepted, "complaints": list(world.settings_complaints)}
    labels = [_label(c) for c in ns.clocks]
    calendar = calendar_rows(world)
    reader_rows = run_readers(world, ns.clocks)
    fixed = [{"id": i, "name": n, "actual": a(world, None), "note": note} for i, n, a, note in FIXED_CLOCKS]
    lab = lab_rows(world)
    stage_rows: list[dict] = []
    thursday: list[dict] = []
    closed_day: dt.date | None = None
    if ns.command == "run":
        try:
            stage_rows = run_stages(world, ns.clocks)
        finally:
            W.close_ledgers()
        if not getattr(ns, "no_closed_day", False):
            thu = closed_day = closed_neighbour(ns.date)
            world_thu = W.make_world(thu, copy, ns.out / "scratch_state_closed", float_cash=float_cash)
            thursday = run_thursday(world_thu, [parse_clock(thu, t) for t in THURSDAY_TIMES])
    orders_sent = sum(r["orders"] for r in [*stage_rows, *thursday])
    return Result(ns.date, labels, reader_rows, stage_rows, calendar, fixed, lab, thursday, closed_day=closed_day,
                  settings=settings, orders_sent=orders_sent), 0


def closed_neighbour(day: dt.date) -> dt.date:
    """The closed day next to ``day``: the day before when the exchange is shut (Thu 26 Nov for Fri 27 Nov), else the day after
    (Fri 25 Dec for Thu 24 Dec), else the nearest closed day before it."""
    for step in (-1, 1):
        d = day + dt.timedelta(days=step)
        if session_for(d) is None:
            return d
    d = day - dt.timedelta(days=2)
    while session_for(d) is not None:
        d -= dt.timedelta(days=1)
    return d


# ----------------------------------------------------------------------------- printing
def _matrix(title: str, rows: list[dict], key: str, clocks: list[str]) -> list[str]:
    ids = []
    for r in rows:
        if (r[key], r["name"]) not in ids:
            ids.append((r[key], r["name"]))
    if not ids:
        return []
    cells = {(r[key], r["clock"]): (r["actual"] if r["ok"] else f"{r['actual']}*") for r in rows}
    width = max([len(c) for c in clocks] + [len(v) for v in cells.values()]) + 1
    lines = [title, "  " + " " * 52 + "".join(c.ljust(width) for c in clocks)]
    for rid, name in ids:
        lines.append(f"  {rid:<4} {name[:47]:<47}  " + "".join(cells.get((rid, c), "").ljust(width) for c in clocks))
    return lines


def render(result: Result, *, command: str, strict: bool, require_stages: bool = False) -> str:
    out = [f"Half-day rehearsal {result.day:%a %d %b %Y}, command {command}; tbot at {tbot.__file__}", ""]
    s = result.settings
    out.append(f"Settings cache copy: {s['file_rows']} row(s) in the file, {s['accepted']} accepted, {len(s['complaints'])} refused"
               + (" (the shipped defaults)" if not s["accepted"] else "") + f"  [{s['source']}]")
    for complaint in s["complaints"]:
        out.append(f"  refused: {complaint}")
    out.append("")
    out.append("S1 calendar")
    for r in result.calendar:
        out.append(f"  {r['name']:<24} {r['actual']:<10} expected {r['expected']:<10} {'ok' if r['ok'] else 'DIFFERS'}")
    out.append("")
    out.extend(_matrix("Pure readers (a * marks a cell that differs from the calendar's expectation)", result.reader_rows, "id", result.clocks))
    if result.stage_rows:
        out.append("")
        out.extend(_matrix("Engine stages: what the real Engine.tick did (a * marks a cell that differs)", result.stage_rows, "stage", result.clocks))
        out.append(f"Orders handed to the in-process simulator: {result.orders_sent} (a list entry each; no venue was asked)")
    if result.thursday:
        out.append("")
        out.append(f"S17 the closed day next door, {result.closed_day:%a %d %b} (the real engine, a held lot and a long_term candidate)")
        for r in result.thursday:
            out.append(f"  {r['clock']:<6} {r['actual']:<8} {'ok' if r['ok'] else 'DIFFERS'}  {r['text']}")
    out.append("")
    out.append("Fixed clocks (not the calendar; printed, not judged)")
    for r in result.fixed:
        out.append(f"  {r['id']} {r['name']:<34} {r['actual']}  ({r['note']})")
    cut = result.known_defects
    trimmed = [r for r in result.lab if r["trimmed"]]
    out.append("")
    out.append(f"S16 Lab scheduled books on this day: {len(result.lab)}; held under half of what they declare: {len(cut)} "
               f"(KNOWN D1, record only, to be fixed before 24 Dec); trimmed by the flatten: {len(trimmed)}")
    for r in cut + trimmed:
        out.append(f"  {r['book']:<22} window opens {r['window']}, declared {r['declared_min']:.0f} min, can be held {r['possible_min']:.0f} min"
                   f"{'  (D1)' if r['cut'] else '  (trimmed)'}")
    bad = result.failures
    out.append("")
    for r in bad:
        label = r.get("clock", "")
        out.append(f"DIFFERS {r.get('stage', r.get('id'))} {r.get('name', '')} at {label}: got {r.get('actual')!r}, expected {r.get('expected')!r}"
                   + (f"  [{r['text']}]" if r.get("text") else ""))
    absent = result.absent_cells
    verdict = "FAIL" if bad or (strict and cut) or (require_stages and absent) else "PASS"
    parts = [f"{len(bad)} row(s) differ from the calendar's expectation", f"{len(cut)} known defect row(s)"]
    if s["complaints"]:
        parts.append(f"{len(s['complaints'])} settings row(s) refused")
    if absent:
        parts.append(f"{len(absent)} stage cell(s) ABSENT, not rehearsed: {', '.join(result.absent_stages)}"
                     + (" (--require-stages)" if require_stages else ""))
    out.append(f"{verdict}: " + "; ".join(parts))
    return "\n".join(out)


class _Capture(logging.Handler):
    """Collects what the engine and its neighbours log, so the table is not buried in it and nothing is lost."""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.counts: collections.Counter = collections.Counter()

    def emit(self, record: logging.LogRecord) -> None:
        with contextlib.suppress(Exception):          # a logging handler must never raise into the run
            self.counts[(record.levelname, record.getMessage()[:160])] += 1


@contextlib.contextmanager
def capture_logs():
    """Attach one handler to the root logger for the run; nothing is printed by the logging module's last-resort handler."""
    handler = _Capture()
    root = logging.getLogger()
    before_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    for noisy in ("httpx", "httpcore", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    try:
        yield handler
    finally:
        root.removeHandler(handler)
        root.setLevel(before_level)


def render_logs(handler: _Capture, *, verbose: bool) -> str:
    total = sum(handler.counts.values())
    if not total:
        return "Log lines at WARNING or above during the run: none"
    items = handler.counts.most_common()
    shown = items if verbose else items[:8]
    lines = [f"Log lines at WARNING or above during the run: {total} ({len(items)} distinct" + ("" if verbose or len(items) <= 8 else "; --verbose shows all") + ")"]
    lines += [f"  {n:>4}x {level:<8} {message}" for (level, message), n in shown]
    return "\n".join(lines)


def main(argv=None) -> int:
    ns = parse_args(argv)
    with capture_logs() as handler:
        result, code = execute(ns)
    if result is None:
        return code
    require_stages = bool(getattr(ns, "require_stages", False))
    print(render(result, command=ns.command, strict=ns.strict, require_stages=require_stages))
    print(render_logs(handler, verbose=ns.verbose))
    if ns.json is not None:
        (ns.out / ns.json).write_text(json.dumps(result.as_json(), indent=1, default=str))
        print("wrote", ns.out / ns.json)
    if result.failures or (ns.strict and result.known_defects) or (require_stages and result.absent_cells):
        return EXIT_DIFFERENT
    return 0


if __name__ == "__main__":
    sys.exit(main())
