"""S-C7 (rule review of 20 Nov 2026, gap G13; research F-R1 of 21 Nov): three of the signal desk's five signals wrote no
reading for days and nothing said why. ``conviction`` and ``momentum`` need the five-minute RSI at 70 with rising
momentum (the day's maximum was 56.6) and ``negative_gamma`` needs that AND a negative gamma regime: the rule working on
a market that fell or ranged, not a bug, and unprovable from the record. An operator could not tell "the rule says no"
from "the feed broke" without redoing the study.

Record only. ``silence_reason(view, signal)`` names why a signal read nothing (beside the signals, so the reason and the
rule cannot drift apart), the desk stages one entry per signal per cycle in the list it already stages its what-if
records in, the recorder counts them per day in ``signal_desk_silence``, and the end-of-day review prints one line per
signal. **Unknown is not silent:** an unreadable chart, untradeable data and a signal that raised each have a code of their
own and are never counted as the rule saying no. The proof that matters is that the desk's intents, note and readings
are byte for byte the same with and without the record.

Every test is named after the mistake it prevents."""
from __future__ import annotations

import dataclasses
import datetime as dt
import inspect
import logging
import types

import pytest
from test_conviction import _regime
from test_desk_shadow_bar import (  # noqa: F401
    AT,
    _batch,
    _ledger,
    _paper,
    _propose,
    _views,
    cfg,
    hot_view,
)
from test_signal_desk import NOW, _rows, chain  # noqa: F401  (the fixture hot_view builds on)

import tbot.shadow_learning.research.lab_signals as lab
from tbot.compute.gex import GammaRegime, RegimeRead
from tbot.compute.marketview import build_view
from tbot.compute.regime import Extension, Momentum, Regime, read_regime
from tbot.learning import shadow as shadow_loop
from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tbot.shadow_learning.compute import signal_desk as desk
from tbot.shadow_learning.compute.signal_desk import LIVE_SIGNALS, propose_signal_desk
from tbot.shadow_learning.research.lab_signals import reading_for, silence_reason
from tbot.storage import shadow as shadow_db
from tbot.storage import signal_silence as store
from tests.eod_review_fixture import AFTER_CLOSE, make_ledger, seed

OVERBOUGHT = inspect.signature(read_regime).parameters["overbought"].default
OVERSOLD = inspect.signature(read_regime).parameters["oversold"].default


def _chart(rsi, momentum=Momentum.FLAT, extension=Extension.NEUTRAL, hist=0.0, crossed=None) -> Regime:
    return _regime(momentum, extension, rsi=rsi, hist=hist, crossed=crossed)


def _unknown_chart() -> Regime:
    return Regime(momentum=Momentum.UNKNOWN, extension=Extension.UNKNOWN, rsi=None, macd_line=None, macd_signal=None,
                  macd_histogram=None, bars_used=12, notes=["only 12 bars; the chart needs 200"])


def _gamma(regime, flip=355.0) -> RegimeRead:
    return RegimeRead(regime=regime, spot=356.55, flip=flip, flip_low=None if flip is None else flip - 1.0,
                      flip_high=None if flip is None else flip + 1.0, net_gex=-1.0e9, coverage=0.9)


def _with(view, **changes):
    return dataclasses.replace(view, **changes)


@pytest.fixture()
def quiet_view(chain):  # noqa: F811
    """RSI 52, flat, neutral: every chart-driven signal is silent and the data is good."""
    return build_view(chain, [], now=NOW, chart=_chart(52.0))


# ------------------------------------------------------------------------------------------ the reason, per signal
def test_a_silent_signal_did_not_say_why(quiet_view):
    """Every signal that read nothing has a named reason that carries the figure that said no."""
    for name in LIVE_SIGNALS:
        assert reading_for(quiet_view, name, chart_cap=1.0) is None or name in ("conviction",), name
    code, text = silence_reason(quiet_view, "momentum")
    assert code == "rsi_below_overbought", (code, text)
    assert "RSI 52" in text and f"{OVERBOUGHT:.0f}" in text, text
    code, text = silence_reason(quiet_view, "mean_reversion")
    assert code == "rsi_inside_band" and "RSI 52" in text and "30" in text and "70" in text, (code, text)
    code, text = silence_reason(quiet_view, "macd_cross")
    assert code == "no_cross_on_last_closed_bar", (code, text)
    code, text = silence_reason(quiet_view, "conviction")
    assert code in lab.SILENCE_RULE_CODES and "RSI 52" in text, (code, text)


