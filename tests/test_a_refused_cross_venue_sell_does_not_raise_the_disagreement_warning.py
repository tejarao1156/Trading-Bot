"""A permanent "6 sell(s) with no recorded buy" warning (UI-7, DASH-5).

``#daysnote`` printed only the LENGTH of ``/api/pnl.unmatched_sells``. Live,
those six entries are THREE orders -- ``sim-20dd...``, ``sim-bea1...`` and
``sim-595f...`` for 1, 2 and 3 contracts -- all ``cross_venue`` and all from
09-22 09:32:41 ET, which the bot's own replay refuses too and which sit in no
P&L total. Because the warning was permanent, a new and real one would have
looked identical to it.

The class of each sell is decided on the server (``_orphan_orders``) and the
page prints it: unexplained is red, the explained ones from earlier days are one
muted line, and an explained one dated TODAY is red again -- that is the shape of
the 09-22 incident itself.
"""
import datetime as dt

import pytest
from fastapi.testclient import TestClient

import tbot.web.api as api
from tbot.web.api import DashboardState, _orphan_orders, create_app
from tests.page_harness import js, run_page

OCC = "TSLA260925C00400000"
STAMP = "2026-09-22T09:32:41-04:00"
TODAY = dt.date(2026, 9, 28)


def _cross(order: str, n: int, *, closed_at=STAMP) -> list[dict]:
    """The ledger's shape for a sell it refused as cross-venue: one entry per
    CONTRACT sold (roundtrips.py:734-742)."""
    return [{"occ_symbol": OCC, "order_id": order, "closed_at": closed_at,
             "price": 0.80, "venue": "simulator", "reason": "cross_venue",
             "held_at": ["webull"],
             "note": "a sell at simulator against lots held at webull, which "
                     "that venue closed itself; the replayed book refuses this "
                     "fill too"} for _ in range(n)]


LIVE_SIX = _cross("sim-20dd", 1) + _cross("sim-bea1", 2) + _cross("sim-595f", 3)
NO_BUY = {"occ_symbol": "TSLA260930P00350000", "order_id": "webull-NEW",
          "closed_at": "2026-09-28T10:05:00-04:00", "price": 1.10,
          "venue": "webull",
          "note": "a sell with no recorded buy; the ledger and the venue disagree "
                  "about what was open"}                     # NO `reason` key


def _pnl_body(orphans) -> dict:
    empty = {"trades": 0, "net": None, "tier": None, "tiers": [], "held_apart": []}
    return {"available": True, "sample_floor": 30, "by_day": [], "today": empty,
            "week": empty, "all_time": empty, "unmatched_sells": orphans,
            "orphan_orders": _orphan_orders(orphans, TODAY)}


def _draw(tmp_path, body) -> str:
    return run_page(f"renderPnl({js(body)}); __out=__els['daysorphans'].innerHTML;",
                    tmp_path=tmp_path)


def test_a_refused_cross_venue_sell_does_not_raise_the_disagreement_warning(tmp_path):
    orders = _orphan_orders(LIVE_SIX, TODAY)
    assert sorted(o["contracts"] for o in orders) == [1, 2, 3]
    assert len(orders) == 3, "six entries are three ORDERS"
    assert {o["class"] for o in orders} == {"explained"}
    assert not any(o["today"] for o in orders)
    html = _draw(tmp_path, _pnl_body(LIVE_SIX))
    assert "WARNING" not in html, "old, refused, explained sells raised the alarm"
    assert "3 old orders" in html and "6 contracts" in html
    assert "in no total" in html
    assert "var(--bad)" not in html


def test_a_sell_with_no_recorded_buy_still_warns_beside_old_explained_ones(tmp_path):
    orphans = [*LIVE_SIX, NO_BUY]
    orders = _orphan_orders(orphans, TODAY)
    new = next(o for o in orders if o["order_id"] == "webull-NEW")
    assert new["class"] == "unexplained" and new["today"] is True
    html = _draw(tmp_path, _pnl_body(orphans))
    assert "WARNING" in html and "webull-NEW" in html, "the real one was lost"
    assert "sim-20dd" not in html, "an old explained order was named in the warning"
    assert "3 old orders" in html, "the three old ones are still said, muted"
    assert "across every venue" in html, "the scope of the warning is not stated"
    assert "$350 put" in html and "$1.10" in html


def test_an_unknown_reason_is_loud_not_quiet():
    """Any reason the classifier does not know -- including one added later -- is
    unexplained. That is the safe direction: a warning nobody asked for beats a
    disagreement nobody saw."""
    (order,) = _orphan_orders([{**NO_BUY, "reason": "something_new"}], TODAY)
    assert order["class"] == "unexplained"


def test_a_cross_venue_sell_today_was_muted_as_old_news(tmp_path):
    """Explained, but dated TODAY, is the 09-22 incident's own shape: a plist
    edit left the process on the simulator while the book held Webull lots."""
    orphans = _cross("sim-today", 1, closed_at="2026-09-28T09:45:00-04:00")
    (order,) = _orphan_orders(orphans, TODAY)
    assert order["class"] == "explained" and order["today"] is True
    html = _draw(tmp_path, _pnl_body(orphans))
    assert "Today, an exit went to the wrong venue" in html
    assert "sim-today" in html and "var(--bad)" in html
    assert "old order" not in html


def test_a_fill_the_record_could_not_date_is_its_own_red_line(tmp_path):
    orphans = [{"occ_symbol": OCC, "order_id": "webull-undated", "quantity": 2,
                "price": 0.5, "fees": 0.0, "venue": "webull",
                "reason": "unusable filled_at"}]
    (order,) = _orphan_orders(orphans, TODAY)
    assert order["class"] == "undatable" and order["today"] is False
    assert order["contracts"] == 2 and order["closed_at"] is None
    html = _draw(tmp_path, _pnl_body(orphans))
    assert "could not date" in html and "webull-undated" in html


def test_the_orphans_are_served_classified_and_the_old_list_is_kept(monkeypatch):
    """`unmatched_sells` stays byte for byte (other readers, the old page)."""
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], [*LIVE_SIX, NO_BUY]))
    st = DashboardState(config={"symbol": "TSLA", "capital": 1000.0}, conn=object())
    body = TestClient(create_app(st)).get("/api/pnl").json()
    assert body["unmatched_sells"] == [*LIVE_SIX, NO_BUY]
    assert [o["class"] for o in body["orphan_orders"]].count("unexplained") == 1
    assert len(body["orphan_orders"]) == 4


def test_a_process_that_does_not_classify_them_says_so(tmp_path):
    body = _pnl_body(LIVE_SIX)
    del body["orphan_orders"]
    html = _draw(tmp_path, body)
    assert "6 sell(s) with no recorded buy" in html
    assert "not classified by this process" in html and "restart is pending" in html


def test_the_webulls_own_warning_says_it_is_scoped_to_its_venue(tmp_path):
    """D-F: the Trading days note covers every venue and the Webull panel's is
    venue-scoped; neither said which it was."""
    out = run_page("""
renderWebull({venue:'webull', connection:'connected', positions:[], trades:[],
  mandate:{capital:1000}, unmatched_sells:[{}, {}]});
__out=__els['webullnote'].textContent;""", tmp_path=tmp_path)
    assert "sell(s) at this venue with no recorded buy" in out


@pytest.mark.parametrize("entry", [{}, {"reason": None}, {"order_id": None}])
def test_a_ragged_orphan_never_raises(entry):
    """Null-safe on every shape the ledger produces and a few it does not."""
    assert isinstance(_orphan_orders([entry], TODAY), list)
