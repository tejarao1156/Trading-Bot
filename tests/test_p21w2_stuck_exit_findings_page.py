"""P-2 (W2-PAGE, 21 Nov 2026): a stuck exit that the engine reports only as a cycle finding is drawn.

`EXIT NOT FILLING`, `EXIT NOT SENT` and `HELD READ:` live on `CycleResult.errors`, never on a position's
`exit_detail`. G1's P1 fix stopped matching them in `exit_detail` (it was calling a working held read "cannot be
sold"), so a lot of the shared ladder that could not be sold had no row line and no strip item (G1 VERIFY note 4).
The page now reads them from the cycle list it already fetches (`/api/cycles`, newest first), and draws them
through `esc()`.

Every finding text below is produced by the real engine (docs/LESSONS.md, 20 Nov 2026: a test that matches text
another module writes takes it from the module), never typed here.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from tbot.engine import ROUTINE_CYCLE_NOTES, UNFILLED_EXIT_CYCLES
from tests.p21_exit_texts import ENGINE, source_texts
from tests.page_harness import js, run_page
from tests.test_exits_and_marks import HELD, _book, _engine, _snap
from tests.test_exits_that_could_not_go_out import (
    AT,
    _cycle,
    _Raises,
    _SendsAndNeverFills,
)
from tests.test_held_read_engine import OCC as HR_OCC
from tests.test_held_read_engine import OPEN as HR_OPEN
from tests.test_held_read_engine import (
    Clock,
    Reads,
    build,
    held_read,
    result_of,
)

CYCLE_AT = "2026-09-14T15:01:00+00:00"          # 11:01:00 ET


def _run(tmp_path, body):
    return run_page(body, tmp_path=tmp_path)


# ----------------------------------------------------------------- the real findings, from the real engine
def _not_filling() -> str:
    eng = _engine(_book(), _snap([]), broker=_SendsAndNeverFills(clock=AT))
    for n in range(UNFILLED_EXIT_CYCLES):
        _cycle(eng, n, bid=round(0.95 - 0.01 * n, 2))
    found = [f for f in eng.exit_findings() if f.startswith("EXIT NOT FILLING")]
    assert found, "the premise: the engine wrote an EXIT NOT FILLING finding"
    return found[0]


def _not_sent_standing_sell() -> str:
    eng = _engine(_book(), _snap([]), broker=_Raises("webull: order abc may still be live at the venue and "
                                                      "its state cannot be read", clock=AT))
    for n in range(UNFILLED_EXIT_CYCLES):
        _cycle(eng, n)
    found = [f for f in eng.exit_findings() if f.startswith("EXIT NOT SENT")]
    assert found, "the premise: the engine wrote an EXIT NOT SENT finding"
    return found[0]


def _held_read_findings() -> tuple[str, str]:
    """(the read gave nothing to sell on, the reader raised): both from the real exit stage."""
    clock = Clock()
    reads = Reads(result_of(held_read(bid=7.00, ask=7.20, stamp_age_s=25.0)), clock=clock, delay_s=8.0)
    eng, _pf, _broker, _ = build(reads=reads, clock=clock)
    gave_nothing = [e for e in eng.tick(HR_OPEN).errors if e.startswith("HELD READ:")]
    eng, _pf, _broker, _ = build(reads=Reads(raises=RuntimeError("boom")))
    raised = [e for e in eng.tick(HR_OPEN).errors if e.startswith("HELD READ FAILED:")]
    assert gave_nothing and raised, "the premise: the engine wrote both HELD READ findings"
    return gave_nothing[0], raised[0]


def _shadow_held_read() -> str:
    clock = Clock()
    reads = Reads(result_of(held_read(bid=7.00, ask=7.20, stamp_age_s=25.0)), clock=clock, delay_s=8.0)
    eng, _pf, _broker, _ = build(reads=reads, clock=clock, mode="shadow")
    found = [e for e in eng.tick(HR_OPEN).errors if e.startswith("HELD READ (shadow")]
    assert found, "the premise: the engine writes a shadow-mode HELD READ finding that decides nothing"
    return found[0]


def _cycle_row(errors, *, at=CYCLE_AT, notes=()):
    return {"at": at, "level": "L4", "market_open": True, "news_items": 0, "clusters": 0, "top_confidence": None,
            "candidates": 0, "orders": 0, "rejections": [], "errors": list(errors), "notes": list(notes),
            "truncated": False, "elapsed_s": 5.0, "summary": ""}


def _alerts(tmp_path, cy, *, pos=None, market_open=True):
    return _run(tmp_path, f"""