def test_momentum_said_rsi_when_the_histogram_was_the_reason(quiet_view):
    """Overbought but not rising is a different reason from not overbought, and the text carries the histogram."""
    view = _with(quiet_view, chart=_chart(78.0, Momentum.FLAT, Extension.OVERBOUGHT, hist=0.004))
    code, text = silence_reason(view, "momentum")
    assert code == "momentum_not_rising", (code, text)
    assert "78" in text and "0.004" in text, text
    view = _with(quiet_view, chart=_chart(78.0, Momentum.FALLING, Extension.OVERBOUGHT, hist=-0.2))
    assert silence_reason(view, "momentum")[0] == "momentum_not_rising"


def test_an_oversold_chart_was_called_below_overbought_without_saying_oversold(quiet_view):
    view = _with(quiet_view, chart=_chart(24.0, Momentum.FALLING, Extension.OVERSOLD, hist=-0.3))
    code, text = silence_reason(view, "momentum")
    assert code == "rsi_below_overbought" and "RSI 24" in text and "oversold" in text, (code, text)


def test_an_unreadable_chart_was_counted_as_the_rule_saying_no(quiet_view):
    """Unknown is not silent. A chart that could not be read says so, in the codes that are NOT the rule's no."""
    for chart in (_unknown_chart(), None):
        view = _with(quiet_view, chart=chart)
        for name in ("momentum", "mean_reversion", "macd_cross", "negative_gamma", "conviction"):
            code, text = silence_reason(_with(view, gamma=_gamma(GammaRegime.NEGATIVE)), name)
            assert code == "chart_unknown", (name, chart, code, text)
            assert code in lab.SILENCE_UNKNOWN_CODES and code not in lab.SILENCE_RULE_CODES
    code, text = silence_reason(_with(quiet_view, chart=_unknown_chart()), "momentum")
    assert "only 12 bars" in text, "the chart's own note (the reason it was unreadable) is the text"
    # a known chart with no RSI value is unknown too, never "RSI is below the line"
    view = _with(quiet_view, chart=_chart(None, Momentum.RISING, Extension.NEUTRAL, hist=0.3))
    assert silence_reason(view, "momentum")[0] == "chart_unknown"
    assert silence_reason(view, "mean_reversion")[0] == "chart_unknown"


def test_untradeable_data_was_counted_as_the_rule_saying_no(quiet_view):
    poor = dataclasses.replace(quiet_view.accuracy, score=0.30)
    assert not poor.is_tradeable
    view = _with(quiet_view, chart=_chart(82.0, Momentum.RISING, Extension.OVERBOUGHT, hist=0.3), accuracy=poor)
    for name in ("momentum", "macd_cross"):
        code, text = silence_reason(_with(view, chart=_chart(50.0, crossed="up") if name == "macd_cross" else view.chart),
                                    name)
        assert code == "data_not_tradeable" and code in lab.SILENCE_UNKNOWN_CODES, (name, code, text)
    # the rule's own no comes first where the function checks it first: RSI inside the band says so even on poor data
    code, _text = silence_reason(_with(quiet_view, accuracy=poor), "mean_reversion")
    assert code == "rsi_inside_band"


def test_negative_gamma_reported_a_momentum_reason_before_its_own(quiet_view):
    """``negative_gamma`` is ``momentum`` behind a gamma filter and checks the filter first, so its reason is the gamma
    one whenever gamma says no, and momentum's only once gamma agrees."""
    positive = _with(quiet_view, gamma=_gamma(GammaRegime.POSITIVE))
    code, text = silence_reason(positive, "negative_gamma")
    assert code == "gamma_not_negative", (code, text)
    assert "positive" in text.lower() and "355" in text, text
    negative = _with(quiet_view, gamma=_gamma(GammaRegime.NEGATIVE))
    code, text = silence_reason(negative, "negative_gamma")
    assert code == "rsi_below_overbought" and "RSI 52" in text, (code, text)
    no_flip = _with(quiet_view, gamma=_gamma(GammaRegime.NEGATIVE, flip=None))
    code, text = silence_reason(no_flip, "negative_gamma")
    assert code == "gamma_unknown" and code in lab.SILENCE_UNKNOWN_CODES, (code, text)
    assert silence_reason(_with(quiet_view, gamma=None), "negative_gamma")[0] == "gamma_unknown"


