#!/usr/bin/env python
"""The open rehearsal: the real ``Engine.tick`` fed recorded data in DRY RUN, and a diff against an earlier run.

READ-ONLY and PAPER-ONLY. It places no order and imports nothing that could place one: the engine is built
with ``dry_run=True`` (``Engine.tick`` stops before ``broker.submit``) and the in-process ``SimulatedBroker``
is the only broker. It does not import ``tbot.broker.webull``, reads no ``.env`` and no credential, and makes
no network call. (``tbot.app`` is imported for its proposer and its source registration; importing it loads
the adapter module, and no adapter object is ever built.) ``tests/test_rehearse_open_script.py`` proves this
by AST. The ledger copy is opened ``mode=ro``; the live data directory is only read.

Promoted from the git-ignored ``docs/audit/research/monday-rehearsal_lenses/M1-scratch/`` (``m1_engine.py``,
``m1_data.py``, ``live_config.py``) by group SCRIPT-PROMOTIONS; design ``docs/audit/research/monday-rehearsal.md``
section 6 (REHEARSE-FINAL) and Appendix A.

**The one documented command**, to re-run the open rehearsal on the commit that is on disk, then diff it
against the earlier runs of the same seven day/account pairs (about 25 seconds)::

    python scripts/rehearse_open.py cycle 2026-10-01 --account monday --tag final-<sha>
    # ... the same for the other six pairs, then:
    python scripts/rehearse_open.py compare --tag final-<sha>

The seven pairs are 28, 29, 30 Sep and 1 Oct on the ``monday`` account, and 29, 30 Sep and 1 Oct on the
``morning`` account. ``compare`` prints one line per pair, the first differing tick of any pair that differs,
and exits non-zero on any difference. Its signature is, per tick: the clock, the capability level, the drive's
move rounded to 5 places and, per intent, the contract, quantity, limit price and whether all 18 rules allowed it.

Other commands::

    python scripts/rehearse_open.py grid 2026-09-29 --account morning
    python scripts/rehearse_open.py cycle 2026-09-29 --nobars                  # a morning with no bar recording
    python scripts/rehearse_open.py cycle 2026-09-29 --set opening_drive_budget_share=0.5 --tag oldcfg

``--set`` is a validation-only override and is refused without ``--tag``, so an overridden run cannot be
mistaken for the baseline; an untagged run IS the baseline's file name and will not overwrite one.

**Folders.** ``--fixtures DIR`` (default ``~/.trading-bot/rehearsal``) must hold ``ledger-copy.sqlite3``,
``config_cache.copy.json``, ``stockanalysis_tsla_daily_10y.json`` and, for ``cycle``,
``log-<date>-0925-0959.txt``. A missing or empty input aborts the run naming the file (exit 3): never an empty
replay. ``--out DIR`` (default ``<fixtures>/out``) receives the result JSON and ``scratch_state/<run>/``
(the replay's halt files); it is refused inside the repository or inside the live data directory.
``--data-dir DIR`` (default ``~/.trading-bot``) is where the recorded option book (``parquet/option_book``),
the minute bars (``bars/``) and ``lessons.json`` are read from, read-only.

**What is real:** ``Engine.tick`` (ingest, ladder, reconcile, exits, the gates, propose, evaluate per candidate),
``app._make_proposer`` -> ``publish_view`` -> ``build_view`` -> ``_opening_drive_intents`` -> ``read_drive`` /
``select_contract`` / ``reprice`` / ``entry_limit``, the 18 risk rules, the ``CapabilityLadder``,
``WebullBarBook`` (the bar book's own finality rule), ``OpeningDriveLog``, ``Portfolio`` rebuilt from the ledger
copy by ``rebuild_portfolio``, ``DrawdownHalt`` / ``ConsecutiveLossHalt`` (pointed at scratch files).

**What is replayed rather than live:** the option book (the recorder's research band, one source per snapshot),
the one-minute bars (final, backfilled), the source-health states (the ledger's ``source_health_event`` stream),
the ledger fills up to the morning. The risk engine's verdict is read from ``result.priced_candidates``.

**Exit codes.** 0 done (``compare``: all identical); 1 ``compare`` found a difference; 2 usage;
3 an input is missing or unreadable.

**The four things.** Writer: the recorder and the nightly ledger copy produce the fixtures; this tool
produces tagged JSON. Reader: ``compare``, by hand, before arming Monday. Across a restart: nothing is held;
every figure is recomputed from the files. Venue: none.
"""
from __future__ import annotations

