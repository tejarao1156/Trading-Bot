"""Regressions for ``tbot.research.entry_track``, the per-entry premium track.

Every test is named after a mistake the module could make, and each was watched
failing with that mistake reinstated and passing with it removed. A test that
passes both ways is decoration.

The module is research only: it reads the recorded option book and, read-only,
the ledger, and nothing it computes reaches an order. The mistakes it could make
are about a reader acting on a number that was never a measurement: a quote that
was not there, a price that was not sellable, a minute that never happened.

Nothing here opens the real book. Every Parquet file is a small synthetic one
written into ``tmp_path`` in the recorder's own schema.
"""

from __future__ import annotations

import ast
import datetime as dt
import json
import sqlite3
from collections.abc import Callable
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import tbot.research.entry_track as et
from tbot.market_calendar import ET, session_for
from tbot.storage.option_book import DIR_NAME, SCHEMA

UTC = dt.UTC
DAY = dt.date(2026, 10, 13)                      # a Tuesday; the session is 09:30-16:00 ET
EXPIRY = dt.date(2026, 10, 16)
OCC = "TSLA261016C00400000"
OCC_B = "TSLA261016C00405000"
OTHER = "TSLA261016C00410000"                    # keeps the book "recorded" when OCC is not
SOURCE = "webull_chain"
NOW = dt.datetime(2026, 10, 13, 21, 34, tzinfo=ET)   # 21:34 ET: the UTC date is the 14th
FILL = 1.04


def at(h: int, m: int, s: int = 0, *, day: dt.date = DAY) -> dt.datetime:
    """An Eastern wall-clock time as an aware datetime."""
    return dt.datetime.combine(day, dt.time(h, m, s), tzinfo=ET)


# ------------------------------------------------------------ synthetic book
def _row(occ: str, eff: dt.datetime, bid: float | None, ask: float | None, *,
         source: str = SOURCE, spot: float | None = 400.0, age: float | None = 5.0,
         measured: bool | None = True, key: str | None = None,
         quote_age: float | None = None, field_sources: str | None = None,
         day: dt.date | None = None) -> dict:
    """One recorded row, true at ``eff`` and captured ``age`` seconds later.

    ``effective_at`` of this row, per the module, is ``ingest_ts - age`` which is
    ``eff`` again; the test controls the instant the quote was true directly.
    """
    ingest = eff + dt.timedelta(seconds=age or 0.0)
    mid = None if bid is None or ask is None or ask < bid else (bid + ask) / 2.0
    row: dict = {f.name: None for f in SCHEMA}
    row.update(
        snapshot_key=key or f"{source}@{ingest.isoformat()}", occ_symbol=occ, root="TSLA",
        right=occ[-9], strike=float(occ[-8:]) / 1000.0, expiry=EXPIRY, dte=3,
        bid=bid, ask=ask, mid=mid, volume_known=False, open_interest_known=False,
        snapshot_ts=eff, ingest_ts=ingest, market_date=day or eff.astimezone(ET).date(),
        source=source, spot=spot, underlying_last=spot, underlying_realtime=True,
        data_age_s=age, age_is_measured=measured, publisher_stamped=True,
        quote_age_s=quote_age, field_sources=field_sources, recorded_at=ingest)
    return row


def _write(root: Path, rows: list[dict], *, day: dt.date = DAY,
           name: str = "book-0001-test.parquet") -> Path:
    directory = root / DIR_NAME / f"date={day.isoformat()}"
    directory.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), directory / name)
    return root


Quote = tuple[float | None, float | None] | None


def _snaps(first: dt.datetime, last: dt.datetime, quote_for: Callable[[dt.datetime], Quote], *,
           occ: str = OCC, source: str = SOURCE, spot_for: Callable[[dt.datetime], float] | None = None,
           skip: Callable[[dt.datetime], bool] = lambda t: False, age: float | None = 5.0,
           measured: bool | None = True, step_s: int = 60) -> list[dict]:
    """One snapshot every ``step_s`` seconds: the contract's quote (or none) and a
    filler contract, so the book itself is recorded whether or not OCC is in it."""
    rows: list[dict] = []
    t = first
    while t <= last:
        if not skip(t):
            spot = spot_for(t) if spot_for else 400.0
            q = quote_for(t)
            if q is not None:
                rows.append(_row(occ, t, q[0], q[1], source=source, spot=spot, age=age,
                                 measured=measured))
            rows.append(_row(OTHER, t, 2.00, 2.04, source=source, spot=spot, age=age,
                             measured=measured))
        t += dt.timedelta(seconds=step_s)
    return rows


def _walk(t0: dt.datetime) -> Callable[[dt.datetime], Quote]:
    """Bid 1.00 at ``t0`` rising a cent a minute, always a 4-cent spread."""
    def quote(t: dt.datetime) -> Quote:
        bid = round(1.00 + 0.01 * ((t - t0).total_seconds() / 60.0), 2)
        return (bid, round(bid + 0.04, 2))
    return quote


def _entry(occ: str = OCC, when: dt.datetime | None = None, price: float = FILL,
           venue: str | None = "webull") -> et.Entry:
    return et.Entry(occ_symbol=occ, opened_at=when or at(10, 0), entry_price=price, venue=venue)


def _track(root: Path, entry: et.Entry, minutes: int = 20) -> et.Track:
    result = et.run_tracks([entry], root, minutes=minutes, generated_at=NOW)
    assert len(result.results) == 1 and result.results[0].refused is None
    return result.results[0].tracks[0]


def _by_minute(track: et.Track) -> dict[int, et.MinuteRow]:
    return {r.minute: r for r in track.rows}


# =========================================================== missing minutes
def test_a_missing_minute_was_filled_forward_from_the_last_quote(tmp_path):
    """A recording gap was carried on by repeating the last quote.

    The recorder was dark from 10:10:00 to 10:14:59. Two minutes later the as-of
    quote is still inside the limit and is a value with its staleness shown; from
    10:12 it is older than 150 s and is not that minute's quote. Carrying the
    last row across the hole prints a flat premium for five minutes nobody
    recorded, which reads as "the position held its value" and is a statement
    about nothing.
    """
    t0 = at(10, 0)
    rows = _snaps(at(9, 58), at(10, 30), _walk(t0),
                  skip=lambda t: at(10, 10) <= t < at(10, 15))
    root = _write(tmp_path, rows)
    track = _track(root, _entry(when=t0))
    m = _by_minute(track)

    # Inside the limit: a value, with how old it is in a column.
    assert m[10].staleness_s == 60.0 and m[10].bid == pytest.approx(1.09)
    assert m[11].staleness_s == 120.0 and m[11].bid == pytest.approx(1.09)
    # Past it: nothing, with a reason, and no number of any kind.
    for minute in (12, 13, 14):
        row = m[minute]
        assert row.bid is None and row.ask is None and row.mid is None, minute
        assert row.bid_move_usd is None and row.bid_move_pct is None, minute
        assert row.staleness_s is None and row.quote_at is None, minute
        assert row.reason == "stale", minute
    # Recording resumes on the mark itself: staleness 0, inclusive.
    assert m[15].staleness_s == 0.0 and m[15].bid == pytest.approx(1.15)
    assert track.summary["minutes_present"] == 17
    assert track.summary["minutes_expected"] == 20