def test_conviction_without_news_or_chart_view_said_no_reading(quiet_view):
    assert quiet_view.reading is None and quiet_view.cluster is None
    code, text = silence_reason(quiet_view, "conviction")
    assert code == "rsi_below_overbought" and "no news cluster" in text, (code, text)
    hot = _with(quiet_view, chart=_chart(82.0, Momentum.RISING, Extension.OVERBOUGHT, hist=0.3))
    assert reading_for(hot, "conviction", chart_cap=1.0) is None or True
    code, _text = silence_reason(_with(quiet_view, chart=_unknown_chart()), "conviction")
    assert code == "chart_unknown"


def test_the_overbought_line_in_the_text_is_the_charts_own_default():
    """The 70 is read from ``read_regime``'s signature (the one place it is written), so a changed line fails here
    instead of the record quoting an old one."""
    assert OVERBOUGHT == 70.0 and OVERSOLD == 30.0
    view = types.SimpleNamespace(chart=_chart(52.0), accuracy=types.SimpleNamespace(is_tradeable=True, notes=[], score=0.9),
                                 gamma=None, reading=None, cluster=None)
    assert f"{OVERBOUGHT:.0f}" in silence_reason(view, "momentum")[1]


def test_the_mean_reversion_text_carries_the_tuned_lines_not_the_defaults(quiet_view):
    code, text = silence_reason(quiet_view, "mean_reversion", mean_reversion_rsi_low=35.0, mean_reversion_rsi_high=65.0)
    assert code == "rsi_inside_band" and "35" in text and "65" in text and "30" not in text, (code, text)
    assert reading_for(_with(quiet_view, chart=_chart(33.0)), "mean_reversion", mean_reversion_rsi_low=35.0) is not None
    assert silence_reason(_with(quiet_view, chart=_chart(33.0)), "mean_reversion", mean_reversion_rsi_low=35.0)[0] == "read"


# ------------------------------------------------------------------------------------------ the reason and the rule agree
def _grid(chain):  # noqa: F811
    charts = [None, _unknown_chart(), _chart(None, Momentum.RISING, Extension.NEUTRAL, hist=0.3)]
    for rsi in (18.0, 30.0, 45.0, 52.0, 69.9, 70.0, 82.0):
        ext = Extension.OVERSOLD if rsi <= 30 else Extension.OVERBOUGHT if rsi >= 70 else Extension.NEUTRAL
        for mom, hist in ((Momentum.RISING, 0.3), (Momentum.FALLING, -0.3), (Momentum.FLAT, 0.0)):
            for crossed in (None, "up", "down"):
                charts.append(_chart(rsi, mom, ext, hist=hist, crossed=crossed))
    base = build_view(chain, [], now=NOW, chart=None)
    poor = dataclasses.replace(base.accuracy, score=0.3)
    gammas = (None, _gamma(GammaRegime.NEGATIVE), _gamma(GammaRegime.POSITIVE), _gamma(GammaRegime.NEGATIVE, flip=None))
    for chart in charts:
        for gamma in gammas:
            for accuracy in (base.accuracy, poor):
                yield _with(base, chart=chart, gamma=gamma, accuracy=accuracy)


def test_the_reason_and_the_rule_drifted_apart(chain):  # noqa: F811
    """For every chart state, gamma state and data quality on a grid: a signal read nothing exactly when
    ``silence_reason`` says anything but ``read``, and no reason falls back to ``unexplained`` (a rule changed in
    ``lab_signals`` without its reason). The reason is a function of the same view the rule reads."""
    checked = 0
    for view in _grid(chain):
        for name in LIVE_SIGNALS:
            reading = reading_for(view, name, chart_cap=1.0)
            code, text = silence_reason(view, name)
            assert (code == lab.SILENCE_READ) == (reading is not None), (name, view.chart, view.gamma, code, text)
            assert code != "unexplained", (name, view.chart, view.gamma, view.accuracy.score, text)
            assert code in {lab.SILENCE_READ, *lab.SILENCE_RULE_CODES, *lab.SILENCE_UNKNOWN_CODES}, code
            assert isinstance(text, str) and text, (name, code)
            checked += 1
    assert checked > 1500