import argparse
import bisect
import collections
import contextlib
import dataclasses
import datetime as dt
import json
import logging
import re
import sqlite3
import sys
import time
import types
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
ROOT = SCRIPTS_DIR.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(SCRIPTS_DIR))

from rehearsal import rehearse_data as D  # noqa: E402
from rehearsal.rehearse_config import live_config  # noqa: E402

from tbot.app import _BarStage, _make_proposer, _register_sources  # noqa: E402
from tbot.broker.simulator import SimulatedBroker  # noqa: E402
from tbot.config import DEFAULTS  # noqa: E402
from tbot.data.bars import BarSeries  # noqa: E402
from tbot.data.webull_bars import WebullBarBook  # noqa: E402
from tbot.engine import Engine  # noqa: E402
from tbot.learning.calibration import Calibration  # noqa: E402
from tbot.market_calendar import ET, session_for  # noqa: E402
from tbot.ops.health import CapabilityLadder, SourceRegistry, Status  # noqa: E402
from tbot.risk.drawdown import DrawdownHalt  # noqa: E402
from tbot.risk.exits import ExitRules  # noqa: E402
from tbot.risk.losing_streak import ConsecutiveLossHalt  # noqa: E402
from tbot.shadow_learning.compute.opening_drive import (  # noqa: E402
    OpeningDriveLog,
    book_captured_at,
)
from tbot.storage.trades import load_fills, rebuild_portfolio  # noqa: E402
from tbot.web.api import DashboardState, VenueStatus  # noqa: E402

UTC = dt.UTC
FETCH_LAG_S = 12.0
"""GRID mode. A cycle's own chain fetch lands 6-10 s (once 12.4 s) after the cycle clock on the four recorded
mornings (measured from the log's cycle label against the recorded ingest_ts). A tick at clock c may hold a book
ingested up to c + 12 s: the newest book the bot would have had by decision time."""
CYCLE_LAG_S = 30.0
"""CYCLE mode. The tick is the book the cycle itself fetched, so the window only has to be wide enough to contain
it; a cycle never fetches more than one book and the recorded cadence is 60 s, so 30 s cannot pick up a neighbour."""

EXIT_DIFFERENT = 1
EXIT_MISSING = 3

FIXTURE_LEDGER = "ledger-copy.sqlite3"
FIXTURE_CONFIG = "config_cache.copy.json"
FIXTURE_CLOSES = "stockanalysis_tsla_daily_10y.json"

# The seven day/account pairs of Appendix A, in its order.
PAIRS = (("2026-09-28", "monday"), ("2026-09-29", "monday"), ("2026-09-30", "monday"), ("2026-10-01", "monday"),
         ("2026-09-29", "morning"), ("2026-09-30", "morning"), ("2026-10-01", "morning"))

SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


class MissingInput(Exception):
    """An input the replay cannot run without is absent, empty or unreadable. Never an empty replay."""


# ----------------------------------------------------------------------------- where things are
@dataclasses.dataclass(frozen=True)
class Inputs:
    fixtures: Path
    out: Path
    data_dir: Path

    @property
    def ledger(self) -> Path:
        return self.fixtures / FIXTURE_LEDGER

    @property
    def config_cache(self) -> Path:
        return self.fixtures / FIXTURE_CONFIG

    @property
    def daily_closes(self) -> Path:
        return self.fixtures / FIXTURE_CLOSES

    @property
    def lessons(self) -> Path:
        return self.data_dir / "lessons.json"

    @property
    def book_root(self) -> Path:
        return D.book_root(self.data_dir)

    @property
    def bars_dir(self) -> Path:
        return D.bars_dir(self.data_dir)

    def log_for(self, day: dt.date) -> Path:
        return self.fixtures / f"log-{day}-0925-0959.txt"


def _problem(path: Path) -> str | None:
    if not path.is_file():
        return f"{path} is missing"
    if path.stat().st_size == 0:
        return f"{path} is empty"
    return None


def preflight(inputs: Inputs, day: dt.date, mode: str) -> None:
    """Every file the run needs, checked before any work: raises ``MissingInput`` naming all that are not there."""
    files = [inputs.ledger, inputs.config_cache, inputs.daily_closes]
    if mode == "cycle":
        files.append(inputs.log_for(day))
    problems = [p for p in (_problem(f) for f in files) if p]
    book = inputs.book_root / f"date={day}"
    if not any(book.glob("*.parquet")):
        problems.append(f"no recorded option book for {day}: {book} holds no parquet file")
    if problems:
        raise MissingInput("missing input: " + "; ".join(problems))


