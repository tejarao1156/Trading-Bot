"""An expiry whose exposure nobody computed must not publish ``$0.0M``.

``forward_table`` summed ``contract_gex`` over rows with ``gamma > 0 and
open_interest > 0``. When no row qualified -- the vendor published no gamma, or
the open interest was a substituted ``0.0`` (Nasdaq writes ``--`` on 28.9% of
quoted rows) -- ``sum`` of nothing returned an int ``0``, and ``/api/contracts``
passed it to ``mm()``, which prints an em dash only for null: a confident
"$0.0M" for exposure nobody measured, beside a ``ContractRow.gex`` in the same
file whose docstring forbids exactly this.

It also filtered on ``open_interest > 0`` rather than on whether the open
interest was *published*, so a substituted zero and a real one were the same
thing. A published zero is a measurement -- no one holds the contract -- and
an expiry made only of those is genuinely flat, so it still reads ``0.0``.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tbot.compute.contracts import forward_table
from tbot.data.chain import ChainSnapshot, OptionQuote

ASOF = dt.date(2026, 9, 4)
EXPIRY = dt.date(2026, 9, 18)
SPOT = 352.0


def _q(strike: float, right: str, *, gamma: float = 0.01, oi: float = 1000.0,
       oi_known: bool = True) -> OptionQuote:
    return OptionQuote(
        occ_symbol=f"TSLA{EXPIRY:%y%m%d}{right}{int(strike * 1000):08d}",
        root="TSLA", expiry=EXPIRY, right=right, strike=strike,
        bid=1.00, ask=1.10, bid_size=10, ask_size=10, last=1.05, volume=100,
        open_interest=oi, iv=0.45, delta=0.4 if right == "C" else -0.4,
        gamma=gamma, theta=-0.5, vega=0.2, open_interest_known=oi_known,
    )


def _net_gex(quotes: list[OptionQuote]) -> float | None:
    t = dt.datetime(2026, 9, 4, 15, 0, tzinfo=dt.UTC)
    snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=t, ingest_ts=t,
                         spot=SPOT, quotes=quotes)
    (row,) = forward_table(snap, ASOF)
    return row.net_gex


def test_an_expiry_with_no_priceable_gex_row_is_unknown_not_zero():
    """A call with no vendor gamma and a put with unpublished open interest."""
    quotes = [_q(350.0, "C", gamma=0.0),
              _q(355.0, "P", oi=0.0, oi_known=False)]
    assert _net_gex(quotes) is None


def test_an_expiry_that_is_measured_flat_still_reads_zero():
    """The other direction: a published zero open interest is a measurement.

    Every row priced, nobody holding any of them. That is a real $0 of
    exposure, and it must not be blanked to an unknown.
    """
    quotes = [_q(350.0, "C", oi=0.0), _q(355.0, "P", oi=0.0)]
    assert _net_gex(quotes) == 0.0


def test_a_priced_expiry_sums_exactly_the_rows_it_did_before():
    """Requirement zero: an expiry with priced rows reads the same figure."""
    call = _q(350.0, "C", oi=5000.0)
    put = _q(355.0, "P", oi=2000.0)
    blank = _q(360.0, "P", oi=0.0, oi_known=False)
    per = 0.01 * 100.0 * SPOT * SPOT * 0.01
    assert _net_gex([call, put, blank]) == pytest.approx((5000.0 - 2000.0) * per)
