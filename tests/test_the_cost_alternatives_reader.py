"""The cost alternatives had a writer and no reader (UI-2b, CA-1).

``scripts/cost_alternatives_report.py`` writes ``~/.trading-bot/cost_alternatives.json``
by hand once after the close. This is the reader: ``GET /api/cost_alternatives`` and
a panel in the Learning tab. It reads that one file, draws what is in it with the
file's own "as of", and recommends nothing -- the research's own verdict is to keep
the single option as the control and gather the sample.

Every test is named after the way it goes wrong.
"""
from __future__ import annotations

import ast
import copy
import datetime as dt
import json
import pathlib
import re

import pytest

from tbot.research import cost_alternatives as ca
from tbot.web import api as api_mod
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page
from tests.test_dashboard_render import INDEX, fetched_paths, script_source
from tests.test_no_control_exists_anywhere_on_the_page import violations
from tests.ui2b_support import cost_alt_missing

pytest.importorskip("fastapi")

NOW = dt.datetime(2026, 10, 2, 22, 0, tzinfo=dt.UTC)       # Fri 2 Oct, 18:00 ET: after the close
FRESH = "2026-10-02T20:30:00+00:00"                      # 16:30 ET, after that day's close
OLD = "2026-10-01T21:00:00+00:00"                        # before Friday's close


def doc(generated_at=FRESH, **over):
    summary = ca.summarise([])
    single = summary["structures"]["single_191"]
    single.update(entries=11, built=11)
    single["real_exit"].update(
        n=9, independent_n=5, total_usd=-56.32,
        per_session=[{"market_date": "2026-09-28", "n": 6, "total_usd": -31.72, "sign": "-"},
                     {"market_date": "2026-09-29", "n": 3, "total_usd": -24.60, "sign": "-"}])
    single["holds"]["60"].update(
        n_priced_fresh=9, n_full_hold=7, excluded_cut_by_flatten=2, independent_n=4,
        mean_pnl_usd=-3.12, per_session=[{"market_date": "2026-09-28", "n": 4,
                                          "total_usd": -9.0, "sign": "-"}],
        carry={"n": 7, "mean": {"pnl": -3.12, "direction": -1.5, "carry": -1.62,
                                "bid_ask": -1.4, "fees": -0.12, "time_and_vol": -0.1},
               "per_session": [], "move_to_pay_usd": 0.45, "derived": True})
    summary.update(independent_n=5, sessions=2)
    body = {"schema": ca.SCHEMA_VERSION, "generated_at": generated_at,
            "as_of_market_date": "2026-10-01", "venue": "webull", "source": "webull_chain",
            "price_basis": "recorded", "combo_execution": ca.COMBO_EXECUTION,
            "rule": {}, "control_budget_usd": 191.0,
            "notes": ["2 drive round trip(s) were not real webull trips"],
            "summary": summary, "records": []}
    body.update(over)
    return body


def write(tmp_path, body):
    (tmp_path / "cost_alternatives.json").write_text(
        body if isinstance(body, str) else json.dumps(body))


def served(tmp_path, now=NOW):
    state = DashboardState(config={"data_dir": str(tmp_path)})
    return api_mod._cost_alternatives_payload(state, now)


def drawn(payload, tmp_path, what="__els['costalt'].innerHTML"):
    return run_page(f"""
      renderCostAlt({js(payload)});
      __out={{html:{what}, asof:__els['costalt-asof'].textContent,
              cls:__els['costalt-asof'].className, tag:__els['t-costalt'].textContent,
              note:__els['costalt-note'].textContent}};
    """, tmp_path=tmp_path)


# ------------------------------------------------------------ not produced / unreadable
def test_a_missing_cost_alternatives_report_was_drawn_as_a_table_of_zeros(tmp_path):
    body = served(tmp_path)                       # no file in the directory
    assert body["available"] is False and body["status"] == "not_produced"
    assert body["structures"] is None
    out = drawn(body, tmp_path)
    assert "Not produced yet" in out["html"] and "<table" not in out["html"]
    assert "not a table of zeros" in out["asof"]
    assert out["tag"] == "not produced yet"