def open_ledger(path) -> sqlite3.Connection:
    """The ledger copy, READ-ONLY (``mode=ro``): a write is refused by SQLite itself and a missing file is not created."""
    path = Path(path)
    problem = _problem(path)
    if problem:
        raise MissingInput(problem)
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row            # the project's own connect() does this; load_fills indexes by name
    return conn


def recorded_book(inputs: Inputs, day: dt.date, lo, hi) -> list:
    recs = D.load_recs(day, lo, hi, root=inputs.book_root)
    if not recs:
        raise MissingInput(f"no recorded option book snapshot for {day} between {lo} and {hi} ET in {inputs.book_root}")
    return recs


def check_out_dir(out, *, data_dir) -> Path:
    """``out`` resolved, or ValueError: never inside this repository, and never inside the live data directory
    (except its own ``rehearsal`` folder, where the default fixtures live)."""
    out = Path(out).expanduser().resolve()
    root = ROOT.resolve()
    if out == root or root in out.parents:
        raise ValueError(f"--out {out} is inside the repository checkout; results never go there")
    data = Path(data_dir).expanduser().resolve()
    allowed = data / "rehearsal"
    if (out == data or data in out.parents) and not (out == allowed or allowed in out.parents):
        raise ValueError(f"--out {out} is inside the live data directory {data}; use {allowed} or another folder")
    return out


def wipe_scratch(out: Path, name: str) -> Path:
    """Empty ``<out>/scratch_state/<name>`` (creating it) and return it. The wipe never leaves that one folder:
    a name with a separator or '..' is refused, a folder that resolves elsewhere (a symlink) is refused, only
    files are removed and nothing is removed recursively."""
    if not SAFE_NAME.fullmatch(name) or ".." in name:
        raise ValueError(f"scratch name {name!r} is not a plain name")
    base = Path(out) / "scratch_state"
    base.mkdir(parents=True, exist_ok=True)
    target = base / name
    if target.is_symlink():
        raise ValueError(f"scratch folder {target} is a symlink")
    target.mkdir(exist_ok=True)
    if target.resolve().parent != base.resolve():
        raise ValueError(f"scratch folder {target} resolves outside {base}")
    for f in target.iterdir():
        if f.is_file() or f.is_symlink():
            f.unlink()
    return target


def output_path(out: Path, day: dt.date, mode: str, account: str, *, nobars: bool, tag: str) -> Path:
    path = Path(out) / f"{day}-{mode}-{account}{'-nobars' if nobars else ''}{('-' + tag) if tag else ''}.json"
    if not tag and path.exists():
        raise ValueError(f"{path} exists and is the baseline the compare reads; give --tag, or remove it on purpose")
    return path


def load_calibration(path) -> Calibration | None:
    """The learned calibration from ``lessons.json`` (read-only). A failure is recorded on stderr, never silent."""
    try:
        with open(path) as fh:
            return Calibration.from_dict(json.load(fh)["calibration"])
    except Exception as exc:
        print("calibration not loaded:", repr(exc), file=sys.stderr)
        return None


# ----------------------------------------------------------------------------- log capture
class Capture(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.INFO)
        self.records: list[tuple[str, str, str]] = []

    def emit(self, record):
        with contextlib.suppress(Exception):          # a logging handler must never raise into the replay
            self.records.append((record.name, record.levelname, record.getMessage()))


_CAP: Capture | None = None


def capture() -> Capture:
    """The one log capture, attached to the root logger the first time a replay starts (not at import)."""
    global _CAP
    if _CAP is None:
        _CAP = Capture()
        logging.getLogger().addHandler(_CAP)
        logging.getLogger().setLevel(logging.INFO)
        for noisy in ("httpx", "httpcore", "urllib3"):
            logging.getLogger(noisy).setLevel(logging.WARNING)
    return _CAP


# ----------------------------------------------------------------------------- recorded health
def load_health_events(conn) -> dict[str, list[tuple[dt.datetime, str, str]]]:
    out: dict[str, list] = collections.defaultdict(list)
    for src, at, status, prev in conn.execute(
            "select source, at, status, previous from source_health_event order by at"):
        out[src].append((dt.datetime.fromisoformat(at).astimezone(UTC), prev, status))
    return out


