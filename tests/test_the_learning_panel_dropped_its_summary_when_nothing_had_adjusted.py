"""The learning panel hid its own summary whenever there was nothing to show.

The renderer drew `lr.summary` **only** inside `if(lr.available &&
adjustments.length)`. With `adjustments` empty -- the ordinary state below the
30-observation floor -- the page fell straight to "nothing learned yet /
thresholds adapt once 30 outcomes exist" and dropped the live summary the
endpoint had actually served: `calibration.py` writes a refusal sentence into
`summary` for exactly this reason ("no adjustments yet: 28 observations... 2
name(s) reached the source bucket that are not sources and were refused") so a
writer defect stays visible even with zero adjustments, and the page hid it.
`observations` and `updated_at` were never drawn in either branch
(docs/audit/UI-LINE-BY-LINE.md, finding 3).
"""
from test_dashboard_render import _node_eval, fetched_paths, script_source

NAMES = ["learningPanelHtml", "esc"]


def test_the_summary_is_shown_even_when_there_are_no_adjustments():
    payload = (
        '{available:true,adjustments:[],observations:28,'
        'updated_at:"2026-09-24T12:00:00Z",'
        'summary:"no adjustments yet: 28 observations... 2 name(s) reached '
        'the source bucket that are not sources and were refused '
        '(opening_drive, signal_desk)"}'
    )
    html = _node_eval(NAMES, f"learningPanelHtml({payload})")
    assert "2 name(s) reached the source bucket" in html, (
        "the calibrator's own refusal message never reaches the page when "
        "adjustments is empty -- exactly the branch it exists to cover")


def test_observations_and_updated_at_are_shown_with_or_without_adjustments():
    no_adj = _node_eval(
        NAMES,
        'learningPanelHtml({available:true,adjustments:[],observations:28,'
        'updated_at:"2026-09-24T12:00:00Z",summary:"s"})')
    assert "28 observation" in no_adj
    assert "2026-09-24T12:00:00Z" in no_adj

    with_adj = _node_eval(
        NAMES,
        'learningPanelHtml({available:true,observations:41,'
        'updated_at:"2026-09-25T09:00:00Z",summary:"s",'
        'adjustments:[{key:"source:tier1_wire",describe:"raised 0.10 -> 0.14"}]})')
    assert "41 observation" in with_adj, \
        "observations is dropped once adjustments is nonempty"
    assert "2026-09-25T09:00:00Z" in with_adj


def test_unavailable_calibration_still_shows_its_own_note_not_a_generic_one():
    html = _node_eval(
        NAMES, 'learningPanelHtml({available:false,note:"no calibration yet; '
        'every threshold at its prior"})')
    assert "no calibration yet" in html


def test_a_stray_script_tag_in_the_summary_cannot_reach_the_page():
    html = _node_eval(
        NAMES,
        'learningPanelHtml({available:true,adjustments:[],observations:1,'
        'summary:"<script>evil()</script>"})')
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_the_learning_panel_actually_calls_the_pure_renderer():
    src = script_source()
    # Not a bare substring check: `function learningPanelHtml(lr){` itself
    # contains "learningPanelHtml(" once, so that alone would pass with the
    # function defined and never called.
    assert src.count("learningPanelHtml(") >= 2, (
        "learningPanelHtml is defined but the learning panel never calls it "
        f"(found {src.count('learningPanelHtml(')} occurrence(s))")
    assert "learningPanelHtml(lr)" in src.split(
        "function learningPanelHtml", 1)[1], \
        "no call site actually passes lr to the renderer"
    assert "/api/data/learning" in fetched_paths()
