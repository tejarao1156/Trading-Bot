"""PAPER-LOSS-HALTS-OFF (18 Nov 2026): the three loss-triggered halts and R7 for ``long_term`` are
off on the PAPER account, and only there.

Plan ``docs/PLAN-2026-11-18-EVENING-BUILD.md`` section 6.5. Two switches, both False on paper:

* ``paper_loss_halts_enabled`` -- the daily kill switch, the cumulative drawdown halt and the
  consecutive-losing-days halt compute their readings (log, API, page) and halt nothing: no refusal
  row, no latch armed or written, an armed latch file ignored, ``expire_acknowledgement`` still run.
* ``paper_friction_budget_enabled`` -- R7 passes ("not enforced on paper") for a real-tier
  ``long_term`` BUY on a paper profile and for nothing else.

Both are pinned True on a prod profile or real-money credentials (``is not True``), read through
one fail-closed reader each (off only when the value ``is False`` and the profile is paper), and
rolled back by one row each set to True. **Not a measured edge, and not safer:** what it costs is
said in the plan. Every test is named after the mistake it prevents.

``tests/conftest.py`` runs every OTHER test with both DEFAULTS True (their old world); the tests
here that read the shipped default ask for ``real_paper_loss_switches``, and every other test builds
its configuration with the switch it means.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import logging
import os
import pathlib

import pytest
import respx
from fastapi.testclient import TestClient

from tbot.app import build
from tbot.config import (
    DEFAULTS,
    PAPER_FRICTION_BUDGET_PINNED,
    PAPER_FRICTION_BUDGET_ROLLBACK,
    PAPER_LOSS_HALTS_PINNED,
    PAPER_LOSS_HALTS_ROLLBACK,
    enforce_profile,
    load_config,
    paper_loss_halts_off,
    paper_r7_off,
    standing_rollback_rows,
)
from tbot.engine import Engine
from tbot.learning.paper_loss_halts_boot import report_paper_loss_switches
from tbot.market_calendar import ET
from tbot.risk.drawdown import DrawdownHalt, float_state
from tbot.risk.losing_streak import ConsecutiveLossHalt, losing_streak
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tbot.risk.rules import RuleContext, evaluate, r7_friction_budget
from tbot.storage.config_sync import apply_overlay
from tbot.web.api import DashboardState, create_app
from tests.legacy_friday import LEGACY_FRIDAY
from tests.page_harness import js
from tests.page_harness import run_page as _run_page
from tests.test_halts_book_exits import engine_for, snapshot_of
from tests.test_losing_streak import FRI, MON, _book, _engine
from tests.test_losing_streak import OPEN as STREAK_OPEN
from tests.test_risk_rules import account, quote

HALTS = "paper_loss_halts_enabled"
R7 = "paper_friction_budget_enabled"
PROD = {"TBOT_PROFILE": "prod"}
SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)


def paper(**over) -> dict:
    """The paper configuration with BOTH switches off (the shipped default), ``over`` on top."""
    return {**load_config(env={}), HALTS: False, R7: False, **over}


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


# ================================================================== the shipped default
def test_the_paper_default_still_halted_paper_trading(real_paper_loss_switches):
    """The SHIPPED default (read unpatched: this test asks for ``real_paper_loss_switches``) is
    False for both, on the paper profile, and the readers say so. A mutant default of True would
    leave every halt on and look like nothing: only this test reads the value as shipped."""
    assert DEFAULTS[HALTS] is False and DEFAULTS[R7] is False
    cfg = load_config(env={})
    assert cfg["profile"] == "paper" and cfg[HALTS] is False and cfg[R7] is False
    assert paper_loss_halts_off(cfg) is True and paper_r7_off(cfg) is True


def test_every_other_test_still_runs_with_the_halts_on():
    """The conftest patch: an ordinary test sees both DEFAULTS True, so the sixty files written
    when the halts always ran still test a desk that halts."""
    assert DEFAULTS[HALTS] is True and DEFAULTS[R7] is True
    cfg = load_config(env={})
    assert paper_loss_halts_off(cfg) is False and paper_r7_off(cfg) is False


# ============================================================================ the reader
@pytest.mark.parametrize("value", [0, 0.0, "false", "", None, [], 1, "off", "False"])
def test_the_reader_read_zero_or_a_string_as_off(value):
    """Off only when the value IS False: a ``0``, an empty string, a string, ``None`` or a missing
    key is not the operator's False (``0 == False`` is how a fail-open reader would read it)."""
    cfg = {"profile": "paper", HALTS: value, R7: value}
    assert paper_loss_halts_off(cfg) is False, value
    assert paper_r7_off(cfg) is False, value
    assert paper_loss_halts_off({"profile": "paper"}) is False
    assert paper_r7_off({"profile": "paper"}) is False
    assert paper_loss_halts_off({"profile": "paper", HALTS: False}) is True
    assert paper_r7_off({"profile": "paper", R7: False}) is True


@pytest.mark.parametrize("profile", [None, "", "Paper", "prod", "production", "live", 0])
def test_a_missing_profile_read_as_paper(profile):
    """A missing, misspelt or prod profile is NOT paper: the switch cannot take a brake off
    there. Fail closed, as ``Engine._held_read_mode`` is behind ``HELD_READ_PINNED``."""
    cfg = {HALTS: False, R7: False, "profile": profile}
    assert paper_loss_halts_off(cfg) is False
    assert paper_r7_off(cfg) is False
    bare = {HALTS: False, R7: False}
    assert paper_loss_halts_off(bare) is False and paper_r7_off(bare) is False


# ============================================================================= the pins
@pytest.mark.parametrize("asked", [False, 0, "false", None, "", 1])
def test_the_prod_profile_lost_its_kill_switch(asked):
    """A prod profile, a mistyped profile and real-money credentials all hold BOTH switches at
    exactly True at every door (a row, a ``TBOT_*`` line, ``enforce_profile``), judged with ``is
    not True``; and the engine, on that configuration, really halts."""
    base = load_config(env={})
    for env in (dict(PROD), {"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"},
                {"TBOT_PROFILE": "paper", "IBKR_ACCOUNT": "set"}, {"TBOT_PROFILE": "production"}):
        cfg = load_config(env=env)
        assert cfg["profile"] == "prod" and cfg[HALTS] is True and cfg[R7] is True, env
        line = {**env, "TBOT_PAPER_LOSS_HALTS_ENABLED": "false",
                "TBOT_PAPER_FRICTION_BUDGET_ENABLED": "false"}
        both = load_config(env=line)
        assert both[HALTS] is True and both[R7] is True, line
        forced = enforce_profile({**base, HALTS: asked, R7: asked}, dict(env))
        assert forced[HALTS] is True and forced[R7] is True, (env, asked)
        assert paper_loss_halts_off(forced) is False and paper_r7_off(forced) is False
    assert PAPER_LOSS_HALTS_PINNED == {HALTS: True}
    assert PAPER_FRICTION_BUDGET_PINNED == {R7: True}


def test_the_prod_profile_kill_switch_fired_through_the_engine(tmp_path, snapshot):
    """On the configuration a prod profile boots with (switches asked False, pinned True) the kill
    switch, the drawdown halt and the streak halt all still stop the desk."""
    pf = _book({FRI: -150.0, MON: -150.0})
    cfg = enforce_profile({**paper(capital=500.0), "profile": "prod"}, dict(PROD))
    dd = DrawdownHalt(tmp_path / "d.json")
    streak = ConsecutiveLossHalt(tmp_path / "s.json")
    eng = _engine(pf, streak=streak, config=cfg, drawdown_halt=dd, snapshot=snapshot)
    result = eng.tick(STREAK_OPEN)
    killed, why = eng._kill_switch(MON, {})
    assert killed and "kill switch" in why
    assert result.drawdown_halt and dd.is_halted()
    assert result.consecutive_loss_halt and streak.is_halted()