class RecordedRegistry(SourceRegistry):
    """The real SourceRegistry (real critical/group registration, real critical_dead / group_impaired logic), with
    each source's STATUS read from the ledger's recorded source_health_event stream instead of recomputed from
    request counters this replay does not have. webull_chain is the one exception, tied to this engine's own
    fetches: once this engine has been served a book, the source stands at its recorded post-first-success state
    (the live engine ingests in step 1 and evaluates the ladder in step 2, so the first success precedes the
    first ladder reading)."""

    def __init__(self, events, chain_flip_at):
        super().__init__()
        _register_sources(self, {})
        self._events = events
        self.chain_flip_at = chain_flip_at
        self.chain_served = False

    def _status_at(self, name: str, t: dt.datetime) -> Status:
        evs = self._events.get(name, [])
        i = bisect.bisect_right([e[0] for e in evs], t)
        if i:
            s = evs[i - 1][2]
        elif evs:
            s = evs[0][1]                     # the state before its first recorded transition
        else:
            s = "healthy"                      # never transitioned in the recorded period
        return Status(s)

    def statuses(self, now):
        out = {}
        for name in self.sources:
            t = now
            if name == "webull_chain" and self.chain_served and self.chain_flip_at is not None:
                t = max(now, self.chain_flip_at)
            out[name] = self._status_at(name, t)
        return out


# ----------------------------------------------------------------------------- recorded bars as a reader
class RecordedBarsReader:
    """Serves the recorded final minute bars the way the endpoint serves them: every minute that has ended by the
    request time, the forming one excluded. The real WebullBarBook applies its own finality rule on top."""

    def __init__(self, bars: list):
        self.bars = bars

    def stock_bars_fetch(self, symbol, count=200, *, now, end_time=None):
        visible = [b for b in self.bars if b.ts + dt.timedelta(minutes=1) <= now]
        series = BarSeries(symbol, "1m", visible[-int(count):])
        return types.SimpleNamespace(series=series, delay_minutes=0.0, endpoint="api.webull.com",
                                     requested_at=now, count=len(series.bars))

    def bar_breaker_reason(self):
        return None


# ----------------------------------------------------------------------------- the world for one engine
class Feed:
    def __init__(self, recs, mode: str, registry: RecordedRegistry):
        self.recs = recs
        self.ingests = [r.ingest for r in recs]
        self.mode = mode
        self.registry = registry
        self._snaps: dict[str, object] = {}
        self.served: list[tuple[dt.datetime, str | None]] = []

    def __call__(self, now: dt.datetime):
        hi = now + dt.timedelta(seconds=CYCLE_LAG_S if self.mode == "cycle" else FETCH_LAG_S)
        i = bisect.bisect_right(self.ingests, hi) - 1
        rec = None
        if i >= 0:
            cand = self.recs[i]
            if self.mode == "cycle":
                # exactly the book this cycle fetched: ingested inside [now, now + lag]
                if cand.ingest >= now:
                    rec = cand
            else:
                rec = cand                       # the newest book held by decision time
        if rec is None:
            self.served.append((now, None))
            return None
        self.registry.chain_served = True
        snap = self._snaps.get(rec.key)
        if snap is None:
            snap = D.to_snapshot(rec)
            self._snaps[rec.key] = snap
        self.served.append((now, rec.key))
        return snap


def portfolio_at(conn, capital: float, before: dt.datetime | None):
    fills = load_fills(conn, strict=True)
    if before is not None:
        fills = [row for row in fills if row[2].filled_at is not None and row[2].filled_at < before]
    return rebuild_portfolio(conn, capital, fills=fills, as_of=before)


def daily_closes_before(day: dt.date, path) -> list[float]:
    with open(path) as fh:
        rows = sorted(json.load(fh)["data"], key=lambda r: r["t"])
    return [float(r["c"]) for r in rows if r["t"] < day.isoformat()]


@dataclasses.dataclass
class Bundle:
    engine: Engine
    state: DashboardState
    stage: _BarStage
    registry: RecordedRegistry
    feed: Feed
    portfolio_note: dict


