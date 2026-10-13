"""The one switch: ``exit_arms_shadow_enabled``, True by default, reaching the engine.

EA-2 shipped ``exit_arms_enabled`` (False by default). Its first boot seeded a
``false`` row into the shared settings table, and a row outranks a changed default,
so EA-2-FOLLOW-1 (the ship-on policy) moved the engine to a NEW key nobody has seen,
``exit_arms_shadow_enabled``. ``exit_arms_enabled`` stays defined (False) for the
audits, and ``app.build`` mirrors the effective value into it so the dashboard's
readers say what is running. The key is read by ``app.build`` and handed to the
``Engine`` in one hunk; flipping it starts and stops the shadow step.
"""
from __future__ import annotations

import datetime as dt
import pathlib
import tempfile

import pytest

from tbot.app import build
from tbot.broker.base import Fill
from tbot.config import DEFAULTS, ENV_OVERRIDES, ConfigError, load_config
from tbot.data.chain import ChainSnapshot
from tbot.market_calendar import ET
from tbot.storage.exit_shadow import load_exit_shadow
from tests.test_risk_rules import quote as make_quote

OCC = "TSLA261002P00335000"


def test_the_audited_exit_arms_key_stays_defined_off_and_the_shipped_switch_defaults_on():
    assert DEFAULTS["exit_arms_enabled"] is False
    assert load_config(env={})["exit_arms_enabled"] is False
    assert DEFAULTS["exit_arms_shadow_enabled"] is True
    assert load_config(env={})["exit_arms_shadow_enabled"] is True


def test_the_env_override_name_is_tbot_exit_arms_shadow_enabled():
    assert ENV_OVERRIDES["TBOT_EXIT_ARMS_SHADOW_ENABLED"] == "exit_arms_shadow_enabled"
    for off in ("false", "0", "off", "no"):
        assert load_config(env={"TBOT_EXIT_ARMS_SHADOW_ENABLED": off}
                           )["exit_arms_shadow_enabled"] is False
    with pytest.raises(ConfigError):
        load_config(env={"TBOT_EXIT_ARMS_SHADOW_ENABLED": "sort-of"})


def test_the_env_override_name_is_tbot_exit_arms_enabled():
    assert ENV_OVERRIDES["TBOT_EXIT_ARMS_ENABLED"] == "exit_arms_enabled"
    assert load_config(env={"TBOT_EXIT_ARMS_ENABLED": "true"})["exit_arms_enabled"] is True
    assert load_config(env={"TBOT_EXIT_ARMS_ENABLED": "off"})["exit_arms_enabled"] is False


def test_an_unreadable_exit_arms_override_armed_the_shadow():
    """A typo must be refused at boot, never read as 'on' (or silently as 'off')."""
    with pytest.raises(ConfigError):
        load_config(env={"TBOT_EXIT_ARMS_ENABLED": "sort-of"})


def test_the_engine_hunk_in_app_py_is_one_line_of_each_kind():
    import tbot.app as app_mod

    src = pathlib.Path(app_mod.__file__).read_text()
    assert src.count('config["exit_arms_shadow_enabled"]') == 2    # the mirror, the engine
    assert "exit_arms_enabled=bool(config[\"exit_arms_shadow_enabled\"])," in src
    assert src.count('config["exit_arms_enabled"] = ') == 1        # the mirror only
    assert src.count("exit_shadow_conn=conn,") == 1


def _held_cycle(app, *, at: dt.datetime, bid: float, buy_at: dt.datetime | None):
    eng = app.engine
    if buy_at is not None and OCC not in eng.portfolio.positions:
        eng.portfolio.apply_fill(
            Fill(occ_symbol=OCC, quantity=1, price=0.95, fees=0.05, filled_at=buy_at,
                 spread_at_fill=0.04, venue="simulator"), fill_key="held")
    q = make_quote(occ_symbol=OCC, expiry=dt.date(2026, 10, 2), strike=335.0, right="P",
                   bid=bid, ask=round(bid + 0.04, 2), delta=-0.30, theta=-0.02)
    snap = ChainSnapshot(source="webull_chain", snapshot_ts=at, ingest_ts=at,
                         spot=335.0, quotes=[q], publisher_stamped=True)
    eng.spot_trail.note(335.0, at)
    return eng._run_exits(at, marks={OCC: q.mid}, snapshot=snap)


@pytest.mark.parametrize("env_value, expect_rows", [("false", False), ("true", True)])
def test_flipping_the_exit_arms_switch_started_and_stopped_the_step(env_value, expect_rows):
    """Through a real ``app.build``: with the key True a held lot's HOLD30 is
    written to the ledger; with it False (and by default) nothing is."""
    app = build({"TBOT_DATA_DIR": tempfile.mkdtemp(),
                 "TBOT_EXIT_ARMS_SHADOW_ENABLED": env_value})
    try:
        eng = app.engine
        assert eng.exit_arms_enabled is expect_rows
        assert eng.exit_shadow_conn is not None
        eng.process_started_at = dt.datetime(2026, 9, 28, 9, 0, tzinfo=ET)
        start = dt.datetime(2026, 9, 28, 10, 0, tzinfo=ET)
        for m in range(0, 36):
            _held_cycle(app, at=start + dt.timedelta(minutes=m), bid=0.92, buy_at=start)
        rows = load_exit_shadow(eng.exit_shadow_conn)
        assert bool(rows) is expect_rows
        if expect_rows:
            # HOLD30 by age, and the loser-cut arms added 13 Oct 2026 (the lot sits at 0.92
            # against 0.95 paid and never gets up $5).
            assert {r.rule for r in rows} == {"HOLD30", "CUT5", "CUT10"}
    finally:
        app.close()


def test_the_shipped_default_build_runs_the_shadow():
    """The ship-on policy: a default build has the shadow ON, and the old key that
    the dashboard reads says so too."""
    app = build({"TBOT_DATA_DIR": tempfile.mkdtemp()})
    try:
        assert app.config["exit_arms_shadow_enabled"] is True
        assert app.config["exit_arms_enabled"] is True
        assert app.engine.exit_arms_enabled is True
    finally:
        app.close()
