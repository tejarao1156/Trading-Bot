"""QUICK-PROFIT, the entry side: R6 at the operator's lower cost multiple.

CLAUDE.md section 4 says a trade whose friction exceeds a tenth of its target is refused. The
operator, on paper money (5 Oct 2026), lowered the multiple to 4 and added a $12 quick-profit
tier. Lowering the multiple ALONE would have gutted the gate: every producer sets the stated
target to ``friction x multiple`` and R6 requires ``friction x multiple``, so the rule compared
a number with itself and refused nothing. What keeps it a gate is the third term -- the
per-contract target R6 tests is the SMALLEST of the stated target, the ladder's +50% of the
premium and ``quick_profit_dollars``.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

from dataclasses import replace

import pytest

from tbot.config import DEFAULTS, load_config
from tbot.risk.rules import evaluate, r6_profit_target
from tests.test_risk_rules import ctx, quote, single_leg


def _cfg(**over):
    cfg = load_config(env={})
    cfg.update(over)
    return cfg


def _intent(friction_dollars: float, *, limit: float = 1.42, **kw):
    """A single bought contract whose round-trip friction is ``friction_dollars``, with the
    stated target set exactly as every producer sets it: friction x the multiple."""
    mid = 1.40
    half = friction_dollars / 100.0 / 2.0
    q = quote(bid=round(mid - half, 6), ask=round(mid + half, 6), last=mid)
    assert q.round_trip_friction() == pytest.approx(friction_dollars)
    mult = kw.pop("mult", DEFAULTS["target_friction_multiple"])
    return single_leg(quote=q, limit_price=limit,
                      profit_target=q.round_trip_friction() * mult, **kw)


def test_the_shipped_multiple_and_quick_profit_are_the_operators():
    """4 instead of 10, the $12 tier on, the hold at one hour: the 5 Oct 2026 override."""
    assert DEFAULTS["target_friction_multiple"] == 4.0
    assert DEFAULTS["quick_profit_enabled"] is True
    assert DEFAULTS["quick_profit_dollars"] == 12.0
    assert DEFAULTS["max_hold_hours"] == 1.0


def test_a_wide_spread_contract_passed_the_cost_gate_at_the_lower_multiple():
    """The mistake: at multiple 4 the stated target (friction x 4) equals the requirement
    (friction x 4), so a contract with $4 of friction -- 100x the 2.57 the operator measured
    -- passed. With the $12 tier in the minimum it needs $16 and has $12: refused."""
    cfg = _cfg()
    wide = _intent(4.00)
    v = r6_profit_target(wide, ctx(config=cfg))
    assert not v.passed, v
    assert "$16" in v.detail and "$12" in v.detail, v.detail

    # ... and the same contract is refused through the whole risk engine, not just the rule.
    assert "R6" in evaluate(wide, ctx(config=cfg)).reason_codes


def test_a_measured_contract_still_passes_the_cost_gate_at_the_lower_multiple():
    """The other half: the rule must still admit what the operator wanted admitted. At the
    measured friction of $2.57 a $12 target needs $10.28 and clears it; the line is $3.00."""
    cfg = _cfg()
    assert r6_profit_target(_intent(2.57), ctx(config=cfg)).passed
    assert r6_profit_target(_intent(3.00), ctx(config=cfg)).passed        # $12 needs $12
    over = r6_profit_target(_intent(3.01), ctx(config=cfg))
    assert not over.passed, over


@pytest.mark.parametrize("bid,ask", [(1.39, 1.42), (0.97, 1.00), (2.10, 2.13),
                                     (0.58, 0.61), (1.17, 1.20), (3.44, 3.47)])
def test_a_three_cent_spread_was_refused_by_float_noise_at_the_cost_gate(bid, ask):
    """The mistake: the line sits exactly on a three-cent spread ($3.00 x 4 = the $12 tier),
    and ``ask - bid`` is 0.0299999999 or 0.0300000001 depending on the prices. A raw ``<``
    admitted or refused the same contract on the last bit of a subtraction, and a three-cent
    spread is the commonest one there is. Built exactly as a producer builds it."""
    q = quote(bid=bid, ask=ask, last=round((bid + ask) / 2, 4))
    intent = single_leg(quote=q, limit_price=ask,
                        profit_target=q.round_trip_friction() * 4.0)
    assert r6_profit_target(intent, ctx(config=_cfg())).passed, (bid, ask)
    wider = quote(bid=bid, ask=round(ask + 0.01, 2), last=round((bid + ask) / 2, 4))
    refused = single_leg(quote=wider, limit_price=round(ask + 0.01, 2),
                         profit_target=wider.round_trip_friction() * 4.0)
    assert not r6_profit_target(refused, ctx(config=_cfg())).passed, (bid, ask)


def test_quick_profit_off_changed_the_cost_gate_to_something_other_than_the_old_rule():
    """With the switch off the gate is the old one at whatever multiple is set: at 10 the
    clean fixture's ($2 friction) $15 target is refused and a $50 one admitted; at 4 the
    $4-friction contract clears on its stated target (that is why the tier exists)."""
    old = _cfg(quick_profit_enabled=False, target_friction_multiple=10.0)
    assert not r6_profit_target(single_leg(profit_target=15.0), ctx(config=old)).passed
    assert r6_profit_target(single_leg(profit_target=50.0), ctx(config=old)).passed

    lower_only = _cfg(quick_profit_enabled=False)
    assert r6_profit_target(_intent(4.00), ctx(config=lower_only)).passed


def test_the_cost_gate_message_named_the_wrong_target():
    """The mistake: a refusal that says "stated" when the quick-profit tier did it sends the
    operator looking at the wrong number. The message names the target that was used."""
    cfg = _cfg()

    quick = r6_profit_target(_intent(4.00), ctx(config=cfg))
    assert not quick.passed
    assert "quick-profit" in quick.detail, quick.detail
    assert "stated" not in quick.detail and "exit ladder" not in quick.detail, quick.detail
    assert "4x" in quick.detail and "4.0x" not in quick.detail, quick.detail

    # The ladder's +50% is the smallest only on a very cheap premium: 10 < 12.
    cheap = _intent(3.00, limit=0.20)
    ladder = r6_profit_target(cheap, ctx(config=cfg))
    assert not ladder.passed
    assert "exit ladder" in ladder.detail and "quick-profit" not in ladder.detail, ladder.detail
    assert "$10" in ladder.detail, ladder.detail

    # The stated target is the smallest when a producer states less than either.
    stated = r6_profit_target(replace(_intent(2.00), profit_target=5.0), ctx(config=cfg))
    assert not stated.passed
    assert "stated" in stated.detail and "quick-profit" not in stated.detail, stated.detail


def test_the_cost_gate_named_the_quick_profit_when_the_switch_was_off():
    """With the switch off the tier is not a target anyone sells at, so a refusal must never
    name it."""
    cfg = _cfg(quick_profit_enabled=False, target_friction_multiple=10.0)
    d = r6_profit_target(single_leg(profit_target=15.0), ctx(config=cfg))
    assert not d.passed
    assert "quick-profit" not in d.detail, d.detail


def test_the_quick_profit_tier_was_applied_to_a_spread_the_ladder_cannot_exit_as_one():
    """A spread keeps its stated target: the ladder has no spread-level profit tier to read.
    (No live proposer builds one; this holds the rule to the shape it was written for.)"""
    from tests.test_risk_rules import debit_spread
    cfg = _cfg()
    spread = debit_spread(width=20.0)
    fr = spread.round_trip_friction()
    v = r6_profit_target(replace(spread, profit_target=fr * cfg["target_friction_multiple"]),
                         ctx(config=cfg))
    assert v.passed, v


def test_the_lab_was_judged_against_a_quick_profit_it_never_takes(tmp_path):
    """The mistake: the lab builds its rule config from the live one, so the live $12 tier became
    the target every lab book was held to. The lab's contracts are $300-$900 premiums with
    one-tick ($5) spreads, so every one is over the $3.00 line and the whole lab stopped opening
    (19 tests of ``test_strategy_lab`` went red). A book exits on its own ``exit_rules()``, which
    carry no tier; its R6 must not read one. The multiple still tracks the desk's."""
    from tbot.research.trials import TrialRegistry
    from tbot.shadow_learning.research.lab import StrategyLab
    from tests.test_strategy_lab import NOW

    live = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    assert live["quick_profit_enabled"] is True
    lab = StrategyLab.build(live, journal_path=tmp_path / "lab.jsonl",
                            registry=TrialRegistry(path=tmp_path / "trials.json"), now=NOW)
    assert lab.books, "the lab built no books"
    for book in lab.books:
        cfg = book.spec.config(live)
        assert cfg["quick_profit_enabled"] is False, book.spec.book_id
        assert book.spec.exit_rules().quick_profit_enabled is False, book.spec.book_id
        assert cfg["target_friction_multiple"] == live["target_friction_multiple"], (
            "the lab tracks the desk's multiple, as test_the_live_desk_thresholds_are_untouched_"
            "by_the_lab requires")
    assert live["quick_profit_enabled"] is True, "the live configuration was edited in place"
