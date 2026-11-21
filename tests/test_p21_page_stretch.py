"""Night build 20-21 Nov 2026, group G1 PAGE, stretch items: the page said something false.

Each test runs the served script in node (tests/page_harness.py) or reads the served payload.
"""
import datetime as dt
from types import SimpleNamespace

from fastapi.testclient import TestClient

from tbot.data.chain_router import ChainSelection
from tbot.storage.db import connect, migrate
from tbot.web import api as api_mod
from tbot.web.api import DashboardState, create_app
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


# ------------------------------------------------------------------ UIS-9 (text)
def test_the_router_ceiling_and_the_staleness_clamp_named_different_numbers(tmp_path):
    """The Blockers "data" factor said "past the 20-minute ceiling" (the chain router's own ceiling)
    while the orders gate R9 and the page's STALE mark use the clamped `max_chain_staleness_s` of 300 s.
    The text is the router's (a data module this group does not own), so the page says BOTH numbers."""
    selection = ChainSelection(snapshot=object(), chosen="webull_chain", quality=0.61,
                               beyond_ceiling=True, age_s=18360.0, ceiling_s=1200.0)
    producer_text = selection.summary()
    assert "20-minute ceiling" in producer_text, "the router's wording moved; re-read this test"
    state = DashboardState(config={"max_chain_staleness_s": 300.0},
                           chain_router=SimpleNamespace(last=selection))
    body = TestClient(create_app(state)).get("/api/blockers").json()
    data = next(f for f in body["factors"] if f["name"] == "data")
    if data["value"] is None:       # no snapshot in this state: the text is the unmeasured one
        why = api_mod._chain_ceiling_note(producer_text, {"max_chain_staleness_s": 300.0})
    else:
        why = data["why"]
    assert "20-minute ceiling" in why and "300 s" in why and "R9" in why, why
    same = api_mod._chain_ceiling_note(producer_text, {"max_chain_staleness_s": 1200.0})
    assert same == producer_text, "the two limits agree here, so nothing is added"
    unread = api_mod._chain_ceiling_note(producer_text, {"max_chain_staleness_s": "soon"})
    assert unread == producer_text, "an unreadable limit must not invent a number"
    plain = api_mod._chain_ceiling_note("using webull_chain at 90% quality", {"max_chain_staleness_s": 300.0})
    assert plain == "using webull_chain at 90% quality"


# ------------------------------------------------------------------ UIS-14
def test_the_spot_chip_said_live_for_one_uncorroborated_source(tmp_path):
    market = {"available": True, "spot": 363.0, "realtime_spot": 363.03,
              "realtime_sources": ["stockanalysis"], "realtime_disagreement": None,
              "data_age_s": 10, "age_at_least_s": 10, "age_is_measured": True, "stale": False}

    def chip(mk):
        return _run(tmp_path, f"""
__responses={{'/api/status':{js(STATUS)}, '/api/market':{js(mk)}}};
await refresh();
__out=__els['c-spot'].textContent;
""")

    one = chip(market)
    assert "1 source" in one and "not cross-checked" in one, one
    two = chip({**market, "realtime_sources": ["pyth", "stockanalysis"], "realtime_disagreement": 0.02})
    assert "2 sources" in two and "not cross-checked" not in two, two
    none_named = chip({**market, "realtime_sources": []})
    assert "source not named" in none_named, none_named