def test_a_rollback_row_did_not_bring_the_stops_back(tmp_path, snapshot, real_paper_loss_switches):
    """One row each set to True is the rollback: through the overlay the settings table uses it
    reads True, the readers say ON, the engine halts again, and a bare ``config_sync --apply``
    keeps the row (a row to KEEP, not clear: the default is the paper decision)."""
    shipped = load_config(env={})
    assert shipped[HALTS] is False and shipped[R7] is False
    rows = {HALTS: True, R7: True}
    merged = apply_overlay(shipped, rows)
    assert merged[HALTS] is True and merged[R7] is True
    assert paper_loss_halts_off(merged) is False and paper_r7_off(merged) is False
    assert PAPER_LOSS_HALTS_ROLLBACK == {HALTS: True}
    assert PAPER_FRICTION_BUDGET_ROLLBACK == {R7: True}
    kept = standing_rollback_rows(shipped, rows)
    assert HALTS in kept and R7 in kept
    for odd in (1, "true", 0):
        assert HALTS not in standing_rollback_rows(shipped, {HALTS: odd}), odd
        assert R7 not in standing_rollback_rows(shipped, {R7: odd}), odd

    pf = _book({FRI: -150.0, MON: -150.0})
    cfg = {**merged, "capital": 500.0, "max_position_fraction": 0.50,
           "drawdown_halt_fraction": 0.50, "kill_switch_daily_loss_fraction": 0.50}
    dd = DrawdownHalt(tmp_path / "d.json")
    streak = ConsecutiveLossHalt(tmp_path / "s.json")
    result = _engine(pf, streak=streak, config=cfg, drawdown_halt=dd,
                     snapshot=snapshot).tick(STREAK_OPEN)
    assert result.drawdown_halt and result.consecutive_loss_halt, "the rollback row did not halt"
    assert dd.is_halted() and streak.is_halted()


# ========================================================================= the three halts
def _losing_book() -> Portfolio:
    """$500 float, two losing days of $150 each: past the kill switch (0.50), the drawdown halt
    (0.50) and the two-losing-days halt (two days over 10%)."""
    return _book({FRI: -150.0, MON: -150.0})


HALT_CFG = dict(capital=500.0, max_position_fraction=0.50, drawdown_halt_fraction=0.50,
                kill_switch_daily_loss_fraction=0.50)
STREAK_CFG = {"consecutive_loss_days": 2, "consecutive_loss_day_fraction": 0.10, "capital": 500.0}


def _arm_both_latch_files(data_dir) -> None:
    """A drawdown file and a losing-streak file armed in ``data_dir``, under the names the
    capital command, ``--status`` and the bot all read (an ``arm`` that is refused returns False
    and writes nothing, so each is asserted)."""
    from tbot.risk.drawdown import FILENAME as DRAWDOWN_FILE
    from tbot.risk.losing_streak import FILENAME as STREAK_FILE

    when = dt.datetime(2026, 10, 1, 15, 0, tzinfo=dt.UTC)
    assert DrawdownHalt(data_dir / DRAWDOWN_FILE).arm(
        float_state(_losing_book(), {**HALT_CFG}, {}), when)
    assert ConsecutiveLossHalt(data_dir / STREAK_FILE).arm(
        losing_streak(_losing_book(), dict(STREAK_CFG)), when)


def test_a_paper_halt_stopped_paper_trading(tmp_path, snapshot):
    """Switch off, book past all three limits: the proposer is asked (``candidates == 1``), the
    ladder is not forced defensive by a kill switch, nothing is halted, and NO latch is armed or
    written. The same book with the switch on is halted on all three counts (the control)."""
    from tests.test_losing_streak import _one_candidate

    on_dd = DrawdownHalt(tmp_path / "on_d.json")
    on_streak = ConsecutiveLossHalt(tmp_path / "on_s.json")
    on = _engine(_losing_book(), streak=on_streak, drawdown_halt=on_dd, snapshot=snapshot,
                 propose=_one_candidate, config={**HALT_CFG, HALTS: True}).tick(STREAK_OPEN)
    assert on.candidates == 0 and on.drawdown_halt and on.consecutive_loss_halt
    assert on_dd.is_halted() and on_streak.is_halted()

    dd = DrawdownHalt(tmp_path / "d.json")
    streak = ConsecutiveLossHalt(tmp_path / "s.json")
    eng = _engine(_losing_book(), streak=streak, drawdown_halt=dd, snapshot=snapshot,
                  propose=_one_candidate, config={**HALT_CFG, HALTS: False})
    off = eng.tick(STREAK_OPEN)
    assert off.candidates == 1, f"a halt that is off still stopped the desk: {off.errors}"
    assert off.drawdown_halt is None and off.consecutive_loss_halt is None
    assert not dd.is_halted() and not streak.is_halted()
    assert not (tmp_path / "d.json").exists() and not (tmp_path / "s.json").exists(), (
        "a latch was written while the halts are off")
    assert off.level.may_open, "the kill switch still forced the ladder defensive"
    assert eng._kill_switch(MON, {}) == (False, "")


def test_a_halt_reading_became_a_refusal_row(tmp_path, snapshot, caplog):
    """The readings are said in the LOG and never in ``result.errors``: ``record_rejection`` turns
    every error into a refusal row, and a reading that stops nothing is not a refusal. Said once
    when it crosses its limit, not every cycle."""
    from tests.test_losing_streak import _one_candidate

    eng = _engine(_losing_book(), streak=ConsecutiveLossHalt(tmp_path / "s.json"),
                  drawdown_halt=DrawdownHalt(tmp_path / "d.json"), snapshot=snapshot,
                  propose=_one_candidate, config={**HALT_CFG, HALTS: False})
    with caplog.at_level(logging.INFO, logger="tbot.engine"):
        first = eng.tick(STREAK_OPEN)
        second = eng.tick(STREAK_OPEN)
    for result in (first, second):
        text = " | ".join(result.errors)
        for word in ("kill switch", "DRAWDOWN", "LOSING STREAK", "HALT"):
            assert word not in text, (word, result.errors)
        assert "HALT" not in result.summary()
    said = [r.getMessage() for r in caplog.records if "paper loss halts are OFF" in r.getMessage()]
    assert any("kill switch" in m for m in said), said
    assert any("drawdown halt" in m for m in said), said
    assert any("losing streak halt" in m for m in said), said
    assert len(said) == 3, f"the readings were said again every cycle: {said}"


def test_an_armed_latch_file_halted_paper(tmp_path, snapshot):
    """A latch file left armed is IGNORED while the switch is False (and nothing rewrites it), and
    OBEYED again the moment it is True: the file is the operator's record, not the switch's."""
    from tests.test_losing_streak import _one_candidate

    pf = _book({MON: +50.0})                      # a book with no halt condition at all
    for name, make in (("drawdown", lambda p: DrawdownHalt(p)),
                       ("streak", lambda p: ConsecutiveLossHalt(p))):
        path = tmp_path / f"{name}.json"
        latch = make(path)
        reading = (float_state(_losing_book(), {**HALT_CFG}, {}) if name == "drawdown"
                   else losing_streak(_losing_book(), {"consecutive_loss_days": 2,
                                                       "consecutive_loss_day_fraction": 0.10,
                                                       "capital": 500.0}))
        latch.arm(reading, dt.datetime.now(dt.UTC))
        assert make(path).is_halted(), f"the {name} latch was not armed by the test"
        before = path.read_bytes()
        kw = {"drawdown_halt": make(path)} if name == "drawdown" else {}
        streak = make(path) if name == "streak" else None
        off = _engine(pf, streak=streak, snapshot=snapshot, propose=_one_candidate,
                      config={**HALT_CFG, HALTS: False}, **kw).tick(STREAK_OPEN)
        assert off.candidates == 1 and off.drawdown_halt is None \
            and off.consecutive_loss_halt is None, (name, off.errors)
        assert path.read_bytes() == before, f"the {name} file was rewritten while off"
        kw = {"drawdown_halt": make(path)} if name == "drawdown" else {}
        streak = make(path) if name == "streak" else None
        on = _engine(pf, streak=streak, snapshot=snapshot, propose=_one_candidate,
                     config={**HALT_CFG, HALTS: True}, **kw).tick(STREAK_OPEN)
        assert on.candidates == 0 and (on.drawdown_halt or on.consecutive_loss_halt), (
            f"the armed {name} file was not obeyed again with the switch on")


