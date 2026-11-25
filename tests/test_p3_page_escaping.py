"""P3-1 (W3-PAGE, 21 Nov 2026): a server string reached the page as markup.

The W2-PAGE verifier (note N4) found three sinks that draw server strings without `esc()`: `#accnotes`, the
trade drill-down rows (`#why-N`) and `#lab`. The scan in `tests/test_dashboard_render.py` did not see them: it is a
list of field NAMES, and `x`, `book`, `carried_by` inside a `whyList` pair and the rest are not on it. A hostile
prefix on every string leaf of the fixture routes, drawn by one real `refresh()`, found four more that the same
scan could not see: the Features table (`since`), the days table (`day`), the source health dot (`status` in a
`class`) and the cycle table (`level`). A model-proposed Strategy Lab book is the one that is fed by a model: its
`book_id` is free text (`validate_proposal` checks the signal, the gates and the numbers, not the id), and the Lab
table drew it as markup.

Every test here puts `<img src=x onerror=window.__pwned=1>` where a server string goes and asserts the tag did not
reach the markup (a tag that is escaped shows as `&lt;img`). They run the page's OWN functions in node
(`tests/page_harness.py`), so a renderer that changes is the one that is tested.
"""
from __future__ import annotations

import copy

from tests import ui3_support as S
from tests.page_harness import js, run_page
from tests.ui7_support import load_pre_ui7_fixture, run

H = "<img src=x onerror=window.__pwned=1>"


def raw(markup) -> bool:
    """Did our tag reach the markup as a tag? Upper case counts: HTML tag names are not case sensitive."""
    return "<img src=x" in str(markup).lower()


def shown_as_text(markup) -> bool:
    return "&lt;img src=x" in str(markup).lower()


def _draw(tmp_path, body: str):
    return run_page(body, tmp_path=tmp_path)


# ========================================================================= #accnotes
def _confidence_routes(notes):
    routes = load_pre_ui7_fixture()
    routes = copy.deepcopy(routes)
    routes["/api/confidence"]["data_accuracy"]["notes"] = notes
    return routes


def test_the_accnotes_panel_drew_a_server_string_unescaped(tmp_path):
    html = run(tmp_path, _confidence_routes([H + "a note", "a plain note"]), "__els['accnotes'].innerHTML")
    assert not raw(html), html
    assert shown_as_text(html), "the text must still be on the page, as text"
    assert "a plain note" in html


def test_a_confidence_answer_without_notes_took_the_refresh_down(tmp_path):
    """`a.notes.map` raised a TypeError on an answer with no `notes` (an older bot). The panels drawn after it,
    the trades list among them, were never drawn."""
    routes = _confidence_routes([])
    del routes["/api/confidence"]["data_accuracy"]["notes"]
    out = run(tmp_path, routes, "({acc:__els['accnotes'].innerHTML, trades:__els['t-trades'].textContent})")
    assert out["acc"] == ""
    assert "closed round trip" in out["trades"], out


# ========================================================================= #why-N
def _hostile_trade():
    row = S.trade(S.TODAY, "13:00", "14:49", net=-15.12)
    row["why_bought"] = {"headline": H + "headline", "strategy": H + "strategy", "carried_by": H + "carried",
                         "event_class": H + "event", "agreement": H + "agreement", "confidence": 0.55,
                         "factors": {H + "fkey": H + "fvalue", "num": 0.5},
                         "greeks": {H + "gkey": 0.31}}
    row["why_sold"] = {"reason": "target", "detail": H + "detail"}
    return row


def test_the_why_row_drew_a_server_string_unescaped(tmp_path):
    body = S.trades_payload([_hostile_trade()])
    html = _draw(tmp_path, f"renderTrades({js(body)}, null); __out=__els['trades'].innerHTML;")
    assert not raw(html), "a trade drill-down value reached the markup as a tag"
    for field in ("carried", "event", "agreement", "strategy", "fkey", "fvalue", "gkey", "detail"):
        assert f"&lt;img src=x onerror=window.__pwned=1&gt;{field}" in html, f"{field} is not on the page as text"


