"""S-C4 (rule review of 20 Nov 2026; B-shadow C4): the drive's what-if windows fell with the size of the move at the
fire (under 1%: 12 windows, 1 win; 1% and over: 27 windows, 11 wins, over 12 to 20 Nov) and the review's one-step
tuning rule cannot see a gradient. The review prints a table of the drive's graded what-if rows by size of move at the
fire (``shadow_decision_features.od_move``) and side, with raw and independent counts and a noise label, for the day
and over every graded row through the day. It is evidence for a record and never a tuning sample: five buckets are a
forking path, the days are one regime, and no line of the review's tuning rule reads it."""
from __future__ import annotations

import datetime as dt

from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tbot.storage.shadow import CONFIDENCE_REFUSAL_SIGNAL
from tests.eod_review_fixture import AFTER_CLOSE, DAY, OPEN, add_prediction, make_ledger, seed


def _at(minutes: float) -> dt.datetime:
    return OPEN + dt.timedelta(minutes=minutes)


def _feature(conn, *, at: dt.datetime, occ: str, move: float | None, signal: str = CONFIDENCE_REFUSAL_SIGNAL,
             day: dt.date = DAY) -> None:
    conn.execute(
        "INSERT INTO shadow_decision_features (cycle_at, occ_symbol, signal, market_date, od_move, recorded_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (at.astimezone(dt.UTC).isoformat(), occ, signal, day.isoformat(), move, at.astimezone(dt.UTC).isoformat()))


def _row(conn, n: int, *, move: float | None, right: str, result: str, pnl: float, hold_h: float = 0.1):
    at = _at(30 * n)
    occ = f"TSLA261218{right}00{300 + n}000"
    add_prediction(conn, at=at, signal=CONFIDENCE_REFUSAL_SIGNAL, refusing_rule="CONFIDENCE_BELOW_THRESHOLD",
                   right=right, occ=occ, hold_h=hold_h, resolve=(result, pnl))
    _feature(conn, at=at, occ=occ, move=move)


def _review(tmp_path, fill):
    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), fill)
    ro = er.open_readonly(ledger)
    try:
        snaps = [OPEN + dt.timedelta(minutes=i, seconds=5) for i in range(390)]
        return er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=snaps, bar_set=None)
    finally:
        ro.close()


def test_the_review_hid_the_what_if_gradient_by_move_and_side(tmp_path):
    def fill(conn):
        for n, (move, right, result, pnl) in enumerate((
                (-0.003, "P", "LOSS", -10.0), (-0.004, "P", "LOSS", -20.0),            # under 0.5%
                (0.007, "C", "LOSS", -30.0),                                            # 0.5% to 1%
                (-0.015, "P", "WIN", 40.0), (-0.018, "P", "WIN", 50.0), (0.012, "C", "LOSS", -5.0),   # 1% to 2%
                (-0.045, "P", "WIN", 100.0),                                            # 3% or more
                (None, "P", "WIN", 7.0))):                                              # no recorded move
            _row(conn, n, move=move, right=right, result=result, pnl=pnl)
    review = _review(tmp_path, fill)
    text = "\n".join(review.gradient)
    assert "evidence, never a tuning sample" in text and "forking path" in text, text
    today = text.split("Through")[0]
    assert "under 0.5%: 2 rows (0 W / 2 L), raw net -$30.00, 2 independent windows (0 wins), independent net -$30.00" in today, today
    assert "0.5% to 1%: 1 row (0 W / 1 L)" in today and "1% to 2%: 3 rows (2 W / 1 L), raw net $85.00" in today, today
    assert "3% or more: 1 row (1 W / 0 L)" in today and "2% to 3%" not in today, today
    assert "calls 1 row" in today and "puts 2 rows" in today, today
    assert "1 row(s) with no recorded move" in today, today
    assert "noisy" in today
    assert "What-if gradient" in er.render_markdown(review)


