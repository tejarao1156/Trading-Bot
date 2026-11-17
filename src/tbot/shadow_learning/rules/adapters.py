"""A recorded row as the quote object the live pickers read (LEARNING-LOOP T1.3, 17 Nov 2026).

The live pickers (``long_term.pick_contract``, ``contract_selection.select_contract``) read an
:class:`~tbot.data.chain.OptionQuote` and a :class:`~tbot.data.chain.ChainSnapshot`. The
recorded option book hands the replay a ``BookQuote`` and a ``BookSnapshot``. This module is
the one door between the two, and it follows the rule the recorder itself follows: **unknown
is not zero**.

* A number the row does not carry is NaN on the ``OptionQuote`` (every comparison against NaN is
  False, so a rule that reads it refuses; a 0.0 would pass ``delta <= hi`` and ``iv > floor``).
  This is what ``intraday_exit_replay._recorded_quote`` does for a recorded minute.
* A number with a flag keeps its flag. ``open_interest`` travels with ``open_interest_known``,
  ``iv`` with ``iv_known``, ``vega`` with ``vega_known``; a flag the row does not state is
  False. A stored 0.0 beside a False flag is the recorder's absent-data placeholder and is passed
  on as it is: the flag is what says it is no measurement. Guards:
  ``tests/test_iv_known_was_written_by_five_and_read_by_nobody.py`` and
  ``tests/test_an_unknown_greek_is_not_a_confident_zero.py``.
* **A quote's age is the row's own ``quote_age_s``** (:func:`quote_age_s_of`), or ``None``. This
  module never calls ``ChainSnapshot.quote_age_for``: that method ages an unstamped row over its
  neighbours, which is a different claim
  (``tests/test_an_exit_was_aged_over_the_neighbours_of_an_unstamped_row.py``).

**One tier only.** The judging tier is the bot's own recorded Webull book, ``webull_chain``. The
``nasdaq_chain`` and ``cboe_delayed`` rows (16-25 Sep 2026, age assumed and not measured) are
refused by name, and so is a tier nobody has named: a new feed is not the judging tier because
it is missing from a list of bad ones (CLAUDE.md section 2, "never mix sources").
"""
from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from typing import TYPE_CHECKING

from tbot.data.chain import ChainSnapshot, OptionQuote, parse_occ_symbol

if TYPE_CHECKING:                                    # the types only; no runtime import
    from tbot.research.option_book_replay import BookQuote, BookSnapshot

__all__ = [
    "EXCLUDED_TIERS", "JUDGING_TIER", "ForeignTier", "chain_snapshot_from_book",
    "option_quote_from_book", "quote_age_s_of",
]

JUDGING_TIER = "webull_chain"
"""The one source a result may be judged on."""

EXCLUDED_TIERS = ("nasdaq_chain", "cboe_delayed")
"""Tiers refused by name, with the reason in :class:`ForeignTier`'s message."""

_ABSENT = float("nan")
_NO_OPEN_INTEREST = 0.0
"""The same absent-data zero ``OptionQuote`` carries when a source publishes none; it always
travels with ``open_interest_known=False``."""


class ForeignTier(ValueError):
    """The snapshot is not from the judging tier."""


def _number(value: float | None) -> float:
    return _ABSENT if value is None else float(value)


def _flag(value: bool | None) -> bool:
    return value is True


def quote_age_s_of(quote: BookQuote) -> float | None:
    """The row's own quote age in seconds, or ``None``.

    ``None`` is "the row does not say", never 0.0: a quote nobody measured is not a quote that
    is zero seconds old. A negative or non-finite age is no age.
    """
    age = quote.quote_age_s
    if age is None or isinstance(age, bool) or not math.isfinite(age) or age < 0.0:
        return None
    return float(age)