# ===================================================================== stale
def test_a_stale_quote_was_used_as_the_minutes_premium(tmp_path):
    """A quote older than the limit was read as the premium at the mark.

    One row exists, at 10:00:00, and the next arrives at 10:05:30. At minute 3
    the only as-of quote is 180 s old: the limit is 150 s, inclusive, and a
    quote past it is a different minute's price. The edge is tested on both
    sides: a row exactly 150 s before the mark is a value, 151 s is not.
    """
    t0 = at(10, 0)
    rows = [_row(OCC, t0, 1.00, 1.04), _row(OTHER, t0, 2.00, 2.04),
            _row(OCC, at(10, 5, 30), 1.20, 1.24), _row(OTHER, at(10, 5, 30), 2.00, 2.04)]
    track = _track(_write(tmp_path, rows), _entry(when=t0), minutes=5)
    m = _by_minute(track)
    assert m[2].staleness_s == 120.0 and m[2].bid == pytest.approx(1.00)
    assert m[3].bid is None and m[3].reason == "stale"
    assert m[4].bid is None and m[5].bid is None
    assert track.summary["minutes_present"] == 2              # minutes 1 and 2

    # The boundary: 150 s old is a value, 151 s is a gap.
    on = [_row(OCC, at(9, 57, 30), 1.00, 1.04), _row(OTHER, at(9, 57, 30), 2.00, 2.04)]
    off = [_row(OCC, at(9, 57, 29), 1.00, 1.04), _row(OTHER, at(9, 57, 29), 2.00, 2.04)]
    on_the_limit = _by_minute(
        _track(_write(tmp_path / "on", on), _entry(OCC, t0), minutes=1))[0]
    past_it = _by_minute(
        _track(_write(tmp_path / "off", off), _entry(OCC, t0), minutes=1))[0]
    assert on_the_limit.staleness_s == 150.0 and on_the_limit.bid == pytest.approx(1.00)
    assert past_it.bid is None and past_it.reason == "stale"

    # The same boundary at a mark AFTER the fill, where the limit itself is the
    # only thing deciding. (At minute 0 the window that picks a track's sources
    # refuses a 151 s quote on its own, so the minute-0 pair above cannot tell a
    # limit of 150 s from one of 151.) The only quote is struck after the fill;
    # mark 3 is 10:03:00. Struck 10:00:30 it is 150 s old there: a value, and
    # not one second more.
    for struck, expected in ((at(10, 0, 30), True), (at(10, 0, 29), False)):
        rows = [_row(OCC, struck, 1.00, 1.04), _row(OTHER, struck, 2.00, 2.04)]
        track = _track(_write(tmp_path / f"post-{expected}", rows), _entry(when=t0), minutes=5)
        m = _by_minute(track)
        age = (at(10, 3) - struck).total_seconds()
        assert age == (150.0 if expected else 151.0)
        assert m[2].bid is not None and m[2].staleness_s == age - 60.0
        if expected:
            assert m[3].bid == pytest.approx(1.00) and m[3].staleness_s == 150.0
            assert m[3].post_fill is True and m[3].reason is None
        else:
            assert m[3].bid is None and m[3].staleness_s is None
            assert m[3].reason == "stale"
        assert m[4].bid is None and m[4].reason == "stale"


# ===================================================================== zero
def test_an_unknown_premium_was_written_as_zero(tmp_path):
    """A NULL bid, a NaN bid and an absent minute were written as 0.00.

    Zero is a price: a bid of 0.00 is a position worth nothing, a move of -100%.
    Unknown is not that. A NULL bid is ``None`` with a reason; a real 0.0 bid is
    kept as the zero it is, and the worst move is read off the real one.
    """
    t0 = at(10, 0)

    def quote(t: dt.datetime) -> Quote:
        minute = round((t - t0).total_seconds() / 60)
        if minute == 3:
            return (None, 1.10)                      # no bid at all
        if minute == 4:
            return (float("nan"), 1.10)              # a NaN is not a bid either
        if minute == 6:
            return (0.00, 0.05)                      # a real zero bid
        return (1.00, 1.04)

    rows = _snaps(at(9, 58), at(10, 12), quote, skip=lambda t: t == at(10, 5))
    track = _track(_write(tmp_path, rows), _entry(when=t0), minutes=10)
    m = _by_minute(track)
    for minute in (3, 4):
        row = m[minute]
        assert row.bid is None and row.bid_move_usd is None and row.bid_move_pct is None
        assert row.mid is None and row.mid_move_usd is None
        assert row.reason == "no bid in the quote"
    # Minute 5 was never recorded; the as-of is the minute-4 quote, 60 s old,
    # which is itself unknown, so the minute is unknown too.
    assert m[5].bid is None
    # The real zero is a zero, and it is the worst move, not the unknown minutes.
    assert m[6].bid == 0.0
    assert m[6].bid_move_usd == pytest.approx(-104.0)
    assert track.summary["worst_bid_move"]["minute"] == 6
    assert track.summary["worst_bid_move"]["usd"] == pytest.approx(-104.0)
    # Unknown minutes are not "present" and do not count toward coverage.
    assert track.summary["minutes_present"] == 10 - 3

    # And the written record says null, not 0.
    result = et.run_tracks([_entry(when=t0)], tmp_path, minutes=10, generated_at=NOW)
    minute_records = {r["minute"]: r for r in et.result_records(result) if r["kind"] == "minute"}
    assert minute_records[3]["bid"] is None and minute_records[3]["bid_move_usd"] is None
    assert minute_records[6]["bid"] == 0.0


# ================================================================= two sources
def test_two_sources_were_blended_inside_one_track(tmp_path):
    """One track alternated between two providers' prices.

    The contract was recorded by ``webull_chain`` until 10:09 and by
    ``nasdaq_chain`` from 10:10. Two providers once disagreed about one day's
    volume by a factor of three, so a premium series that switches provider
    mid-track measures the switch. The track is split, each half is built from
    its own source's rows and snapshots alone, both are flagged, and no row of
    either carries the other's price.
    """
    t0 = at(10, 0)
    first = _snaps(at(9, 58), at(10, 9), lambda t: (1.00, 1.04), source="webull_chain")
    second = _snaps(at(10, 10), at(10, 30), lambda t: (1.30, 1.34), source="nasdaq_chain",
                    measured=False)
    track_set = et.run_tracks([_entry(when=t0)], _write(tmp_path, first + second),
                              minutes=20, generated_at=NOW).results[0].tracks
    assert [t.source for t in track_set] == ["nasdaq_chain", "webull_chain"]
    assert all(t.source_split for t in track_set)
    assert all(t.sources_seen == ("nasdaq_chain", "webull_chain") for t in track_set)
    assert sum(t.primary for t in track_set) == 1
    by_source = {t.source: t for t in track_set}
    for source, track in by_source.items():
        shown = [r for r in track.rows if r.present]
        assert shown, source
        # Never mixed: every value in a track was struck by that track's source.
        assert {r.source for r in shown} == {source}
    web, nas = by_source["webull_chain"], by_source["nasdaq_chain"]
    assert {r.bid for r in web.rows if r.present} == {1.00}
    assert {r.bid for r in nas.rows if r.present} == {1.30}
    # The minutes the other source owned are gaps, and they say why.
    assert _by_minute(nas)[5].reason == "recorded by another source (track split)"
    assert _by_minute(web)[15].reason == "recorded by another source (track split)"
    # The weakest tier of each track is its own, never a blend.
    assert web.summary["tier"] == "recorded" and nas.summary["tier"] == "recorded_delayed"
    # And so is the count of minutes a snapshot was captured in: webull wrote in
    # marks 1-10 and nasdaq in marks 11-20, one a minute each, so each track has
    # 10 of its 20 -- not the 20 that counting both sources' captures would say.
    assert web.summary["minutes_with_a_snapshot"] == 10
    assert nas.summary["minutes_with_a_snapshot"] == 10
    assert web.summary["minutes_expected"] == nas.summary["minutes_expected"] == 20


