"""Money confidence (MC-1): the number at the top of the dashboard.

docs/audit/DESIGN-money-confidence-2026-09-29.md. "The probability that a
strategy's true average profit per trading day is above zero, after fees" from
CLOSED round trips at a REAL venue, one Eastern market date per observation.

Every test is named after the mistake it guards and was mutation-proven: the
defect reinstated, the named test watched failing, the code restored.
"""
from __future__ import annotations

import datetime as dt
import math
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from tbot.learning.money_confidence import (
    FLOOR_DAYS,
    REAL_MONEY_BAR,
    money_confidence,
)
from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate
from tbot.storage.roundtrips import RoundTrip
from tbot.web.api import DashboardState, create_app
from tests.test_closed_trades_panel import OCC, _open, _pair


def trip(day: dt.date, net: float, *, hour: int = 11, minute: int = 0,
         strategy: str | None = "opening_drive", venue: str | None = "webull",
         exit_venue: str | None = "same", counts: bool = True) -> RoundTrip:
    """One closed round trip whose net (after fees) is exactly ``net``."""
    closed = dt.datetime(day.year, day.month, day.day, hour, minute, tzinfo=ET)
    fees = 0.10
    return RoundTrip(
        occ_symbol=OCC, quantity=1, entry_price=1.00,
        exit_price=1.00 + (net + fees) / 100.0,
        entry_fees=fees / 2, exit_fees=fees / 2,
        opened_at=closed - dt.timedelta(minutes=30), closed_at=closed,
        why_bought={"strategy": strategy, "carried_by": "unknown"},
        entry_venue=venue,
        exit_venue=venue if exit_venue == "same" else exit_venue,
        counts_toward_mandate=counts)


def d(n: int) -> dt.date:
    """The n-th calendar day from 2026-08-03 (a Monday); weekends are fine here,
    the module counts distinct dates and asks no calendar."""
    return dt.date(2026, 8, 3) + dt.timedelta(days=n)


def days_of(values: list[float], **kw) -> list[RoundTrip]:
    return [trip(d(i), v, **kw) for i, v in enumerate(values)]


# ------------------------------------------------------------ the counter-cases
def test_a_single_lucky_day_read_as_confidence():
    """One +$228 day (mean reversion, 18 Sep) is not high confidence.

    It must read 'not enough days yet (1 of 30)': no probability at all (one day
    has no spread), status insufficient, never eligible -- even against a bar of
    zero.
    """
    out = money_confidence([trip(d(0), 228.0, strategy="mean_reversion")])
    e = out["strategies"]["mean_reversion"]
    assert (e["n_days"], e["days_needed"]) == (1, FLOOR_DAYS - 1)
    assert e["p"] is None
    assert e["status"] == "insufficient"
    assert out["all"]["status"] == "insufficient"
    zero_bar = money_confidence([trip(d(0), 228.0)], bar=0.0)
    assert zero_bar["all"]["status"] == "insufficient"


