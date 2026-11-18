"""Decision parity: the interpreter against the bot's own ``long_term`` entries.

LEARNING-LOOP T1.4 (a), register R2b-B1. A synthetic ledger and book in a temporary folder; the
real run is reported by ``scripts/rule_loop.py parity``. Every test is named after the mistake it
guards.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3

import pytest

from tbot.shadow_learning.rules import interpret
from tbot.shadow_learning.rules.research import inputs, parity
from tests._rule_replay_support import make_frozen, make_rule, rising_open
from tests.test_rule_replay_session import D1, D2, EVERY, FLOAT, World, _open

OCC_395 = "TSLA261218C00395000"
OCC_400 = "TSLA261218C00400000"
OCC_PUT = "TSLA261218P00365000"


def _ledger(path, rows):
    path.unlink(missing_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE trade_postmortem (id INTEGER PRIMARY KEY, trip_key TEXT, occ_symbol TEXT, "
        "strategy TEXT, market_date TEXT, opened_at TEXT, closed_at TEXT, status TEXT, "
        "entry_snapshot_ts TEXT, net REAL, conditions_json TEXT)")
    for i, r in enumerate(rows, start=1):
        conn.execute("INSERT INTO trade_postmortem VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (i, r.get("trip_key", f"trip{i}"), r["occ"], r.get("strategy", "long_term"),
                      r.get("market_date", D2).isoformat(), r["opened_at"].isoformat(),
                      None if r.get("closed_at") is None else r["closed_at"].isoformat(),
                      "complete", r["snapshot"].isoformat() if r.get("snapshot") else None,
                      r.get("net"), json.dumps({"exit_reason": r.get("reason")})))
    conn.commit()
    conn.close()


def _at(minute: int, second: float = 2.0) -> dt.datetime:
    return _open(D2) + dt.timedelta(minutes=minute, seconds=second)


def _entry(minute: int, occ: str = OCC_395, **extra) -> dict:
    return {"occ": occ, "snapshot": _at(minute), "opened_at": _at(minute, 14.0), **extra}


def _world(tmp_path) -> World:
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, EVERY)
    world.write()
    return world


def _plan(seed="long_term@base", **blocks) -> interpret.Plan:
    return interpret.plan_for(make_rule(seed, make_frozen(), **blocks), float_dollars=FLOAT)


def _check(tmp_path, world, rows, plan=None):
    ledger = tmp_path / "tbot.sqlite3"
    _ledger(ledger, rows)
    plan = plan or _plan()
    return parity.check_decision_parity(ledger_path=ledger, book_root=world.root,
                                        data_dir=world.data, plan=plan), plan, ledger


def test_an_entry_the_interpreter_would_have_made_was_called_a_difference(tmp_path):
    world = _world(tmp_path)
    rows, _unused, _l = _check(tmp_path, world, [_entry(25)])
    assert len(rows) == 1 and rows[0].snapshot_found
    assert rows[0].same_direction is True and rows[0].same_contract is True
    assert rows[0].interp_occ == OCC_395 and rows[0].decision_at is not None


def test_a_different_contract_was_called_the_same(tmp_path):
    world = _world(tmp_path)
    rows, _p, _l = _check(tmp_path, world, [_entry(25, OCC_400)])
    assert rows[0].same_direction is True and rows[0].same_contract is False
    assert OCC_395 in rows[0].note


def test_a_different_direction_was_called_the_same(tmp_path):
    world = _world(tmp_path)
    rows, _p, _l = _check(tmp_path, world, [_entry(25, OCC_PUT)])
    assert rows[0].same_direction is False and rows[0].same_contract is False


def test_the_ledgers_open_lots_were_not_in_the_interpreters_book(tmp_path):
    # the bot already held the 395 call (bought earlier, still open) when it bought the 400
    world = _world(tmp_path)
    earlier = {"occ": OCC_395, "snapshot": _at(13), "opened_at": _at(13, 14.0)}
    rows, _p, _l = _check(tmp_path, world, [earlier, _entry(25, OCC_400)])
    assert rows[1].same_contract is True and rows[1].interp_occ == OCC_400
    assert rows[0].same_contract is True                       # and the first, with no lot held


def test_a_closed_lot_still_held_the_contract_it_was_sold_from(tmp_path):
    world = _world(tmp_path)
    sold = {"occ": OCC_395, "snapshot": _at(13), "opened_at": _at(13, 14.0),
            "closed_at": _at(19, 30.0), "net": 50.0, "reason": "long_term_target"}
    rows, _p, _l = _check(tmp_path, world, [sold, _entry(25, OCC_400)])
    assert rows[1].same_contract is True                      # 395 is cooling off after a profit
    later = {**_entry(37, OCC_395)}
    rows, _p, _l = _check(tmp_path, world, [sold, later])
    assert rows[1].same_contract is True                      # the 15 minute window is over by minute 37


def test_the_days_fill_count_was_not_injected(tmp_path):
    world = _world(tmp_path)
    first = {"occ": OCC_395, "snapshot": _at(13), "opened_at": _at(13, 14.0),
             "closed_at": _at(16, 30.0), "net": -20.0, "reason": "long_term_stop"}
    plan = _plan("long_term@one_a_day")
    rows, _p, _l = _check(tmp_path, world, [first, _entry(25, OCC_400)], plan)
    assert rows[1].stage == "risk" and "entries today" in rows[1].note
    assert rows[1].same_direction is True and rows[1].same_contract is False


def test_an_entry_with_no_recorded_snapshot_was_dropped_from_the_table(tmp_path):
    world = _world(tmp_path)
    missing = {"occ": OCC_395, "snapshot": _at(26, 40.0), "opened_at": _at(26, 55.0)}
    rows, _p, _l = _check(tmp_path, world, [_entry(25), missing])
    assert len(rows) == 2
    assert rows[1].snapshot_found is False and rows[1].stage == "no_snapshot"
    assert rows[1].same_direction is None and "no snapshot" in rows[1].note


def test_a_missing_snapshot_hid_what_the_nearest_earlier_one_said(tmp_path):
    world = _world(tmp_path)
    missing = {"occ": OCC_395, "snapshot": _at(26, 40.0), "opened_at": _at(26, 55.0)}
    rows, _p, _l = _check(tmp_path, world, [missing])
    row = rows[0]
    assert row.snapshot_found is False and row.same_contract is None      # not counted
    assert row.nearby_at is not None and row.nearby_at < missing["opened_at"]
    assert row.nearby_occ == OCC_395 and row.nearby_same_contract is True
    assert "nearest earlier recorded snapshot" in row.note


def test_an_earlier_snapshot_from_another_hour_was_offered_as_the_nearest(tmp_path):
    late = {"occ": OCC_395, "snapshot": _at(300, 40.0), "opened_at": _at(300, 55.0)}
    world2 = World(tmp_path / "w2")
    world2.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world2.book(D2, range(1, 60, 3))                       # nothing recorded near minute 300
    world2.write()
    rows, _p, _l = _check(tmp_path, world2, [late])
    assert rows[0].nearby_at is None


def test_a_ledger_row_without_a_snapshot_stamp_was_matched_to_one(tmp_path):
    world = _world(tmp_path)
    no_stamp = {"occ": OCC_395, "snapshot": None, "opened_at": _at(26, 55.0)}
    rows, _p, _l = _check(tmp_path, world, [no_stamp])
    assert rows[0].snapshot_found is False and "carries no entry snapshot stamp" in rows[0].note


def test_a_session_with_no_recorded_book_was_dropped_from_the_table(tmp_path):
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.write()                                              # bars only
    rows, _p, _l = _check(tmp_path, world, [_entry(25)])
    assert len(rows) == 1 and rows[0].stage == "no_input" and rows[0].same_contract is None


def test_the_ledger_was_opened_for_writing(tmp_path):
    ledger = tmp_path / "tbot.sqlite3"
    _ledger(ledger, [_entry(25), {**_entry(30), "strategy": "opening_drive"}])
    before = (ledger.stat().st_mtime_ns, ledger.read_bytes())
    lots = parity.ledger_long_term_lots(ledger)
    assert [lot.occ for lot in lots] == [OCC_395]              # only long_term, oldest first
    assert (ledger.stat().st_mtime_ns, ledger.read_bytes()) == before
    assert not list(tmp_path.glob("tbot.sqlite3-*"))           # no journal, no WAL left behind


def test_a_naive_ledger_stamp_was_read_as_utc(tmp_path):
    ledger = tmp_path / "tbot.sqlite3"
    _ledger(ledger, [{"occ": OCC_395, "snapshot": None, "opened_at": dt.datetime(2026, 11, 16, 9, 40)}])
    with pytest.raises(ValueError, match="naive"):
        parity.ledger_long_term_lots(ledger)


def test_the_table_did_not_say_it_was_a_wiring_check(tmp_path):
    world = _world(tmp_path)
    rows, plan, ledger = _check(tmp_path, world, [_entry(25), _entry(28, OCC_PUT)])
    text = parity.render(rows, plan=plan, ledger_path=ledger, book_root=world.root)
    assert "wiring check, n=2, not evidence" in text
    assert text.count("\n| ") == 3                            # the header and both rows
    assert "Same direction: **1 of 2**" in text and "Same contract: **1 of 2**" in text
    assert "Compared on the entry's own recorded snapshot: **2 of 2**" in text
    assert "read only" in text


def test_the_frozen_input_of_a_checked_day_was_not_the_replays_own(tmp_path):
    world = _world(tmp_path)
    fi = inputs.freeze_session(book_root=world.root, data_dir=world.data, session=D2)
    lot = parity.LedgerLot(trip_key="t", occ=OCC_395, market_date=D2, opened_at=_at(25, 14.0),
                           closed_at=None, entry_snapshot_ts=_at(25), net=None, exit_reason=None)
    row = parity.parity_row(1, lot, [lot], fi, _plan())
    assert row.same_contract is True


def test_the_ledger_connection_could_write_what_it_read(tmp_path):
    ledger = tmp_path / "tbot.sqlite3"
    _ledger(ledger, [_entry(25)])
    conn = parity.open_read_only(ledger)
    try:
        assert conn.execute("PRAGMA query_only").fetchone()[0] == 1        # the first defence
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM trade_postmortem")
        conn.execute("PRAGMA query_only = 0")                              # lift it: mode=ro holds
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("DELETE FROM trade_postmortem")
    finally:
        conn.close()
    assert len(parity.ledger_long_term_lots(ledger)) == 1


# ------------------------------------------------------- the day an overnight entry was bought on
def _overnight_world(tmp_path) -> World:
    """Friday 13 Nov has a recorded book; Monday 16 Nov has none (the bot's data on that day is
    not the day the lot was bought)."""
    world = World(tmp_path)
    world.path(D1, rising_open() + [rising_open()[-1]] * 330)
    world.book(D1, EVERY)
    world.write()
    return world


def _fri(minute: int, second: float = 2.0) -> dt.datetime:
    return _open(D1) + dt.timedelta(minutes=minute, seconds=second)


def test_an_overnight_entry_was_looked_up_on_the_day_it_closed(tmp_path):
    # The ledger's market_date is the day the trip CLOSED: bought Friday, sold Monday, it reads
    # Monday. The entry was decided on Friday's book, so Friday is the day to look at.
    world = _overnight_world(tmp_path)
    friday = {"occ": OCC_395, "snapshot": _fri(25), "opened_at": _fri(25, 14.0),
              "closed_at": _at(10, 30.0), "net": -40.0, "reason": "long_term_stop",
              "market_date": D2}
    rows, _p, _l = _check(tmp_path, world, [friday])
    assert rows[0].stage != "no_input", rows[0].note
    assert rows[0].snapshot_found is True and rows[0].same_contract is True
    assert rows[0].decision_at is not None and rows[0].decision_at < friday["opened_at"]


def test_an_overnight_lot_was_counted_as_a_fill_of_the_day_it_closed(tmp_path):
    # A lot bought Friday and sold Monday morning is not one of Monday's fills: with a one entry a
    # day rule, Monday's own first entry is still allowed.
    world = _world(tmp_path)
    friday_lot = {"occ": OCC_395, "snapshot": _fri(25), "opened_at": _fri(25, 14.0),
                  "closed_at": _at(5, 30.0), "net": -20.0, "reason": "long_term_stop",
                  "market_date": D2}
    plan = _plan("long_term@one_a_day")
    rows, _p, _l = _check(tmp_path, world, [friday_lot, _entry(25, OCC_400, market_date=D2)], plan)
    assert rows[1].stage != "risk", rows[1].note
    assert rows[1].same_contract is True and "entries today" not in rows[1].note


def test_a_lot_sold_this_morning_stopped_cooling_off_because_it_was_bought_yesterday(tmp_path):
    # Bought Friday, sold at a loss Monday 09:35: Monday's own entry in the same contract an hour
    # later is still inside the loss cool-off, because the SALE was today.
    world = _world(tmp_path)
    friday_lot = {"occ": OCC_395, "snapshot": _fri(25), "opened_at": _fri(25, 14.0),
                  "closed_at": _at(5, 30.0), "net": -20.0, "reason": "long_term_stop",
                  "market_date": D2}
    rows, _p, _l = _check(tmp_path, world, [friday_lot, _entry(25, OCC_395, market_date=D2)])
    assert rows[1].same_contract is False, "the 395 call was sold at a loss at 09:35 today"
    assert rows[1].interp_occ != OCC_395


def _plan_with(provenance: dict) -> interpret.Plan:
    from tbot.config import DEFAULTS
    from tbot.shadow_learning.rules.frozen import FrozenConfig
    from tbot.storage.config_table import NEVER_SHARED
    values = {k: v for k, v in DEFAULTS.items() if k not in NEVER_SHARED}
    # LONG-TERM-SAME-DAY (18 Nov 2026): `make_rule("long_term@base")` is the overnight copy in
    # `PRE_SAME_DAY_SEEDS`, so the freeze pins the rollback row too (see `_rule_replay_support`).
    values["long_term_same_day_only"] = False
    frozen = FrozenConfig(values, provenance=provenance)
    return interpret.plan_for(make_rule("long_term@base", frozen), float_dollars=FLOAT)


def test_the_table_did_not_say_which_environment_the_freeze_read(tmp_path):
    world = _world(tmp_path)
    ledger = tmp_path / "tbot.sqlite3"
    _ledger(ledger, [_entry(25)])
    bare = _plan_with({"environment_names": [], "settings_cache": "/x/config_cache.json",
                       "settings_cache_sha256": "ab" * 32})
    with_env = _plan_with({"environment_names": ["TBOT_MAX_DTE"], "settings_cache": "/x/c.json",
                           "settings_cache_sha256": "cd" * 32})
    unknown = _plan_with({})
    texts = {}
    for name, plan in (("bare", bare), ("with_env", with_env), ("unknown", unknown)):
        rows = parity.check_decision_parity(ledger_path=ledger, book_root=world.root,
                                            data_dir=world.data, plan=plan)
        texts[name] = parity.render(rows, plan=plan, ledger_path=ledger, book_root=world.root)
    assert "No `TBOT_*` environment value was supplied" in texts["bare"]
    assert "abababababab" in texts["bare"]                      # the cache, by hash
    assert "`TBOT_MAX_DTE`" in texts["with_env"] and "No `TBOT_*`" not in texts["with_env"]
    assert "records no environment" in texts["unknown"]
