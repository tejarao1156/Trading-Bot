"""The signal line never appeared (UI-7, SIG-1).

`cycleDetail` showed the first ERROR cut at 40 characters, or else the first
NOTE cut at 48, with its full text nowhere and no title. The signal desk's line
is filed as a note, so a check that also carried an error never showed it. Live,
the last in-session check had one error ("no news cluster above the 40%
floor...") and the 278-character, 10-entry line was invisible. It comes once per
in-session check (363 times on 28 Sep, none after 15:39:50 ET), so the page needs
the LATEST line and its age, not "this check's line".

The line is taken from the producer itself, through ``tbot.app._make_proposer``,
as ``tests/test_web.py`` does: a copied string would agree with the test for ever
while the producer drifted.
"""
import datetime as dt
import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from freezegun import freeze_time

from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.shadow_learning.compute.signal_desk import LIVE_SIGNALS
from tbot.web.api import DashboardState, _desk_entries, _signal_label, create_app
from tests.page_harness import js, run_page
from tests.test_web import _signal_desk_entries

CFG = {"symbol": "TSLA", "capital": 5000.0, "max_position_fraction": 0.25,
       "max_cost_per_contract": 150, "learning_mode": True,
       "learning_act_threshold": 0.40}
T0 = dt.datetime(2026, 9, 28, 15, 38, 50, tzinfo=ET)
LONG_ERROR = ("no news cluster above the 40% floor, so no candidate was formed and "
              "nothing was proposed this check")


def _check(offset_min: int, *errors: str) -> CycleResult:
    return CycleResult(at=T0 + dt.timedelta(minutes=offset_min), level=Level.L4_FULL,
                       market_open=True, errors=list(errors))


def _signal():
    row = SimpleNamespace(occ_symbol="TSLA260930C00350000", strike=350.0, right="C",
                          expiry=dt.date(2026, 9, 30), dte=2, cost=205.0)
    return SimpleNamespace(
        row=row, direction="up", confidence=0.6, news_factor=0.8,
        conviction_factor=1.0, flow_factor=0.85, precedent_factor=1.0,
        regime_factor=1.0, data_factor=0.9, carried_by="news", agreement=1,
        action="buy", quantity=1, reasons=[], blockers=[], is_actionable=True)


def _state(*checks, ranked=False) -> DashboardState:
    st = DashboardState(config=dict(CFG))
    if ranked:
        st.signals, st.signals_at, st.signals_threshold = [_signal()], T0, 0.40
    for i, c in enumerate(checks):
        last = i == len(checks) - 1
        if last:
            st.publish_cycle(c, marks={}, snapshot=None, clusters=[])
        else:
            st.record_cycle(c)
    return st


def _draw(tmp_path, desk, *, ranked=False, market_open=None, cycle_s=60):
    body = ({"available": True, "threshold": 0.4, "actionable": 1, "signals": [
        {"strike": 350, "right": "C", "dte": 2, "direction": "up", "confidence": 0.6,
         "actionable": True, "blockers": [], "action": "buy", "carried_by": "news"}]}
            if ranked else {"available": False, "note": "nothing ranked"})
    if desk is not None:
        body["desk"] = desk
    return run_page(f"renderSignals({js(body)}, {js(market_open)}, {js(cycle_s)});"
                    " __out=__els['deskline'].innerHTML;", tmp_path=tmp_path)


def test_the_cycles_panel_hid_the_signal_desk_line_behind_a_forty_character_error(
        monkeypatch, tmp_path):
    (line,) = _signal_desk_entries(monkeypatch, {}, crash=False)
    assert line.startswith("signal desk: ") and len(line) > 100, "premise"
    older, newest = _check(-3, line), _check(0, LONG_ERROR, line)
    for ranked in (False, True):
        st = _state(older, newest, ranked=ranked)
        client = TestClient(create_app(st))
        client.get("/api/signals")              # warm every lazy import outside the clock
        with freeze_time((T0 + dt.timedelta(minutes=5)).astimezone(dt.UTC)):
            body = client.get("/api/signals").json()
        assert body["available"] is ranked
        desk = body["desk"]
        assert desk["line"] == line, "the desk line is not served whole"
        assert len(desk["entries"]) == 2 * len(LIVE_SIGNALS) == 10
        assert all(e["label"] and e["label"] != e["tag"] for e in desk["entries"])
        # The age is the time since the NEWEST report (T0), read against the
        # clock: 300 s, not 0.0, not None, and not the older check's 480 s.
        assert desk["cycles_scanned"] == 2
        assert desk["age_s"] == pytest.approx(300.0, abs=1.0), desk["age_s"]
        assert dt.datetime.fromisoformat(desk["at"]) == T0
        assert dt.datetime.fromisoformat(desk["oldest_scanned_at"]) == older.at
        # The page: every entry's label appears, in BOTH branches of renderSignals.
        html = _draw(tmp_path, desk, ranked=ranked)
        for entry in desk["entries"]:
            assert entry["label"] in html, (ranked, entry["label"])
        assert "as the bot wrote it" in html
        assert "What each signal read" in html and "ET" in html

    # The cycle log's cell: 120 characters cut at 80 with a visible ellipsis, the
    # whole thing in the title, and the count of what else the check carried.
    long = "e" * 120
    out = run_page(f"""
const d=cycleDetail({{errors:[{js(long)}], notes:[{js(line)}], rejections:[]}});
__out={{kind:d.kind, html:d.html}};""", tmp_path=tmp_path)
    assert out["kind"] == "error"
    visible = re.search(r">(e+…?)</span>", out["html"]).group(1)
    assert visible == "e" * 80 + "…", "not cut at 80 with a visible ellipsis"
    assert f'title="{long} | ' in out["html"], "the full text is not in the title"
    assert "+1 more" in out["html"]
    assert "var(--bad)" in out["html"]


