"""RD20-1 (rule review of 20 Nov 2026, gap G15): paper lots were called "independent" when their hold windows
overlapped. ``trades_view._paper_block`` set ``independent_n = len(real)`` and the review repeated it ("8
independent trades" on 20 Nov; the repository's window rule gives fewer). A paper lot is independent only when its
hold window does not overlap the previous kept lot's (``tbot.learning.shadow.independent_rows``, the rule every
shadow stream already uses). The page and the review show ``lots`` and ``independent windows`` side by side and
keep the floor word: "insufficient" under 30.

Which readers see a changed value: ``independent_n``, ``independent_wins``, ``independent_losses``,
``independent_net`` and ``verdict`` of a paper block now count WINDOWS; the real totals are the new ``lots``,
``lots_wins``, ``lots_losses`` and ``lots_net``. No learner reads these counts."""
from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from tbot.learning.shadow import independent_rows, independent_windows
from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tbot.storage.db import connect, migrate
from tbot.web import trades_view
from tests.all_trades_support import CLOSE, find, read_only, trip

DAY = "2026-11-18"
CFG = {"shadow_confidence_refusal_max_rows_per_day": 100,
       "shadow_rich_lifted_max_rows_per_day": 600, "shadow_arms_max_rows_per_day": 6,
       "macd_rsi_first_signal_min": 5.0, "macd_rsi_last_signal_min": 330.0}


def _at(h: int, m: int, s: int = 0) -> dt.datetime:
    return dt.datetime(2026, 11, 18, h, m, s, tzinfo=ET)


def _lot(opened: dt.datetime, closed: dt.datetime, *, exit_: float = 5.20, occ: str = "TSLA261120C00400000"):
    return dataclasses.replace(trip(closed=closed, exit_=exit_, occ_symbol=occ), opened_at=opened)


# A day shaped like 20 Nov: eight lots, some held at the same time.
#   A 09:51-10:24   B 10:24:48-11:43 (starts 1 s before A ends)   C 11:29-12:03   D 12:03-13:47
#   E 13:57-14:35   F 14:03-14:41   G 14:46-15:36   H 14:40-15:40
DAY_LOTS = {
    "A": (_at(9, 51), _at(10, 24, 49)), "B": (_at(10, 24, 48), _at(11, 43)),
    "C": (_at(11, 29), _at(12, 3, 4)), "D": (_at(12, 3, 2), _at(13, 47)),
    "E": (_at(13, 57), _at(14, 35)), "F": (_at(14, 3), _at(14, 41)),
    "G": (_at(14, 46), _at(15, 36)), "H": (_at(14, 40), _at(15, 40)),
}


def _trips(names: str = "ABCDEFGH"):
    return [_lot(*DAY_LOTS[n], occ=f"TSLA261218P00{300 + i * 5}000") for i, n in enumerate(names)]


@pytest.fixture()
def ledger_path(tmp_path):
    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.close()
    return path


def _paper(path, trips):
    ro = read_only(path)
    try:
        out = trades_view.build(ro, trips, now=CLOSE, days=1, stale_cycles=3, config=CFG)
    finally:
        ro.close()
    return find(out, DAY, "long_term", "paper")


def test_overlapping_paper_lots_were_called_independent(ledger_path):
    trips = _trips()
    block = _paper(ledger_path, trips)
    c = block["counts"]
    # the repository's own rule, applied by hand to the table above: greedy by end time keeps A, C, E, G
    expected = independent_rows([_Window(o, c_) for o, c_ in DAY_LOTS.values()])
    assert len(expected) == 4
    assert c["lots"] == 8 and c["rows"] == 8 and c["graded"] == 8
    assert c["independent_n"] == 4, "8 lots are not 8 independent trades"
    assert c["independent_n"] == len(expected)
    assert c["independent_wins"] == 4 and c["independent_losses"] == 0
    assert c["lots_wins"] == 8 and c["lots_losses"] == 0
    # the money is every lot; the sample is the windows
    per_lot = round(trips[0].net, 2)
    assert c["lots_net"] == pytest.approx(per_lot * 8, abs=0.02)
    assert c["independent_net"] == pytest.approx(per_lot * 4, abs=0.02)
    # the floor word is judged on windows, not lots
    assert c["verdict"] == "insufficient" and c["win_rate"] is None and c["floor"] == 30
    flags = {r["contract"]: r["independent"] for r in block["rows"]}
    assert sum(flags.values()) == 4 and len(flags) == 8


