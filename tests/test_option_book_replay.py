"""Regression tests for the recorded-option-book exit replay.

Every test here is named after a mistake, and each was proved by reinstating
that mistake and watching the named test fail. A test that passes both ways is
decoration and worse than none.
"""

from __future__ import annotations

import ast
import collections
import datetime as dt
import re
import socket
import sqlite3
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import tbot.research.intraday_exit_replay as intraday
import tbot.research.option_book_replay as obr
from tbot.broker.fees import schedule_for
from tbot.research.intraday_exit_replay import DATA_END, ExitLadder, ReplayConfig
from tbot.research.metrics import MIN_SAMPLE
from tbot.research.option_book_replay import (
    MIXED_SOURCES,
    RECORDED_DELAYED,
    BookQuote,
    book_dates_on_disk,
    build_study,
    iter_book_snapshots,
    observations_for,
    paired_difference,
    replay_round_trip,
)
from tbot.storage.option_book import DIR_NAME, SCHEMA
from tbot.storage.roundtrips import RoundTrip

# 2026-09-18 is a Friday and a full session: 09:30-16:00 ET = 13:30-20:00 UTC.
# SESSION + 1 day is a Saturday with no session, so a day-after test needs a
# Thursday; see test_recorded_book_replay_clock_and_tiers.py.
SESSION = dt.date(2026, 9, 18)
OPEN = dt.datetime(2026, 9, 18, 13, 30, tzinfo=dt.UTC)
OCC = "TSLA260921C00375000"
OCC_B = "TSLA260921P00355000"
OCC_C = "TSLA260921C00382500"
OCC_D = "TSLA260921P00352500"
"""Four of the contracts the account really traded on 2026-09-17/18.

Real OCC symbols rather than invented ones: ``_row`` reads the strike and the
right straight out of the symbol, so a made-up one would be a made-up contract.
"""

EXPIRY = dt.date(2026, 9, 21)
DELAY = 900.0
"""The delay the recorded rows declare. Fixtures stamp `snapshot_ts` at
`true_time + DELAY`, which is what the writer does on real data."""

CFG = ReplayConfig(
    max_cost_per_contract=250.0, min_premium=0.50, max_spread_fraction=0.05,
    min_open_interest=200, max_concurrent_positions=1, max_dte=45,
    profile="test", live={"capital": 1000.0, "cycle_seconds": 60})

_ADDED_AFTER_39 = ("quoted_at", "quote_age_s", "field_sources", "iv_known",
                   "greeks_solved_at", "fetched_at", "carried", "session_phase",
                   "book_scope", "delta_known", "gamma_known", "theta_known")
"""Every column that joined `SCHEMA` after the 39-column files already on disk were
written. Appended to when a column is, so the count test below follows."""
_NARROW = pa.schema([f for f in SCHEMA if f.name not in _ADDED_AFTER_39])
"""The 39-column schema every file already on disk was written with.

Two more columns joined `SCHEMA` on 2026-09-20 -- `iv_known` and
`greeks_solved_at` -- and they are excluded here for the same reason the first
three are: the 185 files already written do not carry them, and the promise
being tested is that `pq.read_table(path, schema=SCHEMA)` reads an older file
back as NULL rather than needing a migration."""


def _row(*, true_at: dt.datetime, bid: float | None, ask: float | None,
         occ: str = OCC, source: str = "nasdaq_chain",
         bid_size: float | None = None, ask_size: float | None = None,
         theta: float | None = -0.4, spot: float = 370.0,
         age_s: float | None = DELAY, key: str | None = None,
         quote_age_s: float | None = None,
         field_sources: str | None = None) -> dict:
    """One recorded row, stamped the way the writer stamps one.

    ``true_at`` is when the quote was true; ``snapshot_ts`` is ``true_at +
    age_s``, because the cycle captured it that much later. Getting this the
    other way round is the whole subject of
    ``test_a_recorded_quote_is_placed_when_it_was_true_not_when_it_was_captured``.
    """
    taken = true_at + dt.timedelta(seconds=age_s if age_s is not None else 0.0)
    mid = None if bid is None or ask is None or ask < bid else (bid + ask) / 2.0
    return {
        "snapshot_key": key or f"{source}~{taken.isoformat()}",
        "occ_symbol": occ, "root": "TSLA", "right": occ[-9:-8],
        "strike": float(occ[-8:]) / 1000.0, "expiry": EXPIRY, "dte": 3,
        "bid": bid, "ask": ask, "bid_size": bid_size, "ask_size": ask_size,
        "mid": mid, "last": None, "last_trade_at": None,
        "volume": None, "volume_known": False,
        "open_interest": None, "open_interest_known": False,
        "iv": 0.4, "iv_known": True, "delta": 0.4, "gamma": 0.01,
        "theta": theta, "vega": 0.0, "vega_known": False,
        "snapshot_ts": taken, "ingest_ts": taken, "market_date": SESSION,
        "source": source, "spot": spot, "underlying_last": spot,
        "underlying_realtime": False,
        "data_age_s": age_s, "age_is_measured": False,
        "assumed_delay_s": DELAY, "publisher_stamped": False,
        "greeks_source": "solved", "greeks_solved_at": true_at,
        "solved_rate": 0.04, "solved_rate_source": "treasury",
        "quoted_at": None, "quote_age_s": quote_age_s,
        "field_sources": field_sources, "recorded_at": taken,
        "fetched_at": None, "carried": None,
        "session_phase": None, "book_scope": None,
        "delta_known": None, "gamma_known": None, "theta_known": None,
    }


def _write(tmp_path: Path, rows: list[dict], *, day: dt.date = SESSION,
           schema: pa.Schema = SCHEMA, name: str = "book-0001-aaaa.parquet"
           ) -> Path:
    directory = tmp_path / DIR_NAME / f"date={day.isoformat()}"
    directory.mkdir(parents=True, exist_ok=True)
    trimmed = [{f.name: r[f.name] for f in schema} for r in rows]
    pq.write_table(pa.Table.from_pylist(trimmed, schema=schema),
                   directory / name)
    return tmp_path


def _walk(minutes: list[tuple[int, float, float]], **kw) -> list[dict]:
    """``(minute after the open, bid, ask)`` triples, on the truth clock."""
    return [_row(true_at=OPEN + dt.timedelta(minutes=m), bid=b, ask=a, **kw)
            for m, b, a in minutes]


def _trip(*, entry: float = 1.00, exit_price: float = 1.00,
          opened_min: int = 1, closed_min: int = 30, occ: str = OCC,
          quantity: int = 1, reason: str = "stop") -> RoundTrip:
    return RoundTrip(
        occ_symbol=occ, quantity=quantity, entry_price=entry,
        exit_price=exit_price, entry_fees=0.0375, exit_fees=0.0425,
        opened_at=OPEN + dt.timedelta(minutes=opened_min),
        closed_at=OPEN + dt.timedelta(minutes=closed_min),
        why_bought={}, why_sold={"reason": reason, "detail": "d"},
        entry_venue="webull", exit_venue="webull")


def _snapshots(tmp_path: Path, rows: list[dict]) -> list:
    _write(tmp_path, rows)
    return list(iter_book_snapshots(tmp_path, symbols=[OCC]))


