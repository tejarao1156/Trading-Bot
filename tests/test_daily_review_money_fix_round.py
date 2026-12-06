"""Fix round 1 of the money build (22 Nov 2026): the adversarial review `REVIEW-1.md`, one test per finding, named after the mistake.

F-1 the order of the cut and the sweep. F-2 one own trade must not replace the what-if sample. F-3 a sweep must not lock a strategy whose
raw rows lost money. N-2 a label that counts what it says. N-3 the rule-6 streak reads the same rows as the lock. N-4 the lock reads
the CLEAN sessions of the last 10, and says how many. (F-4 and N-1 and N-5 are in the verdict, script and entry test files.)

His words (Eastern time, 22 Nov 2026), 11:55:47: "and if a rule is working and making money never mess it." Making money is read as: on
every basis that holds a trade, in the window sweep AND in the raw rows, a net above zero.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from tbot.research import rule_review as rr
from tbot.research import rule_review_record as rec
from tests.eod_review_fixture import prediction
from tests.test_daily_rule_review_rules import DAY, LIVE, WINDOW, _ctx, at


def _row(day, hh, mm, *, pnl, rid, signal="opening_drive_confidence_refused", hold_h=1.0, early=False, risk_allowed=False, right="C"):
    row = prediction(at=at(day, hh, mm), rid=rid, signal=signal, risk_allowed=risk_allowed, pnl=pnl, hold_h=hold_h, right=right,
                     resolution="WIN" if pnl > 0 else "LOSS", refusing_rule=None if risk_allowed else "CONFIDENCE_BELOW_THRESHOLD")
    if early:
        row = dataclasses.replace(row, exit_at=row.resolve_after - dt.timedelta(minutes=15))
        assert row.graded_before_hold_ended
    return row


def _day(strategy, day, *, own=(0, 0, 0.0), what_if=(0, 0, 0.0)):
    """A session with a money record whose raw rows equal its window rows (one row a window)."""
    money = rr.DayMoney(strategy, day, *own, *what_if, own_raw_n=own[0], own_raw_net=own[2], what_if_raw_n=what_if[0],
                        what_if_raw_net=what_if[2])
    return rr.DayPractice(strategy, day, *own, *what_if, money=money)


# ------------------------------------------------------------------------------------------------------ F-1
def test_a_row_graded_by_the_old_window_was_swept_before_it_was_cut():
    """F-1 (mutant G). The order is: cut the rows graded by the old rule, THEN take the independent windows. An early-graded row that
    overlaps a fresh row must not shadow it. Sweep first and cut after, and the fresh row is lost with the early one (the drive reads
    -$21 where it reads -$371 on the real ledger)."""
    early = _row(DAY, 10, 0, pnl=50.0, rid=1, early=True)             # resolves 11:00: the sweep would keep it first
    fresh = _row(DAY, 10, 10, pnl=-20.0, rid=2)                       # overlaps it; resolves 11:10
    p = rr.window_practice([early, fresh], [DAY])[("opening_drive", DAY)]
    assert (p.what_if_n, p.what_if_net) == (1, 50.0), "the first verdict's sweep keeps the early row"
    assert (p.money.what_if_n, p.money.what_if_net) == (1, -20.0), "the money sample keeps the fresh one"
    assert p.money.what_if_raw_n == 1 and p.money.old_window_rows == 1
    own_early = _row(DAY, 10, 0, pnl=50.0, rid=3, early=True, signal="opening_drive", risk_allowed=True)
    own_fresh = _row(DAY, 10, 10, pnl=-20.0, rid=4, signal="opening_drive", risk_allowed=True)
    q = rr.window_practice([own_early, own_fresh], [DAY])[("opening_drive", DAY)]
    assert (q.money.own_n, q.money.own_net) == (1, -20.0)
    assert (q.money.own_raw_n, q.money.own_raw_net) == (1, -20.0), "the raw rows are the counted rows: the early row is cut"


# ------------------------------------------------------------------------------------------------------ F-2
def _drive_window(own_days, what_if_days):
    practice = {("opening_drive", d): _day("opening_drive", d) for d in WINDOW}
    for d, figure in own_days.items():
        practice[("opening_drive", d)] = _day("opening_drive", d, own=figure)
    for d, figure in what_if_days.items():
        practice[("opening_drive", d)] = _day("opening_drive", d, what_if=figure)
    return practice


def test_one_own_trade_replaced_the_whole_what_if_sample():
    """F-2. 14 what-if windows at -$175 and one own trade at +$1.00: the old basis rule read "own" and called the strategy in
    profit, and the 14 windows appeared nowhere. Both bases are always in the text, and the lock needs every basis with data."""
    practice = _drive_window({WINDOW[7]: (1, 1, 1.0)}, {d: (2, 0, -25.0) for d in WINDOW[:7]})
    sample = rr.window_money(practice, "opening_drive", WINDOW)
    assert sample.basis == "own" and (sample.own.n, sample.own.net) == (1, 1.0), "the verdict still reads one basis (never added)"
    assert (sample.what_if.n, sample.what_if.net) == (14, -175.0)
    text = rr.money_text(sample)
    assert "own shadow trades: n=1 independent" in text and "what-if windows (modelled): n=14 independent" in text, text
    assert "-$175.00" in text and "+$1.00" in text
    lock = rr.profit_lock(practice, "opening_drive", WINDOW)
    assert lock.in_profit is False and not lock.locked
    assert any("what-if" in why for why in lock.failed), lock.failed
    assert "not in profit" in lock.text() and "what-if" in lock.text()


@pytest.mark.parametrize("own, what_if, expected", [
    ((1, 1, 5.0), (0, 0, 0.0), True),          # own in profit, what-if empty: an empty basis does not unlock
    ((0, 0, 0.0), (2, 1, 5.0), True),          # what-if in profit, own empty: an empty basis does not unlock
    ((1, 1, 5.0), (2, 1, 5.0), True),          # both in profit
    ((1, 1, 5.0), (2, 0, -5.0), False),        # own in profit, what-if below zero
    ((1, 0, -5.0), (2, 1, 5.0), False),        # own below zero, what-if in profit
    ((1, 0, 0.0), (2, 1, 5.0), False),         # own exactly zero is not in profit
    ((0, 0, 0.0), (0, 0, 0.0), False),         # nothing on either basis: not in profit (and no lock)
])
def test_a_basis_with_no_trade_or_a_losing_basis_decided_the_lock(own, what_if, expected):
    practice = {("opening_drive", d): _day("opening_drive", d) for d in WINDOW}
    practice[("opening_drive", WINDOW[3])] = _day("opening_drive", WINDOW[3], own=own, what_if=what_if)
    lock = rr.profit_lock(practice, "opening_drive", WINDOW)
    assert lock.in_profit is expected, (own, what_if, lock.text())


def test_an_unknown_basis_locked_or_unlocked_the_strategy():
    """All bases unknown (no money record): no lock, and not "not in profit" either."""
    practice = {("opening_drive", d): rr.DayPractice("opening_drive", d, 0, 0, 0.0, 2, 1, 9.0) for d in WINDOW}
    lock = rr.profit_lock(practice, "opening_drive", WINDOW)
    assert lock.in_profit is None and not lock.locked and "not computed" in lock.text()


# ------------------------------------------------------------------------------------------------------ F-3
def test_a_sweep_artifact_locked_a_strategy_whose_raw_rows_lost_money():
    """F-3. One winner resolves first and three losers start inside its hold: the independent-window sweep keeps the winner (+$100),
    the four raw rows sum to -$50. The lock needs the raw net above zero too, and the text and the JSON show both."""
    rows = [_row(DAY, 10, 0, pnl=100.0, rid=1), _row(DAY, 10, 10, pnl=-50.0, rid=2), _row(DAY, 10, 20, pnl=-50.0, rid=3),
            _row(DAY, 10, 30, pnl=-50.0, rid=4)]
    practice = rr.window_practice(rows, WINDOW)
    sample = rr.window_money(practice, "opening_drive", WINDOW)
    assert (sample.what_if.n, sample.what_if.net) == (1, 100.0), "the sweep is in profit"
    assert (sample.what_if.raw_n, sample.what_if.raw_net) == (4, -50.0), "the raw rows are not"
    lock = rr.profit_lock(practice, "opening_drive", WINDOW)
    assert lock.in_profit is False and any("raw" in why for why in lock.failed), lock.failed
    text = rr.money_text(sample)
    assert "raw 4 row(s) summing -$50.00" in text, text
    figure = rec._sample_json(sample)["what_if"]
    assert (figure["raw_n"], figure["raw_net"], figure["n"], figure["net"]) == (4, -50.0, 1, 100.0)
    winner_only = rr.window_practice(rows[:1], WINDOW)
    assert rr.profit_lock(winner_only, "opening_drive", WINDOW).locked, "when the raw rows are in profit too, it locks"


def test_a_raw_row_the_money_sample_does_not_count_made_the_raw_net():
    """The raw rows are the COUNTED rows: not the mirror, not the arms, not the old window."""
    mirror = _row(DAY, 10, 0, pnl=-90.0, rid=1, signal="macd_cross_inverted_below_bar")
    plain = _row(DAY, 11, 0, pnl=10.0, rid=2, signal="macd_cross_below_bar")
    practice = rr.window_practice([mirror, plain], WINDOW)
    figure = rr.window_money(practice, "signal_desk", WINDOW).what_if
    assert (figure.raw_n, figure.raw_net) == (1, 10.0)


# ------------------------------------------------------------------------------------------------------ N-2
def test_the_old_window_label_counted_windows_it_did_not_leave_out():
    """N-2. The text counted the windows of the OLD sweep that held an early row (6 on the drive), while the sample went from 21
    windows to 17. No count of "windows left out" exists. The text says ROWS, which is a count that is true."""
    early = _row(DAY, 10, 0, pnl=50.0, rid=1, early=True)
    early2 = _row(DAY, 10, 5, pnl=50.0, rid=2, early=True)
    fresh = _row(DAY, 13, 0, pnl=-20.0, rid=3)
    practice = rr.window_practice([early, early2, fresh], WINDOW)
    text = rr.money_text(rr.window_money(practice, "opening_drive", WINDOW))
    assert "2 row(s) graded by the old rule left out" in text, text
    assert "window(s) graded by the old rule" not in text


# ------------------------------------------------------------------------------------------------------ N-3
def test_a_mirror_row_made_a_losing_streak():
    """N-3. The desk's mirror row is the opposite bet. Three sessions in which the plain row won and the mirror lost read as a
    blended losing streak (the sweep kept the mirror), and rule 6 would step the desk. The streak reads the money sample."""
    rows = []
    for i, day in enumerate(WINDOW[-3:]):
        rows.append(_row(day, 10, 0, pnl=-30.0, rid=10 + i, signal="macd_cross_inverted_below_bar"))
        rows.append(_row(day, 10, 0, pnl=10.0, rid=20 + i, signal="macd_cross_below_bar"))
    practice = rr.window_practice(rows, WINDOW)
    # F13 (24 Nov 2026): the premise changed with the build. The section-1 figure used to be the two streams swept into one set of
    # windows (and kept the mirror: -30 on each session). It is the PLAIN stream now (+10), the mirror is apart (-30), and nothing
    # pools them. The streak still reads the money sample, which counts the plain rows only.
    for d in WINDOW[-3:]:
        assert (practice[("signal_desk", d)].net, practice[("signal_desk", d)].mirror_net) == (10.0, -30.0)
    assert rr.losing_streak(practice, "signal_desk", WINDOW) == [], "the money sample won on each"
    today = practice[("signal_desk", DAY)]
    out = rr.decide("signal_desk", today=today, conditions=[], ctx=_ctx(practice=practice, settings=LIVE), marker="macd_cross")
    assert isinstance(out, rr.NoStep) and "keep" in out.reason, out


def test_a_degraded_session_made_a_losing_streak():
    """N-3. The money lens skips a degraded session; the streak does too. A loss on a degraded session is not one of the last three."""
    practice = {("macd_rsi", d): _day("macd_rsi", d) for d in WINDOW}
    practice[("macd_rsi", WINDOW[-4])] = _day("macd_rsi", WINDOW[-4], own=(1, 1, 5.0))
    for d in WINDOW[-3:]:
        practice[("macd_rsi", d)] = _day("macd_rsi", d, own=(1, 0, -10.0))
    assert rr.losing_streak(practice, "macd_rsi", WINDOW) == WINDOW[-3:]
    assert rr.losing_streak(practice, "macd_rsi", WINDOW, degraded_days={WINDOW[-3]}) == [], "the win of the 4th day is one of the three"
    assert rr.losing_streak(practice, "macd_rsi", WINDOW, degraded_days={WINDOW[-4]}) == WINDOW[-3:]


def test_a_streak_was_read_from_a_session_with_no_money_record():
    """Unknown is not a loss. A session with no money record is not a traded session."""
    practice = {("macd_rsi", d): rr.DayPractice("macd_rsi", d, 1, 0, -10.0, 0, 0, 0.0) for d in WINDOW[-3:]}
    assert rr.losing_streak(practice, "macd_rsi", WINDOW) == []


def test_a_mirror_row_named_the_losing_side():
    """N-3. `worst_group` picks the side that lost most, and so the key rule 6 tightens. It reads the same rows as the lock: the
    mirror, the rows graded by the old window and the drive's arms do not name a side."""
    mirror = _row(DAY, 10, 0, pnl=-50.0, rid=1, signal="momentum_inverted_below_bar", right="P")
    old = _row(DAY, 11, 0, pnl=-80.0, rid=2, signal="macd_cross_below_bar", right="P", early=True)
    plain = _row(DAY, 12, 0, pnl=-5.0, rid=3, signal="mean_reversion_below_bar", right="C")
    assert rr.worst_group("signal_desk", [mirror, old, plain]) == "mean_reversion:C"
    only_excluded = [mirror, old]
    assert rr.worst_group("signal_desk", only_excluded) is None


