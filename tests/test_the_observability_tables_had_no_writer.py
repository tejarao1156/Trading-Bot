"""`market_session` and `source_health`: declared since the first commit, written by nobody.

Measured on the operator's live ledger on 2026-09-19 — `market_session` 0 rows,
`source_health` 0 rows, `chain_summary` 6,058 rows, and `chain_summary` is the
one of the three that has a writer. Both empty tables are the repository's own
rule applied to storage: a component built, tested and never called is not a
feature, and a table with a schema and no writer is the same defect wearing
different clothes.

Every test here is named after the mistake it stops coming back.

Two distinctions are load-bearing and are asserted rather than commented:

* **`market_session` is about the exchange, not the bot.** A row says the NYSE
  opened and closed; it is not evidence that this process was running, saw a
  quote or placed an order. Joining it to anything to count "days the bot was
  up" would count days it was not installed.
* **Both are display-only.** Nothing the engine, the risk rules, the proposer or
  the exits read comes from either table, and the build fails if that changes.
"""
import ast
import datetime as dt
import pathlib
import sqlite3

import pytest

from tbot import app as app_mod
from tbot.compute.timeto import market_date
from tbot.market_calendar import ET, expected_bar_count, session_for
from tbot.ops.health import SourceRegistry, Status
from tbot.storage.db import connect, migrate
from tbot.storage.health_log import outages, record_source_health
from tbot.storage.sessions import record_exchange_session, recorded_session

# Verified against `pandas_market_calendars` rather than recalled: 2026 has
# exactly two 13:00 closes and July 3 is a full closure, not the half day a
# casual reading assumes.
NORMAL_DAY = dt.date(2026, 9, 18)        # 09:30-16:00 ET, 78 five-minute bars
EARLY_CLOSE = dt.date(2026, 11, 27)      # 09:30-13:00 ET, 42 bars
FULL_CLOSURE = dt.date(2026, 7, 3)       # the exchange is shut
WEEKEND = dt.date(2026, 9, 19)           # a Saturday

NOW = dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)


