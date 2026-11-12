"""The MACD/RSI per-bar table (``macd_rsi_bar``): writer, grader and reader.

``tbot.shadow_learning.storage.macd_rsi`` is the strategy's per-bar record. The cycle writes what the rule read on each
closed five-minute bar and how far the signal got; later cycles grade each signal at 30 and 60 minutes;
the dashboard reads the day back. Nothing here decides a trade, but the page a human reads to judge the
strategy is built from these rows, so a row that was overwritten, graded twice, stamped in the wrong
zone or filled with an invented number would be believed.

Every test is named after the way it goes wrong, runs against a real migrated SQLite file in
``tmp_path`` (no network, no mocks of the store), and was proven by reinstating the defect in the source
and watching the named test fail.
"""

from __future__ import annotations

import datetime as dt
import itertools
import math

import pytest

from tbot.market_calendar import ET
from tbot.shadow_learning.storage import macd_rsi as store
from tbot.shadow_learning.storage.macd_rsi import (
    GRADE_HORIZONS_MIN,
    read_day,
    record_bar,
    set_contract_grade,
    set_outcome,
    set_underlying_grade,
    ungraded_signals,
)
from tbot.storage.db import connect, migrate

DAY = dt.date(2026, 10, 16)
BAR = dt.datetime(2026, 10, 16, 10, 5, tzinfo=ET)
OCC = "TSLA261023C00450000"

REAL = ("signal", "flat-ignored", "no-signal")
WEAK = ("stale", "warming", "gap", "no-bars")

NUMERIC = ("rsi", "macd", "signal", "hist", "hist_prev", "adx", "close", "move_pct", "move_mult")
"""The record_bar columns that hold a measured reading (REAL, nullable)."""


# ----------------------------------------------------------------------------------------- helpers
@pytest.fixture(autouse=True)
def _a_clock_that_never_repeats(monkeypatch):
    """``recorded_at`` / ``updated_at`` strictly increase, so "the row was not touched" is observable.

    The store stamps with ``utcnow_iso``, which has microsecond resolution; two writes a few
    microseconds apart can still tie on a fast machine. A counter cannot.
    """
    ticks = itertools.count(1)
    monkeypatch.setattr(store, "utcnow_iso", lambda: f"2026-10-16T14:06:00.{next(ticks):06d}+00:00")


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "tbot.sqlite3")
    migrate(c)
    yield c
    c.close()


def key_of(bar: dt.datetime) -> str:
    """The stored ``bar_ts``: the bar's open stamp in UTC (the module's documented storage form)."""
    return bar.astimezone(dt.UTC).isoformat()


def put(conn, bar: dt.datetime = BAR, *, day: dt.date = DAY, status: str = "no-signal",
        side: str | None = None, reason: str = "the rule's own words", **numbers) -> bool:
    return record_bar(conn, day=day, bar_ts=bar, closes_at=bar + dt.timedelta(minutes=5),
                      status=status, side=side, reason=reason,
                      cycle_at=bar + dt.timedelta(minutes=5, seconds=30), **numbers)


def stored(conn, bar: dt.datetime = BAR, day: dt.date = DAY) -> dict:
    row = conn.execute("SELECT * FROM macd_rsi_bar WHERE day=? AND bar_ts=?",
                       (day.isoformat(), key_of(bar))).fetchone()
    assert row is not None, "the row is not in the table"
    return dict(row)