def test_a_degraded_row_named_the_losing_side():
    class Window:
        def covers(self, stamp):
            return True

    plain = _row(DAY, 12, 0, pnl=-5.0, rid=3, signal="mean_reversion_below_bar", right="C")
    assert rr.worst_group("signal_desk", [plain], [Window()]) is None


def test_the_day_file_showed_two_signs_without_a_word():
    """N-3. Section 1 counts the mirror rows, the arms and the old-window rows, adds own and what-if rows, and skips no session.
    Section 1b is the money. When they disagree in sign the day file says so in one line, and why."""
    rows = [_row(WINDOW[-2], 10, 0, pnl=50.0, rid=1, early=True), _row(WINDOW[-1], 10, 0, pnl=-20.0, rid=2)]
    practice = rr.window_practice(rows, WINDOW)
    lock = rr.profit_lock(practice, "opening_drive", WINDOW)
    drive = rec.StrategyDay("opening_drive", practice[("opening_drive", DAY)], (), rr.NoStep("opening_drive", "keep"), None,
                            rec.default_window(practice, "opening_drive", WINDOW), lock, lock.sample)
    record = rec.DayRecord(day=DAY, generated_at=at(DAY, 17, 20), finality=rr.Finality(True, ()), quality_text="q",
                           sessions=tuple(WINDOW), strategies=(drive,), ledger=(), verdicts={})
    md = rec.render_markdown(record)
    section = md[md.index("## 1. "):md.index("## 1b.")]
    # F13 (24 Nov 2026): the table no longer counts the desk's mirror rows into the desk's figure; it says so, and still says the rest.
    assert "this table counts the drive's experiment arms" in section and "section 1b is the money" in section
    assert "printed apart, never added to the desk's figure" in section
    assert "Sections 1 and 1b disagree" in section, section
    # F13: the paragraph no longer says section 1 counts the desk's mirror rows: it does not (it prints them apart).
    paragraph = section[section.index("Sections 1 and 1b disagree"):]
    assert "mirror" not in paragraph, paragraph
    assert "`opening_drive`: section 1 (blended) reads +$30.00" in section and "section 1b (money) reads -$20.00" in section
    agree = rr.window_practice([_row(WINDOW[-1], 10, 0, pnl=-20.0, rid=2)], WINDOW)
    lock = rr.profit_lock(agree, "opening_drive", WINDOW)
    day = dataclasses.replace(drive, today=agree[("opening_drive", DAY)], window=rec.default_window(agree, "opening_drive", WINDOW),
                              lock=lock, ten=lock.sample)
    md = rec.render_markdown(dataclasses.replace(record, strategies=(day,)))
    assert "Sections 1 and 1b disagree" not in md, "the same sign: no line"


