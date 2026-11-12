"""The candidate framework's evidence accessor must never re-fetch or re-fit the backtest.

TRADE-LEARNING-LOOP candidate framework (8 Nov 2026): the strategy_space candidate handler
re-grades a side's evidence a second time, with one parameter (``strategy_space_bound_z`` or
``strategy_space_min_fold_fraction``) nudged, using this cycle's ALREADY-cached backtest
samples -- never a fresh read of ``evidence/backtest.json``. The new accessor,
``tbot.shadow_learning.strategy_space.live._EvidenceCache.cached_side_samples``, is the one piece of new
plumbing this needs: it must read only what ``get()`` already loaded, and must never itself
call the loader (``load_backtest``) or touch the file a second time.

Each test is named after the mistake it prevents and was proved red by reinstating that
mistake (CLAUDE.md working practice).
"""
from __future__ import annotations

from pathlib import Path

from tbot.shadow_learning.strategy_space.evidence import BacktestEvidence, BacktestSide
from tbot.shadow_learning.strategy_space.live import CachedSideSamples, _EvidenceCache


def _side(sid="S-TEST", side="call", bp=(1.0, 2.0, 3.0), dollars=(10.0, 20.0, 30.0),
          fold_means=(1.0, 2.0), fold_counts=(10, 12)):
    return BacktestSide(strategy_id=sid, side=side, samples_bp=bp, fold_labels=("F0", "F1"),
                        fold_means=fold_means, fold_counts=fold_counts,
                        samples_dollars=dollars)


def _backtest(*sides, status="ok"):
    return BacktestEvidence(status=status, sides={(s.strategy_id, s.side): s for s in sides},
                            generated_at="2026-11-08T05:00:00-05:00", git_sha="abc1234",
                            hurdle_bp=4.0)


class _SpyLoader:
    """Counts calls, so a test can assert the accessor never triggers one."""

    def __init__(self, result):
        self.result = result
        self.calls = 0

    def __call__(self, path):
        self.calls += 1
        return self.result


def test_cached_side_samples_before_any_get_call_returns_none_and_never_loads(tmp_path):
    loader = _SpyLoader(_backtest(_side()))
    cache = _EvidenceCache(tmp_path / "backtest.json", loader)
    assert cache.cached_side_samples("S-TEST", "call", "underlying") is None
    assert loader.calls == 0, "the accessor must never call the loader on its own"


def test_cached_side_samples_after_one_get_reuses_it_without_a_second_load(tmp_path):
    path = tmp_path / "backtest.json"
    path.write_text("{}")
    loader = _SpyLoader(_backtest(_side()))
    cache = _EvidenceCache(path, loader)

    cache.get()
    assert loader.calls == 1

    for _ in range(5):
        result = cache.cached_side_samples("S-TEST", "call", "underlying")
        assert result == CachedSideSamples(samples=(1.0, 2.0, 3.0), fold_means=(1.0, 2.0),
                                           fold_counts=(10, 12))

    assert loader.calls == 1, (
        "cached_side_samples must never trigger a fresh backtest fetch or refit; it reused "
        "the one load() call from get() across every one of these reads")


def test_cached_side_samples_never_stats_or_reloads_even_if_the_file_changes_on_disk(tmp_path):
    """A mutation-test target: if the accessor re-read the file's mtime (the way get() does)
    or called the loader again, this would observe the SECOND backtest, not the first."""
    path = tmp_path / "backtest.json"
    path.write_text("{}")
    first = _backtest(_side(dollars=(10.0, 20.0)))
    second = _backtest(_side(dollars=(999.0, 999.0, 999.0)))
    loader = _SpyLoader(first)
    cache = _EvidenceCache(path, loader)
    cache.get()

    # The file "changes" on disk and the loader would now hand back something else --
    # but the accessor must still see the FIRST cycle's answer, because it never asks again.
    loader.result = second
    path.write_text("{different}")

    result = cache.cached_side_samples("S-TEST", "call", "option")
    assert result == CachedSideSamples(samples=(10.0, 20.0), fold_means=None, fold_counts=None)
    assert loader.calls == 1


def test_cached_side_samples_option_tier_never_carries_fold_data():
    bt = _backtest(_side())
    cache = _EvidenceCache(Path("unused.json"), lambda p: bt)
    cache._backtest = bt  # pretend get() already ran, without needing a real file/loader call
    result = cache.cached_side_samples("S-TEST", "call", "option")
    assert result.samples == (10.0, 20.0, 30.0)
    assert result.fold_means is None
    assert result.fold_counts is None


def test_cached_side_samples_underlying_tier_carries_the_fold_data():
    bt = _backtest(_side())
    cache = _EvidenceCache(Path("unused.json"), lambda p: bt)
    cache._backtest = bt
    result = cache.cached_side_samples("S-TEST", "call", "underlying")
    assert result.samples == (1.0, 2.0, 3.0)
    assert result.fold_means == (1.0, 2.0)
    assert result.fold_counts == (10, 12)


def test_cached_side_samples_returns_none_for_a_side_the_file_does_not_hold():
    bt = _backtest(_side(sid="S-TEST", side="call"))
    cache = _EvidenceCache(Path("unused.json"), lambda p: bt)
    cache._backtest = bt
    assert cache.cached_side_samples("S-TEST", "put", "option") is None
    assert cache.cached_side_samples("S-OTHER", "call", "option") is None


def test_cached_side_samples_returns_none_when_the_cached_file_was_not_ok():
    bt = _backtest(status="missing")
    cache = _EvidenceCache(Path("unused.json"), lambda p: bt)
    cache._backtest = bt
    assert cache.cached_side_samples("S-TEST", "call", "option") is None


def test_cached_side_samples_returns_none_for_an_unknown_tier():
    bt = _backtest(_side())
    cache = _EvidenceCache(Path("unused.json"), lambda p: bt)
    cache._backtest = bt
    assert cache.cached_side_samples("S-TEST", "call", "not-a-real-tier") is None