@pytest.fixture()
def db(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _rows(db, table):
    return db.execute(f"SELECT * FROM {table}").fetchall()


# ------------------------------------------------------------ market_session
def test_market_session_had_no_writer_and_stayed_empty(db):
    """The defect itself: the table existed and nothing ever put a row in it."""
    assert _rows(db, "market_session") == []

    assert record_exchange_session(db, NORMAL_DAY) is True

    rows = _rows(db, "market_session")
    assert len(rows) == 1
    row = rows[0]
    assert row["trading_date"] == "2026-09-18"
    assert row["is_early_close"] == 0
    assert row["expected_bars"] == 78
    # Stored as ISO8601 UTC, as the column declares, and aware at both ends so
    # nothing has to guess a zone: 09:30 ET in September is 13:30Z.
    assert dt.datetime.fromisoformat(row["open_ts"]).tzinfo is not None
    assert dt.datetime.fromisoformat(row["open_ts"]) == session_for(NORMAL_DAY).open
    assert dt.datetime.fromisoformat(row["close_ts"]) == session_for(NORMAL_DAY).close


def test_recording_the_same_session_twice_does_not_duplicate(db):
    """Idempotent on `trading_date`, the natural key the schema declares.

    The loop calls this once a date, but a restart, a retry or an operator
    running it by hand must not leave two statements about one day.
    """
    assert record_exchange_session(db, NORMAL_DAY)
    assert record_exchange_session(db, NORMAL_DAY)
    assert record_exchange_session(db, NORMAL_DAY)
    assert len(_rows(db, "market_session")) == 1


def test_re_recording_an_unchanged_session_does_not_restamp_recorded_at(db):
    """`recorded_at` means when the schedule was recorded, not when a loop ran.

    Upserting unconditionally every cycle would leave every row stamped with
    the last cycle of the session, so the column would say nothing about when
    the fact was learned. The exchange's schedule does not change during a
    session, so an unchanged row is left completely alone.
    """
    record_exchange_session(db, NORMAL_DAY)
    first = _rows(db, "market_session")[0]["recorded_at"]
    for _ in range(5):
        record_exchange_session(db, NORMAL_DAY)
    assert _rows(db, "market_session")[0]["recorded_at"] == first


def test_market_session_is_the_exchange_not_the_bot(db, tmp_path):
    """The distinction the next reader will get wrong, asserted two ways.

    First structurally: the writer takes a connection and a date, so there is
    no field through which an observation of this bot could enter — the same
    shape as the model schemas having no field in which a price can be
    expressed.

    Then behaviourally: the row written on a store where the bot has done
    nothing at all is identical to the row written on a store full of its
    activity, because the content comes from the exchange calendar and from
    nowhere else.
    """
    import inspect

    params = list(inspect.signature(record_exchange_session).parameters)
    assert params == ["conn", "day"], (
        "a parameter carrying bot state would make this table evidence of "
        "what the bot did, which it must never be")

    record_exchange_session(db, NORMAL_DAY)
    clean = _rows(db, "market_session")[0]

    busy = connect(tmp_path / "busy.sqlite3")
    migrate(busy)
    busy.execute(
        "INSERT INTO order_events (order_id, seq, event_type, occurred_at,"
        " recorded_at, idempotency_key) VALUES (?,?,?,?,?,?)",
        ("ord-1", 1, "submitted", NOW.isoformat(), NOW.isoformat(), "k1"))
    record_exchange_session(busy, NORMAL_DAY)
    loud = _rows(busy, "market_session")[0]
    busy.close()

    assert tuple(clean)[:5] == tuple(loud)[:5]      # everything but recorded_at

    # And the reader says so out loud rather than leaving it to be inferred.
    assert recorded_session(db, NORMAL_DAY).is_evidence_the_bot_ran is False


def test_the_session_recorded_is_the_eastern_date_not_the_utc_one(db):
    """At 21:34 Eastern the UTC date is already tomorrow.

    Filing the session under the UTC date would put an evening cycle's row on
    a day the exchange was shut, and every study of that session would miss it.
    """
    evening = dt.datetime(2026, 9, 18, 21, 34, tzinfo=ET)
    assert evening.astimezone(dt.UTC).date() == dt.date(2026, 9, 19)
    assert market_date(evening) == NORMAL_DAY

    record_exchange_session(db, market_date(evening))
    assert _rows(db, "market_session")[0]["trading_date"] == "2026-09-18"


def test_an_early_close_is_not_recorded_as_a_full_day(db):
    """Holidays and early closes come from the calendar, never a hard-coded list.

    Recording 78 bars on a 13:00 close would hand every time-of-day baseline
    36 bars the session never had.
    """
    assert record_exchange_session(db, EARLY_CLOSE)
    row = _rows(db, "market_session")[0]
    assert row["is_early_close"] == 1
    assert row["expected_bars"] == 42 == expected_bar_count(EARLY_CLOSE)


def test_a_day_the_exchange_was_shut_records_no_session(db):
    """July 3 2026 is a full closure, not the half day a casual reading assumes.

    A closed day is not a failure and is not a row: there is no session to
    state, so the writer answers False and writes nothing.
    """
    assert record_exchange_session(db, FULL_CLOSURE) is False
    assert record_exchange_session(db, WEEKEND) is False
    assert _rows(db, "market_session") == []


# ------------------------------------------------------------- source_health
def _registry(name="cboe_delayed", **kw):
    reg = SourceRegistry()
    reg.register(name, expected_gap_s=300.0, **kw)
    return reg


def test_source_health_had_no_writer_and_stayed_empty(db):
    """The defect: the ladder computed health every cycle and persisted none."""
    assert _rows(db, "source_health") == []

    reg = _registry()
    reg.get("cboe_delayed").record_success(NOW, content_ts=NOW)
    assert record_source_health(db, reg, NOW) == ["cboe_delayed"]

    row = _rows(db, "source_health")[0]
    assert row["source"] == "cboe_delayed"
    assert row["status"] == "healthy"
    assert row["staleness_s"] == 0


def test_source_health_is_written_only_when_the_status_changes(db):
    """Every source every cycle is ~31,200 writes a day to say 24 things.

    Measured on the live ledger: ~1,300 chain-bearing cycles a day against 24
    registered sources, every write taking the same lock the trading loop's own
    ledger writes take, and `source_health` is keyed on the source so the table
    would still hold 24 rows at the end of it. All of the cost, none of the
    history. So an unchanged status writes nothing at all.
    """
    reg = _registry()
    health = reg.get("cboe_delayed")
    health.record_success(NOW, content_ts=NOW)

    assert record_source_health(db, reg, NOW) == ["cboe_delayed"]
    first = _rows(db, "source_health")[0]["updated_at"]

    for i in range(1, 11):
        later = NOW + dt.timedelta(seconds=60 * i)
        health.record_success(later, content_ts=later)
        assert record_source_health(db, reg, later) == []

    assert _rows(db, "source_health")[0]["updated_at"] == first
    assert len(_rows(db, "source_health_event")) == 1


def test_an_outage_is_reviewable_after_it_has_recovered(db):
    """The whole point. `source_health` is keyed on the source, so a recovery
    overwrites the evidence at the exact moment the incident becomes worth
    reviewing. The transition log is what survives it.
    """
    reg = _registry()
    health = reg.get("cboe_delayed")

    health.record_success(NOW, content_ts=NOW)
    record_source_health(db, reg, NOW)

    down = NOW + dt.timedelta(minutes=5)
    for i in range(3):
        health.record_failure(down + dt.timedelta(minutes=i), detail="HTTP 503")
    dead_at = down + dt.timedelta(minutes=2)
    assert health.status(dead_at) is Status.DEAD
    assert record_source_health(db, reg, dead_at) == ["cboe_delayed"]

    # Recovery is not one success. The registry's error RATE is cumulative --
    # the same un-windowed counter `test_the_error_count_is_not_labelled_as_an_
    # hour_it_does_not_measure` pins -- so the feed climbs back through
    # `degraded` and only reaches `healthy` once the successes outweigh the
    # three failures. That is the ladder's own asymmetry (downgrades are
    # immediate, upgrades are earned) and this records it rather than asserting
    # a recovery the system does not actually grant.
    back = dead_at + dt.timedelta(minutes=20)
    health.record_success(back, content_ts=back)
    assert record_source_health(db, reg, back) == ["cboe_delayed"]
    assert _rows(db, "source_health")[0]["status"] == "degraded"

    healthy_again = back
    for i in range(1, 13):
        healthy_again = back + dt.timedelta(minutes=i)
        health.record_success(healthy_again, content_ts=healthy_again)
        record_source_health(db, reg, healthy_again)

    # The current-state table has forgotten the outage, exactly as designed.
    assert _rows(db, "source_health")[0]["status"] == "healthy"

    # The transition log has not.
    events = list(reversed(outages(db)))
    assert [e["status"] for e in events] == ["healthy", "dead", "degraded",
                                             "healthy"]
    dead = events[1]
    assert dead["previous"] == "healthy"
    # The failure text first, then what decided the status -- see
    # tests/test_the_health_row_did_not_say_why.py.
    assert dead["detail"].startswith("HTTP 503")
    # The window is recoverable: it was working at NOW and dead by dead_at.
    assert dead["last_success"] == NOW
    assert dead["at"] == dead_at
    assert events[2]["at"] - dead["at"] == dt.timedelta(minutes=20)


def test_unknown_is_never_recorded_as_a_health_state(db):
    """A source nothing has asked is not a source that failed.

    Five feeds are disabled for robots.txt reasons and will never be polled.
    Writing their `unknown` would also make every restart a burst of
    `dead -> unknown -> healthy`, filling the table with this process's history
    instead of the sources'.
    """
    reg = _registry("google_news")
    assert reg.get("google_news").status(NOW) is Status.UNKNOWN
    assert record_source_health(db, reg, NOW) == []
    assert _rows(db, "source_health") == []
    assert _rows(db, "source_health_event") == []


def test_staleness_is_null_when_no_content_was_ever_seen(db):
    """Unknown is not zero. A never-observed content age read as 0 is a dead
    feed that looks fresh — the same mistake as reading an absent bid size as
    zero, which made every order unfillable.
    """
    reg = _registry("sec_edgar", sparse=True)
    reg.get("sec_edgar").record_success(NOW)        # answered, carried nothing
    record_source_health(db, reg, NOW)

    row = _rows(db, "source_health")[0]
    assert row["staleness_s"] is None
    assert outages(db)[0]["staleness_s"] is None


def test_the_error_count_is_not_labelled_as_an_hour_it_does_not_measure(db):
    """`SourceHealth.errors_1h` is never windowed; it counts since start-up.

    The declared column is `error_count_1h`, and renaming a column in a shipped
    schema is not a display-only change — so the number goes in under the
    schema's name, the transition log records it under the honest one
    (`error_count`), and this test pins the semantics so nobody later reads a
    lifetime total as an hourly rate. A modelled number quoted as a measured
    one is the same class of defect.
    """
    reg = _registry()
    health = reg.get("cboe_delayed")
    health.record_failure(NOW, detail="HTTP 500")
    three_hours_on = NOW + dt.timedelta(hours=3)
    health.record_failure(three_hours_on, detail="HTTP 500")

    assert record_source_health(db, reg, three_hours_on) == ["cboe_delayed"]
    # Two errors three hours apart: exactly one of them is inside the last
    # hour, and the stored count is 2.
    assert _rows(db, "source_health")[0]["error_count_1h"] == 2
    assert outages(db)[0]["error_count"] == 2


def test_a_naive_health_timestamp_is_an_error_not_a_guess_at_utc(db):
    """Guessing a zone is how sessions end up an hour wrong, and an outage
    recorded an hour wrong is one that reads as having ended before it began.
    A cycle never raises, so this is refused and recorded, not thrown.
    """
    reg = _registry()
    reg.get("cboe_delayed").record_success(NOW, content_ts=NOW)
    naive = dt.datetime(2026, 9, 18, 14, 0)
    assert record_source_health(db, reg, naive) == []
    assert _rows(db, "source_health") == []


def test_the_all_or_nothing_test_passed_with_the_transaction_removed(db):
    """Two rows describing one transition are one fact, not two.

    A current-state row with no matching event is the orphan that makes the
    outage unreviewable again, so they go in one transaction.

    This test used to write two healthy sources and count two rows in each
    table -- which is what happens with or without the transaction, because
    nothing failed. Measured in the 2026-09-22 blind audit: both
    ``BEGIN IMMEDIATE`` and ``COMMIT`` replaced by ``pass`` and it still
    passed, 29 of 29. The connection is opened with ``isolation_level=None``,
    so without the explicit transaction every statement commits on its own.

    So the failure is now made to happen, part way through, by the store
    itself: a trigger refuses the SECOND source's event row, after the first
    source's pair and the second source's current row have already gone in.
    Without the transaction those three rows are committed, the second
    source's current state says ``healthy`` with no event behind it, and --
    because the writer only records a *change* against the stored status --
    the next cycle sees nothing to write and the transition is never
    recorded at all.
    """
    reg = SourceRegistry()
    for name in ("cboe_delayed", "nasdaq_chain"):
        reg.register(name, expected_gap_s=300.0)
        reg.get(name).record_success(NOW, content_ts=NOW)
    db.execute("""CREATE TRIGGER refuse_second_event
                  BEFORE INSERT ON source_health_event
                  WHEN NEW.source = 'nasdaq_chain'
                  BEGIN SELECT RAISE(ABORT, 'disk I/O error'); END""")

    assert record_source_health(db, reg, NOW) == []
    assert _rows(db, "source_health") == []
    assert _rows(db, "source_health_event") == []
    assert not db.in_transaction

    # And the retry the orphan would have prevented: the store clears, the
    # next cycle records both transitions in full.
    db.execute("DROP TRIGGER refuse_second_event")
    assert record_source_health(db, reg, NOW) == ["cboe_delayed",
                                                  "nasdaq_chain"]
    assert len(_rows(db, "source_health")) == 2
    assert len(_rows(db, "source_health_event")) == 2


def test_replaying_one_cycle_does_not_duplicate_an_event(db):
    """Idempotent on (source, at). The cycle's own timestamp is the key, so a
    retried cycle rewrites the same row rather than appending a second.
    """
    reg = _registry()
    health = reg.get("cboe_delayed")
    health.record_failure(NOW, detail="HTTP 503")
    health.record_failure(NOW, detail="HTTP 503")
    health.record_failure(NOW, detail="HTTP 503")

    record_source_health(db, reg, NOW)
    db.execute("DELETE FROM source_health")          # forget the current state
    record_source_health(db, reg, NOW)               # the same cycle, replayed

    assert len(_rows(db, "source_health_event")) == 1


# ------------------------------------------------------ neither may ever raise
def test_neither_observability_writer_can_stop_a_cycle(db, tmp_path):
    """A cycle never raises. A failing stage is recorded and the loop continues."""
    broken = connect(tmp_path / "broken.sqlite3")
    migrate(broken)
    broken.close()                                    # every statement now raises

    assert record_exchange_session(broken, NORMAL_DAY) is False
    assert recorded_session(broken, NORMAL_DAY) is None

    reg = _registry()
    reg.get("cboe_delayed").record_success(NOW, content_ts=NOW)
    assert record_source_health(broken, reg, NOW) == []
    assert outages(broken) == []

    # And a store that was never migrated is a missing table, not a crash.
    bare = sqlite3.connect(":memory:")
    assert record_exchange_session(bare, NORMAL_DAY) is False
    assert record_source_health(bare, reg, NOW) == []
    assert outages(bare) == []
    bare.close()


# ------------------------------------------------- the call path, not the unit
def _application_class() -> ast.ClassDef:
    tree = ast.parse(pathlib.Path(app_mod.__file__).read_text())
    return next(n for n in ast.walk(tree)
                if isinstance(n, ast.ClassDef) and n.name == "Application")


def test_the_observability_writers_are_reached_from_run_once():
    """Tests prove a component works; they do not prove anyone calls it.

    Both of these tables had passing schema tests and zero rows for the life of
    the project. This walks the call path from the loop's entry point so a
    writer that quietly loses its caller fails the build instead of silently
    producing nothing for another two weeks.
    """
    cls = _application_class()
    methods = {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef)}
    assert "_record_observability" in methods

    called = {n.func.attr if isinstance(n.func, ast.Attribute) else n.func.id
              for n in ast.walk(methods["_record_observability"])
              if isinstance(n, ast.Call)
              and isinstance(n.func, ast.Attribute | ast.Name)}
    assert "record_exchange_session" in called
    assert "record_source_health" in called
    # IS-2. `capability_event` was the fourth table of this kind: declared since
    # the first commit, 0 rows, and no writer. `_record_capability` is its caller.
    assert "_record_capability" in called, (
        "the capability ladder's level has lost its caller: a component that "
        "is built, tested and never called is not a feature")
    # PRD T10. `record_account_snapshot` was written, tested, mirrored to
    # Postgres and called from NOWHERE: `grep -rn` over `src/` returned the
    # definition and the export and nothing else, and `account_snapshot` held
    # 0 rows on the live ledger beside 6,088 chain summaries -- faithfully
    # mirrored empty. `_record_account` is the caller, and this line is what
    # fails the build if it quietly loses it again.
    assert "_record_account" in called, (
        "the account snapshot has lost its caller: a component that is built, "
        "tested and never called is not a feature")
    assert "market_date" in called, (
        "the trading date must be Eastern; a UTC date() files an evening "
        "cycle's session under a day the exchange was shut")

    lines = {}
    for node in ast.walk(methods["run_once"]):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            lines.setdefault(node.func.attr, node.lineno)
    assert "_record_observability" in lines
    assert lines["_record_observability"] > lines["tick"], (
        "display-only writes run after the cycle has decided, so they can "
        "never spend the budget the decision needs")


