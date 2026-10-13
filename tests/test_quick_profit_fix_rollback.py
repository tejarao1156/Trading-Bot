"""QUICK-PROFIT-2, F9: the way back is three settings rows, and nothing tells you to delete them.

CLAUDE.md section 4 records the rollback of the paper override as ``quick_profit_enabled``
false, ``target_friction_multiple`` 10 and ``max_hold_hours`` 2, set as rows (or ``TBOT_*``
variables) and then a restart. The first build's settings-sync tool would have printed "clear it
with --apply" beside each of those rows, and a bare ``--apply`` deletes every row that
disagrees with the built-in configuration -- which, with the override as the default, is
exactly the rollback. The next boot re-seeds the override and nothing says so.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
import json
import tempfile
from pathlib import Path

from tbot.config import DEFAULTS, load_config, standing_rollback_rows
from tbot.market_calendar import ET
from tbot.risk.exits import ExitReason, should_exit
from tbot.risk.rules import r6_profit_target
from tbot.storage import config_sync
from tests.legacy_cost_gate import LEGACY_COST_GATE
from tests.test_config_sync import _Rows, _Table
from tests.test_risk_rules import ctx, quote, single_leg

ROLLBACK = {"quick_profit_enabled": False, "target_friction_multiple": 10.0,
            "max_hold_hours": 2.0}


def _out(capsys) -> str:
    return capsys.readouterr().out


# ----------------------------------------------------------------- the sync tool
def test_the_rollback_rows_were_deleted_by_the_remedy_the_sync_tool_prints(capsys):
    """The reproduction. With the three rollback rows standing, a bare ``--apply`` deleted
    them, and the report beside them said "Clear it with: ... --apply". Now neither."""
    mirror = _Rows(dict(ROLLBACK))
    table = _Table(mirror=mirror)

    code = config_sync.main(["--apply"], table=table, overlay=dict(ROLLBACK))
    text = _out(capsys)

    assert mirror.deleted == [], f"the rollback rows were deleted: {mirror.deleted}"
    assert code == 0
    assert "Clear it with" not in text, text
    assert "documented rollback" in text and "kept on purpose" in text, text
    assert mirror.rows == ROLLBACK


def test_the_report_told_the_operator_to_clear_a_deliberate_rollback_row():
    """The same, one layer down: ``describe`` with the standing rollback named."""
    config = load_config(env={})
    rows = dict(ROLLBACK)
    kept = standing_rollback_rows(config, rows)
    assert kept == set(ROLLBACK)
    lines = config_sync.describe(config_sync.drift(config, rows), deliberate=kept)
    assert len(lines) == 3
    assert all("Clear it with" not in line and "kept on purpose" in line for line in lines)


def test_the_printed_command_did_not_name_the_key(capsys):
    """A stale row that IS drift is cleared by name: the command printed in the report, and the
    one printed when nothing was written, both carry the key."""
    stale = {"target_friction_multiple": 10.0}        # the tier is ON: the row is a hazard
    table = _Table(mirror=_Rows(dict(stale)))
    config = load_config(env={})
    assert standing_rollback_rows(config, stale) == frozenset()

    lines = config_sync.describe(config_sync.drift(config, stale))
    assert lines and f"{config_sync.REMEDY} target_friction_multiple" in lines[0], lines

    code = config_sync.main([], table=table, overlay=dict(stale))
    text = _out(capsys)
    assert code == 1
    assert f"{config_sync.REMEDY} target_friction_multiple" in text.splitlines()[-1], text


def test_a_stale_row_was_still_cleared_by_a_bare_apply(capsys):
    """The counter-case: the ordinary remedy works. A row that is drift, not rollback, is
    deleted by ``--apply`` as before -- but a rollback row beside it is not."""
    rows = {"capital": 5000.0, "target_friction_multiple": 10.0}
    mirror = _Rows(dict(rows))
    config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(rows))
    assert sorted(mirror.deleted) == ["capital", "target_friction_multiple"]


def test_a_rollback_row_beside_a_stale_row_survived_a_bare_apply(capsys):
    """Rollback in force (tier row False), and an unrelated stale row beside it."""
    rows = {**ROLLBACK, "capital": 5000.0}
    mirror = _Rows(dict(rows))
    code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(rows))
    assert mirror.deleted == ["capital"], mirror.deleted
    assert code == 0
    assert set(mirror.rows) == set(ROLLBACK)


def test_naming_a_rollback_row_still_cleared_it(capsys):
    """Going back to the override is an act, and it is available by name."""
    mirror = _Rows(dict(ROLLBACK))
    code = config_sync.main(["--apply", "target_friction_multiple"],
                            table=_Table(mirror=mirror), overlay=dict(ROLLBACK))
    assert mirror.deleted == ["target_friction_multiple"]
    assert code == 0


def test_a_rollback_value_under_a_live_tier_was_taken_for_a_rollback():
    """Only the tier's own state makes the rows deliberate: a multiple of 10 under the $12
    tier is the hazard the boot ERROR names, not a decision."""
    config = load_config(env={})
    assert standing_rollback_rows(config, {"target_friction_multiple": 10.0}) == frozenset()
    assert standing_rollback_rows(config, {"max_hold_hours": 2.0}) == frozenset()
    # the tier switched off by the ENVIRONMENT makes the rows beside it deliberate
    off = load_config(env={"TBOT_QUICK_PROFIT_ENABLED": "false"})
    assert standing_rollback_rows(off, {"target_friction_multiple": 10.0}) == {
        "target_friction_multiple"}


def test_a_value_that_is_not_the_rollback_value_was_kept_as_a_rollback():
    """Equal to the documented value or it is not the documented rollback."""
    rows = {"quick_profit_enabled": False, "target_friction_multiple": 6.0,
            "max_hold_hours": 2.0}
    assert standing_rollback_rows(load_config(env={}), rows) == {
        "quick_profit_enabled", "max_hold_hours"}


# --------------------------------------------------- the rollback, end to end
def _intent(bid: float, ask: float):
    q = quote(bid=bid, ask=ask, last=(bid + ask) / 2)
    return single_leg(quote=q, limit_price=ask, profit_target=q.round_trip_friction() * 10)


def test_rollback_rows_did_not_restore_the_old_cost_gate(monkeypatch):
    """A boot with the three rollback rows gives the OLD decisions: R6 judged at multiple 10
    with no tier (what ``tests/legacy_cost_gate.py`` names), and the ladder on a two-hour clock
    with no quick profit. Through ``app.build`` and the settings cache the bot itself reads."""
    from tbot.app import build

    data = Path(tempfile.mkdtemp())
    (data / "config_cache.json").write_text(json.dumps(ROLLBACK))
    app = build({"TBOT_DATA_DIR": str(data), "TBOT_DRY_RUN": "true"})
    try:
        assert app.config["quick_profit_enabled"] is False
        assert app.config["target_friction_multiple"] == 10.0
        assert app.config["max_hold_hours"] == 2.0
        rules = app.engine.exit_rules
        assert (rules.quick_profit_enabled, rules.max_hold_hours) == (False, 2.0)

        old = {**load_config(env={}), **LEGACY_COST_GATE}
        new = load_config(env={})
        # $5.00 of friction on a $1.42 premium: the old gate admits it, the override refuses.
        wide = _intent(1.37, 1.42)
        assert r6_profit_target(wide, ctx(config=old)).passed
        assert not r6_profit_target(wide, ctx(config=new)).passed
        assert r6_profit_target(wide, ctx(config=app.config)).passed, (
            "a boot with the rollback rows still refuses what the old cost gate admits")
        # and what the old gate refused it still refuses
        huge = _intent(1.20, 1.60)
        assert not r6_profit_target(huge, ctx(config=app.config)).passed

        # The ladder: 90 trading minutes in and flat, the one-hour clock sells and the
        # two-hour one holds; a bid $12 up sells under the override and is held after rollback.
        now = dt.datetime(2026, 10, 13, 11, 0, tzinfo=ET)
        opened = dt.datetime(2026, 10, 13, 9, 31, tzinfo=ET)
        common = dict(now=now, entry_price=1.20, opened_at=opened,
                      expiry=dt.date(2026, 10, 23), theta=-0.01, quote_age_s=5.0)
        flat = should_exit(mark=1.20, sellable=1.19, rules=rules, **common)
        assert flat.reason is ExitReason.HOLD, flat
        up = should_exit(mark=1.33, sellable=1.32, printed_bid=1.32, rules=rules, **common)
        assert up.reason is not ExitReason.QUICK_PROFIT, up
    finally:
        app.close()


def test_the_override_rows_were_not_the_default_a_clean_boot_gives():
    """The counter-case for the test above, on the same path: no rows, the override."""
    from tbot.app import build

    app = build({"TBOT_DATA_DIR": tempfile.mkdtemp(), "TBOT_DRY_RUN": "true"})
    try:
        assert app.config["target_friction_multiple"] == DEFAULTS["target_friction_multiple"]
        assert app.engine.exit_rules.quick_profit_enabled is True
        assert app.engine.exit_rules.max_hold_hours == 1.0
    finally:
        app.close()
