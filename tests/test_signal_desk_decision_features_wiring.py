"""``signal_desk``'s own decision-feature capture, wired end to end
(SIGNAL-DESK-MAXIMAL-CAPTURE, 13 Nov 2026).

Confirmed by grep before this file existed: nothing anywhere called
``tbot.storage.signal_desk_features.record_signal_desk_decision_features``. The table and
the writer were both already correct and already tested in isolation -- the actual gap
was that nothing threaded a reading from ``propose_signal_desk`` through to that writer.
This file proves the thread is now unbroken, at both ends:

* the real production call site inside ``tbot.app._make_proposer``'s nested ``propose()``
  now passes ``decision_features_out=result.signal_desk_features`` to
  ``propose_signal_desk``, not a parameter that exists but nobody reaches;
* ``Application._record_signal_readings`` -- the real method ``_record_history`` already
  calls every cycle -- sends ``result.signal_desk_features`` to the real writer, against a
  real, migrated sqlite database, and two signals firing the same cycle land as two rows,
  never one overwriting the other (the table's own primary key is
  ``(cycle_at, signal_name)``);
* a field genuinely unavailable at the decision instant (the chart, when ``view.chart`` is
  ``None``) is carried through as SQL ``NULL``, never a fabricated ``0.0`` or ``"unknown"``.

Mutation test: remove the ``decision_features_out=result.signal_desk_features`` line from
``app.py``'s call site, or the new write block from ``Application._record_signal_readings``,
and the wiring tests below fail; remove the ``if chart is None`` guards from
``signal_desk._decision_feature_row`` and the NULL test below fails.
"""
from __future__ import annotations

import datetime as dt
import types

import pytest

import tbot.app as app_mod
from tbot.compute.confidence import explain
from tbot.compute.gex import GammaRegime, RegimeRead
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.data.events import Timing
from tbot.engine import CycleResult
from tbot.ops.health import Level
from tbot.shadow_learning.compute.signal_desk import _decision_feature_row, propose_signal_desk
from tbot.storage.db import connect, migrate
from tbot.storage.signal_desk_features import record_signal_desk_decision_features
from tbot.web.api import DashboardState
from tests.test_signal_desk import NOW, _rows, cfg, chain, hot_view  # noqa: F401

MARKET_DATE = dt.date(2026, 9, 8)


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


@pytest.fixture()
def built_app(tmp_path):
    a = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    yield a
    a.close()


def _gamma(regime=GammaRegime.POSITIVE, flip=345.0, net_gex=1_250_000.0):
    return RegimeRead(regime=regime, spot=350.0, flip=flip, flip_low=340.0,
                      flip_high=350.0, net_gex=net_gex, coverage=0.92)