# ============================================================ naive timestamp
def test_a_naive_entry_timestamp_was_assumed_utc(tmp_path):
    """A timestamp with no offset was stamped UTC and the track ran four hours off.

    Guessing a zone is how a session ends up an hour wrong. A naive ``opened_at``
    is an error however it arrives: as an object, in a JSON entry or on the
    command line. An offset, including ``Z``, is the only thing accepted.
    """
    with pytest.raises(ValueError, match="naive"):
        et.Entry(OCC, dt.datetime(2026, 10, 13, 10, 0), FILL)
    naive = [{"occ_symbol": OCC, "opened_at": "2026-10-13T10:00:00", "entry_price": FILL}]
    with pytest.raises(ValueError, match="naive"):
        et.entries_from_json(naive)
    ok = et.entries_from_json([{"occ_symbol": OCC, "opened_at": "2026-10-13T14:00:00Z",
                                "entry_price": FILL, "quantity": 2, "venue": "webull"}])
    assert ok[0].opened_at == at(10, 0) and ok[0].quantity == 2

    entries = tmp_path / "entries.json"
    entries.write_text(json.dumps(naive))
    out = tmp_path / "out"
    code = et.main(["--entries", str(entries), "--book-dir", str(tmp_path),
                    "--out", str(out)], now=NOW)
    assert code == 2
    assert not out.exists() or not list(out.iterdir())


# ===================================================================== bid
def test_the_move_was_measured_from_the_mid_but_the_fill_was_at_the_ask(tmp_path):
    """The sellable move was read off the mid while the fill paid the ask.

    The account bought at 1.04, the ask. What it could have sold for is the bid.
    At minute 5 the quote is 1.10 x 1.22: the mid, 1.16, is $12 above the fill
    and would "reach the target"; the bid, the only thing a sell crosses to, is
    $6 above it and has not. The sellable figure is bid-based, the mid-based one
    is printed beside it, and the first touch of a threshold reads the bid.
    """
    t0 = at(10, 0)

    def quote(t: dt.datetime) -> Quote:
        return (1.10, 1.22) if round((t - t0).total_seconds() / 60) == 5 else (1.00, 1.04)

    rows = _snaps(at(9, 58), at(10, 12), quote)
    track = _track(_write(tmp_path, rows), _entry(when=t0, price=1.04), minutes=10)
    m = _by_minute(track)
    # Right at the fill the bid is under what was paid: the spread was crossed.
    assert m[0].bid_move_usd == pytest.approx(-4.0) and m[0].mid_move_usd == pytest.approx(-2.0)
    assert m[5].bid_move_usd == pytest.approx(6.0)
    assert m[5].mid_move_usd == pytest.approx(12.0)
    assert m[5].bid_move_pct == pytest.approx(6.0 / 104.0 * 100.0)
    assert m[5].mid_move_pct == pytest.approx(12.0 / 104.0 * 100.0)
    s = track.summary
    assert s["peak_bid_move"] == {"minute": 5, "usd": pytest.approx(6.0),
                                  "pct": pytest.approx(5.769, abs=1e-3)}
    for threshold in ("8", "12", "25"):
        assert s["touch"][threshold]["first_minute"] is None, threshold
        assert s["touch"][threshold]["could_have_sold"] is False, threshold


# ================================================================== the close
def test_the_track_ran_past_the_end_of_the_session_and_invented_minutes(tmp_path):
    """An entry at 15:30 got sixty minutes, thirty of them after the market closed.

    The track ends where the session does: the last mark is 15:59, minute 29,
    and minutes at or after 16:00 do not exist. They are not gaps, which would
    deflate coverage, and they are not carried forward, which would invent them.
    The close comes from the exchange calendar, so a 13:00 early close ends the
    track at 13:00 -- a hard-coded 16:00 is wrong on the two days a year it
    matters most.
    """
    t0 = at(15, 30)
    rows = _snaps(at(15, 28), at(15, 59, 30), _walk(t0))
    track = _track(_write(tmp_path, rows), _entry(when=t0), minutes=60)
    assert max(r.minute for r in track.rows) == 29
    assert len(track.rows) == 30
    assert all(r.at < at(16, 0) for r in track.rows)
    s = track.summary
    assert s["minutes_expected"] == 29 and s["minutes_present"] == 29
    assert s["coverage"] == 1.0
    assert s["clipped_at_close"] is True and s["minutes_after_close"] == 31
    assert s["bid_move_at"]["15"]["usd"] is not None
    assert s["bid_move_at"]["30"] == {"usd": None, "pct": None,
                                      "reason": "after the session close"}
    assert s["bid_move_at"]["60"]["reason"] == "after the session close"

    # An early close: 2026-11-27 closes at 13:00, from the calendar and not a list.
    half = dt.date(2026, 11, 27)
    assert session_for(half).close.astimezone(ET).hour == 13
    t1 = at(12, 30, day=half)
    rows = _snaps(at(12, 28, day=half), at(12, 59, 30, day=half), _walk(t1))
    track = _track(_write(tmp_path / "half", rows, day=half), _entry(when=t1), minutes=60)
    assert max(r.minute for r in track.rows) == 29
    assert track.summary["coverage"] == 1.0
    assert all(r.at < at(13, 0, day=half) for r in track.rows)


# ============================================================== look-behind
def test_the_peak_was_taken_from_a_minute_before_the_entry(tmp_path):
    """A quote struck before the fill was counted as the best the position did.

    The fill is at 10:00:30. The latest quote at that instant was struck at
    10:00:00 and was a spike (bid 2.00, +$96 on the fill): it is the entry mark
    and it is printed, flagged as struck before the fill. It says nothing about
    what happened after the fill, so it cannot be the peak and cannot be a first
    touch. The track starts at the fill: there is no minute -1.
    """
    t0 = at(10, 0, 30)
    after = {1: 1.02, 2: 1.01, 3: 1.03, 4: 1.02, 5: 1.00, 6: 1.01, 7: 1.00, 8: 1.02}

    def quote(t: dt.datetime) -> Quote:
        if t == at(10, 0):
            return (2.00, 2.04)                      # struck 30 s before the fill
        if t < at(10, 0):
            return (1.50 if t < at(9, 59) else 1.00, 1.54)
        minute = round((t - at(10, 0)).total_seconds() / 60)
        bid = after.get(minute, 1.00)
        return (bid, round(bid + 0.04, 2))

    rows = _snaps(at(9, 55), at(10, 12), quote)
    track = _track(_write(tmp_path, rows), _entry(when=t0, price=1.04), minutes=8)
    assert min(r.minute for r in track.rows) == 0
    assert all(r.at >= t0 for r in track.rows)
    m = _by_minute(track)
    assert m[0].quote_at == at(10, 0) and m[0].post_fill is False
    assert m[0].bid == pytest.approx(2.00)           # shown, flagged, not counted
    s = track.summary
    assert s["entry_mark"]["bid_move_usd"] == pytest.approx(96.0)
    assert s["entry_mark"]["post_fill"] is False
    assert s["peak_bid_move"]["usd"] == pytest.approx(-1.0)    # the 1.03 at minute 3
    assert s["peak_bid_move"]["minute"] == 3
    assert s["touch"]["8"]["first_minute"] is None
    assert s["touch"]["12"]["could_have_sold"] is False
    assert s["touch"]["25"]["first_minute"] is None


