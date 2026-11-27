"""E4 (W3, 27 Nov 2026): one before-and-after table per paper change, with the market of each session beside it.

THE MISTAKE. "What changes did we make on the previous trades and how did it respond" was answered from memory and from day totals: a sign
that belongs to the market (a day TSLA fell 3% reads as a stop day whatever the rule), a direction read off the bar stamped at the entry minute
(its close comes up to 59 s after the buy: the wrong sign in an earlier check), a money verdict on a build that cannot be replayed, and one
restart that loaded two changes credited to one of them.

Each test is named after a way this could have been built wrong. No network, no write outside ``tmp_path``.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import pathlib

import pytest

from tbot.market_calendar import ET
from tests._evening_arms_support import MON, at, ea, flat, lot, minutes

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE = ROOT / "src" / "tbot" / "research" / "change_response.py"


def cr():
    import tbot.research.change_response as module

    return module


def test_a_period_was_summed_with_the_wrong_money_or_count():
    """Lots, sessions, windows, wins, net (the lots' own recorded net, after fees), mean, stops, the loss a stop and the share stopped."""
    m = cr()
    a = lot(net=-120.13, reason="long_term_stop", opened="10:00", closed="10:20")
    b = lot(net=60.0, reason="long_term_target", opened="10:10", closed="10:50", occ="TSLA261218P00355000")          # overlaps a
    c = lot(net=-30.0, reason="long_term_session_end", opened="11:00", closed="15:41", day=dt.date(2026, 12, 1))
    s = m.period_stats([a, b, c])
    assert (s.lots, s.sessions, s.wins, s.stops) == (3, 2, 1, 1)
    assert s.net == pytest.approx(-90.13) and s.mean == pytest.approx(-30.0433, abs=1e-3)
    assert s.stop_share == pytest.approx(1 / 3) and s.loss_per_stop == pytest.approx(-120.13)
    assert s.windows == 2 and s.floor_word == "insufficient"


def test_direction_by_close_read_the_bar_stamped_at_the_entry_minute():
    """The direction a lot had by the close is judged from the TSLA price KNOWN at the decision (the entry record's spot), against the
    session's last final bar. With no such price it is unknown, never read off a bar of the entry minute."""
    m = cr()
    call = lot(entry_spot=390.0)
    put = lot(entry_spot=390.0, occ="TSLA261218P00355000")
    assert m.direction_right(call, close=395.0) is True and m.direction_right(put, close=395.0) is False
    assert m.direction_right(put, close=385.0) is True
    assert m.direction_right(lot(entry_spot=None), close=395.0) is None and m.direction_right(call, close=None) is None
    src = MODULE.read_text()
    assert "load_final_bars" not in src and "entry_minute" not in src


def test_a_missing_bar_file_read_as_a_flat_market():
    """No bar file is an unknown market (None, said), never a 0.00% day."""
    m = cr()
    unknown = m.market_day(MON, None, previous_close=None)
    assert unknown.open is None and unknown.close is None and unknown.gap_pct is None and unknown.close_to_close_pct is None
    assert "unknown" in m.market_line(unknown) and "0.00%" not in m.market_line(unknown)
    partial = m.market_day(MON, [], previous_close=395.0)
    assert partial.close is None and partial.gap_pct is None


def test_the_market_of_each_session_was_not_computed_from_the_final_bars():
    """Open, close, the gap to the previous session's close, close to close, open to close, the range and the share of up-minutes."""
    m = cr()
    bars = [(at("09:30"), 400.0, 401.0, 399.0, 400.5), (at("09:31"), 400.5, 402.0, 400.0, 400.0), (at("15:59"), 396.0, 396.5, 394.0, 395.0)]
    d = m.market_day(MON, bars, previous_close=390.0)
    assert (d.open, d.close) == (400.0, 395.0)
    assert d.gap_pct == pytest.approx(100 * (400.0 / 390.0 - 1)) and d.close_to_close_pct == pytest.approx(100 * (395.0 / 390.0 - 1))
    assert d.open_to_close_pct == pytest.approx(100 * (395.0 / 400.0 - 1)) and d.range_pct == pytest.approx(100 * (402.0 - 394.0) / 400.0)
    assert d.up_minutes == pytest.approx(1 / 3)


def test_a_build_change_got_a_money_verdict_it_cannot_have():
    """A change that has no replayable dial (the entry read, R22, the close sale) gets its aim measure only: no dollars, no verdict word."""
    m = cr()
    pc = __import__("tbot.research.paper_changes", fromlist=["x"])
    build = next(c for c in pc.PAPER_CHANGES if c.id == "entry-read+r22+held-through-pause")
    assert build.replay is None
    one = lot(held=flat(8.0), after=())
    got = m.paired_effect([one], build, "next")
    assert got.replayable is False and got.total is None and "aim measure only" in got.why
    text = "\n".join(m.render_change_lines(m.ChangeResponse(change=build, before=m.period_stats([]), after=m.period_stats([one]), paired=got,
                                                           market_after=(), unlisted=False)))
    assert "aim measure only" in text and "helps" not in text and "hurts" not in text


def test_the_paired_replay_gave_the_new_minus_the_old():
    """For a replayable dial the same lots are replayed under the previous value and the effect is (new) minus (old): the 10% stop against
    the 15% it replaced, on a lot that falls to -12% and recovers."""
    m, e = cr(), ea()
    pc = __import__("tbot.research.paper_changes", fromlist=["x"])
    stop10 = next(c for c in pc.PAPER_CHANGES if c.id.startswith("stop-10"))
    assert stop10.replay == {"long_term_stop_fraction": 0.15}
    fall = minutes("10:01", "10:20", lambda i: 8.0 - 0.06 * i)             # -12% at i=16
    lt = lot(held=fall, after=minutes("10:21", "15:45", lambda i: 8.0))
    got = m.paired_effect([lt], stop10, "next")
    new = e.replay(lt)
    old = e.replay(lt, overrides=stop10.replay)
    assert got.replayable and got.total == pytest.approx(new.dollars(lt, "next") - old.dollars(lt, "next"))
    assert got.total < 0, "the tighter stop sold a dip that recovered"
    assert got.lots == 1 and "(new) minus (old)" in "\n".join(m.render_change_lines(m.ChangeResponse(
        change=stop10, before=m.period_stats([]), after=m.period_stats([lt]), paired=got, market_after=(), unlisted=False)))


def test_a_period_with_an_unlisted_change_was_credited():
    """A period touched by an UNLISTED PAPER CHANGE is shown and refused: no figure is credited to the last listed change."""
    m = cr()
    pc = __import__("tbot.research.paper_changes", fromlist=["x"])
    change = pc.PAPER_CHANGES[-1]
    text = "\n".join(m.render_change_lines(m.ChangeResponse(
        change=change, before=m.period_stats([]), after=m.period_stats([lot(net=10.0)]), paired=None, market_after=(), unlisted=True)))
    assert "UNLISTED PAPER CHANGE" in text and "refused" in text and "credited" in text.lower()


def test_one_restart_credited_one_of_two_changes():
    """Two changes loaded by one start print as one block named for both."""
    m = cr()
    pc = __import__("tbot.research.paper_changes", fromlist=["x"])
    both = next(c for c in pc.PAPER_CHANGES if "+" in c.id)
    text = "\n".join(m.render_change_lines(m.ChangeResponse(
        change=both, before=m.period_stats([]), after=m.period_stats([lot(net=10.0)]), paired=None, market_after=(), unlisted=False)))
    for part in both.id.split("+"):
        assert part in text
    assert "one start loaded" in text


def test_the_response_table_depended_on_a_file_or_the_live_desk():
    tree = ast.parse(MODULE.read_text())
    imported = {(n.module or "") for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    banned = ("tbot.engine", "tbot.app", "tbot.broker", "tbot.web", "tbot.paper_trading.web", "tbot.storage", "tbot.paper_trading.storage", "tbot.shadow_learning.storage", "tbot.config", "sqlite3", "subprocess", "socket", "tbot.ops")
    assert not [i for i in imported if i.startswith(banned)], imported
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    assert not names & {"read_text", "read_bytes", "open", "loads", "sqlite3"}
    assert dataclasses.is_dataclass(cr().ChangeResponse) and ET is not None


def test_a_period_with_no_lot_vanished_from_the_response_table():
    """A change that was the newest loaded for an hour, a weekend or a holiday has no lot of its own (stop 15% on 24 Nov, 06:03 to 07:03 ET). The real
    ledger of 27 Nov showed the first build leaving it out without a word, as if it had never been made. It prints a line that says why nothing is compared,
    and no 'same 0 lots replayed' figure."""
    m = cr()
    pc = __import__("tbot.research.paper_changes", fromlist=["x"])
    change = next(c for c in pc.PAPER_CHANGES if c.replay is not None)
    paired = m.paired_effect([], change, "next")
    text = "\n".join(m.render_change_lines(m.ChangeResponse(
        change=change, before=m.period_stats([lot(net=10.0)]), after=m.period_stats([]), paired=paired, market_after=(), unlisted=False)))
    assert "After: no lot" in text and "nothing to compare" in text and "replayed under the previous value" not in text
    assert "(new) minus (old)" not in text


def test_the_direction_share_counted_a_lot_with_no_price_at_the_decision_as_wrong():
    """``direction_share`` leaves a lot with no recorded price at the decision (or a day with no close) out of the count: it is neither right nor wrong. With
    none judged it is ``None`` (unknown), never 0 of 0 or a share of zero."""
    m = cr()
    day = MON
    call = lot(occ="TSLA261218C00420000", entry_spot=390.0)
    put = lot(occ="TSLA261218P00355000", entry_spot=390.0)
    blind = lot(occ="TSLA261218C00425000", entry_spot=None)
    assert m.direction_share([call, put, blind], {day: 395.0}) == (1, 2)          # the call right, the put wrong, the blind lot left out
    assert m.direction_share([blind], {day: 395.0}) is None and m.direction_share([call], {day: None}) is None and m.direction_share([], {day: 395.0}) is None
    text = "\n".join(m.render_change_lines(m.ChangeResponse(
        change=__import__("tbot.research.paper_changes", fromlist=["x"]).PAPER_CHANGES[-1], before=m.period_stats([]), after=m.period_stats([call, put]),
        paired=None, market_after=(), unlisted=False, direction=(1, 2))))
    assert "Direction by the close: 1 of 2 lot(s) right" in text
