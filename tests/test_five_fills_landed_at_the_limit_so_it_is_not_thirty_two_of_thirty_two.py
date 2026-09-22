"""Two counting mistakes made on this very measurement, before it was built.

The first draft of the limit-versus-fill figure said **"32 of 32 fills were
favourable"**. It is 27 of 32. Five fills -- ``fill_id`` 1, 2, 4, 25 and 32 on
the live ledger -- landed *exactly* at the limit, zero improvement, and counting
a zero residual as an improvement is the arithmetic that turns "our fills are
good" into "our fills are perfect".

The second was to quote **$729.00** beside **"$21.05 per buy and $29.54 per
sell"** as though the second explained the first. It does not. $729.00 covers
the **26 paired** fills of the 13 closed round trips; the per-side means cover
all **32** fills, which total **$784.00**. Two populations. A ratio quoted
without its denominator is not a measurement, and this repository has already
shipped a headline overstated by 5x for the same reason.

The fixture below is the live ledger's 32 fills -- contract, signed quantity,
fill price, the limit its order carried, the fees the venue charged, and the
instant -- read out of ``~/.trading-bot/tbot.sqlite3`` read-only on 2026-09-21.
The figures asserted here are what the store says, so if the counting rule is
loosened the named test fails on the real book rather than on a toy.
"""
import datetime as dt

import pytest

from tbot.storage.db import connect, migrate
from tbot.storage.roundtrips import load_round_trips
from tbot.storage.trades import (
    fill_residuals,
    record_order,
    residual_summary,
)
from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import (
    order,
)

