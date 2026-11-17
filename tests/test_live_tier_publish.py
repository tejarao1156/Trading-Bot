"""LEARNING-LOOP T3.5, R3a-F4/R3b-S1: the cycle publishes the LIVE strategy tier to the page.

``DashboardState.config`` is the boot copy and is never rebuilt, so a ``long_term`` paused by
hand would not show on the page until the 06:00 restart. ``Application._publish_live_tiers``
copies ``Engine.promoted_strategies`` (the engine's own live settings re-read) into the
dashboard state once a cycle. It changes no decision and never raises into the cycle.

A thin-hook unit test in the repository's usual style: a stand-in carrying only the
attributes the method reads (``tests/test_long_term_giveback_shadow_app_wiring.py``).
"""
from __future__ import annotations

import datetime as dt
import inspect
import logging
import types

from tbot.app import Application
from tbot.web.api import DashboardState

T0 = dt.datetime(2026, 11, 17, 15, 0, tzinfo=dt.UTC)
ACT = {"opening_drive": "paper", "macd_rsi": "paper", "signal_desk": "paper", "long_term": "paper"}


class _Engine:
    """``promoted_strategies`` is a property on the real engine; so it is here."""

    def __init__(self, tiers):
        self.tiers = tiers
        self.reads = 0

    @property
    def promoted_strategies(self):
        self.reads += 1
        if isinstance(self.tiers, Exception):
            raise self.tiers
        return self.tiers


def _app(engine, dashboard=None):
    return types.SimpleNamespace(
        engine=engine, dashboard=dashboard if dashboard is not None else DashboardState())


def test_a_hand_pause_showed_only_after_a_restart():
    """The first cycle publishes act; the operator pauses; the next cycle publishes shadow."""
    engine = _Engine(dict(ACT))
    app = _app(engine)
    Application._publish_live_tiers(app, T0)
    assert app.dashboard.live_tiers == ACT and app.dashboard.live_tiers_at == T0
    engine.tiers = {**ACT, "long_term": "shadow"}
    Application._publish_live_tiers(app, T0 + dt.timedelta(seconds=60))
    assert app.dashboard.live_tiers["long_term"] == "shadow"
    assert app.dashboard.live_tiers_at == T0 + dt.timedelta(seconds=60)


def test_the_published_tiers_are_a_copy_of_the_engines_dict():
    engine = _Engine(dict(ACT))
    app = _app(engine)
    Application._publish_live_tiers(app, T0)
    engine.tiers["long_term"] = "shadow"
    assert app.dashboard.live_tiers["long_term"] == "paper"


def test_each_strategy_keeps_the_time_it_was_first_read_at_its_current_tier():
    """The setting carries no time, so the page's "since" is the first reading that showed the
    strategy at its present tier: unchanged tiers keep their time, a changed one takes the new."""
    engine = _Engine(dict(ACT))
    app = _app(engine)
    Application._publish_live_tiers(app, T0)
    assert app.dashboard.live_tiers_since == {k: T0 for k in ACT}
    t1 = T0 + dt.timedelta(seconds=60)
    engine.tiers = {**ACT, "long_term": "shadow"}
    Application._publish_live_tiers(app, t1)
    since = app.dashboard.live_tiers_since
    assert since["long_term"] == t1, "the pause was stamped with the old time"
    assert since["macd_rsi"] == T0, "an unchanged tier was re-stamped on every cycle"
    t2 = t1 + dt.timedelta(seconds=60)
    Application._publish_live_tiers(app, t2)
    assert app.dashboard.live_tiers_since["long_term"] == t1
    engine.tiers = dict(ACT)                              # resumed: the new tier gets a new time
    Application._publish_live_tiers(app, t2 + dt.timedelta(seconds=60))
    assert app.dashboard.live_tiers_since["long_term"] == t2 + dt.timedelta(seconds=60)


def test_the_publish_is_throttled_to_one_settings_read_in_thirty_seconds():
    engine = _Engine(dict(ACT))
    app = _app(engine)
    Application._publish_live_tiers(app, T0)
    Application._publish_live_tiers(app, T0 + dt.timedelta(seconds=10))
    Application._publish_live_tiers(app, T0 + dt.timedelta(seconds=29))
    assert engine.reads == 1, "a faster loop read the settings table on every cycle"
    Application._publish_live_tiers(app, T0 + dt.timedelta(seconds=31))
    assert engine.reads == 2