def test_the_review_hid_the_calls_column_inside_one_bucket(tmp_path):
    """S-C4, the side split (verifier note 1 of G3): the test above asserted "calls 1 row" and "puts 2 rows" over the
    whole table, so a build that put the puts in the calls column still passed (any bucket could satisfy either
    substring). Each bucket's line says its own calls and puts, and each is read inside that line."""
    def fill(conn):
        for n, (move, right) in enumerate(((-0.003, "P"), (-0.004, "P"),                 # under 0.5%: 2 puts
                                           (0.007, "C"),                                  # 0.5% to 1%: 1 call
                                           (-0.015, "P"), (-0.018, "P"), (0.012, "C"),    # 1% to 2%: 1 call, 2 puts
                                           (-0.045, "P"))):                               # 3% or more: 1 put
            _row(conn, n, move=move, right=right, result="LOSS", pnl=-10.0)
    today = "\n".join(_review(tmp_path, fill).gradient).split("Through")[0]
    line = {name: next(ln for ln in today.splitlines() if ln.startswith(f"  - {name}:")) for name in
            ("under 0.5%", "0.5% to 1%", "1% to 2%", "3% or more")}
    assert "calls 0 rows (0 window(s)), puts 2 rows (2 window(s))" in line["under 0.5%"], line
    assert "calls 1 row (1 window(s)), puts 0 rows (0 window(s))" in line["0.5% to 1%"], line
    assert "calls 1 row (1 window(s)), puts 2 rows (2 window(s))" in line["1% to 2%"], line
    assert "calls 0 rows (0 window(s)), puts 1 row (1 window(s))" in line["3% or more"], line


def test_overlapping_rows_in_one_bucket_were_counted_as_separate_windows(tmp_path):
    def fill(conn):
        # three rows in the 1% to 2% bucket whose one-hour holds all overlap: ONE independent window
        for n in range(3):
            at = _at(n)
            occ = f"TSLA261218P00{300 + n}000"
            add_prediction(conn, at=at, signal=CONFIDENCE_REFUSAL_SIGNAL, refusing_rule="CONFIDENCE_BELOW_THRESHOLD",
                           occ=occ, hold_h=1.0, resolve=("WIN", 10.0))
            _feature(conn, at=at, occ=occ, move=-0.015)
    text = "\n".join(_review(tmp_path, fill).gradient)
    assert "1% to 2%: 3 rows (3 W / 0 L), raw net $30.00, 1 independent window (1 win), independent net $10.00" in text, text


def test_the_gradient_said_unread_when_the_features_could_not_be_read(tmp_path):
    def fill(conn):
        conn.execute("DROP TABLE shadow_decision_features")
    review = _review(tmp_path, fill)
    text = "\n".join(review.gradient)
    assert "could not be read" in text and "under 0.5%" not in text, text


def test_a_day_with_no_graded_drive_what_if_said_so(tmp_path):
    text = "\n".join(_review(tmp_path, lambda conn: None).gradient)
    assert "no graded drive what-if row" in text, text


def test_a_move_on_a_bucket_edge_went_to_the_larger_bucket_and_a_sign_was_ignored():
    assert er.move_bucket(0.005) == "0.5% to 1%" and er.move_bucket(-0.005) == "0.5% to 1%"
    assert er.move_bucket(0.00499) == "under 0.5%" and er.move_bucket(0.03) == "3% or more"
    assert er.move_bucket(float("nan")) is None and er.move_bucket(None) is None and er.move_bucket(True) is None


def test_the_gradient_never_reached_a_tuning_line(tmp_path):
    def fill(conn):
        for n in range(4):
            _row(conn, n, move=-0.003, right="P", result="LOSS", pnl=-10.0)
    before = _review(tmp_path, fill)
    assert all("gradient" not in h.line() and "bucket" not in h.line() for h in before.hypotheses)
    assert ET.key == "America/New_York"
