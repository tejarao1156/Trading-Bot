"""The other half of api-1#5: the page must actually draw `mandate.unpriced`.

Serving the field is not enough on its own -- see
`test_every_endpoint_the_api_serves_has_a_reader_in_the_page`'s whole reason
for existing. This pins that the mandate box reads `mandate.unpriced` and
names the position, rather than leaving the served field unread the way
`chain_attempts`, `webull.halt_basis` and the learning summary all were before
this change.
"""
from test_dashboard_render import INDEX, _node_eval, script_source


def test_unpriced_positions_are_named_in_plain_text():
    note = _node_eval(
        ["unpricedNote"],
        'unpricedNote({unpriced:["TSLA260918C00350000"]})')
    assert "TSLA260918C00350000" in note
    assert "1 open position" in note


def test_an_empty_unpriced_list_renders_nothing():
    assert _node_eval(["unpricedNote"], "unpricedNote({unpriced:[]})") == ""
    assert _node_eval(["unpricedNote"], "unpricedNote({})") == ""
    assert _node_eval(["unpricedNote"], "unpricedNote(null)") == ""


def test_multiple_unpriced_positions_are_all_named_and_counted():
    note = _node_eval(
        ["unpricedNote"],
        'unpricedNote({unpriced:["A","B"]})')
    assert "2 open position" in note
    assert "A" in note and "B" in note


def test_the_mandate_panel_has_an_element_to_render_the_note_into():
    assert 'id="webullunpriced"' in INDEX.read_text(encoding="utf-8"), \
        "renderWebull has nothing to put the unpriced note into"
    src = script_source()
    # Not a bare substring check: `function unpricedNote(m){` itself contains
    # "unpricedNote(", so that alone would pass with the function defined and
    # never called.
    calls = src.count("unpricedNote(")
    assert calls >= 2, (
        "the pure reader is defined but renderWebull never calls it "
        f"(found {calls} occurrence(s), expected the declaration plus a call)")
    assert "unpricedNote(m)" in src.split("function unpricedNote", 1)[1], \
        "no call site actually passes the mandate to the reader"
    assert "m.unpriced" in src