# ========================================================= the trading path
def _importers(tree: Path, *, skip_dir: str = "research") -> list[str]:
    """Modules under ``tree`` (outside ``skip_dir``) that import or name the module."""
    found: list[str] = []
    for path in sorted(tree.rglob("*.py")):
        rel = path.relative_to(tree)
        if rel.parts and rel.parts[0] == skip_dir:
            continue
        tree_ast = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree_ast):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                names = [base, *(f"{base}.{a.name}" for a in node.names)]
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                names = [node.value]            # importlib.import_module("...") and friends
            if any(n.endswith("entry_track") or "research.entry_track" in n for n in names):
                found.append(str(rel))
                break
    return found


def test_nothing_in_the_trading_path_imports_the_entry_track(tmp_path):
    """A research view that the loop can import is a second path into the loop.

    Nothing under ``src/tbot`` outside ``research/`` may import it, name it in a
    string handed to ``importlib``, or import it from the package. The guard
    proves itself on a planted offender so it cannot pass by looking at nothing.
    """
    src = Path(__file__).resolve().parent.parent / "src" / "tbot"
    assert (src / "research" / "entry_track.py").is_file()
    assert _importers(src) == []

    planted = tmp_path / "tbot"
    (planted / "research").mkdir(parents=True)
    (planted / "research" / "fine.py").write_text("from tbot.research import entry_track\n")
    for i, body in enumerate((
            "from tbot.research import entry_track\n",
            "import tbot.research.entry_track\n",
            "from tbot.research.entry_track import main\n",
            "import importlib; importlib.import_module('tbot.research.entry_track')\n")):
        (planted / f"engine_{i}.py").write_text(body)
    (planted / "innocent.py").write_text("import tbot.shadow_learning.research.lab\n")
    assert sorted(_importers(planted)) == [f"engine_{i}.py" for i in range(4)]


# ============================================================ other mistakes
def test_a_gap_was_filed_under_the_wrong_reason(tmp_path):
    """Three different holes were all reported as "no data".

    They mean different things to the person reading: nothing had been recorded
    yet; the recorder went dark; the book was recorded and the contract was not
    in it. Each is a separate session here so the book's own clock is the only
    thing that differs.
    """
    t0 = at(10, 0)
    # (a) the first snapshot of the session arrives at 10:03
    d_a = dt.date(2026, 10, 9)
    assert session_for(d_a) is not None and session_for(dt.date(2026, 10, 12)) is not None
    a0 = at(10, 0, day=d_a)
    root = _write(tmp_path, _snaps(at(10, 3, day=d_a), at(10, 30, day=d_a), _walk(a0)), day=d_a)
    m = _by_minute(_track(root, _entry(when=a0), minutes=5))
    assert [m[k].reason for k in (0, 1, 2)] == ["no snapshot"] * 3
    assert m[3].bid is not None

    # (b) the recorder is dark from 10:00:30 to 10:07:59: the book's own latest
    # snapshot is old, so the contract's as-of is old with it
    d_b = dt.date(2026, 10, 12)
    b0 = at(10, 0, day=d_b)
    rows = _snaps(at(9, 58, day=d_b), at(10, 30, day=d_b), _walk(b0),
                  skip=lambda t: at(10, 1, day=d_b) <= t < at(10, 8, day=d_b))
    m = _by_minute(_track(_write(tmp_path / "b", rows, day=d_b), _entry(when=b0), minutes=8))
    assert m[2].bid is not None and m[2].staleness_s == 120.0      # still inside the limit
    assert [m[k].reason for k in (3, 4, 5, 6, 7)] == ["stale"] * 5
    assert m[8].bid is not None and m[8].staleness_s == 0.0

    # (c) the book is recorded every minute and the contract left the band
    def quote(t: dt.datetime) -> Quote:
        return (1.00, 1.04) if t <= t0 else None

    rows = _snaps(at(9, 58), at(10, 30), quote)
    m = _by_minute(_track(_write(tmp_path / "c", rows), _entry(when=t0), minutes=8))
    assert m[2].bid is not None                                     # 120 s old, inside
    assert [m[k].reason for k in (3, 4, 5, 6, 7, 8)] == ["contract not in band"] * 6


def test_a_first_touch_across_a_gap_was_called_a_fact(tmp_path):
    """"Could have sold at +$12" was answered True or False with minutes missing.

    Refusing to conclude is a valid outcome. The first minute the bid is *seen*
    at the threshold is an upper bound on when it first got there if minutes
    before it are missing; "never reached" is only a finding when every minute
    was seen. Four contracts, four answers: yes, unknown, no, unknown.
    """
    t0 = at(10, 0)
    occs = {n: f"TSLA261016C004{n:02d}000" for n in (10, 11, 12, 13)}

    def rising(t: dt.datetime) -> Quote:      # +$12 on the fill by minute 7
        minute = round((t - t0).total_seconds() / 60)
        bid = 1.00 if minute < 7 else 1.16
        return (bid, round(bid + 0.04, 2))

    def flat(t: dt.datetime) -> Quote:
        return (1.00, 1.04)

    rows = (_snaps(at(9, 58), at(10, 20), rising, occ=occs[10])
            + _snaps(at(9, 58), at(10, 20), rising, occ=occs[11],
                     skip=lambda t: at(10, 2) <= t <= at(10, 5))
            + _snaps(at(9, 58), at(10, 20), flat, occ=occs[12])
            + _snaps(at(9, 58), at(10, 20), flat, occ=occs[13],
                     skip=lambda t: at(10, 8) <= t <= at(10, 11)))
    # The helper adds the filler contract to every snapshot of every call; the
    # book holds one row per (snapshot, contract), as the recorder writes it.
    seen: set[tuple[str, str]] = set()
    unique = []
    for r in rows:
        k = (r["snapshot_key"], r["occ_symbol"])
        if k not in seen:
            seen.add(k)
            unique.append(r)
    root = _write(tmp_path, unique)
    got = {n: _track(root, _entry(occs[n], t0), minutes=15).summary for n in occs}

    yes = got[10]["touch"]["12"]
    assert yes == {"first_minute": 7, "touched": True, "prefix_complete": True,
                   "could_have_sold": True}
    # Seen at minute 7, but minutes 3-5 never were: the touch is real, the "first"
    # and the verdict are not claimed. `touched` says what was SEEN regardless of
    # the minutes before it, so the seen touch is not reported as no touch.
    maybe = got[11]["touch"]["12"]
    assert maybe["first_minute"] == 7 and maybe["prefix_complete"] is False
    assert maybe["could_have_sold"] is None and maybe["touched"] is True
    assert got[12]["touch"]["12"] == {"first_minute": None, "touched": False,
                                      "prefix_complete": None, "could_have_sold": False}
    unknown = got[13]["touch"]["12"]
    assert unknown["first_minute"] is None and unknown["could_have_sold"] is None
    assert unknown["touched"] is False        # not SEEN at any mark; the verdict stays None
    # The flat fields a reader of the JSONL looks for carry the same answers.
    assert [got[n]["could_have_sold_at_12"] for n in (10, 11, 12, 13)] == [
        True, None, False, None]
    assert [got[n]["touched_at_12"] for n in (10, 11, 12, 13)] == [True, True, False, False]
    # And at the other thresholds the same contract (rising to +$12) did not reach +$25.
    assert got[10]["touch"]["25"]["touched"] is False
    assert got[10]["touch"]["8"]["touched"] is True