def count(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM macd_rsi_bar").fetchone()[0]


def outcome(conn, bar: dt.datetime = BAR, **kw) -> bool:
    return set_outcome(conn, day=DAY, bar_ts=bar, **kw)


def grade(conn, bar: dt.datetime, horizon, kind: str = "done", **kw) -> bool:
    return set_underlying_grade(conn, day=DAY.isoformat(), bar_ts=key_of(bar),
                                horizon_min=horizon, grade=kind, **kw)


def bid(conn, bar: dt.datetime, horizon, value, at: dt.datetime | None = None) -> bool:
    return set_contract_grade(conn, day=DAY.isoformat(), bar_ts=key_of(bar), horizon_min=horizon,
                              bid=value, at=at or bar + dt.timedelta(minutes=35))


EVALUATION = ("status", "side", "reason", "rsi", "macd", "signal", "hist", "hist_prev", "adx",
              "close", "n_bars", "holes", "move_pct", "move_mult")
"""What the rule read on the bar. A weaker later cycle must not change any of it."""


# ------------------------------------------------------------------------- the writer: idempotent
@pytest.mark.parametrize("weak", WEAK)
@pytest.mark.parametrize("real", REAL)
def test_a_stale_read_overwrote_a_real_evaluation_of_the_bar(conn, real, weak):
    """The cycle that found the feed behind un-read what an earlier cycle had read.

    Bar A is read for real and then a later cycle reports ``stale``/``warming``/``gap``/``no-bars`` for
    the same ``(day, bar_ts)``: the real row must stand, field for field. Bar B is the reverse order:
    a weak row is replaced by the real evaluation that arrives after it.
    """
    side = "call" if real in ("signal", "flat-ignored") else None
    numbers = dict(rsi=24.1, macd=-0.41, signal=-0.35, hist=-0.06, hist_prev=-0.09, adx=33.0,
                   close=401.25, n_bars=120, holes=0, move_pct=0.37, move_mult=2.4)
    assert put(conn, BAR, status=real, side=side, reason="rsi 24.1 <= 30", **numbers) is True
    before = stored(conn)

    assert put(conn, BAR, status=weak, side=None, reason="the feed is behind") is True
    after = stored(conn)
    for column in EVALUATION:
        assert after[column] == before[column], (
            f"a {weak!r} read replaced the {real!r} evaluation's {column}: "
            f"{before[column]!r} -> {after[column]!r}")
    assert read_day(conn, DAY)[0]["status"] == real

    later = BAR + dt.timedelta(minutes=5)
    assert put(conn, later, status=weak, side=None, reason="the feed is behind") is True
    assert stored(conn, later)["status"] == weak
    assert put(conn, later, status=real, side=side, reason="rsi 24.1 <= 30", **numbers) is True
    row = stored(conn, later)
    expected = {"status": real, "side": side, "reason": "rsi 24.1 <= 30", **numbers}
    for column in EVALUATION:
        assert row[column] == expected[column], (
            f"the real {real!r} evaluation did not replace the {weak!r} row's {column}")
    assert count(conn) == 2


def test_a_replayed_cycle_wrote_a_second_row_for_the_bar(conn):
    """The same ``(day, bar_ts)`` twice is one row, accepted (not an error), with its birth kept.

    A restart replays the cycle that wrote the bar. The table's key is the bar, so the replay is an
    update of the one row: it returns True, the row count does not move, the neighbouring bar is its
    own row, and ``recorded_at`` still says when the row was first written.
    """
    assert put(conn, BAR, status="signal", side="call", rsi=25.0) is True
    first = stored(conn)
    assert put(conn, BAR, status="signal", side="call", rsi=25.0) is True
    assert count(conn) == 1, "the replayed cycle wrote a second row for the same bar"
    again = stored(conn)
    assert again["recorded_at"] == first["recorded_at"], "the replay replaced the row, not updated it"
    assert again["updated_at"] > first["updated_at"]
    assert len(read_day(conn, DAY)) == 1

    neighbour = BAR + dt.timedelta(minutes=5)
    assert put(conn, neighbour, status="no-signal", rsi=50.0) is True
    assert count(conn) == 2, "the next bar of the same day was treated as the first bar's replay"
    assert stored(conn, neighbour)["rsi"] == 50.0
    assert stored(conn)["rsi"] == 25.0


# ------------------------------------------------------------------------------ the outcome column
def test_a_filled_outcome_was_overwritten_by_a_later_block(conn):
    """``filled`` is terminal; anything else is replaced; the contract survives a later outcome.

    After the entry fills, every later cycle on the same signal is blocked on purpose (one position at
    a time), and each of those cycles writes its own outcome. Without the terminal rule the page said
    "blocked: position open" for a signal that had in fact been taken.
    """
    assert put(conn, BAR, status="signal", side="call") is True
    assert stored(conn)["outcome"] == "none"

    assert outcome(conn, outcome="proposed", detail="1 contract", occ_symbol=OCC, limit_price=1.23,
                   quantity=2, entry_ask=1.21) is True
    # A later cycle is blocked and names no contract: the outcome is replaced, the contract is kept.
    assert outcome(conn, outcome="blocked:cap", detail="cap reached") is True
    row = stored(conn)
    assert (row["outcome"], row["outcome_detail"]) == ("blocked:cap", "cap reached")
    assert (row["occ_symbol"], row["limit_price"], row["quantity"], row["entry_ask"]) == (
        OCC, 1.23, 2, 1.21), "a later outcome with no contract erased the contract an earlier cycle picked"

    for why in ("no-contract", "refused-by-R17", "proposed"):
        assert outcome(conn, outcome=why) is True
        assert stored(conn)["outcome"] == why

    assert outcome(conn, outcome="filled", detail="filled at 1.20") is True
    filled = stored(conn)
    assert filled["outcome"] == "filled"
    assert filled["occ_symbol"] == OCC and filled["quantity"] == 2, "the fill dropped the contract"

    # The terminal row refuses every later outcome and every later contract field.
    assert outcome(conn, outcome="blocked:one-position", detail="holding it") is False
    assert outcome(conn, outcome="proposed", occ_symbol="TSLA261023P00400000", limit_price=9.99,
                   quantity=7, entry_ask=9.5) is False
    assert stored(conn) == filled, "a later cycle changed a row whose signal had already filled"


def test_an_outcome_for_a_bar_never_recorded_made_a_row(conn):
    assert outcome(conn, outcome="proposed", occ_symbol=OCC) is False
    assert count(conn) == 0


# --------------------------------------------------------------------------- timezone-aware stamps
@pytest.mark.parametrize("naive", ["bar_ts", "closes_at", "cycle_at"])
def test_a_naive_timestamp_was_stored(conn, naive):
    """A naive datetime is an error, not a default-to-UTC. Nothing is written and False is returned.

    The naive stamp is the aware one's wall clock on THIS host (``astimezone()`` then drop the zone),
    the value a guessed-local-zone reading would turn straight back into the right instant: a store
    that accepted it would write a perfectly plausible row, which is why it must refuse it.
    """
    stamps = {"bar_ts": BAR, "closes_at": BAR + dt.timedelta(minutes=5),
              "cycle_at": BAR + dt.timedelta(minutes=5, seconds=30)}
    stamps[naive] = stamps[naive].astimezone().replace(tzinfo=None)
    assert stamps[naive].tzinfo is None
    assert record_bar(conn, day=DAY, status="signal", side="call", reason="r", **stamps) is False
    assert count(conn) == 0, f"a bar with a naive {naive} was stored"


def test_a_naive_timestamp_was_stored_by_the_grader_and_the_outcome_writer(conn):
    assert put(conn, BAR, status="signal", side="call") is True
    assert outcome(conn, occ_symbol=OCC, outcome="proposed") is True
    horizon_end = BAR + dt.timedelta(minutes=35)
    naive_end = horizon_end.astimezone().replace(tzinfo=None)
    naive_bar = BAR.astimezone().replace(tzinfo=None)

    assert bid(conn, BAR, 30, 1.10, at=naive_end) is False
    row = stored(conn)
    assert row["bid_30m"] is None and row["bid_30m_at"] is None, (
        "a bid stamped with a naive time was stored")
    assert outcome(conn, bar=naive_bar, outcome="filled") is False
    assert stored(conn)["outcome"] == "proposed", "an outcome keyed by a naive time was stored"

    # The control: the same call with an aware time is written, in UTC.
    assert bid(conn, BAR, 30, 1.10, at=BAR + dt.timedelta(minutes=35)) is True
    row = stored(conn)
    assert row["bid_30m"] == 1.10
    assert row["bid_30m_at"] == (BAR + dt.timedelta(minutes=35)).astimezone(dt.UTC).isoformat()


# ----------------------------------------------------------------------------------- the grader
def test_a_horizon_was_graded_twice(conn):
    """Grading is written once. The second call is refused and changes nothing, not even updated_at."""
    assert put(conn, BAR, status="signal", side="call") is True
    assert grade(conn, BAR, 30, "done", fill_px=400.0, exit_px=402.0, ret_bp=50.0) is True
    first = stored(conn)
    assert (first["grade_30m"], first["fill_px"], first["und_30m"], first["ret_30m_bp"]) == (
        "done", 400.0, 402.0, 50.0)

    assert grade(conn, BAR, 30, "done", fill_px=405.0, exit_px=390.0, ret_bp=-250.0) is False
    assert grade(conn, BAR, 30, "UNKNOWN") is False
    assert grade(conn, BAR, 30, "NA") is False
    assert stored(conn) == first, "a horizon already graded was graded again"

    # The other horizon is its own grade; the entry price the first grade wrote is not re-taken.
    assert grade(conn, BAR, 60, "done", fill_px=999.0, exit_px=404.0, ret_bp=100.0) is True
    second = stored(conn)
    assert (second["grade_60m"], second["und_60m"], second["ret_60m_bp"]) == ("done", 404.0, 100.0)
    assert second["fill_px"] == 400.0, "the second horizon replaced the entry price the first one wrote"
    for column in ("grade_30m", "und_30m", "ret_30m_bp"):
        assert second[column] == first[column]
    # An UNKNOWN or NA grade without a fill price must not erase the entry price either.
    assert put(conn, BAR + dt.timedelta(minutes=5), status="signal", side="put") is True
    later = BAR + dt.timedelta(minutes=5)
    assert grade(conn, later, 30, "done", fill_px=400.0, exit_px=399.0, ret_bp=-25.0) is True
    assert grade(conn, later, 60, "NA") is True
    assert stored(conn, later)["fill_px"] == 400.0, "a grade with no fill price erased the entry price"


@pytest.mark.parametrize("horizon", [0, 15, 45, 90, -30, "30", "60", None])
def test_a_horizon_outside_the_pair_was_graded(conn, horizon):
    assert GRADE_HORIZONS_MIN == (30, 60)
    assert put(conn, BAR, status="signal", side="call") is True
    assert outcome(conn, occ_symbol=OCC, outcome="proposed") is True
    before = stored(conn)
    assert grade(conn, BAR, horizon, "done", exit_px=1.0, ret_bp=1.0) is False
    assert bid(conn, BAR, horizon, 1.0) is False
    assert stored(conn) == before, f"horizon {horizon!r} wrote to the row"


@pytest.mark.parametrize("kind", ["pending", "DONE", "done ", "ok", "", None, 1])
def test_a_grade_outside_the_vocabulary_was_written(conn, kind):
    assert put(conn, BAR, status="signal", side="call") is True
    before = stored(conn)
    assert grade(conn, BAR, 30, kind, exit_px=1.0, ret_bp=1.0) is False
    assert stored(conn) == before, f"the grade {kind!r} was written"


def test_a_grade_for_a_bar_never_recorded_made_a_row(conn):
    assert grade(conn, BAR, 30, "done", exit_px=1.0, ret_bp=1.0) is False
    assert bid(conn, BAR, 30, 1.0) is False
    assert count(conn) == 0


def test_an_unknown_horizon_was_graded_as_zero(conn):
    """Unknown is not zero. A horizon with no bars, or past the close, stores NULL, never 0.0."""
    assert put(conn, BAR, status="signal", side="call") is True
    assert grade(conn, BAR, 30, "UNKNOWN") is True
    assert grade(conn, BAR, 60, "NA") is True
    row = stored(conn)
    assert (row["grade_30m"], row["grade_60m"]) == ("UNKNOWN", "NA")
    for column in ("und_30m", "und_60m", "ret_30m_bp", "ret_60m_bp", "fill_px"):
        assert row[column] is None, f"{column} was stored as a number for a horizon nobody measured"


def test_a_contract_bid_was_overwritten_by_a_later_cycle(conn):
    """The picked contract's bid at a horizon is recorded once: the first recorded bid stands."""
    assert put(conn, BAR, status="signal", side="call") is True
    assert outcome(conn, occ_symbol=OCC, outcome="proposed") is True
    first_at = BAR + dt.timedelta(minutes=35)
    assert bid(conn, BAR, 30, 1.10, at=first_at) is True
    first = stored(conn)
    assert (first["bid_30m"], first["bid_60m"], first["bid_60m_at"]) == (1.10, None, None)

    assert bid(conn, BAR, 30, 0.40, at=first_at + dt.timedelta(minutes=1)) is False
    assert stored(conn) == first, "a later cycle replaced the bid recorded at the horizon"
    assert bid(conn, BAR, 60, 0.95, at=BAR + dt.timedelta(minutes=65)) is True
    both = stored(conn)
    assert (both["bid_30m"], both["bid_60m"]) == (1.10, 0.95)


# ------------------------------------------------------------------------------- the grading queue
def test_a_signal_with_a_horizon_to_grade_was_not_listed(conn):
    """``ungraded_signals`` is the grader's work list: signal rows with a horizon or a bid missing.

    Rows are written in a scrambled order and the list must come back oldest bar first. A row that is
    not a signal (no side) is never listed, and a fully graded row is not listed again.
    """
    at = {m: BAR + dt.timedelta(minutes=m) for m in range(0, 40, 5)}

    def make(minute, status="signal", side="call", *, occ=False, graded=(), bids=()):
        bar = at[minute]
        assert put(conn, bar, status=status, side=side) is True
        if occ:
            assert outcome(conn, bar, occ_symbol=OCC, outcome="proposed") is True
        for horizon in graded:
            assert grade(conn, bar, horizon, "done", exit_px=1.0, ret_bp=1.0) is True
        for horizon in bids:
            assert bid(conn, bar, horizon, 1.0) is True

    make(30, occ=True, graded=(30, 60))                       # graded, contract picked, no bids
    make(0)                                                    # nothing graded
    make(35, status="flat-ignored", side="put")                # a raw signal that was ignored
    make(25, occ=True, graded=(30, 60), bids=(30, 60))         # fully graded
    make(15, graded=(30,))                                     # one horizon missing
    make(5, status="no-signal", side=None)                     # no side: never graded
    make(20, occ=True, graded=(30, 60), bids=(30,))            # one bid missing
    make(10, graded=(30, 60))                                  # fully graded, no contract

    listed = ungraded_signals(conn)
    assert [r["bar_ts"] for r in listed] == [key_of(at[m]) for m in (0, 15, 20, 30, 35)]
    by_bar = {r["bar_ts"]: r for r in listed}
    assert by_bar[key_of(at[20])]["occ_symbol"] == OCC
    assert by_bar[key_of(at[20])]["bid_30m"] == 1.0 and by_bar[key_of(at[20])]["bid_60m"] is None
    assert by_bar[key_of(at[35])]["side"] == "put"
    assert all(r["side"] is not None for r in listed)
    assert all(r["day"] == DAY.isoformat() for r in listed)


def test_the_keys_the_work_list_returned_did_not_grade_the_row(conn):
    """The grader passes back the row's own ``day`` and ``bar_ts``; those exact strings must find it."""
    assert put(conn, BAR, status="signal", side="call") is True
    (row,) = ungraded_signals(conn)
    assert set_underlying_grade(conn, day=row["day"], bar_ts=row["bar_ts"], horizon_min=30,
                                grade="done", fill_px=1.0, exit_px=2.0, ret_bp=3.0) is True
    assert stored(conn)["grade_30m"] == "done"
    (row,) = ungraded_signals(conn)
    assert row["grade_30m"] == "done" and row["grade_60m"] is None


# ------------------------------------------------------------------------------- the day, read back
@pytest.mark.parametrize(("day", "offset"), [(dt.date(2026, 10, 15), "-04:00"),
                                             (dt.date(2026, 12, 3), "-05:00")])
def test_the_day_read_back_in_utc(conn, day, offset):
    """``read_day`` answers one EASTERN market date, oldest bar first, with every stamp in Eastern.

    A bar stamped 23:50 Eastern on Thursday is 03:50 UTC on Friday. It belongs to Thursday, and the
    page must show it at 23:50 with the Eastern offset (-04:00 in October, -05:00 in December), not
    as a UTC time and not on Friday's page.
    """
    nxt = day + dt.timedelta(days=1)
    stamps = {
        "late": dt.datetime.combine(day, dt.time(23, 50), tzinfo=ET),
        "open": dt.datetime.combine(day, dt.time(9, 35), tzinfo=ET),
        "close": dt.datetime.combine(day, dt.time(15, 55), tzinfo=ET),
    }
    friday = dt.datetime.combine(nxt, dt.time(9, 35), tzinfo=ET)
    for name in ("late", "open", "close"):                      # not in time order on purpose
        assert put(conn, stamps[name], day=day, status="no-signal", rsi=50.0) is True
    assert put(conn, friday, day=nxt, status="no-signal", rsi=51.0) is True

    # The raw table keeps UTC: the late bar's stored stamp is on the NEXT UTC date.
    raw = conn.execute("SELECT bar_ts FROM macd_rsi_bar WHERE day=? AND bar_ts LIKE ?",
                       (day.isoformat(), f"{nxt.isoformat()}%")).fetchone()
    assert raw is not None and raw["bar_ts"].endswith("+00:00")

    rows = read_day(conn, day)
    assert [r["bar_ts"] for r in rows] == [
        stamps[n].isoformat() for n in ("open", "close", "late")]
    assert rows[-1]["bar_ts"].startswith(f"{day.isoformat()}T23:50:00"), (
        "the 23:50 Eastern bar was read back as the next day's, in UTC")
    for r in rows:
        assert r["day"] == day.isoformat()
        for column in ("bar_ts", "closes_at", "cycle_at"):
            assert r[column].endswith(offset), f"{column} was not shown in Eastern: {r[column]}"
        for column in ("recorded_at", "updated_at"):
            assert dt.datetime.fromisoformat(r[column]).utcoffset() not in (None, dt.timedelta(0)), (
                f"{column} was shown in UTC")

    other = read_day(conn, nxt)
    assert [r["bar_ts"] for r in other] == [friday.isoformat()]
    assert read_day(conn, nxt + dt.timedelta(days=1)) == []


def test_the_contract_bid_stamp_was_read_back_in_utc(conn):
    assert put(conn, BAR, status="signal", side="call") is True
    assert outcome(conn, occ_symbol=OCC, outcome="proposed") is True
    assert bid(conn, BAR, 30, 1.10, at=dt.datetime(2026, 10, 16, 14, 40, tzinfo=dt.UTC)) is True
    (row,) = read_day(conn, DAY)
    assert row["bid_30m_at"] == "2026-10-16T10:40:00-04:00"
    assert row["bid_60m_at"] is None


def test_the_missing_table_raised_into_the_reader(tmp_path):
    """A database that was never migrated (or a locked one) is an empty day, not an exception."""
    bare = connect(tmp_path / "bare.sqlite3")
    try:
        assert read_day(bare, DAY) == []
    finally:
        bare.close()


@pytest.mark.parametrize("call", [
    pytest.param(lambda c: put(c, BAR, status="signal", side="call"), id="record_bar"),
    pytest.param(lambda c: outcome(c, outcome="proposed"), id="set_outcome"),
    pytest.param(lambda c: ungraded_signals(c), id="ungraded_signals"),
    pytest.param(lambda c: grade(c, BAR, 30, "UNKNOWN"), id="set_underlying_grade"),
    pytest.param(lambda c: bid(c, BAR, 30, 1.0), id="set_contract_grade"),
])
def test_the_missing_table_raised_into_the_writers(tmp_path, call):
    """Every function of the module is documented to never raise: a database error is False or []."""
    bare = connect(tmp_path / "bare.sqlite3")
    try:
        assert call(bare) in (False, [])
    finally:
        bare.close()


# ------------------------------------------------------------------ unknown and invalid is NULL
BAD_NUMBERS = [
    pytest.param(math.inf, id="inf"),
    pytest.param(-math.inf, id="-inf"),
    pytest.param(math.nan, id="nan"),
    pytest.param(True, id="bool"),
    pytest.param("abc", id="text"),
]


@pytest.mark.parametrize("bad", BAD_NUMBERS)
def test_a_non_finite_number_was_stored_as_a_reading(conn, bad):
    """NaN, infinity, a bool or text in an indicator input is stored as NULL, never as a number.

    ``True`` would otherwise be stored as 1.0 (an RSI of one) and ``inf`` as a real infinity that a
    chart then plots. Both the first write of a bar and the write that replaces a weak row are checked.
    """
    spoiled = {column: bad for column in NUMERIC}
    assert put(conn, BAR, status="signal", side="call", **spoiled) is True
    row = stored(conn)
    for column in NUMERIC:
        assert row[column] is None, f"{column}={bad!r} was stored as {row[column]!r} on insert"

    later = BAR + dt.timedelta(minutes=5)
    assert put(conn, later, status="warming", side=None, reason="warming up") is True
    assert put(conn, later, status="signal", side="call", **spoiled) is True
    row = stored(conn, later)
    assert row["status"] == "signal"
    for column in NUMERIC:
        assert row[column] is None, f"{column}={bad!r} was stored as {row[column]!r} on update"


@pytest.mark.parametrize("bad", BAD_NUMBERS)
def test_a_non_finite_contract_or_grade_number_was_stored_as_a_reading(conn, bad):
    assert put(conn, BAR, status="signal", side="call") is True
    assert outcome(conn, outcome="proposed", occ_symbol=OCC, limit_price=bad, quantity=1,
                   entry_ask=bad) is True
    row = stored(conn)
    assert row["limit_price"] is None and row["entry_ask"] is None, (
        f"{bad!r} was stored as the proposal's limit or ask")

    assert grade(conn, BAR, 30, "done", fill_px=bad, exit_px=bad, ret_bp=bad) is True
    row = stored(conn)
    assert row["grade_30m"] == "done"
    for column in ("fill_px", "und_30m", "ret_30m_bp"):
        assert row[column] is None, f"{bad!r} was stored as {column}"

    assert bid(conn, BAR, 30, bad) is False
    assert stored(conn)["bid_30m"] is None


def test_finite_readings_were_stored_exactly_including_zero(conn):
    """The control for the two above: a measured zero or a negative number is not NULL."""
    assert put(conn, BAR, status="signal", side="put", rsi=0.0, macd=-1.5, signal=2, hist=0.0,
               hist_prev=-0.25, adx=31.5, close=399.99, n_bars=120, holes=0) is True
    row = stored(conn)
    assert (row["rsi"], row["macd"], row["signal"], row["hist"], row["hist_prev"], row["adx"],
            row["close"]) == (0.0, -1.5, 2.0, 0.0, -0.25, 31.5, 399.99)
    assert (row["n_bars"], row["holes"]) == (120, 0)


# ----------------------------------------------------------------------- the record-only columns
def test_the_record_only_move_columns_did_not_round_trip(conn):
    """``move_pct`` and ``move_mult`` come back as given, as NULL when unknown, and a zero stays 0.0."""
    given = BAR
    zero = BAR + dt.timedelta(minutes=5)
    unknown = BAR + dt.timedelta(minutes=10)
    swap = BAR + dt.timedelta(minutes=15)
    assert put(conn, given, status="signal", side="call", move_pct=-0.37, move_mult=2.4) is True
    assert put(conn, zero, status="no-signal", move_pct=0.0, move_mult=0.0) is True
    assert put(conn, unknown, status="no-signal") is True
    assert put(conn, swap, status="warming", reason="warming up") is True
    assert put(conn, swap, status="signal", side="put", move_pct=1.25, move_mult=0.5) is True

    rows = {r["bar_ts"]: r for r in read_day(conn, DAY)}
    pairs = [(rows[b.astimezone(ET).isoformat()]["move_pct"],
              rows[b.astimezone(ET).isoformat()]["move_mult"]) for b in (given, zero, unknown, swap)]
    assert pairs == [(-0.37, 2.4), (0.0, 0.0), (None, None), (1.25, 0.5)], (
        "move_pct / move_mult were dropped, swapped, or an unknown became 0.0")

    # A later weak read of the same bar neither erases nor changes them.
    assert put(conn, given, status="stale", side=None, reason="the feed is behind") is True
    row = stored(conn, given)
    assert (row["move_pct"], row["move_mult"], row["status"]) == (-0.37, 2.4, "signal")
