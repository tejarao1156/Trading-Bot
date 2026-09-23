"""A blank contract silently disabled the trend hold in the engine.

The trend-aware hold decides whether a working position may outlive the 2h
stopwatch, and it decides *call or put* from the OCC symbol the engine hands
``should_exit``: ``trend_favours`` reads the right from ``occ_symbol[-9:-8]``.
``should_exit`` defaults that argument to ``""``, and for ``""`` there is no
right, so ``trend_favours`` answers False -- silently, with no error and no
line anywhere.

So the one argument at the engine's call site that carries the contract's
identity could be dropped or blanked and nothing would notice. The blind audit
of 2026-09-22 did exactly that (``occ_symbol=""`` at the ``_run_exits`` call)
and the full suite stayed green, twice, on two independent runs. The only
engine-level guard was a grep for ``trend=self.spot_trail.trend(now)``, which
never looked at the contract; every behavioural test called ``should_exit``
directly with the symbol already filled in.

The regression it would have let through fails conservatively -- the desk falls
back to the hard clock and closes *earlier*, never later, and every money rule
still fires first -- but the desk and the Strategy Lab would then close on
different predicates, and the lab/desk comparison the funding decision rests on
would be quietly incomparable. ``test_the_lab_and_the_desk_close_on_the_same_
predicate`` cannot see it either, because it too calls ``should_exit`` itself.

These tests drive the engine's own exit stage, with the engine's own trail, and
check the result in both directions and for both rights: the extension is
granted when the underlying is moving the position's way and refused when it is
not. A put is included because a mutation that hard-coded a call's symbol would
pass every call-only test.
"""
from __future__ import annotations

import datetime as dt

from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.exits import ExitReason, ExitRules
from tbot.risk.portfolio import Portfolio
from tests.test_risk_rules import quote

# A normal trading Monday. Opened at 10:00, looked at 12:10: 2.17 trading hours
# held, past the 2.0h clock and inside the first 0.5h extension step, with the
# 16:00 bell nowhere near.
OPENED = dt.datetime(2026, 9, 14, 10, 0, tzinfo=ET)
NOW = dt.datetime(2026, 9, 14, 12, 10, tzinfo=ET)
EXPIRY = dt.date(2026, 9, 18)

CALL = "TSLA260918C00370000"
PUT = "TSLA260918P00340000"
SPOT = 353.0

# Entry $1.00, book $1.05 x $1.15: +10% on the mark and +5% on the bid, so
# neither the 50% target nor the 50% stop is anywhere near. A published theta
# of a cent a day keeps the decay guard out of it (0.3% of premium spent over
# 2.17h against a 20% budget) -- with no theta the measured worst case would
# fire THETA at 1.09h and the clock under test would never be reached.
ENTRY, BID, ASK, THETA = 1.00, 1.05, 1.15, -0.01
MARK = round((BID + ASK) / 2, 4)


def _registry(at: dt.datetime) -> SourceRegistry:
    r = SourceRegistry()
    r.register("chain", critical=True, expected_gap_s=120)
    utc = at.astimezone(dt.UTC)
    r.get("chain").record_success(utc, content_ts=utc)
    return r


def _ladder(at: dt.datetime) -> CapabilityLadder:
    lad = CapabilityLadder(_registry(at))
    lad.evaluate(at, market_open=True)
    return lad


def _held(occ: str) -> Portfolio:
    pf = Portfolio(starting_cash=500.0)
    pf.apply_fill(
        Fill(occ_symbol=occ, quantity=1, price=ENTRY, fees=0.04,
             filled_at=OPENED, spread_at_fill=0.10),
        fill_key=f"entry:{occ}")
    return pf


def _quote(occ: str):
    right = occ[-9]
    strike = int(occ[-8:]) / 1000
    return quote(occ_symbol=occ, expiry=EXPIRY, right=right, strike=strike,
                 bid=BID, ask=ASK, last=MARK, theta=THETA,
                 delta=0.30 if right == "C" else -0.30)


def _snap(occ: str, at: dt.datetime, spot: float = SPOT) -> ChainSnapshot:
    return ChainSnapshot(source="cboe", snapshot_ts=at, ingest_ts=at,
                         spot=spot, quotes=[_quote(occ)])


def _engine(pf: Portfolio, **kw) -> Engine:
    defaults = dict(
        ladder=_ladder(NOW), portfolio=pf,
        broker=SimulatedBroker(clock=NOW), config=load_config(env={}),
        fetch_news=lambda now: [], fetch_chain=lambda now: None,
        propose=lambda *_: [], dry_run=True, exit_rules=ExitRules(),
    )
    defaults.update(kw)
    return Engine(**defaults)


def _walk(eng: Engine, *, move: float) -> None:
    """Feed the engine's own trail four readings over the last twelve minutes.

    ``move`` is the total signed fraction across them. Four readings clears
    ``SpotTrail.MIN_READINGS`` and twelve minutes sits inside its 15-minute
    window, so ``trend(NOW)`` is exactly ``move``.
    """
    steps = 4
    for i in range(steps):
        at = NOW - dt.timedelta(minutes=12) + dt.timedelta(minutes=4 * i)
        eng.spot_trail.note(SPOT * (1 + move * i / (steps - 1)), at)
    got = eng.spot_trail.trend(NOW)
    assert got is not None and abs(got - move) < 1e-9, (
        f"fixture: the trail reads {got}, not the {move:+.2%} it was fed")


