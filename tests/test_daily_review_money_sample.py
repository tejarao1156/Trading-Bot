"""The daily review's MONEY sample (22 Nov 2026): which rows may be added into one dollar figure, and what the figure says.

His words (Eastern time, 22 Nov 2026, from the session transcript): 11:55:47 "you can check how market performed if that
st=rategy is working or not if working good else if not worked and you already made that change and it didnt work you can try in a
diffeent way. and if a rule is working and making money never mess it."

`DayPractice.n` and `.net` answer "did it trade" and stay as they are (they count the desk's mirror rows, the drive's experiment
arms and rows graded by the old window). `DayPractice.money` is a second record for the verdict by money. On the real data of
9 to 20 Nov 2026 the row choice flips the sign of both strategies (brief section 7), so every row rule is pinned here.

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

from tbot.research import rule_review as rr
from tbot.research import rule_review_record as rec
from tests.eod_review_fixture import prediction
from tests.test_daily_rule_review_rules import DAY, WINDOW, at

DRIVE_WHAT_IF = "opening_drive_confidence_refused"


def _drive_row(day, hour, *, pnl, rid, signal=DRIVE_WHAT_IF, risk_allowed=False, hold_h=1.0):
    return prediction(at=at(day, hour, 0), rid=rid, signal=signal, risk_allowed=risk_allowed, pnl=pnl, hold_h=hold_h,
                      resolution="WIN" if pnl > 0 else "LOSS", refusing_rule=None if risk_allowed else "CONFIDENCE_BELOW_THRESHOLD")


def _desk_row(day, hour, *, pnl, rid, signal="macd_cross_below_bar"):
    return prediction(at=at(day, hour, 0), rid=rid, signal=signal, risk_allowed=False, refusing_rule="BELOW_SHADOW_BAR", pnl=pnl,
                      resolution="WIN" if pnl > 0 else "LOSS")


def _early(row):
    """The row graded by the OLD window: its exit is 15 minutes before its hold ended (LEARN-5)."""
    early = dataclasses.replace(row, exit_at=row.resolve_after - dt.timedelta(minutes=15))
    assert early.graded_before_hold_ended
    return early


# ---------------------------------------------------------------------------------------------------- the desk's mirror
def test_the_desks_mirror_rows_made_the_desk_look_profitable():
    """A desk view and its `_inverted` mirror are opposite bets on one contract. Added together, which of the two the sweep keeps
    decides the sign (20 Nov: blended +$205, plain rows -$162, mirror rows +$547)."""
    mirror = _desk_row(DAY, 10, pnl=30.0, rid=1, signal="macd_cross_inverted_below_bar")
    plain = _desk_row(DAY, 10, pnl=-10.0, rid=2)
    p = rr.window_practice([mirror, plain], [DAY])[("signal_desk", DAY)]
    # F13 (24 Nov 2026): the old assertion here was `(what_if_n, what_if_net) == (1, 30.0)`: the pooled figure, which kept the mirror
    # because it came first in the input (with the rows the other way round it was -10). No pooled desk money figure exists now:
    # `what_if_*` is the plain stream, `mirror_*` the opposite bet, and `n` / `traded` keep answering "did it trade" (one window).
    assert (p.what_if_n, p.what_if_net) == (1, -10.0), "the desk's figure is its plain rows"
    assert (p.mirror_n, p.mirror_net) == (1, 30.0), "the mirror is apart"
    assert p.n == 1 and p.traded and p.pooled_n == 1, "`n` and `traded` answer 'did it trade': one window, as before"
    money = p.money
    assert money is not None
    assert (money.what_if_n, money.what_if_wins, money.what_if_net) == (1, 0, -10.0), "the money sample counts the plain rows only"
    assert (money.mirror_n, money.mirror_net) == (1, 30.0), "the mirror is reported apart, never counted"


def test_a_desk_signal_with_only_mirror_rows_counted_as_a_trade_in_the_money_sample():
    mirror = _desk_row(DAY, 10, pnl=30.0, rid=1, signal="momentum_inverted_below_bar")
    p = rr.window_practice([mirror], [DAY])[("signal_desk", DAY)]
    assert p.traded, "the first verdict still counts it (an old known limit, brief risk 9)"
    assert p.money.what_if_n == 0 and p.money.mirror_n == 1
    sample = rr.window_money({("signal_desk", DAY): p}, "signal_desk", [DAY])
    assert sample.basis == "none" and sample.n == 0, "no plain trade: the money verdict would say insufficient"


# ---------------------------------------------------------------------------------------------------- the old grading window
def test_a_row_graded_by_the_old_window_counted_in_a_money_sum():
    """LEARN-5: a row graded before its hold ended was graded by the old rule. CLAUDE.md says to filter on the flag."""
    early = _early(_drive_row(DAY, 10, pnl=50.0, rid=1))
    late = _drive_row(DAY, 12, pnl=-20.0, rid=2)
    p = rr.window_practice([early, late], [DAY])[("opening_drive", DAY)]
    assert (p.what_if_n, p.what_if_net) == (2, 30.0), "the first verdict's counts did not move"
    assert (p.money.what_if_n, p.money.what_if_net) == (1, -20.0)
    assert p.money.old_window_n == 1 and p.money.old_window_rows == 1, "the rows left out are counted, not hidden"


def test_an_old_window_row_was_dropped_from_the_own_sample_too():
    early = _early(_drive_row(DAY, 10, pnl=50.0, rid=1, signal="opening_drive", risk_allowed=True))
    p = rr.window_practice([early], [DAY])[("opening_drive", DAY)]
    assert p.own_n == 1 and p.money.own_n == 0 and p.money.old_window_n == 1


# ---------------------------------------------------------------------------------------------------- the drive's experiments
def test_an_experiment_arm_counted_as_the_drives_trade():
    """The arm rows and the rich-lifted rows are cost-gate-lifted experiments, not the drive's rule (`storage/shadow.py`)."""
    rows = [_drive_row(DAY, 10, pnl=40.0, rid=1, signal="opening_drive_arm_L1"),
            _drive_row(DAY, 11, pnl=40.0, rid=2, signal="opening_drive_rich_lifted"),
            _drive_row(DAY, 12, pnl=-10.0, rid=3)]
    p = rr.window_practice(rows, [DAY])[("opening_drive", DAY)]
    # ARMS-WHILE-REFUSED fix round (24 Nov 2026): the first verdict now leaves the ARM rows out too (they are tests of the contract
    # filters, and the drive's arms are written again on refused days); the rich-lifted row still counts there, as before.
    assert (p.what_if_n, p.what_if_net) == (2, 30.0), "the first verdict leaves the arm row out and still counts the rich-lifted one"
    assert (p.money.what_if_n, p.money.what_if_net) == (1, -10.0)
    assert p.money.experiment_rows == 2