def test_an_acknowledgement_outlived_its_episode_while_the_halts_were_off(tmp_path, snapshot):
    """``expire_acknowledgement`` keeps running while the halt is off, so a clear does not become a
    permanently lower halt level just because the switch was off when the book recovered."""
    calls: list[bool] = []

    class Spy(DrawdownHalt):
        def expire_acknowledgement(self, state):
            calls.append(state.breached)
            return super().expire_acknowledgement(state)

    pf = _book({MON: +50.0})
    _engine(pf, snapshot=snapshot, config={**HALT_CFG, HALTS: False},
            drawdown_halt=Spy(tmp_path / "d.json")).tick(STREAK_OPEN)
    assert calls and calls[0] is False, "expire_acknowledgement did not run while off"


def test_a_streak_latch_write_was_retried_while_the_halts_were_off(tmp_path, snapshot):
    """No latch write of any kind while off: not ``arm``, and not ``land_pending`` (which retries a
    write the data directory once refused). The spies RECORD their calls and the list is asserted
    empty afterwards: a spy that raised inside the engine's never-raise ``try`` would be swallowed
    and prove nothing (review fix 2, 18 Nov 2026: a mutant calling ``land_pending`` while off
    survived the raising version)."""
    calls: list[str] = []

    class StreakSpy(ConsecutiveLossHalt):
        def arm(self, *a, **kw):
            calls.append("streak.arm")
            return super().arm(*a, **kw)

        def land_pending(self, *a, **kw):
            calls.append("streak.land_pending")
            return super().land_pending(*a, **kw)

    class DrawdownSpy(DrawdownHalt):
        def arm(self, *a, **kw):
            calls.append("drawdown.arm")
            return super().arm(*a, **kw)

    for book in (_losing_book(), _book({MON: +50.0})):
        _engine(book, streak=StreakSpy(tmp_path / "s.json"), drawdown_halt=DrawdownSpy(
            tmp_path / "d.json"), snapshot=snapshot,
            config={**HALT_CFG, HALTS: False}).tick(STREAK_OPEN)
    assert calls == [], f"a latch write happened while the halts are off: {calls}"
    # the control: with the switch ON the same spies DO see the writes (they are not blind)
    _engine(_losing_book(), streak=StreakSpy(tmp_path / "s2.json"),
            drawdown_halt=DrawdownSpy(tmp_path / "d2.json"), snapshot=snapshot,
            config={**HALT_CFG, HALTS: True}).tick(STREAK_OPEN)
    assert "streak.arm" in calls and "drawdown.arm" in calls, calls


def test_a_halt_that_could_not_be_read_stopped_a_desk_where_the_halts_are_off(tmp_path, snapshot):
    """Off means off even when the reading itself fails: logged, never a halt string."""
    class Broken(DrawdownHalt):
        def expire_acknowledgement(self, state):
            raise RuntimeError("the latch could not be read")

    eng = _engine(_book({MON: +50.0}), snapshot=snapshot, config={**HALT_CFG, HALTS: False},
                  drawdown_halt=Broken(tmp_path / "d.json"))
    assert eng._drawdown_gate({}) is None
    on = _engine(_book({MON: +50.0}), snapshot=snapshot, config={**HALT_CFG, HALTS: True},
                 drawdown_halt=Broken(tmp_path / "d.json"))
    assert on._drawdown_gate({}) is not None, "the unreadable-latch refusal vanished with it on"


# ================================================================================ R7
CAND_Q = quote(bid=1.39, ask=1.41, last=1.40)
CFG_R7 = {**load_config(env={}), **LEGACY_FRIDAY, "capital": 5000.0,
          "daily_friction_budget_fraction": 0.0001}   # a $0.50 budget against $2.00 of friction


def _r7_engine(strategy: str | None, *, config_extra=None, side=Side.BUY):
    pf = Portfolio(starting_cash=2000.0)

    def propose(_snap, _clusters, _result):
        meta = {} if strategy is None else {"strategy": strategy}
        return [OrderIntent(
            legs=[Leg(quote=CAND_Q, side=side)], quantity=1, limit_price=1.42,
            submitted_at=OPEN, profit_target=CAND_Q.round_trip_friction() * 10,
            quote_age_s=60.0, underlying_age_s=5.0, meta=meta)]

    cfg = {**CFG_R7, R7: False, HALTS: False, **(config_extra or {})}
    return engine_for(pf, snapshot_of(CAND_Q, at=OPEN), now=OPEN, config=cfg, propose=propose), pf


def _r7(result) -> list:
    return [v for d in result.decisions for v in d.verdicts if v.rule == "R7"]


def test_r7_refused_a_paper_buy():
    """Real-tier ``long_term`` buy, paper profile, switch off: R7 passes and SAYS it was not
    enforced, and the buy is allowed and placed. The control, with the switch on: R7 refuses it."""
    eng, pf = _r7_engine("long_term")
    result = eng.tick(OPEN)
    (verdict,) = _r7(result)
    assert verdict.passed and verdict.detail == "not enforced on paper", verdict
    assert result.orders and pf.open_positions, result.errors

    eng, pf = _r7_engine("long_term", config_extra={R7: True})
    result = eng.tick(OPEN)
    (verdict,) = _r7(result)
    assert not verdict.passed and "budget" in verdict.detail, verdict
    assert not result.orders and not pf.open_positions


def test_a_shadow_tier_long_term_buy_lost_r7():
    """A shadow-tier ``long_term`` candidate keeps R7, so ``shadow_prediction.risk_allowed`` keeps
    its meaning (no shadow trade becomes 'allowed' because R7 is off). Its tier is read ONCE."""
    eng, _pf = _r7_engine("long_term", config_extra={"long_term_mode": "shadow"})
    reads = []
    real = Engine._tier_blocks_submission

    def counting(self, intent):
        reads.append(1)
        return real(self, intent)

    Engine._tier_blocks_submission = counting
    try:
        result = eng.tick(OPEN)
    finally:
        Engine._tier_blocks_submission = real
    (verdict,) = _r7(result)
    assert not verdict.passed, "a shadow-tier long_term buy escaped R7"
    assert not result.orders
    assert len(reads) == 1, f"the tier was read {len(reads)} times for one candidate"


def test_a_real_tier_long_term_buy_read_its_tier_twice():
    """The other half of "read ONCE": a real-tier ``long_term`` buy that R7 lets through goes on to
    the tier gate, which must reuse the tier the R7 decision already read (the two cannot disagree
    about one candidate while ``promoted_strategies`` re-reads the settings table). The earlier
    test refuses the candidate at R7, so it never reaches that gate."""
    eng, pf = _r7_engine("long_term")
    reads = []
    real = Engine._tier_blocks_submission

    def counting(self, intent):
        reads.append(1)
        return real(self, intent)

    Engine._tier_blocks_submission = counting
    try:
        result = eng.tick(OPEN)
    finally:
        Engine._tier_blocks_submission = real
    assert result.orders and pf.open_positions, result.errors
    assert len(reads) == 1, f"the tier was read {len(reads)} times for one allowed candidate"


def test_a_promoted_drive_lost_r7():
    """A promoted ``opening_drive`` or ``macd_rsi`` and the untagged news path keep R7: R7 off
    reaches real-tier ``long_term`` buys and nothing else."""
    for strategy, extra in (("opening_drive", {"opening_drive_mode": "act"}),
                            ("macd_rsi", {"macd_rsi_mode": "act"}), (None, {})):
        eng, _pf = _r7_engine(strategy, config_extra=extra)
        result = eng.tick(OPEN)
        (verdict,) = _r7(result)
        assert not verdict.passed, f"{strategy!r} escaped R7"
        assert not result.orders, strategy


