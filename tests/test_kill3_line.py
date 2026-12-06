"""MONEY-FIGURES step 4 (plan row 30, Kill 3 #150): nothing computed the operator's Kill-3 rule ("any live strategy: after-cost P&L
lower bound < 0 at n = 60, then the strategy moves to shadow"). ``eod_review.kill3_lines`` is a REPORT: it prints the bound of
the ``long_term`` lots for the same-day era, for every lot since 4 Nov, for the current parameter version and without the
operator's Sells, each with its lots, sessions, independent windows, SE and one-sided 95% t bound. It stops nothing, sets nothing,
and no rule of the profit lock or the money verdict reads it.

The 39 lots are the real ones (``tests/fixtures/pnl_summary_long_term_lots_2026_11_24.json``): 39 lots, +$782.83, SE $28.51, bound
-$27.99; the same-day era 25 lots, -$285.28, SE $25.41, bound -$54.88; session-clustered SE $42.88 and $48.51.
"""
from __future__ import annotations

import ast
import datetime as dt
import inspect
import json
from pathlib import Path

from tbot.learning.shadow import independent_windows
from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tbot.research import pnl_summary as ps
from tbot.storage.roundtrips import RoundTrip, _totals
from tests.eod_review_fixture import AFTER_CLOSE, DAY, OPEN, make_ledger, seed

FIXTURE = Path(__file__).parent / "fixtures" / "pnl_summary_long_term_lots_2026_11_24.json"
DAY_24 = dt.date(2026, 11, 24)
V4 = (4, dt.datetime(2026, 11, 24, 8, 5, 54, tzinfo=dt.UTC))


def _trip(net: float, opened: dt.datetime, closed: dt.datetime, *, reason: str = "long_term_target", strategy: str = "long_term",
          venue: str = "webull", n: int = 0) -> RoundTrip:
    return RoundTrip(occ_symbol=f"TSLA261218P00{300 + n}000", quantity=1, entry_price=5.0, exit_price=5.0 + net / 100.0,
                     entry_fees=0.0, exit_fees=0.0, opened_at=opened, closed_at=closed, why_bought={"strategy": strategy},
                     why_sold={"reason": reason}, entry_venue=venue, exit_venue=venue)


def _real_lots() -> list[RoundTrip]:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return [_trip(r["net"], dt.datetime.fromisoformat(r["opened_at"]), dt.datetime.fromisoformat(r["closed_at"]),
                  reason=r["reason"], n=i) for i, r in enumerate(data["lots"])]


def _text(lines: list[str]) -> str:
    return "\n".join(lines)


def _row(lines: list[str], start: str) -> str:
    return next(x for x in lines if x.strip().startswith(f"- {start}"))


# ------------------------------------------------------------------ the numbers
def test_the_kill3_line_gave_the_wrong_bound_for_the_39_lots():
    lines = er.kill3_lines(_real_lots(), DAY_24, version=V4)
    text = _text(lines)
    era = _row(lines, "Same-day era")
    assert "n=25 lots on 4 sessions" in era and "net -$285.28 after fees" in era and "mean -$11.41 a lot" in era, era
    assert "SE $25.41" in era and "lower bound -$54.88 per lot (one-sided 95%, t, 24 df)" in era, era
    assert "by session: SE $48.51, lower bound -$125.57 per lot (one-sided 95%, t, 3 df, 4 sessions: too few to trust)" in era, era
    allrows = _row(lines, "Every lot since")
    assert "n=39 lots on 12 sessions" in allrows and "net +$782.83 after fees" in allrows, allrows
    assert "SE $28.51" in allrows and "lower bound -$27.99 per lot (one-sided 95%, t, 38 df)" in allrows, allrows
    assert "by session: SE $42.88, lower bound -$56.94 per lot (one-sided 95%, t, 11 df)" in allrows, allrows
    assert "-$28.10" not in text and "-$54.35" not in text, "the fixes file's wrong multiplier came back"