def test_every_signal_the_desk_reads_has_a_plain_name():
    for name in LIVE_SIGNALS:
        for tag in (name, f"{name}_inverted"):
            label = _signal_label(tag)
            assert label and label != tag, f"{tag} shows as itself"
    assert _signal_label("mean_reversion_inverted") == "Pull-back (RSI), reversed"
    assert _signal_label("a_signal_added_tomorrow") == "a_signal_added_tomorrow"


def test_the_producers_own_formats_are_parsed_on_the_server_and_none_is_dropped():
    line = ("signal desk: conviction: up 0.31 (<0.40); conviction_inverted: no view; "
            "momentum: off; mean_reversion: up 0.44 (held: re-fire waits 30 min); "
            "macd_cross: down 0.52; negative_gamma: error (RuntimeError); "
            "negative_gamma: pricing error (KeyError); macd_cross_inverted: unclear")
    got = {(e["tag"], e["state"] or e["direction"]): e for e in _desk_entries(line)}
    conv = got[("conviction", "up")]
    assert (conv["score"], conv["bar"], conv["cleared"]) == (0.31, 0.40, False)
    held = got[("mean_reversion", "up")]
    assert held["cleared"] is True and held["held"] == "re-fire waits 30 min"
    assert got[("macd_cross", "down")]["cleared"] is True
    assert got[("momentum", "off")]["direction"] is None
    assert got[("conviction_inverted", "no view")]["label"].endswith(", reversed")
    assert ("negative_gamma", "error (RuntimeError)") in got
    assert ("negative_gamma", "pricing error (KeyError)") in got
    # An entry the parser does not know is shown raw, never dropped.
    assert got[("macd_cross_inverted", "unclear")]["state"] == "unclear"
    assert len(_desk_entries(line)) == 8
    # The paper-only prefix carries free text with a colon and a semicolon of its own.
    gated = ("signal desk (paper-only, money-gated: no real money: yet; really): "
             "conviction: up 0.31 (<0.40); momentum: off")
    assert [e["tag"] for e in _desk_entries(gated)] == ["conviction", "momentum"]


def test_a_desk_crash_after_the_last_report_left_the_old_line_looking_current(
        monkeypatch, tmp_path):
    (line,) = _signal_desk_entries(monkeypatch, {}, crash=False)
    crash = "signal desk crashed: RuntimeError"
    st = _state(_check(-6, line), _check(-3, LONG_ERROR), _check(0, crash))
    desk = TestClient(create_app(st)).get("/api/signals").json()["desk"]
    assert desk["line"] == line and desk["line"].startswith("signal desk: ")
    assert "crashed" not in desk["line"], "the crash was shown AS the line"
    assert desk["crash"]["error"] == "RuntimeError"
    html = _draw(tmp_path, desk)
    assert "The signal step crashed" in html and "RuntimeError" in html
    assert "the report below is older" in html and "var(--bad)" in html
    # A crash OLDER than the line is history: not reported.
    st = _state(_check(-6, crash), _check(0, line))
    assert TestClient(create_app(st)).get("/api/signals").json()["desk"]["crash"] is None


def test_the_signal_block_stayed_calm_while_the_market_was_open_and_the_line_was_old(
        tmp_path):
    desk = {"line": "signal desk: conviction: up 0.31 (<0.40)", "at": T0.isoformat(),
            "age_s": 300.0, "crash": None, "cycles_scanned": 4,
            "oldest_scanned_at": T0.isoformat(),
            "entries": [{"tag": "conviction", "label": "News strength",
                         "direction": "up", "score": 0.31, "bar": 0.40,
                         "cleared": False, "state": None, "held": None}]}
    open_old = _draw(tmp_path, desk, market_open=True, cycle_s=60)
    assert "not current" in open_old and 'class="cap warn"' in open_old
    fresh = _draw(tmp_path, {**desk, "age_s": 30.0}, market_open=True, cycle_s=60)
    assert "not current" not in fresh and "warn" not in fresh
    closed_old = _draw(tmp_path, desk, market_open=False)
    assert "signals read only while the market is open" in closed_old
    assert "warn" not in closed_old, "an old line after the close is normal, not an alarm"
    assert "News strength" in fresh and "up 31% (bar 40%)" in fresh