@pytest.mark.parametrize("content", [
    "{ this is not json",
    json.dumps({"schema": 99, "summary": {"structures": {}}}),
    json.dumps({"schema": ca.SCHEMA_VERSION, "summary": {"structures": "nope"}}),
    json.dumps([1, 2, 3]),
], ids=["not-json", "wrong-schema", "wrong-shape", "a-list"])
def test_an_unreadable_cost_alternatives_report_was_drawn_as_no_data(tmp_path, content):
    write(tmp_path, content)
    body = served(tmp_path)
    assert body["available"] is False and body["status"] == "unreadable"
    assert body["structures"] is None
    out = drawn(body, tmp_path)
    assert "Could not be read" in out["html"] and "<table" not in out["html"]
    assert out["tag"] == "could not be read"


def test_a_cost_alternatives_read_that_failed_did_not_answer_as_none(tmp_path):
    out = drawn(None, tmp_path)
    assert "did not answer" in out["html"] and "nothing here is current" in out["html"]
    assert out["tag"] == "no reading"


# ------------------------------------------------------------ stale
def test_a_stale_cost_alternatives_report_looked_current(tmp_path):
    """The report is written by hand once after the close. One written before the last
    close is a day behind the bot, and says so in the caption."""
    write(tmp_path, doc(OLD))
    old = served(tmp_path)
    write(tmp_path, doc(FRESH))
    new = served(tmp_path)
    assert old["stale"] is True and new["stale"] is False
    assert old["stale_reason"] and new["stale_reason"] is None
    write(tmp_path, doc(None))
    assert served(tmp_path)["stale"] is True, "a report with no time of writing was called current"

    stale = drawn(old, tmp_path)
    fresh = drawn(new, tmp_path)
    assert "NOT CURRENT" in stale["asof"] and "warn" in stale["cls"]
    assert "NOT CURRENT" not in fresh["asof"] and "warn" not in fresh["cls"]
    assert "Report written" in fresh["asof"] and "ago" in fresh["asof"]
    assert "2026-10-01" in fresh["asof"], "the report's own as-of date was not shown"


# ------------------------------------------------------------ floors
def test_cost_alternatives_below_the_floors_were_not_labelled_insufficient(tmp_path, monkeypatch):
    write(tmp_path, doc())
    # Clearing ONE floor is not clearing the floors, whichever one it is (the report has
    # 5 independent windows over 2 sessions): this is what the label is made of.
    for windows, sessions in ((5, 10), (30, 2)):
        assert set(labels(tmp_path, monkeypatch, windows, sessions)) == {"INSUFFICIENT"}, \
            f"{windows} windows over {sessions} sessions: one floor met was called enough"
    monkeypatch.undo()
    body = served(tmp_path)
    assert body["label"] == "INSUFFICIENT"
    assert {s["label"] for s in body["structures"]} == {"INSUFFICIENT"}
    out = drawn(body, tmp_path)
    assert out["html"].count("INSUFFICIENT") >= 5
    assert "A description, not a finding" in out["html"]


def labels(tmp_path, monkeypatch, windows, sessions):
    """The overall, the control's and the control's 60-minute hold's labels when the
    floors are ``windows`` independent windows and ``sessions`` sessions. The report
    has 5 windows over 2 sessions overall and 4 windows over 1 session for the hold."""
    monkeypatch.setattr(ca, "GATE_WINDOWS", windows)
    monkeypatch.setattr(ca, "GATE_SESSIONS", sessions)
    body = served(tmp_path)
    single = next(s for s in body["structures"] if s["name"] == "single_191")
    hold = next(h for h in single["holds"] if h["minutes"] == 60)
    return body["label"], single["label"], hold["label"]


@pytest.mark.parametrize("windows,sessions,expected", [
    (5, 2, ("AT_FLOOR", "AT_FLOOR", "INSUFFICIENT")),
    (5, 3, ("INSUFFICIENT",) * 3),         # the windows are enough, the sessions are not
    (6, 2, ("INSUFFICIENT",) * 3),         # the sessions are enough, the windows are not
    (4, 1, ("AT_FLOOR",) * 3),             # both met everywhere, to the unit
    (4, 2, ("AT_FLOOR", "AT_FLOOR", "INSUFFICIENT")),   # the hold: windows met, 1 session of 2
    (5, 1, ("AT_FLOOR", "AT_FLOOR", "INSUFFICIENT")),   # the hold: sessions met, 4 windows of 5
])
def test_a_cost_alternative_met_one_floor_and_was_called_at_the_floor(
        tmp_path, monkeypatch, windows, sessions, expected):
    """The label turns on BOTH floors, at the overall, structure and hold levels: an
    arm with enough windows over too few sessions is still INSUFFICIENT, and the other
    way round."""
    write(tmp_path, doc())
    assert labels(tmp_path, monkeypatch, windows, sessions) == expected