def test_trades_on_one_day_were_counted_as_independent():
    """Six trips on 28 Sep are ONE day (net -$31.72), not six observations."""
    nets = [-10.0, 4.0, -8.5, -12.0, 3.0, 11.28 - 19.5]
    trips = [trip(dt.date(2026, 9, 28), v, hour=10 + i % 5, minute=i)
             for i, v in enumerate(nets)]
    out = money_confidence(trips)
    assert out["all"]["n_days"] == 1
    assert out["all"]["total"] == pytest.approx(sum(nets), abs=0.005)
    # The strategy the page leads with: its one day is the SUM of the six
    # trips (-31.72), not the last of them (-8.20).
    one = out["strategies"]["opening_drive"]
    assert one["n_days"] == 1
    assert one["total"] == pytest.approx(sum(nets), abs=0.005)
    assert one["mean_per_day"] == pytest.approx(sum(nets), abs=1e-3)
    # And the same six trips over three days are three observations, each the
    # sum of its own two -- overall AND per strategy.
    spread = [trip(d(i // 2), v) for i, v in enumerate(nets)]
    out3 = money_confidence(spread)
    assert out3["all"]["n_days"] == 3
    assert out3["all"]["mean_per_day"] == pytest.approx(sum(nets) / 3, abs=1e-3)
    per = out3["strategies"]["opening_drive"]
    assert per["n_days"] == 3
    assert per["total"] == pytest.approx(sum(nets), abs=0.005)
    assert per["mean_per_day"] == pytest.approx(sum(nets) / 3, abs=1e-3)


def test_the_simulated_trip_counted_toward_money_confidence():
    """The simulated 14 Sep trip (-$65.08) never counts, however it is labelled.

    Three routes to the same mistake: Rule M's own flag (a ledger with a real
    venue), a positively simulated leg on a trip whose flag defaulted True, and a
    trip with no venue at all -- which is no evidence of a real fill.
    """
    real = [trip(d(0), 20.0), trip(d(1), 30.0)]
    flagged = trip(d(2), -65.08, venue="webull", counts=False)   # Rule M's own flag
    unflagged_sim = trip(d(3), -65.08, venue="simulator")
    half_sim = trip(d(4), -65.08, venue="webull", exit_venue="simulator")
    no_venue = trip(d(5), -65.08, venue=None)
    out = money_confidence([*real, flagged, unflagged_sim, half_sim, no_venue])
    assert out["all"]["n_days"] == 2
    assert out["all"]["total"] == pytest.approx(50.0, abs=0.005)
    assert out["skipped"] == 0     # excluded history is not "malformed"


def test_an_open_position_counted_as_profit():
    """Realised only. A row that is not a finished round trip is skipped and
    counted, never guessed at -- and an open position in a real ledger, read
    through the endpoint, adds no day."""
    open_row = SimpleNamespace(
        counts_toward_mandate=True, entry_venue="webull", exit_venue="webull",
        why_bought={"strategy": "opening_drive"}, closed_at=None,
        exit_price=None, net=150.0)
    # An open row that even carries a timestamp and a mark-to-market "net": it
    # has no exit, so it is not a round trip.
    marked = SimpleNamespace(
        counts_toward_mandate=True, entry_venue="webull", exit_venue="webull",
        why_bought={"strategy": "opening_drive"}, exit_price=None, net=150.0,
        closed_at=dt.datetime(2026, 8, 5, 11, 0, tzinfo=ET))
    out = money_confidence([trip(d(0), 10.0), open_row, marked])
    assert out["all"]["n_days"] == 1
    assert out["all"]["total"] == pytest.approx(10.0, abs=0.005)
    assert out["skipped"] == 2


def test_an_open_position_in_the_ledger_added_a_day_to_the_endpoint(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    _pair(conn, OCC, "a", buy_at=dt.datetime(2026, 9, 22, 10, 0, tzinfo=ET),
          sell_at=dt.datetime(2026, 9, 22, 11, 0, tzinfo=ET))
    _open(conn, "TSLA260928P00355000", "b",
          at=dt.datetime(2026, 9, 23, 10, 0, tzinfo=ET))
    body = _client(conn).get("/api/money_confidence").json()
    assert body["available"] is True
    assert body["all"]["n_days"] == 1
    assert body["all"]["total"] == pytest.approx(49.9, abs=0.005)


def test_the_utc_date_split_a_trading_day():
    """At 21:34 Eastern the UTC date is already tomorrow. Two closes on one
    Eastern day, one of them after 20:00 Eastern, are one day -- not two."""
    day = dt.date(2026, 9, 14)
    late = trip(day, 5.0, hour=21, minute=34)
    assert late.closed_at.astimezone(dt.UTC).date() != day     # the trap is set
    morning = trip(day, 7.0, hour=10)
    out = money_confidence([late, morning])
    assert out["all"]["n_days"] == 1
    assert out["all"]["total"] == pytest.approx(12.0, abs=0.005)


def test_money_confidence_disagrees_with_a_hand_computation():
    """Four days: +10, -4, +6, +8.

    mean 5; deviations 5, -9, 1, 3; sum of squares 116; variance 116/3;
    sd = 6.2183; se = sd/2 = 3.1091; t = 1.6081 on 3 degrees of freedom.
    For df = 3 the t CDF has a closed form,

        F(t) = 1/2 + (1/pi) * ( t/(sqrt(3)(1 + t^2/3)) + atan(t/sqrt(3)) )

    which is a different route from ``scipy.stats.t.cdf``. It gives 0.8969
    (a recalled 0.8071 was wrong; t = 1.608 sits just under the df=3 90th
    percentile, 1.638, so about 0.90 is right).
    """
    values = [10.0, -4.0, 6.0, 8.0]
    mean = sum(values) / 4
    sd = math.sqrt(sum((v - mean) ** 2 for v in values) / 3)
    t = mean / (sd / 2)
    by_hand = 0.5 + (1 / math.pi) * (
        t / (math.sqrt(3) * (1 + t * t / 3)) + math.atan(t / math.sqrt(3)))
    assert by_hand == pytest.approx(0.8969, abs=5e-4)     # the arithmetic above
    out = money_confidence(days_of(values), floor_days=4)
    e = out["all"]
    assert e["n_days"] == 4
    assert e["mean_per_day"] == pytest.approx(5.0, abs=1e-3)
    assert e["total"] == pytest.approx(20.0, abs=0.005)
    assert e["p"] == pytest.approx(by_hand, abs=1e-5)
    # 0.8969 clears a 0.70 bar with the floor met -> eligible; below the real
    # 30-day floor the same numbers are only a reading.
    assert e["status"] == "eligible_for_review"
    assert money_confidence(days_of(values))["all"]["status"] == "insufficient"


# ------------------------------------------------------------------ the floor
def test_a_strategy_was_eligible_below_the_thirty_day_floor():
    """p is 0.99+ at 29 winning days and the strategy is still not eligible."""
    wins = [10.0 + (i % 3) for i in range(FLOOR_DAYS - 1)]
    e = money_confidence(days_of(wins))["all"]
    assert e["n_days"] == FLOOR_DAYS - 1 and e["p"] > 0.99
    assert e["status"] == "insufficient"
    assert e["days_needed"] == 1
    at_floor = money_confidence(days_of([*wins, 11.0]))["all"]
    assert at_floor["n_days"] == FLOOR_DAYS
    assert at_floor["status"] == "eligible_for_review"


def test_a_probability_exactly_at_the_bar_was_below_it():
    """Eligible is p >= bar, inclusive."""
    values = [10.0, -4.0, 6.0, 8.0]
    p = money_confidence(days_of(values), floor_days=4)["all"]["p"]
    at = money_confidence(days_of(values), floor_days=4, bar=p)["all"]
    above = money_confidence(days_of(values), floor_days=4, bar=p + 1e-3)["all"]
    assert at["status"] == "eligible_for_review"
    assert above["status"] == "below_bar"


def test_a_losing_strategy_with_the_days_behind_it_read_as_a_finding_for_review():
    losses = [-5.0 - (i % 4) for i in range(FLOOR_DAYS)]
    e = money_confidence(days_of(losses))["all"]
    assert e["p"] < 0.01
    assert e["status"] == "below_bar"


def test_the_real_money_bar_is_the_operators_seventy_percent():
    assert REAL_MONEY_BAR == 0.70 and FLOOR_DAYS == 30


# ---------------------------------------------------------- unknown, not zero
def test_identical_days_divided_by_a_zero_spread():
    """sd = 0: 1.0 / 0.0 / 0.5 by the sign of the mean. Never NaN, never a raise."""
    win = money_confidence(days_of([5.0, 5.0, 5.0]), floor_days=3)["all"]
    loss = money_confidence(days_of([-5.0, -5.0, -5.0]), floor_days=3)["all"]
    flat = money_confidence(days_of([0.0, 0.0, 0.0]), floor_days=3)["all"]
    assert (win["p"], loss["p"], flat["p"]) == (1.0, 0.0, 0.5)
    for e in (win, loss, flat):
        assert not math.isnan(e["p"])


def test_no_trips_is_not_a_probability_of_one_half():
    out = money_confidence([])
    assert out["all"]["p"] is None and out["all"]["n_days"] == 0
    assert out["all"]["mean_per_day"] is None
    assert out["strategies"] == {} and out["skipped"] == 0
    assert out["all"]["status"] == "insufficient"


def test_a_malformed_row_stopped_the_count_or_was_dropped_silently():
    naive = RoundTrip(
        occ_symbol=OCC, quantity=1, entry_price=1.0, exit_price=1.1,
        entry_fees=0.0, exit_fees=0.0,
        opened_at=dt.datetime(2026, 8, 4, 10, 0),
        closed_at=dt.datetime(2026, 8, 4, 11, 0),          # naive: an error
        why_bought={"strategy": "opening_drive"}, entry_venue="webull",
        exit_venue="webull")
    nan_net = RoundTrip(
        occ_symbol=OCC, quantity=1, entry_price=1.0, exit_price=math.nan,
        entry_fees=0.0, exit_fees=0.0, opened_at=trip(d(2), 0).opened_at,
        closed_at=trip(d(2), 0).closed_at, why_bought={"strategy": "x"},
        entry_venue="webull", exit_venue="webull")
    out = money_confidence([trip(d(0), 3.0), naive, nan_net, object(), None])
    assert out["all"]["n_days"] == 1
    assert out["skipped"] >= 2
    assert not math.isnan(out["all"]["total"])


def test_the_module_raised_on_garbage_instead_of_saying_so():
    out = money_confidence(5)          # not iterable
    assert out["all"]["status"] == "insufficient" and "error" in out


# ------------------------------------------------------------- the strategies
def test_strategy_falls_back_to_carried_by_then_unattributed():
    a = trip(d(0), 1.0, strategy="opening_drive")
    b = RoundTrip(
        occ_symbol=OCC, quantity=1, entry_price=1.0, exit_price=1.05,
        entry_fees=0.0, exit_fees=0.0, opened_at=a.opened_at, closed_at=a.closed_at,
        why_bought={"strategy": None, "carried_by": "mean_reversion"},
        entry_venue="webull", exit_venue="webull")
    c = RoundTrip(
        occ_symbol=OCC, quantity=1, entry_price=1.0, exit_price=1.05,
        entry_fees=0.0, exit_fees=0.0, opened_at=a.opened_at, closed_at=a.closed_at,
        why_bought={"strategy": None, "carried_by": "unknown"},
        entry_venue="webull", exit_venue="webull")
    out = money_confidence([a, b, c])
    assert set(out["strategies"]) == {"opening_drive", "mean_reversion",
                                      "unattributed"}
    assert out["all"]["n_days"] == 1                      # one shared day
    assert out["all"]["total"] == pytest.approx(1.0 + 5.0 + 5.0, abs=0.01)


def test_a_days_pnl_was_counted_under_the_wrong_strategy():
    """Two strategies trading the same day are one observation each, and the
    overall entry is the sum of both, not either alone."""
    out = money_confidence([trip(d(0), 10.0, strategy="a"),
                            trip(d(0), -4.0, strategy="b"),
                            trip(d(1), 6.0, strategy="a")])
    assert out["strategies"]["a"]["n_days"] == 2
    assert out["strategies"]["a"]["total"] == pytest.approx(16.0, abs=0.005)
    assert out["strategies"]["b"]["n_days"] == 1
    assert out["all"]["n_days"] == 2
    assert out["all"]["total"] == pytest.approx(12.0, abs=0.005)


# ---------------------------------------------------------------- the endpoint
def _client(conn) -> TestClient:
    return TestClient(create_app(DashboardState(
        config={"symbol": "TSLA", "capital": 1000.0, "dry_run": True},
        conn=conn)))


def test_the_endpoint_read_the_ledger_differently_from_api_trades(tmp_path):
    """Same trips in, same days out: the simulated pair is not counted, the
    Webull pair is, and the endpoint says when it was made."""
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    _pair(conn, OCC, "w", buy_at=dt.datetime(2026, 9, 22, 10, 0, tzinfo=ET),
          sell_at=dt.datetime(2026, 9, 22, 11, 0, tzinfo=ET), venue="webull")
    _pair(conn, OCC, "s", buy_at=dt.datetime(2026, 9, 23, 10, 0, tzinfo=ET),
          sell_at=dt.datetime(2026, 9, 23, 11, 0, tzinfo=ET), venue="simulator")
    client = _client(conn)
    trades = client.get("/api/trades").json()
    assert trades["count"] == 2
    body = client.get("/api/money_confidence").json()
    assert body["available"] is True
    assert body["all"]["n_days"] == 1
    as_of = dt.datetime.fromisoformat(body["as_of"])
    assert abs((dt.datetime.now(dt.UTC) - as_of).total_seconds()) < 60
    # The stamp is Eastern, not merely aware: a UTC stamp is aware too, and
    # would print tomorrow's date after 20:00 Eastern (CLAUDE.md section 1).
    assert as_of.utcoffset() == dt.datetime.now(ET).utcoffset()
    assert as_of.utcoffset() != dt.timedelta(0)
    assert not body["as_of"].endswith(("+00:00", "Z"))


def test_an_unreadable_ledger_was_served_as_no_days_yet():
    state = DashboardState(config={"symbol": "TSLA", "capital": 1000.0})
    assert state.conn is None
    body = TestClient(create_app(state)).get("/api/money_confidence").json()
    assert body["available"] is False
    closed = connect(":memory:")
    closed.close()
    state2 = DashboardState(config={"symbol": "TSLA", "capital": 1000.0},
                            conn=closed)
    body2 = TestClient(create_app(state2)).get("/api/money_confidence").json()
    assert body2["available"] is False and "n_days" not in body2.get("all", {})