def test_a_real_cycle_fills_both_tables(tmp_path):
    """End to end from `run_once`, which is where the operator's process starts.

    The AST test above proves the call is written down; this proves it runs.
    Both tables had passing schema tests and zero rows in production for the
    life of the project, which is precisely the state a unit test cannot see.

    Uses `webull_chain`, not `cboe_delayed`: design `docs/audit/DESIGN-webull-
    only-2026-09-27.md` §2.1 (WO-C, operator-approved 2026-09-27) removes
    `cboe_delayed` from the registry entirely, and `webull_chain` is the one
    source `_register_sources` always registers now (§3.1).
    """
    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        app.engine.fetch_chain = lambda now: None
        app.engine.fetch_news = lambda now: []
        app.engine.marks = lambda: {}
        app.engine.reconciled = True
        app.quote_reader = None
        app.spot_rotation = None
        if app.dashboard is not None:
            app.dashboard.regime_reader = None
        # What the fetcher does to the registry when a source answers. Without
        # it every source is `unknown`, which is deliberately never recorded.
        app.registry.get("webull_chain").record_success(NOW, content_ts=NOW)

        app.run_once(NOW)

        sessions = app.conn.execute(
            "SELECT trading_date, expected_bars FROM market_session").fetchall()
        assert [tuple(r) for r in sessions] == [("2026-09-18", 78)]
        health = app.conn.execute(
            "SELECT source, status FROM source_health").fetchall()
        assert ("webull_chain", "healthy") in [tuple(r) for r in health]
        assert len(app.conn.execute(
            "SELECT 1 FROM source_health_event").fetchall()) == len(health)

        # A second cycle with nothing changed writes nothing at all: the
        # session is already on file and no status moved.
        later = NOW + dt.timedelta(minutes=1)
        app.registry.get("webull_chain").record_success(later, content_ts=later)
        app.run_once(later)
        assert len(app.conn.execute(
            "SELECT 1 FROM market_session").fetchall()) == 1
        assert len(app.conn.execute(
            "SELECT 1 FROM source_health_event").fetchall()) == len(health)
    finally:
        app.close()