# ------------------------------------------------------------------ the clock
def test_a_recorded_quote_is_placed_when_it_was_true_not_when_it_was_captured(
        tmp_path):
    """The clock error this module's first draft shipped, and then measured.

    ``snapshot_ts`` is when the cycle captured the row; the quote inside it came
    off a feed about 900 seconds behind. Indexing on the capture stamp sells a
    position at the price it had fifteen minutes earlier, against an entry at
    the price the account really paid. On the real data that sold one contract
    into a $1.48 bid at an instant its market was $0.76, and reported the eleven
    covered trips at +$37.00 against the correctly clocked +$51.00.

    Here the contract falls from $2.00 to $1.00 over the replay window. Placed
    correctly, the position is sold near $1.00; placed at the capture stamp,
    every price is a quarter of an hour stale and the sale books the $2.00.
    """
    rows = _walk([(m, 2.00 - 0.05 * m, 2.02 - 0.05 * m) for m in range(0, 25)])
    snapshots = _snapshots(tmp_path, rows)

    placed = observations_for(snapshots, OCC)
    first = placed.observations[0]
    assert first.at == first.quote.taken_at - dt.timedelta(seconds=DELAY)
    assert first.quote.effective_at == first.at
    # The capture stamp is 900s later, and is NOT what the ladder walks.
    assert first.quote.taken_at - first.at == dt.timedelta(seconds=DELAY)

    result = replay_round_trip(_trip(entry=2.00, opened_min=0, closed_min=20),
                               snapshots)
    assert result.covered
    # Bought at 2.00; the stop fires on the way down and sells near 1.00, not at
    # the 2.00 the capture clock would still have been showing.
    assert result.ladder_exit_bid is not None
    assert result.ladder_exit_bid < 1.60, result.ladder_exit_bid
    assert result.ladder_exit_at is not None
    assert result.ladder_exit_at < rows[-1]["snapshot_ts"]


def test_a_quote_with_no_stated_age_is_refused_rather_than_assumed_live(tmp_path):
    """A row that cannot say when it was true cannot be placed on a clock.

    Falling back to the capture stamp would be assuming the quote was live,
    which is the optimistic direction and exactly the direction this record
    exists to make impossible. Unknown is not zero and it is not "now" either.
    """
    rows = _walk([(m, 1.00, 1.02) for m in range(3)])
    rows.append(_row(true_at=OPEN + dt.timedelta(minutes=4), bid=1.0, ask=1.02,
                     age_s=None, key="nasdaq_chain~undateable"))
    snapshots = _snapshots(tmp_path, rows)
    placed = observations_for(snapshots, OCC)
    assert placed.undateable == 1
    assert len(placed.observations) == 3
    assert all(o.quote.data_age_s is not None for o in placed.observations)


def test_an_observation_that_does_not_advance_the_quote_clock_is_dropped(tmp_path):
    """A replay that silently re-ordered its input could fill on a price it had
    already used. Two rows true at the same instant are one observation."""
    at = OPEN + dt.timedelta(minutes=5)
    rows = [_row(true_at=at, bid=1.00, ask=1.02, key="a"),
            _row(true_at=at, bid=1.50, ask=1.52, source="cboe_delayed", key="b"),
            _row(true_at=at + dt.timedelta(minutes=1), bid=1.10, ask=1.12,
                 key="c")]
    placed = observations_for(_snapshots(tmp_path, rows), OCC)
    assert placed.out_of_order == 1
    assert len(placed.observations) == 2
    assert placed.observations[0].at < placed.observations[1].at


# ------------------------------------------------- the two fatal fill mistakes
def test_a_replayed_exit_never_fills_at_the_snapshot_that_triggered_it(tmp_path):
    """The PRD's named test. Same-bar fills are how a backtest invents an edge.

    The exits are triggered by the very prices they would fill at, so a TARGET
    recognised on a $1.60 bid and filled on that same $1.60 books the best price
    of the move, every time.
    """
    rows = _walk([(0, 0.98, 1.00), (1, 0.99, 1.01),
                  (2, 1.60, 1.64),           # the target is SEEN here ...
                  (3, 1.45, 1.49)])          # ... and FILLED here
    result = replay_round_trip(_trip(entry=1.00, opened_min=0, closed_min=3),
                               _snapshots(tmp_path, rows))
    assert result.ladder_reason == "target"
    assert result.ladder_decided_at is not None
    assert result.ladder_decided_at < result.ladder_exit_at   # type: ignore[operator]
    assert result.ladder_exit_bid == pytest.approx(1.45)      # not 1.60


def test_the_ladder_sells_at_the_bid_and_never_at_the_mid(tmp_path):
    """A mid-to-mid replay hands back half the round-trip spread, which is the
    same order of magnitude as the entire margin under test."""
    rows = _walk([(0, 0.98, 1.00), (1, 0.99, 1.01),
                  (2, 1.60, 1.80), (3, 1.50, 1.90)])
    result = replay_round_trip(_trip(entry=1.00, opened_min=0, closed_min=3),
                               _snapshots(tmp_path, rows))
    assert result.ladder_exit_bid == pytest.approx(1.50)      # the bid
    assert result.ladder_exit_mid == pytest.approx(1.70)      # not the mid
    assert result.ladder_net is not None
    assert result.ladder_net < (1.70 - 1.00) * 100.0


def test_an_observation_outside_the_regular_session_is_never_a_fill(tmp_path):
    """The book records around the clock; an order stamped outside the session
    cannot be submitted, so a fill there is a fill that could not happen."""
    # 07:00 ET, two and a half hours before the open, and a price that would
    # trigger the target instantly if it were ever observed.
    pre = OPEN - dt.timedelta(hours=2, minutes=30)
    rows = ([_row(true_at=pre + dt.timedelta(minutes=m), bid=5.0, ask=5.1)
             for m in range(3)]
            + _walk([(m, 1.00, 1.02) for m in range(0, 20)]))
    result = replay_round_trip(
        _trip(entry=1.00, opened_min=-150, closed_min=10),
        _snapshots(tmp_path, rows))
    assert result.observations_read == 20         # the three pre-market are not
    assert result.ladder_exit_bid != pytest.approx(5.0)


# --------------------------------------------- unknown is not zero, everywhere
def test_an_absent_displayed_size_is_never_read_as_zero(tmp_path):
    """Yahoo and Nasdaq publish no displayed size at all, and reading that as a
    size of zero once made every order in this project look unfillable."""
    rows = [_row(true_at=OPEN, bid=1.0, ask=1.02),                    # no sizes
            _row(true_at=OPEN + dt.timedelta(minutes=1), bid=1.0, ask=1.02,
                 source="cboe_delayed", bid_size=40.0, ask_size=12.0)]
    placed = observations_for(_snapshots(tmp_path, rows), OCC)
    absent, present = placed.observations[0].quote, placed.observations[1].quote
    assert absent.bid_size is None and absent.ask_size is None
    assert absent.sizes_known is False
    assert present.bid_size == 40.0 and present.sizes_known is True


def test_a_null_quote_age_on_a_thirty_nine_column_file_is_never_read_as_zero(
        tmp_path):
    """151 of the 157 files on disk predate ``quote_age_s``.

    ``pq.read_table(path, schema=SCHEMA)`` fills the three newer columns as
    NULL, and a quote whose age nobody measured is not a quote that is zero
    seconds old.
    """
    rows = _walk([(0, 1.00, 1.02), (1, 1.00, 1.02)])
    _write(tmp_path, rows, schema=_NARROW)
    assert len(_NARROW) == 39 and len(SCHEMA) == 39 + len(_ADDED_AFTER_39)
    snapshots = list(iter_book_snapshots(tmp_path, symbols=[OCC]))
    quotes = [s.get(OCC) for s in snapshots]
    assert quotes and all(q is not None for q in quotes)
    assert all(q.quote_age_s is None for q in quotes)          # type: ignore[union-attr]
    assert all(q.field_sources is None for q in quotes)        # type: ignore[union-attr]
    assert all(q.overlaid is False for q in quotes)            # type: ignore[union-attr]


def test_a_one_sided_quote_has_no_mid_rather_than_a_phantom_one(tmp_path):
    """A mid that outlives the bid it was struck from is a price nobody quoted,
    and the exit rules would manage a position against it."""
    quote = BookQuote(occ_symbol=OCC, snapshot_key="k", taken_at=OPEN,
                      source="nasdaq_chain", expiry=EXPIRY, right="C",
                      strike=375.0, bid=None, ask=1.02, bid_size=None,
                      ask_size=None, recorded_mid=1.01, data_age_s=DELAY)
    assert quote.two_sided is False
    assert quote.mid is None and quote.spread is None