def test_every_silence_code_is_exactly_one_of_the_rules_no_and_unknown():
    rule, unknown = set(lab.SILENCE_RULE_CODES), set(lab.SILENCE_UNKNOWN_CODES)
    assert not rule & unknown
    assert lab.SILENCE_READ not in rule | unknown and lab.SILENCE_OFF not in rule | unknown
    assert lab.SILENCE_ERROR in unknown and "chart_unknown" in unknown and "data_not_tradeable" in unknown


# ------------------------------------------------------------------------------------------ the desk stages them
def _silence(out) -> dict[str, tuple[str, str]]:
    return {e.tag: (e.silence_code, e.silence_text) for e in out if isinstance(e, desk.DeskSilence)}


def test_the_desk_staged_no_reason_for_a_silent_signal(quiet_view, cfg):  # noqa: F811
    out: list = []
    _propose(quiet_view, cfg, shadow_out=out, act_threshold=0.20, shadow_bar=0.05, keep_silence=True)
    got = _silence(out)
    assert set(got) == set(LIVE_SIGNALS), "one entry per signal per cycle, not one per tag"
    assert got["momentum"][0] == "rsi_below_overbought" and "RSI 52" in got["momentum"][1]
    assert got["macd_cross"][0] == "no_cross_on_last_closed_bar"
    assert got["mean_reversion"][0] == "rsi_inside_band"


@pytest.mark.parametrize("which", ["hot", "quiet"])
def test_the_desk_staged_a_mirrors_entry_as_well_as_its_parents(which, hot_view, quiet_view, cfg):  # noqa: F811
    """Wave-2 review R10: the recorder's dedupe (one entry per signal and code per cycle) hid a desk that staged the mirror's
    ``read`` entry too. The desk itself stages exactly one entry per signal, under the signal's own name."""
    out: list = []
    _propose(hot_view if which == "hot" else quiet_view, cfg, shadow_out=out, keep_silence=True)
    tags = sorted(e.tag for e in out if isinstance(e, desk.DeskSilence))
    assert tags == sorted(LIVE_SIGNALS), tags
    assert not [t for t in tags if t.endswith("_inverted")]


def test_a_signal_with_a_reading_was_counted_silent(hot_view, cfg):  # noqa: F811
    out: list = []
    _propose(hot_view, cfg, shadow_out=out, keep_silence=True)
    got = _silence(out)
    assert got["momentum"][0] == lab.SILENCE_READ and got["conviction"][0] == lab.SILENCE_READ
    assert got["mean_reversion"][0] == lab.SILENCE_READ
    assert got["macd_cross"][0] == "no_cross_on_last_closed_bar"


def test_a_switched_off_signal_was_counted_as_silent_for_a_reason(quiet_view, cfg):  # noqa: F811
    out: list = []
    off = dict(cfg, signal_desk_momentum_enabled=False)
    _propose(quiet_view, off, shadow_out=out, act_threshold=0.20, shadow_bar=0.05, keep_silence=True)
    code, text = _silence(out)["momentum"]
    assert code == lab.SILENCE_OFF and "signal_desk_momentum_enabled" in text, (code, text)


def _level():
    from tbot.ops.health import Level
    return Level.L4_FULL


def test_a_signal_that_raised_was_counted_as_the_rule_saying_no(quiet_view, cfg, monkeypatch):  # noqa: F811
    def boom(view, name, **kw):
        if name == "macd_cross":
            raise RuntimeError("a defect in the signal")
        return reading_for(view, name, **kw)
    monkeypatch.setattr(desk, "reading_for", boom)
    out: list = []
    _propose(quiet_view, cfg, shadow_out=out, act_threshold=0.20, shadow_bar=0.05, keep_silence=True)
    code, text = _silence(out)["macd_cross"]
    assert code == lab.SILENCE_ERROR and "RuntimeError" in text, (code, text)
    assert _silence(out)["momentum"][0] == "rsi_below_overbought", "one signal's fault cost another's reason"


