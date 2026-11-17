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
import json
import logging
import threading
import types

import httpx
import respx

from tbot.app import LIVE_TIERS_MIN_INTERVAL_S, Application, build
from tbot.data.sources import NEWS_SOURCES
from tbot.engine import Engine
from tbot.web.api import DashboardState
from tests.test_app import RSS

T0 = dt.datetime(2026, 11, 17, 15, 0, tzinfo=dt.UTC)
STEP = dt.timedelta(seconds=120)      # LIVE_TIERS_MIN_INTERVAL_S: one settings read per 120 s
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
    Application._publish_live_tiers(app, T0 + STEP)
    assert app.dashboard.live_tiers["long_term"] == "shadow"
    assert app.dashboard.live_tiers_at == T0 + STEP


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
    t1 = T0 + STEP
    engine.tiers = {**ACT, "long_term": "shadow"}
    Application._publish_live_tiers(app, t1)
    since = app.dashboard.live_tiers_since
    assert since["long_term"] == t1, "the pause was stamped with the old time"
    assert since["macd_rsi"] == T0, "an unchanged tier was re-stamped on every cycle"
    t2 = t1 + STEP
    Application._publish_live_tiers(app, t2)
    assert app.dashboard.live_tiers_since["long_term"] == t1
    engine.tiers = dict(ACT)                              # resumed: the new tier gets a new time
    Application._publish_live_tiers(app, t2 + STEP)
    assert app.dashboard.live_tiers_since["long_term"] == t2 + STEP


def test_the_time_a_strategy_was_last_read_as_paper_is_kept_for_the_page():
    """F4: the page needs to know whether the tier read ACT after an automatic pause fired, to tell
    a resume-then-hand-pause from the automatic pause still standing."""
    engine = _Engine({**ACT, "long_term": "shadow"})
    app = _app(engine)
    Application._publish_live_tiers(app, T0)
    last = app.dashboard.live_tiers_last_paper
    assert "long_term" not in last, "a strategy never read as paper was given a time"
    assert last["macd_rsi"] == T0
    engine.tiers = dict(ACT)                                   # resumed
    Application._publish_live_tiers(app, T0 + STEP)
    assert app.dashboard.live_tiers_last_paper["long_term"] == T0 + STEP
    engine.tiers = {**ACT, "long_term": "shadow"}              # paused again, by hand
    Application._publish_live_tiers(app, T0 + 2 * STEP)
    last = app.dashboard.live_tiers_last_paper
    assert last["long_term"] == T0 + STEP, "the time of the last act reading was overwritten"
    assert last["macd_rsi"] == T0 + 2 * STEP, "a strategy still acting was not re-stamped"


def test_the_publish_is_throttled_to_one_settings_read_in_two_minutes():
    """The engine does not read the tiers every cycle (only a tagged candidate that passed every
    rule does), so this publish is the main reader: every read logs and rewrites the cache."""
    assert LIVE_TIERS_MIN_INTERVAL_S == 120.0
    engine = _Engine(dict(ACT))
    app = _app(engine)
    Application._publish_live_tiers(app, T0)
    Application._publish_live_tiers(app, T0 + dt.timedelta(seconds=60))
    Application._publish_live_tiers(app, T0 + dt.timedelta(seconds=119))
    assert engine.reads == 1, "a one-minute loop read the settings table on every cycle"
    Application._publish_live_tiers(app, T0 + dt.timedelta(seconds=121))
    assert engine.reads == 2


def test_a_failing_settings_read_never_reaches_the_cycle_and_keeps_the_last_good_tiers(caplog):
    engine = _Engine(dict(ACT))
    app = _app(engine)
    Application._publish_live_tiers(app, T0)
    engine.tiers = RuntimeError("postgres is down")
    with caplog.at_level(logging.ERROR):
        Application._publish_live_tiers(app, T0 + STEP)    # must not raise
    assert app.dashboard.live_tiers == ACT, "a failed read blanked or invented a tier"
    assert app.dashboard.live_tiers_at == T0, "the old reading was stamped as new"
    assert any("live strategy tiers" in r.getMessage() for r in caplog.records)


def test_a_failed_read_is_retried_on_the_next_cycle_not_held_off_for_two_minutes():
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
    assert assigned == {"live_tiers", "live_tiers_at", "live_tiers_since", "live_tiers_last_paper",
                        "_live_tiers_read_at"}, assigned