def test_no_line_held_says_how_much_was_looked_at(tmp_path):
    st = _state(_check(-3, LONG_ERROR), _check(0, LONG_ERROR))
    desk = TestClient(create_app(st)).get("/api/signals").json()["desk"]
    assert desk["line"] is None and desk["entries"] == [] and desk["cycles_scanned"] == 2
    html = _draw(tmp_path, desk)
    assert "No signal report in the 2 checks this process holds" in html
    assert "while the market is open" in html


def test_a_failed_signals_read_was_drawn_as_nothing_ranked(tmp_path):
    out = run_page("renderSignals(null); __out={t:__els['signals'].innerHTML,"
                   " d:__els['deskline'].innerHTML, g:__els['t-signals'].textContent};",
                   tmp_path=tmp_path)
    assert "did not answer" in out["t"] and "nothing ranked" not in out["t"]
    assert "did not answer" in out["d"]
    assert out["g"] == "no reading"
    # And a process that does not serve `desk` yet says so instead of going quiet.
    assert "not served by this process yet" in _draw(tmp_path, None)


def test_the_normal_cycle_notes_are_untouched():
    """The routine-note list stays byte for byte (two other tests pin it).

    Moved at the wave-2 join (21 Nov 2026, join fix E): W2-MONEY's hunk H7 (GA-B1 / M-4, applied to
    ``web/api.py``) added seven routine stems after the three this test guarded, so the list is ten
    long and this pin read the old three-item tuple. It still guards what it guarded: the three
    original stems stay FIRST and byte for byte, so the desk's own routine notes are still hidden and
    ``"signal desk crashed: ..."`` still is not. It now also names the seven H7 stems exactly, in
    order, so a stem added, dropped or reworded without a decision fails here (the list is the
    engine's own: ``tests/test_p21w2_hunks_h7.py`` keeps the two lists equal). Since the wave-3 join it also names
    the four stems of plan row 16 (W3-MONEY-B), after the ten."""
    from tbot.web.api import NORMAL_CYCLE_NOTES

    assert NORMAL_CYCLE_NOTES[:3] == ("inside the session-end flatten window",
                                      "signal desk: ", "signal desk (paper-only")
    assert NORMAL_CYCLE_NOTES[3:10] == ("no news cluster above the",
                                        "expiries read cheap only because of",
                                        "would have vetoed this",
                                        "long_term: proposed ",
                                        "long_term: not ordered, ",
                                        "long_term: no order, ",
                                        "long_term: no contract")
    # Wave 3 (22 Nov 2026, join fix L): W3-MONEY-B's hunk (plan row 16, LONG-TERM-ENTRY-READ) added the four routine
    # notes of the entry read and its re-send after them, the same four the engine lists in ROUTINE_CYCLE_NOTES. The
    # fault text "ENTRY READ FAILED:" is not one of them: it stays red on purpose.
    assert NORMAL_CYCLE_NOTES[10:14] == ("long_term: entry read gave nothing, priced off the chain row",
                                         "long_term: refused on the fresh quote",
                                         "long_term: re-send after a cancel with no fill",
                                         "long_term: re-send not sent")
    # 24 Nov 2026 (LONG-TERM-PROFIT-FLOOR fix round): the pause after a floor sale is a fifteenth routine note, after the fourteen.
    assert NORMAL_CYCLE_NOTES[14] == "long_term: paused, a lot was sold by the profit floor"
    # 24 Nov 2026 (LONG-TERM-STOP-COUNT): the two notes of the stop gate (the halt after N stops in a day, the pause after a stop) are
    # the sixteenth and seventeenth routine notes, after the floor's. Both keys ship at 0 (off), so the notes appear only once a row is set.
    assert NORMAL_CYCLE_NOTES[15:17] == ("long_term: halted for the day, ", "long_term: paused, a lot was stopped out ")
    # 6 Dec 2026 (G-W, the F2 entry gate): the F2 gate's refusal-and-pass note is an eighteenth routine note, after the stop gate's two. Its fault text
    # `F2 GATE FAILED` is NOT listed (red on purpose; `tests/test_long_term_f2_gate_wiring.py` pins that).
    assert NORMAL_CYCLE_NOTES[17:] == ("long_term: F2 gate: ",)
    assert len(NORMAL_CYCLE_NOTES) == 18
    assert not any(note.startswith("ENTRY READ FAILED") for note in NORMAL_CYCLE_NOTES)