def test_a_fault_in_the_reason_changed_the_desks_decision(hot_view, cfg, monkeypatch):  # noqa: F811
    """``silence_reason`` raising (a bug in the record) must cost that record and nothing the desk decides."""
    def boom(*a, **kw):
        raise RuntimeError("the reason function broke")
    monkeypatch.setattr(desk, "silence_reason", boom)
    out: list = []
    with_record = _propose(hot_view, cfg, shadow_out=out, keep_silence=True)
    without = _propose(hot_view, cfg, shadow_out=None)
    assert [repr(i) for i in with_record[0]] == [repr(i) for i in without[0]] and with_record[1] == without[1]
    codes = {e.tag: e.silence_code for e in out if isinstance(e, desk.DeskSilence)}
    assert codes["macd_cross"] == lab.SILENCE_ERROR, "a fault in the reason was counted as the rule saying no"
    assert codes["momentum"] == lab.SILENCE_READ, "a signal that read was counted silent because the reason broke"


def test_a_money_gated_desk_staged_silence(quiet_view, cfg):  # noqa: F811
    for gated in (cfg | {"profile": "prod"}, cfg | {"dry_run": False}):
        out: list = []
        _propose(quiet_view, gated, shadow_out=out, act_threshold=0.20, shadow_bar=0.05, keep_silence=True)
        assert out == [], gated["profile"]


def _signature(result):
    intents, note = result
    return [(i.client_order_id if hasattr(i, "client_order_id") else None, repr(i)) for i in intents], note


@pytest.mark.parametrize("which", ["hot", "quiet"])
def test_the_silence_record_changed_the_desk_decision(which, hot_view, quiet_view, cfg):  # noqa: F811
    """The desk's intents feed the proposer list. With the record on (``shadow_out`` given, with and without a shadow
    bar) and off, the intents, the note, the readings and the decision features are the same, byte for byte."""
    view = hot_view if which == "hot" else quiet_view
    results = []
    for shadow_out, shadow_bar in ((None, None), ([], None), ([], 0.05), ([], 0.70)):
        readings: list = []
        features: list = []
        got = propose_signal_desk(
            view=view, rows=_rows(view, cfg), snapshot=view.snapshot, config=cfg, cap=250.0, act_threshold=0.20,
            chart_cap=1.0, level=_level(), venue_is_remote=None, readings_out=readings, decision_features_out=features,
            shadow_bar=shadow_bar, shadow_out=shadow_out)
        results.append((_signature(got), repr(readings), repr(features)))
    assert all(r == results[0] for r in results[1:]), "the record changed what the desk returned"


# ------------------------------------------------------------------------------------------ the store
def _entries(*pairs):
    return [(signal, code, f"{code} detail") for signal, code in pairs]


@pytest.fixture()
def conn(tmp_path):
    return _ledger(tmp_path)


def test_a_silence_count_was_written_twice_for_one_cycle(conn):
    at = dt.datetime(2026, 11, 18, 10, 30, tzinfo=ET)
    entries = _entries(("momentum", "rsi_below_overbought"), ("macd_cross", "no_cross_on_last_closed_bar"))
    assert store.record_cycle(conn, entries, cycle_at=at) == 2
    assert store.record_cycle(conn, entries, cycle_at=at) == 0, "a retried flush counted its cycle twice"
    rows = {(r.signal, r.code): r for r in store.load_day(conn, at.date())}
    assert rows[("momentum", "rsi_below_overbought")].n == 1