# ------------------------------------------------------ provenance and sources
def test_a_snapshot_that_mixes_two_sources_is_refused_rather_than_averaged(
        tmp_path):
    """Two providers once disagreed about the same day's volume by a factor of
    three. Picking one of them here would be this module deciding which was
    right, so the snapshot is refused whole."""
    good = _row(true_at=OPEN, bid=1.0, ask=1.02, key="clean")
    a = _row(true_at=OPEN + dt.timedelta(minutes=1), bid=1.0, ask=1.02,
             key="mixed")
    b = _row(true_at=OPEN + dt.timedelta(minutes=1), bid=9.0, ask=9.02,
             occ="TSLA260921P00355000", source="cboe_delayed", key="mixed")
    _write(tmp_path, [good, a, b])
    keys = {s.snapshot_key for s in iter_book_snapshots(tmp_path)}
    assert keys == {"clean"}, keys


def test_a_window_spanning_two_sources_is_reported_at_the_weaker_tier(tmp_path):
    """Provenance travels with every result and tiers are never blended."""
    one = _walk([(m, 1.00, 1.02) for m in range(5)])
    result = replay_round_trip(_trip(entry=1.00, opened_min=0, closed_min=4),
                               _snapshots(tmp_path, one))
    assert result.sources == ("nasdaq_chain",)
    assert result.price_provenance == RECORDED_DELAYED

    mixed = one + [_row(true_at=OPEN + dt.timedelta(minutes=m, seconds=30),
                        bid=1.00, ask=1.02, source="cboe_delayed",
                        key=f"cboe@{m}") for m in range(5)]
    result = replay_round_trip(_trip(entry=1.00, opened_min=0, closed_min=4),
                               _snapshots(tmp_path, mixed))
    assert result.sources == ("cboe_delayed", "nasdaq_chain")
    assert result.price_provenance == MIXED_SOURCES
    trade = result.to_replay_trade()
    assert trade is not None and trade.price_provenance == MIXED_SOURCES
    # And the summariser reports the mixed set at that weaker tier rather than
    # at the one most of its rows carry.
    report = intraday.summarise([trade], config=CFG)
    assert report.price_provenance == MIXED_SOURCES
    assert report.identity_provenance == obr.IDENTITY


def test_a_contract_identity_from_the_account_is_not_a_fixture_identity():
    """The OPRA replay refuses because its identity is invented. This one is the
    account's own OCC symbol, which is a different tier -- and 'fixture' is
    permanently outside the publishable set either way."""
    assert obr.IDENTITY in intraday.PUBLISHABLE_IDENTITY
    assert "fixture" not in intraday.PUBLISHABLE_IDENTITY
    assert obr.IDENTITY in intraday.IDENTITY_TIERS


# --------------------------------------------------------- coverage and denominators
def test_a_round_trip_the_book_cannot_see_stays_in_the_denominator(tmp_path):
    """A sample that silently drops what it cannot see is a flattering sample.

    Two of the account's thirteen round trips predate the recorder. They are
    reported as uncovered, by name, with the dollars the account booked on them.
    """
    rows = _walk([(m, 1.00, 1.02) for m in range(10)])
    _write(tmp_path, rows)
    seen = _trip(entry=1.00, exit_price=1.10, opened_min=0, closed_min=5)
    # Opened a session before the book begins.
    earlier = RoundTrip(
        occ_symbol=OCC, quantity=1, entry_price=1.00, exit_price=0.50,
        entry_fees=0.04, exit_fees=0.04,
        opened_at=OPEN - dt.timedelta(days=2),
        closed_at=OPEN - dt.timedelta(days=2) + dt.timedelta(minutes=5),
        why_bought={}, why_sold={"reason": "stop", "detail": "d"},
        entry_venue="webull", exit_venue="webull")
    study = build_study([seen, earlier], parquet_dir=tmp_path, config=CFG)
    assert len(study.trips) == 2
    assert len(study.covered) == 1 and len(study.uncovered) == 1
    uncovered, = study.uncovered
    assert uncovered.occ_symbol == OCC
    assert "no partition" in uncovered.uncovered_reason
    assert uncovered.actual_net == pytest.approx(earlier.net)
    assert "UNCOVERED" in study.header() and "never dropped" in study.header()
    # The bot's own arithmetic spans every trip, covered or not -- both of
    # these were filled at the same venue, so they are one tier and one line.
    arm, = study.actual_by_venue
    assert arm.trips == 2 and arm.covered == 1
    assert arm.net == pytest.approx(seen.net + earlier.net)


def test_a_simulator_round_trip_is_never_added_to_a_venue_headline(tmp_path):
    """The ledger's thirteen trips are not one tier.

    One is a simulator round trip from a book replaced on 2026-09-14, worth
    -$65.08; the other twelve are webull, worth +$169.03. Adding them gives the
    +$103.95 headline, which is a simulated fill blended with twelve real ones.
    Provenance travels with every result and tiers are never blended, so this
    study prints the lines and refuses their total.
    """
    rows = _walk([(0, 0.98, 1.00), (1, 0.99, 1.01), (2, 1.60, 1.64),
                  (3, 1.45, 1.49)])
    _write(tmp_path, rows)
    real = _trip(entry=1.00, exit_price=1.45, opened_min=0, closed_min=3)
    simulated = RoundTrip(
        occ_symbol=OCC, quantity=1, entry_price=1.00, exit_price=0.35,
        entry_fees=0.04, exit_fees=0.04, opened_at=OPEN,
        closed_at=OPEN + dt.timedelta(minutes=3),
        why_bought={}, why_sold={"reason": "stop", "detail": "d"},
        entry_venue="simulator", exit_venue="simulator")
    study = build_study([real, simulated], parquet_dir=tmp_path, config=CFG)
    venues = {arm.venue: arm for arm in study.actual_by_venue}
    assert set(venues) == {"webull", "simulator"}
    assert venues["webull"].net == pytest.approx(real.net)
    assert venues["simulator"].net == pytest.approx(simulated.net)
    text = study.by_venue()
    assert "NOT added together" in text
    assert "no all-venue total is published" in text
    # And the blended figure is nowhere on the object to be read by accident.
    assert not hasattr(study, "actual_stats_all")
    # And the ladder arm names the venue tiers its entries came from, because
    # the consumer of a per-venue number has to know which venue is asking.
    assert study.ladder_venues == ("simulator", "webull")
    assert "BLEND 2 venue tiers" in study.verdict()


def test_a_position_the_book_runs_out_on_is_not_counted_as_a_win_or_a_loss(
        tmp_path):
    """"The recording stopped" is not a decision the exit ladder made, so
    counting one as a win or a loss measures the length of a download."""
    # Prices that never trigger anything, and a book that stops mid-session.
    rows = _walk([(m, 1.00, 1.02) for m in range(6)])
    result = replay_round_trip(_trip(entry=1.00, opened_min=0, closed_min=5),
                               _snapshots(tmp_path, rows))
    assert result.ladder_is_data_end is True
    assert result.ladder_closed is False
    trade = result.to_replay_trade()
    assert trade is not None and trade.exit_reason == DATA_END
    report = intraday.summarise([trade], config=CFG)
    assert report.n_trades == 0 and report.data_end_trades == 1


# ------------------------------------------------------------- no lookahead
def test_the_ladder_is_never_shown_what_the_bot_actually_did(tmp_path):
    """The replay knows the outcome. The ladder must not.

    Two runs over identical quotes and identical entries, differing only in what
    the ledger says happened afterwards, must produce the identical ladder.
    """
    rows = _walk([(0, 0.98, 1.00), (1, 0.99, 1.01), (2, 1.60, 1.64),
                  (3, 1.45, 1.49), (4, 1.30, 1.34), (5, 1.20, 1.24)])
    snapshots = _snapshots(tmp_path, rows)
    truthful = replay_round_trip(
        _trip(entry=1.00, exit_price=1.60, opened_min=0, closed_min=2),
        snapshots)
    invented = replay_round_trip(
        RoundTrip(occ_symbol=OCC, quantity=1, entry_price=1.00,
                  exit_price=99.0, entry_fees=0.0375, exit_fees=0.0425,
                  opened_at=OPEN, closed_at=OPEN + dt.timedelta(minutes=5),
                  why_bought={}, why_sold={"reason": "target", "detail": "x"}),
        snapshots)
    for field in ("ladder_exit_at", "ladder_exit_bid", "ladder_reason",
                  "ladder_decided_at", "ladder_net", "observations_read"):
        assert getattr(truthful, field) == getattr(invented, field), field


