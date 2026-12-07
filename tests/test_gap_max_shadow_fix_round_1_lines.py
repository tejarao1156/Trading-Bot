"""Fix round 1, the lines of section 5e that read a fill or the bot's log (7 Dec 2026). Tests first: each is named after the mistake it guards."""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.market_calendar import ET
from tests._gap_max_support import D7, at, gm

SPOT = "{d} {t} ET INFO    spot: stockanalysis ${p} (uncorroborated, one source)"


def _fill(**kw):
    rec = {"side": "BUY", "price": 8.10, "qty": 1, "spread_at_fill": 0.20, "touch_price": 8.10, "touch_gap_s": 1.0, "touch_source": "webull_chain", "limit_price": 8.15, "day": D7}
    rec.update(kw)
    return rec


# ================================================================================================================ 6: the fill line
def test_a_touch_far_from_the_fill_was_measured():
    """(b) A touch 40 seconds from the fill is not the touch of that fill: the fill is unknown, never a figure."""
    m = gm()
    near = m.fill_given_up(_fill(touch_gap_s=14.9))
    assert near["given_up_usd"] == pytest.approx(10.0)
    for far in (15.1, -40.0, 400.0):
        out = m.fill_given_up(_fill(touch_gap_s=far))
        assert out["given_up_usd"] is None and out["concession_usd"] is None and "touch" in out["why"]
    assert m.TOUCH_MAX_GAP_S == 15.0


def test_a_touch_with_no_recorded_distance_was_measured():
    out = gm().fill_given_up(_fill(touch_gap_s=None))
    assert out["given_up_usd"] is None and "distance" in out["why"]


def test_the_fill_line_said_half_the_spread_where_it_gives_up_against_the_mid():
    """(d) The words: against the mid, an estimate, and not a saving; never 'to the half spread'."""
    text = "\n".join(gm().fill_lines([_fill()], day=D7))
    assert "against the mid" in text and "half spread" not in text.lower()
    assert "decision book" in text and "estimate" in text.lower()


def test_the_fill_line_never_said_which_mid_it_used():
    """(c) One mid source, said: the touch (the recorded option book at the fill) less or plus half of ``spread_at_fill`` (the book the decision was priced from)."""
    text = "\n".join(gm().fill_lines([_fill()], day=D7))
    assert "touch" in text and "spread_at_fill" in text and "two books" in text


def test_the_fill_line_had_no_running_total_since_the_first_counted_day():
    """(e) The day's figure and the running total since Mon 7 Dec 2026, each with its own count."""
    m = gm()
    d8 = dt.date(2026, 12, 8)
    fills = [_fill(), _fill(day=d8, price=8.30, touch_price=8.30), _fill(day=d8, touch_gap_s=60.0)]
    text = "\n".join(m.fill_lines(fills, day=d8))
    assert "since Mon 07 Dec 2026" in text
    today = text.split("since Mon 07 Dec 2026")[0]
    assert "2 fill(s)" in today and "1 unknown" in today
    total = text.split("since Mon 07 Dec 2026")[1]
    assert "3 fill(s)" in total and "2 with a usable touch" in total and "$20.00" in total


def test_the_fill_line_of_a_day_with_no_fill_is_unknown_and_the_total_still_prints():
    m = gm()
    text = "\n".join(m.fill_lines([_fill()], day=dt.date(2026, 12, 8)))
    assert "No fill of a `long_term` lot is on record for this session" in text and "since Mon 07 Dec 2026" in text


def test_the_report_carries_the_day_and_the_total_of_the_fills():
    m = gm()
    d8 = dt.date(2026, 12, 8)
    rep = m.build_report({}, clean_days=set(), first_day=D7, version_start=D7, fills=[_fill(), _fill(day=d8)], day=d8)
    assert "since Mon 07 Dec 2026" in "\n".join(rep.lines)
    assert len(rep.json["fills"]) == 2 and all("given_up_usd" in f for f in rep.json["fills"])


