"""``CoolOff.free_at``: the time the engine says a contract is free to buy again (TEST-HYGIENE-3).

DRIVE-NEXT-BEST round 2 made the engine publish, before the proposer runs, the contracts the
entry loop will refuse for a re-buy cool-off, and WHEN each is free again (``CoolOff.free_at``).
The set is pinned (``test_drive_next_best.py``: the exclusion is never looser than the entry
loop's own refusal). The time is only PRINTED -- in the refusal sentence "the only candidate is
on its re-buy cool-off until 10:41 ET" -- and the repository asserted it as nothing more than
"after now and not past sale + 15:01". Three true claims were therefore unpinned, found by the
FINAL-INTEGRATION verifier (14 Oct 2026) with an oracle of its own that killed all three mutants
(R12, R13, R19); a mutant of each moves the printed time and never the set, so no test failed:

* **the time is capped at the session's close** (the same-session rule has released the contract
  by then, and an early close is 13:00, not 16:00);
* **a contract on both windows is free when the LATER of the two ends**, whichever it is;
* **the loss window is counted in HOURS of cooling-off** (``reentry_cooldown_hours``), the profit
  window in MINUTES (``reentry_after_profit_cooloff_minutes``).

Each test is named after the mistake it prevents and was run against that mistake reinstated
(the three edits are in ``docs/test-hygiene-3.md``). No decision is touched: this file only reads
``Engine.cooled_off``.
"""
from __future__ import annotations

import datetime as dt

from tbot.broker.base import Fill
from tbot.config import load_config
from tbot.engine import Engine
from tbot.market_calendar import ET, session_for
from tbot.risk.exits import ExitRules
from tbot.risk.portfolio import Portfolio
from tests.test_blind_w1_engine import engine, ladder_confirmed_up

LOSS_OCC = "TSLA270115C00350000"
PROFIT_OCC = "TSLA270115C00355000"
BOTH_OCC = "TSLA270115C00360000"

FRIDAY = dt.date(2026, 9, 4)                    # a full session: 09:30 to 16:00 ET
BLACK_FRIDAY = dt.date(2026, 11, 27)            # an early close: 13:00 ET


def at(day: dt.date, hh: int, mm: int, ss: int = 0) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hh, mm, ss, tzinfo=ET)


def _fill(pf: Portfolio, occ: str, qty: int, price: float, when: dt.datetime, tag: str) -> None:
    pf.apply_fill(Fill(occ_symbol=occ, quantity=qty, price=price, fees=0.0, filled_at=when,
                       spread_at_fill=0.04), fill_key=f"{tag}-{occ}-{when.isoformat()}")


def _engine(now: dt.datetime, *, loss_closed: dict[str, dt.datetime] | None = None,
            profit_sold: dict[str, dt.datetime] | None = None,
            cooldown_hours: float = 2.0, rebuy_minutes: float = 15.0) -> Engine:
    """A real engine whose book holds ``loss_closed`` (occ -> when it closed at a loss) and whose
    profit memory holds ``profit_sold`` (occ -> when it was sold for a profit). The two windows
    are written into the configuration, so the arithmetic below is the test's own, not a default's."""
    pf = Portfolio(starting_cash=5000.0)
    for occ, closed in (loss_closed or {}).items():
        _fill(pf, occ, 1, 1.60, closed - dt.timedelta(minutes=20), "buy")
        _fill(pf, occ, -1, 0.90, closed, "sell")
    cfg = {**load_config(env={}),
           "reentry_cooldown_hours": cooldown_hours,
           "reentry_after_profit_cooloff_minutes": rebuy_minutes}
    eng = engine(ladder_confirmed_up(now), None, pf=pf, dry_run=True, exit_rules=ExitRules(),
                 propose=lambda *_: [], now=now, marks=lambda: {}, config=cfg)
    eng.seed_profit_taken(dict(profit_sold or {}))
    return eng


# ================================================================ the cap at the close
def test_the_cool_off_free_at_ran_past_the_closing_bell():
    """A sale at 15:50 for a profit is on its 15-minute window until 16:05 by the arithmetic; the
    session is over at 16:00 and the same-session rule has already released the contract, so the
    time it is said to be free again is the bell. The same for a loss at 15:00 on a two-hour
    window, which runs to 17:00 by the arithmetic."""
    close = session_for(FRIDAY).close
    assert close == at(FRIDAY, 16, 0)
    now = at(FRIDAY, 15, 55)
    eng = _engine(now, loss_closed={LOSS_OCC: at(FRIDAY, 15, 0)},
                  profit_sold={PROFIT_OCC: at(FRIDAY, 15, 50)})
    cooled = eng.cooled_off(now)

    assert cooled[PROFIT_OCC].kind == "profit"
    assert cooled[PROFIT_OCC].free_at == close, (
        f"free at {cooled[PROFIT_OCC].free_at}: the profit window's 16:05 was not cut at the bell")
    assert cooled[LOSS_OCC].kind == "loss"
    assert cooled[LOSS_OCC].free_at == close, (
        f"free at {cooled[LOSS_OCC].free_at}: the loss window's 17:00 was not cut at the bell")