def test_the_recorded_rows_are_visible_to_an_operator(db, tmp_path, capsys):
    """A writer whose output only a developer can see is most of the way to a
    writer nobody reads. `tbot --status` prints both.
    """
    from typing import ClassVar

    from tbot.config import DEFAULTS

    record_exchange_session(db, market_date(dt.datetime.now(dt.UTC)))
    reg = _registry()
    reg.get("cboe_delayed").record_failure(NOW, detail="HTTP 503")
    reg.get("cboe_delayed").record_failure(NOW, detail="HTTP 503")
    reg.get("cboe_delayed").record_failure(NOW, detail="HTTP 503")
    record_source_health(db, reg, NOW)

    app = app_mod.Application.__new__(app_mod.Application)
    app.config = {**DEFAULTS, "parquet_dir": str(tmp_path),
                  "sqlite_path": str(tmp_path / "t.sqlite3")}
    app.conn = db

    class _Portfolio:
        cash = 500.0
        open_positions: ClassVar[list] = []
        closed_positions: ClassVar[list] = []

    class _Engine:
        portfolio = _Portfolio()
        drawdown_halt = None
        consecutive_loss_halt = None

    app.engine = _Engine()
    app_mod._print_status(app)
    out = capsys.readouterr().out

    assert "Source health" in out
    assert "cboe_delayed" in out and "dead" in out and "HTTP 503" in out
    if session_for(dt.datetime.now(dt.UTC).astimezone(ET).date()):
        assert "exchange on file" in out
        assert "the exchange's day, not the bot's" in out


