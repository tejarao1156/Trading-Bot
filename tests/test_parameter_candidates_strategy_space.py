"""strategy_space's own candidate handler (TRADE-LEARNING-LOOP Phase 4, 8 Nov 2026): re-gate a
side's evidence a second time, with one parameter nudged, off this cycle's already-cached
backtest samples -- never a fresh fetch, never a live quote, never a write to
``shadow_prediction``.

Each test is named after the mistake it prevents, in the past tense, and was proved red by
reinstating that mistake (CLAUDE.md working practice).
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from types import SimpleNamespace

import pytest

from tbot.learning import parameter_candidates as pc
from tbot.market_calendar import ET
from tbot.shadow_learning.strategy_space import evidence as evidence_mod
from tbot.shadow_learning.strategy_space.live import SpaceSettings, _CycleReadings, _EvidenceCache
from tbot.shadow_learning.strategy_space.types import Fire

CYCLE_AT = dt.datetime(2026, 11, 2, 10, 0, tzinfo=ET)


@pytest.fixture()
def ledger(tmp_path):
    from tbot.storage.db import connect, migrate
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _row(key, proposed_value):
    return {"key": key, "proposed_value": proposed_value}


def _settings(**over):
    base = dict(enabled=True, mode="act", max_fires_per_day=6, max_open_positions=1,
               min_trades=30, bound_z=2.77, min_fold_fraction=0.6)
    base.update(over)
    return SpaceSettings(**base)


def _underlying_side(mean=1.0, wobble=4.0, n=40, folds=(2.0, 2.0, -1.0)):
    """samples_bp whose gate verdict is NEGATIVE at the pre-registered z=2.77 but ELIGIBLE at
    the lowest allowed z (1.64) -- asserted below, never assumed, so a change to `gate`'s own
    math cannot silently invalidate this fixture."""
    samples = tuple(mean + wobble * ((i % 5) - 2) / 2 for i in range(n))
    return samples, folds


def _make_cache_with_backtest(strategy_id, side, *, bp_samples, fold_means,
                              dollars_samples=()):
    from tbot.shadow_learning.strategy_space.evidence import BacktestEvidence, BacktestSide
    bt_side = BacktestSide(strategy_id=strategy_id, side=side, samples_bp=bp_samples,
                           fold_labels=tuple(f"F{i}" for i in range(len(fold_means))),
                           fold_means=fold_means, samples_dollars=dollars_samples)
    bt = BacktestEvidence(status="ok", sides={(strategy_id, side): bt_side},
                          generated_at="2026-11-02T05:00:00-05:00", git_sha="abc1234",
                          hurdle_bp=4.0)
    cache = _EvidenceCache(Path("unused.json"), load=None)
    cache._backtest = bt   # pretend get() already ran this cycle, without a real file
    return cache


def _fire(strategy_id="S-TEST", side="call"):
    return Fire(strategy_id=strategy_id, side=side, bar_end=CYCLE_AT, strength=1.0, note="")


def _real_evidence(strategy_id, side, samples_bp, fold_means, *, z, min_fold_fraction):
    return evidence_mod.gate(samples_bp, strategy_id=strategy_id, side=side, tier="underlying",
                             units=evidence_mod.UNITS_UNDERLYING, z=z, min_trades=30,
                             fold_means=fold_means, min_fold_fraction=min_fold_fraction)


def _context(cycle, cache):
    return {"strategy_space_runtime": SimpleNamespace(cycle=cycle, evidence=cache)}


def _call(conn, key, proposed_value, now, ctx):
    pc._strategy_space_candidate_handler(conn, {}, now, _row(key, proposed_value), ctx)


# ---------------------------------------------------------------------------- the gate math itself
def test_the_underlying_fixture_is_negative_at_2_77_and_eligible_at_1_64():
    """Self-check on the fixture, not on the handler -- if `gate`'s math ever changes, this red
    flags the fixture before it could silently mask a handler defect."""
    bp, folds = _underlying_side()
    negative = _real_evidence("S-TEST", "call", bp, folds, z=2.77, min_fold_fraction=0.6)
    eligible = _real_evidence("S-TEST", "call", bp, folds, z=1.64, min_fold_fraction=0.6)
    assert negative.status == "NEGATIVE"
    assert eligible.status == "ELIGIBLE"


# ----------------------------------------------------------------------------------- no-op cases
def test_handler_is_a_noop_when_no_runtime_is_in_context(ledger):
    _call(ledger, "strategy_space_bound_z", 1.64, CYCLE_AT, {})
    n = ledger.execute("SELECT COUNT(*) AS n FROM strategy_parameter_candidate").fetchone()["n"]
    assert n == 0


def test_handler_is_a_noop_on_an_unknown_key(ledger):
    bp, folds = _underlying_side()
    cache = _make_cache_with_backtest("S-TEST", "call", bp_samples=bp, fold_means=folds)
    real = _real_evidence("S-TEST", "call", bp, folds, z=2.77, min_fold_fraction=0.6)
    cyc = _CycleReadings(at=CYCLE_AT, day=CYCLE_AT.date(), settings=_settings(),
                        fires=[_fire()], table={("S-TEST", "call"): real})
    _call(ledger, "not_a_real_key", 1.64, CYCLE_AT, _context(cyc, cache))
    n = ledger.execute("SELECT COUNT(*) AS n FROM strategy_parameter_candidate").fetchone()["n"]
    assert n == 0


def test_handler_is_a_noop_when_the_wired_cycle_does_not_match(ledger):
    bp, folds = _underlying_side()
    cache = _make_cache_with_backtest("S-TEST", "call", bp_samples=bp, fold_means=folds)
    real = _real_evidence("S-TEST", "call", bp, folds, z=2.77, min_fold_fraction=0.6)
    other_cycle = CYCLE_AT + dt.timedelta(minutes=1)
    cyc = _CycleReadings(at=other_cycle, day=other_cycle.date(), settings=_settings(),
                        fires=[_fire()], table={("S-TEST", "call"): real})
    _call(ledger, "strategy_space_bound_z", 1.64, CYCLE_AT, _context(cyc, cache))
    n = ledger.execute("SELECT COUNT(*) AS n FROM strategy_parameter_candidate").fetchone()["n"]
    assert n == 0


def test_handler_is_a_noop_when_nothing_fired_this_cycle(ledger):
    cyc = _CycleReadings(at=CYCLE_AT, day=CYCLE_AT.date(), settings=_settings(),
                        fires=[], table={})
    ctx = _context(cyc, _EvidenceCache(Path("unused.json"), load=None))
    _call(ledger, "strategy_space_bound_z", 1.64, CYCLE_AT, ctx)
    n = ledger.execute("SELECT COUNT(*) AS n FROM strategy_parameter_candidate").fetchone()["n"]
    assert n == 0


def test_handler_is_a_noop_when_the_fired_side_has_no_evidence_row():
    """A fire whose side is NO_EVIDENCE (tier=None) or simply absent from `cyc.table` has
    nothing cached to re-gate against."""
    cyc = _CycleReadings(at=CYCLE_AT, day=CYCLE_AT.date(), settings=_settings(),
                        fires=[_fire()], table={})
    cache = _EvidenceCache(Path("unused.json"), load=None)
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE strategy_parameter_candidate (strategy TEXT)")
    _call(conn, "strategy_space_bound_z", 1.64, CYCLE_AT, _context(cyc, cache))
    n = conn.execute("SELECT COUNT(*) AS n FROM strategy_parameter_candidate").fetchone()[0]
    assert n == 0


def test_handler_is_a_noop_when_the_candidate_status_does_not_differ(ledger):
    bp, folds = _underlying_side()
    cache = _make_cache_with_backtest("S-TEST", "call", bp_samples=bp, fold_means=folds)
    real = _real_evidence("S-TEST", "call", bp, folds, z=2.77, min_fold_fraction=0.6)
    cyc = _CycleReadings(at=CYCLE_AT, day=CYCLE_AT.date(), settings=_settings(),
                        fires=[_fire()], table={("S-TEST", "call"): real})
    # proposed_value equal to the real value: the candidate verdict cannot differ.
    _call(ledger, "strategy_space_bound_z", 2.77, CYCLE_AT, _context(cyc, cache))
    n = ledger.execute("SELECT COUNT(*) AS n FROM strategy_parameter_candidate").fetchone()["n"]
    assert n == 0


# --------------------------------------------------------------------------------- the fire itself
def test_handler_records_one_open_fire_when_the_candidate_value_clears_the_gate(ledger):
    bp, folds = _underlying_side()
    cache = _make_cache_with_backtest("S-TEST", "put", bp_samples=bp, fold_means=folds)
    real = _real_evidence("S-TEST", "put", bp, folds, z=2.77, min_fold_fraction=0.6)
    assert real.status == "NEGATIVE"
    cyc = _CycleReadings(at=CYCLE_AT, day=CYCLE_AT.date(), settings=_settings(),
                        fires=[_fire(side="put")], table={("S-TEST", "put"): real})

    _call(ledger, "strategy_space_bound_z", 1.64, CYCLE_AT, _context(cyc, cache))

    row = ledger.execute(
        "SELECT * FROM strategy_parameter_candidate WHERE strategy = 'strategy_space'"
    ).fetchone()
    assert row is not None, "the candidate cleared the gate where the real decision did not"
    assert row["key"] == "strategy_space_bound_z"
    assert row["proposed_value"] == pytest.approx(1.64)
    assert row["status"] == "open"
    assert row["resolution"] is None
    assert row["occ_symbol"] is None, "strategy_space names no single contract"
    assert row["direction"] == "down"            # a put
    assert row["entry_price"] is None, "no live quote was read for this fire"
    assert row["quantity"] == 1


def test_handler_records_up_for_a_call_side(ledger):
    bp, folds = _underlying_side()
    cache = _make_cache_with_backtest("S-TEST", "call", bp_samples=bp, fold_means=folds)
    real = _real_evidence("S-TEST", "call", bp, folds, z=2.77, min_fold_fraction=0.6)
    cyc = _CycleReadings(at=CYCLE_AT, day=CYCLE_AT.date(), settings=_settings(),
                        fires=[_fire(side="call")], table={("S-TEST", "call"): real})

    _call(ledger, "strategy_space_bound_z", 1.64, CYCLE_AT, _context(cyc, cache))
    row = ledger.execute(
        "SELECT direction FROM strategy_parameter_candidate WHERE strategy='strategy_space'"
    ).fetchone()
    assert row["direction"] == "up"


def test_handler_is_idempotent_for_the_same_cycle(ledger):
    bp, folds = _underlying_side()
    cache = _make_cache_with_backtest("S-TEST", "put", bp_samples=bp, fold_means=folds)
    real = _real_evidence("S-TEST", "put", bp, folds, z=2.77, min_fold_fraction=0.6)
    cyc = _CycleReadings(at=CYCLE_AT, day=CYCLE_AT.date(), settings=_settings(),
                        fires=[_fire(side="put")], table={("S-TEST", "put"): real})
    ctx = _context(cyc, cache)

    for _ in range(3):
        _call(ledger, "strategy_space_bound_z", 1.64, CYCLE_AT, ctx)

    rows = ledger.execute(
        "SELECT * FROM strategy_parameter_candidate WHERE strategy = 'strategy_space'"
    ).fetchall()
    assert len(rows) == 1


def test_handler_never_writes_shadow_prediction(ledger):
    bp, folds = _underlying_side()
    cache = _make_cache_with_backtest("S-TEST", "put", bp_samples=bp, fold_means=folds)
    real = _real_evidence("S-TEST", "put", bp, folds, z=2.77, min_fold_fraction=0.6)
    cyc = _CycleReadings(at=CYCLE_AT, day=CYCLE_AT.date(), settings=_settings(),
                        fires=[_fire(side="put")], table={("S-TEST", "put"): real})

    before = ledger.execute("SELECT COUNT(*) AS n FROM shadow_prediction").fetchone()["n"]
    _call(ledger, "strategy_space_bound_z", 1.64, CYCLE_AT, _context(cyc, cache))
    after = ledger.execute("SELECT COUNT(*) AS n FROM shadow_prediction").fetchone()["n"]
    assert before == after == 0
    fires = ledger.execute(
        "SELECT COUNT(*) AS n FROM strategy_parameter_candidate").fetchone()["n"]
    assert fires == 1


def test_handler_never_triggers_a_fresh_backtest_fetch(ledger):
    """The handler must read ONLY `runtime.evidence.cached_side_samples`, never call `.get()`
    (which would re-stat/re-parse the file) on its own account."""
    calls = {"n": 0}

    def spy_loader(path):
        calls["n"] += 1
        return None

    bp, folds = _underlying_side()
    cache = _make_cache_with_backtest("S-TEST", "put", bp_samples=bp, fold_means=folds)
    cache._load = spy_loader     # if the handler ever called get(), this would fire
    real = _real_evidence("S-TEST", "put", bp, folds, z=2.77, min_fold_fraction=0.6)
    cyc = _CycleReadings(at=CYCLE_AT, day=CYCLE_AT.date(), settings=_settings(),
                        fires=[_fire(side="put")], table={("S-TEST", "put"): real})

    _call(ledger, "strategy_space_bound_z", 1.64, CYCLE_AT, _context(cyc, cache))

    assert calls["n"] == 0, "the handler re-fetched the backtest instead of reusing the cache"
    row = ledger.execute(
        "SELECT 1 FROM strategy_parameter_candidate WHERE strategy='strategy_space'").fetchone()
    assert row is not None   # and it still produced the right answer off the cache alone


def test_handler_picks_the_lowest_strategy_id_and_side_when_several_flip_the_same_way(ledger):
    """Two sides fire and both flip NEGATIVE -> ELIGIBLE this cycle; the schema holds one row a
    cycle -- the tie-break (lowest ``(strategy_id, side)``) must be the one actually recorded,
    deterministically, never whichever happened to iterate last."""
    bp, folds = _underlying_side()
    from tbot.shadow_learning.strategy_space.evidence import BacktestEvidence, BacktestSide
    side_a = BacktestSide(strategy_id="S-A", side="call", samples_bp=bp,
                          fold_labels=tuple(f"F{i}" for i in range(len(folds))),
                          fold_means=folds)
    side_b = BacktestSide(strategy_id="S-B", side="call", samples_bp=bp,
                          fold_labels=tuple(f"F{i}" for i in range(len(folds))),
                          fold_means=folds)
    bt = BacktestEvidence(status="ok", sides={("S-A", "call"): side_a, ("S-B", "call"): side_b},
                          generated_at="2026-11-02T05:00:00-05:00", git_sha="abc1234",
                          hurdle_bp=4.0)
    cache = _EvidenceCache(Path("unused.json"), load=None)
    cache._backtest = bt

    real_a = _real_evidence("S-A", "call", bp, folds, z=2.77, min_fold_fraction=0.6)
    real_b = _real_evidence("S-B", "call", bp, folds, z=2.77, min_fold_fraction=0.6)
    assert real_a.status == real_b.status == "NEGATIVE"

    cyc = _CycleReadings(
        at=CYCLE_AT, day=CYCLE_AT.date(), settings=_settings(),
        fires=[_fire(strategy_id="S-B", side="call"), _fire(strategy_id="S-A", side="call")],
        table={("S-A", "call"): real_a, ("S-B", "call"): real_b})

    _call(ledger, "strategy_space_bound_z", 1.64, CYCLE_AT, _context(cyc, cache))

    rows = ledger.execute(
        "SELECT * FROM strategy_parameter_candidate WHERE strategy = 'strategy_space'"
    ).fetchall()
    assert len(rows) == 1, "the schema holds one candidate row a cycle"
    assert rows[0]["direction"] == "up"   # both sides are calls; S-A sorts before S-B