# ----------------------------------------------------------------- the money
def test_fees_are_the_measured_rate_not_the_old_one(tmp_path):
    """$0.0575 a contract on the buy, not $0.0375. The ledger booked the old
    rate, so the bot's arm is re-charged at the measured one before the two are
    differenced -- otherwise part of the gap is a gap between fee schedules."""
    sched = schedule_for(SESSION)
    assert sched.buy_fees(1) == pytest.approx(0.0575)
    rows = _walk([(0, 0.98, 1.00), (1, 0.99, 1.01), (2, 1.60, 1.64),
                  (3, 1.45, 1.49)])
    result = replay_round_trip(
        _trip(entry=1.00, exit_price=1.45, opened_min=0, closed_min=3),
        _snapshots(tmp_path, rows))
    expected = sched.buy_fees(1) + sched.sell_fees(1, 1.45 * 100.0)
    assert result.ladder_fees == pytest.approx(expected)
    assert result.ladder_fees > 0.11                      # the old total was 0.08
    assert result.actual_fees == pytest.approx(0.08)      # what the ledger booked
    assert result.actual_net_at_measured_fees == pytest.approx(
        (1.45 - 1.00) * 100.0 - expected)


def test_the_two_arms_are_compared_paired_rather_than_as_two_win_rates():
    """The arms share an entry, so the difference is paired. Two independent win
    rates throw the pairing away and buy an error bar the design does not need.

    The leave-one-out range is the headline at this sample size: a total whose
    sign flips when one of eleven observations is dropped has measured nothing.
    """
    trips = [_trip() for _ in range(4)]
    deltas = [+74.0, -62.0, +6.0, -3.0]
    paired = paired_difference([
        _with_delta(t, d) for t, d in zip(trips, deltas, strict=True)])
    assert paired is not None
    assert paired.n == 4
    assert paired.total == pytest.approx(15.0)
    assert paired.mean == pytest.approx(3.75)
    assert paired.ladder_better == 2 and paired.bot_better == 2
    assert paired.largest_delta == pytest.approx(74.0)
    assert paired.leave_one_out_low == pytest.approx(15.0 - 74.0)
    assert paired.leave_one_out_high == pytest.approx(15.0 + 62.0)
    assert paired.sign_survives_one_trip is False
    assert "DOES NOT survive" in paired.describe()
    assert "INSUFFICIENT" in paired.describe()


def test_the_two_unpaired_win_rates_are_labelled_as_not_the_comparison(
        tmp_path):
    """verdict() prints the ladder's win rate beside the account's, over the
    same entries, and the author's own report led with the difference of them.

    "+25.0 points +/-15.0 against +17.6 +/-14.5" reads far more decisively
    than "+$51.00, 0.45 SE from zero", and it is the comparison
    PairedDifference's own docstring calls the wrong one: two independent win
    rates throw away the pairing and buy an error bar several times wider than
    the design supports. Both blocks are already stamped INSUFFICIENT and the
    paired block is printed first; what was missing is the sentence saying so.
    """
    rows = _walk([(0, 0.98, 1.00), (1, 0.99, 1.01), (2, 0.45, 0.49),
                  (3, 0.50, 0.54)])
    _write(tmp_path, rows)
    study = build_study([_trip(entry=1.00, exit_price=0.50, opened_min=0,
                               closed_min=1)],
                        parquet_dir=tmp_path, config=CFG)
    verdict = study.verdict()
    assert "NOT THE COMPARISON" in verdict
    assert "throws away the pairing" in verdict
    # ...and it stands between the paired block and the per-arm blocks, so a
    # reader meets it before the win rates rather than after them.
    assert verdict.index("PAIRED DIFFERENCE") < verdict.index(
        "NOT THE COMPARISON") < verdict.index("EXIT LADDER over the recorded")
    assert verdict.index("NOT THE COMPARISON") < verdict.index("THE BOT, per")


def _with_delta(trip: RoundTrip, delta: float) -> obr.TripReplay:
    """A covered TripReplay whose two arms differ by exactly ``delta``."""
    return obr.TripReplay(
        occ_symbol=trip.occ_symbol, quantity=1, opened_at=trip.opened_at,
        session_date=SESSION, entry_price=trip.entry_price,
        actual_closed_at=trip.closed_at, actual_exit_price=trip.exit_price,
        actual_reason="stop", actual_detail="", actual_fees=0.08,
        actual_net=0.0, actual_venue="webull",
        actual_net_at_measured_fees=0.0, covered=True,
        ladder_exit_at=trip.closed_at, ladder_exit_bid=1.0,
        ladder_reason="stop", ladder_net=delta, ladder_fees=0.12,
        observations_read=5)


def test_a_paired_description_never_states_a_sample_size_it_was_not_computed_on():
    """The INSUFFICIENT line hardcoded the word "eleven" inside a statistic.

    ``describe`` interpolated ``self.n`` in its header and then finished with
    "This is a description of eleven paired outcomes", so every run that was
    not n=11 published a statistic string stating a sample size it had not been
    computed on. Verbatim at n=9: "INSUFFICIENT: 9 observations against a floor
    of 30. This is a description of eleven paired outcomes."

    n=11 was a fact about one afternoon. The recorder is still running, so it
    is already not the count, and dropping the two DEGRADED windows makes it
    nine on the very same disk.
    """
    spelled = ("one", "two", "three", "four", "five", "six", "seven", "eight",
               "nine", "ten", "eleven", "twelve", "thirteen", "twenty",
               "thirty")
    for n in (2, 9, 11, 13, 40):
        deltas = [float(i) - n / 2.0 for i in range(n)]
        paired = paired_difference([
            _with_delta(_trip(), d) for d in deltas])
        assert paired is not None and paired.n == n
        text = paired.describe()
        assert f"on the same {n} entries" in text
        # No count is ever spelled as a word: a word cannot be recomputed.
        words = set(text.lower().replace(",", " ").replace(".", " ").split())
        assert not (words & set(spelled)), (
            f"describe() at n={n} spells a count as a word: "
            f"{sorted(words & set(spelled))} in {text!r}")
        if n < MIN_SAMPLE:
            assert f"description of {n} paired outcomes" in text
        else:
            assert "INSUFFICIENT" not in text


def test_a_paired_difference_of_one_trip_has_no_error_bar_and_refuses():
    """One observation has a mean and no spread. Reporting it with an error bar
    of nothing is the shape of claim this repository has a rule against."""
    assert paired_difference([_with_delta(_trip(), 5.0)]) is None
    assert paired_difference([]) is None


# ------------------------------------------------------- the refusal to conclude
def test_a_margin_below_the_sample_floor_is_insufficient_not_a_finding(tmp_path):
    """Eleven round trips is below thirty, so no win rate is published -- and
    the arithmetic is still shown, under the word INSUFFICIENT."""
    rows = _walk([(0, 0.98, 1.00), (1, 0.99, 1.01), (2, 1.60, 1.64),
                  (3, 1.45, 1.49), (4, 0.40, 0.44), (5, 0.38, 0.42)])
    _write(tmp_path, rows)
    # One entry the run is a win from and one it is a loss from, because a
    # break-even needs both and a sample with neither has no arithmetic at all.
    winners = [_trip(entry=1.00, exit_price=1.45, opened_min=0, closed_min=3)]
    losers = [_trip(entry=3.00, exit_price=0.40, opened_min=0, closed_min=5)]
    study = build_study(winners + losers, parquet_dir=tmp_path, config=CFG)
    assert study.insufficient is True
    assert study.ladder_report.published is False
    assert "below the sample floor" in study.ladder_report.reason
    assert study.ladder_report.win_rate is None
    assert study.ladder_stats is not None                # shown, not published
    assert study.ladder_stats.n == len(study.ladder_closed)
    text = study.verdict()
    assert "INSUFFICIENT" in text and "NO FINDING" in text
    assert "Wilson" in text and "standard error" in text


