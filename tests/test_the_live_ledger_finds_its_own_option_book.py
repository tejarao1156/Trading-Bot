"""The live ledger finds its own option book, and only its own.

The live start calls ``migrate(conn)`` with **no** ``parquet_dir``
(``app.build``). ``_migrate_v8`` forwards that ``None`` to
``settle_fill_touch``, which then asks ``_book_dir_for_ledger`` whether the
connection is on the ledger configuration names. That positive branch is the
*only* way the live store ever reaches its recorded book, and no test reached
it: every test that omitted the directory asserted the refusal, and every test
that asserted a touch passed the directory explicitly and skipped the branch.

Measured on 2026-09-22: ``return None`` inserted as the first statement of
``_book_dir_for_ledger`` left the full suite green -- 3,890 passed, 0 failed.
Had that regression shipped, every start would have logged nothing (``migrate``
only logs when ``looked_up > 0``), the touch columns would never have filled
again, and the venue panel's touch figures would have frozen at "unasked".

So each test here points ``load_config`` at a temporary data directory through
the environment -- the same source ``build`` reads -- and asserts the book is
found. The last one is the other direction, because requirement zero cuts both
ways: a copy of the ledger somewhere else must still not borrow the book, or
two sources land in one row.
"""
import datetime as dt
import shutil

import pytest

from tbot.config import load_config
from tbot.storage.db import connect, migrate
from tbot.storage.trades import fill_residuals, record_order, settle_fill_touch
from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import (
    order,
)
from tests.test_the_limit_is_placed_away_from_the_touch_so_they_are_two_measurements import (
    snapshot,
    write_book,
)

FILLED_AT = dt.datetime(2026, 9, 18, 14, 16, 11, tzinfo=dt.UTC)
NEXT_DAY = dt.datetime(2026, 9, 19, 20, 0, tzinfo=dt.UTC)
ASK = 1.00


@pytest.fixture()
def data_dir(tmp_path, monkeypatch):
    """A data directory configuration names, exactly as ``build`` resolves it.

    Only ``TBOT_DATA_DIR`` is set, so ``sqlite_path`` and ``parquet_dir`` are
    *derived* from it by ``load_config`` -- the live configuration, where
    neither is set explicitly. The explicit overrides are cleared so a value in
    the developer's shell cannot decide the answer.
    """
    root = tmp_path / "store"
    root.mkdir()
    monkeypatch.setenv("TBOT_DATA_DIR", str(root))
    monkeypatch.delenv("TBOT_SQLITE_PATH", raising=False)
    monkeypatch.delenv("TBOT_PARQUET_DIR", raising=False)
    return root


def book_for(parquet_dir):
    """The recorded book: one snapshot 8s before the fill, one 52s after."""
    return write_book(parquet_dir, [
        snapshot("s1", bid=0.98, ask=ASK, at=FILLED_AT - dt.timedelta(seconds=8)),
        snapshot("s2", bid=0.97, ask=0.99,
                 at=FILLED_AT + dt.timedelta(seconds=52))])


def test_the_live_ledger_finds_its_own_option_book_when_migrate_is_given_no_directory(
        data_dir):
    """The boot path, twice: a first start, a fill, then the restart that settles it.

    This is ``build`` verbatim -- ``load_config()``, ``connect`` on the
    configured ``sqlite_path``, ``migrate(conn)`` with no directory -- because
    the restart *is* this measurement's cadence. The fill must come back with
    the ask the book shows, not as unasked.
    """
    config = load_config()
    book_for(config["parquet_dir"])

    conn = connect(config["sqlite_path"])
    migrate(conn)
    record_order(conn, order("buy", qty=1, price=0.87, limit=1.81, at=FILLED_AT))
    conn.close()

    # The restart.
    conn = connect(load_config()["sqlite_path"])
    migrate(conn)
    row = fill_residuals(conn)[0]
    conn.close()
    assert row["touch_asked"] is True, (
        "the live ledger did not find its own option book: migrate settled "
        "nothing, so every touch on the venue panel stays unasked")
    assert row["touch"] == pytest.approx(ASK)
    assert row["touch_residual"] == pytest.approx(0.13)


def test_settle_fill_touch_without_a_directory_reads_the_configured_book(data_dir):
    """The same branch, asked directly, so the counts it reports are checked too."""
    config = load_config()
    book_for(config["parquet_dir"])
    conn = connect(config["sqlite_path"])
    migrate(conn)
    record_order(conn, order("buy", qty=1, price=0.87, limit=1.81, at=FILLED_AT))

    out = settle_fill_touch(conn, now=NEXT_DAY)
    conn.close()
    assert (out.looked_up, out.resolved) == (1, 1), out.describe()


def test_a_symlinked_data_dir_is_still_the_same_ledger(tmp_path, monkeypatch):
    """Path normalisation: the configured name and the opened file may differ in spelling.

    ``PRAGMA database_list`` reports the path SQLite was opened with, and
    configuration names the path the operator typed. On macOS ``/tmp`` and
    ``/var`` are themselves symlinks, so the two spellings of one file differ
    routinely. Comparing them as strings would call the live ledger a stranger
    and settle nothing, silently. Here configuration names the store through a
    symlink and the connection is opened on the real path.
    """
    real = tmp_path / "real-store"
    real.mkdir()
    alias = tmp_path / "alias-store"
    alias.symlink_to(real, target_is_directory=True)
    monkeypatch.setenv("TBOT_DATA_DIR", str(alias))
    monkeypatch.delenv("TBOT_SQLITE_PATH", raising=False)
    monkeypatch.delenv("TBOT_PARQUET_DIR", raising=False)

    book_for(real / "parquet")
    conn = connect(real / "tbot.sqlite3")
    migrate(conn)
    record_order(conn, order("buy", qty=1, price=0.87, limit=1.81, at=FILLED_AT))

    out = settle_fill_touch(conn, now=NEXT_DAY)
    conn.close()
    assert (out.looked_up, out.resolved) == (1, 1), out.describe()


def test_a_copy_of_the_live_ledger_does_not_borrow_its_option_book(
        data_dir, tmp_path):
    """The other direction: the book exists and would match, and is still refused.

    A copy taken for analysis carries the same fills and the same contracts as
    the live store, so the live book would resolve every one of them -- and
    stamp the copy with a measurement that belongs to a different file. It must
    settle nothing, and the live ledger's own fills must stay unasked by it.
    """
    config = load_config()
    book_for(config["parquet_dir"])
    live = connect(config["sqlite_path"])
    migrate(live)
    live.close()

    elsewhere = tmp_path / "analysis"
    elsewhere.mkdir()
    shutil.copy(config["sqlite_path"], elsewhere / "tbot.sqlite3")
    copy = connect(elsewhere / "tbot.sqlite3")
    migrate(copy)
    record_order(copy, order("buy", qty=1, price=0.87, limit=1.81, at=FILLED_AT))

    out = settle_fill_touch(copy, now=NEXT_DAY)
    row = fill_residuals(copy)[0]
    copy.close()
    assert out.looked_up == 0
    assert "no recorded option book belongs to this ledger" in out.reason
    assert row["touch_asked"] is False
