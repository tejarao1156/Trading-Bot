"""The vocabulary: declarations only (LEARNING-LOOP T1.1)."""
from __future__ import annotations

import math

import pytest

from tbot.shadow_learning.rules import vocabulary as vocab

PLAN_FEATURES = {"rsi5", "macd_hist5", "macd_hist_slope5", "adx5", "momentum_regime", "iv",
                 "delta", "move_from_open_pct", "minute_of_day", "session_range_pos",
                 "vwap_gap_pct"}


def test_the_plans_features_are_all_declared():
    assert set(vocab.FEATURES) >= PLAN_FEATURES


@pytest.mark.parametrize("name", sorted(vocab.FEATURES))
def test_a_feature_has_a_source_a_grid_a_default_and_an_availability(name):
    f = vocab.FEATURES[name]
    assert f.name == name and f.source and f.meaning
    assert f.availability in ("bars", "bars+book")
    assert f.kind in ("number", "category", "flag") and f.scope in ("entry", "hold", "both")
    assert len(f.grid) >= 2 and f.default in f.grid
    assert f.closed_bars_only is True, "no feature may read a forming bar"
    if f.kind == "number":
        assert all(isinstance(g, float) and math.isfinite(g) for g in f.grid)
        assert list(f.grid) == sorted(f.grid) and f.ops == ("<", "<=", ">", ">=")
    else:
        assert f.ops == ("==", "!=")


def test_the_book_features_are_the_ones_that_need_the_book():
    assert {n for n, f in vocab.FEATURES.items() if f.availability == "bars+book"} == {"iv", "delta"}


def test_the_vocabulary_only_declares_it_computes_nothing():
    for f in vocab.FEATURES.values():
        assert not callable(f.default) and not any(callable(g) for g in f.grid)


def test_the_lists_are_closed():
    with pytest.raises(TypeError):
        vocab.FEATURES["new"] = None                # type: ignore[index]
    with pytest.raises(TypeError):
        vocab.RUNG_KINDS["new"] = None              # type: ignore[index]
    with pytest.raises(TypeError):
        vocab.CONTROL_RULE_IDS["x@base"] = "x"      # type: ignore[index]


def test_the_two_signals_the_bot_does_not_record_are_refused_with_their_reason():
    assert set(vocab.REFUSED_BASES) == {"signal_desk:conviction", "signal_desk:negative_gamma"}
    assert "news" in vocab.REFUSED_BASES["signal_desk:conviction"]
    assert "gamma" in vocab.REFUSED_BASES["signal_desk:negative_gamma"]
    assert not set(vocab.REFUSED_BASES) & set(vocab.BASES)


def test_the_origins_and_statuses_are_the_plans():
    assert vocab.ORIGINS == ("operator", "claude", "model", "learner", "council")
    assert vocab.STATUSES == ("candidate", "observed", "control")