def test_the_review_and_the_page_gave_different_se_for_the_same_lots():
    """One arithmetic, three surfaces: the payload (`_totals`), the review line and the leaf agree on the SE and the bound."""
    lots = _real_lots()
    flat = _totals(lots)
    assert flat["trades"] == 39 and flat["mean"] == 20.07 and flat["se"] == 28.51 and flat["lower"] == -27.99
    assert flat["sessions"] == 12 and flat["se_sessions"] == 42.88 and flat["lower_sessions"] == -56.94
    leaf = ps.summarize([t.net for t in lots], session_keys=[t.closed_on for t in lots])
    assert (round(leaf.se, 2), round(leaf.lower, 2)) == (flat["se"], flat["lower"])
    line = _row(er.kill3_lines(lots, DAY_24, version=V4), "Every lot since")
    assert f"SE ${flat['se']:.2f}" in line and f"lower bound -${abs(flat['lower']):.2f}" in line, line
    assert f"SE ${flat['se_sessions']:.2f}" in line, line
    # one day of the same lots (Fri 20 Nov: 8 lots, +$768.94) through the page's paper block and the review's day line: a day is one
    # session, so both give the same mean and spread and neither gives an SE
    from tbot.web import trades_view

    day20 = dt.date(2026, 11, 20)
    day_lots = [t for t in lots if t.closed_on == day20]
    want = ps.summarize([t.net for t in day_lots], session_keys=[day20] * len(day_lots), unit="lot")
    block = trades_view._paper_block(lots, "long_term", day20)["counts"]["lots_summary"]
    assert block["n"] == want.n == 8 and block["total"] == 768.94 and block["mean"] == round(want.mean, 2) == 96.12, block
    assert block["sd"] == round(want.sd, 2) and block["se"] is None and "one session" in block["se_why"], block
    today = next(x for x in er.break_even_lines(lots, day20) if "Today" in x)
    assert f"mean {ps.usd(want.mean, signed=True)} a lot" in today and "SE n/a (one session" in today, today


def test_the_kill_counted_overlapping_lots_as_independent():
    """39 lots read "measured" at the floor of 30, and 29 independent windows read "insufficient". The line prints lots, sessions
    and windows, and judges the evidence word on the windows (RD20-1)."""
    lots = _real_lots()
    windows = len(independent_windows(lots, opened=lambda t: t.opened_at, closed=lambda t: t.closed_at))
    assert windows == 29
    row = _row(er.kill3_lines(lots, DAY_24, version=V4), "Every lot since")
    assert "n=39 lots" in row and "29 independent windows: 29 of 30 windows and 12 of 15 sessions: insufficient" in row, row
    assert "measured" not in row, "the evidence word was judged on the lots"
    era = _row(er.kill3_lines(lots, DAY_24, version=V4), "Same-day era")
    assert "19 independent windows: 19 of 30 windows and 4 of 15 sessions: insufficient" in era, era


def test_the_kill_pooled_two_parameter_versions():
    """The version row starts at `strategy_parameter_version.started_at` (v4: 24 Nov 03:05 ET, 6 lots); the era row starts at
    19 Nov (v2, the same-day regime) and does not pool the overnight lots of 4 to 16 Nov."""
    lines = er.kill3_lines(_real_lots(), DAY_24, version=V4)
    v4 = _row(lines, "Parameter version 4")
    assert "n=6 lots on 1 session" in v4 and "net -$425.78 after fees" in v4 and "mean -$70.96 a lot" in v4, v4
    assert "SE n/a (one session" in v4, "a one-session sample has no SE"
    never = er.kill3_lines(_real_lots(), DAY_24, version=(1, None))
    assert "n=39 lots" in _row(never, "Parameter version 1") and "never bumped" in _row(never, "Parameter version 1")
    unread = er.kill3_lines(_real_lots(), DAY_24, version=None)
    assert "could not be read" in _row(unread, "Parameter version"), "an unreadable version was guessed"
    # an overnight lot (opened 18 Nov, closed 19 Nov) belongs to the other strategy and is not in the era row
    overnight = _trip(-100.0, dt.datetime(2026, 11, 18, 15, 0, tzinfo=ET), dt.datetime(2026, 11, 19, 10, 0, tzinfo=ET), n=90)
    era = _row(er.kill3_lines([*_real_lots(), overnight], DAY_24, version=V4), "Same-day era")
    assert "n=25 lots" in era, era
    allrows = _row(er.kill3_lines([*_real_lots(), overnight], DAY_24, version=V4), "Every lot since")
    assert "n=40 lots" in allrows, allrows


def test_an_operator_sell_was_pooled_into_the_kill_sample():
    lines = er.kill3_lines(_real_lots(), DAY_24, version=V4)
    row = _row(lines, "Same-day era without the operator's Sells")
    assert "n=20 lots" in row and "5 operator Sell(s) left out" in row, row
    assert "net -$285.28" not in row, "the Sells were counted"


