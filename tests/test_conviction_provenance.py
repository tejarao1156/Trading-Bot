"""One chart read must not corroborate itself.

`lab_signals.conviction` built its first evidence path with `news_path`
regardless of where the reading actually came from. `INSTRUMENT_READ_BY` maps
both `chart` and `structure` onto the chart instrument while `news` is its own,
so a chart-carried reading labelled "news" survived `_one_per_instrument`
alongside `chart_path` and `combine_paths` scored the two as independent
witnesses -- the exact failure that map exists to prevent, and the one
`conviction.reading_path`'s docstring records as already fixed in that module.

Measured at the live pairing when this was found (2026-09-17):

    mislabelled "news"   0.4560   news+chart   agreed   -> clears a 0.40 bar
    true provenance      0.3200   chart        single   -> does not

The fix makes the signal fire less often. That is the direction a correctness
fix moves in, and a test that only checked "still produces a reading" would have
passed against the bug.
"""
from __future__ import annotations

import pathlib

import pytest

from tbot.compute.conviction import (
    INSTRUMENT_READ_BY,
    chart_path,
    combine_paths,
    news_path,
    reading_path,
)
from tbot.compute.regime import Extension, Momentum, Regime

CAP = 0.32          # effective_chart_cap(act_threshold=0.40, live_money=True)
ACT = 0.40


def _regime() -> Regime:
    return Regime(momentum=Momentum.RISING, extension=Extension.OVERBOUGHT,
                  rsi=72.0, macd_line=1.0, macd_signal=0.5,
                  macd_histogram=0.5, bars_used=370, just_crossed=None,
                  notes=())


def test_a_chart_read_labelled_news_is_scored_as_two_witnesses():
    """The bug, pinned as a number so the fix cannot be undone quietly."""
    cp = chart_path(_regime(), cap=CAP)
    inflated = combine_paths([news_path(0.20, "up", ""), cp])
    honest = combine_paths([reading_path(0.20, "up", "", name="chart"), cp])

    assert inflated.score > honest.score
    assert inflated.score == pytest.approx(0.4560, abs=5e-4)
    assert honest.score == pytest.approx(0.3200, abs=5e-4)
    # And it is not cosmetic: it crosses the bar the desk acts on.
    assert inflated.score >= ACT > honest.score


def test_structure_and_chart_share_one_instrument():
    """Why the mislabel mattered: `news` is the only separate instrument."""
    assert INSTRUMENT_READ_BY["structure"] == "chart"
    assert INSTRUMENT_READ_BY["chart"] == "chart"
    assert INSTRUMENT_READ_BY["news"] == "news"


def test_conviction_labels_the_reading_by_its_own_provenance():
    """Read out of the AST, not out of a grep.

    A text search for "news_path(" matches this function's own docstring, which
    cites `score_contract` building `news_path(reading)` -- a legitimate mention
    of the name. Matching prose against a rule about code is the same mistake
    that produced a false positive earlier in this session, so the check walks
    the parsed function and looks at actual Call nodes.

    Behavioural coverage needs a full MarketView carrying a non-None reading,
    which the live bot produced on 417 of 3,032 logged cycles -- rare enough
    that a behavioural-only test would pass for weeks against a reintroduced
    bug.
    """
    import ast

    import tbot.shadow_learning.research.lab_signals as ls

    tree = ast.parse(pathlib.Path(ls.__file__).read_text())
    fn = next(n for n in tree.body
              if isinstance(n, ast.FunctionDef) and n.name == "conviction")

    called = {c.func.id for c in ast.walk(fn)
              if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
    assert "news_path" not in called, (
        "conviction calls news_path again; a chart- or structure-carried "
        "reading will be scored as an independent second witness")
    assert "reading_path" in called, (
        "conviction no longer builds its path with reading_path")

    # ...and the name it passes comes from the view, not a literal.
    kwargs = [k for c in ast.walk(fn) if isinstance(c, ast.Call)
              for k in c.keywords if k.arg == "name"]
    assert kwargs, "reading_path is called without an explicit name"
    src = pathlib.Path(ls.__file__).read_text()
    seg = ast.get_source_segment(src, fn)
    assert "carried_by" in seg, (
        "conviction no longer takes the path name from the reading's own "
        "provenance")
    # ...and identically to the desk, which is the invariant
    # `test_the_control_book_combines_exactly_as_the_desk_combines` guards.
    # Located by its own module, not from lab_signals' folder: the lab moved under
    # tbot.shadow_learning (segregation G) and the desk did not.
    import tbot.compute.decision as decision_mod
    desk = pathlib.Path(decision_mod.__file__)
    expr = 'name=getattr(reading, "carried_by", "news") or "news"'
    assert expr in desk.read_text(), "the desk's own expression changed"
    assert expr.replace('"', "'") in seg.replace('"', "'"), (
        "the lab builds its first evidence path differently from the desk")


def test_the_lab_and_the_desk_label_provenance_the_same_way():
    """Equivalence, not merely correctness, is the property that matters here.

    An earlier draft of this fix folded an unknown `carried_by` onto "chart"
    rather than the desk's "news". That is safer read in isolation -- it can
    only lower a score -- and it would have made the control book measure a
    different rule than the one that trades, which is the failure
    `test_the_lab_and_the_desk_close_on_the_same_predicate` has already caught
    twice on the exit path. The lab copies the desk, including its fallback.
    """
    import tbot.compute.decision as dec
    import tbot.shadow_learning.research.lab_signals as ls

    expr = 'name=getattr(reading, "carried_by", "news") or "news"'
    assert expr in pathlib.Path(dec.__file__).read_text()
    assert expr in pathlib.Path(ls.__file__).read_text()