def test_a_quote_with_no_age_was_placed_at_capture_time(tmp_path):
    """A row that cannot say when it was true was placed at when it arrived.

    On a delayed book that is fifteen minutes of lookahead in the optimistic
    direction. A row with neither its own stamp nor the book's age cannot be put
    on a clock, so it is counted and left out, not placed at capture time.
    """
    t0 = at(10, 0)
    undated = _snaps(at(9, 58), at(10, 12), lambda t: (1.30, 1.34), age=None)
    dated = _snaps(at(9, 58), at(9, 59), lambda t: (1.00, 1.04))
    root = _write(tmp_path, dated + undated)
    result = et.run_tracks([_entry(when=t0)], root, minutes=5, generated_at=NOW)
    rows_out = result.results[0].tracks[0].rows
    m = {r.minute: r for r in rows_out}
    # The dated rows (09:58, 09:59) serve minutes 0 and 1 inside the limit (60 s
    # and 120 s old), and nothing the undated rows said is anywhere in the track.
    assert m[0].bid == pytest.approx(1.00) and m[1].bid == pytest.approx(1.00)
    assert all(r.bid != pytest.approx(1.30) for r in rows_out if r.bid is not None)
    assert all(m[k].bid is None for k in (2, 3, 4, 5))
    assert result.books[0].rows_undated > 0


def test_a_delayed_row_was_placed_when_it_was_captured_not_when_it_was_true(tmp_path):
    """A 900-second-old book was read as the premium at the instant it arrived.

    The row captured at 10:15:00 on a book declared 900 s old was true at
    10:00:00. Read at capture time it is the 10:15 premium and the whole track
    is fifteen minutes in the future; read at the instant it was true it is the
    entry mark, tiered ``recorded_delayed`` because its age was declared, not
    measured.
    """
    t0 = at(10, 0)
    rows = [_row(OCC, at(10, 0), 1.00, 1.04, source="nasdaq_chain", age=900.0, measured=False),
            _row(OTHER, at(10, 0), 2.00, 2.04, source="nasdaq_chain", age=900.0, measured=False),
            _row(OCC, at(10, 1), 1.01, 1.05, source="nasdaq_chain", age=900.0, measured=False),
            _row(OTHER, at(10, 1), 2.00, 2.04, source="nasdaq_chain", age=900.0, measured=False)]
    track = _track(_write(tmp_path, rows), _entry(when=t0), minutes=1)
    m = _by_minute(track)
    assert m[0].quote_at == t0 and m[0].staleness_s == 0.0 and m[0].bid == pytest.approx(1.00)
    assert m[1].quote_at == at(10, 1) and m[1].bid == pytest.approx(1.01)
    assert m[0].tier == "recorded_delayed" and track.summary["tier"] == "recorded_delayed"


def test_a_snapshot_mixing_two_sources_was_used(tmp_path):
    """One snapshot key carrying two providers' rows was used as if it were one.

    Never mix sources inside one snapshot. The whole snapshot is refused, counted,
    and its minute is a gap -- not resolved by picking whichever row came first.
    """
    t0 = at(10, 0)
    key = f"mixed@{t0.isoformat()}"
    rows = [_row(OCC, t0, 1.00, 1.04, key=key, source="webull_chain"),
            _row(OTHER, t0, 2.00, 2.04, key=key, source="nasdaq_chain")]
    result = et.run_tracks([_entry(when=t0)], _write(tmp_path, rows), minutes=1,
                          generated_at=NOW)
    row = result.results[0].tracks[0].rows[0]
    assert row.bid is None
    assert result.books[0].snapshots_mixed == 1
    assert result.books[0].rows_dropped_mixed == 1


def test_a_bid_from_one_source_and_an_ask_from_another_was_one_price(tmp_path):
    """A quote overlaid field by field was read as a single provider's price.

    ``field_sources`` says which rows' bid and ask came from a second source. Both
    from the same one: the row is that source's. Only one side, or two different
    ones: the pair was never quoted by anybody and is a gap.
    """
    t0 = at(10, 0)
    whole = [_row(OCC, t0, 1.00, 1.04, source="nasdaq_chain", age=20.0, measured=False,
                  quote_age=20.0, field_sources="ask=webull_chain;bid=webull_chain"),
             _row(OTHER, t0, 2.00, 2.04, source="nasdaq_chain", age=20.0, measured=False)]
    for r in whole:                       # the BOOK says 900 s; the venue's own stamp says 20
        r["data_age_s"] = 900.0
    track = _track(_write(tmp_path / "whole", whole), _entry(when=t0), minutes=1)
    row = _by_minute(track)[0]
    assert row.source == "webull_chain" and row.age_basis == "row_stamp"
    assert row.bid == pytest.approx(1.00) and row.staleness_s == 0.0
    assert row.tier == "recorded"

    half = [_row(OCC, t0, 1.00, 1.04, source="nasdaq_chain", age=5.0, measured=False,
                 field_sources="bid=webull_chain"),
            _row(OTHER, t0, 2.00, 2.04, source="nasdaq_chain", age=5.0, measured=False)]
    row = _by_minute(_track(_write(tmp_path / "half", half), _entry(when=t0), minutes=1))[0]
    assert row.bid is None and row.reason == "bid and ask come from different sources"

    # The venue's stamp is the price's age when the bid and ask are among the
    # fields it overlaid, even with a greek beside them; when only a greek was
    # overlaid it is the greek's age and says nothing about the nasdaq price,
    # whose own age (here 900 s) is the one that counts.
    for fields, expected in (("ask=webull_chain;bid=webull_chain;delta=webull_chain", True),
                             ("delta=webull_chain", False)):
        rows = [_row(OCC, t0, 1.00, 1.04, source="nasdaq_chain", age=20.0, measured=False,
                     quote_age=20.0, field_sources=fields),
                _row(OTHER, t0, 2.00, 2.04, source="nasdaq_chain", age=20.0, measured=False)]
        for r in rows:
            r["data_age_s"] = 900.0
        root = _write(tmp_path / f"fields-{expected}", rows)
        row = _by_minute(_track(root, _entry(when=t0), minutes=1))[0]
        assert (row.bid is not None) is expected, fields
        if expected:
            assert row.age_basis == "row_stamp" and row.source == "webull_chain"
        else:
            assert row.reason == "stale"


