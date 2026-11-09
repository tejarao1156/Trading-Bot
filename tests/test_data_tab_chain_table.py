"""UI-8, Data tab expansion (8 Nov 2026): the near-the-money option chain table.

The GEX totals and the busiest-12-contracts flow table that the Data tab already drew (8 Nov
2026, tonight's earlier build) are not a chain a reader can look a strike up in. `renderDataTab`
now also draws `mk.chain` -- open interest, volume, implied volatility and delta, both sides, for
the nearest tradeable expiry, within the same near-the-money band `gex["by_strike"]` already
uses -- into a third section on the same pane, reusing the SAME `/api/market` read (no second
fetch; see ``tests/test_dashboard_render.py``'s own backend tests for the route half of this).

This file runs the REAL ``renderDataTab`` out of the served script in node, against a fake DOM
(``tests/page_harness.py``), the same way ``tests/test_premarket_panel.py`` and its siblings
already check a renderer actually produced the markup a person would read, rather than grepping
the page for a substring a renderer could print without computing anything.
"""
from __future__ import annotations

import html as htmllib
import re

from tests.page_harness import js, run_page


def _text(markup: str) -> str:
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


def _draw(mk, tmp_path):
    out = run_page(f"""
      renderDataTab({js(mk)});
      __out = {{rows: __els['data-chain-rows'].innerHTML,
                note: __els['data-chain-note'].textContent,
                tag: __els['data-chain-tag'].textContent}};
    """, tmp_path=tmp_path)
    out["text"] = _text(out["rows"])
    return out


def _row(strike, *, call=None, put=None):
    return {"strike": strike, "call": call, "put": put}


def _leg(oi=100.0, volume=10.0, iv=0.5, delta=0.4):
    return {"open_interest": oi, "volume": volume, "iv": iv, "delta": delta}


BASE_MK = {
    "available": True,
    "spot": 372.5,
    "chain": {
        "expiry": "2026-09-04", "dte": 1, "band": 0.08,
        "rows": [
            _row(370.0, call=_leg(oi=200.0), put=_leg(oi=50.0)),
            _row(372.5, call=_leg(oi=100.0, delta=0.52), put=_leg(oi=100.0, delta=-0.48)),
        ],
    },
}


def test_the_chain_table_draws_both_sides_of_a_real_row(tmp_path):
    out = _draw(BASE_MK, tmp_path)
    assert "370" in out["text"] and "372.5" in out["text"]
    assert "0.52" in out["text"], "the call's own delta, not the put's, must appear"
    assert "-0.48" in out["text"]
    assert "50%" in out["text"], "0.5 IV rendered as 50%, the page's own pct() convention"
    assert out["tag"] == "2026-09-04 (1d), within 8% of spot"
    assert "nearest" in out["note"] or "same chain snapshot" in out["note"]


def test_the_open_interest_bar_is_widest_on_the_largest_open_interest(tmp_path):
    """The call leg at 370 (OI 200) is the largest open-interest figure in this table, so its
    bar must be the widest -- a mutation that scales each bar off its OWN row instead of the
    table's shared maximum would draw every bar at 100% and this would not catch that unless the
    SMALLER figures are checked too."""
    out = _draw(BASE_MK, tmp_path)
    widths = [int(m) for m in re.findall(r'width:(\d+)%', out["rows"])]
    assert widths, "no bar was drawn at all"
    assert max(widths) == 100, "the largest open interest in the table must draw a full bar"
    assert sorted(widths) != [100] * len(widths), (
        "every bar drew full width -- the smaller open-interest figures were not scaled down")


def test_unknown_chain_fields_draw_as_a_dash_not_a_zero(tmp_path):
    """CLAUDE.md section 2, on the page half this time: a leg the backend already reported
    `None` for (unknown, never a substitute zero -- see
    ``tests/test_dashboard_render.py::test_unknown_chain_fields_are_never_rendered_as_zero`` for
    the route that produces it) must not become a rendered ``0`` here either."""
    mk = {
        "available": True, "spot": 372.5,
        "chain": {"expiry": "2026-09-04", "dte": 1, "band": 0.08, "rows": [
            _row(372.5,
                 call={"open_interest": None, "volume": None, "iv": None, "delta": 0.5},
                 put=_leg()),
        ]},
    }
    out = _draw(mk, tmp_path)
    cells = re.findall(r"<td>(.*?)</td>", out["rows"])
    # Call open interest, volume and IV are the first three cells of the row.
    assert cells[0].startswith("—"), f"open interest cell was {cells[0]!r}, not a dash"
    assert cells[1] == "—", f"volume cell was {cells[1]!r}, not a dash"
    assert cells[2] == "—", f"IV cell was {cells[2]!r}, not a dash"
    assert "0%" not in cells[2] and "0.0%" not in cells[2]


def test_a_missing_leg_is_a_dash_not_a_crash(tmp_path):
    """A strike that only has one side quoted (the other `None`, exactly as the route leaves it
    when only a call or only a put sits in the band) must not throw reading a field off `null`."""
    mk = {
        "available": True, "spot": 372.5,
        "chain": {"expiry": "2026-09-04", "dte": 1, "band": 0.08,
                  "rows": [_row(372.5, call=_leg(), put=None)]},
    }
    out = _draw(mk, tmp_path)
    assert "—" in out["text"]


def test_no_tradeable_expiry_says_so_in_words(tmp_path):
    mk = {"available": True, "spot": 372.5,
          "chain": {"expiry": None, "dte": None, "band": 0.08, "rows": []}}
    out = _draw(mk, tmp_path)
    assert out["tag"] == ""
    assert "no tradeable expiry" in out["note"]
    assert "no tradeable expiry" in out["text"], "the table itself, not only the note, must say why"


def test_no_strikes_in_the_band_says_so_in_words(tmp_path):
    mk = {"available": True, "spot": 372.5,
          "chain": {"expiry": "2026-09-04", "dte": 1, "band": 0.08, "rows": []}}
    out = _draw(mk, tmp_path)
    assert "near-the-money band" in out["note"]
    assert "near-the-money band" in out["text"]


def test_an_unavailable_market_read_says_so_rather_than_going_blank(tmp_path):
    for mk in (None, {"available": False}):
        out = _draw(mk, tmp_path)
        assert out["note"], f"the note was left blank for mk={mk!r}"
        assert "no reading" in out["text"]
