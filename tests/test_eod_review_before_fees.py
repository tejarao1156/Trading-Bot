"""GA-D22 (gap hunt, 20 Nov 2026): what-if and shadow P&L carries no fees (369 of 369 rows) and the review
printed those nets as plain dollars beside the paper net, which is after fees. Every modelled net the review
prints says "before fees"; the paper lines say "after fees"."""
from __future__ import annotations

import datetime as dt

from tbot.research import eod_review as er
from tests.eod_review_fixture import AFTER_CLOSE, DAY, OPEN, add_prediction, make_ledger, seed


def _at(minutes: float) -> dt.datetime:
    return OPEN + dt.timedelta(minutes=minutes)


def _review_with_a_what_if(tmp_path, *, trades_by_kind=("trades by kind: not wired in this build",)):
    def fill(conn):
        add_prediction(conn, at=_at(60), signal="opening_drive_below_confidence", refusing_rule="BELOW_CONFIDENCE",
                       resolve=("WIN", 40.0))
    ro = er.open_readonly(seed(make_ledger(tmp_path / "t.sqlite3"), fill))
    try:
        snapshots = [OPEN + dt.timedelta(minutes=i, seconds=5) for i in range(390)]
        return er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=snapshots, bar_set=None,
                               trades_by_kind=trades_by_kind)
    finally:
        ro.close()


def test_a_what_if_net_was_shown_without_saying_before_fees(tmp_path):
    review = _review_with_a_what_if(tmp_path)
    text = er.render_markdown(review)
    header = next(line for line in text.splitlines() if line.startswith("| Strategy | Kind | Stream"))
    assert "Net before fees (independent)" in header and "Raw net before fees" in header
    assert "Paper (real orders, after fees" not in text      # no paper row in this ledger: no such list
    # the sample sentence of a tuning line and of a judged change
    assert er.sample_text(5, 0, -112.0, 1) == "n=5 independent, 0 wins, net -$112.00 before fees: one day, noisy"
    stream = next(s for s in review.streams if s.kind == "what_if")
    assert stream.independent_net == 40.0
    evidence = " ".join(h.evidence for h in review.hypotheses)
    assert "would-be trades: n=1 independent, 1 wins, net $40.00 before fees" in evidence


def test_a_trades_by_kind_line_for_a_modelled_kind_says_before_fees_and_paper_says_after():
    def block(net):
        return {"ok": True, "counts": {"rows": 3, "contracts": 2, "independent_n": 2, "independent_wins": 1,
                                       "independent_net": net, "unknown": 0, "open": 0, "excluded_degraded": 0},
                "rows": [{"contract": "TSLA 18 Dec 350 P", "pnl_dollars": 12.0, "at": "2026-11-18T15:00:00+00:00",
                          "gate": "R6", "repeats": 1},
                         {"contract": "TSLA 18 Dec 355 P", "pnl_dollars": -7.0, "at": "2026-11-18T16:00:00+00:00",
                          "gate": "R6", "repeats": 1}]}
    payload = {"days": [{"strategies": [
        {"name": "opening_drive", "kinds": {"what_if": block(5.0), "shadow": block(6.0)}},
        {"name": "long_term", "kinds": {"paper": block(70.0)}}]}]}
    lines = er.render_trades_by_kind(payload)
    what_if = next(line for line in lines if "opening_drive / what_if" in line)
    shadow = next(line for line in lines if "opening_drive / shadow" in line)
    paper = next(line for line in lines if "long_term / paper" in line)
    assert "before fees" in what_if and "before fees" in shadow and "after fees" in paper
    assert "before fees" not in paper
    right = [line for line in lines if "right:" in line]
    assert len(right) == 3 and all(line.count("before fees") + line.count("after fees") == 1 for line in right)
    wrong_what_if = next(line for line in lines if "wrong:" in line)
    assert "before fees" in wrong_what_if


def test_the_paper_lines_of_the_review_say_after_fees():
    paper = [{"strategy": "long_term", "occ_symbol": "TSLA261218P00350000", "net": 134.87, "status": "complete"}]
    lines = er.paper_lines(paper, None)
    assert any("after fees" in line for line in lines), lines
