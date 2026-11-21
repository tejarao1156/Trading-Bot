"""RD20-3 (rule review of 20 Nov 2026, gap G17): nothing computed each day how near a lot came to its stop or how
long a target waited. On 20 Nov lot 90 came within 3 points of its -20% stop (low -17.1%) and lots 93 and 95 were sold
by the operator at +6.0% and +5.7% while the target level came 39 minutes later; the table was built by hand. The
review now writes a per-lot table from ``position_price_snapshot`` (the lot's bids while it was held) and
``post_exit_price_trace`` (the bids after the sale): the lowest bid and its distance to the stop line, the highest bid
before the exit, the first FRESH printed bid at or over the target and the seconds from it to the sale, and, for an
operator Sell, the first bid after the sale that reached the target level, labelled hindsight and never a fill."""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tbot.risk.exits import ExitReason
from tbot.storage.roundtrips import RoundTrip
from tests.eod_review_fixture import AFTER_CLOSE, DAY, OPEN, make_ledger, seed

SETTINGS = {"long_term_stop_fraction": 0.20, "long_term_take_profit_fraction": 0.15}
FRESH_S = 30.0


def _at(h: int, m: int, s: int = 0) -> dt.datetime:
    return dt.datetime(2026, 11, 18, h, m, s, tzinfo=ET)


def _trip(*, occ: str, opened: dt.datetime, closed: dt.datetime, entry: float, exit_: float,
          reason: str = "long_term_target", strategy: str = "long_term") -> RoundTrip:
    return RoundTrip(
        occ_symbol=occ, quantity=1, entry_price=entry, exit_price=exit_, entry_fees=0.06, exit_fees=0.06,
        opened_at=opened, closed_at=closed, why_bought={"strategy": strategy}, why_sold={"reason": reason},
        entry_venue="webull", exit_venue="webull")


def _snap(conn, occ: str, opened: dt.datetime, at: dt.datetime, bid: float | None, age: float | None = 5.0) -> None:
    conn.execute(
        "INSERT INTO position_price_snapshot (cycle_at, venue, occ_symbol, opened_at, bid, ask, mark, quote_age_s, "
        "recorded_at) VALUES (?, 'webull', ?, ?, ?, ?, ?, ?, ?)",
        (at.astimezone(dt.UTC).isoformat(), occ, opened.isoformat(), bid, None if bid is None else bid + 0.1,
         None if bid is None else bid + 0.05, age, at.astimezone(dt.UTC).isoformat()))


def _post(conn, occ: str, closed: dt.datetime, minutes: float, bid: float | None, reason: str) -> None:
    sampled = closed + dt.timedelta(minutes=minutes)
    conn.execute(
        "INSERT INTO post_exit_price_trace (occ_symbol, sampled_at, closed_at, minutes_since_exit, bid, ask, mark, "
        "exit_price, exit_reason) VALUES (?, ?, ?, ?, ?, NULL, NULL, 9.0, ?)",
        (occ, sampled.astimezone(dt.UTC).isoformat(), closed.astimezone(dt.UTC).isoformat(), minutes, bid, reason))


OCC_NEAR = "TSLA261218P00330000"      # came within 3 points of its stop, then hit the target
OCC_EARLY = "TSLA261204P00335000"     # sold by the operator at +6%; the target level came later
ENTRY = 8.00