def test_prod_lost_r7():
    """On a prod profile the switch cannot take R7 off, whatever the dict says (the reader is a
    second lock behind the pin), for a real-tier ``long_term`` buy too."""
    eng, _pf = _r7_engine("long_term", config_extra={"profile": "prod"})
    assert eng.config[R7] is False and not paper_r7_off(eng.config)
    result = eng.tick(OPEN)
    (verdict,) = _r7(result)
    assert not verdict.passed, "prod ran without R7"


def test_a_sale_and_a_missing_meta_kept_r7():
    """The predicate needs a BUY and a readable tag: a sell leg, or ``meta`` None, keeps R7."""
    eng, _ = _r7_engine("long_term")
    now = OPEN
    buy = OrderIntent(legs=[Leg(quote=CAND_Q, side=Side.BUY)], quantity=1, limit_price=1.42,
                      submitted_at=now, quote_age_s=60.0, underlying_age_s=5.0,
                      meta={"strategy": "long_term"})
    sell = dataclasses.replace(buy, legs=[Leg(quote=CAND_Q, side=Side.SELL)])
    nometa = dataclasses.replace(buy, meta=None)
    snap = snapshot_of(CAND_Q, at=now)
    enforced = lambda intent: eng._rule_context(now, {}, snap, intent=intent).r7_enforced  # noqa: E731
    assert enforced(buy) is False
    assert enforced(sell) is True and enforced(nometa) is True
    assert eng._rule_context(now, {}, snap).r7_enforced is True, "no intent: unchanged"
    assert enforced(dataclasses.replace(buy, legs=[])) is True


def test_r7_judged_a_context_nobody_built_through_the_engine():
    """``RuleContext.r7_enforced`` defaults True, and the Strategy Lab and the older exit replay never set
    it: they keep the old gate. Read from the source, not trusted.

    Changed on 24 Nov 2026 (REPLAY-R7, with its reason): this test said "the replays never set it" and
    "``engine.py`` is the only producer". The nightly rule loop's replay (``shadow_learning/rules/research/
    replay.py``) now sets it, for a ``long_term`` rule only, from the RULE's own frozen config, with one
    derived call (``not _r7_is_off_for(intent, config)``); it was judging ``long_term`` under a rule the
    live bot does not run. ``tests/test_the_replay_refused_a_long_term_buy_by_r7_that_the_live_engine_
    allows.py`` pins that one call and runs the replay's predicate against ``Engine._rule_context``. The Lab
    and the exit replay stay forbidden."""
    ctx = RuleContext(account=account(), config=load_config(env={}), now=OPEN,
                      asof=OPEN.date())
    assert ctx.r7_enforced is True
    q = quote(bid=1.00, ask=1.40, last=1.20)
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.40,
                         submitted_at=OPEN, quote_age_s=60.0, underlying_age_s=5.0,
                         meta={"strategy": "long_term"})
    tight = dataclasses.replace(ctx, config={**ctx.config, "daily_friction_budget_fraction": 0.0001})
    assert not r7_friction_budget(intent, tight).passed
    loose = dataclasses.replace(tight, r7_enforced=False)
    assert r7_friction_budget(intent, loose).passed
    assert evaluate(intent, loose) is not None
    setters = []
    for rel in ("shadow_learning/research/lab.py", "research/intraday_exit_replay.py"):
        text = (SRC / rel).read_text()
        if "r7_enforced" in text:
            setters.append(rel)
    assert setters == [], f"a producer other than Engine._rule_context sets r7_enforced: {setters}"
    producers = []
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword) and node.arg == "r7_enforced":
                producers.append(str(path.relative_to(SRC)))
    assert producers == ["engine.py", "shadow_learning/rules/research/replay.py"], producers


# ============================= R7 off for long_term must not starve the OTHER strategies' R7 budget
LT_A = quote(occ_symbol="TSLA260918C00405000", strike=405.0, bid=1.39, ask=1.41, last=1.40)
LT_B = quote(occ_symbol="TSLA260918C00410000", strike=410.0, bid=1.39, ask=1.41, last=1.40)
OD_Q = quote(occ_symbol="TSLA260918C00415000", strike=415.0, bid=1.39, ask=1.40, last=1.395)
BUDGET_CFG = {**load_config(env={}), **LEGACY_FRIDAY, "capital": 5000.0,
              "daily_friction_budget_fraction": 0.00125,       # $2.50 on a $2,000 book
              HALTS: False, "opening_drive_mode": "shadow"}


def _shared_budget_engine(r7_switch: bool, *, profile: str = "paper"):
    def intent(q, strategy):
        return OrderIntent(
            legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=round(q.ask + 0.01, 2),
            submitted_at=OPEN, profit_target=q.round_trip_friction() * 10, quote_age_s=60.0,
            underlying_age_s=5.0, meta={"strategy": strategy})

    def propose(_s, _c, _r):
        return [intent(LT_A, "long_term"), intent(LT_B, "long_term"),
                intent(OD_Q, "opening_drive")]

    pf = Portfolio(starting_cash=2000.0)
    cfg = {**BUDGET_CFG, R7: r7_switch, "profile": profile}
    eng = engine_for(pf, snapshot_of(LT_A, LT_B, OD_Q, at=OPEN), now=OPEN, config=cfg,
                     propose=propose)
    return eng, pf


def _by_strategy(result) -> dict:
    out: dict = {}
    for intent, decision in result.priced_candidates:
        r7 = next(v for v in decision.verdicts if v.rule == "R7")
        out.setdefault(intent.meta["strategy"], []).append((decision.allowed, r7))
    return out


def test_long_term_friction_used_up_the_shadow_strategies_r7_budget():
    """Review fix 1 (18 Nov 2026, BLOCKING for learning integrity): with R7 off for ``long_term``,
    two ``long_term`` buys booked $2.00 of friction into the day's shared tally, and every other
    strategy's R7 compared its round trip against that tally -- a $1.00 ``opening_drive`` candidate
    against a $2.50 budget read 2 + 1 > 2.5 and was refused, so a shadow candidate that R7 allowed
    before this change was recorded ``risk_allowed`` False and dropped out of the learners that read
    it. The friction of the R7-exempt ``long_term`` fills is left out of what the others see."""
    eng, pf = _shared_budget_engine(False)
    result = eng.tick(OPEN)
    day = OPEN.date()
    assert len(result.orders) == 2 and len(pf.open_positions) == 2, result.errors
    assert pf.friction_spent(day) == pytest.approx(2.0), "two long_term buys, $1.00 of friction each"
    assert eng._r7_exempt_friction[day] == pytest.approx(2.0)
    by = _by_strategy(result)
    assert all(allowed and r7.detail == "not enforced on paper" for allowed, r7 in by["long_term"])
    ((od_allowed, od_r7),) = by["opening_drive"]
    assert od_allowed and od_r7.passed, (
        f"long_term friction starved the shadow strategy's R7 budget: {od_r7}")
    state = eng._account_state(OPEN, {})
    assert state.friction_spent_today == pytest.approx(0.0), state.friction_spent_today


def test_long_term_friction_kept_the_shared_budget_with_the_switch_on():
    """The mirror: with R7 ON for ``long_term`` (the rollback row, and every prod profile) nothing is
    left out. The second ``long_term`` buy is refused by R7 (1.00 + 2.00 > 2.50), the book's tally is
    what every strategy sees, and the old shared budget is kept byte for byte."""
    for profile, switch in (("paper", True), ("prod", False)):
        eng, pf = _shared_budget_engine(switch, profile=profile)
        result = eng.tick(OPEN)
        day = OPEN.date()
        by = _by_strategy(result)
        first, second = by["long_term"]
        assert first[0] is True and second[0] is False and "budget" in second[1].detail, (
            profile, by["long_term"])
        assert eng._account_state(OPEN, {}).friction_spent_today == pytest.approx(
            pf.friction_spent(day)), profile
        assert pf.friction_spent(day) == pytest.approx(1.0), profile


