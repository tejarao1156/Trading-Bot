"""A mixed-source round trip must never be published as a finding.

Design §5 rule 7: "A trip whose decision and fill come from different
sources is `mixed_sources`, and a mixed-source trip is never published as a
finding (`PUBLISHABLE_PRICE`, `intraday_exit_replay.py:1665`)." The trip is
still priced and still counted everywhere else -- "the oracle never drops
data" -- only the *findings* list a report highlights must exclude it, so a
reader cannot mistake a mixed-provenance price for a same-source one.
"""

from __future__ import annotations

import datetime as dt

from research.controlled_replay.compare import is_publishable, publishable_round_trips
from research.controlled_replay.report import RoundTrip

AT = dt.datetime(2026, 9, 21, 10, 0, 0, tzinfo=dt.UTC)


def _trip(occ: str, mixed: bool) -> RoundTrip:
    return RoundTrip(
        occ_symbol=occ, quantity=1, entry_price=1.0, exit_price=1.2,
        entry_fees=0.05, exit_fees=0.07, entry_at=AT, exit_at=AT,
        realised_pnl=15.0, mixed_sources=mixed,
    )


def test_a_mixed_source_session_was_published_as_a_finding():
    clean = _trip("TSLA260925C00400000", mixed=False)
    mixed = _trip("TSLA260925C00410000", mixed=True)

    trips = [clean, mixed]
    findings = publishable_round_trips(trips)

    assert clean in findings
    assert mixed not in findings
    assert len(findings) == 1

    # The trip is still priced/counted (never dropped from the raw list) --
    # only excluded from what gets published as a finding.
    assert len(trips) == 2
    assert is_publishable(mixed) is False
    assert is_publishable(clean) is True


def test_publishable_round_trips_handles_a_plain_mapping_too():
    # compare.py must not require the report.RoundTrip class specifically
    # (duck-typed, to avoid a report.py <-> compare.py import cycle).
    mixed = {"occ_symbol": "X", "mixed_sources": True}
    clean = {"occ_symbol": "Y", "mixed_sources": False}
    assert publishable_round_trips([mixed, clean]) == [clean]