@respx.mock
def test_a_cycle_ran_and_never_published_the_live_tier(tmp_path):
    """Behaviour, not a grep: the real ``run_once`` of a real built app publishes the tiers.

    A source-text check passed ``if False: self._publish_live_tiers(at)``. Modelled on the
    protection-publish test in ``tests/test_app.py``: the fixture has published nothing, one
    cycle runs, and the dashboard holds the engine's tiers stamped with that cycle's clock.
    """
    for spec in NEWS_SOURCES:
        if spec.enabled:
            respx.get(spec.url).mock(return_value=httpx.Response(200, content=RSS))
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        assert app.dashboard is not None
        assert app.dashboard.live_tiers is None, (
            "the fixture has already published; the test would prove nothing")
        at = dt.datetime(2026, 9, 3, 20, 0, tzinfo=dt.UTC)
        app.run_once(at)
        assert app.dashboard.live_tiers is not None, (
            "the cycle ran and published no live tier: the page would show the boot copy for ever")
        assert app.dashboard.live_tiers_at == at
        assert set(app.dashboard.live_tiers) == {"opening_drive", "macd_rsi", "signal_desk",
                                                  "long_term"}
        assert app.dashboard.live_tiers == dict(app.engine.promoted_strategies)
    finally:
        app.close()


# ------------------------------------------------------------------ log noise (F3)
QUIET_LOGGERS = ("tbot.storage.config_table", "tbot.storage.config_sync")


class _Standin:
    """Carries what ``Engine.promoted_strategies`` reads, over a REAL settings table."""

    promoted_strategies = Engine.promoted_strategies

    def __init__(self, hook, config):
        self.refresh_promoted_strategies = hook
        self.config = config


def _real_settings(tmp_path):
    from tbot.config import load_config
    from tbot.learning.tier_promotion import promoted_strategies
    from tbot.storage.config_sync import refresh_overlay
    from tbot.storage.config_table import ConfigTable

    cache = tmp_path / "config_cache.json"
    cache.write_text(json.dumps({"long_term_mode": "shadow", "max_trades_per_day": 7,
                                 "opening_drive_mode": "shadow"}))
    built_in = load_config(env={})
    table = ConfigTable(mirror=None, cache_path=cache)
    return built_in, (lambda: promoted_strategies(refresh_overlay(table, built_in, env={})))


def _from_quiet_loggers(caplog):
    return [r for r in caplog.records if r.name in QUIET_LOGGERS]


def _routine_drift_line() -> str:
    """A real per-row drift line, written by ``config_sync.describe`` itself: the routine
    WARNING the page read must keep out of the log, never a hand-typed stand-in."""
    from tbot.storage.config_sync import describe
    (line,) = describe({"max_trades_per_day": (7, 15)})
    return line


_ROUTINE_DRIFT_LINE = _routine_drift_line()


def test_the_page_read_logged_every_changed_settings_row_every_minute(tmp_path, caplog):
    """Each read logs 1 INFO and 1 WARNING per settings row that differs from its default. The
    page's read is the main reader, so left alone it wrote about 1,440 x 5 lines a day. While the
    page's read is on, those two loggers pass only ERROR and above; the engine's own gate read
    and the boot read are untouched."""
    built_in, hook = _real_settings(tmp_path)
    standin = _Standin(hook, built_in)
    app = _app(standin)
    with caplog.at_level(logging.DEBUG):
        Application._publish_live_tiers(app, T0)
        Application._publish_live_tiers(app, T0 + STEP)
    assert app.dashboard.live_tiers["long_term"] == "shadow", "the page did not read the settings"
    assert _from_quiet_loggers(caplog) == [], [r.getMessage() for r in _from_quiet_loggers(caplog)]
    caplog.clear()
    with caplog.at_level(logging.DEBUG):
        tiers = standin.promoted_strategies                  # the engine's own gate read
    assert tiers["long_term"] == "shadow"
    levels = sorted(r.levelno for r in _from_quiet_loggers(caplog))
    assert levels == [logging.INFO, logging.WARNING, logging.WARNING], levels


def test_an_error_during_the_page_read_is_still_logged_and_the_quiet_ends(caplog):
    """Only the routine lines are held back: an ERROR passes, a raising read clears the quiet, a
    second thread is never quieted, and the next ordinary log line comes through."""
    sync = logging.getLogger("tbot.storage.config_sync")

    def hook():
        sync.warning("%s", _ROUTINE_DRIFT_LINE)              # the routine per-row line, held back
        sync.error("a real failure, kept")
        other = threading.Thread(target=lambda: sync.warning("another thread, kept"))
        other.start()
        other.join()
        raise RuntimeError("settings table unreachable")

    app = _app(_Standin(hook, {"long_term_mode": "act"}))
    with caplog.at_level(logging.DEBUG):
        Application._publish_live_tiers(app, T0)             # the property falls back; no raise
        sync.warning("after the page read")
    said = [r.getMessage() for r in caplog.records if r.name == "tbot.storage.config_sync"]
    assert _ROUTINE_DRIFT_LINE not in said
    assert "a real failure, kept" in said
    assert "another thread, kept" in said, "the quiet leaked to another thread"
    assert "after the page read" in said, "the quiet was left on after the read ended"


