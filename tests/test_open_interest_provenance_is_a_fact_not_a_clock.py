"""PRD T9: `oi_asof` was clock arithmetic, and it did not survive a restart.

Two defects in one field.

**(a) It was computed, not read.** ``_previous_session(market_date(at))`` asks
"what was the trading day before today", which is only the right question after
OPRA has published. OPRA disseminates open interest **once**, at ~06:30
Eastern, so between midnight and that cycle the freshest open interest on the
wire still describes the session before yesterday -- and the old arithmetic
claimed yesterday, one whole session too recent.

It was also wrong on every non-trading day, which the PRD does not mention: at
10:00 Eastern on a Saturday there has been no publication since Friday 06:30,
so the open interest describes **Thursday's** close and the old arithmetic
answered Friday. The bot records snapshots at weekends -- 332 `cboe_delayed`
snapshots across 2026-09-16..19 -- so this is a live path, not a corner.

**(b) It was not persisted.** `gex_levels` had ten columns and none of them was
this one, so none of the 6,085 rows on the live ledger can say whose positions
it describes, while `/api/gex` served the field and the page rendered it. A
provenance field that exists only inside the process that computed it does not
survive the restart it exists to survive.

Open interest genuinely IS T-1 and nobody can fix that. Its **provenance** can
be told truthfully, which is the whole point.
"""

from __future__ import annotations

import datetime as dt
import pathlib
import re

import pytest

from tbot.compute.gex import (
    OPRA_OPEN_INTEREST_ET,
    compute_gex,
    open_interest_asof,
)
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate
from tbot.storage.history import record_snapshot

# 2026-09-18 is a Friday; 09-17 a Thursday; 09-16 a Wednesday; 09-19 a Saturday.
FRIDAY = dt.date(2026, 9, 18)
THURSDAY = dt.date(2026, 9, 17)
WEDNESDAY = dt.date(2026, 9, 16)


# ----------------------------------------------------------------- (a) the clock
def test_oi_asof_before_the_opra_open_interest_cycle_is_not_yesterday():
    """02:00 Eastern on a Friday: the last publication was THURSDAY 06:30.

    That cycle carried Wednesday's close. Reading it as Thursday's is a whole
    session of dealer positioning that had not happened yet, attached to every
    gamma map computed in the six and a half hours before the open-interest
    cycle runs.
    """
    before = dt.datetime.combine(FRIDAY, dt.time(2, 0), tzinfo=ET)
    after = dt.datetime.combine(FRIDAY, dt.time(10, 0), tzinfo=ET)

    assert open_interest_asof(before) == WEDNESDAY
    assert open_interest_asof(after) == THURSDAY

    # The boundary itself, both sides, because "~06:30" is the whole fix.
    edge = dt.datetime.combine(FRIDAY, OPRA_OPEN_INTEREST_ET, tzinfo=ET)
    assert open_interest_asof(edge) == THURSDAY
    assert open_interest_asof(edge - dt.timedelta(minutes=1)) == WEDNESDAY


def test_oi_asof_on_a_day_the_market_never_opened_is_not_the_day_before_it():
    """Saturday 10:00 Eastern. No cycle has run since Friday 06:30.

    So the open interest is Thursday's close, not Friday's -- Friday's will not
    be published until Monday morning. The PRD names only the before-06:30 half
    of this defect; the weekend half is the same error with a different cause,
    and the bot runs at weekends.
    """
    saturday = dt.datetime(2026, 9, 19, 10, 0, tzinfo=ET)
    sunday = dt.datetime(2026, 9, 20, 10, 0, tzinfo=ET)
    assert open_interest_asof(saturday) == THURSDAY
    assert open_interest_asof(sunday) == THURSDAY
    # Monday morning after the cycle: Friday's close, at last.
    monday = dt.datetime(2026, 9, 21, 10, 0, tzinfo=ET)
    assert open_interest_asof(monday) == FRIDAY


