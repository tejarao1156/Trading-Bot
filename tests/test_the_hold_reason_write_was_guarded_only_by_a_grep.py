"""The reason a position is still open was guarded by a grep that could not fail.

``Engine._run_exits`` records every exit decision it makes::

    self.last_exit_look[pos.occ_symbol] = (str(decision.reason), decision.detail)

and that is the only writer of the value ``/api/positions`` serves as
``exit_reason`` for a position the rules are keeping. The page reads it to tell
a trend-extended hold ("held on trend") from a stuck exit: ``hours_held`` can
now pass ``max_hold_hours`` legitimately, and without the reason a reader seeing
3.1 against a 2.0 limit would conclude the exit was broken.

The only test guarding that write was
``test_a_trend_extended_hold_is_explained_on_the_dashboard``, which asserts the
substring ``"self.last_exit_look[pos.occ_symbol]"`` occurs somewhere in
``engine.py``. Two other writes -- the VENUE MISMATCH refusals -- contain the same
substring, so deleting the per-decision write left the grep passing. Measured
in the 2026-09-22 blind audit (engine-2, survivors[12]): with that write deleted
the **full** suite exited 0, twice, by two independent refuters.

Everything below drives ``_run_exits`` itself and reads the dict it writes, then
carries that dict through the exact copy ``app.py`` makes onto the dashboard and
out of ``/api/positions`` -- writer, carrier and reader, each asserted on a
value rather than on source text. Both directions are covered: the rules
keeping a position, and the rules closing one, because the write happens before
the branch and must record both.
"""
from __future__ import annotations

import datetime as dt

from fastapi.testclient import TestClient

from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot, OptionQuote, parse_occ_symbol
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.exits import ExitReason, ExitRules, sellable_mark, should_exit
from tbot.risk.portfolio import Portfolio
from tbot.web.api import DashboardState, create_app

# A Tuesday, mid-session, 2.1 hours after a 10:00 entry: past the 2.0h clock,
# clear of the session-end flatten, clear of expiry.
OPENED = dt.datetime(2026, 9, 22, 10, 0, tzinfo=ET)
NOW = OPENED + dt.timedelta(hours=2.1)
OCC = "TSLA260925C00400000"
ENTRY = 1.00
# A published theta of five cents a day, so the decay guard stays out of the
# way and the clock-versus-trend decision is the one under test. With no theta
# the guard charges the measured worst case and THETA fires first.
THETA = -0.05


def _quote(*, bid: float, ask: float) -> OptionQuote:
    root, expiry, right, strike = parse_occ_symbol(OCC)
    return OptionQuote(
        occ_symbol=OCC, root=root, expiry=expiry, right=right, strike=strike,
        bid=bid, ask=ask, bid_size=40, ask_size=40, last=(bid + ask) / 2,
        volume=900, open_interest=2500, iv=0.55, delta=0.30, gamma=0.02,
        theta=THETA, vega=0.2)


def _snapshot(quote: OptionQuote, at: dt.datetime = NOW) -> ChainSnapshot:
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=at, ingest_ts=at,
                         spot=402.0, quotes=[quote])


def _ladder(at: dt.datetime = NOW) -> CapabilityLadder:
    r = SourceRegistry()
    r.register("chain", critical=True, expected_gap_s=120)
    utc = at.astimezone(dt.UTC)
    r.get("chain").record_success(utc, content_ts=utc)
    lad = CapabilityLadder(r)
    lad.evaluate(at, market_open=True)
    return lad


def _book() -> Portfolio:
    """One call, bought at the simulator, so the venue check is not in play."""
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(
        Fill(occ_symbol=OCC, quantity=1, price=ENTRY, fees=0.05,
             filled_at=OPENED, spread_at_fill=0.04, venue="simulator"),
        fill_key=f"entry:{OCC}")
    return pf


def _engine(pf: Portfolio, snap: ChainSnapshot, *, mark: float,
            dry_run: bool = True) -> Engine:
    return Engine(
        ladder=_ladder(), portfolio=pf,
        broker=SimulatedBroker(clock=NOW),
        config=load_config(env={}),
        fetch_news=lambda now: [], fetch_chain=lambda now: snap,
        propose=lambda *_: [], dry_run=dry_run, exit_rules=ExitRules(),
        marks=lambda: {OCC: mark},
    )


def _rising_trail(eng: Engine, *, up: bool = True) -> None:
    """Three readings inside the 15-minute window, 0.5% in one direction."""
    step = 1.0 if up else -1.0
    for i, minutes in enumerate((12, 6, 0)):
        eng.spot_trail.note(400.0 + step * i, NOW - dt.timedelta(minutes=minutes))


def _what_the_rules_say(eng: Engine, quote: OptionQuote, mark: float):
    """The decision ``_run_exits`` is handed, recomputed from the same inputs."""
    return should_exit(
        now=NOW, entry_price=ENTRY, mark=mark,
        sellable=sellable_mark(mark, quote), occ_symbol=OCC,
        trend=eng.spot_trail.trend(NOW), opened_at=OPENED,
        expiry=quote.expiry, theta=quote.theta, rules=ExitRules())


