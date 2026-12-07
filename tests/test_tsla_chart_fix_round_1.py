"""Tesla chart, fix round 1 (7 Dec 2026): the tests that close the surviving mutants of the adversarial review of 12cae717 (S03, S05, S09, S12, S16, S17, A01, H06)
and the review's finding S1/S2 tests that need the server. Each test is named after the mistake it catches and was seen to fail with the defect put back in a scratch
export (never the worktree). The page-only tests of the same round are in ``test_tsla_chart_pure_block.py`` and ``test_tsla_chart_page_wiring.py``."""
from __future__ import annotations

import datetime as dt
import json

import pytest

from tbot.market_calendar import session_for
from tests._daily_invariants_support import OCC_A, _event, contract, lot, stop_order
from tests._tsla_chart_support import DAY, at, ledger, read_only, view_mod, world
from tests.test_tsla_chart_page_wiring import run


def _core(view, reads=None, **kw):
    return view_mod().chart_core(view, reads, long_term_enabled=True, gate_mode="multi_tf", **kw)


# ------------------------------------------------------------------------------------------------- S03: three cycles
def test_a_tape_four_cycles_old_was_not_called_stale_by_the_cycle_rule():
    """S03 (STALE_CYCLES 3 to 3000). With 60-second cycles a tape older than three cycles is stale BY THE CYCLE RULE; one just under is not (the bar-age rule is
    separate: the substring is the cycle rule's own words)."""
    view, _tape, _inp, fin = world(DAY, "10:15")
    core = _core(view)
    mod = view_mod()
    assert mod.STALE_CYCLES == 3
    under = mod.tsla_chart_payload(view, fin + dt.timedelta(seconds=179), None, core=core, cycle_seconds=60.0)
    over = mod.tsla_chart_payload(view, fin + dt.timedelta(seconds=181), None, core=core, cycle_seconds=60.0)
    assert "more than 3 cycles" not in (under["stale_why"] or ""), under["stale_why"]
    assert "more than 3 cycles" in (over["stale_why"] or ""), over["stale_why"]


# ------------------------------------------------------------------------------------------------- S05: NaN and infinity
def test_a_nan_or_an_infinity_was_served_as_a_number():
    """S05 (``_num`` lets NaN/inf through). ``json.dumps`` writes NaN as a bare word the page cannot parse; an unknown number is ``None``, never a NaN, an infinity or a bool."""
    num = view_mod()._num
    for bad in (float("nan"), float("inf"), float("-inf"), True, False, None, "1.5", [1]):
        assert num(bad) is None, bad
    assert num(0) == 0.0 and num(2) == 2.0 and num(-1.25) == -1.25


# ------------------------------------------------------------------------------------------------- S12: the exact close
def test_the_exact_close_was_called_in_session():
    """S12 (``in_session`` inclusive at the close). 16:00:00 is not in session (the close is exclusive, like the open's inclusive start); 15:59:59 and 09:30:00 are."""
    mod = view_mod()
    view, _tape, _inp, fin = world(DAY, "15:59", seconds=60.0)           # the cycle clock is exactly 16:00:00
    assert fin == at(DAY, "16:00")
    core = _core(view)
    assert core["session"]["in_session"] is False, "the cycle clock at the close"
    for when, want in ((at(DAY, "16:00"), False), (at(DAY, "15:59") + dt.timedelta(seconds=59), True), (at(DAY, "09:30"), True), (at(DAY, "09:29") + dt.timedelta(seconds=59), False)):
        got = mod.tsla_chart_payload(view, when, None, core=core)
        assert got["session"]["in_session"] is want, (when, want)
    closed = mod.tsla_chart_payload(view, at(DAY, "16:00"), None, core=core)
    assert closed["stale"] is False, "out of session is never stale"


# ------------------------------------------------------------------------------------------------- S09, S16, S17: the fills
def _fill(conn, order_id: str, when: dt.datetime, qty: int, price: float) -> None:
    conn.execute("INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, idempotency_key, venue) VALUES (?, ?, ?, ?, 0.65, ?, ?, ?)",
                 (order_id, contract(conn, OCC_A), qty, price, when.astimezone(dt.UTC).isoformat(), f"fill:{order_id}", "webull"))


def _marks(path):
    s = session_for(DAY)
    reads = view_mod().read_chart_ledger(read_only(path), DAY, s.open, s.close)
    view, _tape, _inp, _fin = world(DAY, "14:30")
    return _core(view, reads)["fills"]["marks"]


def test_a_fill_of_no_quantity_was_drawn_as_a_buy(tmp_path):
    """S09 (qty 0 counted as a buy). A buy is a positive quantity; a fill with no quantity is not a buy and carries no rule record."""
    conn, path = ledger(tmp_path)
    when = at(DAY, "10:20")
    rec = {"version": "F2-v1", "passed": True, "side": "put"}
    _event(conn, "zero-1", 0, "filled", {"quantity": 0, "venue": "webull", "meta": {"strategy": "long_term", "long_term": {"rule": rec}}}, when, "webull")
    _fill(conn, "zero-1", when, 0, 8.0)
    conn.close()
    marks = _marks(path)
    assert len(marks) == 1 and marks[0]["side"] != "buy" and marks[0]["rule"] is None, marks