def test_oi_asof_reads_the_exchange_calendar_rather_than_counting_days():
    """July 3 2026 is a FULL closure, not the half day a casual reading assumes.

    Monday 2026-07-06 at 10:00 Eastern: the previous session is 2026-07-02, not
    2026-07-05 and not 2026-07-03. Never a hard-coded list.
    """
    after_july_4 = dt.datetime(2026, 7, 6, 10, 0, tzinfo=ET)
    assert open_interest_asof(after_july_4) == dt.date(2026, 7, 2)


def test_the_market_date_behind_oi_asof_is_eastern_never_utc():
    """23:30Z on a Friday is still Friday's session, 19:30 Eastern.

    Taking the UTC date would file it under Saturday and hand it Thursday's
    open interest -- the "at 21:34 Eastern the UTC date is already tomorrow"
    mistake, in a provenance label instead of in a price.
    """
    late = dt.datetime(2026, 9, 18, 23, 30, tzinfo=dt.UTC)
    assert open_interest_asof(late) == THURSDAY


def test_an_unanswerable_calendar_is_reported_as_unknown_not_as_a_date():
    """Unknown is not a date, and a cycle never raises for a label.

    A naive timestamp is an error rather than a default-to-UTC, and
    `market_date` raises on one. That raise must not reach the cycle, and the
    answer must not be a guess.
    """
    assert open_interest_asof(dt.datetime(2026, 9, 18, 10, 0)) is None


# ------------------------------------------------------------- (b) the record
def _quote(strike: float = 370.0) -> OptionQuote:
    return OptionQuote(
        occ_symbol=f"TSLA260925C{int(strike * 1000):08d}", root="TSLA",
        expiry=dt.date(2026, 9, 25), right="C", strike=strike,
        bid=5.0, ask=5.2, bid_size=None, ask_size=None, last=5.1,
        volume=100.0, open_interest=4000.0, iv=0.45, delta=0.45,
        gamma=0.012, theta=-0.2, vega=0.3,
    )


def _snap(ts: dt.datetime) -> ChainSnapshot:
    return ChainSnapshot(source="nasdaq_chain", snapshot_ts=ts, ingest_ts=ts,
                         spot=372.8, quotes=[_quote(), _quote(375.0)],
                         publisher_stamped=False, assumed_delay_s=900.0)