def test_nothing_in_the_trading_path_reads_the_observability_tables():
    """Both are DISPLAY-ONLY and must not change what the bot buys.

    A statement about the exchange's calendar, or about a feed's health an hour
    ago, is not an input to a decision — the ladder reads live health, and the
    session gate reads the calendar directly. If one of these tables ever
    becomes an input, this fails and the change has to be argued for rather
    than arrived at.
    """
    root = pathlib.Path(app_mod.__file__).parent
    decision_path = ("engine.py", "risk", "paper_trading/risk", "compute", "shadow_learning/compute", "paper_trading/compute", "agents", "broker",
                     "data", "learning", "shadow_learning/learning", "paper_trading/learning")
    offenders = []
    for path in root.rglob("*.py"):
        rel = path.relative_to(root)
        if not str(rel).startswith(decision_path):
            continue
        text = path.read_text()
        for table in ("market_session", "source_health", "capability_event"):
            if table in text:
                offenders.append(f"{rel} reads {table}")
    assert offenders == [], offenders


def test_the_recorded_session_is_printed_in_eastern_not_utc():
    """`describe()` printed "13:30-20:00 ET" for a session that ran 09:30-16:00.

    `open` and `close` come back from SQLite as they were stored — UTC — and
    were formatted directly under an " ET" label. A false zone label, on the one
    table whose entire purpose is saying what the exchange did.

    The repository's first rule is about exactly this: *"The market's date is
    Eastern, never UTC."* The same applies to its hours, and a substring check
    on "the exchange traded" would not have caught it, which is why this asserts
    the hours themselves.
    """
    import datetime as dt

    from tbot.market_calendar import session_for
    from tbot.storage.sessions import ExchangeSession

    day = dt.date(2026, 9, 18)
    real = session_for(day)
    assert real is not None

    # Stored the way the writer stores them and SQLite hands them back.
    row = ExchangeSession(day, real.open.astimezone(dt.UTC),
                          real.close.astimezone(dt.UTC), False, 78, "x")
    said = row.describe()

    assert f"{real.open:%H:%M}-{real.close:%H:%M} ET" in said, (
        f"the row prints {said!r}; the exchange traded "
        f"{real.open:%H:%M}-{real.close:%H:%M} ET")
    assert "13:30-20:00" not in said, "the UTC hours are being labelled Eastern"


