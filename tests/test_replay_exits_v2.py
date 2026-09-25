"""G-R: the pre-registered exits-v2 arms replay.

Every test here is named after the mistake it exists to stop, and each was
proved by reinstating that mistake and watching the named test fail. Only
fixtures are used -- the live option-book parquet is read read-only by
``scripts/replay_exits_v2.py`` at run time, never by a test here (per the
computed task's own instruction).
"""

from __future__ import annotations

import datetime as dt

from tbot.research.intraday_exit_replay import summarise
from tbot.research.option_book_replay import (
    BookQuote,
    BookSnapshot,
    RecordedExitStudy,
    dominant_session_source,
    minute_closes_from_spot,
    single_source_snapshots,
)

UTC = dt.UTC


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