@dataclasses.dataclass(frozen=True)
class _Window:
    cycle_at: dt.datetime
    resolve_after: dt.datetime


def test_the_independent_windows_helper_is_the_repositorys_rule():
    items = list(DAY_LOTS.items())
    kept = independent_windows(items, opened=lambda kv: kv[1][0], closed=lambda kv: kv[1][1])
    assert [name for name, _ in kept] == ["A", "C", "E", "G"]
    assert independent_windows([], opened=lambda x: x, closed=lambda x: x) == []
    # a window with no usable stamp is left out of the kept set (never read as a zero-length window)
    naive = dt.datetime(2026, 11, 18, 9, 0)
    odd = [("N", (naive, naive + dt.timedelta(hours=1))), *items]
    assert "N" not in [n for n, _ in independent_windows(odd, opened=lambda kv: kv[1][0],
                                                         closed=lambda kv: kv[1][1])]


def test_a_lot_with_a_loss_inside_an_overlap_kept_the_wrong_net(ledger_path):
    """Windows keep the lot that ENDS first (the rule's sweep); the lots' own net is unchanged."""
    trips = [_lot(_at(10, 0), _at(11, 0), exit_=4.00, occ="TSLA261218P00300000"),      # a loss, ends 11:00
             _lot(_at(10, 30), _at(11, 30), exit_=6.00, occ="TSLA261218P00305000")]    # a win, overlaps it
    c = _paper(ledger_path, trips)["counts"]
    assert c["lots"] == 2 and c["independent_n"] == 1
    assert c["independent_wins"] == 0 and c["independent_losses"] == 1
    assert c["lots_wins"] == 1 and c["lots_losses"] == 1
    assert c["lots_net"] == pytest.approx(trips[0].net + trips[1].net, abs=0.01)
    assert c["independent_net"] == pytest.approx(trips[0].net, abs=0.01)


def test_thirty_lots_in_one_window_were_called_a_measured_win_rate(ledger_path):
    """Thirty lots held at once are one observation, not thirty: the floor word stays."""
    trips = [_lot(_at(10, 0), _at(15, 0), occ=f"TSLA261218P00{300 + i}000") for i in range(30)]
    c = _paper(ledger_path, trips)["counts"]
    assert c["lots"] == 30 and c["independent_n"] == 1
    assert c["verdict"] == "insufficient" and c["win_rate"] is None


def test_thirty_separate_windows_do_get_a_measured_win_rate(ledger_path):
    base = _at(9, 31)
    trips = [_lot(base + dt.timedelta(minutes=10 * i), base + dt.timedelta(minutes=10 * i + 5),
                  exit_=5.20 if i % 3 else 4.00, occ=f"TSLA261218P00{300 + i}000") for i in range(30)]
    c = _paper(ledger_path, trips)["counts"]
    assert c["lots"] == 30 and c["independent_n"] == 30
    assert c["verdict"] == "measured" and c["win_rate"] == pytest.approx(20 / 30, abs=1e-3)


def test_an_empty_paper_day_served_no_lots_and_no_net(ledger_path):
    c = _paper(ledger_path, [])["counts"]
    assert c["lots"] == 0 and c["independent_n"] == 0 and c["independent_net"] is None
    assert c["lots_net"] is None and c["verdict"] == "insufficient"


# ---------------------------------------------------------------------------- the review


def _postmortem(opened: dt.datetime, closed: dt.datetime, net: float, status: str = "complete") -> dict:
    return {"strategy": "long_term", "occ_symbol": "TSLA261218P00300000", "quantity": 1,
            "opened_at": opened.astimezone(dt.UTC).isoformat(), "closed_at": closed.astimezone(dt.UTC).isoformat(),
            "net": net, "status": status, "venue": "webull"}


def test_the_review_paper_line_called_overlapping_lots_independent():
    rows = [_postmortem(*DAY_LOTS[n], net=100.0) for n in "ABCDEFGH"]
    (line,) = er.paper_lines(rows, None)
    assert "8 closed lots" in line and "4 independent windows" in line, line
    assert "insufficient" in line and "$800.00 after fees" in line, line
    assert "$400.00" in line, "the windows' own net sits beside the lots' net"
    assert "8 independent" not in line