def test_an_early_close_is_also_printed_in_eastern():
    """2026-11-27 is a 13:00 ET early close. In UTC that is 18:00, and the bug
    would print "18:00 ET" — plausible enough to pass a careless eye."""
    import datetime as dt

    from tbot.market_calendar import session_for
    from tbot.storage.sessions import ExchangeSession

    day = dt.date(2026, 11, 27)
    real = session_for(day)
    if real is None:                      # pragma: no cover - calendar guard
        import pytest
        pytest.skip("2026-11-27 is not a session in this calendar")
    row = ExchangeSession(day, real.open.astimezone(dt.UTC),
                          real.close.astimezone(dt.UTC), True, 42, "x")
    assert f"{real.close:%H:%M} ET" in row.describe()



# --------------------------------------------------- PRD T10: the account row
def test_the_account_snapshot_writer_is_reached_from_a_real_cycle(tmp_path):
    """The AST test above proves the call is written down; this proves it runs.

    `account_snapshot` had a schema from the first commit, a writer, a passing
    unit test and a Postgres mirror, and 0 rows for the life of the project.
    That is the state no unit test can see, which is why this drives
    `run_once` from the entry point the operator's process starts at.
    """
    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        app.engine.fetch_chain = lambda now: None
        app.engine.fetch_news = lambda now: []
        app.engine.marks = lambda: {}
        app.engine.reconciled = True
        app.quote_reader = None
        app.spot_rotation = None
        if app.dashboard is not None:
            app.dashboard.regime_reader = None

        app.run_once(NOW)

        rows = app.conn.execute(
            "SELECT as_of, cash, equity, buying_power, realized_pnl, "
            "unrealized_pnl, friction_spent_today FROM account_snapshot"
        ).fetchall()
        assert len(rows) == 1, "the equity curve is still empty"
        row = dict(rows[0])
        assert row["cash"] == float(app.config["capital"])
        assert row["equity"] == row["cash"], "no position, so equity is cash"
        assert row["unrealized_pnl"] == 0.0, (
            "nothing is open, so a zero unrealised total is a MEASUREMENT "
            "rather than a substitution")
        assert row["realized_pnl"] == 0.0
        assert row["friction_spent_today"] == 0.0
    finally:
        app.close()


