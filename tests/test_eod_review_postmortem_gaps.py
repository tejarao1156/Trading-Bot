"""RD20-2 (rule review of 20 Nov 2026, gap G16): 3 of 15 same-day lots had no cost breakdown (post-mortem
``unavailable``: the nearest earlier quote was 133, 137 and 182 s before the fill, over the 120 s ceiling, while R9
admits 300 s), and the review counted them as complete. The review lists every ``unavailable`` and ``partial``
post-mortem of the day with the reason the post-mortem stored, and counts the three statuses. The net of such a lot is
still right (it comes from the fills); what is missing is the move, decay and spread split. Whether to widen the
ceiling and label those lots "wide" is a decision for the operator and is not built."""
from __future__ import annotations

import datetime as dt
import json

from tbot.research import eod_review as er
from tests.eod_review_fixture import AFTER_CLOSE, DAY, OPEN, make_ledger, seed


def _postmortem(conn, *, n: int, status: str, why: list[str] | None, net: float, entry_gap: float | None = None,
                exit_gap: float | None = None, strategy: str | None = "long_term") -> None:
    opened = OPEN + dt.timedelta(minutes=30 * n)
    closed = opened + dt.timedelta(minutes=20)
    conn.execute(
        "INSERT INTO trade_postmortem (trip_key, method_version, entry_order_id, exit_order_id, occ_symbol, quantity, "
        "venue, strategy, market_date, opened_at, closed_at, status, why, entry_gap_s, exit_gap_s, net, computed_at) "
        "VALUES (?, 'pm1', ?, ?, ?, 1, 'webull', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (f"e{n}>x{n}#0", f"e{n}", f"x{n}", f"TSLA261218P00{300 + n}000", strategy, DAY.isoformat(),
         opened.astimezone(dt.UTC).isoformat(), closed.astimezone(dt.UTC).isoformat(), status,
         None if why is None else json.dumps(why), entry_gap, exit_gap, net, closed.astimezone(dt.UTC).isoformat()))


def _review(tmp_path, fill):
    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), fill)
    ro = er.open_readonly(ledger)
    try:
        snaps = [OPEN + dt.timedelta(minutes=i, seconds=5) for i in range(390)]
        return er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=snaps, bar_set=None)
    finally:
        ro.close()


def test_a_lot_with_a_stale_entry_quote_vanished_from_the_cost_breakdown(tmp_path):
    def fill(conn):
        _postmortem(conn, n=1, status="complete", why=None, net=134.87, entry_gap=9.0, exit_gap=12.0)
        _postmortem(conn, n=2, status="unavailable", why=["REASON-A: entry quote far before the fill"], net=49.87,
                    entry_gap=182.0, exit_gap=14.0)
        _postmortem(conn, n=3, status="partial", why=["REASON-B: iv missing at an end", "REASON-C: hold too long"],
                    net=-12.5, entry_gap=30.0, exit_gap=20.0)
        _postmortem(conn, n=4, status="complete", why=[], net=89.87, entry_gap=5.0, exit_gap=6.0)
    review = _review(tmp_path, fill)
    lines = er.postmortem_gap_lines(review.paper_closed)
    text = "\n".join(lines)
    assert "4 closed lot(s)" in text and "2 complete" in text and "1 partial" in text and "1 unavailable" in text, text
    assert "REASON-A: entry quote far before the fill" in text and "REASON-B" in text and "REASON-C" in text, text
    assert "entry quote 182 s before the fill" in text and "net $49.87" in text and "net -$12.50" in text, text
    assert "TSLA261218P00302000" in text and "TSLA261218P00301000" not in text, "a complete lot was listed as a gap"
    assert "still right" in text and "from the fills" in text, text
    assert "does not widen" in text or "not widened" in text, "the 120 s ceiling is the operator's decision"
    # the same lines reached the report
    assert "REASON-A" in er.render_markdown(review)


def test_a_day_of_complete_post_mortems_listed_no_gap(tmp_path):
    def fill(conn):
        _postmortem(conn, n=1, status="complete", why=None, net=10.0, entry_gap=9.0, exit_gap=12.0)
    review = _review(tmp_path, fill)
    text = "\n".join(er.postmortem_gap_lines(review.paper_closed))
    assert "1 closed lot(s)" in text and "1 complete" in text and "no unavailable or partial" in text, text


def test_an_unreadable_postmortem_table_said_unread_not_complete(tmp_path):
    text = "\n".join(er.postmortem_gap_lines([], unreadable=True))
    assert "could not be read" in text and "0 complete" not in text and "1 complete" not in text
    assert "no closed lot" in "\n".join(er.postmortem_gap_lines([]))


def test_a_malformed_why_was_shown_as_it_came(tmp_path):
    rows = [{"strategy": "long_term", "occ_symbol": "TSLA261218P00300000", "status": "unavailable", "net": 1.0,
             "why": "not json at all", "entry_gap_s": None, "exit_gap_s": None,
             "opened_at": None, "closed_at": None}]
    text = "\n".join(er.postmortem_gap_lines(rows))
    assert "not json at all" in text and "gap not recorded" in text, text
    none = [{**rows[0], "why": None}]
    assert "no reason stored" in "\n".join(er.postmortem_gap_lines(none))
