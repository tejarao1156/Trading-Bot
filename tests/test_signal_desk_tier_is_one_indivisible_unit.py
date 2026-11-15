"""TIER-PROMOTION (5 Nov 2026) / architecture audit finding #7, section 10: `signal_desk`'s
five sub-signals (`conviction`, `momentum`, `mean_reversion`, `macd_cross`, `negative_gamma`)
share ONE scoring loop with no code-level separation, so there must be no code path -- today or
reachable by a future one-line change -- that lets one sub-signal place real orders while the
other four stay shadow.

Proven structurally, the same way
`test_the_opening_drives_direction_field_was_the_only_thing_long_term_read_from_it` proves its
own coupling guard: by handing the gate an object that cannot answer any question but the one
key it is allowed to read, and by driving the real engine-level gate with all five tags under
both modes.
"""
import datetime as dt

import pytest

from tbot.broker.simulator import SimulatedBroker
from tbot.config import DEFAULTS, load_config
from tbot.engine import Engine
from tbot.learning.tier_promotion import STRATEGY_MODE_KEYS, promoted_strategies, strategy_group_of
from tbot.market_calendar import ET
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.shadow_learning.compute.signal_desk import LIVE_SIGNALS
from tests.test_risk_rules import quote

NOW = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)


def test_signal_desks_five_sub_signals_all_map_to_the_one_strategy_group():
    groups = {strategy_group_of(tag) for tag in LIVE_SIGNALS}
    assert groups == {"signal_desk"}, (
        f"not every signal_desk sub-signal tag maps to the one 'signal_desk' group: {groups}")


def test_signal_desk_has_exactly_one_mode_key_not_five():
    assert STRATEGY_MODE_KEYS["signal_desk"] == "signal_desk_mode"
    for name in LIVE_SIGNALS:
        per_signal_key = f"signal_desk_{name}_mode"
        assert per_signal_key not in DEFAULTS, (
            f"a per-sub-signal mode key {per_signal_key!r} exists; signal_desk's five "
            "sub-signals could then be independently promoted, which finding #7 says they "
            "structurally cannot be")


class _OnlyFiveModeKeys:
    """A config stand-in that can answer `.get()` for exactly the five strategies' own mode
    keys, and nothing else: any OTHER key -- a per-sub-signal key chief among them -- raises
    instead of silently returning `None`, so a future change that read one would fail this
    test loudly rather than passing by accident.
    """

    def __init__(self, signal_desk_mode: str):
        self._allowed = {
            "opening_drive_mode": "act", "macd_rsi_mode": "act",
            "signal_desk_mode": signal_desk_mode, "long_term_mode": "act",
            "strategy_space_mode": "act",
        }

    def get(self, key, default=None):
        if key not in self._allowed:
            raise AssertionError(
                f"promoted_strategies() read {key!r}; signal_desk must be governed by "
                "signal_desk_mode alone, never a per-sub-signal key")
        return self._allowed[key]


@pytest.mark.parametrize("tag", LIVE_SIGNALS)
@pytest.mark.parametrize("mode,expected_tier", [("shadow", "shadow"), ("act", "paper")])
def test_every_sub_signal_tag_is_governed_by_the_one_shared_key(tag, mode, expected_tier):
    cfg = _OnlyFiveModeKeys(signal_desk_mode=mode)
    tiers = promoted_strategies(cfg)
    assert tiers["signal_desk"] == expected_tier
    assert strategy_group_of(tag) == "signal_desk"


def _engine_for_gate_check(mode: str) -> Engine:
    cfg = {**load_config(env={}), "signal_desk_mode": mode}
    return Engine(ladder=None, portfolio=None, broker=SimulatedBroker(clock=NOW),
                 config=cfg, fetch_news=lambda _n: [], fetch_chain=lambda _n: None,
                 propose=lambda *_: [])


@pytest.mark.parametrize("mode", ["act", "shadow"])
def test_the_engines_real_order_gate_treats_every_sub_signal_identically(mode):
    """The engine-level structural proof: `Engine._tier_blocks_submission` for five intents,
    each tagged with a DIFFERENT sub-signal, under the SAME `signal_desk_mode`, must agree --
    there is no branch in the real gate that reads WHICH sub-signal it is.
    """
    eng = _engine_for_gate_check(mode)
    verdicts = set()
    for tag in LIVE_SIGNALS:
        intent = OrderIntent(legs=[Leg(quote=quote(), side=Side.BUY)], quantity=1,
                             limit_price=1.42, submitted_at=NOW, profit_target=1000.0,
                             meta={"strategy": tag})
        verdicts.add(eng._tier_blocks_submission(intent))
    assert len(verdicts) == 1, (
        f"signal_desk_mode={mode!r} blocked some sub-signal tags and not others -- a "
        "per-sub-signal branch exists where finding #7 says none should")


def test_setting_signal_desk_mode_moves_all_five_sub_signals_together():
    """Direct before/after on the real gate: flipping ONE key moves all five tags from
    blocked to not-blocked and back -- the only way a single settings row could ever let one
    sub-signal trade for real while another stayed shadow is if this test failed.
    """
    shadow_eng = _engine_for_gate_check("shadow")
    paper_eng = _engine_for_gate_check("act")
    for tag in LIVE_SIGNALS:
        intent = OrderIntent(legs=[Leg(quote=quote(), side=Side.BUY)], quantity=1,
                             limit_price=1.42, submitted_at=NOW, profit_target=1000.0,
                             meta={"strategy": tag})
        assert shadow_eng._tier_blocks_submission(intent) is True
        assert paper_eng._tier_blocks_submission(intent) is False