def make_bundle(inputs: Inputs, day: dt.date, *, mode: str, account: str, tag: str, bars_available=True,
                overrides: dict | None = None, rec_window=((9, 0), (10, 5)), before_override=None) -> Bundle:
    capture()
    scratch = wipe_scratch(inputs.out, tag)
    cfg, _base, _overlay, _c = live_config(inputs.config_cache)
    # belt and braces: anything that derives a path from data_dir lands in the scratch folder, never in the live one
    cfg = {**cfg, "data_dir": str(scratch), **{k: v for k, v in (overrides or {}).items() if not k.startswith("_")}}
    conn = open_ledger(inputs.ledger)
    open_ts = session_for(day).open
    before = (before_override or open_ts) if account == "morning" else None
    pf = portfolio_at(conn, float(cfg["capital"]), before)
    events = load_health_events(conn)
    flips = [e[0] for e in events.get("webull_chain", [])
             if e[0] >= open_ts.astimezone(UTC) and e[0] < open_ts.astimezone(UTC) + dt.timedelta(minutes=30)]
    registry = RecordedRegistry(events, min(flips) if flips else None)
    recs = recorded_book(inputs, day, *rec_window)
    feed = Feed(recs, mode, registry)

    state = DashboardState(config=cfg)
    state.daily_closes = [] if (overrides or {}).get("_no_daily_closes") else daily_closes_before(day, inputs.daily_closes)
    state.calibration = load_calibration(inputs.lessons)
    state.regime = None
    state.intraday = None

    # read_only=False: a read-only stage never refreshes its book. data_dir is the scratch folder, so the
    # stage's own recorder (never used: the book below is built with recorder=None) could only write there.
    stage = _BarStage("on", symbol=cfg["symbol"], data_dir=str(scratch), registry=None, read_only=False)
    bars = D.load_bars(day, directory=inputs.bars_dir) if bars_available else []
    if bars_available and not bars:
        print(f"no recorded bars for {day} in {inputs.bars_dir}: bars mode 'on' fails closed and the drive "
              f"will refuse every cycle (listed as missing, not filled in)", file=sys.stderr)
    reader = RecordedBarsReader(bars)
    stage._reader = reader
    stage.book = WebullBarBook(reader, symbol=cfg["symbol"], recorder=None)

    drive_log = OpeningDriveLog(path=None)
    exit_rules = ExitRules(expiry_close_before_end_min=float(cfg["expiry_close_before_end_min"]),
                           cycle_seconds=float(cfg["cycle_seconds"]),
                           trailing_enabled=bool(cfg["exit_trailing_enabled"]))
    engine = Engine(
        ladder=CapabilityLadder(registry), portfolio=pf, broker=SimulatedBroker(), config=cfg,
        fetch_news=lambda now: [], fetch_chain=feed,
        propose=_make_proposer(cfg, state, drive_log, desk_fires={}, bar_stage=stage),
        drawdown_halt=DrawdownHalt(scratch / "drawdown_halt.json"),
        consecutive_loss_halt=ConsecutiveLossHalt(scratch / "streak_halt.json"),
        exit_rules=exit_rules, dry_run=True, exit_arms_enabled=False,
        # wall-clock budgets would make a loaded machine change what the replay decides; the live cycle spends 1-3 s
        deadline_s=900.0, ingest_deadline_s=900.0)
    # In live the first in-session cycle follows closed-market cycles that already asked the venue and got an answer, so
    # `venue_confirmed` is True and the ladder's L0 hysteresis releases reconcile/exits (engine.py:1497-1510). A fresh
    # Engine starts with this False; set it as the preceding closed-market cycle would have.
    engine._venue_answered_last_cycle = True
    state.portfolio = engine.portfolio
    state.exit_rules = engine.exit_rules
    note = {"account": account, "positions_open": [p.occ_symbol for p in pf.open_positions],
            "cash": round(pf.float_cash, 2), "float_equity": round(pf.float_equity(None), 2),
            "closes_used": len(state.daily_closes), "bars_loaded": len(bars)}
    conn.close()
    return Bundle(engine, state, stage, registry, feed, note)


# ----------------------------------------------------------------------------- one tick
def verdicts_of(decision) -> list[dict]:
    return [{"rule": v.rule, "passed": bool(v.passed), "detail": v.detail} for v in decision.verdicts]


def intent_of(intent) -> dict:
    leg = intent.legs[0]
    q = leg.quote
    meta = intent.meta or {}
    return {
        "occ": q.occ_symbol, "right": q.right, "expiry": q.expiry.isoformat(), "strike": q.strike,
        "side": str(leg.side), "quantity": intent.quantity, "limit_price": intent.limit_price,
        "bid": q.bid, "ask": q.ask, "mid": q.mid, "spread": q.spread, "spread_fraction": q.spread_fraction,
        "delta": q.delta, "theta": q.theta, "iv": q.iv, "open_interest": q.open_interest,
        "bid_size": q.bid_size, "ask_size": q.ask_size, "quoted_at": q.quoted_at.isoformat() if q.quoted_at else None,
        "net_debit": intent.net_debit, "profit_target": intent.profit_target,
        "friction_round_trip": intent.round_trip_friction(), "quote_age_s": intent.quote_age_s,
        "underlying_age_s": intent.underlying_age_s,
        "limit_basis": meta.get("limit_basis"), "limit_shift": meta.get("limit_shift"),
        "confidence": meta.get("confidence"), "drive": meta.get("drive"), "headline": meta.get("headline"),
    }


