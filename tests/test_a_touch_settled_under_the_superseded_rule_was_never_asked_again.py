"""Two definitions of "the touch" in one column, and nothing to tell them apart.

Fix A3-4 changed what `settle_fill_touch` matches a fill against: a delayed
source's quotes were true at ``snapshot_ts - assumed_delay_s``, not at the
ingest stamp, so the old rule served a quote about fifteen minutes older than
the fill as its touch. But the settler only ever selects
``touch_lookup_at IS NULL``, and every live fill had already been asked under
the old rule. Measured on a copy of the live ledger (deleted after): 49 fills,
all 49 asked, 42 with a touch; re-settled under the new rule 45 of 49 touches
change -- fill 12 from 1.81 @14:12:03Z to 0.78 @14:28:06Z, fill 7 from 1.22 to
1.45 -- and nothing would ever have re-asked them. `/api/webull` then sums the
42 old-rule residuals and every new fill's new-rule residual into one figure.

Rule 5: data provenance travels with every result and tiers are never blended.
So the rule a touch was matched under is now stored on the row
(``fill.touch_rule``), a touch stamped under any other rule is asked again on
the next start -- once, and said out loud -- and until it has been, the reader
does not serve it beside current-rule touches.
"""
import datetime as dt

import pytest

from tbot.storage.db import connect, migrate
from tbot.storage.trades import (
    fill_residuals,
    record_order,
    residual_of,
    residual_summary,
    settle_fill_touch,
)
from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import (
    order,
)
from tests.test_the_touch_was_taken_from_a_book_that_could_not_say import (
    FILLED_AT,
    NEXT_DAY,
    _snap,
    _write,
)

INGEST_NEAR = FILLED_AT + dt.timedelta(seconds=10)     # quotes from 14:01
INGEST_TRUE = FILLED_AT + dt.timedelta(seconds=910)    # quotes from 14:16:21


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _delayed_book(root):
    """Nasdaq's shape: ingest-stamped rows whose quotes are 900 s older."""
    _write(root, [_snap("s1", ask=1.81, at=INGEST_NEAR, delay=900.0),
                  _snap("s2", ask=1.00, at=INGEST_TRUE, delay=900.0)])
    return root


def _stamp_as_the_old_rule_did(conn, key, *, price=0.87):
    """What the pre-A3-4 settler wrote: the ingest-nearest row, gap in seconds,
    and -- since the column did not exist -- no word on which rule it used."""
    conn.execute(
        """UPDATE fill SET touch_price = 1.81, touch_residual = ?,
                  touch_asof = ?, touch_source = 'nasdaq_chain',
                  touch_gap_s = 10.0,
                  touch_lookup_at = '2026-09-22T20:00:00+00:00'
            WHERE idempotency_key = ?""",
        # `record_order` keys a qty=1 fill "{key}:0:1" (REST2-1, survivor
        # 101: qualified by the fill's own quantity). Every ``order()`` call
        # in this file passes qty=1.
        (residual_of(1, 1.81, price), INGEST_NEAR.isoformat(), f"{key}:0:1"))


def test_a_touch_settled_under_the_superseded_rule_was_never_asked_again(
        ledger, tmp_path):
    record_order(ledger, order("old", qty=1, price=0.87, limit=1.81))
    _stamp_as_the_old_rule_did(ledger, "old")
    root = _delayed_book(tmp_path / "parquet")

    out = settle_fill_touch(ledger, parquet_dir=root, now=NEXT_DAY)
    row = fill_residuals(ledger)[0]
    assert row["touch"] == pytest.approx(1.00), (
        "a touch matched against a quote fifteen minutes before the fill was "
        "kept for ever because the fill had already been asked once")
    assert row["touch_gap_s"] == pytest.approx(10.0)
    assert row["touch_rule"] == "quoted_at"
    # A restatement of a published figure is said, never silent.
    assert out.restated == 1, out.describe()
    assert "restated" in out.describe()

    # Asked once more, not once per start: the next pass is a no-op.
    again = settle_fill_touch(ledger, parquet_dir=root, now=NEXT_DAY)
    assert (again.looked_up, again.restated) == (0, 0), again.describe()


def test_a_touch_settled_under_the_current_rule_is_never_asked_again(
        ledger, tmp_path):
    """Requirement zero, the other direction: a touch the current rule already
    produced is a published measurement and must not drift as the book grows."""
    record_order(ledger, order("new", qty=1, price=0.87, limit=1.81))
    root = _delayed_book(tmp_path / "parquet")
    settle_fill_touch(ledger, parquet_dir=root, now=NEXT_DAY)
    _write(root, [_snap("s3", ask=2.00, at=INGEST_TRUE, delay=900.0)])
    out = settle_fill_touch(ledger, parquet_dir=root, now=NEXT_DAY)
    assert (out.looked_up, out.restated) == (0, 0), out.describe()
    assert fill_residuals(ledger)[0]["touch"] == pytest.approx(1.00)


def test_the_next_start_restates_an_old_rule_touch_through_migrate(
        ledger, tmp_path):
    """The writer's cycle is the start: `migrate` calls the settler, so the
    restatement happens there and nowhere else."""
    record_order(ledger, order("old", qty=1, price=0.87, limit=1.81))
    _stamp_as_the_old_rule_did(ledger, "old")
    migrate(ledger, parquet_dir=_delayed_book(tmp_path / "parquet"))
    assert fill_residuals(ledger)[0]["touch"] == pytest.approx(1.00)


def test_two_touch_definitions_were_served_in_one_column(ledger, tmp_path):
    """Before the next start has re-asked it, an old-rule touch sits beside a
    new-rule one. The reader must not add them into one figure: the old one
    reads as not yet asked under the rule in force, and nothing else moves."""
    record_order(ledger, order("new", qty=1, price=0.87, limit=1.81))
    root = _delayed_book(tmp_path / "parquet")
    settle_fill_touch(ledger, parquet_dir=root, now=NEXT_DAY)
    record_order(ledger, order("old", qty=1, price=0.87, limit=1.81))
    _stamp_as_the_old_rule_did(ledger, "old")

    rows = {r["fill_key"]: r for r in fill_residuals(ledger)}
    new, old = rows["new:0:1"], rows["old:0:1"]
    assert new["touch"] == pytest.approx(1.00) and new["touch_asked"]
    assert old["touch"] is None and old["touch_residual"] is None, (
        "a touch matched under the superseded rule was served beside the "
        "current rule's, with nothing on the row to say which was which")
    assert not old["touch_asked"] and old["touch_rule"] is None
    assert old["touch_source"] is None and old["touch_gap_s"] is None

    s = residual_summary(list(rows.values()))
    assert (s["touch_known"], s["touch_unasked"]) == (1, 1)
    assert s["touch_residual_usd"] == pytest.approx(
        residual_of(1, 1.00, 0.87) * 100)
    # The limit half is untouched by any of this.
    assert s["limit_known"] == 2
