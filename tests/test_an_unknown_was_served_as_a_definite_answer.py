"""The API answered a question nobody had asked yet, and answered it firmly.

BLIND-RUN-BCD-W5 survivors 9, 12, 26, 33, 38, 39, 44, 48, 61, 62, 63 and 66.
Each is the same shape seen from a different endpoint: an absent or stale
reading served as a definite one -- "market closed" before any cycle has
looked, a ceiling of 1.0 no ladder set, "not connected" for a venue nobody
checked, last cycle's signals as this cycle's, a freshness verdict taken off
the one clock known to be wrong. "Unknown is not zero" (CLAUDE.md section 2),
and "stale data is always visibly stale" (section 7).
"""
import datetime as dt
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.web import api
from tbot.web.api import DashboardState, _view_disagreement, create_app

TS = dt.datetime(2026, 9, 15, 14, 0, tzinfo=dt.UTC)
CFG = {"symbol": "TSLA", "capital": 1000.0, "dry_run": True,
       "max_position_fraction": 0.25, "max_cost_per_contract": 400.0,
       "max_chain_staleness_s": 1200}


def _snap(**kw) -> ChainSnapshot:
    q = OptionQuote(occ_symbol="TSLA260918C00350000", root="TSLA",
                    expiry=dt.date(2026, 9, 18), right="C", strike=350.0,
                    bid=2.04, ask=2.06, bid_size=5.0, ask_size=5.0, last=2.05,
                    volume=500.0, open_interest=1000.0, iv=0.5, delta=0.45,
                    gamma=0.01, theta=-0.1, vega=0.1)
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=TS, ingest_ts=TS,
                         spot=350.0, quotes=[q], **kw)


def _client(**kw) -> TestClient:
    return TestClient(create_app(DashboardState(config=dict(CFG), **kw)))


def _cycle(at=None, **kw) -> CycleResult:
    return CycleResult(at=at or dt.datetime.now(dt.UTC).astimezone(ET),
                       level=Level.L4_FULL, market_open=True, **kw)


# ------------------------------------------------------------ 61, 62, 63
def test_no_cycle_yet_was_served_as_market_closed():
    c = _client()
    assert c.get("/api/status").json()["market_open"] is None
    assert c.get("/api/blockers").json()["market_open"] is None


def test_a_cycle_that_looked_still_says_open_or_closed():
    st = DashboardState(config=dict(CFG))
    st.record_cycle(_cycle())
    assert TestClient(create_app(st)).get("/api/status").json()["market_open"] is True


def test_no_cycle_yet_was_served_a_confidence_ceiling_of_one():
    body = _client().get("/api/news").json()
    assert body["confidence_ceiling"] is None, "a ceiling no ladder set was served"


@pytest.mark.xfail(strict=True, reason=(
    "NOT FIXED in this change: tests/test_webull_panel.py::test_a_venue_nobody_"
    "has_checked_reads_as_connected, outside this change, pins connected is "
    "False. Strict, so it fails the day the field becomes None."))
def test_a_venue_nobody_checked_was_served_as_measured_disconnected():
    body = _client().get("/api/webull").json()
    assert body["connection"] == "unknown"
    assert body["connected"] is None, "'nobody checked' was served as False"


# ------------------------------------------------------------------ 66
@pytest.mark.parametrize("path", ["/api/cycles", "/api/trades",
                                  "/api/webull", "/api/signals", "/api/potential",
                                  "/api/refusals", "/api/news_to_trade"])
def test_a_zero_or_negative_limit_returned_everything_or_a_surprising_slice(path):
    c = _client()
    assert c.get(f"{path}?limit=0").status_code == 422, f"{path} took limit=0"
    assert c.get(f"{path}?limit=-2").status_code == 422, f"{path} took limit=-2"
    assert c.get(f"{path}?limit=1").status_code == 200


def test_the_page_limits_are_still_accepted():
    """The page asks for 200 trades (the one list of closed round trips), 400
    potential rows and 30 cycles; all must still work."""
    c = _client()
    assert c.get("/api/trades?limit=200").status_code == 200
    assert c.get("/api/potential?limit=400").status_code == 200
    assert c.get("/api/cycles?limit=30").status_code == 200


# ------------------------------------------------------------------- 9
def test_a_slower_configured_cycle_was_reported_as_a_dead_bot():
    st = DashboardState(config={**CFG, "cycle_seconds": 600})
    st.last_heartbeat = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=300)
    assert st.is_live, "a 600-second cadence went stale between two cycles"
    st.config["cycle_seconds"] = 60
    assert not st.is_live, "the default cadence lost its liveness bound"


# ------------------------------------------------------------------ 12
def test_a_torn_news_read_went_unflagged_on_a_cycle_that_fetched_no_chain():
    cycle = SimpleNamespace(at=TS, chain_contracts=0, clusters=309)
    why, current = _view_disagreement(cycle, None, [object()] * 308)
    assert why is not None and "309" in why, "the cluster tear was never checked"
    assert current is False


