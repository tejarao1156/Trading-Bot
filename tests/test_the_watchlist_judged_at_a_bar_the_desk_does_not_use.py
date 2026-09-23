"""The watchlist and the potential box were a second, different decision.

BLIND-RUN-BCD-W5 survivors 52, 53, 54 and 55.

* ``/api/watchlist`` ranked at the module's ``ACT_THRESHOLD`` of 0.75 while the
  desk acts at ``learning_act_threshold`` (0.40 live), gated on a config it
  loaded itself rather than the bot's, and quoted the hold horizon off a fresh
  ``ExitRules()`` -- and ``_binding_constraint`` hard-coded the 0.75 into the
  "news at X%" sentence as well (52).
* ``/api/potential`` counted only ``week_table(limit=400)``, which drops a
  contract with no volume or more than 10% from spot, so a HELD contract could
  be missing from a box that promises "HELD first", and ``UNSCORED: 400``
  summed exactly to the truncation with nothing saying so (53).
* every ``/api/potential`` recomputed the whole watchlist the page had just
  fetched, twice per five-second poll, in the process running the loop (54).
* ``_learned_block`` drove the loop's shared SQLite connection without the
  lock every other reader of it holds (55).
"""
import datetime as dt

import pytest
from fastapi.testclient import TestClient

from tbot.compute import watchlist as wl
from tbot.config import load_config
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.risk.exits import ExitRules
from tbot.risk.portfolio import Portfolio, Position
from tbot.web import api
from tbot.web.api import DashboardState, create_app


def _state(snapshot, **cfg) -> DashboardState:
    config = load_config(env={})
    config.update({"learning_mode": True, "learning_act_threshold": 0.40, **cfg})
    st = DashboardState(config=config, portfolio=Portfolio(starting_cash=5000.0),
                        snapshot=snapshot)
    return st


# ------------------------------------------------------------------ 52
def test_the_watchlist_ranked_at_the_module_default_not_the_bar_in_force(
        snapshot, monkeypatch):
    seen = {}
    real_rank = api.rank_contracts

    def rank(*a, **kw):
        seen.setdefault("act_threshold", kw.get("act_threshold"))
        return real_rank(*a, **kw)

    real_build = wl.build_two_sided_watchlist

    def build(*a, **kw):
        seen["config"] = kw.get("config")
        seen["hold_hours"] = kw.get("hold_hours")
        seen["act_threshold_watch"] = kw.get("act_threshold")
        return real_build(*a, **kw)

    monkeypatch.setattr(api, "rank_contracts", rank)
    monkeypatch.setattr(wl, "build_two_sided_watchlist", build)
    st = _state(snapshot)
    st.exit_rules = ExitRules(max_hold_hours=3.0)
    body = TestClient(create_app(st)).get("/api/watchlist").json()
    assert body["available"], body
    assert seen["act_threshold"] == 0.40, "ranked at 0.75 while the desk acts at 0.40"
    assert seen["act_threshold_watch"] == 0.40
    assert seen["config"] is not None and seen["config"]["learning_act_threshold"] == 0.40
    assert seen["hold_hours"] == 3.0, "the hold horizon came from a fresh ExitRules()"
    assert body["hold_horizon_hours"] == 3.0


def _news_bound_watch(**kw):
    """One NEWS-bound contract through ``build_watchlist`` itself.

    Through the public builder, not ``_binding_constraint``: the bar has to be
    FORWARDED from the caller to the sentence, and a test that hands it to the
    inner function directly passes with the forwarding deleted.
    """
    from tests.test_watchlist import ASOF, SPOT, signal
    sig = signal(news_factor=0.30, flow_factor=1.0, precedent_factor=1.0,
                 regime_factor=1.0, data_factor=1.0)
    watches = wl.build_watchlist([sig], spot=SPOT, asof=ASOF, **kw)
    assert len(watches) == 1, "the fixture contract did not survive the gates"
    return watches[0]


def test_the_news_sentence_named_a_bar_nearly_twice_the_real_one():
    w = _news_bound_watch(act_threshold=0.40)
    assert w.trigger is wl.Trigger.NEWS
    assert w.detail.startswith("news at 40%"), (
        f"the desk acts at 0.40 and the sentence said {w.detail!r}")


def test_the_default_bar_is_unchanged_for_callers_that_pass_none():
    """The other direction: every existing caller keeps 0.75."""
    w = _news_bound_watch()
    assert w.detail.startswith("news at 75%"), w.detail


# ------------------------------------------------------------------ 53
def test_a_held_contract_the_week_table_dropped_was_missing_from_the_box(snapshot):
    st = _state(snapshot)
    # A contract with no volume today: week_table drops it on `volume > 0`.
    quiet = next(q for q in snapshot.quotes
                 if q.volume == 0 and q.mid is not None and q.mid > 0)
    pos = Position(occ_symbol=quiet.occ_symbol, quantity=1, avg_cost=quiet.mid,
                   opened_at=dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC),
                   venue="webull")
    st.portfolio.positions[pos.occ_symbol] = pos
    body = TestClient(create_app(st)).get("/api/potential").json()
    held = [r for r in body["rows"] if r["symbol"] == quiet.occ_symbol]
    assert held and held[0]["buy"]["state"] == "HELD", (
        "a held contract with no volume today vanished from 'HELD first'")


def test_the_potential_counts_say_what_they_covered(snapshot):
    body = TestClient(create_app(_state(snapshot))).get("/api/potential").json()
    u = body["universe"]
    assert u["chain"] == len(snapshot.quotes)
    assert u["counted"] == sum(body["counts"].values())
    assert "truncated" in u


# ------------------------------------------------------------------ 54
def test_the_potential_box_recomputed_the_watchlist_the_page_had_just_fetched(
        snapshot, monkeypatch):
    calls = {"n": 0}
    real = wl.build_two_sided_watchlist

    def counting(*a, **kw):
        calls["n"] += 1
        return real(*a, **kw)

    monkeypatch.setattr(wl, "build_two_sided_watchlist", counting)
    st = _state(snapshot)
    st.publish_cycle(CycleResult(at=dt.datetime(2026, 9, 3, 10, 0, tzinfo=ET),
                                 level=Level.L4_FULL, market_open=True),
                     marks={}, snapshot=snapshot, clusters=[])
    c = TestClient(create_app(st))
    c.get("/api/watchlist")
    c.get("/api/potential")
    c.get("/api/potential")
    assert calls["n"] == 1, "the same cycle's watchlist was rebuilt per request"
    st.publish_cycle(CycleResult(at=dt.datetime(2026, 9, 3, 10, 1, tzinfo=ET),
                                 level=Level.L4_FULL, market_open=True),
                     marks={}, snapshot=snapshot, clusters=[])
    c.get("/api/potential")
    assert calls["n"] == 2, "a new cycle must be recomputed, not served stale"


# ------------------------------------------------------------------ 55
def test_the_learned_block_read_the_shared_connection_without_its_lock(monkeypatch):
    from tbot.learning import learned_rate
    from tbot.storage.db import write_lock

    held = {}

    def rates(conn, **kw):
        held["owned"] = write_lock()._is_owned()
        return {}

    monkeypatch.setattr(learned_rate, "learned_rates", rates)
    st = DashboardState(config={}, conn=object())
    api._learned_block(st)
    assert held["owned"] is True, "the loop's connection was read without write_lock"


@pytest.fixture()
def snapshot(snapshot):
    """The captured chain, with at least one zero-volume quote to hold."""
    assert any(q.volume == 0 and q.mid for q in snapshot.quotes), \
        "the capture has no zero-volume contract"
    return snapshot