def test_a_long_term_exit_left_its_friction_in_what_the_others_see(tmp_path):
    """Both halves of a ``long_term`` round trip are exempt: the SELL's half-spread booked by the
    engine on a long_term lot's same-day exit joins the exempt tally (the entry here was booked
    directly, as a restart's replay would, and is not in it)."""
    from tests.test_long_term_same_day import CFG_ON, _engine_with_lot, at

    now = at(15, 45)
    eng, pf = _engine_with_lot(now, opened=at(10, 0),
                               config_extra={**{k: v for k, v in CFG_ON.items()}, R7: False,
                                             HALTS: False})
    entry_half = pf.friction_spent(now.date())
    assert entry_half == pytest.approx(2.0)
    eng.tick(now)
    sale_half = pf.friction_spent(now.date()) - entry_half
    assert sale_half > 0 and not pf.open_positions, "the same-day sale did not fill"
    assert eng._r7_exempt_friction.get(now.date(), 0.0) == pytest.approx(sale_half)
    assert eng._account_state(now, {}).friction_spent_today == pytest.approx(entry_half)


def test_a_restart_forgot_the_long_term_friction_already_booked(tmp_path):
    """The engine counts the exempt friction in memory; ``app._seed_r7_exempt_friction`` recovers
    today's from the ledger's ``long_term_fills`` view (only long_term's fills, only today's,
    ``abs(spread) * 100 * abs(qty) / 2`` each), never lowers a tally the process holds, and a read
    that fails seeds nothing (the old, stricter behaviour)."""
    import json as _json

    from tbot.app import _seed_r7_exempt_friction
    from tbot.storage.db import connect, migrate

    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)

    def fill(order_id, meta, occ, qty, spread, filled_at):
        conn.execute(
            "INSERT OR IGNORE INTO option_contract (occ_symbol, underlying, expiry, strike, right,"
            " root_symbol, first_seen, last_seen) VALUES (?,?,?,?,?,?,?,?)",
            (occ, "TSLA", "2026-12-04", 420.0, "C", "TSLA", "2026-11-04", "2026-11-04"))
        cid = conn.execute("SELECT contract_id FROM option_contract WHERE occ_symbol = ?",
                           (occ,)).fetchone()[0]
        conn.execute(
            "INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at,"
            " recorded_at, idempotency_key, venue) VALUES (?,?,?,?,?,?,?,?)",
            (order_id, 1, "filled", _json.dumps({"quantity": abs(qty), "meta": meta}), filled_at,
             filled_at, f"{order_id}:1", "webull"))
        conn.execute(
            "INSERT INTO fill (order_id, contract_id, qty, price, fees, spread_at_fill, filled_at,"
            " idempotency_key, venue) VALUES (?,?,?,?,?,?,?,?,?)",
            (order_id, cid, qty, 5.0, 0.0, spread, filled_at, f"fill:{order_id}", "webull"))

    today = "2026-11-04T15:00:05+00:00"                    # 10:00 Eastern on 4 Nov 2026
    fill("lt-buy", {"strategy": "long_term"}, "TSLA261204C00420000", 2, 0.04, today)      # $4.00
    fill("lt-sell", {"exit": True, "reason": "long_term_session_end"},
         "TSLA261204C00420000", -2, 0.06, "2026-11-04T20:40:00+00:00")                    # $6.00
    fill("od-buy", {"strategy": "opening_drive"}, "TSLA261106C00435000", 1, 0.10, today)  # not LT
    fill("lt-old", {"strategy": "long_term"}, "TSLA261204C00425000", 1, 0.50,
         "2026-11-03T15:00:05+00:00")                                                     # yesterday
    conn.commit()

    eng, _ = _shared_budget_engine(False)
    now = dt.datetime(2026, 11, 4, 15, 30, tzinfo=dt.UTC)
    _seed_r7_exempt_friction(eng, conn, now=now)
    assert eng._r7_exempt_friction == {dt.date(2026, 11, 4): pytest.approx(10.0)}
    eng.seed_r7_exempt_friction(dt.date(2026, 11, 4), 3.0)
    assert eng._r7_exempt_friction[dt.date(2026, 11, 4)] == pytest.approx(10.0), "a seed lowered it"

    broken, _ = _shared_budget_engine(False)
    conn.execute("DROP VIEW long_term_fills")
    _seed_r7_exempt_friction(broken, conn, now=now)
    assert broken._r7_exempt_friction == {}, "an unreadable ledger must seed nothing"
    conn.close()


def test_a_long_term_exit_retry_left_its_friction_in_what_the_others_see():
    """The in-cycle exit RETRY (a first offer that did not fill, the concession re-offered) books
    through its own call, apart from the first offer's. A ``long_term`` lot sold on the retry must
    note its friction like any other ``long_term`` order. The control is the same sale of a lot
    that is not ``long_term``: nothing noted. (The lot is declared ``long_term`` only once an order
    has gone to the venue, so the ordinary ladder still decides the sale and the test reaches the
    booking of the retry, not the long_term exit function.)"""
    from tests.test_exit_fill_venue_scenarios import Scene, fills_if_limit_at_or_under, requote

    for is_long_term in (True, False):
        s = Scene(fills_if_limit_at_or_under([1.33]), rq=requote(1.34, 1.35))
        if is_long_term:
            s.eng._is_long_term_lot = lambda pos, scene=s: bool(scene.venue.placed)
        before = dict(s.pf.friction_by_day)
        lines = s.cycle()
        assert s.open_qty() == 0 and any("RETRY 1 of 1" in ln for ln in lines), lines
        added = sum(s.pf.friction_by_day.values()) - sum(before.values())
        assert added > 0.0, "the sale added no friction, so this test would prove nothing"
        noted = sum(s.eng._r7_exempt_friction.values())
        assert noted == pytest.approx(added if is_long_term else 0.0), (is_long_term, noted, added)


def test_a_discovered_long_term_fill_left_its_friction_in_what_the_others_see():
    """A fill the reconcile stage finds for an order this process placed keeps the order's intent;
    when that intent says ``long_term`` its friction is noted like a submitted order's. A venue
    order with no readable tag is not noted (the stricter direction: the others keep seeing it)."""
    from tests.test_venue_discovery import OCC as DISC_OCC
    from tests.test_venue_discovery import OPEN as DAY
    from tests.test_venue_discovery import (
        ScriptedVenue,
        foreign_order,
    )
    from tests.test_venue_discovery import engine_for as discovery_engine
    from tests.test_venue_discovery import (
        quote as disc_quote,
    )
    from tests.test_venue_discovery import (
        snapshot_of as disc_snapshot,
    )

    for tagged in (True, False):
        found = foreign_order(order_id="e" * 32, qty=1, price=1.22)
        if tagged:
            meta = {**(found.intent.meta or {}), "strategy": "long_term"}
            found = dataclasses.replace(found, intent=dataclasses.replace(found.intent, meta=meta))
        venue = ScriptedVenue(clock=DAY, extra=[found])
        cfg = {**load_config(env={}), R7: False, HALTS: False}
        eng = discovery_engine(venue, snapshot=disc_snapshot(disc_quote(DISC_OCC)), config=cfg)
        eng.tick(DAY + dt.timedelta(minutes=1))
        day = DAY.date()
        booked = eng.portfolio.friction_spent(day)
        assert booked > 0.0, "the discovered fill added no friction: this test would prove nothing"
        assert eng._r7_exempt_friction.get(day, 0.0) == pytest.approx(booked if tagged else 0.0)
        assert eng._friction_other_strategies_see(day) == pytest.approx(0.0 if tagged else booked)