def test_a_no_chain_cycle_whose_parts_agree_is_not_a_tear():
    cycle = SimpleNamespace(at=TS, chain_contracts=0, clusters=2)
    assert _view_disagreement(cycle, None, [object()] * 2) == (None, False)


# ------------------------------------------------------------------ 48
def test_the_stale_flag_was_decided_on_the_assumed_age_not_the_floor(monkeypatch):
    monkeypatch.setattr(api, "_age_at_least_s", lambda snap, now: 22022.7)
    body = _client(snapshot=_snap(publisher_stamped=False,
                                  assumed_delay_s=900.0)).get("/api/market").json()
    assert body["data_age_s"] < 1200
    assert body["stale"] is True, "a book 6 hours old was served as not stale"


def test_a_fresh_book_is_not_called_stale(monkeypatch):
    monkeypatch.setattr(api, "_age_at_least_s", lambda snap, now: 900.0)
    body = _client(snapshot=_snap(publisher_stamped=False,
                                  assumed_delay_s=900.0)).get("/api/market").json()
    assert body["stale"] is False


# ------------------------------------------------------------------ 33
def test_data_accuracy_served_tradeable_for_a_book_past_its_staleness_bound(
        monkeypatch):
    monkeypatch.setattr(api, "_age_at_least_s", lambda snap, now: 22022.7)
    acc = _client(snapshot=_snap(publisher_stamped=False,
                                 assumed_delay_s=900.0)).get(
        "/api/confidence").json()["data_accuracy"]
    assert acc["age_at_least_s"] == 22022.7
    assert acc["tradeable"] is False


# ------------------------------------------------------------------ 26
def test_a_cross_venue_round_trip_was_split_out_as_a_real_venue(monkeypatch):
    trips = [SimpleNamespace(venue="webull->simulator", gross=-64.0, fees=1.08),
             SimpleNamespace(venue="webull", gross=170.0, fees=0.97)]
    # `read_round_trips`, not `load_round_trips`: api-2#7 swapped every reader
    # over to the honest function, which distinguishes a read failure (`None`)
    # from a genuinely empty ledger (`([], [])`).
    monkeypatch.setattr(api, "read_round_trips", lambda conn: (trips, []))
    rows = {r["venue"]: r for r in api._realised_by_venue(object())}
    assert rows["webull->simulator"]["simulated"] is True
    assert rows["webull->simulator"]["cross_venue"] is True
    assert rows["webull"]["simulated"] is False
    assert rows["webull"]["cross_venue"] is False
    assert next(iter(rows)) == "webull", "a cross-venue artifact sorted with the venues"


# ------------------------------------------------------------------ 39
# (Survivor 39, the no-ledger closed list changing zone, went with
# `/api/closed`: every `/api/trades` row is a ledger row in Eastern
# (`RoundTrip.as_row`), so there is no book-derived list left to differ.)


# ------------------------------------------------------------------ 38
class _Series:
    def __init__(self, last):
        self.bars = [SimpleNamespace(ts=last, close=350.0)]


def test_a_forecast_and_a_chart_read_carried_no_age(monkeypatch):
    # Frozen at 14:00 ET on a session day: staleness is decided in SESSION time (WB-E), so
    # a bar ten hours old is stale because it is an old session's, and a test on the wall
    # clock would pass on a weekday afternoon and fail on a Sunday.
    from freezegun import freeze_time

    now = dt.datetime(2026, 10, 1, 14, 0, tzinfo=ET)
    last = now - dt.timedelta(hours=10)
    st = DashboardState(config=dict(CFG))
    st.intraday = _Series(last)
    st.forecast = SimpleNamespace(spot=350.0, volatility=0.001)
    st.regime = SimpleNamespace(
        momentum="flat", extension="neutral", rsi=50.0, macd_line=0.0,
        macd_signal=0.0, macd_histogram=0.0, just_crossed=None, bars_used=250,
        describe=lambda: "d", factor=lambda d: (1.0, "neutral"))
    c = TestClient(create_app(st))
    for path in ("/api/forecast", "/api/regime"):
        with freeze_time(now):
            body = c.get(path).json()
        assert body["last_bar_at"] == last.isoformat(), path
        assert body["last_bar_age_s"] >= 36000 - 5, path
        assert body["stale"] is True, path


def test_a_fresh_bar_is_not_called_stale():
    st = DashboardState(config=dict(CFG))
    st.intraday = _Series(dt.datetime.now(dt.UTC) - dt.timedelta(minutes=4))
    st.forecast = SimpleNamespace(spot=350.0, volatility=0.001)
    assert TestClient(create_app(st)).get("/api/forecast").json()["stale"] is False


# ------------------------------------------------------------------ 44
def _signal(occ="TSLA260918C00350000", conf=0.6):
    row = SimpleNamespace(occ_symbol=occ, strike=350.0, right="C",
                          expiry=dt.date(2026, 9, 18), dte=3, cost=205.0)
    return SimpleNamespace(
        row=row, direction="up", confidence=conf, news_factor=0.8,
        conviction_factor=1.0, flow_factor=0.85, precedent_factor=1.0,
        regime_factor=1.0, data_factor=0.9, carried_by="news", agreement=1,
        action="buy", quantity=1, reasons=[], blockers=[], is_actionable=True)


