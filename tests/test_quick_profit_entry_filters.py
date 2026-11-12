"""QUICK-PROFIT must not change which contracts are BOUGHT.

``max_hold_hours`` became a config key (one hour, the exit ladder's TIME rung). Two entry
filters used to derive their decay ceiling from the ladder's hold --
``theta_budget * SESSION_HOURS / hold`` -- and the opening drive even read
``config.get("max_hold_hours")``. Left to follow, the one-hour hold would have doubled both
ceilings from 65% to 130% of premium a day, re-admitting the 95-97%-a-day contracts the drive
was measured to lose on, and the open-clock replay showed the drive then picking different
contracts from the ones it really bought. The operator changed an exit setting; nothing about
entries was asked for. These tests pin the filters to the horizon they were derived for.

13 Oct 2026 (DECAY-HORIZON): the operator then asked for it ("Even short trades with profits
are good") as a setting of its own, ``entry_decay_horizon_hours`` -- one hour by default, two
on prod and for a configuration that names none. What these tests guard is unchanged and is
now stated against that key: the LADDER's ``max_hold_hours`` still cannot move an entry,
whatever it is set to. The new key's own tests are in ``tests/test_entry_decay_horizon.py``.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
import pathlib

import pytest

from tbot.config import DEFAULTS, load_config
from tbot.risk.exits import ENTRY_DECAY_HORIZON_HOURS, ExitRules
from tbot.shadow_learning.compute.opening_drive import select_contract
from tests.test_opening_drive import DAY, _at, _quote, _reading, _snapshot
from tests.test_opening_drive import config as drive_config  # noqa: F401 -- the fixture, by name


def test_the_entry_decay_horizon_is_the_two_hours_it_was_measured_on():
    """The constant is the horizon the filters were DERIVED for -- what prod is pinned at and
    what a configuration that names no horizon reads -- and no longer what the paper bot runs
    (``DEFAULTS["entry_decay_horizon_hours"]``, one hour, 13 Oct 2026)."""
    assert ENTRY_DECAY_HORIZON_HOURS == 2.0
    assert DEFAULTS["max_hold_hours"] == 1.0, "the ladder's hold is the operator's one hour"
    assert DEFAULTS["max_hold_hours"] != ENTRY_DECAY_HORIZON_HOURS
    # read from the declaration, never from a constructed ExitRules (which loads the config)
    assert ExitRules().max_hold_hours == ENTRY_DECAY_HORIZON_HOURS
    # the paper default is a key of its own
    assert DEFAULTS["entry_decay_horizon_hours"] == 1.0


@pytest.mark.parametrize("hold", [0.5, 1.0, 2.0, 4.0])
def test_the_ladders_one_hour_hold_doubled_the_drives_decay_ceiling(drive_config, hold):  # noqa: F811
    """The 2026-09-15 fill that lost $39 decayed at 96.7% of premium a day. Under a 65% ceiling
    the drive takes the slow contract; under a 130% one (the ladder's hold of 1.0 followed) it
    takes the fast one. Whatever the ladder's hold is set to, the drive's choice does not move."""
    fast = _quote(402.0, "C", DAY + dt.timedelta(days=1), delta=0.45,
                  theta=-0.938, **_at(0.6, drive_config))
    slow = _quote(402.0, "C", DAY + dt.timedelta(days=8), delta=0.38,
                  theta=-0.293, **_at(0.6, drive_config))
    # The horizon is pinned at the two hours this fixture's contracts were measured on, ON
    # PURPOSE (13 Oct 2026): the shipped entry horizon became one hour, a 130% a day ceiling,
    # which admits the 125%-a-day `fast` contract. What is under test is that the LADDER's hold
    # does not reach the choice, and that needs a ceiling this pair straddles.
    cfg = {**drive_config, "entry_decay_horizon_hours": 2.0, "max_hold_hours": hold}
    chosen = select_contract(_snapshot([fast, slow]), _reading(), asof=DAY, config=cfg)
    assert chosen is not None and chosen.expiry == slow.expiry, (
        f"with the ladder's hold at {hold}h the drive took {chosen and chosen.occ_symbol}")
    only_fast = select_contract(_snapshot([fast]), _reading(), asof=DAY, config=cfg)
    assert only_fast is None, "nothing inside the ceiling means no trade, at any ladder hold"


def test_the_desk_candidate_universe_followed_the_ladders_hold_into_a_looser_filter():
    """The desk path's ceiling is held too. The wiring hands ``_candidate_universe`` the
    live rules with the hold pinned; the cost estimates beside it keep the real hold. A source
    check, as the exit-rules construction is checked: the call site names the pin."""
    import tbot.app as app_mod

    src = pathlib.Path(app_mod.__file__).read_text()
    assert "max_hold_hours=entry_decay_horizon_hours(config)" in src
    assert src.count("_candidate_universe(view, config=config, cap=cap,") == 1
    call = src[src.index("_candidate_universe(view, config=config, cap=cap,"):][:400]
    assert "replace(" in call and "entry_decay_horizon_hours(config)" in call
    assert 'config.get("max_hold_hours"' not in call and 'config["max_hold_hours"]' not in call


def test_the_drive_read_the_ladders_hold_from_the_config():
    """The drive's own source no longer reads the config key, so an operator setting (or a
    settings row) for the ladder's hold cannot reach its contract choice. The contract choice
    lives in ``contract_selection`` since SEGREGATION-PLAN step 3 (11 Nov 2026), so both files
    are read, and the horizon must be read where the choice is made."""
    import tbot.compute.contract_selection as cs
    import tbot.shadow_learning.compute.opening_drive as od

    for module in (od, cs):
        src = pathlib.Path(module.__file__).read_text()
        assert 'config.get("max_hold_hours"' not in src, module.__name__
    assert "entry_decay_horizon_hours(config)" in pathlib.Path(cs.__file__).read_text()
    assert load_config(env={})["max_hold_hours"] == 1.0


# ----------------------------------------------- consequences that follow the ladder ON PURPOSE
def test_the_shadow_horizon_changed_without_anyone_deciding():
    """The shadow loop's counterfactual is "the hold the exit ladder would apply"
    (``learning/shadow.py::hold_hours``), read from ``config["max_hold_hours"]``. That one is
    left to follow the ladder: it records, it does not buy. Stated here so it cannot move
    silently: new rows carry ``hold_hours`` 1.0 from 2026-10-05, the 136 earlier ones 2.0, and
    each row carries its own (``shadow_prediction.hold_hours``) so a report can tell them apart."""
    from tbot.learning.shadow import hold_hours

    assert hold_hours(load_config(env={})) == 1.0
    assert hold_hours({}) == 2.0, "a configuration without the key is the old two hours"


def test_the_reentry_cooldown_changed_without_anyone_deciding(tmp_path):
    """After a loss the same contract is left alone for ``reentry_cooldown_hours``, which is not
    a config key and falls back to the ladder's hold. With the ladder at one hour the fallback is
    one hour (it was two). This is the one entry-side behaviour the change moves; it is stated,
    not hidden -- the cooldown is "the horizon the thesis was sized for" and the thesis is now an
    hour. Set ``reentry_cooldown_hours`` in the configuration to keep two."""
    from tests.test_exits_and_marks import _book, _engine

    eng = _engine(_book(), None, exit_rules=ExitRules(max_hold_hours=1.0))
    assert eng._cooldown_hours() == 1.0
    eng2 = _engine(_book(), None, exit_rules=ExitRules(max_hold_hours=1.0),
                   config={**load_config(env={}), "reentry_cooldown_hours": 2.0})
    assert eng2._cooldown_hours() == 2.0