def _look(occ: str, *, move: float) -> tuple[Engine, Portfolio, list[str]]:
    pf = _held(occ)
    eng = _engine(pf)
    _walk(eng, move=move)
    lines = eng._run_exits(NOW, marks={occ: MARK}, snapshot=_snap(occ, NOW))
    return eng, pf, lines


# ------------------------------------------------- the hold, through the engine
def test_a_call_riding_a_rising_underlying_is_held_past_the_clock_by_the_engine():
    """The mistake itself: the engine's call site must name the contract.

    With ``occ_symbol`` dropped or blanked at the ``_run_exits`` call this
    position is sold on the stopwatch, because ``trend_favours("")`` is False.
    """
    eng, pf, lines = _look(CALL, move=+0.006)

    reason, detail = eng.last_exit_look[CALL]
    assert reason == str(ExitReason.HOLD), (
        f"the engine sold a call on the clock while the underlying rose "
        f"{+0.006:+.2%}: {reason} -- {detail}. The trend hold never saw which "
        f"contract it was judging.")
    assert "still moving this position's way" in detail, detail
    assert lines == [], f"nothing should have been closed: {lines}"
    assert [p.occ_symbol for p in pf.open_positions] == [CALL]


def test_a_put_riding_a_falling_underlying_is_held_past_the_clock_by_the_engine():
    """The right is read from the symbol, so a put must be judged as a put.

    A call-only test would pass against a call site that hard-coded any call's
    symbol; this one would not.
    """
    eng, pf, lines = _look(PUT, move=-0.006)

    reason, detail = eng.last_exit_look[PUT]
    assert reason == str(ExitReason.HOLD), (
        f"the engine sold a put on the clock while the underlying fell: "
        f"{reason} -- {detail}")
    assert "still moving this position's way" in detail, detail
    assert lines == [], lines
    assert [p.occ_symbol for p in pf.open_positions] == [PUT]


# ------------------------------------ requirement zero: the other direction
def test_a_call_against_a_falling_underlying_is_still_sold_on_the_clock():
    """The extension must never be granted for the wrong reason.

    Mirror of the hold above: same position, same age, same book, the trend
    reversed. The clock fires, and the engine acts on it.
    """
    eng, _pf, lines = _look(CALL, move=-0.006)

    reason, detail = eng.last_exit_look[CALL]
    assert reason == str(ExitReason.TIME), f"{reason} -- {detail}"
    assert len(lines) == 1 and "time" in lines[0], lines


def test_a_put_against_a_rising_underlying_is_still_sold_on_the_clock():
    eng, _pf, lines = _look(PUT, move=+0.006)

    reason, detail = eng.last_exit_look[PUT]
    assert reason == str(ExitReason.TIME), f"{reason} -- {detail}"
    assert len(lines) == 1 and "time" in lines[0], lines


def test_an_empty_trail_after_a_restart_sells_on_the_clock_in_the_engine():
    """The trail is in memory only. The degraded mode is the shorter hold."""
    pf = _held(CALL)
    eng = _engine(pf)
    assert eng.spot_trail.trend(NOW) is None
    lines = eng._run_exits(NOW, marks={CALL: MARK}, snapshot=_snap(CALL, NOW))

    reason, detail = eng.last_exit_look[CALL]
    assert reason == str(ExitReason.TIME), f"{reason} -- {detail}"
    assert len(lines) == 1, lines


# ------------------------------------------------ the whole cycle, end to end
def test_the_trend_hold_reaches_the_desk_through_tick():
    """From the chain the engine fetches to the exit it declines to take.

    The steps above feed the trail by hand. This one lets ``tick`` do it from
    each fetched snapshot's spot, so the writer (the ingest), the predicate
    (``should_exit`` inside ``_run_exits``) and the reader
    (``last_exit_look``, copied to the dashboard as ``exit_looks``) are all the
    production ones.
    """
    pf = _held(CALL)
    spots = iter([SPOT, SPOT * 1.002, SPOT * 1.004, SPOT * 1.006])
    eng = _engine(pf, fetch_chain=lambda at: _snap(CALL, at, next(spots)),
                  marks=lambda: {CALL: MARK},
                  ladder=_ladder(NOW - dt.timedelta(minutes=12)))
    for i in range(4):
        at = NOW - dt.timedelta(minutes=12) + dt.timedelta(minutes=4 * i)
        eng.ladder = _ladder(at)
        result = eng.tick(at)
        assert not result.errors, f"fixture: cycle at {at:%H:%M}: {result.errors}"

    trend = eng.spot_trail.trend(NOW)
    assert trend is not None and trend > 0.005, (
        f"tick did not feed the trail from the chain it fetched: {trend}")
    reason, detail = eng.last_exit_look[CALL]
    assert reason == str(ExitReason.HOLD), f"{reason} -- {detail}"
    assert "still moving this position's way" in detail, detail
    assert [p.occ_symbol for p in pf.open_positions] == [CALL]