# ------------------------------------------------- (a) two rows, never one overwritten
def test_two_signals_firing_one_cycle_produce_two_separate_rows_not_one(
        hot_view, cfg, built_app):  # noqa: F811
    """`momentum` and `conviction` both read "up" on the hot fixture (see
    `test_signal_desk.hot_view`'s own docstring). Collected through the real
    `propose_signal_desk(decision_features_out=...)` parameter, then written through the
    real `Application._record_signal_readings` against a real, migrated sqlite table whose
    primary key is `(cycle_at, signal_name)` -- so two readings the same cycle must be two
    rows, never one clobbering the other.
    """
    result = CycleResult(at=NOW, level=Level.L4_FULL, market_open=True)
    rows = _rows(hot_view, cfg)
    propose_signal_desk(
        view=hot_view, rows=rows, snapshot=hot_view.snapshot, config=cfg, cap=250.0,
        act_threshold=cfg["learning_act_threshold"], chart_cap=1.0, level=Level.L4_FULL,
        venue_is_remote=None, decision_features_out=result.signal_desk_features)

    names = {r["signal_name"] for r in result.signal_desk_features}
    assert {"momentum", "conviction"} <= names, (
        "fixture no longer produces at least these two directional readings; "
        f"got {sorted(names)}")
    assert len(result.signal_desk_features) >= 2

    built_app._record_signal_readings(result, hot_view.snapshot)

    stored = built_app.conn.execute(
        "SELECT signal_name, chart_rsi, chart_momentum, chart_bars_used, direction, "
        "confidence FROM signal_desk_decision_features WHERE cycle_at = ?",
        (NOW.astimezone(dt.UTC).isoformat(),)).fetchall()
    stored_names = [r["signal_name"] for r in stored]

    assert len(stored_names) == len(result.signal_desk_features), (
        "the write did not carry every collected reading through to the table")
    assert len(set(stored_names)) == len(stored_names), (
        "two signals firing the same cycle collapsed into one row")
    assert {"momentum", "conviction"} <= set(stored_names)

    # The chart the fixture built (`_regime(Momentum.RISING, Extension.OVERBOUGHT, rsi=82)`)
    # is the SAME `view.chart` behind every row this cycle -- it is not fabricated, and it
    # is not fabricated differently per signal.
    for row in stored:
        assert row["chart_rsi"] == pytest.approx(82.0)
        assert row["chart_momentum"] == "rising"
        assert row["chart_bars_used"] == 300
        assert row["direction"] in ("up", "down")
        assert row["confidence"] is not None


# --------------------------------------------- (b) unavailable is NULL, never fabricated
def test_an_unavailable_chart_is_none_on_the_row_never_a_fabricated_reading():
    """`_decision_feature_row` only ever reads `view.chart`/`view.gamma`; a stub carrying
    exactly those two attributes is enough to prove the mapping without needing the full
    signal-generation pipeline to coincidentally produce a reading with no chart behind it.
    """
    gamma = _gamma()
    view = types.SimpleNamespace(chart=None, gamma=gamma)
    reading = explain(
        0.55, direction="up", timing=Timing.UNSCHEDULED,
        components={"R": 0.8, "C": 0.7, "D": 0.9}, sources=["test-source"],
        carried_by="news", ceiling=1.0)

    row = _decision_feature_row("conviction", reading, view)

    assert row["signal_name"] == "conviction"
    assert row["direction"] == "up"
    assert row["confidence"] == pytest.approx(reading.confidence)
    assert row["carried_by"] == "news"
    assert row["why"]           # reading.reasons is non-empty on this fixture
    assert row["reasons"]
    # Every chart-derived column is None together -- not a 0.0 RSI, not an "unknown"
    # momentum string standing in for a reading that was never taken.
    for key in ("chart_rsi", "chart_macd_line", "chart_macd_signal",
               "chart_macd_histogram", "chart_momentum", "chart_extension",
               "chart_just_crossed", "chart_bars_used"):
        assert row[key] is None, f"{key} was fabricated: {row[key]!r}"
    # The gamma reading, by contrast, WAS available this cycle and must not be thrown away.
    assert row["gamma_regime"] == "positive"
    assert row["gamma_flip"] == pytest.approx(345.0)
    assert row["net_gex"] == pytest.approx(1_250_000.0)
    # No OrderIntent has fired yet at this point in the row's own lifecycle.
    assert row["quote_age_s"] is None
    assert row["underlying_age_s"] is None