# ------------------------------------------------------------------------------------------------------ N-4
def test_the_lock_text_said_the_last_ten_when_it_read_four():
    """N-4. Six of the ten sessions are degraded: the lock reads four. The text says "the 4 clean session(s) of its last 10"."""
    practice = {("macd_rsi", d): _day("macd_rsi", d, own=(1, 1, 5.0)) for d in WINDOW}
    lock = rr.profit_lock(practice, "macd_rsi", WINDOW, degraded_days=set(WINDOW[:6]))
    assert lock.locked
    assert "the 4 clean session(s) of its last 10" in lock.text(), lock.text()
    assert "the 4 clean session(s) of its last 10" in rr.money_text(lock.sample)
    assert "6 degraded session(s) skipped" in lock.text()


def test_every_session_degraded_was_read_as_not_in_profit():
    """N-4. When every session of the look-back is degraded the sample is UNKNOWN (no clean session), not "not in profit over its last
    0 sessions". The effect is the same (no lock); the word is honest."""
    practice = {("macd_rsi", d): _day("macd_rsi", d, own=(1, 1, 5.0)) for d in WINDOW}
    lock = rr.profit_lock(practice, "macd_rsi", WINDOW, degraded_days=set(WINDOW))
    assert lock.in_profit is None and not lock.locked and not lock.sample.known
    assert "no clean session" in lock.text() and "last 0" not in lock.text()
    assert lock.word == "money not computed: no lock"