def test_the_drive_risk_refused_rows_stay_in_its_money_sample():
    refused = _drive_row(DAY, 10, pnl=-6.0, rid=1, signal="opening_drive", risk_allowed=False)
    p = rr.window_practice([refused], [DAY])[("opening_drive", DAY)]
    assert (p.money.what_if_n, p.money.what_if_net) == (1, -6.0)


# ---------------------------------------------------------------------------------------------------- own against what-if
def test_own_and_what_if_rows_were_added_into_one_net():
    """A window with an own trade on one day and what-if rows on another gave one blended number. Tiers are never blended."""
    own_day, what_if_day = WINDOW[-3], WINDOW[-2]
    rows = [_drive_row(own_day, 10, pnl=-10.0, rid=1, signal="opening_drive", risk_allowed=True),
            _drive_row(what_if_day, 10, pnl=50.0, rid=2), _drive_row(what_if_day, 13, pnl=-5.0, rid=3)]
    practice = rr.window_practice(rows, WINDOW)
    blended_n = sum(p.n for p in practice.values() if p.strategy == "opening_drive")
    blended_net = sum(p.net for p in practice.values() if p.strategy == "opening_drive")
    assert (blended_n, blended_net) == (3, 35.0), "the old sums add own and what-if"
    sample = rr.window_money(practice, "opening_drive", WINDOW)
    assert sample.basis == "own" and (sample.n, sample.wins, sample.net) == (1, 0, -10.0)
    what_if_only = rr.window_money(practice, "opening_drive", [what_if_day])
    assert what_if_only.basis == "what-if" and (what_if_only.n, what_if_only.net) == (2, 45.0)