def test_a_failing_settings_read_never_reaches_the_cycle_and_keeps_the_last_good_tiers(caplog):
    engine = _Engine(dict(ACT))
    app = _app(engine)
    Application._publish_live_tiers(app, T0)
    engine.tiers = RuntimeError("postgres is down")
    with caplog.at_level(logging.ERROR):
        Application._publish_live_tiers(app, T0 + dt.timedelta(seconds=60))    # must not raise
    assert app.dashboard.live_tiers == ACT, "a failed read blanked or invented a tier"
    assert app.dashboard.live_tiers_at == T0, "the old reading was stamped as new"
    assert any("live strategy tiers" in r.getMessage() for r in caplog.records)


def test_a_failed_read_is_retried_on_the_next_cycle_not_held_off_for_thirty_seconds():
    engine = _Engine(RuntimeError("down"))
    app = _app(engine)
    Application._publish_live_tiers(app, T0)
    engine.tiers = {**ACT, "long_term": "shadow"}
    Application._publish_live_tiers(app, T0 + dt.timedelta(seconds=5))
    assert app.dashboard.live_tiers["long_term"] == "shadow"


def test_an_empty_answer_is_not_published_as_a_tier():
    app = _app(_Engine({}))
    Application._publish_live_tiers(app, T0)
    assert app.dashboard.live_tiers is None
    app = _app(_Engine(None))
    Application._publish_live_tiers(app, T0)
    assert app.dashboard.live_tiers is None


def test_no_dashboard_is_a_no_op():
    app = types.SimpleNamespace(engine=_Engine(dict(ACT)), dashboard=None)
    Application._publish_live_tiers(app, T0)            # must not raise


def test_the_real_engine_property_is_what_the_publish_reads():
    """Against ``Engine.promoted_strategies`` itself (its getter, on a stand-in carrying the two
    attributes it reads): the live hook's answer wins, and a hook that raises falls back to the
    boot copy exactly as the engine does for its own submission gate. One mechanism, not two."""
    from tbot.engine import Engine

    class _Standin:
        promoted_strategies = Engine.promoted_strategies          # the real property object

        def __init__(self, hook, config):
            self.refresh_promoted_strategies = hook
            self.config = config

    boot = {"long_term_mode": "act", "opening_drive_mode": "shadow", "macd_rsi_mode": "shadow",
            "signal_desk_mode": "shadow"}
    live = {"long_term": "shadow", "opening_drive": "shadow", "macd_rsi": "shadow",
            "signal_desk": "shadow"}
    app = _app(_Standin(lambda: live, boot))
    Application._publish_live_tiers(app, T0)
    assert app.dashboard.live_tiers["long_term"] == "shadow", (
        "the page followed the boot copy, not the live re-read")

    def down():
        raise RuntimeError("settings table unreachable")

    app = _app(_Standin(down, boot))
    Application._publish_live_tiers(app, T0)
    assert app.dashboard.live_tiers["long_term"] == "paper", (
        "with the live read down the engine's own fallback (the boot copy) is what is shown")


def test_the_publish_cannot_reach_an_order():
    """The method's code (not its docstring) names the engine's property, the dashboard's two
    fields and nothing from the order path."""
    import ast
    import textwrap

    tree = ast.parse(textwrap.dedent(inspect.getsource(Application._publish_live_tiers)))
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    forbidden = {"submit", "broker", "place_order", "OrderIntent", "apply_fill", "settings",
                 "config", "set", "write_text", "execute", "commit"}
    assert not names & forbidden, names & forbidden
    assigned = {n.attr for n in ast.walk(tree)
                if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store)}
    assert assigned == {"live_tiers", "live_tiers_at", "live_tiers_since",
                        "_live_tiers_read_at"}, assigned


def test_the_cycle_calls_the_publish_on_every_pass_in_its_own_try():
    """A method nobody calls is not a feature. It runs inside ``run_once``'s dashboard block,
    in a try of its own, so a failure there cannot skip the dashboard's other updates."""
    src = inspect.getsource(Application.run_once)
    assert "self._publish_live_tiers(at)" in src
    block = src[src.index("self._publish_live_tiers(at)") - 400:src.index("self._publish_live_tiers(at)")]
    assert "try:" in block
