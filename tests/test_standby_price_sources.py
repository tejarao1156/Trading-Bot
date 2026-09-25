"""Design §11.3 (2026-09-24 evening): every OTHER price source stays only
behind its own explicit switch, default ON, read at construction in `build`.

Requirement zero: with every switch left unset, the bot behaves exactly as it
did before this build (every standby stays on, exactly today's behaviour).
Each test is named after the mistake it guards.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.app import (
    _standby_on,
    build,
)


def _env(data_dir, **extra) -> dict[str, str]:
    return {"TBOT_DATA_DIR": str(data_dir), "TBOT_DRY_RUN": "true", **extra}


# ----------------------------------------------------------- _standby_on
@pytest.mark.parametrize("value", ["0", "false", "no", "off", "FALSE", " Off "])
def test_an_explicit_off_spelling_removed_a_standby(value):
    assert _standby_on({"K": value}, "K") is False


@pytest.mark.parametrize("env", [{}, {"K": ""}, {"K": "   "}, {"K": "1"},
                                 {"K": "true"}, {"K": "maybe"}, {"K": "2"}])
def test_absent_or_unrecognised_kept_a_standby_on(env):
    """The opposite direction from an arming switch: a standby's SAFE default
    is inclusive, so anything that is not a recognised "off" spelling stays
    on -- unlike `webull_armed`, where anything that is not a recognised "on"
    spelling stays off. Getting this backwards would either drop a standby a
    typo was never meant to remove, or (the arming direction) arm a venue by
    accident -- and this one is the standby direction."""
    assert _standby_on(env, "K") is True


# --------------------------------------------------------------- Cboe (chain)
def test_cboe_standby_off_removed_the_chain_source_entirely(tmp_path):
    """`0` must mean Cboe is never ASKED -- the same `SourceNotDue` distinction
    `_yahoo`/`_nasdaq` already use when switched off (a bare `None` would
    record a health FAILURE for a source nobody asked, and a critical source
    with a failure history pins the ladder). The fetcher entry can stay in
    the router's list -- the router already knows "not asked" from "failed" --
    the requirement is that no request is ever made."""
    from tbot.data.chain_router import SourceNotDue

    app = build(_env(tmp_path, TBOT_STANDBY_CBOE="0"))
    try:
        fetchers = dict(app.dashboard.chain_router.fetchers)
        with pytest.raises(SourceNotDue):
            fetchers["cboe_delayed"](dt.datetime(2026, 9, 24, 15, 0, tzinfo=dt.UTC))
    finally:
        app.close()


def test_cboe_standby_default_kept_todays_behaviour(tmp_path, monkeypatch):
    """Requirement zero: unset, Cboe is asked exactly as it always was.
    `fetch_chain` (never the network) is replaced by a spy so this proves the
    standby gate let the call through without touching a real host."""
    import tbot.app as app_module

    calls = []
    monkeypatch.setattr(app_module, "fetch_chain",
                        lambda *a, **k: calls.append(1) or None)
    app = build(_env(tmp_path))
    try:
        fetchers = dict(app.dashboard.chain_router.fetchers)
        fetchers["cboe_delayed"](dt.datetime(2026, 9, 24, 15, 0, tzinfo=dt.UTC))
        assert calls == [1], "the standby gate blocked Cboe with nothing switched off"
    finally:
        app.close()


# --------------------------------------------------------------- Pyth (spot)
def test_pyth_standby_off_removed_the_independent_spot_vote(tmp_path, monkeypatch):
    """`0` must mean Pyth is never even CONSTRUCTED, not merely never voted --
    a host with no key and a host that switched it off both read the same way
    downstream, and neither holds a connection open for nothing."""
    calls = []
    import tbot.app as app_module

    def _boom():
        calls.append(1)
        raise AssertionError("pyth_source() was called with the standby off")

    monkeypatch.setattr(app_module, "pyth_source", _boom)
    app = build(_env(tmp_path, TBOT_STANDBY_PYTH="0"))
    try:
        assert calls == []
        assert app.spot_rotation is not None
        assert app.spot_rotation.sources == []
    finally:
        app.close()


def test_pyth_standby_default_kept_todays_behaviour(tmp_path, monkeypatch):
    """Requirement zero: unset, `pyth_source()` is still called exactly as it
    always was (absent a key it still returns `None`, which is a supported
    degraded mode and not this switch's concern)."""
    calls = []
    import tbot.app as app_module

    real = app_module.pyth_source

    def _spy():
        calls.append(1)
        return real()

    monkeypatch.setattr(app_module, "pyth_source", _spy)
    app = build(_env(tmp_path))
    try:
        assert calls == [1]
    finally:
        app.close()


# ---------------------------------------------------- stockanalysis (spot)
def test_stockanalysis_standby_off_removed_only_the_spot_vote(tmp_path):
    """`0` must silence the spot-consensus contribution and leave the SAME
    client's bar chart untouched -- these are two different concerns sharing
    one client, and the switch's own docstring promises this."""
    app = build(_env(tmp_path, TBOT_STANDBY_STOCKANALYSIS="0"))
    try:
        assert app.standby_stockanalysis_spot is False
    finally:
        app.close()


def test_stockanalysis_standby_default_kept_todays_behaviour(tmp_path):
    app = build(_env(tmp_path))
    try:
        assert app.standby_stockanalysis_spot is True
    finally:
        app.close()


@pytest.mark.parametrize("switch,called", [("0", False), (None, True)])
def test_stockanalysis_standby_gate_reached_record_quote_spot(
        tmp_path, monkeypatch, switch, called):
    """The mistake this guards: a switch that changed a flag on the
    Application but that `run_once` never read, so the quote kept voting in
    the spot consensus regardless. Proven end to end: a real cycle, with
    `_record_quote_spot` itself replaced by a spy, run once with the switch
    off and once with it left at its default."""
    import tbot.app as app_module

    calls = []
    monkeypatch.setattr(
        app_module, "_record_quote_spot",
        lambda *a, **k: calls.append(1))

    extra = {} if switch is None else {"TBOT_STANDBY_STOCKANALYSIS": switch}
    app = build(_env(tmp_path, **extra))
    try:
        app.run_once(dt.datetime(2026, 9, 3, 20, 0, tzinfo=dt.UTC))
        assert (len(calls) > 0) == called, (
            f"switch={switch!r}: _record_quote_spot called {len(calls)} "
            f"time(s), expected called={called}")
    finally:
        app.close()