def tick(b: Bundle, at: dt.datetime, *, label: str) -> dict:
    cap = capture()
    cap.records.clear()
    before_served = len(b.feed.served)
    b.stage.begin_cycle(at)
    b.stage.refresh(at)
    b.state.venue_status = VenueStatus(venue="webull", connected=True, checked_at=at,
                                       detail="replay: venue assumed reachable", remote=True)
    t0 = time.monotonic()
    result = b.engine.tick(at)
    elapsed = time.monotonic() - t0
    served = b.feed.served[before_served:]
    snap_key = served[-1][1] if served else None
    snap = b.feed._snaps.get(snap_key) if snap_key else None
    reading = getattr(b.state, "opening_drive", None)
    sts = b.registry.statuses(at)
    not_ok = {n: v.value for n, v in sts.items() if v.value not in ("healthy", "unknown")}
    hist = b.engine.ladder.history[-1] if b.engine.ladder.history else None
    rec = {
        "label": label, "at": at.astimezone(ET).strftime("%H:%M:%S"), "level": result.level.value,
        "ladder_last_set": (None if hist is None else {"at": hist[0].astimezone(ET).strftime("%H:%M:%S"),
                                                        "level": hist[1].value, "reason": hist[2]}),
        "sources_not_healthy": not_ok,
        "snapshot_ingest": (snap.ingest_ts.astimezone(ET).strftime("%H:%M:%S") if snap else None),
        "snapshot_captured": None, "book_held_age_s": None, "data_age_s": snap.data_age_s if snap else None,
        "reading": None, "candidates": result.candidates, "errors": [e[:420] for e in result.errors],
        "intents": [], "elapsed_s": round(elapsed, 2),
        "drive_log": [m for (n, lv, m) in cap.records if "opening drive" in m or "drive:" in m][:6],
    }
    if snap is not None:
        captured = book_captured_at(snap)
        rec["snapshot_captured"] = captured.astimezone(ET).strftime("%H:%M:%S") if captured else None
        rec["book_held_age_s"] = round((at - snap.ingest_ts).total_seconds(), 1)
    if reading is not None and reading.at.astimezone(ET).strftime("%H:%M:%S") == rec["at"]:
        rec["reading"] = {"fires": reading.fires, "in_window": reading.in_window, "direction": reading.direction,
                          "move": reading.move, "session_open": reading.session_open, "last": reading.last,
                          "bar_age_s": reading.bar_age_s, "why": reading.why}
    for intent, decision in result.priced_candidates:
        rec["intents"].append({**intent_of(intent), "allowed": decision.allowed,
                               "failed": [f"{v.rule}: {v.detail}" for v in decision.failures],
                               "verdicts": verdicts_of(decision)})
    return rec


# ----------------------------------------------------------------------------- schedules
def cycle_clocks_from_log(day: dt.date, path, lo=(9, 30), hi=(9, 50, 59)) -> list[dt.datetime]:
    rx = re.compile(r"^(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d) ET \w+\s+(\d\d):(\d\d):(\d\d) L(\d)")
    out = []
    with open(path) as fh:
        for line in fh:
            m = rx.match(line)
            if not m:
                continue
            h, mi, s = int(m.group(3)), int(m.group(4)), int(m.group(5))
            t = dt.time(h, mi, s)
            if dt.time(*lo) <= t <= dt.time(*hi):
                out.append(dt.datetime.combine(day, t, tzinfo=ET).astimezone(UTC))
    return sorted(set(out))


def grid_phases(day: dt.date) -> dict[int, list[dt.datetime]]:
    start = dt.datetime.combine(day, dt.time(9, 30, 0), tzinfo=ET)
    end = dt.datetime.combine(day, dt.time(9, 50, 0), tzinfo=ET)
    out: dict[int, list] = {}
    for k in range(0, 121):
        t = start + dt.timedelta(seconds=10 * k)
        if t > end:
            break
        out.setdefault((10 * k) % 60, []).append(t.astimezone(UTC))
    return out


def run_cycle(inputs: Inputs, day: dt.date, account: str, bars_available=True, overrides=None, tag="") -> dict:
    suffix = ("-" + tag) if tag else ""
    b = make_bundle(inputs, day, mode="cycle", account=account, tag=f"{day}-cycle-{account}{suffix}",
                    bars_available=bars_available, overrides=overrides)
    clocks = cycle_clocks_from_log(day, inputs.log_for(day))
    ticks = [tick(b, c, label=f"cycle {i + 1}") for i, c in enumerate(clocks)]
    return {"day": str(day), "mode": "cycle", "account": account, "portfolio": b.portfolio_note,
            "clocks": [c.astimezone(ET).strftime("%H:%M:%S") for c in clocks], "ticks": ticks}