def _ledger(tmp_path):
    near_open, near_close = _at(9, 51), _at(10, 24, 49)
    early_open, early_close = _at(12, 3), _at(13, 47, 16)

    def fill(conn):
        # lot 1: bids 7.80 (-2.5%), 6.63 (-17.1%, within 3 points of the 6.40 line), then a fresh print at 9.28
        # (+16.0%) at 10:24:30, sold 19 s later. (A print of exactly 9.20 is +14.99999999999999% in floating point,
        # which the exit rule's own comparison would not sell on either; the table uses the rule's expression.)
        for at, bid, age in ((_at(9, 52), 7.80, 4.0), (_at(10, 3, 14), 6.63, 6.0), (_at(10, 10), 8.50, 8.0),
                             (_at(10, 24, 10), 9.44, 90.0),             # +18.0%, stale: not a trigger
                             (_at(10, 24, 30), 9.28, 5.0)):             # +16.0%: the first fresh print at the target
            _snap(conn, OCC_NEAR, near_open, at, bid, age)
        # lot 2: never above +6%; sold by the operator at 8.48
        for at, bid in ((_at(12, 4), 7.90), (_at(12, 40), 8.30), (_at(13, 47), 8.48)):
            _snap(conn, OCC_EARLY, early_open, at, bid)
        # after the operator's sale the bid reached the target level (9.20) 39 minutes later
        for minutes, bid in ((5, 8.40), (20, 8.90), (39, 9.25), (60, 9.60)):
            _post(conn, OCC_EARLY, early_close, minutes, bid, ExitReason.OPERATOR_MANUAL.value)
    trips = [
        _trip(occ=OCC_NEAR, opened=near_open, closed=near_close, entry=ENTRY, exit_=9.20),
        _trip(occ=OCC_EARLY, opened=early_open, closed=early_close, entry=ENTRY, exit_=8.48,
              reason=ExitReason.OPERATOR_MANUAL.value),
    ]
    return seed(make_ledger(tmp_path / "t.sqlite3"), fill), trips


def _lines(tmp_path):
    ledger, trips = _ledger(tmp_path)
    ro = er.open_readonly(ledger)
    try:
        return er.excursion_lines(ro, DAY, trips, SETTINGS)
    finally:
        ro.close()


def test_a_near_stop_left_no_trace_in_the_daily_record(tmp_path):
    text = "\n".join(_lines(tmp_path))
    near = next(line for line in text.splitlines() if OCC_NEAR in line)
    assert "low $6.63 (-17.1%) at 10:03:14 ET" in near, near
    assert "stop line $6.40 (-20%)" in near and "$0.23 above it" in near, near          # 6.63 - 6.40
    assert "high $9.44 (+18.0%)" in near, near                      # the highest bid of any age
    assert "first fresh printed bid at the target $9.28 (+16.0%) at 10:24:30 ET" in near, near
    assert "sold 19 s later" in near, near
    assert "$9.44 (+18.0%) at 10:24:10" not in near, "a stale print was read as the first fresh bid at the target"
    assert "nearest to its stop" in text and OCC_NEAR in text.split("nearest to its stop")[1], text


def test_a_sale_before_the_target_left_no_rule_path_in_the_daily_record(tmp_path):
    text = "\n".join(_lines(tmp_path))
    early = next(line for line in text.splitlines() if OCC_EARLY in line)
    assert "operator Sell" in early and "$8.48 (+6.0%)" in early, early
    assert "no fresh printed bid reached the target before the sale" in early, early
    assert "after the sale the bid first reached the target level $9.20 at $9.25, 39 min later" in early, early
    assert "hindsight, not a fill" in early, early


def test_an_excursion_line_said_a_stale_or_missing_bid_was_a_price(tmp_path):
    def fill(conn):
        _snap(conn, OCC_NEAR, _at(9, 51), _at(9, 52), None)               # no bid: unknown, never zero
        _snap(conn, OCC_NEAR, _at(9, 51), _at(9, 53), 7.50, None)         # no age: not fresh
    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), fill)
    trips = [_trip(occ=OCC_NEAR, opened=_at(9, 51), closed=_at(9, 55), entry=ENTRY, exit_=7.40, reason="long_term_stop")]
    ro = er.open_readonly(ledger)
    try:
        line = next(x for x in er.excursion_lines(ro, DAY, trips, SETTINGS) if OCC_NEAR in x)
    finally:
        ro.close()
    assert "low $7.50 (-6.2%)" in line and "2 sample(s)" in line and "1 with a bid" in line, line
    assert "no fresh printed bid reached the target" in line and "$0.00" not in line


