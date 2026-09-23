"""A recorded health transition that could not explain itself.

``record_source_health`` stored the status the ladder decided, the wall-clock
content age and ``SourceHealth.detail`` -- and nothing else. But the status is
not decided by the wall clock. Since the weekend fix it is decided by
``effective_staleness_s`` (the age with the hours the exchange was shut taken
out) and, for a non-sparse source, by ``consecutive_unusable`` (bodies that
answered 200 and parsed into nothing). Neither was persisted, and
``record_success`` clears ``detail``, so:

* **A weekend row contradicted itself.** Measured on the live classes:
  ``cboe_delayed``, critical, 900s cadence, last content Friday 19:55Z, read at
  Sunday 05:20Z -- status ``healthy`` beside a stored ``staleness_s`` of
  120,300, which is 133x its cadence. It was right to be healthy (300s of that
  fell inside a session), and the row gave no way to know that.
* **An empty-body degradation recorded no cause.** Three 200s with nothing in
  them degrade a feed; the row said ``degraded`` with ``detail`` NULL.

``tbot --status`` prints the event rows and is the only place a post-incident
review can read them, so the row is the record. Found by the 2026-09-22 blind
audit (W4 survivor 38).

The fix writes the reason into ``detail`` -- the column the reader already
prints -- rather than adding columns: the schema is shared, and a ``detail``
the page and ``--status`` already render needs no reader to be taught.
``staleness_s`` keeps meaning the wall clock, which is what it has always
held; the judged age now sits beside it, named.
"""
import datetime as dt

import pytest

from tbot.ops.health import SourceHealth, SourceRegistry, Status
from tbot.storage.db import connect, migrate
from tbot.storage.health_log import outages, record_source_health

FRIDAY_CLOSE = dt.datetime(2026, 9, 18, 19, 55, tzinfo=dt.UTC)
SUNDAY = dt.datetime(2026, 9, 20, 5, 20, tzinfo=dt.UTC)
THURSDAY = dt.datetime(2026, 9, 17, 15, 0, tzinfo=dt.UTC)   # 11:00 ET, open


@pytest.fixture()
def db(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _current(db, source):
    return db.execute("SELECT * FROM source_health WHERE source=?",
                      (source,)).fetchone()


def test_a_weekend_healthy_row_did_not_say_its_age_was_judged_in_market_hours(db):
    reg = SourceRegistry()
    h = reg.register("cboe_delayed", critical=True, expected_gap_s=900.0)
    h.record_success(FRIDAY_CLOSE, content_ts=FRIDAY_CLOSE)
    h.record_success(SUNDAY)                      # answered, nothing newer
    assert h.status(SUNDAY) is Status.HEALTHY

    assert record_source_health(db, reg, SUNDAY) == ["cboe_delayed"]
    row = _current(db, "cboe_delayed")
    # The wall clock is still what `staleness_s` holds -- unchanged meaning.
    assert row["staleness_s"] == 120_300
    # And the row now says which age decided `healthy`, and why they differ.
    detail = row["detail"] or ""
    assert "judged age 300s" in detail
    assert "900s cadence" in detail
    assert h.staleness_basis(SUNDAY) in detail
    assert outages(db)[0]["detail"] == row["detail"]


def test_an_empty_body_degradation_recorded_no_cause(db):
    reg = SourceRegistry()
    h = reg.register("bing_news", expected_gap_s=1_800.0)
    h.record_success(THURSDAY, content_ts=THURSDAY, usable=True)
    record_source_health(db, reg, THURSDAY)
    for i in range(1, 4):
        h.record_success(THURSDAY + dt.timedelta(minutes=i), usable=False)
    later = THURSDAY + dt.timedelta(minutes=3)
    assert h.status(later) is Status.DEGRADED
    assert h.detail == ""                         # record_success cleared it

    assert record_source_health(db, reg, later) == ["bing_news"]
    detail = _current(db, "bing_news")["detail"] or ""
    assert "3 consecutive empty bodies" in detail
    assert "degrades at 3" in detail
    assert outages(db)[0]["status"] == "degraded"


def test_a_sparse_feeds_empty_bodies_are_recorded_as_not_deciding_its_status(db):
    """The other direction: the count is recorded for a sparse feed, but the
    row must not claim it caused anything -- sparse sources are judged on
    request success, and a row blaming empty bodies would contradict itself
    the other way round.
    """
    reg = SourceRegistry()
    h = reg.register("nasdaq_halts", expected_gap_s=86_400.0, sparse=True)
    for i in range(3):
        h.record_success(THURSDAY + dt.timedelta(minutes=i), usable=False)
    now = THURSDAY + dt.timedelta(minutes=2)
    assert h.status(now) is Status.HEALTHY

    record_source_health(db, reg, now)
    detail = _current(db, "nasdaq_halts")["detail"] or ""
    assert "sparse: judged on request success" in detail
    assert "3 consecutive empty bodies" in detail
    assert "does not decide a sparse source" in detail
    assert "degrades at" not in detail


def test_the_failure_text_is_still_recorded_beside_the_reason(db):
    """Requirement zero for the reader: the error an operator already relies
    on (`HTTP 503`) is kept, first, not replaced by the new explanation.
    """
    reg = SourceRegistry()
    h = reg.register("cboe_delayed", expected_gap_s=900.0)
    for _ in range(3):
        h.record_failure(THURSDAY, detail="HTTP 503")
    record_source_health(db, reg, THURSDAY)
    detail = _current(db, "cboe_delayed")["detail"]
    assert detail.startswith("HTTP 503")
    assert "no content has been read from this source yet" in detail


def test_a_reason_that_cannot_be_derived_does_not_cost_the_transition(
        db, monkeypatch):
    """The explanation is display-only. If composing it throws, the
    transition is still recorded -- with the detail it would have had before
    -- rather than lost to the writer's outer guard.
    """
    def boom(self, now):
        raise RuntimeError("calendar unreadable")

    monkeypatch.setattr(SourceHealth, "staleness_basis", boom)
    reg = SourceRegistry()
    h = reg.register("cboe_delayed", expected_gap_s=900.0)
    for _ in range(3):
        h.record_failure(THURSDAY, detail="HTTP 503")

    assert record_source_health(db, reg, THURSDAY) == ["cboe_delayed"]
    row = _current(db, "cboe_delayed")
    assert row["status"] == "dead"
    assert row["detail"] == "HTTP 503"
    assert len(outages(db)) == 1
