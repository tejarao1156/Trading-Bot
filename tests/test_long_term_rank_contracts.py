"""LONG-TERM-GATE-FIRST-SHADOW (wave 3, row 17): ``rank_contracts`` and the live picker.

The mistake it guards: a gate-first MEASUREMENT must not move the live pick. ``rank_contracts`` is built
on ``pick_contract`` (each pass adds the contracts ranked so far to ``held``), so ``pick_contract`` is not
edited; these tests hold that the live pick is the first element of the ranking over a grid of the real
chain, and that the picker's own text is byte for byte what it was.
"""
from __future__ import annotations

import ast
import datetime as dt
import hashlib
import itertools
import pathlib

import pytest

from tbot.config import load_config
from tbot.paper_trading.compute.long_term import pick_contract, profile_from_config, rank_contracts

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot" / "paper_trading" / "compute" / "long_term.py"
ASOF = dt.date(2026, 9, 3)
PICK_CONTRACT_SHA256 = "a1bcaf6ae360a870d99b19748891b524427d4e98188f635cc992e83e1df3c814"
"""The SHA-256 of ``pick_contract``'s source segment on the wave-2 join head (``b8d30269``). The gate-first
shadow must not edit the live picker. A later change to the picker on purpose (the live gate-first picker,
which needs a new word from the operator) moves this pin in the same commit."""


def _grid_config(**live):
    return {**load_config(env={}), **live}


@pytest.mark.parametrize("direction", ["up", "down"])
def test_the_ranked_list_changed_the_live_pick(snapshot, direction):
    """Over the real 3 Sep chain: the first ranked contract IS the live pick, for a grid of held sets,
    cooled-off sets and configurations."""
    cfg = _grid_config()
    profile = profile_from_config(cfg)
    base = rank_contracts(snapshot.quotes, direction, asof=ASOF, config=cfg, profile=profile, limit=60)
    assert base, "the premise: the fixture chain has survivors on this side"
    held_sets = [(), (base[0].occ_symbol,), (base[0].occ_symbol, base[1].occ_symbol)]
    cooled_sets = [None, {base[0].occ_symbol: object()}, {base[2].occ_symbol: object()}]
    configs = [cfg, _grid_config(long_term_max_cost_per_contract=500.0),
               _grid_config(long_term_target_dte=40), _grid_config(single_leg_delta_max=0.45)]
    for held, cooled, config in itertools.product(held_sets, cooled_sets, configs):
        prof = profile_from_config(config)
        pick = pick_contract(snapshot.quotes, direction, asof=ASOF, config=config, profile=prof,
                             held=held, cooled_off=cooled)
        ranked = rank_contracts(snapshot.quotes, direction, asof=ASOF, config=config, profile=prof,
                                held=held, cooled_off=cooled, limit=60)
        assert (ranked[0] if ranked else None) == pick, (held, cooled, config.get("long_term_target_dte"))


def test_each_rank_is_what_the_live_picker_would_pick_next(snapshot):
    cfg = _grid_config()
    profile = profile_from_config(cfg)
    ranked = rank_contracts(snapshot.quotes, "down", asof=ASOF, config=cfg, profile=profile, limit=60)
    assert len({q.occ_symbol for q in ranked}) == len(ranked), "a contract was ranked twice"
    for k, q in enumerate(ranked):
        nxt = pick_contract(snapshot.quotes, "down", asof=ASOF, config=cfg, profile=profile,
                            held={r.occ_symbol for r in ranked[:k]})
        assert nxt == q, k


def test_the_ranking_ignored_held_and_cooled_off_contracts(snapshot):
    cfg = _grid_config()
    profile = profile_from_config(cfg)
    top = rank_contracts(snapshot.quotes, "up", asof=ASOF, config=cfg, profile=profile, limit=5)
    held = {top[0].occ_symbol}
    cooled = {top[1].occ_symbol: object()}
    ranked = rank_contracts(snapshot.quotes, "up", asof=ASOF, config=cfg, profile=profile,
                            held=held, cooled_off=cooled, limit=60)
    names = [q.occ_symbol for q in ranked]
    assert top[0].occ_symbol not in names and top[1].occ_symbol not in names
    assert names[0] == top[2].occ_symbol


def test_the_limit_and_the_bad_inputs_were_not_honoured(snapshot):
    cfg = _grid_config()
    profile = profile_from_config(cfg)
    full = rank_contracts(snapshot.quotes, "up", asof=ASOF, config=cfg, profile=profile, limit=500)
    assert len(full) < 500, "the premise: the survivors are fewer than the limit"
    assert rank_contracts(snapshot.quotes, "up", asof=ASOF, config=cfg, profile=profile, limit=3) == full[:3]
    for limit in (0, -4):
        assert rank_contracts(snapshot.quotes, "up", asof=ASOF, config=cfg, profile=profile, limit=limit) == []
    assert rank_contracts(snapshot.quotes, "sideways", asof=ASOF, config=cfg, profile=profile, limit=5) == []
    assert rank_contracts([], "up", asof=ASOF, config=cfg, profile=profile, limit=5) == []


def test_the_callers_held_set_was_changed_by_the_ranking(snapshot):
    cfg = _grid_config()
    profile = profile_from_config(cfg)
    held = {"TSLA260101C00100000"}
    cooled = {"TSLA260101C00200000": object()}
    rank_contracts(snapshot.quotes, "up", asof=ASOF, config=cfg, profile=profile, held=held,
                   cooled_off=cooled, limit=10)
    assert held == {"TSLA260101C00100000"} and list(cooled) == ["TSLA260101C00200000"]


def test_the_live_picker_was_edited_by_the_gate_first_build():
    """``pick_contract`` is the live picker. The gate-first shadow is built on it, never in it."""
    src = SRC.read_text()
    fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "pick_contract")
    digest = hashlib.sha256(ast.get_source_segment(src, fn).encode()).hexdigest()
    assert digest == PICK_CONTRACT_SHA256, (
        "pick_contract changed: the live picker must not change in the shadow-only build (row 17)")