def _publish(st, *, propose: bool):
    if propose:
        st.signals = [_signal()]
        st.signals_at = dt.datetime.now(dt.UTC)
        st.signals_threshold = 0.4
    st.publish_cycle(_cycle(), marks={}, snapshot=st.snapshot, clusters=[])


def test_last_cycles_signals_were_served_as_this_cycles():
    """``state.signals`` is written only when ``propose`` reaches the ranker;
    every early return and every engine halt left the previous list standing,
    and ``/api/signals`` served it as this cycle's."""
    st = DashboardState(config=dict(CFG), snapshot=_snap())
    _publish(st, propose=True)
    c = TestClient(create_app(st))
    assert c.get("/api/signals").json()["actionable"] == 1
    _publish(st, propose=False)
    body = c.get("/api/signals").json()
    assert body["signals"] == [], "a ranking from an earlier cycle served as this one's"
    assert "earlier cycle" in body["note"]
    assert body["last_ranked_at"] is not None


def test_a_stale_signal_does_not_paint_a_contract_buying():
    from tbot.config import DEFAULTS

    st = DashboardState(config={**DEFAULTS, **CFG}, snapshot=_snap())
    _publish(st, propose=True)
    c = TestClient(create_app(st))
    fresh = c.get("/api/contracts").json()["week"]
    assert any(r["buy"]["state"] in ("BUYING", "HELD", "CLOSE") or
               r["buy"].get("confidence") for r in fresh), \
        "the fixture never painted anything, so the stale case proves nothing"
    _publish(st, propose=False)
    stale = c.get("/api/contracts").json()["week"]
    assert all(r["buy"].get("confidence") is None for r in stale), \
        "a signal from an earlier cycle still scored a row"


def test_the_proposer_clear_and_the_publish_witness_disagreed_about_a_quiet_cycle():
    """Two fixes for one symptom, merged separately, driven together.

    The real ``app._make_proposer`` clears ``state.signals`` on entry (so an
    early return inside ``propose`` publishes nothing, stamped with its cycle),
    and ``publish_cycle`` withholds a list that ``propose`` never rebound (a
    cycle that never called it). Composed, they must give three answers:

    1. a ranking cycle serves its ranking;
    2. a cycle that never proposed withholds the previous ranking and says so;
    3. a cycle whose ``propose`` returned early is a quiet cycle of its own --
       NOT "an earlier cycle's ranking withheld", and stamped with this cycle.

    Either fix alone gets one of 2 and 3 wrong: without the witness, step 2
    serves cycle 1's rows as current; without the clear, step 3 reports the
    engine as never having proposed, which it did.
    """
    from tbot.app import _make_proposer
    from tbot.config import load_config
    from tests.test_entry_selection import DAY, SPOT, _book, _cluster, _quote
    from tests.test_entry_selection import TS as ETS

    front, back = DAY + dt.timedelta(days=8), DAY + dt.timedelta(days=15)
    cfg = load_config(env={}) | {"signal_desk_enabled": False}
    st = DashboardState(config=cfg)
    proposer = _make_proposer(cfg, st)
    client = TestClient(create_app(st))

    def cycle(at, quotes, *, propose):
        snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=at, ingest_ts=at,
                             spot=SPOT, quotes=quotes, publisher_stamped=True)
        result = CycleResult(at=at, level=Level.L4_FULL, market_open=True)
        if propose:
            proposer(snap, [_cluster()], result)
        st.publish_cycle(result, marks={}, snapshot=snap, clusters=[])
        return client.get("/api/signals").json()

    tradeable = _book((front, 0.45), (back, 0.45),
                      buy=[_quote(390.0, "P", front, bid=1.49, ask=1.51,
                                  delta=-0.22, theta=-0.10),
                           _quote(385.0, "P", back, bid=1.49, ask=1.51,
                                  delta=-0.25, theta=-0.08)])
    first = cycle(ETS, tradeable, propose=True)
    assert first["signals"], "the fixture ranked nothing; this proves nothing"

    halted = cycle(ETS + dt.timedelta(minutes=5), tradeable, propose=False)
    assert halted["signals"] == [], "a ranking from an earlier cycle served as this one's"
    assert "earlier cycle" in halted["note"]

    quiet_at = ETS + dt.timedelta(minutes=10)
    anchors_only = _book((front, 0.45), (back, 0.45), buy=[])
    quiet = cycle(quiet_at, anchors_only, propose=True)
    assert quiet["signals"] == []
    assert "earlier cycle" not in quiet["note"], (
        "a cycle whose propose ran and ranked nothing was reported as one that "
        "never proposed")
    assert quiet["last_ranked_at"] == quiet_at.isoformat(), (
        "the quiet cycle's empty ranking is not stamped with its own cycle")
