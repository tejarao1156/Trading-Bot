"""The adapters of the rule loop: a recorded row as the quote object the live pickers read.

LEARNING-LOOP T1.3 (17 Nov 2026), registers R3a-F9 and R3a-F14. Every test is named after the
mistake it guards, and each was run against the reinstated mistake before it was committed.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import replace
from pathlib import Path

import pytest

from tbot.compute.contract_selection import book_captured_at, book_refusal
from tbot.config import DEFAULTS
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.market_calendar import ET
from tbot.paper_trading.compute.long_term import pick_contract, profile_from_config
from tbot.shadow_learning.compute.opening_drive import DriveReading
from tbot.shadow_learning.rules import adapters
from tests._rule_replay_support import book_quote, book_snapshot

AT = dt.datetime(2026, 11, 16, 15, 0, tzinfo=dt.UTC)             # 10:00 Eastern
EXPIRY = dt.date(2026, 12, 18)


def _adapt(**over) -> OptionQuote:
    return adapters.option_quote_from_book(book_quote(at=AT, expiry=EXPIRY, **over))


def test_a_recorded_open_interest_was_dropped_so_the_long_term_picker_refused_every_row():
    quote = _adapt(open_interest=2500.0, open_interest_known=True)
    assert quote.open_interest == 2500.0 and quote.open_interest_known is True
    config = dict(DEFAULTS)
    picked = pick_contract([quote], "up", asof=dt.date(2026, 11, 16), config=config,
                           profile=profile_from_config(config))
    assert picked is not None and picked.occ_symbol == quote.occ_symbol


def test_an_unknown_open_interest_was_read_as_a_measurement_that_passed_the_floor():
    for missing in (None,):
        quote = _adapt(open_interest=missing, open_interest_known=None)
        assert quote.open_interest_known is False
        assert quote.open_interest == 0.0          # the recorder's own absent-data placeholder
    # a stored number beside a False flag stays beside it; the flag says it is no measurement
    quote = _adapt(open_interest=900.0, open_interest_known=False)
    assert quote.open_interest_known is False
    config = dict(DEFAULTS)
    assert pick_contract([quote], "up", asof=dt.date(2026, 11, 16), config=config,
                         profile=profile_from_config(config)) is None


def test_an_unsolved_volatility_became_a_confident_zero():
    quote = _adapt(iv=None, iv_known=None)
    assert quote.iv_known is False
    assert math.isnan(quote.iv)                    # NaN refuses every comparison; 0.0 would pass
    solved = _adapt(iv=0.55, iv_known=True)
    assert solved.iv == 0.55 and solved.iv_known is True


def test_a_zero_iv_beside_a_false_flag_was_passed_on_as_a_measurement():
    quote = _adapt(iv=0.0, iv_known=False)
    assert quote.iv_known is False


def test_an_unknown_delta_became_a_confident_zero_inside_the_picker_band():
    quote = _adapt(delta=None)
    assert math.isnan(quote.delta)
    config = dict(DEFAULTS)
    assert pick_contract([quote], "up", asof=dt.date(2026, 11, 16), config=config,
                         profile=profile_from_config(config)) is None


def test_an_unknown_vega_was_passed_on_as_a_published_number():
    quote = _adapt(vega=None, vega_known=None)
    assert quote.vega_known is False and math.isnan(quote.vega)
    published = _adapt(vega=0.2, vega_known=True)
    assert published.vega_known is True and published.vega == 0.2


def test_a_one_sided_row_got_a_mid_it_never_had():
    quote = _adapt(bid=None, ask=1.0)
    assert math.isnan(quote.bid)
    assert quote.mid is None


def test_a_missing_displayed_size_became_a_size_of_zero():
    quote = _adapt(bid_size=None, ask_size=None)
    assert quote.bid_size is None and quote.ask_size is None
    assert quote.sizes_known is False


def test_the_venues_own_quote_stamp_was_replaced_by_the_cycles_clock():
    stamp = AT - dt.timedelta(seconds=40)
    quote = _adapt(quoted_at=stamp)
    assert quote.quoted_at == stamp
    assert quote.has_vendor_stamp is True


def test_a_row_the_vendor_did_not_stamp_was_given_a_stamp_from_the_snapshots_clock():
    bq = replace(book_quote(at=AT, expiry=EXPIRY), quoted_at=None)
    quote = adapters.option_quote_from_book(bq)
    assert quote.quoted_at is None and quote.has_vendor_stamp is False


def test_an_unknown_quote_age_was_read_as_fresh():
    assert adapters.quote_age_s_of(book_quote(at=AT, expiry=EXPIRY, quote_age_s=None)) is None
    assert adapters.quote_age_s_of(book_quote(at=AT, expiry=EXPIRY, quote_age_s=12.5)) == 12.5
    assert adapters.quote_age_s_of(book_quote(at=AT, expiry=EXPIRY, quote_age_s=0.0)) == 0.0


def test_a_negative_or_nonfinite_quote_age_was_passed_on():
    for bad in (-1.0, float("nan"), float("inf")):
        assert adapters.quote_age_s_of(
            book_quote(at=AT, expiry=EXPIRY, quote_age_s=bad)) is None


def test_the_root_was_guessed_instead_of_read_from_the_symbol():
    quote = _adapt(strike=395.0, right="P")
    assert quote.root == "TSLA" and quote.right == "P" and quote.strike == 395.0
    assert quote.expiry == EXPIRY


# --------------------------------------------------------------- the snapshot builder
def _snapshot(*, spot: float | None = 380.0, **over):
    quotes = [book_quote(at=AT, expiry=EXPIRY, right="C", strike=395.0, spot=spot, **over),
              book_quote(at=AT, expiry=EXPIRY, right="P", strike=365.0, spot=spot, **over)]
    return book_snapshot(AT, quotes)


def test_a_snapshot_lost_the_publishers_stamp_so_the_book_looked_assumed():
    snap = adapters.chain_snapshot_from_book(_snapshot(publisher_stamped=True))
    assert isinstance(snap, ChainSnapshot)
    assert snap.publisher_stamped is True and snap.age_is_measured is True
    unstamped = adapters.chain_snapshot_from_book(_snapshot(publisher_stamped=None))
    assert unstamped.publisher_stamped is False


def test_a_book_with_one_unstamped_row_was_called_publisher_stamped():
    stamped = book_quote(at=AT, expiry=EXPIRY, strike=395.0, publisher_stamped=True)
    unstamped = book_quote(at=AT, expiry=EXPIRY, strike=365.0, right="P",
                           publisher_stamped=False)
    snap = adapters.chain_snapshot_from_book(book_snapshot(AT, [stamped, unstamped]))
    assert snap.publisher_stamped is False


def test_the_snapshot_ingest_time_was_the_capture_time():
    snap = adapters.chain_snapshot_from_book(_snapshot())
    assert snap.snapshot_ts == AT
    assert snap.ingest_ts == AT + dt.timedelta(seconds=3)


def test_a_snapshot_without_any_ingest_time_was_given_one():
    quote = replace(book_quote(at=AT, expiry=EXPIRY), ingest_ts=None)
    with pytest.raises(ValueError, match="ingest"):
        adapters.chain_snapshot_from_book(book_snapshot(AT, [quote]))


def test_an_unknown_spot_became_a_spot_of_zero():
    snap = adapters.chain_snapshot_from_book(_snapshot(spot=None))
    assert math.isnan(snap.spot)
    assert adapters.chain_snapshot_from_book(_snapshot(spot=381.5)).spot == 381.5


def test_the_picker_book_check_refused_a_book_the_replay_built_from_todays_rows():
    # 10:00 Eastern on 16 Nov: after the open, so the live "today's book" check admits it.
    snap = adapters.chain_snapshot_from_book(_snapshot())
    assert book_captured_at(snap) is not None
    reading = DriveReading(at=AT.astimezone(ET), fires=True, in_window=True, direction="up",
                           move=None, session_open=None, last=380.0, why="test")
    assert book_refusal(snap, reading) is None


def test_the_nasdaq_and_cboe_tiers_were_replayed_as_the_judging_book():
    for foreign in ("nasdaq_chain", "cboe_delayed"):
        quote = book_quote(at=AT, expiry=EXPIRY, source=foreign)
        with pytest.raises(adapters.ForeignTier, match=f"{foreign}.*excluded by name"):
            adapters.chain_snapshot_from_book(book_snapshot(AT, [quote], source=foreign))
    quote = book_quote(at=AT, expiry=EXPIRY, source="webull_chain")
    assert adapters.chain_snapshot_from_book(book_snapshot(AT, [quote])).source == "webull_chain"


def test_a_tier_nobody_named_was_accepted_because_it_was_not_on_the_excluded_list():
    quote = book_quote(at=AT, expiry=EXPIRY, source="some_new_feed")
    with pytest.raises(adapters.ForeignTier, match="some_new_feed"):
        adapters.chain_snapshot_from_book(book_snapshot(AT, [quote], source="some_new_feed"))


def test_an_empty_snapshot_was_turned_into_an_empty_chain():
    with pytest.raises(ValueError, match="no rows"):
        adapters.chain_snapshot_from_book(book_snapshot(AT, []))


def test_the_adapters_called_the_neighbour_aged_quote_age_for():
    """Guard tests/test_an_exit_was_aged_over_the_neighbours_of_an_unstamped_row.py fails a
    new ``quote_age_for`` call that nobody classified. The adapters never call it: the age of
    a recorded row is the row's own ``quote_age_s``."""
    text = Path(adapters.__file__).read_text(encoding="utf-8")
    assert "quote_age_for(" not in text
