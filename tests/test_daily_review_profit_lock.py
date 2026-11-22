"""The profit lock (22 Nov 2026): a shadow strategy in profit is not stepped after a losing streak.

His words (Eastern time, 22 Nov 2026, from the session transcript), 11:55:47: "and if a rule is working and making money never
mess it." It amends rule 6 of `docs/rules-daily/README.md` (his 21 Nov 19:44:20 words "update the parameters and rerun it again.
Not stopping it."): three losing traded sessions still make a report line, but they are not a trigger to change the parameters while
the strategy's money over its last 10 sessions is above zero.

In profit = at least one independent trade and a net above zero over the 10-session look-back, on the MONEY sample (one basis,
independent windows, no mirror rows, no old-window rows, no degraded session). An unknown money sample is no lock.
By default the lock stops only the step aimed at the losses. `PROFIT_LOCK_COVERS_LOOSEN` (False) would also stop the no-trade loosening.

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.research import rule_review as rr
from tests.test_daily_review_fix_round import FLOOR
from tests.test_daily_rule_review_rules import DAY, LIVE, WINDOW, _ctx

MACD_SETTINGS = {**LIVE, "macd_rsi_rsi_high": 60.0}          # not his 18 Nov value (55.0), so not protected
DESK_SETTINGS = {**LIVE, "signal_desk_macd_cross_floor": 0.214}


def _macd(values, *, money=True):
    """MACD/RSI practice over the window: one own trade of the given net on each session (None = no trade)."""
    out = {}
    for day, net in zip(WINDOW, values, strict=True):
        if net is None:
            out[("macd_rsi", day)] = rr.DayPractice("macd_rsi", day, 0, 0, 0.0, 0, 0, 0.0,
                                                    money=rr.DayMoney("macd_rsi", day, 0, 0, 0.0, 0, 0, 0.0) if money else None)
        else:
            wins = 1 if net > 0 else 0
            out[("macd_rsi", day)] = rr.DayPractice("macd_rsi", day, 1, wins, net, 0, 0, 0.0,
                                                    money=rr.DayMoney("macd_rsi", day, 1, wins, net, 0, 0, 0.0, own_raw_n=1,
                                                                      own_raw_net=net) if money else None)
    return out


def _decide(practice, **kw):
    today = practice[("macd_rsi", DAY)]
    return rr.decide("macd_rsi", today=today, conditions=[], ctx=_ctx(practice=practice, settings=MACD_SETTINGS, **kw), marker="P")


LOCKED = [40.0] * 7 + [-10.0] * 3                  # net +$250 over the ten sessions; the last three each lost
UNLOCKED_ZERO = [10.0] * 3 + [None] * 4 + [-10.0] * 3      # net exactly $0.00
UNLOCKED_LOSS = [10.0] * 3 + [None] * 4 + [-30.0] * 3      # net -$60.00


# ------------------------------------------------------------------------------------------------------ the lock
def test_a_strategy_in_profit_was_stepped_after_three_losing_days():
    """Twin of `test_three_losing_days_switched_the_strategy_off_instead_of_a_step`: the same three losing sessions, but over ten
    sessions the strategy made money. Rule 6 no longer steps it. The losses stay a report line."""
    practice = _macd(LOCKED)
    assert rr.losing_streak(practice, "macd_rsi", WINDOW) == WINDOW[-3:], "the streak is still there"
    out = _decide(practice)
    assert isinstance(out, rr.NoStep), out
    assert out.profit_lock is not None and out.profit_lock.locked
    assert "profit lock" in out.reason and "+$250.00" in out.reason and "before fees" in out.reason, out.reason
    for day in WINDOW[-3:]:
        assert day.isoformat() in out.reason, "the reason still names the losing streak"


def test_a_strategy_not_in_profit_was_locked():
    """Net exactly $0.00 is not in profit, and a net below zero is not either: the step aimed at the losses goes ahead."""
    for values in (UNLOCKED_ZERO, UNLOCKED_LOSS):
        out = _decide(_macd(values))
        assert isinstance(out, rr.StepProposal) and out.intent == "tighter" and out.key == "macd_rsi_rsi_high", (values, out)


def test_the_lock_needs_one_trade_and_a_net_above_zero():
    practice = _macd([None] * 10)
    assert not rr.profit_lock(practice, "macd_rsi", WINDOW).locked, "no trade: not in profit"
    one = _macd([None] * 9 + [0.01])
    assert rr.profit_lock(one, "macd_rsi", WINDOW).locked, "strict: one trade and a cent above zero is in profit"
    assert not rr.profit_lock(_macd([None] * 9 + [0.0]), "macd_rsi", WINDOW).locked


def test_the_lock_counted_a_degraded_session():
    """A degraded session is not market evidence. A +$500 session that was degraded does not make the strategy "in profit"."""
    values = [-5.0, -5.0, 500.0] + [None] * 4 + [-10.0] * 3
    practice = _macd(values)
    degraded = {WINDOW[2]}
    counted = rr.profit_lock(practice, "macd_rsi", WINDOW)
    skipped = rr.profit_lock(practice, "macd_rsi", WINDOW, degraded_days=degraded)
    assert counted.locked, "counted, the +$500 session would lock it"
    assert not skipped.locked and skipped.sample.skipped == (WINDOW[2],)
    out = _decide(practice, degraded_days=frozenset(degraded))
    assert isinstance(out, rr.StepProposal) and out.intent == "tighter", out


def test_the_lock_read_an_unknown_money_sample_as_profit():
    """No money record (an older caller, or a day the sample was not computed): unknown is not "in profit". No lock."""
    practice = _macd(LOCKED, money=False)
    lock = rr.profit_lock(practice, "macd_rsi", WINDOW)
    assert lock.locked is False and lock.in_profit is None and lock.sample.known is False
    assert "not computed" in lock.text()
    out = _decide(practice)
    # Fix round 1 (22 Nov 2026, review N-3): the losing streak reads the money sample too, so with no money record there is no
    # streak either. The strategy is not stepped, and the reason is not the lock: unknown is neither a loss nor a profit.
    assert isinstance(out, rr.NoStep) and out.profit_lock is None and "keep" in out.reason, out


def test_the_lock_read_a_session_after_the_run_day_as_the_look_back():
    """The look-back ends at the run's day: a later session in the window (a run made for an older `--date`) is not read."""
    practice = _macd(LOCKED)
    later = dt.date(2026, 11, 24)
    practice[("macd_rsi", later)] = rr.DayPractice("macd_rsi", later, 1, 1, 900.0, 0, 0, 0.0,
                                                   money=rr.DayMoney("macd_rsi", later, 1, 1, 900.0, 0, 0, 0.0, own_raw_n=1,
                                                                     own_raw_net=900.0))
    ctx = rr.StepContext(day=DAY, settings=MACD_SETTINGS, ledger=[], verdicts={}, window=[*WINDOW, later], practice=practice)
    out = rr.decide("macd_rsi", today=practice[("macd_rsi", DAY)], conditions=[], ctx=ctx, marker="P")
    assert isinstance(out, rr.NoStep) and out.profit_lock is not None
    assert out.profit_lock.sample.net == 250.0 and out.profit_lock.sample.n == 10


