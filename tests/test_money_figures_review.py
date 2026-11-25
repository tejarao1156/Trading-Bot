"""MONEY-FIGURES step 4 (plan row 30, INV-11): the end-of-day review printed a net with a count and a noise word and no standard
error. Its stream table, the paper line and the break-even lines now carry the mean and the SE (or why a day has none: the windows
and lots of ONE day are one session), and the lines over several days carry the one-sided 95% t bound and the session-clustered
figures. The words come from ``tbot.research.pnl_summary``: one arithmetic for the page, the review and the day file."""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tbot.research import pnl_summary as ps
from tbot.storage.roundtrips import RoundTrip
from tests.eod_review_fixture import (
    AFTER_CLOSE,
    DAY,
    OPEN,
    add_prediction,
    make_ledger,
    prediction,
    seed,
)


def _stream(pnls):
    rows = [prediction(at=OPEN + dt.timedelta(hours=2 * i), signal="opening_drive", risk_allowed=False, refusing_rule="R7",
                       occ=f"TSLA2612{4 + i:02d}C00400000", pnl=p, resolution="WIN" if p > 0 else "LOSS", rid=i + 1)
            for i, p in enumerate(pnls)]
    return er.stream_stats("opening_drive", "what_if", "opening_drive (refused by a risk rule)", rows)


def test_a_stream_net_was_printed_without_its_se_or_the_reason():
    s = _stream([30.0, -20.0, 10.0])
    assert s.summary is not None and s.summary.n == 3 and s.summary.total == pytest.approx(20.0)
    assert s.summary.se is None and "one session" in (s.summary.se_why or "")
    assert er._se_cell(s.summary) == "mean $6.67 a window, SE n/a: one session", "the SE stands with the mean it belongs to"
    assert s.independent_se is None and s.independent_lower is None, "a day's stream is one session: no SE, no bound"
    assert er._se_cell(None) == "SE not computed" and er._se_cell(_stream([]).summary) == "no window"


def test_the_stream_table_carried_the_se_beside_the_net(tmp_path):
    def put(conn):
        for i, p in enumerate([30.0, -20.0, 10.0]):
            add_prediction(conn, at=OPEN + dt.timedelta(hours=2 * i), signal="opening_drive", refusing_rule="R7",
                           risk_allowed=False, occ=f"TSLA2612{4 + i:02d}C00400000", right="C",
                           resolve=("WIN" if p > 0 else "LOSS", p))

    ro = er.open_readonly(seed(make_ledger(tmp_path / "t.sqlite3"), put))
    try:
        snaps = [OPEN + dt.timedelta(minutes=i, seconds=5) for i in range(390)]
        review = er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=snaps, bar_set=None)
    finally:
        ro.close()
    md = er.render_markdown(review)
    line = next(x for x in md.splitlines() if x.startswith("| opening_drive | what_if |"))
    assert "$20.00 (mean $6.67 a window, SE n/a: one session)" in line, line


def test_the_paper_line_printed_a_net_with_no_se():
    closed = [{"strategy": "long_term", "occ_symbol": f"TSLA261218P00{300 + i}000", "net": net, "status": "complete",
               "opened_at": dt.datetime(2026, 11, 18, 10 + i, 0, tzinfo=ET).isoformat(),
               "closed_at": dt.datetime(2026, 11, 18, 10 + i, 30, tzinfo=ET).isoformat()}
              for i, net in enumerate((40.0, -10.0, 25.0))]
    text = er.paper_lines(closed, None)[0]
    assert "net $55.00 after fees for the lots" in text, text
    assert "mean +$18.33 a lot" in text and "SE n/a (one session" in text, text
    assert "needs your word" in text and "names no setting" in text, "the paper line's own sentences were reworded"
    assert "SE" not in er.paper_lines([], None)[0], "a day with no lot has no net to give an SE"


def _lot(day: dt.date, hour: int, net: float, n: int) -> RoundTrip:
    opened = dt.datetime.combine(day, dt.time(hour, 0), tzinfo=ET)
    return RoundTrip(occ_symbol=f"TSLA261218P00{300 + n}000", quantity=1, entry_price=5.0, exit_price=5.0 + net / 100.0,
                     entry_fees=0.0, exit_fees=0.0, opened_at=opened, closed_at=opened + dt.timedelta(minutes=30),
                     why_bought={"strategy": "long_term"}, why_sold={"reason": "long_term_target"},
                     entry_venue="webull", exit_venue="webull")


def test_the_break_even_lines_printed_lots_with_no_se_or_bound():
    d0, d1, d2 = DAY, DAY - dt.timedelta(days=1), DAY - dt.timedelta(days=2)
    trips = [_lot(d0, 10, 100.0, 1), _lot(d0, 11, -40.0, 2),
             _lot(d1, 10, 60.0, 3), _lot(d1, 11, -30.0, 4), _lot(d2, 10, 10.0, 5), _lot(d2, 11, -20.0, 6)]
    text = "\n".join(er.break_even_lines(trips, DAY))
    today = next(x for x in text.splitlines() if "Today" in x)
    others = next(x for x in text.splitlines() if "Every other day" in x)
    assert "mean +$30.00 a lot" in today and "SE n/a (one session" in today, today
    want = ps.summarize([60.0, -30.0, 10.0, -20.0], session_keys=[d1, d1, d2, d2])
    assert f"SE {ps.usd(want.se)}" in others and f"lower bound {ps.usd(want.lower, signed=True)}" in others, others
    assert "one-sided 95%, t, 3 df" in others, others
    assert "by session: SE" in others, others
    assert "break-even win rate" in today and "not a forecast" in today, "the old words of the line were changed"
