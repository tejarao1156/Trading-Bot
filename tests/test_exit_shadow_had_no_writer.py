"""EX-D N2: `exit_shadow` had a table (G-D) and no owner to write, resolve or
count it.

`tests/test_exit_shadow_schema.py` proved the table's shape by hand-writing
SQL against it -- correct, but it left every future caller (G-C, the trend
exit rule) to reinvent the natural key, the idempotency and the timezone
discipline every other writer in this package already carries. These tests
exercise the actual module, `tbot.storage.exit_shadow`, that now owns it.
"""
import datetime as dt

import pytest

from tbot.storage.db import connect, migrate
from tbot.storage.exit_shadow import (
    count_resolved_exit_shadows,
    load_exit_shadow,
    record_exit_shadow_verdict,
    resolve_exit_shadow_verdict,
)

VENUE = "webull"
OCC = "TSLA260918C00390000"
OPENED_AT = dt.datetime(2026, 9, 24, 14, 30, tzinfo=dt.UTC)
BAR_TS = dt.datetime(2026, 9, 24, 15, 31, tzinfo=dt.UTC)
SIGNAL_AT = dt.datetime(2026, 9, 24, 15, 31, 5, tzinfo=dt.UTC)
RULE = "TR-DON(10)"


@pytest.fixture()
def db(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _write(db, **overrides):
    kwargs = dict(venue=VENUE, occ_symbol=OCC, opened_at=OPENED_AT, rule=RULE,
                  bar_ts=BAR_TS, signal_at=SIGNAL_AT, avg_cost=1.5, qty=1)
    kwargs.update(overrides)
    return record_exit_shadow_verdict(db, **kwargs)


# --------------------------------------------------------------------- write
def test_a_verdict_is_written_and_readable(db):
    assert _write(db) is True
    rows = load_exit_shadow(db, occ_symbol=OCC)
    assert len(rows) == 1
    row = rows[0]
    assert row.venue == VENUE and row.rule == RULE
    assert row.avg_cost == 1.5 and row.qty == 1
    assert row.resolved is False
    assert row.would_exit_price is None and row.pnl_dollars is None


def test_the_same_bar_written_twice_is_one_row(db):
    """Idempotent on (venue, occ_symbol, opened_at, rule, bar_ts): a retried
    cycle re-evaluating the same closed bar must not duplicate the row."""
    assert _write(db, avg_cost=1.5) is True
    assert _write(db, avg_cost=99.0) is True   # same key; must be a no-op
    rows = load_exit_shadow(db, occ_symbol=OCC)
    assert len(rows) == 1
    assert rows[0].avg_cost == 1.5, (
        "a duplicate write on the same key overwrote the first observation")


def test_two_venues_on_the_same_bar_are_two_rows(db):
    assert _write(db, venue="webull") is True
    assert _write(db, venue="alpaca") is True
    assert len(load_exit_shadow(db, occ_symbol=OCC)) == 2


def test_a_naive_opened_at_was_written_as_if_it_were_utc(db):
    """A naive datetime is an error, not a default-to-UTC (CLAUDE.md §1).

    A guessed zone here would spell a different `opened_at` string on a later
    call made with the real, aware timestamp, silently naming a second
    generation of the same observation.
    """
    naive = dt.datetime(2026, 9, 24, 14, 30)
    assert _write(db, opened_at=naive) is False
    assert load_exit_shadow(db, occ_symbol=OCC) == []


def test_a_naive_bar_ts_was_written_as_if_it_were_utc(db):
    naive = dt.datetime(2026, 9, 24, 15, 31)
    assert _write(db, bar_ts=naive) is False
    assert load_exit_shadow(db, occ_symbol=OCC) == []


# ------------------------------------------------------------------- resolve
def test_a_resolved_verdict_carries_the_shadow_pnl(db):
    _write(db)
    resolved_at = dt.datetime(2026, 9, 24, 16, 0, tzinfo=dt.UTC)
    would_exit_at = dt.datetime(2026, 9, 24, 15, 32, tzinfo=dt.UTC)
    ok = resolve_exit_shadow_verdict(
        db, venue=VENUE, occ_symbol=OCC, opened_at=OPENED_AT, rule=RULE,
        bar_ts=BAR_TS, resolved_at=resolved_at, exit_reason="STOP",
        would_exit_at=would_exit_at, would_exit_price=1.42,
        pnl_dollars=-8.0, pnl_pct=-0.053)
    assert ok is True
    row = load_exit_shadow(db, occ_symbol=OCC)[0]
    assert row.resolved is True
    assert row.exit_reason == "STOP"
    assert row.would_exit_price == 1.42
    assert row.pnl_dollars == -8.0


def test_resolving_an_unwritten_verdict_changed_nothing(db):
    """A resolve on a key nothing was ever written under must not create a
    row -- a grade on an observation that does not exist is not a grade."""
    resolved_at = dt.datetime(2026, 9, 24, 16, 0, tzinfo=dt.UTC)
    ok = resolve_exit_shadow_verdict(
        db, venue=VENUE, occ_symbol=OCC, opened_at=OPENED_AT, rule=RULE,
        bar_ts=BAR_TS, resolved_at=resolved_at, exit_reason="STOP")
    assert ok is False
    assert load_exit_shadow(db, occ_symbol=OCC) == []


def test_a_resolved_verdict_was_resolved_a_second_time_by_a_retry(db):
    """§3.5: the row resolves once, when the position actually closes. A
    retried settle path must not overwrite a graded outcome with a second,
    possibly different, computation."""
    _write(db)
    first = dt.datetime(2026, 9, 24, 16, 0, tzinfo=dt.UTC)
    resolve_exit_shadow_verdict(
        db, venue=VENUE, occ_symbol=OCC, opened_at=OPENED_AT, rule=RULE,
        bar_ts=BAR_TS, resolved_at=first, exit_reason="STOP",
        pnl_dollars=-8.0)

    second = dt.datetime(2026, 9, 24, 16, 30, tzinfo=dt.UTC)
    ok = resolve_exit_shadow_verdict(
        db, venue=VENUE, occ_symbol=OCC, opened_at=OPENED_AT, rule=RULE,
        bar_ts=BAR_TS, resolved_at=second, exit_reason="TARGET",
        pnl_dollars=41.0)
    assert ok is False, "a second resolve on an already-resolved row must be refused"

    row = load_exit_shadow(db, occ_symbol=OCC)[0]
    assert row.exit_reason == "STOP" and row.pnl_dollars == -8.0, (
        "the first grade was overwritten by a retry")


def test_a_naive_resolved_at_was_written_as_if_it_were_utc(db):
    _write(db)
    naive = dt.datetime(2026, 9, 24, 16, 0)
    ok = resolve_exit_shadow_verdict(
        db, venue=VENUE, occ_symbol=OCC, opened_at=OPENED_AT, rule=RULE,
        bar_ts=BAR_TS, resolved_at=naive, exit_reason="STOP")
    assert ok is False
    assert load_exit_shadow(db, occ_symbol=OCC)[0].resolved is False


# --------------------------------------------------------------------- count
def test_the_act_gate_count_only_counts_resolved_rows(db):
    _write(db, bar_ts=BAR_TS)
    _write(db, bar_ts=BAR_TS + dt.timedelta(minutes=1))
    assert count_resolved_exit_shadows(db) == 0

    resolve_exit_shadow_verdict(
        db, venue=VENUE, occ_symbol=OCC, opened_at=OPENED_AT, rule=RULE,
        bar_ts=BAR_TS, resolved_at=dt.datetime(2026, 9, 24, 16, 0,
                                               tzinfo=dt.UTC),
        exit_reason="STOP")
    assert count_resolved_exit_shadows(db) == 1


def test_the_act_gate_count_can_be_narrowed_to_one_rule(db):
    _write(db, rule="TR-DON(10)")
    _write(db, rule="TR-DON(10)+loss_cut")
    now = dt.datetime(2026, 9, 24, 16, 0, tzinfo=dt.UTC)
    resolve_exit_shadow_verdict(
        db, venue=VENUE, occ_symbol=OCC, opened_at=OPENED_AT,
        rule="TR-DON(10)", bar_ts=BAR_TS, resolved_at=now, exit_reason="STOP")
    resolve_exit_shadow_verdict(
        db, venue=VENUE, occ_symbol=OCC, opened_at=OPENED_AT,
        rule="TR-DON(10)+loss_cut", bar_ts=BAR_TS, resolved_at=now,
        exit_reason="STOP")
    assert count_resolved_exit_shadows(db) == 2
    assert count_resolved_exit_shadows(db, rule="TR-DON(10)") == 1


def test_an_unreadable_ledger_counted_as_not_enough_not_zero(db):
    """Unknown is not zero (CLAUDE.md §2): a count the gate could not take
    must not silently satisfy a floor check written as `count and count >= 30`."""
    db.close()   # the simplest unreadable connection: sqlite3.ProgrammingError
    assert count_resolved_exit_shadows(db) is None


# ----------------------------------------------------------------- the wiring
# EA-2 gives the owner its writer. The module's own docstring demanded exactly
# this: a component with passing tests and zero callers is not a feature, so the
# engine's call path is held by the build, not by memory.
def _engine_calls() -> set[str]:
    import ast
    import pathlib

    import tbot.engine as engine_module

    tree = ast.parse(pathlib.Path(engine_module.__file__).read_text())
    return {n.func.attr for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and isinstance(n.func.value, ast.Name) and n.func.value.id == "shadow_store"}


def test_the_engine_calls_record_exit_shadow_verdict():
    """The writer, the pricing, the marker and the resolution each have a caller
    in the engine -- the module's functions are reached from production code."""
    called = _engine_calls()
    assert {"record_exit_shadow_verdict", "price_exit_shadow_verdict",
            "record_exit_shadow_ineligible", "resolve_exit_shadow_verdict",
            "load_exit_shadow"} <= called, called


def test_app_build_hands_the_ledger_to_the_engine():
    """The other half of the call path: ``app.build`` gives the Engine the ledger
    connection the rows are written to (the switch itself is covered in
    ``test_exit_arms_enabled_config.py``)."""
    import pathlib

    import tbot.app as app_module

    assert "exit_shadow_conn=conn," in pathlib.Path(app_module.__file__).read_text()


def test_a_held_lot_reached_the_exit_shadow_table_through_the_engine(tmp_path):
    """End to end: a position held for 30 minutes with the switch on leaves a
    ``HOLD30`` row in the ledger the engine was handed."""
    from tests.test_exit_arms_engine import Rig, _at

    rig = Rig(tmp_path)
    rig.buy(0.95, _at(0), "lot1")
    for m in range(0, 32):
        rig.cycle(_at(m), 0.92)
    assert [r.rule for r in load_exit_shadow(rig.conn)] == ["HOLD30"]