def test_a_replayed_cycle_does_not_append_a_second_account_row(tmp_path):
    """Every write is idempotent on a deterministic natural key.

    `now()` is not one. A retry, or a restart part way through a cycle,
    produces a new microsecond and would therefore append a second equity for
    a single observation -- the failure `chain_summary` already paid for, with
    22 pairs of rows written inside one 60-second cycle on the live ledger.
    The key is the cycle bucket, so the second write rewrites the first.
    """
    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        app.engine.fetch_chain = lambda now: None
        app.engine.fetch_news = lambda now: []
        app.engine.marks = lambda: {}
        app.engine.reconciled = True
        app.quote_reader = None
        app.spot_rotation = None
        if app.dashboard is not None:
            app.dashboard.regime_reader = None

        app.run_once(NOW)
        # The same cycle, replayed 12 seconds later inside its own 60s bucket,
        # which is exactly what a restart mid-cycle looks like.
        app.run_once(NOW + dt.timedelta(seconds=12))
        assert len(app.conn.execute(
            "SELECT 1 FROM account_snapshot").fetchall()) == 1

        # A genuinely later cycle is a genuinely different observation.
        app.run_once(NOW + dt.timedelta(seconds=120))
        assert len(app.conn.execute(
            "SELECT 1 FROM account_snapshot").fetchall()) == 2
    finally:
        app.close()


def test_a_position_nobody_can_price_writes_no_row_rather_than_a_guess(tmp_path):
    """`Book.equity` prices an unmarked position at what was PAID for it.

    That is a stand-in, and `unrealised` is None for it. The column is NOT
    NULL, so the only two honest answers are a complete row or no row --
    missing data must never become invented data. A gap in the equity curve
    where the bot could not price its own book is the truthful record of
    exactly that, and it is the same condition the capability ladder freezes
    on.
    """
    from tbot.broker.base import Fill

    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        app.engine.marks = lambda: {}
        app.engine.portfolio.apply_fill(
            Fill(occ_symbol="TSLA260925C00370000", quantity=1,
                 price=1.25, fees=0.65, filled_at=NOW), fill_key="t10-a")
        assert app.engine.portfolio.book.open_positions

        assert app._record_account(NOW) is False
        assert app.conn.execute(
            "SELECT COUNT(*) FROM account_snapshot").fetchone()[0] == 0

        # Priced, and the row appears -- with the unrealised leg measured.
        app.engine.marks = lambda: {"TSLA260925C00370000": 1.75}
        assert app._record_account(NOW) is True
        row = dict(app.conn.execute(
            "SELECT equity, cash, unrealized_pnl, realized_pnl "
            "FROM account_snapshot").fetchone())
        assert row["unrealized_pnl"] == pytest.approx(50.0)
        assert row["equity"] == pytest.approx(row["cash"] + 175.0)
        # Commission is subtracted from realised; the spread is NOT, because
        # it is already inside the fill price.
        assert row["realized_pnl"] == pytest.approx(-0.65)
    finally:
        app.close()


def test_the_account_writer_can_never_stop_a_cycle(tmp_path):
    """A cycle never raises. A failing stage is recorded and the loop continues."""
    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        app.engine.fetch_chain = lambda now: None
        app.engine.fetch_news = lambda now: []
        app.engine.reconciled = True
        app.quote_reader = None
        app.spot_rotation = None
        if app.dashboard is not None:
            app.dashboard.regime_reader = None

        def boom():
            raise RuntimeError("the held book could not be priced")

        app.engine.marks = boom
        from tbot.broker.base import Fill

        app.engine.portfolio.apply_fill(
            Fill(occ_symbol="TSLA260925C00370000", quantity=1,
                 price=1.25, fees=0.65, filled_at=NOW), fill_key="t10-b")

        app.run_once(NOW)          # must not raise

        assert app.conn.execute(
            "SELECT COUNT(*) FROM account_snapshot").fetchone()[0] == 0
    finally:
        app.close()


