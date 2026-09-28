"""The venue-halt banner could not tell a considered refusal from a dead loop.

`_venue_halt` (api.py) names two distinct facts under `halt_basis`: "cycle" --
`CycleResult.venue_halt` was set, meaning the desk itself refused to send
anything on a cycle that actually ran -- and "reading" -- the venue's last
check did not answer, which can mean the trading loop has stopped rather than
that anyone decided anything. `/api/webull` has served `halt_basis` since
`_venue_halt` existed and the banner drew only `halt_reason`/`halt_note`, so
an operator reading "VENUE HALTED" had no way to tell "the desk is being
careful" from "nothing may be running at all"
(docs/audit/UI-LINE-BY-LINE.md, finding 5).
"""
from test_dashboard_render import _node_eval, script_source

NAMES = ["haltBasisLine"]


def test_a_cycle_recorded_refusal_reads_as_a_decision_the_desk_made():
    line = _node_eval(NAMES, 'haltBasisLine("cycle")')
    assert "refused to send anything this cycle" in line


def test_an_unreachable_reading_warns_that_the_loop_itself_may_be_down():
    line = _node_eval(NAMES, 'haltBasisLine("reading")')
    assert "the trading loop itself may have stopped" in line
    assert line != _node_eval(NAMES, 'haltBasisLine("cycle")'), \
        "the two bases read identically, which is the defect this exists to fix"


def test_a_dormant_or_unknown_basis_adds_nothing():
    assert _node_eval(NAMES, "haltBasisLine(null)") == ""
    assert _node_eval(NAMES, 'haltBasisLine("")') == ""
    assert _node_eval(NAMES, 'haltBasisLine("bogus")') == "", \
        "an unrecognised basis must not be echoed verbatim into the banner"


def test_the_halt_banner_actually_reads_halt_basis():
    src = script_source()
    assert "w.halt_basis" in src, "/api/webull serves halt_basis and nothing reads it"
    # Not a bare substring check: `function haltBasisLine(basis){` itself
    # contains "haltBasisLine(" once, so that alone would pass with the
    # function defined and never called from the halt banner.
    assert src.count("haltBasisLine(") >= 2, (
        "haltBasisLine is defined but the halt banner never calls it "
        f"(found {src.count('haltBasisLine(')} occurrence(s))")
    assert "haltBasisLine(w.halt_basis)" in src.split(
        "function haltBasisLine", 1)[1], \
        "no call site actually passes w.halt_basis to the reader"
