"""LONG-TERM (27 Oct 2026): the durable state file -- idempotent, restart-safe."""
import datetime as dt

from tbot.market_calendar import ET
from tbot.paper_trading.storage.long_term_log import LongTermLog

DAY = dt.date(2026, 10, 27)
AT = dt.datetime(2026, 10, 27, 9, 45, tzinfo=ET)


class _Lot:
    def __init__(self, quantity, filled_at):
        self.quantity = quantity
        self.filled_at = filled_at


class _Position:
    def __init__(self, occ_symbol, quantity, lots=(), opened_at=None):
        self.occ_symbol = occ_symbol
        self.quantity = quantity
        self.lots = lots
        self.opened_at = opened_at


def test_note_entry_is_idempotent_on_occ_and_filled_at():
    log = LongTermLog(path=None)
    assert log.note_entry(DAY, occ="X", filled_at=AT, side="call", qty=1)
    assert not log.note_entry(DAY, occ="X", filled_at=AT, side="call", qty=1), (
        "a fill reported twice was counted as two lots")
    assert log.fires_on(DAY) == 1


def test_fires_on_counts_only_the_named_day():
    log = LongTermLog(path=None)
    log.note_entry(DAY, occ="X", filled_at=AT, side="call", qty=1)
    log.note_entry(DAY + dt.timedelta(days=1), occ="Y",
                   filled_at=AT + dt.timedelta(days=1), side="put", qty=1)
    assert log.fires_on(DAY) == 1
    assert log.fires_on(DAY + dt.timedelta(days=1)) == 1
    assert log.fires_on(DAY + dt.timedelta(days=5)) == 0


def test_lot_side_reads_a_position_every_lot_of_which_this_strategy_opened():
    log = LongTermLog(path=None)
    log.note_entry(DAY, occ="X", filled_at=AT, side="call", qty=1)
    pos = _Position("X", 1, lots=(_Lot(1, AT),))
    assert log.lot_side(pos) == "call"


def test_lot_side_is_none_for_a_position_another_strategy_opened():
    log = LongTermLog(path=None)
    pos = _Position("X", 1, lots=(_Lot(1, AT),))
    assert log.lot_side(pos) is None


def test_lot_side_is_none_for_a_position_with_a_mixed_origin():
    """One lot this strategy opened, one it did not -- the position is NOT read as this
    strategy's own; it must take the ordinary `should_exit` path."""
    log = LongTermLog(path=None)
    log.note_entry(DAY, occ="X", filled_at=AT, side="call", qty=1)
    other_fill = AT + dt.timedelta(minutes=5)
    pos = _Position("X", 2, lots=(_Lot(1, AT), _Lot(1, other_fill)))
    assert log.lot_side(pos) is None


def test_lot_side_is_none_once_the_lot_is_closed():
    log = LongTermLog(path=None)
    log.note_entry(DAY, occ="X", filled_at=AT, side="call", qty=1)
    assert log.note_sale("X", AT + dt.timedelta(days=10))
    pos = _Position("X", 1, lots=(_Lot(1, AT),))
    assert log.lot_side(pos) is None


def test_note_sale_is_a_no_op_for_a_contract_this_strategy_never_opened():
    log = LongTermLog(path=None)
    assert not log.note_sale("NEVER-OPENED", AT)


def test_restart_safety_a_file_round_trip_preserves_fires_and_lots(tmp_path):
    path = tmp_path / "long_term.json"
    log = LongTermLog(path=path)
    log.note_entry(DAY, occ="X", filled_at=AT, side="call", qty=1)
    reloaded = LongTermLog(path=path)
    assert reloaded.fires_on(DAY) == 1
    pos = _Position("X", 1, lots=(_Lot(1, AT),))
    assert reloaded.lot_side(pos) == "call"


def test_an_unreadable_file_counts_as_already_spent_not_as_zero(tmp_path):
    path = tmp_path / "long_term.json"
    path.write_text("not json at all {{{")
    log = LongTermLog(path=path)
    assert not log.readable
    assert log.fires_on(DAY) >= (1 << 30)