def test_the_account_reading_is_visible_to_an_operator(tmp_path, capsys):
    """A writer with a caller and no reader is the old defect one step along.

    `tbot --status` prints the last reading and the span, off the ledger rather
    than off this process's memory -- which is empty in a `--status` run that
    has polled nothing, and is the whole reason the row is written down.
    """
    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        app.engine.fetch_chain = lambda now: None
        app.engine.fetch_news = lambda now: []
        app.engine.marks = lambda: {}
        app.engine.reconciled = True
        app.quote_reader = None
        app.spot_rotation = None
        if app.dashboard is not None:
            app.dashboard.regime_reader = None

        app_mod._print_status(app)
        assert "equity on file    nothing recorded yet" in capsys.readouterr().out

        app.run_once(NOW)
        app_mod._print_status(app)
        printed = capsys.readouterr().out
        assert "equity on file    1 reading(s)" in printed
        assert f"equity ${app.config['capital']:,.2f}" in printed
    finally:
        app.close()


def test_the_account_curve_orders_its_rows_in_python_not_in_sql(tmp_path):
    """ISO timestamps are never compared as TEXT in SQL here. Three bugs' worth.

    `' '` is 0x20 and `'T'` is 0x54, so under TEXT ordering EVERY
    space-separated row sorts BEFORE every `T`-separated row, whatever its
    date. Every row this writer produces uses one format -- which is exactly
    the reasoning that was wrong the previous three times -- so the ordering
    is done on parsed values.

    **This test was decoration and is named after that, not only after the
    SQL.** Its first fixture put the space-separated row at 13:00, which is
    chronologically FIRST, and its docstring asserted that such a row "sorts
    last" lexically -- the byte comparison backwards. Because 0x20 < 0x54 the
    row sorted first under BOTH orderings, so `first["equity"] == 1.0` and
    `last["equity"] == 530.0` were satisfied either way: the Python sort could
    be deleted and `ORDER BY as_of` substituted and this test still passed.
    A test that passes both ways is worse than none, because it is also
    teaching the next reader the comparison backwards.

    The discriminating fixture is the opposite one: a space-separated row that
    is chronologically LATEST. Lexically it sorts before every `T` row, so SQL
    ordering reports it as `first` and reports a `T` row as `last` -- both ends
    wrong, both asserted here.
    """
    from tbot.storage.db import connect, migrate
    from tbot.storage.trades import account_curve, record_account_snapshot

    conn = connect(tmp_path / "curve.sqlite3")
    try:
        migrate(conn)
        assert account_curve(conn) == (0, None, None)

        for minute in (30, 0, 15):
            record_account_snapshot(
                conn, as_of=dt.datetime(2026, 9, 18, 14, minute, tzinfo=dt.UTC),
                cash=500.0, equity=500.0 + minute, buying_power=500.0,
                realized_pnl=0.0, unrealized_pnl=0.0)
        # A row stored with a space separator rather than a `T`, one hour
        # AFTER the newest `T` row: chronologically last, lexically first.
        conn.execute(
            "INSERT INTO account_snapshot (as_of, cash, equity, buying_power, "
            "realized_pnl, unrealized_pnl, friction_spent_today, recorded_at) "
            "VALUES ('2026-09-18 15:00:00+00:00', 500.0, 999.0, 500.0, 0, 0, 0, 'x')")

        # The premise, asserted rather than asserted-about: TEXT ordering really
        # does put the space-separated row first, so the two ends below are the
        # two answers SQL would get wrong.
        as_text = [r[0] for r in conn.execute(
            "SELECT as_of FROM account_snapshot ORDER BY as_of")]
        assert as_text[0] == "2026-09-18 15:00:00+00:00", (
            "the fixture stopped discriminating: TEXT ordering must sort the "
            "space-separated row first, or this test passes both ways again")

        count, first, last = account_curve(conn)
        assert count == 4
        assert first["equity"] == 500.0, (
            "the chronologically-latest row sorted as first -- that is the "
            "TEXT comparison, not a parsed one")
        assert last["equity"] == 999.0, (
            "the space-separated row is one hour later than every T row and "
            "must be the last reading")
    finally:
        conn.close()