# ------------------------------------------------------------------------------------------------------ the loosening
def _desk_profit():
    """The desk made money on earlier sessions (what-if, plain rows) and has no trade today."""
    out = {}
    for i, day in enumerate(WINDOW):
        n, net = (1, 20.0) if i in (2, 3) else (0, 0.0)
        out[("signal_desk", day)] = rr.DayPractice("signal_desk", day, 0, 0, 0.0, n, 1 if n else 0, net,
                                                   money=rr.DayMoney("signal_desk", day, 0, 0, 0.0, n, 1 if n else 0, net,
                                                                     what_if_raw_n=n, what_if_raw_net=net))
    return out


def test_a_no_trade_day_was_locked_while_the_constant_was_off(monkeypatch):
    """Rule 4 (no trade -> loosen) is a different rule from rule 6. By default the lock leaves it alone: `macd_rsi` trades about once
    in ten sessions, and one lucky win would otherwise stop its loosening for good."""
    assert rr.PROFIT_LOCK_COVERS_LOOSEN is False
    practice = _desk_profit()
    today = practice[("signal_desk", DAY)]
    assert not today.traded
    out = rr.decide("signal_desk", today=today, conditions=[FLOOR], ctx=_ctx(practice=practice, settings=DESK_SETTINGS))
    assert isinstance(out, rr.StepProposal) and out.intent == "looser", "in profit, no trade today: it still loosens"
    monkeypatch.setattr(rr, "PROFIT_LOCK_COVERS_LOOSEN", True)
    locked = rr.decide("signal_desk", today=today, conditions=[FLOOR], ctx=_ctx(practice=practice, settings=DESK_SETTINGS))
    assert isinstance(locked, rr.NoStep) and locked.profit_lock is not None and locked.profit_lock.locked, locked
    assert "no practice trade today" in locked.reason and "profit lock" in locked.reason, locked.reason


def test_the_lock_hid_the_losing_streak():
    """The streak stays in the words of the decision: a locked strategy is not a quiet one."""
    out = _decide(_macd(LOCKED))
    assert isinstance(out, rr.NoStep)
    assert "lost on each of its last 3 traded sessions" in out.reason
    assert out.code_items == (), "nothing to build: this is a report line"


# ------------------------------------------------------------------------------------------------------ the old refusals come first
@pytest.mark.parametrize("settings, words", [
    ({**MACD_SETTINGS, "macd_rsi_mode": "act"}, "paper strategy"),
    ({**MACD_SETTINGS, "macd_rsi_enabled": False}, "never switches a strategy off"),
])
def test_the_lock_spoke_before_the_old_refusals(settings, words):
    practice = _macd(LOCKED)
    out = rr.decide("macd_rsi", today=practice[("macd_rsi", DAY)], conditions=[], ctx=_ctx(practice=practice, settings=settings),
                    marker="P")
    assert isinstance(out, rr.NoStep) and words in out.reason and out.profit_lock is None
