"""GA-C22 (gap audit of 19 Nov 2026): nothing reported each night the break-even win rate or the net of the operator's own
Sells. On 19 and 20 Nov the operator's Sells left about $210 and $590 on the table in hindsight, and "the record is 21
wins of 29" hid that the 8-of-8 day of 20 Nov was most of it. The review prints, for the paper ``long_term`` lots, the
day's figures and the leave-one-day-out figures (every other day) side by side: average win, average loss, the win rate at
which those averages net zero, the actual win rate, and the operator Sells' net. Overnight lots (opened on an earlier
Eastern day than they closed) are a different strategy and are counted once, apart, never pooled."""
from __future__ import annotations

import datetime as dt

from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tbot.storage.roundtrips import RoundTrip
from tests.eod_review_fixture import AFTER_CLOSE, DAY, OPEN, make_ledger, seed

OPERATOR = er.OPERATOR_SELL_REASON


def _lot(day: dt.date, hour: int, *, entry: float, exit_: float, reason: str = "long_term_target",
         strategy: str = "long_term", overnight: bool = False, venue: str = "webull", n: int = 0) -> RoundTrip:
    opened = dt.datetime.combine(day, dt.time(hour, 0), tzinfo=ET)
    closed = (dt.datetime.combine(day + dt.timedelta(days=1), dt.time(10, 0), tzinfo=ET) if overnight
              else opened + dt.timedelta(minutes=30))
    return RoundTrip(
        occ_symbol=f"TSLA261218P00{300 + n}000", quantity=1, entry_price=entry, exit_price=exit_, entry_fees=0.0,
        exit_fees=0.0, opened_at=opened, closed_at=closed, why_bought={"strategy": strategy}, why_sold={"reason": reason},
        entry_venue=venue, exit_venue=venue)


D1, D2 = DAY - dt.timedelta(days=2), DAY - dt.timedelta(days=1)


def _trips():
    return [
        # today: two wins of $100 and $50, one operator Sell at +$20, one loss of -$40 (net per lot = (exit - entry) * 100)
        _lot(DAY, 10, entry=5.00, exit_=6.00, n=1), _lot(DAY, 11, entry=5.00, exit_=5.50, n=2),
        _lot(DAY, 12, entry=5.00, exit_=5.20, reason=OPERATOR, n=3), _lot(DAY, 13, entry=5.00, exit_=4.60, n=4),
        # earlier days: a win +$60, a loss -$30, an operator Sell +$10, an operator Sell -$20
        _lot(D1, 10, entry=5.00, exit_=5.60, n=5), _lot(D1, 11, entry=5.00, exit_=4.70, n=6),
        _lot(D2, 10, entry=5.00, exit_=5.10, reason=OPERATOR, n=7), _lot(D2, 11, entry=5.00, exit_=4.80, reason=OPERATOR, n=8),
        # left out: an overnight lot (+$300), another strategy, a simulator lot, another day's overnight loss
        _lot(D1, 14, entry=5.00, exit_=8.00, overnight=True, n=9), _lot(D2, 14, entry=5.00, exit_=4.00, overnight=True, n=10),
        _lot(DAY, 14, entry=5.00, exit_=9.00, strategy="opening_drive", n=11),
        _lot(DAY, 15, entry=5.00, exit_=9.00, venue="simulator", n=12),
    ]


def test_the_review_had_no_break_even_or_manual_sale_net():
    text = "\n".join(er.break_even_lines(_trips(), DAY))
    today = next(x for x in text.splitlines() if "Today" in x)
    others = next(x for x in text.splitlines() if "Every other day" in x)
    sells = next(x for x in text.splitlines() if "Operator Sells" in x)
    left_out = next(x for x in text.splitlines() if "Overnight" in x)
    assert "4 lots, 2 wins, 2 losses" not in today                                   # 3 wins: +100, +50, +20; 1 loss -40
    assert "4 lots, 3 wins, 1 loss" in today, today
    assert "average win $56.67" in today and "average loss $40.00" in today, today   # (100+50+20)/3 ; 40
    assert "break-even win rate 41.4%" in today, today                                # 40 / (56.67 + 40)
    assert "actual win rate 75%" in today, today
    assert "4 lots on 2 days, 2 wins, 2 losses" in others, others                    # +60, -30, +10, -20: 2 wins 2 losses
    assert "average win $35.00" in others and "average loss $25.00" in others, others
    assert "break-even win rate 41.7%" in others, others                              # 25 / 60
    assert "actual win rate 50%" in others, others
    assert "today 1 lot, net $20.00" in sells and "every other day 2 lots, net -$10.00" in sells, sells
    assert "2 lots" in left_out and "net $200.00" in left_out, left_out              # +300 and -100
    assert "insufficient" in text
    assert "not a forecast" in text


def test_a_day_with_no_loss_had_no_break_even_and_not_a_zero():
    trips = [_lot(DAY, 10, entry=5.0, exit_=6.0, n=1), _lot(DAY, 11, entry=5.0, exit_=5.5, n=2)]
    text = "\n".join(er.break_even_lines(trips, DAY))
    today = next(x for x in text.splitlines() if "Today" in x)
    assert "no loser, so no break-even win rate" in today, today
    assert "Every other day: no lot" in text
    assert "break-even win rate 0" not in text


def test_the_break_even_lines_said_unread_when_there_were_no_trips_to_read():
    assert "not read" in "\n".join(er.break_even_lines(None, DAY))
    assert "no closed" in "\n".join(er.break_even_lines([], DAY))


def test_overlapping_lots_were_counted_as_independent_in_the_break_even_floor_word():
    trips = [_lot(DAY, 10, entry=5.0, exit_=6.0, n=n) for n in range(40)]      # forty lots held at the same time
    text = "\n".join(er.break_even_lines(trips, DAY))
    assert "40 lots" in text and "1 independent window" in text and "insufficient" in text


def test_the_report_carried_the_break_even_lines(tmp_path):
    ro = er.open_readonly(seed(make_ledger(tmp_path / "t.sqlite3"), lambda conn: None))
    try:
        snaps = [OPEN + dt.timedelta(minutes=i, seconds=5) for i in range(390)]
        review = er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=snaps, bar_set=None, round_trips=_trips())
    finally:
        ro.close()
    assert "Break-even and operator Sells" in er.render_markdown(review)