@pytest.fixture()
def db(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def test_the_gamma_row_records_which_sessions_open_interest_it_used(db):
    """It was computed every cycle, served to the page, and stored nowhere.

    6,085 rows on the live ledger and not one of them can say whose positions
    it describes. This is the "built, served and never persisted" shape of the
    repository's signature defect, and a restart is all it takes to lose it.
    """
    ts = dt.datetime.combine(FRIDAY, dt.time(14, 0), tzinfo=ET)
    assert record_snapshot(db, _snap(ts), FRIDAY) is True

    row = db.execute("SELECT oi_asof FROM gex_levels").fetchone()
    assert row["oi_asof"] == THURSDAY.isoformat()

    # The stored row and the panel read the same computation, not two.
    assert compute_gex(_snap(ts)).oi_asof.isoformat() == row["oi_asof"]


def test_a_pre_dawn_gamma_row_is_not_stored_with_yesterdays_open_interest(db):
    """The clock defect, followed all the way to disk.

    A 02:00 Eastern cycle is not hypothetical: the bot recorded snapshots at
    06:33 and 09:18 UTC on 2026-09-17, which are 02:33 and 05:18 Eastern.
    """
    ts = dt.datetime.combine(FRIDAY, dt.time(2, 0), tzinfo=ET)
    record_snapshot(db, _snap(ts), FRIDAY)
    assert db.execute("SELECT oi_asof FROM gex_levels").fetchone()[
        "oi_asof"] == WEDNESDAY.isoformat()


def test_rows_written_before_the_column_existed_read_null_not_a_backfilled_date(db):
    """Additive and defaultless, like `gex_levels.source` and `fill.venue`.

    A backfill would have to recompute the vintage from the row's timestamp
    with today's arithmetic. That is the invention this column exists to stop
    -- and the old arithmetic was wrong before 06:30 and at weekends, so a
    backfill would write the defect permanently into the record.
    """
    ts = dt.datetime.combine(FRIDAY, dt.time(14, 0), tzinfo=ET)
    record_snapshot(db, _snap(ts), FRIDAY)
    db.execute("UPDATE gex_levels SET oi_asof = NULL")     # an older row
    migrate(db)                                            # idempotent re-run
    assert db.execute("SELECT oi_asof FROM gex_levels").fetchone()[
        "oi_asof"] is None


def test_the_migration_is_idempotent_and_additive(db):
    """A second start must do nothing, and must not drop what is there."""
    before = [r[1] for r in db.execute("PRAGMA table_info(gex_levels)")]
    migrate(db)
    migrate(db)
    after = [r[1] for r in db.execute("PRAGMA table_info(gex_levels)")]
    assert before == after
    assert "oi_asof" in after


def test_a_store_written_before_the_column_is_upgraded_in_place(tmp_path):
    """An existing ledger is migrated, not left behind.

    The live store holds 6,088 gamma rows. A `CREATE TABLE IF NOT EXISTS` never
    revisits them, which is why the column is added by a migration as well as
    declared in the schema. The v6 store here is aged backwards by dropping the
    column, rather than by hand-building a partial schema: the point under test
    is the upgrade, and a stand-in store that the current schema cannot even
    open would test the stand-in.
    """
    path = tmp_path / "old.sqlite3"
    conn = connect(path)
    try:
        migrate(conn)
        ts = dt.datetime.combine(FRIDAY, dt.time(14, 0), tzinfo=ET)
        record_snapshot(conn, _snap(ts), FRIDAY)
        conn.execute("ALTER TABLE gex_levels DROP COLUMN oi_asof")   # age it
        assert "oi_asof" not in {
            r[1] for r in conn.execute("PRAGMA table_info(gex_levels)")}

        migrate(conn)

        cols = {r[1] for r in conn.execute("PRAGMA table_info(gex_levels)")}
        assert "oi_asof" in cols
        kept = conn.execute(
            "SELECT snapshot_key, oi_asof FROM gex_levels").fetchall()
        assert len(kept) == 1
        assert kept[0]["oi_asof"] is None, (
            "an upgraded row must read NULL: it does not know its own vintage "
            "and a computed one would be an invention")
    finally:
        conn.close()


# ---------------------------------------- the guard, shaped after the model
def test_every_gex_provenance_field_the_api_serves_is_persisted_on_the_row(db):
    """`test_every_endpoint_the_api_serves_has_a_reader_in_the_page`, one layer down.

    A provenance field the page renders and the ledger cannot hold is a field
    that exists for the life of one process. `oi_asof` was exactly that: served
    at `api.py`, rendered at `index.html:2475`, and absent from `schema.sql`.
    This fails the build rather than asking anyone to remember.

    Deliberately narrow. It does not demand a column for every key under
    `"gex"` -- `by_strike` is a list and `assumptions` is prose, and storing
    those is a different decision. It demands one for every field that names
    the *vintage or the source* of the numbers, which is what a later study
    joins on.
    """
    src = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
    api = (src / "web" / "api.py").read_text()
    page = (src / "web" / "static" / "index.html").read_text()

    served = set(re.findall(r'"(oi_asof|source|basis|spot_used)":', api))
    assert "oi_asof" in served, "the API stopped serving the open-interest vintage"
    # UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) cut the gamma-by-strike
    # panel along with the rest of the Market tab's contract-table detail (only "open positions"
    # survives, folded into Paper Trading); that panel's own `gprov` provenance line was the one
    # place `gx.oi_asof` was rendered, and it was inline code, not a function left behind the way
    # most cut panels leave their renderer defined -- there is genuinely nothing left to assert
    # on the page side. /api/market still serves the field (proved above and by
    # test_every_endpoint_the_api_serves_has_a_reader_in_the_page, which only requires the route
    # to be fetched, which it still is); the rest of this test, the database column check below,
    # is about the ledger's own storage and is unaffected by a dashboard-only cut.
    assert "gx.oi_asof" not in page, "the cut gamma panel's provenance line should be gone"

    columns = {r[1] for r in db.execute("PRAGMA table_info(gex_levels)")}
    for field in ("oi_asof", "source"):
        assert field in columns, (
            f"/api/gex serves {field!r} and gex_levels cannot store it, so no "
            f"stored gamma reading can state its own provenance")