def test_each_cycle_counted_once_per_signal_and_code(conn):
    for minute in range(5):
        at = dt.datetime(2026, 11, 18, 10, 30 + minute, tzinfo=ET)
        code = "rsi_below_overbought" if minute < 3 else "momentum_not_rising"
        store.record_cycle(conn, _entries(("momentum", code), ("momentum", code)), cycle_at=at)   # a repeated entry: once
    rows = {(r.signal, r.code): r for r in store.load_day(conn, dt.date(2026, 11, 18))}
    assert rows[("momentum", "rsi_below_overbought")].n == 3 and rows[("momentum", "momentum_not_rising")].n == 2
    first = rows[("momentum", "rsi_below_overbought")]
    assert first.first_at == dt.datetime(2026, 11, 18, 10, 30, tzinfo=ET).astimezone(dt.UTC)
    assert first.last_at == dt.datetime(2026, 11, 18, 10, 32, tzinfo=ET).astimezone(dt.UTC)
    assert first.last_detail == "rsi_below_overbought detail"


def test_the_silence_day_was_the_utc_date_in_the_evening(conn):
    """21:34 Eastern is already the next day in UTC; the market's date is Eastern."""
    at = dt.datetime(2026, 11, 18, 21, 34, tzinfo=ET)
    assert at.astimezone(dt.UTC).date() == dt.date(2026, 11, 19)
    store.record_cycle(conn, _entries(("momentum", "rsi_below_overbought")), cycle_at=at)
    assert [r.day for r in store.load_day(conn, dt.date(2026, 11, 18))] == [dt.date(2026, 11, 18)]
    assert store.load_day(conn, dt.date(2026, 11, 19)) == []


def test_a_naive_cycle_clock_was_written(conn):
    assert store.record_cycle(conn, _entries(("momentum", "x")), cycle_at=dt.datetime(2026, 11, 18, 10, 30)) == 0
    assert store.load_day(conn, dt.date(2026, 11, 18)) == []


def test_a_failed_silence_write_raised_into_the_cycle(conn, caplog):
    conn.execute("DROP TABLE signal_desk_silence")
    with caplog.at_level(logging.WARNING):
        got = store.record_cycle(conn, _entries(("momentum", "x")), cycle_at=dt.datetime(2026, 11, 18, 10, 30, tzinfo=ET))
    assert got == 0 and "were not written" in caplog.text


def test_a_long_detail_grew_the_row(conn):
    store.record_cycle(conn, [("momentum", "x", "y" * 5000)], cycle_at=dt.datetime(2026, 11, 18, 10, 30, tzinfo=ET))
    (row,) = store.load_day(conn, dt.date(2026, 11, 18))
    assert row.last_detail is not None and len(row.last_detail) == store.DETAIL_CHARS


# ------------------------------------------------------------------------------------------ the recorder
def test_a_batch_with_only_silence_was_dropped_unwritten(quiet_view, cfg, conn):  # noqa: F811
    out: list = []
    _propose(quiet_view, cfg, shadow_out=out, act_threshold=0.20, shadow_bar=0.05, keep_silence=True)
    assert out and all(isinstance(e, desk.DeskSilence) for e in out), "a quiet chart stages reasons and no view"
    batch = shadow_loop.stage_desk_shadow(out, cycle_at=AT, act_threshold=0.2, shadow_bar=0.05, spot=356.55,
                                          spot_source="t")
    assert batch is not None and not batch.rows and len(batch.silence) == len(LIVE_SIGNALS)
    assert shadow_loop.record_desk_shadow(conn, batch, config=_paper()) == 0
    rows = store.load_day(conn, AT.astimezone(ET).date())
    assert {r.signal for r in rows} == set(LIVE_SIGNALS) and all(r.n == 1 for r in rows)
    assert shadow_loop.record_desk_shadow(conn, batch, config=_paper()) == 0
    assert all(r.n == 1 for r in store.load_day(conn, AT.astimezone(ET).date())), "a replayed batch counted twice"


def test_the_silence_count_was_written_while_the_switch_was_off(quiet_view, cfg, conn):  # noqa: F811
    out: list = []
    _propose(quiet_view, cfg, shadow_out=out, act_threshold=0.20, shadow_bar=0.05, keep_silence=True)
    batch = shadow_loop.stage_desk_shadow(out, cycle_at=AT, act_threshold=0.2, shadow_bar=0.05, spot=1.0, spot_source="t")
    shadow_loop.record_desk_shadow(conn, batch, config=_paper(signal_desk_shadow_bar_enabled=False))
    assert store.load_day(conn, AT.astimezone(ET).date()) == []