def test_the_review_paper_line_kept_the_old_wording_when_no_window_could_be_read():
    rows = [{"strategy": "long_term", "occ_symbol": "X", "opened_at": None, "closed_at": None, "net": 5.0,
             "status": "unavailable", "venue": "webull"}]
    (line,) = er.paper_lines(rows, None)
    assert "1 closed lot" in line and "no independent window could be read" in line, line


def test_a_trades_by_kind_paper_line_showed_lots_as_independent_trades():
    payload = {"days": [{"strategies": [{"name": "long_term", "kinds": {"paper": {
        "ok": True, "counts": {"rows": 8, "lots": 8, "contracts": 8, "independent_n": 4, "independent_wins": 4,
                               "independent_losses": 0, "independent_net": 400.0, "lots_wins": 8, "lots_losses": 0,
                               "lots_net": 800.0, "verdict": "insufficient", "unknown": 0, "open": 0,
                               "excluded_degraded": 0}, "rows": []}}}]}]}
    text = "\n".join(er.render_trades_by_kind(payload))
    assert "long_term / paper: 8 lots, 4 independent windows" in text, text
    assert "lots $800.00 after fees" in text and "windows $400.00" in text and "(insufficient)" in text
    assert "8 independent" not in text


def test_an_older_payload_without_lots_still_renders():
    payload = {"days": [{"strategies": [{"name": "long_term", "kinds": {"paper": {
        "ok": True, "counts": {"rows": 2, "contracts": 2, "independent_n": 2, "independent_wins": 1,
                               "independent_net": -250.13, "verdict": "insufficient", "unknown": 0, "open": 0,
                               "excluded_degraded": 0}, "rows": []}}}]}]}
    text = "\n".join(er.render_trades_by_kind(payload))
    assert "long_term / paper: 2 rows" in text and "net -$250.13" in text


def test_the_report_said_lots_and_windows_in_its_paper_section(tmp_path):
    from tests.eod_review_fixture import AFTER_CLOSE, make_ledger, seed

    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), lambda conn: None)
    ro = er.open_readonly(ledger)
    try:
        review = er.build_review(ro, dt.date(2026, 11, 18), now=AFTER_CLOSE,
                                 snapshot_times=[_at(9, 30) + dt.timedelta(minutes=i, seconds=5) for i in range(390)],
                                 bar_set=None)
    finally:
        ro.close()
    review = dataclasses.replace(review, paper_closed=[_postmortem(*DAY_LOTS[n], net=100.0) for n in "ABCDEFGH"])
    text = er.render_markdown(review)
    assert "8 closed lots and 4 independent hold windows (insufficient;" in text, text
    assert "8 independent" not in text


def test_the_win_rate_of_thirty_windows_was_the_win_rate_of_sixty_lots(ledger_path):
    """Sixty lots in thirty windows, each window holding a winner (that ends first, so the sweep keeps it) and an
    overlapping loser: the windows win 30 of 30, the lots 30 of 60. The floor, the verdict and the win rate are the
    windows'. With 30 lots in 30 windows (the other test) the two rates agree, so a lots-based rate passed (review
    finding V6)."""
    base = _at(9, 31)
    trips = []
    for i in range(30):
        start = base + dt.timedelta(minutes=10 * i)
        trips.append(_lot(start, start + dt.timedelta(minutes=5), exit_=5.20, occ=f"TSLA261218P00{300 + i}000"))
        trips.append(_lot(start + dt.timedelta(minutes=1), start + dt.timedelta(minutes=8), exit_=4.00,
                          occ=f"TSLA261218C00{300 + i}000"))
    c = _paper(ledger_path, trips)["counts"]
    assert c["lots"] == 60 and c["lots_wins"] == 30 and c["lots_losses"] == 30
    assert c["independent_n"] == 30 and c["independent_wins"] == 30 and c["independent_losses"] == 0
    assert c["verdict"] == "measured" and c["floor"] == 30
    assert c["win_rate"] == pytest.approx(1.0), "the win rate was the lots' (0.5), not the windows'"