def test_the_unavailable_chart_lands_as_sql_null_through_the_real_writer(conn):
    """The same row as above, round-tripped through the real, unmodified writer
    (`tbot.storage.signal_desk_features.record_signal_desk_decision_features`) against a
    really migrated sqlite table -- proving the ``None`` survives as SQL ``NULL``, not
    merely as a Python ``None`` that some coercion silently turns into ``0`` or ``""`` on
    the way into the database.
    """
    view = types.SimpleNamespace(chart=None, gamma=_gamma())
    reading = explain(
        0.55, direction="up", timing=Timing.UNSCHEDULED,
        components={"R": 0.8, "C": 0.7, "D": 0.9}, sources=["test-source"],
        carried_by="news", ceiling=1.0)
    row = _decision_feature_row("conviction", reading, view)

    written = record_signal_desk_decision_features(
        conn, cycle_at=NOW, market_date=MARKET_DATE, rows=[row])
    assert written == 1

    stored = conn.execute(
        "SELECT chart_rsi, chart_macd_line, chart_macd_signal, chart_macd_histogram, "
        "chart_momentum, chart_extension, chart_just_crossed, chart_bars_used, "
        "gamma_regime, gamma_flip, net_gex, quote_age_s, underlying_age_s, direction, "
        "confidence, why, carried_by FROM signal_desk_decision_features "
        "WHERE signal_name = 'conviction'").fetchone()
    assert stored is not None
    for key in ("chart_rsi", "chart_macd_line", "chart_macd_signal",
               "chart_macd_histogram", "chart_momentum", "chart_extension",
               "chart_just_crossed", "chart_bars_used", "quote_age_s",
               "underlying_age_s"):
        assert stored[key] is None, f"{key} was not NULL: {stored[key]!r}"
    assert stored["gamma_regime"] == "positive"
    assert stored["gamma_flip"] == pytest.approx(345.0)
    assert stored["direction"] == "up"
    assert stored["confidence"] == pytest.approx(0.55)
    assert stored["carried_by"] == "news"
    assert stored["why"]


# ------------------------------------------------------- (c) the wiring itself
def test_the_real_proposer_call_site_threads_decision_features_out(monkeypatch):
    """"A component that is built, tested and never called is not a feature." Traced from
    `tbot.app.build`'s own `propose=_make_proposer(...)`, exactly as
    `test_signal_desk.test_the_desk_is_genuinely_wired_into_the_proposer` already traces
    `propose_signal_desk` itself -- this adds the one assertion that file could not make
    before tonight: that the real call site passes the new `decision_features_out` kwarg,
    and passes it `result.signal_desk_features` specifically, not a throwaway list that is
    never read again.
    """
    calls = []
    real = app_mod.propose_signal_desk

    def _spy(**kw):
        calls.append(kw)
        return real(**kw)

    monkeypatch.setattr(app_mod, "propose_signal_desk", _spy)

    cfg_local = load_config({}) | {"learning_act_threshold": 0.20}
    state = DashboardState(config=cfg_local)
    snapshot = ChainSnapshot(source="cboe_delayed", snapshot_ts=NOW,
                             ingest_ts=NOW, spot=356.55, quotes=[],
                             publisher_stamped=True)
    result = CycleResult(at=NOW, level=Level.L4_FULL, market_open=True)
    app_mod._make_proposer(cfg_local, state)(snapshot, [], result)

    assert calls, "propose_signal_desk was never called -- built and never wired"
    kw = calls[0]
    assert "decision_features_out" in kw, (
        "the real call site does not pass decision_features_out at all")
    assert kw["decision_features_out"] is result.signal_desk_features, (
        "the call site passes some other list, not the one CycleResult carries")


def test_record_signal_readings_only_writes_when_there_is_something_to_write(built_app):
    """A cycle with nothing in `result.signal_desk_features` (the overwhelming majority --
    most cycles clear no signal at all) must not call the writer, mirroring the identical
    guard `result.signal_readings and spot` already applies to the sibling table. Proven by
    the table staying empty, not by inspecting source text.
    """
    result = CycleResult(at=NOW, level=Level.L4_FULL, market_open=True)
    built_app._record_signal_readings(result, None)
    n, = built_app.conn.execute(
        "SELECT COUNT(*) FROM signal_desk_decision_features").fetchone()
    assert n == 0


# ---------------------------------------- (d) the display reader (dashboard, 13 Nov 2026)


