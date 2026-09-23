"""Filling a chain's gaps from a second source, without blending the two.

**What this is for.** The chosen chain source leaves holes. Re-measured on a
live Nasdaq book of 2026-09-19, 38.9% of 2,293 two-sided quoted rows carry
``--`` for volume and 24.6% for open interest; the figure quoted through the
rest of this tree, 36.8% and 28.9%, is from a 2026-09-09 capture that is no
longer on disk. Both are whole-book rates and the rate moves day to day, so
neither is a constant. Nasdaq publishes no displayed sizes at all, and no
implied volatility, so its greeks are solved here and the solve fails on the
rows a mid cannot price. The consequence reaches the trade score directly:
``usable_for_gex`` requires ``gamma > 0`` **and** ``open_interest > 0``, so an
unpublished open interest removes a row from greek coverage, and greek coverage
is a quarter of ``assess_data``.

Two populations, and any figure has to say which: the whole-book rate above,
and the delta-banded, ``max_dte``-capped subset ``storage/option_book`` keeps,
where the same rates are 3.8% and 4.1% over its 1,542,182 recorded Nasdaq
rows (read-only at 2026-09-21T02:26Z; the recorder writes only the banded subset, so that
subset IS the whole recorded Nasdaq population and the two must never be
quoted as different sizes).
Dashes concentrate in the far strikes the band excludes. Neither rate predicts
what the overlay fills, because the asked sample is not drawn at random from
either: ``measured_quote_candidates`` interleaves a group that is *by
definition* rows with an unpublished open interest, so the nine fills out of
twenty measured below are a property of that selection, not a sample rate.

Separately, and more importantly, no free chain in this tree stamps a quote.
Queried read-only at 2026-09-21T02:32Z: ``age_is_measured`` is 0 on all 6,159 rows of
the live ``chain_summary`` and ``nasdaq_chain``'s ``data_age_s`` is exactly 900
on all 5,417 of its own -- an assumption the system then reads back as a
measurement. See :attr:`tbot.compute.confidence.DataAccuracy.
staleness_is_measured` for the scope of that claim and the one archived era
where the flag was set, which was a bug rather than a measurement.

**The greek-set fill branch below has no live traffic**, and saying so is part
of reporting what was measured. It fires on ``quote.iv <= 0``, and on both
books measured on 2026-09-19 -- the live Nasdaq chain of 2,293 contracts and
the captured Cboe book of 4,720 -- **zero** of the 20 asked contracts met it:
391 Nasdaq rows and 450 Cboe rows carry ``iv <= 0``, and not one of them clears
``max_dte``, ``min_premium``, the affordable cap and ``max_spread_fraction``,
so none can enter the asked sample. Every measured gain -- greek coverage
0.732 to 0.736 and nine more R3-liquid contracts -- came from open interest.
The branch is kept because a solve failing on an *in-band* row is reachable by
construction (``usable_for_repricing`` already refuses a zero implied
volatility) and a partial greek set is the mistake it exists to refuse, but it
is a guard, not a feature, and ``scripts/measure_quote_overlay_effect.py``
prints its reach on every run so that stays honest.

**What it is not.** It is not a second chain. "Never mix sources inside one
snapshot" stands: every price in the book still comes from one provider, and
this module never adds a row, never replaces a number the chosen source
published, and never lets a second vendor's stamp date the first one's prices.
What it does is fill values the chosen source published *nothing* for, and put
the filler's name on the field itself.

Three rules, each of them a mistake that has been paid for somewhere in this
repository:

*Fill, never overwrite.* A number the chosen source published stays. Two
providers disagreed on the same day's volume by a factor of three, and a row
that is half one vendor and half another is a row neither would recognise.

*A greek set is filled whole or not at all.* One solve produced iv, delta,
gamma and theta together. Taking a gamma from one model and a delta from
another produces a contract nobody priced.

*A size belongs to a price level.* ``bid_size`` is the size resting at ``bid``.
Carrying a second vendor's size onto a bid the two vendors do not agree about
invents depth at a level nobody quoted, and the simulator caps fills at
displayed size.

**The stamp is a measurement, and it is kept whether or not anything was
filled.** :attr:`OptionQuote.quoted_at` is the second venue's own statement
about when its numbers for this contract were true. It is attached to every row
the vendor answered about, *independently of whether that row had a gap*,
because the completeness of a row has nothing whatever to do with its age.

An earlier draft of this module attached the stamp inside the fill branch, so a
measurement survived only when the vendor *also* happened to fill a greek, an
open interest or a size. Two consequences, both measured: on a complete row a
vendor answer stamped 23,400 seconds old was dropped in favour of the assumed
900 -- the discard always in the optimistic direction, with no note and nothing
on the panel -- and on the captured Cboe book of 4,720 contracts, which
publishes everything, *nothing was ever stamped at any age*, so on the source
that often wins the router the feature was permanently inert and could never
report a book older than assumed. That is the Cboe header-stamp mistake in a
new costume, and
``test_a_measurement_is_not_discarded_because_the_row_had_no_gap`` fails the
build if it comes back.

**What the stamp may and may not move.** It never refreshes ``bid`` and
``ask``. Those came from the chosen source and are exactly as old as that
source says, and no second venue's clock can make them younger.
:func:`tbot.compute.confidence.assess_data` therefore reads it in **one
direction only**: it may raise the age the score is computed at, never lower
it. Twenty stamped rows saying "older than you assumed" is information about
data this system is about to price from; the same twenty saying "fresher" is
not a statement about the two thousand rows nobody stamped. That asymmetry is
the whole of it, and it is what makes a stamp this module cannot corroborate
cost caution rather than buy confidence. This repository has made the opposite
mistake once already: Cboe's file header is honest about when the *file* was
written and was read as when the *prices* were true, which understated the age
by exactly 900 seconds on every cycle.

**Pure.** No network, no clock, no configuration. The caller fetches, this
decides, so the decision can be tested against a captured row rather than
against a vendor.
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass, replace
from typing import Any

from tbot.data.chain import ChainSnapshot, OptionQuote

__all__ = ["GREEK_FIELDS", "Overlay", "OverlayReport", "apply_overlay"]

log = logging.getLogger(__name__)

GREEK_FIELDS = ("iv", "delta", "gamma", "theta", "vega")
"""The set that is filled together, in the order they are named on the quote.

