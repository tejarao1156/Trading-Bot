"""The signal desk's money gate: mirrors test_drive_money_gate.py.

Not one of the five live signals, nor their mirrors, may ever place an order
where real money can move. This is untested-edge code going live for the
first time, so it is treated as the single most important thing this feature
writes -- and it reuses the exact mechanism `read_drive` already runs
(`tbot.compute.money_gate.real_money_refusal`) rather than a second, driftable
way of asking the same question. Every test here has a direct counterpart in
`test_drive_money_gate.py`, parametrised the same way and for the same reason.
"""
from __future__ import annotations

import datetime as dt

import pytest
from test_conviction import _regime
from test_strategy_lab import _quote

from tbot.compute.money_gate import real_money_refusal
from tbot.config import load_config
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.shadow_learning.compute.opening_drive import read_drive
from tbot.shadow_learning.compute.signal_desk import LIVE_SIGNALS, propose_signal_desk
from tbot.shadow_learning.research.lab_signals import reading_for

NOW = dt.datetime(2026, 9, 8, 14, 30, tzinfo=dt.UTC)      # 10:30 ET
IN_WINDOW = dt.datetime(2026, 9, 17, 9, 50, tzinfo=ET)    # matches the drive's own fixture


def _why(env, remote, **over):
    cfg = load_config(env) | {"dry_run": False} | over
    return real_money_refusal(cfg, venue_is_remote=remote) or ""


def _money_gated(why: str) -> bool:
    return "lab strategy" in why or "whose money" in why


# --------------------------------------------------------- real_money_refusal
def test_a_paper_sandbox_no_longer_bars_the_signal_desk():
    """TOO STRICT, mirrored from the drive's own regression. A remote paper
    venue must not bar a paper-only strategy."""
    assert not _money_gated(_why({}, True))


def test_real_money_through_an_in_process_adapter_is_barred():
    """TOO LOOSE, and the more dangerous half. The profile does not care
    where the socket is -- it cares whose money it is."""
    assert _money_gated(_why({"HOOD_TOKEN": "t"}, False))
    assert _money_gated(_why({"IBKR_ACCOUNT": "U1"}, False))


@pytest.mark.parametrize("env", [
    {"TBOT_PROFILE": "prod"},
    {"HOOD_TOKEN": "t"},
    {"ROBINHOOD_USERNAME": "u"},
    {"IBKR_ACCOUNT": "U1"},
    {"TBOT_PROFILE": "paper", "HOOD_TOKEN": "t"},     # credentials overrule the flag
    {"TBOT_PROFILE": "production"},                    # a typo reads as prod
])
def test_the_signal_desk_never_runs_where_the_operators_own_money_can_move(env):
    assert _money_gated(_why(env, True)), f"{env} did not bar the signal desk"
    assert _money_gated(_why(env, False)), f"{env} did not bar it in-process"


def test_an_unknown_venue_on_paper_still_refuses():
    assert "no reading of where" in _why({}, None)


def test_dry_run_needs_no_venue_reading():
    cfg = load_config({}) | {"dry_run": True}
    assert real_money_refusal(cfg, venue_is_remote=None) is None


def test_an_absent_profile_reads_as_prod():
    cfg = {k: v for k, v in load_config({}).items() if k != "profile"}
    cfg["dry_run"] = False
    assert _money_gated(real_money_refusal(cfg, venue_is_remote=True) or "")


# --------------------------------- the two gates must never be able to drift
@pytest.mark.parametrize("env,venue_is_remote,dry_run", [
    ({}, True, False),
    ({}, False, False),
    ({}, None, False),
    ({}, None, True),
    ({"TBOT_PROFILE": "prod"}, True, False),
    ({"HOOD_TOKEN": "t"}, False, False),
    ({"IBKR_ACCOUNT": "U1"}, None, True),
    ({"TBOT_PROFILE": "production"}, False, False),
    ({"TBOT_PROFILE": "paper", "ROBINHOOD_USERNAME": "u"}, True, True),
])
def test_the_signal_desk_gate_agrees_with_the_drives_gate(env, venue_is_remote,
                                                          dry_run):
    """Two independent implementations of "whose money is this" must never be
    able to answer differently -- that is precisely "a second, different way
    of asking the same question", which this session was told not to build.

    `read_drive` is asked its full question (it also reads `learning_mode`,
    `opening_drive_enabled` and the trading window, none of which bears on the
    money question), so this compares only the money-shaped half of its
    refusal against `real_money_refusal`'s answer -- both `None` or both
    naming the same fact.
    """
    cfg = load_config(env) | {"dry_run": dry_run, "opening_drive_enabled": True,
                              "learning_mode": True}
    drive_reading = read_drive(now=IN_WINDOW, series=None, config=cfg,
                               drive_log=None, venue_is_remote=venue_is_remote)
    drive_money_gated = _money_gated(drive_reading.why or "")

    desk_refusal = real_money_refusal(cfg, venue_is_remote=venue_is_remote)
    desk_money_gated = desk_refusal is not None

    assert drive_money_gated == desk_money_gated, (
        f"the drive and the signal desk disagreed on {env}, "
        f"venue_is_remote={venue_is_remote}, dry_run={dry_run}: "
        f"drive={drive_reading.why!r} desk={desk_refusal!r}")