def test_the_kill_line_read_the_wrong_lots():
    """Only `long_term`, only the real venue, and never a lot of another day's future."""
    extra = [_trip(-500.0, dt.datetime(2026, 11, 24, 15, 0, tzinfo=ET), dt.datetime(2026, 11, 24, 15, 30, tzinfo=ET),
                   strategy="opening_drive", n=91),
             _trip(-500.0, dt.datetime(2026, 11, 24, 15, 0, tzinfo=ET), dt.datetime(2026, 11, 24, 15, 30, tzinfo=ET),
                   venue="simulator", n=92),
             _trip(-500.0, dt.datetime(2026, 11, 25, 15, 0, tzinfo=ET), dt.datetime(2026, 11, 25, 15, 30, tzinfo=ET), n=93)]
    lines = er.kill3_lines([*_real_lots(), *extra], DAY_24, version=V4)
    assert "n=39 lots" in _row(lines, "Every lot since"), "another strategy, a simulator lot or a lot after the day was counted"
    assert er.kill3_lines(None, DAY_24)[0].endswith("not read (no round trips were given).")
    assert "no closed long_term lot" in er.kill3_lines([extra[0]], DAY_24)[0]


# ------------------------------------------------------------------ the rule, and what it never does
def _lots_of(n: int, net: float, *, sessions: int = 10) -> list[RoundTrip]:
    """``n`` lots on the same-day regime, ``net`` each with a small spread, spread over ``sessions`` days."""
    out = []
    for i in range(n):
        day = dt.date(2026, 11, 19) + dt.timedelta(days=i % sessions)
        opened = dt.datetime.combine(day, dt.time(10, 0), tzinfo=ET) + dt.timedelta(minutes=i)
        out.append(_trip(net + (i % 3) * 5.0, opened, opened + dt.timedelta(minutes=20), n=i))
    return out


def test_the_kill_fired_below_sixty_lots():
    lots = _lots_of(59, -50.0)
    text = _text(er.kill3_lines(lots, dt.date(2026, 12, 31), version=(2, dt.datetime(2026, 11, 19, 11, 18, tzinfo=dt.UTC))))
    assert "n = 59 of 60 lots: Kill 3 has NOT fired" in text, text
    assert "HAS FIRED" not in text


def test_the_kill_waited_for_sixty_lots_and_a_bound_under_zero():
    lots = _lots_of(60, -50.0)
    fired = _text(er.kill3_lines(lots, dt.date(2026, 12, 31), version=(2, dt.datetime(2026, 11, 19, 11, 18, tzinfo=dt.UTC))))
    assert "n = 60 of 60 lots: Kill 3 HAS FIRED" in fired, fired
    assert "stops nothing" in fired and "needs your word" in fired
    winners = _text(er.kill3_lines(_lots_of(60, 80.0), dt.date(2026, 12, 31)))
    assert "Kill 3 has NOT fired" in winners and "at or above zero" in winners, winners


def test_the_kill_used_the_bound_of_one_sample_when_the_clustered_one_was_lower():
    """The bound that decides is the LOWER of the per-lot and the session-clustered bound (open question 1, the careful reading);
    both are printed."""
    lots = _real_lots()
    era = [t for t in lots if t.opened_at >= dt.datetime(2026, 11, 19, tzinfo=dt.UTC)]
    s = ps.summarize([t.net for t in era], session_keys=[t.closed_on for t in era])
    assert s.lower_sessions < s.lower
    text = _text(er.kill3_lines(lots, DAY_24, version=V4))
    assert "the lower of the per-lot bound and the by-session bound" in text, text


