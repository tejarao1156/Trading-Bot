"""HOST-CLOCK-ALARM (25 Nov 2026), the page: ``/api/resilience`` serves ``host_clock`` and the resilience panel draws one row.

Display only: no new button, form, input, route or request. An absent reading is "no reading published", a day with no fill that carries a
send time is "not measured" (muted, never green), an old reading says STALE, and every string the page draws from the reading is escaped.
Every test is named after the way it goes wrong.
"""
from __future__ import annotations

import datetime as dt

from _host_clock_support import (
    DAY_23,
    DAY_24,
    FAST_THEN_FIXED,
    ROOT,
    add_fill,
    at_of,
    new_ledger,
    rows_today,
)
from fastapi.testclient import TestClient

from tbot.ops import clock_lead as cl
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page

SRC = ROOT / "src" / "tbot"


# ============================================================================ the page
def _status(rows, *, at=None) -> dict:
    conn = new_ledger()
    for row in rows:
        add_fill(conn, row)
    return cl.HostClockWatch(conn).step(at or at_of(rows[-1])).as_status()


def test_the_resilience_route_served_no_host_clock(tmp_path):
    """``/api/resilience`` serves the reading the loop published as ``host_clock``, and ``null`` when none was ever published."""
    state = DashboardState(config={"data_dir": str(tmp_path)})
    client = TestClient(create_app(state))
    assert client.get("/api/resilience").json()["host_clock"] is None
    state.host_clock_status = _status(DAY_23)
    body = client.get("/api/resilience")
    served = body.json()["host_clock"]
    assert served["state"] == "fast" and served["fills"] == 8 and served["orders"] == 8
    assert (round(served["offset_lo_s"], 2), round(served["offset_hi_s"], 2)) == (7.06, 7.8)
    assert str(tmp_path) not in body.text and "order-" not in body.text, "an order id or a path was served"
    state.host_clock_status = "not a dict"
    assert client.get("/api/resilience").json()["host_clock"] is None


def test_the_page_showed_the_host_clock_off_a_key_nobody_served(tmp_path):
    """LESSONS 20 Nov: a test that types the expected shape beside the code that makes it cannot fail. The cell is fed what the route
    really served for a real watch over the real fills."""
    state = DashboardState(config={"data_dir": str(tmp_path)})
    state.host_clock_status = _status(DAY_23)
    fast = TestClient(create_app(state)).get("/api/resilience").json()["host_clock"]
    state.host_clock_status = _status(DAY_24)
    ok = TestClient(create_app(state)).get("/api/resilience").json()["host_clock"]
    now = dt.datetime.now(dt.UTC).isoformat()           # the fixture's own as_of is two days old, and an old reading is drawn STALE
    fast, ok = {**fast, "as_of": now}, {**ok, "as_of": now}
    out = run_page(f"__out = {{fast: hostClockCell({js(fast)}), ok: hostClockCell({js(ok)})}};", tmp_path=tmp_path)
    assert "FAST" in out["fast"] and "+7.06" in out["fast"] and "+7.80" in out["fast"] and "8 fills today" in out["fast"], out["fast"]
    assert "#ff6b6b" in out["fast"] and "#5fd97a" not in out["fast"]
    assert "ok: between -0.27 and +0.20 s" in out["ok"] and "12 fills today" in out["ok"] and "#5fd97a" in out["ok"], out["ok"]


def test_an_unmeasured_day_was_drawn_as_ok_on_the_page(tmp_path):
    """No reading, no fill, a switched-off alarm, a suspect day and an unreadable state: only a measured ok is green."""
    unknown = cl.HostClockWatch(new_ledger()).step(dt.datetime(2026, 11, 24, 15, 0, tzinfo=dt.UTC)).as_status()
    suspect = _status([rows_today(n=1)[0]])
    slow = _status([r for r in (rows_today(n=2, lead=-9.0))])
    off = {**unknown, "enabled": False}
    out = run_page(f"""
__out = {{none: hostClockCell(null), unknown: hostClockCell({js(unknown)}), suspect: hostClockCell({js(suspect)}),
         slow: hostClockCell({js(slow)}), off: hostClockCell({js(off)}),
         odd: hostClockCell({{enabled:true, state:"weird <b>x</b>", fills:1}}),
         unread: hostClockCell({{...{js(unknown)}, error:"no such table: fill"}}),
         left: hostClockCell({{...{js(unknown)}, seen:3, left_out:{{cycle_clock_stamp:2, no_timing:1}}}})}};
""", tmp_path=tmp_path)
    assert "no reading published" in out["none"] and "#5fd97a" not in out["none"]
    assert "not measured today" in out["unknown"] and "#5fd97a" not in out["unknown"] and "muted" in out["unknown"]
    assert "suspect" in out["suspect"] and "#ff9d3d" in out["suspect"] and "#5fd97a" not in out["suspect"]
    assert "SLOW" in out["slow"] and "#ff6b6b" in out["slow"]
    assert "off" in out["off"] and "#5fd97a" not in out["off"]
    assert "<b>" not in out["odd"] and "#5fd97a" not in out["odd"]
    assert "could not be read" in out["unread"] and "#5fd97a" not in out["unread"]
    assert "3 fills" in out["left"] and "none usable" in out["left"]