def test_the_cost_alternatives_floors_were_retyped_instead_of_imported(tmp_path, monkeypatch):
    write(tmp_path, doc())
    monkeypatch.setattr(ca, "GATE_WINDOWS", 5)
    monkeypatch.setattr(ca, "GATE_SESSIONS", 2)
    body = served(tmp_path)
    assert body["floors"] == {"windows": 5, "sessions": 2}
    single = next(s for s in body["structures"] if s["name"] == "single_191")
    assert single["label"] == "AT_FLOOR", "5 windows over 2 sessions is the patched floor"
    # Either floor patched one past what the report has leaves it below the floor: both
    # constants are the ones read, and neither is dropped from the label.
    assert labels(tmp_path, monkeypatch, 6, 2)[1] == "INSUFFICIENT", "the windows floor is not read"
    assert labels(tmp_path, monkeypatch, 5, 3)[1] == "INSUFFICIENT", "the sessions floor is not read"
    tree = ast.parse(pathlib.Path(api_mod.__file__).read_text())
    typed = [n.value for fn in ast.walk(tree)
             if isinstance(fn, ast.FunctionDef) and fn.name == "_cost_alternatives_payload"
             for n in ast.walk(fn)
             if isinstance(n, ast.Constant) and n.value in (30, 10) and not isinstance(n.value, bool)]
    assert not typed, f"a floor is typed in the cost-alternatives reader: {typed}"


# ------------------------------------------------------------ unknown is not zero
def test_an_unknown_cost_alternative_figure_was_drawn_as_zero_dollars(tmp_path):
    """A report with nothing priced sums an empty list to 0. That is no total, and an
    absent mean or carry is unknown, never $0.00."""
    write(tmp_path, doc())
    body = served(tmp_path)
    spread = next(s for s in body["structures"] if s["name"] == "spread_on_191pick")
    assert spread["total_usd"] is None, "an empty sum was served as a measured break-even"
    out = drawn(body, tmp_path)
    assert "$0.00" not in out["html"] and "+$0" not in out["html"]
    assert out["html"].count("unknown") >= 4
    assert "-$56.32" in out["html"] and "-$3.12" in out["html"], "dollars lost their cents"


# ------------------------------------------------------------ what is drawn
def test_the_cost_alternatives_panel_dropped_the_tier_labels(tmp_path):
    write(tmp_path, doc())
    out = drawn(served(tmp_path), tmp_path)["html"]
    assert "webull_chain" in out and "recorded" in out
    assert f"Spreads are priced {ca.COMBO_EXECUTION}" in out, "the header lost the combo-order label"
    for name, label in (("single_191", ca.SINGLE_EXECUTION),
                        ("spread_on_191pick", ca.COMBO_EXECUTION),
                        ("spread_budget_matched", ca.COMBO_EXECUTION)):
        heading = re.search(rf"<h4>{name} (.*?)</h4>", out, re.S)
        assert heading and label in heading.group(1), f"{name} is drawn without its execution label"
    assert "derived" in out, "the carry decomposition was drawn without saying it is derived"


def test_a_cost_alternatives_total_was_drawn_without_its_independent_count(tmp_path):
    write(tmp_path, doc())
    out = drawn(served(tmp_path), tmp_path)["html"]
    cell = re.search(r"-\$56\.32.*?</td>", out, re.S).group(0)
    assert "5 independent windows" in cell, "a total stood alone"
    assert "09-28 - (6)" in cell and "09-29 - (3)" in cell, "per-session signs are missing"
    assert "bid-ask -$1.40" in out and "time and volatility -$0.10" in out
    assert "the direction term -$1.50 is removed" in out
    assert "move to pay $0.45" in out