# ================================================================================================================ 7: the log reaches the pre-market
def _log(tmp_path, *, quote: bool = True, filler_mb: float = 6.0, start_hour: int = 8) -> object:
    """A log with the pre-market, then a long trading day of filler lines, then the evening."""
    p = tmp_path / "tbot.err.log"
    filler = "x" * 120
    with p.open("w") as fh:
        fh.write(f"2026-12-07 0{start_hour}:00:00 ET INFO    boot\n")
        if quote:
            fh.write(SPOT.format(d="2026-12-07", t="09:29:30", p="361.25") + "\n")
        n = int(filler_mb * 1e6 / (len(filler) + 40))
        for i in range(n):
            fh.write(f"2026-12-07 {10 + (i * 6) // n:02d}:{(i * 7) % 60:02d}:00 ET INFO    {filler}\n")
        fh.write("2026-12-07 16:30:00 ET INFO    evening\n")
    return p


def test_the_log_tail_missed_the_premarket_quote_on_a_trading_evening(tmp_path):
    """The 09:29 quote sits 6 MB before the end of the log: a 4 MB tail never reached it. Reading by time does."""
    m = gm()
    p = _log(tmp_path)
    read = m.read_log_since(p, since=at("09:20"))
    assert read.coverage == "reaches"
    move = m.overnight_move(m.parse_spot_lines(read.text), prev_close_at=at("16:00", dt.date(2026, 12, 4)), prev_close=355.0, until=at("09:30"), coverage=read.coverage)
    assert move.pct == pytest.approx(100 * (361.25 / 355.0 - 1))


def test_a_log_that_starts_after_the_window_is_said_to_be_cut(tmp_path):
    m = gm()
    p = tmp_path / "tbot.err.log"
    p.write_text("2026-12-07 12:00:00 ET INFO    later\n" * 5)
    read = m.read_log_since(p, since=at("09:20"))
    assert read.coverage == "cut"
    move = m.overnight_move([], prev_close_at=at("16:00", dt.date(2026, 12, 4)), prev_close=355.0, until=at("09:30"), coverage=read.coverage)
    assert move.pct is None and "does not reach" in move.why and "20:00" not in move.why


def test_an_unreadable_log_is_not_the_night_gap(tmp_path):
    m = gm()
    read = m.read_log_since(tmp_path / "missing.log", since=at("09:20"))
    assert read.coverage == "unreadable" and read.text == ""
    move = m.overnight_move([], prev_close_at=at("16:00", dt.date(2026, 12, 4)), prev_close=355.0, until=at("09:30"), coverage=read.coverage)
    assert move.pct is None and "could not be read" in move.why and "20:00" not in move.why


def test_a_log_that_reaches_the_open_and_holds_no_quote_names_the_true_cause(tmp_path):
    """The log was read back to 09:20 and holds no ``spot:`` line: the cause is 'no line in the log', and the night gap of 20:00 to 04:00 is NOT the reason at 09:30."""
    m = gm()
    p = _log(tmp_path, quote=False, filler_mb=0.5)
    read = m.read_log_since(p, since=at("09:20"))
    assert read.coverage == "reaches"
    move = m.overnight_move(m.parse_spot_lines(read.text), prev_close_at=at("16:00", dt.date(2026, 12, 4)), prev_close=355.0, until=at("09:30"), coverage=read.coverage)
    assert move.pct is None and "no `spot:` line" in move.why and "20:00" not in move.why


def test_the_night_gap_is_said_only_for_a_night_moment(tmp_path):
    m = gm()
    move = m.overnight_move([], prev_close_at=at("16:00", dt.date(2026, 12, 4)), prev_close=355.0, until=at("03:00"), coverage="reaches")
    assert move.pct is None and "20:00" in move.why and "04:00" in move.why


def test_the_log_reader_reads_only_and_never_past_its_cap(tmp_path):
    m = gm()
    p = tmp_path / "tbot.err.log"
    p.write_text(("2026-12-07 12:00:00 ET INFO    " + "y" * 200 + "\n") * 3000)
    before = p.read_bytes()
    read = m.read_log_since(p, since=at("09:20"), max_bytes=100_000)
    assert read.coverage == "cut" and len(read.text) <= 100_000 + 1024
    assert p.read_bytes() == before
