"""A post-mortem may use only what was knowable at the fill.

The ledger's own touch matches the NEAREST quote in time, which can be one
stamped after the fill, and it was once a fifteen-minute-delayed quote served as
the state at the fill. A post-mortem that priced a fill with a quote that did not
exist yet, or with a stale one, or with a mix of two providers' books, would
produce legs that add up to the ledger to the cent and mean nothing. These tests
reinstate each of those defects in the pure module and watch the named test fail.

Numbers are real: trade #1 of 28 Sep 2026 (a TSLA put, 09:47 ET, held 120 min).
"""
import dataclasses
import datetime as dt

import pytest

from tbot.learning import postmortem as pm
from tests.postmortem_support import baseline, book_row, run, shifted, when

EXIT_AT = "2026-09-28T15:47:25.074000+00:00"


# ------------------------------------------------------------ after the fill
@pytest.mark.parametrize("stamp", ["snapshot_ts", "quoted_at", "ingest_ts"])
def test_a_snapshot_taken_after_the_fill_priced_the_fill(stamp):
    """Any ONE of the row's three timestamps being later than the fill refuses it."""
    case = baseline()
    case["exit_row"][stamp] = shifted(EXIT_AT, 1.0)

    out = run(case)

    assert out.status == pm.UNAVAILABLE, (
        f"a row whose {stamp} is one second after the fill priced it: {out.status}")
    assert "later than the exit fill" in out.why[0]
    # and nothing was measured: unknown is None, never a number from the future
    assert out.move_usd is None and out.unexplained_usd is None


def test_the_entry_row_is_refused_by_the_same_rule():
    case = baseline()
    case["entry_row"]["quoted_at"] = shifted(case["entry_fill"]["at"], 0.5)

    out = run(case)

    assert out.status == pm.UNAVAILABLE and "entry row is later" in out.why[0]


def test_the_latest_row_at_or_before_the_fill_is_picked_never_a_later_one():
    case = baseline()
    before = book_row(case["exit_row"])
    after_row = dict(case["exit_row"], snapshot_ts=shifted(EXIT_AT, 5.0),
                     quoted_at=shifted(EXIT_AT, 4.0), ingest_ts=shifted(EXIT_AT, 9.0),
                     bid=0.5, ask=0.6, mid=0.55)
    after = book_row(after_row)
    older = book_row(dict(case["exit_row"], snapshot_ts=shifted(EXIT_AT, -200.0),
                          quoted_at=shifted(EXIT_AT, -201.0),
                          ingest_ts=shifted(EXIT_AT, -197.0)))

    picked = pm.pick_snapshot([older, after, before], before.occ_symbol, when(EXIT_AT))

    assert picked is before
    assert pm.pick_snapshot([after], before.occ_symbol, when(EXIT_AT)) is None
    assert pm.pick_snapshot([before], "TSLA261002P00999000", when(EXIT_AT)) is None


def test_a_row_ingested_after_the_fill_was_usable_when_only_its_quote_time_was_checked():
    """`quoted_at` and `snapshot_ts` both precede the fill; only `ingest_ts` is later."""
    row = book_row(dict(baseline()["exit_row"], ingest_ts=shifted(EXIT_AT, 0.001)))
    assert pm.usable_at(row, when(EXIT_AT)) is False
    assert pm.usable_at(dataclasses.replace(row, ingest_ts=None), when(EXIT_AT)) is True


# ------------------------------------------------------------ a stale quote
_SIDES = [("entry_row", "entry_fill"), ("exit_row", "exit_fill")]


def _age(case, row_key, fill_key, gap):
    """Make the quote in ``row_key`` ``gap`` seconds older than its fill."""
    fill_at = case[fill_key]["at"]
    case[row_key]["snapshot_ts"] = shifted(fill_at, -gap)
    case[row_key]["quoted_at"] = shifted(fill_at, -gap)
    case[row_key]["ingest_ts"] = shifted(fill_at, -gap + 1)


@pytest.mark.parametrize("row_key,fill_key", _SIDES)
def test_a_quote_older_than_two_cycles_was_taken_as_the_state_at_the_fill(row_key, fill_key):
    case = baseline()
    _age(case, row_key, fill_key, 200.0)

    out = run(case)

    assert out.status == pm.UNAVAILABLE, f"a 200 s old {row_key} priced its fill"
    assert "over the 120s ceiling" in out.why[0], out.why
    assert out.move_usd is None and out.unexplained_usd is None


@pytest.mark.parametrize("row_key,fill_key", _SIDES)
def test_the_gap_ceiling_is_two_cycles_and_the_boundary_is_inclusive(row_key, fill_key):
    assert pm.DEFAULT_MAX_GAP_S == 120.0
    on_the_line, over = baseline(), baseline()
    _age(on_the_line, row_key, fill_key, 120.0)
    _age(over, row_key, fill_key, 120.5)

    assert run(on_the_line).status != pm.UNAVAILABLE
    assert run(over).status == pm.UNAVAILABLE


def test_the_caller_can_tighten_the_ceiling():
    """The writer passes TOUCH_GAP_CYCLES x the live cadence, not a typed 120."""
    case = baseline()      # gaps are 14.2 s and 11.2 s
    assert run(case, max_gap_s=15.0).status == pm.COMPLETE
    assert run(case, max_gap_s=12.0).status == pm.UNAVAILABLE


# ------------------------------------------------------------ blended sources
def test_a_book_from_another_source_was_blended_into_one_trade():
    case = baseline()
    case["exit_row"]["source"] = "cboe_delayed"

    out = run(case)

    assert out.status == pm.UNAVAILABLE
    assert "never blended" in out.why[0]
    assert out.move_usd is None


# ------------------------------------------------------------ naive timestamps
def test_a_naive_timestamp_was_read_as_utc():
    case = baseline()
    case["entry_fill"]["at"] = "2026-09-28T09:47:06.578000"          # Eastern wall clock, no offset

    with pytest.raises(ValueError, match="naive datetime"):
        run(case)


@pytest.mark.parametrize("where", ["snapshot_ts", "quoted_at", "ingest_ts"])
def test_a_naive_book_timestamp_was_read_as_utc(where):
    case = baseline()
    case["exit_row"][where] = "2026-09-28T15:47:00"
    row = book_row(case["exit_row"])

    with pytest.raises(ValueError, match="naive datetime"):
        pm.usable_at(row, when(EXIT_AT))
    with pytest.raises(ValueError, match="naive datetime"):
        pm.pick_snapshot([row], row.occ_symbol, when(EXIT_AT))


def test_a_naive_fill_instant_in_the_selection_is_an_error_too():
    row = book_row(baseline()["exit_row"])
    with pytest.raises(ValueError, match="naive datetime"):
        pm.pick_snapshot([row], row.occ_symbol, dt.datetime(2026, 9, 28, 11, 47, 25))