def test_a_lot_with_no_snapshot_said_so_and_other_strategies_have_no_rule_lines(tmp_path):
    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), lambda conn: None)
    trips = [_trip(occ=OCC_NEAR, opened=_at(9, 51), closed=_at(9, 55), entry=ENTRY, exit_=7.40),
             _trip(occ=OCC_EARLY, opened=_at(10, 0), closed=_at(10, 30), entry=ENTRY, exit_=8.2,
                   strategy="opening_drive")]
    ro = er.open_readonly(ledger)
    try:
        lines = er.excursion_lines(ro, DAY, trips, SETTINGS)
    finally:
        ro.close()
    text = "\n".join(lines)
    assert "no position snapshot was recorded" in next(x for x in lines if OCC_NEAR in x), text
    other = next(x for x in lines if OCC_EARLY in x)
    assert "opening_drive" in other and "stop line" not in other, other


def test_the_excursion_section_said_unread_when_the_trips_or_tables_were_not_read(tmp_path):
    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), lambda conn: None)
    ro = er.open_readonly(ledger)
    try:
        assert "not read" in "\n".join(er.excursion_lines(ro, DAY, None, SETTINGS))
        assert "no closed lot" in "\n".join(er.excursion_lines(ro, DAY, [], SETTINGS))
        ro.execute("PRAGMA query_only=ON")
    finally:
        ro.close()


def test_the_fresh_bid_bound_is_the_exit_rules_own():
    from tbot.risk.exits import ExitRules

    assert ExitRules().trail_max_quote_age_s == er.FRESH_QUOTE_AGE_S


def test_the_operator_sell_reason_is_the_exit_codes_own_word():
    assert ExitReason.OPERATOR_MANUAL.value == er.OPERATOR_SELL_REASON


def test_the_report_carried_the_excursion_table(tmp_path):
    ledger, trips = _ledger(tmp_path)
    ro = er.open_readonly(ledger)
    try:
        snaps = [OPEN + dt.timedelta(minutes=i, seconds=5) for i in range(390)]
        review = er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=snaps, bar_set=None,
                                 settings=SETTINGS, round_trips=trips)
    finally:
        ro.close()
    text = er.render_markdown(review)
    assert "Per-lot excursions" in text and OCC_NEAR in text and "hindsight, not a fill" in text


@pytest.mark.parametrize("bad", [{"long_term_stop_fraction": None}, {"long_term_stop_fraction": 0.0},
                                 {"long_term_stop_fraction": float("nan")}, {"long_term_stop_fraction": True}])
def test_an_unreadable_stop_fraction_gave_no_stop_line_instead_of_a_guess(tmp_path, bad):
    ledger, trips = _ledger(tmp_path)
    ro = er.open_readonly(ledger)
    try:
        lines = er.excursion_lines(ro, DAY, trips, {**SETTINGS, **bad})
    finally:
        ro.close()
    line = next(x for x in lines if OCC_NEAR in x)
    assert "stop line" not in line and "stop line" not in lines[-1], lines
    assert "stop fraction was not readable" in lines[0], lines


def test_a_target_sale_carried_no_after_the_sale_hindsight(tmp_path):
    """The after-sale lines are the rule path of an operator Sell. A lot the rule sold at its target has post-exit bids
    too, and printing "after the sale the bid first reached the target level" under it would call a target sale early
    (review finding V6: the ``if operator`` gate could be removed with the tests green)."""
    sold_at = _at(10, 24, 49)

    def fill(conn):
        _snap(conn, OCC_NEAR, _at(9, 51), _at(10, 24, 30), 9.28, 5.0)
        for minutes, bid in ((5, 9.50), (20, 9.90)):
            _post(conn, OCC_NEAR, sold_at, minutes, bid, "long_term_target")
    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), fill)
    trips = [_trip(occ=OCC_NEAR, opened=_at(9, 51), closed=sold_at, entry=ENTRY, exit_=9.20)]
    ro = er.open_readonly(ledger)
    try:
        line = next(x for x in er.excursion_lines(ro, DAY, trips, SETTINGS) if OCC_NEAR in x)
    finally:
        ro.close()
    assert "after the sale" not in line and "hindsight" not in line, line
    assert "first fresh printed bid at the target $9.28" in line
