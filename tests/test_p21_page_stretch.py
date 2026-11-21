"""Night build 20-21 Nov 2026, group G1 PAGE, stretch items: the page said something false.

Each test runs the served script in node (tests/page_harness.py) or reads the served payload.
"""
import datetime as dt

from tbot.storage.db import connect, migrate
from tbot.web import api as api_mod
from tbot.web.api import DashboardState
from tests.page_harness import js, run_page

STATUS = {"live": True, "run_state": "live", "level": "L4", "market_open": True,
          "dry_run": False, "heartbeat_age_s": 3}


def _run(tmp_path, body, **kw):
    return run_page(body, tmp_path=tmp_path, **kw)


# ------------------------------------------------------------------ UIS-7
def test_the_long_term_box_said_no_candidate_while_it_proposed_one(tmp_path):
    """The long_term proposer's pick is not a ranked signal (`carried_by` is on the ORDER meta), so
    the box's Potential was null on every cycle and drew "no candidate this cycle", an honest-looking
    idle state, while the strategy proposed a contract on 318 cycles of 20 Nov."""
    conn = connect(tmp_path / "ledger.sqlite3")
    migrate(conn)
    state = DashboardState(config={}, conn=conn)
    body = api_mod._strategy_boxes_payload(state, dt.datetime(2026, 11, 20, 15, 0, tzinfo=dt.UTC),
                                           signals_payload={"signals": []}, macd_rsi_payload={})
    box = body["paper"]["long_term"]
    assert box["potential"] is None
    assert "not wired" in box["potential_note"], box.get("potential_note")
    # a row that really is carried by long_term is still served as the potential, with no note
    row = {"symbol": "TSLA261218P00300000", "carried_by": "long_term", "direction": "bearish",
           "confidence": 0.4}
    wired = api_mod._strategy_boxes_payload(state, dt.datetime(2026, 11, 20, 15, 0, tzinfo=dt.UTC),
                                            signals_payload={"signals": [row]}, macd_rsi_payload={})
    assert wired["paper"]["long_term"]["potential"] == row
    assert wired["paper"]["long_term"].get("potential_note") is None
    out = _run(tmp_path, f"""
__out={{long_term: potentialBlockHtml("long_term", {js(box)}),
       drive: potentialBlockHtml("opening_drive", {{potential: null}})}};
""")
    assert "not wired" in out["long_term"] and "no candidate" not in out["long_term"]
    assert "no candidate this cycle" in out["drive"], "another strategy's honest idle line was lost"
