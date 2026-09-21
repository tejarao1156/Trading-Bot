"""`/api/drawdown` serves a second latch under `consecutive_losses` and the
page read it **zero** times.

The endpoint's own docstring says why it is served there rather than on a route
of its own: "the operator's question is one question -- may the bot open a
position, and if not, what do I run -- and two panels that each answer half of
it is how someone runs the drawdown clear against a streak halt and lifts
nothing." The page then answered neither half. `renderDrawdown` fell through to
its final branch and printed **"Not halted"** while the streak latch stood and
the desk was stopped, which is the dashboard asserting a safety property that
was false.

Each check below runs the real function out of the served page against a fake
DOM, rather than grepping it for a substring.
"""
import json
import re
import shutil
import subprocess

import pytest

from tests.test_dashboard_render import script_source

# The two clear commands are different programs. Running one against the other
# latch lifts nothing, which is the failure this whole file exists to prevent.
DRAWDOWN_CLEAR = "python -m tbot.risk.drawdown --clear"
STREAK_CLEAR = "python -m tbot.risk.losing_streak --clear"

BASE = {
    "available": True, "clear_command": DRAWDOWN_CLEAR,
    "float": 1000.0, "reserve": 110.03, "equity": 1103.95,
    "float_equity": 993.92, "realised_float_equity": 993.92,
    "halt_fraction": 0.8, "halt_level": 200.0, "distance_to_halt": 793.92,
    "drawdown_fraction": 0.0061, "breached": False,
    "latched": False, "armed": False, "armed_at": None, "reason": "",
    "cleared_at": None, "cleared_by": "", "resume_below": None,
    "armed_state": None,
}

STREAK = {
    "clear_command": STREAK_CLEAR, "day_threshold_dollars": 100.0,
    "days": [], "required": 2, "fraction": 0.1, "float": 1000.0,
    "total_lost": 0, "total_fraction": 0.0, "traded_days": 4,
    "breached": False, "latched": False, "armed": False, "armed_at": None,
    "reason": "", "cleared_at": None, "cleared_by": "",
    "acknowledged_days": [], "armed_state": None,
}


def _render(payload: dict) -> dict:
    """Run the served `renderDrawdown` against a fake DOM, return what it wrote.

    The helpers it calls (`$`, `money`, `esc`) are lifted from the page where
    they are pure and stubbed where they are not, so this exercises the real
    branch logic rather than a copy of it.
    """
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH; the served helpers cannot be run here")
    src = script_source()
    fn = re.search(r"function renderDrawdown\(.*?\n\}", src, re.S)
    assert fn, "renderDrawdown is gone from the page"
    prog = f"""
const els = {{}};
function el() {{ return {{innerHTML:"", textContent:"", className:"",
                          style:{{width:"", background:""}}}}; }}
for (const id of ["ddkv","ddhalt","ddbar","ddnote"]) els[id] = el();
const $ = (id) => els[id];
const money = (x) => x==null ? "\\u2014" : "$" + Number(x).toFixed(2);
const esc = (s) => String(s).replace(/[&<>"]/g, c =>
  ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}})[c]);
{fn.group(0)}
renderDrawdown({json.dumps(payload)});
console.log(JSON.stringify({{
  kv: els.ddkv.innerHTML, banner: els.ddhalt.innerHTML,
  bannerClass: els.ddhalt.className, note: els.ddnote.textContent,
  bar: els.ddbar.style.background,
}}));
"""
    proc = subprocess.run([node, "-e", prog], capture_output=True, text=True,
                          timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_a_latched_streak_halt_is_never_rendered_as_not_halted():
    """The defect exactly: the streak latch stands, the drawdown one does not."""
    streak = {**STREAK, "days": ["2026-09-17", "2026-09-18"], "latched": True,
              "armed": True, "armed_at": "2026-09-18T20:05:00+00:00",
              "reason": "2 losing days in a row", "total_lost": 214.0,
              "total_fraction": 0.214}
    out = _render({**BASE, "consecutive_losses": streak})

    assert "Not halted" not in out["note"], \
        "a stopped desk was described as free"
    assert out["bannerClass"] == "halt on", "a standing halt showed no banner"
    assert "LOSING-STREAK HALT" in out["banner"]
    assert STREAK_CLEAR in out["banner"], \
        "the banner does not name the command that lifts THIS latch"
    assert "separate latch" in out["banner"], \
        "nothing tells the operator the drawdown clear will not lift this"
    assert out["bar"] == "var(--bad)", \
        "a green bar under a red banner invites the wrong reading"


def test_both_latches_are_shown_when_both_stand():
    """Neither may hide the other: each has its own clear command, and lifting
    one while the other stands leaves the desk stopped for a reason the
    operator has just been shown was handled."""
    out = _render({
        **BASE, "latched": True, "armed": True, "breached": True,
        "armed_at": "2026-09-18T19:00:00+00:00",
        "armed_state": {"realised_float_equity": 195.0},
        "consecutive_losses": {**STREAK, "days": ["a", "b"], "latched": True,
                               "armed": True, "armed_at": "x"},
    })
    assert "DRAWDOWN HALT" in out["banner"]
    assert "LOSING-STREAK HALT" in out["banner"]
    assert DRAWDOWN_CLEAR in out["banner"] and STREAK_CLEAR in out["banner"]


def test_a_streak_running_short_of_the_limit_is_shown_before_it_arms():
    """"One losing day, and one is not two" is what an operator needs BEFORE
    the second day. A panel that appeared only once the halt armed would give
    no warning at all."""
    out = _render({**BASE, "consecutive_losses": {
        **STREAK, "days": ["2026-09-18"], "total_lost": 143.0}})
    assert "1 of 2" in out["kv"], "the day count never reached the page"
    assert "1 losing day" in out["note"]
    assert out["bannerClass"] == "halt", "a warning was drawn as a halt"


def test_an_unwired_streak_latch_is_not_drawn_as_not_halted():
    """`latched: None` means no latch exists. An engine with the numbers and no
    latch cannot halt, and rendering that as "not halted" would be this page
    asserting a safety property nobody built -- the same rule the drawdown
    branch above already follows."""
    out = _render({**BASE, "consecutive_losses": {
        **STREAK, "latched": None, "why": "no losing-streak latch is wired"}})
    assert "not a control" in out["note"]
    assert "No losing streak running" not in out["note"]


def test_a_missing_streak_block_is_reported_rather_than_assumed_clear():
    """If the endpoint stops serving it, the page must say so. Silence here
    reads as "no streak", which is the optimistic reading of absent data."""
    out = _render(dict(BASE))
    assert "not being served" in out["note"]