def test_the_before_side_was_read_on_another_basis_than_the_after_side():
    own_day, what_if_day = WINDOW[-3], WINDOW[-2]
    rows = [_drive_row(own_day, 10, pnl=-10.0, rid=1, signal="opening_drive", risk_allowed=True),
            _drive_row(what_if_day, 10, pnl=50.0, rid=2)]
    practice = rr.window_practice(rows, WINDOW)
    after = rr.window_money(practice, "opening_drive", [what_if_day])
    before = rr.window_money(practice, "opening_drive", [own_day], basis=after.basis)
    assert after.basis == "what-if" and before.basis == "what-if" and before.n == 0, "the before side takes the after side's basis"


def test_a_what_if_row_counted_as_a_macd_rsi_trade():
    """MACD/RSI has its own rows. A what-if row is not its trade (`WHAT_IF_COUNTS_FOR`)."""
    row = prediction(at=at(DAY, 10, 0), rid=1, signal="macd_rsi", risk_allowed=False, refusing_rule="R6", pnl=9.0)
    p = rr.window_practice([row], [DAY])[("macd_rsi", DAY)]
    assert p.what_if_n == 1 and not p.traded
    assert p.money.what_if_n == 0 and p.money.own_n == 0
    sample = rr.window_money({("macd_rsi", DAY): p}, "macd_rsi", [DAY])
    assert sample.basis == "none" and sample.n == 0


# ---------------------------------------------------------------------------------------------------- degraded and unknown
def test_a_row_inside_a_degraded_window_counted_in_the_money_sample():
    class Window:
        def covers(self, stamp):
            return True

    p = rr.window_practice([_drive_row(DAY, 10, pnl=-6.0, rid=1)], [DAY], [Window()])[("opening_drive", DAY)]
    assert p.money.what_if_n == 0 and p.excluded_rows == 1


def test_a_degraded_session_was_added_into_the_window_money():
    practice = {("opening_drive", d): rr.DayPractice("opening_drive", d, 0, 0, 0.0, 1, 0, -10.0,
                                                     money=rr.DayMoney("opening_drive", d, 0, 0, 0.0, 1, 0, -10.0))
                for d in WINDOW[-3:]}
    sample = rr.window_money(practice, "opening_drive", WINDOW[-3:], degraded_days={WINDOW[-2]})
    assert (sample.n, sample.net) == (2, -20.0) and sample.skipped == (WINDOW[-2],), "named, and not counted"
    assert "1 degraded session" in rr.money_text(sample)


def test_an_unknown_money_sample_was_read_as_a_sample_of_zero():
    """`DayPractice.money` is None when it was not computed (an older caller). Unknown is not zero."""
    practice = {("opening_drive", d): rr.DayPractice("opening_drive", d, 0, 0, 0.0, 2, 1, 5.0) for d in WINDOW[-3:]}
    sample = rr.window_money(practice, "opening_drive", WINDOW[-3:])
    assert sample.known is False and sample.basis == "unknown"
    assert "not computed" in rr.money_text(sample)
    assert rr.profit_lock(practice, "opening_drive", WINDOW).locked is False


