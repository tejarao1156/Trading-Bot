"""P-17 (W2-PAGE, H3, L-C7, 21 Nov 2026): the Switches page's cost-gate card said only the fixed dollar line ($3.00), which
does not bind a `long_term` contract.

R6 judges a `long_term` entry against its own take-profit: a round trip clears when friction / premium <= take-profit
fraction / multiple, 3.75 percent of the premium at the shipped 15 percent and 4 (the 20 Nov review found this line, not the
dollar one, refused $1,000 contracts). G2 wrote the reading (`cost_gate.long_term_spread_line`, served by `/api/switches`
inside `cost_gate`) and the boot line. The page now draws the same sentence beside the card's own. The text is the
server's; the page computes nothing. A null `fraction` (a multiple that is not a positive number) is drawn as the server's
"unknown" sentence in warning colour, never as 0%.
"""
from __future__ import annotations

import datetime as dt
import os
import re
from pathlib import Path

import pytest

from tbot.config import load_config
from tbot.risk.cost_gate import long_term_spread_line
from tbot.web import api as api_mod
from tbot.web.api import DashboardState
from tests.page_harness import js, run_page

NOW = dt.datetime(2026, 10, 2, 12, 0, tzinfo=dt.UTC)
PAGE = Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "static" / "index.html"


@pytest.fixture(autouse=True)
def a_clean_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def _served(tmp_path, **config) -> dict:
    cfg = {**load_config({}), "data_dir": str(tmp_path), **config}
    return api_mod._switches_payload(DashboardState(config=cfg), NOW)


def _card(tmp_path, body) -> dict:
    return run_page(f"renderSwitches({js(body)}); __out={{html:__els['costgate'].innerHTML, cls:__els['costgate'].className}};",
                    tmp_path=tmp_path)


def test_the_effective_r6_line_was_not_on_the_switches_page(tmp_path):
    body = _served(tmp_path)
    line = body["cost_gate"]["long_term_spread_line"]
    assert line["fraction"] == pytest.approx(0.0375) and "3.75%" in line["text"], "the premise: G2's reading is served"
    out = _card(tmp_path, body)
    assert line["text"].replace("&", "&amp;") in out["html"], out["html"]
    assert "3.75% of the premium" in out["html"] and "$3.00 a contract" in out["html"], \
        "the percentage line must sit beside the fixed dollar line"
    assert "warn" not in out["cls"], "a readable line is not a warning"


def test_the_page_drew_the_line_the_server_computed_not_its_own(tmp_path):
    """Another take-profit and multiple: the sentence follows the server, and the same arithmetic is the boot line's."""
    body = _served(tmp_path, long_term_take_profit_fraction=0.20, target_friction_multiple=5.0)
    expected = long_term_spread_line({**load_config({}), "long_term_take_profit_fraction": 0.20,
                                      "target_friction_multiple": 5.0})
    assert body["cost_gate"]["long_term_spread_line"]["text"] == expected["text"]
    out = _card(tmp_path, body)
    assert "4.00% of the premium" in out["html"], out["html"]


def test_an_unknown_line_was_drawn_as_zero_percent(tmp_path):
    body = _served(tmp_path, target_friction_multiple=0)
    line = body["cost_gate"]["long_term_spread_line"]
    assert line["fraction"] is None, "the premise: a zero multiple has no line"
    out = _card(tmp_path, body)
    assert line["text"] in out["html"] and "spread line: unknown" in out["html"], out["html"]
    assert "0.00%" not in out["html"] and "round trip may cost at most" not in out["html"], \
        "an unknown line was drawn as a number"
    assert "warn" in out["cls"], "an unknown line is a warning, not a calm card"


def test_an_older_server_answer_without_the_line_claimed_one(tmp_path):
    body = _served(tmp_path)
    del body["cost_gate"]["long_term_spread_line"]
    out = _card(tmp_path, body)
    assert "R6 spread line" not in out["html"] and "$3.00 a contract" in out["html"], out["html"]
    assert "warn" not in out["cls"]


def test_the_line_text_was_drawn_as_markup(tmp_path):
    body = _served(tmp_path)
    body["cost_gate"]["long_term_spread_line"] = {"fraction": 0.0375, "take_profit_fraction": 0.15, "multiple": 4.0,
                                                 "text": "<img src=x onerror=alert(1)> <b>x</b>"}
    out = _card(tmp_path, body)
    assert "<img" not in out["html"] and "<b>x</b>" not in out["html"] and "&lt;img" in out["html"], out["html"]


def test_the_cost_gate_line_added_a_control():
    page = PAGE.read_text(encoding="utf-8")
    start = page.index("// P-17 (H3, L-C7")
    block = page[start:page.index("function renderOpenChip", start)]
    for forbidden in ("<button", "<form", "<input", "method:", "body:", "headers:", "fetch(", "addEventListener"):
        assert forbidden not in block, forbidden
    assert len(re.findall(r"addEventListener\(", page)) == 1
