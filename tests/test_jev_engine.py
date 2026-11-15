"""The hook, through the real decision cycle: a word can stop an entry and nothing more (LLM-JEV).

``tests/test_jev_hook.py`` tests rule R19 on its own. These run ``Engine.tick`` with
the simulated broker, so a rule that was written, tested and never put in the list
the engine evaluates fails HERE. Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json

from test_engine import OPEN, make_engine
from test_engine import ladder as ladder
from test_engine import registry as registry

from tbot.config import load_config
from tbot.llm.jev_board import write_board
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.legacy_real_tier import LEGACY_REAL_TIER
from tests.test_risk_rules import quote

DAY = OPEN.date()


def drive_entry(right: str = "C"):
    def propose(snap, clusters, result):
        # A $0.02 spread ($2.00 round-trip friction), as the shared fixture's own: R6 under the
        # QUICK-PROFIT multiple refuses a contract with more than $3.00 of friction, and these
        # tests are about R19, not about the cost gate. Moved from 1.38 / 1.42 at consolidation
        # (13 Oct 2026); the mid (1.40) is unchanged.
        q = quote(bid=1.39, ask=1.41, last=1.40, right=right,
                  occ_symbol=f"TSLA260918{right}00380000")
        return [OrderIntent(
            legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.42,
            submitted_at=OPEN, profit_target=q.round_trip_friction() * 10,
            quote_age_s=60.0, underlying_age_s=5.0,
            meta={"strategy": "opening_drive", "drive": {"direction": "up"}})]
    return propose


def board(tmp_path, word: str, *, ordinal: int = 1, minutes_ago: float = 3.0) -> None:
    asked = OPEN - dt.timedelta(minutes=minutes_ago)
    rows = [{"subject": f"drive|{DAY.isoformat()}|{ordinal}", "phase": "session",
             "kind": "drive", "status": "ANSWERED", "word": word, "confidence": 77,
             "asked_at": asked.isoformat(), "market_date": DAY.isoformat()}]
    write_board(tmp_path / "llm_board.json", rows, now=OPEN - dt.timedelta(seconds=20),
                state="ARMED", drive_date=DAY, next_ordinal=ordinal)


def config(tmp_path, **over) -> dict:
    # LEGACY_REAL_TIER (TIER-PROMOTION, 5 Nov 2026): these tests are about R19 stopping an
    # entry through the real engine, which needs the entry to be in the "act" tier in the
    # first place; opening_drive and signal_desk's sub-signals default to "shadow" now.
    return {**load_config(env={}), **LEGACY_REAL_TIER, "data_dir": str(tmp_path), **over}


def test_a_model_word_could_not_stop_an_entry_through_the_engine(ladder, snapshot, tmp_path):
    """With the host switch off an entry trades; with it on, a fresh contradicting word
    stops THAT entry, records R19 and nothing else changes."""
    board(tmp_path, "no")
    off = make_engine(ladder, snapshot, propose=drive_entry(), dry_run=False,
                      config=config(tmp_path), portfolio=Portfolio(starting_cash=2000.0))
    traded = off.tick(OPEN)
    assert traded.traded, "the switch is off by default: the entry goes through"
    assert "R19" not in [c for d in traded.decisions for c in d.reason_codes]
    assert not (tmp_path / "llm_jev_latch.json").exists()

    on = make_engine(ladder, snapshot, propose=drive_entry(), dry_run=False,
                     config=config(tmp_path, llm_jev_lower_enabled=True),
                     portfolio=Portfolio(starting_cash=2000.0))
    result = on.tick(OPEN)
    assert result.candidates == 1 and not result.traded and result.orders == []
    assert [d.reason_codes for d in result.decisions] == [["R19"]]
    latch = json.loads((tmp_path / "llm_jev_latch.json").read_text())
    assert latch[DAY.isoformat()]["subject"] == f"drive|{DAY.isoformat()}|1"


def test_a_cancelled_fire_was_entered_on_the_next_cycle_through_the_engine(
        ladder, snapshot, tmp_path):
    board(tmp_path, "no")
    engine = make_engine(ladder, snapshot, propose=drive_entry(), dry_run=False,
                         config=config(tmp_path, llm_jev_lower_enabled=True),
                         portfolio=Portfolio(starting_cash=2000.0))
    assert not engine.tick(OPEN).traded
    # a minute later the model has changed its mind, and then the board is gone
    board(tmp_path, "yes")
    assert not engine.tick(OPEN + dt.timedelta(minutes=1)).traded
    (tmp_path / "llm_board.json").unlink()
    later = engine.tick(OPEN + dt.timedelta(minutes=2))
    assert not later.traded and later.decisions[0].reason_codes == ["R19"]


def test_a_word_for_another_strategy_or_a_missing_board_stopped_a_cycle(
        ladder, snapshot, tmp_path):
    cfg = config(tmp_path, llm_jev_lower_enabled=True)
    # no board at all: no effect
    no_board = make_engine(ladder, snapshot, propose=drive_entry(), dry_run=False, config=cfg,
                           portfolio=Portfolio(starting_cash=2000.0)).tick(OPEN)
    assert no_board.traded
    # a board that contradicts, but the entry is not the named strategy
    board(tmp_path, "no")

    def other(snap, clusters, result):
        (intent,) = drive_entry()(snap, clusters, result)
        return [dataclasses.replace(intent, meta={"strategy": "mean_reversion"})]

    other_strategy = make_engine(ladder, snapshot, propose=other, dry_run=False, config=cfg,
                                 portfolio=Portfolio(starting_cash=2000.0)).tick(OPEN)
    assert other_strategy.traded
    # a word that AGREES with the side
    for sub in tmp_path.iterdir():
        sub.unlink()
    board(tmp_path, "yes")
    agreed = make_engine(ladder, snapshot, propose=drive_entry("C"), dry_run=False, config=cfg,
                         portfolio=Portfolio(starting_cash=2000.0)).tick(OPEN)
    assert agreed.traded


def test_r19_was_written_tested_and_never_put_in_the_engines_list(ladder, snapshot, tmp_path):
    from tbot.risk.rules import RULES, r19_the_model_may_only_lower

    assert r19_the_model_may_only_lower in RULES
    engine = make_engine(ladder, snapshot, propose=drive_entry(), dry_run=True,
                         config=config(tmp_path))
    result = engine.tick(OPEN)
    assert [v.rule for v in result.decisions[0].verdicts].count("R19") == 1