# ---------------------------------------------------------------------------------------------------- what a figure says
def test_a_money_figure_said_nothing_about_fees_or_its_basis():
    """Every figure names its basis, says "before fees" (no modelled row holds a fee), carries n and the noise label, and says
    what was left out. Both bases are always shown (fix round 1, F-2): a figure that hides the other basis is not honest."""
    early = _early(_drive_row(WINDOW[-2], 10, pnl=50.0, rid=1))
    rows = [early, _drive_row(WINDOW[-2], 13, pnl=-20.0, rid=2, signal="opening_drive_arm_N0"),
            _drive_row(WINDOW[-1], 10, pnl=-30.0, rid=3), _drive_row(WINDOW[-1], 13, pnl=10.0, rid=4)]
    practice = rr.window_practice(rows, WINDOW)
    text = rr.money_text(rr.window_money(practice, "opening_drive", WINDOW))
    for words in ("what-if", "modelled", "before fees", "n=2 independent", "1 wins", "net -$20.00", "noisy",
                  "1 row(s) graded by the old rule left out", "1 experiment row(s)",
                  "own shadow trades: no independent trade"):
        assert words in text, (words, text)
    own = rr.window_practice([_drive_row(DAY, 10, pnl=-5.0, rid=1, signal="opening_drive", risk_allowed=True)], [DAY])
    both = rr.money_text(rr.window_money(own, "opening_drive", [DAY]))
    assert "own shadow trades: n=1" in both and "what-if windows (modelled): no independent trade" in both, both
    macd = rr.window_practice([prediction(at=at(DAY, 10, 0), rid=1, signal="macd_rsi", risk_allowed=True, pnl=-5.0, resolution="LOSS")],
                              [DAY])
    macd_text = rr.money_text(rr.window_money(macd, "macd_rsi", [DAY]))
    assert "own shadow" in macd_text and "before fees" in macd_text and "what-if" not in macd_text, "macd_rsi has no what-if basis"


def test_a_two_sided_noise_label_used_the_larger_side():
    assert rr.money_noise(3, 40) == "noisy", "the smaller n decides, as the tightening verdict always did"
    assert rr.money_noise(30, 40) == "less noisy"


def test_the_day_file_lost_the_money_label():
    """The day record prints the money of the look-back with its basis, "before fees", n and the noise label, and the lock."""
    rows = [_drive_row(WINDOW[-1], 10, pnl=-30.0, rid=1), _drive_row(WINDOW[-1], 13, pnl=10.0, rid=2)]
    practice = rr.window_practice(rows, WINDOW)
    lock = rr.profit_lock(practice, "opening_drive", WINDOW)
    today = practice[("opening_drive", DAY)]
    day = rec.StrategyDay("opening_drive", today, (), rr.NoStep("opening_drive", "keep"), None,
                          rec.default_window(practice, "opening_drive", WINDOW), lock, lock.sample)
    record = rec.DayRecord(day=DAY, generated_at=at(DAY, 17, 20), finality=rr.Finality(True, ()), quality_text="q",
                           sessions=tuple(WINDOW), strategies=(day,), ledger=(), verdicts={})
    md = rec.render_markdown(record)
    section = md[md.index("## 1b."):md.index("## 2.")]
    for words in ("what-if windows (modelled)", "n=2 independent", "net -$20.00 before fees", "noisy", "not in profit: no lock"):
        assert words in section, (words, section)
    assert "Profit lock: not in profit" in md[md.index("### `opening_drive`"):]
    assert "money" in rec.record_json(record)["strategies"][0]


def test_a_what_if_figure_was_counted_for_macd_rsi_by_the_window_sum():
    """`day_money` writes no what-if figure for `macd_rsi`, and `window_money` refuses one all the same (a second lock)."""
    money = rr.DayMoney("macd_rsi", DAY, 0, 0, 0.0, 3, 2, 9.0)
    practice = {("macd_rsi", DAY): rr.DayPractice("macd_rsi", DAY, 0, 0, 0.0, 3, 2, 9.0, money=money)}
    sample = rr.window_money(practice, "macd_rsi", [DAY])
    assert sample.basis == "none" and sample.n == 0
    assert rr.window_money(practice, "macd_rsi", [DAY], basis="what-if").n == 0