def test_the_study_carries_its_own_divergences_not_the_opra_replays(tmp_path):
    """A divergence note is read by exactly the person who cannot check it
    against the code, so carrying a list that describes a different recording is
    worse than carrying none."""
    rows = _walk([(m, 1.00, 1.02) for m in range(4)])
    _write(tmp_path, rows)
    study = build_study([_trip(entry=1.00, opened_min=0, closed_min=3)],
                        parquet_dir=tmp_path, config=CFG)
    assert study.ladder_report.divergences == obr.DIVERGENCES
    assert study.ladder_report.divergences != intraday.DIVERGENCES
    joined = " ".join(obr.DIVERGENCES)
    assert "data_age_s" in joined and "NEXT observation" in joined
    assert "cbbo-1m" not in joined


# ------------------------------------------------------------ one copy, not two
def test_the_exit_ladder_is_the_one_copy_both_replays_drive():
    """A re-implementation would only ever test the re-implementation, and two
    exit replays that drift apart is the defect this repository keeps paying
    for -- the reflection log with no writer, the calibrator with no caller."""
    assert obr.ExitLadder is intraday.ExitLadder
    assert intraday.should_exit.__module__ == "tbot.risk.exits"

    source = Path(intraday.__file__).read_text()
    tree = ast.parse(source)
    session = next(n for n in ast.walk(tree)
                   if isinstance(n, ast.FunctionDef)
                   and n.name == "replay_session")
    names = {n.id for n in ast.walk(session) if isinstance(n, ast.Name)}
    assert "ExitLadder" in names, "replay_session stopped using the shared ladder"
    # And `should_exit` is reached through the ladder rather than called twice.
    calls = {n.func.id for n in ast.walk(session)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "should_exit" not in calls

    ours = ast.parse(Path(obr.__file__).read_text())
    our_calls = {n.func.id for n in ast.walk(ours)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "should_exit" not in our_calls
    assert "ExitLadder" in our_calls


def test_the_ladder_refuses_to_be_observed_after_it_has_closed():
    """A closed position observed again would book a second sale of a contract
    the book no longer holds."""
    ladder = ExitLadder(entry_price=1.0, opened_at=OPEN, expiry=EXPIRY,
                        occ_symbol=OCC)
    quote = BookQuote(occ_symbol=OCC, snapshot_key="k",
                      taken_at=OPEN, source="nasdaq_chain", expiry=EXPIRY,
                      right="C", strike=375.0, bid=1.60, ask=1.64,
                      bid_size=None, ask_size=None, recorded_mid=1.62,
                      data_age_s=DELAY)
    later = OPEN + dt.timedelta(minutes=1)
    assert ladder.observe(later, quote).decided is True
    assert ladder.observe(later + dt.timedelta(minutes=1), quote).filled is True
    with pytest.raises(RuntimeError):
        ladder.observe(later + dt.timedelta(minutes=2), quote)


# ---------------------------------------------------------------- it is called
def test_the_recorded_book_replay_is_actually_called_by_something():
    """A component that is built, tested and never called is not a feature.

    The call path is traced from the entry point rather than assumed, so
    deleting the call breaks the build instead of leaving a subsystem nobody
    reaches.
    """
    script = Path(obr.__file__).parents[3] / "scripts" / "replay_recorded_book_exits.py"
    assert script.is_file(), script
    tree = ast.parse(script.read_text())
    called = {n.func.id for n in ast.walk(tree)
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    for name in ("replay_recorded_exits", "book_dates_on_disk",
                 "load_ledger_round_trips"):
        assert name in called, f"the script never calls {name}"
    attrs = {n.func.attr for n in ast.walk(tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    for name in ("describe", "verdict", "money", "clock_check", "header"):
        assert name in attrs, f"the script never prints {name}()"


def test_an_insufficient_run_can_never_exit_zero():
    """An exit code is read by things that do not read banners.

    A run below the sample floor has measured the pipeline and not an edge, and
    the one thing that stops a cron job or a shell ``&&`` treating it as a
    successful measurement is a non-zero code.
    """
    script = (Path(obr.__file__).parents[3] / "scripts"
              / "replay_recorded_book_exits.py")
    source = script.read_text()
    assert "INSUFFICIENT_EXIT = 4" in source
    tree = ast.parse(source)
    main = next(n for n in ast.walk(tree)
                if isinstance(n, ast.FunctionDef) and n.name == "main")
    zeros = [n for n in ast.walk(main)
             if isinstance(n, ast.Return) and isinstance(n.value, ast.Constant)
             and n.value.value == 0]
    assert len(zeros) == 1, "only the at-or-above-floor path may return 0"

    # The report-only modes (--census, --alignment) exit 0 because a count of
    # the disk IS a successful report. They live in their own function so this
    # guard on main stays exact, and neither may run the study -- a mode that
    # both concluded nothing and returned 0 after replaying would be the very
    # confusion INSUFFICIENT_EXIT exists to prevent.
    reporters = next(n for n in ast.walk(tree)
                     if isinstance(n, ast.FunctionDef)
                     and n.name == "report_only")
    called = {n.func.id for n in ast.walk(reporters)
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "replay_recorded_exits" not in called, called
    assert any(isinstance(n, ast.Return) and isinstance(n.value, ast.Constant)
               and n.value.value == 0 for n in ast.walk(reporters))


# --------------------------------------------------------- it costs nothing
def test_the_ledger_is_opened_read_only(monkeypatch, tmp_path):
    """A study must not be able to write the ledger it is measuring."""
    seen: list[str] = []
    real = sqlite3.connect

    def spy(target, *a, **kw):
        seen.append(str(target))
        return real(target, *a, **kw)

    path = tmp_path / "ledger.sqlite3"
    real(path).close()
    monkeypatch.setattr(obr.sqlite3, "connect", spy)
    monkeypatch.setattr(obr, "load_round_trips", lambda conn: ([], []))
    obr.load_ledger_round_trips(path)
    assert seen and all("mode=ro" in uri for uri in seen), seen


def test_the_replay_names_no_vendor_and_no_http_client_in_its_own_source():
    """What an AST check of ONE file's DIRECT imports can actually prove.

    This used to be called ``test_the_replay_can_reach_no_vendor_and_no_network``
    and it does not show that. ``httpx`` **is** in this module's transitive
    import graph, so a name that promised "no network" was promising more than
    the assertion underneath it. That reachability is asserted here rather than
    written down -- the chain is walked, so a future refactor that removes it
    fails this test instead of leaving a stale sentence -- and the claim the
    old name made is checked by the test below, which blocks sockets and runs
    the whole study.
    """
    source = Path(obr.__file__).read_text()
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    banned = {"httpx", "requests", "urllib", "urllib.request", "socket"}
    assert not (imported & banned), imported & banned
    assert not any("databento" in name for name in imported)
    assert "TBOT_ALLOW_DATABENTO" not in source
    assert "billable()" not in source

    # And what this cannot prove, said out loud: httpx is reachable from here
    # in a handful of hops. Walked, not asserted from memory -- the chain is
    # not the one a reading of the imports suggests.
    chain = _shortest_import_chain("tbot.research.option_book_replay", "httpx")
    assert chain is not None, (
        "httpx is no longer transitively reachable; delete this assertion and "
        "the paragraph above it rather than leaving a stale caveat")
    assert chain[0] == "tbot.research.option_book_replay"
    assert chain[-1] == "httpx"
    assert len(chain) > 2, "a DIRECT import would have been caught above"


def _shortest_import_chain(start: str, target: str) -> list[str] | None:
    """The shortest static import path from ``start`` to ``target``, or None.

    Static, from the source tree: it answers "can this module pull that one in
    at import time", which is the question a direct-import check leaves open.
    """
    root = Path(obr.__file__).resolve().parents[2]   # the src/ tree

    def imports_of(module: str) -> list[str]:
        base = root / module.replace(".", "/")
        path = base.with_suffix(".py")
        if not path.exists():
            path = base / "__init__.py"
        if not path.exists():
            return []
        found: list[str] = []
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                found += [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                found.append(node.module)
        return found

    came_from: dict[str, str | None] = {start: None}
    queue = collections.deque([start])
    while queue:
        module = queue.popleft()
        for name in imports_of(module):
            if name in came_from:
                continue
            came_from[name] = module
            if name == target:
                chain, step = [], target
                while step is not None:
                    chain.append(step)
                    step = came_from[step]
                return list(reversed(chain))
            if name.startswith("tbot."):
                queue.append(name)
    return None


def test_the_replay_opens_no_socket_even_though_httpx_is_in_its_import_graph(
        monkeypatch, tmp_path):
    """The claim the old name made, checked the only way it can be.

    An import-graph test cannot show this: ``httpx`` is genuinely reachable
    from this module (see the test above for the chain). What matters is that
    no byte leaves the machine, so every socket constructor is replaced with
    one that raises and the whole study is run -- the parquet read, the
    round-trip pairing, the ladder, the summariser and the full report.
    """
    class NoNetwork(socket.socket):
        def __init__(self, *a, **kw):                      # pragma: no cover
            raise AssertionError(
                "the recorded-book replay opened a socket; every byte it "
                "reads is supposed to already be on this disk")

    def refuse(*a, **kw):                                  # pragma: no cover
        raise AssertionError("the recorded-book replay tried to connect out")

    monkeypatch.setattr(socket, "socket", NoNetwork)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)

    ledger = tmp_path / "ledger.sqlite3"
    sqlite3.connect(ledger).close()
    _write(tmp_path, _walk([(0, 0.98, 1.00), (1, 0.99, 1.01),
                            (2, 0.45, 0.49), (3, 0.50, 0.54)]))
    monkeypatch.setattr(obr, "load_round_trips",
                        lambda conn: ([_trip(entry=1.00, exit_price=0.50,
                                             opened_min=0, closed_min=1)], []))
    trips, orphans = obr.load_ledger_round_trips(ledger)
    study = build_study(trips, parquet_dir=tmp_path, orphan_fills=len(orphans),
                        config=CFG)
    assert len(study.ladder_closed) == 1
    assert study.describe()          # every block, rendered, with no socket


# ------------------------------------------------------------- housekeeping
def test_book_dates_on_disk_reads_eastern_partitions_and_ignores_rubbish(
        tmp_path):
    rows = _walk([(0, 1.0, 1.02)])
    _write(tmp_path, rows)
    (tmp_path / DIR_NAME / "date=not-a-date").mkdir()
    (tmp_path / DIR_NAME / "scratch").mkdir()
    assert book_dates_on_disk(tmp_path) == [SESSION]
    assert book_dates_on_disk(tmp_path / "nowhere") == []


def test_a_gap_longer_than_three_cycles_is_flagged_degraded(tmp_path):
    """An outage is not a market condition. Nothing is excluded at n=11, so the
    gap is measured and flagged rather than quietly tolerated."""
    rows = _walk([(0, 1.00, 1.02), (1, 1.00, 1.02), (2, 1.00, 1.02),
                  (9, 1.00, 1.02), (10, 1.00, 1.02)])
    result = replay_round_trip(_trip(entry=1.00, opened_min=0, closed_min=10),
                               _snapshots(tmp_path, rows),
                               degraded_gap_s=180.0)
    assert result.max_gap_s == pytest.approx(7 * 60.0)
    assert result.degraded is True

    tight = _walk([(m, 1.00, 1.02) for m in range(6)])
    calm = replay_round_trip(_trip(entry=1.00, opened_min=0, closed_min=5),
                             _snapshots(tmp_path, tight), degraded_gap_s=180.0)
    assert calm.degraded is False


def test_a_store_count_is_recomputed_and_never_frozen_into_a_docstring(
        tmp_path):
    """"157 files, 1,702,060 rows" was true for about an hour.

    The recorder never stops, so a count written into prose is stale by the
    next cycle: the same store recounted the same evening held 159 files and
    then 161, and 1,704,192 rows. Three claims in that paragraph -- the file
    count, the row count and the 151/6 column split -- were all unverifiable by
    the time anyone read them. ``store_census`` counts, and the docstring sends
    the reader to it.
    """
    # Two widths on purpose: files written before quoted_at/quote_age_s/
    # field_sources existed are narrower, and the count must see both.
    _write(tmp_path, _walk([(0, 1.00, 1.02), (1, 1.00, 1.02)]),
           schema=_NARROW, name="book-0001-old.parquet")
    _write(tmp_path, _walk([(2, 1.00, 1.02)]), name="book-0002-new.parquet")
    census = obr.store_census(tmp_path)
    assert census.files == 2
    assert census.rows == 3
    assert census.widths == {len(_NARROW): 1, len(SCHEMA): 1}
    assert census.dates == (SESSION,)
    assert census.taken_at.tzinfo is not None, (
        "every timestamp is timezone-aware; a naive one is an error")
    text = census.describe()
    assert "still running, so a later count is larger" in text
    assert "2 file(s), 3 row(s)" in text

    # And the reader is sent to it rather than to a frozen number.
    assert "--census" in (obr.__doc__ or "")
    script = (Path(obr.__file__).parents[3] / "scripts"
              / "replay_recorded_book_exits.py").read_text()
    assert "--census" in script
    called = {n.func.id for n in ast.walk(ast.parse(script))
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "store_census" in called, (
        "a census nothing calls is not a census; it is a component that was "
        "built, tested and never reached")


def test_the_alignment_table_is_computed_rather_than_quoted(tmp_path):
    """The table that justifies the whole clock was prose with no code behind it.

    "$0.39 at capture time vs $0.02 aligned vs a best free lag of 930 s" -- and
    930 appeared nowhere in this repository except in that sentence. Recomputed,
    the first two hold to the cent and the third does not: the minimum is flat
    from 925 s to 935 s, so quoting one second inside the band was precision 22
    fills cannot support.
    """
    # A tape that moves, so a 15-minute misplacement is worth real money. The
    # account's fills are the true ask at entry and the true bid at exit, so a
    # correct clock scores zero and capture time scores the drift.
    walk = [(m, 1.00 + 0.02 * m, 1.02 + 0.02 * m) for m in range(40)]
    _write(tmp_path, _walk(walk))
    trip = _trip(entry=1.02 + 0.02 * 20, exit_price=1.00 + 0.02 * 35,
                 opened_min=20, closed_min=35)
    report = obr.alignment_check([trip], parquet_dir=tmp_path,
                                 grid=[float(x) for x in range(0, 1801, 60)])
    scored = {r.label: r for r in report.rows}
    own = scored["the row's own data_age_s"]
    capture = scored["capture time (snapshot_ts)"]
    assert own.n == 2 and capture.n == 2
    assert own.median == pytest.approx(0.0, abs=1e-9), (
        "the row's own stated age places the quote exactly")
    assert capture.median > own.median, (
        "capture-time placement is the defect; it must score worse")
    # 15 minutes of a $0.02-a-minute tape is $0.30 of error.
    assert capture.median == pytest.approx(0.30, abs=1e-6)

    assert report.best is not None
    assert report.best.lag_s == pytest.approx(DELAY)
    assert report.best_plateau is not None, (
        "a single best lag quoted to the second is precision this sample "
        "cannot support; the flat band is what is honest")
    low, high = report.best_plateau
    assert low <= report.best.lag_s <= high
    text = report.describe()
    assert "the rows themselves declare" in text
    assert "check of the CLOCK, not of the study" in text
    assert obr.DECLARED_DELAY_S == DELAY, "900 s, read from one place"

    # Reachable, like the census: computed and never printed is not computed.
    script = (Path(obr.__file__).parents[3] / "scripts"
              / "replay_recorded_book_exits.py").read_text()
    called = {n.func.id for n in ast.walk(ast.parse(script))
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "alignment_check" in called
    assert "--alignment" in script and "--alignment" in (obr.__doc__ or "")


def test_the_freshness_advantage_is_measured_and_never_only_disclosed(tmp_path):
    """The biggest asymmetry in the design was disclosed in words and never sized.

    Live read each quote ~900 s after it was true and corrected it with
    freshmark before the exit rules ran; this replay decides at the instant the
    quote was true. Two divergence notes and the module docstring said so, and
    a reader still had no way to weigh it against a +$4.64-a-trip paired
    difference -- which, measured, is half the median per-decision advantage.

    The measurement reads both stamps off the rows: what live held at quote
    time ``t`` is the latest row whose CAPTURE stamp is at or before ``t``.
    """
    # 25 minutes at a 60 s cadence, with the bid stepping up at minute 20. Rows
    # are captured DELAY=900 s (15 minutes) after they were true, so at quote
    # minute m live still held the row that was true at minute m - 15.
    walk = [(m, 1.20 if m >= 20 else 1.00, (1.22 if m >= 20 else 1.02))
            for m in range(25)]
    trip = replay_round_trip(_trip(entry=1.00, opened_min=0, closed_min=24),
                             _snapshots(tmp_path, _walk(walk)))
    moves = trip.staleness_bid_moves
    assert moves, "an advantage that is not measured is not declared"
    # Only minutes 15..24 have a predecessor live could have been holding.
    assert len(moves) == 10
    assert sorted({round(m, 6) for m in moves}) == [0.0, 0.2], (
        "minutes 15-19 see the same bid live saw; 20-24 see the step live "
        "had not been shown yet")

    _write(tmp_path, _walk(walk))
    study = build_study([_trip(entry=1.00, opened_min=0, closed_min=24)],
                        parquet_dir=tmp_path, config=CFG)
    text = study.freshness_handicap()
    assert "NOT reproduced" in text
    assert "n=10 decisions" in text
    assert "$20.00" in text                    # 0.20 x 100, a contract
    assert "UPPER BOUND" in text
    assert text in study.describe(), "measured and then never printed is worse"

    # And a run that can pair nothing says UNMEASURED, never zero.
    short = replay_round_trip(
        _trip(entry=1.00, opened_min=0, closed_min=3),
        _snapshots(tmp_path, _walk([(m, 1.00, 1.02) for m in range(4)])))
    assert short.staleness_bid_moves == ()
    lonely = obr.RecordedExitStudy(
        trips=(short,), book_dates=(SESSION,),
        ladder_report=intraday.summarise([], config=CFG),
        ladder_stats=None, ladder_stats_reason="none", actual_by_venue=())
    assert "UNMEASURED" in lonely.freshness_handicap()
    assert "not zero" in lonely.freshness_handicap()


def test_a_one_sided_quote_sharing_a_capture_stamp_does_not_crash_the_sort(
        tmp_path):
    """The freshness measurement sorted (taken_at, bid) tuples. bid can be None.

    A tie on the capture stamp sends the tuple comparison to the second element,
    and a one-sided quote's bid is ``None``: "TypeError: '<' not supported
    between instances of 'float' and 'NoneType'", raised from inside
    replay_round_trip -- which in the live loop would be a stage that records a
    failure and continues, so the whole study would have come back with no
    freshness measurement and nothing obviously wrong.

    Ties are reachable because ``taken_at`` is not the clock the observations
    are ordered on: two rows with different ``data_age_s`` can be captured in
    the same instant and still be true at different ones, and this disk carries
    302 distinct ``data_age_s`` values.
    """
    rows = [
        _row(true_at=OPEN, bid=1.00, ask=1.02, age_s=DELAY, key="a"),
        # Captured at the same instant as "a", true ten seconds earlier, and
        # one-sided -- so it survives the strictly-advancing filter and lands
        # on "a"'s capture stamp with a None where the tiebreak looks.
        _row(true_at=OPEN - dt.timedelta(seconds=10), bid=None, ask=1.02,
             age_s=DELAY + 10.0, key="b"),
        *_walk([(1, 0.99, 1.01), (2, 0.45, 0.49), (3, 0.50, 0.54)]),
    ]
    result = replay_round_trip(_trip(entry=1.00, exit_price=0.50,
                                     opened_min=0, closed_min=1),
                               _snapshots(tmp_path, rows))
    assert result.ladder_closed is True
    assert result.ladder_reason == "stop"
    # Both rows were placed; the tie is real and was ordered on the stamp alone.
    stamps = [q.quote.taken_at for q in
              observations_for(_snapshots(tmp_path, rows), OCC).observations]
    assert len(stamps) != len(set(stamps)), (
        "this fixture is only a regression test while the tie exists")


def test_an_uncapped_fill_at_the_printed_bid_is_stated_not_left_silent(tmp_path):
    """Absent data gets a conservative assumption THAT IS STATED. This one is not
    conservative, so saying it out loud is the whole of the obligation.

    1,083 of 1,233 snapshots on a traded contract-day carry no displayed size,
    so capping is impossible -- but the assumption actually applied is the
    optimistic one, the whole lot at the printed bid, and it was in no
    divergence note. Only the raw ``sizes_known`` count was printed per trip,
    which reports the input and not the assumption taken from it.
    """
    rows = _walk([(0, 0.98, 1.00), (1, 0.99, 1.01), (2, 0.45, 0.49),
                  (3, 0.50, 0.54)])
    _write(tmp_path, rows)
    study = build_study([_trip(entry=1.00, exit_price=0.50, opened_min=0,
                               closed_min=1)],
                        parquet_dir=tmp_path, config=CFG)
    text = study.fill_assumption()
    assert "OPTIMISTIC" in text
    assert "whole lot at the printed bid" in text
    assert "known on 0 of 1 fill(s)" in text
    assert "NOT read as zero" in text
    assert text in study.describe()
    trip, = study.ladder_closed
    assert trip.fill_bid_size is None
    assert trip.fill_size_covers_quantity is None, "unknown is not yes"
    # And the per-trip row says what was assumed, not only what was known:
    # "sizes known on N" reports the input, never the assumption taken from it.
    assert "whole lot ASSUMED filled" in trip.describe()
    assert any("OPTIMISTIC" in d for d in obr.DIVERGENCES)

    # Where the size IS printed and is short of the lot, the run says so by
    # name rather than filling the lot in silence.
    sized = _write(tmp_path / "sized", _walk(
        [(0, 0.98, 1.00), (1, 0.99, 1.01), (2, 0.45, 0.49)]
        ) + _walk([(3, 0.50, 0.54)], bid_size=1.0, ask_size=1.0))
    short = build_study([_trip(entry=1.00, exit_price=0.50, opened_min=0,
                               closed_min=1, quantity=4)],
                        parquet_dir=sized, config=CFG)
    fill, = short.ladder_closed
    assert fill.fill_bid_size == pytest.approx(1.0)
    assert fill.fill_size_covers_quantity is False
    assert "took more than the displayed size" in short.fill_assumption()
    assert "wanted 4 against 1" in short.fill_assumption()
    assert "displayed bid size 1 against 4" in fill.describe()


def test_a_win_rate_is_never_published_off_a_blended_price_tier(tmp_path):
    """summarise gated identity and the sample floor, and not the price tier.

    Every one of this study's real windows is 'mixed_sources' -- a window whose
    observations came from two providers -- so at n>=30 a wholly mixed sample
    would have come back published=True. The tier travelled onto the report, so
    nothing was hidden; but nothing hidden is not the same as nothing published,
    and the hole became reachable the day 'bot_ledger' joined
    PUBLISHABLE_IDENTITY.
    """
    def trades(tier: str) -> list[intraday.ReplayTrade]:
        return [intraday.ReplayTrade(
            occ_symbol=OCC, instrument_id=None, contracts=1,
            opened_at=OPEN, closed_at=OPEN + dt.timedelta(minutes=5),
            entry_ask=1.00, entry_mid=1.00,
            exit_bid=1.20 if i % 2 else 0.80,
            exit_mid=1.20 if i % 2 else 0.80,
            exit_reason="target" if i % 2 else "stop", exit_detail="",
            fees=0.115, identity_provenance=obr.IDENTITY,
            price_provenance=tier) for i in range(MIN_SAMPLE + 4)]

    blended = intraday.summarise(trades(MIXED_SOURCES), config=CFG)
    assert blended.n_trades >= MIN_SAMPLE
    assert blended.published is False
    assert "price tier is 'mixed_sources'" in blended.reason
    assert blended.price_provenance == MIXED_SOURCES

    # The same sample on one source publishes, so the gate is the tier and not
    # an accident of the fixture.
    single = intraday.summarise(trades(RECORDED_DELAYED), config=CFG)
    assert single.published is True
    assert MIXED_SOURCES not in intraday.PUBLISHABLE_PRICE
    assert "modelled" not in intraday.PUBLISHABLE_PRICE
    assert RECORDED_DELAYED in intraday.PUBLISHABLE_PRICE

    # And the divergence note describing the gate must describe the gate that
    # exists. It said "summarise gates ... NOT on price tier" for one commit
    # after the gate went in, which is the same class of defect as the degraded
    # count: a published note asserting behaviour the code had stopped having.
    note = next(d for d in obr.DIVERGENCES if "PUBLISHABLE_PRICE" in d)
    assert "now CLOSED" in note, note
    assert "it is declared rather than discovered later" not in note

    # And the study's own last line is that refusal rather than a sample-floor
    # one, so a reader sees which gate actually bound.
    rows = [_row(true_at=OPEN + dt.timedelta(minutes=m), bid=b, ask=a,
                 source=("cboe_delayed" if m % 2 else "nasdaq_chain"),
                 key=f"snap-{m}")
            for m, b, a in ((0, 0.98, 1.00), (1, 0.99, 1.01),
                            (2, 0.45, 0.49), (3, 0.50, 0.54))]
    _write(tmp_path, rows)
    study = build_study([_trip(entry=1.00, exit_price=0.50, opened_min=0,
                               closed_min=1)],
                        parquet_dir=tmp_path, config=CFG)
    trip, = study.ladder_closed
    assert trip.price_provenance == MIXED_SOURCES
    assert study.ladder_report.published is False
    assert "price tier is 'mixed_sources'" in study.ladder_report.reason
    assert "below the sample floor" not in study.ladder_report.reason, (
        "the price tier is what binds here; a sample-floor reason would "
        "suggest thirty more of these would publish, and they would not")


def test_a_degraded_window_is_never_argued_away_with_a_count_nobody_computed(
        tmp_path):
    """The note said exclusion costs "one window of eleven". The code flagged two.

    Both flagged windows favoured the ladder, carrying +$42.00 of the +$51.00
    headline, so applying CLAUDE.md rule 5 took the paired total to +$9.00 and
    t from 0.45 SE to 0.09 SE -- and the reader was shown the flattering total,
    told the alternative dropped one trip when it dropped two, and never shown
    the alternative at all.

    Two halves, both guarded here: no prose may assert a degraded count (the
    run computes it), and every run must publish the degraded-excluded paired
    total beside the full one.
    """
    # The real disk's shape in miniature: two windows with a recording gap past
    # three cycles carrying +$46.00 and -$4.00, and two clean ones carrying
    # +$14.00 and -$5.00. Flagged total +$42.00 of a +$51.00 headline; excluded,
    # +$9.00. Those are the measured figures from 2026-09-19, to the cent.
    gappy_win = [(0, 0.98, 1.00), (1, 0.99, 1.01), (9, 1.60, 1.64),
                 (10, 1.45, 1.49)]                      # 8-minute gap, target
    gappy_loss = [(0, 0.98, 1.00), (1, 0.99, 1.01), (9, 0.45, 0.49),
                  (10, 0.50, 0.54)]                     # 8-minute gap, stop
    clean = [(0, 0.98, 1.00), (1, 0.99, 1.01), (2, 0.45, 0.49),
             (3, 0.50, 0.54)]                           # 60s cadence, stop
    rows: list[dict] = []
    trips: list[RoundTrip] = []
    for occ, walk, bot_exit in ((OCC, gappy_win, 0.99),
                                (OCC_B, gappy_loss, 0.54),
                                (OCC_C, clean, 0.36),
                                (OCC_D, clean, 0.55)):
        rows += _walk(walk, occ=occ)
        trips.append(_trip(entry=1.00, exit_price=bot_exit, occ=occ,
                           opened_min=0, closed_min=1))
    _write(tmp_path, rows)
    study = build_study(trips, parquet_dir=tmp_path, config=CFG)

    assert len(study.ladder_closed) == 4
    flagged = study.degraded_closed
    assert {t.occ_symbol for t in flagged} == {OCC, OCC_B}, (
        "the two gapped windows are the flagged ones")
    assert study.paired is not None
    assert study.paired.total == pytest.approx(51.0, abs=0.05)

    full, kept = study.paired, study.paired_excluding_degraded
    assert full is not None and kept is not None
    assert full.n == 4 and kept.n == 2, (
        "excluding the degraded windows drops exactly the flagged count, "
        "whatever that count turns out to be")
    carried = sum(t.delta_vs_actual or 0.0 for t in flagged)
    assert kept.total == pytest.approx(full.total - carried)
    assert kept.total == pytest.approx(9.0, abs=0.05)
    # The flagged windows are the flattering ones here, as on the real disk:
    # they carry 82% of the headline and dropping them all but erases it.
    assert carried == pytest.approx(42.0, abs=0.05)
    assert carried > 0 and kept.total < full.total

    # ...and both totals reach the reader, with the share the flagged windows
    # carry computed rather than written down.
    text = study.describe()
    assert "DEGRADED WINDOWS" in text
    assert "excluding DEGRADED windows (CLAUDE.md rule 5)" in text
    assert f"{full.total:+,.2f}" in text and f"{kept.total:+,.2f}" in text
    assert "2 of 4 closed window(s) flagged" in text
    assert f"{carried / full.total:.0%} of it" in text     # "82% of it"
    assert "82% of it" in study.degradation()

    # And no prose anywhere ASSERTS how many windows exclusion costs. That
    # sentence is what was wrong, in both the module docstring and DIVERGENCES.
    # Double-quoted spans are exempt: both places now quote the wrong sentence
    # back, which is evidence of the mistake rather than a repeat of it.
    counted = re.compile(
        r"exclud\w*[^.]{0,40}?\b(one|two|three|four|five|six|seven|eight|nine|"
        r"ten|eleven|twelve)\b[^.]{0,20}?window", re.IGNORECASE)
    prose = "\n".join([obr.__doc__ or "", *obr.DIVERGENCES,
                        obr.RecordedExitStudy.degradation.__doc__ or "",
                        _module_constant_docstrings()])
    hit = counted.search(re.sub(r'"[^"]*"', " ", prose))
    assert hit is None, hit.group(0)     # type: ignore[union-attr]
    # The guard has teeth only if the pattern really catches the sentence.
    assert counted.search("excluding one window of eleven leaves ten")


def _module_constant_docstrings() -> str:
    """Every string literal that documents a module-level constant.

    ``_DEGRADED_CYCLE_MULTIPLE``'s docstring is one of the two places the wrong
    count was written, and a module constant's docstring is not reachable at
    runtime, so it is read out of the source.
    """
    tree = ast.parse(Path(obr.__file__).read_text())
    out: list[str] = []
    previous: ast.stmt | None = None
    for node in tree.body:
        if (isinstance(node, ast.Expr)
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
                and isinstance(previous, ast.Assign | ast.AnnAssign)):
            out.append(node.value.value)
        previous = node
    return "\n".join(out)


def test_the_sample_floor_is_the_repositorys_and_not_a_local_number():
    """Thirty, from one place. A second floor would drift from the first."""
    study_default = obr.RecordedExitStudy.__dataclass_fields__["min_sample"]
    assert study_default.default == MIN_SAMPLE == 30