def test_an_unknown_underlying_move_was_written_as_zero(tmp_path):
    """A minute with no spot got a move of 0 bp from the entry.

    The underlying's move is the book's spot at the mark against the book's spot
    at the entry, from the same source and no older than the limit. A minute
    where the spot is unknown has no move; zero is a measurement.
    """
    t0 = at(10, 0)

    def spot(t: dt.datetime) -> float:
        return 400.0 if t < at(10, 5) else 404.0

    rows = _snaps(at(9, 58), at(10, 12), _walk(t0), spot_for=spot,
                  skip=lambda t: at(10, 7) <= t <= at(10, 9))
    track = _track(_write(tmp_path, rows), _entry(when=t0), minutes=10)
    m = _by_minute(track)
    assert m[0].underlying_move_bps == pytest.approx(0.0)
    assert m[4].underlying_move_bps == pytest.approx(0.0)
    assert m[5].underlying_move_bps == pytest.approx(100.0)          # 404 / 400 - 1
    assert m[5].underlying == pytest.approx(404.0)
    # No snapshot within the limit at 10:09 (last 10:06, 180 s): unknown.
    assert m[9].underlying is None and m[9].underlying_move_bps is None
    assert m[9].underlying_reason is not None
    # And it is not carried forward: 10:10 has its own snapshot again.
    assert m[10].underlying == pytest.approx(404.0)


def test_an_entry_outside_the_session_was_given_a_track(tmp_path):
    """An after-hours or weekend fill was tracked against minutes that do not exist.

    The result is a refusal that says why, with no rows. 21:34 ET is the instant
    the UTC date is already tomorrow; it is not a session at all.
    """
    cases = {
        "after the close": at(21, 34),
        "before the open": at(8, 0),
        "weekend": dt.datetime(2026, 10, 10, 11, 0, tzinfo=ET),
    }
    for label, when in cases.items():
        result = et.run_tracks([_entry(when=when)], tmp_path, minutes=5, generated_at=NOW)
        res = result.results[0]
        assert res.refused and res.tracks == (), label
    assert et.run_tracks([_entry(when=at(21, 34))], tmp_path, minutes=5,
                         generated_at=NOW).results[0].refused == \
        "opened outside the regular session"


# ================================================================== ledger
def _ledger(path: Path) -> Path:
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE option_contract (contract_id INTEGER PRIMARY KEY, occ_symbol TEXT);
        CREATE TABLE fill (fill_id INTEGER PRIMARY KEY, order_id TEXT, contract_id INTEGER,
                           qty INTEGER, price REAL, fees REAL, filled_at TEXT, venue TEXT);
        CREATE TABLE order_events (event_id INTEGER PRIMARY KEY, order_id TEXT,
                                   payload_json TEXT);
    """)
    conn.execute("INSERT INTO option_contract VALUES (1, ?)", (OCC,))

    def fill(order: str, qty: int, price: float, when: dt.datetime) -> None:
        conn.execute("INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, venue)"
                     " VALUES (?,1,?,?,0.0,?,?)", (order, qty, price, when.isoformat(), "webull"))
        conn.execute("INSERT INTO order_events (order_id, payload_json) VALUES (?,?)",
                     (order, json.dumps({"meta": {}})))

    fill("o1", 3, 1.04, at(10, 0))             # one order, three contracts
    fill("o2", -3, 1.20, at(10, 30))
    fill("o3", 1, 1.10, at(11, 0))
    fill("o4", -1, 1.05, at(11, 20))
    conn.commit()
    conn.close()
    return path


def test_the_ledger_trips_were_read_through_the_roundtrip_reader(tmp_path):
    """Entries from the ledger came from a second pairing of fills.

    The ledger has one reader, ``read_round_trips``, and its FIFO pairing is the
    repository's. A three-contract order is three round trips with one opening:
    one entry of quantity three, not three tracks of one. An unreadable ledger is
    an error, not "no trades".
    """
    path = _ledger(tmp_path / "ledger.sqlite3")
    entries, notes = et.entries_from_ledger(path)
    assert [(e.occ_symbol, e.quantity, e.entry_price, e.venue) for e in entries] == [
        (OCC, 3, 1.04, "webull"), (OCC, 1, 1.10, "webull")]
    assert entries[0].opened_at == at(10, 0)
    assert entries[0].venue_tier == "recorded"
    assert "4 closed round trip(s)" in notes[0]

    # Read-only: the file is byte-for-byte what it was.
    before = path.read_bytes()
    et.entries_from_ledger(path)
    assert path.read_bytes() == before

    empty = tmp_path / "not_a_ledger.sqlite3"
    sqlite3.connect(empty).close()
    with pytest.raises(et.LedgerUnreadable):
        et.entries_from_ledger(empty)

    # The CLI picks the ledger by its header, whatever it is called.
    root = _write(tmp_path / "book", _snaps(at(9, 58), at(10, 35), _walk(at(10, 0))))
    out = tmp_path / "out"
    assert et.main(["--entries", str(path), "--book-dir", str(root), "--out", str(out),
                    "--minutes", "10"], now=NOW) == 0
    header = json.loads(next(out.glob("*.jsonl")).read_text().splitlines()[0])
    assert header["entries_source"] == "ledger" and header["entries"] == 2


# ================================================================== output
def test_every_row_says_its_tier_its_source_and_that_it_is_not_a_fill(tmp_path, capsys):
    """A number left a file with nothing to say what kind of number it was.

    One JSONL per run and a plain-text table. Every entry and minute record
    carries ``tier``, ``source`` and ``not_a_live_fill``; the table says it in
    its own words. A re-run of the same inputs replaces its own files and writes
    the same bytes, and no file names the machine's user or directory.
    """
    t0 = at(10, 0)
    rows = _snaps(at(9, 58), at(10, 30), _walk(t0), skip=lambda t: at(10, 4) <= t <= at(10, 8))
    root = _write(tmp_path / "book", rows)
    entries = tmp_path / "entries.json"
    entries.write_text(json.dumps([{"occ_symbol": OCC, "opened_at": t0.isoformat(),
                                    "entry_price": FILL, "venue": "webull"}]))
    out = tmp_path / "out"
    argv = ["--entries", str(entries), "--book-dir", str(root), "--out", str(out),
            "--minutes", "15"]
    assert et.main(argv, now=NOW) == 0
    stdout = capsys.readouterr().out
    assert "NOT LIVE FILLS" in stdout and OCC in stdout
    jsonl, = out.glob("*.jsonl")
    txt, = out.glob("*.txt")
    first = (jsonl.read_bytes(), txt.read_bytes())
    records = [json.loads(line) for line in jsonl.read_text().splitlines()]
    assert records[0]["kind"] == "run" and records[0]["not_a_live_fill"] is True
    minute_records = [r for r in records if r["kind"] == "minute"]
    entry_records = [r for r in records if r["kind"] == "entry"]
    assert len(entry_records) == 1 and len(minute_records) == 16
    for rec in [*entry_records, *minute_records]:
        assert rec["not_a_live_fill"] is True
        assert "tier" in rec and "source" in rec
    gap = next(r for r in minute_records if r["bid"] is None)
    assert gap["gap"] == "stale" and gap["bid_move_usd"] is None
    assert entry_records[0]["tier"] == "recorded" and entry_records[0]["source"] == SOURCE
    assert "NOT LIVE FILLS" in txt.read_text() and "GAP" in txt.read_text()
    for blob in (jsonl.read_text(), txt.read_text()):
        assert str(tmp_path) not in blob
        assert "/Users/" not in blob

    # Idempotent: same inputs, same names, same bytes.
    assert et.main(argv, now=NOW) == 0
    capsys.readouterr()
    assert sorted(p.name for p in out.iterdir()) == sorted([jsonl.name, txt.name])
    assert (jsonl.read_bytes(), txt.read_bytes()) == first


def test_the_price_tier_vocabulary_matches_the_replay():
    """The two tier names were restated here so this module imports no replay
    machinery. They must stay the same strings, or a reader joining this output
    to the replay's would find two vocabularies."""
    from tbot.research import option_book_replay as obr

    assert et.REALTIME_RECORDED == obr.REALTIME_RECORDED
    assert et.RECORDED_DELAYED == obr.RECORDED_DELAYED