const D={{st:{{market_open:{js(market_open)}, run_state:"live", live:true}}, dd:{{available:true}},
         wb:{{halted:false}}, mk:{{available:true}}, pos:{js(pos if pos is not None else [])}, cy:{js(cy)}}};
__out=globalAlerts(D).map(a=>({{head:a.head, cls:a.cls, text:a.text}}));
""")


def _stuck(alerts):
    return [a for a in alerts if a["head"] in ("EXIT NOT GOING OUT", "HELD READ GAVE NOTHING")]


def _after_the_symbol(finding: str, occ: str) -> str:
    """The engine's own words after the contract symbol (the page draws the contract as '$300 put Dec 18')."""
    return finding.split(occ, 1)[1].strip()[:60]


# ====================================================== the mistake: a stuck exit with no words on the page
def test_an_exit_not_filling_finding_was_not_drawn_on_the_page(tmp_path):
    finding = _not_filling()
    alerts = _stuck(_alerts(tmp_path, [_cycle_row([finding])]))
    assert len(alerts) == 1, alerts
    assert alerts[0]["cls"] == "dead", "an exit order placed and cancelled 3 cycles running is a red alert"
    assert _after_the_symbol(finding, HELD) in alerts[0]["text"], alerts
    assert "$" in alerts[0]["text"] and HELD not in alerts[0]["text"], "the contract is named the way the page names it"
    assert "11:01:00 ET" in alerts[0]["text"], "a finding must say which cycle it comes from (it can be stale)"


def test_an_exit_not_sent_finding_was_not_drawn_on_the_page(tmp_path):
    finding = _not_sent_standing_sell()
    alerts = _stuck(_alerts(tmp_path, [_cycle_row([finding])]))
    assert len(alerts) == 1, alerts
    assert alerts[0]["cls"] == "dead"
    assert _after_the_symbol(finding, HELD) in alerts[0]["text"], alerts
    assert "11:01:00 ET" in alerts[0]["text"]


def test_a_held_read_that_gave_nothing_was_not_drawn_on_the_page(tmp_path):
    gave_nothing, raised = _held_read_findings()
    for finding in (gave_nothing, raised):
        alerts = _stuck(_alerts(tmp_path, [_cycle_row([finding])]))
        assert len(alerts) == 1, (finding, alerts)
        assert alerts[0]["head"] == "HELD READ GAVE NOTHING"
        assert alerts[0]["cls"] == "warn", "no price to sell on is amber: the rules have not asked to sell"
    assert _after_the_symbol(gave_nothing, HR_OCC) in _stuck(_alerts(tmp_path, [_cycle_row([gave_nothing])]))[0]["text"]


def test_a_stuck_exit_finding_was_drawn_after_the_close_without_its_cycle_time_going_stale(tmp_path):
    """After the close a lot that could not be sold is still open and still at risk, so the finding stays; it
    carries the cycle time, so an old finding reads as old."""
    finding = _not_filling()
    alerts = _stuck(_alerts(tmp_path, [_cycle_row([finding])], market_open=False))
    assert len(alerts) == 1 and "11:01:00 ET" in alerts[0]["text"], alerts


def test_an_engine_text_was_drawn_as_markup(tmp_path):
    hostile = "EXIT NOT SENT: TSLA261218P00300000 -- <img src=x onerror=alert(1)> Latest reason: <b>x</b>."
    out = _run(tmp_path, f"""
const D={{st:{{market_open:true, run_state:"live", live:true}}, dd:{{available:true}}, wb:{{halted:false}},
         mk:{{available:true}}, pos:[], cy:{js([_cycle_row([hostile])])}}};
stripItems=globalAlerts(D); stripWatch=null; paintStrip();
__out=__els["gstrip"].innerHTML;
""")
    assert "<img" not in out and "<b>x</b>" not in out, out
    assert "&lt;img" in out


