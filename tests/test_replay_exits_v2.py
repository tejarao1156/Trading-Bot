"""G-R: the pre-registered exits-v2 arms replay.

Every test here is named after the mistake it exists to stop, and each was
proved by reinstating that mistake and watching the named test fail. Only
fixtures are used -- the live option-book parquet is read read-only by
``scripts/replay_exits_v2.py`` at run time, never by a test here (per the
computed task's own instruction).
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from tbot.research.intraday_exit_replay import summarise
from tbot.research.option_book_replay import (
    BookQuote,
    BookSnapshot,
    RecordedExitStudy,
    dominant_session_source,
    minute_closes_from_spot,
    single_source_snapshots,
)
from tbot.storage.option_book import DIR_NAME, SCHEMA
from tbot.storage.roundtrips import RoundTrip

UTC = dt.UTC
_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "replay_exits_v2.py"


def _load_script():
    """``scripts/replay_exits_v2.py`` as a module, the same pattern
    ``test_intraday_exit_replay.py`` uses for ``replay_exit_edge.py``.
    Registered in ``sys.modules`` first -- ``@dataclass`` on a module loaded
    only via ``module_from_spec`` cannot resolve its own module by name
    otherwise.
    """
    spec = importlib.util.spec_from_file_location("replay_exits_v2", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["replay_exits_v2"] = mod
    spec.loader.exec_module(mod)
    return mod


def _quote(occ: str = "TSLA260925C00380000", spot: float | None = 380.0
           ) -> BookQuote:
    return BookQuote(
        occ_symbol=occ, snapshot_key="k", taken_at=dt.datetime(2026, 9, 21,
                                                               14, 30,
                                                               tzinfo=UTC),
        source="cboe_delayed", expiry=dt.date(2026, 9, 25), right="C",
        strike=380.0, bid=2.00, ask=2.10, bid_size=None, ask_size=None,
        recorded_mid=2.05, spot=spot)


def _snap(minute: int, source: str, *, key: str | None = None) -> BookSnapshot:
    at = dt.datetime(2026, 9, 21, 14, 30, tzinfo=UTC) + dt.timedelta(
        minutes=minute)
    return BookSnapshot(taken_at=at, snapshot_key=key or f"k{minute}",
                        source=source, session_date=dt.date(2026, 9, 21),
                        quotes={"TSLA260925C00380000": _quote()})


# ------------------------------------------------- one chain source per session
def test_the_replay_blended_two_chain_sources_in_one_session():
    """A session's cycles alternate providers (``MIXED_SOURCES``), and an
    arms replay that reads every snapshot in a session regardless of source
    is blending two feeds inside one measurement -- exactly what CLAUDE.md
    section 2 forbids and what
    docs/audit/DESIGN-exits-v2.md section 5 requires be resolved by dropping
    the loser, never by averaging or interleaving the two.
    """
    session = [
        _snap(0, "nasdaq_chain"), _snap(1, "nasdaq_chain"),
        _snap(2, "nasdaq_chain"), _snap(3, "cboe_delayed"),
        _snap(4, "nasdaq_chain"),
    ]
    winner, kept = single_source_snapshots(session)
    assert winner == "nasdaq_chain"
    assert len(kept) == 4
    assert {s.source for s in kept} == {"nasdaq_chain"}, (
        "the filtered session still carries a snapshot from the source that "
        "lost the session -- two chain sources blended into one measurement")


def test_dominant_session_source_breaks_a_tie_deterministically():
    """A 2-2 split has no real winner; the choice must still be a pure
    function of the rows, not of iteration order, or two runs over the same
    disk could disagree about which source 'won'.
    """
    a = [_snap(0, "cboe_delayed"), _snap(1, "nasdaq_chain")]
    b = [_snap(1, "nasdaq_chain"), _snap(0, "cboe_delayed")]
    assert dominant_session_source(a) == dominant_session_source(b)


def test_dominant_session_source_of_an_empty_session_is_a_gap_not_a_choice():
    """DESIGN-exits-v2.md section 5: '09-23 has no partition; record it as a
    gap.' An empty session must never resolve to some default source.
    """
    assert dominant_session_source([]) is None
    winner, kept = single_source_snapshots([])
    assert winner is None and kept == []


# --------------------------------------------------- missing minute, never filled forward
def test_the_replay_filled_a_missing_minute_forward():
    """DESIGN-exits-v2.md section 5: 'A minute with no reading within 90s is
    a missing bar, never filled forward.' A gap must be ABSENT from the
    result, never a repeat of the last close -- a repeated close reads to a
    trend rule as 'the price held here', when the truth is 'nothing was
    recorded here'.
    """
    base = dt.datetime(2026, 9, 21, 14, 30, tzinfo=UTC)
    readings = [
        (base, 380.0),
        (base + dt.timedelta(seconds=58), 380.5),      # minute 0 close
        (base + dt.timedelta(minutes=1, seconds=2), 381.0),  # minute 1 close
        # minute 2: nothing within 90s of its own close (base+3:00) -- a real
        # gap, e.g. a recorder outage.
        (base + dt.timedelta(minutes=4, seconds=1), 382.0),  # minute 4 close
    ]
    closes = minute_closes_from_spot(readings)
    minutes = [m for m, _ in closes]
    assert base + dt.timedelta(minutes=2) not in minutes, (
        "a minute with no recorded reading was filled forward into the bar "
        "series")
    assert base + dt.timedelta(minutes=3) not in minutes
    # The minutes that DO have a reading are still there, and the gap did not
    # eat them either.
    assert base in minutes and base + dt.timedelta(minutes=1) in minutes
    assert base + dt.timedelta(minutes=4) in minutes
    # Nothing invented a close for the gap out of the surrounding prices.
    assert [px for _, px in closes] == [380.5, 381.0, 382.0]


def test_minute_closes_from_spot_drops_an_absent_reading_rather_than_zeroing_it():
    """Unknown is not zero (CLAUDE.md section 2): a ``None`` spot reading
    must not become a $0.00 bar close.
    """
    base = dt.datetime(2026, 9, 21, 14, 30, tzinfo=UTC)
    closes = minute_closes_from_spot([(base, None), (base, float("nan"))])
    assert closes == []


# ---------------------------------------------------- the relabel, docs/audit/BEFORE-AFTER-REPLAY.md
def test_the_optimistic_replay_was_read_as_a_finding():
    """docs/audit/BEFORE-AFTER-REPLAY.md independent review #2: the existing
    ``replay_recorded_book_exits`` output fills at the bid with no size cap
    and carries a roughly 900s information advantage over the live bot, and
    an earlier draft of this tool's output said none of that where a reader
    would see it before the number. The published output must say, before
    anything else, that it is a PIPELINE CHECK and never a finding -- on
    every run, not only the INSUFFICIENT one, because the bias is present
    whether or not the sample floor is cleared.
    """
    study = RecordedExitStudy(trips=(), book_dates=(),
                              ladder_report=summarise([]),
                              ladder_stats=None,
                              ladder_stats_reason="no trips",
                              actual_by_venue=())
    header = study.header()
    assert "PIPELINE CHECK" in header and "NOT A FINDING" in header, (
        "the study's own output never told a reader this run is a pipeline "
        "check, not a finding")
    assert header.index("PIPELINE CHECK") < header.index(
        f"{len(study.trips)} ledger round trips"), (
        "the pipeline-check notice must be the FIRST thing printed, not "
        "buried after the numbers a reader would read first")
    # It is not only on the header: describe() (the full, non-brief report)
    # carries it too, because header() is always its first block.
    full = study.describe()
    assert full.startswith("PIPELINE CHECK")


# ---------------------------------------------- G-R review fix: `_load_session`
# The clock defect option_book_replay.py's own module docstring spends its
# opening section on: `snapshot_ts` (a row's raw capture stamp, `taken_at`)
# is fifteen minutes behind `effective_at` (`ingest_ts - data_age_s`, the
# instant the quote was TRUE) on `cboe_delayed`. `_load_session` builds the
# underlying 1-minute bars that feed TR-DON and the trail's sigma_1m, and
# must place each spot reading on the same clock `observations_for` places
# the option quotes on -- never on the snapshot's own capture time.
SESSION = dt.date(2026, 9, 21)                              # a real Monday
OPEN = dt.datetime(2026, 9, 21, 13, 30, tzinfo=UTC)          # 9:30 ET
OCC = "TSLA260925C00380000"
EXPIRY = dt.date(2026, 9, 25)
DELAY = 900.0
"""The Cboe delay F1/F7 measure: a snapshot's capture stamp lands this many
seconds after the quote inside it was true."""


def _book_row(*, true_at: dt.datetime, spot: float | None, bid: float = 2.00,
              ask: float = 2.10, occ: str = OCC, source: str = "cboe_delayed",
              age_s: float | None = DELAY, ingest_ts: object = "_default",
              key: str | None = None) -> dict:
    """One recorded row, stamped the way the writer stamps one.

    ``true_at`` is when the quote was true; ``snapshot_ts`` (the capture
    stamp) is ``true_at + age_s``. ``ingest_ts`` defaults to the capture
    stamp too (this machine received the row when it was captured), which is
    what makes ``effective_at = ingest_ts - data_age_s`` land back on
    ``true_at`` -- pass ``ingest_ts=None`` to make the row undateable.
    """
    taken = true_at + dt.timedelta(seconds=age_s if age_s is not None else 0.0)
    ingest = taken if ingest_ts == "_default" else ingest_ts
    mid = None if bid is None or ask is None or ask < bid else (bid + ask) / 2.0
    return {
        "snapshot_key": key or f"{source}~{taken.isoformat()}",
        "occ_symbol": occ, "root": "TSLA", "right": occ[-9:-8],
        "strike": float(occ[-8:]) / 1000.0, "expiry": EXPIRY, "dte": 3,
        "bid": bid, "ask": ask, "bid_size": None, "ask_size": None,
        "mid": mid, "last": None, "last_trade_at": None,
        "volume": None, "volume_known": False,
        "open_interest": None, "open_interest_known": False,
        "iv": 0.4, "iv_known": True, "delta": 0.3, "gamma": 0.01,
        "theta": -0.1, "vega": 0.0, "vega_known": False,
        "snapshot_ts": taken, "ingest_ts": ingest, "market_date": SESSION,
        "source": source, "spot": spot, "underlying_last": spot,
        "underlying_realtime": False,
        "data_age_s": age_s, "age_is_measured": False,
        "assumed_delay_s": DELAY, "publisher_stamped": False,
        "greeks_source": "solved", "greeks_solved_at": true_at,
        "solved_rate": 0.04, "solved_rate_source": "treasury",
        "quoted_at": None, "quote_age_s": None,
        "field_sources": None, "recorded_at": taken,
        "fetched_at": None, "carried": None,
        "session_phase": None, "book_scope": None,
        "delta_known": None, "gamma_known": None, "theta_known": None,
    }


def _write_book(tmp_path: Path, rows: list[dict], *, day: dt.date = SESSION,
                name: str = "book-0001-aaaa.parquet") -> Path:
    directory = tmp_path / DIR_NAME / f"date={day.isoformat()}"
    directory.mkdir(parents=True, exist_ok=True)
    trimmed = [{f.name: r[f.name] for f in SCHEMA} for r in rows]
    pq.write_table(pa.Table.from_pylist(trimmed, schema=SCHEMA),
                   directory / name)
    return tmp_path


def test_the_replay_priced_the_underlying_bars_on_the_capture_clock_not_the_true_one(
        tmp_path):
    """``_load_session`` must build its underlying 1-minute bars from each
    quote's own ``effective_at`` (``ingest_ts - data_age_s``), never from the
    snapshot's raw capture stamp (``taken_at`` / ``snapshot_ts``) -- exactly
    the lookahead option_book_replay.py's own module docstring says
    manufactured a $37 edge the first time this module made the mistake.

    One row, true at the session open, captured (and recorded) 900s later --
    the measured Cboe delay (F1/F7). On the correct clock the resulting bar
    sits at the session open; on the broken (capture) clock it would sit a
    full 15 minutes later, in a different 1-minute bucket entirely.
    """
    row = _book_row(true_at=OPEN, spot=380.0)
    _write_book(tmp_path, [row])
    mod = _load_script()

    book = mod._load_session(tmp_path, SESSION, [OCC])

    assert book.underlying_closes == ((OPEN, 380.0),), (
        f"the underlying bar was not placed at the quote's own effective_at "
        f"({OPEN}); got {book.underlying_closes}")
    capture_time = OPEN + dt.timedelta(seconds=DELAY)
    assert capture_time.replace(second=0, microsecond=0) not in \
        {m for m, _ in book.underlying_closes}, (
        "the underlying bar was placed on the snapshot's capture clock "
        "(taken_at / snapshot_ts), 900s after the quote was actually true")
    assert book.undateable_spot_readings == 0


def test_an_undateable_spot_reading_was_dropped_not_placed_on_the_capture_clock(
        tmp_path):
    """A row with no ``ingest_ts`` cannot say when its quote was true
    (``effective_at`` is ``None``). Unknown is not zero (CLAUDE.md section
    2): it must be dropped and counted, never silently placed at the
    snapshot's own capture time as a fallback.
    """
    row = _book_row(true_at=OPEN, spot=380.0, ingest_ts=None)
    _write_book(tmp_path, [row])
    mod = _load_script()

    book = mod._load_session(tmp_path, SESSION, [OCC])

    assert book.underlying_closes == ()
    assert book.undateable_spot_readings == 1


# -------------------------------------------------------- G-R review fix: B0r
def _b0r_snap(at: dt.datetime, *, bid: float | None, ask: float | None,
             occ: str = OCC, key: str | None = None) -> BookSnapshot:
    mid = None if bid is None or ask is None or ask < bid else (bid + ask) / 2.0
    quote = BookQuote(
        occ_symbol=occ, snapshot_key=key or f"k-{at.isoformat()}",
        taken_at=at, source="cboe_delayed", expiry=EXPIRY, right="C",
        strike=380.0, bid=bid, ask=ask, bid_size=None, ask_size=None,
        recorded_mid=mid, theta=-0.1, delta=0.3, spot=380.0,
        data_age_s=0.0, ingest_ts=at)
    return BookSnapshot(taken_at=at, snapshot_key=quote.snapshot_key,
                        source="cboe_delayed", session_date=SESSION,
                        quotes={occ: quote})


def _b0r_session(snaps: list[BookSnapshot]) -> object:
    mod = _load_script()
    return mod.SessionBook(day=SESSION, source="cboe_delayed",
                           snapshots=tuple(snaps),
                           underlying_closes=(), dropped_rows=0)


def _b0r_trip(entry: float = 2.00, opened_min: int = 0) -> RoundTrip:
    return RoundTrip(
        occ_symbol=OCC, quantity=1, entry_price=entry, exit_price=entry,
        entry_fees=0.06, exit_fees=0.06,
        opened_at=OPEN + dt.timedelta(minutes=opened_min),
        closed_at=OPEN + dt.timedelta(minutes=opened_min + 30),
        why_bought={}, why_sold={"reason": "stop", "detail": "d"},
        entry_venue="webull", exit_venue="webull")


def test_b0r_closed_a_trip_through_target_when_the_old_ratchet_never_fired():
    """The old ratchet baseline must close a trip through the SAME terminal
    exits (TARGET, STOP, SESSION_END, EXPIRY) every ``ExitLadder``-driven arm
    gets, not only through its own ratchet breach -- otherwise a trip the
    ratchet never touches silently drops out of B0r's sample while every
    other arm (B0, V1(k), TR-DON) reliably closes it, manufacturing a
    non-comparable, artificially bad "existing system" baseline (the review
    finding this test is named after: B0r showed n=7 against n=21 for every
    other arm on the SAME 21 real round trips).

    The mark rises straight to +50% (the TARGET level) while the old ratchet
    (0.5 * running high) sits far below the bid the whole way -- so TARGET,
    not the ratchet, must be what closes this trip.
    """
    mod = _load_script()
    trip = _b0r_trip(entry=2.00)
    snaps = [
        _b0r_snap(OPEN + dt.timedelta(minutes=1), bid=2.95, ask=3.05),
        _b0r_snap(OPEN + dt.timedelta(minutes=2), bid=3.10, ask=3.20),
    ]
    session = _b0r_session(snaps)

    net, reason = mod._b0r_net(trip, session)

    assert reason == "target", (
        f"expected the old-ratchet baseline to close via TARGET like every "
        f"other arm would on this trip; got reason={reason!r}, net={net!r}")
    assert net is not None, (
        "a trip that never breached the old ratchet was dropped from B0r's "
        "sample instead of being closed the way every other arm closes it "
        "-- the sample-comparability defect this test is named after")
    # Decide-here, fill-next: TARGET was reached on minute 1 (mark $3.00,
    # exactly +50%), and the fill must be minute 2's bid, never minute 1's.
    fees_buy, fees_sell = mod._fees(trip, 3.10)
    expected = (3.10 - 2.00) * 100.0 * trip.quantity - fees_buy - fees_sell
    assert net == expected


def test_b0r_ratchet_fired_and_filled_on_the_next_observation_not_the_same_one():
    """When the old ratchet itself is what breaches, the fill must still be
    decide-here, fill-next (CLAUDE.md section 5's "same-bar fills invent an
    edge"), and the reported reason must be the old ratchet's own label
    (``b0r_ratchet``), not ``should_exit``'s generic ``trail`` label, which
    would be indistinguishable in the report from a genuine v2 V1(k) trail
    exit.
    """
    mod = _load_script()
    trip = _b0r_trip(entry=2.00)
    snaps = [
        # Running high reaches $2.65 -> old ratchet stop = 0.5*2.65 = $1.325.
        _b0r_snap(OPEN + dt.timedelta(minutes=1), bid=2.60, ask=2.70),
        # Bid falls to $1.30, at/below the ratchet stop; TARGET and the base
        # STOP (0.5*entry=$1.00) both stay clear of this level.
        _b0r_snap(OPEN + dt.timedelta(minutes=2), bid=1.30, ask=1.32),
        # The fill bar.
        _b0r_snap(OPEN + dt.timedelta(minutes=3), bid=1.28, ask=1.30),
    ]
    session = _b0r_session(snaps)

    net, reason = mod._b0r_net(trip, session)

    assert reason == "b0r_ratchet", (
        f"the old ratchet's own fill must be labelled b0r_ratchet, not "
        f"should_exit's generic reason; got {reason!r}")
    fees_buy, fees_sell = mod._fees(trip, 1.28)
    expected = (1.28 - 2.00) * 100.0 * trip.quantity - fees_buy - fees_sell
    assert net == expected, (
        "the ratchet's fill was not decide-here, fill-next: the DECIDING "
        "bar's own bid (1.30) was used instead of the NEXT observation's "
        "(1.28)")
