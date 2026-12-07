"""The context of a practice lot: yesterday's close, the overnight move, the bot's own log of the quote (7 Dec 2026). Tests first.

The overnight move is read from the bot's own log of the second price, which is asked only from 04:00 to 20:00 ET. Outside it the figure is unknown with a reason, never zero.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.market_calendar import ET
from tests._gap_max_support import at, gm

LINE = "2026-12-07 04:05:10 ET INFO    spot: stockanalysis $361.25 (uncorroborated, one source)"


def test_the_log_line_of_the_second_price_is_read_with_its_own_stamp():
    spots = gm().parse_spot_lines(LINE + "\nnoise\n2026-12-07 09:31:00 ET INFO    spot: stockanalysis $362.10 (agree to $0.05)\n")
    assert [(s.at, s.price) for s in spots] == [(dt.datetime(2026, 12, 7, 4, 5, 10, tzinfo=ET), 361.25), (dt.datetime(2026, 12, 7, 9, 31, tzinfo=ET), 362.10)]


def test_a_line_in_the_wrong_format_is_skipped_and_never_a_price():
    assert gm().parse_spot_lines("2026-12-07 04:05:10 ET INFO    spot: no live spot from any source\nspot: $5\n") == []


def test_the_reader_matches_the_producers_own_text():
    """A producer's text is the reader's contract: the line the bot writes (``RotatingSpot.describe``) is read by the reader."""
    import inspect

    from tbot.data.spot import RotatingSpot

    src = inspect.getsource(RotatingSpot)
    assert "uncorroborated" in src or "agree" in src
    for text in ("uncorroborated, one source", "agree to $0.10"):
        assert gm().parse_spot_lines(f"2026-12-07 10:00:00 ET INFO    spot: stockanalysis $360.00 ({text})")


def test_the_overnight_move_between_20_00_and_04_00_is_null_with_a_reason_never_zero():
    m = gm()
    spots = m.parse_spot_lines(LINE)
    # a close at 16:00 the day before and a first quote at 04:05: the bot asked nothing from 20:00 to 04:00
    move = m.overnight_move(spots, prev_close_at=at("16:00", dt.date(2026, 12, 4)), prev_close=355.0, until=at("09:30"))
    assert move.pct is None and "20:00" in move.why and "04:00" in move.why
    assert m.overnight_move([], prev_close_at=at("16:00", dt.date(2026, 12, 4)), prev_close=355.0, until=at("09:30")).pct is None


def test_a_move_with_a_quote_close_to_the_open_is_a_percent_of_the_previous_close():
    m = gm()
    spots = m.parse_spot_lines("2026-12-07 09:29:30 ET INFO    spot: stockanalysis $361.25 (uncorroborated, one source)")
    move = m.overnight_move(spots, prev_close_at=at("16:00", dt.date(2026, 12, 4)), prev_close=355.0, until=at("09:30"))
    assert move.pct == pytest.approx(100 * (361.25 / 355.0 - 1))
    assert move.why is None


def test_a_missing_previous_close_is_unknown():
    assert gm().overnight_move(gm().parse_spot_lines(LINE), prev_close_at=None, prev_close=None, until=at("09:30")).pct is None


def test_the_log_tail_reader_reads_only_the_tail_and_never_the_live_folder(tmp_path):
    p = tmp_path / "tbot.err.log"
    p.write_text("x\n" * 100000 + LINE + "\n")
    assert gm().read_log_tail(p, max_bytes=4096).endswith(LINE + "\n")
    assert gm().read_log_tail(tmp_path / "missing.log", max_bytes=4096) == ""