def test_the_kill_read_the_higher_of_the_two_bounds():
    """60 lots on 6 sessions whose means are +40, +40, +40, -10, -10, -10 (every lot of a day moves with its day): the per-lot bound is
    above zero (about +9.5) and the by-session bound is under it (about -7.5). The bound Kill 3 reads is the LOWER, so it fires; a
    reading of the higher one would call the same record safe. Both are printed."""
    lots = []
    for s, mean in enumerate((40.0, 40.0, 40.0, -10.0, -10.0, -10.0)):
        day = dt.date(2026, 11, 19) + dt.timedelta(days=s)
        for i in range(10):
            opened = dt.datetime.combine(day, dt.time(10, i * 5), tzinfo=ET)
            lots.append(_trip(mean + (i % 2) * 0.5, opened, opened + dt.timedelta(minutes=3), n=s * 10 + i))
    summary = ps.summarize([t.net for t in lots], session_keys=[t.closed_on for t in lots])
    assert summary.lower > 0 > summary.lower_sessions, (summary.lower, summary.lower_sessions)
    text = _text(er.kill3_lines(lots, dt.date(2026, 12, 31), version=(2, dt.datetime(2026, 11, 19, 11, 18, tzinfo=dt.UTC))))
    assert "n = 60 of 60 lots: Kill 3 HAS FIRED" in text, text
    era = next(x for x in text.splitlines() if x.strip().startswith("- Same-day era ("))
    assert f"lower bound +${summary.lower:.2f}" in era and f"lower bound -${abs(summary.lower_sessions):.2f}" in era, era


def test_the_kill_line_stopped_a_strategy():
    """A report. It writes no setting, calls no settings writer and says so in the line."""
    text = _text(er.kill3_lines(_real_lots(), DAY_24, version=V4))
    assert "stops nothing" in text and "sets nothing" in text
    for module in (er, ps):
        tree = ast.parse(inspect.getsource(module))
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        banned = {"apply_tuned_row", "set_row", "write_config", "config_sync", "submit", "OrderIntent", "bump_parameter_version"}
        assert not names & banned, f"{module.__name__} reaches a settings writer or an order: {sorted(names & banned)}"
    fn = next(n for n in ast.walk(ast.parse(inspect.getsource(er))) if isinstance(n, ast.FunctionDef) and n.name == "kill3_lines")
    imported = {a.name for n in ast.walk(fn) if isinstance(n, ast.ImportFrom) for a in n.names} | \
               {n.module for n in ast.walk(fn) if isinstance(n, ast.ImportFrom)}
    assert not any("config_sync" in str(x) or "tier_promotion" in str(x) for x in imported), imported


def test_a_paper_strategy_was_named_a_setting_in_the_kill_line():
    """`paper_lines` says this review names no setting and no value for a paper strategy; the Kill-3 line is in the same report."""
    text = _text(er.kill3_lines(_lots_of(60, -50.0), dt.date(2026, 12, 31)))
    assert "long_term_mode" not in text and "config_sync" not in text, text


# ------------------------------------------------------------------ the reports carry it
def test_the_report_carried_the_kill3_lines(tmp_path):
    ro = er.open_readonly(seed(make_ledger(tmp_path / "t.sqlite3"), lambda conn: None))
    try:
        snaps = [OPEN + dt.timedelta(minutes=i, seconds=5) for i in range(390)]
        review = er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=snaps, bar_set=None, round_trips=_real_lots_before(DAY))
    finally:
        ro.close()
    md = er.render_markdown(review)
    assert review.kill3 and "Kill 3 (the operator's rule" in md, "the review did not carry the Kill-3 lines"
    assert all(line in md for line in review.kill3)
    assert "no lot yet" in "\n".join(review.kill3), "18 Nov is before the same-day era: the era row says so, it is not blank"


def _real_lots_before(day: dt.date) -> list[RoundTrip]:
    return [t for t in _real_lots() if t.closed_on <= day]


def test_the_kill_line_pinned_a_version_the_review_could_not_read(tmp_path):
    """A parameter-version read that fails must not blank the line or degrade the day: the version row says it could not be read."""
    ro = er.open_readonly(seed(make_ledger(tmp_path / "t.sqlite3"), lambda conn: conn.execute("DROP TABLE strategy_parameter_version")))
    try:
        snaps = [OPEN + dt.timedelta(minutes=i, seconds=5) for i in range(390)]
        review = er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=snaps, bar_set=None, round_trips=_real_lots_before(DAY))
    finally:
        ro.close()
    assert "could not be read" in _row(list(review.kill3), "Parameter version"), review.kill3


def test_the_kill_floor_was_typed_again():
    """The floor of Kill 3 is one constant, and the line's code types no 60 and no 30 of its own."""
    assert er.KILL3_MIN_LOTS == 60
    tree = ast.parse(inspect.getsource(er))
    for name in ("kill3_lines", "_kill3_row", "_kill3_bound"):
        fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)
        typed = [n.value for n in ast.walk(fn) if isinstance(n, ast.Constant) and n.value in (30, 60)
                 and not isinstance(n.value, bool)]
        assert not typed, f"{name} types a floor: {typed}"