# ====================================================================================== the API
def _state(cfg: dict, tmp_path) -> DashboardState:
    state = DashboardState(config=cfg, portfolio=Portfolio(starting_cash=1000.0),
                           snapshot=None)
    state.drawdown_halt = DrawdownHalt(tmp_path / "d.json")
    state.consecutive_loss_halt = ConsecutiveLossHalt(tmp_path / "s.json")
    return state


def test_the_api_hid_that_the_halts_are_off(tmp_path):
    """``/api/drawdown``, ``/api/account`` and ``/api/status`` each serve the flags from the same
    fail-closed readers the engine uses: True on paper with the switches off, False with them on
    and False on prod whatever the dict says."""
    for cfg, halts, r7 in ((paper(), True, True),
                           ({**paper(), HALTS: True, R7: True}, False, False),
                           ({**paper(), HALTS: True}, False, True),
                           ({**paper(), "profile": "prod"}, False, False)):
        client = TestClient(create_app(_state(cfg, tmp_path)))
        for path in ("/api/drawdown", "/api/account", "/api/status"):
            body = client.get(path).json()
            assert body["paper_halts_off"] is halts, (path, cfg.get("profile"), halts, body)
            assert body["paper_r7_off"] is r7, (path, cfg.get("profile"), r7)
    # and with no book published the drawdown answer still carries the flags
    bare = TestClient(create_app(DashboardState(config=paper()))).get("/api/drawdown").json()
    assert bare["available"] is False and bare["paper_halts_off"] is True