LIVE_FILLS = (
    ("TSLA260916C00385000", 1, 1.22, 1.22, 0.037500000000000006, "2026-09-14T13:47:29.240610+00:00"),
    ("TSLA260916C00385000", -1, 0.57, 0.57, 0.04196420000000001, "2026-09-14T13:52:30.166870+00:00"),
    ("TSLA260916C00372500", 1, 0.81, 0.97, 0.037500000000000006, "2026-09-15T13:54:03.857000+00:00"),
    ("TSLA260916C00372500", -1, 0.42, 0.42, 0.0416552, "2026-09-15T15:01:27.546000+00:00"),
    ("TSLA260921P00347500", 1, 0.82, 1.09, 0.037500000000000006, "2026-09-17T13:53:46.470000+00:00"),
    ("TSLA260921P00347500", -1, 0.54, 0.21, 0.041902400000000006, "2026-09-17T14:02:50.048000+00:00"),
    ("TSLA260921C00382500", 1, 1.46, 1.48, 0.037500000000000006, "2026-09-17T15:59:53.100000+00:00"),
    ("TSLA260921C00382500", -1, 1.08, 1.05, 0.043014800000000006, "2026-09-17T18:00:40.125000+00:00"),
    ("TSLA260921P00352500", 1, 0.98, 1.0, 0.037500000000000006, "2026-09-17T19:23:29.344000+00:00"),
    ("TSLA260921P00352500", -1, 0.91, 0.9, 0.042664600000000004, "2026-09-17T19:41:37.043000+00:00"),
    ("TSLA260921P00355000", 1, 0.82, 0.93, 0.037500000000000006, "2026-09-18T13:54:07.086000+00:00"),
    ("TSLA260921C00375000", 1, 0.87, 1.81, 0.037500000000000006, "2026-09-18T14:12:16.981000+00:00"),
    ("TSLA260921C00375000", -1, 0.75, 0.35, 0.042335000000000005, "2026-09-18T14:13:12.999000+00:00"),
    ("TSLA260921P00355000", -1, 1.91, 0.99, 0.04472460000000001, "2026-09-18T14:16:11.476000+00:00"),
    ("TSLA260928C00390000", 1, 1.52, 1.96, 0.037500000000000006, "2026-09-18T14:16:16.763000+00:00"),
    ("TSLA260928C00390000", 1, 1.55, 2.07, 0.037500000000000006, "2026-09-18T14:17:15.726000+00:00"),
    ("TSLA260928C00390000", 1, 1.59, 2.04, 0.037500000000000006, "2026-09-18T14:18:17.046000+00:00"),
    ("TSLA260921P00352500", 1, 0.99, 1.11, 0.037500000000000006, "2026-09-18T14:24:16.663000+00:00"),
    ("TSLA260921P00352500", -1, 0.49, 0.4, 0.04179940000000001, "2026-09-18T14:49:42.055000+00:00"),
    ("TSLA260928C00390000", -1, 2.27, 1.71, 0.045466200000000005, "2026-09-18T14:49:43.416000+00:00"),
    ("TSLA260921P00355000", 1, 0.64, 1.04, 0.037500000000000006, "2026-09-18T14:54:38.186000+00:00"),
    ("TSLA260921P00355000", -1, 0.64, 0.29, 0.042108400000000004, "2026-09-18T14:55:38.029000+00:00"),
    ("TSLA260928C00390000", -1, 2.44, 1.86, 0.04581640000000001, "2026-09-18T14:56:40.886000+00:00"),
    ("TSLA260928C00390000", -1, 2.36, 1.82, 0.04565160000000001, "2026-09-18T14:57:42.878000+00:00"),
    ("TSLA260921P00355000", 1, 1.01, 1.01, 0.037500000000000006, "2026-09-18T16:52:10.406000+00:00"),
    ("TSLA260921P00355000", -1, 0.95, 0.92, 0.04274700000000001, "2026-09-18T18:52:58.278000+00:00"),
    ("TSLA260925C00402500", 1, 0.86, 1.1, 0.05750000000000001, "2026-09-21T13:49:10.648000+00:00"),
    ("TSLA260925C00400000", 1, 1.08, 1.11, 0.05750000000000001, "2026-09-21T14:36:12.834000+00:00"),
    ("TSLA260925C00400000", 1, 0.98, 1.02, 0.05750000000000001, "2026-09-21T15:06:20.642000+00:00"),
    ("TSLA260925C00397500", 1, 1.07, 1.15, 0.05750000000000001, "2026-09-21T15:36:25.545000+00:00"),
    ("TSLA260925C00397500", 1, 0.85, 1.01, 0.05750000000000001, "2026-09-21T17:11:27.651000+00:00"),
    ("TSLA260925C00397500", 1, 1.02, 1.02, 0.05750000000000001, "2026-09-21T18:21:47.276000+00:00"),
)
"""The live ledger's 32 fills, read-only on 2026-09-21. The market's own data."""

AT_THE_LIMIT = (1, 2, 4, 25, 32)
"""``fill_id`` of every live fill that filled exactly at its limit."""


def replay(conn):
    """The live book's fill sequence, written through the real writer.

    Through ``record_order`` rather than an INSERT, because the thing under
    test includes what that writer stores: a test that seeds the residual
    columns itself would prove only that the reader can read them back.
    """
    for i, (occ, qty, price, limit, fees, at) in enumerate(LIVE_FILLS, start=1):
        record_order(conn, order(f"live-{i:02d}", qty=qty, price=price,
                                 limit=limit, fees=fees,
                                 at=dt.datetime.fromisoformat(at), occ=occ))