# ========================================================================= #lab
def _lab_payload(book: dict) -> dict:
    base = {"book": "A", "trigger": "signal", "signal": "conviction", "invert": False, "trades": 40, "ready": False,
            "verdict": "review", "net": 1.0, "equity": 1001.0, "open_positions": 0, "act_threshold": 0.3,
            "exploring": False, "cleared_live_bar": 0, "why": "w", "origin": "hand"}
    return {"available": True, "books": [{**base, **book}], "cycles": 1, "n_trials": 1}


def test_the_lab_table_drew_a_server_string_unescaped(tmp_path):
    for field, extra in (("book", {"book": H + "book"}),
                         ("signal", {"signal": H + "signal"}),
                         ("clock book", {"trigger": "clock", "scheduled_at": H + "at", "side": H + "side"}),
                         ("verdict", {"verdict": H + "verdict"}),
                         ("threshold", {"exploring": True, "act_threshold": H + "bar"})):
        html = _draw(tmp_path, f"renderLab({js(_lab_payload(extra))}, null, {{lab_books:{{}}}}); "
                               f"__out=__els['lab'].innerHTML;")
        assert not raw(html), f"{field} reached the Lab table as a tag"


def test_a_model_proposed_book_id_reached_the_lab_as_markup():
    """The premise first: a model-proposed id with markup in it is ACCEPTED by `validate_proposal` as a `BookSpec`.
    Nothing checks the id as text, so the page is the only place it can be made safe (CLAUDE.md section 3)."""
    from tbot.shadow_learning.learning.model_proposed_books import BookProposal, validate_proposal
    spec = validate_proposal(BookProposal(
        book_id=H + "id", name=H + "name", dte_min=2, dte_max=10, max_cost_per_contract=500.0, max_hold_hours=1.0,
        target_fraction=0.3, signal="conviction", gates="explore", hypothesis=H))
    assert not hasattr(spec, "reason"), f"the premise failed: the proposal was rejected ({spec})"
    assert spec.book_id.startswith(H) and spec.origin == "model"


def test_a_book_id_was_drawn_as_markup_in_the_lab_row(tmp_path):
    """D12 (25 Nov 2026): a model-proposed book can no longer reach the Lab (the origin tag and the module went
    with the model layer), but a book id is still server text and goes through ``esc()``."""
    html = _draw(tmp_path, f"renderLab({js(_lab_payload({'book': H + 'id'}))}, "
                           f"{{lab_books:{{}}}}); __out=__els['lab'].innerHTML;")
    assert not raw(html) and shown_as_text(html), html


# ========================================================================= the other sinks the hostile run found
def test_the_features_table_drew_a_server_string_unescaped(tmp_path):
    body = {"features": [{"name": "chain routing", "state": "LIVE", "since": H + "2026-09-04"}]}
    html = _draw(tmp_path, f"renderFeatures({js(body)}); __out=__els['features'].innerHTML;")
    assert not raw(html) and shown_as_text(html), html


def test_the_days_table_drew_a_server_string_unescaped(tmp_path):
    body = S.pnl()
    body["by_day"][0]["day"] = H + body["by_day"][0]["day"]
    html = _draw(tmp_path, f"renderPnl({js(body)}); __out=__els['days'].innerHTML;")
    assert not raw(html) and shown_as_text(html), html


def test_the_health_dot_drew_a_status_inside_a_class_unescaped(tmp_path):
    row = {"source": "benzinga", "status": H + "healthy", "critical": False, "sparse": False, "detail": "",
           "staleness_s": 10.0, "effective_staleness_s": 10.0, "expected_gap_s": 3600, "staleness_basis": "wall",
           "consecutive_failures": 0, "consecutive_unusable": 0, "unusable_limit": 3}
    html = _draw(tmp_path, f"__out=healthRow({js(row)});")
    assert not raw(html), "the status reached a class attribute as a tag"
    assert 'class="dot ' in html
    # The two counters are compared as numbers before they are drawn (`(n||0)>0`), so a string never reaches them;
    # the limit is drawn whenever it is truthy.
    counters = {**row, "status": "healthy", "consecutive_failures": 2, "consecutive_unusable": 1,
                "unusable_limit": H + "3"}
    html = _draw(tmp_path, f"__out=healthRow({js(counters)});")
    assert "2x failed" in html and "1x empty" in html, html
    assert not raw(html) and shown_as_text(html), "the empty-200 limit reached the markup as a tag"