def _served_row(pf: Portfolio, eng: Engine, snap: ChainSnapshot,
                mark: float) -> dict:
    """``/api/positions`` for this book, fed exactly as ``app.py`` feeds it."""
    st = DashboardState(
        config={"symbol": "TSLA", "capital": 5000.0, "dry_run": True,
                "daily_friction_budget_fraction": 0.025},
        portfolio=pf, snapshot=snap)
    st.marks = {OCC: mark}
    # The carrier, verbatim from app.py: a copy, never the engine itself.
    st.exit_looks = dict(eng.last_exit_look)
    rows = TestClient(create_app(st)).get("/api/positions").json()
    assert len(rows) == 1
    return rows[0]


# ------------------------------------------------ the rules keep the position
def test_a_trend_extended_hold_records_its_reason_from_the_exit_stage_itself():
    """The case the page's "held on trend" label exists for, driven for real.

    Deleting the per-decision write left every other test green; this one reads
    the dict ``_run_exits`` writes, so it cannot pass without that write.
    """
    quote = _quote(bid=1.08, ask=1.12)
    snap = _snapshot(quote)
    pf = _book()
    eng = _engine(pf, snap, mark=1.10)
    _rising_trail(eng, up=True)

    expected = _what_the_rules_say(eng, quote, 1.10)
    # The premise, so a change to the rules cannot quietly turn this into a
    # test of some other branch.
    assert expected.reason is ExitReason.HOLD
    assert not expected.should_close
    assert "moving this position's way" in expected.detail

    closed = eng._run_exits(NOW, marks={OCC: 1.10}, snapshot=snap)

    assert closed == [], "a position the rules are keeping was acted on"
    assert pf.positions[OCC].quantity == 1
    assert eng.last_exit_look.get(OCC) == (str(expected.reason), expected.detail), (
        "the exit stage kept this position and recorded no reason for it -- "
        "the dashboard will show a hold past the limit as a stuck exit")


def test_the_positions_panel_serves_the_hold_reason_the_exit_stage_wrote():
    """Writer to reader: the value the page tests for "held on trend" arrives.

    ``index.html`` labels the row only when ``exit_reason === "hold"`` and
    ``hours_held > max_hold_hours``; both halves are asserted on the served row.
    """
    quote = _quote(bid=1.08, ask=1.12)
    snap = _snapshot(quote)
    pf = _book()
    eng = _engine(pf, snap, mark=1.10)
    _rising_trail(eng, up=True)

    eng._run_exits(NOW, marks={OCC: 1.10}, snapshot=snap)
    row = _served_row(pf, eng, snap, 1.10)

    assert row["exit_reason"] == "hold", (
        "/api/positions serves no reason for a position the rules are keeping")
    assert "moving this position's way" in (row["exit_detail"] or "")
    assert row["max_hold_hours"] == ExitRules().max_hold_hours
    # hours_held is measured against the wall clock by the endpoint, so it is
    # far past the limit here; what matters is that "over" is true.
    assert row["hours_held"] is not None
    assert row["hours_held"] > row["max_hold_hours"]


def test_an_ordinary_hold_inside_the_clock_also_records_its_reason():
    """Not only the trend branch: every kept position gets its reason.

    Half an hour in, no trend at all -- the plainest hold there is. The write
    sits above the ``should_close`` branch precisely so this case is covered.
    """
    quote = _quote(bid=1.08, ask=1.12)
    snap = _snapshot(quote)
    pf = Portfolio(starting_cash=5000.0)
    early = NOW - dt.timedelta(minutes=30)
    pf.apply_fill(
        Fill(occ_symbol=OCC, quantity=1, price=ENTRY, fees=0.05,
             filled_at=early, spread_at_fill=0.04, venue="simulator"),
        fill_key=f"entry:{OCC}")
    eng = _engine(pf, snap, mark=1.10)

    closed = eng._run_exits(NOW, marks={OCC: 1.10}, snapshot=snap)

    assert closed == []
    look = eng.last_exit_look.get(OCC)
    assert look is not None, "a plain hold left no reason behind it"
    assert look[0] == "hold"
    assert look[1], "a hold was recorded with an empty explanation"


# ---------------------------------------------- the rules close the position
def test_a_closing_decision_is_recorded_as_well_as_a_hold():
    """The other direction: a STOP is recorded under its own name.

    The same write serves both branches, so the guard has to prove the close
    side too -- and that it did not replace the real reason with "hold".
    """
    quote = _quote(bid=0.38, ask=0.42)
    snap = _snapshot(quote)
    pf = _book()
    eng = _engine(pf, snap, mark=0.40)

    expected = _what_the_rules_say(eng, quote, 0.40)
    assert expected.reason is ExitReason.STOP
    assert expected.should_close

    eng._run_exits(NOW, marks={OCC: 0.40}, snapshot=snap)

    assert eng.last_exit_look.get(OCC) == ("stop", expected.detail), (
        "the exit stage decided to close this position and recorded nothing")
