"""The vendor called a 52-hour-old print "After-hours", and the chip agreed.

`stockanalysis.com` does not cover the overnight session (Blue Ocean ATS,
20:00-04:00 ET). It keeps answering `e: true, es: "After-hours"` with the last
print it has. Measured 2026-09-21T04:12Z, with the market shut over a weekend::

    p    364.27          regular close, Friday 2026-09-18
    e    true            "there is an extended session"
    ep   364.18
    ets  1789775998183   -> 2026-09-18T23:59:58Z, 52.2 hours earlier
    es   "After-hours"

The page rendered `After-hours $364.18 (-0.02%)` with an amber tint and the age
only in a hover title. The operator read it as the current price and asked why
Tesla had stopped updating -- while the real-time chip beside it read $366.33
against Yahoo's overnight $366.35 at the same moment, two cents apart.

CLAUDE.md §7: stale data is always visibly stale. A tint is not a statement,
and nobody hovers a chip. The age now goes on the face.
"""
import json
import re
import shutil
import subprocess

import pytest

from tests.test_dashboard_render import script_source

FRIDAY_CLOSE = 364.27
FRIDAY_EXTENDED = 364.18
FIFTY_TWO_HOURS_S = 187771.31


def _chip(payload: dict) -> dict:
    """Run the served `renderQuote` against a fake DOM and return the chip."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH; the served helpers cannot be run here")
    src = script_source()
    fn = re.search(r"function renderQuote\(.*?\n\}", src, re.S)
    assert fn, "renderQuote is gone from the page"
    agofn = re.search(r"^const ago=.*$", src, re.M)
    assert agofn, "the ago helper is gone, so the chip cannot state an age"
    prog = f"""
const els = {{"c-ext": {{textContent:"", className:"", title:""}}}};
const $ = (id) => els[id];
{agofn.group(0)}
{fn.group(0)}
renderQuote({json.dumps(payload)});
console.log(JSON.stringify(els["c-ext"]));
"""
    proc = subprocess.run([node, "-e", prog], capture_output=True, text=True,
                          timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_a_stale_extended_print_states_its_age_on_the_chip_not_in_a_tooltip():
    """The defect exactly, with the payload the vendor really served."""
    out = _chip({
        "available": True, "symbol": "TSLA", "close": FRIDAY_CLOSE,
        "session": "After-hours", "extended": FRIDAY_EXTENDED,
        "extended_change": -0.09, "extended_change_pct": -0.02,
        "extended_at": "2026-09-18T23:59:58.183801+00:00",
        "age_s": FIFTY_TWO_HOURS_S, "is_stale": True, "last": FRIDAY_EXTENDED,
    })
    assert "2d" in out["textContent"], (
        "a 52-hour-old print does not say so on its face: "
        + out["textContent"])
    assert "warn" in out["className"], "a stale price is not visibly stale"
    assert "NOT a current price" in out["title"]


def test_a_stale_chip_does_not_advertise_a_change_percentage():
    """`-0.02%` beside a 52-hour-old number reads as today's move. It is
    Friday's move, and printing it is the optimistic reading of stale data."""
    out = _chip({
        "available": True, "close": FRIDAY_CLOSE, "session": "After-hours",
        "extended": FRIDAY_EXTENDED, "extended_change": -0.09,
        "extended_change_pct": -0.02, "age_s": FIFTY_TWO_HOURS_S,
        "is_stale": True,
    })
    assert "-0.02%" not in out["textContent"], \
        "a stale chip still prints a change percentage as if it were today's"


def test_a_fresh_extended_print_is_unchanged():
    """The fix must not make a genuinely live after-hours quote look stale."""
    out = _chip({
        "available": True, "close": FRIDAY_CLOSE, "session": "After-hours",
        "extended": 365.10, "extended_change": 0.83,
        "extended_change_pct": 0.23, "age_s": 45.0, "is_stale": False,
    })
    assert "0.23%" in out["textContent"], "a live quote lost its change"
    assert "old" not in out["textContent"], "a live quote was labelled stale"
    assert "warn" not in out["className"]


def test_no_extended_session_still_says_so_rather_than_showing_the_close():
    """Between 20:00 and 04:00 ET nothing quotes this on that vendor. The chip
    must not show the close wearing an after-hours label."""
    out = _chip({"available": True, "close": FRIDAY_CLOSE,
                 "session": "closed", "extended": None})
    # "no quote", not "no trades": TSLA does trade overnight (Blue Ocean ATS);
    # it is this vendor that does not quote it. The chip used to say "open · no
    # trades" all through the regular session and the operator read it as the
    # bot having no trades (see test_the_header_said_no_trades_while_the_bot_was_trading).
    assert "no quote" in out["textContent"]
    assert "no trades" not in out["textContent"]
    assert str(FRIDAY_CLOSE) not in out["textContent"]
