"""The RSI-to-strength anchors written beside ``chart_path`` must be the ones it computes.

The mistake: the comment read ``70 -> 0.50 rising to 90 -> 0.90``, but
``min(0.90, 0.20 + |rsi-50|/50 * 0.90)`` gives 0.56 at RSI 70 and 30, and
reaches its 0.90 cap at RSI ~88.9, not 90. An operator tuning the 0.40/0.44
bars from the comment believed a bare RSI-70 read sat at 0.50 when it scored
0.56 -- above the 0.44 act threshold by more than the comment implied.

The test reads the anchors from the source rather than restating them, so the
comment cannot drift from the arithmetic again without failing the build.
"""
from __future__ import annotations

import inspect
import re
from types import SimpleNamespace

import pytest

from tbot.compute import conviction
from tbot.compute.conviction import chart_path


def _chart(rsi):
    return SimpleNamespace(
        is_known=True,
        direction="up" if rsi is None or rsi >= 50 else "down",
        rsi=rsi,
        macd_histogram=None,
        just_crossed=None,
    )


def _documented_anchors():
    """Every ``RSI -> strength`` pair in the comment that documents the ramp."""
    src = inspect.getsource(chart_path)
    lines = [ln for ln in src.splitlines()
             if ln.strip().startswith("#") and "->" in ln]
    return [(float(r), float(s))
            for ln in lines
            for r, s in re.findall(r"(\d+(?:\.\d+)?)\s*->\s*(\d\.\d+)", ln)]


def _documented_cap_onsets():
    """Every ``capped at 0.90 from RSI ~X`` statement in the same comment."""
    src = inspect.getsource(chart_path)
    return [float(x) for x in
            re.findall(r"capped at 0\.90 from RSI ~(\d+(?:\.\d+)?)", src)]


def test_chart_strength_at_rsi_70_matches_its_documented_value():
    anchors = _documented_anchors()
    documented = dict(anchors)
    # The comment must keep documenting both RSI-70 and RSI-30; deleting it
    # would pass a consistency check trivially.
    assert 70.0 in documented and 30.0 in documented, anchors
    for rsi, stated in anchors:
        computed = chart_path(_chart(rsi)).score
        assert computed == pytest.approx(stated, abs=0.005), (
            f"comment says RSI {rsi:g} -> {stated}, chart_path computes "
            f"{computed:.4f}")


def test_chart_strength_cap_onset_matches_its_documented_rsi():
    onsets = _documented_cap_onsets()
    assert onsets, "the comment must say where the 0.90 cap begins"
    for x in onsets:
        # The onset is stated on one side of 50; it mirrors on the other.
        for rsi in (x, 100.0 - x):
            nudge = 0.2 if rsi > 50 else -0.2
            assert chart_path(_chart(rsi + nudge)).score == pytest.approx(0.90)
            assert chart_path(_chart(rsi - nudge)).score < 0.90


def test_chart_strength_comment_said_050_at_rsi_70_where_the_code_scores_056():
    # Pins both sides to independent literals, so neither the comment nor the
    # arithmetic can move alone -- and a joint drift (comment and code changed
    # together) cannot pass silently the way it would pass the consistency
    # tests above. The old comment stated 0.50 at RSI 70/30.
    documented = dict(_documented_anchors())
    expected = {70.0: 0.56, 30.0: 0.56, 80.0: 0.74, 20.0: 0.74}
    for rsi, score in expected.items():
        assert documented.get(rsi) == pytest.approx(score), (
            f"comment must state RSI {rsi:g} -> {score}; it states "
            f"{documented.get(rsi)}")
        assert chart_path(_chart(rsi)).score == pytest.approx(score)
    assert sorted(_documented_cap_onsets()) == pytest.approx([11.1, 88.9])
    assert chart_path(_chart(90.0)).score == pytest.approx(0.90)
    assert chart_path(_chart(10.0)).score == pytest.approx(0.90)
    assert chart_path(_chart(50.0 + 38.8)).score < 0.90
    assert conviction.chart_path(_chart(None)).score == pytest.approx(0.50)