def test_a_missing_book_was_reported_as_a_book_with_no_gaps(tmp_path, capsys):
    """A wrong ``--book-dir`` produced tracks of nothing but gaps, exit 0.

    A directory with no ``option_book/`` is an error. A date the book has no
    partition for is a track of "no snapshot" gaps, and the run header says the
    date had no files.
    """
    entries = tmp_path / "entries.json"
    entries.write_text(json.dumps([{"occ_symbol": OCC, "opened_at": at(10, 0).isoformat(),
                                    "entry_price": FILL}]))
    code = et.main(["--entries", str(entries), "--book-dir", str(tmp_path / "nowhere"),
                    "--out", str(tmp_path / "out")], now=NOW)
    assert code == 2
    assert "option_book" in capsys.readouterr().err

    (tmp_path / "book" / DIR_NAME).mkdir(parents=True)
    result = et.run_tracks(et.entries_from_json(json.loads(entries.read_text())),
                           tmp_path / "book", minutes=3, generated_at=NOW)
    track = result.results[0].tracks[0]
    assert track.source is None
    assert {r.reason for r in track.rows} == {"no snapshot"}
    assert result.books[0].files == 0


def test_the_entry_track_was_built_tested_and_never_called():
    """A research tool with tests and no caller is not a feature.

    ``python -m tbot.research.entry_track`` is its entry point and
    ``scripts/entry_track.py`` is the operator's, and it is the second one the
    repository's dead-symbol guard counts: a ``__main__`` block inside the module
    is not a caller it can see. This fails the build if the wrapper stops
    importing and calling ``main``.
    """
    script = Path(__file__).resolve().parent.parent / "scripts" / "entry_track.py"
    tree = ast.parse(script.read_text(encoding="utf-8"))
    imported = any(isinstance(n, ast.ImportFrom) and n.module == "tbot.research.entry_track"
                   and any(a.name == "main" for a in n.names) for n in ast.walk(tree))
    called = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "main"
                 for n in ast.walk(tree))
    assert imported and called


def test_the_book_dir_may_be_the_option_book_directory_itself(tmp_path):
    """``--book-dir`` named ``option_book`` itself found no book.

    The config's ``parquet_dir`` is the directory that *holds* ``option_book/``;
    an operator pointing at ``option_book`` instead has the right data and the
    wrong level. Both resolve to the same root, and neither guesses.
    """
    book = tmp_path / "parquet"
    (book / DIR_NAME).mkdir(parents=True)
    assert et._book_root(book) == book
    assert et._book_root(book / DIR_NAME) == book
    with pytest.raises(ValueError, match="option_book"):
        et._book_root(tmp_path)


# ====================================================== the fix round (verifier)
def test_a_checkpoint_was_read_from_the_wrong_minute_or_written_as_zero(tmp_path):
    """@15, @30 and @60 are what the operator reads, and nothing asserted a value.

    The bid rises a cent a minute from 1.00 at the fill, so every minute has its
    own number and a reader one minute off is wrong by a dollar. Minute 30 sits
    inside a recording hole, where the answer is "unknown, and why", never 0.0:
    zero is a position worth nothing.
    """
    t0 = at(10, 0)
    rows = _snaps(at(9, 58), at(11, 5), _walk(t0), skip=lambda t: at(10, 28) <= t <= at(10, 32))
    root = _write(tmp_path, rows)
    track = _track(root, _entry(when=t0), minutes=60)
    s, m = track.summary, _by_minute(track)
    assert m[15].bid == pytest.approx(1.15) and m[60].bid == pytest.approx(1.60)

    at15, at30, at60 = (s["bid_move_at"][k] for k in ("15", "30", "60"))
    assert at15["usd"] == pytest.approx(11.0)                   # (1.15 - 1.04) x 100
    assert at15["pct"] == pytest.approx(11.0 / 104.0 * 100.0) and at15["reason"] is None
    assert at30 == {"usd": None, "pct": None, "reason": "stale"}
    assert at60["usd"] == pytest.approx(56.0)                   # (1.60 - 1.04) x 100
    assert at60["pct"] == pytest.approx(56.0 / 104.0 * 100.0)
    # Each is the mark's own row, not a neighbour's.
    assert at15["usd"] == m[15].bid_move_usd and at60["usd"] == m[60].bid_move_usd
    assert m[30].bid is None and m[30].bid_move_usd is None

    # A window shorter than the checkpoint says so, rather than reading a row.
    short = _track(root, _entry(when=t0), minutes=20).summary["bid_move_at"]
    assert short["15"]["usd"] == pytest.approx(11.0)
    assert short["30"] == {"usd": None, "pct": None, "reason": "beyond the requested window"}
    assert short["60"] == {"usd": None, "pct": None, "reason": "beyond the requested window"}


def test_a_quote_struck_before_the_fill_counted_as_a_minute_observed_after_it(tmp_path):
    """A mark served by a pre-fill quote was counted toward "every minute seen".

    The fill is 10:00:30 and the recorder wrote nothing between 10:00:00 and
    10:02:45. Marks 1 and 2 (10:01:30, 10:02:30) are inside the as-of limit and
    carry the 10:00:00 quote, which says nothing about what happened after the
    fill. They are *present* and they are not *observed*, so a bid that never
    reached +$12 over the rest of the hour is "unknown", not "no".
    """
    t0 = at(10, 0, 30)
    rows = [_row(OCC, at(10, 0), 1.00, 1.04), _row(OTHER, at(10, 0), 2.00, 2.04)]
    rows += _snaps(at(10, 2, 45), at(10, 12), lambda t: (1.00, 1.04))
    track = _track(_write(tmp_path, rows), _entry(when=t0), minutes=8)
    m, s = _by_minute(track), track.summary
    assert [m[k].post_fill for k in (0, 1, 2, 3, 4)] == [False, False, False, True, True]
    assert m[1].bid is not None and m[2].bid is not None        # present: inside the limit
    assert m[2].staleness_s == 150.0                            # the limit, inclusive
    assert s["minutes_present"] == 8
    assert s["minutes_observed_after_fill"] == 6                # not 8
    for threshold in ("8", "12", "25"):
        assert s["touch"][threshold]["touched"] is False
        assert s["touch"][threshold]["could_have_sold"] is None, threshold