# =============================================================================== the page
def run_page(body: str, *, tmp_path: pathlib.Path):
    """The page harness, in a folder of its own (it writes its program there)."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    return _run_page(body, tmp_path=tmp_path)


def _dd_payload(**over) -> dict:
    base = {
        "available": True, "clear_command": "python -m tbot.risk.drawdown --clear",
        "float": 1000.0, "reserve": 0.0, "equity": 380.0, "float_equity": 380.0,
        "realised_float_equity": 380.0, "halt_fraction": 0.8, "halt_level": 200.0,
        "distance_to_halt": 180.0, "drawdown_fraction": 0.62, "breached": True,
        "latched": True, "armed": True, "armed_at": "2026-09-18T19:00:00+00:00",
        "reason": "", "cleared_at": None, "cleared_by": "", "resume_below": None,
        "armed_state": {"realised_float_equity": 195.0},
        "consecutive_losses": {
            "clear_command": "python -m tbot.risk.losing_streak --clear",
            "day_threshold_dollars": 100.0, "days": ["a", "b"], "required": 2, "fraction": 0.1,
            "float": 1000.0, "total_lost": 300.0, "total_fraction": 0.3, "traded_days": 4,
            "breached": True, "latched": True, "armed": True, "armed_at": "x", "reason": "",
            "cleared_at": None, "cleared_by": "", "acknowledged_days": [], "armed_state": None},
    }
    base.update(over)
    return base


def _draw_drawdown(payload: dict, tmp_path) -> dict:
    return run_page(f"""
      renderDrawdown({js(payload)});
      __out={{kv:__els['ddkv'].innerHTML, banner:__els['ddhalt'].innerHTML,
              bannerClass:__els['ddhalt'].className, note:__els['ddnote'].textContent,
              bar:__els['ddbar'].style.background}};
    """, tmp_path=tmp_path)


def test_the_page_showed_a_halt_that_is_off_on_paper_in_the_rows_and_the_bar(tmp_path):
    """The rows and the bar were coloured by ``d.breached`` / ``d.armed``: a red bar and red rows
    for a halt the engine does not obey. Off, they are neutral (the bar dim, no ``bad`` class) and
    the first row says it is a reading. The control (switch on) keeps them red."""
    on = _draw_drawdown(_dd_payload(paper_halts_off=False), tmp_path / "on")
    assert 'class="bad"' in on["kv"] and on["bar"] == "var(--bad)"
    assert "OFF on paper" not in on["kv"]
    off = _draw_drawdown(_dd_payload(paper_halts_off=True), tmp_path / "off")
    assert 'class="bad"' not in off["kv"] and 'class="warn"' not in off["kv"], off["kv"]
    assert off["bar"] == "var(--dim)" and off["bar"] != "var(--bad)"
    assert "OFF on paper" in off["kv"] and "a reading, not a control" in off["kv"]


def test_the_page_showed_a_halt_that_is_off_on_paper_in_the_would_stop_texts(tmp_path):
    """"Not halted ... would stop new positions until you run: ..." and the streak's twin said a
    stop exists that does not, and an armed file drew a banner. Off: a note that says OFF on paper,
    never those words and never a banner, armed file or not."""
    healthy = _dd_payload(breached=False, latched=False, armed=False, armed_at=None,
                          armed_state=None, distance_to_halt=800.0, drawdown_fraction=0.0)
    healthy["consecutive_losses"] = {**healthy["consecutive_losses"], "days": [], "armed": False,
                                     "latched": False, "breached": False, "armed_at": None}
    on = _draw_drawdown({**healthy, "paper_halts_off": False}, tmp_path / "on")
    assert "would stop new positions until you run" in on["note"]
    off = _draw_drawdown({**healthy, "paper_halts_off": True}, tmp_path / "off")
    assert "would stop new positions" not in off["note"] and "Not halted" not in off["note"]
    assert "OFF on paper" in off["note"] and "reading, not a control" in off["note"]
    assert off["bannerClass"] == "halt" and off["banner"] == ""

    armed = _draw_drawdown(_dd_payload(paper_halts_off=True), tmp_path / "armed")
    assert armed["bannerClass"] == "halt" and armed["banner"] == "", (
        "an armed file drew a halt banner while the halts are off")
    assert "NO NEW POSITION" not in armed["banner"]
    assert "ignored" in armed["note"] and "losing-streak halt is OFF on paper" in armed["note"]
    standing = _draw_drawdown(_dd_payload(paper_halts_off=False), tmp_path / "standing")
    assert standing["bannerClass"] == "halt on" and "DRAWDOWN HALT" in standing["banner"]


def test_the_page_showed_a_halt_that_is_off_on_paper_in_the_red_strip(tmp_path):
    """The red strip drew DRAWDOWN HALT (and the streak alert) from ``dd.armed``. Off: no red
    item, one quiet note when a file is armed, nothing when none is; on: unchanged."""
    def strip(dd: dict, where) -> list:
        out = run_page(f"""
          const D={{st:{{run_state:"live",live:true,market_open:false,heartbeat_age_s:1}},
                    dd:{js(dd)}, wb:{{halted:false}}, mk:null}};
          __out=globalAlerts(D).map(a=>({{head:a.head,cls:a.cls||"",quiet:!!a.quiet}}));
        """, tmp_path=where)
        return out

    heads = lambda items: [i["head"] for i in items]  # noqa: E731
    on = strip(_dd_payload(paper_halts_off=False), tmp_path / "on")
    assert "DRAWDOWN HALT" in heads(on)
    assert any("LOSING-STREAK" in h or "Risk halt" in h for h in heads(on))
    off = strip(_dd_payload(paper_halts_off=True), tmp_path / "off")
    assert "DRAWDOWN HALT" not in heads(off) and not any("Risk halt" in h for h in heads(off))
    assert all(i["cls"] != "dead" for i in off if i["head"].startswith("Loss halt")), off
    assert any(i["head"] == "Loss halt file armed, ignored" and i["quiet"] for i in off), off
    clean = strip(_dd_payload(paper_halts_off=True, armed=False, latched=False,
                              consecutive_losses={**_dd_payload()["consecutive_losses"],
                                                  "armed": False}), tmp_path / "clean")
    assert not any(h.startswith("Loss halt") or h == "DRAWDOWN HALT" for h in heads(clean))


def test_the_page_showed_a_halt_that_is_off_on_paper_in_the_limits_chip(tmp_path):
    """The chip quoted "drawdown halt 80%, daily kill switch 50%" as limits for a desk that has
    neither: off, it says so in the text and the title."""
    def chip(st: dict, where) -> dict:
        return run_page(f"""
          renderProfileChip({js(st)});
          __out={{text:__els['c-profile'].textContent, title:__els['c-profile'].title,
                  cls:__els['c-profile'].className}};
        """, tmp_path=where)

    base = {"profile": "paper", "drawdown_halt_fraction": 0.8,
            "kill_switch_daily_loss_fraction": 0.5}
    on = chip({**base, "paper_halts_off": False}, tmp_path / "on")
    assert on["text"] == "paper — learning" and "OFF" not in on["title"]
    off = chip({**base, "paper_halts_off": True}, tmp_path / "off")
    assert off["text"] == "paper — loss halts off" and "OFF on paper" in off["title"]
    assert "readings only" in off["title"] and "80%" in off["title"]


def test_the_page_showed_a_halt_that_is_off_on_paper_in_the_friction_bar(tmp_path):
    """The friction bar divides by ``friction_budget`` and went red at 90%: a wall R7 does not
    build for ``long_term`` on paper. With R7 off the bar stays the accent colour and the text says
    it is a measure. On: red, as before."""
    acct = {"available": True, "cash": 900.0, "equity": 900.0, "reserve": 0.0, "float": 1000.0,
            "float_cash": 900.0, "float_equity": 900.0, "realised_pnl": -100.0, "fees_paid": 0.0,
            "friction_today": 48.0, "friction_budget": 50.0, "open_positions": 0,
            "unpriceable": [], "realised_by_venue": [], "mandate_basis": None, "fee_basis": None,
            "capital": None, "per_trade_cap": 250.0, "per_trade_cap_basis": "x"}

    def bar(extra: dict, where) -> dict:
        return run_page(f"""
          renderAccount({js({**acct, **extra})});
          __out={{width:__els['frictionbar'].style.width, color:__els['frictionbar'].style.background,
                  text:__els['frictiontext'].textContent}};
        """, tmp_path=where)

    on = bar({"paper_r7_off": False}, tmp_path / "on")
    assert on["color"] == "var(--bad)" and "R7" not in on["text"]
    off = bar({"paper_r7_off": True}, tmp_path / "off")
    assert off["color"] == "var(--accent)" and off["color"] != "var(--bad)"
    assert "R7 is off for long_term on paper" in off["text"] and "$48.00 of $50.00" in off["text"]
    assert off["width"] == on["width"], "the bar's length is the measure and is unchanged"


# =========================================================================== boot lines
def _lines(config, built_in, rows, env, caplog):
    with caplog.at_level(logging.INFO):
        returned = report_paper_loss_switches(config, built_in, rows, env)
    logged = [r.getMessage() for r in caplog.records]
    assert all(line in logged for line in returned)
    return returned


def test_the_boot_names_the_four_rules_and_says_off_on_paper(caplog, real_paper_loss_switches):
    config = load_config(env={})
    halts, budget = _lines(config, dict(config), {}, {}, caplog)
    assert halts.startswith("paper_loss_halts OFF on paper"), halts
    for words in ("daily kill switch", "cumulative drawdown halt", "consecutive-losing-days halt",
                  "halt nothing", "ignored", "A prod profile keeps all three on",
                  f"{HALTS}=False [default]"):
        assert words in halts, (words, halts)
    assert budget.startswith("paper_friction_budget OFF on paper"), budget
    for words in ("R7", "long_term BUY", "keep R7", f"{R7}=False [default]"):
        assert words in budget, (words, budget)


def test_the_boot_said_on_when_the_switches_were_on_and_named_a_prod_pin(caplog):
    built_in = load_config(env={})
    on = {**built_in, HALTS: True, R7: True}
    halts, budget = _lines(on, built_in, {HALTS: True, R7: True}, {}, caplog)
    assert halts.startswith("paper_loss_halts ON") and budget.startswith("paper_friction_budget ON")
    assert "settings row" in halts and "settings row" in budget
    prod = enforce_profile({**built_in, HALTS: False, R7: False}, dict(PROD))
    halts, budget = _lines(prod, built_in, {HALTS: False, R7: False}, dict(PROD), caplog)
    assert "asked False" in halts and "pinned to True" in halts and "prod profile" in halts
    assert halts.startswith("paper_loss_halts ON") and budget.startswith("paper_friction_budget ON")
    env = {"TBOT_PAPER_LOSS_HALTS_ENABLED": "false"}
    off = {**built_in, HALTS: False}
    halts, _ = _lines(off, built_in, {}, env, caplog)
    assert "[environment]" in halts


def test_the_boot_module_names_the_keys_the_pins_hold():
    """The report spells the two keys itself (so ``tests/test_config.py`` sees them read) and they
    are the keys of the pins and of DEFAULTS, not a drifted copy."""
    from tbot.learning import paper_loss_halts_boot as boot

    assert boot.HALTS_KEY == next(iter(PAPER_LOSS_HALTS_PINNED)) == HALTS
    assert boot.R7_KEY == next(iter(PAPER_FRICTION_BUDGET_PINNED)) == R7
    assert boot.HALTS_KEY in DEFAULTS and boot.R7_KEY in DEFAULTS


def test_a_failing_paper_loss_report_stopped_the_boot(caplog):
    with caplog.at_level(logging.ERROR):
        assert report_paper_loss_switches(load_config(env={}), None, {}, {}) == []
    assert "trading is unaffected" in caplog.text


def test_build_never_called_the_paper_loss_boot_report():
    """The 'built, tested and never called' defect: one call line in ``app.build``, a statement of
    ``build`` itself, with the four arguments its siblings take, beside the same-day report."""
    tree = ast.parse((SRC / "app.py").read_text())
    func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build")
    calls = [n for n in ast.walk(func) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
             and n.func.id in ("report_long_term_same_day", "report_paper_loss_switches")]
    calls.sort(key=lambda n: n.lineno)
    assert [c.func.id for c in calls] == ["report_long_term_same_day",
                                          "report_paper_loss_switches"]
    first, second = calls
    assert [ast.unparse(a) for a in second.args] == [ast.unparse(a) for a in first.args]
    statements = {s.value: i for i, s in enumerate(func.body) if isinstance(s, ast.Expr)}
    assert statements[second] == statements[first] + 1


def test_build_never_called_the_seed_of_the_long_term_friction():
    """The same 'built, tested and never called' defect for ``_seed_r7_exempt_friction``: without
    the call a restart forgets the morning's ``long_term`` friction and the other strategies' R7
    carries it again. One statement of ``build``, with the arguments of ``_seed_todays_spend``,
    right after it."""
    tree = ast.parse((SRC / "app.py").read_text())
    func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build")
    calls = [n for n in ast.walk(func) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
             and n.func.id in ("_seed_todays_spend", "_seed_r7_exempt_friction")]
    calls.sort(key=lambda n: n.lineno)
    assert [c.func.id for c in calls] == ["_seed_todays_spend", "_seed_r7_exempt_friction"]
    first, second = calls
    assert [ast.unparse(a) for a in second.args] == [ast.unparse(a) for a in first.args]
    assert [ast.unparse(k) for k in second.keywords] == [ast.unparse(k) for k in first.keywords]
    statements = {s.value: i for i, s in enumerate(func.body) if isinstance(s, ast.Expr)}
    assert statements[second] == statements[first] + 1


def test_the_boot_log_said_nothing_about_the_paper_loss_switches(tmp_path, capsys,
                                                                 real_paper_loss_switches):
    """Start the real application (dry run, no network) and read what it logged: one line per
    switch, off on paper, between the long_term line and the shadow auto-promotion line."""
    with respx.mock(assert_all_called=False):
        a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        lines = capsys.readouterr().err.splitlines()
    finally:
        a.close()
    halts = [m for m in lines if " paper_loss_halts OFF on paper" in m]
    budget = [m for m in lines if " paper_friction_budget OFF on paper" in m]
    assert len(halts) == 1 and len(budget) == 1, (halts, budget)
    assert f"{HALTS}=False [default]" in halts[0] and f"{R7}=False [default]" in budget[0]
    same_day = next(i for i, m in enumerate(lines) if "long_term: same-day sale" in m)
    shadow = next(i for i, m in enumerate(lines) if "shadow_auto_promotion " in m)
    assert same_day < lines.index(halts[0]) < lines.index(budget[0]) < shadow


def test_a_latch_file_armed_at_boot_said_starting_halted_on_a_desk_that_ignores_it(tmp_path,
                                                                                    capsys):
    """The boot's "starting HALTED" (ERROR) line is for a desk that IS halted. With the halts off
    on paper the same file is said at WARNING as ignored; with them on, as before."""
    DrawdownHalt(tmp_path / "drawdown_halt.json").arm(
        float_state(_losing_book(), {**HALT_CFG}, {}), dt.datetime.now(dt.UTC))
    assert (tmp_path / "drawdown_halt.json").exists()
    for switch, expect_halted in (("false", False), ("true", True)):
        with respx.mock(assert_all_called=False):
            a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
                       "TBOT_PAPER_LOSS_HALTS_ENABLED": switch})
        try:
            err = capsys.readouterr().err
        finally:
            a.close()
        assert ("starting HALTED" in err) is expect_halted, (switch, err[-600:])
        if not expect_halted:
            assert "ignored and nothing is halted" in err


def _status_text(data_dir, switch: str, capsys, *, armed: bool) -> str:
    """The text of ``--status`` on a real dry-run application, with the two latch files armed (or
    not) in its data directory."""
    from tbot.app import _print_status

    if armed:
        _arm_both_latch_files(data_dir)
    with respx.mock(assert_all_called=False):
        a = build({"TBOT_DATA_DIR": str(data_dir), "TBOT_DRY_RUN": "true",
                   "TBOT_PAPER_LOSS_HALTS_ENABLED": switch})
    try:
        capsys.readouterr()
        _print_status(a)
        return capsys.readouterr().out
    finally:
        a.close()


def test_the_status_said_a_latch_halted_the_desk_where_the_halts_are_off(tmp_path, capsys):
    """``--status`` with a drawdown file and a losing-streak file armed: off on paper it says each
    is ignored and nothing is halted; on, it says "DRAWDOWN HALT armed" / "STREAK HALT armed" and
    gives the clear commands, and never "OFF on paper"."""
    from tbot.risk.drawdown import CLEAR_COMMAND
    from tbot.risk.losing_streak import CLEAR_COMMAND as STREAK_CLEAR

    off = _status_text(tmp_path, "false", capsys, armed=True)
    assert "drawdown halt     OFF on paper: a halt file is armed" in off, off
    assert "losing streak     OFF on paper: a halt file is armed" in off, off
    assert "and ignored; nothing is halted" in off, off
    assert "DRAWDOWN HALT" not in off and "STREAK HALT" not in off, off
    assert CLEAR_COMMAND not in off and STREAK_CLEAR not in off, off

    on = _status_text(tmp_path, "true", capsys, armed=False)      # the files are still there
    assert "DRAWDOWN HALT     armed" in on and "STREAK HALT       armed" in on, on
    assert f"clear it with: {CLEAR_COMMAND}" in on and f"clear it with: {STREAK_CLEAR}" in on, on
    assert "OFF on paper" not in on, on


def test_the_status_said_not_armed_where_the_halts_are_off_and_a_reading_only(tmp_path, capsys):
    """No latch file: off on paper ``--status`` says each halt is a reading only that halts
    nothing; on, it says "not armed" as before and never "OFF on paper"."""
    off = _status_text(tmp_path, "false", capsys, armed=False)
    assert "drawdown halt     OFF on paper (a reading only)" in off, off
    assert "losing streak     OFF on paper (a reading only)" in off, off
    assert "and halts nothing" in off and "and it halts nothing" in off, off
    assert "not armed" not in off, off

    on = _status_text(tmp_path, "true", capsys, armed=False)
    assert "drawdown halt     not armed" in on and "losing streak     not armed" in on, on
    assert "OFF on paper" not in on, on


# ================================================================================ other text
def test_the_armed_by_accident_refusal_said_the_halt_was_live_on_a_desk_where_it_is_off(tmp_path):
    """``capital.py``'s withdrawal refusal ("arm the halt by accident"), RUN through the command:
    with the halts off on paper it says nothing would arm today but it arms the moment the switch
    is true and always on prod; with them on it keeps its old text. The refusal itself stands in
    both (nothing is written). Prod is not run here: its own halt level differs, and
    ``test_the_prod_profile_lost_its_kill_switch`` holds the switch."""
    from tests._capital_cli_support import make_ledger, run_cli, table_rows
    from tests._capital_support import SUNDAY_NOON

    path = make_ledger(tmp_path)
    cases = (({"TBOT_PAPER_LOSS_HALTS_ENABLED": "false"}, True),
             ({"TBOT_PAPER_LOSS_HALTS_ENABLED": "true"}, False))
    for env, says_off in cases:
        code, text = run_cli(tmp_path, "remove", "650", "--from-float", now=SUNDAY_NOON, env=env)
        assert code == 1 and "arm the halt by accident" in text, (env, text)
        assert ("OFF on paper" in text) is says_off, (env, text)
        assert ("so nothing would arm today" in text) is says_off, (env, text)
        assert ("always on prod" in text) is says_off, (env, text)
        assert table_rows(path) == [], "a refused withdrawal wrote a row"


def test_a_latched_halt_note_said_the_desk_was_shut_on_a_desk_that_ignores_the_file(tmp_path):
    """The capital command's note for a latched halt file (``_halts_note``), RUN through ``add``:
    with the halts off on paper it says the file is ignored and nothing is halted, for the
    drawdown halt AND the losing-streak halt, and keeps the original sentence and clear command;
    with them on, and on prod, the note is the original one only."""
    from tbot.risk.drawdown import CLEAR_COMMAND
    from tbot.risk.losing_streak import CLEAR_COMMAND as STREAK_CLEAR
    from tests._capital_cli_support import make_ledger, run_cli
    from tests._capital_support import SUNDAY_NOON

    make_ledger(tmp_path)
    _arm_both_latch_files(tmp_path)
    cases = (({"TBOT_PAPER_LOSS_HALTS_ENABLED": "false"}, True),
             ({"TBOT_PAPER_LOSS_HALTS_ENABLED": "true"}, False),
             ({"TBOT_PROFILE": "prod", "TBOT_PAPER_LOSS_HALTS_ENABLED": "false"}, False))
    for env, ignored in cases:
        code, text = run_cli(tmp_path, "add", "10", "--dry-run", now=SUNDAY_NOON, env=env)
        flat = " ".join(text.split())
        assert code == 0, (env, text)
        assert "A drawdown halt is latched." in flat and "A losing-streak halt is latched." in flat
        assert "Adding money does not lift it" in flat, (env, flat)
        assert f"`{CLEAR_COMMAND}`" in flat and f"`{STREAK_CLEAR}`" in flat, (env, flat)
        assert (flat.count("The loss halts are OFF on paper") == 2) is ignored, (env, flat)
        assert ("ignores this file and nothing is halted" in flat) is ignored, (env, flat)
        assert ("it is obeyed again when that switch is true" in flat) is ignored, (env, flat)


def test_the_notes_in_the_halt_modules_changed_no_behaviour():
    """``drawdown.py`` and ``losing_streak.py`` changed only their notes: the engine, not these
    modules, reads the switch."""
    for rel in ("risk/drawdown.py", "risk/losing_streak.py"):
        text = (SRC / rel).read_text()
        assert "PAPER-LOSS-HALTS-OFF" in text and "off on paper" in text.lower(), rel
        assert "paper_loss_halts_off" not in text and "paper_halts_off" not in text, rel