def test_the_cost_alternatives_panel_recommended_something(tmp_path):
    """The research's verdict is to keep the control. Nothing on the panel may tell
    the reader to buy, switch, prefer or adopt a structure."""
    write(tmp_path, doc())
    body = served(tmp_path)
    out = drawn(body, tmp_path)
    text = (out["html"] + " " + out["asof"] + " " + out["note"]).lower()
    for word in ("recommend", "should ", "you ought", "switch to", "better than", "worth buying",
                 "prefer", "adopt", "we suggest", "go with"):
        assert word not in text, f"the panel says {word!r}"
    assert "verdict" not in json.dumps(body).lower(), "the report's own verdict text was passed on"


# ------------------------------------------------------------ reader / writer
def test_every_cost_alternatives_figure_the_endpoint_serves_has_a_reader_in_the_page(tmp_path):
    """The sibling of ``test_every_endpoint_the_api_serves_has_a_reader_in_the_page``:
    the endpoint is fetched, and every leaf it serves is read by the renderer."""
    # Layout C, group 1, step 8 (26 Nov 2026, his answer 9): the page stopped reading this route (nothing draws it); the renderer stays
    # defined, so the check of what it reads of each leaf stays.
    assert not any(u.startswith("/api/data/cost_alternatives") for u in fetched_paths())
    write(tmp_path, doc())
    body = served(tmp_path)
    src = script_source()
    fn = "".join(re.search(rf"function {n}\(.*?\n\}}\n", src, re.S).group(0)
                 for n in ("renderCostAlt", "caCarry", "caLabel"))
    unread = [k for k in body if k not in {"path", "status", "available"}
              and not re.search(rf"\bd\.{k}\b", fn)]
    assert not unread, f"served by /api/cost_alternatives and never read by the page: {unread}"
    s0 = body["structures"][0]
    unread = [k for k in s0 if not re.search(rf"\bs\.{k}\b", fn) and k != "name"]
    assert not unread, f"served per structure and never read: {unread}"
    h0 = s0["holds"][0]
    unread = [k for k in h0 if not re.search(rf"\bh\.{k}\b", fn)]
    assert not unread, f"served per hold and never read: {unread}"


def test_the_cost_alternatives_reader_wrote_or_scheduled_something():
    """It reads one file. No write, no subprocess, no import of the writer script."""
    tree = ast.parse(pathlib.Path(api_mod.__file__).read_text())
    used: set[str] = set()
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef) and fn.name in {"_cost_alternatives_payload",
                                                            "_last_close_at", "_ca_unproduced"}:
            for n in ast.walk(fn):
                if isinstance(n, ast.Name):
                    used.add(n.id)
                elif isinstance(n, ast.Attribute):
                    used.add(n.attr)
                elif isinstance(n, ast.alias):
                    used.add(n.name)
    assert used, "the functions this checks are gone"
    banned = {"write_text", "write_bytes", "open", "subprocess", "system", "Popen",
              "run", "execute", "cost_alternatives_report", "unlink", "rename", "replace"}
    assert not (used & banned), f"the cost-alternatives reader does more than read: {used & banned}"


def test_the_endpoint_never_raises_on_a_hostile_report(tmp_path):
    """A panel never raises: a report whose leaves are the wrong types is still an
    answer, not a 500."""
    from fastapi.testclient import TestClient
    bad = copy.deepcopy(doc())
    bad["summary"]["structures"]["single_191"]["holds"] = {"60": "nope"}
    bad["summary"]["structures"]["single_191"]["real_exit"] = None
    write(tmp_path, bad)
    c = TestClient(create_app(DashboardState(config={"data_dir": str(tmp_path)})))
    r = c.get("/api/cost_alternatives")
    assert r.status_code == 200 and "available" in r.json()


# ------------------------------------------------------------ no control
def test_the_cost_alternatives_panel_gained_a_control():
    """UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) named this panel
    explicitly, among four, as research scaffolding to cut from the new Shadow/Learning tab
    (plan section 5). Its markup (id="costalt-sec") is gone, so the mutation check that used to
    insert a control right before it has no anchor any more; renderCostAlt is left defined
    (exercised directly by this file's other tests) and is checked for a control itself."""
    html = INDEX.read_text(encoding="utf-8")
    assert violations(html) == []
    assert 'id="costalt-sec"' not in html
    src = script_source()
    body = re.search(r"function renderCostAlt\(.*?\n\}\n", src, re.S).group(0)
    for tag in ("<button", "<form", "<input", "<select", "<textarea", "onclick"):
        assert tag not in body.lower(), tag
    assert cost_alt_missing()["status"] == "not_produced"