# ================================================ the row line for the lot that is stuck
def test_a_held_lot_with_a_stuck_exit_had_no_line_on_its_row(tmp_path):
    finding = _not_filling()
    other = "TSLA261030C00400000"
    rows = [{"symbol": HELD, "quantity": 1, "dte": 3, "cost_basis": 228.0, "bought_at": 2.28, "mark": 1.0,
             "unrealised": -128.0, "venue": "webull", "hours_held": 2.0, "max_hold_hours": 1.0,
             "target_price": 3.0, "target_fraction": 0.3, "stop_price": 1.0, "stop_fraction": 0.5,
             "progress": 0.0, "strategy": "opening_drive", "exit_reason": "hold", "exit_detail": "holding"},
            {"symbol": other, "quantity": 1, "dte": 40, "cost_basis": 900.0, "bought_at": 9.0, "mark": 9.1,
             "unrealised": 10.0, "venue": "webull", "hours_held": 2.0, "max_hold_hours": None,
             "target_price": 10.35, "target_fraction": 0.15, "stop_price": 7.2, "stop_fraction": 0.2,
             "progress": 0.1, "strategy": "long_term", "exit_reason": "hold", "exit_detail": "holding"}]
    out = _run(tmp_path, f"""
renderPositions({js(rows)}, {{available:true}}, null, null, null, {js([_cycle_row([finding])])});
__out=__els["positions"].innerHTML;
""")
    lines = re.findall(r'<tr class="bs-HELD"><td colspan="9"[^>]*>.*?</td></tr>', out, re.S)
    assert len(lines) == 1, lines
    assert _after_the_symbol(finding, HELD) in lines[0] and "EXIT NOT FILLING" in lines[0], lines[0]
    assert "11:01:00 ET" in lines[0]
    # the other lot, which has no finding, is not given one
    assert "$400 call" not in lines[0]


# ========================================== the other direction: a healthy cycle raises nothing
def test_a_healthy_cycle_note_raised_the_stuck_exit_alert(tmp_path):
    """The notes the engine writes on a healthy cycle (its own routine list), a shadow-mode held read (it decides
    nothing), the engine's other exit-stage findings and a lot priced off a working held read raise none."""
    healthy = [stem + "x" for stem in ROUTINE_CYCLE_NOTES if isinstance(stem, str)]
    others = [_shadow_held_read(),
              "MANUAL SALE: TSLA261218P00300000 is priced off a quote 40s old, older than the 30s the exit rules accept.",
              "BOOK SHORT: this book holds -1 TSLA261218P00300000 at webull.",
              "HELD ON A STALE BOOK: TSLA261218P00300000 is marked and would be sold off a quote 200s old."]
    priced = {"symbol": HELD, "exit_reason": "hold", "exit_detail": "holding | priced off webull held read 7s measured"}
    alerts = _stuck(_alerts(tmp_path, [_cycle_row(others, notes=healthy)], pos=[priced]))
    assert alerts == [], alerts


def test_a_held_read_finding_was_drawn_twice_for_a_lot_the_blocked_alert_already_names(tmp_path):
    """Inside the session UIS-5 draws a long_term lot whose own exit text says no fresh printed bid. The held read
    that gave nothing for that same lot is the same fact; it is not drawn a second time on the strip. After the
    close UIS-5 is not drawn, so the held read finding stays."""
    from tests.p21_exit_texts import blocked_openings
    gave_nothing, _ = _held_read_findings()
    blocked = {"symbol": HR_OCC, "exit_reason": "hold", "exit_detail": blocked_openings()["plain"]}
    inside = _alerts(tmp_path, [_cycle_row([gave_nothing])], pos=[blocked], market_open=True)
    assert [a["head"] for a in inside if a["head"] == "A HELD LOT CANNOT BE SOLD NOW"], "the premise: UIS-5 fired"
    assert _stuck(inside) == [], inside
    after = _alerts(tmp_path, [_cycle_row([gave_nothing])], pos=[blocked], market_open=False)
    assert len(_stuck(after)) == 1, after