def test_the_cool_off_free_at_was_capped_at_a_hard_coded_four_oclock():
    """The cap is the EXCHANGE CALENDAR's close, not a constant: on the day after Thanksgiving
    the bell is 13:00. A sale at 12:50 is free at 13:00, not at 13:05, and not at 16:00."""
    close = session_for(BLACK_FRIDAY).close
    assert close == at(BLACK_FRIDAY, 13, 0), "the premise: an early-close day"
    now = at(BLACK_FRIDAY, 12, 55)
    eng = _engine(now, loss_closed={LOSS_OCC: at(BLACK_FRIDAY, 12, 0)},
                  profit_sold={PROFIT_OCC: at(BLACK_FRIDAY, 12, 50)})
    cooled = eng.cooled_off(now)
    assert cooled[PROFIT_OCC].free_at == close, cooled[PROFIT_OCC]
    assert cooled[LOSS_OCC].free_at == close, cooled[LOSS_OCC]


def test_a_cool_off_that_ends_before_the_close_was_moved_to_the_close():
    """The converse: the cap is a ``min``. A window that ends well before the bell keeps its own
    end -- the profit window at 10:25 + 15 minutes is 10:40, the loss window at 10:00 + 2 hours is
    12:00 -- so a cap that always answered 'the close' would pass the test above and fail here."""
    now = at(FRIDAY, 10, 30)
    eng = _engine(now, loss_closed={LOSS_OCC: at(FRIDAY, 10, 0)},
                  profit_sold={PROFIT_OCC: at(FRIDAY, 10, 25)})
    cooled = eng.cooled_off(now)
    assert cooled[PROFIT_OCC].free_at == at(FRIDAY, 10, 40), cooled[PROFIT_OCC]
    assert cooled[LOSS_OCC].free_at == at(FRIDAY, 12, 0), cooled[LOSS_OCC]


# ===================================================== a contract on both windows: the later end
def test_a_contract_on_both_cool_offs_was_free_when_the_earlier_one_ended():
    """Both windows hold the contract; it is free when the LATER ends. Loss closed at 10:00, a
    profit sale at 10:25, now 10:30: the loss window ends at 12:00, the profit window at 10:40.
    The loss governs -- kind and time -- not the profit window that ends 80 minutes sooner."""
    now = at(FRIDAY, 10, 30)
    eng = _engine(now, loss_closed={BOTH_OCC: at(FRIDAY, 10, 0)},
                  profit_sold={BOTH_OCC: at(FRIDAY, 10, 25)})
    got = eng.cooled_off(now)[BOTH_OCC]
    assert got.kind == "loss", got
    assert got.free_at == at(FRIDAY, 12, 0), (
        f"free at {got.free_at}: the earlier window (10:40) was believed over the later (12:00)")


def test_a_contract_on_both_cool_offs_kept_the_loss_window_when_the_profit_one_ran_longer():
    """The other way round, so neither window is simply 'the one that always wins': a loss closed
    at 09:36 has 6 minutes of a two-hour window left at 11:30 (free 11:36); a profit sale at 11:29
    has 14 minutes left (free 11:44). The PROFIT window governs, kind and time."""
    now = at(FRIDAY, 11, 30)
    eng = _engine(now, loss_closed={BOTH_OCC: at(FRIDAY, 9, 36)},
                  profit_sold={BOTH_OCC: at(FRIDAY, 11, 29)})
    got = eng.cooled_off(now)[BOTH_OCC]
    assert got.kind == "profit", got
    assert got.free_at == at(FRIDAY, 11, 44), (
        f"free at {got.free_at}: the earlier window (11:36) was believed over the later (11:44)")


# ====================================================================== the units of the windows
def test_the_loss_cool_off_free_at_counted_hours_as_minutes():
    """The loss window is ``reentry_cooldown_hours`` HOURS. Closed at 10:00, now 10:30, a
    two-hour window: 1.5 hours remain, free at 12:00 -- not 1.5 minutes from now (10:31:30), which
    is what the remaining HOURS added as MINUTES gives. A half-hour window closed at 10:00 and
    read at 10:10 has 20 minutes left: free at 10:30."""
    now = at(FRIDAY, 10, 30)
    eng = _engine(now, loss_closed={LOSS_OCC: at(FRIDAY, 10, 0)})
    assert eng.cooled_off(now)[LOSS_OCC].free_at == at(FRIDAY, 12, 0)

    soon = at(FRIDAY, 10, 10)
    short = _engine(soon, loss_closed={LOSS_OCC: at(FRIDAY, 10, 0)}, cooldown_hours=0.5)
    assert short.cooled_off(soon)[LOSS_OCC].free_at == at(FRIDAY, 10, 30)


def test_the_profit_cool_off_free_at_was_not_the_remaining_minutes_from_now():
    """The profit window is ``reentry_after_profit_cooloff_minutes`` MINUTES: sold at 10:25, now
    10:30, a 15-minute window leaves 10 minutes, free at exactly 10:40; with a 30-minute window
    leaves 25, free at 10:55. Exact, where the existing check only bounds it between 'after now' and
    'sale + 15:01'."""
    now = at(FRIDAY, 10, 30)
    fifteen = _engine(now, profit_sold={PROFIT_OCC: at(FRIDAY, 10, 25)})
    assert fifteen.cooled_off(now)[PROFIT_OCC].free_at == at(FRIDAY, 10, 40)
    thirty = _engine(now, profit_sold={PROFIT_OCC: at(FRIDAY, 10, 25)}, rebuy_minutes=30.0)
    assert thirty.cooled_off(now)[PROFIT_OCC].free_at == at(FRIDAY, 10, 55)
