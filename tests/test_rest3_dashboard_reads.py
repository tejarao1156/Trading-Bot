"""REST3-3: regression tests, one per BLIND-RUN-REST3.json survivor.

Each test is named after the mistake it reproduces. Owned files only:
src/tbot/web/api.py, src/tbot/web/static/index.html,
src/tbot/data/chain_router.py, src/tbot/compute/confidence.py,
src/tbot/compute/forecast.py, src/tbot/compute/flow.py,
src/tbot/compute/gex.py, src/tbot/storage/history.py,
src/tbot/storage/roundtrips.py.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import pytest
from fastapi.testclient import TestClient

from tbot.config import DEFAULTS
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.risk.portfolio import Portfolio, Position
from tbot.storage.db import connect, migrate
from tbot.storage.history import record_snapshot
from tbot.web.api import DashboardState, create_app
from tests.conftest import SNAP_ASOF

NOW = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)


def _cycle(**kw) -> CycleResult:
    base = dict(at=NOW, level=Level.L4_FULL, market_open=True)
    base.update(kw)
    return CycleResult(**base)


def _cfg(**overrides) -> dict:
    """The full shipped defaults, so a route that reads any config key
    (``affordable_cap``'s ``max_position_fraction`` among them) does not
    raise a ``KeyError`` a hand-picked subset of keys would hide."""
    cfg = dict(DEFAULTS)
    cfg.update(symbol="TSLA", capital=5000.0, dry_run=True)
    cfg.update(overrides)
    return cfg


@pytest.fixture()
def db(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


# --------------------------------------------------------------------------
# compute-market#6 (survivors[34]): gex tenor called with no clock, so the
# stored/served flip was one figure for the whole session.
# --------------------------------------------------------------------------
def test_gex_history_flip_used_whole_calendar_days_not_the_snapshot_clock(db, snapshot):
    """``_gex_row`` called ``gamma_profile`` with no ``now``, flooring tenor to
    whole calendar days. Holding every quote fixed and moving only the
    observation instant must move the recorded flip, the way
    ``read_gamma_regime`` (the trading path) already does -- see
    ``test_the_flip_counted_whole_calendar_days_and_ignored_the_session_clock``
    in ``test_gex_flow.py`` for the reference figures.
    """
    morning = dataclasses.replace(
        snapshot, snapshot_ts=dt.datetime(2026, 9, 3, 9, 45, tzinfo=ET))
    close = dataclasses.replace(
        snapshot, snapshot_ts=dt.datetime(2026, 9, 3, 15, 55, tzinfo=ET))

    assert record_snapshot(db, morning, SNAP_ASOF, cycle_s=60)
    assert record_snapshot(db, close, SNAP_ASOF, cycle_s=60)

    rows = {r["snapshot_ts"]: r["zero_gamma_level"]
            for r in db.execute("SELECT snapshot_ts, zero_gamma_level FROM gex_levels")}
    early = rows[morning.snapshot_ts.isoformat()]
    late = rows[close.snapshot_ts.isoformat()]
    assert early is not None and late is not None
    # Whole-calendar-day tenor depends only on `asof` and `q.expiry`, both
    # identical for these two rows, so the pre-fix flip is byte-identical
    # regardless of the six hours between them. A continuous clock must move
    # it.
    assert late != early, "six hours of decay must move the recorded flip"


def test_api_market_flip_used_whole_calendar_days_not_the_snapshot_clock(snapshot):
    """Same defect, at ``/api/market``: the served flip must reflect the
    snapshot's own observation instant, not fall back to whole days.
    """
    morning = dataclasses.replace(
        snapshot, snapshot_ts=dt.datetime(2026, 9, 3, 9, 45, tzinfo=ET))
    close = dataclasses.replace(
        snapshot, snapshot_ts=dt.datetime(2026, 9, 3, 15, 55, tzinfo=ET))

    def _flip(snap):
        st = DashboardState(
            config={"symbol": "TSLA", "capital": 5000.0, "dry_run": True},
            portfolio=Portfolio(starting_cash=5000.0), snapshot=snap)
        client = TestClient(create_app(st))
        body = client.get("/api/market").json()
        assert body["available"] is True
        return body["gex"]["flip"]

    early = _flip(morning)
    late = _flip(close)
    assert early is not None and late is not None
    assert late != early, "six hours of decay must move the served flip"


# --------------------------------------------------------------------------
# compute-market#15 (survivors[36]): interval_flow, the honest computation,
# had no caller anywhere under src/ or scripts/; /api/market always served
# compute_flow's cumulative-volume approximation.
# --------------------------------------------------------------------------
def test_api_market_served_the_cumulative_approximation_with_a_pairable_prior_cycle(snapshot):
    """A second cycle from the same source, in order, same market date, must
    make ``/api/market`` compute the true interval flow rather than
    cumulative volume times the current mid -- the exact gap
    ``compute_flow``'s own docstring warns about.
    """
    grown = dataclasses.replace(
        snapshot,
        snapshot_ts=snapshot.snapshot_ts + dt.timedelta(minutes=5),
        quotes=[dataclasses.replace(q, volume=q.volume + 10) for q in snapshot.quotes],
    )
    st = DashboardState(
        config={"symbol": "TSLA", "capital": 5000.0, "dry_run": True},
        portfolio=Portfolio(starting_cash=5000.0))
    st.publish_cycle(_cycle(), marks={}, snapshot=snapshot, clusters=[])
    st.publish_cycle(_cycle(), marks={}, snapshot=grown, clusters=[])

    client = TestClient(create_app(st))
    body = client.get("/api/market").json()
    assert body["available"] is True
    assert body["flow"]["kind"] == "interval", (
        "a pairable prior cycle must be used for the honest interval "
        "computation, not silently dropped in favour of the cumulative one"
    )
    # The served number must be `interval_flow`'s own total, not
    # `compute_flow`'s cumulative approximation over the same (grown) book.
    from tbot.compute.flow import compute_flow as _cf
    from tbot.compute.flow import interval_flow as _iflow
    expected = _iflow(snapshot, grown, SNAP_ASOF, max_dte=7).total_premium
    cumulative_total = _cf(grown, SNAP_ASOF, max_dte=7).total_premium
    assert body["flow"]["total_premium"] == pytest.approx(expected)
    assert expected < cumulative_total, (
        "ten contracts of interval volume per row must price far below "
        "the grown book's full cumulative volume"
    )


def test_api_market_falls_back_to_cumulative_flow_with_no_pairable_prior_cycle(snapshot):
    """First cycle after a restart, or a source switch: no prior to pair
    with, so the served number must be the (labelled) cumulative
    approximation, never a crash and never silently invented.
    """
    st = DashboardState(
        config={"symbol": "TSLA", "capital": 5000.0, "dry_run": True},
        portfolio=Portfolio(starting_cash=5000.0))
    st.publish_cycle(_cycle(), marks={}, snapshot=snapshot, clusters=[])

    client = TestClient(create_app(st))
    body = client.get("/api/market").json()
    assert body["available"] is True
    assert body["flow"]["kind"] == "cumulative"


# --------------------------------------------------------------------------
# compute-market#18 (survivors[37]): the watchlist, the confidence panels and
# chain_router's source selection scored the same snapshot over DEFAULT_BAND
# instead of the operator's configured single_leg_delta_min/_max.
# --------------------------------------------------------------------------
# Truly empty on any book: `TradeableBand.from_config` fixes `dte_min` at
# `TENOR_FLOOR_DTE` (1), so `max_dte=0` makes `dte_min > dte_max` -- an
# impossible range regardless of delta or of what the book happens to
# quote -- forcing `assess_data`'s whole-book fallback and proving the
# configured band, not DEFAULT_BAND, was actually used.
_EMPTY_BAND_CFG = dict(max_dte=0)


def test_api_confidence_scored_default_band_not_the_configured_one(snapshot):
    """``/api/confidence`` must score the operator's tuned band.

    With the shipped defaults the band holds real contracts and `notes`
    describes coverage "over the ... contract(s) inside the tradeable band".
    With the empty-band config nothing qualifies, so `notes` must instead
    say "no contract is inside the tradeable band" -- proof this endpoint
    used the *configured* band, not the module's ``DEFAULT_BAND`` (which
    does hold contracts on this same book).
    """
    default_state = DashboardState(
        config=_cfg(), portfolio=Portfolio(starting_cash=5000.0),
        snapshot=snapshot)
    narrow_state = DashboardState(
        config=_cfg(**_EMPTY_BAND_CFG),
        portfolio=Portfolio(starting_cash=5000.0), snapshot=snapshot)

    default_notes = " ".join(
        TestClient(create_app(default_state)).get("/api/confidence")
        .json()["data_accuracy"]["notes"])
    narrow_notes = " ".join(
        TestClient(create_app(narrow_state)).get("/api/confidence")
        .json()["data_accuracy"]["notes"])

    assert "inside the tradeable band" in default_notes
    assert "no contract is inside the tradeable band" not in default_notes
    assert "no contract is inside the tradeable band" in narrow_notes, (
        "the empty configured band must actually be used, not silently "
        "replaced by DEFAULT_BAND"
    )


def test_chain_router_scored_default_band_not_the_configured_one(snapshot):
    """Same defect, at source selection: ``ChainRouter.fetch``'s own
    ``assess_data`` call must use ``self.tradeable_band`` when the operator
    has set one, not always fall back to the module default.
    """
    from tbot.compute.confidence import DEFAULT_BAND, TradeableBand
    from tbot.data.chain_router import ChainRouter

    # Empty on the real book (see `_EMPTY_BAND_CFG`): forces `assess_data`'s
    # whole-book fallback, which measures a materially different greek
    # coverage than DEFAULT_BAND's own in-band figure on this snapshot.
    empty = TradeableBand(dte_min=1, dte_max=501,
                          abs_delta_min=0.001, abs_delta_max=0.002)
    assert empty != DEFAULT_BAND

    def _fetch(_now):
        return snapshot

    default_router = ChainRouter(fetchers=[("cboe_delayed", _fetch)])
    narrow_router = ChainRouter(fetchers=[("cboe_delayed", _fetch)],
                                tradeable_band=empty)

    now = snapshot.snapshot_ts
    default_selection = default_router.fetch(now)
    narrow_selection = narrow_router.fetch(now)

    assert default_selection.quality != narrow_selection.quality, (
        "a configured tradeable band must change the router's own quality "
        "score, not be silently ignored in favour of DEFAULT_BAND"
    )


@pytest.mark.xfail(
    strict=True,
    reason=(
        "compute-market#18 (survivors[37]) is only HALF closed. The test "
        "above proves the mechanism (ChainRouter.tradeable_band, when set, "
        "changes source-selection scoring); it does not prove anyone sets "
        "it. The one live construction site, app.py's build() (~line "
        "5129), never passes tradeable_band=, so the running ChainRouter's "
        "source selection still scores DEFAULT_BAND, unchanged from "
        "before this fix -- the same 'built, tested, never called' pattern "
        "as data-chains#17 and compute-market#10, and it needs an app.py "
        "wiring change outside this group's file ownership "
        "(src/tbot/web/api.py, src/tbot/web/static/index.html, "
        "src/tbot/data/chain_router.py, src/tbot/compute/confidence.py, "
        "src/tbot/compute/forecast.py, src/tbot/compute/flow.py, "
        "src/tbot/compute/gex.py, src/tbot/storage/history.py, "
        "src/tbot/storage/roundtrips.py). Remove this xfail, and the "
        "reasoning above it, the moment build() threads tradeable_band "
        "through -- this marker is `strict`, so a future fix flips it to "
        "an unexpected pass and fails the suite until then."
    ),
)
def test_the_live_chain_router_is_never_given_a_tradeable_band(tmp_path):
    """The live app never wires ChainRouter's own source-selection band.

    Named after the mistake in the review that caught it: the commit that
    introduced ``ChainRouter.tradeable_band`` reported compute-market#18 as
    fully closed among "ten... real and closed here", but the router this
    test builds through the real ``build()`` entry point -- the only one
    that ever runs live -- has never received one, so an operator who
    narrows ``single_leg_delta_min`` changes what the dashboard panels score
    (api.py's four call sites, genuinely fixed) but not what the router
    itself uses to choose between sources.
    """
    from tbot.app import build

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        router = app.dashboard.chain_router
        assert router is not None
        assert router.tradeable_band is not None, (
            "app.py's build() must pass tradeable_band= to the live "
            "ChainRouter -- until it does, source selection scores "
            "DEFAULT_BAND regardless of the operator's configured "
            "single_leg_delta_min/_max"
        )
    finally:
        app.close()


# --------------------------------------------------------------------------
# api-1#17 (survivors[39]): DashboardState.exit_rules had no writer AND no
# reader -- `_break_even_for` hardcoded `ExitRules()` regardless.
# --------------------------------------------------------------------------
def test_break_even_ignored_the_engines_published_exit_rules():
    """A non-default ``assumed_daily_decay`` must move the break-even figure.

    ``_break_even_for`` used to build ``ExitRules()`` unconditionally, so a
    published, non-default rule set could never reach the one number on the
    week panel that depends on decay.
    """
    from types import SimpleNamespace

    from tbot.risk.exits import ExitRules
    from tbot.web.api import _break_even_for

    r = SimpleNamespace(cost=170.0, friction=15.0, premium=1.70)
    default = _break_even_for(r, quote=None, rules=None)
    tuned = _break_even_for(r, quote=None,
                            rules=ExitRules(assumed_daily_decay=0.5))
    assert default is not None and tuned is not None
    assert default != tuned, (
        "a published, non-default ExitRules must change the break-even "
        "figure, not be silently replaced by ExitRules()"
    )


def test_week_panel_threads_the_engines_exit_rules_through_break_even(snapshot):
    """End to end: ``/api/watchlist``'s week rows must use the state's own
    published ``exit_rules``, via ``_buy_context``'s ``"exit_rules"`` key AND
    ``_week_row``'s own use of it.

    An earlier version of this test stopped at ``_buy_context``'s dict and
    never called ``_week_row``, so it kept passing when ``_week_row``'s call
    site was reverted to ``_break_even_for(r, quote)`` (dropping
    ``ctx.get("exit_rules")``) -- the exact defect this test is named after,
    at the one call site the panel actually serves from.
    """
    from types import SimpleNamespace

    from tbot.risk.exits import ExitRules
    from tbot.web.api import _buy_context, _week_row

    tuned = ExitRules(assumed_daily_decay=0.5)
    st = DashboardState(
        config=_cfg(), portfolio=Portfolio(starting_cash=5000.0),
        snapshot=snapshot)
    st.exit_rules = tuned

    view = st.view
    ctx = _buy_context(st, view)
    assert ctx["exit_rules"] is tuned, (
        "_buy_context must carry the engine's published exit_rules through "
        "to every reader that builds a week row from it"
    )

    r = SimpleNamespace(
        occ_symbol="TSLA260918C00450000", strike=450.0, right="C",
        expiry=dt.date(2026, 9, 18), dte=15, premium=1.70, cost=170.0,
        ask=1.75, spread_fraction=0.02, volume=10, open_interest=100,
        vol_oi=0.1, gex=0.0, delta=0.3, iv=0.5, friction=15.0,
        unusual=False, bias=None,
    )
    row_tuned = _week_row(r, None, ctx)
    # The untuned default, built the same way `_buy_context` builds it when
    # the engine has published nothing -- never `None`, since `_week_row`'s
    # real caller never sees `ctx["exit_rules"]` absent.
    row_default = _week_row(r, None, dict(ctx, exit_rules=ExitRules()))

    assert row_tuned["break_even"] is not None
    assert row_default["break_even"] is not None
    assert row_tuned["break_even"] != row_default["break_even"], (
        "_week_row must pass ctx['exit_rules'] into _break_even_for at its "
        "own call site -- reverting that call to "
        "_break_even_for(r, quote) must fail this assertion, not just the "
        "sibling unit test on _break_even_for alone"
    )


# --------------------------------------------------------------------------
# learning-rest#8 (survivors[74]): /api/learning's buy_condition asserted an
# enforced rule (learned rate beats break-even) that no code path enforces.
# --------------------------------------------------------------------------
def test_potential_buy_condition_no_longer_claims_an_unenforced_rule(snapshot):
    """``learned_rate.verdict_for`` (the function that rule describes) has no
    production caller anywhere, and this panel (``/api/potential``, via
    ``_learned_block``) has no contract to compare a rate against -- it is a
    per-tag summary. The served text must not claim the bot buys on that
    comparison.
    """
    st = DashboardState(
        config=_cfg(), portfolio=Portfolio(starting_cash=5000.0),
        snapshot=snapshot)
    client = TestClient(create_app(st))
    body = client.get("/api/potential").json()
    condition = body.get("buy_condition", "")
    assert "buys when" not in condition.lower()
    assert "not the live buying gate" in condition.lower()


# --------------------------------------------------------------------------
# api-2#3 (survivors[76]): CycleView carries neither `reading` nor
# `best_confidence`; both getattrs always fell through to their default, so
# `_binding_factor_note` always returned "" and /api/signals' "a view was
# formed" branch was dead code -- `had_reading` was always False.
# --------------------------------------------------------------------------
def test_api_signals_had_reading_was_always_false_with_no_candidates(snapshot):
    """No candidates were proposed: the "no strategy formed a view" branch."""
    st = DashboardState(
        config={"symbol": "TSLA", "capital": 5000.0, "dry_run": True},
        portfolio=Portfolio(starting_cash=5000.0))
    st.publish_cycle(_cycle(candidates=0), marks={}, snapshot=snapshot, clusters=[])
    body = TestClient(create_app(st)).get("/api/signals").json()
    assert body["available"] is False
    assert body["had_reading"] is False
    assert "formed a view" in body["note"]
    assert "survived the affordability" not in body["note"]


def test_api_signals_reports_a_view_was_formed_when_candidates_existed(snapshot):
    """Candidates WERE proposed but none survived to become a ranked signal:
    the "a view was formed" branch must fire, not the dead-code default.
    """
    st = DashboardState(
        config={"symbol": "TSLA", "capital": 5000.0, "dry_run": True},
        portfolio=Portfolio(starting_cash=5000.0))
    st.publish_cycle(_cycle(candidates=7), marks={}, snapshot=snapshot, clusters=[])
    body = TestClient(create_app(st)).get("/api/signals").json()
    assert body["available"] is False
    assert body["had_reading"] is True, (
        "candidates > 0 must be read as evidence a view was formed, not "
        "silently dropped by an always-absent `reading` attribute"
    )
    assert "a view was formed" in body["note"]
    assert "survived the affordability" in body["note"]


def test_binding_factor_note_reads_the_cycles_own_top_confidence(snapshot):
    """``_binding_factor_note`` must produce real text, not always "" --
    the defect that made /api/signals' blocker suffix permanently empty.
    """
    from tbot.web.api import _binding_factor_note

    st = DashboardState(
        config={"symbol": "TSLA", "capital": 5000.0, "dry_run": True,
                "learning_mode": False},
        portfolio=Portfolio(starting_cash=5000.0))
    st.publish_cycle(_cycle(top_confidence=0.42), marks={}, snapshot=snapshot,
                     clusters=[])
    note = _binding_factor_note(st)
    assert note != "", "must not always return the empty string"
    assert "0.42" in note


# --------------------------------------------------------------------------
# api-2#7 (survivors[77]): load_round_trips swallows a read failure into
# ([], []), so /api/pnl, /api/trades, /api/closed, /api/webull and
# /api/account (realised_by_venue) all served "available": True (or an
# indistinguishable empty list) on an unreadable ledger.
# --------------------------------------------------------------------------
def _empty_but_readable_ledger(tmp_path):
    """A properly migrated ledger with no trades in it -- genuinely empty."""
    conn = connect(tmp_path / "readable.sqlite3")
    migrate(conn)
    return conn


def _unreadable_ledger(tmp_path):
    """A connection whose `fill`/`option_contract` tables do not exist.

    `read_round_trips`' own SELECT then raises `sqlite3.OperationalError`
    (a `sqlite3.Error`), which is exactly the failure this finding is about
    -- distinct from a genuinely empty, readable ledger.
    """
    return connect(tmp_path / "unreadable.sqlite3")  # never migrated


def test_api_pnl_reported_available_on_an_unreadable_ledger(tmp_path):
    good = DashboardState(config={"symbol": "TSLA", "capital": 5000.0})
    good.conn = _empty_but_readable_ledger(tmp_path / "a")
    good_body = TestClient(create_app(good)).get("/api/pnl").json()
    assert good_body["available"] is True, "a genuinely empty ledger is available"

    bad = DashboardState(config={"symbol": "TSLA", "capital": 5000.0})
    bad.conn = _unreadable_ledger(tmp_path / "b")
    bad_body = TestClient(create_app(bad)).get("/api/pnl").json()
    assert bad_body["available"] is False, (
        "an unreadable ledger must not be reported as available with a "
        "realised P&L of zero"
    )


def test_api_trades_reported_available_on_an_unreadable_ledger(tmp_path):
    good = DashboardState(config={"symbol": "TSLA", "capital": 5000.0})
    good.conn = _empty_but_readable_ledger(tmp_path / "a")
    assert TestClient(create_app(good)).get("/api/trades").json()["available"] is True

    bad = DashboardState(config={"symbol": "TSLA", "capital": 5000.0})
    bad.conn = _unreadable_ledger(tmp_path / "b")
    bad_body = TestClient(create_app(bad)).get("/api/trades").json()
    assert bad_body["available"] is False
    assert bad_body["trades"] == []


def test_api_closed_falls_through_to_the_book_on_an_unreadable_ledger(tmp_path):
    """An unreadable ledger must fall through to the book fallback, not
    short-circuit to an empty list that looks identical to it.

    An earlier version of this test used an empty portfolio, so its
    assertion (``body == []``) passed whether the handler actually reached
    the book fallback OR whether the pre-fix defect (``load_round_trips``,
    which never raises and answers an unreadable ledger with ``([], [])``)
    returned ``[]`` directly without ever reaching that fallback -- the two
    are indistinguishable on an empty book. The portfolio here holds one
    CLOSED position, so only the real fallback branch can produce this row;
    the pre-fix short-circuit still returns ``[]``.
    """
    closed_at = dt.datetime(2026, 9, 2, 15, 30, tzinfo=ET)
    pf = Portfolio(starting_cash=5000.0)
    pf.positions["TSLA260918C00450000"] = Position(
        occ_symbol="TSLA260918C00450000", quantity=0, avg_cost=1.70,
        realised=42.0, fees_paid=1.5,
        opened_at=closed_at - dt.timedelta(days=1), closed_at=closed_at,
        venue="webull")
    bad = DashboardState(config={"symbol": "TSLA", "capital": 5000.0},
                         portfolio=pf)
    bad.conn = _unreadable_ledger(tmp_path)
    body = TestClient(create_app(bad)).get("/api/closed").json()
    assert body != [], (
        "an unreadable ledger with a closed position on the book must fall "
        "through to that book, not short-circuit to an empty list"
    )
    assert body[0]["symbol"] == "TSLA260918C00450000"
    assert body[0]["realised"] == 42.0


def test_api_webull_reported_available_on_an_unreadable_ledger(tmp_path):
    bad = DashboardState(config={"symbol": "TSLA", "capital": 5000.0},
                         portfolio=Portfolio(starting_cash=5000.0))
    bad.conn = _unreadable_ledger(tmp_path)
    body = TestClient(create_app(bad)).get("/api/webull").json()
    assert body["trades_available"] is False, (
        "an unreadable ledger must not be reported as available with no "
        "Webull trades"
    )


def test_api_account_realised_by_venue_is_none_on_an_unreadable_ledger(tmp_path):
    bad = DashboardState(config={"symbol": "TSLA", "capital": 5000.0},
                         portfolio=Portfolio(starting_cash=5000.0))
    bad.conn = _unreadable_ledger(tmp_path)
    body = TestClient(create_app(bad)).get("/api/account").json()
    assert body["realised_by_venue"] is None, (
        "an unreadable ledger must report unknown, not an empty venue split"
    )


# --------------------------------------------------------------------------
# critic#5 (survivors[86]): /api/webull served the full brokerage account
# identifier with no authentication, over a page the code itself documents
# as reached through a public tunnel.
# --------------------------------------------------------------------------
def test_webull_account_identifier_served_in_full_over_the_public_tunnel():
    from tbot.web.api import VenueStatus

    st = DashboardState(config={"symbol": "TSLA", "capital": 5000.0},
                        portfolio=Portfolio(starting_cash=5000.0))
    st.venue_status = VenueStatus(
        venue="webull", connected=True, checked_at=None,
        detail="", balance=987_654.32, account="WB1234567890")
    body = TestClient(create_app(st)).get("/api/webull").json()
    served = body["broker_balance_account"]
    assert served is not None
    assert "1234567890" not in served, (
        "the full account identifier must not be served over an "
        "unauthenticated, publicly tunnelled page"
    )
    assert served.endswith("7890"), (
        "a short suffix should still be served so the operator can "
        "confirm it is the expected account"
    )


# --------------------------------------------------------------------------
# learning-core#7 (survivors[22]): every band key is seeded from the priors,
# so `str(s.band) in learned` was always True -- "learned" badged even a
# calibration with zero real adjustments.
# --------------------------------------------------------------------------
def test_confidence_bands_badged_learned_with_zero_real_adjustments(snapshot):
    """A calibration object whose ``band_floors`` are seeded from the priors
    -- unmodified -- must not be shown as "learned".
    """
    from types import SimpleNamespace

    from tbot.compute.confidence import BANDS

    prior_floors = {str(s.band): s.floor for s in BANDS}
    unadjusted = DashboardState(
        config={"symbol": "TSLA", "capital": 5000.0, "dry_run": True},
        portfolio=Portfolio(starting_cash=5000.0), snapshot=snapshot)
    unadjusted.calibration = SimpleNamespace(band_floors=dict(prior_floors))
    body = TestClient(create_app(unadjusted)).get("/api/confidence").json()
    assert not any(b["learned"] for b in body["bands"]), (
        "a calibration seeded from the priors with zero adjustments must "
        "not badge any band as learned"
    )

    moved = dict(prior_floors)
    one_band = next(iter(moved))
    moved[one_band] = prior_floors[one_band] + 0.05
    adjusted = DashboardState(
        config={"symbol": "TSLA", "capital": 5000.0, "dry_run": True},
        portfolio=Portfolio(starting_cash=5000.0), snapshot=snapshot)
    adjusted.calibration = SimpleNamespace(band_floors=moved)
    body2 = TestClient(create_app(adjusted)).get("/api/confidence").json()
    learned_bands = {b["band"] for b in body2["bands"] if b["learned"]}
    assert learned_bands == {one_band}, (
        "only the band whose floor actually moved from its prior may be "
        "badged as learned"
    )


# --------------------------------------------------------------------------
# learning-core#8 (survivors[23]): band_for always read the frozen BANDS
# priors; a calibrated, learned floor never actually reclassified anything.
# --------------------------------------------------------------------------
def test_band_for_ignored_a_learned_floor_that_moved_the_boundary():
    """A confidence below the ACT prior floor, but above a learned one, must
    classify differently once the learned floor is actually used.
    """
    from tbot.compute.confidence import Band, band_for

    # 0.70 is LEAN under the prior (floor 0.60) and below ACT's prior floor
    # (0.75). A learned ACT floor of 0.65 must reclassify it as ACT.
    prior_band = band_for(0.70)
    assert prior_band.band == Band.LEAN

    learned = {str(Band.ACT): 0.65}
    learned_band = band_for(0.70, learned=learned)
    assert learned_band.band == Band.ACT, (
        "a learned floor that moved past this confidence must actually "
        "reclassify it, not be silently ignored in favour of the frozen "
        "prior"
    )

    # `learned=None` (the default) must reproduce the exact old behaviour.
    assert band_for(0.70) is band_for(0.70, learned=None)


def test_explain_threads_the_learned_floor_into_its_band(snapshot):
    """``explain`` must classify against the learned floor, not the prior,
    when the dashboard passes one -- this is what makes the "learned"
    display (learning-core#7's fix) correspond to something that actually
    happened to a decision.
    """
    from tbot.compute.confidence import Band, explain
    from tbot.data.events import Timing

    prior = explain(0.70, direction="up", timing=Timing.UNSCHEDULED)
    assert prior.band == Band.LEAN

    learned = explain(0.70, direction="up", timing=Timing.UNSCHEDULED,
                      learned={str(Band.ACT): 0.65})
    assert learned.band == Band.ACT
