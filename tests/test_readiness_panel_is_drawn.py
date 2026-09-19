"""The readiness verdict was served on every request and drawn nowhere.

`_readiness_view` is computed inside `/api/learning` as `readiness`, and the
string `lr.readiness` appeared nowhere in the served page. The one component
that decides whether this bot may trade a funded account -- eight conditions,
each with the reason it failed -- was invisible on the page anyone actually
looks at. "A component that is built, tested and never called is not a
feature", and a verdict nobody can see is a verdict nobody acts on.

The two ways drawing it can still be wrong, both of which this dashboard has
shipped before:

* **An unknown drawn as a zero.** `Number(v.net_after_costs)||0` painted a
  path whose money could not be established as a confident $0.00 in the
  losing colour. `net_after_costs` is null exactly when no ledger could be
  joined, and null is not zero.
* **Two numbers disagreeing in silence.** The gate judges one provenance tier
  of the trips a usable priced lesson vouches for; `/api/pnl` sums every round
  trip in the ledger. On the live store that is $169.03 against $103.95. Both
  are right, and the page has to say why they differ.

The helpers are lifted out of the served page and RUN, rather than grepped
for: asserting a substring is present proves nothing about what the page draws.
"""
import json
import re
import shutil
import subprocess

import pytest

from tests.test_dashboard_render import script_source


def _run(expr: str, *, names=("esc", "money", "renderReadiness")):
    """Run one of the page's own functions against a stub DOM."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH; the served helpers cannot be run here")
    src = script_source()
    parts = []
    for name in names:
        m = (re.search(rf"function {name}\(.*?\n\}}", src, re.S)
             or re.search(rf"^const {name}=.*$", src, re.M))
        assert m, f"{name} is not a top-level helper in the dashboard script"
        parts.append(m.group(0))
    stub = """
const _els = {};
const $ = id => (_els[id] = _els[id] || {innerHTML:"", textContent:""});
"""
    prog = stub + "\n".join(parts) + f"\nconsole.log(JSON.stringify({expr}));\n"
    proc = subprocess.run([node, "-e", prog], capture_output=True, text=True,
                          timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


_LIVE = {
    "ready": False, "trades": 12, "trading_days": 3, "win_rate": 0.3333,
    "wilson_low": 0.1381, "breakeven": 0.1950, "margin": -0.0568,
    "net_after_costs": 169.03, "net_after_haircut": 116.0,
    "max_drawdown": 0.1244, "money_source": "ledger", "tier": "recorded",
    "reconciles_with_pnl": False, "ledger_trips": 13,
    "tiers": [
        {"tier": "recorded", "venues": ["webull"], "trades": 12, "wins": 4,
         "net": 169.03, "trading_days": 3, "judged": True},
        {"tier": "simulated", "venues": ["simulator"], "trades": 1, "wins": 0,
         "net": -65.08, "trading_days": 1, "judged": False},
    ],
    "summary": "NOT READY: 12 trades against a floor of 30",
    "failures": ["Wilson lower bound 13.8% does not clear the 19.5% breakeven"],
    "notes": ["judged on the recorded-fill tier alone"],
}


def test_the_readiness_verdict_has_a_reader_in_the_page():
    """`lr.readiness` was fetched on every refresh and drawn by nothing.

    Comments are stripped first. A mention of the field in a comment is not a
    reader, and the version of this check that grepped the raw source passed
    against a page whose only `lr.readiness` was the comment explaining why it
    used to be unread.
    """
    code = re.sub(r"^\s*//.*$", "", script_source(), flags=re.M)
    assert "renderReadiness" in code, "the renderer is gone"
    called = [m for m in re.finditer(r"renderReadiness\s*\(", code)
              if not code[:m.start()].rstrip().endswith("function")]
    assert called, "renderReadiness is defined and never called"
    assert "lr.readiness" in code, (
        "the readiness verdict is served and nothing in the page reads it")


def test_the_readiness_panel_draws_the_verdict_and_its_failures():
    out = _run("(renderReadiness(" + json.dumps(_LIVE) + "), "
               "[$('readysummary').innerHTML, $('readygate').innerHTML, "
               "$('t-readytier').textContent, $('readynotes').innerHTML])")
    summary, table, tag, notes = out
    assert "NOT READY" in summary
    assert "Wilson lower bound 13.8%" in table
    assert "$169.03" in table
    assert "recorded" in tag and "fill ledger" in tag
    assert "not the same population" in notes


def test_the_simulated_tier_is_drawn_beside_the_headline_and_never_added():
    table = _run("(renderReadiness(" + json.dumps(_LIVE) + "), "
                 "$('readygate').innerHTML)")
    assert "simulated" in table
    assert "held apart, never added" in table
    # The two tiers are $169.03 and -$65.08. Their sum, $103.95, must not be
    # drawn as though it were one record.
    assert "$103.95" not in table


def test_a_readiness_net_that_could_not_be_measured_is_drawn_as_a_dash():
    """Unknown is not zero, on the panel that decides whether money moves."""
    blind = {**_LIVE, "net_after_costs": None, "net_after_haircut": None,
             "max_drawdown": None, "win_rate": None, "wilson_low": None,
             "breakeven": None, "margin": None, "money_source": "reflections",
             "tier": None, "tiers": []}
    out = _run("(renderReadiness(" + json.dumps(blind) + "), "
               "[$('readygate').innerHTML, $('t-readytier').textContent, "
               "$('readynotes').innerHTML])")
    table, tag, notes = out
    assert "$0" not in table, "an unmeasured net was drawn as a measured zero"
    assert "—" in table
    assert "NOT the ledger" in tag
    assert "cumulative run" in notes


def test_the_panel_says_no_verdict_rather_than_drawing_an_empty_one():
    out = _run("(renderReadiness(null), "
               "[$('readysummary').innerHTML, $('readygate').innerHTML])")
    assert "no verdict yet" in out[0]
    assert out[1] == ""


# --------------------------------------------------- the per-path net, unknown
def test_a_paths_unknown_net_is_never_drawn_as_a_confident_zero():
    """`Number(v.net_after_costs)||0` turned "unknown" into "$0.00", in red.

    `calibrate` reports `net_after_costs: None` whenever a path's round trips
    cannot all be joined to the ledger -- which, until the app hands the loop a
    connection, is every path. Drawing that as $0.00 in the losing colour is
    the same defect `factorPct` was written to close one panel over.
    """
    src = script_source()
    fn = re.search(r"const pp=\(lr&&lr\.path_performance\)\|\|\{\};.*?"
                   r"\}\)\.join\(\"\"\);", src, re.S)
    assert fn, "the per-path renderer is gone"
    body = fn.group(0).replace(" ", "")
    assert "Number(v.net_after_costs)||0" not in body, (
        "an unmeasured path net still defaults to zero")
    assert "v.net_after_costs==null" in body