def test_a_stale_host_clock_reading_was_drawn_as_current(tmp_path):
    """An old ``as_of`` is amber and says STALE: a reading that stopped being published must not look live."""
    out = run_page("""
const now = Date.now();
const mk = (ageS) => ({enabled:true, state:"ok", fills:3, orders:3, seen:3, offset_lo_s:-0.2, offset_hi_s:0.3, consistent:true,
   as_of:new Date(now - ageS*1000).toISOString(), left_out:{}});
__out = {fresh: hostClockCell(mk(30)), old: hostClockCell(mk(40*60))};
""", tmp_path=tmp_path)
    assert "STALE" not in out["fresh"] and "#5fd97a" in out["fresh"]
    assert "STALE" in out["old"] and "#5fd97a" not in out["old"]


def test_the_resilience_panel_drew_no_host_clock_row(tmp_path):
    out = run_page("""
renderResilience({running:true, stalled:false, beats:3, idle_s:1, restarts:0, recent:[], mirror:null, learning_archive:null,
  host_clock:{enabled:true, state:"ok", fills:2, orders:2, seen:2, offset_lo_s:-0.2, offset_hi_s:0.3, consistent:true,
              as_of:new Date().toISOString(), left_out:{}}});
__out=__els["resilience"].innerHTML;
""", tmp_path=tmp_path)
    assert "<dt>host clock</dt>" in out and "ok: between -0.20 and +0.30 s" in out


def test_a_hostile_clock_string_reached_the_page_as_markup(tmp_path):
    out = run_page("""
__out = hostClockCell({enabled:true, state:"suspect", fills:1, orders:1, seen:1, offset_lo_s:3, offset_hi_s:4, consistent:true,
   note:"<img src=x onerror=alert(1)>", error:"<script>1</script>", as_of:"<b>nope</b>", left_out:{"<i>k</i>":1}});
""", tmp_path=tmp_path)
    for tag in ("<img", "<script", "<b>", "<i>"):
        assert tag not in out, f"{tag} reached the page as markup: {out}"


def _disagreeing_rows():
    """Five orders of a right clock and a sixth whose send time is 30 s after its fill stamp (one bad stamp)."""
    rows = rows_today(day="2026-11-24", n=6, lead=-1.0)
    last = dt.datetime.fromisoformat(rows[-1]["filled_at"])
    return [*rows[:-1], dict(rows[-1], sent_at=(last + dt.timedelta(seconds=30)).isoformat())]


def test_a_day_whose_offset_moved_was_drawn_as_a_plain_ok(tmp_path):
    """A clock fixed in the morning: the afternoon reads ok, and the cell says that the day's stamps moved and what it judged on (the
    first build drew the day amber with an interval that ran backwards, all afternoon)."""
    moved = {**_status(FAST_THEN_FIXED), "as_of": dt.datetime.now(dt.UTC).isoformat()}
    out = run_page(f"__out = hostClockCell({js(moved)});", tmp_path=tmp_path)
    assert "ok: between -0.30 and +0.49 s" in out and "#5fd97a" in out, out
    assert "judged on the newest 3 of 11 orders" in out and "the offset moved earlier today" in out, out
    assert "#ff9d3d" not in out and "#ff6b6b" not in out


def test_a_day_whose_stamps_disagreed_was_drawn_as_an_interval_that_ran_backwards(tmp_path):
    """Stamps that disagree have no interval: the cell says so in words, amber, and does not print 'between +30.00 and +0.00 s'. Edges
    that cross by less than the venue's jitter read ok and say 'about', not an interval that runs backwards."""
    now = dt.datetime.now(dt.UTC).isoformat()
    disagree = {**_status(_disagreeing_rows()), "as_of": now}
    assert disagree["state"] == "suspect" and disagree["consistent"] is False
    crossed = {"enabled": True, "state": "ok", "fills": 2, "orders": 2, "seen": 2, "offset_lo_s": 0.30, "offset_hi_s": 0.14,
               "consistent": True, "as_of": now, "left_out": {}}
    out = run_page(f"__out = {{disagree: hostClockCell({js(disagree)}), crossed: hostClockCell({js(crossed)})}};", tmp_path=tmp_path)
    assert "suspect: no offset can be read (6 fills today)" in out["disagree"] and "#ff9d3d" in out["disagree"], out["disagree"]
    assert "the stamps of the newest 3 orders disagree" in out["disagree"], out["disagree"]
    assert "between" not in out["disagree"] and "above" not in out["disagree"], out["disagree"]
    assert "ok: about +0.22 s" in out["crossed"] and "between" not in out["crossed"], out["crossed"]


def test_the_route_dropped_the_moved_flag(tmp_path):
    """The page can only draw what the route serves: ``moved`` and ``judged_orders`` are in the whitelist of served keys."""
    state = DashboardState(config={"data_dir": str(tmp_path)})
    state.host_clock_status = _status(FAST_THEN_FIXED)
    served = TestClient(create_app(state)).get("/api/resilience").json()["host_clock"]
    assert served["moved"] is True and served["judged_orders"] == 3 and served["orders"] == 11 and served["state"] == "ok", served
    state.host_clock_status = _status(DAY_24)
    steady = TestClient(create_app(state)).get("/api/resilience").json()["host_clock"]
    assert steady["moved"] is False and steady["judged_orders"] == 12


def test_the_page_added_a_control_for_the_clock():
    """No new button, form, input, route or request: the page's locks count them; this one counts the clock's own words."""
    page = (SRC / "web" / "static" / "index.html").read_text()
    cell = page[page.index("function hostClockCell("):page.index("function renderResilience(")]
    for word in ("<button", "<form", "<input", "fetch(", "method:", "onclick", "addEventListener"):
        assert word not in cell, word