def test_an_old_cycles_finding_was_drawn_as_current(tmp_path):
    """The counters behind EXIT NOT FILLING reset when the lot leaves or fills: only the newest cycle's findings
    are current. `/api/cycles` is newest first; the page reads the newest by its own time, not by position."""
    finding = _not_filling()
    newest_clean = _cycle_row([], at="2026-09-14T15:02:00+00:00")
    older_stuck = _cycle_row([finding], at="2026-09-14T15:01:00+00:00")
    assert _stuck(_alerts(tmp_path, [newest_clean, older_stuck])) == []
    assert _stuck(_alerts(tmp_path, [older_stuck, newest_clean])) == [], "order must not matter"
    assert len(_stuck(_alerts(tmp_path, [older_stuck]))) == 1


def test_a_cycle_list_that_did_not_answer_raised_no_stuck_exit_alert(tmp_path):
    assert _stuck(_alerts(tmp_path, None)) == []
    assert _stuck(_alerts(tmp_path, [])) == []


def test_the_page_matched_a_stem_the_engine_no_longer_writes():
    """The page's stems are read off the page and checked against every leading phrase the engine writes: a
    rename in `engine.py` fails here, not on a live Monday with a lot stuck and nothing on the page."""
    page = (Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "static" / "index.html").read_text(
        encoding="utf-8")
    block = re.search(r"const STUCK_EXIT_FINDINGS=\[(.*?)\];", page, re.S)
    assert block, "the page has no STUCK_EXIT_FINDINGS list"
    stems = re.findall(r"stem:\"([^\"]+)\"", block.group(1))
    assert stems, "no stems in the page's list"
    written = set(source_texts(ENGINE))
    for stem in stems:
        assert any(t.startswith(stem) for t in written), f"the engine no longer writes {stem!r}"


def test_the_page_added_a_control_for_stuck_exits():
    """Display only: no new button, form, input, method or request body (CLAUDE.md section 7)."""
    page = (Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "static" / "index.html").read_text(
        encoding="utf-8")
    block = re.search(r"const STUCK_EXIT_FINDINGS=.*?function stuckExitRowHtml\(.*?\n}\n", page, re.S)
    assert block, "the page's stuck-exit code was not found"
    for forbidden in ("<button", "<form", "<input", "method:", "body:", "headers:", "fetch("):
        assert forbidden not in block.group(0), forbidden


@pytest.mark.parametrize("name", ["EXIT NOT FILLING", "EXIT NOT SENT", "HELD READ FAILED", "HELD READ"])
def test_every_stuck_exit_stem_is_in_the_page_list(name):
    page = (Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "static" / "index.html").read_text(
        encoding="utf-8")
    assert f'stem:"{name}"' in page, name



def test_a_stuck_exit_row_line_was_drawn_as_markup(tmp_path):
    """W7 (REVIEW.md): two mutants survived, `esc()` removed from the row line's text and from its title (the cycle-alert
    strip had a markup test; the row line did not). The hostile finding carries a tag in its words and a quote that would
    close the title attribute."""
    hostile = (f"EXIT NOT SENT: {HELD} -- <img src=x onerror=alert(1)> Latest reason: <b>x</b> \"><i>t</i>.")
    rows = [{"symbol": HELD, "quantity": 1, "dte": 3, "cost_basis": 228.0, "bought_at": 2.28, "mark": 1.0,
             "unrealised": -128.0, "venue": "webull", "hours_held": 2.0, "max_hold_hours": 1.0,
             "target_price": 3.0, "target_fraction": 0.3, "stop_price": 1.0, "stop_fraction": 0.5,
             "progress": 0.0, "strategy": "opening_drive", "exit_reason": "hold", "exit_detail": "holding"}]
    out = _run(tmp_path, f"""
renderPositions({js(rows)}, {{available:true}}, null, null, null, {js([_cycle_row([hostile])])});
__out=__els["positions"].innerHTML;
""")
    line = re.findall(r'<tr class="bs-HELD"><td colspan="9"[^>]*>.*?</td></tr>', out, re.S)
    assert line and "EXIT NOT SENT" in line[0], "the premise: the finding was drawn on the lot's row"
    for markup in ("<img", "<b>x</b>", "<i>t</i>"):
        assert markup not in out, f"{markup} reached the page as markup"
    assert "&lt;img" in line[0], "the words were not escaped"
    assert 'title="EXIT NOT SENT' in line[0] and "&quot;" in line[0].split('title="', 1)[1].split(">", 1)[0], \
        "the hover text was not escaped (a quote closed the attribute)"
