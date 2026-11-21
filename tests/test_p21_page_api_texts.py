"""Night build 20-21 Nov 2026, group G1 PAGE: texts the API serves that said something false.

Each test reads the served payload (TestClient) and, where a page reader is involved, draws it
with the served script (tests/page_harness.py).
"""
import datetime as dt

from fastapi.testclient import TestClient

from tbot.paper_trading.web import long_term_view
from tbot.web.api import STRATEGY_BUILT_OFF, STRATEGY_LIVE, DashboardState, create_app
from tests.page_harness import js, run_page


def _client(cfg, **extra):
    st = DashboardState(config=cfg)
    for key, value in extra.items():
        setattr(st, key, value)
    return TestClient(create_app(st))


def _catalogue(cfg, **extra):
    body = _client(cfg, **extra).get("/api/strategy_status").json()
    assert body["available"] is True, body
    return {r["name"]: r for r in body["features"]}


# ------------------------------------------------------------------ UI-N7
def test_the_feature_catalogue_called_a_shadow_strategy_live():
    """opening_drive and macd_rsi run in shadow mode (`*_mode` "shadow"): they record graded
    what-ifs and place no order. The catalogue read only `*_enabled` and drew both as LIVE."""
    rows = _catalogue({"opening_drive_enabled": True, "opening_drive_mode": "shadow",
                       "macd_rsi_enabled": True, "macd_rsi_mode": "shadow"})
    for name, mode_key in (("opening_drive", "opening_drive_mode"), ("macd_rsi", "macd_rsi_mode")):
        assert rows[name]["status"] == STRATEGY_BUILT_OFF, rows[name]
        assert "shadow" in rows[name]["evidence"] and mode_key in rows[name]["evidence"]
        assert "no order" in rows[name]["evidence"]
    acting = _catalogue({"opening_drive_enabled": True, "opening_drive_mode": "act",
                         "macd_rsi_enabled": True, "macd_rsi_mode": "act"})
    assert acting["opening_drive"]["status"] == STRATEGY_LIVE
    assert acting["macd_rsi"]["status"] == STRATEGY_LIVE
    # A mode the page cannot read is never read as acting (tier_from_mode: only "act" is paper).
    odd = _catalogue({"opening_drive_enabled": True, "opening_drive_mode": "typo"})
    assert odd["opening_drive"]["status"] == STRATEGY_BUILT_OFF


def test_the_feature_catalogue_called_a_same_day_lot_a_multi_week_hold():
    on = _catalogue({"long_term_enabled": True, "long_term_same_day_only": True},
                    long_term_log=object())["long_term"]
    assert "2 to 4+ weeks" not in on["description"]
    assert "same day" in on["description"]
    off = _catalogue({"long_term_enabled": True, "long_term_same_day_only": False},
                     long_term_log=object())["long_term"]
    assert "weeks" in off["description"] and "same day" not in off["description"]
    # A lot with a long_term_mode that is not "act" is not live either.
    shadow = _catalogue({"long_term_enabled": True, "long_term_mode": "shadow"},
                        long_term_log=object())["long_term"]
    assert shadow["status"] == STRATEGY_BUILT_OFF


def test_the_long_term_caption_served_no_word_on_the_same_day_rule():
    now = dt.datetime(2026, 11, 20, 12, 0, tzinfo=dt.UTC)
    assert long_term_view.payload({"long_term_same_day_only": True}, None, None, now)[
        "same_day_only"] is True
    assert long_term_view.payload({"long_term_same_day_only": False}, None, None, now)[
        "same_day_only"] is False
    assert long_term_view.payload({}, None, None, now)["same_day_only"] is None, \
        "an unread rule was served as a definite answer"


def test_the_long_term_caption_called_a_same_day_lot_multi_week(tmp_path):
    served = {"available": True, "enabled": True, "n_open": 0, "n_closed_trades": 29,
              "label": "x", "paper_experiment": "PAPER EXPERIMENT. UNPROVEN at this (multi-week) horizon.",
              "same_day_only": True}
    out = run_page(f"""
renderLongTerm({js(served)});
const on=__els['longterm-cap'].textContent;
renderLongTerm({js({**served, "same_day_only": False})});
const off=__els['longterm-cap'].textContent;
renderLongTerm({js({**served, "same_day_only": None})});
__out={{on, off, unknown: __els['longterm-cap'].textContent}};
""", tmp_path=tmp_path)
    assert "sold the day it is bought" in out["on"] and "multi-week" in out["on"]
    assert "sold the day it is bought" not in out["off"]
    assert "sold the day it is bought" not in out["unknown"]