def run_grid(inputs: Inputs, day: dt.date, account: str, bars_available=True, overrides=None, tag="") -> dict:
    suffix = ("-" + tag) if tag else ""
    out = {"day": str(day), "mode": "grid", "account": account, "phases": {}}
    for phase, times in grid_phases(day).items():
        b = make_bundle(inputs, day, mode="grid", account=account, tag=f"{day}-grid-{account}-{phase}{suffix}",
                        bars_available=bars_available, overrides=overrides)
        out["phases"][str(phase)] = {"portfolio": b.portfolio_note,
                                     "ticks": [tick(b, t, label=f"phase {phase} #{i + 1}")
                                               for i, t in enumerate(times)]}
    return out


# ----------------------------------------------------------------------------- compare (Appendix A)
def signature(doc: dict) -> list[tuple]:
    """Per tick: clock, level, the drive's move rounded to 5 places (unknown stays unknown) and, per intent,
    the contract, quantity, limit price and whether every rule allowed it."""
    sig = []
    for t in doc["ticks"]:
        move = (t.get("reading") or {}).get("move")
        sig.append((t["at"], t["level"], None if move is None else round(move, 5),
                    tuple((i.get("occ"), i.get("quantity"), i.get("limit_price"), i.get("allowed"))
                          for i in t.get("intents", []))))
    return sig


def _show(entry: tuple) -> str:
    at, level, move, intents = entry
    return json.dumps({"at": at, "level": level, "move": move, "intents": [
        {"occ": o, "quantity": q, "limit_price": p, "allowed": a} for (o, q, p, a) in intents]})


def first_difference(old: list[tuple], new: list[tuple]) -> int | None:
    for i, (a, b) in enumerate(zip(old, new, strict=False)):
        if a != b:
            return i
    return None if len(old) == len(new) else min(len(old), len(new))