@pytest.fixture()
def book(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    replay(conn)
    return conn


def paired_contracts(conn):
    """How many contracts of each order a round trip consumed."""
    trips, _ = load_round_trips(conn)
    out: dict[str, int] = {}
    for trip in trips:
        for oid in (trip.entry_order_id, trip.exit_order_id):
            if oid:
                out[oid] = out.get(oid, 0) + int(trip.quantity)
    return out


def test_a_fill_at_the_limit_is_not_a_favourable_fill(book):
    """27 of 32, and the five that are not are their own count.

    Reinstating the defect is a one-character change -- ``resid >= 0`` instead
    of ``resid > 0`` in ``residual_summary`` -- and this is the assertion that
    catches it.
    """
    summary = residual_summary(fill_residuals(book))
    assert summary["fills"] == 32
    assert summary["favourable"] == 27, "a zero residual was counted as an improvement"
    assert summary["at_limit"] == len(AT_THE_LIMIT) == 5
    assert summary["adverse"] == 0
    # The three counts partition the known population exactly. A category that
    # overlaps another is a category that double counts.
    assert (summary["favourable"] + summary["at_limit"] + summary["adverse"]
            == summary["limit_known"] == 32)


def test_the_five_that_landed_at_the_limit_are_the_ones_the_ledger_names(book):
    """Not just five of them: these five.

    A counting rule that happened to produce the right total from the wrong
    rows would pass the test above. ``fill_id`` is the ledger's own ordering,
    and the replay preserves it because ``fill_residuals`` orders on
    ``filled_at`` then ``fill_id`` exactly as ``load_fills`` does.
    """
    rows = fill_residuals(book)
    exact = tuple(r["fill_id"] for r in rows
                  if r["limit_residual"] is not None
                  and abs(r["limit_residual"]) < 1e-9)
    assert exact == AT_THE_LIMIT


def test_the_paired_total_and_the_per_side_means_cover_different_populations(
        book):
    """$729.00 is 26 fills. $21.05 and $29.54 are 32. They are not the same sum.

    $729.00 is exactly the gap between the recorded net of the 13 closed round
    trips (+$103.95) and the same book re-priced at the limits (-$625.05), so
    it is the figure that belongs beside a round-trip statement. The per-side
    means describe every fill this desk has had, the six still-open buys
    included, and total $784.00. Reporting either as the other overstates or
    understates by $55.00.
    """
    summary = residual_summary(fill_residuals(book),
                               paired_contracts=paired_contracts(book))
    assert summary["limit_residual_usd"] == 784.00
    assert summary["paired_contracts"] == 26
    assert summary["paired_residual_usd"] == 729.00
    assert summary["unpaired_contracts"] == 6
    assert summary["unpaired_residual_usd"] == 55.00
    assert summary["paired_residual_usd"] + summary["unpaired_residual_usd"] \
        == summary["limit_residual_usd"]

    assert (summary["buys"], summary["sells"]) == (19, 13)
    assert summary["buy_residual_mean_usd"] == 21.05
    assert summary["sell_residual_mean_usd"] == 29.54
    assert summary["buys"] + summary["sells"] == 32, (
        "the per-side means must cover every fill, not the paired ones")


def test_the_gap_the_residual_explains_is_the_one_the_round_trips_show(book):
    """The measurement reconciles with the ledger it came from, to the cent.

    Re-price each closed round trip at the limits the bot placed instead of the
    prices it got, and the difference from the recorded net must be exactly the
    paired residual. If it is not, the pairing and the residual disagree about
    which fills belong to the closed book -- which is precisely the mistake
    that produced "$729.00 across 32 fills".
    """
    trips, _ = load_round_trips(book)
    assert len(trips) == 13
    rows = {r["order_id"]: r for r in fill_residuals(book)}
    recorded = sum(t.net for t in trips)
    at_limits = 0.0
    for trip in trips:
        entry = rows[trip.entry_order_id]["limit"]
        exit_ = rows[trip.exit_order_id]["limit"]
        at_limits += (exit_ - entry) * 100.0 * trip.quantity - trip.fees
    summary = residual_summary(fill_residuals(book),
                               paired_contracts=paired_contracts(book))
    assert round(recorded - at_limits, 2) == summary["paired_residual_usd"]
    assert round(recorded, 2) == 103.95
    assert round(at_limits, 2) == -625.05
    # One winner out of thirteen once the improvement is taken away, against
    # four as recorded. That is the whole reason this column exists.
    assert sum(1 for t in trips if t.won) == 4
    at_limit_wins = 0
    for trip in trips:
        entry = rows[trip.entry_order_id]["limit"]
        exit_ = rows[trip.exit_order_id]["limit"]
        if (exit_ - entry) * 100.0 * trip.quantity - trip.fees > 0:
            at_limit_wins += 1
    assert at_limit_wins == 1