def test_load_signal_desk_decision_features_is_empty_not_an_error_with_no_rows(conn):
    """`{}`, never an exception or `None`, on a freshly migrated table with nothing
    written yet -- the same contract `tbot.storage.shadow.load_decision_features` already
    has (CLAUDE.md section 2, unknown is not zero)."""
    from tbot.storage.signal_desk_features import load_signal_desk_decision_features

    assert load_signal_desk_decision_features(conn) == {}


def test_load_signal_desk_decision_features_is_empty_on_a_ledger_with_no_such_table():
    """Same contract on a connection that was never migrated at all -- a bare
    `sqlite3.connect` with no schema, mirroring `load_decision_features`'s own
    "no error" guarantee for a ledger predating this table."""
    import sqlite3

    from tbot.storage.signal_desk_features import load_signal_desk_decision_features

    bare = sqlite3.connect(":memory:")
    try:
        assert load_signal_desk_decision_features(bare) == {}
    finally:
        bare.close()


def test_load_signal_desk_decision_features_round_trips_a_written_row(conn):
    """Keyed by `(cycle_at, signal_name)` -- this table's own primary key, never
    `(cycle_at, occ_symbol)`, which most rows here do not have -- and every value comes
    back exactly as stored, with `reasons`/`blockers` decoded from their JSON text into
    real lists rather than left as text for a caller to re-parse."""
    from tbot.storage.signal_desk_features import load_signal_desk_decision_features

    row = {"signal_name": "momentum", "direction": "up", "confidence": 0.71,
          "why": "RSI crossed up through 60 with rising MACD histogram",
          "reasons": ["rsi_cross", "macd_rising"], "blockers": ["chart_cap"],
          "carried_by": "chart", "chart_rsi": 61.2, "chart_macd_line": 0.42,
          "chart_macd_signal": 0.30, "chart_macd_histogram": 0.12,
          "chart_momentum": "rising", "chart_extension": "normal",
          "chart_just_crossed": "up", "chart_bars_used": 60,
          "gamma_regime": "positive", "gamma_flip": 345.0, "net_gex": 1_250_000.0,
          "quote_age_s": 0.9, "underlying_age_s": 0.4}
    written = record_signal_desk_decision_features(
        conn, cycle_at=NOW, market_date=MARKET_DATE, rows=[row])
    assert written == 1

    out = load_signal_desk_decision_features(conn)
    key = (NOW.astimezone(dt.UTC).isoformat(), "momentum")
    assert key in out
    features = out[key]
    assert features["direction"] == "up"
    assert features["confidence"] == pytest.approx(0.71)
    assert features["reasons"] == ["rsi_cross", "macd_rising"]
    assert features["blockers"] == ["chart_cap"]
    assert features["chart_rsi"] == pytest.approx(61.2)
    assert features["gamma_regime"] == "positive"
    assert features["quote_age_s"] == pytest.approx(0.9)

    # The `signal_name` filter narrows to exactly that tag's own rows.
    narrowed = load_signal_desk_decision_features(conn, signal_name="momentum")
    assert set(narrowed) == {key}
    assert load_signal_desk_decision_features(conn, signal_name="no_such_signal") == {}


def test_load_signal_desk_decision_features_reasons_and_blockers_default_to_empty_lists(conn):
    """A row with no reasons/blockers (`[]`, never written as `"[]"` text by the writer's
    own `_json_list`) reads back as `[]`, never `None` and never a raised exception trying
    to `json.loads` something that was never written."""
    from tbot.storage.signal_desk_features import load_signal_desk_decision_features

    row = {"signal_name": "mean_reversion", "direction": "down", "confidence": 0.5,
          "reasons": [], "blockers": []}
    record_signal_desk_decision_features(conn, cycle_at=NOW, market_date=MARKET_DATE,
                                         rows=[row])
    out = load_signal_desk_decision_features(conn)
    key = (NOW.astimezone(dt.UTC).isoformat(), "mean_reversion")
    assert out[key]["reasons"] == []
    assert out[key]["blockers"] == []
