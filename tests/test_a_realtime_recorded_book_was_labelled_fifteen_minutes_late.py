"""Regression test for F13 (``docs/audit/DESIGN-webull-only-2026-09-27.md``,
build group WO-P).

Named after the mistake it guards: :func:`tbot.research.option_book_replay`
used to label **every** single-source replay window ``recorded_delayed`` --
"a real printed quote, recorded off a feed ~900 s behind the tape" -- whatever
the source. That is correct for ``cboe_delayed`` and ``nasdaq_chain``, which
never stamp a measured age and always carry an *assumed* ~900 s delay. It is
wrong for a book like ``webull_chain``, which stamps a vendor-measured age
(``BookQuote.age_is_measured`` true) on every row it answers: labelling that
window ``recorded_delayed`` claims a fifteen-minute handicap the window never
had.

The fix tiers a single-source window on ``age_is_measured``, not on the
source's name: every observation the ladder read must carry a measured age
before the window is promoted to :data:`tbot.research.option_book_replay.REALTIME_RECORDED`
(the ``"recorded"`` tier). One assumed-age observation inside an otherwise
real-time window keeps the conservative default, because unknown is not zero.

This file owns no fixture code from ``tests/test_option_book_replay.py``
deliberately: WO-P owns only ``src/tbot/research/option_book_replay.py`` plus
new test files, so nothing here edits a file another build group may still be
touching.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

import tbot.research.intraday_exit_replay as intraday
from tbot.research.option_book_replay import (
    REALTIME_RECORDED,
    RECORDED_DELAYED,
    iter_book_snapshots,
    replay_round_trip,
)
from tbot.storage.option_book import DIR_NAME, SCHEMA
from tbot.storage.roundtrips import RoundTrip

# 2026-09-18 is a Friday and a full regular session: 09:30-16:00 ET is
# 13:30-20:00 UTC, so a five-minute walk from the open never brushes the close.
SESSION = dt.date(2026, 9, 18)
OPEN = dt.datetime(2026, 9, 18, 13, 30, tzinfo=dt.UTC)
OCC = "TSLA260921C00375000"
EXPIRY = dt.date(2026, 9, 21)


def _row(*, true_at: dt.datetime, bid: float | None, ask: float | None,
         occ: str = OCC, source: str = "webull_chain",
         age_s: float = 2.0, age_is_measured: bool = True,
         key: str | None = None) -> dict:
    """One recorded row, stamped the way the writer stamps one.

    ``true_at`` is when the quote was true; ``snapshot_ts``/``ingest_ts`` are
    ``true_at + age_s`` either way, so a row's placement on the market clock
    (``BookQuote.effective_at``) never depends on ``age_is_measured`` -- only
    the row's *provenance* does, which is exactly the distinction F13 says
    this module used to erase. ``age_is_measured=True`` reproduces what a
    primary book that stamps its own rows (``webull_chain``) writes on every
    contract it answers: ``quoted_at`` set, ``assumed_delay_s`` null (an
    assumption that was not made is not an assumption of zero).
    ``age_is_measured=False`` reproduces a feed running on a declared delay
    (``cboe_delayed``, ``nasdaq_chain``): no vendor stamp, ``assumed_delay_s``
    set to the same figure as ``data_age_s``.
    """
    taken = true_at + dt.timedelta(seconds=age_s)
    mid = None if bid is None or ask is None or ask < bid else (bid + ask) / 2.0
    return {
        "snapshot_key": key or f"{source}~{taken.isoformat()}",
        "occ_symbol": occ, "root": "TSLA", "right": occ[-9:-8],
        "strike": float(occ[-8:]) / 1000.0, "expiry": EXPIRY, "dte": 3,
        "bid": bid, "ask": ask, "bid_size": None, "ask_size": None,
        "mid": mid, "last": None, "last_trade_at": None,
        "volume": None, "volume_known": False,
        "open_interest": None, "open_interest_known": False,
        "iv": 0.4, "iv_known": True, "delta": 0.4, "gamma": 0.01,
        "theta": -0.4, "vega": 0.0, "vega_known": False,
        "snapshot_ts": taken, "ingest_ts": taken, "market_date": SESSION,
        "source": source, "spot": 370.0, "underlying_last": 370.0,
        "underlying_realtime": False,
        "data_age_s": age_s, "age_is_measured": age_is_measured,
        "assumed_delay_s": None if age_is_measured else age_s,
        "publisher_stamped": age_is_measured,
        "greeks_source": "vendor" if age_is_measured else "solved",
        "greeks_solved_at": None if age_is_measured else true_at,
        "solved_rate": None if age_is_measured else 0.04,
        "solved_rate_source": None if age_is_measured else "treasury",
        "quoted_at": true_at if age_is_measured else None,
        "quote_age_s": age_s if age_is_measured else None,
        "field_sources": None, "recorded_at": taken,
        "fetched_at": None, "carried": None,
        "session_phase": None, "book_scope": None,
        "delta_known": None, "gamma_known": None, "theta_known": None,
    }


def _write(tmp_path: Path, rows: list[dict]) -> Path:
    directory = tmp_path / DIR_NAME / f"date={SESSION.isoformat()}"
    directory.mkdir(parents=True, exist_ok=True)
    trimmed = [{f.name: r[f.name] for f in SCHEMA} for r in rows]
    pq.write_table(pa.Table.from_pylist(trimmed, schema=SCHEMA),
                   directory / "book-0001-aaaa.parquet")
    return tmp_path


def _walk(minutes: list[tuple[int, float, float]], **kw) -> list[dict]:
    """``(minute after the open, bid, ask)`` triples, on the truth clock."""
    return [_row(true_at=OPEN + dt.timedelta(minutes=m), bid=b, ask=a, **kw)
            for m, b, a in minutes]


def _trip() -> RoundTrip:
    return RoundTrip(
        occ_symbol=OCC, quantity=1, entry_price=1.00, exit_price=1.00,
        entry_fees=0.0375, exit_fees=0.0425,
        opened_at=OPEN, closed_at=OPEN + dt.timedelta(minutes=4),
        why_bought={}, why_sold={"reason": "stop", "detail": "d"},
        entry_venue="webull", exit_venue="webull")


def _snapshots(tmp_path: Path, rows: list[dict]) -> list:
    _write(tmp_path, rows)
    return list(iter_book_snapshots(tmp_path, symbols=[OCC]))


def test_a_realtime_recorded_book_was_labelled_fifteen_minutes_late(tmp_path):
    # A single source, every observation vendor-stamped: a real-time book.
    realtime = _walk([(m, 1.00, 1.02) for m in range(5)],
                      age_is_measured=True)
    result = replay_round_trip(_trip(), _snapshots(tmp_path, realtime))
    assert result.sources == ("webull_chain",)
    assert result.observations_read > 0
    assert result.age_measured_observations == result.observations_read
    assert result.price_provenance == REALTIME_RECORDED, (
        "a single-source window every one of whose observations carried a "
        "vendor-measured age was labelled as though it ran on the same "
        "assumed ~900s delay as a feed that never measures its own age")
    assert result.price_provenance != RECORDED_DELAYED

    trade = result.to_replay_trade()
    assert trade is not None and trade.price_provenance == REALTIME_RECORDED
    assert REALTIME_RECORDED in intraday.PUBLISHABLE_PRICE

    # The same single source, but the age is a declared delay, never
    # measured: the conservative default still applies. The tier follows
    # `age_is_measured`, not the source's name.
    delayed = _walk([(m, 1.00, 1.02) for m in range(5)],
                     age_is_measured=False, age_s=900.0)
    result_delayed = replay_round_trip(_trip(), _snapshots(tmp_path, delayed))
    assert result_delayed.sources == ("webull_chain",)
    assert result_delayed.age_measured_observations == 0
    assert result_delayed.price_provenance == RECORDED_DELAYED

    # One assumed-age observation inside an otherwise real-time window keeps
    # the conservative default: unknown is not zero. The entry itself (minute
    # 0) is a diagnostic the ladder never reads, so the mixed minute has to
    # land strictly after it to actually reach `read`.
    partly_measured = (
        _walk([(1, 1.00, 1.02)], age_is_measured=True)
        + _walk([(m, 1.00, 1.02) for m in range(2, 5)],
                age_is_measured=False, age_s=900.0))
    result_partly = replay_round_trip(_trip(), _snapshots(tmp_path, partly_measured))
    assert result_partly.sources == ("webull_chain",)
    assert 0 < result_partly.age_measured_observations < result_partly.observations_read
    assert result_partly.price_provenance == RECORDED_DELAYED
