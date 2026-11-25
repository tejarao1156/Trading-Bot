"""P-15 (W2-PAGE, S12, 21 Nov 2026): the page and the view kept machinery for symbols production no longer has.

N13 (20 Nov 2026) removed SPY and QQQ from the watcher: `WATCHED_SYMBOLS` is ("TSLA",) and `SHADOW_SYMBOLS` is ().
The view still carried the whole shadow-symbol layout (the 30-session tally of shadow trades and its file cache, the
shadow note, `shadow_params`, `is_shadow` branches) and the page the matching renderers, exercised only by tests that
monkeypatched the two constants back to SPY and QQQ. They are deleted with those tests. The constant
`SHADOW_SYMBOLS = ()` stays in `shadow_learning/compute/macd_rsi_watch.py` (pinned by other tests and by CLAUDE.md entry
tests the integrator owns); the view just stops importing it.
"""
from __future__ import annotations

import inspect
import re
from pathlib import Path

from tbot.shadow_learning.compute import macd_rsi_watch as watch
from tbot.web import macd_rsi_watch_view as view
from tests.test_dashboard_render import script_code

ROOT = Path(__file__).resolve().parents[1]


def test_the_page_kept_symbol_machinery_production_no_longer_has():
    source = inspect.getsource(view)
    for gone in ("SHADOW_SYMBOLS", "is_shadow", "def _totals", "def _day_tally", "def _tally_for", "_TALLY_CACHE",
                 "shadow_params"):
        assert gone not in source, f"the view still carries {gone}"
    assert not re.search(r"(?<![A-Za-z0-9])_SHADOW_NOTE", source), "the view still carries _SHADOW_NOTE"
    code = script_code()
    for gone in ("mwTotalsHtml", "Shadow trades today (no order exists)", "shadow_params",
                 'p.mode!=="traded"', "shadow, record only"):
        assert gone not in code, f"the page still carries {gone}"


def test_the_constant_production_still_pins_stayed():
    """Kept on purpose: `tests/test_macd_rsi_watch_spy_qqq_removed.py` and two CLAUDE.md entry tests read it."""
    assert watch.SHADOW_SYMBOLS == () and watch.WATCHED_SYMBOLS == ("TSLA",)


def test_the_tsla_payload_carried_a_shadow_tally(tmp_path):
    """TSLA's payload never had `totals`, `trades` or `shadow_params` values; the keys are gone, not null."""
    from macd_rsi_watch_support import MON, et

    out = view.payload({"cycle_seconds": 60}, tmp_path, "TSLA", et(MON, 9, 10, 0))
    assert out["available"] is True and out["mode"] == "traded"
    assert not {"totals", "trades", "shadow_params"} & set(out), sorted(out)


def test_a_symbol_the_watcher_no_longer_watches_was_read(tmp_path):
    from macd_rsi_watch_support import MON, et

    for symbol in ("SPY", "QQQ"):
        out = view.payload({"cycle_seconds": 60}, tmp_path, symbol, et(MON, 11, 0, 0))
        assert out["available"] is False and "not a watched symbol" in out["note"], symbol


def test_the_page_renderers_named_no_shadow_layout():
    code = script_code()
    # The slice ends at the first top-level item after the `mw*Html` renderers and `renderMacdWatch`. Until D12
    # (25 Nov 2026) that was `let llmCouncilData`, the first line of the LLM tab; it went with the tab, and the item
    # that follows now is the Sell button's handler. The slice is cut at a name the test checks is there, so a later
    # edit that moves or removes it fails here and says why, not with a bare ValueError.
    end = "async function lcActClick"
    assert end in code, f"the anchor that ends the renderer slice ({end!r}) is gone from the page script: pick the next top-level item"
    assert code.index("function mwLiveHtml") < code.index(end)
    renderers = code[code.index("function mwLiveHtml"):code.index(end)]
    assert "function renderMacdWatch" in renderers, "the slice must hold the whole MACD/RSI watch renderer"
    assert not re.search(r"\bshadow\b.*\bno order exists\b", renderers)
    assert "mwShadowTable" in renderers, "the learned profile's own shadow table stays"
