"""After a veto, the fallback reading was asked without the ladder or the blackout.

`build_view` resolves news, then structure, then the chart, and it hands the
last two the capability ladder's ceiling and the event blackout -- its own
comment says those used to reach the news path only, "so a structural or
chart-carried cycle was neither capped by the ladder nor stopped by an earnings
blackout". When the agent vetoes a news thesis, `propose` re-asks the same two
paths itself, and it called `structural_reading(vols, chart, accuracy)` and
`chart_only_reading(chart, accuracy)` with neither argument. Both default to a
ceiling of 1.0 and no blackout, so on an L3_REDUCED cycle (ceiling 0.75) the
veto re-opened, at one call site, exactly the defect `build_view` had closed.

Measured by the refuters: with the arguments missing the fallback kwargs were
`{}` at L3 and `chart_only_reading` returned ceiling 1.0 with no blocker,
against 0.75 with an "inside the blackout" blocker when they were passed.
"""
import datetime as dt
from types import SimpleNamespace

from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tests.test_app import _panel, _strong_cluster


def test_the_veto_fallback_escaped_the_ladder_ceiling_and_the_blackout(
        snapshot, tmp_path, monkeypatch):
    import tbot.app as app_mod
    import tbot.compute.marketview as mv
    from tbot.app import _make_proposer
    from tbot.config import load_config
    from tbot.web.api import DashboardState

    # One blackout, seen identically by `build_view` and by the fallback.
    window = SimpleNamespace(name="TSLA earnings (test)")
    monkeypatch.setattr(mv, "is_in_event_window", lambda at, **kw: window)
    monkeypatch.setattr(app_mod, "is_in_event_window", lambda at, **kw: window,
                        raising=False)

    asked: list[tuple[str, dict]] = []
    real_structural, real_chart = mv.structural_reading, mv.chart_only_reading

    def _structural(*a, **kw):
        asked.append(("structure", kw))
        return real_structural(*a, **kw)

    def _chart(*a, **kw):
        asked.append(("chart", kw))
        return real_chart(*a, **kw)

    monkeypatch.setattr(app_mod, "structural_reading", _structural)
    monkeypatch.setattr(app_mod, "chart_only_reading", _chart)

    panel, _, ledger = _panel(
        tmp_path, ['{"direction":"up","conviction":"high"}',
                   '{"direction":"up","conviction":"high","dissent":false}'])
    try:
        cfg = load_config(env={})
        state = DashboardState(config=cfg)
        state.agents = panel
        result = CycleResult(at=dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET),
                             level=Level.L3_REDUCED, market_open=True)
        _make_proposer(cfg, state)(
            snapshot, [_strong_cluster(snapshot.snapshot_ts)], result)
    finally:
        ledger.close()

    assert any("agent contradicts" in e for e in result.errors), \
        f"the fixture never reached the veto: {result.errors}"
    assert asked, "the veto did not re-ask the structural and chart paths"
    ceiling = float(Level.L3_REDUCED.confidence_ceiling)
    for path, kw in asked:
        assert kw.get("ceiling") == ceiling, (
            f"the {path} fallback after a veto was not held to the ladder's "
            f"{ceiling} ceiling: asked with {kw}")
        assert kw.get("in_event_window") == window.name, (
            f"the {path} fallback after a veto did not see the blackout "
            f"build_view saw: asked with {kw}")
