"""Canary: the paper desk at the configuration it SHIPS with (GA-B14 / GA-B25, 20 Nov 2026).

The suite does not run the live configuration. ``tests/conftest.py`` holds both paper-loss DEFAULTS
(`paper_loss_halts_enabled`, `paper_friction_budget_enabled`) at True for the whole session, so the
sixty files written when the halts always ran still test a desk that halts; the live bot ships them
False. Nearly every test that touches a halt also sets the key itself (``{HALTS: False}``) or the
$500 fixture book's own fractions, so a defect that exists only in the configuration the bot
actually runs is found by four files, and by none of the rest.

This test builds the engine from ``load_config(env={})`` and **nothing else**: no halt key, no
fraction, no capital is set by the test. It asks for ``real_paper_loss_switches`` so the defaults
are read as shipped, puts a book past every shipped limit on it, and requires the desk to carry on.
If a default is changed to halt, or a halt path starts to depend on a value the suite never ran
with, this fails where the rest of the suite still passes. Nobody edits ``tests/conftest.py`` for
this: the canary lives in its own file.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.broker.simulator import SimulatedBroker
from tbot.config import DEFAULTS, load_config, paper_loss_halts_off, paper_r7_off
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.drawdown import DrawdownHalt, float_state
from tbot.risk.losing_streak import ConsecutiveLossHalt, losing_streak
from tbot.risk.portfolio import Portfolio
from tests.test_losing_streak import FRI, MON, _day, _one_candidate

AT = dt.datetime(2026, 9, 14, 11, 0, tzinfo=ET)


def _shipped_book(cfg: dict) -> Portfolio:
    """The shipped float, two days of 90 percent of it lost between them: past the shipped daily
    kill switch (0.50 of the day's start), the shipped drawdown halt (0.80 of the float) and the
    shipped losing-days halt (two days over 10 percent)."""
    float_amount = float(cfg["capital"])
    loss = -(float_amount * 0.45)
    pf = Portfolio(starting_cash=float_amount)
    _day(pf, FRI, pnl=loss)
    _day(pf, MON, pnl=loss)
    return pf


def _engine(cfg: dict, pf: Portfolio, snapshot, tmp_path) -> tuple[Engine, DrawdownHalt,
                                                                    ConsecutiveLossHalt]:
    registry = SourceRegistry()
    registry.register("chain", critical=True, expected_gap_s=120)
    for name in registry.sources:
        registry.get(name).record_success(AT.astimezone(dt.UTC), content_ts=AT.astimezone(dt.UTC))
    ladder = CapabilityLadder(registry)
    ladder.evaluate(AT, market_open=True)
    ladder.evaluate(AT, market_open=True)
    drawdown = DrawdownHalt(tmp_path / "drawdown.json")
    streak = ConsecutiveLossHalt(tmp_path / "streak.json")
    engine = Engine(
        ladder=ladder, portfolio=pf, broker=SimulatedBroker(clock=AT), config=cfg,
        fetch_news=lambda now: [], fetch_chain=lambda now: snapshot, propose=_one_candidate,
        consecutive_loss_halt=streak, drawdown_halt=drawdown, dry_run=True)
    return engine, drawdown, streak


def test_the_shipped_paper_desk_was_halted_by_a_loss(real_paper_loss_switches, tmp_path, snapshot):
    cfg = load_config(env={})
    assert cfg["profile"] == "paper"
    assert DEFAULTS["paper_loss_halts_enabled"] is False, "the canary must read the shipped default"
    assert cfg["paper_loss_halts_enabled"] is False and cfg["paper_friction_budget_enabled"] is False
    assert paper_loss_halts_off(cfg) and paper_r7_off(cfg)
    pf = _shipped_book(cfg)
    # The premise, at the SHIPPED fractions and nothing set by this test: each limit is breached.
    assert float_state(pf, cfg, {}).breached, "the book is not past the shipped drawdown halt"
    assert losing_streak(pf, cfg).breached, "the book is not past the shipped losing-days halt"

    engine, drawdown, streak = _engine(cfg, pf, snapshot, tmp_path)
    result = engine.tick(AT)

    assert result.candidates == 1, (
        f"the shipped paper desk stopped proposing after a loss: {result.errors}")
    assert result.drawdown_halt is None and result.consecutive_loss_halt is None
    assert not drawdown.is_halted() and not streak.is_halted()
    assert not (tmp_path / "drawdown.json").exists() and not (tmp_path / "streak.json").exists(), (
        "a latch was written on a desk whose halts are shipped off")
    assert result.level.may_open, "the kill switch forced the ladder defensive at shipped defaults"
    assert engine._kill_switch(MON, {}) == (False, "")
    assert not [e for e in result.errors if "halt" in e.lower() or "kill" in e.lower()], result.errors


def test_a_prod_profile_at_shipped_defaults_still_halts(tmp_path, snapshot):
    """The other side of the canary, so it cannot pass by halting nothing anywhere: the same book on
    a prod profile, which pins both switches True, is halted on the same counts."""
    cfg = load_config(env={"TBOT_PROFILE": "prod"})
    assert cfg["profile"] == "prod" and cfg["paper_loss_halts_enabled"] is True
    pf = _shipped_book(cfg)

    engine, drawdown, _streak = _engine(cfg, pf, snapshot, tmp_path)
    result = engine.tick(AT)

    assert result.candidates == 0
    assert result.drawdown_halt is not None and drawdown.is_halted()


@pytest.mark.parametrize("key", ["paper_loss_halts_enabled", "paper_friction_budget_enabled"])
def test_the_canary_reads_a_default_the_suite_does_not_run_with(key, real_paper_loss_switches,
                                                                request):
    """A guard on the guard: with the opt-out the default is False, and without it the suite holds
    True. If a future conftest stopped holding them, this canary would have nothing to catch."""
    assert DEFAULTS[key] is False
