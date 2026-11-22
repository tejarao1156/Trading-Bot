"""UIS-9 / M-5 (P21 wave 2, 21 Nov 2026): the chain router kept 1,200 s while the clamp said 300 s.

``app.build`` clamps ``max_chain_staleness_s`` to 300 s (design D3: Webull is real-time) and R9 reads
the clamped number. ``ChainRouter`` was built without ``max_age_s`` and kept its own default, 1,200
s, so ``/api/blockers`` said "past the 20-minute ceiling" where the rest of the system said five
minutes: two numbers for one limit. The trace (``docs/audit/research/UIS-9-chain-router-ceiling-
2026-11-21.md``): with ONE fetcher the same book and the same ``_publish`` reach the marks either
way (``get_chain`` publishes the selection's snapshot itself), the router's flags are read by no
decision, and no accepted in-session read in five sessions was older than 18 s. So the fix changes
the number the router reports and counts, and no book.

Every test builds the real application and drives the real ``get_chain`` (``engine.fetch_chain``)
with the one fetcher replaced by a stub book.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot import app as app_mod
from tbot.broker.base import Fill
from tbot.data.chain import ChainSnapshot
from tests.test_risk_rules import quote

SESSION = dt.datetime(2026, 11, 18, 16, 0, tzinfo=dt.UTC)         # 11:00 ET on a Wednesday
OCC = "TSLA261218C00400000"


def _app(tmp_path, **env):
    return app_mod.build({"TBOT_DATA_DIR": str(tmp_path / "data"), "TBOT_DRY_RUN": "true", **env})


def _book(age_s: float) -> ChainSnapshot:
    q = quote(occ_symbol=OCC, expiry=dt.date(2026, 12, 18), strike=400.0)
    return ChainSnapshot(source="webull_chain", snapshot_ts=SESSION - dt.timedelta(seconds=age_s),
                         ingest_ts=SESSION, spot=372.80, quotes=[q], publisher_stamped=True)


def _serve(app, snap: ChainSnapshot) -> None:
    """The one fetcher answers with ``snap``; ``get_chain`` and the router are the real ones."""
    router = app.dashboard.chain_router
    router.fetchers[:] = [(name, (lambda _now, s=snap: s)) for name, _ in router.fetchers]


@pytest.fixture()
def built(tmp_path):
    apps = []

    def make(**env):
        a = _app(tmp_path / f"a{len(apps)}", **env)
        apps.append(a)
        return a

    yield make
    for a in apps:
        a.close()


def test_the_router_ceiling_and_the_staleness_clamp_named_different_numbers(built):
    app = built(TBOT_MAX_CHAIN_STALENESS_S="1200")
    assert app.config["max_chain_staleness_s"] == 300.0, "premise: the D3 clamp moved the config"
    router = app.dashboard.chain_router
    assert router.max_age_s == app.config["max_chain_staleness_s"], (
        f"the router's ceiling is {router.max_age_s}s and R9's is "
        f"{app.config['max_chain_staleness_s']}s: two numbers for one limit")


def test_the_router_follows_the_config_it_is_given_not_a_constant(built):
    """A lower value (a row of 120) is the router's value too: it reads the config, not a literal."""
    app = built(TBOT_MAX_CHAIN_STALENESS_S="120")
    assert app.config["max_chain_staleness_s"] == 120.0
    assert app.dashboard.chain_router.max_age_s == 120.0


def test_a_book_between_300_and_1200_seconds_old_still_reached_the_marks(built):
    """The premise of UIS-9's recommendation, run: a book 600 s old is returned by ``get_chain``,
    published (a held contract is marked from it) and is the same book it was with the 1,200 s
    ceiling. It is past the router's ceiling now, and flagged so, which no decision reads."""
    app = built(TBOT_MAX_CHAIN_STALENESS_S="1200")
    snap = _book(600.0)
    _serve(app, snap)
    app.engine.portfolio.apply_fill(
        Fill(occ_symbol=OCC, quantity=1, price=snap.quotes[0].mid, fees=0.05,
             filled_at=SESSION - dt.timedelta(minutes=30), spread_at_fill=0.04,
             venue="simulator"), fill_key="held-1")

    got = app.engine.fetch_chain(SESSION)

    assert got is not None and got.snapshot_ts == snap.snapshot_ts, "the stale book was dropped"
    assert [q.occ_symbol for q in got.quotes] == [OCC]
    assert app.engine.marks() == {OCC: pytest.approx(snap.quotes[0].mid)}, (
        "the book did not reach the marks")
    last = app.dashboard.chain_router.last
    assert last.beyond_ceiling is True and last.ceiling_s == 300.0 and last.age_s == 600.0, last


def test_a_book_just_inside_the_ceiling_is_not_flagged(built):
    app = built(TBOT_MAX_CHAIN_STALENESS_S="1200")
    _serve(app, _book(299.0))
    assert app.engine.fetch_chain(SESSION) is not None
    last = app.dashboard.chain_router.last
    assert last.beyond_ceiling is False and last.ceiling_s == 300.0, last


def test_the_one_fetcher_router_reported_no_agreement_on_a_stale_book(built):
    """With one fetcher there is nothing to cross-check, fresh or stale, so ``agreement`` stays
    ``None`` and the confidence view (``app.py``'s reader of it) sees no change."""
    app = built(TBOT_MAX_CHAIN_STALENESS_S="1200")
    for age in (10.0, 600.0):
        _serve(app, _book(age))
        assert app.engine.fetch_chain(SESSION) is not None
        assert app.dashboard.chain_router.last.agreement is None, age