def _field_sources(text: str | None) -> tuple[tuple[str, str], ...]:
    if not text:
        return ()
    pairs = []
    for part in text.split(";"):
        name, _, source = part.partition("=")
        if name and source:
            pairs.append((name, source))
    return tuple(sorted(pairs))


def option_quote_from_book(quote: BookQuote) -> OptionQuote:
    """One recorded row as an ``OptionQuote``. Nothing is invented where the row is silent."""
    root, _expiry, _right, _strike = parse_occ_symbol(quote.occ_symbol)
    open_interest_known = _flag(quote.open_interest_known)
    return OptionQuote(
        occ_symbol=quote.occ_symbol, root=root, expiry=quote.expiry, right=quote.right,
        strike=quote.strike,
        bid=_number(quote.bid), ask=_number(quote.ask),
        bid_size=quote.bid_size, ask_size=quote.ask_size,
        last=_ABSENT, volume=_ABSENT,
        open_interest=(_NO_OPEN_INTEREST if quote.open_interest is None
                       else float(quote.open_interest)),
        iv=_number(quote.iv), delta=_number(quote.delta), gamma=_number(quote.gamma),
        theta=_number(quote.theta), vega=_number(quote.vega),
        volume_known=False, open_interest_known=open_interest_known,
        iv_known=_flag(quote.iv_known), vega_known=_flag(quote.vega_known),
        quoted_at=quote.quoted_at, field_sources=_field_sources(quote.field_sources))


def chain_snapshot_from_book(snapshot: BookSnapshot) -> ChainSnapshot:
    """One recorded snapshot as a ``ChainSnapshot`` for the live pickers' own book checks.

    ``snapshot_ts`` is the snapshot's capture stamp and ``ingest_ts`` the latest ingest stamp of
    its rows. ``publisher_stamped`` is True only when **every** row says so: one row that cannot
    show its stamp makes the book an assumed one (the conservative reading). The recorder keeps
    no ``age_basis``, so it is left unset, which is the reading that applies the 900 second
    floor to a book that is not publisher stamped. The spot is the median of the rows' own
    finite spots, or NaN: an unknown spot is not a spot of zero.
    """
    if snapshot.source in EXCLUDED_TIERS:
        raise ForeignTier(
            f"{snapshot.source} rows (16-25 Sep 2026, age assumed and not measured) are "
            f"excluded by name: only {JUDGING_TIER} is the judging tier")
    if snapshot.source != JUDGING_TIER:
        raise ForeignTier(
            f"{snapshot.source!r} is not the judging tier {JUDGING_TIER!r}; a tier nobody has "
            "named is not judged on")
    rows: Sequence[BookQuote] = list(snapshot.quotes.values())
    if not rows:
        raise ValueError(f"snapshot {snapshot.snapshot_key} has no rows: an empty chain is not "
                         "a snapshot")
    stamps = [q.ingest_ts for q in rows if q.ingest_ts is not None]
    if not stamps:
        raise ValueError(f"no row of snapshot {snapshot.snapshot_key} carries an ingest time; "
                         "it cannot be placed on a clock")
    spots = [q.spot for q in rows if q.spot is not None and math.isfinite(q.spot)]
    delays = [q.assumed_delay_s for q in rows if q.assumed_delay_s is not None]
    realtime = [q.underlying_realtime for q in rows if q.underlying_realtime is not None]
    greeks = [q.greeks_source for q in rows if q.greeks_source]
    spot = float(statistics.median(spots)) if spots else _ABSENT
    return ChainSnapshot(
        source=snapshot.source, snapshot_ts=snapshot.taken_at, ingest_ts=max(stamps), spot=spot,
        quotes=[option_quote_from_book(q) for q in rows],
        publisher_stamped=all(q.publisher_stamped is True for q in rows),
        assumed_delay_s=max(delays) if delays else 0.0,
        underlying_last=None if not spots else spot,
        underlying_realtime=realtime[0] if realtime else None,
        greeks_source=greeks[0] if greeks else None)