def test_the_cycle_table_drew_a_level_unescaped(tmp_path):
    routes = copy.deepcopy(load_pre_ui7_fixture())
    routes["/api/cycles"][0]["level"] = H + "L0"
    html = run(tmp_path, routes, "__els['cycles'].innerHTML")
    assert not raw(html) and shown_as_text(html), html


def test_the_watchlist_trigger_row_drew_a_server_string_unescaped(tmp_path):
    routes = load_pre_ui7_fixture()
    watch = copy.deepcopy(routes["/api/watchlist"])
    watch["watches"][0].update({"right": H + "P", "strike": H + "350", "dte": H + "2", "sample": H + "9",
                                "validated": True, "hit_rate": 0.6})
    html = _draw(tmp_path, f"renderWatchlist({js(watch)}); __out=__els['watchlist'].innerHTML;")
    assert not raw(html), "a watchlist trigger row value reached the markup as a tag"
    assert shown_as_text(html)


def test_the_watchlist_note_drew_a_server_string_unescaped(tmp_path):
    body = {"available": False, "note": H + "no watchlist"}
    html = _draw(tmp_path, f"renderWatchlist({js(body)}); __out=__els['watchlist'].innerHTML;")
    assert not raw(html) and shown_as_text(html), html


def test_a_proposal_row_drew_a_setting_value_unescaped(tmp_path):
    proposal = {"strategy": "macd_rsi", "key": "macd_rsi_rsi_low", "status": "proposed", "current_value": H + "1",
                "proposed_value": H + "2", "measured_target": H + "3", "independent_n": H + "4"}
    promo = {"strategy": "macd_rsi", "key": "macd_rsi_rsi_low", "old_value": H + "1", "new_value": H + "2",
             "independent_n": H + "4", "applied_at": None}
    out = _draw(tmp_path, f"""__out={{
      proposals: parameterProposalsHtml({js({"available": True, "proposals": [proposal]})}),
      promotions: shadowAutoPromotionsHtml({js({"available": True, "promotions": [promo]})}),
      change: changeRowHtml({js(proposal)})}};""")
    for where, html in out.items():
        assert not raw(html), f"{where}: a setting value reached the markup as a tag"
        assert shown_as_text(html), f"{where}: the value is not on the page as text"


def test_a_proposal_row_drew_a_null_value_as_nothing(tmp_path):
    """F6 of the review. `esc(null)` is "" where the code before P3-1 drew the word "null": a `proposed` row with no
    current value read ` -> 0.5`, which is an unknown drawn as a blank. A dash is the honest word (`lcProposalRowHtml`
    already drew one)."""
    proposal = {"strategy": "macd_rsi", "key": "macd_rsi_rsi_low", "status": "proposed", "current_value": None,
                "proposed_value": None, "measured_target": None, "independent_n": None}
    promo = {"strategy": "macd_rsi", "key": "macd_rsi_rsi_low", "old_value": None, "new_value": None,
             "independent_n": None, "applied_at": None}
    out = _draw(tmp_path, f"""__out={{
      proposals: parameterProposalsHtml({js({"available": True, "proposals": [proposal]})}),
      promotions: shadowAutoPromotionsHtml({js({"available": True, "promotions": [promo]})}),
      change: changeRowHtml({js(proposal)})}};""")
    for where, html in out.items():
        assert "—" in html and "&rarr;" in html, f"{where}: an unknown value was drawn as a blank: {html}"
        assert "null" not in html and "undefined" not in html, (where, html)
        assert "— &rarr; <b>—</b>" in html, f"{where}: both values should be dashes: {html}"