def test_the_ledger_connection_could_write(tmp_path, monkeypatch):
    """"Read-only" was asserted by comparing bytes, which a writable connection passes.

    A connection opened ``mode=rw`` that never writes leaves the file unchanged
    too. What matters is that the connection the reader is handed cannot write
    the ledger it is measuring, so the reader is probed with a write.
    """
    path = _ledger(tmp_path / "ledger.sqlite3")
    real = et.read_round_trips
    probed: list[bool] = []

    def probe(conn):
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("CREATE TABLE written_by_the_study (x)")
        probed.append(True)
        return real(conn)

    monkeypatch.setattr(et, "read_round_trips", probe)
    entries, _notes = et.entries_from_ledger(path)
    assert probed == [True] and len(entries) == 2
    check = sqlite3.connect(path)
    try:
        names = {r[0] for r in check.execute("SELECT name FROM sqlite_master")}
    finally:
        check.close()
    assert "written_by_the_study" not in names


def test_the_market_date_was_taken_from_the_utc_date(tmp_path):
    """A Friday-evening fill was filed under Saturday.

    At 21:34 Eastern on Friday 9 October the UTC date is already the 10th. The
    market's date is Eastern: the session of the 9th existed and the fill is
    outside it, which is a different refusal from "the market was closed".
    """
    friday_evening = dt.datetime(2026, 10, 9, 21, 34, tzinfo=ET)
    assert friday_evening.astimezone(UTC).date() == dt.date(2026, 10, 10)
    result = et.run_tracks([_entry(when=friday_evening)], tmp_path, minutes=5, generated_at=NOW)
    res = result.results[0]
    assert res.day == dt.date(2026, 10, 9)
    assert res.refused == "opened outside the regular session"
    record = next(r for r in et.result_records(result) if r["kind"] == "entry")
    assert record["market_date"] == "2026-10-09"


def test_a_crossed_quote_was_priced_as_a_sellable_bid(tmp_path):
    """A bid above the ask was taken as what the position could be sold for.

    131 rows of the recorded book are crossed. A crossed quote does not say which
    side is wrong, so neither is a price: the minute is a gap, labelled, and the
    +$16 "bid" is neither the peak nor a touch.
    """
    t0 = at(10, 0)

    def quote(t: dt.datetime) -> Quote:
        return (1.20, 1.05) if round((t - t0).total_seconds() / 60) == 3 else (1.00, 1.04)

    track = _track(_write(tmp_path, _snaps(at(9, 58), at(10, 12), quote)),
                   _entry(when=t0), minutes=8)
    row, s = _by_minute(track)[3], track.summary
    assert row.reason == "crossed quote"
    assert row.bid is None and row.ask is None and row.mid is None
    assert row.bid_move_usd is None and row.mid_move_usd is None
    assert s["minutes_present"] == 7 and s["minutes_expected"] == 8
    assert s["peak_bid_move"]["usd"] == pytest.approx(-4.0)
    assert s["touch"]["12"]["touched"] is False
    assert s["touch"]["12"]["could_have_sold"] is None         # a minute is unknown


def test_the_primary_track_was_the_first_not_the_best_covered(tmp_path):
    """``primary`` followed the order of the sources, not the minutes each covered.

    Two sources record the contract in one window. The primary is the one with
    the most minutes present, whichever sorts first, and a tie goes to the
    smaller name. Both orders are exercised so neither "first" nor "last" passes.
    """
    t0 = at(10, 0)
    for label, a_until, z_from, winner, present in (
            ("late source covers more", at(10, 4), at(10, 5), "zeta_chain", (6, 16)),
            ("early source covers more", at(10, 15), at(10, 16), "alpha_chain", (17, 5))):
        rows = (_snaps(at(9, 58), a_until, lambda t: (1.00, 1.04), source="alpha_chain")
                + _snaps(z_from, at(10, 20), lambda t: (1.30, 1.34), source="zeta_chain"))
        tracks = et.run_tracks([_entry(when=t0)], _write(tmp_path / label, rows), minutes=20,
                               generated_at=NOW).results[0].tracks
        by_source = {t.source: t for t in tracks}
        assert sorted(by_source) == ["alpha_chain", "zeta_chain"], label
        assert [by_source[s].summary["minutes_present"] for s in ("alpha_chain", "zeta_chain")] \
            == list(present), label
        assert {s: t.primary for s, t in by_source.items()} == {
            "alpha_chain": winner == "alpha_chain", "zeta_chain": winner == "zeta_chain"}, label


def test_duplicate_entries_lost_their_quantity(tmp_path):
    """Two lines for one fill became one entry of quantity one.

    The same contract, instant and price listed twice is one opening of the
    summed size, and the venue is whichever of the lines named one.
    """
    when = at(10, 0).isoformat()
    base = {"occ_symbol": OCC, "opened_at": when, "entry_price": FILL}
    entries = et.entries_from_json([
        {**base, "quantity": 2},
        {**base, "quantity": 3, "venue": "webull"},
        {**base, "entry_price": 1.10},
    ])
    result = et.run_tracks(entries, tmp_path, minutes=1, generated_at=NOW)
    assert [(r.entry.entry_price, r.entry.quantity, r.entry.venue) for r in result.results] == [
        (1.04, 5, "webull"), (1.10, 1, None)]
    quantities = [r["quantity"] for r in et.result_records(result) if r["kind"] == "entry"]
    assert quantities == [5, 1]


def test_a_missing_ask_was_read_as_a_zero_ask(tmp_path):
    """A one-sided quote (a bid and no offer) lost its bid.

    A NULL ask read as 0.0 puts the ask under the bid, which makes the quote
    crossed and throws away a bid that is a perfectly good sellable price. The
    ask and the mid are unknown; the bid is not.
    """
    t0 = at(10, 0)

    def quote(t: dt.datetime) -> Quote:
        return (1.00, None) if round((t - t0).total_seconds() / 60) == 4 else (1.00, 1.04)

    track = _track(_write(tmp_path, _snaps(at(9, 58), at(10, 12), quote)),
                   _entry(when=t0), minutes=8)
    row = _by_minute(track)[4]
    assert row.reason is None
    assert row.bid == pytest.approx(1.00) and row.bid_move_usd == pytest.approx(-4.0)
    assert row.ask is None and row.mid is None and row.mid_move_usd is None
    assert track.summary["minutes_present"] == 8


def test_a_snapshot_serving_three_marks_was_counted_as_three_minutes_recorded(tmp_path):
    """One printed coverage number stood for two different things.

    The recorder wrote every 120 s. The as-of join serves every mark from the
    snapshot before it (30 s or 90 s old), so all 18 marks are present; but a
    snapshot was captured in only 9 of the 18 minutes. Both are printed, in the
    summary, in the table and in the digest, and neither stands for the other.
    """
    t0 = at(10, 0)
    rows = _snaps(at(9, 58, 30), at(10, 21), _walk(t0), step_s=120)
    result = et.run_tracks([_entry(when=t0)], _write(tmp_path / "book", rows), minutes=18,
                           generated_at=NOW)
    s = result.results[0].tracks[0].summary
    assert s["minutes_expected"] == 18 and s["minutes_present"] == 18
    assert s["minutes_with_a_snapshot"] == 9
    assert s["coverage"] == 1.0 and s["snapshot_coverage"] == pytest.approx(0.5)
    assert "snapshots 9/18" in et.render_text(result)
    digest = et.render_digest(result)
    assert "snap" in digest and " 18/18 " in digest and "  9/18 " in digest
