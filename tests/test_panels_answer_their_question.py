"""A panel that reports an absence must say what caused it.

Three panels were reported as empty on 2026-09-18 -- "nothing learned",
"nothing ranked", "nothing rejected". All three were telling the truth, and all
three withheld the cause while the cause sat in state they already held. An
honest blank is still a blank.
"""
from __future__ import annotations

import pathlib


def test_the_blockers_panel_leads_with_the_servers_binding_factor_and_verdict():
    """A rejection exists only once something was proposed.

    So on a cycle where nothing was proposed the "Why not trading" panel went
    blank at exactly the moment its own question mattered, while /api/blockers
    held the answer -- and that fallback was the ONLY reader of the endpoint's
    `verdict` and `binding_factor`. UI-7 retired that panel (its in-memory count
    was empty whenever every check refused, which is 99% of refusals) and moved
    the reader to where the answer belongs: the blockers panel, "What is stopping
    a trade right now", which leads with both.
    """
    import re

    import tbot.web.api as api_mod

    page = (pathlib.Path(api_mod.__file__).parent / "static" / "index.html").read_text()
    fn = re.search(r"function renderBlockers\(.*?\n\}\n", page, re.S).group(0)
    assert "bl.binding_factor" in fn and "bl.verdict" in fn, (
        "the blockers panel no longer reads the server's own answer")
    assert "Binding now" in fn
    assert "nothing was proposed, so nothing was" not in page, (
        "the retired fallback is back")


def test_the_learning_panel_shows_progress_toward_the_floor():
    """"Nothing learned" and "4 of 30 graded" are different statements.

    `path_performance` was computed every cycle and served to nobody, which is
    how three defects along the venue chain stayed invisible from the page.
    """
    import tbot.web.api as api_mod

    src = pathlib.Path(api_mod.__file__).read_text()
    assert '"path_performance": getattr(cal, "path_performance", None) or {}' in src

    page = (pathlib.Path(api_mod.__file__).parent / "static" / "index.html").read_text()
    assert "lr.path_performance" in page, "the page does not read it"
    assert "graded</span>" in page, "the floor progress is not rendered"


def test_a_helper_reads_state_rather_than_recomputing_the_decision():
    """A second implementation of a decision is a second decision.

    The binding factor is computed once, by the proposer, and published. This
    note reads it; it must not re-derive it.
    """
    import tbot.web.api as api_mod

    src = pathlib.Path(api_mod.__file__).read_text()
    i = src.index("def _binding_factor_note(")
    body = src[i:src.index("\ndef ", i + 10)]
    for banned in ("score_cluster", "combine_paths", "rank_contracts"):
        assert banned not in body, (
            f"the note recomputes {banned}; it must read what the proposer "
            f"published")