def _read_run(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise MissingInput(f"{path} could not be read ({exc.__class__.__name__}: {exc})") from exc


def compare(out: Path, tag: str, *, pairs=PAIRS) -> int:
    """Diff the tagged run of each pair against the untagged baseline in the same folder. Prints one line per
    pair and the first differing tick of any that differs. 0 all identical; 1 any difference; 3 a run is missing
    or unreadable (a run that did not happen is not a run that matched)."""
    same = differ = missing = 0
    for day, acct in pairs:
        base_path = Path(out) / f"{day}-cycle-{acct}.json"
        new_path = Path(out) / f"{day}-cycle-{acct}-{tag}.json"
        try:
            old, new = signature(_read_run(base_path)), signature(_read_run(new_path))
        except MissingInput as exc:
            missing += 1
            print(f"{day} {acct} NOT COMPARED: {exc}", file=sys.stderr)
            print(f"{day} {acct} identical to the baseline run: not compared")
            continue
        i = first_difference(old, new)
        if i is None:
            same += 1
            print(f"{day} {acct} identical to the baseline run: True")
            continue
        differ += 1
        print(f"{day} {acct} identical to the baseline run: False")
        if i < min(len(old), len(new)):
            print(f"  first differing tick #{i + 1} at {old[i][0]} (baseline) / {new[i][0]} (new run)")
            print(f"    baseline: {_show(old[i])}")
            print(f"    new run:  {_show(new[i])}")
        else:
            side = old if len(old) > len(new) else new
            print(f"  baseline has {len(old)} ticks, the new run has {len(new)}; the first tick without a "
                  f"counterpart is #{i + 1} at {side[i][0]}")
            print(f"    {'baseline' if side is old else 'new run'}: {_show(side[i])}")
    total = len(pairs)
    note = f" ({missing} not compared)" if missing else ""
    print(f"{same} of {total} runs identical to the baseline{note}")
    if missing:
        return EXIT_MISSING
    return EXIT_DIFFERENT if differ else 0


# ----------------------------------------------------------------------------- command line
def _date(text: str) -> dt.date:
    try:
        return dt.date.fromisoformat(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"{text!r} is not a date (YYYY-MM-DD)") from exc


def _tag(text: str) -> str:
    if text == "":
        return ""
    if not SAFE_NAME.fullmatch(text) or ".." in text:
        raise argparse.ArgumentTypeError(
            f"{text!r} is not a plain tag (letters, digits, '.', '_', '-'; no separator, no '..')")
    return text


def build_parser() -> argparse.ArgumentParser:
    home = Path.home() / ".trading-bot"
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--fixtures", type=Path, default=home / "rehearsal", metavar="DIR",
                        help="the ledger copy, config cache, daily closes and log slices (default ~/.trading-bot/rehearsal)")
    common.add_argument("--out", type=Path, default=None, metavar="DIR",
                        help="result JSON and scratch_state go here (default <fixtures>/out)")
    common.add_argument("--data-dir", type=Path, default=home, metavar="DIR",
                        help="where the recorded option book, bars and lessons.json are READ (default ~/.trading-bot)")
    run = argparse.ArgumentParser(add_help=False)
    run.add_argument("day", type=_date, help="the morning to replay, YYYY-MM-DD")
    run.add_argument("--account", choices=["morning", "monday"], default="morning")
    run.add_argument("--nobars", action="store_true", help="treat the bars as absent (a morning with no recording)")
    run.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                     help="config override (validation only, needs --tag): value parsed as JSON")
    run.add_argument("--tag", type=_tag, default="", help="names the run's files; required with --set")
    parser = argparse.ArgumentParser(prog="rehearse_open.py", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("cycle", parents=[common, run], help="tick at the cycle clocks the live log recorded")
    sub.add_parser("grid", parents=[common, run], help="tick every 10 s from 09:30 to 09:50 (all phases of the minute)")
    cmp_ = sub.add_parser("compare", parents=[common], help="diff a tagged set of seven runs against the baseline")
    cmp_.add_argument("--tag", type=_tag, required=True, help="the tag the seven runs were made with, e.g. final-<sha>")
    return parser


def parse_args(argv=None) -> argparse.Namespace:
    parser = build_parser()
    ns = parser.parse_args(argv)
    ns.fixtures = Path(ns.fixtures).expanduser()
    ns.data_dir = Path(ns.data_dir).expanduser()
    ns.out = Path(ns.out).expanduser() if ns.out is not None else ns.fixtures / "out"
    if ns.command == "compare":
        if not ns.tag:
            parser.error("compare needs a non-empty --tag")
        ns.overrides = {}
        return ns
    overrides: dict = {}
    for kv in ns.set:
        key, sep, raw = kv.partition("=")
        if not sep or not key:
            parser.error(f"--set {kv!r} is not KEY=VALUE")
        if key not in DEFAULTS and not key.startswith("_"):
            parser.error(f"--set {key}: not a configuration key (a typo would replay the baseline and look identical)")
        try:
            overrides[key] = json.loads(raw)
        except ValueError:
            parser.error(f"--set {kv!r}: the value is not JSON")
    if overrides and not ns.tag:
        parser.error("--set is a validation-only override: give --tag so an overridden run cannot be mistaken "
                     "for the baseline")
    ns.overrides = overrides
    try:
        ns.out = check_out_dir(ns.out, data_dir=ns.data_dir)
    except ValueError as exc:
        parser.error(str(exc))
    return ns


def main(argv=None) -> int:
    ns = parse_args(argv)
    if ns.command == "compare":
        try:
            return compare(ns.out, ns.tag)
        except MissingInput as exc:
            print(f"rehearse_open: {exc}", file=sys.stderr)
            return EXIT_MISSING
    inputs = Inputs(fixtures=ns.fixtures, out=ns.out, data_dir=ns.data_dir)
    try:
        preflight(inputs, ns.day, ns.command)
        path = output_path(ns.out, ns.day, ns.command, ns.account, nobars=ns.nobars, tag=ns.tag)
        fn = run_cycle if ns.command == "cycle" else run_grid
        res = fn(inputs, ns.day, ns.account, bars_available=not ns.nobars, overrides=ns.overrides or None, tag=ns.tag)
    except MissingInput as exc:
        print(f"rehearse_open: {exc}", file=sys.stderr)
        return EXIT_MISSING
    except sqlite3.Error as exc:
        # The only SQLite file this tool opens is the ledger copy. A file at that name that is not the ledger
        # (truncated, the wrong file, no `fill` table) is a missing input, not a crash: exit 1 means "compare
        # found a difference" and must not also mean "the tool fell over".
        print(f"rehearse_open: the ledger copy {inputs.ledger} could not be read ({exc.__class__.__name__}: {exc})",
              file=sys.stderr)
        return EXIT_MISSING
    except ValueError as exc:
        print(f"rehearse_open: {exc}", file=sys.stderr)
        return 2
    res["overrides"] = ns.overrides
    ns.out.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(res, indent=1, default=str))
    print("wrote", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