def test_the_oldest_event_of_an_order_gave_its_meta(tmp_path):
    """S16 (the oldest event meta wins). An order's events are read oldest first and the NEWEST meta wins: a sale's reason is written by its last event."""
    conn, path = ledger(tmp_path)
    lot(conn, OCC_A, at(DAY, "10:20") + dt.timedelta(seconds=7), price=8.0, order_id="buy-1")
    when = at(DAY, "11:05")
    _event(conn, "sell-9", 0, "submitted", {"quantity": -1, "venue": "webull", "meta": {"strategy": "long_term", "reason": "operator_manual"}}, when, "webull")
    _event(conn, "sell-9", 1, "filled", {"quantity": -1, "venue": "webull", "meta": {"strategy": "long_term", "reason": "long_term_stop"}}, when + dt.timedelta(seconds=2), "webull")
    _fill(conn, "sell-9", when + dt.timedelta(seconds=2), -1, 6.8)
    conn.close()
    sell = next(m for m in _marks(path) if m["side"] == "sell")
    assert sell["reason"] == "long_term_stop", sell


def test_a_sale_carried_the_gates_rule_record(tmp_path):
    """S17 (the rule record attached to a sell). Only a BUY placed by the gate carries ``meta.long_term.rule``; an exit order's meta may hold a copy of the entry's
    detail and must not draw the F2 readings on the sale."""
    conn, path = ledger(tmp_path)
    rec = {"version": "F2-v1", "passed": True, "side": "put"}
    lot(conn, OCC_A, at(DAY, "10:20") + dt.timedelta(seconds=7), price=8.0, order_id="buy-1")
    when = at(DAY, "11:05")
    _event(conn, "sell-8", 0, "filled", {"quantity": -1, "venue": "webull", "meta": {"strategy": "long_term", "reason": "long_term_stop", "long_term": {"rule": rec}}}, when, "webull")
    _fill(conn, "sell-8", when, -1, 6.8)
    conn.close()
    sell = next(m for m in _marks(path) if m["side"] == "sell")
    assert sell["rule"] is None, sell
    assert json.dumps(sell)


# ------------------------------------------------------------------------------------------------- A01: the bar book is not on
@pytest.mark.parametrize("mode", ["shadow", "off"])
def test_a_tape_was_published_while_the_bar_book_was_not_on(mode):
    """A01 (tape published when the bar book is not ``on``). A shadow or off book has bars in memory that no decision uses: the chart must not draw them. The published
    tape is empty and says why."""
    from tests.test_tsla_chart_publish import FIN, App, _stage

    app = App(_stage(mode=mode))
    app._publish_minute_tape(FIN)
    tape = app.dashboard.minute_tape
    assert tape.bars == () and tape.mode == mode and "not 'on'" in tape.reason, tape


# ------------------------------------------------------------------------------------------------- H06: the address key
def test_the_chart_link_accepted_a_timeframe_the_page_does_not_know(tmp_path):
    """H06 (link accepts any timeframe in the address). The template builds only the ten known names; an unknown value in the address draws the default (5 minutes,
    line) with its link marked, and builds no link of its own."""
    out = run("""
const bad=["7","60","99","abc","5x","1cc","",null,undefined,"5 ","<img>"];
const links=bad.map(k=>[tslaLinkHtml(k,"line","x",false),tslaLinkHtml(k,"candles","x",false)]);
const styleBad=[tslaLinkHtml("5","dots","x",false),tslaLinkHtml("5",null,"x",false),tslaLinkHtml("5","","x",false)];
const good={}; for(const t of TC_TFS) for(const st of ["line","candles"]) good[t+st]=tslaLinkHtml(t,st,"x",false);
const sw={}; for(const a of ["7","99c","5x","abc","<img>","1c"]){ const html=tslaSwitchHtml(tcParseTf(a)); sw[a]={on:(html.match(/class="tcl on"/g)||[]).length,hrefs:[...html.matchAll(/href="#([^"]*)"/g)].map(m=>m[1]),onText:(/class="tcl on"[^>]*>([^<]*)</.exec(html)||[])[1]}; }
__out={links,styleBad,good,sw,names:TSLA_NAMES};""", tmp_path)
    assert all(a == "" and b == "" for a, b in out["links"]), out["links"]
    assert out["styleBad"] == ["", "", ""]
    assert all(v for v in out["good"].values()) and len(out["good"]) == 10
    names = {"tsla=" + n for n in out["names"]}
    for addr, got in out["sw"].items():
        assert set(got["hrefs"]) <= names, (addr, got["hrefs"])
        assert got["on"] == 2, (addr, "one timeframe and one style are marked")
    for addr in ("7", "99c", "5x", "abc", "<img>"):
        assert out["sw"][addr]["hrefs"].count("tsla=5") >= 1 and out["sw"][addr]["onText"] in ("5m", "line"), (addr, out["sw"][addr])
    assert out["sw"]["1c"]["hrefs"].count("tsla=1c") >= 1
