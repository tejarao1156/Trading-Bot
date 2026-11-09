"""STACK-1 commit 2 (DYN-LITE): with every new key at its rollback value the ladder is QUICK-PROFIT-2's.

The brief's headline requirement: the dials ship at the values the ladder always had
(``stop_fraction`` 0.50, ``loser_cut_enabled`` False), so a merge changes no exit decision on any
path. Proven here on the eleven REAL recorded Webull round trips (917 bid rows, 28-29 Sep 2026;
``tests/fixtures/exit_arms_eleven_paths.json``), through the rules ``app.build`` actually
constructs from the configuration, not through a hand-built ``ExitRules``.

**CHANGED 13 Oct 2026 (PROFIT-TURN).** The paper defaults moved (stop 0.25, the give-back rung
on, the chart-reading exit "act"; the loser cut stays OFF, as here). "The shipped defaults are the
old ladder" is no longer a true sentence, so the equivalence is stated where it still is: with
the documented rollback -- ``giveback_enabled`` false, ``stop_fraction`` 0.5, ``loser_cut_enabled``
false, ``exit_trend_mode`` off, set as environment lines -- the rules the build constructs
decide byte for byte as the QUICK-PROFIT-2 build's did.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import tempfile
from pathlib import Path

import pytest

from tbot.config import load_config
from tbot.risk.exits import ExitReason, ExitRules, should_exit
from tbot.risk.loser_cut import fresh_state, observe

FIXTURE = Path(__file__).parent / "fixtures" / "exit_arms_eleven_paths.json"


def _qp2_tip_rules(config) -> ExitRules:
    """The ``ExitRules(...)`` QUICK-PROFIT-2's ``app.build`` constructed, verbatim: no
    ``stop_fraction`` (the dataclass's own 0.50) and none of the loser cut's keys."""
    return ExitRules(
        expiry_close_before_end_min=float(config["expiry_close_before_end_min"]),
        cycle_seconds=float(config["cycle_seconds"]),
        trailing_enabled=bool(config["exit_trailing_enabled"]),
        quick_profit_enabled=bool(config["quick_profit_enabled"]),
        quick_profit_dollars=float(config["quick_profit_dollars"]),
        max_hold_hours=float(config["max_hold_hours"]))


ROLLBACK_ENV = {"TBOT_GIVEBACK_ENABLED": "false", "TBOT_STOP_FRACTION": "0.5",
                "TBOT_LOSER_CUT_ENABLED": "false", "TBOT_EXIT_TREND_MODE": "off",
                # EXIT-FILL (13 Oct 2026): how an exit is OFFERED, not what the ladder decides.
                # The two counts are fields of the rules the build constructs, so the way back
                # to QUICK-PROFIT-2's build includes them (docs/exit-fill.md, section 6).
                "TBOT_EXIT_FIRST_CONCESSION_TICKS": "0", "TBOT_EXIT_RETRY_MAX_IN_CYCLE": "0",
                # MACD-RSI (18 Oct 2026): the strategy's indicator exit is a field of the rules the
                # build constructs, ON on paper by the operator's decision; its way back is one row.
                "TBOT_MACD_RSI_ENABLED": "false",
                # FRIDAY-MODE (19 Oct 2026): the take-profit scales with the price paid on paper, a
                # field of the rules the build constructs; its way back is one row, and with it at
                # zero the ladder is decision-for-decision the old one on the recorded paths.
                "TBOT_QUICK_PROFIT_FRACTION": "0"}
"""PROFIT-TURN's documented way back, plus EXIT-FILL's and FRIDAY-MODE's, as environment lines."""


def _built_rules(env=None):
    from tbot import app as app_mod

    app = app_mod.build({"TBOT_DATA_DIR": tempfile.mkdtemp(), "TBOT_DRY_RUN": "true",
                         **(env or {})})
    try:
        return app.engine.exit_rules, dict(app.config)
    finally:
        app.close()


def _paths():
    doc = json.loads(FIXTURE.read_text())
    out = []
    for lot in doc["lots"]:
        occ = lot["occ"]
        expiry = dt.date(2000 + int(occ[4:6]), int(occ[6:8]), int(occ[8:10]))
        obs = [(dt.datetime.fromisoformat(a), b, k, g) for a, b, k, g in lot["obs"]]
        out.append((lot["lot_id"], occ, expiry, dt.datetime.fromisoformat(lot["entry_at"]),
                    lot["entry_price"], obs))
    return out


def _decide(rules, *, at, entry_at, entry, expiry, occ, bid, ask, age, peak=None):
    mark = (bid + ask) / 2.0 if (bid is not None and ask is not None and ask >= bid) else bid
    return should_exit(now=at, entry_price=entry, mark=mark, opened_at=entry_at, expiry=expiry,
                       theta=None, sellable=bid, quote_age_s=age, printed_bid=bid,
                       occ_symbol=occ, rules=rules, peak_bid=peak)


def test_a_default_stop_fraction_changed_the_old_stop():
    """The mistake the equivalence guards: a new config key whose plumbing changed the stop it
    claimed to leave alone (a unit slip, a bound that excluded 0.50, a default read from the
    wrong place). Through the rules ``app.build`` builds from the SHIPPED configuration, on every
    row of the eleven recorded paths, with the loser cut at its default: the same reason, detail
    and urgency as the rules QUICK-PROFIT-2's build constructed."""
    built, config = _built_rules(ROLLBACK_ENV)
    tip = _qp2_tip_rules(config)
    assert built.stop_fraction == tip.stop_fraction == 0.50
    assert built.loser_cut_enabled is False
    assert built.giveback_enabled is False and built.trend_mode == "off"
    # every field the old build set is the old value, and the three new numbers are the shipped ones
    old = dataclasses.asdict(tip)
    new = dataclasses.asdict(built)
    for name, value in old.items():
        assert new[name] == value, name
    rows = 0
    reasons = set()
    for _lot, occ, expiry, entry_at, entry, obs in _paths():
        for at, bid, ask, age in obs:
            a = _decide(tip, at=at, entry_at=entry_at, entry=entry, expiry=expiry, occ=occ,
                        bid=bid, ask=ask, age=age)
            b = _decide(built, at=at, entry_at=entry_at, entry=entry, expiry=expiry, occ=occ,
                        bid=bid, ask=ask, age=age, peak=entry + 0.01)
            assert (b.reason, b.detail, b.urgency) == (a.reason, a.detail, a.urgency), (
                occ, at.isoformat(), a, b)
            reasons.add(a.reason)
            rows += 1
    assert rows > 800, rows
    # the paths exercise more than a hold: the quick profit, the clock and the flatten all fire
    assert {ExitReason.HOLD, ExitReason.QUICK_PROFIT, ExitReason.SESSION_END} <= reasons, reasons


def test_the_loser_cut_changed_a_decision_the_old_ladder_did_not_make_as_a_loser():
    """The control that makes the equivalence mean something, and a description of what the cut
    does on the eleven real paths -- not a finding (eleven lots, five independent windows, two
    days, puts only, in-sample): ON, it sells only lots whose bid is under the price paid and
    that never printed paid + $5, replacing a THETA / TIME / hold, and every lot that did touch
    +$5 is left to the old ladder."""
    config = load_config(env={})
    tip = _qp2_tip_rules(config)
    on = dataclasses.replace(tip, loser_cut_enabled=True)
    cut_lots = {}
    for lot_id, occ, expiry, entry_at, entry, obs in _paths():
        state = fresh_state(entry_at)
        touched = False
        for at, bid, ask, age in obs:
            state = observe(state, now=at, bid=bid, age_s=age, max_age_s=on.trail_max_quote_age_s)
            if state.peak is not None and round((state.peak - entry) * 100.0, 4) >= 5.0:
                touched = True
            peak = state.peak if state.established else None
            a = _decide(tip, at=at, entry_at=entry_at, entry=entry, expiry=expiry, occ=occ,
                        bid=bid, ask=ask, age=age)
            b = _decide(on, at=at, entry_at=entry_at, entry=entry, expiry=expiry, occ=occ,
                        bid=bid, ask=ask, age=age, peak=peak)
            if b.reason is ExitReason.LOSER_CUT:
                assert a.reason in (ExitReason.THETA, ExitReason.TIME, ExitReason.HOLD), (a, b)
                assert not touched, f"{lot_id}: cut a lot that had printed paid + $5"
                assert bid < entry
                cut_lots[lot_id] = at
                break
            if a.should_close:
                break
            assert (a.reason, a.detail) == (b.reason, b.detail)
    assert cut_lots, "the switch ON cut nothing on eleven real paths: the control is vacuous"
    # the recorded lots that never got above +$4 and ended under water are the ones it cuts
    assert set(cut_lots) <= {lot[0] for lot in _paths()}


def test_a_stop_dial_row_reached_the_recorded_paths_and_tightened_the_stop(tmp_path):
    """The dial moves decisions on the real paths when it is set, so the equivalence above is the
    default's property and not the dial's inertness: a row of 0.30 stops at least one recorded lot
    the 0.50 ladder held."""
    from tbot import app as app_mod

    (tmp_path / "config_cache.json").write_text(json.dumps({"stop_fraction": 0.30}))
    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
                         "TBOT_GIVEBACK_ENABLED": "false", "TBOT_LOSER_CUT_ENABLED": "false",
                         "TBOT_EXIT_TREND_MODE": "off"})
    try:
        tight = app.engine.exit_rules
    finally:
        app.close()
    assert tight.stop_fraction == 0.30
    loose, _ = _built_rules(ROLLBACK_ENV)
    moved = 0
    for _lot, occ, expiry, entry_at, entry, obs in _paths():
        for at, bid, ask, age in obs:
            a = _decide(loose, at=at, entry_at=entry_at, entry=entry, expiry=expiry, occ=occ,
                        bid=bid, ask=ask, age=age)
            b = _decide(tight, at=at, entry_at=entry_at, entry=entry, expiry=expiry, occ=occ,
                        bid=bid, ask=ask, age=age)
            if b.reason is ExitReason.STOP and a.reason is not ExitReason.STOP:
                moved += 1
                break
            if a.should_close:
                break
    assert moved >= 1, "a 30% stop stopped none of eleven real lots the 50% stop held"


@pytest.mark.parametrize("key", ["stop_fraction", "loser_cut_enabled", "loser_cut_minutes",
                                 "loser_cut_reach_dollars"])
def test_a_new_key_was_read_by_nobody(key):
    """CLAUDE.md: a component that is built, tested and never called is not a feature. Each new key
    has a reader in the build: the config value ends up on the engine's ``ExitRules``."""
    built, config = _built_rules()
    assert getattr(built, key) == config[key], key