``vega`` is in the set but not required of it: ``nasdaq_chain`` and
``yahoo_chain`` both write ``vega=0.0`` with ``vega_known=False``, so a source
that supplies the other four and no vega still leaves the row better than it
found it -- and ``vega_known`` is what keeps the placeholder zero apart from a
vendor's zero.
"""

_REQUIRED_GREEKS = ("iv", "delta", "gamma", "theta")
"""Without all four there is no coherent set to take. See the module docstring.

``vega`` is excluded deliberately: it is not an input to anything that prices a
contract here, and requiring it would refuse an otherwise complete set.
"""

SAME_PRICE_TOLERANCE = 0.005
"""How close two vendors' quotes must be to count as the same price level.

Half a cent -- narrower than the $0.01 minimum option tick below $3.00 and the
$0.05 tick above it, so two vendors showing the same market always agree and
two showing different markets never do. Exact equality was rejected because
both figures arrive as decimal strings and a vendor that writes ``1.4`` where
another writes ``1.40`` is not quoting a different price.
"""


def _finite(value: Any) -> float | None:
    """A usable float, or ``None``. Never a substituted zero."""
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    # NaN and infinity defeat every guard written as a comparison; this
    # repository has already had a NaN quote pass the mid check, the premium
    # floor, the spread cap and the position cap and reach an order intent.
    return f if f == f and abs(f) != float("inf") else None


@dataclass(frozen=True, slots=True)
class Overlay:
    """What a second source says about one contract. Every field optional.

    ``None`` everywhere means "the vendor did not say", never zero. An absent
    bid size read as zero once made every order in this system unfillable, and
    an absent greek read as 0.0 is a confident statement that a contract has no
    exposure.
    """

    source: str
    """Whose numbers these are. It travels onto every field that is taken, so a
    study a year from now can tell a Webull gamma from a locally solved one."""

    quoted_at: dt.datetime | None = None
    """When the venue says these numbers were true. Timezone-aware or absent."""

    bid: float | None = None
    ask: float | None = None
    """Never written onto the quote. They exist to answer one question -- is
    this vendor looking at the same market? -- because a size that is not
    attached to a price level is depth at a price nobody showed."""

    bid_size: float | None = None
    ask_size: float | None = None
    iv: float | None = None
    delta: float | None = None
    gamma: float | None = None
    theta: float | None = None
    vega: float | None = None
    open_interest: float | None = None

    def __post_init__(self) -> None:
        if not str(self.source or "").strip():
            raise ValueError("an overlay with no source cannot carry provenance")
        if self.quoted_at is not None and self.quoted_at.tzinfo is None:
            # Not coerced to UTC. Guessing a zone is how sessions end up an
            # hour wrong, and a stamp this module cannot place is worth less
            # than no stamp at all.
            raise ValueError(
                "an overlay stamp must be timezone-aware; a naive datetime is "
                "an error rather than a default to UTC")

    @property
    def greek_set(self) -> dict[str, float] | None:
        """The four required greeks plus vega when present, or ``None``.

        Finite is not enough. An implied volatility at or below zero, a
        negative gamma or a delta beyond +/-1 is not a market -- no solve
        produces one -- so it is a vendor or parse fault, and the whole set
        goes with it (whole or not at all). Before this guard an overlay of
        ``iv=-0.5, delta=7.0, gamma=-3.0`` left as a vendor measurement with
        ``iv_known=True``. ``theta`` has no sign test: a deep in-the-money
        European put has a positive one. A negative ``vega`` is dropped on its
        own, as though unsent, because vega is not required of the set and a
        fault in it says nothing a required greek does not already say.
        """
        got = {}
        for name in _REQUIRED_GREEKS:
            value = _finite(getattr(self, name))
            if value is None:
                return None
            got[name] = value
        if got["iv"] <= 0 or got["gamma"] < 0 or abs(got["delta"]) > 1:
            return None
        vega = _finite(self.vega)
        if vega is not None and vega >= 0:
            got["vega"] = vega
        return got


@dataclass(frozen=True, slots=True)
class OverlayReport:
    """What one overlay pass actually did, so a silent no-op is visible.

    A component that runs and changes nothing is indistinguishable, from
    outside, from one that was never called. This repository has shipped five
    of those in a single day.
    """

    source: str
    asked: int = 0
    answered: int = 0
    changed: int = 0
    greeks_filled: int = 0
    sizes_filled: int = 0
    open_interest_filled: int = 0
    stamped: int = 0
    price_mismatch: int = 0
    unmatched: int = 0
    unreadable: int = 0
    oldest_stamp_age_s: float | None = None

    def describe(self) -> str:
        bits = [f"{self.source}: asked {self.asked}, answered {self.answered}",
                f"filled greeks on {self.greeks_filled}",
                f"open interest on {self.open_interest_filled}",
                f"sizes on {self.sizes_filled}",
                f"stamped {self.stamped}"]
        if self.oldest_stamp_age_s is not None:
            bits.append(f"oldest stamp {self.oldest_stamp_age_s:.0f}s")
        if self.price_mismatch:
            bits.append(f"{self.price_mismatch} on a different price level")
        if self.unmatched:
            bits.append(f"{self.unmatched} not in this book")
        if self.unreadable:
            bits.append(f"{self.unreadable} unreadable")
        return "; ".join(bits)


def _same_market(quote: OptionQuote, ov: Overlay) -> bool:
    """Whether the two sources are quoting the same two-sided market."""
    bid, ask = _finite(ov.bid), _finite(ov.ask)
    if bid is None or ask is None:
        return False
    return (abs(bid - quote.bid) <= SAME_PRICE_TOLERANCE
            and abs(ask - quote.ask) <= SAME_PRICE_TOLERANCE)


def _different_market(quote: OptionQuote, ov: Overlay) -> bool:
    """Whether the vendor *showed* a price this book does not quote.

    Not the negation of :func:`_same_market`. That one asks for positive
    agreement on both sides, which is what a size needs: a size is depth AT a
    price level and means nothing without one. A greek set is a statement
    about the contract, solved against the vendor's own market, so what
    refuses it is evidence that the market was a different one -- a vendor
    price, on either side, beyond the tolerance. A vendor that sent no price
    at all has shown no such evidence. The one live adapter never produces
    that overlay -- it drops a vendor row that lacks either side before
    translating it -- so the case is reachable only from another source or a
    test, and this module stays ignorant of which venue is asking.
    """
    for theirs, ours in ((_finite(ov.bid), quote.bid),
                         (_finite(ov.ask), quote.ask)):
        if theirs is not None and abs(theirs - ours) > SAME_PRICE_TOLERANCE:
            return True
    return False


def _delta_fits_right(quote: OptionQuote, delta: float) -> bool:
    """A call's delta is never negative and a put's never positive."""
    if quote.right == "C":
        return delta >= 0
    if quote.right == "P":
        return delta <= 0
    return True


def _open_interest(value: Any) -> float | None:
    """A count of contracts outstanding, or ``None``.

    Negative or fractional is not a count -- it is a fault, and taking it set
    ``open_interest_known=True`` on a figure no exchange published. Zero is a
    real answer (a contract with no exposure) and is kept.
    """
    oi = _finite(value)
    if oi is None or oi < 0 or not oi.is_integer():
        return None
    return oi


def apply_overlay(snap: ChainSnapshot, overlays: dict[str, Any], *,
                  asked: list[str] | None = None) -> tuple[ChainSnapshot,
                                                           OverlayReport]:
    """Fill this snapshot's gaps from ``overlays``, keyed by OCC symbol.

    Returns the snapshot to use and a report of what changed. The **same**
    object is returned when nothing changed, so a caller can tell a no-op from
    a rebuild without comparing books.

    Never raises. An unreadable row is dropped and counted: a supplementary
    source that can fail the cycle is a new way to stop trading, and the
    degraded mode here is "no sizes this cycle", never "no chain".
    """
    report_source = next(
        (o.source for o in overlays.values() if isinstance(o, Overlay)),
        "overlay")
    asked_n = len(asked) if asked is not None else len(overlays)
    if not overlays or not snap.quotes:
        return snap, OverlayReport(source=report_source, asked=asked_n)

    held = {q.occ_symbol for q in snap.quotes}
    unreadable = sum(1 for o in overlays.values() if not isinstance(o, Overlay))
    unmatched = sum(1 for sym, o in overlays.items()
                    if isinstance(o, Overlay) and sym not in held)
    answered = sum(1 for sym, o in overlays.items()
                   if isinstance(o, Overlay) and sym in held)

    quotes: list[OptionQuote] = []
    changed = greeks = sizes = ois = stamped = mismatch = 0
    oldest: float | None = None

    for quote in snap.quotes:
        ov = overlays.get(quote.occ_symbol)
        if not isinstance(ov, Overlay):
            quotes.append(quote)
            continue

        taken: dict[str, Any] = {}
        sources: list[tuple[str, str]] = []

        # ---- is the vendor even quoting THIS market? -----------------------
        # Judged BEFORE the greeks, because it decides three things: whether
        # the vendor's depth may be borrowed and whether its clock may be
        # believed (both need positive agreement, `same_market`), and whether
        # its greeks describe our row (refused on a price it SHOWED that we do
        # not quote, `_different_market`). A vendor at 9.00/9.50 against a
        # book at 1.40/1.42 is not late -- it is quoting something else, and
        # its size, its timestamp and its solve are all facts about that other
        # market. This judgement once sat below the greek branch, so a 9.25-mid
        # delta of 0.81 and iv of 0.95 were written onto the 1.41 row with
        # `iv_known=True`, and the row passed `usable_for_repricing`.
        same_market = _same_market(quote, ov)
        if not same_market:
            mismatch += 1

        # ---- the greeks, whole or not at all -----------------------------
        # Filled only where this book's own solve produced nothing. `iv <= 0`
        # is exactly that condition: `usable_for_repricing` already treats a
        # zero implied volatility as unusable, and `nasdaq_chain._build` sets
        # delta, gamma and theta to 0.0 on the same branch.
        if quote.iv <= 0 and not _different_market(quote, ov):
            got = ov.greek_set
            if got is not None and not _delta_fits_right(quote, got["delta"]):
                got = None
            if got is not None:
                taken.update(got)
                # `greek_set` returns all four required greeks or nothing, so
                # an overlaid set always carries an implied volatility -- and
                # the quote it is replacing had `iv_known=False`, because the
                # branch above is entered on `iv <= 0`. Leaving the flag alone
                # would report a vendor's measured volatility as one nobody
                # solved, which is the mirror of the defect the flag exists for.
                if "iv" in got:
                    taken["iv_known"] = True
                if "vega" in got:
                    taken["vega_known"] = True
                sources.extend((name, ov.source) for name in got)
                greeks += 1

        # ---- open interest, which is what most of the greek gap really is --
        # Not gated on the market: a count of contracts outstanding is a fact
        # about the contract, not about a price level, and it is T-1 by
        # clearing on every venue alike.
        oi = _open_interest(ov.open_interest)
        if not quote.open_interest_known and oi is not None:
            taken["open_interest"] = oi
            taken["open_interest_known"] = True
            sources.append(("open_interest", ov.source))
            ois += 1

        # ---- sizes, each side on its own, at a level both sources quote ---
        # Per side, because `sizes_known` is "bid_size is not None AND
        # ask_size is not None": a row where the chosen source published ONE
        # side reads as not-known, and gating the whole branch on it wrote
        # BOTH sides from the vendor -- a published `bid_size=55.0` replaced by
        # the vendor's 1.0, with `source_of("bid_size")` then claiming the
        # vendor had supplied a number the book itself had answered. "Fill,
        # never overwrite" is this module's entire justification.
        bs, as_ = _finite(ov.bid_size), _finite(ov.ask_size)
        wants_bid = quote.bid_size is None and bs is not None
        wants_ask = quote.ask_size is None and as_ is not None
        if (wants_bid or wants_ask) and same_market:
            took_a_side = False
            # A size is depth resting AT a price. A bid of 0.00 is nobody
            # bidding, and two sources agreeing that nobody is bidding is not
            # a level to hang depth on; the simulator caps fills at displayed
            # size and would read the transferred figure as a market that
            # exists.
            if wants_bid and quote.bid > 0:
                taken["bid_size"] = bs
                sources.append(("bid_size", ov.source))
                took_a_side = True
            if wants_ask and quote.ask > 0:
                taken["ask_size"] = as_
                sources.append(("ask_size", ov.source))
                took_a_side = True
            if took_a_side:
                sizes += 1


        # ---- the stamp, which is a measurement and is kept as one ----------
        # OUTSIDE the `if not taken` guard, deliberately and at the cost of a
        # regression test to say so. Whether this row had a gap is a fact about
        # the chosen source's completeness; how old the vendor says its numbers
        # are is a fact about time. Letting the first decide whether the second
        # is recorded threw away the worse measurement on exactly the rows that
        # needed it least -- see the module docstring.
        # ...but only from a vendor quoting THIS market. The stamp can only
        # raise the age, and a raised age can make `r9_quote_freshness` refuse
        # the contract -- so a stamp borrowed from a different market is a
        # supplementary source stopping trading, which this module's own
        # contract forbids: "the degraded mode here is 'no sizes this cycle',
        # never 'no chain'". Evidence about the vendor's row does not transfer
        # to ours once we have judged the two to be different markets.
        if (same_market and ov.quoted_at is not None
                and ov.quoted_at != quote.quoted_at):
            taken["quoted_at"] = ov.quoted_at
            sources.append(("quoted_at", ov.source))
            stamped += 1
            age = max(0.0, (snap.ingest_ts - ov.quoted_at).total_seconds())
            oldest = age if oldest is None else max(oldest, age)

        if not taken:
            quotes.append(quote)
            continue

        merged = tuple(sorted(set(quote.field_sources) | set(sources)))
        quotes.append(replace(quote, field_sources=merged, **taken))
        changed += 1

    report = OverlayReport(
        source=report_source, asked=asked_n, answered=answered, changed=changed,
        greeks_filled=greeks, sizes_filled=sizes, open_interest_filled=ois,
        stamped=stamped, price_mismatch=mismatch, unmatched=unmatched,
        unreadable=unreadable, oldest_stamp_age_s=oldest)
    if changed == 0:
        return snap, report
    # `replace` rather than a fresh construction: every provenance field on the
    # snapshot -- source, greeks_source, solved_rates, publisher_stamped -- must
    # survive untouched. The book is still Nasdaq's book; some of its rows now
    # carry a second source's name on individual fields, and that is the only
    # difference.
    return replace(snap, quotes=quotes), report