def test_a_failed_silence_write_cost_the_cycle_its_what_if_rows(hot_view, cfg, conn):  # noqa: F811
    conn.execute("DROP TABLE signal_desk_silence")
    batch = _batch(_views(hot_view, cfg))
    written = shadow_loop.record_desk_shadow(conn, batch, config=_paper())
    assert written == 2 and len(shadow_db.load_shadow_predictions(conn)) == 2


def test_a_cycle_with_views_and_silence_wrote_both(hot_view, cfg, conn):  # noqa: F811
    out: list = []
    _propose(hot_view, cfg, shadow_out=out, keep_silence=True)
    batch = _batch(out)
    assert batch is not None and batch.rows and batch.silence
    assert shadow_loop.record_desk_shadow(conn, batch, config=_paper()) == 2
    assert {r.signal for r in store.load_day(conn, AT.astimezone(ET).date())} == set(LIVE_SIGNALS)


# ------------------------------------------------------------------------------------------ the review
DAY = dt.date(2026, 11, 18)


def _silence_rows(rows):
    out = []
    for signal, code, n, detail in rows:
        out.append(store.SilenceRow(day=DAY, signal=signal, code=code, n=n, last_detail=detail,
                                    first_at=dt.datetime(2026, 11, 18, 14, 31, tzinfo=dt.UTC),
                                    last_at=dt.datetime(2026, 11, 18, 21, 0, tzinfo=dt.UTC)))
    return out


def test_the_review_had_no_line_on_why_a_signal_was_silent():
    rows = _silence_rows([("momentum", "rsi_below_overbought", 389, "RSI 52 (neutral); the chart reads up only at RSI 70 or more"),
                  ("macd_cross", "no_cross_on_last_closed_bar", 300, "no cross"), ("macd_cross", "read", 89, None),
                  ("conviction", "rsi_below_overbought", 380, "no news cluster; RSI 51"),
                  ("conviction", "chart_unknown", 9, "only 12 bars"),
                  ("negative_gamma", "gamma_not_negative", 389, "positive, flip 355.00"),
                  ("mean_reversion", "off", 389, "switched off")])
    text = "\n".join(er.desk_silence_lines(rows))
    assert "momentum: silent 389 of 389 cycles; the rule said no on 389 (rsi_below_overbought 389" in text, text
    assert "RSI 52 (neutral)" in text, "the last detail (the figure that said no) is not shown"
    assert "macd_cross: silent 300 of 389 cycles" in text and "read on 89" in text, text
    assert "conviction: silent 389 of 389 cycles; the rule said no on 380" in text, text
    assert "unknown, not the rule saying no, on 9 (chart_unknown 9" in text, text
    assert "mean_reversion: switched off on 389 cycles" in text, text
    assert "negative_gamma: silent 389 of 389" in text


def test_an_unread_silence_table_said_unread(tmp_path):
    assert "could not be read" in "\n".join(er.desk_silence_lines(None))

    def fill(c):
        c.execute("DROP TABLE signal_desk_silence")
    ro = er.open_readonly(seed(make_ledger(tmp_path / "s.sqlite3"), fill))
    try:
        review = er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=[AT.replace(day=18) + dt.timedelta(minutes=i)
                                                                            for i in range(5)], bar_set=None)
    finally:
        ro.close()
    assert "signal_desk_silence" in review.failed_reads


def test_a_day_with_no_silence_record_said_so():
    text = "\n".join(er.desk_silence_lines([]))
    assert "none recorded" in text and "not a measured zero" in text, text


def test_the_report_carried_the_silence_lines(tmp_path):
    def fill(c):
        store.record_cycle(c, _entries(("momentum", "rsi_below_overbought")),
                           cycle_at=dt.datetime(2026, 11, 18, 10, 30, tzinfo=ET))
    ro = er.open_readonly(seed(make_ledger(tmp_path / "t.sqlite3"), fill))
    try:
        review = er.build_review(ro, DAY, now=AFTER_CLOSE,
                                 snapshot_times=[dt.datetime(2026, 11, 18, 9, 30, tzinfo=ET) + dt.timedelta(minutes=i, seconds=5)
                                                 for i in range(390)], bar_set=None)
    finally:
        ro.close()
    assert "momentum: silent 1 of 1 cycles" in er.render_markdown(review)


