"""A shadow prediction was graded after the session flatten.

``record_forward_cycle`` set ``resolve_after = result.at + max_hold_hours`` on a
WALL clock. The exit ladder it claims to mirror (``hold_hours``' own docstring:
"the hold the exit ladder would apply") never holds anything that long late in
the day: ``evaluate_exit`` step 4 flattens every position
``close_before_end_min`` (20) minutes before the close, and nothing in this
universe is carried overnight. So any candidate recorded after 13:40 ET was
graded at an instant the live desk could never still be holding it -- and the
option-book recorder keeps writing after 16:00, so it was graded on an
after-close bid.

MEASURED read-only on the live store 2026-09-23: **33 of 145** predictions carry
a ``resolve_after`` past their session's 15:40 flatten. The audit's own count of
``exit_at`` past 15:40 was 32 (21 LOSS, 11 WIN); ids 98-115, cycled 09-18
14:25-14:47, were all graded 16:25-16:47.

The exit instant is now the EARLIER of the hold and the flatten, with the
session's close taken from the exchange calendar (the two 2026 13:00 closes
flatten at 12:40, not 15:40). A candidate before 13:40 ET is untouched -- that
direction is tested too, because requirement zero is that no legitimate
prediction's horizon moves.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import CycleResult
from tbot.learning import shadow as shadow_loop
from tbot.market_calendar import ET, session_for
from tbot.ops.health import Level
from tbot.risk.exits import ExitRules
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.rules import RiskDecision, Verdict
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate
from tbot.storage.option_book import OptionBookRecorder
from tests.test_risk_rules import quote

OCC = "TSLA260918C00380000"


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


def _record(conn, at: dt.datetime, *, cfg=None, occ=OCC) -> None:
    # The clipping arithmetic below is stated for a TWO-hour hold, so the hold is stated, not
    # inherited: since 2026-10-05 (QUICK-PROFIT) the shipped `max_hold_hours` is one hour, and
    # these tests are about where the flatten cuts a hold, not about how long the shipped one is.
    cfg = cfg or (load_config(env={}) | {"max_hold_hours": 2.0})
    q = quote(occ_symbol=occ, expiry=at.astimezone(ET).date())
    intent = OrderIntent(
        legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.42,
        submitted_at=at, profit_target=10.0, quote_age_s=5.0,
        underlying_age_s=5.0, meta={"strategy": "opening_drive"})
    r = CycleResult(at=at, level=Level.L4_FULL, market_open=True)
    r.priced_candidates = [(intent, RiskDecision(allowed=True,
                                                 verdicts=[Verdict.ok("R1")]))]
    assert shadow_loop.record_forward_cycle(
        conn, r, config=cfg, spot=400.0, spot_source="cboe_delayed") == 1


def _due(conn) -> dt.datetime:
    (row,) = shadow_db.load_shadow_predictions(conn)
    return row.resolve_after


def _flatten(day: dt.date) -> dt.datetime:
    session = session_for(day)
    assert session is not None
    return session.close - dt.timedelta(minutes=ExitRules().close_before_end_min)


# ------------------------------------------------------------- the defect
def test_a_candidate_after_1340_is_due_at_the_flatten_not_after_the_close(conn):
    """ids 98-115 on the live store: cycled 14:25 ET, graded 16:25 ET."""
    at = dt.datetime(2026, 9, 18, 14, 25, tzinfo=ET)
    _record(conn, at)
    due = _due(conn)
    assert due == _flatten(at.date()), (
        f"due {due.astimezone(ET):%H:%M} ET; the ladder flattens at 15:40 ET "
        "and could never still hold this position two wall-clock hours later")
    assert due.astimezone(ET).time() == dt.time(15, 40)


def test_an_early_close_flattens_at_1240_not_1540(conn):
    """The close comes from the exchange calendar, not a nominal 16:00.
    2026-11-27 is one of 2026's two 13:00 closes (asserted, not assumed)."""
    day = dt.date(2026, 11, 27)
    assert session_for(day).is_early_close
    at = dt.datetime(2026, 11, 27, 11, 30, tzinfo=ET)
    _record(conn, at)
    assert _due(conn).astimezone(ET).time() == dt.time(12, 40)


def test_a_candidate_inside_the_flatten_window_is_due_at_once_never_before_it(conn):
    """15:45 ET is already past the flatten: the ladder would sell on the next
    cycle. The horizon is zero, never negative -- a resolve_after before
    cycle_at would put the window backwards on the timeline."""
    at = dt.datetime(2026, 9, 18, 15, 45, tzinfo=ET)
    _record(conn, at)
    (row,) = shadow_db.load_shadow_predictions(conn)
    assert row.resolve_after == row.cycle_at


def test_the_resolver_grades_at_the_flatten_bid_not_the_after_close_bid(
        conn, tmp_path):
    """End to end: the book holds a 15:40 bid and a 16:25 bid. The live desk
    sold at the first; the prediction must be graded on it."""
    book = OptionBookRecorder(root=tmp_path, compact_every=1000)
    at = dt.datetime(2026, 9, 18, 14, 25, tzinfo=ET)
    _record(conn, at)
    for ts, bid in ((dt.datetime(2026, 9, 18, 15, 40, tzinfo=ET), 1.10),
                    (dt.datetime(2026, 9, 18, 16, 25, tzinfo=ET), 2.00)):
        snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=ts,
                             ingest_ts=ts, spot=400.0,
                             quotes=[quote(occ_symbol=OCC, bid=bid,
                                           ask=bid + 0.04, delta=0.30)])
        book.record(snap, ts.date())
    book.flush()

    summary = shadow_loop.resolve_due(
        conn, str(tmp_path), now=dt.datetime(2026, 9, 18, 16, 30, tzinfo=ET))
    assert summary.resolved == 1
    (row,) = shadow_db.load_shadow_predictions(conn)
    assert row.exit_price == 1.10, (
        "graded on a bid the desk could never have sold at: it flattened at "
        "15:40 ET")
    assert row.resolution == "LOSS"


# ----------------------------------------------- requirement zero: untouched
def test_a_morning_candidate_keeps_its_full_two_hour_hold(conn):
    at = dt.datetime(2026, 9, 18, 9, 50, tzinfo=ET)
    _record(conn, at)
    assert _due(conn) == at + dt.timedelta(hours=2)


def test_a_candidate_whose_hold_ends_exactly_at_the_flatten_is_unchanged(conn):
    at = dt.datetime(2026, 9, 18, 13, 40, tzinfo=ET)
    _record(conn, at)
    assert _due(conn) == at + dt.timedelta(hours=2) == _flatten(at.date())


def test_a_configured_hold_and_flatten_are_both_honoured(conn):
    cfg = dict(load_config(env={}))
    cfg["max_hold_hours"] = 1.0
    cfg["close_before_end_min"] = 5.0
    at = dt.datetime(2026, 9, 18, 15, 30, tzinfo=ET)
    _record(conn, at, cfg=cfg)
    assert _due(conn).astimezone(ET).time() == dt.time(15, 55)


def test_a_candidate_outside_any_session_keeps_the_plain_hold(conn):
    """No session means no flatten to cap at; the engine records none today
    (0 of 145 live rows are out of session), and inventing one would be a
    guess. The plain hold stands, as before."""
    at = dt.datetime(2026, 9, 19, 11, 0, tzinfo=ET)        # a Saturday
    assert session_for(at.date()) is None
    _record(conn, at)
    assert _due(conn) == at + dt.timedelta(hours=2)