# ------------------------------------------------- the desk itself, end to end
@pytest.fixture()
def chain():
    """Cheap, liquid, one-tick-spread quotes on both sides, well under the
    default $250 cap, purpose-built the same way
    `test_strategy_lab.chain` is -- see that fixture's own docstring for why
    a real capture will not do.
    """
    from tbot.data.chain import ChainSnapshot

    expiry = dt.date(2026, 9, 18)     # 10 days out: comfortably past MIN_DTE
    spot = 356.55
    quotes = [
        _quote(expiry, 370.0, "C", 1.75, 1.80, delta=0.35, theta=-0.05,
              volume=9000.0, oi=2000.0),
        _quote(expiry, 345.0, "P", 1.75, 1.80, delta=0.35, theta=-0.05,
              volume=9000.0, oi=2000.0),
    ]
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=NOW, ingest_ts=NOW,
                         spot=spot, quotes=quotes, publisher_stamped=True,
                         underlying_last=spot, underlying_realtime=True)


@pytest.fixture()
def view(chain):
    from tbot.compute.marketview import build_view
    from tbot.compute.regime import Extension, Momentum

    chart = _regime(Momentum.RISING, Extension.OVERBOUGHT, rsi=82)
    return build_view(chain, [], now=NOW, chart=chart)


def _rows(view, cfg):
    return view.affordable(config=cfg, max_cost=250.0, dte_min=1, dte_max=45,
                           delta_min=cfg["single_leg_delta_min"],
                           delta_max=cfg["single_leg_delta_max"])


@pytest.mark.parametrize("env", [
    {"TBOT_PROFILE": "prod"},
    {"HOOD_TOKEN": "t"},
    {"IBKR_ACCOUNT": "U1"},
])
def test_no_signal_desk_intent_is_ever_built_in_prod(env, view):
    """The end-to-end check: even a chart hot enough that every signal reads a
    clear "up" view (`momentum`, `negative_gamma` when gamma cooperates,
    `conviction`) produces zero `OrderIntent`s when the profile is prod --
    every signal, both directions."""
    cfg = load_config(env) | {"dry_run": False, "learning_act_threshold": 0.20}
    rows = _rows(view, cfg)
    assert rows, "the fixture must offer at least one affordable contract"
    intents, note = propose_signal_desk(
        view=view, rows=rows, snapshot=view.snapshot, config=cfg, cap=250.0,
        act_threshold=cfg["learning_act_threshold"], chart_cap=1.0,
        level=Level.L4_FULL, venue_is_remote=True)
    assert intents == [], f"{env} produced order intents: {intents}"
    assert note is not None and "money-gated" in note


def test_a_reading_that_clears_the_bar_still_builds_no_order_on_paper_prod(view):
    """A stronger check than "zero intents": at least one of the five signals
    genuinely clears the acting threshold on this fixture (proving the gate is
    not merely winning by nothing having a view), and still nothing is built.
    """
    cfg = load_config({"TBOT_PROFILE": "prod"}) | {"dry_run": False,
                                                    "learning_act_threshold": 0.20}
    cleared = [name for name in LIVE_SIGNALS
              if (r := reading_for(view, name, chart_cap=1.0)) is not None
              and r.direction in ("up", "down")
              and r.confidence >= cfg["learning_act_threshold"]]
    assert cleared, "fixture is too weak: nothing cleared the bar to gate"
    rows = _rows(view, cfg)
    intents, _note = propose_signal_desk(
        view=view, rows=rows, snapshot=view.snapshot, config=cfg, cap=250.0,
        act_threshold=cfg["learning_act_threshold"], chart_cap=1.0,
        level=Level.L4_FULL, venue_is_remote=True)
    assert intents == []


def test_the_desk_trades_freely_on_paper_when_nothing_bars_it(view):
    """The gate's other half: paper, dry-run, must not refuse for money
    reasons. (It may still propose nothing for an unrelated reason -- this
    only asserts the refusal note is never a money one.)
    """
    cfg = load_config({}) | {"learning_act_threshold": 0.20}
    assert cfg["profile"] != "prod"
    rows = _rows(view, cfg)
    _intents, note = propose_signal_desk(
        view=view, rows=rows, snapshot=view.snapshot, config=cfg, cap=250.0,
        act_threshold=cfg["learning_act_threshold"], chart_cap=1.0,
        level=Level.L4_FULL, venue_is_remote=None)
    assert note is None or "money-gated" not in note