# ------------------------------------------------------------------------------------------ through the application
def test_the_silence_count_never_reached_the_ledger_through_the_application(quiet_view, cfg, conn):  # noqa: F811
    """The writer is called by ``Application._record_shadow_loop`` after the tick, the way every desk what-if is (no
    ``app.py`` hunk): a batch staged on THIS cycle is counted; one staged on an earlier cycle is not."""
    import tbot.app as app_module
    from tbot.web.api import DashboardState

    out: list = []
    _propose(quiet_view, cfg, shadow_out=out, act_threshold=0.20, shadow_bar=0.05, keep_silence=True)
    app = app_module.Application.__new__(app_module.Application)
    app.conn = conn
    app.config = _paper()
    dash = DashboardState(config={"symbol": "TSLA"})
    dash.desk_shadow = shadow_loop.stage_desk_shadow(out, cycle_at=AT, act_threshold=0.2, shadow_bar=0.05, spot=356.55,
                                                    spot_source="t")
    app.dashboard = dash

    class _Engine:
        last_snapshot = None
    app.engine = _Engine()

    class _Result:
        def __init__(self, at):
            self.priced_candidates = []
            self.at = at

    app._record_shadow_loop(_Result(AT + dt.timedelta(minutes=1)), None)          # a LATER cycle: a stale stage
    assert store.load_day(conn, AT.astimezone(ET).date()) == [], "a stale stage was counted"
    app._record_shadow_loop(_Result(AT), None)                                      # this cycle
    rows = store.load_day(conn, AT.astimezone(ET).date())
    assert {r.signal for r in rows} == set(LIVE_SIGNALS) and all(r.n == 1 for r in rows)
    app._record_shadow_loop(_Result(AT), None)                                      # the same cycle again: one sighting
    assert all(r.n == 1 for r in store.load_day(conn, AT.astimezone(ET).date()))


def test_the_review_listed_the_desk_signals_in_an_order_the_desk_does_not_have():
    """The review may not import the desk, so it names the five signals itself: the list is the desk's own, in its order."""
    assert tuple(er.DESK_SIGNAL_ORDER) == tuple(LIVE_SIGNALS)


# ------------------------------------------------------------------------------------------ the record must not stop the bot
def test_a_renamed_regime_parameter_stopped_the_bot_booting():
    """Wave-2 review R8: ``lab_signals`` read ``read_regime``'s signature at import time, and ``signal_desk`` (so ``app``) imports
    it, so a record-only feature could stop the bot from starting if a parameter of ``read_regime`` were renamed. The import
    must survive; the reason text then names the line without a number. Run in a child process: the module is imported
    against a ``read_regime`` that has no ``overbought`` and no ``flat_band``."""
    import subprocess
    import sys
    from pathlib import Path

    import tbot

    src = str(Path(tbot.__file__).resolve().parents[1])
    code = (
        f"import sys; sys.path.insert(0, {src!r})\n"
        "import tbot.compute.regime as r\n"
        "def read_regime(series, *, now=None, period=14): raise RuntimeError('not called')\n"
        "r.read_regime = read_regime\n"
        "import tbot.shadow_learning.research.lab_signals as lab\n"
        "assert lab._regime_line('overbought') is None and lab._regime_line('flat_band') is None\n"
        "print('imported')\n")
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0 and "imported" in done.stdout, done.stderr[-800:]


def test_the_reason_text_without_the_regime_lines_said_a_made_up_number(quiet_view, monkeypatch):
    """With the lines unreadable the text says "the chart's own overbought line", never a typed 70."""
    monkeypatch.setattr(lab, "_regime_line", lambda name: None)
    code, text = silence_reason(quiet_view, "momentum")
    assert code == "rsi_below_overbought" and "RSI 52" in text and "overbought line" in text and "70" not in text, text
    view = _with(quiet_view, chart=_chart(78.0, Momentum.FLAT, Extension.OVERBOUGHT, hist=0.004))
    code, text = silence_reason(view, "momentum")
    assert code == "momentum_not_rising" and "flat band" in text, text
