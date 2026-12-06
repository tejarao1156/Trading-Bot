"""`load_fills` answered an unreadable ledger with `[]`, and `[]` means "no fills".

`load_fills` catches `sqlite3.Error`, logs a WARNING and returns an empty list.
Every caller then read that list as a fact about the ledger:

* `_seed_todays_spend` has an `except` branch whose docstring promises "an
  unreadable ledger leaves the day unmeasured". It could never run: the error
  had already been swallowed, so `engine.seed_spend(day, 0.0)` recorded the day
  as MEASURED at $0 and R16 read a fully untouched budget.
* `rebuild_portfolio` replayed nothing, so the book booted flat at full
  starting cash, and `ledger_venues` answered `()` -- the input that lets
  `_desk_broker` hand an unarmed process a plain `SimulatedBroker`. Reproduced
  by three refuters by corrupting the fill table's root page: three WARNINGs,
  `positions []`, `broker SimulatedBroker`, over a store holding six Webull
  fills -- the 2026-09-22 incident shape, phantom fills written into a real
  desk's record.

Unknown is not zero. The strict read raises to the two callers that must know,
and both catch it: the day stays unmeasured, and an unarmed desk over an
unreadable ledger is halted rather than handed a simulator. Nothing new raises
out of `build`, which is not inside any `try` -- a boot traceback is a process
launchd relaunches every thirty seconds.
"""
import datetime as dt
import sqlite3

from tbot.app import StrandedBookBroker, _seed_todays_spend
from tbot.broker.simulator import SimulatedBroker
from tbot.storage.db import connect, migrate
from tests.test_boot_venue_guard import built, seeded_ledger

NOW = dt.datetime(2026, 9, 22, 15, 0, tzinfo=dt.UTC)


class _Engine:
    def __init__(self):
        self.seeded: list[tuple] = []

    def seed_spend(self, day, spent, entries=None):
        self.seeded.append((day, spent))

    def seed_long_term_entries(self, entries):
        """M-2 (21 Nov 2026): the seed also names today's long_term entries to the engine."""


def test_an_unreadable_ledger_was_seeded_as_a_day_with_nothing_spent():
    conn = sqlite3.connect(":memory:")          # no `fill` table: the SELECT fails
    conn.row_factory = sqlite3.Row
    engine = _Engine()
    _seed_todays_spend(engine, conn, now=NOW)
    assert engine.seeded == [], (
        "an unreadable ledger was recorded as a measured day at $0, so R16 "
        "read the whole daily budget as untouched")


def test_a_readable_ledger_still_seeds_the_day(tmp_path):
    """The other direction: the strict read must not stop the ordinary seed."""
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    engine = _Engine()
    _seed_todays_spend(engine, conn, now=NOW)
    assert engine.seeded == [(dt.date(2026, 9, 22), 0.0)]


def _corrupt_the_fill_table(path) -> None:
    """Overwrite the head of the fill table's root page, as the refuters did.

    `sqlite_master` stays intact, so `migrate`, `has_column` and every other
    step of `build` succeed; only the SELECT over `fill` fails.
    """
    conn = sqlite3.connect(str(path))
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    root = conn.execute(
        "SELECT rootpage FROM sqlite_master WHERE type='table' AND name='fill'"
    ).fetchone()[0]
    page = conn.execute("PRAGMA page_size").fetchone()[0]
    conn.close()
    with open(path, "r+b") as f:
        f.seek((root - 1) * page)
        f.write(b"\xff" * 64)


def test_an_unreadable_ledger_booted_a_venue_desk_onto_a_simulator(tmp_path):
    seeded_ledger(tmp_path)
    _corrupt_the_fill_table(tmp_path / "tbot.sqlite3")
    app = built(tmp_path)
    try:
        assert not isinstance(app.engine.broker, SimulatedBroker), (
            "a ledger that could not be read was taken for an empty one, and "
            "an unarmed process was handed a simulator over a venue desk")
        assert isinstance(app.engine.broker, StrandedBookBroker)
        assert "could not be read" in app.engine.broker.health().detail
    finally:
        app.close()


def test_a_store_that_never_traded_still_boots_onto_the_simulator(tmp_path):
    """Requirement zero: an empty, READABLE ledger is not an unreadable one. A
    fresh laptop, every tmp-path store and the lab must stay on the simulator."""
    app = built(tmp_path)
    try:
        assert isinstance(app.engine.broker, SimulatedBroker)
    finally:
        app.close()
