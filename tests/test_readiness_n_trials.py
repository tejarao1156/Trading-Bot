"""P-10 (W2-PAGE, LEARN-10, 21 Nov 2026): the page's readiness verdict judged one pooled record as "the only
configuration the desk has run" (`n_trials=1`), while the promotion gate counts every path it can promote
(`len(promotion.ALL_PATHS)`, 16 when this was written). The desk's rules have changed more than six times since 5
Oct, so one trial is the weakest possible deflation, and the record pools strategies and rule versions.

`/api/learning` now passes `len(promotion.ALL_PATHS)` to BOTH `assess_readiness` calls (imported, never retyped),
says what it is and is not corrected for, and the page prints the Wilson low bound beside the break-even in one row.
No gate reads this number (brief LEARN-10, 2.4): it is what the page quotes. `summary()` quotes the first failure, so
the first line he reads can change on the day this merges.

The per-strategy, per-rule-version trial count (what is a trial?) is not built: it needs his definition.
"""
from __future__ import annotations

import ast
from pathlib import Path

from tbot.learning import promotion
from tests.page_harness import js, run_page
from tests.test_readiness import _desk, _sixty_sessions

API = Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "api.py"


def _view(n_trials: int = 81) -> dict:
    from tbot.web.api import _readiness_view
    refl, entries = _sixty_sessions()
    return _readiness_view(_desk(refl, entries, capital=5000.0, n_trials=n_trials))


def test_the_page_readiness_used_one_trial_while_the_promotion_gate_used_sixteen():
    v = _view()
    assert v["n_trials"] == len(promotion.ALL_PATHS), (
        f"the page judged readiness at {v['n_trials']} trial(s); the promotion gate counts "
        f"{len(promotion.ALL_PATHS)} paths")
    assert v["n_trials"] > 1


def test_the_labs_registry_count_deflated_the_desk():
    """The lab's TrialRegistry count (81 here) is the lab's: the desk is not deflated by it. It is judged against
    the paths the promotion gate counts, whatever `state.n_trials` says."""
    assert _view(n_trials=81)["n_trials"] == _view(n_trials=3)["n_trials"] == len(promotion.ALL_PATHS)


def test_a_readiness_call_kept_one_trial_in_the_page_module():
    """BOTH calls (the verdict and the tier-split comparison) take the count from `ALL_PATHS`; a literal 1 on
    either is the mistake."""
    tree = ast.parse(API.read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and getattr(n.func, "id", getattr(n.func, "attr", None)) == "assess_readiness"]
    assert len(calls) >= 2, calls
    for call in calls:
        kw = {k.arg: k.value for k in call.keywords}
        assert "n_trials" in kw, "a readiness call took the default"
        assert not (isinstance(kw["n_trials"], ast.Constant) and kw["n_trials"].value == 1), \
            f"line {call.lineno}: n_trials=1"


def test_the_note_still_called_the_record_the_only_configuration_the_desk_has_run():
    notes = _view().get("notes", [])
    assert not any("only configuration the desk has run" in n for n in notes), notes
    text = " ".join(notes)
    assert f"{len(promotion.ALL_PATHS)} " in text and "not corrected for the rule changes" in text, notes
    assert any("not selected" in n for n in notes) is False, \
        "the claim that the record was not selected from a search is no longer made"


def test_the_computed_verdict_said_how_many_trials_it_was_deflated_for():
    v = _view()
    assert v["n_trials"] == len(promotion.ALL_PATHS) and v["summary"]


# ============================================================ the page prints bound and break-even together
def _draw(tmp_path, v) -> str:
    return run_page(f"renderReadiness({js(v)}); __out=__els['readygate'].innerHTML;", tmp_path=tmp_path)


def test_the_page_drew_the_wilson_bound_and_the_breakeven_in_two_rows(tmp_path):
    v = {**_view(), "wilson_low": 0.3821, "breakeven": 0.4103, "margin": -0.0282}
    html = _draw(tmp_path, v)
    row = html[html.index("Wilson low bound"):]
    row = row[:row.index("</tr>")]
    assert "38.2%" in row and "41.0%" in row, "the bound and the break-even must sit in ONE row"
    assert "short by 2.8 pts" in row, row


def test_a_bound_that_clears_the_breakeven_was_drawn_as_short(tmp_path):
    v = {**_view(), "wilson_low": 0.62, "breakeven": 0.40, "margin": 0.22}
    row = _draw(tmp_path, v)
    row = row[row.index("Wilson low bound"):]
    row = row[:row.index("</tr>")]
    assert "clears it by 22.0 pts" in row and "short by" not in row, row


def test_an_unknown_bound_was_drawn_as_a_number(tmp_path):
    v = {**_view(), "wilson_low": None, "breakeven": None, "margin": None}
    row = _draw(tmp_path, v)
    row = row[row.index("Wilson low bound"):]
    row = row[:row.index("</tr>")]
    assert "—" in row and "pts" not in row, row


def test_the_trial_count_was_not_drawn(tmp_path):
    html = _draw(tmp_path, _view())
    assert "Configurations counted" in html and f">{len(promotion.ALL_PATHS)}<" in html.replace(" ", ""), html
    unknown = _draw(tmp_path, {**_view(), "n_trials": None})
    row = unknown[unknown.index("Configurations counted"):]
    assert "—" in row[:row.index("</tr>")], "an unknown count was drawn as a number"


# ============================================================ W3: the label says the z the bound was computed at
def _wilson_row(html: str) -> str:
    row = html[html.index("Wilson low bound"):]
    return row[:row.index("</tr>")]


def test_a_widened_bound_was_labelled_wilson_95(tmp_path):
    """W3 (REVIEW.md): the row said "Wilson 95% low" while the bound was computed at the Sidak-widened z for 16
    configurations (2.948, not 1.96). The server now serves the z it used (`readiness._z_for_trials`) and the page
    prints it, and prints "95%" nowhere."""
    from tbot.research.metrics import wilson_interval
    from tbot.research.readiness import _z_for_trials

    v = _view()
    z = _z_for_trials(len(promotion.ALL_PATHS))
    assert v["wilson_z"] == z and 2.9 < z < 3.0, (v["wilson_z"], z)
    wins = round(v["win_rate"] * v["trades"])
    assert abs(wilson_interval(wins, v["trades"], z=v["wilson_z"])[0] - v["wilson_low"]) < 1e-9, \
        "the served z is not the one the served bound was computed at"
    row = _wilson_row(_draw(tmp_path, v))
    assert f"z = {z:.3f}" in row and f"widened for {len(promotion.ALL_PATHS)} configurations" in row, row
    assert "95%" not in row, row
    one = _wilson_row(_draw(tmp_path, {**v, "n_trials": 1, "wilson_z": 1.96}))
    assert "z = 1.960" in one and "widened" not in one, one
    unknown = _wilson_row(_draw(tmp_path, {**v, "wilson_z": None, "n_trials": None}))
    assert "z =" not in unknown and "widened" not in unknown, "an unknown z was drawn as a number"


def test_the_empty_verdicts_served_no_z():
    from tbot.web.api import _readiness_view
    empty = _readiness_view(_desk([], {}, capital=5000.0, n_trials=81))
    assert empty["wilson_z"] is None and empty["wilson_low"] is None, empty