def test_a_publish_that_raises_still_ends_the_quiet(caplog):
    """The quiet is cleared in a ``finally``: an engine that raises past the property leaves it off."""
    sync = logging.getLogger("tbot.storage.config_sync")

    class _Boom:
        @property
        def promoted_strategies(self):
            sync.warning("%s", _ROUTINE_DRIFT_LINE)          # held back while the page reads
            raise RuntimeError("anything")

    app = _app(_Boom())
    with caplog.at_level(logging.DEBUG):
        Application._publish_live_tiers(app, T0)
        sync.warning("later")
    said = [r.getMessage() for r in caplog.records if r.name == "tbot.storage.config_sync"]
    assert said == ["later"], said


# ------------------------------------------------ NN1: only the routine lines are held back
def test_the_page_read_hid_a_real_settings_warning(tmp_path, caplog, monkeypatch):
    """The page's read held back EVERY warning from the two settings loggers, the real ones too:
    "last-known-good settings unreadable", "could not cache the settings" and "could not reconcile
    the settings table" are each a thing the operator has to be told, and each was dropped
    whenever the page happened to be the reader. Only INFO and the routine per-row drift lines
    (the lines ``config_sync.describe`` writes, and the "environment sets it explicitly" line) are
    held back. These warnings come out of the real modules, not typed in."""
    from tbot.app import _quiet_page_read
    from tbot.config import load_config
    from tbot.storage import config_sync
    from tbot.storage.config_table import ConfigTable

    built_in = load_config(env={})
    bad_cache = tmp_path / "config_cache.json"
    bad_cache.write_text("{ this is not json")
    table = ConfigTable(mirror=None, cache_path=bad_cache)
    blocked = tmp_path / "a_file"
    blocked.write_text("x")                                   # a file where a directory is needed
    cannot_cache = ConfigTable(mirror=None, cache_path=blocked / "cache.json")

    def boom(*_a, **_k):
        raise RuntimeError("the drift check failed")

    monkeypatch.setattr(config_sync, "drift", boom)
    with caplog.at_level(logging.DEBUG), _quiet_page_read():
        table.load(built_in)                                  # the unreadable last-known-good file
        cannot_cache._to_cache({"max_trades_per_day": 7})
        config_sync.apply_overlay(built_in, {"max_trades_per_day": 7}, env={})
    said = [r.getMessage() for r in _from_quiet_loggers(caplog) if r.levelno >= logging.WARNING]
    assert any(m.startswith("last-known-good settings unreadable") for m in said), said
    assert any(m.startswith("could not cache the settings") for m in said), said
    assert any(m.startswith("could not reconcile the settings table") for m in said), said


def test_a_routine_drift_line_was_logged_on_every_page_read(caplog):
    """The other direction: the routine lines stay held back, the real line beside them does not.
    A settings row that differs from its default is said by ``config_sync.describe`` at WARNING,
    once per row per read (about 1,440 x 5 lines a day at the page's own cadence), and a row the
    environment overrules is named once per read too. Neither belongs in the log of a page read;
    both stay in the ordinary read's."""
    from tbot.app import _quiet_page_read
    from tbot.config import load_config
    from tbot.storage.config_sync import apply_overlay

    env = {"TBOT_MAX_DTE": "30"}
    built_in = load_config(env=env)
    sync = logging.getLogger("tbot.storage.config_sync")
    overlay = {"max_trades_per_day": 7, "max_dte": 60}
    with caplog.at_level(logging.DEBUG):
        with _quiet_page_read():
            apply_overlay(built_in, overlay, env=env)
            sync.warning("could not reconcile the settings table (OSError); using it unchanged")
        apply_overlay(built_in, overlay, env=env)                        # not in a page read
    msgs = [r.getMessage() for r in caplog.records if r.name == "tbot.storage.config_sync"]
    drift_lines = [m for m in msgs if m.startswith("max_trades_per_day:")]
    env_lines = [m for m in msgs if "max_dte" in m and "environment" in m]
    assert len(drift_lines) == 1, ("the drift line was held back off the ordinary read and "
                                   f"logged on the page's, or the reverse: {drift_lines}")
    assert len(env_lines) == 1, env_lines
    assert any(m.startswith("could not reconcile") for m in msgs)


# ------------------------------------------------ NN5: the docstring said 30 seconds
def test_the_live_tiers_docstring_said_thirty_seconds_while_the_publish_waited_two_minutes():
    """``DashboardState.live_tiers`` documents the publish rhythm. It said "at most every 30
    seconds" after the interval became 120. A comment that gives the wrong number is a
    measurement nobody can check against the code, so it is held to the constant."""
    import ast
    import pathlib

    import tbot.web.api as api

    tree = ast.parse(pathlib.Path(api.__file__).read_text(encoding="utf-8"))
    cls = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "DashboardState")
    body = cls.body
    doc = None
    for i, node in enumerate(body):
        if (isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") == "live_tiers"
                and i + 1 < len(body) and isinstance(body[i + 1], ast.Expr)):
            doc = body[i + 1].value.value
    assert doc, "the live_tiers attribute lost its docstring"
    assert f"at most every {LIVE_TIERS_MIN_INTERVAL_S:.0f} seconds" in doc, doc
    assert "30 seconds" not in doc
